//! Small command consumer for the installed `fpl:symbolic/math` plugin.
//!
//! It is the same capability the Journal uses. It does not contain a math
//! evaluator; Loam resolves the provider and links the native-sidecar adapter.

wit_bindgen::generate!({
    path: "wit",
    world: "guest",
    generate_all,
});

use fpl::symbolic::math::{self, Assignment, Error, Limits};
use serde_json::json;

struct Component;

fn limits() -> Limits {
    Limits {
        max_expression_bytes: 4096,
        max_result_bytes: 65536,
        max_terms: 512,
        timeout_ms: 5000,
    }
}

fn fail(error: Error) -> ! {
    println!("{}", json!({"ok": false, "error": format!("{error:?}")}));
    std::process::exit(2)
}

fn number(value: &str) -> f64 {
    value.parse::<f64>().unwrap_or_else(|_| fail(Error::Invalid))
}

impl exports::wasi::cli::run::Guest for Component {
    fn run() -> Result<(), ()> {
        let args: Vec<String> = std::env::args().skip(1).collect();
        if args.len() < 2 {
            fail(Error::Invalid);
        }
        let op = args[0].as_str();
        let expression = args[1].clone();
        let result = match op {
            "derivative" => {
                let variable = args.get(2).cloned().unwrap_or_else(|| "x".into());
                math::derivative(&expression, &variable, limits())
                    .map(|outcome| json!({
                        "ok": true, "op": op, "expression": outcome.expression,
                        "latex": outcome.latex,
                        "precision": match outcome.precision {
                            math::Precision::Exact => "exact",
                            math::Precision::Approximate => "approximate",
                        },
                        "numeric": outcome.numeric,
                    }))
                    .unwrap_or_else(|error| json!({"ok": false, "error": format!("{error:?}")}))
            }
            "simplify" => {
                math::simplify(&expression, limits())
                    .map(|outcome| json!({
                        "ok": true, "op": op, "expression": outcome.expression,
                        "latex": outcome.latex,
                        "precision": match outcome.precision {
                            math::Precision::Exact => "exact",
                            math::Precision::Approximate => "approximate",
                        },
                        "numeric": outcome.numeric,
                    }))
                    .unwrap_or_else(|error| json!({"ok": false, "error": format!("{error:?}")}))
            }
            "substitute" => {
                let variable = args.get(2).cloned().unwrap_or_else(|| "x".into());
                let replacement = args.get(3).cloned().unwrap_or_default();
                math::substitute(&expression, &variable, &replacement, limits())
                    .map(|outcome| json!({
                        "ok": true, "op": op, "expression": outcome.expression,
                        "latex": outcome.latex,
                        "precision": match outcome.precision {
                            math::Precision::Exact => "exact",
                            math::Precision::Approximate => "approximate",
                        },
                        "numeric": outcome.numeric,
                    }))
                    .unwrap_or_else(|error| json!({"ok": false, "error": format!("{error:?}")}))
            }
            "evaluate" => {
                let mut assignments = Vec::new();
                for item in &args[2..] {
                    if let Some((name, value)) = item.split_once('=') {
                        assignments.push(Assignment { name: name.into(), value: number(value) });
                    }
                }
                math::evaluate(&expression, &assignments, limits())
                    .map(|outcome| json!({
                        "ok": true, "op": op, "expression": outcome.expression,
                        "latex": outcome.latex,
                        "precision": match outcome.precision {
                            math::Precision::Exact => "exact",
                            math::Precision::Approximate => "approximate",
                        },
                        "numeric": outcome.numeric,
                    }))
                    .unwrap_or_else(|error| json!({"ok": false, "error": format!("{error:?}")}))
            }
            "sample" => {
                let variable = args.get(2).cloned().unwrap_or_else(|| "x".into());
                let start = number(args.get(3).map(String::as_str).unwrap_or("-3"));
                let end = number(args.get(4).map(String::as_str).unwrap_or("3"));
                let count = args.get(5).and_then(|value| value.parse::<u32>().ok()).unwrap_or(120);
                math::sample(&expression, &variable, start, end, count, limits())
                    .map(|samples| json!({
                        "ok": true, "op": op,
                        "samples": samples.into_iter().map(|s| json!({"x": s.x, "y": s.y})).collect::<Vec<_>>(),
                    }))
                    .unwrap_or_else(|error| json!({"ok": false, "error": format!("{error:?}")}))
            }
            _ => json!({"ok": false, "error": "invalid op"}),
        };
        println!("{result}");
        if result.get("ok").and_then(serde_json::Value::as_bool) == Some(true) {
            Ok(())
        } else {
            Err(())
        }
    }
}

export!(Component);
