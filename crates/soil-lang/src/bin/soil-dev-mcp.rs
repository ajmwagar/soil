// SPDX-License-Identifier: MIT OR Apache-2.0
//! A bounded, capability-scoped MCP front door to one live Soil image.
//!
//! This is the transport the Soil image protocol was missing. The image itself
//! is the same `Runtime` the REPL (`bin/soil-repl`) and the edit→eval harness
//! (`bin/soil-harness`) use; this binary adds an MCP server, per-subject
//! permissions, a step budget, a stage/apply/rollback CAS around the source
//! file, and a JSONL audit trail. It deliberately is *not* a second Lisp, a
//! second image, or a JavaScript/Python shell in front of one.
//!
//! Scope, stated honestly:
//!
//! - The image is in-process and file-backed. `apply` re-evaluates changed
//!   top-level forms into the same image (the REPL's `:reload` policy) after a
//!   checkpoint of the function table; a failed reload restores the checkpoint
//!   and leaves the file untouched. This is a hot *source* reload, not a
//!   Wasmtime component swap and not `loam edit apply`. A running Spore is
//!   replaced through Loam (`loam edit build|save|apply`), never here.
//! - Host effects (records, VFS writes) are not rolled back by the function
//!   snapshot. The default session grants nothing, so a pure evaluation has no
//!   effects to roll back; a session opened with `--vfs-root`/`--records-root`
//!   is a dev session and says so in `soil_dev_inspect`.
//! - There is no memory cap: the interpreter allocates on the Rust heap. The
//!   bound that exists is a step budget (plus a wall-clock ceiling checked at
//!   step granularity) and an output cap. A memory rlimit belongs in the host
//!   launcher; this binary does not pretend to have one.
//!
//! MCP tools:
//!
//! | tool | permission | effect |
//! |---|---|---|
//! | `soil_dev_inspect` | read | instance, revision, functions, grants, staged patch |
//! | `soil_dev_eval` | eval | bounded evaluation in the live image |
//! | `soil_dev_stage` | stage | compute a candidate revision + line diff, write nothing |
//! | `soil_dev_apply` | apply | CAS apply of the staged candidate to the dev source |
//! | `soil_dev_rollback` | apply | restore the previous applied revision |
//! | `soil_dev_export` | read | reproducible patch + manifest binding |
//!
//! `apply`/`rollback` also require `--enable-apply`. Production mutation is off
//! by default; a token's `apply` permission alone is not enough.

use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use anyhow::{Context, Result, bail};
use base64::{Engine as _, engine::general_purpose::STANDARD as BASE64};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use soil_lang::patch::{
    self, Manifest, PatchStore, Payload, Profile, ProfileConflict, ProfileOp, StoredPatch,
};
use soil_lang::sexp::{Value, parse_document};
use soil_lang::{FakeHost, Host, HostChain, NativeHost, Runtime, SoilRecordsHost, SystemTimeHost};

const MAX_REQUEST_BYTES: u64 = 4 * 1024 * 1024;
const MAX_OUTPUT_BYTES: usize = 1024 * 1024;
/// Inline media is bounded independently of the text output ceiling. Larger
/// files stay as a host VFS resource reference; they are not base64-bloated
/// into `structuredContent`.
const MAX_INLINE_MEDIA_BYTES: usize = 4 * 1024 * 1024;
const MAX_MEDIA_BLOCKS: usize = 8;
const MAX_RESOURCE_LINKS: usize = 8;
const MAX_SOURCE_BYTES: usize = 256 * 1024;
const MAX_HISTORY: usize = 8;

#[derive(Clone, Copy, Default, Debug)]
struct Perms {
    read: bool,
    eval: bool,
    stage: bool,
    apply: bool,
    patch: bool,
}

impl Perms {
    fn parse(text: &str) -> Result<Self> {
        let mut perms = Perms::default();
        for name in text.split(',') {
            match name.trim() {
                "" => {}
                "read" => perms.read = true,
                "eval" => perms.eval = true,
                "stage" => perms.stage = true,
                "apply" => perms.apply = true,
                "patch" => perms.patch = true,
                other => bail!("unknown permission `{other}` (read, eval, stage, apply, patch)"),
            }
        }
        Ok(perms)
    }

    fn names(self) -> Vec<&'static str> {
        let mut names = Vec::new();
        if self.read {
            names.push("read");
        }
        if self.eval {
            names.push("eval");
        }
        if self.stage {
            names.push("stage");
        }
        if self.apply {
            names.push("apply");
        }
        if self.patch {
            names.push("patch");
        }
        names
    }
}

struct Subject {
    name: String,
    perms: Perms,
}

/// Durable dispatch intent and receipt journal.
///
/// One file per idempotency key, written with the same temp+fsync+rename
/// discipline as the patch store. The journal distinguishes a call that is
/// still in flight in this process from one whose process disappeared before a
/// terminal receipt was written. A replay never re-executes: completed calls
/// return their stored result, and an intent that outlived its process is
/// reported as `uncertain` rather than being repeated.
struct ReceiptStore {
    dir: PathBuf,
    instance: String,
    boot_id: String,
}

impl ReceiptStore {
    fn open(dir: PathBuf, instance: String) -> Result<Self> {
        fs::create_dir_all(&dir)
            .with_context(|| format!("create receipt dir {}", dir.display()))?;
        Ok(Self {
            dir,
            instance,
            boot_id: generated_token(),
        })
    }

    fn path(&self, key: &str) -> PathBuf {
        self.dir.join(format!("{}.json", digest(key.as_bytes())))
    }

    fn load(&self, key: &str) -> Result<Option<serde_json::Value>> {
        let path = self.path(key);
        let bytes = match fs::read(&path) {
            Ok(bytes) => bytes,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(error).with_context(|| format!("read {}", path.display())),
        };
        if bytes.len() as u64 > MAX_REQUEST_BYTES {
            bail!("receipt {} is larger than the bound", path.display());
        }
        let value: serde_json::Value = serde_json::from_slice(&bytes)
            .with_context(|| format!("parse receipt {}", path.display()))?;
        if value.get("key").and_then(serde_json::Value::as_str) != Some(key) {
            bail!(
                "receipt {} does not belong to this idempotency key",
                path.display()
            );
        }
        Ok(Some(value))
    }

    fn save(&self, key: &str, value: &serde_json::Value) -> Result<()> {
        let path = self.path(key);
        let text = serde_json::to_vec_pretty(value)?;
        if text.len() as u64 > MAX_REQUEST_BYTES {
            bail!("refusing to write a {} byte receipt", text.len());
        }
        let temp = self.dir.join(format!(
            ".{}.tmp.{}.{}",
            path.file_name()
                .and_then(|name| name.to_str())
                .unwrap_or("receipt"),
            std::process::id(),
            now_ms()
        ));
        let result = (|| -> Result<()> {
            let mut file = fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&temp)
                .with_context(|| format!("create {}", temp.display()))?;
            file.write_all(&text)?;
            file.sync_all()?;
            fs::rename(&temp, &path)
                .with_context(|| format!("rename {} to {}", temp.display(), path.display()))?;
            if let Ok(directory) = fs::File::open(&self.dir) {
                let _ = directory.sync_all();
            }
            Ok(())
        })();
        if result.is_err() {
            let _ = fs::remove_file(&temp);
        }
        result
    }

    fn record(
        &self,
        key: &str,
        intent: serde_json::Value,
        receipt: Option<serde_json::Value>,
        events: Vec<serde_json::Value>,
    ) -> serde_json::Value {
        serde_json::json!({
            "schema_version": 1,
            "key": key,
            "instance": self.instance,
            "boot_id": self.boot_id,
            "intent": intent,
            "receipt": receipt,
            "events": events,
        })
    }

    fn view(&self, key: &str, record: Option<serde_json::Value>) -> serde_json::Value {
        let Some(record) = record else {
            return serde_json::json!({
                "key": key,
                "state": "unknown",
                "diagnosis": "no intent or receipt was recorded for this key",
            });
        };
        let receipt = record
            .get("receipt")
            .cloned()
            .unwrap_or(serde_json::Value::Null);
        let status = receipt.get("status").and_then(serde_json::Value::as_str);
        let recorded_boot = record
            .get("boot_id")
            .and_then(serde_json::Value::as_str)
            .unwrap_or_default();
        let same_process = recorded_boot == self.boot_id;
        let (state, diagnosis) = match status {
            Some("completed") => (
                "completed",
                "terminal receipt recorded; a replay returns it",
            ),
            Some("failed") => (
                "failed",
                "terminal failure receipt recorded; not retried automatically",
            ),
            _ if record.get("intent").is_some() && same_process => (
                "pending",
                "intent recorded in this process; no terminal receipt yet",
            ),
            _ if record.get("intent").is_some() => (
                "uncertain",
                "intent outlived its process without a terminal receipt; not re-executed",
            ),
            _ => (
                "unknown",
                "record has neither a terminal receipt nor an intent",
            ),
        };
        serde_json::json!({
            "key": key,
            "state": state,
            "diagnosis": diagnosis,
            "recorded_boot": recorded_boot,
            "current_boot": self.boot_id,
            "same_process": same_process,
            "intent": record.get("intent").cloned().unwrap_or(serde_json::Value::Null),
            "receipt": receipt,
            "events": record.get("events").cloned().unwrap_or_else(|| serde_json::json!([])),
        })
    }
}

struct Limits {
    steps: u64,
    apply_steps: u64,
    depth: usize,
    timeout: Duration,
    source_bytes: usize,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            steps: 200_000,
            apply_steps: 2_000_000,
            depth: 96,
            timeout: Duration::from_secs(2),
            source_bytes: MAX_SOURCE_BYTES,
        }
    }
}

struct Staged {
    base: String,
    content: String,
    revision: String,
    diff: String,
}

struct History {
    content: String,
    revision: String,
}

/// Per-instance patch activation. This is deliberately a separate file from the
/// immutable patch payloads: the payload is shared and content-addressed, the
/// activation is per desktop and owned by Loam in production.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct Activation {
    spore: String,
    base: String,
    /// Ordered. Composition is exactly this list.
    enabled: Vec<String>,
    generation: u64,
    #[serde(default)]
    history: Vec<Vec<String>>,
}

#[derive(Clone, Debug, Serialize)]
struct TestResult {
    name: String,
    expect: String,
    actual: Option<String>,
    ok: bool,
    error: Option<String>,
}

struct TestEvidence {
    all_passed: bool,
    results: Vec<TestResult>,
    effective: String,
    digest: String,
}

impl TestEvidence {
    fn digest(&self) -> Result<String> {
        patch::cid_of_value(&serde_json::to_value(&self.results)?)
    }
    fn value(&self) -> serde_json::Value {
        serde_json::json!(self.results)
    }
}

fn read_json_file<T: DeserializeOwned>(path: &Path) -> Result<Option<T>> {
    if !path.is_file() {
        return Ok(None);
    }
    let bytes = fs::read(path).with_context(|| format!("read {}", path.display()))?;
    serde_json::from_slice(&bytes)
        .map(Some)
        .with_context(|| format!("parse {}", path.display()))
}

fn load_activation(path: &Path, spore: &str, base: &str) -> Result<Activation> {
    if !path.is_file() {
        return Ok(Activation {
            spore: spore.to_string(),
            base: base.to_string(),
            ..Activation::default()
        });
    }
    let bytes = fs::read(path).with_context(|| format!("read {}", path.display()))?;
    let mut activation: Activation =
        serde_json::from_slice(&bytes).with_context(|| format!("parse {}", path.display()))?;
    if !activation.spore.is_empty() && activation.spore != spore {
        bail!(
            "activation state {} belongs to Spore `{}`, not `{spore}`",
            path.display(),
            activation.spore
        );
    }
    activation.spore = spore.to_string();
    Ok(activation)
}

fn decode_key(text: &str) -> Result<[u8; 32]> {
    if text.len() != 64 {
        bail!("key needs 64 hex characters, got {}", text.len());
    }
    let mut bytes = [0u8; 32];
    for (index, byte) in bytes.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&text[index * 2..index * 2 + 2], 16)
            .context("key contains a non-hex digit")?;
    }
    Ok(bytes)
}

