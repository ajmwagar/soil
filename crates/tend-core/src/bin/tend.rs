//! `tend`: compose a Spore's Canvas module, then pack it.
//!
//! Two calls, one process: [`tend_core::compose`] turns the view, its components
//! and the SDK modules into one source, and [`soil_spore::pack`] turns the Spore
//! directory into a `.spore`. Nothing here shells out, which is the whole reason
//! this exists next to `soil-spore` rather than in a separate tool.

use std::path::{Path, PathBuf};
use std::process::ExitCode;

use soil_spore::{
    Manifest, pack, pack_locked, publish_blockers, sign_detached, verify, write_lock,
};
use soil_store::index::{Entry, EntryKind, Index};
use soil_store::publish::{SignRequest, merge_delegations, sign};
use tend_core::compose;

fn main() -> ExitCode {
    match run(std::env::args().skip(1).collect()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("tend: {error}");
            ExitCode::FAILURE
        }
    }
}

fn run(args: Vec<String>) -> Result<(), String> {
    match args.first().map(String::as_str) {
        Some("compose") => compose_command(&args[1..]),
        Some("pack") => pack_command(&args[1..], false),
        Some("build") => pack_command(&args[1..], true),
        Some("lock") => lock_command(&args[1..]),
        Some("publish") => publish_command(&args[1..]),
        Some("help" | "--help" | "-h") => {
            println!("{}", usage());
            Ok(())
        }
        Some(other) => Err(format!("unknown command `{other}`\n{}", usage())),
        None => Err(usage()),
    }
}

fn usage() -> String {
    "usage: tend compose <spore-dir> [--component FILE]… [-o out.lua]\n       \
     tend pack <spore-dir> [-o out.spore] [--json]\n       \
     tend build <spore-dir> [--component FILE]… [-o out.spore] [--json]\n       \
     tend lock <spore-dir>\n       \
     tend publish [spore-dir] [--publisher PRINCIPAL] [--key FINGERPRINT]\n       \
                  --delegation FILE --operator-key FINGERPRINT\n       \
                  [--operator-public FILE] [--gnupg-home DIR]\n       \
                  [--index FILE] [--packages DIR] [--media DIR] [--source NAME]\n       \
                  [--reload-cmd COMMAND] [--dry-run] [--no-verify] [--force] [--json]"
        .into()
}

/// A Spore's Canvas module: its declared entry plus each component, in order.
fn composed(spore: &Path, components: &[PathBuf]) -> Result<String, String> {
    let manifest = Manifest::load(spore).map_err(|error| error.to_string())?;
    let entry = spore.join(entry_of(&manifest)?);
    let mut parts = vec![read(&entry)?];
    for component in components {
        parts.push(read(component)?);
    }
    compose(&parts).map_err(|error| error.to_string())
}

fn compose_command(args: &[String]) -> Result<(), String> {
    let (spore, components, out, _) = parse_args(args)?;
    let module = composed(&spore, &components)?;
    match out {
        Some(out) => {
            write(&out, module.as_bytes())?;
            println!("{}", out.display());
        }
        None => println!("{module}"),
    }
    Ok(())
}

/// Pack the Spore, composing first when this is a build.
///
/// A build stages a copy rather than writing into the source tree: the composed
/// entry has to be what the package contains, and mutating somebody's checkout
/// to achieve that is not a build tool's job.
fn pack_command(args: &[String], build: bool) -> Result<(), String> {
    let (spore, components, out, json) = parse_args(args)?;
    let staged = if build {
        let module = composed(&spore, &components)?;
        Some(stage(&spore, &module)?)
    } else {
        None
    };
    let root = staged.as_deref().unwrap_or(&spore);
    let bytes = pack(root).map_err(|error| error.to_string())?;
    let (manifest, lock) = verify(&bytes).map_err(|error| error.to_string())?;
    let path = out.unwrap_or_else(|| default_package(&spore, &manifest));
    write(&path, &bytes)?;
    if json {
        let anycast = manifest.anycast.as_ref().map(|claim| {
            serde_json::json!({
                "name": claim.name,
                "kind": claim.kind,
                "ttl_secs": claim.ttl_secs,
            })
        });
        println!(
            "{}",
            serde_json::json!({
                "path": path.display().to_string(),
                "bytes": bytes.len(),
                "digest": lock.digest,
                "spore": manifest.spore.id,
                "version": manifest.spore.version,
                "anycast": anycast,
            })
        );
    } else {
        println!("{} {} bytes {}", path.display(), bytes.len(), lock.digest);
    }
    if let Some(staged) = staged {
        let _ = std::fs::remove_dir_all(staged);
    }
    Ok(())
}

