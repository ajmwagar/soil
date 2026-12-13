#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PYTHON=${PYTHON:-python3}
"$PYTHON" -m unittest discover -s "$HERE/../tests" -p 'test_*.py' -v
"$PYTHON" "$HERE/verify.py"
if [ "${JOURNALS_LIVE_ROOT:-}" != "" ]; then
  "$PYTHON" "$HERE/verify.py" --root "$JOURNALS_LIVE_ROOT"
  "$PYTHON" "$HERE/verify_persistence.py" --root "$JOURNALS_LIVE_ROOT"
  "$PYTHON" "$HERE/qualify.py" --root "$JOURNALS_LIVE_ROOT" --json-out "${JOURNALS_REPORT:-/tmp/journals-qualification.json}"
fi
