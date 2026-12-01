//! The canonical soil:agents binding is host state, not a second parser.
//!
//! This exercises the exact path the HTTP linker uses: one AgentBackend in the
//! WasiHost, observe mapped to the WIT 0.2 records, and control/metrics gated
//! separately. The fixture backend is the canonical scripted cast in
//! `soil-agent-host`; no fleet process is read directly.

use soil::agents::{control, metrics, observe};
use soil::{WasiHost, WasiHostBuilder, WasiHostPolicy};
use soil_agent_host::FixtureAgents;

fn host() -> WasiHost {
    WasiHostBuilder::new(WasiHostPolicy::default())
        .agents(Box::new(FixtureAgents::new()))
        .build()
        .expect("agent host")
}

#[test]
fn observe_returns_the_real_normalized_roster() {
    let mut host = host();
    let agents = <WasiHost as observe::Host>::agents(&mut host).expect("observe roster");
    assert!(!agents.is_empty(), "the canonical fixture has a cast");
    assert!(
        agents
            .iter()
            .any(|agent| agent.phase == soil::agents::types::Phase::NeedsYou)
    );
    let first = agents[0].clone();
    assert!(!first.id.is_empty());
    assert!(!first.harness.is_empty());
    assert!(!first.title.is_empty());
    let one = <WasiHost as observe::Host>::get(&mut host, first.id.clone()).expect("get");
    assert_eq!(one.id, first.id);
    let page =
        <WasiHost as observe::Host>::transcript(&mut host, first.id, None, 8).expect("transcript");
    assert!(!page.turns.is_empty());
}

#[test]
fn control_is_not_granted_by_observe_alone() {
    let mut host = host();
    assert!(!<WasiHost as control::Host>::interrupt(&mut host, "missing".into()).is_ok());
    assert!(<WasiHost as metrics::Host>::stats(&mut host, None, None).is_err());

    let mut host = WasiHostBuilder::new(WasiHostPolicy::default())
        .agents(Box::new(FixtureAgents::new()))
        .agents_metrics(true)
        .build()
        .expect("agent host");
    let mut control_only = WasiHostBuilder::new(WasiHostPolicy::default())
        .agents(Box::new(FixtureAgents::new()))
        .agents_observe(false)
        .agents_control(true)
        .build()
        .expect("agent host");
    assert!(<WasiHost as observe::Host>::agents(&mut control_only).is_err());
    assert!(<WasiHost as control::Host>::interrupt(&mut control_only, "op-7f3a".into()).is_ok());

    let mut metric_host = WasiHostBuilder::new(WasiHostPolicy::default())
        .agents(Box::new(FixtureAgents::new()))
        .agents_metrics(true)
        .build()
        .expect("agent host");
    let report = <WasiHost as metrics::Host>::stats(&mut metric_host, None, None).expect("metrics");
    assert!(report.agents >= 1);
}
