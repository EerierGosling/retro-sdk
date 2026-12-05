#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
python3 -c 'import sys; sys.exit("Python 3.10 or newer is required.") if sys.version_info < (3, 10) else None'
if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
fi
if ! .venv/bin/python -c 'from retro_sdk import Retro' 2>/dev/null; then
    .venv/bin/python -m pip install -e . Pillow google-auth google-cloud-firestore
fi
if [ "$#" -eq 0 ] && [ -f .retro-login-har ]; then
    IFS= read -r retro_capture_path < .retro-login-har
    set -- --login-har "$retro_capture_path"
fi
exec .venv/bin/python run_retro.py "$@"
