#!/usr/bin/env bash
set -euo pipefail

# One-command fast verification gate for open-cad-fea
# Usage: bash scripts/verify.sh [--full]
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "==> [1/4] Ruff lint check"
uv run ruff check src tests

echo "==> [2/4] Pyright static type check"
uv run pyright

echo "==> [3/4] Architecture & GPLv2 isolation invariants"
uv run pytest tests/test_architecture_invariants.py -v --tb=short

if [[ "${1:-}" == "--full" ]]; then
  echo "==> [4/4] Full pytest suite (headless Xvfb)"
  xvfb-run -a -s "-screen 0 1280x1024x24" uv run pytest -v --tb=short
else
  echo "==> [4/4] Fast pytest suite (excluding slow/fea/render)"
  uv run pytest -m "not slow and not fea and not render" -v --tb=short
fi

echo "✅ open-cad-fea verification passed."
