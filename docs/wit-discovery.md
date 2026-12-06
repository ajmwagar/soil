# WIT discovery manifest

Status: implemented generator and generated canonical manifest.

The REPL, LSP and Theseus code mode need the same facts: which WIT package is
available, which version and digest it has, what its functions and resources
look like, where it came from, and which grant a Spore must declare. That data
already exists in WIT and the host package graph. `scripts/wit-discovery.py`
reads it instead of maintaining a second hand-written catalog.

## Generate

Canonical Soil language-facing contracts:

```sh
scripts/wit-discovery.py --root soil=wit > wit/discovery.json
```

A runtime view adds the Loam host contracts without copying them. Keep it a
separate manifest from the language-facing one; do not merge providers that
publish the same package version with different bytes:

```sh
scripts/wit-discovery.py \
  --root loam-vfs=../loam/crates/loam/wit/vfs \
  --root loam-records=../loam/wit/soil-records.wit \
  --root loam-inference=../loam/wit/soil-inference.wit \
  --root loam-http=../loam/crates/loam/wit/http \
  --root loam-stream=../loam/crates/loam/wit/stream \
  > wit/discovery.loam.json
```

The root label is the provider identity. If the same package appears from more
than one root, the generator merges it only when the source digest is identical;
different bytes for one package are a hard error. There is no version-range
guessing. This is intentional: Soil `soil:streams@0.1.0` and Loam
`soil:streams@0.1.0` currently differ in source bytes, and Loam's HTTP/inference
packages are different versions. A combined invocation fails rather than
pretending one contract is the other.

## Schema

`schema` is `soil.wit.discovery@1`. Each package records:

- canonical `name`, `interface` base, `version`
- `provider` / `providers` from the root label
- `grants`: the package base a Spore declares, never a secret value
- `source`: root, exact WIT files, whole-source digest and per-file digests
- `interfaces`: names, docs, functions, resources, type IDs
- function `params`, `result`, resolved `signature`, docs
- resources: methods, docs, and `drop: "implicit-on-owned-handle"` (WIT owns
  drop; there is no separate destructor to invent)
- `handles`: every `own<resource>` / `borrow<resource>` occurrence with type IDs

Example:

```json
{
  "schema": "soil.wit.discovery@1",
  "packages": [
    {
      "name": "soil:inference@0.4.0",
      "provider": "soil",
      "grants": ["soil:inference"],
      "source": {"files": ["wit/soil-inference.wit"], "digest": "sha256:..."},
      "interfaces": [
        {
          "name": "inference",
          "functions": [
            {"name": "open-stream", "signature": "open-stream(request: request) -> result<own<completion-stream>, error>"}
          ],
          "resources": [
            {"name": "completion-stream", "drop": "implicit-on-owned-handle", "methods": []}
          ]
        }
      ]
    }
  ]
}
```

## Client use

- **LSP** resolves completion/hover from `interfaces[].functions[].signature` and
  `docs`; resources appear as types with explicit `own`/`borrow` signatures.
- **REPL** lists packages and functions from the same JSON and uses `grants` to
  explain why a form is unavailable.
- **Theseus code mode** matches a capability to a package and passes only the
  package grant name to the existing manifest/install path.

No client needs a tool catalog, secret value, or a second provider registry.

## Gate

`scripts/test-wit-discovery.sh` checks the resource fixture and regenerates the
canonical manifest, then diffs it against `wit/discovery.json`. A stale checked-in
manifest fails the test.
