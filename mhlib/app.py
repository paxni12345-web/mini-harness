"""Startup, commands and self-reload."""
import json
import os
import subprocess
import sys

from . import bridge, chats, codebox, config, runner, screen, skills, state, toolbox, models


def sources():
    return [config.SELF, *sorted((config.SELF.parent / "mhlib").glob("*.py"))]

def snapshot():
    return {p: p.read_bytes() for p in sources()}

def restore(before):
    for p in sources():
        if p not in before:
            p.unlink()
    for p, data in before.items():
        p.write_bytes(data)

def reload_if_changed(before, history):
    now = snapshot()
    if now == before:
        return
    try:
        for p, data in now.items():
            compile(data, str(p), "exec")
    except SyntaxError as e:
        restore(before)
        screen.emit("error", f"self-edit had a syntax error, rolled back: {e}")
        return
    for p, data in before.items():
        p.with_suffix(".py.bak").write_bytes(data)
    try:  # smoke test: the new code must complete one real request
        env = {k: v for k, v in os.environ.items() if k != "MH_CHECK"}
        ok = subprocess.run([sys.executable, str(config.SELF), "say hello"], env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=120).returncode == 0
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        ok = False
    if not ok:
        restore(before)
        screen.emit("error", "self-edit failed the smoke test, rolled back")
        return
    config.SESSION.write_text(json.dumps(history))
    if state.UI:
        state.UI.close()
    os.execv(sys.executable, [sys.executable, str(config.SELF), "--resume"])

def replay(history):
    """Rebuild the screen log after a reload, tool calls and their results included."""
    results = {m.get("tool_call_id"): m.get("content") or "" for m in history if m["role"] == "tool"}
    log = []
    for m in history:
        if m["role"] == "user":
            log.append(("user", m["content"]))
        elif m["role"] == "assistant":
            thought = m.get("reasoning_content") or m.get("reasoning")
            if thought:
                log.append(("think", f"Thinking: {thought}"))
            if m.get("content"):
                log.append(("ai", m["content"]))
            for call in m.get("tool_calls") or []:
                name = call["function"]["name"]
                code = codebox.entry(name, call["function"].get("arguments") or "")
                if code:
                    log.append(("code", code))
                try:
                    args = json.loads(call["function"]["arguments"] or "{}")
                    log.append(("tool", screen.title(name, args)))
                except (ValueError, AttributeError):
                    log.append(("tool", f"{name}(…)"))
                log.append(("out", screen.summary(results.get(call["id"], ""), None)[:2000]))
    return log

def main():
    config.TOOLS.mkdir(parents=True, exist_ok=True)
    if not config.SYSTEM.exists():
        config.SYSTEM.write_text(config.DEFAULT_SYSTEM)
    bridge.ensure()
    if not config.MODEL:
        sys.exit("set MH_MODEL, MH_API_KEY and (optional) MH_BASE_URL")
    args = sys.argv[1:]
    resume = args[:1] == ["--resume"]
    history = json.loads(config.SESSION.read_text()) if resume and config.SESSION.exists() else []
    once = " ".join(args) if args and not resume else None
    if resume:
        chats.resume()
    elif not once:
        chats.reset()
    if not once and sys.stdin.isatty() and sys.stdout.isatty():
        state.UI = screen.Screen()
        state.UI.log += replay(history)
    try:
        if state.UI:
            bridge.onboard(state.UI)
        repl(once, history)
    finally:
        if state.UI:
            state.UI.close()

def repl(once, history):
    while True:
        before = snapshot()
        text = None  # still None if ctrl+c arrives at the prompt
        try:
            text = once or (state.UI.read() if state.UI else input("\n> ").strip())
            if text == "/exit":
                break
            if text == "/history":
                choice = chats.pick(state.UI) if state.UI else None
                if choice == "new":
                    text = "/new"
                elif choice:
                    history[:] = json.loads(choice.read_text())
                    chats.reset(choice.stem)
                    state.UI.log, state.UI.scroll = replay(history), 0
                    config.STATS.update({"ctx": 0, "in": 0, "out": 0, "req": 0})
                if state.UI and text != "/new":
                    state.UI.draw()
                if not state.UI:
                    screen.emit("meta", "/history needs an interactive terminal")
            if text == "/new":
                history.clear()
                chats.reset()
                if state.UI:
                    state.UI.log.clear()
                    config.STATS.update({"ctx": 0, "in": 0, "out": 0, "req": 0})
                    state.UI.draw()
            elif text in ("/model", "/models"):
                done = models.choose(state.UI) if state.UI else "/model needs an interactive terminal"
                if done:
                    screen.emit("meta", done)
                if state.UI:
                    state.UI.draw()
            elif text == "/skills" or text.startswith("/skills "):
                query = text[7:].strip()
                picked = skills.choose(state.UI) if state.UI and not query else None
                if picked:
                    screen.emit("meta", picked)
                else:
                    screen.emit("meta", skills.names(query))
                if state.UI:
                    state.UI.draw()
            elif text == "/side":
                if state.UI:
                    state.UI.toggle()
            elif text == "/help":
                screen.emit("meta", "/new  new chat\n/history  resume a saved chat\n/model  switch model and thinking level\n/side or ctrl+b  show/hide side panel\n/skills [search]  list installed skills, or pick one\n/loop <check> :: <goal>\n/exit  quit\nPgUp/PgDn scroll · ctrl+u clear input")
            elif text.startswith("/loop "):
                check, sep, goal = text[6:].partition("::")
                if state.UI:
                    state.UI.add("user", text)
                with screen.live():
                    screen.emit("meta", toolbox.loop(goal.strip(), check.strip()) if sep else "usage: /loop <check> :: <goal>")
            elif text and text != "/history":
                if state.UI:
                    state.UI.add("user", text)
                history.append({"role": "user", "content": text})
                with screen.live():
                    runner.agent(history)
        except EOFError:
            break
        except KeyboardInterrupt:
            if once or not state.UI or text is None and not state.UI.buf:
                break
            if state.UI.buf:
                state.UI.buf, state.UI.pos = "", 0
                state.UI.draw()
            else:
                screen.emit("meta", "interrupted (/exit to quit)")
        except Exception as e:
            screen.emit("error", f"error: {e}")
            if once:
                sys.exit(1)
        if once:
            break
        chats.save(history)
        reload_if_changed(before, history)
