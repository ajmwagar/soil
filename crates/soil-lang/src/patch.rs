// SPDX-License-Identifier: MIT OR Apache-2.0
//! Durable, content-addressed Soil patch artifacts.
//!
//! A patch is a signed manifest plus a payload of symbol operations. The payload
//! is immutable and content-addressed; the *activation* of a patch per instance
//! is separate state (Loam owns that in production). Composition is
//! `base + ordered enabled patches`, rebuilt from the base every time, so
//! disabling a patch is a subtraction by reconstruction rather than a reverse
//! edit over live state.
//!
//! What the current `soil-lang` runtime can do, and therefore what a patch may
//! say:
//!
//! - `add` a function that does not exist;
//! - `replace` a function whose fingerprint matches;
//! - `wrap` a function: rename it to `<symbol>__wrapped` and define `<symbol>`
//!   as the wrapper (one wrap per symbol; a chain needs a `replace`).
//!
//! There are no UI or event hooks in this runtime: the Canvas/Lua surface lives
//! in `soil-spore`/`soil-canvas`, not in this interpreter. A manifest that names
//! a hook operation is rejected rather than silently ignored. A real hot
//! *component* swap is also absent; the honest seam is `Runtime::reset_functions`
//! + ordered replay, which is a staged reload, not an atomic Wasmtime switch.
//!
//! Patch semantics are deliberately conservative: a base revision change or a
//! symbol fingerprint mismatch quarantines the patch with a diagnostic. Nothing
//! is rebased silently and the base source is never rewritten by composition.

use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, bail};
use ed25519_dalek::{Signature, VerifyingKey};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::Runtime;
use crate::sexp::{Value, parse_document};

