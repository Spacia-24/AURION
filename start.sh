#!/bin/sh
# Opens AURION. The first start installs the packages it needs into the folder .venv
cd "$(dirname "$0")" || exit 1
[ -d .venv ] || python3 -m venv .venv || exit 1
.venv/bin/python -c "import specgpt.app, rapidocr_onnxruntime" 2>/dev/null || .venv/bin/python -m pip install -r requirements.txt || exit 1
exec .venv/bin/python -m aurion "$@"