/// The Spore's declared Canvas entry. A Spore without one draws no chrome and
/// has nothing for `tend` to compose, which is a refusal rather than an empty
/// module that installs and shows nothing.
fn entry_of(manifest: &Manifest) -> Result<&str, String> {
    manifest
        .ui
        .as_ref()
        .map(|ui| ui.entry.as_str())
        .ok_or_else(|| "this Spore declares no [ui] entry, so there is nothing to compose".into())
}

fn lock_command(args: &[String]) -> Result<(), String> {
    let root = match args {
        [root] if !root.starts_with("--") => PathBuf::from(root),
        _ => return Err(usage()),
    };
    let lock = write_lock(&root).map_err(|error| error.to_string())?;
    println!(
        "wrote {} ({})",
        root.join(soil_spore::LOCK_NAME).display(),
        lock.digest
    );
    Ok(())
}

#[derive(Default)]
struct PublishOptions {
    spore: Option<PathBuf>,
    publisher: Option<String>,
    key: Option<String>,
    delegation: Option<PathBuf>,
    operator_key: Option<String>,
    operator_public: Option<PathBuf>,
    gnupg_home: Option<PathBuf>,
    index: Option<PathBuf>,
    packages: Option<PathBuf>,
    media: Option<PathBuf>,
    source: Option<String>,
    reload_cmd: Option<String>,
    dry_run: bool,
    no_verify: bool,
    force: bool,
    json: bool,
}

fn env_nonempty(key: &str) -> Option<String> {
    std::env::var(key)
        .ok()
        .map(|value| value.trim().to_string())
        .filter(|value| !value.is_empty())
}

fn home_relative(relative: &str) -> PathBuf {
    std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_default()
        .join(relative)
}

fn publish_options(args: &[String]) -> Result<PublishOptions, String> {
    let mut options = PublishOptions::default();
    let mut index = 0;
    let take = |args: &[String], index: usize, flag: &str| -> Result<String, String> {
        args.get(index + 1)
            .cloned()
            .ok_or_else(|| format!("{flag} needs a value\n{}", usage()))
    };
    while index < args.len() {
        let argument = args[index].as_str();
        match argument {
            "--publisher" => {
                options.publisher = Some(take(args, index, argument)?);
                index += 2;
            }
            "--key" => {
                options.key = Some(take(args, index, argument)?);
                index += 2;
            }
            "--delegation" => {
                options.delegation = Some(PathBuf::from(take(args, index, argument)?));
                index += 2;
            }
            "--operator-key" => {
                options.operator_key = Some(take(args, index, argument)?);
                index += 2;
            }
            "--operator-public" => {
                options.operator_public = Some(PathBuf::from(take(args, index, argument)?));
                index += 2;
            }
            "--gnupg-home" => {
                options.gnupg_home = Some(PathBuf::from(take(args, index, argument)?));
                index += 2;
            }
            "--index" => {
                options.index = Some(PathBuf::from(take(args, index, argument)?));
                index += 2;
            }
            "--packages" => {
                options.packages = Some(PathBuf::from(take(args, index, argument)?));
                index += 2;
            }
            "--media" => {
                options.media = Some(PathBuf::from(take(args, index, argument)?));
                index += 2;
            }
            "--source" => {
                options.source = Some(take(args, index, argument)?);
                index += 2;
            }
            "--reload-cmd" => {
                options.reload_cmd = Some(take(args, index, argument)?);
                index += 2;
            }
            "--dry-run" => {
                options.dry_run = true;
                index += 1;
            }
            "--no-verify" => {
                options.no_verify = true;
                index += 1;
            }
            "--force" => {
                options.force = true;
                index += 1;
            }
            "--json" => {
                options.json = true;
                index += 1;
            }
            other if other.starts_with('-') => {
                return Err(format!("unknown option `{other}`\n{}", usage()));
            }
            path => {
                if options.spore.is_some() {
                    return Err(format!("unexpected extra path `{path}`\n{}", usage()));
                }
                options.spore = Some(PathBuf::from(path));
                index += 1;
            }
        }
    }
    Ok(options)
}

