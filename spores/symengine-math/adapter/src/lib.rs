//! Typed `fpl:symbolic/math` adapter over a C++ SymEngine native sidecar.
//!
//! This is deliberately a function-only plugin: the adapter owns no parser and
//! no math engine. It forwards bounded JSON requests through the canonical
//! `loam:plugin/ipc` boundary, then maps the result back into WIT types.

wit_bindgen::generate!({
    path: "wit",
    world: "plugin",
    generate_all,
});

use crate::exports::fpl::symbolic::math::Guest;
use crate::exports::fpl::symbolic::math::{
    Assignment, Error, Limits, Outcome, Precision, Point,
};
use loam::plugin::ipc;
use serde_json::{Value, json};

struct Component;

impl Guest for Component {
    fn derivative(expression: String, variable: String, limits: Limits) -> Result<Outcome, Error> {
        outcome(request("derivative", json!({
            "expression": expression,
            "variable": variable,
            "limits": limits_json(&limits),
        }))?)
    }

    fn simplify(expression: String, limits: Limits) -> Result<Outcome, Error> {
        outcome(request("simplify", json!({
            "expression": expression,
            "limits": limits_json(&limits),
        }))?)
    }

    fn substitute(expression: String, variable: String, replacement: String,
                  limits: Limits) -> Result<Outcome, Error> {
        outcome(request("substitute", json!({
            "expression": expression,
            "variable": variable,
            "replacement": replacement,
            "limits": limits_json(&limits),
        }))?)
    }

    fn evaluate(expression: String, assignments: Vec<Assignment>,
                limits: Limits) -> Result<Outcome, Error> {
        let assignments: Vec<Value> = assignments.into_iter().map(|item| json!({
            "name": item.name,
            "value": item.value,
        })).collect();
        outcome(request("evaluate", json!({
            "expression": expression,
            "assignments": assignments,
            "limits": limits_json(&limits),
        }))?)
    }

    fn sample(expression: String, variable: String, start: f64, end: f64,
              count: u32, limits: Limits) -> Result<Vec<Point>, Error> {
        let value = request("sample", json!({
            "expression": expression,
            "variable": variable,
            "start": start,
            "end": end,
            "count": count,
            "limits": limits_json(&limits),
        }))?;
        let samples = value.as_array().ok_or(Error::Invalid)?;
        samples.iter().map(|sample| {
            let x = sample.get("x").and_then(Value::as_f64).ok_or(Error::Invalid)?;
            let y = sample.get("y").and_then(Value::as_f64).ok_or(Error::Invalid)?;
            Ok(Point { x, y })
        }).collect()
    }
}

fn limits_json(limits: &Limits) -> Value {
    json!({
        "max_expression_bytes": limits.max_expression_bytes,
        "max_result_bytes": limits.max_result_bytes,
        "max_terms": limits.max_terms,
        "timeout_ms": limits.timeout_ms,
    })
}

fn request(method: &str, payload: Value) -> Result<Value, Error> {
    let payload = serde_json::to_vec(&payload).map_err(|_| Error::Invalid)?;
    let bytes = ipc::request(method, &payload).map_err(map_error)?;
    let value: Value = serde_json::from_slice(&bytes).map_err(|_| Error::Invalid)?;
    // The sidecar's supervisor carries a preemptive timeout in a successful
    // payload because Loam's generic plugin IPC maps unknown error strings to
    // unavailable. This is the only sidecar error with a typed envelope.
    if value.get("typed_error").and_then(Value::as_str) == Some("timeout") {
        return Err(Error::Timeout);
    }
    Ok(value)
}

fn outcome(value: Value) -> Result<Outcome, Error> {
    let expression = value.get("expression").and_then(Value::as_str)
        .ok_or(Error::Invalid)?.to_string();
    let latex = match value.get("latex") {
        None | Some(Value::Null) => None,
        Some(value) => Some(value.as_str().ok_or(Error::Invalid)?.to_string()),
    };
    let precision = match value.get("precision").and_then(Value::as_str) {
        Some("exact") => Precision::Exact,
        Some("approximate") => Precision::Approximate,
        _ => return Err(Error::Invalid),
    };
    let numeric = match value.get("numeric") {
        None | Some(Value::Null) => None,
        Some(value) => Some(value.as_f64().ok_or(Error::Invalid)?),
    };
    Ok(Outcome { expression, latex, precision, numeric })
}

fn map_error(error: ipc::Error) -> Error {
    match error {
        ipc::Error::Denied => Error::Denied,
        ipc::Error::Unavailable => Error::Unavailable,
        ipc::Error::Invalid => Error::Invalid,
        ipc::Error::Io => Error::Io,
    }
}

export!(Component);
