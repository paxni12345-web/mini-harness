"""The /model picker: models from the provider, then the thinking level."""
import json, os, re, select, shutil, sys, urllib.request

from . import config, textui

EFFORTS = ["default", "minimal", "low", "medium", "high"]
WHITE, GREY, DIM, PANEL = "38;5;231", "38;5;245", "38;5;238", 234

def fetch(url=None, key=None):
    url = url or config.URL
    key = config.KEY if key is None else key
    req = urllib.request.Request(f"{url}/models", headers={"Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    rows = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
    names = {textui.clean(row if isinstance(row, str) else row.get("id") or row.get("name") or "") for row in rows}
    return sorted(names - {""})

def entries():
    """(label, model, url, key) rows: current provider, the free bridge, the MH_BASE_URL provider."""
    from . import bridge
    out, problems, seen = [], [], set()
    sources = [(config.URL, config.KEY, "")]
    if bridge.healthy() and config.URL != config.BRIDGE_URL:
        sources.append((config.BRIDGE_URL, "public", " · OpenCode free"))
    env_url = os.environ.get("MH_BASE_URL", "").rstrip("/")
    if env_url and env_url not in (config.URL, config.BRIDGE_URL):
        host = re.sub(r"^https?://([^/]+).*", r"\1", env_url)
        sources.append((env_url, os.environ.get("MH_API_KEY") or config.KEY, f" · {host}"))
    for url, key, tag in sources:
        try:
            found = fetch(url, key)
        except (OSError, ValueError, AttributeError, TypeError) as e:
            problems.append(textui.clean(str(e)))
            continue
        for name in found:
            label = name + tag
            while label in seen:
                label += " "
            seen.add(label)
            out.append((label, name, url, key))
    return out, problems

def apply(model, effort, url=None, key=None):
    """Use the choice now and on the next start with this provider."""
    if url:
        config.URL, config.KEY = url, key or config.KEY
    config.MODEL, config.EFFORT = model, "" if effort == "default" else effort
    config.HOME.mkdir(parents=True, exist_ok=True)
    (config.HOME / "model.json").write_text(json.dumps({"url": config.URL, "model": model, "effort": config.EFFORT}))

def cut(text, start, stop):
    """The columns start..stop of plain text, padded to that width."""
    out, used = "", 0
    for c in text:
        w = textui.cw(c)
        if used >= start and used + w <= stop:
            out += c
        used += w
    return out + " " * max(0, stop - start - textui.width(out))

def dialog(W, H, behind, title, items, query, sel, top, current, note):
    """Darkened screen with a centred box; returns rows and tappable (row, first, last, action)."""
    P = textui.paint
    n = min(58, W - 2)
    room = max(1, min(len(items) or 1, H - 9))
    height = room + 7
    x, y = (W - n) // 2, max(0, (H - height) // 2)
    def line(*segs, bg=PANEL):
        return P(n, *segs, bg=bg)
    box = [line(), line(("", "   "), (WHITE + ";1", title.ljust(n - 10)), (GREY, "esc")), line(),
           line(("", "   "), (WHITE if query else GREY, query or "Search")), line()]
    for i in range(room):
        if top + i < len(items):
            on = top + i == sel
            dot = " ● " if items[top + i] == current else "   "
            box.append(line(("38;5;16" if on else WHITE, dot + items[top + i]), bg=252 if on else PANEL))
        else:
            box.append(line(("", "   "), (GREY, note if i == 0 else "")))
    count = f"{sel + 1}/{len(items)}" if items else ""
    box += [line(), line(("", "   "), (GREY, f"↑↓ move · Enter select  {count}"))]
    rows = []
    for i in range(H):
        back = behind[i] if i < len(behind) else ""
        if y <= i < y + len(box):
            rows.append(P(x, (DIM, cut(back, 0, x))) + box[i - y] + P(W - x - n, (DIM, cut(back, x + n, W))))
        else:
            rows.append(P(W, (DIM, back)))
    hits = [(y + 1, x + n - 8, x + n, ("cancel", 0))]
    hits += [(y + 5 + i, x + 1, x + n, ("open", top + i)) for i in range(room) if top + i < len(items)]
    return rows, hits

def ask(screen, behind, title, choices, current, note=""):
    """Let the user pick one of choices; None if cancelled."""
    query, top = "", 0
    sel = choices.index(current) if current in choices else 0
    while True:
        W, H = shutil.get_terminal_size()
        W, H = max(W, 30), max(H, 10)
        shown = [c for c in choices if query.lower() in c.lower()]
        sel = max(0, min(sel, len(shown) - 1))
        room = max(1, min(len(shown) or 1, H - 9))
        top = max(0, min(max(top, sel - room + 1), sel, len(shown) - room))
        rows, hits = dialog(W, H, behind, title, shown, query, sel, top, current, note or "No match")
        sys.stdout.write("".join(f"\033[{i + 1};1H{row}" for i, row in enumerate(rows)))
        sys.stdout.flush()
        if not select.select([screen.fd], [], [], 0.5)[0]:
            continue
        data = screen.decoder.decode(os.read(screen.fd, 4096))
        for k in re.findall(r"\x1b\[<?[0-9;]*[~A-Za-z]|.", data, re.S):
            action = None
            if k.startswith("\x1b[<"):
                button, col, row = map(int, k[3:-1].split(";"))
                if button in (64, 65):
                    sel += -1 if button == 64 else 1
                elif button == 0 and k[-1] == "M":
                    action = next((h[3] for h in hits if h[0] == row - 1 and h[1] <= col <= h[2]), None)
            elif k in ("\x1b[A", "\x1b[B"):
                sel += 1 if k == "\x1b[B" else -1
            elif k in ("\r", "\n"):
                action = ("open", sel)
            elif k == "\x1b":
                action = ("cancel", 0)
            elif k in ("\x7f", "\b"):
                query, sel = query[:-1], 0
            elif not k.startswith("\x1b") and k.isprintable():
                query, sel = query + k, 0
            if action and action[0] == "cancel":
                return None
            if action:
                found = [c for c in choices if query.lower() in c.lower()]  # keys may arrive together
                if 0 <= action[1] < len(found):
                    return found[action[1]]

def choose(screen):
    """Pick a model and its thinking level."""
    W, H = shutil.get_terminal_size()
    frame = (screen.chat if screen.log else screen.home)(max(W, 30), max(H, 12))[0]
    behind = [re.sub(r"\x1b\[[0-9;]*m", "", row) for row in frame[:H]]
    sys.stdout.write("\033[?1000h\033[?1006h\033[?25l")
    try:
        rows, _ = dialog(max(W, 30), max(H, 10), behind, "Select model", [], "", 0, 0, "", "Loading…")
        sys.stdout.write("".join(f"\033[{i + 1};1H{row}" for i, row in enumerate(rows)))
        sys.stdout.flush()
        choices, problems = entries()
        if not choices:
            note = f"Could not list models: {problems[0]}" if problems else "No models"
            ask(screen, behind, "Select model", [], "", note)
            return None
        labels = [c[0] for c in choices]
        current = next((c[0] for c in choices if c[1] == config.MODEL and c[2] == config.URL), "")
        picked = ask(screen, behind, "Select model", labels, current)
        if not picked:
            return None
        _, model, url, key = next(c for c in choices if c[0] == picked)
        effort = ask(screen, behind, "Thinking level", EFFORTS, config.EFFORT or "default")
        if not effort:
            return None
        apply(model, effort, url, key)
        return f"model: {model} · thinking: {effort}"
    finally:
        sys.stdout.write("\033[?1000l\033[?1006l" + ("\033[?1000h\033[?1006h" if config.MOUSE else "") + "\033[?25h")
        sys.stdout.flush()
