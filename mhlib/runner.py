"""The agent loop."""
import json
import os
import time

from . import codebox, config, diffs, model, screen, state, toolbox


def unfinished():
    """Why the agent may not stop yet: MH_CHECK fails."""
    if os.environ.get("MH_CHECK"):
        code, out = toolbox.run(os.environ["MH_CHECK"])
        if code:
            return f"check failed (exit {code})\n{out}"
    return ""

def agent(messages, sub=False):
    nudges, seen = 0, {}
    for _ in range(config.MAX_STEPS):
        if state.UI:
            state.UI.busy = "* Working…  (ctrl+c to interrupt)"
            state.UI.draw()
        start, before = time.time(), config.STATS["out"]
        try:
            msg = model.llm(messages)
        finally:
            if state.UI:
                state.UI.busy = ""
        secs = time.time() - start
        messages.append({k: v for k, v in msg.items() if v is not None})
        thought = msg.get("reasoning_content") or msg.get("reasoning")
        streamed = state.UI.end_stream() if state.UI else set()
        if thought and "think" not in streamed:
            screen.emit("think", "Thinking: " + thought)
        if msg.get("content"):
            if "ai" not in streamed:
                screen.emit("ai", msg["content"])
            if state.UI and not msg.get("tool_calls"):
                screen.emit("meta", f"Build · {config.MODEL} · {secs:.1f}s · {(config.STATS['out'] - before) / max(secs, 0.1):.1f} tok/s")
        calls = msg.get("tool_calls") or []
        if not calls:
            why = "" if sub else unfinished()
            if why.startswith("check failed") and nudges >= 3:
                raise RuntimeError("MH_CHECK still failing after 3 retries")
            if why and nudges < 3:
                nudges += 1
                screen.emit("meta", f"not done yet: {why.splitlines()[0]}")
                messages.append({"role": "user", "content": f"[harness] Not done: {why}\nFix it with tools."})
                continue
            return msg.get("content") or ""
        if state.UI:  # providers that do not stream: type the code out now
            for i, c in enumerate(calls):
                code = codebox.entry(c["function"]["name"], c["function"]["arguments"])
                if code and not any(k.startswith("code") for k in streamed):
                    screen.emit("code", code)
        done = 0
        try:
            for c in calls:
                name = c["function"]["name"]
                try:
                    args = json.loads(c["function"]["arguments"] or "{}")
                    screen.emit("tool", screen.title(name, args))
                    began = time.time()
                    before = diffs.snapshot(args.get("command", "")) if state.UI and name == "bash" else {}
                    result = toolbox.call(name, args, sub)
                    for box in diffs.boxes(before):
                        screen.emit("code", box)
                    if state.UI:
                        screen.emit("out", screen.summary(result, time.time() - began))
                    key = (name, c["function"]["arguments"], result)
                    seen[key] = seen.get(key, 0) + 1
                    if seen[key] >= 3:
                        result += f"\n[harness] same call, same result {seen[key]} times. Try a different approach."
                except Exception as e:
                    result = f"error: {e}"
                    screen.emit("error", result)
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": result})
                done += 1
        finally:  # keep history valid if interrupted
            for c in calls[done:]:
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": "interrupted"})
    return "stopped: step limit"
