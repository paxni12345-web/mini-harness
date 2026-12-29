#!/usr/bin/env bash
set -euo pipefail
command -v python3 >/dev/null || { echo "python3 required"; exit 1; }
mkdir -p "$HOME/.local/bin"
base=https://raw.githubusercontent.com/paxni12345-web/mini-harness/main
dest="$HOME/.local/share/mh"
tmp=$(mktemp -d)
mkdir -p "$tmp/mhlib"
for f in mh.py mhlib/{__init__,config,text,events,ui,tools,llm,agent,app}.py; do
  curl -fsSL "$base/$f" -o "$tmp/$f"
done
mkdir -p "$dest"
rm -rf "$dest/mhlib"
cp -r "$tmp/mhlib" "$dest/"
install -m 755 "$tmp/mh.py" "$dest/mh.py"
ln -sfn "$dest/mh.py" "$HOME/.local/bin/mh"
rm -rf "$tmp"
echo "installed: ~/.local/bin/mh"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo 'add to PATH: export PATH="$HOME/.local/bin:$PATH"';; esac
