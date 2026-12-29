import json, os, time
from . import events
from .config import MAX_STEPS, MODEL, STATS, TOOLS
from .text import summary, title
from .events import emit
from .tools import build_tool, custom_tools, run
from .llm import llm

def loop(goal, check, max_rounds=5):
    last = ""
    for n in range(max_rounds + 1):
        code, out = run(check)
        if code == 0:
            return f"check passed after {n} round(s)\n{out}"
        if n == max_rounds:
            break
        emit("meta", f"loop round {n + 1}/{max_rounds}")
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

def unfinished():
    """Why the agent may not stop yet: MH_CHECK fails."""
    if os.environ.get("MH_CHECK"):
        code, out = run(os.environ["MH_CHECK"])
        if code:
            return f"check failed (exit {code})\n{out}"
    return ""

def agent(messages, sub=False):
    nudges, seen = 0, {}
    for _ in range(MAX_STEPS):
        if events.UI:
            events.UI.busy = "* Working…  (ctrl+c to interrupt)"
            events.UI.draw()
        start, before = time.time(), STATS["out"]
        try:
            msg = llm(messages)
        finally:
            if events.UI:
                events.UI.busy = ""
        secs = time.time() - start
        messages.append({k: v for k, v in msg.items() if v is not None})
        thought = msg.get("reasoning_content") or msg.get("reasoning")
        if thought:
            emit("think", "Thinking: " + thought)
        if msg.get("content"):
            emit("ai", msg["content"])
            if events.UI and not msg.get("tool_calls"):
                emit("meta", f"Build · {MODEL} · {secs:.1f}s · {(STATS['out'] - before) / max(secs, 0.1):.1f} tok/s")
        calls = msg.get("tool_calls") or []
        if not calls:
            why = "" if sub else unfinished()
            if why.startswith("check failed") and nudges >= 3:
                raise RuntimeError("MH_CHECK still failing after 3 retries")
            if why and nudges < 3:
                nudges += 1
                emit("meta", f"not done yet: {why.splitlines()[0]}")
                messages.append({"role": "user", "content": f"[harness] Not done: {why}\nFix it with tools."})
                continue
            return msg.get("content") or ""
        done = 0
        try:
            for c in calls:
                name = c["function"]["name"]
                try:
                    args = json.loads(c["function"]["arguments"] or "{}")
                    emit("tool", title(name, args))
                    began = time.time()
                    result = call(name, args, sub)
                    if events.UI:
                        emit("out", summary(result, time.time() - began))
                    key = (name, c["function"]["arguments"], result)
                    seen[key] = seen.get(key, 0) + 1
                    if seen[key] >= 3:
                        result += f"\n[harness] same call, same result {seen[key]} times. Try a different approach."
                except Exception as e:
                    result = f"error: {e}"
                    emit("error", result)
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": result})
                done += 1
        finally:  # keep history valid if interrupted
            for c in calls[done:]:
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": "interrupted"})
    return "stopped: step limit"
