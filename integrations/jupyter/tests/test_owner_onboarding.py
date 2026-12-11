# SPDX-License-Identifier: MIT OR Apache-2.0
"""Tests for least-privilege owner kernel/image onboarding."""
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

import install_owner  # noqa: E402
import owner_launch  # noqa: E402


def fake_loamd(tmp):
    path = Path(tmp) / "loamd"
    path.write_text(textwrap.dedent('''\
        #!/usr/bin/env python3
        import json, sys
        args = sys.argv[1:]
        image = args[2] if len(args) > 2 else ""
        principal = "other@fpl.dev" if image == "wrong" else "jw@fpl.dev"
        print(json.dumps({"ok": True, "data": {
            "view": {"principal_actor": principal, "id": image, "context": "owner-" + image},
            "runtime": {"pid": 321, "generation": 1, "scopes": ["inspect", "call"]},
        }}))
        '''))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class OwnerOnboardingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="soil-owner-test-")
        self.root = Path(self.tmp.name)
        self.base = self.root / "owners"
        self.loamd = fake_loamd(self.root)
        self.common = dict(
            owner="jw", base=str(self.base),
            canonical_root=str(self.root / "canonical"),
            wasm=str(self.root / "soil-wasm.wasm"),
            wasmtime=str(self.root / "wasmtime"),
            vfs_bin=str(self.root / "fungos-vfs"),
            python=sys.executable,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def install(self, **overrides):
        args = install_owner.argparse.Namespace(**dict(self.common, **overrides))
        return install_owner.install(args)

    def test_owner_roots_are_private_and_distinct(self):
        jw = self.install(owner="jw")
        jm = self.install(owner="jm")
        self.assertNotEqual(jw["root"], jm["root"])
        self.assertNotEqual(jw["vfs_root"], jm["vfs_root"])
        for result in (jw, jm):
            root = Path(result["root"])
            vfs = Path(result["vfs_root"])
            self.assertEqual(stat.S_IMODE(root.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(vfs.stat().st_mode), 0o700)
            self.assertNotIn("desktops/fpl", str(vfs))
            self.assertEqual(stat.S_IMODE(Path(result["root"]).parent.stat().st_mode), 0o700)
            self.assertTrue((root / "cas").is_dir())

    def test_kernelspec_env_contains_only_config_path(self):
        result = self.install()
        spec = Path(result["canonical_kernelspec"])
        kernel = json.loads((spec / "kernel.json").read_text())
        self.assertEqual(list(kernel["env"]), ["SOIL_OWNER_CONFIG"])
        self.assertEqual(kernel["argv"][1], "{resource_dir}/owner_launch.py")
        config_path = Path(kernel["env"]["SOIL_OWNER_CONFIG"])
        self.assertEqual(stat.S_IMODE(config_path.stat().st_mode), 0o600)
        config = json.loads(config_path.read_text())
        self.assertEqual(config["target"], "canonical_launch.py")
        self.assertNotIn("SOIL_JUPYTER_ASSET", config["env"])
        self.assertNotIn("fpl", config["env"]["SOIL_JUPYTER_VFS_ROOT"])
        self.assertEqual(config["env"]["FUNGOS_VFS_CAS"], str(Path(result["root"]) / "cas"))
        serialized = json.dumps(config)
        for marker in ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "CREDENTIAL"):
            self.assertNotIn(marker, serialized)

    def test_clean_environment_does_not_merge_ambient_credentials(self):
        config = {
            "target": "canonical_launch.py",
            "env": {"HOME": "/owner/home", "SOIL_CANONICAL_ROOT": "/owner/canonical"},
        }
        env = owner_launch.clean_environment(
            config, ambient={"AWS_SECRET_ACCESS_KEY": "ambient", "OPENAI_API_KEY": "ambient"})
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", env)
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertEqual(env["HOME"], "/owner/home")
        self.assertEqual(env["PATH"], "/usr/bin:/bin")

    def test_clean_environment_rejects_credential_keys(self):
        for key in ("AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY", "GITHUB_TOKEN", "LOAM_COOKIE"):
            with self.assertRaises(ValueError):
                owner_launch.clean_environment({
                    "target": "canonical_launch.py",
                    "env": {key: "x"},
                })

    def test_image_binding_is_mutation_disabled_and_does_not_copy_state(self):
        result = self.install(
            image_id="owner-jw", image_actor="jw@fpl.dev",
            image_context="owner-jw", image_socket=str(self.root / "loamd.sock"),
            loamd=self.loamd,
        )
        image = result["image"]
        self.assertIsNotNone(image)
        spec = Path(image["kernelspec"])
        kernel = json.loads((spec / "kernel.json").read_text())
        config = json.loads(Path(kernel["env"]["SOIL_OWNER_CONFIG"]).read_text())
        self.assertEqual(config["env"]["LOAM_IMAGE_ID"], "owner-jw")
        self.assertEqual(config["env"]["LOAM_IMAGE_ACTOR"], "jw@fpl.dev")
        self.assertEqual(config["env"]["LOAM_IMAGE_ALLOW_MUTATION"], "0")
        self.assertFalse((spec / "records").exists())
        self.assertFalse((spec / "vfs").exists())

    def test_image_principal_mismatch_is_refused(self):
        with self.assertRaises(SystemExit) as raised:
            self.install(
                image_id="wrong", image_actor="jw@fpl.dev",
                image_context="wrong", image_socket=str(self.root / "loamd.sock"),
                loamd=self.loamd,
            )
        self.assertIn("principal", str(raised.exception))

    def test_shared_fpl_root_is_refused(self):
        with self.assertRaises(SystemExit):
            self.install(base="/home/ajmwagar/.local/share/fungos/desktops/fpl/owners")


if __name__ == "__main__":
    unittest.main(verbosity=2)