fn write_atomic(path: &Path, bytes: &[u8]) -> Result<(), String> {
    if let Some(parent) = path.parent().filter(|parent| !parent.as_os_str().is_empty()) {
        std::fs::create_dir_all(parent)
            .map_err(|error| format!("{}: {error}", parent.display()))?;
    }
    let temporary = path.with_extension(format!(
        "{}tmp",
        path.extension()
            .and_then(|extension| extension.to_str())
            .map(|extension| format!("extension.{extension}."))
            .unwrap_or_default()
    ));
    std::fs::write(&temporary, bytes)
        .map_err(|error| format!("{}: {error}", temporary.display()))?;
    std::fs::rename(&temporary, path)
        .map_err(|error| format!("{}: {error}", path.display()))
}

fn publish_command(args: &[String]) -> Result<(), String> {
    let options = publish_options(args)?;
    let spore = options.spore.unwrap_or_else(|| PathBuf::from("."));
    let publisher = options
        .publisher
        .or_else(|| env_nonempty("FUNGOS_PUBLISHER"))
        .ok_or_else(|| "--publisher (or FUNGOS_PUBLISHER) is required".to_string())?;
    let key = options
        .key
        .or_else(|| env_nonempty("FUNGOS_PUBLISHER_KEY"))
        .ok_or_else(|| "--key (or FUNGOS_PUBLISHER_KEY) is required".to_string())?;
    let delegation_path = options
        .delegation
        .or_else(|| env_nonempty("FUNGOS_STORE_DELEGATION").map(PathBuf::from))
        .ok_or_else(|| "--delegation (or FUNGOS_STORE_DELEGATION) is required".to_string())?;
    let operator_key = options
        .operator_key
        .or_else(|| env_nonempty("FUNGOS_STORE_OPERATOR_KEY"))
        .ok_or_else(|| "--operator-key (or FUNGOS_STORE_OPERATOR_KEY) is required".to_string())?;
    let index_path = options.index.unwrap_or_else(|| {
        env_nonempty("FUNGOS_STORE_INDEX")
            .map(PathBuf::from)
            .unwrap_or_else(|| home_relative(".local/share/fungos/store/index.json"))
    });
    let packages = options.packages.unwrap_or_else(|| {
        env_nonempty("FUNGOS_STORE_PACKAGES")
            .map(PathBuf::from)
            .unwrap_or_else(|| home_relative(".local/share/fungos/packages"))
    });
    let media = options.media.unwrap_or_else(|| {
        env_nonempty("FUNGOS_STORE_MEDIA")
            .map(PathBuf::from)
            .unwrap_or_else(|| home_relative(".local/share/fungos/media"))
    });

    let lock = write_lock(&spore).map_err(|error| error.to_string())?;
    let manifest = Manifest::load(&spore).map_err(|error| error.to_string())?;
    if !options.no_verify {
        let blockers = publish_blockers(&manifest);
        if !blockers.is_empty() {
            for blocker in &blockers {
                eprintln!("listing: {blocker}");
            }
            return Err(format!(
                "{} listing requirement(s) unmet; fix them or pass --no-verify",
                blockers.len()
            ));
        }
    }

    let listing = soil_store::Listing::build(&spore).map_err(|error| error.to_string())?;
    let listing_bytes =
        serde_json::to_vec_pretty(&listing).map_err(|error| error.to_string())?;
    let listing_address = soil_store::cid::raw(&listing_bytes);
    for reference in listing
        .icon
        .iter()
        .chain(listing.screenshots.iter().map(|shot| &shot.cid))
    {
        if soil_store::media::get(&media, reference).is_none() {
            return Err(format!(
                "media store {} has no bytes for {reference}; add them with `soil-store add --media {} FILE...`",
                media.display(),
                media.display()
            ));
        }
    }
    let listing_address = if options.dry_run {
        listing_address
    } else {
        soil_store::media::add(&media, &listing_bytes).map_err(|error| error.to_string())?
    };

    let bytes = pack_locked(&spore).map_err(|error| error.to_string())?;
    let (_, verified_lock) = verify(&bytes).map_err(|error| error.to_string())?;
    if verified_lock.digest != lock.digest {
        return Err(format!(
            "packed digest {} does not match lock digest {}",
            verified_lock.digest, lock.digest
        ));
    }
    let package_address = soil_store::cid::raw(&bytes);
    let installed = soil_store::Installed::read(&spore, None, None)
        .map_err(|error| error.to_string())?;
    let mut devices = manifest
        .placement
        .as_ref()
        .map(|placement| placement.devices.clone())
        .unwrap_or_default();
    devices.sort();
    let mut entry = Entry {
        seq: 0,
        kind: EntryKind::Add,
        spore_id: manifest.spore.id.clone(),
        version: manifest.spore.version.clone(),
        digest: lock.digest.clone(),
        package: package_address.clone(),
        listing: Some(listing_address.clone()),
        module: installed.module,
        ui: installed.ui,
        grants: manifest.grants.keys().cloned().collect(),
        system: manifest.system.as_ref().map(|system| system.role.clone()),
        devices,
        publisher: None,
        publisher_key: None,
        signature: String::new(),
    };

    let mut index = if index_path.is_file() {
        Index::read(&index_path).map_err(|error| error.to_string())?
    } else {
        Index::seal(options.source.as_deref().unwrap_or("fungos"), Vec::new())
    };
    if let Some(source) = options.source.as_deref() {
        if index.source != source {
            if index.entries.is_empty() {
                index.source = source.to_owned();
            } else {
                return Err(format!(
                    "index source is {}; refusing to rewrite it to {source}",
                    index.source
                ));
            }
        }
    }
    let previous = index
        .entries
        .iter()
        .enumerate()
        .rev()
        .find(|(_, existing)| existing.spore_id == manifest.spore.id)
        .map(|(position, existing)| (position, existing.clone()));
    let entry_kind;
    let entry_seq;
    match previous {
        Some((position, existing)) => {
            if existing.digest == lock.digest && !options.force {
                return Err(format!(
                    "{} {} ({}) is already published; bump the version or pass --force",
                    manifest.spore.id, manifest.spore.version, lock.digest
                ));
            }
            entry.kind = EntryKind::Update;
            entry.seq = existing.seq;
            entry_seq = entry.seq;
            entry_kind = "update";
            index.entries[position] = entry;
        }
        None => {
            entry.seq = index.entries.iter().map(|existing| existing.seq).max().unwrap_or(0) + 1;
            entry_seq = entry.seq;
            entry_kind = "add";
            index.entries.push(entry);
        }
    }

    let delegation_text = std::fs::read_to_string(&delegation_path)
        .map_err(|error| format!("{}: {error}", delegation_path.display()))?;
    let delegation: soil_store::Delegation = serde_json::from_str(&delegation_text)
        .map_err(|error| format!("{}: {error}", delegation_path.display()))?;
    merge_delegations(&mut index, vec![delegation]);
    sign(
        &mut index,
        SignRequest {
            publisher: &publisher,
            key: &key,
            home: options.gnupg_home.as_deref(),
            countersign: Some(&operator_key),
        },
    )
    .map_err(|error| error.to_string())?;
    index.validate().map_err(|error| error.to_string())?;
    if let Some(public) = &options.operator_public {
        let bytes = std::fs::read(public)
            .map_err(|error| format!("{}: {error}", public.display()))?;
        index.verify(&bytes).map_err(|error| error.to_string())?;
    }
    let signature = sign_detached(options.gnupg_home.as_deref(), &key, &bytes)
        .map_err(|error| error.to_string())?;

    if !options.dry_run {
        let package_path = packages.join(format!("{}.spore", lock.digest));
        let signature_path = packages.join(format!("{}.spore.asc", lock.digest));
        write_atomic(&package_path, &bytes)?;
        write_atomic(&signature_path, signature.as_bytes())?;
        let index_json =
            serde_json::to_string_pretty(&index).map_err(|error| error.to_string())?;
        write_atomic(&index_path, format!("{index_json}\n").as_bytes())?;
        if let Some(command) = options.reload_cmd.as_deref() {
            let status = std::process::Command::new("/bin/sh")
                .arg("-c")
                .arg(command)
                .status()
                .map_err(|error| format!("reload command failed to start: {error}"))?;
            if !status.success() {
                eprintln!("tend: warning: reload command exited with {status}");
            }
        }
    }

    let summary = serde_json::json!({
        "spore": manifest.spore.id,
        "version": manifest.spore.version,
        "digest": lock.digest,
        "package": package_address,
        "listing": listing_address,
        "entry_kind": entry_kind,
        "entry_seq": entry_seq,
        "dry_run": options.dry_run,
        "index": index_path.display().to_string(),
        "packages": packages.display().to_string(),
        "media": media.display().to_string(),
    });
    if options.json {
        println!(
            "{}",
            serde_json::to_string_pretty(&summary).map_err(|error| error.to_string())?
        );
    } else {
        println!(
            "{} {} {} {} package={} listing={}",
            if options.dry_run { "would publish" } else { "published" },
            manifest.spore.id,
            manifest.spore.version,
            lock.digest,
            package_address,
            listing_address
        );
    }
    Ok(())
}

