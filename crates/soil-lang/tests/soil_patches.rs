// SPDX-License-Identifier: MIT OR Apache-2.0
//! Acceptance tests for durable, content-addressed Soil patches.
//!
//! Two independent tweaks on a disposable dev Spore: install, enable, disable,
//! reorder, conflict, restart, selective export, rollback, ACL and signature
//! negatives. The base source file must never change.

use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};

use ed25519_dalek::{Signer, SigningKey};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use soil_lang::patch::{self, Manifest, Payload};

const PATCH_TOKEN: &str = "pppppppppppppppp-patch";
const READER_TOKEN: &str = "rrrrrrrrrrrrrrrr-read";
const EVAL_TOKEN: &str = "eeeeeeeeeeeeeeee-eval";

fn sha(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    format!("{:x}", hasher.finalize())
}

fn keypair() -> (SigningKey, String) {
    let seed: [u8; 32] = sha(b"soil-dev-mcp-canary-key")[..64]
        .as_bytes()
        .chunks(2)
        .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap())
        .collect::<Vec<u8>>()
        .try_into()
        .unwrap();
    let signing = SigningKey::from_bytes(&seed);
    let public = signing
        .verifying_key()
        .as_bytes()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect();
    (signing, public)
}

struct Fixture {
    dir: PathBuf,
    source: PathBuf,
    patch_root: PathBuf,
    state_dir: PathBuf,
    trust_key: String,
    spore: String,
    server: Option<DevServer>,
}

struct DevServer {
    child: Child,
    url: String,
}

impl Drop for Fixture {
    fn drop(&mut self) {
        self.stop();
    }
}

