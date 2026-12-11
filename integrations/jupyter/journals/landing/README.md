# FPL Journals

This workspace contains stable examples, read-only data journals, development
notebooks, and older experiments. Start with [`Getting Started/Start Here.ipynb`](Getting%20Started/Start%20Here.ipynb).

| Folder | Use |
|---|---|
| [Getting Started](Getting%20Started/README.md) | first runnable examples and kernel basics |
| [Analysis](Analysis/README.md) | read-only records, scrum and CRM journals |
| [Libraries and Development](Libraries%20and%20Development/README.md) | Present, Mu and Loam image development |
| [Experiments](Experiments/README.md) | dated prototypes, not stable examples |
| [Archive](Archive/README.md) | superseded receipts kept for provenance |

Original notebook paths are unchanged. The folders are navigation symlinks or
index pages pointing back to those paths, so existing notebook URLs and VFS/Git
lineage remain valid.

## Qualification

The last live qualification report is [`JOURNALS-QUALIFICATION.md`](JOURNALS-QUALIFICATION.md).
It records per-notebook and per-cell pass/fail/blocked status, exact notebook
SHA-256, kernel name, runtime, durations, and sanitized errors. It is not a
blanket green status: mutation-bearing experiments and unreviewed external
capability cells are blocked by policy.

Reproduce with the installed preview runtime:

```sh
/home/ajmwagar/swiss-watch/jupyter-preview/venv/bin/python \
  integrations/jupyter/journals/qualify.py \
  --json-out artifacts/journals-qualification-1210.json
```
