# URGENT P0 — LorenzTrails Soil kernel/context compatibility fix

Date: 2026-12-12 (Agora One lane `journals-lorenz-p0-fix-1212`)  
Branch: `feat/journals-wavelab-p0-interaction-1212`  
Code commit: `d244f19`  
Isolated worktree: `/home/ajmwagar/work/journals-wavelab-p0-interaction-1212`  
No founder image/session reset, no broad restart.

## Actual root cause

Not a digest bypass and not a failed Tend lock. LorenzTrails was deployed with
kernelspec **`soil-mu-gallery`**, whose spec used the relative
`TEND_CONTEXT="tend.context.soil"`. That kernel points at image
`journals-mu-tend`, whose canonical root is
`/home/ajmwagar/src/soil-mu-gallery-canonical-1209`. The relative path therefore
resolved **inside the image root** to the gallery context:

```text
lock digest sha256:5d4ecaead1d5a0e4a87eab1c7cb4c88245b4a9014c3bbec09a77cfcfdba7092e
sources 7, Mu 2.0.0, no numerics/lorenz-trails or trajectory support
```

That is exactly the loader receipt in the founder's error. The wrong image /
wrong context was loaded successfully (the receipt is `(ok ...)`), but it is
not the Mu 2.1.0 + numerics context the Lorenz 3D notebook needs. The old kernel
then compared the **loader receipt text** to `MU_LIBRARY_VERSION` /
`TEND_CONTEXT_VERSION` instead of parsing a separate package-version probe,
producing the misleading mismatch message.

The deployed notebook also still contained Python setup/recompute cells from the
previous preview deployment.

## Fix

- New isolated image **`lorenz-3d-1212`** with canonical root
  `/home/ajmwagar/work/journals-wavelab-p0-interaction-1212` and the corrected
  full Tend context.
- New kernelspec **`soil-mu-3d-1212`** with **absolute** `TEND_CONTEXT`,
  `MU_LIBRARY_VERSION=2.1.0`, `TEND_CONTEXT_VERSION=1.0.0`, image/lock verified.
- Kernel `_ensure` now:
  1. requires a structured `(ok ... tend.context.v1 ...)` loader receipt;
  2. runs a separate `(list (mu/version) (journals-runtime:version))` probe;
  3. requires exactly the expected version list;
  4. fails closed with a named stale-session error on wrong image/context instead
     of comparing the receipt to version strings.
  Digest verification remains in the Tend loader; there is no bypass.
- Added host-owned declarative trajectory support: `numerics/lorenz-live`,
  `mu/trajectory3d`, kernel `trajectory3d` output, and `MuTrajectory3D`.
- Replaced the notebook with pure Soil:
  `lorenz/sigma`, `lorenz/rho`, `lorenz/epsilon` declarations plus
  `(mu/trajectory3d ... (numerics/lorenz-live ...))`. **No Python cells.**

## Exact corrected deployed notebook

- Path: `workbench/LorenzTrails.ipynb`
- SHA-256: `8b2113e5d0d2021a27a00415cbe76a78d4d9ef09ab322a52c192a0f837290909`
- URL: https://jupyter.fpl.dev/lab/tree/workbench/LorenzTrails.ipynb
- Kernelspec: `soil-mu-3d-1212`
- Code: 2 code cells, 10 nonblank Soil lines, no Python imports/bridge calls.

## Actual fresh-kernel test

Tested the exact deployed notebook through the **real authenticated JupyterLab
preview** using a fresh scoped kernel session (`soil-mu-3d-1212`), not a
standalone HTML/browser fixture:

- Run All: **1 trajectory widget, 0 cell errors, 0 console errors**
- Actual mode: **WebGPU**, NVIDIA `ampere`
- Live rho change: `28 → 35`
- Final separation: `0.20265554651861437 → 4.302199011843561`
- Post-change status: `WebGPU · nvidia ampere · 702 pts · 5.30 ms`
- No Python cell executed; no old image/session was reset.

## Tests

- New Lorenz regression test: **4 OK**.
- `verify.py`: **OK 22 journals, 21 inventory notebooks, 11 landing files**.
- `tend context --check`: **OK**.
- Full `integrations/jupyter/tests` under the current very high host load
  (load average >50 during the first run, ~26 on rerun): **143/144** after new
  tests, with one pre-existing load-sensitive WaveLab WebKit timing assertion
  failing at 82 ms; all functional Lorenz/WaveLab tests pass. The new Lorenz
  test suite is green. This is recorded honestly rather than hiding the host-load
  flake.

## Required user action

Close any old LorenzTrails tab/session that is still attached to
`soil-mu-gallery`, then reopen:

`https://jupyter.fpl.dev/lab/tree/workbench/LorenzTrails.ipynb`

It now requests `soil-mu-3d-1212`. If an old kernel is still attached, use
**Kernel → Restart Kernel and Run All Cells**. Existing founder images/sessions
were not reset; the new `lorenz-3d-1212` image is scoped separately.

