#!/bin/bash

set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

echo "🔍 Checking Python syntax..."
.venv/bin/python -m py_compile bot.py db.py keyboards.py xui_client.py

echo "📦 Checking requirements..."
.venv/bin/python -m pip install -r requirements.txt

echo "✅ All checks passed."
