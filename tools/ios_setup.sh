#!/bin/bash
# Isolated, opt-in iOS dependencies. Never attempts pairing or device discovery.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
venv="$HOME/Library/Application Support/PulseLab/ios-venv"
case "${1:-}" in
    --check) ;;
    "")
        if [[ -n "${PULSELAB_IOS_PYTHON:-}" ]]; then
            echo 'A custom interpreter is configured. Use --check or unset PULSELAB_IOS_PYTHON to install.' >&2
            exit 2
        fi
        if [[ ! -x "$venv/bin/python3" ]]; then
            python="${PULSELAB_PYTHON:-python3.12}"
            "$python" -I -c 'import sys; assert sys.version_info[:2] == (3,12), "Use CPython 3.12"'
            "$python" -I -m venv "$venv"
        fi
        "$venv/bin/python3" -I -m pip install --disable-pip-version-check --prefer-binary \
            --index-url https://pypi.org/simple "pymobiledevice3==11.84.0"
        ;;
    *) echo 'Usage: bash tools/ios_setup.sh [--check]' >&2; exit 2 ;;
esac
runtime="${PULSELAB_IOS_PYTHON:-$venv/bin/python3}"
if [[ ! -x "$runtime" ]]; then echo "Run bash tools/ios_setup.sh first." >&2; exit 1; fi
"$runtime" -I -B -m pip check
"$runtime" -I -B -X utf8 -u ios_worker.py check