fn default_package(spore: &Path, manifest: &Manifest) -> PathBuf {
    let name = spore
        .file_name()
        .map(|name| name.to_string_lossy().into_owned())
        .unwrap_or_else(|| "spore".into());
    PathBuf::from(format!("{name}-{}.spore", manifest.spore.version))
}

/// Copy the Spore to a scratch directory with its entry replaced by the
/// composed module, so the package contains what was built.
fn stage(spore: &Path, module: &str) -> Result<PathBuf, String> {
    let manifest = Manifest::load(spore).map_err(|error| error.to_string())?;
    let entry = entry_of(&manifest)?.to_owned();
    let staged = std::env::temp_dir().join(format!(
        "tend-build-{}-{}",
        std::process::id(),
        spore
            .file_name()
            .map_or("spore", |name| { name.to_str().unwrap_or("spore") })
    ));
    let _ = std::fs::remove_dir_all(&staged);
    copy_tree(spore, &staged)?;
    write(&staged.join(&entry), module.as_bytes())?;
    // A copied lock describes the sources, not the composed module.
    let _ = std::fs::remove_file(staged.join(soil_spore::LOCK_NAME));
    Ok(staged)
}

fn copy_tree(from: &Path, to: &Path) -> Result<(), String> {
    std::fs::create_dir_all(to).map_err(|error| format!("{}: {error}", to.display()))?;
    for entry in std::fs::read_dir(from).map_err(|error| format!("{}: {error}", from.display()))? {
        let entry = entry.map_err(|error| error.to_string())?;
        let source = entry.path();
        let target = to.join(entry.file_name());
        if source.is_dir() {
            copy_tree(&source, &target)?;
        } else if source.is_file() {
            std::fs::copy(&source, &target)
                .map_err(|error| format!("{}: {error}", source.display()))?;
        }
    }
    Ok(())
}

