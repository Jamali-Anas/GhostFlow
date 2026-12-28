#!/bin/sh
set -eu
ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
command -v python3 >/dev/null
python3 -c 'import gi; gi.require_version("Gtk","3.0");gi.require_version("WebKit2","4.1")' || { echo 'Install python3-gobject, GTK3 and WebKitGTK 4.1 using your Linux package manager.'; exit 1; }
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
cat > "$HOME/.local/bin/ghostflow" <<EOF
#!/bin/sh
exec python3 "$ROOT/desktop.py" "\$@"
EOF
chmod 755 "$HOME/.local/bin/ghostflow"
cat > "$HOME/.local/share/applications/codex-usage-studio.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GhostFlow
Comment=AI Control - quota, tasks, profiles
Exec="$HOME/.local/bin/ghostflow"
Icon=$ROOT/web/icon.svg
Terminal=false
Categories=Development;Utility;
EOF
echo "GhostFlow installed. Open from Applications or run ghostflow."
