"""What a bash command changed in the files it names, as a +/- box."""
import difflib
import os
import re
from pathlib import Path


def read(path):
    try:
        if not path.is_file() or path.stat().st_size > 200_000:
            return None
        text = path.read_bytes().decode()
        return None if "\0" in text else text
    except (OSError, UnicodeDecodeError):
        return None

def snapshot(command):
    """Contents of the existing text files the command mentions."""
    words = re.findall(r"""[^\s'"<>|;&()=]+""", str(command))
    dirs = [Path()] + [Path(os.path.expanduser(os.path.expandvars(d)))
                       for d in re.findall(r"""\bcd\s+['"]?([^\s'";&|]+)""", str(command))]
    found = {}
    for word in words:
        for base in dirs:
            path = base / os.path.expanduser(os.path.expandvars(word))
            text = read(path)
            if text is not None and len(found) < 8:
                found[path] = text
    return found

def boxes(before):
    """One 'title\\nnumber<TAB>sign<TAB>line' text per file that changed."""
    for path, old in before.items():
        new = read(path)
        if new is None or new == old:
            continue
        a, b = old.splitlines(), new.splitlines()
        rows, plus, minus = [], 0, 0
        for group in difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(2):
            if rows:
                rows.append("\t⋮\t")
            for tag, i1, i2, j1, j2 in group:
                if tag == "equal":
                    rows += [f"{j + 1}\t \t{b[j]}" for j in range(j1, j2)]
                    continue
                rows += [f"{i + 1}\t-\t{a[i]}" for i in range(i1, i2)]
                rows += [f"{j + 1}\t+\t{b[j]}" for j in range(j1, j2)]
                minus, plus = minus + i2 - i1, plus + j2 - j1
        if rows:
            yield "\n".join([f"# Edited {path}  +{plus} -{minus}", *rows[:300]])
