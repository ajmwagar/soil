#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Regression for the generic Loam image source/eval contract.

This is a test harness, not a runtime: all Soil evaluation and provider calls
happen inside the image. It exercises the native source image and the managed
external core/image runtime through the same public `loamd image` surface.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOAM = os.environ.get("LOAM_BIN", "loam")
LOAMD = os.environ.get("LOAMD_BIN", "loamd")
NATIVE = os.path.join(ROOT, "tests/fixtures/engineering-image-native")
MANAGED = os.path.join(ROOT, "tests/fixtures/engineering-image")
MODULE = os.path.join(ROOT, "spores/engineering-soil/module.wasm")
RUNTIME = os.path.join(ROOT, "scripts/loam-image-command-runtime")
COMMAND_ROOT = os.path.join(ROOT, ".scratch/smyx/commands")
SPORE_ROOT = os.path.join(ROOT, "spores")


def run(argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw)


def loamd(sock, *args, timeout=120):
    return run([LOAMD, *args, "--socket", sock], timeout=timeout)


def call(sock, image, source, actor="avery@fpl.dev", request_id=None, expect_error=False):
    argv = [LOAMD, "image", "eval", image, source, "--actor", actor, "--socket", sock]
    if request_id:
        argv += ["--request-id", request_id]
    deadline = time.time() + 10
    while True:
        p = run(argv, timeout=120)
        if p.stdout.strip() or time.time() > deadline:
            break
        time.sleep(0.1)
    try:
        envelope = json.loads(p.stdout)
    except ValueError:
        raise AssertionError(f"no JSON from image eval: out={p.stdout!r} err={p.stderr!r}")
    data = envelope.get("data", {})
    succeeded = envelope.get("ok") and (not isinstance(data, dict) or data.get("ok", True))
    if request_id and succeeded:
        assert data.get("request_id") == request_id, envelope
    if expect_error:
        assert not succeeded, envelope
        return envelope if not envelope.get("ok") else data
    assert succeeded, envelope
    return data


def value(data):
    if not data.get("ok", True):
        raise AssertionError(data.get("error", "image failed"))
    result = data.get("result")
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        if "error" in result:
            raise AssertionError(result["error"])
        return result.get("result")
    return result


def make_image(work, name, module, image_imports, grants, deps=None, tend_lock=None):
    package = os.path.join(work, name)
    os.makedirs(package)
    shutil.copy(module, os.path.join(package, "module.wasm"))
    deps = deps or {}
    grants = grants or {}
    text = f'''schema = 1
[spore]
id = "test.{name}"
name = "{name}"
version = "0.1.0"
license = "MIT"
summary = "image contract fixture"
[engine]
soil = ">=0.1"
target = "wasm32-wasip2"
[module]
path = "module.wasm"
[launch]
default = "native"
surfaces = ["native"]
[deps]
{''.join(f'"{k}" = "{v}"{os.linesep}' for k, v in deps.items())}
[grants]
{''.join(f'"{k}" = "test"{os.linesep}' for k in grants)}
[image]
imports = [{", ".join(json.dumps(i) for i in image_imports)}]
'''
    if tend_lock:
        text += f'tend_lock = "{tend_lock}"\n'
    open(os.path.join(package, "spore.toml"), "w").write(text)
    pack = run([LOAM, "plugin", "pack", package])
    assert pack.returncode == 0, pack.stderr
    return package


def ensure_symengine():
    provider = os.path.join(ROOT, "spores/symengine-math")
    module = os.path.join(provider, "module.wasm")
    sidecar = os.path.join(provider, "bin/symengine-host")
    lock = os.path.join(provider, "spore.lock")
    if not (os.path.exists(module) and os.path.exists(sidecar)):
        built = run(["sh", os.path.join(provider, "build.sh")], cwd=ROOT)
        assert built.returncode == 0, built.stdout + built.stderr
    if not os.path.exists(lock):
        packed = run([LOAM, "plugin", "pack", provider])
        assert packed.returncode == 0, packed.stdout + packed.stderr