struct Instance {
    name: String,
    source: PathBuf,
    runtime: Runtime,
    revision: String,
    generation: u64,
    forms: HashMap<String, Value>,
    staged: Option<Staged>,
    history: Vec<History>,
    audit: PathBuf,
    evaluations: u64,
    started: Instant,
    limits: Limits,
    grants: Vec<String>,
    apply_enabled: bool,
    allow_repo_write: bool,
    spore_id: String,
    store: Option<PatchStore>,
    state_path: PathBuf,
    trusted_keys: Vec<[u8; 32]>,
    allow_unsigned: bool,
    activation: Activation,
    quarantined: Vec<patch::Quarantine>,
    effective: String,
    /// None keeps the pre-sync behaviour: the activation list is the truth.
    /// Some(device) makes the replicable profile the desired state, with
    /// device-local overrides applied after it.
    device_id: Option<String>,
    profile: Profile,
    profile_path: PathBuf,
    overrides: BTreeMap<String, bool>,
    overrides_path: PathBuf,
    sync_path: PathBuf,
    sync_state: SyncState,
    applied_enabled: Vec<String>,
    patch_vfs_root: Option<PathBuf>,
    vfs_bin: String,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct SyncState {
    /// Last revision this device exported to a peer/store.
    last_export: Option<String>,
    /// Last revision observed from each peer device.
    peers: BTreeMap<String, String>,
    /// Last order this device actually applied. Used as the baseline when a
    /// concurrent reorder is conflicted, so a restart cannot let a conflict
    /// collapse the image to nothing (and a tombstone is not undone by it).
    #[serde(default)]
    last_applied: Vec<String>,
}

impl Instance {
    fn open(
        name: String,
        source: PathBuf,
        host: Box<dyn Host>,
        preludes: &[PathBuf],
        loads: &[PathBuf],
        audit: PathBuf,
        grants: Vec<String>,
        limits: Limits,
        apply_enabled: bool,
        allow_repo_write: bool,
        spore_id: String,
        store: Option<PatchStore>,
        state_path: PathBuf,
        trusted_keys: Vec<[u8; 32]>,
        allow_unsigned: bool,
        device_id: Option<String>,
        profile_scope: String,
        org_devices: Vec<String>,
        patch_vfs_root: Option<PathBuf>,
        vfs_bin: String,
        state_root: PathBuf,
    ) -> Result<Self> {
        let device = device_id.clone().unwrap_or_else(|| "local".to_string());
        let profile_path = state_root.join(format!("{name}.profile.json"));
        let overrides_path = state_root.join(format!("{name}.overrides.json"));
        let sync_path = state_root.join(format!("{name}.sync.json"));
        let mut instance = Self {
            name: name.clone(),
            source: source.clone(),
            runtime: Runtime::new(host),
            revision: String::new(),
            generation: 0,
            forms: HashMap::new(),
            staged: None,
            history: Vec::new(),
            audit,
            evaluations: 0,
            started: Instant::now(),
            limits,
            grants,
            apply_enabled,
            allow_repo_write,
            store,
            state_path,
            trusted_keys,
            allow_unsigned,
            activation: Activation::default(),
            quarantined: Vec::new(),
            effective: String::new(),
            device_id: device_id.clone(),
            profile: Profile::empty(&spore_id, &device, &profile_scope, org_devices),
            profile_path,
            overrides: BTreeMap::new(),
            overrides_path,
            sync_path,
            sync_state: SyncState::default(),
            applied_enabled: Vec::new(),
            spore_id,
            patch_vfs_root,
            vfs_bin,
        };
        instance.runtime.clear_budget();
        for prelude in preludes {
            instance
                .runtime
                .load_file(prelude)
                .with_context(|| format!("load prelude {}", prelude.display()))?;
        }
        for load in loads {
            instance
                .runtime
                .load_file(load)
                .with_context(|| format!("load {}", load.display()))?;
        }
        let bytes = fs::read_to_string(&source)
            .with_context(|| format!("read image source {}", source.display()))?;
        instance.revision = digest(bytes.as_bytes());
        let document = parse_document(&bytes)?;
        instance.runtime.load(&bytes)?;
        instance.forms = form_map(&document);
        instance.effective = instance.revision.clone();
        if instance.device_id.is_some() {
            if let Some(loaded) = read_json_file::<Profile>(&instance.profile_path)? {
                if loaded.spore != instance.spore_id {
                    bail!(
                        "profile {} targets Spore `{}`, this image is `{}`",
                        instance.profile_path.display(),
                        loaded.spore,
                        instance.spore_id
                    );
                }
                instance.profile = loaded;
            }
            if instance.profile.scope == "org"
                && !instance.profile.acl.iter().any(|item| item == &device)
            {
                bail!(
                    "device `{device}` is not in the org ACL {:?}; refusing to open the profile",
                    instance.profile.acl
                );
            }
            instance.overrides =
                read_json_file::<BTreeMap<String, bool>>(&instance.overrides_path)?
                    .unwrap_or_default();
            instance.sync_state =
                read_json_file::<SyncState>(&instance.sync_path)?.unwrap_or_default();
            let (desired, _) = instance.desired_with_overrides();
            instance.activation.enabled = desired;
            instance.activation.base = instance.revision.clone();
        }
        if instance.store.is_some() {
            if instance.device_id.is_none() {
                instance.activation =
                    load_activation(&instance.state_path, &instance.spore_id, &instance.revision)?;
            }
            instance.recompose("system")?;
            instance.applied_enabled = instance
                .activation
                .enabled
                .iter()
                .filter(|cid| !instance.quarantined.iter().any(|item| &item.cid == *cid))
                .cloned()
                .collect();
            if instance.device_id.is_some() {
                instance.save_profile()?;
                instance.save_sync()?;
            }
        }
        instance.audit(
            "system",
            "open",
            &serde_json::json!({
                "revision": instance.revision,
                "effective": instance.effective,
                "source": source.display().to_string(),
                "device": instance.device_id,
                "enabled": instance.activation.enabled,
                "quarantined": instance.quarantined,
            }),
        )?;
        Ok(instance)
    }

    fn audit(&self, subject: &str, op: &str, detail: &serde_json::Value) -> Result<()> {
        let record = serde_json::json!({
            "ts_ms": now_ms(),
            "instance": self.name,
            "subject": subject,
            "op": op,
            "revision": self.revision,
            "generation": self.generation,
            "detail": detail,
        });
        if let Some(parent) = self.audit.parent() {
            fs::create_dir_all(parent).ok();
        }
        let mut file = fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.audit)
            .with_context(|| format!("open audit {}", self.audit.display()))?;
        serde_json::to_writer(&mut file, &record)?;
        file.write_all(b"\n")?;
        file.sync_data().ok();
        Ok(())
    }

    /// The image protocol: `ping`, `list`, `status`, `eval`, `load`, `flush`.
    ///
    /// `core/image.soil` in the Soil tree owns these semantics for the
    /// self-hosted build; this host answers the same operations over MCP so a
    /// remote editor does not need a second protocol.
    fn inspect(&self) -> serde_json::Value {
        serde_json::json!({
            "instance": self.name,
            "image": {
                "kind": "soil-lang-runtime",
                "source": self.source.display().to_string(),
                "revision": self.revision,
                "generation": self.generation,
                "functions": self.runtime.function_names(),
                "grants": self.grants,
            },
            "staged": self.staged.as_ref().map(|staged| serde_json::json!({
                "base": staged.base,
                "candidate": staged.revision,
                "bytes": staged.content.len(),
            })),
            "history": self.history.iter().map(|entry| entry.revision.clone()).collect::<Vec<_>>(),
            "limits": {
                "steps": self.limits.steps,
                "apply_steps": self.limits.apply_steps,
                "depth": self.limits.depth,
                "timeout_ms": self.limits.timeout.as_millis() as u64,
                "max_source_bytes": self.limits.source_bytes,
                "memory": "unbounded by this host (Rust heap)",
            },
            "patches": self.patch_state(),
            "apply_enabled": self.apply_enabled,
            "evaluations": self.evaluations,
            "uptime_ms": self.started.elapsed().as_millis() as u64,
        })
    }

    fn eval(&mut self, source: &str, subject: &str) -> Result<serde_json::Value> {
        if source.len() > self.limits.source_bytes {
            bail!(
                "source is {} bytes; the ceiling is {}",
                source.len(),
                self.limits.source_bytes
            );
        }
        let started = Instant::now();
        let steps = self.limits.steps;
        self.runtime.set_budget(
            steps,
            self.limits.depth,
            Some(started + self.limits.timeout),
        );
        let result = self.runtime.load(source);
        let used = steps.saturating_sub(self.runtime.fuel_remaining().unwrap_or(0));
        self.runtime.clear_budget();
        self.evaluations += 1;
        let elapsed_ms = started.elapsed().as_millis() as u64;
        let value = match result {
            Ok(value) => value,
            Err(error) => {
                self.audit(
                    subject,
                    "eval",
                    &serde_json::json!({
                        "ok": false,
                        "elapsed_ms": elapsed_ms,
                        "steps": used,
                        "error": brief_error(&format!("{error:#}")),
                    }),
                )?;
                return Err(anyhow::anyhow!(brief_error(&format!("{error:#}"))));
            }
        };
        self.audit(
            subject,
            "eval",
            &serde_json::json!({
                "ok": true,
                "elapsed_ms": elapsed_ms,
                "steps": used,
            }),
        )?;
        Ok(serde_json::json!({
            "value": soil_lang::to_json(&value),
            "text": format!("{value}"),
            "steps_used": used,
            "elapsed_ms": elapsed_ms,
            "revision": self.revision,
        }))
    }

    fn stage(
        &mut self,
        content: &str,
        base: Option<&str>,
        subject: &str,
    ) -> Result<serde_json::Value> {
        if content.len() > self.limits.source_bytes {
            bail!(
                "candidate is {} bytes; the ceiling is {}",
                content.len(),
                self.limits.source_bytes
            );
        }
        let base = base.unwrap_or(&self.revision).to_string();
        if base != self.revision {
            bail!(
                "stale base: the candidate was staged against {} but the image is at {}",
                base,
                self.revision
            );
        }
        // Parse before staging: a candidate that cannot be read is a refusal,
        // not a patch that fails later.
        parse_document(content).context("candidate is not readable Soil source")?;
        let current = fs::read_to_string(&self.source)?;
        let revision = digest(content.as_bytes());
        let diff = line_diff(&current, content);
        let staged = Staged {
            base,
            content: content.to_string(),
            revision: revision.clone(),
            diff: diff.clone(),
        };
        self.staged = Some(staged);
        self.audit(
            subject,
            "stage",
            &serde_json::json!({
                "candidate": revision,
                "bytes": content.len(),
            }),
        )?;
        Ok(serde_json::json!({
            "staged": true,
            "base": self.revision,
            "candidate": revision,
            "bytes": content.len(),
            "diff": diff,
        }))
    }

    fn apply(&mut self, candidate: Option<&str>, subject: &str) -> Result<serde_json::Value> {
        self.refuse_implicit_repo_write("apply")?;
        let staged = self
            .staged
            .take()
            .context("nothing is staged; call soil_dev_stage first")?;
        if staged.base != self.revision {
            // The image moved after staging. Put the candidate back so the
            // caller can rebase rather than losing the patch.
            let refusal = format!(
                "stale base: staged against {} but the image is at {}",
                staged.base, self.revision
            );
            self.staged = Some(staged);
            bail!(refusal);
        }
        if let Some(candidate) = candidate
            && candidate != staged.revision
        {
            self.staged = Some(staged);
            bail!("candidate digest does not match the staged patch");
        }

        // Test against a checkpoint of the same image before touching the file.
        let checkpoint = self.runtime.snapshot_functions();
        let test = self.reload_changed(&staged.content, self.limits.apply_steps);
        let (value, changed) = match test {
            Ok(applied) => applied,
            Err(error) => {
                self.runtime.restore_functions(checkpoint);
                let message = brief_error(&format!("{error:#}"));
                self.audit(
                    subject,
                    "apply",
                    &serde_json::json!({
                        "ok": false,
                        "candidate": staged.revision,
                        "error": message,
                    }),
                )?;
                bail!("candidate failed in the image; nothing was written: {message}");
            }
        };

        let previous = fs::read_to_string(&self.source)?;
        if let Err(error) = write_atomic(&self.source, staged.content.as_bytes()) {
            self.runtime.restore_functions(checkpoint);
            bail!("apply could not write {}: {error:#}", self.source.display());
        }
        self.history.push(History {
            content: previous,
            revision: self.revision.clone(),
        });
        if self.history.len() > MAX_HISTORY {
            self.history.remove(0);
        }
        self.forms = parse_document(&staged.content)
            .map(|document| form_map(&document))
            .unwrap_or_default();
        self.revision = staged.revision.clone();
        self.generation += 1;
        let mut patch_report = serde_json::Value::Null;
        if self.store.is_some() {
            self.activation.base = self.revision.clone();
            self.activation.generation += 1;
            self.recompose(subject)?;
            self.save_activation()?;
            patch_report = serde_json::json!({
                "enabled": self.activation.enabled,
                "effective_revision": self.effective,
                "quarantined": self.quarantined,
            });
        }
        self.audit(
            subject,
            "apply",
            &serde_json::json!({
                "ok": true,
                "candidate": self.revision,
                "changed_forms": changed,
            }),
        )?;
        Ok(serde_json::json!({
            "applied": true,
            "revision": self.revision,
            "generation": self.generation,
            "changed_forms": changed,
            "value": soil_lang::to_json(&value),
            "source": self.source.display().to_string(),
            "patches": patch_report,
            "note": "hot source reload of changed forms into this image; a running Spore is replaced by `loam edit apply`",
        }))
    }

    fn rollback(&mut self, subject: &str) -> Result<serde_json::Value> {
        self.refuse_implicit_repo_write("rollback")?;
        let previous = self
            .history
            .pop()
            .context("no applied revision to roll back to")?;
        let checkpoint = self.runtime.snapshot_functions();
        if let Err(error) = self.reload_changed(&previous.content, self.limits.apply_steps) {
            self.runtime.restore_functions(checkpoint);
            self.history.push(previous);
            bail!("rollback failed in the image; nothing was written: {error:#}");
        }
        write_atomic(&self.source, previous.content.as_bytes())?;
        self.forms = parse_document(&previous.content)
            .map(|document| form_map(&document))
            .unwrap_or_default();
        self.revision = previous.revision;
        self.generation += 1;
        let mut patch_report = serde_json::Value::Null;
        if self.store.is_some() {
            self.activation.base = self.revision.clone();
            self.activation.generation += 1;
            self.recompose(subject)?;
            self.save_activation()?;
            patch_report = serde_json::json!({
                "enabled": self.activation.enabled,
                "effective_revision": self.effective,
                "quarantined": self.quarantined,
            });
        }
        self.audit(
            subject,
            "rollback",
            &serde_json::json!({
                "ok": true,
                "revision": self.revision,
            }),
        )?;
        Ok(serde_json::json!({
            "rolled_back": true,
            "revision": self.revision,
            "generation": self.generation,
            "patches": patch_report,
        }))
    }

    /// A source inside a git checkout is a repository working tree. Writing it
    /// is a repo write, so it needs `--allow-repo-write`; the image server does
    /// not quietly edit a checkout just because the file is writable.
    fn refuse_implicit_repo_write(&self, op: &str) -> Result<()> {
        if self.allow_repo_write {
            return Ok(());
        }
        if let Some(repo) = repo_binding(&self.source) {
            bail!(
                "`{op}` would write a file inside the git checkout at {} (HEAD {}); \
                 pass --allow-repo-write if this is the intended dev checkout",
                repo["root"].as_str().unwrap_or("?"),
                repo["commit"].as_str().unwrap_or("unknown"),
            );
        }
        Ok(())
    }

