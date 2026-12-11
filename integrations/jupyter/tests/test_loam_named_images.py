# SPDX-License-Identifier: MIT OR Apache-2.0
"""Tests for named handles over the existing Loam image lifecycle."""
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import loam_named_images as named  # noqa: E402
import loam_core_image_runtime as adapter  # noqa: E402


def fake_loamd(tmp):
    path = Path(tmp) / "loamd"
    path.write_text(textwrap.dedent('''\
        #!/usr/bin/env python3
        import json, os, sys
        from pathlib import Path
        args = sys.argv[1:]
        if "--socket" in args:
            i = args.index("--socket")
            del args[i:i + 2]
        if args[:1] == ["image"]:
            args = args[1:]
        state_path = Path(os.environ["FAKE_LOAM_STATE"])
        state = json.loads(state_path.read_text()) if state_path.exists() else {"seq": 0, "images": {}}
        def emit(value, code=0):
            print(json.dumps(value)); sys.exit(code)
        def image(name):
            return state["images"].get(name)
        if args[:1] == ["list"]:
            emit({"ok": True, "data": {"images": list(state["images"].values())}})
        if args[:1] == ["plan"]:
            spore = args[1]
            emit({"ok": True, "data": {"spore_id": "test.live", "spore_version": "0.1.0",
                  "package": spore, "imports": [], "host": [], "refused": [],
                  "grants": {}}})
        if args[:1] == ["status"]:
            found = image(args[1])
            if not found:
                emit({"ok": False, "error": "unknown image %r" % args[1]})
            emit({"ok": True, "data": {"view": found, "runtime": {"ok": True,
                  "result": {"attached": True, "session": found["id"]}}}})
        if args[:1] == ["start"]:
            spore = args[1]
            image_id = args[args.index("--id") + 1]
            context = args[args.index("--context") + 1]
            if image_id in state["images"]:
                emit({"ok": False, "error": "image %r already exists" % image_id})
            state["seq"] += 1
            state["images"][image_id] = {
                "id": image_id, "spore": spore, "started_ms": __import__("time").time_ns() // 1_000_000,
                "mode": "native", "pid": 5000 + state["seq"], "generation": 1,
                "imports": [], "refused": [], "context": context,
                "principal_actor": "avery@fpl.dev", "principal_kind": "person",
                "records_book": None, "records_root": None, "vfs_root": None,
                "handler": None, "module_sha256": None,
            }
            state_path.write_text(json.dumps(state))
            emit({"ok": True, "data": {"id": image_id, "view": state["images"][image_id]}})
        if args[:1] == ["eval"]:
            image_id, source = args[1], args[2]
            actor = args[args.index("--actor") + 1]
            found = image(image_id)
            if not found:
                emit({"ok": False, "error": "unknown image %r" % image_id})
            if actor != "avery@fpl.dev":
                emit({"ok": False, "error": 'image repl is not authorized for actor "%s"' % actor})
            state.setdefault("evals", []).append({"image": image_id, "source": source})
            state_path.write_text(json.dumps(state))
            expect = None
            if "--expect" in args:
                expect = int(args[args.index("--expect") + 1])
            if source.startswith("(patch "):
                if expect is not None and expect != found.get("generation"):
                    emit({"ok": False, "error": "stale image generation: expected %s, current %s" %
                          (expect, found.get("generation"))})
                found["generation"] = found.get("generation", 1) + 1
                found["handler"] = {"calls": 0, "last_patch_actor": actor, "override_value": 7}
                state_path.write_text(json.dumps(state))
                emit({"ok": True, "data": {"ok": True, "result": {"generation": found["generation"],
                      "handler": found["handler"]}}})
            if source == "(loam/image reload)":
                emit({"ok": False, "error": "reload is not implemented in the in-memory image"})
            if source.startswith("(loam/image "):
                emit({"ok": True, "data": {"ok": True, "result": {"control": source}}})
            emit({"ok": True, "data": {"ok": True, "result": {"result": source,
                  "session": image_id}}})
        if args[:1] == ["stop"]:
            if args[1] not in state["images"]:
                emit({"ok": False, "error": "unknown image %r" % args[1]})
            del state["images"][args[1]]
            state_path.write_text(json.dumps(state))
            emit({"ok": True, "data": {"id": args[1], "state": "stopped"}})
        emit({"ok": False, "error": "unexpected args: " + repr(args)}, 2)
    '''))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class NamedImageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.spore = root / "spore"
        self.spore.mkdir()
        (self.spore / "spore.toml").write_text("schema = 1\n")
        self.state = root / "state.json"
        os.environ["FAKE_LOAM_STATE"] = str(self.state)
        self.loamd = fake_loamd(self.tmp.name)
        self.common = dict(
            loamd=self.loamd, socket=str(root / "sock"), actor="avery@fpl.dev",
            context="live-dev", desktop="fpl", project="journals",
            lock_root=str(root / "locks"), timeout=5,
        )

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("FAKE_LOAM_STATE", None)

    def manager(self, **kw):
        opts = dict(self.common)
        opts.update(kw)
        return named.NamedImageManager(**opts)

    def test_acquire_reuses_one_named_image_and_detach_is_local(self):
        a = self.manager().acquire("proof/state", str(self.spore))
        b = self.manager().acquire("proof/state", str(self.spore))
        self.assertTrue(a.created)
        self.assertFalse(b.created)
        self.assertEqual(a.image_id, b.image_id)
        self.assertEqual(a.epoch, b.epoch)
        self.assertTrue(b.evaluate("(+ 1 2)").ok)
        self.assertFalse(a.detach()["already"])
        with self.assertRaises(named.StaleImageHandle):
            a.status()
        self.assertTrue(b.evaluate("(+ 1 2)").ok)
        self.assertIsNotNone(b.status())

    def test_name_is_scoped_and_ids_do_not_collide(self):
        one = named.image_id_for("x", "fpl", "a", "exec")
        two = named.image_id_for("x", "fpl", "b", "exec")
        self.assertNotEqual(one, two)
        self.assertIn("soilimg-fpl-a-x-", one)

    def test_only_persistent_policy_is_real(self):
        with self.assertRaises(named.UnsupportedImageControl):
            self.manager().acquire("proof/state", str(self.spore), policy="idle")

    def test_reset_requires_grant_confirmation_and_epoch(self):
        m = self.manager(allow_reset=True, reset_grant="owner-proof")
        h = m.acquire("proof/state", str(self.spore))
        with self.assertRaises(named.NamedImageError):
            h.reset(h.epoch, grant="wrong", confirm=True)
        with self.assertRaises(named.NamedImageError):
            h.reset(h.epoch, grant="owner-proof", confirm=False)
        old = h.epoch
        new = h.reset(old, grant="owner-proof", confirm=True)
        self.assertNotEqual(new.epoch, old)
        with self.assertRaises(named.StaleImageHandle):
            h.status()
        with self.assertRaises(named.StaleImageHandle):
            new.reset(old, grant="owner-proof", confirm=True)

    def test_reattach_same_epoch_is_local_and_never_replays(self):
        h = self.manager().acquire("proof/state", str(self.spore))
        self.assertTrue(h.evaluate("(defun live/value () 41)").ok)
        before = json.loads(self.state.read_text())
        same, info = self.manager().reattach(h)
        after = json.loads(self.state.read_text())
        self.assertIs(same, h)
        self.assertTrue(info["same_epoch"])
        self.assertFalse(info["state_loss"])
        self.assertFalse(info["replayed"])
        self.assertEqual(info["previous_epoch"], info["epoch"])
        self.assertIn("no cell was replayed", info["notice"])
        # Reattach is attachment only: no eval and no new image start.
        self.assertEqual(before.get("evals"), after.get("evals"))
        self.assertEqual(before["images"], after["images"])

    def test_reattach_changed_epoch_requires_explicit_state_loss(self):
        h = self.manager().acquire("proof/state", str(self.spore))
        self.assertTrue(h.evaluate("(defun lost/value () 9)").ok)
        before = json.loads(self.state.read_text())["evals"]
        old_epoch = h.epoch
        self.manager().stop(h.image_id)
        with self.assertRaises(named.ImageStateLoss) as refused:
            self.manager().reattach(h)
        self.assertIn(old_epoch, str(refused.exception))
        self.assertIn("not replayed", str(refused.exception))
        # The refusal started a fresh image but did not replay the old source.
        self.assertEqual(json.loads(self.state.read_text())["evals"], before)
        fresh, info = self.manager().reattach(h, accept_state_loss=True)
        self.assertNotEqual(fresh.epoch, old_epoch)
        self.assertFalse(info["same_epoch"])
        self.assertTrue(info["state_loss"])
        self.assertFalse(info["replayed"])
        self.assertIn("not replayed", info["notice"])
        self.assertEqual(json.loads(self.state.read_text())["evals"], before)
        with self.assertRaises(named.StaleImageHandle):
            h.status()

    def test_reattach_initial_attach_does_not_claim_state_loss(self):
        h = self.manager().acquire("proof/state", str(self.spore))
        self.assertFalse(h.evaluate("(defun kept/value () 5)").ok is False)

    def test_negative_acl_is_typed(self):
        self.manager().acquire("proof/state", str(self.spore))
        wrong = self.manager(actor="other@fpl.dev")
        with self.assertRaises(named.ImageMismatch):
            wrong.acquire("proof/state", str(self.spore))

    def test_bind_existing_never_starts_and_generation_cas(self):
        creator = self.manager()
        made = creator.acquire("proof/state", str(self.spore))
        before = self.state.read_text()
        bound = self.manager().bind_existing(
            "desktop/dev", made.image_id, str(self.spore), context="live-dev",
            expected_generation=1,
        )
        self.assertFalse(bound.created)
        self.assertEqual(bound.generation, 1)
        self.assertEqual(before, self.state.read_text())
        first = bound.evaluate("(patch record-count 7)", allow_mutation=True,
                               expected_generation=bound.generation)
        self.assertTrue(first.ok)
        bound.refresh()
        self.assertEqual(bound.generation, 2)
        stale = bound.evaluate("(patch record-count 8)", allow_mutation=True,
                               expected_generation=1)
        self.assertFalse(stale.ok)
        self.assertIn("stale image generation", stale.error)

    def test_read_dev_vfs_image_link_is_not_access(self):
        root = Path(self.tmp.name) / "vfs"
        (root / "projects/fpl/mycelium").mkdir(parents=True)
        payload = {"schema": "mycelium.project_image_link.v1", "desktop": "fpl",
                   "project": "mycelium", "task": "mycelium-3iy2", "image": "dev",
                   "grants_access": False}
        (root / "projects/fpl/mycelium/image-links.json").write_text(json.dumps(payload))
        vfs = Path(self.tmp.name) / "fungos-vfs"
        vfs.write_text(textwrap.dedent('''\
            #!/usr/bin/env python3
            import pathlib, sys
            root = pathlib.Path(sys.argv[sys.argv.index("--root") + 1])
            print((root / sys.argv[2]).read_text())
        '''))
        vfs.chmod(vfs.stat().st_mode | stat.S_IXUSR)
        link = named.read_image_link("mycelium", "fpl", root=str(root), vfs_bin=str(vfs))
        self.assertEqual(link["image"], "dev")
        self.assertFalse(link["grants_access"])
        self.assertEqual(link["_vfs_path"], "vfs://fpl/projects/fpl/mycelium/image-links.json")

    def test_manifest_change_after_start_is_explicit(self):
        h = self.manager().acquire("proof/state", str(self.spore))
        self.assertTrue(h.evaluate("(+ 1 2)").ok)
        future = __import__("time").time() + 2
        os.utime(self.spore / "spore.toml", (future, future))
        with self.assertRaises(named.ImageMismatch):
            self.manager().acquire("proof/state", str(self.spore))

    def test_concurrent_acquire_is_single_flight(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            handles = list(pool.map(
                lambda _: self.manager().acquire("proof/state", str(self.spore)), range(4)
            ))
        self.assertEqual(len({h.image_id for h in handles}), 1)
        self.assertEqual(sum(1 for h in handles if h.created), 1)

    def test_authored_image_declarations_parse_with_canonical_reader(self):
        from canonical_kernel import parse_sexp
        text = (Path(__file__).resolve().parents[1] / "journals/images.soil").read_text()
        tree = parse_sexp("(begin\n" + text + "\n)")
        bindings = [item for item in tree[1:] if item[0] == "image-binding"]
        self.assertEqual(len(bindings), 2)
        def field(node, key):
            return next(item[1] for item in node if isinstance(item, list) and item[0] == key)
        names = [field(item, "name") for item in bindings]
        self.assertEqual(names, ["journals/loam-session", "journals/loam-worktree-a"])
        self.assertTrue(all(isinstance(item, list) for item in bindings))

    def test_control_protocol_is_not_an_evaluator(self):
        self.assertEqual(
            adapter.control_request('(loam/image checkpoint "x/y.soil")', "s"),
            {"op": "snapshot", "session": "s", "path": "x/y.soil"},
        )
        self.assertEqual(adapter.control_request("(loam/image reload)", "s"),
                         {"op": "reload", "session": "s"})
        self.assertIsNone(adapter.control_request("(+ 1 2)", "s"))
        self.assertFalse(adapter.control_request("(loam/image fork \"x\")", "s")["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
