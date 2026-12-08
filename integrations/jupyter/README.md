# Optional Jupyter kernel for Soil

An adapter, not an interpreter: each cell line is sent to the existing native
`soil-repl` and its printed value is returned. No second runtime, no Python
re-implementation of Soil.

## Install

```sh
pip install ipykernel            # only host dependency
python -m integrations.jupyter.soil_kernel --help   # sanity check
jupyter kernelspec install --user integrations/jupyter --name soil
```

Point it at a REPL with `SOIL_REPL=/path/to/soil-repl` (default
`~/.local/share/soil/bin/soil-repl`) and `SOIL_ROOT` (default `~/src/fungOS/soil`).

## Known limitation

The REPL must speak one-expression-per-line / one-value-per-line. If it does
not, the kernel is wrong for it — the fix belongs in the REPL, not here.