    /// Re-evaluate only the forms whose text changed, in the same image. This
    /// is the REPL's `:reload` policy: unchanged definitions are not re-run, so
    /// a reload cannot accidentally replay a side effect.
    fn reload_changed(&mut self, content: &str, steps: u64) -> Result<(Value, Vec<String>)> {
        let document = parse_document(content)?;
        let mut changed = Vec::new();
        let mut last = Value::Nil;
        let started = Instant::now();
        self.runtime.set_budget(
            steps,
            self.limits.depth,
            Some(started + self.limits.timeout),
        );
        for form in &document.forms {
            let same = self
                .forms
                .get(&form.id)
                .map(|old| old == &form.value)
                .unwrap_or(false);
            if same {
                continue;
            }
            let text = &content[form.span.start..form.span.end];
            match self.runtime.load(text) {
                Ok(value) => {
                    changed.push(form.id.clone());
                    last = value;
                }
                Err(error) => {
                    self.runtime.clear_budget();
                    return Err(error).with_context(|| format!("form {}", form.id));
                }
            }
        }
        self.runtime.clear_budget();
        Ok((last, changed))
    }

    fn export(&self) -> serde_json::Value {
        let manifest = self
            .source
            .parent()
            .map(|dir| dir.join("spore.toml"))
            .filter(|path| path.is_file())
            .and_then(|path| fs::read(&path).ok().map(|bytes| (path, bytes)));
        serde_json::json!({
            "instance": self.name,
            "source": self.source.display().to_string(),
            "revision": self.revision,
            "generation": self.generation,
            "staged": self.staged.as_ref().map(|staged| serde_json::json!({
                "base": staged.base,
                "candidate": staged.revision,
                "diff": staged.diff,
            })),
            "manifest": manifest.map(|(path, bytes)| serde_json::json!({
                "path": path.display().to_string(),
                "digest": digest(&bytes),
            })),
            "repo": repo_binding(&self.source),
        })
    }

    /// Symbol fingerprints of the live image. Patch authors bind operations to
    /// these values; they are computed from the parsed form, not the raw text,
    /// so whitespace and comments do not invalidate a tweak.
    fn symbols(&self) -> serde_json::Value {
        let symbols: serde_json::Map<String, serde_json::Value> = self
            .forms
            .iter()
            .map(|(name, form)| (name.clone(), serde_json::json!(patch::fingerprint(form))))
            .collect();
        serde_json::json!({
            "base_revision": self.revision,
            "effective_revision": self.effective,
            "symbols": symbols,
        })
    }

    // ---- activation profiles --------------------------------------------

    /// Enabled order for whichever layer owns activation in this process.
    fn enabled_now(&self) -> Vec<String> {
        if self.device_id.is_some() {
            self.desired_with_overrides().0
        } else {
            self.activation.enabled.clone()
        }
    }

    fn local_device(&self) -> &str {
        self.device_id.as_deref().unwrap_or("local")
    }

    /// Desired enabled order from the replicable profile, then device-local
    /// overrides. A conflicted target keeps the state this device already had:
    /// a conflict is surfaced, never used to turn something off silently.
    fn desired_with_overrides(&self) -> (Vec<String>, Vec<ProfileConflict>) {
        let previous = if self.activation.enabled.is_empty() {
            self.sync_state.last_applied.clone()
        } else {
            self.activation.enabled.clone()
        };
        let (mut enabled, conflicts) = patch::desired_state(&self.profile);
        for conflict in &conflicts {
            if conflict.target == "order" {
                // Keep the previous order for the patches that are still
                // enabled, and append newly enabled ones in profile order.
                let mut ordered = Vec::new();
                for cid in &previous {
                    if enabled.contains(cid) {
                        ordered.push(cid.clone());
                    }
                }
                for cid in &enabled {
                    if !ordered.contains(cid) {
                        ordered.push(cid.clone());
                    }
                }
                enabled = ordered;
            } else if previous.contains(&conflict.target) && !enabled.contains(&conflict.target) {
                let index = previous
                    .iter()
                    .position(|cid| cid == &conflict.target)
                    .unwrap_or(0)
                    .min(enabled.len());
                enabled.insert(index, conflict.target.clone());
            } else if !previous.contains(&conflict.target) {
                enabled.retain(|cid| cid != &conflict.target);
            }
        }
        for (cid, on) in &self.overrides {
            if *on {
                if !enabled.contains(cid) {
                    enabled.push(cid.clone());
                }
            } else {
                enabled.retain(|item| item != cid);
            }
        }
        (enabled, conflicts)
    }

    fn save_profile(&self) -> Result<()> {
        if self.device_id.is_none() {
            return Ok(());
        }
        let bytes = serde_json::to_vec_pretty(&self.profile)?;
        write_atomic(&self.profile_path, &bytes)?;
        self.vfs_put(
            &bytes,
            &format!("profiles/{}/{}.json", self.spore_id, self.local_device()),
        )
    }

    fn save_sync(&self) -> Result<()> {
        if self.device_id.is_none() {
            return Ok(());
        }
        write_atomic(
            &self.sync_path,
            &serde_json::to_vec_pretty(&self.sync_state)?,
        )
    }

    fn vfs_put(&self, bytes: &[u8], path: &str) -> Result<()> {
        let Some(root) = &self.patch_vfs_root else {
            return Ok(());
        };
        let temporary =
            std::env::temp_dir().join(format!("soil-vfs-{}-{}.json", std::process::id(), now_ms()));
        fs::write(&temporary, bytes)?;
        let put = Command::new(&self.vfs_bin)
            .arg("put")
            .arg("--root")
            .arg(root)
            .arg(&temporary)
            .arg(path)
            .arg("--media-type")
            .arg("application/json")
            .output()
            .with_context(|| format!("run {} put", self.vfs_bin))?;
        let _ = fs::remove_file(&temporary);
        if !put.status.success() {
            bail!(
                "{} put {path} failed: {}",
                self.vfs_bin,
                String::from_utf8_lossy(&put.stderr).trim()
            );
        }
        let get = Command::new(&self.vfs_bin)
            .arg("get")
            .arg("--root")
            .arg(root)
            .arg(path)
            .output()
            .with_context(|| format!("run {} get", self.vfs_bin))?;
        if !get.status.success() {
            bail!(
                "{} get {path} failed after put: {}",
                self.vfs_bin,
                String::from_utf8_lossy(&get.stderr).trim()
            );
        }
        if get.stdout != bytes {
            bail!("VFS readback for {path} does not match what was written");
        }
        Ok(())
    }

    fn append_profile_op(&mut self, kind: &str, target: &str, payload: &str) -> Result<()> {
        let op = ProfileOp::new(
            self.local_device(),
            self.profile.next_lamport(),
            kind,
            target,
            payload,
            now_ms(),
        );
        self.profile.ops.push(op);
        self.profile.ops.sort_by(|left, right| {
            left.lamport
                .cmp(&right.lamport)
                .then_with(|| left.actor.cmp(&right.actor))
                .then_with(|| left.id.cmp(&right.id))
        });
        self.profile.revision = patch::profile_revision(&self.profile.ops);
        self.profile.conflicts = patch::profile_conflicts(&self.profile.ops);
        self.profile.device = self.local_device().to_string();
        Ok(())
    }

    /// Rebuild the applied image from the desired profile and this device's
    /// local checks. Desired, applied, and quarantined are reported separately.
    fn reconcile(&mut self, subject: &str) -> Result<serde_json::Value> {
        let (desired, conflicts) = self.desired_with_overrides();
        self.profile.conflicts = conflicts;
        self.activation.enabled = desired.clone();
        self.activation.base = self.revision.clone();
        self.recompose(subject)?;
        self.applied_enabled = desired
            .iter()
            .filter(|cid| !self.quarantined.iter().any(|item| &item.cid == *cid))
            .cloned()
            .collect();
        self.sync_state.last_applied = self.applied_enabled.clone();
        self.save_profile()?;
        self.save_sync()?;
        self.audit(
            subject,
            "profile.reconcile",
            &serde_json::json!({
                "desired": desired,
                "applied": self.applied_enabled,
                "quarantined": self.quarantined,
                "conflicts": self.profile.conflicts,
                "revision": self.profile.revision,
            }),
        )?;
        Ok(self.profile_status())
    }

    fn profile_status(&self) -> serde_json::Value {
        serde_json::json!({
            "device": self.local_device(),
            "profile": {
                "schema": self.profile.schema,
                "device": self.profile.device,
                "spore": self.profile.spore,
                "scope": self.profile.scope,
                "acl": self.profile.acl,
                "revision": self.profile.revision,
                "ops": self.profile.ops,
                "conflicts": self.profile.conflicts,
            },
            "desired": self.activation.enabled,
            "applied": self.applied_enabled,
            "quarantined": self.quarantined,
            "overrides": self.overrides,
            "sync": {
                "last_export": self.sync_state.last_export,
                "peers": self.sync_state.peers,
                "offline_ops": self.sync_state.last_export.as_deref()
                    != Some(self.profile.revision.as_str()),
            },
            "note": "desired is the merged profile; applied is what this device verified locally; overrides are device-local and never exported",
        })
    }

    fn profile_export(&mut self, subject: &str) -> Result<serde_json::Value> {
        self.profile.device = self.local_device().to_string();
        self.profile.revision = patch::profile_revision(&self.profile.ops);
        self.profile.conflicts = patch::profile_conflicts(&self.profile.ops);
        self.save_profile()?;
        self.sync_state.last_export = Some(self.profile.revision.clone());
        self.save_sync()?;
        self.audit(
            subject,
            "profile.export",
            &serde_json::json!({"revision": self.profile.revision, "ops": self.profile.ops.len()}),
        )?;
        Ok(serde_json::json!({
            "profile": self.profile,
            "revision": self.profile.revision,
            "overrides_excluded": true,
            "conflicts": self.profile.conflicts,
        }))
    }

    fn profile_import(
        &mut self,
        value: &serde_json::Value,
        expect_revision: Option<&str>,
        subject: &str,
    ) -> Result<serde_json::Value> {
        let remote: Profile = serde_json::from_value(value.clone())
            .context("imported profile does not match the activation profile schema")?;
        if let Some(expected) = expect_revision
            && expected != self.profile.revision
        {
            bail!(
                "stale profile: expected revision {expected}, this device is at {}",
                self.profile.revision
            );
        }
        if remote.spore != self.spore_id {
            bail!(
                "profile targets Spore `{}`, this image is `{}`",
                remote.spore,
                self.spore_id
            );
        }
        if self.profile.scope != "org" && remote.scope == "org" {
            bail!(
                "an org profile needs this device started with --profile-scope org and an explicit ACL"
            );
        }
        if self.profile.scope == "org" {
            if !self.profile.acl.iter().any(|item| item == &remote.device) {
                bail!(
                    "device `{}` is not in the org ACL {:?}",
                    remote.device,
                    self.profile.acl
                );
            }
            for op in &remote.ops {
                if !self.profile.acl.iter().any(|item| item == &op.actor) {
                    bail!(
                        "operation {} was authored by `{}`, who is not in the org ACL",
                        op.id,
                        op.actor
                    );
                }
            }
        }
        let merged = patch::merge_profiles(&self.profile, &remote, self.local_device())?;
        self.profile = merged;
        self.sync_state
            .peers
            .insert(remote.device.clone(), remote.revision.clone());
        self.save_sync()?;
        let status = self.reconcile(subject)?;
        self.audit(
            subject,
            "profile.import",
            &serde_json::json!({
                "from": remote.device,
                "revision": self.profile.revision,
                "conflicts": self.profile.conflicts,
            }),
        )?;
        Ok(serde_json::json!({
            "imported": true,
            "from": remote.device,
            "revision": self.profile.revision,
            "conflicts": self.profile.conflicts,
            "status": status,
        }))
    }

    fn set_override(
        &mut self,
        cid: &str,
        enabled: bool,
        subject: &str,
    ) -> Result<serde_json::Value> {
        if !self.activation.enabled.contains(&cid.to_string())
            && !self.desired_with_overrides().0.contains(&cid.to_string())
            && !self.profile.ops.iter().any(|op| op.target == cid)
        {
            bail!("patch {cid} is not part of this profile; install/enable it first");
        }
        self.overrides.insert(cid.to_string(), enabled);
        write_atomic(
            &self.overrides_path,
            &serde_json::to_vec_pretty(&self.overrides)?,
        )?;
        self.audit(
            subject,
            "profile.override",
            &serde_json::json!({"cid": cid, "enabled": enabled}),
        )?;
        self.reconcile(subject)
    }

    // ---- durable patches -------------------------------------------------

    fn patch_state(&self) -> serde_json::Value {
        serde_json::json!({
            "spore": self.spore_id,
            "store": self.store.as_ref().map(|store| store.root.display().to_string()),
            "state": self.state_path.display().to_string(),
            "activation_generation": self.activation.generation,
            "enabled": self.activation.enabled,
            "effective_revision": self.effective,
            "quarantined": self.quarantined,
            "note": "payloads are immutable and content-addressed; this activation is per instance",
        })
    }

    fn store(&self) -> Result<&PatchStore> {
        self.store
            .as_ref()
            .context("this image has no --patch-root; durable patches are disabled")
    }

