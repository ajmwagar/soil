#!/bin/sh
# SPDX-License-Identifier: MIT OR Apache-2.0
# Bounded sidecar contract check. No Loam or Jupyter process is touched.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
OUT=$(printf '%s\n' \
 '{"method":"derivative","payload":{"expression":"x^3 - 3*x + 1","variable":"x","limits":{"max_expression_bytes":4096,"max_result_bytes":65536,"max_terms":512,"timeout_ms":5000}}}' \
 '{"method":"simplify","payload":{"expression":"2*x + x","limits":{"max_expression_bytes":4096,"max_result_bytes":65536,"max_terms":512,"timeout_ms":5000}}}' \
 '{"method":"evaluate","payload":{"expression":"x^3 - 3*x + 1","assignments":[{"name":"x","value":2}],"limits":{"max_expression_bytes":4096,"max_result_bytes":65536,"max_terms":512,"timeout_ms":5000}}}' \
 '{"method":"sample","payload":{"expression":"x^2","variable":"x","start":-1,"end":1,"count":3,"limits":{"max_expression_bytes":4096,"max_result_bytes":65536,"max_terms":512,"timeout_ms":5000}}}' \
 | "$HERE/bin/symengine-host")
printf '%s\n' "$OUT"
printf '%s\n' "$OUT" | grep -q '"-3 + 3\*x\*\*2"'
printf '%s\n' "$OUT" | grep -q '"numeric":3.0'
printf '%s\n' "$OUT" | grep -q '"samples":\[{"x":-1.0,"y":1.0}'
echo "symengine sidecar ok"
