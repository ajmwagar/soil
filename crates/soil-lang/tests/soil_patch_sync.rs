// SPDX-License-Identifier: MIT OR Apache-2.0
//! Activation-profile sync: two device identities, offline divergence, conflict
//! surfacing, tombstones, overrides, org ACL, restart, and VFS registration.
//!
//! The two "devices" below are two server processes with distinct device ids,
//! state directories, and the same replicated patch store. They are not a
//! substitute for a fleet run; the canary transcript names the real peer.

use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};

use ed25519_dalek::{Signer, SigningKey};
use serde_json::{Value, json};
use soil_lang::patch::{self, Manifest, Payload};

const PATCH_TOKEN: &str = "pppppppppppppppp-patch";
const READER_TOKEN: &str = "rrrrrrrrrrrrrrrr-read";

fn keypair() -> (SigningKey, String) {
    let seed = [7u8; 32];
    let signing = SigningKey::from_bytes(&seed);
    let public = signing
        .verifying_key()
        .as_bytes()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect();
    (signing, public)
}

struct Dev {
    #[allow(dead_code)]
    child: Option<Child>,
    url: String,
}

impl Drop for Dev {
    fn drop(&mut self) {
        if let Some(child) = &mut self.child {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

struct Fleet {
    dir: PathBuf,
    source: PathBuf,
    patch_root: PathBuf,
    trust_key: String,
    signing: SigningKey,
    spore: String,
}

impl Fleet {
    fn new() -> Self {
        let (signing, trust_key) = keypair();
        let dir = std::env::temp_dir().join(format!(
            "soil-sync-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&dir).unwrap();
        let source = dir.join("image.soil");
        fs::write(&source, "(defun greet () \"hello\")\n").unwrap();
        Self {
            patch_root: dir.join("patches"),
            dir,
            source,
            trust_key,
            signing,
            spore: "dev.demo".into(),
        }
    }

    fn base_digest(&self) -> String {
        patch::sha256_hex(&fs::read(&self.source).unwrap())
    }

    fn spawn(&self, device: &str, extra: &[&str]) -> Dev {
        let state = self.dir.join(format!("state-{device}"));
        let mut command = Command::new(env!("CARGO_BIN_EXE_soil-dev-mcp"));
        command
            .arg("--source")
            .arg(&self.source)
            .arg("--instance")
            .arg(device)
            .arg("--listen")
            .arg("127.0.0.1:0")
            .arg("--spore-id")
            .arg(&self.spore)
            .arg("--patch-root")
            .arg(&self.patch_root)
            .arg("--state-dir")
            .arg(&state)
            .arg("--device-id")
            .arg(device)
            .arg("--trust-patch-key")
            .arg(&self.trust_key)
            .arg("--subject")
            .arg(format!("patcher:read,eval,patch:{PATCH_TOKEN}"))
            .arg("--subject")
            .arg(format!("reader:read:{READER_TOKEN}"))
            .args(extra)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        let mut child = command.spawn().expect("spawn");
        let mut reader = BufReader::new(child.stdout.take().unwrap());
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        let url = line.trim().trim_start_matches("soil-dev-mcp: ").to_string();
        assert!(url.starts_with("http://"), "{line:?}");
        Dev {
            child: Some(child),
            url,
        }
    }

    fn sign_patch(&self, name: &str, ops: Value) -> (Value, Value) {
        let payload: Payload = serde_json::from_value(json!({ "ops": ops })).unwrap();
        let mut manifest = json!({
            "schema": 1, "kind": "soil.patch", "spore": self.spore,
            "name": name, "version": "0.1.0",
            "author": {"subject": "avery", "key": self.signing.verifying_key().as_bytes().iter().map(|b| format!("{b:02x}")).collect::<String>()},
            "requires": {"engine": ">=0.1", "abi": [], "base": self.base_digest()},
            "grants": [], "depends": [], "conflicts": [], "order": 10,
            "payload": patch::payload_cid(&payload).unwrap(),
            "tests": [],
        });
        let typed: Manifest = serde_json::from_value(manifest.clone()).unwrap();
        let body = serde_json::to_vec(&patch::manifest_body(&typed).unwrap()).unwrap();
        let cid = patch::cid_of_value(&patch::manifest_body(&typed).unwrap()).unwrap();
        manifest["cid"] = json!(cid);
        manifest["signature"] = json!({
            "alg": "ed25519", "key": typed.author.key,
            "sig": self.signing.sign(&body).to_bytes().iter().map(|b| format!("{b:02x}")).collect::<String>(),
        });
        (manifest, json!({"ops": ops}))
    }
}

fn rpc(url: &str, token: &str, method: &str, params: Value) -> Value {
    let address = url.trim_start_matches("http://").trim_end_matches("/mcp");
    let mut stream = TcpStream::connect(address).unwrap();
    let body = json!({"jsonrpc":"2.0","id":1,"method":method,"params":params}).to_string();
    let request = format!(
        "POST /mcp HTTP/1.1\r\nHost: {address}\r\nAuthorization: Bearer {token}\r\n\
         Content-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    stream.write_all(request.as_bytes()).unwrap();
    let mut response = String::new();
    stream.read_to_string(&mut response).unwrap();
    let (_, body) = response.split_once("\r\n\r\n").expect("http");
    serde_json::from_str(body).expect("json")
}

fn tool(url: &str, token: &str, name: &str, args: Value) -> Value {
    rpc(
        url,
        token,
        "tools/call",
        json!({"name": name, "arguments": args}),
    )["result"]["structuredContent"]
        .clone()
}

fn install(fleet: &Fleet, dev: &Dev, name: &str, ops: Value) -> String {
    let (manifest, payload) = fleet.sign_patch(name, ops);
    let installed = tool(
        &dev.url,
        PATCH_TOKEN,
        "soil_patch_install",
        json!({"manifest": manifest, "payload": payload}),
    );
    assert_eq!(installed["installed"], true, "{installed}");
    installed["cid"].as_str().unwrap().to_string()
}

#[test]
fn merge_is_deterministic_idempotent_and_marks_contradictions() {
    let a = patch::ProfileOp::new("dev-a", 1, "enable", "cid-1", "", 1);
    let b = patch::ProfileOp::new("dev-b", 1, "disable", "cid-1", "", 2);
    let profile_a = patch::Profile {
        schema: 1,
        spore: "dev.demo".into(),
        scope: "personal".into(),
        acl: vec![],
        device: "dev-a".into(),
        revision: patch::profile_revision(&[a.clone()]),
        ops: vec![a.clone()],
        conflicts: vec![],
    };
    let profile_b = patch::Profile {
        schema: 1,
        spore: "dev.demo".into(),
        scope: "personal".into(),
        acl: vec![],
        device: "dev-b".into(),
        revision: patch::profile_revision(&[b.clone()]),
        ops: vec![b.clone()],
        conflicts: vec![],
    };
    let merged = patch::merge_profiles(&profile_a, &profile_b, "dev-a").unwrap();
    let again = patch::merge_profiles(&profile_a, &profile_b, "dev-a").unwrap();
    assert_eq!(merged.revision, again.revision, "merge must be idempotent");
    assert_eq!(merged.ops.len(), 2, "set-union keeps both operations");
    assert_eq!(merged.conflicts.len(), 1, "{:?}", merged.conflicts);
    assert_eq!(merged.conflicts[0].target, "cid-1");
    // A conflicted target is not guessed: nothing enabled either way.
    let (enabled, conflicts) = patch::desired_state(&merged);
    assert!(enabled.is_empty(), "{enabled:?}");
    assert_eq!(conflicts.len(), 1);

    // A tombstone at a later lamport wins without a conflict and cannot be
    // resurrected by merging the older enable profile again.
    let disable = patch::ProfileOp::new("dev-a", 2, "disable", "cid-1", "", 3);
    let mut later = merged.clone();
    later.ops.push(disable);
    later.revision = patch::profile_revision(&later.ops);
    let (enabled, conflicts) = patch::desired_state(&later);
    assert!(enabled.is_empty());
    assert!(conflicts.is_empty());
}

#[test]
fn two_devices_replicate_desired_state_and_apply_locally() {
    let fleet = Fleet::new();
    let dev1 = fleet.spawn("dev1", &[]);
    let dev2 = fleet.spawn("dev2", &[]);
    let base = fleet.base_digest();

    let cid_a = install(
        &fleet,
        &dev1,
        "a",
        json!([{"op":"add","symbol":"a","source":"(defun a () 1)"}]),
    );
    let cid_b = install(
        &fleet,
        &dev1,
        "b",
        json!([{"op":"add","symbol":"b","source":"(defun b () 2)"}]),
    );
    tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_a}),
    );
    tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_b}),
    );
    let exported = tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_profile_export",
        json!({}),
    );
    assert_eq!(
        exported["revision"],
        tool(&dev1.url, READER_TOKEN, "soil_patch_profile", json!({}))["profile"]["revision"]
            .as_str()
            .unwrap()
    );

    // Device 2 receives the desired state, verifies locally, and applies it.
    let imported = tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_patch_profile_import",
        json!({"profile": exported["profile"]}),
    );
    assert_eq!(imported["imported"], true, "{imported}");
    assert_eq!(imported["status"]["desired"], json!([cid_a, cid_b]));
    assert_eq!(imported["status"]["applied"], json!([cid_a, cid_b]));
    let evaluated = tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_dev_eval",
        json!({"source":"(a)"}),
    );
    assert_eq!(evaluated["value"], 1, "{evaluated}");
    assert_eq!(
        fs::read_to_string(&fleet.source).unwrap(),
        "(defun greet () \"hello\")\n"
    );
    assert_eq!(fleet.base_digest(), base);

    // Re-import is idempotent and does not churn the revision.
    let again = tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_patch_profile_import",
        json!({"profile": exported["profile"]}),
    );
    assert_eq!(again["revision"], imported["revision"]);
}

