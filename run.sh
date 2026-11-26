#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
python -m pip install -q -r pod3_retrieval/requirements.txt
[ -f pod3_retrieval/api.env ] || { echo "Missing pod3_retrieval/api.env. Copy api.env.example and add your keys."; exit 1; }
python -m uvicorn app.main:app --reload --port 8000