    /// Rebuild the live image as `base + ordered enabled patches`. Deterministic:
    /// the same base, activation list, and payloads produce the same functions
    /// and the same effective revision.
    fn recompose(&mut self, subject: &str) -> Result<()> {
        let Some(store) = &self.store else {
            self.effective = self.revision.clone();
            return Ok(());
        };
        let store = PatchStore::new(store.root.clone());
        let base = fs::read_to_string(&self.source)?;
        let mut patches = Vec::new();
        let mut quarantined = Vec::new();
        for cid in &self.activation.enabled {
            match store.load(cid, &self.trusted_keys, self.allow_unsigned) {
                Ok(patch) => patches.push(patch),
                Err(error) => quarantined.push(patch::Quarantine {
                    cid: cid.clone(),
                    name: "?".into(),
                    reason: format!("cannot load: {error:#}"),
                }),
            }
        }
        let report = patch::compose(
            &mut self.runtime,
            &base,
            &self.revision,
            &patches,
            &self.spore_id,
            &self.grants,
            self.limits.apply_steps,
            self.limits.depth,
        )?;
        self.forms = report.forms;
        quarantined.extend(report.quarantined);
        self.quarantined = quarantined;
        self.effective = report.effective;
        self.audit(
            subject,
            "compose",
            &serde_json::json!({
                "base": self.revision,
                "enabled": self.activation.enabled,
                "applied": report.applied,
                "effective": self.effective,
                "quarantined": self.quarantined,
            }),
        )?;
        Ok(())
    }

    fn save_activation(&self) -> Result<()> {
        if let Some(parent) = self.state_path.parent() {
            fs::create_dir_all(parent)?;
        }
        let bytes = serde_json::to_vec_pretty(&self.activation)?;
        write_atomic(&self.state_path, &bytes)
    }

    fn check_generation(&self, expected: Option<u64>) -> Result<()> {
        if let Some(expected) = expected
            && expected != self.activation.generation
        {
            bail!(
                "stale activation generation: expected {expected}, current {}",
                self.activation.generation
            );
        }
        Ok(())
    }

    fn patch_install(
        &mut self,
        manifest: &serde_json::Value,
        payload: &serde_json::Value,
        subject: &str,
    ) -> Result<serde_json::Value> {
        let store = self
            .store
            .clone()
            .context("this image has no --patch-root; durable patches are disabled")?;
        let manifest: Manifest = serde_json::from_value(manifest.clone())
            .context("manifest does not match the soil.patch schema")?;
        let payload: Payload = serde_json::from_value(payload.clone())
            .context("payload does not match { ops: [...] }")?;
        if manifest.spore != self.spore_id {
            bail!(
                "patch targets Spore `{}`, this image is `{}`",
                manifest.spore,
                self.spore_id
            );
        }
        for grant in &manifest.grants {
            if !self.grants.iter().any(|granted| granted == grant) {
                bail!("patch asks for `{grant}`, which this image was not granted");
            }
        }
        let stored = store.install(&manifest, &payload, &self.trusted_keys, self.allow_unsigned)?;
        let evidence = self.run_patch_tests(&stored)?;
        if !evidence.all_passed {
            bail!(
                "patch `{}` failed its own tests: {}",
                stored.manifest.name,
                evidence
                    .results
                    .iter()
                    .filter(|result| !result.ok)
                    .map(|result| format!(
                        "{} (expected {:?}, got {:?}{})",
                        result.name,
                        result.expect,
                        result.actual,
                        result
                            .error
                            .as_ref()
                            .map(|error| format!(", {error}"))
                            .unwrap_or_default()
                    ))
                    .collect::<Vec<_>>()
                    .join(", ")
            );
        }
        let evidence_path = store.patch_dir(&stored.cid).join("evidence.json");
        let evidence_value = serde_json::json!({
            "cid": stored.cid,
            "base": self.revision,
            "effective": evidence.effective,
            "ran_at_ms": now_ms(),
            "results": evidence.results,
            "digest": evidence.digest,
        });
        write_atomic(&evidence_path, &serde_json::to_vec_pretty(&evidence_value)?)?;
        for (file, vfs_path) in [
            (
                "manifest.json",
                format!("patches/{}/manifest.json", stored.cid),
            ),
            (
                "payload.json",
                format!("patches/{}/payload.json", stored.cid),
            ),
        ] {
            let bytes = fs::read(store.patch_dir(&stored.cid).join(file))?;
            self.vfs_put(&bytes, &vfs_path)
                .with_context(|| format!("register {vfs_path} in the VFS"))?;
        }
        self.audit(
            subject,
            "patch.install",
            &serde_json::json!({
                "cid": stored.cid,
                "name": stored.manifest.name,
                "verified": stored.verified,
                "evidence": evidence.digest,
            }),
        )?;
        Ok(serde_json::json!({
            "installed": true,
            "cid": stored.cid,
            "name": stored.manifest.name,
            "version": stored.manifest.version,
            "verified": stored.verified,
            "payload": stored.manifest.payload,
            "tests": evidence.value(),
            "evidence": evidence_path.display().to_string(),
            "enabled": self.activation.enabled.iter().any(|cid| cid == &stored.cid),
        }))
    }

    fn run_patch_tests(&mut self, stored: &StoredPatch) -> Result<TestEvidence> {
        let store = PatchStore::new(self.store()?.root.clone());
        let checkpoint = self.runtime.snapshot_functions();
        let forms_before = self.forms.clone();
        let mut patches = Vec::new();
        for cid in &self.activation.enabled {
            if cid == &stored.cid {
                continue;
            }
            if let Ok(patch) = store.load(cid, &self.trusted_keys, self.allow_unsigned) {
                patches.push(patch);
            }
        }
        patches.push(stored.clone());
        let base = fs::read_to_string(&self.source)?;
        let report = patch::compose(
            &mut self.runtime,
            &base,
            &self.revision,
            &patches,
            &self.spore_id,
            &self.grants,
            self.limits.apply_steps,
            self.limits.depth,
        )?;
        if let Some(quarantine) = report
            .quarantined
            .iter()
            .find(|quarantine| quarantine.cid == stored.cid)
        {
            let reason = quarantine.reason.clone();
            self.runtime.restore_functions(checkpoint);
            self.forms = forms_before;
            self.recompose("system")?;
            bail!("patch is incompatible with this image: {reason}");
        }
        let mut results = Vec::new();
        for test in &stored.manifest.tests {
            let outcome = self.eval_in_composition(&test.source);
            let (ok, actual, error) = match outcome {
                Ok(value) => {
                    let actual = format!("{value}");
                    (actual == test.expect.trim(), Some(actual), None)
                }
                Err(error) => (false, None, Some(brief_error(&format!("{error:#}")))),
            };
            results.push(TestResult {
                name: test.name.clone(),
                expect: test.expect.clone(),
                actual,
                ok,
                error,
            });
        }
        self.runtime.restore_functions(checkpoint);
        self.forms = forms_before;
        self.recompose("system")?;
        let mut evidence = TestEvidence {
            all_passed: results.iter().all(|result| result.ok),
            results,
            effective: report.effective,
            digest: String::new(),
        };
        evidence.digest = evidence.digest()?;
        Ok(evidence)
    }

    fn eval_in_composition(&mut self, source: &str) -> Result<Value> {
        self.runtime.set_budget(
            self.limits.apply_steps,
            self.limits.depth,
            Some(Instant::now() + self.limits.timeout),
        );
        let result = self.runtime.load(source);
        self.runtime.clear_budget();
        result
    }

    fn patch_test(&mut self, cid: &str, subject: &str) -> Result<serde_json::Value> {
        let store = PatchStore::new(self.store()?.root.clone());
        let stored = store.load(cid, &self.trusted_keys, self.allow_unsigned)?;
        let evidence = self.run_patch_tests(&stored)?;
        self.audit(
            subject,
            "patch.test",
            &serde_json::json!({
                "cid": cid,
                "passed": evidence.all_passed,
                "digest": evidence.digest,
            }),
        )?;
        Ok(serde_json::json!({
            "cid": cid,
            "passed": evidence.all_passed,
            "digest": evidence.digest,
            "results": evidence.value(),
        }))
    }

    fn patch_enable(
        &mut self,
        cid: &str,
        expected: Option<u64>,
        subject: &str,
    ) -> Result<serde_json::Value> {
        let store = PatchStore::new(self.store()?.root.clone());
        self.check_generation(expected)?;
        if self.activation.enabled.iter().any(|enabled| enabled == cid) {
            bail!("patch {cid} is already enabled");
        }
        store.load(cid, &self.trusted_keys, self.allow_unsigned)?;
        if self.device_id.is_some() {
            let before = self.profile.ops.len();
            self.append_profile_op("enable", cid, "")?;
            self.reconcile(subject)?;
            if let Some(quarantine) = self.quarantined.iter().find(|item| item.cid == cid) {
                let reason = quarantine.reason.clone();
                self.profile.ops.truncate(before);
                self.profile.revision = patch::profile_revision(&self.profile.ops);
                let _ = self.reconcile("system");
                bail!("cannot enable {cid}: {reason}");
            }
            self.audit(
                subject,
                "patch.enable",
                &serde_json::json!({
                    "cid": cid,
                    "revision": self.profile.revision,
                    "role": "profile",
                }),
            )?;
            return Ok(self.profile_status());
        }
        let previous = self.activation.clone();
        self.activation
            .history
            .push(self.activation.enabled.clone());
        if self.activation.history.len() > MAX_HISTORY {
            self.activation.history.remove(0);
        }
        self.activation.enabled.push(cid.to_string());
        self.activation.generation += 1;
        if let Err(error) = self.recompose(subject) {
            self.activation = previous;
            let _ = self.recompose("system");
            return Err(error);
        }
        if let Some(quarantine) = self.quarantined.iter().find(|item| item.cid == cid) {
            let reason = quarantine.reason.clone();
            self.activation = previous;
            let _ = self.recompose("system");
            bail!("cannot enable {cid}: {reason}");
        }
        self.save_activation()?;
        self.audit(
            subject,
            "patch.enable",
            &serde_json::json!({
                "cid": cid,
                "generation": self.activation.generation,
                "effective": self.effective,
            }),
        )?;
        Ok(self.patch_state())
    }

    fn patch_disable(
        &mut self,
        cid: &str,
        expected: Option<u64>,
        subject: &str,
    ) -> Result<serde_json::Value> {
        self.store()?;
        self.check_generation(expected)?;
        if !self.enabled_now().iter().any(|enabled| enabled == cid) {
            bail!("patch {cid} is not enabled");
        }
        if self.device_id.is_some() {
            self.append_profile_op("disable", cid, "")?;
            self.reconcile(subject)?;
            self.audit(
                subject,
                "patch.disable",
                &serde_json::json!({
                    "cid": cid,
                    "revision": self.profile.revision,
                    "role": "profile",
                }),
            )?;
            return Ok(self.profile_status());
        }
        let previous = self.activation.clone();
        self.activation
            .history
            .push(self.activation.enabled.clone());
        if self.activation.history.len() > MAX_HISTORY {
            self.activation.history.remove(0);
        }
        self.activation.enabled.retain(|enabled| enabled != cid);
        self.activation.generation += 1;
        if let Err(error) = self.recompose(subject) {
            self.activation = previous;
            let _ = self.recompose("system");
            return Err(error);
        }
        self.save_activation()?;
        self.audit(
            subject,
            "patch.disable",
            &serde_json::json!({
                "cid": cid,
                "generation": self.activation.generation,
                "effective": self.effective,
            }),
        )?;
        Ok(self.patch_state())
    }

    fn patch_reorder(
        &mut self,
        cids: Vec<String>,
        expected: Option<u64>,
        subject: &str,
    ) -> Result<serde_json::Value> {
        self.store()?;
        self.check_generation(expected)?;
        let mut previous_set = self.activation.enabled.clone();
        let mut requested = cids.clone();
        previous_set.sort();
        requested.sort();
        let current = self.enabled_now();
        let mut current_set = current.clone();
        current_set.sort();
        if current_set != requested {
            bail!("reorder must be a permutation of the enabled set ({current:?}), got {cids:?}",);
        }
        if self.device_id.is_some() {
            let before = self.profile.ops.len();
            self.append_profile_op("reorder", "order", &cids.join(","))?;
            self.reconcile(subject)?;
            if let Some(conflict) = self.profile.conflicts.first() {
                let detail = conflict.detail.clone();
                let target = conflict.target.clone();
                self.profile.ops.truncate(before);
                self.profile.revision = patch::profile_revision(&self.profile.ops);
                let _ = self.reconcile("system");
                bail!("reorder conflicts on `{target}`: {detail}");
            }
            if let Some(quarantine) = self.quarantined.first() {
                let reason = format!("{} ({})", quarantine.reason, quarantine.name);
                self.profile.ops.truncate(before);
                self.profile.revision = patch::profile_revision(&self.profile.ops);
                let _ = self.reconcile("system");
                bail!("reorder would quarantine a patch: {reason}");
            }
            return Ok(self.profile_status());
        }
        let previous = self.activation.clone();
        self.activation
            .history
            .push(self.activation.enabled.clone());
        if self.activation.history.len() > MAX_HISTORY {
            self.activation.history.remove(0);
        }
        self.activation.enabled = cids;
        self.activation.generation += 1;
        if let Err(error) = self.recompose(subject) {
            self.activation = previous;
            let _ = self.recompose("system");
            return Err(error);
        }
        if let Some(quarantine) = self.quarantined.first() {
            let reason = format!("{} ({})", quarantine.reason, quarantine.name);
            self.activation = previous;
            let _ = self.recompose("system");
            bail!("reorder would quarantine a patch: {reason}");
        }
        self.save_activation()?;
        self.audit(
            subject,
            "patch.reorder",
            &serde_json::json!({
                "enabled": self.activation.enabled,
                "generation": self.activation.generation,
                "effective": self.effective,
            }),
        )?;
        Ok(self.patch_state())
    }

    fn patch_rollback(&mut self, subject: &str) -> Result<serde_json::Value> {
        self.store()?;
        let previous = self
            .activation
            .history
            .pop()
            .context("no activation to roll back")?;
        self.activation.enabled = previous;
        self.activation.generation += 1;
        self.recompose(subject)?;
        self.save_activation()?;
        self.audit(
            subject,
            "patch.rollback",
            &serde_json::json!({
                "enabled": self.activation.enabled,
                "generation": self.activation.generation,
                "effective": self.effective,
                "quarantined": self.quarantined,
            }),
        )?;
        Ok(self.patch_state())
    }

