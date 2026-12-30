"""Add-ons the AI writes in MH_HOME/plugins. A broken one is skipped; mh keeps running.

A plugin is a .py file that may define:
  tools = {name: (description, {param: json_schema}, function(args_dict) -> str)}
  commands = {"/name": (description, function(argument_string) -> str)}
"""
import json
import re

from . import config, screen, textui

TOOLS, COMMANDS, ERRORS = {}, {}, {}
BUILTIN = list(textui.COMMANDS)
_stamp = None


def read(path):
    space = {"__file__": str(path), "__name__": f"mh_plugin_{path.stem}"}
    exec(compile(path.read_bytes(), str(path), "exec"), space)
    tools, commands = dict(space.get("tools", {})), dict(space.get("commands", {}))
    for name, (desc, props, fn) in tools.items():
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name) or name in ("bash", "build_tool", "loop") or name in TOOLS:
            raise ValueError(f"tool name {name!r} is invalid or already taken")
        if not (isinstance(desc, str) and isinstance(props, dict) and callable(fn)):
            raise TypeError(f"tool {name!r} must be (description, properties dict, function)")
        json.dumps(props)
    for name, (desc, fn) in commands.items():
        if not re.fullmatch(r"/[a-zA-Z0-9_-]{1,30}", name) or name in dict(BUILTIN) or name in COMMANDS:
            raise ValueError(f"command {name!r} is invalid or already taken")
        if not (isinstance(desc, str) and callable(fn)):
            raise TypeError(f"command {name!r} must be (description, function)")
    return tools, commands


def guarded(fn, arg):
    """Run plugin code; its failure becomes text instead of stopping mh."""
    try:
        out = str(fn(arg))
    except (Exception, SystemExit) as e:
        out = f"error: plugin failed: {type(e).__name__}: {e}"
    return out if len(out) <= 20000 else out[:10000] + "\n...[cut]...\n" + out[-10000:]


def load():
    """(Re)load every plugin when a file was added, changed or removed."""
    global _stamp
    files = sorted(config.PLUGINS.glob("*.py"))
    stamp = [(p.name, p.stat().st_mtime_ns) for p in files]
    if stamp == _stamp:
        return
    _stamp = stamp
    TOOLS.clear(), COMMANDS.clear(), ERRORS.clear()
    for path in files:
        try:
            tools, commands = read(path)
            TOOLS.update(tools)
            COMMANDS.update(commands)
        except (Exception, SystemExit) as e:
            ERRORS[path.name] = f"{type(e).__name__}: {e}"
            screen.emit("error", f"plugin {path.name} skipped: {ERRORS[path.name]}")
    textui.COMMANDS[:] = sorted(BUILTIN + [(name, desc) for name, (desc, _) in COMMANDS.items()])
