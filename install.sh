#!/bin/sh
set -eu
cd "$(dirname "$0")"
python_bin="${PYTHON:-python3.12}"
"$python_bin" -c 'import sys; assert sys.version_info[:2]==(3,12), "Use Python 3.12"'
"$python_bin" -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.lock
.venv/bin/python -m unittest -q
printf '\nЗапустите .venv/bin/python manage.py setup\n'
