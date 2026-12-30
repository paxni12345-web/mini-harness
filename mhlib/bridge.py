"""First-run offer to install OpenCode Bridge for free models."""
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import config, models, screen, toolbox

BINDIR = Path.home() / ".opencode-free-bridge"
MARK = config.HOME / "onboarded"
INSTALL = ("curl -fsSL https://raw.githubusercontent.com/azrinaldi/"
           "opencode-free-bridge/main/install.sh | bash")
CHOICES = ["Yes, install OpenCode Bridge", "No, not now"]


def healthy():
    """True when the bridge answers on /models."""
    try:
        with urllib.request.urlopen(f"{config.BRIDGE_URL.rstrip('/')}/models", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def fill_missing():
    """Fetch modules that server.js requires but the installer did not deliver."""
    try:
        src = (BINDIR / "server.js").read_text()
    except OSError:
        return
    for module in re.findall(r'require\(["\']\./([\w-]+)["\']\)', src):
        target = BINDIR / f"{module}.js"
        if target.exists():
            continue
        url = ("https://raw.githubusercontent.com/azrinaldi/opencode-free-bridge/"
               f"main/{module}.js")
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                target.write_bytes(r.read())
        except OSError:
            pass


def runtime():
    """The bun (or node) binary that can run server.js."""
    for name in ("bun", "node"):
        path = shutil.which(name)
        if path:
            return path
    for cand in (Path.home() / ".bun/bin/bun", Path.home() / ".local/bin/bun",
                 Path("/usr/local/bin/bun"), Path("/opt/bun/bin/bun")):
        if cand.exists():
            return str(cand)
    return None


def start(wait=8):
    """Run an installed bridge detached, in the background; True when it answers."""
    if not (BINDIR / "server.js").exists():
        return False
    run = runtime()
    if not run:
        return False
    with open(BINDIR / "bridge.log", "ab") as log:
        subprocess.Popen([run, "server.js"], cwd=str(BINDIR), stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True, close_fds=True)
    for _ in range(int(wait * 2)):
        time.sleep(0.5)
        if healthy():
            return True
    return False


def ensure():
    """On every mh start: keep an installed bridge running in the background."""
    if (BINDIR / "server.js").exists() and not healthy():
        start()


def apply():
    """Point the harness at the bridge for this run and the next one."""
    old = config.URL, config.KEY
    config.URL, config.KEY = config.BRIDGE_URL, "public"
    try:
        names = models.fetch()
    except (OSError, ValueError, AttributeError, TypeError):
        names = []
    if not names:
        config.URL, config.KEY = old
        return False
    models.apply(names[0], "default")
    return True


def install(ui):
    if not (BINDIR / "server.js").exists():
        screen.emit("meta", "Installing OpenCode Bridge… this can take a minute")
        with screen.live():
            code, out = toolbox.run(INSTALL, timeout=600)
        if not (BINDIR / "server.js").exists():
            screen.emit("error", f"OpenCode Bridge install failed (exit {code}):\n{out.strip()[-400:]}")
            return
    fill_missing()
    if not healthy() and not start():
        screen.emit("error", f"OpenCode Bridge is installed but not answering at {config.BRIDGE_URL}")
        return
    if apply():
        screen.emit("meta", f"OpenCode Bridge ready · {config.BRIDGE_URL} · model: {config.MODEL}")
    else:
        screen.emit("error", f"OpenCode Bridge is up but listed no models at {config.BRIDGE_URL}")


def onboard(ui):
    """Ask once, on the first launch, whether to install OpenCode Bridge."""
    if MARK.exists() or not ui:
        return
    width, height = shutil.get_terminal_size()
    width, height = max(width, 30), max(height, 12)
    frame = (ui.chat if ui.log else ui.home)(width, height)[0]
    behind = [re.sub(r"\x1b\[[0-9;]*m", "", row) for row in frame[:height]]
    sys.stdout.write("\033[?1000h\033[?1006h\033[?25l")
    try:
        pick = models.ask(ui, behind, "Install OpenCode Bridge for free models?",
                          CHOICES, None)
    finally:
        sys.stdout.write("\033[?1000l\033[?1006l"
                         + ("\033[?1000h\033[?1006h" if config.MOUSE else "") + "\033[?25h")
        sys.stdout.flush()
    try:
        if pick == CHOICES[0]:
            install(ui)
        else:
            screen.emit("meta", "OpenCode Bridge skipped · /model to switch later")
    finally:
        config.HOME.mkdir(parents=True, exist_ok=True)
        MARK.write_text(json.dumps({"bridge": pick or "cancelled"}) + "\n")
        ui.draw()