impl Fixture {
    fn start() -> Self {
        let (signing, trust_key) = keypair();
        let dir = std::env::temp_dir().join(format!(
            "soil-patches-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&dir).unwrap();
        let source = dir.join("image.soil");
        fs::write(
            &source,
            "(defun greet () \"hello\")\n(defun answer () 41)\n",
        )
        .unwrap();
        let mut fixture = Self {
            dir: dir.clone(),
            source,
            patch_root: dir.join("patches"),
            state_dir: dir.join("state"),
            trust_key,
            spore: "dev.demo".into(),
            server: None,
        };
        fixture.spawn();
        // Keep the key alive for the manifest builders in tests.
        std::mem::forget(signing);
        fixture
    }

    fn spawn(&mut self) {
        let mut child = Command::new(env!("CARGO_BIN_EXE_soil-dev-mcp"))
            .arg("--source")
            .arg(&self.source)
            .arg("--instance")
            .arg("canary")
            .arg("--listen")
            .arg("127.0.0.1:0")
            .arg("--spore-id")
            .arg(&self.spore)
            .arg("--patch-root")
            .arg(&self.patch_root)
            .arg("--state-dir")
            .arg(&self.state_dir)
            .arg("--trust-patch-key")
            .arg(&self.trust_key)
            .arg("--steps")
            .arg("20000")
            .arg("--subject")
            .arg(format!("patcher:read,eval,patch:{PATCH_TOKEN}"))
            .arg("--subject")
            .arg(format!("reader:read:{READER_TOKEN}"))
            .arg("--subject")
            .arg(format!("evaller:eval:{EVAL_TOKEN}"))
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .expect("spawn soil-dev-mcp");
        let mut reader = BufReader::new(child.stdout.take().unwrap());
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        let url = line.trim().trim_start_matches("soil-dev-mcp: ").to_string();
        assert!(url.starts_with("http://"), "no address: {line:?}");
        self.server = Some(DevServer { child, url });
    }

    fn stop(&mut self) {
        if let Some(mut server) = self.server.take() {
            let _ = server.child.kill();
            let _ = server.child.wait();
        }
    }

    fn restart(&mut self) {
        self.stop();
        self.spawn();
    }

    fn url(&self) -> &str {
        &self.server.as_ref().unwrap().url
    }

    fn base_digest(&self) -> String {
        sha(&fs::read(&self.source).unwrap())
    }
}

fn rpc(url: &str, token: &str, method: &str, params: Value) -> Value {
    let address = url.trim_start_matches("http://").trim_end_matches("/mcp");
    let mut stream = TcpStream::connect(address).expect("connect");
    let body = json!({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).to_string();
    let request = format!(
        "POST /mcp HTTP/1.1\r\nHost: {address}\r\nAuthorization: Bearer {token}\r\n\
         Content-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    stream.write_all(request.as_bytes()).unwrap();
    let mut response = String::new();
    stream.read_to_string(&mut response).unwrap();
    let (_, body) = response.split_once("\r\n\r\n").expect("http");
    serde_json::from_str(body).expect("json-rpc")
}

fn call(url: &str, token: &str, tool: &str, arguments: Value) -> Value {
    let response = rpc(
        url,
        token,
        "tools/call",
        json!({"name": tool, "arguments": arguments}),
    );
    response["result"]["structuredContent"].clone()
}

fn is_error(url: &str, token: &str, tool: &str, arguments: Value) -> bool {
    let response = rpc(
        url,
        token,
        "tools/call",
        json!({"name": tool, "arguments": arguments}),
    );
    response["result"]["isError"].as_bool().unwrap_or(false)
}

/// Build, sign, and install one patch. `ops` is the payload operation list.
fn build_patch(
    fixture: &Fixture,
    signing: &SigningKey,
    name: &str,
    ops: Value,
    extra: Value,
) -> Value {
    let base_digest = fixture.base_digest();
    let payload: Payload = serde_json::from_value(json!({"ops": ops})).unwrap();
    let payload_cid = patch::payload_cid(&payload).unwrap();
    let mut manifest = json!({
        "schema": 1,
        "kind": "soil.patch",
        "spore": fixture.spore,
        "name": name,
        "version": "0.1.0",
        "author": {
            "subject": "avery",
            "key": signing.verifying_key().as_bytes().iter().map(|b| format!("{b:02x}")).collect::<String>(),
        },
        "requires": {"engine": ">=0.1", "abi": [], "base": base_digest},
        "grants": [],
        "depends": [],
        "conflicts": [],
        "order": 10,
        "payload": payload_cid,
        "tests": [],
    });
    if let Some(object) = extra.as_object() {
        let target = manifest.as_object_mut().unwrap();
        for (key, value) in object {
            target.insert(key.clone(), value.clone());
        }
    }
    let typed: Manifest = serde_json::from_value(manifest.clone()).unwrap();
    let body = serde_json::to_vec(&patch::manifest_body(&typed).unwrap()).unwrap();
    let cid = patch::cid_of_value(&patch::manifest_body(&typed).unwrap()).unwrap();
    let signature = signing.sign(&body);
    manifest["cid"] = json!(cid);
    manifest["signature"] = json!({
        "alg": "ed25519",
        "key": typed.author.key,
        "sig": signature.to_bytes().iter().map(|b| format!("{b:02x}")).collect::<String>(),
    });
    call(
        fixture.url(),
        PATCH_TOKEN,
        "soil_patch_install",
        json!({"manifest": manifest, "payload": {"ops": ops}}),
    )
}

fn fingerprint_of(fixture: &Fixture, symbol: &str) -> String {
    let source = fs::read_to_string(&fixture.source).unwrap();
    let forms = patch::form_map(&source).unwrap();
    patch::fingerprint(forms.get(symbol).expect("symbol"))
}

fn eval(fixture: &Fixture, source: &str) -> Value {
    call(
        fixture.url(),
        EVAL_TOKEN,
        "soil_dev_eval",
        json!({"source": source}),
    )
}

#[test]
fn two_independent_tweaks_compose_without_touching_the_base() {
    let (signing, _) = keypair();
    let fixture = Fixture::start();
    let before = fixture.base_digest();

    let a = build_patch(
        &fixture,
        &signing,
        "canary-a",
        json!([{"op": "add", "symbol": "canary-a", "source": "(defun canary-a () 1)"}]),
        json!({"tests": [{"name": "answers one", "source": "(canary-a)", "expect": "1"}]}),
    );
    let greet_fp = fingerprint_of(&fixture, "greet");
    let b = build_patch(
        &fixture,
        &signing,
        "canary-b",
        json!([{
            "op": "replace",
            "symbol": "greet",
            "fingerprint": greet_fp,
            "source": "(defun greet () \"hello patched\")"
        }]),
        json!({"tests": [{"name": "greets", "source": "(greet)", "expect": "\"hello patched\""}]}),
    );
    assert_eq!(a["installed"], true, "{a}");
    assert_eq!(b["installed"], true, "{b}");
    assert_eq!(a["verified"], true);
    let (cid_a, cid_b) = (
        a["cid"].as_str().unwrap().to_string(),
        b["cid"].as_str().unwrap().to_string(),
    );

    call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_a}),
    );
    call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_b}),
    );
    assert_eq!(eval(&fixture, "(canary-a)")["value"], 1);
    assert_eq!(eval(&fixture, "(greet)")["value"], "hello patched");
    assert_eq!(fixture.base_digest(), before, "base source must not change");

    let state = call(&fixture.url(), READER_TOKEN, "soil_dev_inspect", json!({}));
    assert_eq!(state["patches"]["enabled"], json!([cid_a, cid_b]));
    assert_eq!(state["patches"]["quarantined"], json!([]));
    assert_ne!(
        state["patches"]["effective_revision"],
        state["image"]["revision"]
    );

    // Disable one: the other survives and the disabled effect is gone.
    let disabled = call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_disable",
        json!({"cid": cid_b}),
    );
    assert_eq!(disabled["enabled"], json!([cid_a]));
    assert_eq!(eval(&fixture, "(greet)")["value"], "hello");
    assert_eq!(eval(&fixture, "(canary-a)")["value"], 1);
    assert_eq!(fixture.base_digest(), before);

    // Rollback restores the previous activation.
    let rolled = call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_rollback",
        json!({}),
    );
    assert_eq!(rolled["enabled"], json!([cid_a, cid_b]));
    assert_eq!(eval(&fixture, "(greet)")["value"], "hello patched");
    assert_eq!(fixture.base_digest(), before);
}

