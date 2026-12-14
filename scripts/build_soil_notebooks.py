#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Author Soil-only notebook copies. This script writes notebook JSON only."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOURNALS = ROOT / "integrations/jupyter/journals"
RON = (ROOT / "artifacts/journals-transmog-enclosure-1212/enclosure-coupon.ron").read_text(encoding="utf-8")
THROUGH_RON = RON.replace(
    'id: FeatureId(6), name: Some("Non-standard blind flat-bottom hole"), body: BodyId(0), enabled: true,\n            op: Manufactured(Bore(\n                diameter: DesignValue(value_mm: 5.5, provenance: Authored), depth: DesignValue(value_mm: 7.0, provenance: Authored),\n                cap_height: None, cap: Flat, blind: true,',
    'id: FeatureId(6), name: Some("Standard through hole"), body: BodyId(0), enabled: true,\n            op: Manufactured(Bore(\n                diameter: DesignValue(value_mm: 5.0, provenance: Authored), depth: DesignValue(value_mm: 10.0, provenance: Authored),\n                cap_height: None, cap: Flat, blind: false,'
)
assert THROUGH_RON != RON


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip().splitlines(True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": text.strip().splitlines(True)}


def notebook(name: str, cells: list[dict], mode: str) -> None:
    nb = {
        "cells": cells,
        "metadata": {
            "kernelspec": {
                "name": "soil-engineering",
                "display_name": "Soil (engineering provider, source-qualified)",
                "language": "soil",
            },
            "language_info": {"name": "soil", "mimetype": "text/x-soil", "file_extension": ".soil"},
            "soil_journal": {
                "name": name,
                "mode": mode,
                "status": "source-qualified; live Jupyter blocked on soil-v6cj",
                "provider": "fpl.engineering.native@0.1.0",
                "tend_package": "journals-engineering@0.1.0",
                "bindings": "std/bindings/fpl-engineering.generated.soil (soil-witgen)",
                "original": "preserved unchanged",
            },
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    (JOURNALS / f"{name}.ipynb").write_text(json.dumps(nb, indent=1) + "\n", encoding="utf-8")


HEADER = """
> **Source-qualified Soil notebook.** Every code cell is Soil and calls the
> generated `fpl:engineering` WIT lowering through the Tend
> `journals-engineering@0.1.0` package. The original Python notebook and its
> cached outputs are preserved unchanged as historical evidence.
>
> Live Jupyter execution is blocked on `soil-v6cj`: the native image REPL is
> closed-vocabulary, the managed external image has no provider import, and
> `loam run` does not stream stdin for a persistent image. The source is
> executable through the isolated `soil-engineering` command transport; see the
> receipt.
"""

# EngineeringLab Soil
notebook("EngineeringLabSoil", [
    md("# EngineeringLab · Soil-only native Transmog\n" + HEADER),
    code(f'(defun engineering/design-ron ()\n  {json.dumps(RON)})'),
    code('''
(mu/trajectory3d "EngineeringLab Soil · enclosure"
  (engineering/engineering-experiment
    (engineering/geometry (engineering/design-ron) "enclosure-soil")
    "EngineeringLab Soil"))
'''),
    code('''
(let ((s (engineering/stackup 10.770 10.160 82.55 "m")))
  (println (str "nominal=" (field s :nominal-clearance-mm)
                " worst=" (field s :worst-clearance-mm)
                " mismatch=" (field s :worst-mismatch-mm)
                " margin=" (field s :margin-mm)
                " assembles=" (field s :assembles))))
'''),
    md("""
## Limits

This is actual Transmog geometry/DFM over the native provider. It does not claim
FEA, CFD, CAM or a manufacturing release. The mesh scene is presented by the
existing Mu renderer; the notebook contains no Python and no numerical engine.
"""),
], "engineering-mesh-soil")

# EngineeringLabLive Soil
notebook("EngineeringLabLiveSoil", [
    md("# EngineeringLab Live · Soil reactive control\n" + HEADER),
    code(f'(defun engineering/design-authored ()\n  {json.dumps(RON)})'),
    code(f'(defun engineering/design-through ()\n  {json.dumps(THROUGH_RON)})'),
    code('''
(mu/reactive
  "EngineeringLab Live Soil · native enclosure"
  (list
    (list :id "hole" :name "hole" :label "blind hole mode" :kind "text"
          :value "authored" :definition "engineering/hole-mode"))
  (list
    (mu/trajectory3d-output "scene"
      (field
        (engineering/engineering-experiment
          (engineering/geometry
            (if (= (engineering/hole-mode) "through")
                (engineering/design-through)
                (engineering/design-authored))
            "enclosure-live")
          "EngineeringLab Live Soil")
        :scene)))
  "fpl:engineering/native; Transmog geometry/DFM; Mu mesh scene")
'''),
    code('''
(let ((s (engineering/stackup 10.770 10.160 82.55 "m")))
  (println (str "stackup margin=" (field s :margin-mm) " assembles=" (field s :assembles))))
'''),
    md("""
The `engineering/hole-mode` definition is the Mu reactive parameter. The kernel
replays this same Soil cell through the provider when the control changes; there
is no Python widget callback or Python computation.
"""),
], "engineering-live-soil")

# EngineeringProviderLab Soil
notebook("EngineeringProviderLabSoil", [
    md("# Engineering Provider Lab · Soil-only WIT round-trip\n" + HEADER),
    code(f'(defun engineering/design-ron ()\n  {json.dumps(RON)})'),
    code('''
(let ((g (engineering/geometry (engineering/design-ron) "provider-soil")))
  (println (str "provider=" (field g :provider)))
  (println (str "design=" (field g :design-sha256)))
  (println (str "mesh=" (field g :mesh-content-hash))))
'''),
    code('''
(let ((s (engineering/stackup 10.770 10.160 82.55 "m")))
  (println (str "stackup margin=" (field s :margin-mm) " assembles=" (field s :assembles))))
'''),
    code('''
(let ((fk (engineering/fk 1000.0 600.0 0.7 -1.1)))
  (let ((pose (field fk :pose)))
    (println (str "fk x=" (field pose :x-mm) " y=" (field pose :y-mm)))
    (let ((ik (engineering/ik 1000.0 600.0 pose 0.0 0.0)))
      (println (str "ik converged=" (field ik :converged)
                    " iterations=" (field ik :iterations)
                    " error_mm=" (field ik :position-error-mm))))))
'''),
    code('''
(mu/trajectory3d "Engineering Provider Soil · mesh"
  (engineering/engineering-experiment
    (engineering/geometry (engineering/design-ron) "provider-soil")
    "Engineering Provider Soil"))
'''),
], "engineering-provider-soil")

# RoboticsLab Soil
notebook("RoboticsLabSoil", [
    md("# RoboticsLab · Soil-only articulated 2R\n" + HEADER),
    code('''
(mu/reactive
  "RoboticsLab Soil · articulated 2R"
  (list
    (list :id "q1" :name "q1" :label "FK q1" :kind "range" :min -2.5 :max 2.5
          :step 0.01 :value 0.7 :unit "rad" :definition "robotics/q1")
    (list :id "q2" :name "q2" :label "FK q2" :kind "range" :min -2.5 :max 2.5
          :step 0.01 :value -1.1 :unit "rad" :definition "robotics/q2")
    (list :id "target-q1" :name "target-q1" :label "IK target q1" :kind "range"
          :min -2.5 :max 2.5 :step 0.01 :value 0.4 :unit "rad"
          :definition "robotics/target-q1")
    (list :id "target-q2" :name "target-q2" :label "IK target q2" :kind "range"
          :min -2.5 :max 2.5 :step 0.01 :value 0.9 :unit "rad"
          :definition "robotics/target-q2"))
  (list
    (mu/trajectory3d-output "scene"
      (let ((target (engineering/fk 1000.0 600.0 (robotics/target-q1) (robotics/target-q2))))
        (let ((ik (engineering/ik 1000.0 600.0 (field target :pose)
                                  (robotics/q1) (robotics/q2))))
          (engineering/articulated-scene
            (engineering/articulation 1000.0 600.0
              (robotics/q1) (robotics/q2)
              (field ik :q1-rad) (field ik :q2-rad) 32)
            "RoboticsLab Soil")))))
  "fpl:engineering/native; black_book FK/IK; Mu articulated trajectory")
'''),
    code('''
(let ((target (engineering/fk 1000.0 600.0 0.4 0.9)))
  (let ((ik (engineering/ik 1000.0 600.0 (field target :pose) 0.0 0.0)))
    (println (str "ik converged=" (field ik :converged)
                  " iterations=" (field ik :iterations)
                  " q1=" (field ik :q1-rad) " q2=" (field ik :q2-rad)
                  " position_error_mm=" (field ik :position-error-mm)))))
'''),
    md("""
The articulation frames and the end-effector trace come from
`black_book::kinematics::forward_kinematics` through the generated WIT binding.
Soil composes only presentation records; it contains no kinematics.
"""),
], "robotics-soil")
