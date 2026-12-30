"""The live code box: what the model is writing, with line numbers and colours."""
import json
import re
import time

from . import textui

BG = 234
TOKENS = re.compile(
    r"""(?P<comment><!--.*?-->|/\*.*?\*/|(?<!\S)(?:\#|//).*)"""
    r"""|(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"""
    r"""|(?P<tag></?[A-Za-z!][\w-]*|/?>)"""
    r"""|(?P<attr>\b[\w-]+(?==["']))"""
    r"""|(?P<word>\b(?:def|class|return|import|from|if|elif|else|for|while|in|not|and|or|try|except|with|as|None|True|False|"""
    r"""function|const|let|var|async|await|new|export|fi|then|do|done|echo|cd|cat)\b)"""
    r"""|(?P<number>\b\d+(?:\.\d+)?\b)""")
COLOR = {"comment": "38;5;244", "string": "38;5;114", "tag": "38;5;203", "attr": "38;5;215",
         "word": "38;5;176", "number": "38;5;215"}


def partial(raw, key):
    """The string value of key in JSON that may still be arriving."""
    m = re.search(rf'"{key}"\s*:\s*"', raw)
    if not m:
        return ""
    body = re.match(r'(?:[^"\\]|\\u[0-9a-fA-F]{4}|\\[^u])*', raw[m.end():]).group()
    try:
        return json.loads(f'"{body}"', strict=False).encode("utf-8", "ignore").decode()
    except ValueError:
        return ""

def entry(name, raw):
    """'title\\ncode' for a call that writes code, else ''."""
    if name == "build_tool":
        code = partial(raw, "code")
        return f"# Writing tool {partial(raw, 'name')}\n{code}" if code else ""
    if name != "bash":
        return ""
    command = partial(raw, "command")
    if "\n" not in command:
        return ""
    first, rest = command.split("\n", 1)
    doc = re.search(r"<<-?\s*['\"]?(\w+)", first)
    path = re.search(r"(?<![<\d])>{1,2}\s*([^\s<>&|;]+)|\btee\s+(?:-a\s+)?([^\s<>&|;-][^\s<>&|;]*)", first)
    if doc and path:
        rest = re.split(rf"\n{doc.group(1)}(?:\n|$)", rest)[0]
        return f"# Writing {(path.group(1) or path.group(2)).strip(chr(34) + chr(39))}\n{rest}"
    return f"# Running\n{command}"

def segments(line):
    at = 0
    for m in TOKENS.finditer(line):
        if m.start() > at:
            yield textui.W_, line[at:m.start()]
        yield COLOR[m.lastgroup], m.group()
        at = m.end()
    if at < len(line):
        yield textui.W_, line[at:]

def wrapped(segs, n):
    rows, used = [[]], 0
    for style, text in segs:
        for c in text:
            w = textui.cw(c)
            if used + w > n:
                rows.append([])
                used = 0
            if rows[-1] and rows[-1][-1][0] == style:
                rows[-1][-1] = (style, rows[-1][-1][1] + c)
            else:
                rows[-1].append((style, c))
            used += w
    return rows

def render(text, n, height, live):
    """Screen rows for one box. While live it follows the newest line."""
    title, _, code = text.partition("\n")
    edited = title.startswith("# Edited ")
    writing = title.startswith("# Writing ")
    lines = code.rstrip("\n").split("\n")
    height = max(3, height)
    start = max(0, len(lines) - height) if live else 0
    shown = lines[start:start + height]
    digits = len(str(len(lines)))
    spin = "⠋⠙⠹⠸⠼⠴⠦⠧"[int(time.time() * 12) % 8] if live else "✓"
    def row(*segs, bg=BG):
        return textui.paint(1) + textui.paint(n - 2, *segs, bg=bg) + textui.paint(1)
    out = [row(("38;5;245", f" {spin} {textui.clean(title)}")), row()]
    if start:
        out.append(row(("38;5;240", f"   ⋮ {start} lines above")))
    for i, line in enumerate(shown):
        number, sign, bg = str(start + i + 1), "+" if writing else " ", BG
        if edited:
            number, sign, line = (line.split("\t", 2) + ["", ""])[:3]
            bg = {"+": 22, "-": 52}.get(sign, BG)
        mark = {"+": "38;5;83;1", "-": "38;5;210;1"}.get(sign, "38;5;240")
        parts = wrapped(segments(textui.clean(line)), max(8, n - digits - 9))
        if live and start + i == len(lines) - 1:
            parts[-1].append(("38;5;81", "▌" if int(time.time() * 6) % 2 else " "))
        for j, part in enumerate(parts):
            num, s = (number, sign) if not j else ("", "")
            out.append(row(("38;5;245" if bg != BG else "38;5;240", f" {num:>{digits}} "), (mark, f"{s:1} "), *part, bg=bg))
    hidden = len(lines) - start - len(shown)
    if hidden:
        out.append(row(("38;5;240", f"   ⋮ +{hidden} lines")))
    out.append(row())
    return out
