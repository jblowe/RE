#!/usr/bin/env bash
# =============================================================================
# setup-packages.sh — run inside MSYS2 during Windows installation
# Installs all GTK, Python, and pip dependencies for the Reconstruction Engine.
# =============================================================================
set -e

# Each section header carries the time and the seconds since the script began,
# so C:\msys64\tmp\re-setup.log shows which step is the slow one.
stamp() { echo "=== [$(date +%T), +${SECONDS}s] $* ==="; }

stamp "Synchronising MSYS2 package database"
pacman -Sy --noconfirm

stamp "Installing GTK3, Python and core dependencies"
# --overwrite '*' forces file restoration even when packages appear up to date,
# repairing any files that pip or other tools may have corrupted.
# python-cairo is named although python-gobject depends on it: -S upgrades only
# the packages named, so a copy left from an older Python would stay, and
# REgtk's Euler diagram (the one thing it draws with cairo) would fail.
pacman -S --noconfirm --overwrite '*' \
  mingw-w64-ucrt-x86_64-python \
  mingw-w64-ucrt-x86_64-perl \
  mingw-w64-ucrt-x86_64-gtk3 \
  mingw-w64-ucrt-x86_64-gobject-introspection \
  mingw-w64-ucrt-x86_64-python-gobject \
  mingw-w64-ucrt-x86_64-python-cairo \
  mingw-w64-ucrt-x86_64-python-lxml \
  mingw-w64-ucrt-x86_64-python-matplotlib \
  mingw-w64-ucrt-x86_64-python-markupsafe \
  mingw-w64-ucrt-x86_64-python-regex \
  mingw-w64-ucrt-x86_64-python-flask \
  mingw-w64-ucrt-x86_64-python-pip \
  mingw-w64-ucrt-x86_64-python-tomli \
  mingw-w64-ucrt-x86_64-python-tomli-w \
  mingw-w64-ucrt-x86_64-zlib \
  mingw-w64-ucrt-x86_64-openssl \
  mingw-w64-ucrt-x86_64-expat

stamp "Installing NLTK"
# Use the full path so this works regardless of MSYSTEM setting.
# Running Python from within bash uses MSYS2's process environment, which
# properly sets up DLL search paths for UCRT64 C-extension modules.
export PATH="/ucrt64/bin:/usr/bin:$PATH"
# A reinstall or upgrade finds NLTK already there: don't touch it.
if /ucrt64/bin/python -c "import nltk" 2>/dev/null; then
  echo "NLTK is already installed; skipping pip install."
else
  /ucrt64/bin/python -m pip install --break-system-packages nltk
fi

stamp "NLTK corpora (stopwords, wordnet, omw-1.4)"
# Download only what is missing or out of date. The Downloader's status() compares
# the local copy with the version the NLTK server lists now: 'installed' (current),
# 'out of date', 'partial' or 'not installed'. If the server can't be reached the
# comparison is impossible, so a corpus that is already present is accepted as is.
/ucrt64/bin/python - <<'PYEOF'
import sys
import nltk
from nltk.downloader import Downloader

CORPORA = ["stopwords", "wordnet", "omw-1.4"]

def found_locally(pkg):
    """Already on this machine, as an unpacked folder or as the downloaded .zip."""
    for name in (f"corpora/{pkg}", f"corpora/{pkg}.zip"):
        try:
            nltk.data.find(name)
            return True
        except LookupError:
            pass
    return False

d = Downloader()
todo = []
for pkg in CORPORA:
    try:
        status = d.status(pkg)
    except Exception as exc:            # offline, server down, bad index...
        if found_locally(pkg):
            print(f"[nltk] {pkg}: cannot check the version "
                  f"({exc.__class__.__name__}); found locally, keeping it")
            continue
        status = d.NOT_INSTALLED
    if status == d.INSTALLED:
        print(f"[nltk] {pkg}: already installed and up to date, skipping")
    else:
        print(f"[nltk] {pkg}: {status}, will download")
        todo.append(pkg)

if not todo:
    print("[nltk] nothing to download")
    sys.exit(0)

failed = [pkg for pkg in todo if not d.download(pkg, quiet=False)]
if failed:
    # Don't abort the whole installation (set -e) over this; say so in the log.
    print("[nltk] WARNING: could not download: " + ", ".join(failed) +
          ". Re-run: python -m nltk.downloader " + " ".join(failed))
PYEOF

stamp "Done"
