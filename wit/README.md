# Canonical language-facing WIT

This directory is the Soil/Tend language-facing contract surface. It currently
publishes exactly:

| Package | Version | Source |
|---|---|---|
| `soil:http` | `0.2.0` | `wit/soil-http.wit` |
| `soil:inference` | `0.4.0` | `wit/soil-inference.wit` |
| `soil:streams` | `0.1.0` | `wit/soil-streams.wit` |
| `soil:digest` | `0.1.0` | `wit/soil-digest.wit` |

The runtime host contracts for VFS, Records, Index, Spore, Principal, Creds and
the other `soil:` capabilities live in Loam until the compiler/Tend and Loam
owners publish one canonical package tree. In particular:

- VFS `1.0.0`, VFS mutation `0.1.0`, VFS CID `0.2.0`, Index `1.2.0`, Records
  `0.1.0` are the current Loam host contracts.
- `soil:http@0.2.0` now matches the executable Loam contract. The language
  bindings include `response-stream`/`open`; resource execution remains blocked
  on compiler lowering.
- `soil:inference@0.4.0` is still a proposal. The executable Loam contract is
  `0.3.0`; do not advertise 0.4.0 as available.
- A package migration needs an owner-approved version/digest change, not a
  wholesale tree copy.

`discovery.json` is generated from this directory by
`scripts/wit-discovery.py`. It is the machine-readable discovery input for the
REPL, LSP and Theseus code mode, not a hand-written tool catalog. See
[`docs/wit-discovery.md`](../docs/wit-discovery.md) and the
[`2026-12-06 ownership decision`](../docs/wit-ownership-decision-20261206.md).
