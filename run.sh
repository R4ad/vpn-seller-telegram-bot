#!/bin/bash

set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

if [ ! -f ".env" ]; then
  echo "❌ .env file not found"
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "❌ virtualenv not found. Please create .venv first."
  exit 1
fi

echo "🚀 Starting VPN bot..."
echo "📁 Project: $PROJECT_DIR"

.venv/bin/python bot.py