    fn patch_export(&self, cids: Option<Vec<String>>) -> Result<serde_json::Value> {
        let store = PatchStore::new(self.store()?.root.clone());
        let selected = cids.unwrap_or_else(|| self.activation.enabled.clone());
        let mut patches = Vec::new();
        for cid in &selected {
            patches.push(store.load(cid, &self.trusted_keys, self.allow_unsigned)?);
        }
        // Composition order is the activation order (or the caller's list):
        // dependency order must win over the advisory `order` field.
        let base = fs::read_to_string(&self.source)?;
        let rendered = patch::render(
            &base,
            &patches,
            &self.spore_id,
            &self.grants,
            &self.revision,
        )
        .with_context(|| format!("export order {selected:?}"))?;
        let diff = line_diff(&base, &rendered);
        let cids: Vec<String> = patches.iter().map(|patch| patch.cid.clone()).collect();
        Ok(serde_json::json!({
            "cids": cids,
            "base_revision": self.revision,
            "export_effective": patch::sha256_hex(
                format!("{}:{}", self.revision, cids.join(",")).as_bytes()
            ),
            "diff": diff,
            "note": "selective export only: no commit, no merge, base source unchanged",
        }))
    }

    fn patch_list(&self) -> Result<serde_json::Value> {
        let store = PatchStore::new(self.store()?.root.clone());
        let mut patches = Vec::new();
        for cid in store.list()? {
            let entry = store.load(&cid, &self.trusted_keys, self.allow_unsigned);
            let (name, version, verified) = match &entry {
                Ok(patch) => (
                    patch.manifest.name.clone(),
                    patch.manifest.version.clone(),
                    patch.verified,
                ),
                Err(_) => ("?".into(), "?".into(), false),
            };
            patches.push(serde_json::json!({
                "cid": cid,
                "name": name,
                "version": version,
                "verified": verified,
                "enabled": self.activation.enabled.iter().any(|enabled| enabled == &cid),
                "quarantined": self.quarantined.iter().find(|item| &item.cid == &cid),
                "load_error": entry.err().map(|error| brief_error(&format!("{error:#}"))),
            }));
        }
        Ok(serde_json::json!({
            "spore": self.spore_id,
            "enabled": self.activation.enabled,
            "patches": patches,
        }))
    }

    fn patch_inspect(&self, cid: &str) -> Result<serde_json::Value> {
        let store = PatchStore::new(self.store()?.root.clone());
        let stored = store.load(cid, &self.trusted_keys, self.allow_unsigned)?;
        let evidence = fs::read(store.patch_dir(cid).join("evidence.json"))
            .ok()
            .and_then(|bytes| serde_json::from_slice::<serde_json::Value>(&bytes).ok());
        Ok(serde_json::json!({
            "cid": stored.cid,
            "manifest": stored.manifest,
            "payload": stored.payload,
            "verified": stored.verified,
            "enabled": self.activation.enabled.iter().any(|enabled| enabled == cid),
            "quarantined": self.quarantined.iter().find(|item| item.cid == cid),
            "evidence": evidence,
            "dir": store.patch_dir(cid).display().to_string(),
        }))
    }
}

fn form_map(document: &soil_lang::Document) -> HashMap<String, Value> {
    document
        .forms
        .iter()
        .map(|form| (form.id.clone(), form.value.clone()))
        .collect()
}

fn digest(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    format!("{:x}", hasher.finalize())
}

/// Agent-facing errors are one sentence, not one sentence per stack frame. A
/// 96-deep recursion would otherwise return a kilobyte of `in function`.
fn brief_error(message: &str) -> String {
    const HEAD: usize = 600;
    const TAIL: usize = 400;
    if message.len() <= HEAD + TAIL + 64 {
        return message.to_string();
    }
    let mut head = String::new();
    for ch in message.chars() {
        if head.len() + ch.len_utf8() > HEAD {
            break;
        }
        head.push(ch);
    }
    let mut tail = String::new();
    for ch in message.chars().rev() {
        if tail.len() + ch.len_utf8() > TAIL {
            break;
        }
        tail.insert(0, ch);
    }
    format!(
        "{head}…[{} bytes elided]…{tail}",
        message.len() - head.len() - tail.len()
    )
}

fn now_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}

fn write_atomic(path: &Path, bytes: &[u8]) -> Result<()> {
    let dir = path.parent().unwrap_or(Path::new("."));
    fs::create_dir_all(dir).with_context(|| format!("create {}", dir.display()))?;
    let file_name = path
        .file_name()
        .and_then(|name| name.to_str())
        .unwrap_or("image.soil");
    let temporary = dir.join(format!(".{file_name}.tmp.{}", std::process::id()));
    {
        let mut file = fs::File::create(&temporary)
            .with_context(|| format!("create {}", temporary.display()))?;
        file.write_all(bytes)?;
        file.sync_all()?;
    }
    if let Ok(metadata) = fs::metadata(path) {
        let _ = fs::set_permissions(&temporary, metadata.permissions());
    }
    if let Err(error) = fs::rename(&temporary, path) {
        let _ = fs::remove_file(&temporary);
        return Err(error).with_context(|| format!("rename into {}", path.display()));
    }
    if let Ok(dir) = fs::File::open(dir) {
        let _ = dir.sync_all();
    }
    Ok(())
}

/// A line diff with three lines of context. Common prefix and suffix are
/// matched exactly; the middle is replaced wholesale. This is deliberately not
/// a minimal diff — a reviewer sees every changed line, and a small host does
/// not need an LCS table that can be driven to allocate without bound.
fn line_diff(before: &str, after: &str) -> String {
    if before == after {
        return String::new();
    }
    let old: Vec<&str> = before.lines().collect();
    let new: Vec<&str> = after.lines().collect();
    let mut prefix = 0;
    while prefix < old.len() && prefix < new.len() && old[prefix] == new[prefix] {
        prefix += 1;
    }
    let mut suffix = 0;
    while suffix < old.len().saturating_sub(prefix)
        && suffix < new.len().saturating_sub(prefix)
        && old[old.len() - 1 - suffix] == new[new.len() - 1 - suffix]
    {
        suffix += 1;
    }
    let context = 3;
    let old_start = prefix.saturating_sub(context);
    let new_start = prefix.saturating_sub(context);
    let old_end = (old.len() - suffix + context).min(old.len());
    let new_end = (new.len() - suffix + context).min(new.len());
    let mut output = String::new();
    output.push_str(&format!(
        "@@ -{},{} +{},{} @@\n",
        old_start + 1,
        old_end.saturating_sub(old_start),
        new_start + 1,
        new_end.saturating_sub(new_start)
    ));
    for line in &old[old_start..prefix] {
        output.push(' ');
        output.push_str(line);
        output.push('\n');
    }
    for line in &old[prefix..old.len() - suffix] {
        output.push('-');
        output.push_str(line);
        output.push('\n');
    }
    for line in &new[prefix..new.len() - suffix] {
        output.push('+');
        output.push_str(line);
        output.push('\n');
    }
    for line in &old[old.len() - suffix..old_end] {
        output.push(' ');
        output.push_str(line);
        output.push('\n');
    }
    output
}

/// Which repository state the source belongs to, without shelling out. A
/// `.git/HEAD` that names a ref or a raw commit is enough to bind the patch to
/// a review; a detached checkout says exactly which commit.
fn repo_binding(source: &Path) -> Option<serde_json::Value> {
    // A relative `--source` must still bind to the checkout it names; walking
    // relative parents stops at the empty path and would find nothing.
    let canonical = fs::canonicalize(source).unwrap_or_else(|_| source.to_path_buf());
    let mut dir = canonical.parent()?;
    loop {
        let dot_git = dir.join(".git");
        // A worktree has a `.git` file ("gitdir: …"), not a directory. Both
        // shapes must bind; the checkout root is still `dir`.
        let git = if dot_git.is_dir() {
            Some(dot_git)
        } else {
            fs::read_to_string(&dot_git)
                .ok()
                .and_then(|text| {
                    text.strip_prefix("gitdir: ")
                        .map(|path| path.trim().to_string())
                })
                .map(|path| {
                    let path = PathBuf::from(path);
                    if path.is_absolute() {
                        path
                    } else {
                        dir.join(path)
                    }
                })
                .filter(|path| path.is_dir())
        };
        if let Some(git) = git {
            let head = fs::read_to_string(git.join("HEAD")).ok()?;
            let head = head.trim().to_string();
            let commit = head.strip_prefix("ref: ").map(|reference| {
                let direct = git.join(reference);
                if direct.is_file() {
                    fs::read_to_string(direct).ok()
                } else {
                    fs::read_to_string(git.join("commondir"))
                        .ok()
                        .map(|common| {
                            let common = PathBuf::from(common.trim());
                            let common = if common.is_absolute() {
                                common
                            } else {
                                git.join(common)
                            };
                            common.join(reference)
                        })
                        .and_then(|path| fs::read_to_string(path).ok())
                }
                .map(|value| value.trim().to_string())
            });
            return Some(serde_json::json!({
                "root": dir.display().to_string(),
                "head": head,
                "commit": commit.flatten().or_else(|| Some(head.clone())),
            }));
        }
        dir = dir.parent()?;
    }
}

struct Config {
    listen: String,
    instance: String,
    source: PathBuf,
    preludes: Vec<PathBuf>,
    loads: Vec<PathBuf>,
    records_root: Option<PathBuf>,
    vfs_root: Option<PathBuf>,
    book: String,
    audit: Option<PathBuf>,
    receipt_dir: Option<PathBuf>,
    subjects: Vec<(String, Perms, String)>,
    subjects_file: Option<PathBuf>,
    apply_enabled: bool,
    allow_remote_listen: bool,
    allow_repo_write: bool,
    spore_id: Option<String>,
    patch_root: Option<PathBuf>,
    state_dir: Option<PathBuf>,
    trust_keys: Vec<[u8; 32]>,
    allow_unsigned: bool,
    device_id: Option<String>,
    profile_scope: String,
    org_devices: Vec<String>,
    patch_vfs_root: Option<PathBuf>,
    vfs_bin: String,
    limits: Limits,
    listen_set: bool,
}

fn parse_config() -> Result<Config> {
    let mut config = Config {
        listen: "127.0.0.1:0".into(),
        instance: "soil-dev".into(),
        source: PathBuf::new(),
        preludes: Vec::new(),
        loads: Vec::new(),
        records_root: None,
        vfs_root: None,
        book: "soil".into(),
        audit: None,
        receipt_dir: None,
        subjects: Vec::new(),
        subjects_file: None,
        apply_enabled: false,
        allow_remote_listen: false,
        allow_repo_write: false,
        spore_id: None,
        patch_root: None,
        state_dir: None,
        trust_keys: Vec::new(),
        allow_unsigned: false,
        device_id: None,
        profile_scope: "personal".into(),
        org_devices: Vec::new(),
        patch_vfs_root: None,
        vfs_bin: "fungos-vfs".into(),
        limits: Limits::default(),
        listen_set: false,
    };
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        let mut value = |flag: &str| -> Result<String> {
            args.next()
                .ok_or_else(|| anyhow::anyhow!("{flag} needs a value"))
        };
        match arg.as_str() {
            "--listen" => {
                config.listen = value("--listen")?;
                config.listen_set = true;
            }
            "--instance" => config.instance = value("--instance")?,
            "--source" => config.source = PathBuf::from(value("--source")?),
            "--prelude" => config.preludes.push(PathBuf::from(value("--prelude")?)),
            "--load" => config.loads.push(PathBuf::from(value("--load")?)),
            "--records-root" => config.records_root = Some(PathBuf::from(value("--records-root")?)),
            "--vfs-root" => config.vfs_root = Some(PathBuf::from(value("--vfs-root")?)),
            "--book" => config.book = value("--book")?,
            "--audit" => config.audit = Some(PathBuf::from(value("--audit")?)),
            "--receipt-dir" => config.receipt_dir = Some(PathBuf::from(value("--receipt-dir")?)),
            "--subject" => {
                let spec = value("--subject")?;
                let mut parts = spec.splitn(3, ':');
                let name = parts.next().unwrap_or_default();
                let perms = parts.next().unwrap_or_default();
                let token = parts.next().unwrap_or_default();
                if name.is_empty() || token.len() < 16 {
                    bail!("--subject wants NAME:PERMS:TOKEN with a token of 16+ bytes");
                }
                config
                    .subjects
                    .push((name.to_string(), Perms::parse(perms)?, token.to_string()));
            }
            "--subjects-file" => {
                config.subjects_file = Some(PathBuf::from(value("--subjects-file")?))
            }
            "--enable-apply" => config.apply_enabled = true,
            "--allow-remote-listen" => config.allow_remote_listen = true,
            "--allow-repo-write" => config.allow_repo_write = true,
            "--spore-id" => config.spore_id = Some(value("--spore-id")?),
            "--patch-root" => config.patch_root = Some(PathBuf::from(value("--patch-root")?)),
            "--state-dir" => config.state_dir = Some(PathBuf::from(value("--state-dir")?)),
            "--trust-patch-key" => {
                let hex = value("--trust-patch-key")?;
                let bytes = decode_key(&hex).context("--trust-patch-key wants 32 hex bytes")?;
                config.trust_keys.push(bytes);
            }
            "--allow-unsigned-dev" => config.allow_unsigned = true,
            "--device-id" => config.device_id = Some(value("--device-id")?),
            "--profile-scope" => config.profile_scope = value("--profile-scope")?,
            "--org-device" => config.org_devices.push(value("--org-device")?),
            "--patch-vfs-root" => {
                config.patch_vfs_root = Some(PathBuf::from(value("--patch-vfs-root")?))
            }
            "--vfs-bin" => config.vfs_bin = value("--vfs-bin")?,
            "--steps" => config.limits.steps = value("--steps")?.parse()?,
            "--apply-steps" => config.limits.apply_steps = value("--apply-steps")?.parse()?,
            "--depth" => config.limits.depth = value("--depth")?.parse()?,
            "--timeout-ms" => {
                config.limits.timeout =
                    Duration::from_millis(value("--timeout-ms")?.parse::<u64>()?)
            }
            "--max-source-bytes" => {
                config.limits.source_bytes = value("--max-source-bytes")?.parse()?
            }
            "-h" | "--help" => {
                println!(
                    "usage: soil-dev-mcp --source FILE [--instance NAME] [--listen ADDR]\n\
                     \x20 [--prelude FILE]... [--load FILE]... [--records-root DIR] [--vfs-root DIR]\n\
                     \x20 [--book NAME] [--subject NAME:PERMS:TOKEN]... [--subjects-file FILE]\n\
                     \x20 [--enable-apply] [--allow-remote-listen] [--allow-repo-write]\n\
                     \x20 [--spore-id ID --patch-root DIR [--state-dir DIR]\n\
                     \x20  [--trust-patch-key HEX]... [--allow-unsigned-dev]\n\
                     \x20  [--device-id ID] [--profile-scope personal|org] [--org-device ID]...\n\
                     \x20  [--patch-vfs-root DIR] [--vfs-bin PATH]]\n\
                     \x20 [--steps N] [--apply-steps N] [--depth N] [--timeout-ms N]\n\
                     \x20 [--max-source-bytes N] [--audit FILE] [--receipt-dir DIR]\n\
                     \n\
                     PERMS is a comma list of read,eval,stage,apply. With no --subject a\n\
                     read+eval token is generated and printed once to stdout. --enable-apply\n\
                     is a second lock: no token can apply without it."
                );
                std::process::exit(0);
            }
            other => bail!("unknown argument `{other}` (try --help)"),
        }
    }
    if config.source.as_os_str().is_empty() {
        bail!("--source is required: the image is file-backed");
    }
    if !config.allow_remote_listen {
        let address: std::net::SocketAddr = config
            .listen
            .parse()
            .with_context(|| format!("parse --listen `{}`", config.listen))?;
        if !address.ip().is_loopback() {
            bail!(
                "--listen {} is not loopback; a dev image is not a public service. Pass \
                 --allow-remote-listen only if a tunnel is the deliberate boundary.",
                config.listen
            );
        }
    }
    if !config.source.is_file() {
        bail!("--source {} does not exist", config.source.display());
    }
    if let Some(path) = &config.subjects_file {
        let entries = read_subjects_file(path)?;
        config.subjects.extend(entries);
    }
    if config.subjects.is_empty() {
        let token = generated_token();
        println!("soil-dev-mcp: generated token for subject `local` (read,eval): {token}");
        config
            .subjects
            .push(("local".into(), Perms::parse("read,eval")?, token));
    }
    Ok(config)
}

