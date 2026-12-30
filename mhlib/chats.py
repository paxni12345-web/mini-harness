"""Saved chats and the /history picker."""
import json, os, re, select, shutil, sys, time

from . import config, textui

FOLDER, POINTER = config.HOME / "history", config.HOME / "current_chat"
current = None

def resume():
    """After a self-reload, keep writing to the same chat."""
    global current
    if POINTER.exists():
        current = POINTER.read_text().strip() or None

def reset(name=None):
    global current
    current = name
    config.HOME.mkdir(parents=True, exist_ok=True)
    POINTER.write_text(name or "")

def save(messages):
    if not messages:
        return
    if not current:
        reset(str(time.time_ns()))
    FOLDER.mkdir(parents=True, exist_ok=True)
    tmp = FOLDER / f"{current}.tmp"
    tmp.write_text(json.dumps(messages))
    tmp.replace(FOLDER / f"{current}.json")

def saved():
    """Newest first: (path, modified, message count, title)."""
    items = []
    for path in FOLDER.glob("*.json"):
        try:
            messages = json.loads(path.read_text())
            asked = [m["content"] for m in messages if m["role"] == "user"]
            count = sum(m["role"] in ("user", "assistant") for m in messages)
            items.append((path, path.stat().st_mtime, count, " ".join(str(asked[0]).split()) if asked else "(empty)"))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(items, key=lambda item: -item[1])

def age(then, now=None):
    seconds = max(0, (now or time.time()) - then)
    if seconds < 60:
        return "just now"
    for limit, size, unit in ((3600, 60, "m"), (86400, 3600, "h"), (7 * 86400, 86400, "d")):
        if seconds < limit:
            return f"{int(seconds // size)}{unit} ago"
    return time.strftime("%m/%d/%Y", time.localtime(then))

WHITE, LIGHT, GREY, DIM = "38;5;231", "38;5;250", "38;5;245", "38;5;240"
BACK, PICKED = 234, 238

