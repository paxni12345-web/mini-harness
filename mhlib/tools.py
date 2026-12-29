import json, os, re, subprocess
from .config import TOOLS
from .events import emit

S, I, O = {"type": "string"}, {"type": "integer"}, {"type": "object"}

def schema(name, desc, props, required):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required}}}

CORE = [
    schema("bash", "Run a bash command.", {"command": S, "timeout": I}, ["command"]),
    schema("build_tool", "Create or replace your own tool. code is a script with a shebang; "
           "it receives arguments as JSON on stdin and prints the result.",
           {"name": S, "description": S, "parameters": O, "code": S},
           ["name", "description", "parameters", "code"]),
    schema("loop", "Repeat a fresh sub-agent on goal until the bash command check exits 0.",
           {"goal": S, "check": S, "max_rounds": I}, ["goal", "check"]),
]

def run(cmd, timeout=120, stdin=None):
    env = {k: v for k, v in os.environ.items() if k != "MH_API_KEY"}
    p = subprocess.Popen(cmd, shell=isinstance(cmd, str), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         errors="replace", env=env, start_new_session=True,
                         executable="/bin/bash" if isinstance(cmd, str) else None)
    try:
        out, _ = p.communicate(stdin, timeout=timeout)
        code = p.returncode
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as e:
        os.killpg(p.pid, 9)
        out, _ = p.communicate()
        if isinstance(e, KeyboardInterrupt):
            raise
        code, out = 124, out + "\n[timeout]"
    if len(out) > 20000:
        out = out[:10000] + "\n...[cut]...\n" + out[-10000:]
    return code, out

def custom_tools():
    found = {}
    for meta in TOOLS.glob("*.json"):
        try:
            d = json.loads(meta.read_text())
            found[d["name"]] = d
        except Exception as e:
            emit("error", f"bad tool {meta.name}: {e}")
    return found

def build_tool(name, description, parameters, code):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name) or name in ("bash", "build_tool", "loop"):
        return "error: invalid or reserved name"
    if not code.startswith("#!"):
        return "error: code must start with a shebang"
    (TOOLS / name).write_text(code)
    (TOOLS / name).chmod(0o755)
    (TOOLS / f"{name}.json").write_text(json.dumps(
        {"name": name, "description": description, "parameters": parameters}, indent=2))
    return f"tool '{name}' ready"
