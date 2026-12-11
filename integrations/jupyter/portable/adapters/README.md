# Portable platform adapters

The artifact is built per platform with the same `build.py`:

```sh
# Linux x86_64
python3 build.py --version 0.4.0 \
  --wasmtime /opt/wasmtime/wasmtime \
  --out /tmp/soil-jupyter-portable-0.4.0-linux-x86_64.tar.gz

# macOS arm64
python3 build.py --version 0.4.0 \
  --wasmtime /opt/homebrew/bin/wasmtime \
  --out /tmp/soil-jupyter-portable-0.4.0-darwin-arm64.tar.gz
```

The build copies wasmtime to:

```text
bin/wasmtime-linux-x86_64
bin/wasmtime-darwin-arm64
```

`launch.py` selects the current platform tag, then `SOIL_WASMTIME`, then a
generic bundled `bin/wasmtime`, then `wasmtime` on `PATH`. No source checkout,
kernelspec directory, or `SOIL_*` environment variable is required at runtime.
Build on each target platform; do not reuse a Linux binary on macOS.