## VFS evidence (authorized Desktop `fpl`, principal `avery@fpl.dev`)

Manifest: `vfs://fpl/artifacts/journals/lorenz-p0-fix-1212/VFS-MANIFEST.json`  
Manifest content id: `blake3:6d29de1b320f9a287f1cacbe07bdcbf05e213794a06bd310af44213d828a7532`  
Attachments: `vfs://fpl/artifacts/journals/lorenz-p0-fix-1212/attachments.json`  
Attachments content id: `blake3:ddbc7844d286724ddd6ca49ee766446c3c7b0f9710feed371c2ba63ee6630dc5`

| Artifact | Content id | Role |
|---|---|---|
| `root-cause.json` | `blake3:fdd6957e8dacde46e7915560b973f2e1016d1157e6df852ff343e802aef0e1ae` | root-cause detail |
| `live-browser.json` | `blake3:fb5aaf2cf7d2b261b431e3030f0a485940355954b837f11d577323d491db1fb2` | actual live Run All/rho evidence |
| `live-actual-rho35.png` | `blake3:7c872a5c3eec4686d93ff3b70ec56e5fee8bf01e51cfba1a15fd2747d5af9e50` | actual authenticated live rho=35 screenshot |
| `runall-rho35.png` | `blake3:67941e3c6891715bf20cce9e3882aacd0697aca30e1eae81a2ee794e9e805d11` | isolated Run All/rho screenshot |
| `source/LorenzTrails.ipynb` | `blake3:aaaa2f9f7de65cb8bf09ab259038d805233058c2314f9a626d727e00c1a8106e` | corrected pure-Soil notebook |
| `source/kernel-soil-mu-3d-1212.json` | `blake3:e975ddc4c3642baffccb278bff275675003377f779e1de9733d7099e62ee13a7` | new kernelspec |
| `source/mu_gallery_kernel.py` | `blake3:3c483ae0047a45a5677ad6511ca064103a3aa726690a2baed8bc2ef824afdbe0` | corrected kernel loader/version validation + trajectory output |
| `source/mu_trajectory3d.js` | `blake3:3814eeddb033336f8401f1a64f77730ab8440fa2cd88068c6a3b0f57e1a9b8c4` | host-owned trajectory renderer |
| `source/mu_trajectory3d_present.py` | `blake3:70a1e6c65d52161dcde289601b19cf48ecdb8b6a874d29fd575bdd2c5d4274df` | widget |
| `source/numerics.soil` | `blake3:9a047bb96dfd8685a77977ef7d2b38f7b7f32508a0216eb66af5b1b9987e22de` | numerics/lorenz-live |
| `source/mu_api.soil` | `blake3:e64689ac8c5f8c636d7d99b7330f66b6618e8a38b5fd2b36050c6375e7442b1f` | mu/trajectory3d |
| `source/tend.lock.json` | `blake3:70d584ae8ca674e23770ac42f8554afaa19bf0346ef4412fcac4d0fd6b80ad65` | regenerated lock |
| `source/tend.context.soil` | `blake3:f2f161c4f813bbfa9ac5cf1e54c11fec7769a754e84cf5c3a0ab80903d7ff1c3` | absolute verified context |
| `logs/test-declarative.log` | `blake3:582ffa689c2b8b91511633416ba017d270d3d25284675d6d17fe5220c6a9da12` | new regression tests |
| `logs/tests-all-rerun.log` | `blake3:83e21aa26d9e9b754d9cf8f8bca225ae86f33b45e5e74233d3a6b85fd51acce6` | full suite rerun (host load caveat) |
| `logs/verify.log` | `blake3:83b9eab8244c93c2f451333cf60a46df797ca1263786ed53555eb08526ffa46a` | catalog/static verify |
| `logs/tend-check.log` | `blake3:9630290edddaf2126ea534306550753ac9301090329c2b53fc577518444ced55` | Tend context check |

Transcript prefix `vfs://fpl/artifacts/transcripts/journals-lorenz-p0-fix-1212/`:

| Attachment | Content id |
|---|---|
| `live-actual-rho35.png` | `blake3:7c872a5c3eec4686d93ff3b70ec56e5fee8bf01e51cfba1a15fd2747d5af9e50` |
| `runall-rho35.png` | `blake3:67941e3c6891715bf20cce9e3882aacd0697aca30e1eae81a2ee794e9e805d11` |
| `root-cause.json` | `blake3:fdd6957e8dacde46e7915560b973f2e1016d1157e6df852ff343e802aef0e1ae` |
| `live-browser.json` | `blake3:fb5aaf2cf7d2b261b431e3030f0a485940355954b837f11d577323d491db1fb2` |
| `test-declarative.log` | `blake3:582ffa689c2b8b91511633416ba017d270d3d25284675d6d17fe5220c6a9da12` |

WaveLab P0/declarative fixes remain on the same branch; no shared kernel restart
or production promotion is claimed.
