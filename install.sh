#!/usr/bin/env bash
set -euo pipefail
command -v python3 >/dev/null || { echo "python3 required"; exit 1; }
src="${MH_SRC:-https://raw.githubusercontent.com/paxni12345-web/mini-harness/main}"
dest="$HOME/.local/share/mh"
tmp=$(mktemp -d)
mkdir -p "$tmp/mhlib" "$dest" "$HOME/.local/bin"
for f in mh.py mhlib/__init__.py mhlib/guide.md mhlib/app.py mhlib/config.py mhlib/model.py mhlib/plugins.py mhlib/runner.py mhlib/screen.py mhlib/state.py mhlib/textui.py mhlib/toolbox.py; do
  curl -fsSL "$src/$f" -o "$tmp/$f"
done
rm -rf "$dest/mhlib" "$dest/.prev" "$dest/.probation"
cp -r "$tmp/mh.py" "$tmp/mhlib" "$dest/"
chmod 755 "$dest/mh.py"
rm -f "$HOME/.local/bin/mh"
ln -s "$dest/mh.py" "$HOME/.local/bin/mh"
rm -rf "$tmp"
echo "installed: ~/.local/bin/mh"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo 'add to PATH: export PATH="$HOME/.local/bin:$PATH"';; esac
