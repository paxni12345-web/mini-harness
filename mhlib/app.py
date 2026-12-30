"""Startup, commands and self-reload."""
import json
import os
import sys

from . import config, plugins, runner, screen, state, toolbox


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

def protect_core(before):
    """Running code is never edited in place; changes go through config.STAGE."""
    if snapshot() != before:
        restore(before)
        screen.emit("error", f"files edited in place were restored; edit the copy in {config.STAGE}")

def tree(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and p.suffix in (".py", ".md")}

def evolve(history):
    """Test the edited copy. Adopt it if it passes, keeping the running version for rollback."""
    live = config.SELF.parent / "mhlib"
    if not config.SELF_EDIT or not config.STAGE.exists() or tree(config.STAGE) == tree(live):
        return False
    screen.emit("meta", "testing the new version...")
    why = CHECK(config.STAGE)
    if why:
        screen.emit("error", f"change rejected, still on the old version: {why}")
        history.append({"role": "user", "content": f"[harness] your change was rejected: {why}"})
        return False
    SWAP(live, config.SELF.parent / ".prev")
    SWAP(config.STAGE, live)
    (config.SELF.parent / ".probation").write_text("3")
    screen.emit("meta", "new version adopted (rolls back if it crashes in the next 3 turns)")
    return True

def restart(history):
    config.SESSION.write_text(json.dumps(history))
    if state.UI:
        state.UI.close()
    os.execv(sys.executable, [sys.executable, str(config.SELF), "--resume"])

def passed_a_turn():
    mark = config.SELF.parent / ".probation"
    if mark.exists():
        left = int(mark.read_text() or 1) - 1
        mark.write_text(str(left)) if left > 0 else mark.unlink()

def main(check, swap):
    global CHECK, SWAP
    CHECK, SWAP = check, swap
    config.TOOLS.mkdir(parents=True, exist_ok=True)
    config.PLUGINS.mkdir(exist_ok=True)
    if not config.SYSTEM.exists():
        config.SYSTEM.write_text(config.DEFAULT_SYSTEM)
    if not config.MODEL:
        sys.exit("set MH_MODEL, MH_API_KEY and (optional) MH_BASE_URL")
    args = sys.argv[1:]
    resume = args[:1] == ["--resume"]
    history = json.loads(config.SESSION.read_text()) if resume and config.SESSION.exists() else []
    once = " ".join(args) if args and not resume else None
    if not once and sys.stdin.isatty() and sys.stdout.isatty():
        state.UI = screen.Screen()
        for m in history:
            if m["role"] in ("user", "assistant") and m.get("content"):
                state.UI.log.append(("user" if m["role"] == "user" else "ai", m["content"]))
    try:
        repl(once, history)
    finally:
        if state.UI:
            state.UI.close()

def repl(once, history):
    while True:
        used = False
        before = snapshot()
        try:
            plugins.load()
            if config.SELF_EDIT:
                SWAP(config.SELF.parent / "mhlib", config.STAGE)
            text = once or (state.UI.read() if state.UI else input("\n> ").strip())
            if text == "/exit":
                break
            if text == "/new":
                history.clear()
                if state.UI:
                    state.UI.log.clear()
                    config.STATS.update({"ctx": 0, "in": 0, "out": 0, "req": 0})
                    state.UI.draw()
            elif text == "/side":
                if state.UI:
                    state.UI.toggle()
            elif text == "/help":
                screen.emit("meta", "/new  clear session\n/side or ctrl+b  show/hide side panel\n/loop <check> :: <goal>\n/exit  quit\nPgUp/PgDn scroll · ctrl+u clear input")
            elif text.startswith("/loop "):
                check, sep, goal = text[6:].partition("::")
                if state.UI:
                    state.UI.add("user", text)
                with screen.live():
                    screen.emit("meta", toolbox.loop(goal.strip(), check.strip()) if sep else "usage: /loop <check> :: <goal>")
            elif text.split(" ")[0] in plugins.COMMANDS:
                name, _, arg = text.partition(" ")
                if state.UI:
                    state.UI.add("user", text)
                screen.emit("meta", plugins.guarded(plugins.COMMANDS[name][1], arg.strip()))
            elif text:
                if state.UI:
                    state.UI.add("user", text)
                history.append({"role": "user", "content": text})
                with screen.live():
                    runner.agent(history)
                used = True
        except EOFError:
            break
        except KeyboardInterrupt:
            if once or not state.UI or not state.UI.log and not state.UI.buf:
                break
            if state.UI.buf:
                state.UI.buf, state.UI.pos = "", 0
                state.UI.draw()
            else:
                screen.emit("meta", "interrupted (/exit to quit)")
        except Exception as e:
            bug = isinstance(e, (NameError, AttributeError, TypeError, ImportError, KeyError, IndexError))
            if bug and (config.SELF.parent / ".probation").exists():
                config.SESSION.write_text(json.dumps(history))
                raise  # the launcher restores the previous version
            screen.emit("error", f"error: {e}")
            if once:
                protect_core(before)
                sys.exit(1)
        protect_core(before)
        if used:
            passed_a_turn()
            if evolve(history) and not once:
                restart(history)
        if once:
            break
