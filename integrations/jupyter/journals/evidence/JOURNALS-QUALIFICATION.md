# FPL Journals live qualification

Last run: **2026-12-11T07:31:33+00:00**  
Deployed root: `/home/ajmwagar/swiss-watch/jupyter-preview/root`  
Runtime: `3.14.4 (main, Aug 20 2026, 10:41:58) [GCC 15.2.0]` / jupyter_client `8.10.0`

This is a live result. `blocked` is not a pass; it means the cell was not executed because it mutates shared state or invokes an unreviewed external capability.

## Summary

| Status | Notebooks |
|---|---:|
| passed | 33 |
| failed | 0 |
| blocked | 3 |
| invalid | 0 |

## Notebooks

| Notebook | Kernel | Status | Passed | Failed | Blocked | SHA-256 (first 16) |
|---|---|---|---:|---:|---:|---|
| `chartgpu-live-1209.ipynb` | `soil` | passed | 5 | 0 | 0 | `8b2889d5f89655d3` |
| `examples/soil/rich-playground/1.0.0/notebook.ipynb` | `soil` | passed | 9 | 0 | 0 | `c95be801f7cd39bc` |
| `loam-image-attach-1209.ipynb` | `loam-dev` | blocked | 0 | 0 | 3 | `bf69392434217a5c` |
| `preview.ipynb` | `python3` | passed | 1 | 0 | 0 | `b3ef1a7a15869114` |
| `soil-audio-lab-1209.ipynb` | `soil` | passed | 5 | 0 | 0 | `e98ebe62ecda240c` |
| `soil-chart-1209.ipynb` | `soil` | passed | 2 | 0 | 0 | `04294fde3ee74a5a` |
| `soil-devex-demo-1209.ipynb` | `soil` | passed | 6 | 0 | 0 | `0cb1892c00ae2556` |
| `soil-gpu-canvas-1209.ipynb` | `soil` | passed | 3 | 0 | 0 | `ab8f2374c0452aed` |
| `soil-gpu-lab-1209.ipynb` | `soil` | passed | 4 | 0 | 0 | `d54436e05911274f` |
| `soil-gpu-metrics-1209.ipynb` | `soil` | passed | 2 | 0 | 0 | `aa326064bbd1ffde` |
| `soil-gpu-playground-1209-v2.ipynb` | `soil` | passed | 7 | 0 | 0 | `1485ff9a474ef235` |
| `soil-gpu-playground-1209.ipynb` | `soil` | passed | 3 | 0 | 0 | `b21382ec9d2c1329` |
| `soil-highlight-1209-assets/soil-highlight-1209.ipynb` | `soil` | passed | 8 | 0 | 0 | `6f299c5ed97a09bf` |
| `soil-highlight-1209.ipynb` | `soil` | passed | 9 | 0 | 0 | `3fdb9ebc1ec16efd` |
| `soil-live-oscillator-1209.ipynb` | `soil` | blocked | 11 | 0 | 1 | `c3fecb5367db894d` |
| `soil-media-demo-1209.ipynb` | `soil` | passed | 6 | 0 | 0 | `0c54f1dd8b07664d` |
| `soil-media-proof-1209.ipynb` | `soil` | passed | 3 | 0 | 0 | `0220a9f12f51ee08` |
| `soil-playground-1209/soil-playground-1209.ipynb` | `soil` | passed | 8 | 0 | 0 | `9234be66dfe9636c` |
| `soil-playground-1209.ipynb` | `soil` | passed | 8 | 0 | 0 | `60e72fc055679262` |
| `soil-rich-1209.ipynb` | `soil` | passed | 4 | 0 | 0 | `2961a79b0d38da92` |
| `soil-rich-demo-1209.ipynb` | `soil` | passed | 5 | 0 | 0 | `8c7f9e9c7625de45` |
| `soil-rich-playground-1209.ipynb` | `soil` | passed | 9 | 0 | 0 | `c95be801f7cd39bc` |
| `visual-acceptance-1209/visual-acceptance-1209.ipynb` | `soil` | passed | 5 | 0 | 0 | `7b4f1d8cad2df9b0` |
| `visual-acceptance-1209.ipynb` | `soil` | passed | 6 | 0 | 0 | `bf404ddb95a7677e` |
| `workbench/Core.ipynb` | `soil` | passed | 3 | 0 | 0 | `1a05fba82a965da2` |
| `workbench/FplScrum.ipynb` | `soil-scrum-readonly` | passed | 2 | 0 | 0 | `126a5ddd11cced56` |
| `workbench/GettingStarted.ipynb` | `soil` | passed | 3 | 0 | 0 | `0abc33b5c5c55e31` |
| `workbench/LiveImage.ipynb` | `soil-live-image` | passed | 7 | 0 | 0 | `73f6269d9fc8e2be` |
| `workbench/LoamSession.ipynb` | `soil-dev-binding` | passed | 6 | 0 | 0 | `e5b7e9d610b18549` |
| `workbench/MuGallery.ipynb` | `soil-mu-gallery-v2` | passed | 4 | 0 | 0 | `25111d2ff02cf731` |
| `workbench/MuPreview.ipynb` | `soil-mu-gallery` | passed | 4 | 0 | 0 | `2875e0c132ef8a5c` |
| `workbench/Present.ipynb` | `soil` | passed | 6 | 0 | 0 | `88a2ce999ac751f4` |
| `workbench/RecordsReadonly.ipynb` | `soil-records-readonly` | passed | 4 | 0 | 0 | `cf25d78b798f1c91` |
| `workbench/SalesPipeline.ipynb` | `soil-twenty-pipeline` | passed | 2 | 0 | 0 | `11d907f68a06bda4` |
| `workbench/Signal.ipynb` | `soil` | passed | 3 | 0 | 0 | `d9b9b54ec4797963` |
| `workbench/WorktreeImage.ipynb` | `soil-wt-binding` | blocked | 0 | 0 | 4 | `bf353aded973720f` |

