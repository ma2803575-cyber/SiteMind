#!/usr/bin/env bash
# One command to start SiteMind AI.
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "creating virtual environment..."
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements.txt
# Voice notes are an optional extra: if this fails the app still runs and the
# voice screen explains that the model is missing.
pip install -q -r requirements-voice.txt || echo "voice notes not installed - everything else works"

echo
echo "SiteMind AI -> http://127.0.0.1:5000"
echo "(first run seeds the demo project from sample_photos/, about 15 seconds)"
echo
python app.py
