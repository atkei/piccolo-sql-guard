#!/usr/bin/env bash
set -euo pipefail
constraints=$(mktemp)
trap 'rm -f -- "$constraints"' EXIT
uv lock --check
uv export --frozen --only-group build --no-emit-project --no-header --output-file "$constraints"
uv build --build-constraint "$constraints" --require-hashes "$@"
