# Canonical language-facing WIT

This directory is the Soil/Tend language-facing contract surface. It currently
publishes exactly:

| Package | Version | Source |
|---|---|---|
| `soil:http` | `0.1.0` | `wit/soil-http.wit` |
| `soil:inference` | `0.4.0` | `wit/soil-inference.wit` |
| `soil:streams` | `0.1.0` | `wit/soil-streams.wit` |

The runtime host contracts for VFS, Records, Index, Spore, Principal, Creds and
the other `soil:` capabilities live in Loam until the compiler/Tend and Loam
owners publish one canonical package tree. In particular:

- VFS `1.0.0`, VFS mutation `0.1.0`, VFS CID `0.2.0`, Index `1.2.0`, Records
  `0.1.0` are the current Loam host contracts.
- `soil:http` and `soil:inference` are intentionally **not** copied here from
  Loam. Their language-facing and host-facing versions differ today; copying
  one over the other would fake compatibility.
- A package migration needs an owner-approved version/digest change, not a
  wholesale tree copy.

`discovery.json` is generated from this directory by
`scripts/wit-discovery.py`. It is the machine-readable discovery input for the
REPL, LSP and Theseus code mode, not a hand-written tool catalog. See
[`docs/wit-discovery.md`](../docs/wit-discovery.md) and the
[`2026-12-06 ownership decision`](../docs/wit-ownership-decision-20261206.md).
