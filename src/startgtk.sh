#!/usr/bin/env bash
# Start REgtk with the Python that is active, e.g. after `conda activate main`.
# That environment needs RE's packages (requirements.txt) and GTK 3: see howto.gtk.
cd "$(dirname "$0")" || exit 1
if ! python3 -c "import gi; gi.require_version('Gtk', '3.0')" 2>/dev/null; then
    echo "$(command -v python3) cannot load GTK 3 (PyGObject and gtk3); see src/howto.gtk." >&2
    exit 1
fi
exec python3 REgtk.py "$@"
