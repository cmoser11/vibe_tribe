#!/usr/bin/env bash
# Regenerate the frontend's typed API client from the FastAPI schema (no server needed).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
(cd "$ROOT/backend" && uv run python -c "import json; from app.main import app; print(json.dumps(app.openapi()))") > "$ROOT/frontend/openapi.json"
(cd "$ROOT/frontend" && npx openapi-typescript openapi.json --default-non-nullable false -o src/lib/api/schema.d.ts && rm openapi.json)
