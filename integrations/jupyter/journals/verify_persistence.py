#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Verify saved Mu outputs are cold-reopen-safe on a deployed Journals root.

This checks the actual published notebook bytes, not an isolated executed copy:
each Mu output must carry a typed spec, SVG, PNG and text fallback, and every
widget-view model must have saved widget state (including its LayoutModel).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

DEFAULT_ROOT = pathlib.Path("/home/ajmwagar/swiss-watch/jupyter-preview/root")
NOTEBOOKS = ("WaveLab.ipynb", "ChaosLab.ipynb", "ProjectAnalytics.ipynb")
TYPED = "application/vnd.mu.present.v1+json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=pathlib.Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    errors = []
    checked = 0
    for name in NOTEBOOKS:
        path = args.root / "workbench" / name
        if not path.exists():
            errors.append(f"{name}: missing deployed notebook")
            continue
        doc = json.loads(path.read_text())
        state = (doc.get("metadata", {}).get("widgets", {})
                 .get("application/vnd.jupyter.widget-state+json", {}).get("state", {}))
        views = []
        for cell in doc.get("cells", []):
            if cell.get("cell_type") != "code":
                continue
            for output in cell.get("outputs", []):
                data = output.get("data") if isinstance(output, dict) else None
                if not isinstance(data, dict) or TYPED not in data:
                    continue
                checked += 1
                spec = data.get(TYPED)
                if not isinstance(spec, dict) or spec.get("schema") != "soil.mu.plot.v1":
                    errors.append(f"{name}: typed Mu output is not soil.mu.plot.v1")
                for mime in ("image/svg+xml", "image/png", "text/plain"):
                    if not data.get(mime):
                        errors.append(f"{name}: Mu output missing {mime}")
                if "application/json" in data:
                    errors.append(f"{name}: Mu output would prefer the JSON tree over static fallback")
                view = data.get("application/vnd.jupyter.widget-view+json")
                if isinstance(view, dict) and view.get("model_id"):
                    views.append(view["model_id"])
        for model_id in views:
            model = state.get(model_id)
            if not model:
                errors.append(f"{name}: missing saved widget state for {model_id}")
                continue
            layout = (model.get("state") or {}).get("layout")
            if isinstance(layout, str) and layout.startswith("IPY_MODEL_"):
                if layout.removeprefix("IPY_MODEL_") not in state:
                    errors.append(f"{name}: missing saved LayoutModel for {model_id}")
        if not views:
            errors.append(f"{name}: no widget-view outputs to verify")
    if errors:
        for error in errors:
            print(f"FAIL {error}")
        return 1
    print(f"OK {checked} typed Mu outputs across {len(NOTEBOOKS)} deployed notebooks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
