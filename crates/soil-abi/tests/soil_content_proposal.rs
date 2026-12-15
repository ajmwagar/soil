//! Parse-level validation for the *proposed* `soil:content` contract.
//!
//! The proposal lives under `wit/proposals/`, not `wit/`, so it is not claimed
//! as a reviewed contract in `soil_abi::CONTRACTS` yet. This test proves the
//! file is well-formed WIT and keeps the proposed package/interface names
//! stable while the contract is reviewed.

use wit_parser::Resolve;

const WIT: &str = include_str!("../../../wit/proposals/soil-content.wit");

#[test]
fn proposed_soil_content_contract_is_valid_wit() {
    let mut resolve = Resolve::default();
    let id = resolve
        .push_str("wit/proposals/soil-content.wit", WIT)
        .unwrap_or_else(|error| panic!("soil:content proposal must be valid WIT: {error}"));
    let package = &resolve.packages[id];
    assert_eq!(package.name.to_string(), "soil:content@0.1.0");

    for interface in ["types", "catalog", "placement", "session", "acquisition"] {
        assert!(
            package.interfaces.contains_key(interface),
            "proposal is missing interface `{interface}`"
        );
    }

    let catalog = &resolve.interfaces[package.interfaces["catalog"]];
    for function in [
        "contents",
        "get",
        "variants",
        "resolve",
        "resolve-variant",
        "intent",
        "subscribe",
    ] {
        assert!(
            catalog.functions.contains_key(function),
            "catalog is missing `{function}`"
        );
    }

    let placement = &resolve.interfaces[package.interfaces["placement"]];
    for function in ["pin", "unpin", "replicate"] {
        assert!(
            placement.functions.contains_key(function),
            "placement is missing `{function}`"
        );
    }

    let session = &resolve.interfaces[package.interfaces["session"]];
    assert!(
        session.functions.contains_key("open"),
        "session is missing `open`"
    );

    let acquisition = &resolve.interfaces[package.interfaces["acquisition"]];
    assert!(
        acquisition.types.contains_key("acquired-file"),
        "acquisition is missing `acquired-file`"
    );
    for function in [
        "add-torrent",
        "add-magnet",
        "status",
        "statuses",
        "start",
        "start-pending",
        "pause",
        "resume",
        "cancel",
    ] {
        assert!(
            acquisition.functions.contains_key(function),
            "acquisition is missing `{function}`"
        );
    }
}
