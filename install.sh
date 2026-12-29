#!/usr/bin/env bash
set -euo pipefail
command -v python3 >/dev/null || { echo "python3 required"; exit 1; }
mkdir -p "$HOME/.local/bin"
tmp=$(mktemp)
curl -fsSL https://raw.githubusercontent.com/paxni12345-web/mini-harness/main/mh.py -o "$tmp"
install -m 755 "$tmp" "$HOME/.local/bin/mh"
rm -f "$tmp"
echo "installed: ~/.local/bin/mh"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo 'add to PATH: export PATH="$HOME/.local/bin:$PATH"';; esac
