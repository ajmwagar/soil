//! Parse-level validation for the *proposed* `soil:tracker` contract.
//!
//! Lives under `wit/proposals/` so it is not claimed as a reviewed contract in
//! `soil_abi::CONTRACTS`. This keeps the proposed package/interface names stable
//! while the tracker/discovery contract is reviewed.

use wit_parser::Resolve;

const WIT: &str = include_str!("../../../wit/proposals/soil-tracker.wit");

#[test]
fn proposed_soil_tracker_contract_is_valid_wit() {
    let mut resolve = Resolve::default();
    let id = resolve
        .push_str("wit/proposals/soil-tracker.wit", WIT)
        .unwrap_or_else(|error| panic!("soil:tracker proposal must be valid WIT: {error}"));
    let package = &resolve.packages[id];
    assert_eq!(package.name.to_string(), "soil:tracker@0.1.0");

    for interface in ["types", "discovery", "library", "state", "control", "authorization", "settings", "signals"] {
        assert!(
            package.interfaces.contains_key(interface),
            "proposal is missing interface `{interface}`"
        );
    }

    let discovery = &resolve.interfaces[package.interfaces["discovery"]];
    for function in ["search", "lookup", "map-editions"] {
        assert!(discovery.functions.contains_key(function), "discovery is missing `{function}`");
    }

    let settings = &resolve.interfaces[package.interfaces["settings"]];
    for function in ["providers", "search-provider"] {
        assert!(settings.functions.contains_key(function), "settings is missing `{function}`");
    }

    let library = &resolve.interfaces[package.interfaces["library"]];
    for function in ["import-export", "plan-sync", "apply-sync", "conflicts", "resolve-conflict"] {
        assert!(library.functions.contains_key(function), "library is missing `{function}`");
    }

    let state = &resolve.interfaces[package.interfaces["state"]];
    for function in ["watchlist", "ratings", "progress", "history", "resume"] {
        assert!(state.functions.contains_key(function), "state is missing `{function}`");
    }

    let control = &resolve.interfaces[package.interfaces["control"]];
    for function in ["set-watchlist", "rate", "set-progress", "record-consumption"] {
        assert!(control.functions.contains_key(function), "control is missing `{function}`");
    }

    let authorization = &resolve.interfaces[package.interfaces["authorization"]];
    for function in ["links", "authorize", "revoke"] {
        assert!(authorization.functions.contains_key(function), "authorization is missing `{function}`");
    }

    let signals = &resolve.interfaces[package.interfaces["signals"]];
    assert!(signals.functions.contains_key("candidates"), "signals is missing `candidates`");
}
