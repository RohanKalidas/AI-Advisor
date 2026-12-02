#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
python -m pip install -q -r pod3_retrieval/requirements.txt
[ -f pod3_retrieval/api.env ] || { echo "Missing pod3_retrieval/api.env. Copy api.env.example and add your keys."; exit 1; }
# Watch only source folders; watching .venv makes the reloader hang.
python -m uvicorn app.main:app --port 8000 --reload \
  --reload-dir app --reload-dir frontend --reload-dir pod1_data_graph \
  --reload-dir pod2_requirements --reload-dir pod3_retrieval --reload-dir pod4_audit_plan
