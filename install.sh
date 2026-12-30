#!/usr/bin/env bash
set -euo pipefail
command -v python3 >/dev/null || { echo "python3 required"; exit 1; }
command -v git >/dev/null || { echo "git required"; exit 1; }
repo="${MH_REPO:-https://github.com/paxni12345-web/mini-harness}"
dest="$HOME/.local/share/mh"
g() { git -C "$dest" -c user.name=mh -c user.email=mh@localhost -c core.fileMode=false "$@"; }

mkdir -p "$HOME/.local/share" "$HOME/.local/bin"
if [ -d "$dest/.git" ]; then
  g add -A
  g diff --cached --quiet || g commit -qm "local edits"
  if ! g pull -q --rebase; then
    g rebase --abort || true
    echo "update failed; your version is unchanged"; exit 1
  fi
else
  git clone -q "$repo" "$dest.new"
  [ ! -e "$dest" ] || mv "$dest" "$dest.old-$(date +%s)"
  mv "$dest.new" "$dest"
fi
chmod +x "$dest/mh.py"
ln -sfn "$dest/mh.py" "$HOME/.local/bin/mh"
echo "installed: ~/.local/bin/mh"
