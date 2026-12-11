# Soil rich playground — example v1.0.0

Versioned executable-documentation example using the canonical Soil kernel. The
preview is **read-only and inert**: it is sanitized static HTML and runs no code.
Open the notebook and explicitly run or Save As/fork it to execute.

- [Read-only rendered preview](/files/examples/soil/rich-playground/1.0.0/preview.html)
- [Open / fork in JupyterLab](/lab/tree/examples/soil/rich-playground/1.0.0/notebook.ipynb)
- [Manifest](manifest.json)

![Read-only preview](preview-thumb.png)

## Required metadata

```text
kernel: Soil (canonical typed execution)
language: soil
capabilities: kernel.soil, presentation, vfs.read
media: text/html, image/png, audio/wav
execution: explicit user action only
preview: read-only sanitized HTML; no scripts or iframes
fork: open in JupyterLab, then Save As
```

Notebook cells have stable IDs; see `manifest.json`. VFS assets are referenced by
path and digest, not embedded paths. No automatic execution occurs in this page.
