#!/usr/bin/env python3
"""mh - a tiny self-modifying AI harness: bash, build_tool, loop."""
import codecs, contextlib, functools, json, os, re, select, shutil, subprocess, sys, termios, threading, time, tty
import unicodedata, urllib.error, urllib.request
from pathlib import Path

SELF = Path(__file__).resolve()
HOME = Path(os.environ.get("MH_HOME", Path.home() / ".mh"))
TOOLS, SYSTEM, SESSION = HOME / "tools", HOME / "system.md", HOME / "session.json"
URL = os.environ.get("MH_BASE_URL", "https://api.openai.com/v1").rstrip("/")
MODEL = os.environ.get("MH_MODEL", "")
KEY = os.environ.get("MH_API_KEY", "")
EFFORT = os.environ.get("MH_EFFORT", "")  # reasoning_effort, e.g. low, high, xhigh
MAX_STEPS = int(os.environ.get("MH_MAX_STEPS", "50"))
MOUSE = os.environ.get("MH_MOUSE") == "1"
CONTEXT = int(os.environ.get("MH_CONTEXT", "0"))

DEFAULT_SYSTEM = """You are mh, an agent that owns its harness. Act, verify, be brief.
- Your source: {self}
- This prompt: {system}
- Your tools: {tools}
Before saying you are done, check that what you were asked to make exists and works.
Only answer when asked a question; do not create files nobody asked for.
You may edit any of them with bash. After editing the source it is syntax-checked and reloaded.
Create reusable tools with build_tool. Use loop for work that must repeat until a check passes."""

VERSION = "0.9.0"
STATS = {"ctx": 0, "in": 0, "out": 0, "req": 0}
UI = None
W_, G_, D_ = "38;5;231", "38;5;245", "38;5;240"
LOGO = """\
██╗  ██╗ █████╗ ██████╗ ███╗   ██╗███████╗███████╗███████╗
██║  ██║██╔══██╗██╔══██╗████╗  ██║██╔════╝██╔════╝██╔════╝
███████║███████║██████╔╝██╔██╗ ██║█████╗  ███████╗███████╗
██╔══██║██╔══██║██╔══██╗██║╚██╗██║██╔══╝  ╚════██║╚════██║
██║  ██║██║  ██║██║  ██║██║ ╚████║███████╗███████║███████║
╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═══╝╚══════╝╚══════╝╚══════╝""".split("\n")

COMMANDS = [("/exit", "Exit the app"), ("/help", "Help"), ("/loop", "Repeat until check passes: <check> :: <goal>"),
            ("/new", "New session"), ("/side", "Show/hide side panel")]

def table(rows, n):
    """Draw markdown table rows as a box that fits n columns, wrapping inside cells."""
    cells = [[re.sub(r"\*\*|`", "", c.strip()) for c in r.strip().strip("|").split("|")] for r in rows]
    del cells[1]
    cols = len(cells[0])
    cells = [(r + [""] * cols)[:cols] for r in cells]
    w = [max(1, max(width(r[i]) for r in cells)) for i in range(cols)]
    while sum(w) + 3 * cols + 1 > n and max(w) > 3:
        w[w.index(max(w))] -= 1
    if sum(w) + 3 * cols + 1 > n:  # too narrow for a box: one line per row
        return ["• " + " · ".join(r) for r in cells[1:]]
    def rule(a, b, c):
        return a + b.join("─" * (x + 2) for x in w) + c
    out = [rule("┌", "┬", "┐")]
    for k, row in enumerate(cells):
        parts = [wrap(c, w[i]) for i, c in enumerate(row)]
        for j in range(max(map(len, parts))):
            line = [p[j] if j < len(p) else "" for p in parts]
            out.append("│" + "│".join(f" {t}{' ' * (w[i] - width(t))} " for i, t in enumerate(line)) + "│")
        out.append(rule("├", "┼", "┤") if k < len(cells) - 1 else rule("└", "┴", "┘"))
    return out

