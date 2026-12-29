import codecs, contextlib, os, re, select, shutil, sys, termios, threading, time, tty, unicodedata
from .config import CONTEXT, EFFORT, HOME, MODEL, MOUSE, STATS, URL, VERSION
from .text import D_, G_, W_, markdown, paint, styled, width, wrap
from .tools import custom_tools

LOGO = """\
██╗  ██╗ █████╗ ██████╗ ███╗   ██╗███████╗███████╗███████╗
██║  ██║██╔══██╗██╔══██╗████╗  ██║██╔════╝██╔════╝██╔════╝
███████║███████║██████╔╝██╔██╗ ██║█████╗  ███████╗███████╗
██╔══██║██╔══██║██╔══██╗██║╚██╗██║██╔══╝  ╚════██║╚════██║
██║  ██║██║  ██║██║  ██║██║ ╚████║███████╗███████║███████║
╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═══╝╚══════╝╚══════╝╚══════╝""".split("\n")

COMMANDS = [("/exit", "Exit the app"), ("/help", "Help"), ("/loop", "Repeat until check passes: <check> :: <goal>"),
            ("/new", "New session"), ("/side", "Show/hide side panel")]

class Screen:
    def __init__(self):
        self.log, self.buf, self.pos, self.scroll, self.busy = [], "", 0, 0, ""
        self.side = not (HOME / "side_off").exists()
        self.button = range(0)
        self.pasting = False
        self.since, self.rows = 0, 0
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
            if kind != "out":
                body.append(paint(n))
            if kind == "user":
                body += [paint(1) + paint(n - 2, (G_, "▌ "), (W_, l), bg=234) + paint(1)
                         for l in ["", *wrap(text, n - 5), ""]]
                continue
            if kind == "think":
                lines = wrap(text, n - 4)
                if len(lines) > 6:
                    lines = lines[:6] + [f"... +{len(lines) - 6} lines"]
                body += [paint(n, (D_, " │ "), (G_ + ";3", "" if i else l[:9]), (G_, l if i else l[9:]))
                         for i, l in enumerate(lines)]
                continue
            style = {"ai": W_, "tool": W_ + ";1", "out": G_, "meta": D_, "error": W_ + ";7"}[kind]
            first, rest = {"ai": (" ● ", "   "), "tool": (" ● ", "   "), "out": ("   └ ", "     ")}.get(kind, ("   ", "   "))
            if kind == "tool" and self.since and index == len(self.log) - 1:
                first = " ● " if frame % 6 < 3 else " ○ "
            lines = wrap(markdown(text) if kind == "ai" else text, n - len(rest) - 1)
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