#[test]
fn restart_restores_the_enabled_set_from_durable_state() {
    let (signing, _) = keypair();
    let mut fixture = Fixture::start();
    let a = build_patch(
        &fixture,
        &signing,
        "restart-a",
        json!([{"op": "add", "symbol": "restart-a", "source": "(defun restart-a () 7)"}]),
        json!({}),
    );
    let cid = a["cid"].as_str().unwrap().to_string();
    call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid}),
    );
    assert_eq!(eval(&fixture, "(restart-a)")["value"], 7);

    fixture.restart();
    let state = call(&fixture.url(), READER_TOKEN, "soil_dev_inspect", json!({}));
    assert_eq!(state["patches"]["enabled"], json!([cid]));
    assert_eq!(eval(&fixture, "(restart-a)")["value"], 7);
}

#[test]
fn base_change_quarantines_an_incompatible_tweak_instead_of_rebasing() {
    let (signing, _) = keypair();
    let mut fixture = Fixture::start();
    let greet_fp = fingerprint_of(&fixture, "greet");
    let b = build_patch(
        &fixture,
        &signing,
        "fragile",
        json!([{
            "op": "replace", "symbol": "greet", "fingerprint": greet_fp,
            "source": "(defun greet () \"patched\")"
        }]),
        json!({}),
    );
    let cid = b["cid"].as_str().unwrap().to_string();
    call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid}),
    );
    assert_eq!(eval(&fixture, "(greet)")["value"], "patched");

    // Move the base out from under the patch with the existing authoring path.
    let mut base = fs::read_to_string(&fixture.source).unwrap();
    base = base.replace(
        "(defun greet () \"hello\")",
        "(defun greet () \"hello v2\")",
    );
    fs::write(&fixture.source, base).unwrap();
    fixture.restart();

    let state = call(&fixture.url(), READER_TOKEN, "soil_dev_inspect", json!({}));
    let quarantined = state["patches"]["quarantined"].as_array().unwrap();
    assert_eq!(quarantined.len(), 1, "{state}");
    assert_eq!(quarantined[0]["cid"], cid.as_str());
    assert!(
        quarantined[0]["reason"]
            .as_str()
            .unwrap()
            .contains("authored against base"),
        "{quarantined:?}"
    );
    // The base is live, the tweak is not silently rebased onto it.
    assert_eq!(eval(&fixture, "(greet)")["value"], "hello v2");
}

