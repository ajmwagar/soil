# Jupyter kernel

The optional Jupyter adapter lives in
[`integrations/jupyter`](../integrations/jupyter/README.md). It starts the
existing persistent native `soil repl` and sends each cell to it; it is a
transport adapter, not another evaluator.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e integrations/jupyter
soil-jupyter-install --user
jupyter lab integrations/jupyter/examples/soil-dev.ipynb
```

Image results use the existing bounded REPL presentation descriptor. The host
must name one local asset in `SOIL_JUPYTER_ASSET`; the adapter verifies its
SHA-256, byte length, and image magic before publishing `image/png` or another
supported image MIME. It does not fetch URLs or access VFS.

Current native REPL behavior terminates the REPL on an evaluation error. The
kernel reports the error and restarts a fresh image; state therefore does not
survive an error. See the package README for configuration, the actual
`jupyter_client` test, and the first-slice limits.
