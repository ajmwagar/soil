# SPDX-License-Identifier: MIT OR Apache-2.0
"""Provider-ABI tests for the bounded Soil REPL MCP sidecar."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROVIDER = HERE.parent / "soil_repl_mcp_provider.py"


class SoilReplProviderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="soil-repl-provider-")
        root = Path(self.tmp.name)
        self.root = root
        self.loamd = root / "loamd"
        self.loamd.write_text(textwrap.dedent('''\
            #!/usr/bin/env python3
            import json, sys
            args = sys.argv[1:]
            op = args[0] if args else ""
            image = args[2] if len(args) > 2 else ""
            if op == "image" and args[1] == "list":
                print(json.dumps({"ok": True, "data": {"images": [{"id": "dev"}, {"id": "staging"}, {"id": "prod"}]}}))
            elif op == "image" and args[1] == "status":
                print(json.dumps({"ok": True, "data": {
                    "view": {"principal_actor": "avery@fpl.dev", "records_book": "fpl/" + image + "/images", "context": image},
                    "runtime": {"pid": 123, "generation": 1, "instance": "i" * 64,
                                "scopes": ["inspect", "call", "patch"], "records_linked": True},
                }}))
            elif op == "image" and args[1] == "eval":
                source = args[3]
                actor = args[args.index("--actor") + 1]
                if actor != "avery@fpl.dev":
                    print(json.dumps({"ok": False, "error": "image repl is not authorized for actor"}))
                    sys.exit(1)
                print(json.dumps({"ok": True, "data": {"image": image, "source": source,
                    "generation": 2 if "patch" in source else 1, "instance": "i" * 64,
                    "probe": 7 if "patch" in source else 0}}))
            else:
                print(json.dumps({"ok": False, "error": "unexpected"})); sys.exit(2)
            '''))
        self.loamd.chmod(self.loamd.stat().st_mode | stat.S_IXUSR)
        self.policy = root / "policy.json"
        self.policy.write_text(json.dumps({
            "schema": "mycelium.jupyter.image_picker.policy.v1",
            "users": {"avery": {"desktop": "fpl"}},
            "desktops": {"fpl": {"allowed_images": ["dev", "staging", "prod"], "allow_prod": False}},
            "images": {
                "dev": {"label": "dev", "environment": "dev", "context": "dev", "allowed_actions": ["inspect", "call", "attach"]},
                "staging": {"label": "staging", "environment": "staging", "context": "staging", "allowed_actions": ["inspect", "call", "attach"]},
                "prod": {"label": "prod", "environment": "prod", "context": "prod", "allowed_actions": ["inspect", "call", "attach"]},
            },
            "default_desktop": "fpl",
        }))
        self.state = root / "state.json"

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, method, payload=None, subject="avery@fpl.dev", principal=None, lease_ms="300000"):
        env = dict(os.environ)
        env.update({
            "SOIL_REPL_LOAMD": str(self.loamd),
            "SOIL_REPL_SOCKET": "/tmp/fake.sock",
            "SOIL_REPL_POLICY": str(self.policy),
            "SOIL_REPL_STATE": str(self.state),
            "SOIL_REPL_DESKTOP": "fpl",
            "SOIL_REPL_LEASE_MS": lease_ms,
            "MYCELIUM_MCP_SUBJECT": subject,
            "MYCELIUM_MCP_PRINCIPAL": principal or subject,
            "MYCELIUM_MCP_TENANT": "fpl",
        })
        result = subprocess.run(
            [sys.executable, str(PROVIDER)],
            input=json.dumps({"method": method, "payload": payload or {}}) + "\n",
            capture_output=True, text=True, env=env, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_images_attach_inspect_eval_and_typed_result(self):
        images = self.call("images")
        self.assertTrue(images["ok"])
        self.assertEqual([item["id"] for item in images["payload"]["images"]], ["dev", "staging"])
        attached = self.call("attach", {"image": "dev"})
        self.assertTrue(attached["ok"])
        sid = attached["payload"]["session_id"]
        inspected = self.call("inspect", {"session_id": sid})
        self.assertTrue(inspected["ok"])
        self.assertEqual(inspected["payload"]["application/json"]["image"], "dev")
        self.assertIn("text/plain", inspected["payload"])
        self.assertEqual(inspected["payload"]["presentation"]["kind"], "json")
        evaluated = self.call("eval", {"session_id": sid, "source": "(patch record-count 7)"})
        self.assertTrue(evaluated["ok"])
        self.assertEqual(evaluated["payload"]["application/json"]["probe"], 7)
        self.assertEqual(evaluated["payload"]["generation"], 2)

    def test_arbitrary_source_and_cross_image_are_denied(self):
        sid = self.call("attach", {"image": "dev"})["payload"]["session_id"]
        bad = self.call("eval", {"session_id": sid, "source": "(str \"rm -rf /\")"})
        self.assertFalse(bad["ok"])
        cross = self.call("eval", {"session_id": sid, "image": "staging", "source": "(call)"})
        self.assertFalse(cross["ok"])
        self.assertIn("cross-image", cross["payload"]["message"])

    def test_wrong_subject_and_expired_lease_are_denied(self):
        sid = self.call("attach", {"image": "dev"})["payload"]["session_id"]
        wrong = self.call("inspect", {"session_id": sid}, subject="other@fpl.dev")
        self.assertFalse(wrong["ok"])
        self.assertIn("not owned", wrong["payload"]["message"])
        sid2 = self.call("attach", {"image": "staging"}, lease_ms="1")["payload"]["session_id"]
        time.sleep(0.01)
        expired = self.call("inspect", {"session_id": sid2})
        self.assertFalse(expired["ok"])
        self.assertIn("expired", expired["payload"]["message"])

    def test_prod_and_detach(self):
        prod = self.call("attach", {"image": "prod"})
        self.assertFalse(prod["ok"])
        self.assertIn("production", prod["payload"]["message"])
        sid = self.call("attach", {"image": "dev"})["payload"]["session_id"]
        detached = self.call("detach", {"session_id": sid})
        self.assertTrue(detached["ok"])
        denied = self.call("inspect", {"session_id": sid})
        self.assertFalse(denied["ok"])
        self.assertIn("unknown", denied["payload"]["message"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