fn read(path: &Path) -> Result<String, String> {
    std::fs::read_to_string(path).map_err(|error| format!("{}: {error}", path.display()))
}

fn write(path: &Path, bytes: &[u8]) -> Result<(), String> {
    if let Some(parent) = path
        .parent()
        .filter(|parent| !parent.as_os_str().is_empty())
    {
        std::fs::create_dir_all(parent)
            .map_err(|error| format!("{}: {error}", parent.display()))?;
    }
    std::fs::write(path, bytes).map_err(|error| format!("{}: {error}", path.display()))
}

fn parse_args(args: &[String]) -> Result<(PathBuf, Vec<PathBuf>, Option<PathBuf>, bool), String> {
    let Some(spore) = args.first().map(PathBuf::from) else {
        return Err(usage());
    };
    let mut components = Vec::new();
    let mut out = None;
    let mut json = false;
    let mut index = 1;
    while index < args.len() {
        let value = |index: usize| {
            args.get(index)
                .cloned()
                .ok_or_else(|| format!("{} needs a value", args[index - 1]))
        };
        match args[index].as_str() {
            "--component" => {
                components.push(PathBuf::from(value(index + 1)?));
                index += 2;
            }
            "-o" | "--out" => {
                out = Some(PathBuf::from(value(index + 1)?));
                index += 2;
            }
            "--json" => {
                json = true;
                index += 1;
            }
            other => return Err(format!("unknown option `{other}`\n{}", usage())),
        }
    }
    Ok((spore, components, out, json))
}
