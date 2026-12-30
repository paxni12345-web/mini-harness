"""Colours, text widths, wrapping and markdown."""
import functools
import re
import unicodedata


W_, G_, D_ = "38;5;231", "38;5;245", "38;5;240"
LOGO = """\
██╗  ██╗ █████╗ ██████╗ ███╗   ██╗███████╗███████╗███████╗
██║  ██║██╔══██╗██╔══██╗████╗  ██║██╔════╝██╔════╝██╔════╝
███████║███████║██████╔╝██╔██╗ ██║█████╗  ███████╗███████╗
██╔══██║██╔══██║██╔══██╗██║╚██╗██║██╔══╝  ╚════██║╚════██║
██║  ██║██║  ██║██║  ██║██║ ╚████║███████╗███████║███████║
╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═══╝╚══════╝╚══════╝╚══════╝""".split("\n")
COMMANDS = [("/exit", "Exit the app"), ("/help", "Help"), ("/history", "Resume a saved chat"), ("/model", "Switch model and thinking level"), ("/loop", "Repeat until check passes: <check> :: <goal>"),
            ("/new", "New session"), ("/side", "Show/hide side panel")]

def table(rows, n):
    """Draw markdown table rows as a box that fits n columns, wrapping inside cells."""
    cells = [[re.sub(r"\*\*|`", "", c.strip()) for c in r.strip().strip("|").split("|")] for r in rows]
    del cells[1]
    cols = len(cells[0])
    cells = [(r + [""] * cols)[:cols] for r in cells]
    w = [max(1, max(width(r[i]) for r in cells)) for i in range(cols)]
    while sum(w) + 3 * cols + 1 > n and max(w) > 3:
        w[w.index(max(w))] -= 1
    if sum(w) + 3 * cols + 1 > n:  # too narrow for a box: one line per row
        return ["• " + " · ".join(r) for r in cells[1:]]
    def rule(a, b, c):
        return a + b.join("─" * (x + 2) for x in w) + c
    out = [rule("┌", "┬", "┐")]
    for k, row in enumerate(cells):
        parts = [wrap(c, w[i]) for i, c in enumerate(row)]
        for j in range(max(map(len, parts))):
            line = [p[j] if j < len(p) else "" for p in parts]
            out.append("│" + "│".join(f" {t}{' ' * (w[i] - width(t))} " for i, t in enumerate(line)) + "│")
        out.append(rule("├", "┼", "┤") if k < len(cells) - 1 else rule("└", "┴", "┘"))
    return out

def markdown(text, n=80):
    """**bold**, `code`, # headings and - lists, using zero-width private-use toggles."""
    out, fence = [], False
    lines, i = str(text).split("\n"), 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if (not fence and line.lstrip().startswith("|") and i < len(lines)
                and re.fullmatch(r"\s*\|?[\s:|-]*-[\s:|-]*", lines[i])):
            end = i
            while end < len(lines) and lines[end].lstrip().startswith("|"):
                end += 1
            out += table(lines[i - 1:end], n)
            i = end
            continue
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        if not fence:
            line = re.sub(r"^#{1,6}\s+(.*)", "\ue000\\1\ue000", line)
            line = re.sub(r"^(\s*)[-*]\s+", "\\1• ", line)
            line = re.sub(r"\*\*(.+?)\*\*", "\ue000\\1\ue000", line)
            line = re.sub(r"`([^`]+)`", "\ue001\\1\ue001", line)
        out.append(line)
    return "\n".join(out)

def styled(lines, base):
    """Turn the toggles back into (style, text) segments, carrying state across wrapped lines."""
    bold = code = False
    for line in lines:
        segs = []
        for part in re.split("([\ue000\ue001])", line):
            if part == "\ue000":
                bold = not bold
            elif part == "\ue001":
                code = not code
            elif part:
                segs.append((G_ if code else base + ";1" if bold else base, part))
        yield segs

def scrollbar(room, total, first):
    """One cell per visible row: a grey thumb showing where the view is."""
    if total <= room:
        return [paint(1)] * room
    size = max(2, room * room // total)
    top = round(max(0, first) * (room - size) / (total - room))
    return [paint(1, bg=245 if top <= i < top + size else 234) for i in range(room)]

def cw(c):
    if unicodedata.category(c) in ("Mn", "Me", "Cf", "Co"):
        return 0
    return 2 if unicodedata.east_asian_width(c) in "WF" else 1

def width(s):
    return sum(map(cw, s))

def clean(s):
    s = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", str(s)).replace("\t", "    ")
    return "".join(c for c in s if c == "\n" or unicodedata.category(c) != "Cc")

@functools.lru_cache(maxsize=512)
def wrap(s, n):
    out = []
    for line in clean(s).split("\n"):
        cur, used = "", 0
        for c in line:
            if used + cw(c) > n:
                cut = cur.rfind(" ")
                head, cur = (cur[:cut], cur[cut + 1:]) if cut > n // 2 else (cur, "")
                out.append(head)
                used = width(cur)
            cur += c
            used += cw(c)
        out.append(cur)
    return out

def paint(n, *segs, bg=16):
    text, left = "", n
    for style, s in segs:
        part = ""
        for c in s:
            if cw(c) > left:
                break
            part += c
            left -= cw(c)
        text += f"\033[0;48;5;{bg}{';' if style else ''}{style}m{part}"
    return text + f"\033[0;48;5;{bg}m{' ' * left}\033[0m"