/// Read `{"subjects":[{"name":"reader","perms":["read"],"token":"..."}]}` from a
/// private file. The file must be 0600: a token handed to the process through
/// `argv` is visible in `ps`, which is why this path exists.
fn read_subjects_file(path: &Path) -> Result<Vec<(String, Perms, String)>> {
    let metadata =
        fs::metadata(path).with_context(|| format!("stat subjects file {}", path.display()))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = metadata.permissions().mode() & 0o777;
        if mode & 0o077 != 0 {
            bail!(
                "subjects file {} is {:o}; it must be private (0600)",
                path.display(),
                mode
            );
        }
    }
    #[cfg(not(unix))]
    {
        let _ = &metadata;
        bail!("--subjects-file needs POSIX permissions; this host cannot verify privacy");
    }
    let bytes = fs::read(path).with_context(|| format!("read {}", path.display()))?;
    let value: serde_json::Value = serde_json::from_slice(&bytes)?;
    let entries = value
        .get("subjects")
        .and_then(|value| value.as_array())
        .context("subjects file wants a `subjects` array")?;
    let mut subjects = Vec::new();
    for entry in entries {
        let name = entry
            .get("name")
            .and_then(|value| value.as_str())
            .context("subject wants a name")?;
        let token = entry
            .get("token")
            .and_then(|value| value.as_str())
            .context("subject wants a token")?;
        if token.len() < 16 {
            bail!("subject `{name}` token is shorter than 16 bytes");
        }
        let perms = entry
            .get("perms")
            .and_then(|value| value.as_array())
            .context("subject wants a perms array")?;
        let perms = perms
            .iter()
            .filter_map(|value| value.as_str())
            .collect::<Vec<_>>()
            .join(",");
        subjects.push((name.to_string(), Perms::parse(&perms)?, token.to_string()));
    }
    Ok(subjects)
}

fn generated_token() -> String {
    // Not a secret manager: a loopback dev token with 128 bits from the OS.
    let mut bytes = [0u8; 16];
    if fs::File::open("/dev/urandom")
        .and_then(|mut file| file.read_exact(&mut bytes))
        .is_err()
    {
        let seed = now_ms() as u128 ^ (std::process::id() as u128) << 64;
        bytes = seed.to_le_bytes();
    }
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

fn host_for(config: &Config) -> (Box<dyn Host>, Vec<String>) {
    match (&config.vfs_root, &config.records_root) {
        (Some(vfs), Some(records)) => match NativeHost::open(vfs, records, &config.book) {
            Ok(host) => (
                Box::new(host),
                vec![
                    "soil:vfs".into(),
                    "soil:vfs-mut".into(),
                    "soil:records".into(),
                    "soil:time".into(),
                ],
            ),
            Err(error) => {
                eprintln!("soil-dev-mcp: native host refused: {error:#}");
                (Box::new(FakeHost::new().deny_all()), vec![])
            }
        },
        (None, Some(records)) => match SoilRecordsHost::open(records, &config.book) {
            Ok(records_host) => (
                Box::new(HostChain::new(vec![
                    Box::new(FakeHost::new().deny_all()),
                    Box::new(records_host),
                    Box::new(SystemTimeHost),
                ])),
                vec!["soil:records".into(), "soil:time".into()],
            ),
            Err(error) => {
                eprintln!("soil-dev-mcp: records refused: {error:#}");
                (Box::new(FakeHost::new().deny_all()), vec![])
            }
        },
        (None, None) => (Box::new(FakeHost::new().deny_all()), vec![]),
        (Some(_), None) => {
            eprintln!("soil-dev-mcp: --vfs-root needs --records-root; opening a pure image");
            (Box::new(FakeHost::new().deny_all()), vec![])
        }
    }
}

struct ServerState {
    /// One image, one evaluator. Requests are serialised by the accept loop, so
    /// the image needs no lock and cannot interleave two patches. The CAS on
    /// `revision` still guards a client that stages, waits, and applies later.
    instance: Instance,
    /// Digest of the bearer token, never the token: a table dump cannot be
    /// replayed, and an audit record has nothing to leak.
    tokens: HashMap<String, Subject>,
    receipts: ReceiptStore,
    start: Instant,
}

fn main() -> Result<()> {
    let config = parse_config()?;
    let (host, grants) = host_for(&config);
    let audit = config.audit.clone().unwrap_or_else(|| {
        config
            .source
            .parent()
            .unwrap_or(Path::new("."))
            .join("soil-dev-audit.jsonl")
    });
    let mut tokens = HashMap::new();
    for (name, perms, token) in &config.subjects {
        tokens.insert(
            digest(token.as_bytes()),
            Subject {
                name: name.clone(),
                perms: *perms,
            },
        );
    }
    if config.device_id.is_some() && config.patch_root.is_none() {
        bail!("--device-id needs --patch-root: a profile activates installed patches");
    }
    if config.profile_scope == "org" && config.org_devices.is_empty() {
        bail!("--profile-scope org needs at least one --org-device (the ACL)");
    }
    if config.patch_root.is_some() && config.spore_id.is_none() {
        bail!("--patch-root needs --spore-id: a patch is bound to its target Spore");
    }
    let spore_id = config
        .spore_id
        .clone()
        .unwrap_or_else(|| "dev.unnamed".to_string());
    let store = config
        .patch_root
        .as_ref()
        .map(|root| PatchStore::new(root.clone()));
    let state_path = config
        .state_dir
        .clone()
        .unwrap_or_else(|| {
            config
                .patch_root
                .clone()
                .unwrap_or_else(|| {
                    config
                        .source
                        .parent()
                        .unwrap_or(Path::new("."))
                        .to_path_buf()
                })
                .join("instances")
        })
        .join(format!("{}.json", config.instance));
    let state_root = state_path.parent().unwrap_or(Path::new(".")).to_path_buf();
    let receipt_dir = config
        .receipt_dir
        .clone()
        .unwrap_or_else(|| state_root.join("receipts"));
    let receipts = ReceiptStore::open(receipt_dir, config.instance.clone())?;
    let instance = Instance::open(
        config.instance.clone(),
        config.source.clone(),
        host,
        &config.preludes,
        &config.loads,
        audit,
        grants,
        config.limits,
        config.apply_enabled,
        config.allow_repo_write,
        spore_id,
        store,
        state_path,
        config.trust_keys.clone(),
        config.allow_unsigned,
        config.device_id.clone(),
        config.profile_scope.clone(),
        config.org_devices.clone(),
        config.patch_vfs_root.clone(),
        config.vfs_bin.clone(),
        state_root,
    )?;
    let mut state = ServerState {
        instance,
        tokens,
        receipts,
        start: Instant::now(),
    };

    let listener =
        TcpListener::bind(&config.listen).with_context(|| format!("bind {}", config.listen))?;
    let address = listener.local_addr()?;
    // tiny_http wants its own listener; hand it the bound socket so `:0` works.
    let server = tiny_http::Server::from_listener(listener, None)
        .map_err(|error| anyhow::anyhow!("{error}"))?;
    println!("soil-dev-mcp: http://{address}/mcp");
    let _ = std::io::stdout().flush();

    // Serialised on purpose: one image, one patch at a time. A bounded eval
    // returns in at most its wall-clock ceiling checked at step granularity.
    for request in server.incoming_requests() {
        if let Err(error) = handle(request, &mut state) {
            eprintln!("soil-dev-mcp: {error:#}");
        }
    }
    Ok(())
}

fn handle(mut request: tiny_http::Request, state: &mut ServerState) -> Result<()> {
    if request.url() == "/healthz" {
        let instance = &state.instance;
        let body = serde_json::json!({
            "ok": true,
            "instance": instance.name,
            "revision": instance.revision,
            "generation": instance.generation,
            "uptime_ms": state.start.elapsed().as_millis() as u64,
        });
        return respond_json(request, 200, &body);
    }
    if request.method().as_str() != "POST" || request.url() != "/mcp" {
        return respond(request, 404, &[], b"not found\n");
    }
    let subject = match authorized(&request, state) {
        Some(subject) => subject,
        None => return respond(request, 401, &[], b"unauthorized\n"),
    };
    let mut body = Vec::new();
    request
        .as_reader()
        .take(MAX_REQUEST_BYTES)
        .read_to_end(&mut body)?;
    let request_json: serde_json::Value =
        serde_json::from_slice(&body).context("parse MCP JSON")?;
    let id = request_json
        .get("id")
        .cloned()
        .unwrap_or(serde_json::Value::Null);
    let method = request_json
        .get("method")
        .and_then(serde_json::Value::as_str)
        .unwrap_or_default();
    match method {
        "initialize" => respond_json(
            request,
            200,
            &serde_json::json!({
                "jsonrpc": "2.0",
                "id": id,
                "result": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "soil-dev-mcp", "version": env!("CARGO_PKG_VERSION")}
                }
            }),
        ),
        "notifications/initialized" => respond(request, 204, &[], b""),
        "tools/list" => respond_json(
            request,
            200,
            &serde_json::json!({
                "jsonrpc": "2.0",
                "id": id,
                "result": {"tools": tool_specs()}
            }),
        ),
        "tools/call" => {
            let params = request_json
                .get("params")
                .cloned()
                .unwrap_or(serde_json::Value::Null);
            let name = params
                .get("name")
                .and_then(serde_json::Value::as_str)
                .unwrap_or_default();
            let arguments = params
                .get("arguments")
                .cloned()
                .unwrap_or(serde_json::json!({}));
            let outcome = call_tool(state, &subject, name, &arguments);
            let (body, is_error) = match outcome {
                Ok(value) => (value, false),
                Err(error) => (
                    serde_json::json!({"ok": false, "error": format!("{error:#}")}),
                    true,
                ),
            };
            let media = if is_error {
                Vec::new()
            } else {
                media_blocks(&body)
            };
            let body = bound_media(&body);
            let mut text = serde_json::to_string_pretty(&body)?;
            if text.len() > MAX_OUTPUT_BYTES {
                text.truncate(MAX_OUTPUT_BYTES);
                text.push_str("\n[soil-dev-mcp: output truncated]\n");
            }
            let mut content = vec![serde_json::json!({"type": "text", "text": text})];
            content.extend(media);
            respond_json(
                request,
                200,
                &serde_json::json!({
                    "jsonrpc": "2.0",
                    "id": id,
                    "result": {
                        "content": content,
                        "structuredContent": body,
                        "isError": is_error
                    }
                }),
            )
        }
        _ => respond_json(
            request,
            200,
            &serde_json::json!({
                "jsonrpc": "2.0",
                "id": id,
                "error": {"code": -32601, "message": format!("unknown method: {method}")}
            }),
        ),
    }
}

/// Keep one inline representation bounded. A VFS chunk is identified by the
/// existing `:content-id` + `:media-type` + `:data` fields; large or non-image
/// chunks keep their identity but lose the inline byte array.
fn bound_media(value: &serde_json::Value) -> serde_json::Value {
    match value {
        serde_json::Value::Array(items) => {
            serde_json::Value::Array(items.iter().map(bound_media).collect())
        }
        serde_json::Value::Object(object) => {
            if let Some(bytes) = chunk_bytes(value) {
                let mime = object
                    .get("media-type")
                    .and_then(serde_json::Value::as_str)
                    .unwrap_or_default();
                let inline =
                    bytes.len() <= MAX_INLINE_MEDIA_BYTES && (image_mime(mime) || text_mime(mime));
                let mut object = object.clone();
                object.remove("data");
                object.insert("inline".into(), serde_json::Value::Bool(inline));
                if !inline && let Some(uri) = resource_uri(value) {
                    object.insert(
                        "resource".into(),
                        serde_json::json!({
                            "uri": uri,
                            "mimeType": mime,
                        }),
                    );
                }
                return serde_json::Value::Object(object);
            }
            serde_json::Value::Object(
                object
                    .iter()
                    .map(|(key, value)| (key.clone(), bound_media(value)))
                    .collect(),
            )
        }
        _ => value.clone(),
    }
}

