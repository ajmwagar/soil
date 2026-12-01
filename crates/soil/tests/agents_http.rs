//! The WASI HTTP linker actually links `soil:agents`.
//!
//! The guest is a tiny Rust component at `fixtures/agents-http.wasm`, built
//! from `fixtures/agents-http` (WIT world: import soil:agents/observe, export
//! wasi:http/incoming-handler). It answers `/healthz` and a roster line. The
//! host is the same `WasiHostBuilder`/`HttpService` used by `soil spore run
//! --surface http`; the backend is the canonical FixtureAgents, not a fleet
//! parser.

use std::sync::Arc;

use soil::agents::{observe, types};
use soil::{HttpService, WasiHostBuilder, WasiHostPolicy};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};

#[tokio::test]
async fn wasi_http_guest_reads_a_real_roster_over_the_wire() {
    let listener = TcpListener::bind("127.0.0.1:0").await.expect("bind");
    let address = listener.local_addr().expect("address");
    let builder = WasiHostBuilder::new(WasiHostPolicy::default())
        .agents(Box::new(soil_agent_host::FixtureAgents::new()));
    let service = HttpService::from_bytes(include_bytes!("fixtures/agents-http.wasm"), builder)
        .expect("compile the agent HTTP guest");
    let service = Arc::new(service);
    let server = tokio::spawn(async move {
        let _ = service.serve(listener).await;
    });

    let health = get(address, "/healthz").await;
    assert_eq!(health, "ok");
    let roster = get(address, "/roster").await;
    assert!(roster.starts_with("agents="), "{roster}");
    assert!(
        roster.contains("op-7f3a"),
        "real fixture roster was not projected: {roster}"
    );

    server.abort();
}

async fn get(address: std::net::SocketAddr, path: &str) -> String {
    let mut stream = TcpStream::connect(address).await.expect("connect");
    stream
        .write_all(
            format!("GET {path} HTTP/1.1\r\nhost: localhost\r\nconnection: close\r\n\r\n")
                .as_bytes(),
        )
        .await
        .expect("request");
    let mut bytes = Vec::new();
    stream.read_to_end(&mut bytes).await.expect("response");
    let text = String::from_utf8_lossy(&bytes);
    let body = text.split("\r\n\r\n").nth(1).unwrap_or_default();
    // HttpService/guest bodies are chunked. Decode the small chunk stream
    // without pulling an HTTP client into the test.
    let mut out = String::new();
    let mut rest = body;
    loop {
        let Some((line, tail)) = rest.split_once("\r\n") else {
            break;
        };
        let Ok(size) = usize::from_str_radix(line.trim(), 16) else {
            break;
        };
        if size == 0 {
            break;
        }
        if tail.len() < size {
            break;
        }
        out.push_str(&tail[..size]);
        rest = tail[size..].strip_prefix("\r\n").unwrap_or(&tail[size..]);
    }
    if out.is_empty() {
        body.to_string()
    } else {
        out
    }
}

/// A direct read through the same host trait is the same mapping the linker
/// uses; this keeps the assertion independent of HTTP framing.
#[test]
fn observe_maps_the_canonical_backend() {
    let mut host = WasiHostBuilder::new(WasiHostPolicy::default())
        .agents(Box::new(soil_agent_host::FixtureAgents::new()))
        .build()
        .expect("host");
    let roster = <soil::WasiHost as observe::Host>::agents(&mut host).expect("roster");
    assert!(roster.iter().any(|agent| agent.id == "op-7f3a"));
    assert!(
        roster
            .iter()
            .any(|agent| agent.phase == types::Phase::NeedsYou)
    );
}
