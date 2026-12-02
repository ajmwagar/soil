// SPDX-License-Identifier: MIT OR Apache-2.0
//! Author a signed `soil.patch` manifest from a payload, for dev images.
//!
//! ```sh
//! sign_patch dev.demo canary-a <base-sha256> payload.json <32-byte-seed-hex>
//! ```
//!
//! Prints the manifest on stdout and the public key on stderr. The seed is a
//! development key: production patches sign with the author's own key, and the
//! server only trusts keys named with `--trust-patch-key`.

use std::env;
use std::fs;

use ed25519_dalek::{Signer, SigningKey};
use soil_lang::patch::{self, Manifest, Payload};

fn manifest_placeholder(spore: &str, name: &str, base: &str) -> Manifest {
    Manifest {
        schema: patch::PATCH_SCHEMA,
        kind: patch::PATCH_KIND.into(),
        spore: spore.into(),
        name: name.into(),
        version: "0.1.0".into(),
        author: patch::Author {
            subject: "canary".into(),
            key: String::new(),
        },
        requires: patch::Requires {
            engine: ">=0.1".into(),
            abi: Vec::new(),
            base: base.into(),
        },
        grants: Vec::new(),
        depends: Vec::new(),
        conflicts: Vec::new(),
        order: 10,
        payload: String::new(),
        tests: Vec::new(),
        cid: String::new(),
        signature: None,
    }
}

fn main() -> anyhow::Result<()> {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.len() != 5 && args.len() != 6 {
        anyhow::bail!(
            "usage: sign_patch SPORE NAME BASE_SHA256 PAYLOAD.json SEED_HEX [OVERRIDES.json]"
        );
    }
    let (spore, name, base, payload_path, seed_hex) =
        (&args[0], &args[1], &args[2], &args[3], &args[4]);
    let seed: [u8; 32] = {
        if seed_hex.len() != 64 {
            anyhow::bail!("seed must be 64 hex characters");
        }
        let mut bytes = [0u8; 32];
        for (index, byte) in bytes.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&seed_hex[index * 2..index * 2 + 2], 16)?;
        }
        bytes
    };
    let signing = SigningKey::from_bytes(&seed);
    let public = signing
        .verifying_key()
        .as_bytes()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect::<String>();
    if let Some(path) = args.get(5) {
        // Overrides may set grants, depends, conflicts, order, tests, requires.
        let overrides: serde_json::Value = serde_json::from_slice(&fs::read(path)?)?;
        let overrides = overrides
            .as_object()
            .ok_or_else(|| anyhow::anyhow!("overrides must be a JSON object"))?;
        let mut value = serde_json::to_value(&manifest_placeholder(spore, name, base))?;
        for (key, entry) in overrides {
            value[key.clone()] = entry.clone();
        }
        let mut manifest: Manifest = serde_json::from_value(value)?;
        let payload: Payload = serde_json::from_slice(&fs::read(payload_path)?)?;
        manifest.payload = patch::payload_cid(&payload)?;
        let body = serde_json::to_vec(&patch::manifest_body(&manifest)?)?;
        manifest.cid = patch::cid_of_value(&patch::manifest_body(&manifest)?)?;
        manifest.author.key = public.clone();
        let body = serde_json::to_vec(&patch::manifest_body(&manifest)?)?;
        manifest.cid = patch::cid_of_value(&patch::manifest_body(&manifest)?)?;
        let signature = signing.sign(&body);
        manifest.signature = Some(patch::SignatureBlock {
            alg: "ed25519".into(),
            key: public.clone(),
            sig: signature
                .to_bytes()
                .iter()
                .map(|byte| format!("{byte:02x}"))
                .collect(),
        });
        eprintln!("{public}");
        println!("{}", serde_json::to_string_pretty(&manifest)?);
        return Ok(());
    }
    let payload: Payload = serde_json::from_slice(&fs::read(payload_path)?)?;
    let payload_cid = patch::payload_cid(&payload)?;
    let mut manifest = Manifest {
        schema: patch::PATCH_SCHEMA,
        kind: patch::PATCH_KIND.into(),
        spore: spore.clone(),
        name: name.clone(),
        version: "0.1.0".into(),
        author: patch::Author {
            subject: "canary".into(),
            key: public.clone(),
        },
        requires: patch::Requires {
            engine: ">=0.1".into(),
            abi: Vec::new(),
            base: base.clone(),
        },
        grants: Vec::new(),
        depends: Vec::new(),
        conflicts: Vec::new(),
        order: 10,
        payload: payload_cid,
        tests: Vec::new(),
        cid: String::new(),
        signature: None,
    };
    let body = serde_json::to_vec(&patch::manifest_body(&manifest)?)?;
    manifest.cid = patch::cid_of_value(&patch::manifest_body(&manifest)?)?;
    let signature = signing.sign(&body);
    manifest.signature = Some(patch::SignatureBlock {
        alg: "ed25519".into(),
        key: public.clone(),
        sig: signature
            .to_bytes()
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect(),
    });
    eprintln!("{public}");
    println!("{}", serde_json::to_string_pretty(&manifest)?);
    Ok(())
}
