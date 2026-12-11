# Journals quality rubric

Version: **1.0.0**  
Machine-readable form: [`quality-rubric.json`](quality-rubric.json)  
Catalog: [`catalog.json`](catalog.json)  
Scope: every actual notebook under the deployed `Getting Started/` and
`workbench/` routes. `ContactGraph` is a source-only private template and is not
published as an executable Journal.

This rubric is the release gate. A notebook may be **blocked** or **unavailable**
without pretending to be complete, but it may not be silently omitted from the
catalog. Kernel success alone is not visual acceptance.

## Status vocabulary

| Status | Meaning |
|---|---|
| `pass` | Safe cells ran on a clean kernel; outputs and visual evidence are current. |
| `pass_with_gap` | Core path passes, and the remaining limitation is written in the notebook and catalog. |
| `blocked` | A mutation, fixture, capability or visual acceptance is deliberately not run. The exact blocker is recorded. |
| `unavailable` | An external provider or credential is absent. The notebook reports unavailable and invents no data. |
| `template` | A source template with no authorized execution or private data boundary. |

## Required quality

1. **Purpose and prerequisites.** A short purpose, kernel/image, data source and
   required authorization are visible before the first code cell. Long setup is
   folded into one Markdown cell, not a wall of debug output.
2. **Minimal idiomatic Soil.** Cells are short, use real shared libraries, and
   keep stable cell IDs. Browser JavaScript does not become a second Soil
   interpreter and notebook-local Python does not render fake marks.
3. **Meaningful data.** Data is real, or deterministic and explicitly labelled
   synthetic. No hard-coded screenshot, no invented counts, no hidden provider
   fallback.
4. **Consistent presentation.** One notebook title. Concise Markdown, correct
   math, typed outputs (`text/html`, `application/json`, `image/svg+xml`, image
   or audio MIME). No duplicate headings, badge soup, technical hashes in chrome,
   debug footers or permanently visible reset/export controls.
5. **Visible plots.** SVG marks are the default first paint. WebGPU is optional
   and may not be promoted until a real visible-mark pixel test passes. Charts
   have one title/menu, subtle dashed horizontal grid, compact ticks, a legend
   below the plot, and substantial samples where the data supports them.
6. **Accessible layout.** Light and dark themes, narrow viewports down to 320 px,
   keyboard and touch equivalents where the interaction is meaningful.
7. **Provenance on demand.** The source, data scope, freshness and pinned library
   revision are available through a menu or receipt without adding permanent
   chrome.
8. **Safe clean run.** The qualification runner starts a fresh kernel per
   notebook. Shared-image mutations, external writes, payments, email and deploy
   cells are blocked or run only against a disposable fixture with explicit
   owner authorization.
9. **Evidence.** Each status points to a real qualification report, test, receipt
   or screenshot. Mockups and pre-baked outputs are not acceptance evidence.

## First-cut tier order

The first cut covers Getting Started and the Workbench in this order:

1. `Core`, `LiveImage`, `LoamSession`, `Present`
2. `FplScrum`
3. `MuPreview`, `MuGallery`
4. The remaining actual Workbench inventory (`GettingStarted`, `Signal`,
   `WorktreeImage`, `RecordsReadonly`, `SalesPipeline`)

## Gate

```sh
sh integrations/jupyter/journals/ci.sh
```

The static gate verifies the catalog schema, source hashes, stable cell IDs,
required quality fields, the delivered inventory and the navigation aliases.
With `JOURNALS_LIVE_ROOT` set it also verifies deployed hashes and runs live
kernel qualification. Blocked notebooks remain blocked; they do not become a
pass because the runner skipped them.
