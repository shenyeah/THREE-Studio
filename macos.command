#!/bin/sh
set -eu
cd "$(dirname "$0")"
prefix="${THR_GTK_PREFIX:-$HOME/.local/share/three-studio/gtk}"
export PATH="$prefix/bin:$PATH"
export XDG_DATA_DIRS="$prefix/share"
export GI_TYPELIB_PATH="$prefix/lib/girepository-1.0"
export GSETTINGS_SCHEMA_DIR="$prefix/share/glib-2.0/schemas"
export PYTHONFAULTHANDLER=1
exec "$prefix/bin/python" -m thr2.gui "$@"
