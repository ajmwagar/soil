//! Parse-level validation for the *proposed* `soil:vpn` VPN profile plugin
//! contract. It lives under `wit/proposals/` until host implementation and
//! qualification are reviewed.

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
    for interface in ["types", "profile-plugin"] {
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
}