/// Project existing Soil VFS chunk values into MCP's native content blocks.
/// This adds no second storage API: the bytes came from `soil:vfs/read`.
fn media_blocks(value: &serde_json::Value) -> Vec<serde_json::Value> {
    let mut blocks = Vec::new();
    let mut resources = 0usize;
    collect_media(value, &mut blocks, &mut resources);
    blocks.truncate(MAX_MEDIA_BLOCKS);
    blocks
}

fn collect_media(
    value: &serde_json::Value,
    blocks: &mut Vec<serde_json::Value>,
    resources: &mut usize,
) {
    if blocks.len() >= MAX_MEDIA_BLOCKS {
        return;
    }
    if let Some(bytes) = chunk_bytes(value) {
        let mime = value
            .get("media-type")
            .and_then(serde_json::Value::as_str)
            .unwrap_or_default();
        let path = value
            .get("path")
            .and_then(serde_json::Value::as_str)
            .unwrap_or("soil-vfs");
        if image_mime(mime) && bytes.len() <= MAX_INLINE_MEDIA_BYTES {
            blocks.push(serde_json::json!({
                "type": "image",
                "data": BASE64.encode(&bytes),
                "mimeType": mime,
            }));
            return;
        }
        if text_mime(mime) && bytes.len() <= MAX_INLINE_MEDIA_BYTES {
            if let Ok(text) = std::str::from_utf8(&bytes) {
                blocks.push(serde_json::json!({"type": "text", "text": text}));
                return;
            }
        }
        if *resources < MAX_RESOURCE_LINKS
            && let Some(uri) = resource_uri(value)
        {
            *resources += 1;
            blocks.push(serde_json::json!({
                "type": "resource_link",
                "uri": uri,
                "name": path,
                "mimeType": mime,
            }));
        }
        return;
    }
    match value {
        serde_json::Value::Array(items) => {
            for item in items {
                collect_media(item, blocks, resources);
            }
        }
        serde_json::Value::Object(object) => {
            for item in object.values() {
                collect_media(item, blocks, resources);
            }
        }
        _ => {}
    }
}

fn chunk_bytes(value: &serde_json::Value) -> Option<Vec<u8>> {
    let object = value.as_object()?;
    let content_id = object.get("content-id")?.as_str()?;
    if content_id.is_empty() {
        return None;
    }
    let data = object.get("data")?.as_array()?;
    let mut bytes = Vec::with_capacity(data.len());
    for item in data {
        bytes.push(u8::try_from(item.as_u64()?).ok()?);
    }
    Some(bytes)
}

fn resource_uri(value: &serde_json::Value) -> Option<String> {
    let id = value.get("content-id")?.as_str()?;
    if id.is_empty()
        || !id
            .chars()
            .all(|ch| ch.is_ascii_alphanumeric() || matches!(ch, '-' | '_' | '.' | ':'))
    {
        return None;
    }
    Some(format!("soil-vfs://{id}"))
}

fn image_mime(mime: &str) -> bool {
    matches!(
        mime,
        "image/png" | "image/jpeg" | "image/gif" | "image/webp"
    )
}

fn text_mime(mime: &str) -> bool {
    mime.starts_with("text/")
        || matches!(
            mime,
            "application/json" | "application/ld+json" | "application/soil" | "application/x-soil"
        )
}

#[cfg(test)]
mod media_projection_tests {
    use super::*;

    fn chunk(mime: &str, bytes: &[u8]) -> serde_json::Value {
        serde_json::json!({
            "path": "demo/frame.png",
            "media-type": mime,
            "content-id": "blake3:e0ab2b2dfa4f5c31bf43bd7e533f0bf066d0a6cbbb7fbc51645909a772dfb3b2",
            "offset": 0,
            "data": bytes,
            "eof": true,
        })
    }

    #[test]
    fn png_chunk_becomes_native_image_content() {
        let body = serde_json::json!({"value": chunk("image/png", &[0x89, b'P', b'N', b'G'])});
        let blocks = media_blocks(&body);
        assert_eq!(blocks.len(), 1);
        assert_eq!(blocks[0]["type"], "image");
        assert_eq!(blocks[0]["mimeType"], "image/png");
        assert_eq!(blocks[0]["data"], BASE64.encode([0x89, b'P', b'N', b'G']));
    }

    #[test]
    fn text_stays_text_and_binary_gets_a_resource_link() {
        let text = serde_json::json!({"value": chunk("text/plain", b"hello")});
        let text_blocks = media_blocks(&text);
        assert_eq!(text_blocks.len(), 1);
        assert_eq!(text_blocks[0]["type"], "text");
        assert_eq!(text_blocks[0]["text"], "hello");
        assert!(bound_media(&text)["value"].get("data").is_none());

        let binary = serde_json::json!({"value": chunk("application/pdf", b"%PDF")});
        let bounded = bound_media(&binary);
        assert!(bounded["value"].get("data").is_none());
        assert_eq!(bounded["value"]["inline"], false);
        let blocks = media_blocks(&binary);
        assert_eq!(blocks.len(), 1);
        assert_eq!(blocks[0]["type"], "resource_link");
        assert_eq!(
            blocks[0]["uri"],
            "soil-vfs://blake3:e0ab2b2dfa4f5c31bf43bd7e533f0bf066d0a6cbbb7fbc51645909a772dfb3b2"
        );
        assert_eq!(blocks[0]["mimeType"], "application/pdf");
    }

    #[test]
    fn multiple_chunks_produce_multiple_blocks() {
        let body = serde_json::json!({"value": [
            chunk("image/png", &[1]),
            chunk("image/png", &[2]),
            chunk("application/octet-stream", &[3]),
        ]});
        let blocks = media_blocks(&body);
        assert_eq!(blocks.len(), 3);
        assert_eq!(blocks[0]["type"], "image");
        assert_eq!(blocks[1]["type"], "image");
        assert_eq!(blocks[2]["type"], "resource_link");
    }
}

fn call_tool(
    state: &mut ServerState,
    subject: &Subject,
    name: &str,
    arguments: &serde_json::Value,
) -> Result<serde_json::Value> {
    if matches!(name, "soil_dispatch" | "soil_receipt") {
        return receipt_tool(state, subject, name, arguments);
    }
    let instance = &mut state.instance;
    match name {
        "soil_dev_inspect" => {
            require(subject, "read")?;
            Ok(instance.inspect())
        }
        "soil_dev_eval" => {
            require(subject, "eval")?;
            let source = string_arg(arguments, "source")?;
            instance.eval(source, &subject.name)
        }
        "soil_dev_stage" => {
            require(subject, "stage")?;
            let content = string_arg(arguments, "content")?;
            let base = arguments
                .get("base_revision")
                .and_then(|value| value.as_str());
            instance.stage(content, base, &subject.name)
        }
        "soil_dev_apply" => {
            require(subject, "apply")?;
            if !instance.apply_enabled {
                bail!("apply is disabled for this process; start it with --enable-apply");
            }
            let candidate = arguments
                .get("candidate_revision")
                .and_then(|value| value.as_str());
            instance.apply(candidate, &subject.name)
        }
        "soil_dev_rollback" => {
            require(subject, "apply")?;
            if !instance.apply_enabled {
                bail!("apply is disabled for this process; start it with --enable-apply");
            }
            instance.rollback(&subject.name)
        }
        "soil_dev_export" => {
            require(subject, "read")?;
            Ok(instance.export())
        }
        "soil_symbols" => {
            require(subject, "read")?;
            Ok(instance.symbols())
        }
        "soil_patch_list" => {
            require(subject, "read")?;
            instance.patch_list()
        }
        "soil_patch_inspect" => {
            require(subject, "read")?;
            let cid = string_arg(arguments, "cid")?;
            instance.patch_inspect(cid)
        }
        "soil_patch_profile" => {
            require(subject, "read")?;
            Ok(instance.profile_status())
        }
        "soil_patch_profile_export" => {
            require(subject, "patch")?;
            instance.profile_export(&subject.name)
        }
        "soil_patch_profile_import" => {
            require(subject, "patch")?;
            let profile = arguments.get("profile").context("`profile` is required")?;
            let expected = arguments
                .get("expect_revision")
                .and_then(|value| value.as_str());
            instance.profile_import(profile, expected, &subject.name)
        }
        "soil_patch_override" => {
            require(subject, "patch")?;
            let cid = string_arg(arguments, "cid")?;
            let enabled = arguments
                .get("enabled")
                .and_then(|value| value.as_bool())
                .context("`enabled` must be a boolean")?;
            instance.set_override(cid, enabled, &subject.name)
        }
        "soil_patch_reconcile" => {
            require(subject, "patch")?;
            instance.reconcile(&subject.name)
        }
        "soil_patch_install" => {
            require(subject, "patch")?;
            let manifest = arguments
                .get("manifest")
                .context("`manifest` is required")?;
            let payload = arguments.get("payload").context("`payload` is required")?;
            instance.patch_install(manifest, payload, &subject.name)
        }
        "soil_patch_test" => {
            require(subject, "patch")?;
            let cid = string_arg(arguments, "cid")?;
            instance.patch_test(cid, &subject.name)
        }
        "soil_patch_enable" => {
            require(subject, "patch")?;
            let cid = string_arg(arguments, "cid")?;
            let expected = arguments
                .get("expect_generation")
                .and_then(|value| value.as_u64());
            if let Some(revision) = arguments
                .get("expect_revision")
                .and_then(|value| value.as_str())
                && revision != instance.profile.revision
            {
                bail!(
                    "stale profile: expected revision {revision}, this device is at {}",
                    instance.profile.revision
                );
            }
            instance.patch_enable(cid, expected, &subject.name)
        }
        "soil_patch_disable" => {
            require(subject, "patch")?;
            let cid = string_arg(arguments, "cid")?;
            let expected = arguments
                .get("expect_generation")
                .and_then(|value| value.as_u64());
            if let Some(revision) = arguments
                .get("expect_revision")
                .and_then(|value| value.as_str())
                && revision != instance.profile.revision
            {
                bail!(
                    "stale profile: expected revision {revision}, this device is at {}",
                    instance.profile.revision
                );
            }
            instance.patch_disable(cid, expected, &subject.name)
        }
        "soil_patch_reorder" => {
            require(subject, "patch")?;
            let cids = arguments
                .get("cids")
                .and_then(|value| value.as_array())
                .context("`cids` must be an array")?
                .iter()
                .map(|value| value.as_str().map(str::to_string))
                .collect::<Option<Vec<_>>>()
                .context("`cids` must contain strings")?;
            let expected = arguments
                .get("expect_generation")
                .and_then(|value| value.as_u64());
            if let Some(revision) = arguments
                .get("expect_revision")
                .and_then(|value| value.as_str())
                && revision != instance.profile.revision
            {
                bail!(
                    "stale profile: expected revision {revision}, this device is at {}",
                    instance.profile.revision
                );
            }
            instance.patch_reorder(cids, expected, &subject.name)
        }
        "soil_patch_rollback" => {
            require(subject, "patch")?;
            instance.patch_rollback(&subject.name)
        }
        "soil_patch_export" => {
            require(subject, "read")?;
            let cids = arguments
                .get("cids")
                .and_then(|value| value.as_array())
                .map(|items| {
                    items
                        .iter()
                        .filter_map(|value| value.as_str().map(str::to_string))
                        .collect::<Vec<_>>()
                })
                .filter(|cids| !cids.is_empty());
            instance.patch_export(cids)
        }
        other => bail!("unknown tool: {other}"),
    }
}

/// Durable idempotent dispatch over the closed eval vocabulary.
///
/// The key is the authority: a completed call is replayed from its receipt; an
/// intent with no terminal receipt is never re-executed. The call actually
/// executed is `Instance::eval`, which is bounded and has no host effect unless
/// the image itself was opened with Records/VFS grants.
fn receipt_tool(
    state: &mut ServerState,
    subject: &Subject,
    name: &str,
    arguments: &serde_json::Value,
) -> Result<serde_json::Value> {
    match name {
        "soil_receipt" => {
            require(subject, "read")?;
            let key = idempotency_key(arguments)?;
            let record = state.receipts.load(&key)?;
            Ok(state.receipts.view(&key, record))
        }
        "soil_dispatch" => {
            require(subject, "eval")?;
            let key = idempotency_key(arguments)?;
            let source = string_arg(arguments, "source")?;
            if source.len() > state.instance.limits.source_bytes {
                bail!(
                    "source is {} bytes, over the {} byte limit",
                    source.len(),
                    state.instance.limits.source_bytes
                );
            }
            if let Some(record) = state.receipts.load(&key)? {
                let view = state.receipts.view(&key, Some(record));
                return Ok(serde_json::json!({
                    "idempotency_key": key,
                    "replayed": true,
                    "executed": false,
                    "result": view,
                }));
            }
            let now = now_ms();
            let intent = serde_json::json!({
                "subject": subject.name,
                "at_ms": now,
                "instance": state.instance.name,
                "revision": state.instance.revision,
                "source_bytes": source.len(),
                "source_digest": digest(source.as_bytes()),
                "op": "eval",
            });
            let accepted = serde_json::json!({
                "step": "accepted",
                "at_ms": now,
                "source": "intent",
                "subject": subject.name,
            });
            let record = state
                .receipts
                .record(&key, intent.clone(), None, vec![accepted.clone()]);
            state.receipts.save(&key, &record)?;

            let outcome = state.instance.eval(source, &subject.name);
            let finished = now_ms();
            let (receipt, terminal) = match &outcome {
                Ok(value) => (
                    serde_json::json!({
                        "status": "completed",
                        "at_ms": finished,
                        "revision": state.instance.revision,
                        "generation": state.instance.generation,
                        "value": value,
                    }),
                    serde_json::json!({
                        "step": "completed",
                        "at_ms": finished,
                        "source": "receipt",
                    }),
                ),
                Err(error) => (
                    serde_json::json!({
                        "status": "failed",
                        "at_ms": finished,
                        "revision": state.instance.revision,
                        "error": format!("{error:#}"),
                    }),
                    serde_json::json!({
                        "step": "failed",
                        "at_ms": finished,
                        "source": "receipt",
                        "error": format!("{error:#}"),
                    }),
                ),
            };
            let record = state.receipts.record(
                &key,
                intent,
                Some(receipt.clone()),
                vec![accepted, terminal],
            );
            state.receipts.save(&key, &record)?;
            match outcome {
                Ok(value) => Ok(serde_json::json!({
                    "idempotency_key": key,
                    "replayed": false,
                    "executed": true,
                    "state": "completed",
                    "receipt": receipt,
                    "value": value,
                })),
                Err(error) => Err(error),
            }
        }
        other => bail!("unknown receipt tool `{other}`"),
    }
}

