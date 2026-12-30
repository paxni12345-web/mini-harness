"""The /skills command: list the skills installed under ~/.mh/skills and pick one."""
import re
import shutil
import sys

from . import config, models, textui

STORE = config.HOME / "skills"


def installed():
    """(id, description) for every SKILL.md in the store, sorted by id."""
    found = []
    if not STORE.exists():
        return found
    for md in STORE.rglob("SKILL.md"):
        if "__pycache__" in md.parts:
            continue
        parts = md.parent.relative_to(STORE).parts
        if len(parts) > 1 and parts[-2] == "skills":
            parts = parts[:-2] + parts[-1:]
        found.append(("/".join(parts), describe(md)))
    return sorted(found)


def describe(md):
    """The one-line description from a SKILL.md frontmatter block."""
    try:
        text = md.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return ""
    match = re.match(r"^---\n(.*?)\n---", text, re.S)
    for line in (match.group(1).splitlines() if match else []):
        if line.startswith("description:"):
            return textui.clean(line[12:].strip().strip("\"'"))
    return ""


def names(query=""):
    """Skill names only, one per line, filtered by query when one is given."""
    query = query.lower()
    rows = [sid for sid, desc in installed() if not query or query in (sid + " " + desc).lower()]
    if not rows:
        return (f"no skill matches '{query}'" if query else
                "no skills installed — run: skill install source=https://github.com/owner/repo")
    return "\n".join(rows)


def choose(ui):
    """Pick one skill from a dialog; the id, or None when cancelled."""
    rows = [sid for sid, _ in installed()]
    if not rows:
        return None
    width, height = shutil.get_terminal_size()
    width, height = max(width, 30), max(height, 12)
    frame = (ui.chat if ui.log else ui.home)(width, height)[0]
    behind = [re.sub(r"\x1b\[[0-9;]*m", "", row) for row in frame[:height]]
    sys.stdout.write("\033[?1000h\033[?1006h\033[?25l")
    try:
        return models.ask(ui, behind, "Select skill", rows, None)
    finally:
        sys.stdout.write("\033[?1000l\033[?1006l" + ("\033[?1000h\033[?1006h" if config.MOUSE else "") + "\033[?25h")
        sys.stdout.flush()