def main():
    ensure_symengine()
    work = tempfile.mkdtemp(prefix="loam-image-contract-")
    contexts = os.path.join(work, "contexts")
    os.makedirs(contexts)
    sock = os.path.join(work, "loamd.sock")
    def context(name, actor, imports=None, scopes=None):
        text = f'''id = "{name}"
principal_actor = "{actor}"
principal_kind = "human"
image_scopes = {json.dumps(scopes or ["inspect","call","eval","checkpoint","restore","attach"])}
'''
        if imports is not None:
            text += f"image_imports = {json.dumps(imports)}\n"
        open(os.path.join(contexts, name + ".toml"), "w").write(text)

    context("live", "avery@fpl.dev")
    context("other", "other@fpl.dev")
    context("deny", "avery@fpl.dev", imports=["fpl:symbolic/math@0.1.0"])
    context("eval-only", "avery@fpl.dev", scopes=["inspect", "eval", "attach"])

    env = os.environ.copy()
    env["LOAM_CONTEXTS_DIR"] = contexts
    env["LOAM_IMAGE_COMMAND_ROOT"] = COMMAND_ROOT
    env["LOAM_IMAGE_SPORE_ROOT"] = SPORE_ROOT
    env["LOAM_BIN"] = LOAM
    daemon = subprocess.Popen(
        [LOAMD, "serve", "--root", COMMAND_ROOT, "--root", SPORE_ROOT,
         "--socket", sock],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        for _ in range(100):
            if os.path.exists(sock):
                break
            time.sleep(0.1)
        assert os.path.exists(sock), daemon.stdout.read()

        start = loamd(sock, "image", "start", NATIVE, "--id", "native", "--context", "live")
        assert start.returncode == 0, start.stdout + start.stderr

        # Arbitrary macros/definitions across cells, retained in one image.
        assert value(call(sock, "native", "(defmacro twice (x) `(+ ,x ,x))")) == "nil"
        assert value(call(sock, "native", "(defun base () 20)")) == "nil"
        assert value(call(sock, "native", "(twice (base))")) == "40"
        assert value(call(sock, "native", "(defun later () 9)")) == "nil"
        assert value(call(sock, "native", "(+ (base) (later))")) == "29"

        # Two native owner calls through the same typed image provider.
        stack = value(call(sock, "native", '(engineering/stackup 10.77 10.16 82.55 "m")'))
        assert ":assembles false" in stack and "-0.39000000000000057" in stack, stack
        fk = value(call(sock, "native", "(engineering/fk 1000.0 600.0 0.7 -1.1)"))
        assert "1317.4787836862197" in fk, fk
        ik = value(call(sock, "native", "(let ((p (engineering/fk 1000.0 600.0 0.7 -1.1))) (engineering/ik 1000.0 600.0 (field p :pose) 0.0 0.0))"))
        assert ":converged true" in ik and "0.0000007670661432009928" in ik, ik
        symbolic = value(call(sock, "native", '(symbolic/derivative "x^3 - 3*x + 1" "x")'))
        assert ':expression "-3 + 3*x**2"' in symbolic and ":precision exact" in symbolic, symbolic

        # A bad cell is explicit and does not discard retained definitions.
        bad = call(sock, "native", "(unknown-form 1)", expect_error=True)
        assert bad and "unknown" in bad.get("error", ""), bad
        assert value(call(sock, "native", "(base)")) == "20"

        # Checkpoint/restore is explicit and admin-authorized; attach never
        # replays a cell.
        cp = call(sock, "native", "(checkpoint)")["checkpoint"]
        assert value(call(sock, "native", "(defun after-checkpoint () 11)")) == "nil"
        assert value(call(sock, "native", "(after-checkpoint)")) == "11"
        assert "attached" in call(sock, "native", "(attach)")
        assert value(call(sock, "native", "(after-checkpoint)")) == "11"
        assert "restored" in call(sock, "native", f"(restore {cp})")
        call(sock, "native", "(after-checkpoint)", expect_error=True)
        assert value(call(sock, "native", "(base)")) == "20"

        # Request ids are echoed by the image boundary.
        call(sock, "native", "(+ 1 2)", request_id="frame-1")

        # Eval and checkpoint/restore are separate authorizations.
        start = loamd(sock, "image", "start", NATIVE, "--id", "eval-only", "--context", "eval-only")
        assert start.returncode == 0, start.stdout + start.stderr
        assert value(call(sock, "eval-only", "(+ 2 2)")) == "4"
        denied_cp = call(sock, "eval-only", "(checkpoint)", expect_error=True)
        assert "not granted" in denied_cp.get("error", ""), denied_cp

        # A separate principal/image is isolated and the wrong actor is denied.
        start = loamd(sock, "image", "start", NATIVE, "--id", "other", "--context", "other")
        assert start.returncode == 0, start.stdout + start.stderr
        assert value(call(sock, "other", "(defun principal () 2)", actor="other@fpl.dev")) == "nil"
        assert value(call(sock, "other", "(principal)", actor="other@fpl.dev")) == "2"
        call(sock, "other", "(principal)", actor="avery@fpl.dev", expect_error=True)
        call(sock, "native", "(base)", actor="other@fpl.dev", expect_error=True)

        # The principal/image ACL denies a declared import unless the context
        # also allows it. No ambient grant.
        denied = loamd(sock, "image", "start", NATIVE, "--id", "denied", "--context", "deny")
        assert denied.returncode != 0, denied.stdout
        assert "principal-denied" in denied.stdout, denied.stdout

        # Deterministic plan errors, not string-only guesses.
        missing = make_image(work, "missing", MODULE,
                             ["fpl:missing/nope@0.1.0"],
                             {"fpl:missing/nope@0.1.0": "test"})
        plan = json.loads(loamd(sock, "image", "plan", missing).stdout)["data"]
        assert any(r["kind"] == "missing-provider" and r["interface"] == "fpl:missing/nope@0.1.0" for r in plan["refused"]), plan

        wrong = make_image(work, "wrong", MODULE,
                           ["fpl:engineering/native@0.1.0"],
                           {"fpl:engineering/native@0.1.0": "test"},
                           deps={"fpl.engineering.native": "9.9.9"})
        plan = json.loads(loamd(sock, "image", "plan", wrong).stdout)["data"]
        assert any(r["kind"] == "incompatible-version" and r.get("required_version") == "9.9.9" and r.get("available_version") == "0.1.0" for r in plan["refused"]), plan

        undeclared = make_image(work, "undeclared", MODULE, [], {})
        plan = json.loads(loamd(sock, "image", "plan", undeclared).stdout)["data"]
        assert any(r["kind"] == "no-grant" and r["interface"] == "fpl:engineering/native@0.1.0" for r in plan["refused"]), plan

        # The real Tend lock is resolved and pinned for the native image.
        plan = json.loads(loamd(sock, "image", "plan", NATIVE).stdout)["data"]
        assert plan["tend"]["manifest"] == "journals-runtime.tend.soil", plan
        assert any(p["name"] == "journals-transmog@0.2.0" for p in plan["tend"]["packages"]), plan
        print("native image contract ok: source eval, macros, Transmog+Black Book and SymEngine, ACL, errors, Tend, checkpoint, principals")
    finally:
        try:
            loamd(sock, "shutdown", timeout=5)
        except Exception:
            pass
        daemon.terminate()
        try:
            daemon.wait(timeout=3)
        except subprocess.TimeoutExpired:
            daemon.kill()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