#[test]
fn concurrent_reorders_conflict_and_applied_state_is_preserved() {
    let fleet = Fleet::new();
    let dev1 = fleet.spawn("dev1", &[]);
    let dev2 = fleet.spawn("dev2", &[]);
    let cid_a = install(
        &fleet,
        &dev1,
        "a",
        json!([{"op":"add","symbol":"a","source":"(defun a () 1)"}]),
    );
    let cid_b = install(
        &fleet,
        &dev1,
        "b",
        json!([{"op":"add","symbol":"b","source":"(defun b () 2)"}]),
    );
    tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_a}),
    );
    tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_b}),
    );
    let base_profile = tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_profile_export",
        json!({}),
    );
    tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_patch_profile_import",
        json!({"profile": base_profile["profile"]}),
    );

    // Both devices reorder concurrently from the same revision and disagree.
    tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_reorder",
        json!({"cids": [cid_a, cid_b]}),
    );
    tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_patch_reorder",
        json!({"cids": [cid_b, cid_a]}),
    );

    let dev1_profile = tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_profile_export",
        json!({}),
    );
    let dev2_profile = tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_patch_profile_export",
        json!({}),
    );
    let merged = tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_profile_import",
        json!({"profile": dev2_profile["profile"]}),
    );
    assert_eq!(merged["imported"], true);
    assert!(
        !merged["conflicts"].as_array().unwrap().is_empty(),
        "{merged}"
    );
    // The order target is conflicted; device 1 keeps what it had applied.
    assert_eq!(merged["status"]["applied"], json!([cid_a, cid_b]));
    let _ = tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_patch_profile_import",
        json!({"profile": dev1_profile["profile"]}),
    );
}