fn idempotency_key(arguments: &serde_json::Value) -> Result<String> {
    let key = string_arg(arguments, "idempotency_key")?;
    if key.is_empty() || key.len() > 256 || key.chars().any(char::is_control) {
        bail!("`idempotency_key` must be 1..=256 printable bytes");
    }
    Ok(key.to_string())
}

fn require(subject: &Subject, permission: &str) -> Result<()> {
    let allowed = match permission {
        "read" => subject.perms.read,
        "eval" => subject.perms.eval,
        "stage" => subject.perms.stage,
        "apply" => subject.perms.apply,
        "patch" => subject.perms.patch,
        _ => false,
    };
    if !allowed {
        bail!(
            "subject `{}` has {:?} but `{permission}` is not among them",
            subject.name,
            subject.perms.names()
        );
    }
    Ok(())
}

fn string_arg<'a>(arguments: &'a serde_json::Value, name: &str) -> Result<&'a str> {
    arguments
        .get(name)
        .and_then(|value| value.as_str())
        .ok_or_else(|| anyhow::anyhow!("`{name}` is required and must be a string"))
}

fn tool_specs() -> Vec<serde_json::Value> {
    vec![
        serde_json::json!({
            "name": "soil_dispatch",
            "description": "Run one bounded Soil evaluation as a durable, idempotent dispatch. The idempotency key is written as an intent before evaluation and a terminal receipt after it. Repeating the key never re-executes: a completed call returns its stored result, and an intent that outlived its process is reported as uncertain. Requires eval. Host effects (if the image was opened with Records/VFS grants) are not rolled back.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "idempotency_key": {"type": "string", "description": "Caller-owned stable key, 1..=256 printable bytes."},
                    "source": {"type": "string", "description": "One or more Soil forms."}
                },
                "required": ["idempotency_key", "source"]
            }
        }),
        serde_json::json!({
            "name": "soil_receipt",
            "description": "Reconcile one durable dispatch from its intent/receipt journal. Distinguishes completed, failed, pending-in-this-process, uncertain-after-restart, and unknown without inventing a step. Requires read. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "idempotency_key": {"type": "string"}
                },
                "required": ["idempotency_key"]
            }
        }),
        serde_json::json!({
            "name": "soil_dev_inspect",
            "description": "Report the live Soil image: instance, source revision, generation, loaded functions, granted capability interfaces, staged candidate, and limits. Requires the read permission. Read-only.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        serde_json::json!({
            "name": "soil_dev_eval",
            "description": "Evaluate Soil source in the live image under a step budget, wall-clock ceiling, recursion depth limit, and output cap. Definitions installed by the source persist in the image. Requires the eval permission. No file is written.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "source": {"type": "string", "description": "One or more Soil forms."}
                },
                "required": ["source"]
            }
        }),
        serde_json::json!({
            "name": "soil_dev_stage",
            "description": "Parse a candidate full source and stage it against the current revision (or an explicit base_revision). Returns the candidate digest and a line diff. Writes nothing. Requires the stage permission.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "Full candidate source."},
                    "base_revision": {"type": "string", "description": "CAS guard; must equal the current revision."}
                },
                "required": ["content"]
            }
        }),
        serde_json::json!({
            "name": "soil_dev_apply",
            "description": "Apply the staged candidate with compare-and-swap: the staged base must still be the live revision. Evaluates only changed forms after checkpointing the function table; a failure restores the checkpoint and writes nothing. Writes the source atomically on success and records an audit entry. Requires the apply permission and --enable-apply.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "candidate_revision": {"type": "string", "description": "Optional digest of the staged candidate."}
                }
            }
        }),
        serde_json::json!({
            "name": "soil_dev_rollback",
            "description": "Restore the previous applied revision, re-evaluate it, and write it atomically. Requires the apply permission and --enable-apply.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        serde_json::json!({
            "name": "soil_dev_export",
            "description": "Export the reproducible patch: current revision, staged diff, optional spore.toml digest, and repository HEAD/commit when the source lives in a git checkout. Requires the read permission. Read-only.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        serde_json::json!({
            "name": "soil_symbols",
            "description": "Return the fingerprint of every definition in the live (composed) image. A patch's replace/wrap operations bind to these fingerprints. Requires read. Read-only.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        serde_json::json!({
            "name": "soil_patch_list",
            "description": "List installed durable patches: content id, name, version, signature status, whether each is enabled in this instance, and any quarantine diagnostic. Requires read. Read-only.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        serde_json::json!({
            "name": "soil_patch_inspect",
            "description": "Show one patch manifest, payload operations, verification status, activation, quarantine, and recorded test evidence. Requires read. Read-only.",
            "inputSchema": {
                "type": "object",
                "properties": {"cid": {"type": "string"}},
                "required": ["cid"]
            }
        }),
        serde_json::json!({
            "name": "soil_patch_install",
            "description": "Verify and store an immutable, content-addressed patch (manifest + payload). Checks target Spore, capability ceiling, signature against trusted keys, payload hash, and runs the manifest's own tests before storing evidence. Install does not enable. Requires patch.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "manifest": {"type": "object", "description": "Signed soil.patch manifest."},
                    "payload": {"type": "object", "description": "{\"ops\": [...]} add/replace/wrap operations."}
                },
                "required": ["manifest", "payload"]
            }
        }),
        serde_json::json!({
            "name": "soil_patch_test",
            "description": "Re-run a patch's declared tests in a disposable composition of base + enabled + this patch, then restore the live image. Requires patch.",
            "inputSchema": {
                "type": "object",
                "properties": {"cid": {"type": "string"}},
                "required": ["cid"]
            }
        }),
        serde_json::json!({
            "name": "soil_patch_enable",
            "description": "Append a patch to this instance's ordered activation and recompose base + enabled patches from scratch. Refuses (and reverts) when the patch would be quarantined: wrong Spore, capability escalation, missing dependency, conflict, base revision change, fingerprint mismatch, or untrusted signature. Requires patch.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "cid": {"type": "string"},
                    "expect_generation": {"type": "integer", "description": "CAS guard on the activation generation."}
                },
                "required": ["cid"]
            }
        }),
        serde_json::json!({
            "name": "soil_patch_disable",
            "description": "Remove a patch from the ordered activation and recompose from the base. The payload stays installed. Requires patch.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "cid": {"type": "string"},
                    "expect_generation": {"type": "integer"}
                },
                "required": ["cid"]
            }
        }),
        serde_json::json!({
            "name": "soil_patch_reorder",
            "description": "Set the ordered activation to a permutation of the enabled set and recompose. Refuses (and reverts) if the new order would quarantine a patch. Requires patch.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "cids": {"type": "array", "items": {"type": "string"}},
                    "expect_generation": {"type": "integer"}
                },
                "required": ["cids"]
            }
        }),
        serde_json::json!({
            "name": "soil_patch_rollback",
            "description": "Restore the previous activation order and recompose. Requires patch.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        serde_json::json!({
            "name": "soil_patch_profile",
            "description": "Show the replicable activation profile: scope, ACL, revision, operations, conflicts, desired order, applied order, quarantine, device-local overrides, and sync/offline status. Requires read. Read-only.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        serde_json::json!({
            "name": "soil_patch_profile_export",
            "description": "Return this device's signed-payload activation profile for replication (VFS/Unibus/peer). Device-local overrides are excluded. Records the exported revision for offline status. Requires patch.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        serde_json::json!({
            "name": "soil_patch_profile_import",
            "description": "Merge a peer activation profile: set-union of operations by id, CAS on this device's revision, org ACL enforcement, deterministic conflict surfacing. Reconciles desired state with local signature/fingerprint/grant checks. Requires patch.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "profile": {"type": "object"},
                    "expect_revision": {"type": "string"}
                },
                "required": ["profile"]
            }
        }),
        serde_json::json!({
            "name": "soil_patch_override",
            "description": "Set a device-local activation override for one patch. Overrides are never exported or synced. Requires patch.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "cid": {"type": "string"},
                    "enabled": {"type": "boolean"}
                },
                "required": ["cid", "enabled"]
            }
        }),
        serde_json::json!({
            "name": "soil_patch_reconcile",
            "description": "Re-run local reconciliation: desired profile plus overrides, signature/fingerprint/grant/dependency checks, composition, quarantine diagnostics. Requires patch.",
            "inputSchema": {"type": "object", "properties": {}}
        }),
        serde_json::json!({
            "name": "soil_patch_export",
            "description": "Render base + selected patches (default: enabled order) into a reviewable unified diff without touching the base file, committing, or merging. Dependencies must be included in the selection. Requires read.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "cids": {"type": "array", "items": {"type": "string"}}
                }
            }
        }),
    ]
}

fn authorized(request: &tiny_http::Request, state: &ServerState) -> Option<Subject> {
    let token = request
        .headers()
        .iter()
        .find(|header| header.field.equiv("authorization"))
        .and_then(|header| header.value.as_str().strip_prefix("Bearer "))?;
    state
        .tokens
        .get(&digest(token.as_bytes()))
        .map(|subject| Subject {
            name: subject.name.clone(),
            perms: subject.perms,
        })
}

fn respond_json(request: tiny_http::Request, status: u16, value: &serde_json::Value) -> Result<()> {
    let body = serde_json::to_vec(value)?;
    respond(
        request,
        status,
        &[tiny_http::Header::from_bytes("content-type", "application/json").unwrap()],
        &body,
    )
}

fn respond(
    request: tiny_http::Request,
    status: u16,
    headers: &[tiny_http::Header],
    body: &[u8],
) -> Result<()> {
    let mut response = tiny_http::Response::from_data(body.to_vec())
        .with_status_code(tiny_http::StatusCode(status));
    for header in headers {
        response.add_header(header.clone());
    }
    request.respond(response)?;
    Ok(())
}

#[cfg(test)]
mod receipt_store_tests {
    use super::*;

    fn fixture(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "soil-dev-receipts-{name}-{}-{}",
            std::process::id(),
            now_ms()
        ));
        let _ = fs::remove_dir_all(&dir);
        dir
    }

    #[test]
    fn unknown_is_not_a_fabricated_step() {
        let dir = fixture("unknown");
        let store = ReceiptStore::open(dir.clone(), "fixture".into()).unwrap();
        let view = store.view("missing", store.load("missing").unwrap());
        assert_eq!(view["state"], "unknown");
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn intent_is_pending_in_process_and_uncertain_after_restart() {
        let dir = fixture("restart");
        let store = ReceiptStore::open(dir.clone(), "fixture".into()).unwrap();
        let intent = serde_json::json!({"subject": "tester", "op": "eval"});
        let record = store.record("key-1", intent.clone(), None, vec![]);
        store.save("key-1", &record).unwrap();
        let view = store.view("key-1", store.load("key-1").unwrap());
        assert_eq!(view["state"], "pending");
        assert_eq!(view["same_process"], true);

        // A new process (new boot id) over the same durable directory: the
        // intent is not authority to execute again.
        let restarted = ReceiptStore::open(dir.clone(), "fixture".into()).unwrap();
        let view = restarted.view("key-1", restarted.load("key-1").unwrap());
        assert_eq!(view["state"], "uncertain");
        assert_eq!(view["same_process"], false);
        assert_eq!(view["receipt"], serde_json::Value::Null);
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn completed_and_failed_receipts_are_terminal() {
        let dir = fixture("terminal");
        let store = ReceiptStore::open(dir.clone(), "fixture".into()).unwrap();
        let intent = serde_json::json!({"subject": "tester"});
        let completed = store.record(
            "ok",
            intent.clone(),
            Some(serde_json::json!({"status": "completed", "value": 42})),
            vec![serde_json::json!({"step": "completed"})],
        );
        store.save("ok", &completed).unwrap();
        assert_eq!(
            store.view("ok", store.load("ok").unwrap())["state"],
            "completed"
        );

        let failed = store.record(
            "bad",
            intent,
            Some(serde_json::json!({"status": "failed", "error": "denied"})),
            vec![serde_json::json!({"step": "failed"})],
        );
        store.save("bad", &failed).unwrap();
        assert_eq!(
            store.view("bad", store.load("bad").unwrap())["state"],
            "failed"
        );
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn a_record_is_bound_to_its_key() {
        let dir = fixture("binding");
        let store = ReceiptStore::open(dir.clone(), "fixture".into()).unwrap();
        let record = store.record("key-a", serde_json::json!({}), None, vec![]);
        store.save("key-a", &record).unwrap();
        // Copying the file to another key path must be refused, not read as a
        // receipt for the wrong call.
        let wrong = store.path("key-b");
        fs::copy(store.path("key-a"), &wrong).unwrap();
        assert!(store.load("key-b").is_err());
        let _ = fs::remove_dir_all(dir);
    }
}
