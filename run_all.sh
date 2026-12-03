#!/bin/zsh
# Starts both apps. Staff dashboard :8501, customer portal :8000
cd "$(dirname "$0")"
[ -f data/ccb.db ] || .venv/bin/python -m seed.generate
.venv/bin/uvicorn portal.server:app --host 0.0.0.0 --port 8000 &
.venv/bin/streamlit run app.py --server.headless true --server.port 8501 --server.address 0.0.0.0
