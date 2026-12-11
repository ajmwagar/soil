#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Launch one owner-bound Soil/Loam kernel with an explicit clean environment.

Jupyter starts this wrapper with only ``SOIL_OWNER_CONFIG`` in the kernelspec
env. The wrapper reads the owner config, validates that it contains no
ambient-credential names, and ``execve``s the existing canonical or Loam
launcher with a minimal environment. Inherited server credentials are replaced,
not merged. This is a launcher only: it does not evaluate or parse Soil.
"""
import json
import os
import re
import stat
import sys
from pathlib import Path

ALLOWED_TARGETS = ("canonical_launch.py", "loam_image_launch.py")
CREDENTIAL_KEY = re.compile(
    r"(TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|API[_-]?KEY|PRIVATE[_-]?KEY|"
    r"ACCESS[_-]?KEY|SESSION[_-]?KEY|COOKIE|AUTH|BEARER|JWT)", re.IGNORECASE)
BLOCKED_KEYS = {
    "LD_PRELOAD", "LD_LIBRARY_PATH", "PYTHONPATH", "PYTHONSTARTUP",
    "BASH_ENV", "ENV", "SOIL_OWNER_CONFIG",
}


def clean_environment(config, ambient=None):
    """Return the explicit owner env, rejecting credential-bearing keys."""
    if not isinstance(config, dict) or not isinstance(config.get("env"), dict):
        raise ValueError("owner config has no env object")
    target = config.get("target")
    if target not in ALLOWED_TARGETS:
        raise ValueError("owner config target is not allowed")
    env = {}
    for key, value in config["env"].items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("owner env keys and values must be strings")
        if key in BLOCKED_KEYS or CREDENTIAL_KEY.search(key):
            raise ValueError("owner env key is not allowed: %s" % key)
        if "\x00" in value or "\n" in value:
            raise ValueError("owner env value contains a control character: %s" % key)
        env[key] = value
    # Explicit defaults only; ambient is deliberately never consulted.
    env.setdefault("PATH", "/usr/bin:/bin")
    env.setdefault("LANG", "C.UTF-8")
    env.setdefault("LC_ALL", "C.UTF-8")
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def main():
    config_path = os.environ.get("SOIL_OWNER_CONFIG", "")
    if not config_path:
        sys.stderr.write("SOIL_OWNER_CONFIG is required\n")
        raise SystemExit(2)
    mode = stat.S_IMODE(os.stat(config_path).st_mode)
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise SystemExit("owner config must not be group/other accessible: %s" % config_path)
    with open(config_path, "r", encoding="utf-8") as handle:
        config = json.load(handle)
    env = clean_environment(config)
    target = Path(__file__).resolve().parent / config["target"]
    python = config.get("python") or sys.executable
    argv = [python, str(target), *sys.argv[1:]]
    os.execve(python, argv, env)


if __name__ == "__main__":
    main()