def frame(W, H, items, query, sel, top, armed):
    """One screen of the picker, plus the tappable areas as (row, first, last, action)."""
    P = textui.paint
    rows, hits = [P(W, bg=BACK) for _ in range(H)], []
    heading = "Select a chat to resume"
    rows[1] = P(W, ("", " " * max(0, (W - len(heading)) // 2)), (WHITE + ";1", heading), bg=BACK)
    rows[3] = P(W, ("", "  "), (WHITE, "▌ "), (WHITE if query else GREY, query or "Search chats..."), bg=BACK)
    inner, room = W - 4, max(1, H - 11)
    rows[4] = P(W, (DIM, " ┌" + "─" * inner + "┐"), bg=BACK)
    narrow = W < 60
    first, second = (11, 9) if narrow else (16, 12)
    thumb = max(1, room * room // max(len(items), room))
    start = (room - thumb) * top // max(1, len(items) - room)
    for i in range(room):
        bar = "█" if len(items) > room and start <= i < start + thumb else " "
        edge = paint_edge = (DIM, " │")
        if top + i < len(items):
            path, then, count, name = items[top + i]
            on = top + i == sel
            bg = PICKED if on else BACK
            style = WHITE + ";1" if on else LIGHT
            mark = "[sure?]" if armed == path else "[×]"
            space = inner - first - second - len(mark) - 3
            body = (P(first, (style, age(then)), bg=bg) + P(second, (style, f"{count} msgs"), bg=bg)
                    + P(space, (style, name), bg=bg) + P(len(mark) + 1, (WHITE + ";1" if on or armed == path else GREY, mark), bg=bg))
            rows[5 + i] = P(3, edge, ("", " "), bg=BACK) + body + P(W - 3 - (inner - 2), (LIGHT, bar), (DIM, "│"), bg=BACK)
            last = 3 + first + second + space
            hits.append((5 + i, last + 1, last + len(mark), ("remove", top + i)))
            hits.append((5 + i, 1, last, ("open", top + i)))
        else:
            empty = "No saved chats" if i == 0 and not query else "No match" if i == 0 else ""
            rows[5 + i] = P(W, edge, (GREY, ("  " + empty).ljust(inner - 1)), (LIGHT, bar), (DIM, "│"), bg=BACK)
    y = 5 + room
    rows[y] = P(W, (DIM, " └" + "─" * inner + "┘"), bg=BACK)
    rows[y + 1] = P(W, (DIM, "─" * W), bg=BACK)
    hint = "↑↓ move · Enter open · Del remove · Esc cancel" if W < 90 else "↑↓ navigate · → / Enter open chat · Tap [×] twice to remove · Esc cancel"
    rows[y + 2] = P(W, (GREY, "  " + hint), bg=BACK)
    x = max(0, W - 30)
    for line, (a, b, c) in enumerate((("┌──────────────┐", " ", "┌──────────┐"), ("│   New Chat   │", " ", "│  Cancel  │"),
                                      ("└──────────────┘", " ", "└──────────┘"))):
        rows[y + 3 + line] = P(W, ("", " " * x), (WHITE, a), ("", "  "), (GREY, c), bg=BACK)
        hits.append((y + 3 + line, x + 1, x + 16, ("new", 0)))
        hits.append((y + 3 + line, x + 19, x + 30, ("cancel", 0)))
    return rows[:H], hits

def pick(screen):
    """Full-screen chooser. Returns a chat path, "new", or None."""
    query, sel, top, armed = "", 0, 0, None
    sys.stdout.write("\033[?1000h\033[?1006h\033[?25l\033[2J")
    try:
        items = saved()
        while True:
            W, H = shutil.get_terminal_size()
            W, H = max(W, 36), max(H, 13)
            shown = [item for item in items if query.lower() in item[3].lower()]
            sel = max(0, min(sel, len(shown) - 1))
            room = max(1, H - 11)
            top = max(0, min(max(top, sel - room + 1), sel, len(shown) - room))
            rows, hits = frame(W, H, shown, query, sel, top, armed)
            sys.stdout.write("".join(f"\033[{i + 1};1H{row}" for i, row in enumerate(rows)))
            sys.stdout.flush()
            if not select.select([screen.fd], [], [], 0.5)[0]:
                continue
            data = screen.decoder.decode(os.read(screen.fd, 4096))
            for k in re.findall(r"\x1b\[<?[0-9;]*[~A-Za-z]|.", data, re.S):
                action = None
                if k.startswith("\x1b[<"):
                    button, x, y = map(int, k[3:-1].split(";"))
                    if button in (64, 65):
                        sel += -1 if button == 64 else 1
                    elif button == 0 and k[-1] == "M":
                        action = next((hit[3] for hit in hits if hit[0] == y - 1 and hit[1] <= x <= hit[2]), None)
                elif k in ("\x1b[A", "\x1b[B"):
                    sel, armed = sel + (1 if k == "\x1b[B" else -1), None
                elif k in ("\r", "\n", "\x1b[C"):
                    action = ("open", sel)
                elif k in ("\x1b[3~", "\x04"):
                    action = ("remove", sel)
                elif k == "\x0e":
                    action = ("new", 0)
                elif k == "\x1b":
                    action = ("cancel", 0)
                elif k in ("\x7f", "\b"):
                    query, sel, armed = query[:-1], 0, None
                elif not k.startswith("\x1b") and k.isprintable() or k >= "\u0e00" and len(k) == 1:
                    query, sel, armed = query + k, 0, None
                if not action:
                    continue
                kind, index = action
                shown = [item for item in items if query.lower() in item[3].lower()]  # keys may arrive together
                if kind == "cancel":
                    return None
                if kind == "new":
                    return "new"
                if not 0 <= index < len(shown):
                    continue
                path = shown[index][0]
                if kind == "open":
                    return path
                if armed == path:
                    path.unlink(missing_ok=True)
                    if path.stem == current:
                        reset()
                    items, armed = saved(), None
                    break
                armed, sel = path, index
    finally:
        sys.stdout.write("\033[?1000l\033[?1006l" + ("\033[?1000h\033[?1006h" if config.MOUSE else "") + "\033[2J\033[?25h")
        sys.stdout.flush()
