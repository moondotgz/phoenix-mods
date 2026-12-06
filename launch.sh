#!/bin/sh
# Launch Discord Phoenix with mods (wrapper around launcher.py).
exec python3 "$(dirname "$(readlink -f "$0")")/launcher.py" "$@"
