#!/bin/sh
# Capture bounded, real Mycelium CLI JSON for an integrated Journal demo.
# Usage: scripts/capture-mycelium-snapshot.sh DEST_DIR
set -eu
DEST=${1:?usage: capture-mycelium-snapshot.sh DEST_DIR}
mkdir -p "$DEST"
mycelium resources --json > "$DEST/resources.json"
mycelium services --json > "$DEST/services.json"
mycelium frontdoor status --json > "$DEST/frontdoor.json"
cat > "$DEST/PROVENANCE.json" <<JSON
{
  "schema": "mycelium.journal.snapshot.v1",
  "captured_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "commands": [
    "mycelium resources --json",
    "mycelium services --json",
    "mycelium frontdoor status --json"
  ],
  "note": "Authorized live CLI snapshots; no secrets, credentials or private records are embedded."
}
JSON
