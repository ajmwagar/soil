# SPDX-License-Identifier: MIT OR Apache-2.0
"""Install the Soil kernelspec into a Jupyter data directory."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from jupyter_core.paths import jupyter_data_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", action="store_true", help="install under the Jupyter user data directory")
    parser.add_argument("--prefix", type=Path, help="install under PREFIX/share/jupyter")
    args = parser.parse_args()

    if args.prefix is not None:
        root = args.prefix / "share" / "jupyter"
    else:
        root = jupyter_data_dir()
    destination = root / "kernels" / "soil"
    destination.mkdir(parents=True, exist_ok=True)
    spec = {
        "argv": [sys.executable, "-m", "soil_jupyter.kernel", "-f", "{connection_file}"],
        "display_name": "Soil (native REPL)",
        "language": "soil",
    }
    (destination / "kernel.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    print(destination / "kernel.json")


if __name__ == "__main__":
    main()
