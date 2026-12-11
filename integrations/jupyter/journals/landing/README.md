# FPL Journals

This workspace contains stable examples, read-only data journals, development
notebooks, and older experiments. Start with the plot-first
[`Showcase`](workbench/Showcase.ipynb), then open
[`Getting Started/Start Here.ipynb`](Getting%20Started/Start%20Here.ipynb).

| Folder | Use |
|---|---|
| [Showcase](workbench/Showcase.ipynb) | live plot-first index of the best-qualified journals |
| [Workbench](workbench/Workbench.ipynb) | rendered curated navigation for every workbench notebook |
| [Getting Started](Getting%20Started/README.md) | first runnable examples and kernel basics |
| [Analysis](Analysis/README.md) | read-only records, scrum and CRM journals |
| [Libraries and Development](Libraries%20and%20Development/README.md) | Present, Mu, SignalLab, MathLab and Loam image development |
| [Experiments](Experiments/README.md) | dated prototypes, not stable examples |
| [Archive](Archive/README.md) | superseded receipts kept for provenance |

Original notebook paths are unchanged. The folders are navigation symlinks or
index pages pointing back to those paths, so existing notebook URLs and VFS/Git
lineage remain valid.

## Quality rubric and qualification

The versioned rubric is [`JOURNALS-QUALITY-RUBRIC.md`](JOURNALS-QUALITY-RUBRIC.md) with a machine-readable catalog at [`quality-rubric.json`](quality-rubric.json). Every actual Workbench notebook is catalogued with a tier, status, purpose, prerequisites, data source, run policy and evidence.

The last live qualification report is [`JOURNALS-QUALIFICATION.md`](JOURNALS-QUALIFICATION.md). The bounded first-cut inventory and before/after Mu evidence are in [`JOURNALS-FIRST-CUT-1211.md`](JOURNALS-FIRST-CUT-1211.md).
It records per-notebook and per-cell pass/fail/blocked status, exact notebook
SHA-256, kernel name, runtime, durations, and sanitized errors. It is not a
blanket green status: mutation-bearing experiments and unreviewed external
capability cells are blocked by policy.

Per-notebook status is also in `catalog.json`. MuGallery is now SVG-first on the canonical Present renderer; its WebGPU path is not promoted. Reproduce with the installed preview runtime:

```sh
/home/ajmwagar/swiss-watch/jupyter-preview/venv/bin/python \
  integrations/jupyter/journals/qualify.py \
  --json-out artifacts/journals-qualification-1210.json
```
