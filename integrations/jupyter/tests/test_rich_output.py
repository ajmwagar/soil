# SPDX-License-Identifier: MIT OR Apache-2.0
"""Host-side tests for mapping canonical repl-result descriptors to MIME data."""
import base64
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import canonical_kernel as canonical  # noqa: E402


def vfs_binary():
    """Locate fungos-vfs portably: PATH first, then per-user/common installs."""
    found = shutil.which("fungos-vfs")
    if found:
        return found
    for candidate in (
        Path.home() / ".local" / "bin" / "fungos-vfs",
        Path("/usr/local/bin/fungos-vfs"),
        Path("/opt/homebrew/bin/fungos-vfs"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


VFS_BIN = vfs_binary()


def alist(*pairs):
    return [[key, value] for key, value in pairs]


def descriptor(kind, **fields):
    result = alist(
        (":type", "presentation"),
        (":kind", kind),
        (":inspect", alist((":session", "repl"), (":generation", "1"), (":ref", "inspect:1:0"))),
    )
    for key, value in fields.items():
        result.append([":" + key, value])
    return result


class RichOutputTest(unittest.TestCase):
    def test_json_renders_application_json(self):
        execution = canonical.Execution(
            True, text='{"answer":42}', presentation=descriptor("json", json='{"answer":42}')
        )
        data = canonical.rich_data(execution)
        self.assertEqual(data["application/json"], {"answer": 42})
        self.assertEqual(data["text/plain"], '{"answer":42}')

    def test_table_renders_escaped_html(self):
        execution = canonical.Execution(
            True,
            text="name value",
            presentation=descriptor(
                "table",
                headers=["name", "value"],
                rows=[["alpha", "<script>"]],
            ),
        )
        data = canonical.rich_data(execution)
        self.assertIn("<table", data["text/html"])
        self.assertIn("<td>alpha</td>", data["text/html"])
        self.assertIn("&lt;script&gt;", data["text/html"])
        self.assertNotIn("<script>", data["text/html"])

    def test_svg_renders_only_when_safe(self):
        safe = '<svg xmlns="http://www.w3.org/2000/svg"><rect width="1" height="1"/></svg>'
        execution = canonical.Execution(True, text="[svg]", presentation=descriptor("svg", svg=safe))
        self.assertEqual(canonical.rich_data(execution)["image/svg+xml"], safe)
        unsafe = '<svg><script>alert(1)</script></svg>'
        execution = canonical.Execution(True, text="[svg]", presentation=descriptor("svg", svg=unsafe))
        self.assertNotIn("image/svg+xml", canonical.rich_data(execution))

    @unittest.skipUnless(VFS_BIN, "fungos-vfs is unavailable")
    def test_vfs_artifact_is_read_with_digest_and_mime_checks(self):
        binary = VFS_BIN
        payload = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZQmcAAAAASUVORK5CYII="
        )
        with tempfile.TemporaryDirectory(prefix="soil-rich-vfs-") as tmp:
            root = Path(tmp) / "vfs"
            source = Path(tmp) / "pixel.png"
            source.write_bytes(payload)
            subprocess.run([binary, "--root", str(root), "put", str(source), "artifacts/test/pixel.png"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            old = (canonical.VFS_BIN, canonical.VFS_ROOT, canonical.ASSET)
            canonical.VFS_BIN, canonical.VFS_ROOT, canonical.ASSET = binary, str(root), None
            try:
                asset = alist((":sha256", hashlib.sha256(payload).hexdigest()),
                              (":media_type", "image/png"),
                              (":byte_length", str(len(payload))))
                execution = canonical.Execution(
                    True,
                    text="[image/png pixel]",
                    presentation=descriptor(
                        "artifact", mime="image/png", path="artifacts/test/pixel.png", asset=asset
                    ),
                )
                data = canonical.rich_data(execution)
                self.assertEqual(base64.b64decode(data["image/png"]), payload)

                bad = canonical.Execution(
                    True,
                    text="[bad]",
                    presentation=descriptor(
                        "artifact", mime="image/png", path="artifacts/test/pixel.png",
                        asset=alist((":sha256", "0" * 64), (":media_type", "image/png"),
                                    (":byte_length", str(len(payload)))),
                    ),
                )
                self.assertNotIn("image/png", canonical.rich_data(bad))
            finally:
                canonical.VFS_BIN, canonical.VFS_ROOT, canonical.ASSET = old

    def test_audio_renders_bytes_and_safe_controls(self):
        encoded = "UklGRjQAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YRAAAAAAAMgPfh2lJygtci11KLUe"
        execution = canonical.Execution(
            True, text="[audio/wav 8000Hz 8 samples]",
            presentation=descriptor(
                "audio", base64=encoded, sample_rate="8000", channels="1",
                bits="16", samples="8",
            ),
        )
        data = canonical.rich_data(execution)
        raw = base64.b64decode(data["audio/wav"])
        self.assertEqual(raw[:4], b"RIFF")
        self.assertEqual(raw[8:12], b"WAVE")
        self.assertIn("<audio controls", data["text/html"])
        self.assertIn("data:audio/wav;base64,", data["text/html"])

    @unittest.skipUnless(VFS_BIN, "fungos-vfs is unavailable")
    def test_verified_0_6s_wav_artifact_renders_as_audio(self):
        fixture = Path(__file__).with_name("fixtures") / "soil-tone-0.6s.wav"
        with open(fixture, "rb") as stream:
            raw = stream.read()
        self.assertEqual(len(raw), 9644)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "91f3d17e05b6eda79b0946d351e7e64d6f39a9456645edd6c7754864413f7c40")
        execution = canonical.Execution(
            True, text="[audio/wav artifacts/soil-jupyter-kernel-1209/soil-tone.wav]",
            presentation=descriptor(
                "artifact", mime="audio/wav",
                path="artifacts/soil-jupyter-kernel-1209/soil-tone.wav",
                asset=alist(
                    (":sha256", "91f3d17e05b6eda79b0946d351e7e64d6f39a9456645edd6c7754864413f7c40"),
                    (":media_type", "audio/wav"),
                    (":byte_length", "9644"),
                ),
            ),
        )
        old = canonical.VFS_BIN, canonical.VFS_ROOT, canonical.ASSET
        with tempfile.TemporaryDirectory(prefix="soil-audio-fixture-") as tmp:
            root = Path(tmp) / "vfs"
            binary = VFS_BIN
            subprocess.run([binary, "--root", str(root), "put", str(fixture),
                            "artifacts/soil-jupyter-kernel-1209/soil-tone.wav"],
                           check=True, capture_output=True)
            try:
                canonical.VFS_BIN, canonical.VFS_ROOT = binary, str(root)
                data = canonical.rich_data(execution)
            finally:
                canonical.VFS_BIN, canonical.VFS_ROOT, canonical.ASSET = old
        rendered = base64.b64decode(data["audio/wav"])
        self.assertEqual(hashlib.sha256(rendered).hexdigest(), hashlib.sha256(raw).hexdigest())
        self.assertIn("<audio controls", data["text/html"])
        self.assertIn("data:audio/wav;base64,", data["text/html"])

    def test_malformed_audio_fails_closed(self):
        execution = canonical.Execution(
            True, text="[audio/wav malformed]",
            presentation=descriptor(
                "audio", base64="not-base64", sample_rate="8000", channels="1",
                bits="16", samples="8",
            ),
        )
        data = canonical.rich_data(execution)
        self.assertNotIn("audio/wav", data)
        self.assertNotIn("text/html", data)
        self.assertEqual(data["text/plain"], "[audio/wav malformed]")

    def test_untrusted_audio_vfs_path_fails_closed(self):
        execution = canonical.Execution(
            True, text="[audio/wav ../secret.wav]",
            presentation=descriptor(
                "artifact",
                mime="audio/wav",
                path="../secret.wav",
                asset=alist((":sha256", "0" * 64), (":media_type", "audio/wav"),
                            (":byte_length", "100")),
            ),
        )
        data = canonical.rich_data(execution)
        self.assertNotIn("audio/wav", data)
        self.assertEqual(data["text/plain"], "[audio/wav ../secret.wav]")

    @unittest.skipUnless(VFS_BIN, "fungos-vfs is unavailable")
    def test_json_artifact_sniff_and_read(self):
        payload = b'{"soil":"dev","answer":42}\n'
        with tempfile.TemporaryDirectory(prefix="soil-json-vfs-") as tmp:
            root = Path(tmp) / "vfs"
            source = Path(tmp) / "demo.json"
            source.write_bytes(payload)
            binary = VFS_BIN
            subprocess.run([binary, "--root", str(root), "put", str(source),
                            "artifacts/test/demo.json"], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            old = (canonical.VFS_BIN, canonical.VFS_ROOT, canonical.ASSET)
            canonical.VFS_BIN, canonical.VFS_ROOT, canonical.ASSET = binary, str(root), None
            try:
                asset = alist((":sha256", hashlib.sha256(payload).hexdigest()),
                              (":media_type", "application/json"),
                              (":byte_length", str(len(payload))))
                execution = canonical.Execution(
                    True, text="[json artifact]",
                    presentation=descriptor("artifact", mime="application/json",
                                            path="artifacts/test/demo.json", asset=asset),
                )
                data = canonical.rich_data(execution)
                self.assertEqual(data["application/json"], {"soil": "dev", "answer": 42})
            finally:
                canonical.VFS_BIN, canonical.VFS_ROOT, canonical.ASSET = old

    def test_bad_artifact_fails_closed(self):
        execution = canonical.Execution(
            True,
            text="[artifact]",
            presentation=descriptor(
                "artifact",
                mime="image/png",
                path="../secret.png",
                asset=alist((":sha256", "0" * 64), (":media_type", "image/png"),
                            (":byte_length", "1")),
            ),
        )
        data = canonical.rich_data(execution)
        self.assertNotIn("image/png", data)
        self.assertEqual(data["text/plain"], "[artifact]")


if __name__ == "__main__":
    unittest.main(verbosity=2)
