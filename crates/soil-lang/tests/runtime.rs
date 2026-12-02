// SPDX-License-Identifier: MIT OR Apache-2.0
use std::path::Path;

use soil_lang::sexp::Value;
use soil_lang::{FakeHost, Runtime};

fn generated_records() -> std::path::PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("bindings/soil-records.soil")
}

fn runtime_with_records(host: FakeHost) -> Runtime {
    let mut runtime = Runtime::new(Box::new(host));
    runtime
        .load_file(generated_records())
        .expect("load generated records bindings");
    runtime
        .load(
            r#"
            (defun main ()
              (let ((result (soil:records/scan "signal:avery" nil 50)))
                (if (ok? result)
                    (length (field (value result) :entries))
                    0)))
            "#,
        )
        .expect("load main");
    runtime
}

#[test]
fn evaluates_defun_let_and_arithmetic() {
    let mut runtime = Runtime::new(Box::new(FakeHost::new()));
    let result = runtime
        .load("(defun add (a b) (+ a b)) (add 2 3)")
        .expect("eval");
    assert_eq!(result, Value::Int(5));
}

#[test]
fn evaluates_cond_and_strings() {
    let mut runtime = Runtime::new(Box::new(FakeHost::new()));
    let result = runtime
        .load(
            r#"
            (defun label (n)
              (cond ((> n 10) "big")
                    ((> n 5) "medium")
                    (else "small")))
            (label 7)
            "#,
        )
        .expect("eval");
    assert_eq!(result, Value::String("medium".to_string()));
}

#[test]
fn calls_generated_records_stub_through_the_host() {
    let mut host = FakeHost::new();
    host.insert("signal:avery", "pine:1:hr", br#"{"bpm":61}"#);
    host.insert("signal:avery", "pine:1:motion", br#"{"moving":true}"#);
    let mut runtime = runtime_with_records(host);
    let result = runtime.call("main", &[]).expect("call main");
    assert_eq!(result, Value::Int(2));
}

#[test]
fn a_denied_capability_fails_before_the_host() {
    let mut runtime = runtime_with_records(FakeHost::new().deny_all());
    let error = runtime.call("main", &[]).expect_err("denied");
    assert!(format!("{error:#}").contains("denied"));
}

#[test]
fn a_narrow_grant_only_allows_the_named_function() {
    let host = FakeHost::new().grant("soil:records", "scan");
    let mut runtime = Runtime::new(Box::new(host));
    runtime
        .load_file(generated_records())
        .expect("load generated records bindings");

    let result = runtime
        .load(r#"(soil:records/scan "signal:avery" nil 50)"#)
        .expect("scan allowed");
    assert!(
        matches!(result.as_list().and_then(|items| items.first()), Some(Value::Symbol(tag)) if tag == "ok")
    );

    let error = runtime
        .load(
            r#"(soil:records/get (list (list :collection "signal:avery") (list :id "pine:1:hr")))"#,
        )
        .expect_err("get denied");
    assert!(format!("{error:#}").contains("denied"));
}

#[test]
fn a_bounded_image_runs_out_of_fuel_instead_of_hanging() {
    let mut runtime = Runtime::new(Box::new(FakeHost::new()));
    runtime
        .load("(defun spin () (spin))")
        .expect("install spin");
    runtime.set_budget(100, 64, None);
    let error = runtime.call("spin", &[]).expect_err("spin must be bounded");
    let message = format!("{error:#}");
    assert!(
        message.contains("budget exhausted") || message.contains("depth limit"),
        "unexpected error: {message}"
    );
    assert_eq!(runtime.fuel_remaining(), Some(0));
    // A finished budget is not a wedged image: installing a new one recovers.
    runtime.set_budget(100, 64, None);
    assert_eq!(runtime.load("(+ 1 2)").expect("eval"), Value::Int(3));
}

#[test]
fn recursion_is_named_rather_than_a_stack_overflow() {
    let mut runtime = Runtime::new(Box::new(FakeHost::new()));
    runtime
        .load("(defun down (n) (if (= n 0) 0 (+ 1 (down (- n 1)))))")
        .expect("install down");
    runtime.set_budget(1_000_000, 32, None);
    let error = runtime.call("down", &[Value::Int(500)]).expect_err("depth");
    assert!(
        format!("{error:#}").contains("depth limit"),
        "unexpected error: {error:#}"
    );
}

#[test]
fn a_function_snapshot_rolls_back_a_failed_reload() {
    let mut runtime = Runtime::new(Box::new(FakeHost::new()));
    runtime.load("(defun answer () 41)").expect("baseline");
    let snapshot = runtime.snapshot_functions();
    runtime
        .load("(defun answer () this-is-unbound)")
        .expect("redefinition parses");
    assert!(runtime.call("answer", &[]).is_err());
    runtime.restore_functions(snapshot);
    assert_eq!(
        runtime.call("answer", &[]).expect("restored"),
        Value::Int(41)
    );
}