pub const PATCH_SCHEMA: u32 = 1;
pub const PATCH_KIND: &str = "soil.patch";

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Author {
    /// SSO subject that authored the patch. Recorded, not inferred.
    pub subject: String,
    /// Ed25519 public key as lowercase hex.
    #[serde(default)]
    pub key: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Requires {
    /// Soil engine constraint, e.g. ">=0.1".
    #[serde(default = "any_engine")]
    pub engine: String,
    /// ABI interfaces the patch relies on. Checked against the target's grants.
    #[serde(default)]
    pub abi: Vec<String>,
    /// Exact base source revision the patch was authored against, or "*" to
    /// rely only on per-symbol fingerprints.
    #[serde(default = "any_base")]
    pub base: String,
}

fn any_engine() -> String {
    ">=0.1".into()
}
fn any_base() -> String {
    "*".into()
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PatchTest {
    pub name: String,
    /// Forms evaluated in a disposable composition of base + dependencies + this
    /// patch.
    pub source: String,
    /// Expected rendered value of `source`, e.g. `42` or `(:ok #t)`.
    pub expect: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SignatureBlock {
    pub alg: String,
    pub key: String,
    pub sig: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Manifest {
    pub schema: u32,
    pub kind: String,
    pub spore: String,
    pub name: String,
    pub version: String,
    pub author: Author,
    pub requires: Requires,
    /// Capability interfaces the patch needs. Never broader than the target.
    #[serde(default)]
    pub grants: Vec<String>,
    #[serde(default)]
    pub depends: Vec<String>,
    #[serde(default)]
    pub conflicts: Vec<String>,
    /// Advisory sort key for exports; activation order is authoritative at run
    /// time.
    #[serde(default)]
    pub order: i64,
    /// Content id of the payload.
    pub payload: String,
    #[serde(default)]
    pub tests: Vec<PatchTest>,
    #[serde(default)]
    pub cid: String,
    #[serde(default)]
    pub signature: Option<SignatureBlock>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Payload {
    pub ops: Vec<Op>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Op {
    Add {
        symbol: String,
        source: String,
    },
    Replace {
        symbol: String,
        fingerprint: String,
        source: String,
    },
    Wrap {
        symbol: String,
        fingerprint: String,
        source: String,
    },
}

impl Op {
    pub fn symbol(&self) -> &str {
        match self {
            Op::Add { symbol, .. } | Op::Replace { symbol, .. } | Op::Wrap { symbol, .. } => symbol,
        }
    }
    pub fn fingerprint(&self) -> Option<&str> {
        match self {
            Op::Replace { fingerprint, .. } | Op::Wrap { fingerprint, .. } => Some(fingerprint),
            Op::Add { .. } => None,
        }
    }
    pub fn source(&self) -> &str {
        match self {
            Op::Add { source, .. } | Op::Replace { source, .. } | Op::Wrap { source, .. } => source,
        }
    }
}

/// A patch loaded from the store, with the verification outcome recorded.
#[derive(Clone, Debug)]
pub struct StoredPatch {
    pub cid: String,
    pub manifest: Manifest,
    pub payload: Payload,
    pub verified: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Quarantine {
    pub cid: String,
    pub name: String,
    pub reason: String,
}

#[derive(Clone, Debug)]
pub struct ComposeReport {
    pub applied: Vec<String>,
    pub quarantined: Vec<Quarantine>,
    pub effective: String,
    pub functions: Vec<String>,
    pub forms: HashMap<String, Value>,
}

fn canonical_value(value: &serde_json::Value) -> serde_json::Value {
    match value {
        serde_json::Value::Object(map) => {
            let sorted: BTreeMap<String, serde_json::Value> = map
                .iter()
                .map(|(key, value)| (key.clone(), canonical_value(value)))
                .collect();
            serde_json::Value::Object(sorted.into_iter().collect())
        }
        serde_json::Value::Array(items) => {
            serde_json::Value::Array(items.iter().map(canonical_value).collect())
        }
        other => other.clone(),
    }
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    format!("{:x}", hasher.finalize())
}

/// Content id of any JSON value, independent of key order.
pub fn cid_of_value(value: &serde_json::Value) -> Result<String> {
    Ok(sha256_hex(&serde_json::to_vec(&canonical_value(value))?))
}

pub fn payload_cid(payload: &Payload) -> Result<String> {
    cid_of_value(&serde_json::to_value(payload)?)
}

/// The manifest without `cid` and `signature`: what the cid and the signature
/// cover.
pub fn manifest_body(manifest: &Manifest) -> Result<serde_json::Value> {
    let mut value = serde_json::to_value(manifest)?;
    if let Some(object) = value.as_object_mut() {
        object.remove("cid");
        object.remove("signature");
    }
    Ok(canonical_value(&value))
}

pub fn manifest_cid(manifest: &Manifest) -> Result<String> {
    cid_of_value(&manifest_body(manifest)?)
}

/// Verify the manifest's own content id and, when present, its Ed25519
/// signature against an explicit trust set. `Ok(false)` means "structurally
/// valid but unsigned"; the caller decides whether unsigned dev mode permits it.
pub fn verify_manifest(manifest: &Manifest, trusted: &[[u8; 32]]) -> Result<bool> {
    if manifest.schema != PATCH_SCHEMA {
        bail!(
            "unsupported patch schema {} (want {})",
            manifest.schema,
            PATCH_SCHEMA
        );
    }
    if manifest.kind != PATCH_KIND {
        bail!(
            "manifest kind is `{}`, want `{}`",
            manifest.kind,
            PATCH_KIND
        );
    }
    let cid = manifest_cid(manifest)?;
    if manifest.cid != cid {
        bail!(
            "manifest content id is {} but its body hashes to {cid}",
            manifest.cid
        );
    }
    let Some(signature) = &manifest.signature else {
        return Ok(false);
    };
    if signature.alg != "ed25519" {
        bail!("unsupported signature algorithm `{}`", signature.alg);
    }
    if signature.key != manifest.author.key || signature.key.is_empty() {
        bail!("signature key does not match author key");
    }
    let key = decode_hex::<32>(&signature.key).context("author key is not 32 hex bytes")?;
    if !trusted.contains(&key) {
        bail!("patch signed by an untrusted key {}", signature.key);
    }
    let verifier = VerifyingKey::from_bytes(&key).context("author key is not an Ed25519 key")?;
    let sig = decode_hex::<64>(&signature.sig).context("signature is not 64 hex bytes")?;
    let signature = Signature::from_bytes(&sig);
    verifier
        .verify_strict(&serde_json::to_vec(&manifest_body(manifest)?)?, &signature)
        .context("patch signature does not verify")?;
    Ok(true)
}

fn decode_hex<const N: usize>(text: &str) -> Result<[u8; N]> {
    if text.len() != N * 2 {
        bail!("hex value has {} nibbles, want {}", text.len(), N * 2);
    }
    let mut bytes = [0u8; N];
    for (index, byte) in bytes.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&text[index * 2..index * 2 + 2], 16)
            .context("hex value contains a non-hex digit")?;
    }
    Ok(bytes)
}

/// A content-addressed patch store. Layout:
///
/// ```text
/// <root>/patches/<cid>/manifest.json
/// <root>/patches/<cid>/payload.json
/// ```
///
/// Payloads and manifests are written once. Reinstalling the same cid verifies
/// the bytes already present instead of rewriting them.
#[derive(Clone, Debug)]
pub struct PatchStore {
    pub root: PathBuf,
}

impl PatchStore {
    pub fn new(root: impl Into<PathBuf>) -> Self {
        Self { root: root.into() }
    }

    pub fn patch_dir(&self, cid: &str) -> PathBuf {
        self.root.join("patches").join(cid)
    }

    pub fn install(
        &self,
        manifest: &Manifest,
        payload: &Payload,
        trusted: &[[u8; 32]],
        allow_unsigned: bool,
    ) -> Result<StoredPatch> {
        let verified = verify_manifest(manifest, trusted)?;
        if !verified && !allow_unsigned {
            bail!(
                "patch `{}` is unsigned; pass --allow-unsigned-dev only for a disposable dev image",
                manifest.name
            );
        }
        let payload_bytes = serde_json::to_vec(&canonical_value(&serde_json::to_value(payload)?))?;
        if payload_cid(payload)? != manifest.payload {
            bail!(
                "manifest payload {} does not match the supplied payload {}",
                manifest.payload,
                payload_cid(payload)?
            );
        }
        let manifest_bytes =
            serde_json::to_vec_pretty(&canonical_value(&serde_json::to_value(manifest)?))?;
        let dir = self.patch_dir(&manifest.cid);
        fs::create_dir_all(&dir).with_context(|| format!("create {}", dir.display()))?;
        verify_or_write(&dir.join("payload.json"), &payload_bytes)?;
        verify_or_write(&dir.join("manifest.json"), &manifest_bytes)?;
        Ok(StoredPatch {
            cid: manifest.cid.clone(),
            manifest: manifest.clone(),
            payload: payload.clone(),
            verified,
        })
    }

    pub fn load(
        &self,
        cid: &str,
        trusted: &[[u8; 32]],
        allow_unsigned: bool,
    ) -> Result<StoredPatch> {
        let dir = self.patch_dir(cid);
        let manifest_bytes = fs::read(dir.join("manifest.json"))
            .with_context(|| format!("read {cid}: manifest is not installed"))?;
        let payload_bytes = fs::read(dir.join("payload.json"))
            .with_context(|| format!("read {cid}: payload is missing"))?;
        let manifest: Manifest = serde_json::from_slice(&manifest_bytes)
            .with_context(|| format!("parse {cid} manifest"))?;
        let payload: Payload = serde_json::from_slice(&payload_bytes)
            .with_context(|| format!("parse {cid} payload"))?;
        if manifest.cid != cid || manifest_cid(&manifest)? != cid {
            bail!("patch {cid} on disk does not hash to its own id");
        }
        if payload_cid(&payload)? != manifest.payload {
            bail!("patch {cid} payload does not hash to the manifest's payload id");
        }
        let verified = verify_manifest(&manifest, trusted)?;
        if !verified && !allow_unsigned {
            bail!("patch {cid} is unsigned and this host is not in unsigned dev mode");
        }
        Ok(StoredPatch {
            cid: manifest.cid.clone(),
            manifest,
            payload,
            verified,
        })
    }

    pub fn list(&self) -> Result<Vec<String>> {
        let dir = self.root.join("patches");
        let mut cids = Vec::new();
        if !dir.is_dir() {
            return Ok(cids);
        }
        for entry in fs::read_dir(&dir)? {
            let entry = entry?;
            if entry.file_type()?.is_dir()
                && let Some(name) = entry.file_name().to_str()
            {
                cids.push(name.to_string());
            }
        }
        cids.sort();
        Ok(cids)
    }
}

fn verify_or_write(path: &Path, bytes: &[u8]) -> Result<()> {
    if path.is_file() {
        let existing = fs::read(path)?;
        if existing != bytes {
            bail!(
                "{} exists with different bytes; a content-addressed patch is immutable",
                path.display()
            );
        }
        return Ok(());
    }
    let temporary = path.with_extension("tmp");
    fs::write(&temporary, bytes)?;
    fs::rename(&temporary, path)?;
    Ok(())
}

pub fn symbol_of(form: &Value) -> Option<String> {
    let list = form.as_list()?;
    if list.first().and_then(Value::as_symbol) == Some("defun") {
        list.get(1).and_then(Value::as_symbol).map(str::to_string)
    } else {
        None
    }
}

/// Stable fingerprint of a definition: the interpreted form rendered
/// canonically, so whitespace and comment edits do not invalidate a patch while
/// a changed body does.
pub fn fingerprint(form: &Value) -> String {
    sha256_hex(format!("{form}").as_bytes())
}

pub fn form_map(source: &str) -> Result<HashMap<String, Value>> {
    let document = parse_document(source)?;
    let mut forms = HashMap::new();
    for form in document.forms {
        if let Some(symbol) = symbol_of(&form.value) {
            forms.insert(symbol, form.value);
        }
    }
    Ok(forms)
}

/// Compose `base + patches` into `runtime` from scratch.
///
/// Every patch is checked before it runs: target Spore, capability ceiling,
/// declared dependencies and conflicts, base revision, signature trust, and the
/// fingerprint of every symbol it touches. A failure quarantines that patch with
/// a diagnostic and composition continues deterministically; it is never
/// silently rebased or partially applied.
pub fn compose(
    runtime: &mut Runtime,
    base_source: &str,
    base_revision: &str,
    patches: &[StoredPatch],
    spore: &str,
    grants: &[String],
    steps: u64,
    depth: usize,
) -> Result<ComposeReport> {
    runtime.reset_functions();
    apply_source(runtime, base_source, steps, depth)?;
    let mut forms = form_map(base_source)?;
    let mut applied: Vec<String> = Vec::new();
    let mut quarantined = Vec::new();

    for patch in patches {
        let checkpoint = runtime.snapshot_functions();
        let forms_before = forms.clone();
        let manifest = &patch.manifest;
        let verdict = check_patch(patch, spore, grants, base_revision, &applied, &forms);
        let result = match verdict {
            Ok(()) => {
                let mut failure = None;
                for op in &patch.payload.ops {
                    if let Err(error) = apply_op(runtime, op, &mut forms, steps, depth) {
                        failure = Some(format!("{} `{}`: {error:#}", op_name(op), op.symbol()));
                        break;
                    }
                }
                match failure {
                    None => Ok(()),
                    Some(reason) => Err(reason),
                }
            }
            Err(reason) => Err(reason),
        };
        match result {
            Ok(()) => applied.push(patch.cid.clone()),
            Err(reason) => {
                runtime.restore_functions(checkpoint);
                forms = forms_before;
                quarantined.push(Quarantine {
                    cid: patch.cid.clone(),
                    name: manifest.name.clone(),
                    reason,
                });
            }
        }
    }

    let effective = sha256_hex(format!("{base_revision}:{}", applied.join(",")).as_bytes());
    Ok(ComposeReport {
        applied,
        quarantined,
        effective,
        functions: runtime.function_names(),
        forms,
    })
}

fn op_name(op: &Op) -> &'static str {
    match op {
        Op::Add { .. } => "add",
        Op::Replace { .. } => "replace",
        Op::Wrap { .. } => "wrap",
    }
}

fn check_patch(
    patch: &StoredPatch,
    spore: &str,
    grants: &[String],
    base_revision: &str,
    applied: &[String],
    forms: &HashMap<String, Value>,
) -> std::result::Result<(), String> {
    let manifest = &patch.manifest;
    if !patch.verified {
        return Err("unsigned patch on a host that requires signatures".into());
    }
    if manifest.spore != spore {
        return Err(format!(
            "targets Spore `{}`, this image is `{spore}`",
            manifest.spore
        ));
    }
    for grant in &manifest.grants {
        if !grants.iter().any(|granted| granted == grant) {
            return Err(format!(
                "asks for `{grant}`, which the target was not granted"
            ));
        }
    }
    if manifest.requires.base != "*" && manifest.requires.base != base_revision {
        return Err(format!(
            "authored against base {}; this image is at {base_revision}",
            manifest.requires.base
        ));
    }
    for dependency in &manifest.depends {
        if !applied.iter().any(|cid| cid == dependency) {
            return Err(format!(
                "missing dependency {dependency} (install and enable it first)"
            ));
        }
    }
    for conflict in &manifest.conflicts {
        if applied.iter().any(|cid| cid == conflict) {
            return Err(format!("conflicts with enabled patch {conflict}"));
        }
    }
    for op in &patch.payload.ops {
        match op {
            Op::Add { symbol, .. } => {
                if forms.contains_key(symbol) {
                    return Err(format!("`{symbol}` already exists; add cannot replace it"));
                }
            }
            Op::Replace {
                symbol,
                fingerprint: expected,
                ..
            }
            | Op::Wrap {
                symbol,
                fingerprint: expected,
                ..
            } => {
                let Some(current) = forms.get(symbol) else {
                    return Err(format!("`{symbol}` is not defined in this image"));
                };
                let actual = fingerprint(current);
                if &actual != expected {
                    return Err(format!(
                        "`{symbol}` changed: expected fingerprint {expected}, found {actual}"
                    ));
                }
            }
        }
    }
    Ok(())
}

fn apply_op(
    runtime: &mut Runtime,
    op: &Op,
    forms: &mut HashMap<String, Value>,
    steps: u64,
    depth: usize,
) -> Result<()> {
    match op {
        Op::Add { symbol, source } => {
            runtime_load(runtime, source, steps, depth)?;
            if !runtime.has_function(symbol) {
                bail!("source did not define `{symbol}`");
            }
            forms.insert(symbol.clone(), define_of(source, symbol)?);
        }
        Op::Replace { symbol, source, .. } => {
            runtime_load(runtime, source, steps, depth)?;
            if !runtime.has_function(symbol) {
                bail!("source did not define `{symbol}`");
            }
            forms.insert(symbol.clone(), define_of(source, symbol)?);
        }
        Op::Wrap { symbol, source, .. } => {
            let private = format!("{symbol}__wrapped");
            runtime.rename_function(symbol, &private)?;
            let original = forms
                .remove(symbol)
                .ok_or_else(|| anyhow::anyhow!("`{symbol}` disappeared during compose"))?;
            forms.insert(private.clone(), original);
            runtime_load(runtime, source, steps, depth)?;
            if !runtime.has_function(symbol) {
                bail!("wrapper source did not define `{symbol}`");
            }
            forms.insert(symbol.clone(), define_of(source, symbol)?);
        }
    }
    Ok(())
}

fn define_of(source: &str, symbol: &str) -> Result<Value> {
    let document = parse_document(source)?;
    for form in document.forms {
        if symbol_of(&form.value).as_deref() == Some(symbol) {
            return Ok(form.value);
        }
    }
    bail!("source does not define `{symbol}`")
}

fn apply_source(runtime: &mut Runtime, source: &str, steps: u64, depth: usize) -> Result<()> {
    runtime.set_budget(steps, depth, None);
    let result = runtime.load(source);
    runtime.clear_budget();
    result.map(|_| ())
}

fn runtime_load(runtime: &mut Runtime, source: &str, steps: u64, depth: usize) -> Result<()> {
    apply_source(runtime, source, steps, depth)
}

/// Render the source that `base + selected patches` would produce, without
/// touching the base file. Used for Git export: the diff is a review artifact,
/// never a commit or a merge.
pub fn render(
    base_source: &str,
    patches: &[StoredPatch],
    spore: &str,
    grants: &[String],
    base_revision: &str,
) -> Result<String> {
    let mut text = base_source.to_string();
    let mut forms = form_map(&text)?;
    let mut applied: Vec<String> = Vec::new();
    for patch in patches {
        check_patch(patch, spore, grants, base_revision, &applied, &forms)
            .map_err(|reason| anyhow::anyhow!("cannot export {}: {reason}", patch.manifest.name))?;
        for op in &patch.payload.ops {
            let (symbol, expected_fp) = (op.symbol(), op.fingerprint());
            if let Some(expected) = expected_fp {
                let actual = fingerprint(
                    forms
                        .get(symbol)
                        .ok_or_else(|| anyhow::anyhow!("`{symbol}` is not defined"))?,
                );
                if actual != expected {
                    bail!("`{symbol}` fingerprint changed during export");
                }
            }
            text = match op {
                Op::Add { source, .. } => {
                    if !text.ends_with('\n') {
                        text.push('\n');
                    }
                    text.push_str("\n");
                    text.push_str(source.trim_end());
                    text.push('\n');
                    text
                }
                Op::Replace { symbol, source, .. } => {
                    replace_form(&text, symbol, source.trim_end())?
                }
                Op::Wrap { symbol, source, .. } => {
                    let renamed = rename_form(&text, symbol, &format!("{symbol}__wrapped"))?;
                    let mut renamed = renamed;
                    if !renamed.ends_with('\n') {
                        renamed.push('\n');
                    }
                    renamed.push('\n');
                    renamed.push_str(source.trim_end());
                    renamed.push('\n');
                    renamed
                }
            };
            forms = form_map(&text)?;
        }
        applied.push(patch.cid.clone());
    }
    Ok(text)
}

fn find_span(text: &str, symbol: &str) -> Result<(usize, usize, Value)> {
    let document = parse_document(text)?;
    for form in document.forms {
        if symbol_of(&form.value).as_deref() == Some(symbol) {
            return Ok((form.span.start, form.span.end, form.value));
        }
    }
    bail!("`{symbol}` is not defined")
}

fn replace_form(text: &str, symbol: &str, source: &str) -> Result<String> {
    let (start, end, _) = find_span(text, symbol)?;
    let mut next = String::with_capacity(text.len() + source.len());
    next.push_str(&text[..start]);
    next.push_str(source);
    next.push_str(&text[end..]);
    Ok(next)
}

fn rename_form(text: &str, symbol: &str, renamed: &str) -> Result<String> {
    let (start, end, _) = find_span(text, symbol)?;
    let form = &text[start..end];
    let needle = format!("(defun {symbol}");
    let Some(offset) = form.find(&needle) else {
        bail!("cannot rename `{symbol}`: the definition is not a `defun` head");
    };
    let mut next = String::with_capacity(text.len() + renamed.len());
    next.push_str(&text[..start + offset]);
    next.push_str(&format!("(defun {renamed}"));
    next.push_str(&form[offset + needle.len()..]);
    next.push_str(&text[end..]);
    Ok(next)
}

// ---- activation profiles -------------------------------------------------
//
// The payload is immutable; activation is a versioned, replicable desired-state
// log. Operations are merged as a set (idempotent), applied deterministically by
// `(lamport, actor, id)`, and concurrent contradictory intents on one target are
// surfaced as a conflict instead of being resolved last-writer-wins. A `disable`
// is a tombstone in that log: it outlives the session and keeps winning over
// older enables, so a merge cannot resurrect a tweak that was turned off.

pub const PROFILE_SCHEMA: u32 = 1;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct ProfileOp {
    /// Content id of the operation; merge is set-union by this id.
    pub id: String,
    /// Device that authored the operation.
    pub actor: String,
    /// Causal counter. Ties between different intents on one target conflict.
    pub lamport: u64,
    /// `enable`, `disable`, or `reorder`.
    pub kind: String,
    /// Patch cid, or `order` for a reorder.
    pub target: String,
    /// Empty for enable/disable; comma-separated cids for reorder.
    #[serde(default)]
    pub payload: String,
    #[serde(default)]
    pub at_ms: u64,
}

impl ProfileOp {
    pub fn new(
        actor: &str,
        lamport: u64,
        kind: &str,
        target: &str,
        payload: &str,
        at_ms: u64,
    ) -> Self {
        let id = sha256_hex(
            format!("{actor}\u{1f}{lamport}\u{1f}{kind}\u{1f}{target}\u{1f}{payload}").as_bytes(),
        );
        Self {
            id,
            actor: actor.to_string(),
            lamport,
            kind: kind.to_string(),
            target: target.to_string(),
            payload: payload.to_string(),
            at_ms,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct ProfileConflict {
    pub target: String,
    pub a: String,
    pub b: String,
    pub detail: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Profile {
    pub schema: u32,
    pub spore: String,
    /// `personal` (enrolled devices of one person) or `org` (explicit ACL).
    pub scope: String,
    /// Device ids allowed to contribute when `scope` is `org`.
    #[serde(default)]
    pub acl: Vec<String>,
    /// Device this copy was authored/exported from.
    pub device: String,
    /// Digest of the sorted operation ids; the compare-and-swap value.
    pub revision: String,
    pub ops: Vec<ProfileOp>,
    /// Recomputed on merge; persisted for diagnostics only.
    #[serde(default)]
    pub conflicts: Vec<ProfileConflict>,
}

impl Profile {
    pub fn empty(spore: &str, device: &str, scope: &str, acl: Vec<String>) -> Self {
        Self {
            schema: PROFILE_SCHEMA,
            spore: spore.to_string(),
            scope: scope.to_string(),
            acl,
            device: device.to_string(),
            revision: profile_revision(&[]),
            ops: Vec::new(),
            conflicts: Vec::new(),
        }
    }

    pub fn next_lamport(&self) -> u64 {
        self.ops.iter().map(|op| op.lamport).max().unwrap_or(0) + 1
    }
}

pub fn profile_revision(ops: &[ProfileOp]) -> String {
    let mut ids: Vec<&str> = ops.iter().map(|op| op.id.as_str()).collect();
    ids.sort_unstable();
    ids.dedup();
    sha256_hex(ids.join(",").as_bytes())
}

/// Merge two profiles. Same schema and Spore only; operations are a set keyed by
/// id, so importing the same profile twice is a no-op. The caller enforces the
/// org ACL and the CAS expectation; this function is pure and deterministic.
pub fn merge_profiles(local: &Profile, remote: &Profile, device: &str) -> Result<Profile> {
    if local.schema != PROFILE_SCHEMA || remote.schema != PROFILE_SCHEMA {
        bail!("unsupported activation profile schema");
    }
    if local.spore != remote.spore {
        bail!(
            "profile targets Spore `{}`, this instance is `{}`",
            remote.spore,
            local.spore
        );
    }
    let scope = if local.scope == "org" || remote.scope == "org" {
        "org"
    } else {
        "personal"
    };
    let mut acl = local.acl.clone();
    for device_id in &remote.acl {
        if !acl.contains(device_id) {
            acl.push(device_id.clone());
        }
    }
    acl.sort();
    acl.dedup();
    let mut ops = local.ops.clone();
    for op in &remote.ops {
        match ops.iter().find(|existing| existing.id == op.id) {
            Some(existing) if existing != op => {
                bail!(
                    "operation {} has different content in the two profiles",
                    op.id
                )
            }
            Some(_) => {}
            None => ops.push(op.clone()),
        }
    }
    ops.sort_by(|left, right| {
        left.lamport
            .cmp(&right.lamport)
            .then_with(|| left.actor.cmp(&right.actor))
            .then_with(|| left.id.cmp(&right.id))
    });
    ops.dedup_by(|left, right| left.id == right.id);
    let conflicts = profile_conflicts(&ops);
    Ok(Profile {
        schema: PROFILE_SCHEMA,
        spore: local.spore.clone(),
        scope: scope.to_string(),
        acl,
        device: device.to_string(),
        revision: profile_revision(&ops),
        ops,
        conflicts,
    })
}

/// Targets with two or more maximum-lamport operations that disagree. Those
/// targets are left at their previous applied state until a later operation
/// resolves them; the conflict is reported, never guessed away.
pub fn profile_conflicts(ops: &[ProfileOp]) -> Vec<ProfileConflict> {
    let mut targets: BTreeMap<String, Vec<&ProfileOp>> = BTreeMap::new();
    for op in ops {
        targets.entry(op.target.clone()).or_default().push(op);
    }
    let mut conflicts = Vec::new();
    for (target, entries) in targets {
        let Some(max) = entries.iter().map(|op| op.lamport).max() else {
            continue;
        };
        let top: Vec<&&ProfileOp> = entries.iter().filter(|op| op.lamport == max).collect();
        if top.len() < 2 {
            continue;
        }
        let first = top[0];
        for other in &top[1..] {
            if first.kind != other.kind || first.payload != other.payload {
                conflicts.push(ProfileConflict {
                    target: target.clone(),
                    a: first.id.clone(),
                    b: other.id.clone(),
                    detail: format!(
                        "{} from {} and {} from {} are concurrent and disagree",
                        first.kind, first.actor, other.kind, other.actor
                    ),
                });
            }
        }
    }
    conflicts
}

/// Desired enabled order after deterministic merge. Targets with a conflict are
/// skipped entirely, so a conflict cannot half-apply.
pub fn desired_state(profile: &Profile) -> (Vec<String>, Vec<ProfileConflict>) {
    let conflicts = profile_conflicts(&profile.ops);
    let conflicted: Vec<&str> = conflicts.iter().map(|item| item.target.as_str()).collect();
    let mut winners: BTreeMap<String, &ProfileOp> = BTreeMap::new();
    for op in &profile.ops {
        if conflicted.contains(&op.target.as_str()) {
            continue;
        }
        let replace = winners
            .get(&op.target)
            .map(|current| {
                (op.lamport, op.actor.as_str(), op.id.as_str())
                    > (current.lamport, current.actor.as_str(), current.id.as_str())
            })
            .unwrap_or(true);
        if replace {
            winners.insert(op.target.clone(), op);
        }
    }
    let mut order: Vec<(&ProfileOp,)> = winners.values().map(|op| (*op,)).collect();
    order.sort_by(|left, right| {
        (left.0.lamport, left.0.actor.as_str(), left.0.id.as_str()).cmp(&(
            right.0.lamport,
            right.0.actor.as_str(),
            right.0.id.as_str(),
        ))
    });
    let mut enabled: Vec<String> = Vec::new();
    for (op,) in order {
        match op.kind.as_str() {
            "enable" => {
                if !enabled.contains(&op.target) {
                    enabled.push(op.target.clone());
                }
            }
            "disable" => enabled.retain(|cid| cid != &op.target),
            "reorder" => {
                let requested: Vec<String> = op
                    .payload
                    .split(',')
                    .filter(|cid| !cid.is_empty())
                    .map(str::to_string)
                    .collect();
                // A reorder may only permute the enabled set; new or missing
                // patches are a separate enable/disable operation.
                if requested.len() == enabled.len()
                    && requested.iter().all(|cid| enabled.contains(cid))
                {
                    enabled = requested;
                }
            }
            _ => {}
        }
    }
    (enabled, conflicts)
}