## Blocked by policy

- `loam-image-attach-1209.ipynb` cell `9a14717c`: mutates the loam-dev image generation
- `loam-image-attach-1209.ipynb` cell `05a99acc`: mutates the loam-dev image generation
- `loam-image-attach-1209.ipynb` cell `e979e5c7`: mutates the loam-dev image generation
- `soil-live-oscillator-1209.ipynb` cell `b97efa09`: unreviewed external wasi:webgpu host-call
- `workbench/WorktreeImage.ipynb` cell `wt-inspect-1`: mutates journals/loam-worktree-a generation; dedicated fixture required
- `workbench/WorktreeImage.ipynb` cell `wt-patch`: mutates journals/loam-worktree-a generation; dedicated fixture required
- `workbench/WorktreeImage.ipynb` cell `wt-call`: mutates journals/loam-worktree-a generation; dedicated fixture required
- `workbench/WorktreeImage.ipynb` cell `wt-inspect-2`: mutates journals/loam-worktree-a generation; dedicated fixture required

## Additional live checks

- Soil kernel start/restart/interrupt: **ok** (start 0.628 s, restart 0.634 s, recovered after interrupt: ok).
- Fresh isolated loamd fixture `journals-qual-fresh-1210`: start **True**, eval `(+ 1 2)` → `3`, definition read → `42`, stop **True**.

## Reproduce

From a checkout of the Soil Journals repository/worktree:

```sh
JOURNALS_LIVE_ROOT=/home/ajmwagar/swiss-watch/jupyter-preview/root
/home/ajmwagar/swiss-watch/jupyter-preview/venv/bin/python integrations/jupyter/journals/qualify.py \
  --root "$JOURNALS_LIVE_ROOT" --json-out artifacts/journals-qualification-1210.json
sh integrations/jupyter/journals/ci.sh
```


## Browser evidence

Captured from the authenticated `https://notebooks.myc` JupyterLab surface. The token is removed from the visible URL before the screenshot.

- [`artifacts/journals-qualification-1210/workspace-tree.png`](artifacts/journals-qualification-1210/workspace-tree.png)
- [`artifacts/journals-qualification-1210/getting-started.png`](artifacts/journals-qualification-1210/getting-started.png)
- [`artifacts/journals-qualification-1210/fpl-scrum.png`](artifacts/journals-qualification-1210/fpl-scrum.png)
- [`artifacts/journals-qualification-1210/mu-gallery.png`](artifacts/journals-qualification-1210/mu-gallery.png)

## Machine-readable report

The sanitized JSON report is deployed beside the screenshots: [`artifacts/journals-qualification-1210.json`](artifacts/journals-qualification-1210.json).