def markdown(text, n=80):
    """**bold**, `code`, # headings and - lists, using zero-width private-use toggles."""
    out, fence = [], False
    lines, i = str(text).split("\n"), 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if (not fence and line.lstrip().startswith("|") and i < len(lines)
                and re.fullmatch(r"\s*\|?[\s:|-]*-[\s:|-]*", lines[i])):
            end = i
            while end < len(lines) and lines[end].lstrip().startswith("|"):
                end += 1
            out += table(lines[i - 1:end], n)
            i = end
            continue
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        if not fence:
            line = re.sub(r"^#{1,6}\s+(.*)", "\ue000\\1\ue000", line)
            line = re.sub(r"^(\s*)[-*]\s+", "\\1• ", line)
            line = re.sub(r"\*\*(.+?)\*\*", "\ue000\\1\ue000", line)
            line = re.sub(r"`([^`]+)`", "\ue001\\1\ue001", line)
        out.append(line)
    return "\n".join(out)

def styled(lines, base):
    """Turn the toggles back into (style, text) segments, carrying state across wrapped lines."""
    bold = code = False
    for line in lines:
        segs = []
        for part in re.split("([\ue000\ue001])", line):
            if part == "\ue000":
                bold = not bold
            elif part == "\ue001":
                code = not code
            elif part:
                segs.append((G_ if code else base + ";1" if bold else base, part))
        yield segs

def cw(c):
    if unicodedata.category(c) in ("Mn", "Me", "Cf", "Co"):
        return 0
    return 2 if unicodedata.east_asian_width(c) in "WF" else 1

def width(s):
    return sum(map(cw, s))

def clean(s):
    s = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", str(s)).replace("\t", "    ")
    return "".join(c for c in s if c == "\n" or unicodedata.category(c) != "Cc")

@functools.lru_cache(maxsize=512)
def wrap(s, n):
    out = []
    for line in clean(s).split("\n"):
        cur, used = "", 0
        for c in line:
            if used + cw(c) > n:
                cut = cur.rfind(" ")
                head, cur = (cur[:cut], cur[cut + 1:]) if cut > n // 2 else (cur, "")
                out.append(head)
                used = width(cur)
            cur += c
            used += cw(c)
        out.append(cur)
    return out

def paint(n, *segs, bg=16):
    text, left = "", n
    for style, s in segs:
        part = ""
        for c in s:
            if cw(c) > left:
                break
            part += c
            left -= cw(c)
        text += f"\033[0;48;5;{bg}{';' if style else ''}{style}m{part}"
    return text + f"\033[0;48;5;{bg}m{' ' * left}\033[0m"

