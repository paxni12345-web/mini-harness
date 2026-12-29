import json, os, subprocess, sys
from . import events
from .config import DEFAULT_SYSTEM, MODEL, ROOT, SELF, SESSION, STATS, SYSTEM, TOOLS
from .events import emit, live
from .ui import Screen
from .agent import agent, loop

def sources():
    return {p: p.read_bytes() for p in [SELF, *sorted((ROOT / "mhlib").glob("*.py"))] if p.exists()}

def restore(before, now):
    for p in now.keys() - before.keys():
        p.unlink()
    for p, data in before.items():
        if now.get(p) != data:
            p.write_bytes(data)

def reload_if_changed(before, history):
    now = sources()
    if now == before:
        return
    try:
        for p, data in now.items():
            compile(data, str(p), "exec")
    except SyntaxError as e:
        restore(before, now)
        emit("error", f"self-edit had a syntax error, rolled back: {e}")
        return
    for p, data in before.items():
        if now.get(p) != data:
            p.with_suffix(".py.bak").write_bytes(data)
    try:  # smoke test: the new code must complete one real request
        env = {k: v for k, v in os.environ.items() if k != "MH_CHECK"}
        ok = subprocess.run([sys.executable, str(SELF), "say hello"], env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=120).returncode == 0
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        ok = False
    if not ok:
        restore(before, now)
        emit("error", "self-edit failed the smoke test, rolled back")
        return
    SESSION.write_text(json.dumps(history))
    if events.UI:
        events.UI.close()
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
    if not once and sys.stdin.isatty() and sys.stdout.isatty():
        events.UI = Screen()
        for m in history:
            if m["role"] in ("user", "assistant") and m.get("content"):
                events.UI.log.append(("user" if m["role"] == "user" else "ai", m["content"]))
    try:
        repl(once, history)
    finally:
        if events.UI:
            events.UI.close()

def repl(once, history):
    while True:
        before = sources()
        try:
            text = once or (events.UI.read() if events.UI else input("\n> ").strip())
            if text == "/exit":
                break
            if text == "/new":
                history.clear()
                if events.UI:
                    events.UI.log.clear()
                    STATS.update({"ctx": 0, "in": 0, "out": 0, "req": 0})
                    events.UI.draw()
            elif text == "/side":
                if events.UI:
                    events.UI.toggle()
            elif text == "/help":
                emit("meta", "/new  clear session\n/side or ctrl+b  show/hide side panel\n/loop <check> :: <goal>\n/exit  quit\nPgUp/PgDn scroll · ctrl+u clear input")
            elif text.startswith("/loop "):
                check, sep, goal = text[6:].partition("::")
                if events.UI:
                    events.UI.add("user", text)
                with live():
                    emit("meta", loop(goal.strip(), check.strip()) if sep else "usage: /loop <check> :: <goal>")
            elif text:
                if events.UI:
                    events.UI.add("user", text)
                history.append({"role": "user", "content": text})
                with live():
                    agent(history)
        except EOFError:
            break
        except KeyboardInterrupt:
            if once or not events.UI or not events.UI.log and not events.UI.buf:
                break
            if events.UI.buf:
                events.UI.buf, events.UI.pos = "", 0
                events.UI.draw()
            else:
                emit("meta", "interrupted (/exit to quit)")
        except Exception as e:
            emit("error", f"error: {e}")
            if once:
                sys.exit(1)
        if once:
            break
        reload_if_changed(before, history)
