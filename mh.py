#!/usr/bin/env python3
"""mh - a tiny self-modifying AI harness: bash, build_tool, loop."""
import json, os, re, subprocess, sys, urllib.request
from pathlib import Path

SELF = Path(__file__).resolve()
HOME = Path(os.environ.get("MH_HOME", Path.home() / ".mh"))
TOOLS, SYSTEM, SESSION = HOME / "tools", HOME / "system.md", HOME / "session.json"
URL = os.environ.get("MH_BASE_URL", "https://api.openai.com/v1").rstrip("/")
MODEL = os.environ.get("MH_MODEL", "")
KEY = os.environ.get("MH_API_KEY", "")
MAX_STEPS = int(os.environ.get("MH_MAX_STEPS", "50"))

DEFAULT_SYSTEM = """You are mh, an agent that owns its harness. Act, verify, be brief.
- Your source: {self}
- This prompt: {system}
- Your tools: {tools}
You may edit any of them with bash. After editing the source it is syntax-checked and reloaded.
Create reusable tools with build_tool. Use loop for work that must repeat until a check passes."""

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
    for meta in TOOLS.glob("*.json"):
        try:
            d = json.loads(meta.read_text())
            found[d["name"]] = d
        except Exception as e:
            print(f"[bad tool {meta.name}: {e}]")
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

def loop(goal, check, max_rounds=5):
    last = ""
    for n in range(max_rounds + 1):
        code, out = run(check)
        if code == 0:
            return f"check passed after {n} round(s)\n{out}"
        if n == max_rounds:
            break
        print(f"\n[loop round {n + 1}/{max_rounds}]")
        prompt = (f"Goal: {goal}\nDone when this exits 0: {check}\n"
                  f"Current check output:\n{out}\nPrevious round notes:\n{last}")
        last = agent([{"role": "user", "content": prompt}], sub=True)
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
        code, out = run([str(TOOLS / name)], stdin=json.dumps(args))
        return f"exit {code}\n{out}"
    return f"error: unknown tool {name}"

def llm(messages):
    system = SYSTEM.read_text().replace("{self}", str(SELF)).replace(
        "{system}", str(SYSTEM)).replace("{tools}", str(TOOLS))
    tools = CORE + [schema(t["name"], t["description"], t["parameters"].get("properties", {}),
                           t["parameters"].get("required", [])) for t in custom_tools().values()]
    body = {"model": MODEL, "tools": tools,
            "messages": [{"role": "system", "content": system}] + messages}
    req = urllib.request.Request(f"{URL}/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json",
                                  "Authorization": f"Bearer {KEY}"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.load(r)["choices"][0]["message"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode(errors='replace')[:500]}")

def agent(messages, sub=False):
    for _ in range(MAX_STEPS):
        msg = llm(messages)
        messages.append({k: v for k, v in msg.items() if v is not None})
        if msg.get("content"):
            print(msg["content"])
        calls = msg.get("tool_calls") or []
        if not calls:
            return msg.get("content") or ""
        done = 0
        try:
            for c in calls:
                name = c["function"]["name"]
                try:
                    args = json.loads(c["function"]["arguments"] or "{}")
                    print(f"\033[36m> {name}\033[0m {str(args.get('command', args.get('goal', args.get('name', ''))))[:200]}")
                    result = call(name, args, sub)
                except Exception as e:
                    result = f"error: {e}"
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": result})
                done += 1
        finally:  # keep history valid if interrupted
            for c in calls[done:]:
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": "interrupted"})
    return "stopped: step limit"

def reload_if_changed(before, history):
    now = SELF.read_bytes()
    if now == before:
        return
    try:
        compile(now, str(SELF), "exec")
    except SyntaxError as e:
        SELF.write_bytes(before)
        print(f"[self-edit had a syntax error, rolled back: {e}]")
        return
    SELF.with_suffix(".py.bak").write_bytes(before)
    SESSION.write_text(json.dumps(history))
    print("[harness changed, reloading]")
    os.execv(sys.executable, [sys.executable, str(SELF), "--resume"])

def main():
    TOOLS.mkdir(parents=True, exist_ok=True)
    if not SYSTEM.exists():
        SYSTEM.write_text(DEFAULT_SYSTEM)
    if not MODEL:
        sys.exit("set MH_MODEL, MH_API_KEY and (optional) MH_BASE_URL")
    args = sys.argv[1:]
    resume = args[:1] == ["--resume"]
    history = json.loads(SESSION.read_text()) if resume and SESSION.exists() else []
    once = " ".join(args) if args and not resume else None
    if not once:
        print(f"mh · {MODEL} · /loop <check> :: <goal> · /new · /exit")
    while True:
        before = SELF.read_bytes()
        try:
            text = once or input("\n> ").strip()
            if text == "/exit":
                break
            if text == "/new":
                history.clear()
            elif text.startswith("/loop "):
                check, sep, goal = text[6:].partition("::")
                print(loop(goal.strip(), check.strip()) if sep else "usage: /loop <check> :: <goal>")
            elif text:
                history.append({"role": "user", "content": text})
                agent(history)
        except EOFError:
            break
        except KeyboardInterrupt:
            print("\n[interrupted]")
        except Exception as e:
            print(f"[error] {e}")
        if once:
            break
        reload_if_changed(before, history)

if __name__ == "__main__":
    main()
