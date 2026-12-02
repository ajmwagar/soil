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

use std::collections::HashMap;
use std::fs;
use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use anyhow::{Context, Result, bail};
use sha2::{Digest, Sha256};
use soil_lang::sexp::{Value, parse_document};
use soil_lang::{FakeHost, Host, HostChain, NativeHost, Runtime, SoilRecordsHost, SystemTimeHost};

const MAX_REQUEST_BYTES: u64 = 4 * 1024 * 1024;
const MAX_OUTPUT_BYTES: usize = 1024 * 1024;
const MAX_SOURCE_BYTES: usize = 256 * 1024;
const MAX_HISTORY: usize = 8;

#[derive(Clone, Copy, Default, Debug)]
struct Perms {
    read: bool,
    eval: bool,
    stage: bool,
    apply: bool,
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
                other => bail!("unknown permission `{other}` (read, eval, stage, apply)"),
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
        names
    }
}

struct Subject {
    name: String,
    perms: Perms,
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
    ) -> Result<Self> {
        let mut instance = Self {
            name,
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
        instance.audit(
            "system",
            "open",
            &serde_json::json!({
                "revision": instance.revision.clone(),
                "source": source.display().to_string(),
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
                .and_then(|text| text.strip_prefix("gitdir: ").map(|path| path.trim().to_string()))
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
    subjects: Vec<(String, Perms, String)>,
    subjects_file: Option<PathBuf>,
    apply_enabled: bool,
    allow_remote_listen: bool,
    allow_repo_write: bool,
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
        subjects: Vec::new(),
        subjects_file: None,
        apply_enabled: false,
        allow_remote_listen: false,
        allow_repo_write: false,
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
                     \x20 [--steps N] [--apply-steps N] [--depth N] [--timeout-ms N]\n\
                     \x20 [--max-source-bytes N] [--audit FILE]\n\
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
    )?;
    let mut state = ServerState {
        instance,
        tokens,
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
            let mut text = serde_json::to_string_pretty(&body)?;
            if text.len() > MAX_OUTPUT_BYTES {
                text.truncate(MAX_OUTPUT_BYTES);
                text.push_str("\n[soil-dev-mcp: output truncated]\n");
            }
            respond_json(
                request,
                200,
                &serde_json::json!({
                    "jsonrpc": "2.0",
                    "id": id,
                    "result": {
                        "content": [{"type": "text", "text": text}],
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

fn call_tool(
    state: &mut ServerState,
    subject: &Subject,
    name: &str,
    arguments: &serde_json::Value,
) -> Result<serde_json::Value> {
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
        other => bail!("unknown tool: {other}"),
    }
}

fn require(subject: &Subject, permission: &str) -> Result<()> {
    let allowed = match permission {
        "read" => subject.perms.read,
        "eval" => subject.perms.eval,
        "stage" => subject.perms.stage,
        "apply" => subject.perms.apply,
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
