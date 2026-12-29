import functools, re, unicodedata

W_, G_, D_ = "38;5;231", "38;5;245", "38;5;240"

def markdown(text):
    """**bold**, `code`, # headings and - lists, using zero-width private-use toggles."""
    out, fence = [], False
    for line in str(text).split("\n"):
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

def title(name, args):
    arg = args.get("command", args.get("goal", args.get("name")))
    if arg is None:
        arg = ", ".join(f"{k}={v}" for k, v in args.items())
    arg = " ".join(str(arg).split())
    return f"{name}({arg[:120]}{'…' if len(arg) > 120 else ''})"

def summary(result, secs):
    head, _, rest = result.partition("\n")
    if not head.startswith("exit "):
        head, rest = "", result
    lines = [l for l in rest.split("\n") if l.strip()]
    status = "Failed" if result.startswith("error") or head not in ("", "exit 0") else "Done"
    info = " · ".join(filter(None, [head, f"{secs:.1f}s", f"{len(lines)} line{'s' * (len(lines) != 1)}"]))
    more = [f"… +{len(lines) - 3} lines"] if len(lines) > 3 else []
    return "\n".join([f"{status} ({info})", *(l[:200] for l in lines[:3]), *more])
