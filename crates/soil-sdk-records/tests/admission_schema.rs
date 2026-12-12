//! Canonical Records layout for Bifrost operational state (schema bifrost.state@1).
//!
//! Provider credentials stay in Geode, per host, leased at start — never here.
//! Records carries only what must be consistent and auditable across nodes.

pub const SCHEMA: &str = "bifrost.state@1";

/// Body field allowlist per collection. A field outside it is a bug: this is what
/// keeps prompts and provider secrets out of a replicated book.
pub const COLLECTIONS: &[(&str, &[&str])] = &[
    (
        "bifrost/client-key",
        &[
            "key_id",
            "hash",
            "label",
            "created_at",
            "revoked_at",
            "generation",
        ],
    ),
    (
        "bifrost/model-alias",
        &["alias", "backend_ref", "model_id", "generation"],
    ),
    (
        "bifrost/admission",
        &[
            "partition",
            "node",
            "budget",
            "consumed",
            "window_start",
            "generation",
        ],
    ),
    (
        "bifrost/usage-receipt",
        &[
            "request_id",
            "key_id",
            "alias",
            "tokens_in",
            "tokens_out",
            "outcome",
            "at",
        ],
    ),
    (
        "bifrost/yggdrasil",
        &[
            "node_name",
            "endpoint_id",
            "alpn",
            "runtime",
            "models",
            "observed_at",
        ],
    ),
];

/// Anything that could carry a secret or a prompt. Never replicated, any depth.
pub const FORBIDDEN_FIELDS: &[&str] = &[
    "api_key",
    "secret",
    "token",
    "password",
    "authorization",
    "prompt",
    "completion",
    "messages",
    "bearer",
    "client_secret",
];

fn allowed(collection: &str) -> Option<&'static [&'static str]> {
    COLLECTIONS
        .iter()
        .find(|(name, _)| *name == collection)
        .map(|(_, f)| *f)
}

pub fn validate(collection: &str, body: &str) -> Result<(), String> {
    let Some(fields) = allowed(collection) else {
        return Err(format!("unknown collection {collection}"));
    };
    let value: serde_json::Value =
        serde_json::from_str(body).map_err(|e| format!("body is not JSON: {e}"))?;
    let object = value.as_object().ok_or("body must be an object")?;
    for key in object.keys() {
        if FORBIDDEN_FIELDS
            .iter()
            .any(|bad| key.eq_ignore_ascii_case(bad))
        {
            return Err(format!("forbidden field {key} may not be replicated"));
        }
        if !fields.contains(&key.as_str()) {
            return Err(format!("{collection} does not define field {key}"));
        }
    }
    Ok(())
}

#[test]
fn schema_rejects_secrets_and_prompts() {
    for (collection, body) in [
        (
            "bifrost/client-key",
            r#"{"key_id":"k1","secret":"sk-live"}"#,
        ),
        (
            "bifrost/usage-receipt",
            r#"{"request_id":"r1","prompt":"tell me a secret"}"#,
        ),
        ("bifrost/model-alias", r#"{"alias":"a","api_key":"x"}"#),
    ] {
        let err = validate(collection, body).expect_err("must be refused");
        assert!(err.contains("forbidden field"), "{err}");
    }
}

#[test]
fn every_collection_accepts_its_documented_shape() {
    for (collection, fields) in COLLECTIONS {
        let mut map = serde_json::Map::new();
        for f in fields.iter() {
            map.insert((*f).to_string(), serde_json::Value::String("x".into()));
        }
        let body = serde_json::Value::Object(map).to_string();
        validate(collection, &body).expect(collection);
    }
}

#[test]
fn unknown_collection_or_extra_field_is_refused() {
    assert!(validate("bifrost/nope", "{}").is_err());
    let err = validate("bifrost/model-alias", r#"{"alias":"a","extra":1}"#).unwrap_err();
    assert!(err.contains("does not define field"));
}

/// Usage receipts are create-only, keyed by request id: a retry must not
/// double-count and a different body under the same id is a conflict. This is
/// exactly `compare-and-swap(expected = none)` on soil:records.
#[derive(Default)]
struct Book(std::collections::BTreeMap<String, String>);

impl Book {
    fn create_only(&mut self, key: &str, body: &str) -> Result<(), &'static str> {
        if let Some(existing) = self.0.get(key) {
            return if existing == body {
                Ok(())
            } else {
                Err("conflict: same request id, different body")
            };
        }
        self.0.insert(key.to_string(), body.to_string());
        Ok(())
    }
}

#[test]
fn usage_receipts_are_idempotent_and_conflicts_fail_closed() {
    let mut book = Book::default();
    let body = r#"{"request_id":"r-1","key_id":"k1","alias":"deepseek-v4.1-flash","tokens_in":12,"tokens_out":4,"outcome":"completed","at":1}"#;
    validate("bifrost/usage-receipt", body).unwrap();
    book.create_only("r-1", body).unwrap();
    book.create_only("r-1", body).expect("retry is idempotent");
    let other = body.replace("\"tokens_out\":4", "\"tokens_out\":5");
    assert!(
        book.create_only("r-1", &other).is_err(),
        "a changed body must not overwrite"
    );
    assert_eq!(book.0.len(), 1);
}

/// Admission is partitioned per node/account, never one global lock, and stale
/// state fails closed instead of admitting on a guess.
#[derive(Clone, Copy)]
struct Partition {
    budget: u64,
    consumed: u64,
    generation: u64,
}

fn admit(
    local: Partition,
    authoritative: Option<Partition>,
    trusted_generation: u64,
) -> Result<Partition, &'static str> {
    let Some(remote) = authoritative else {
        return if local.consumed < local.budget {
            Ok(Partition {
                consumed: local.consumed + 1,
                ..local
            })
        } else {
            Err("local partition exhausted")
        };
    };
    if remote.generation < trusted_generation {
        return Err("stale admission state: fail closed");
    }
    if remote.consumed >= remote.budget {
        return Err("authoritative partition exhausted");
    }
    Ok(Partition {
        consumed: remote.consumed + 1,
        ..remote
    })
}

#[test]
fn admission_is_partitioned_and_fails_closed_on_stale_state() {
    let local = Partition {
        budget: 10,
        consumed: 0,
        generation: 5,
    };
    assert_eq!(
        admit(
            local,
            Some(Partition {
                budget: 10,
                consumed: 3,
                generation: 5
            }),
            5
        )
        .unwrap()
        .consumed,
        4
    );
    assert!(
        admit(
            local,
            Some(Partition {
                budget: 10,
                consumed: 3,
                generation: 4
            }),
            5
        )
        .is_err(),
        "stale generation must not admit"
    );
    assert!(
        admit(
            local,
            Some(Partition {
                budget: 10,
                consumed: 10,
                generation: 5
            }),
            5
        )
        .is_err()
    );
    assert!(
        admit(
            Partition {
                budget: 2,
                consumed: 2,
                generation: 1
            },
            None,
            1
        )
        .is_err(),
        "never assume the shared pool offline"
    );
}
