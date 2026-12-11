# Integrated Mycelium demos — FleetLab first slice

Lane: `journals-integrated-mycelium-demos-1211`  
Base: `93e5c162c95634992aaeea2f7f31cb9e99830c71`  
Implementation: `759fc870503f3731392567b95620d45d50f989a1`

## Principle

Reusable Tend clients and Mu widgets before notebook boilerplate. FleetLab is
one short client call; it does not parse Mycelium JSON in the notebook or
carry a second inventory.

## Added

- `lib/mycelium.soil` 1.0.0 (`soil:mycelium@1.0.0`): pure shaping over
  authorized `mycelium resources/services/frontdoor --json` snapshots,
  kind counts, KPI rows, frontdoor rows, and one `soil.mu.reactive.v1`
  overview bundle.
- `lib/mu_api.soil`: reusable `(mu/bars title ((label value) ...) opts)`.
- `packages/mycelium/tend.soil`; `journals-runtime.tend.soil` root member;
  regenerated `tend.lock.json` / data-only `tend.context.soil`.
- `docs/libraries/mycelium.md`.
- `scripts/capture-mycelium-snapshot.sh` writes the real CLI snapshots plus
  `PROVENANCE.json` (commands and UTC capture time).
- `integrations/jupyter/journals/FleetLab.ipynb`: one code cell reading the
  three snapshots and calling `mycelium/overview-bundle`.

## Actual live proof

Authenticated live JupyterLab, isolated image `journals-data-1211`, kernel
`soil-mu-data-1211`, source copy `_repro/FleetLab-iso-1211.ipynb`.

```text
cards=2        tables=3 (summary + resource kinds + service kinds)
errors=0
resources=303  GPUs=18  storage volumes=285
services=45    service kinds=26
frontdoor listening=true  TLS verified=false  routes valid=true
routes=30      derived routes=14  service endpoints=10
```

Tests: full Journals suite **121 OK / 24 skipped**; catalog verify OK; Tend
package gate OK.

## Published images

Manifest:
`artifacts/transcripts/journals-integrated-demos-1211/attachments.json`
`blake3:ac12104cea3677795069b7121697006bc4fb7ab2b773f5d3a385719625c8cf6c`

| id | path | content id | pixels | bytes | sha256 |
|---|---|---|---:|---:|---|
| fleetlab_dark | `artifacts/transcripts/journals-integrated-demos-1211/fleetlab-dark.png` | `blake3:ca4751116369639356b10919257710402c6d56098f899e8266f0bbcd6453b19b` | 1440x1300 | 81295 | `2aa112bb089b0623f9ecfe23592271d72767be313110af45e3f0401b619a623b` |
| fleetlab_light | `artifacts/transcripts/journals-integrated-demos-1211/fleetlab-light.png` | `blake3:c8f208fb27d867853cb8aaa7b7ca105a8bf264da14acbed10d61b643d3142ec0` | 1440x1300 | 68816 | `ca166e42396766daeb4aa135dbd122dd9ff5371fa59d900fdcddcc27c4964b52` |
| fleetlab_services_dark | `artifacts/transcripts/journals-integrated-demos-1211/fleetlab-services-dark.png` | `blake3:30b16308398fafcb4e14d09a040d7cafa6327893092d26c0dda3742ed1ac54c0` | 1440x1300 | 95711 | `42a95b7f83deff5cec631a2853be9fc5a847bb104a49f5c27e0e442d1f2de4ae` |

All three `vfs_get` calls returned MCP `image` blocks with matching content id,
dimensions, size and SHA-256. Verification:
`artifacts/journals-integrated-demos-1211/vfs-get-verification.json`.

## Snapshot provenance

`artifacts/journals-integrated-demos-1211/mycelium-snapshot/PROVENANCE.json`
records the exact commands and capture time. No secrets, credentials or private
records are included.

## Boundaries / next

- Read-only client over authorized CLI JSON; no new Mycelium API or registry.
- Snapshots are point-in-time; refresh policy is the next lane increment.
- Stable `workbench/FleetLab.ipynb` deployment is not claimed; proof uses the
  isolated image `journals-data-1211`.
