"""bash, build_tool, loop and custom tools."""
import json
import os
import re
import subprocess

from . import config, plugins, runner, screen


def schema(name, desc, props, required):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required}}}

S, I, O = {"type": "string"}, {"type": "integer"}, {"type": "object"}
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
    for meta in config.TOOLS.glob("*.json"):
        try:
            d = json.loads(meta.read_text())
            if not (isinstance(d["description"], str) and isinstance(d["parameters"], dict)):
                raise ValueError("needs a description string and a parameters object")
            found[d["name"]] = d
        except Exception as e:
            screen.emit("error", f"bad tool {meta.name}: {e}")
    return found

def build_tool(name, description, parameters, code):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name) or name in ("bash", "build_tool", "loop"):
        return "error: invalid or reserved name"
    if not code.startswith("#!"):
        return "error: code must start with a shebang"
    (config.TOOLS / name).write_text(code)
    (config.TOOLS / name).chmod(0o755)
    (config.TOOLS / f"{name}.json").write_text(json.dumps(
        {"name": name, "description": description, "parameters": parameters}, indent=2))
    return f"tool '{name}' ready"

def loop(goal, check, max_rounds=5):
    last = ""
    for n in range(max_rounds + 1):
        code, out = run(check)
        if code == 0:
            return f"check passed after {n} round(s)\n{out}"
        if n == max_rounds:
            break
        screen.emit("meta", f"loop round {n + 1}/{max_rounds}")
        prompt = (f"Goal: {goal}\nDone when this exits 0: {check}\n"
                  f"Current check output:\n{out}\nPrevious round notes:\n{last}")
        last = runner.agent([{"role": "user", "content": prompt}], sub=True)
    return f"check still failing after {max_rounds} rounds\n{out}"

def call(name, args, sub):
    if name == "bash":
        code, out = run(args["command"], args.get("timeout", 120))
        return f"exit {code}\n{out}"
    if name == "build_tool":
        return build_tool(**args)
    if name == "loop":
        return "error: no nested loops" if sub else loop(**args)
    if name in custom_tools():
        code, out = run([str(config.TOOLS / name)], stdin=json.dumps(args))
        return f"exit {code}\n{out}"
    if name in plugins.TOOLS:
        return plugins.guarded(plugins.TOOLS[name][2], args)
    return f"error: unknown tool {name}"
