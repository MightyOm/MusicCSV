#!/usr/bin/env bash
# Installs the built Linux app for the current user (no root needed).
# Usage:  python packaging/build.py && bash packaging/linux/install.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$here/../.."
dest="$HOME/.local/opt/MusicCSVExporter"

rm -rf "$dest"
mkdir -p "$HOME/.local/opt" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/256x256/apps"
cp -r "$root/dist/MusicCSVExporter" "$dest"
cp "$root/assets/icon_256.png" "$HOME/.local/share/icons/hicolor/256x256/apps/musiccsv-exporter.png"
sed "s|/opt/MusicCSVExporter|$dest|" "$here/musiccsv-exporter.desktop" > "$HOME/.local/share/applications/musiccsv-exporter.desktop"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "Installed. Look for 'MusicCSV Exporter' in your applications menu."