#[test]
fn overrides_are_device_local_and_org_profiles_enforce_the_acl() {
    let fleet = Fleet::new();
    let dev1 = fleet.spawn("dev1", &[]);
    let dev2 = fleet.spawn("dev2", &[]);
    let cid = install(
        &fleet,
        &dev1,
        "a",
        json!([{"op":"add","symbol":"a","source":"(defun a () 1)"}]),
    );
    tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid}),
    );
    let exported = tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_profile_export",
        json!({}),
    );
    tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_patch_profile_import",
        json!({"profile": exported["profile"]}),
    );
    let eval2 = tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_dev_eval",
        json!({"source":"(a)"}),
    );
    assert_eq!(eval2["value"], 1, "{eval2}");

    // Device-local override disables it on dev2 only.
    let overridden = tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_patch_override",
        json!({"cid": cid, "enabled": false}),
    );
    assert_eq!(overridden["applied"], json!([]));
    assert_eq!(overridden["overrides"][&cid], false);
    let still_exported = tool(
        &dev2.url,
        PATCH_TOKEN,
        "soil_patch_profile_export",
        json!({}),
    );
    let ops = still_exported["profile"]["ops"].as_array().unwrap();
    assert!(ops.iter().all(|op| op["kind"] != "override"));
    let eval1 = tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_dev_eval",
        json!({"source":"(a)"}),
    );
    assert_eq!(eval1["value"], 1, "{eval1}");

    // An org instance only accepts devices on its explicit ACL.
    let org = fleet.spawn("org1", &["--profile-scope", "org", "--org-device", "org1"]);
    let denied = tool(
        &org.url,
        PATCH_TOKEN,
        "soil_patch_profile_import",
        json!({"profile": exported["profile"]}),
    );
    assert_eq!(denied["ok"], false, "{denied}");
    assert!(
        denied["error"]
            .as_str()
            .unwrap()
            .contains("not in the org ACL")
    );
}

