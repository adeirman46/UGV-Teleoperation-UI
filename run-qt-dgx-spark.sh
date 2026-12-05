#!/usr/bin/env bash
# Run the Pindad UGV teleoperation UI (Qt / PySide6) on an NVIDIA DGX Spark.
#
# First run sets everything up (no sudo needed):
#   - a Python venv in qt/.venv with PySide6 + Qt WebEngine (~250 MB download)
#   - two small Ubuntu libraries Qt WebEngine needs (libsnappy, libminizip),
#     unpacked into qt/.venv/syslibs if they are not installed system-wide
# Later runs start straight away.
#
# Usage:
#   ./run-qt-dgx-spark.sh                          windowed (maximized)
#   ./run-qt-dgx-spark.sh --fullscreen             fullscreen (F11 toggles, Esc leaves)
#   ./run-qt-dgx-spark.sh --ip 100.95.163.23 --connect
#   ./run-qt-dgx-spark.sh --joystick /dev/input/js0
#   ./run-qt-dgx-spark.sh --help                   all app options
#   ./run-qt-dgx-spark.sh --reinstall              rebuild qt/.venv, then start
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HERE/qt"
VENV="$APP_DIR/.venv"
SYSLIBS="$VENV/syslibs"
LIBDIR="$SYSLIBS/root/usr/lib/$(uname -m)-linux-gnu"

say() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

if [[ "${1:-}" == "--reinstall" ]]; then
    shift
    say "Removing $VENV"
    rm -rf "$VENV"
fi

# ---- 1. Basic checks -------------------------------------------------------
[[ "$(uname -s)" == Linux ]] || die "This script is for Linux (DGX OS / Ubuntu)."
[[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]] || die "No display found. Run it from the DGX Spark desktop (or over 'ssh -X')."
command -v python3 >/dev/null || die "python3 not found."
python3 -c 'import venv, ensurepip' 2>/dev/null || die "Python venv support missing: sudo apt install python3-venv"

# ---- 2. Python venv with PySide6 -------------------------------------------
if ! cmp -s "$APP_DIR/requirements.txt" "$VENV/.requirements.installed" 2>/dev/null; then
    say "Setting up Python environment in qt/.venv (first run only, a few minutes)..."
    rm -rf "$VENV"
    python3 -m venv "$VENV"
    "$VENV/bin/python" -m pip install --quiet --upgrade pip
    "$VENV/bin/python" -m pip install --progress-bar on -r "$APP_DIR/requirements.txt"
    cp "$APP_DIR/requirements.txt" "$VENV/.requirements.installed"
fi

# ---- 3. System libraries Qt WebEngine links against -------------------------
QT_DIR="$("$VENV/bin/python" -c 'import os, PySide6; print(os.path.join(os.path.dirname(PySide6.__file__), "Qt"))')"
export LD_LIBRARY_PATH="$LIBDIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

missing_libs() {
    LD_LIBRARY_PATH="$QT_DIR/lib:$LD_LIBRARY_PATH" ldd \
        "$QT_DIR/lib/libQt6WebEngineCore.so.6" "$QT_DIR/plugins/platforms/libqxcb.so" 2>/dev/null \
        | awk '/not found/ {print $1}' | sort -u
}

declare -A PKG_FOR=(
    [libsnappy.so.1]=libsnappy1v5
    [libminizip.so.1]=libminizip1t64
    [libxcb-cursor.so.0]=libxcb-cursor0
)

mapfile -t MISSING < <(missing_libs)
if (( ${#MISSING[@]} )); then
    pkgs=()
    for lib in "${MISSING[@]}"; do
        [[ -n "${PKG_FOR[$lib]:-}" ]] || die "Missing library $lib (find its package with: apt-file search $lib)"
        pkgs+=("${PKG_FOR[$lib]}")
    done
    say "Fetching ${pkgs[*]} into qt/.venv/syslibs (no sudo needed)"
    say "  (or install system-wide instead: sudo apt install ${pkgs[*]})"
    mkdir -p "$SYSLIBS/debs" "$SYSLIBS/root"
    (cd "$SYSLIBS/debs" && apt-get download "${pkgs[@]}") \
        || die "apt-get download failed. Install them yourself: sudo apt install ${pkgs[*]}"
    for deb in "$SYSLIBS"/debs/*.deb; do dpkg-deb -x "$deb" "$SYSLIBS/root"; done
    mapfile -t STILL < <(missing_libs)
    (( ${#STILL[@]} == 0 )) || die "Still missing: ${STILL[*]}"
fi

# ---- 4. Run ------------------------------------------------------------------
# Prefer X11 on the DGX desktop (Qt WebEngine is most reliable there); keep Wayland if forced.
if [[ -n "${DISPLAY:-}" && -z "${QT_QPA_PLATFORM:-}" ]]; then
    export QT_QPA_PLATFORM=xcb
fi

say "Starting Pindad-UGV Teleoperation (Qt)"
cd "$APP_DIR"
exec "$VENV/bin/python" ugv_teleop.py "$@"