class Screen:
    def __init__(self):
        self.log, self.buf, self.pos, self.scroll, self.busy = [], "", 0, 0, ""
        self.side = not (HOME / "side_off").exists()
        self.button = range(0)
        self.pasting = False
        self.since, self.rows = 0, 0
        self.live = {}
        self.lock = threading.RLock()
        self.sel = 0
        self.fd = sys.stdin.fileno()
        self.old = termios.tcgetattr(self.fd)
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        tty.setcbreak(self.fd)
        sys.stdout.write("\033[?1049h\033[2J\033[?2004h" + ("\033[?1000h\033[?1006h" if MOUSE else ""))

    def close(self):
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)
        sys.stdout.write("\033[?1000l\033[?1006l\033[?2004l\033[0m\033[?25h\033[?1049l")
        sys.stdout.flush()

    def toggle(self):
        self.side = not self.side
        flag = HOME / "side_off"
        flag.unlink(missing_ok=True) if self.side else flag.touch()
        self.draw()

    def add(self, kind, text):
        with self.lock:
            self.log.append((kind, text))
            if kind in ("ai", "tool", "out"):
                for i in range(1, 8):
                    self.log[-1] = (kind, text[:len(text) * i // 8])
                    self.draw()
                    time.sleep(0.025)
                self.log[-1] = (kind, text)
            self.draw()

    def stream(self, kind, text):
        """Grow one log entry in place; the ticker thread repaints it."""
        with self.lock:
            if kind not in self.live:
                self.live[kind] = len(self.log)
                self.log.append((kind, text))
            else:
                self.log[self.live[kind]] = (kind, text)

    def end_stream(self):
        with self.lock:
            kinds, self.live = set(self.live), {}
            return kinds

    def drop_live(self):
        with self.lock:
            for i in sorted(self.live.values(), reverse=True):
                del self.log[i]
            self.live = {}

    @contextlib.contextmanager
    def working(self):
        """Keep the screen live (spinner, scrolling, type-ahead) while the agent runs."""
        done = threading.Event()
        def tick():
            while not done.is_set():
                if select.select([self.fd], [], [], 0.12)[0]:
                    for k in re.findall(r"\x1b\[<?[0-9;]*[~A-Za-z]|.", self.decoder.decode(os.read(self.fd, 4096)), re.S):
                        if k in ("\x1b[A", "\x1b[B"):
                            self.scroll += 1 if k == "\x1b[A" else -1
                        elif k in ("\x1b[5~", "\x1b[6~"):
                            self.scroll += 5 if k == "\x1b[5~" else -5
                        elif k == "\x02":
                            self.toggle()
                        elif k in ("\x7f", "\b") and self.pos:
                            self.buf, self.pos = self.buf[:self.pos - 1] + self.buf[self.pos:], self.pos - 1
                        elif not k.startswith("\x1b") and (k.isprintable() or unicodedata.category(k[0]) in ("Mn", "Cf")):
                            self.buf, self.pos = self.buf[:self.pos] + k + self.buf[self.pos:], self.pos + len(k)
                if not done.is_set():
                    self.draw()
        self.since = time.time()
        thread = threading.Thread(target=tick, daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()
            self.live = {}
            self.since = 0
            self.draw()

    def matches(self):
        return [c for c in COMMANDS if c[0].startswith(self.buf)] if self.buf.startswith("/") else []

    def menu(self, n):
        items = self.matches()
        self.sel %= max(1, len(items))
        rows = []
        for i, (cmd, desc) in enumerate(items):
            on = i == self.sel
            rows.append(paint(n, (G_, "▌ "), (W_ + ";1" if on else W_, f"{cmd:<10}"),
                              (W_ if on else G_, desc), bg=238 if on else 234))
        return rows

    def box(self, n):
        room = n - 4
        start = 0
        while width(self.buf[start:self.pos]) > room - 1:
            start += 1
        text = self.buf[start:].replace("\n", "⏎") or 'Ask anything... "Fix broken tests"'
        bar = (G_, "▌ ")
        rows = [paint(n, bar, bg=234),
                paint(n, bar, (W_ if self.buf else D_, text), bg=234),
                paint(n, bar, bg=234),
                paint(n, bar, (W_ + ";1", "Build"), (D_, " · "), (W_, MODEL), (W_, f" · {EFFORT}" if EFFORT else ""), (D_, " · " + URL.split("/")[2]), bg=234),
                paint(n, bar, bg=234)]
        return rows, 2 + width(self.buf[start:self.pos])

    def home(self, W, H):
        rows = [paint(W) for _ in range(H)]
        n = min(72, W - 4)
        x = (W - n) // 2
        def put(y, *segs):
            if 0 <= y < H:
                total = sum(width(s) for _, s in segs)
                rows[y] = paint(W, ("", " " * max(0, (W - total) // 2)), *segs)
        big = W >= len(LOGO[0]) + 4 and H >= 22
        head = len(LOGO) if big else 1
        top = max(0, (H - head - 11) // 2)
        if big:
            for r, line in enumerate(LOGO):
                face = f"38;5;{(231, 255, 253, 251, 249, 240)[r]}"
                put(top + r, *((face if c == "█" else D_, c) for c in line))
        else:
            put(top, (W_ + ";1", "harness"))
        top += head + 1
        box, cx = self.box(n)
        for i, line in enumerate(box):
            y = top + i
            if y < H:
                rows[y] = paint(x) + line + paint(W - x - n)
        menu = self.menu(n)
        for i, line in enumerate(menu):
            y = top - len(menu) + i
            if y >= 0:
                rows[y] = paint(x) + line + paint(W - x - n)
        put(top + 5, (W_ + ";1", "/help"), (G_, " commands   "), (W_ + ";1", "ctrl+c"), (G_, " exit"))
        put(top + 7, (W_, "● Tip "), (G_, "/loop <check> :: <goal> repeats until the check passes"))
        rows[-1] = paint(W - len(VERSION) - 2, (D_, " " + os.getcwd())) + paint(len(VERSION) + 2, (D_, VERSION))
        return rows, top + 1, x + cx

    def chat(self, W, H):
        side = 30 if self.side and W >= 90 else 0
        n = W - side
        body = []
        frame = int(time.time() * 8)
        for index, (kind, text) in enumerate(self.log):
            live = index in self.live.values()
            if live and frame % 6 < 3:
                text += "▌"
            if kind != "out":
                body.append(paint(n))
            if kind == "user":
                body += [paint(1) + paint(n - 2, (G_, "▌ "), (W_, l), bg=234) + paint(1)
                         for l in ["", *wrap(text, n - 5), ""]]
                continue
            if kind == "think":
                lines = wrap(text, n - 4)
                if len(lines) > 6 and not live:
                    lines = lines[:6] + [f"... +{len(lines) - 6} lines"]
                body += [paint(n, (D_, " │ "), (G_ + ";3", "" if i else l[:9]), (G_, l if i else l[9:]))
                         for i, l in enumerate(lines)]
                continue
            style = {"ai": W_, "tool": W_ + ";1", "out": G_, "meta": D_, "error": W_ + ";7"}[kind]
            first, rest = {"ai": (" ● ", "   "), "tool": (" ● ", "   "), "out": ("   └ ", "     ")}.get(kind, ("   ", "   "))
            if kind == "tool" and self.since and index == len(self.log) - 1:
                first = " ● " if frame % 6 < 3 else " ○ "
            lines = wrap(markdown(text, n - len(rest) - 1) if kind == "ai" else text, n - len(rest) - 1)
            body += [paint(n, (W_ if kind != "out" else D_, rest if i else first), *segs) for i, segs in enumerate(styled(lines, style))]
        room = max(1, H - 8)
        if self.scroll > 0 and len(body) > self.rows:
            self.scroll += len(body) - self.rows
        self.rows = len(body)
        self.scroll = max(0, min(self.scroll, len(body) - room))
        end = len(body) - self.scroll
        view = body[max(0, end - room):end]
        view += [paint(n)] * (room - len(view))
        box, cx = self.box(n - 2)
        label = ((" [× hide] " if side else " [≡ info] ") if MOUSE else " ctrl+b info ") if W >= 90 else ""
        self.button = range(n - len(label), n)
        status = paint(n, (W_, f"   {'⠋⠙⠹⠸⠼⠴⠦⠧'[frame % 8]} Working… {int(time.time() - self.since)}s · ctrl+c" if self.since else ""), (D_, f"   {os.getcwd()}"))
        left = [paint(n - len(label)) + (paint(len(label), (G_, label)) if label else ""), *view, paint(n),
                *[paint(1) + b + paint(1) for b in box], status]
        menu = self.menu(n - 2)[-(len(view) + 1):]
        for i, line in enumerate(menu):
            left[len(view) + 2 - len(menu) + i] = paint(1) + line + paint(1)
        if side:
            def head(t): return (W_ + ";1", t)
            info = [None, head("Context"), (G_, f"{STATS['ctx']:,} tokens")]
            if CONTEXT:
                used = min(1, STATS["ctx"] / CONTEXT)
                info += [(G_, f"{used:.0%} used"), (W_, "█" * int(used * 26) + "·" * (26 - int(used * 26)))]
            info += [None, head("Usage"), (G_, f"Tokens in:  {STATS['in']:,}"), (G_, f"Tokens out: {STATS['out']:,}"),
                     (G_, f"Requests:   {STATS['req']:,}"), None, head("Model"), (G_, MODEL), None, head("Tools")]
            info += [(G_, t) for t in ["bash", "build_tool", "loop", *custom_tools()]]
            left = [l + paint(side, ("", "  "), info[i] if i < len(info) and info[i] else ("", ""), bg=234)
                    for i, l in enumerate(left)]
        return left, len(view) + 3, 1 + cx

    def draw(self):
        with self.lock:
            self.render()

    def render(self):
        W, H = shutil.get_terminal_size()
        rows, y, x = (self.chat if self.log else self.home)(max(W, 30), max(H, 12))
        sys.stdout.write("\033[?25l" + "".join(f"\033[{i + 1};1H{r}" for i, r in enumerate(rows[:H]))
                         + f"\033[{y + 1};{x + 1}H\033[?25h")
        sys.stdout.flush()

    def read(self):
        size = None
        while True:
            if shutil.get_terminal_size() != size:
                size = shutil.get_terminal_size()
                self.draw()
            if not select.select([self.fd], [], [], 0.3)[0]:
                continue
            data = self.decoder.decode(os.read(self.fd, 4096))
            for k in re.findall(r"\x1b\[<?[0-9;]*[~A-Za-z]|.", data, re.S):
                if k in ("\x1b[200~", "\x1b[201~"):
                    self.pasting = k == "\x1b[200~"
                    continue
                if self.pasting:
                    k = {"\r": "\n", "\t": "    "}.get(k, k)
                    if k == "\n" or k[0] != "\x1b" and (k.isprintable() or k.isspace() or unicodedata.category(k[0]) in ("Mn", "Cf")):
                        self.buf, self.pos = self.buf[:self.pos] + k + self.buf[self.pos:], self.pos + len(k)
                    continue
                items = self.matches()
                if items and k in ("\x1b[A", "\x1b[B"):
                    self.sel = (self.sel + (1 if k == "\x1b[B" else -1)) % len(items)
                elif items and (k == "\t" or k in ("\r", "\n") and items[self.sel % len(items)][0] == "/loop"):
                    self.buf = items[self.sel % len(items)][0] + " "
                    self.pos = len(self.buf)
                elif items and k == "\x1b":
                    self.buf, self.pos = "", 0
                elif k in ("\r", "\n"):
                    if items:
                        self.buf = items[self.sel % len(items)][0]
                    self.sel = 0
                    text, self.buf, self.pos = self.buf.strip(), "", 0
                    if text:
                        return text
                elif k in ("\x7f", "\b") and self.pos:
                    self.buf, self.pos = self.buf[:self.pos - 1] + self.buf[self.pos:], self.pos - 1
                elif k == "\x15":
                    self.buf, self.pos = "", 0
                elif k == "\x04" and not self.buf:
                    raise EOFError
                elif k == "\x02":
                    self.toggle()
                elif k.startswith("\x1b[<"):
                    b, x, y = map(int, k[3:-1].split(";"))
                    if b == 0 and k[-1] == "M" and y == 1 and self.log and x - 1 in self.button:
                        self.toggle()
                    elif b in (64, 65):
                        self.scroll += 3 if b == 64 else -3
                elif k in ("\x1b[A", "\x1b[B"):
                    self.scroll += 1 if k == "\x1b[A" else -1
                elif k == "\x1b[D":
                    self.pos = max(0, self.pos - 1)
                elif k == "\x1b[C":
                    self.pos = min(len(self.buf), self.pos + 1)
                elif k == "\x1b[5~":
                    self.scroll += 5
                elif k == "\x1b[6~":
                    self.scroll -= 5
                elif k.isprintable() or unicodedata.category(k[0]) in ("Mn", "Cf"):
                    self.buf, self.pos = self.buf[:self.pos] + k + self.buf[self.pos:], self.pos + len(k)
            self.draw()

def title(name, args):
    arg = args.get("command", args.get("goal", args.get("name")))
    if arg is None:
        arg = ", ".join(f"{k}={v}" for k, v in args.items())
    arg = " ".join(str(arg).split())
    return f"{name}({arg[:120]}{'…' if len(arg) > 120 else ''})"

def summary(result, secs):
    head, _, rest = result.partition("\n")
    if not head.startswith("exit "):
        head, rest = "", result
    lines = [l for l in rest.split("\n") if l.strip()]
    status = "Failed" if result.startswith("error") or head not in ("", "exit 0") else "Done"
    info = " · ".join(filter(None, [head, f"{secs:.1f}s", f"{len(lines)} line{'s' * (len(lines) != 1)}"]))
    more = [f"… +{len(lines) - 3} lines"] if len(lines) > 3 else []
    return "\n".join([f"{status} ({info})", *(l[:200] for l in lines[:3]), *more])

def live():
    return UI.working() if UI else contextlib.nullcontext()

def emit(kind, text):
    if UI:
        UI.add(kind, text)
    else:
        print(text)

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

def read_stream(r, show):
    """Assemble a chat.completions SSE stream, reporting text as it arrives."""
    text, think, calls, usage, done = "", "", {}, {}, False
    for raw in r:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            done = True
            break
        chunk = json.loads(payload)
        if chunk.get("error"):
            raise RuntimeError(f"stream: {chunk['error']}"[:500])
        usage = chunk.get("usage") or usage
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            done = done or bool(choice.get("finish_reason"))
            piece = delta.get("reasoning_content") or delta.get("reasoning")
            if isinstance(piece, str):
                think += piece
                show("think", "Thinking: " + think)
            if delta.get("content"):
                text += delta["content"]
                show("ai", text)
            for t in delta.get("tool_calls") or []:
                c = calls.setdefault(t.get("index", 0), {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                c["id"] = t.get("id") or c["id"]
                f = t.get("function") or {}
                c["function"]["name"] = f.get("name") or c["function"]["name"]
                c["function"]["arguments"] += f.get("arguments") or ""
    if not done:
        raise OSError("stream ended early")
    msg = {"role": "assistant", "content": text or None}
    if think:
        msg["reasoning_content"] = think
    if calls:
        msg["tool_calls"] = [calls[i] for i in sorted(calls)]
    return {"choices": [{"message": msg}], "usage": usage}

def llm(messages):
    system = SYSTEM.read_text().replace("{self}", str(SELF)).replace(
        "{system}", str(SYSTEM)).replace("{tools}", str(TOOLS))
    tools = CORE + [schema(t["name"], t["description"], t["parameters"].get("properties", {}),
                           t["parameters"].get("required", [])) for t in custom_tools().values()]
    body = {"model": MODEL, "tools": tools,
            "messages": [{"role": "system", "content": system}] + messages}
    if EFFORT:
        body["reasoning_effort"] = EFFORT
    if UI:
        body.update(stream=True, stream_options={"include_usage": True})
    attempt = 0
    while True:
        req = urllib.request.Request(f"{URL}/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Authorization": f"Bearer {KEY}"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                streaming = "event-stream" in r.headers.get("Content-Type", "")
                data = read_stream(r, UI.stream) if streaming else json.load(r)
            break
        except OSError as e:  # retry network errors, 429 and 5xx
            code = getattr(e, "code", 0)
            detail = e.read().decode(errors="replace")[:500] if code else str(e)
            if UI:
                UI.drop_live()
            if code == 400 and "stream_options" in body:  # provider rejects the option
                del body["stream_options"]
                continue
            if attempt == 3 or (code and code != 429 and code < 500):
                raise RuntimeError(f"HTTP {code}: {detail}" if code else f"network: {detail}")
            wait = 2 ** attempt
            if code == 429:
                asked = re.search(r'retry_after_seconds"?\s*:\s*(\d+)', detail)
                asked = asked.group(1) if asked else e.headers.get("Retry-After", "")
                wait = min(int(asked), 90) if asked.isdigit() else wait
                emit("meta", f"rate limited, retrying in {wait}s (ctrl+c to stop)")
            time.sleep(wait)
            attempt += 1
    u = data.get("usage") or {}
    STATS["req"] += 1
    STATS["ctx"] = u.get("prompt_tokens", 0)
    STATS["in"] += u.get("prompt_tokens", 0)
    STATS["out"] += u.get("completion_tokens", 0)
    return data["choices"][0]["message"]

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
        if UI:
            UI.busy = "* Working…  (ctrl+c to interrupt)"
            UI.draw()
        start, before = time.time(), STATS["out"]
        try:
            msg = llm(messages)
        finally:
            if UI:
                UI.busy = ""
        secs = time.time() - start
        messages.append({k: v for k, v in msg.items() if v is not None})
        thought = msg.get("reasoning_content") or msg.get("reasoning")
        streamed = UI.end_stream() if UI else set()
        if thought and "think" not in streamed:
            emit("think", "Thinking: " + thought)
        if msg.get("content"):
            if "ai" not in streamed:
                emit("ai", msg["content"])
            if UI and not msg.get("tool_calls"):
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
                    if UI:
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

def reload_if_changed(before, history):
    now = SELF.read_bytes()
    if now == before:
        return
    try:
        compile(now, str(SELF), "exec")
    except SyntaxError as e:
        SELF.write_bytes(before)
        emit("error", f"self-edit had a syntax error, rolled back: {e}")
        return
    SELF.with_suffix(".py.bak").write_bytes(before)
    try:  # smoke test: the new code must complete one real request
        env = {k: v for k, v in os.environ.items() if k != "MH_CHECK"}
        ok = subprocess.run([sys.executable, str(SELF), "say hello"], env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=120).returncode == 0
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        ok = False
    if not ok:
        SELF.write_bytes(before)
        emit("error", "self-edit failed the smoke test, rolled back")
        return
    SESSION.write_text(json.dumps(history))
    if UI:
        UI.close()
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
    global UI
    if not once and sys.stdin.isatty() and sys.stdout.isatty():
        UI = Screen()
        for m in history:
            if m["role"] in ("user", "assistant") and m.get("content"):
                UI.log.append(("user" if m["role"] == "user" else "ai", m["content"]))
    try:
        repl(once, history)
    finally:
        if UI:
            UI.close()

def repl(once, history):
    while True:
        before = SELF.read_bytes()
        try:
            text = once or (UI.read() if UI else input("\n> ").strip())
            if text == "/exit":
                break
            if text == "/new":
                history.clear()
                if UI:
                    UI.log.clear()
                    STATS.update({"ctx": 0, "in": 0, "out": 0, "req": 0})
                    UI.draw()
            elif text == "/side":
                if UI:
                    UI.toggle()
            elif text == "/help":
                emit("meta", "/new  clear session\n/side or ctrl+b  show/hide side panel\n/loop <check> :: <goal>\n/exit  quit\nPgUp/PgDn scroll · ctrl+u clear input")
            elif text.startswith("/loop "):
                check, sep, goal = text[6:].partition("::")
                if UI:
                    UI.add("user", text)
                with live():
                    emit("meta", loop(goal.strip(), check.strip()) if sep else "usage: /loop <check> :: <goal>")
            elif text:
                if UI:
                    UI.add("user", text)
                history.append({"role": "user", "content": text})
                with live():
                    agent(history)
        except EOFError:
            break
        except KeyboardInterrupt:
            if once or not UI or not UI.log and not UI.buf:
                break
            if UI.buf:
                UI.buf, UI.pos = "", 0
                UI.draw()
            else:
                emit("meta", "interrupted (/exit to quit)")
        except Exception as e:
            emit("error", f"error: {e}")
            if once:
                sys.exit(1)
        if once:
            break
        reload_if_changed(before, history)

if __name__ == "__main__":
    main()