#[test]
fn a_profile_revision_is_a_cas_guard() {
    let fleet = Fleet::new();
    let dev1 = fleet.spawn("dev1", &[]);
    let cid = install(
        &fleet,
        &dev1,
        "a",
        json!([{"op":"add","symbol":"a","source":"(defun a () 1)"}]),
    );
    tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid}),
    );
    let profile = tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_profile_export",
        json!({}),
    );
    let stale = tool(
        &dev1.url,
        PATCH_TOKEN,
        "soil_patch_profile_import",
        json!({"profile": profile["profile"], "expect_revision": "00"}),
    );
    assert_eq!(stale["ok"], false);
    assert!(
        stale["error"]
            .as_str()
            .unwrap_or("")
            .contains("stale profile"),
        "{stale}"
    );
}

#[test]
fn installs_and_profiles_are_registered_in_fungos_vfs() {
    let fleet = Fleet::new();
    let vfs_root = fleet.dir.join("vfs");
    let dev = fleet.spawn(
        "dev1",
        &[
            "--patch-vfs-root",
            vfs_root.to_str().unwrap(),
            "--vfs-bin",
            "/home/ajmwagar/.local/bin/fungos-vfs",
        ],
    );
    let cid = install(
        &fleet,
        &dev,
        "vfs-a",
        json!([{"op":"add","symbol":"vfs-a","source":"(defun vfs-a () 1)"}]),
    );
    tool(
        &dev.url,
        PATCH_TOKEN,
        "soil_patch_profile_export",
        json!({}),
    );

    let listing = Command::new("/home/ajmwagar/.local/bin/fungos-vfs")
        .args(["ls", "--json", "--root"])
        .arg(&vfs_root)
        .output()
        .expect("fungos-vfs ls");
    assert!(
        listing.status.success(),
        "{}",
        String::from_utf8_lossy(&listing.stderr)
    );
    let paths = String::from_utf8_lossy(&listing.stdout);
    assert!(
        paths.contains(&format!("patches/{cid}/manifest.json")),
        "listing {paths:?} stderr {}",
        String::from_utf8_lossy(&listing.stderr)
    );
    assert!(
        paths.contains(&format!("patches/{cid}/payload.json")),
        "{paths}"
    );

    let profile_path = format!("profiles/dev.demo/dev1.json");
    let got = Command::new("/home/ajmwagar/.local/bin/fungos-vfs")
        .args(["get", "--root"])
        .arg(&vfs_root)
        .arg(&profile_path)
        .output()
        .expect("fungos-vfs get");
    assert!(
        got.status.success(),
        "{}",
        String::from_utf8_lossy(&got.stderr)
    );
    let profile: Value = serde_json::from_slice(&got.stdout).unwrap();
    assert_eq!(profile["device"], "dev1");
    assert_eq!(profile["spore"], "dev.demo");
}

#[test]
fn the_soil_patch_wit_contract_parses() {
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../wit/soil-patch.wit");
    let mut resolve = wit_parser::Resolve::new();
    resolve
        .push_path(&path)
        .unwrap_or_else(|error| panic!("{}: {error}", path.display()));
}