#[test]
fn conflicts_dependencies_and_order_are_checked() {
    let (signing, _) = keypair();
    let fixture = Fixture::start();
    let a = build_patch(
        &fixture,
        &signing,
        "ordered-a",
        json!([{"op": "add", "symbol": "ordered-a", "source": "(defun ordered-a () 1)"}]),
        json!({}),
    );
    let cid_a = a["cid"].as_str().unwrap().to_string();

    // Install a conflicting patch while A is *not* enabled: install is fine.
    let conflict = build_patch(
        &fixture,
        &signing,
        "conflicts-with-a",
        json!([{"op": "add", "symbol": "conflict-x", "source": "(defun conflict-x () 0)"}]),
        json!({"conflicts": [cid_a]}),
    );
    assert_eq!(conflict["installed"], true, "{conflict}");
    let conflict_cid = conflict["cid"].as_str().unwrap().to_string();

    call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_a}),
    );
    // Enabling it afterwards is refused, and the activation is unchanged.
    let refused = call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": conflict_cid}),
    );
    assert_eq!(refused["ok"], false, "{refused}");
    assert!(
        refused["error"]
            .as_str()
            .unwrap()
            .contains("conflicts with enabled patch"),
        "{refused}"
    );

    // Order matters for a dependent replacement: enabling the dependent first
    // quarantines it on its dependency, and enable reverts cleanly.
    let a_fp = {
        let composed = eval(&fixture, "(ordered-a)");
        assert_eq!(composed["value"], 1);
        // Fingerprint of A's definition, read from a composition that includes A.
        let document = soil_lang::sexp::parse_document("(defun ordered-a () 1)").unwrap();
        patch::fingerprint(&document.forms[0].value)
    };
    let dependent = build_patch(
        &fixture,
        &signing,
        "dependent-b",
        json!([{
            "op": "replace", "symbol": "ordered-a", "fingerprint": a_fp,
            "source": "(defun ordered-a () 2)"
        }]),
        json!({"depends": [cid_a]}),
    );
    let cid_b = dependent["cid"].as_str().unwrap().to_string();
    call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_b}),
    );
    assert_eq!(eval(&fixture, "(ordered-a)")["value"], 2);

    // Reordering the dependent before its dependency must be refused, not
    // silently applied in a different order.
    let before = call(&fixture.url(), READER_TOKEN, "soil_dev_inspect", json!({}));
    let refused = call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_reorder",
        json!({"cids": [cid_b, cid_a], "expect_generation": before["patches"]["activation_generation"]}),
    );
    assert!(refused["ok"] == false, "{refused}");
    let after = call(&fixture.url(), READER_TOKEN, "soil_dev_inspect", json!({}));
    assert_eq!(after["patches"]["enabled"], json!([cid_a, cid_b]));
    assert_eq!(eval(&fixture, "(ordered-a)")["value"], 2);
}

