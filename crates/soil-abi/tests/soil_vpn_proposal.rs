//! Parse-level validation for the `soil:vpn` VPN profile plugin and live-image
//! IPC contract. The host implementation and native prerequisite live in the
//! Loam host; this test keeps the canonical WIT proposal parseable and pinned.

use wit_parser::Resolve;

const WIT: &str = include_str!("../../../wit/proposals/soil-vpn.wit");

#[test]
fn proposed_soil_vpn_plugin_contract_is_valid_wit() {
    let mut resolve = Resolve::default();
    let id = resolve
        .push_str("wit/proposals/soil-vpn.wit", WIT)
        .unwrap_or_else(|error| panic!("soil:vpn proposal must be valid WIT: {error}"));
    let package = &resolve.packages[id];
    assert_eq!(package.name.to_string(), "soil:vpn@0.1.0");
    for interface in ["types", "profile-plugin", "ipc"] {
        assert!(
            package.interfaces.contains_key(interface),
            "proposal is missing interface `{interface}`"
        );
    }
    let types = &resolve.interfaces[package.interfaces["types"]];
    for record in [
        "profile",
        "endpoint",
        "leak-probe",
        "attestation",
        "status",
    ] {
        assert!(types.types.contains_key(record), "types is missing `{record}`");
    }
    let plugin = &resolve.interfaces[package.interfaces["profile-plugin"]];
    for function in ["validate", "start", "stop", "inspect", "qualify"] {
        assert!(
            plugin.functions.contains_key(function),
            "profile-plugin is missing `{function}`"
        );
    }
    let ipc = &resolve.interfaces[package.interfaces["ipc"]];
    for record in [
        "submit-request",
        "request",
        "submitted",
        "reply",
        "lease",
        "attestation",
        "broker-status",
    ] {
        assert!(ipc.types.contains_key(record), "ipc is missing `{record}`");
    }
    for function in [
        "submit",
        "poll",
        "cancel",
        "renew-lease",
        "revoke-lease",
        "qualify-provider",
        "heartbeat",
        "next-request",
        "complete-request",
        "broker-state",
    ] {
        assert!(
            ipc.functions.contains_key(function),
            "ipc is missing `{function}`"
        );
    }
    for world in ["host", "guest"] {
        assert!(
            package.worlds.contains_key(world),
            "proposal is missing world `{world}`"
        );
    }
}
