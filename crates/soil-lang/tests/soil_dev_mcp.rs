// SPDX-License-Identifier: MIT OR Apache-2.0
//! End-to-end tests for `soil-dev-mcp`: real process, real MCP, real file.
//!
//! These tests are the acceptance evidence for the dev-image vertical. They
//! spawn the binary on a loopback port, speak JSON-RPC over HTTP with one
//! bearer token per subject, and assert that permissions, the step budget, the
//! compare-and-swap, rollback, and the audit trail behave as documented.

use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};

struct DevServer {
    child: Child,
    url: String,
}

impl Drop for DevServer {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

struct Fixture {
    dir: PathBuf,
    source: PathBuf,
    audit: PathBuf,
    server: DevServer,
}

const READER: &str = "aaaaaaaaaaaaaaaa-reader";
const EVALLER: &str = "bbbbbbbbbbbbbbbb-eval";
const STAGER: &str = "cccccccccccccccc-stage";
const APPLIER: &str = "dddddddddddddddd-apply";

fn start() -> Fixture {
    let dir = std::env::temp_dir().join(format!(
        "soil-dev-mcp-test-{}-{}",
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
        "(defun answer () 41)\n(defun label (n) (str \"n=\" n))\n",
    )
    .unwrap();
    let audit = dir.join("audit.jsonl");
    let mut child = Command::new(env!("CARGO_BIN_EXE_soil-dev-mcp"))
        .arg("--source")
        .arg(&source)
        .arg("--listen")
        .arg("127.0.0.1:0")
        .arg("--instance")
        .arg("canary")
        .arg("--enable-apply")
        .arg("--steps")
        .arg("2000")
        .arg("--timeout-ms")
        .arg("250")
        .arg("--audit")
        .arg(&audit)
        .arg("--subject")
        .arg(format!("reader:read:{READER}"))
        .arg("--subject")
        .arg(format!("evaller:eval:{EVALLER}"))
        .arg("--subject")
        .arg(format!("stager:stage:{STAGER}"))
        .arg("--subject")
        .arg(format!("applier:apply:{APPLIER}"))
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("spawn soil-dev-mcp");
    let stdout = child.stdout.take().expect("stdout");
    let mut reader = BufReader::new(stdout);
    let mut line = String::new();
    let mut url = String::new();
    for _ in 0..20 {
        line.clear();
        if reader.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        if let Some(address) = line.trim().strip_prefix("soil-dev-mcp: ") {
            url = address.to_string();
            break;
        }
    }
    assert!(url.starts_with("http://"), "no address in stdout: {line:?}");
    Fixture {
        dir,
        source,
        audit,
        server: DevServer { child, url },
    }
}

fn http(url: &str, token: &str, method: &str, params: serde_json::Value) -> serde_json::Value {
    let address = url.trim_start_matches("http://").trim_end_matches("/mcp");
    let mut stream = TcpStream::connect(address).expect("connect");
    let body = serde_json::json!({
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params,
    })
    .to_string();
    let request = format!(
        "POST /mcp HTTP/1.1\r\nHost: {address}\r\nAuthorization: Bearer {token}\r\n\
         Content-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    stream.write_all(request.as_bytes()).unwrap();
    let mut response = String::new();
    stream.read_to_string(&mut response).unwrap();
    let (head, body) = response.split_once("\r\n\r\n").expect("http response");
    if !head.starts_with("HTTP/1.1 200") {
        return serde_json::json!({"error": head.lines().next().unwrap_or("")});
    }
    serde_json::from_str(body).expect("json-rpc body")
}

fn call(url: &str, token: &str, tool: &str, arguments: serde_json::Value) -> serde_json::Value {
    let response = http(
        url,
        token,
        "tools/call",
        serde_json::json!({"name": tool, "arguments": arguments}),
    );
    response["result"]["structuredContent"].clone()
}

fn is_error(url: &str, token: &str, tool: &str, arguments: serde_json::Value) -> bool {
    let response = http(
        url,
        token,
        "tools/call",
        serde_json::json!({"name": tool, "arguments": arguments}),
    );
    response["result"]["isError"].as_bool().unwrap_or(false)
}

#[test]
fn mcp_negotiates_and_lists_the_six_tools() {
    let fixture = start();
    let response = http(
        &fixture.server.url,
        READER,
        "initialize",
        serde_json::json!({"clientInfo": {"name": "test", "version": "0"}}),
    );
    assert_eq!(response["result"]["serverInfo"]["name"], "soil-dev-mcp");
    let tools = http(
        &fixture.server.url,
        READER,
        "tools/list",
        serde_json::json!({}),
    );
    let names: Vec<&str> = tools["result"]["tools"]
        .as_array()
        .unwrap()
        .iter()
        .map(|tool| tool["name"].as_str().unwrap())
        .collect();
    for expected in [
        "soil_dev_inspect",
        "soil_dev_eval",
        "soil_dev_stage",
        "soil_dev_apply",
        "soil_dev_rollback",
        "soil_dev_export",
    ] {
        assert!(names.contains(&expected), "missing {expected}: {names:?}");
    }
}

#[test]
fn inspect_and_eval_read_the_live_image() {
    let fixture = start();
    let inspect = call(
        &fixture.server.url,
        READER,
        "soil_dev_inspect",
        serde_json::json!({}),
    );
    assert_eq!(inspect["instance"], "canary");
    assert_eq!(inspect["image"]["functions"][0], "answer");
    assert_eq!(inspect["image"]["revision"].as_str().unwrap().len(), 64);
    assert!(inspect["image"]["grants"].as_array().unwrap().is_empty());

    let evaluated = call(
        &fixture.server.url,
        EVALLER,
        "soil_dev_eval",
        serde_json::json!({"source": "(answer)"}),
    );
    assert_eq!(evaluated["value"], 41);
    assert!(evaluated["steps_used"].as_u64().unwrap() >= 1);
}

#[test]
fn a_runaway_evaluation_is_bounded_and_the_image_survives() {
    let fixture = start();
    let runaway = call(
        &fixture.server.url,
        EVALLER,
        "soil_dev_eval",
        serde_json::json!({"source": "(defun spin () (spin)) (spin)"}),
    );
    assert_eq!(runaway["ok"], false);
    let message = runaway["error"].as_str().unwrap();
    assert!(
        message.contains("budget exhausted") || message.contains("depth limit"),
        "unexpected refusal: {message}"
    );
    // The image is not wedged: a fresh call gets a fresh budget.
    let after = call(
        &fixture.server.url,
        EVALLER,
        "soil_dev_eval",
        serde_json::json!({"source": "(answer)"}),
    );
    assert_eq!(after["value"], 41);
}

#[test]
fn permissions_are_separate_per_subject() {
    let fixture = start();
    assert!(is_error(
        &fixture.server.url,
        READER,
        "soil_dev_eval",
        serde_json::json!({"source": "(answer)"}),
    ));
    assert!(is_error(
        &fixture.server.url,
        EVALLER,
        "soil_dev_stage",
        serde_json::json!({"content": "(defun answer () 1)"}),
    ));
    assert!(is_error(
        &fixture.server.url,
        STAGER,
        "soil_dev_apply",
        serde_json::json!({}),
    ));
    // A wrong bearer token never reaches a tool.
    let unauthorized = http(
        &fixture.server.url,
        "not-a-token",
        "tools/list",
        serde_json::json!({}),
    );
    assert!(unauthorized.get("error").is_some() || unauthorized.get("result").is_none());
}

#[test]
fn stage_apply_rollback_round_trip_a_source_patch() {
    let fixture = start();
    let before = fs::read_to_string(&fixture.source).unwrap();
    let before_revision = call(
        &fixture.server.url,
        READER,
        "soil_dev_inspect",
        serde_json::json!({}),
    )["image"]["revision"]
        .as_str()
        .unwrap()
        .to_string();

    // A stale base is refused, and nothing is staged.
    assert!(is_error(
        &fixture.server.url,
        STAGER,
        "soil_dev_stage",
        serde_json::json!({"content": "(defun answer () 42)", "base_revision": "00"}),
    ));

    let candidate =
        "(defun answer () 42)\n(defun label (n) (str \"n=\" n))\n(defun doubled (n) (* 2 n))\n";
    let staged = call(
        &fixture.server.url,
        STAGER,
        "soil_dev_stage",
        serde_json::json!({"content": candidate}),
    );
    assert_eq!(staged["staged"], true);
    let candidate_revision = staged["candidate"].as_str().unwrap().to_string();
    let diff = staged["diff"].as_str().unwrap();
    assert!(diff.contains("+(defun doubled"), "diff was: {diff:?}");

    // Staging writes nothing.
    assert_eq!(fs::read_to_string(&fixture.source).unwrap(), before);

    // Apply requires the apply permission and the process flag.
    assert!(is_error(
        &fixture.server.url,
        STAGER,
        "soil_dev_apply",
        serde_json::json!({}),
    ));
    let applied = call(
        &fixture.server.url,
        APPLIER,
        "soil_dev_apply",
        serde_json::json!({"candidate_revision": candidate_revision}),
    );
    assert_eq!(applied["applied"], true);
    assert_eq!(applied["revision"].as_str().unwrap().len(), 64);
    assert_ne!(applied["revision"], before_revision.as_str());
    assert_eq!(fs::read_to_string(&fixture.source).unwrap(), candidate);

    // The new definition is live in the same image, not a fresh process.
    let doubled = call(
        &fixture.server.url,
        EVALLER,
        "soil_dev_eval",
        serde_json::json!({"source": "(doubled 21)"}),
    );
    assert_eq!(doubled["value"], 42);
    let answer = call(
        &fixture.server.url,
        EVALLER,
        "soil_dev_eval",
        serde_json::json!({"source": "(answer)"}),
    );
    assert_eq!(answer["value"], 42);

    let rolled_back = call(
        &fixture.server.url,
        APPLIER,
        "soil_dev_rollback",
        serde_json::json!({}),
    );
    assert_eq!(rolled_back["rolled_back"], true);
    assert_eq!(rolled_back["revision"], before_revision.as_str());
    assert_eq!(fs::read_to_string(&fixture.source).unwrap(), before);

    let exported = call(
        &fixture.server.url,
        READER,
        "soil_dev_export",
        serde_json::json!({}),
    );
    assert_eq!(exported["revision"], before_revision.as_str());

    // Audit: every mutation is recorded, and no bearer token is.
    let audit = fs::read_to_string(&fixture.audit).unwrap();
    for op in [
        "\"open\"",
        "\"eval\"",
        "\"stage\"",
        "\"apply\"",
        "\"rollback\"",
    ] {
        assert!(audit.contains(op), "audit lacks {op}: {audit}");
    }
    for token in [READER, EVALLER, STAGER, APPLIER] {
        assert!(!audit.contains(token), "audit leaked a bearer token");
    }
    assert!(fixture.dir.exists());
}

#[cfg(unix)]
#[test]
fn a_subjects_file_must_be_private_and_is_accepted_when_it_is() {
    use std::os::unix::fs::PermissionsExt;

    let dir = std::env::temp_dir().join(format!("soil-dev-mcp-subjects-{}", std::process::id()));
    fs::create_dir_all(&dir).unwrap();
    let source = dir.join("image.soil");
    fs::write(&source, "(defun answer () 41)\n").unwrap();
    let subjects = dir.join("subjects.json");
    fs::write(
        &subjects,
        r#"{"subjects":[{"name":"reader","perms":["read"],"token":"eeeeeeeeeeeeeeee-reader"}]}"#,
    )
    .unwrap();

    fs::set_permissions(&subjects, fs::Permissions::from_mode(0o644)).unwrap();
    let refused = Command::new(env!("CARGO_BIN_EXE_soil-dev-mcp"))
        .arg("--source")
        .arg(&source)
        .arg("--subjects-file")
        .arg(&subjects)
        .arg("--listen")
        .arg("127.0.0.1:0")
        .output()
        .expect("run");
    assert!(!refused.status.success());
    let stderr = String::from_utf8_lossy(&refused.stderr);
    assert!(stderr.contains("0600"), "unexpected stderr: {stderr}");

    fs::set_permissions(&subjects, fs::Permissions::from_mode(0o600)).unwrap();
    let mut child = Command::new(env!("CARGO_BIN_EXE_soil-dev-mcp"))
        .arg("--source")
        .arg(&source)
        .arg("--subjects-file")
        .arg(&subjects)
        .arg("--listen")
        .arg("127.0.0.1:0")
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("spawn");
    let mut reader = BufReader::new(child.stdout.take().unwrap());
    let mut line = String::new();
    reader.read_line(&mut line).unwrap();
    let url = line.trim().trim_start_matches("soil-dev-mcp: ").to_string();
    assert!(url.starts_with("http://"));
    let inspect = call(
        &url,
        "eeeeeeeeeeeeeeee-reader",
        "soil_dev_inspect",
        serde_json::json!({}),
    );
    assert_eq!(inspect["instance"], "soil-dev");
    let _ = child.kill();
    let _ = child.wait();
}

#[test]
fn a_non_loopback_listen_is_refused_without_an_explicit_flag() {
    let dir = std::env::temp_dir().join(format!("soil-dev-mcp-listen-{}", std::process::id()));
    fs::create_dir_all(&dir).unwrap();
    let source = dir.join("image.soil");
    fs::write(&source, "(defun answer () 41)\n").unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_soil-dev-mcp"))
        .arg("--source")
        .arg(&source)
        .arg("--listen")
        .arg("0.0.0.0:18888")
        .output()
        .expect("run");
    assert!(!output.status.success());
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        stderr.contains("not loopback"),
        "unexpected stderr: {stderr}"
    );
}

#[test]
fn a_checkout_is_not_written_without_the_repo_flag() {
    let dir = std::env::temp_dir().join(format!("soil-dev-mcp-repo-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(dir.join(".git/refs/heads")).unwrap();
    fs::write(dir.join(".git/HEAD"), "ref: refs/heads/main\n").unwrap();
    fs::write(
        dir.join(".git/refs/heads/main"),
        "1111111111111111111111111111111111111111\n",
    )
    .unwrap();
    let source = dir.join("image.soil");
    fs::write(
        &source,
        "(defun answer () 41)\n(defun label (n) (str \"n=\" n))\n",
    )
    .unwrap();

    let mut child = Command::new(env!("CARGO_BIN_EXE_soil-dev-mcp"))
        .arg("--source")
        .arg(&source)
        .arg("--listen")
        .arg("127.0.0.1:0")
        .arg("--enable-apply")
        .arg("--subject")
        .arg("reader:read,stage,apply:ffffffffffffffff-test")
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("spawn");
    let mut reader = BufReader::new(child.stdout.take().unwrap());
    let mut line = String::new();
    reader.read_line(&mut line).unwrap();
    let url = line.trim().trim_start_matches("soil-dev-mcp: ").to_string();

    let exported = call(
        &url,
        "ffffffffffffffff-test",
        "soil_dev_export",
        serde_json::json!({}),
    );
    assert_eq!(exported["repo"]["head"], "ref: refs/heads/main");
    assert_eq!(
        exported["repo"]["commit"],
        "1111111111111111111111111111111111111111"
    );

    let staged = call(
        &url,
        "ffffffffffffffff-test",
        "soil_dev_stage",
        serde_json::json!({"content": "(defun answer () 42)\n(defun label (n) (str \"n=\" n))\n"}),
    );
    assert_eq!(staged["staged"], true);
    let refused = call(
        &url,
        "ffffffffffffffff-test",
        "soil_dev_apply",
        serde_json::json!({}),
    );
    let message = refused["error"].as_str().unwrap();
    assert!(
        message.contains("--allow-repo-write"),
        "unexpected refusal: {message}"
    );
    assert_eq!(
        fs::read_to_string(&source).unwrap(),
        "(defun answer () 41)\n(defun label (n) (str \"n=\" n))\n"
    );
    let _ = child.kill();
    let _ = child.wait();
}

#[test]
fn a_worktree_gitfile_binds_the_patch_to_its_commit() {
    let dir = std::env::temp_dir().join(format!("soil-dev-mcp-wt-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    let checkout = dir.join("checkout");
    let gitdir = dir.join("gitdir");
    fs::create_dir_all(&checkout).unwrap();
    fs::create_dir_all(&gitdir).unwrap();
    fs::write(
        checkout.join(".git"),
        format!("gitdir: {}\n", gitdir.display()),
    )
    .unwrap();
    fs::write(
        gitdir.join("HEAD"),
        "2222222222222222222222222222222222222222\n",
    )
    .unwrap();
    let source = checkout.join("image.soil");
    fs::write(&source, "(defun answer () 41)\n").unwrap();

    let mut child = Command::new(env!("CARGO_BIN_EXE_soil-dev-mcp"))
        .arg("--source")
        .arg(&source)
        .arg("--listen")
        .arg("127.0.0.1:0")
        .arg("--subject")
        .arg("reader:read:gggggggggggggggg-test")
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("spawn");
    let mut reader = BufReader::new(child.stdout.take().unwrap());
    let mut line = String::new();
    reader.read_line(&mut line).unwrap();
    let url = line.trim().trim_start_matches("soil-dev-mcp: ").to_string();
    let exported = call(
        &url,
        "gggggggggggggggg-test",
        "soil_dev_export",
        serde_json::json!({}),
    );
    assert_eq!(exported["repo"]["root"], checkout.display().to_string());
    assert_eq!(
        exported["repo"]["commit"],
        "2222222222222222222222222222222222222222"
    );
    let _ = child.kill();
    let _ = child.wait();
}