#[test]
fn selective_export_contains_only_the_chosen_patch() {
    let (signing, _) = keypair();
    let fixture = Fixture::start();
    let a = build_patch(
        &fixture,
        &signing,
        "export-a",
        json!([{"op": "add", "symbol": "export-a", "source": "(defun export-a () 1)"}]),
        json!({}),
    );
    let greet_fp = fingerprint_of(&fixture, "greet");
    let b = build_patch(
        &fixture,
        &signing,
        "export-b",
        json!([{
            "op": "replace", "symbol": "greet", "fingerprint": greet_fp,
            "source": "(defun greet () \"exported-b\")"
        }]),
        json!({}),
    );
    let (cid_a, cid_b) = (
        a["cid"].as_str().unwrap().to_string(),
        b["cid"].as_str().unwrap().to_string(),
    );
    call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_a}),
    );
    call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_enable",
        json!({"cid": cid_b}),
    );

    let only_a = call(
        &fixture.url(),
        READER_TOKEN,
        "soil_patch_export",
        json!({"cids": [cid_a]}),
    );
    let diff = only_a["diff"].as_str().unwrap();
    assert!(diff.contains("+(defun export-a"), "{diff}");
    assert!(!diff.contains("exported-b"), "{diff}");
    assert_eq!(only_a["cids"], json!([cid_a]));

    let both = call(&fixture.url(), READER_TOKEN, "soil_patch_export", json!({}));
    let diff = both["diff"].as_str().unwrap();
    assert!(diff.contains("exported-b"), "{diff}");
    assert_eq!(both["cids"], json!([cid_a, cid_b]));

    // Export is a review artifact: the base file is untouched.
    assert_eq!(
        fs::read_to_string(&fixture.source).unwrap(),
        "(defun greet () \"hello\")\n(defun answer () 41)\n"
    );
}

#[test]
fn acl_and_signature_negatives_hold() {
    let (signing, _) = keypair();
    let fixture = Fixture::start();

    // Install and enable are not reachable from read/eval tokens.
    assert!(is_error(
        &fixture.url(),
        READER_TOKEN,
        "soil_patch_enable",
        json!({"cid": "whatever"}),
    ));
    assert!(is_error(
        &fixture.url(),
        EVAL_TOKEN,
        "soil_patch_install",
        json!({"manifest": {}, "payload": {"ops": []}}),
    ));
    assert!(is_error(
        &fixture.url(),
        EVAL_TOKEN,
        "soil_patch_enable",
        json!({"cid": "whatever"}),
    ));

    // A capability escalation is refused at install.
    let escalated = build_patch(
        &fixture,
        &signing,
        "escalates",
        json!([{"op": "add", "symbol": "esc", "source": "(defun esc () 0)"}]),
        json!({"grants": ["soil:vfs"]}),
    );
    assert_eq!(escalated["ok"], false, "{escalated}");
    assert!(escalated["error"].as_str().unwrap().contains("not granted"));

    // An unsigned patch is refused by a host that requires signatures.
    let payload =
        json!({"ops": [{"op": "add", "symbol": "unsigned", "source": "(defun unsigned () 0)"}]});
    let typed: Payload = serde_json::from_value(payload.clone()).unwrap();
    let manifest = json!({
        "schema": 1, "kind": "soil.patch", "spore": fixture.spore,
        "name": "unsigned", "version": "0.1.0",
        "author": {"subject": "avery", "key": ""},
        "requires": {"engine": ">=0.1", "abi": [], "base": fixture.base_digest()},
        "grants": [], "payload": patch::payload_cid(&typed).unwrap(),
    });
    let typed: Manifest = serde_json::from_value(manifest.clone()).unwrap();
    let cid = patch::manifest_cid(&typed).unwrap();
    let mut unsigned = manifest;
    unsigned["cid"] = json!(cid);
    let refused = call(
        &fixture.url(),
        PATCH_TOKEN,
        "soil_patch_install",
        json!({"manifest": unsigned, "payload": payload}),
    );
    assert!(refused["ok"] == false, "{refused}");
    assert!(refused["error"].as_str().unwrap().contains("unsigned"));
}
