"""The terminal UI."""
import codecs
import contextlib
import os
import re
import select
import shutil
import signal
import sys
import termios
import threading
import time
import tty
import unicodedata

from . import codebox, config, state, textui, toolbox


def elapsed(secs):
    minutes, secs = divmod(int(secs), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    return f"{minutes}m {secs}s" if minutes else f"{secs}s"

class Screen:
    def __init__(self):
        self.log, self.buf, self.pos, self.scroll, self.busy = [], "", 0, 0, ""
        self.side = not (config.HOME / "side_off").exists()
        self.button = range(0)
        self.pasting, self.clip = False, ""
        self.pastes = {}  # "[text#1]" -> the long text it stands for
        self.since, self.rows = 0, 0
        self.live = {}
        self.typed = {}  # log index -> characters of a live code box on screen
        self.lock = threading.RLock()
        self.sel = 0
        self.queue = []  # commands entered while the agent was busy
        self.fd = sys.stdin.fileno()
        self.old = termios.tcgetattr(self.fd)
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        tty.setcbreak(self.fd)
        sys.stdout.write("\033[?1049h\033[2J\033[?2004h" + ("\033[?1000h\033[?1006h" if config.MOUSE else ""))

    def close(self):
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)
        sys.stdout.write("\033[?1000l\033[?1006l\033[?2004l\033[0m\033[?25h\033[?1049l")
        sys.stdout.flush()

    def toggle(self):
        self.side = not self.side
        flag = config.HOME / "side_off"
        flag.unlink(missing_ok=True) if self.side else flag.touch()
        self.draw()

    def add(self, kind, text):
        with self.lock:
            self.log.append((kind, text))
            if kind == "code":
                index = len(self.log) - 1
                for i in range(0, len(text), max(4, len(text) // 60)):
                    self.typed[index] = i
                    self.live["code"] = index
                    self.draw()
                    time.sleep(0.025)
                self.live.pop("code", None)
                self.typed.pop(index, None)
            elif kind in ("ai", "tool", "out"):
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
        deadline = time.time() + 2  # let the typing reach the last line
        while time.time() < deadline:
            with self.lock:
                behind = any(k.startswith("code") and self.typed.get(i, 0) < len(self.log[i][1])
                             for k, i in self.live.items())
            if not behind:
                break
            self.draw()
            time.sleep(0.03)
        with self.lock:
            kinds, self.live, self.typed = set(self.live), {}, {}
            return kinds

    def drop_live(self):
        with self.lock:
            for i in sorted(self.live.values(), reverse=True):
                del self.log[i]
            self.live, self.typed = {}, {}

    def incoming(self):
        """One read of the keyboard. Keyboard apps "paste" by typing everything at once, with
        no paste markers, so a burst that carries on after a newline is marked as a paste here."""
        data = self.decoder.decode(os.read(self.fd, 4096))
        if self.pasting or "\x1b" in data or len(data) < 2 or (len(data) < 32 and not set("\r\n") & set(data)):
            return data
        while select.select([self.fd], [], [], 0.1)[0]:
            more = os.read(self.fd, 4096)
            if not more:
                break
            data += self.decoder.decode(more)
        if "\x1b" not in data and (re.search(r"[\r\n][\s\S]*\S", data) or len(data) > 200):
            return f"\x1b[200~{data}\x1b[201~"
        return data

    def paste(self, k):
        """Collect a bracketed paste; a long one shows in the input box as [text#N]."""
        if k == "\x1b[200~":
            self.pasting, self.clip = True, ""
            return True
        if not self.pasting:
            return False
        self.clip += {"\r": "\n", "\t": "    "}.get(k, k)
        if not self.clip.endswith("\x1b[201~"):  # the end marker can be split across reads
            return True
        self.pasting = False
        text = "".join(c for c in self.clip[:-6] if c.isspace() or unicodedata.category(c) != "Cc")
        if len(text) > 200 or text.strip().count("\n") >= 3:
            label = f"[text#{len(self.pastes) + 1}]"
            self.pastes[label] = text.strip()
            text = label
        self.buf, self.pos = self.buf[:self.pos] + text + self.buf[self.pos:], self.pos + len(text)
        return True

    def expand(self, text):
        return re.sub(r"\[text#\d+\]", lambda m: self.pastes.get(m[0], m[0]), text)

    def fold(self, text):
        for label, full in self.pastes.items():
            text = text.replace(full, label)
        return text

    def backspace(self):
        label = re.search(r"\[text#\d+\]$", self.buf[:self.pos])
        size = len(label[0]) if label and label[0] in self.pastes else min(1, self.pos)
        self.buf, self.pos = self.buf[:self.pos - size] + self.buf[self.pos:], self.pos - size

    def command(self):
        """Enter while the agent runs: show things now, hold the rest until it finishes."""
        items = self.matches()
        text = self.buf.strip()
        if items:
            text = items[self.sel % len(items)][0]
            if text == "/loop":
                self.buf, self.pos = "/loop ", 6
                return
        self.buf, self.pos, self.sel = "", 0, 0
        if text == "/exit":
            self.queue = [text]
            os.kill(os.getpid(), signal.SIGINT)
        elif text == "/side":
            self.toggle()
        elif text == "/help":
            self.add("meta", "\n".join(f"{c}  {d}" for c, d in textui.COMMANDS))
        elif text == "/skills" or text.startswith("/skills "):
            from . import skills
            self.add("meta", skills.names(text[7:].strip()))
        else:
            self.queue.append(self.expand(text))
            self.add("meta", f"queued: {text} (runs when this task finishes)")

    @contextlib.contextmanager
    def working(self):
        """Keep the screen live (spinner, scrolling, type-ahead) while the agent runs."""
        done = threading.Event()
        def tick():
            while not done.is_set():
                fast = any(k.startswith("code") for k in list(self.live))
                if select.select([self.fd], [], [], 0.05 if fast else 0.12)[0]:
                    for k in re.findall(r"\x1b\[<?[0-9;]*[~A-Za-z]|.", self.incoming(), re.S):
                        if self.paste(k):
                            continue
                        items = self.matches()
                        if items and k in ("\x1b[A", "\x1b[B"):
                            self.sel = (self.sel + (1 if k == "\x1b[B" else -1)) % len(items)
                        elif items and k == "\t":
                            self.buf = items[self.sel % len(items)][0] + " "
                            self.pos = len(self.buf)
                        elif k in ("\r", "\n") and self.buf.startswith("/"):
                            self.command()
                        elif k in ("\x1b[A", "\x1b[B"):
                            self.scroll += 1 if k == "\x1b[A" else -1
                        elif k in ("\x1b[5~", "\x1b[6~"):
                            self.scroll += 5 if k == "\x1b[5~" else -5
                        elif k == "\x02":
                            self.toggle()
                        elif k in ("\x7f", "\b"):
                            self.backspace()
                        elif not k.startswith("\x1b") and (k.isprintable() or unicodedata.category(k[0]) in ("Mn", "Cf")):
                            self.buf, self.pos = self.buf[:self.pos] + k + self.buf[self.pos:], self.pos + len(k)
                if not done.is_set():
                    self.draw()
        self.since = time.time()
        thread = threading.Thread(target=tick, daemon=True)
        thread.start()
        try:
            yield
        except KeyboardInterrupt:
            if self.queue != ["/exit"]:
                self.queue.clear()
            raise
        finally:
            done.set()
            thread.join()
            self.live, self.typed = {}, {}
            self.since = 0
            self.draw()

    def matches(self):
        return [c for c in textui.COMMANDS if c[0].startswith(self.buf)] if self.buf.startswith("/") else []

    def menu(self, n):
        items = self.matches()
        self.sel %= max(1, len(items))
        rows = []
        for i, (cmd, desc) in enumerate(items):
            on = i == self.sel
            rows.append(textui.paint(n, (textui.G_, "▌ "), (textui.W_ + ";1" if on else textui.W_, f"{cmd:<10}"),
                              (textui.W_ if on else textui.G_, desc), bg=238 if on else 234))
        return rows

    def box(self, n):
        room = n - 4
        start = 0
        while textui.width(self.buf[start:self.pos]) > room - 1:
            start += 1
        text = self.buf[start:].replace("\n", "⏎") or 'Ask anything... "Fix broken tests"'
        bar = (textui.G_, "▌ ")
        rows = [textui.paint(n, bar, bg=234),
                textui.paint(n, bar, (textui.W_ if self.buf else textui.D_, text), bg=234),
                textui.paint(n, bar, bg=234),
                textui.paint(n, bar, (textui.W_ + ";1", "Build"), (textui.D_, " · "), (textui.W_, config.MODEL), (textui.W_, f" · {config.EFFORT}" if config.EFFORT else ""), (textui.D_, " · " + config.URL.split("/")[2]), bg=234),
                textui.paint(n, bar, bg=234)]
        return rows, 2 + textui.width(self.buf[start:self.pos])

    def home(self, W, H):
        rows = [textui.paint(W) for _ in range(H)]
        n = min(72, W - 4)
        x = (W - n) // 2
        def put(y, *segs):
            if 0 <= y < H:
                total = sum(textui.width(s) for _, s in segs)
                rows[y] = textui.paint(W, ("", " " * max(0, (W - total) // 2)), *segs)
        big = W >= len(textui.LOGO[0]) + 4 and H >= 22
        head = len(textui.LOGO) if big else 1
        top = max(0, (H - head - 11) // 2)
        if big:
            for r, line in enumerate(textui.LOGO):
                face = f"38;5;{(231, 255, 253, 251, 249, 240)[r]}"
                put(top + r, *((face if c == "█" else textui.D_, c) for c in line))
        else:
            put(top, (textui.W_ + ";1", "mini"))
        top += head + 1
        box, cx = self.box(n)
        for i, line in enumerate(box):
            y = top + i
            if y < H:
                rows[y] = textui.paint(x) + line + textui.paint(W - x - n)
        menu = self.menu(n)
        for i, line in enumerate(menu):
            y = top - len(menu) + i
            if y >= 0:
                rows[y] = textui.paint(x) + line + textui.paint(W - x - n)
        put(top + 5, (textui.W_ + ";1", "/help"), (textui.G_, " commands   "), (textui.W_ + ";1", "ctrl+c"), (textui.G_, " exit"))
        put(top + 7, (textui.W_, "● Tip "), (textui.G_, "/loop <check> :: <goal> repeats until the check passes"))
        rows[-1] = textui.paint(W - len(config.VERSION) - 2, (textui.D_, " " + os.getcwd())) + textui.paint(len(config.VERSION) + 2, (textui.D_, config.VERSION))
        return rows, top + 1, x + cx

    def chat(self, W, H):
        side = 30 if self.side and W >= 90 else 0
        n = W - side - 1  # the last column is the scrollbar
        body = []
        frame = int(time.time() * 8)
        for index, (kind, text) in enumerate(self.log):
            live = index in self.live.values()
            if kind.startswith("code"):
                if live:  # ease towards what has arrived, so big chunks still type out
                    have = self.typed.get(index, 0)
                    have = min(len(text), have + max(3, (len(text) - have) // 5))
                    self.typed[index] = have
                    title_end = text.find("\n") + 1
                    text = text[:max(title_end, have)]
                body.append(textui.paint(n))
                body += codebox.render(text, n, H - 14 if live else 30, live)
                continue
            if live and frame % 6 < 3:
                text += "▌"
            if kind != "out":
                body.append(textui.paint(n))
            if kind == "user":
                text = self.fold(text)
                body += [textui.paint(1) + textui.paint(n - 2, (textui.G_, "▌ "), (textui.W_, l), bg=234) + textui.paint(1)
                         for l in ["", *textui.wrap(text, n - 5), ""]]
                continue
            if kind == "think":
                lines = textui.wrap(text, n - 4)
                if len(lines) > 6 and not live:
                    lines = lines[:6] + [f"... +{len(lines) - 6} lines"]
                body += [textui.paint(n, (textui.D_, " │ "), (textui.G_ + ";3", "" if i else l[:9]), (textui.G_, l if i else l[9:]))
                         for i, l in enumerate(lines)]
                continue
            style = {"ai": textui.W_, "tool": textui.W_ + ";1", "out": textui.G_, "meta": textui.D_, "error": "38;5;250"}[kind]
            first, rest = {"ai": (" ● ", "   "), "tool": (" ● ", "   "), "out": ("   └ ", "     ")}.get(kind, ("   ", "   "))
            if kind == "tool" and self.since and index == len(self.log) - 1:
                first = " ● " if frame % 6 < 3 else " ○ "
            lines = textui.wrap(textui.markdown(text, n - len(rest) - 1) if kind == "ai" else text, n - len(rest) - 1)
            body += [textui.paint(n, (textui.W_ if kind != "out" else textui.D_, rest if i else first), *segs) for i, segs in enumerate(textui.styled(lines, style))]
        room = max(1, H - 8)
        if self.scroll > 0 and len(body) > self.rows:
            self.scroll += len(body) - self.rows
        self.rows = len(body)
        self.scroll = max(0, min(self.scroll, len(body) - room))
        end = len(body) - self.scroll
        view = body[max(0, end - room):end]
        view += [textui.paint(n)] * (room - len(view))
        box, cx = self.box(n - 2)
        label = ((" [× hide] " if side else " [≡ info] ") if config.MOUSE else " ctrl+b info ") if W >= 90 else ""
        self.button = range(n - len(label), n)
        status = textui.paint(n, (textui.W_, f"   {'⠋⠙⠹⠸⠼⠴⠦⠧'[frame % 8]} Working… {elapsed(time.time() - self.since)} · ctrl+c" if self.since else ""), (textui.D_, f"   {os.getcwd()}"))
        left = [textui.paint(n - len(label)) + (textui.paint(len(label), (textui.G_, label)) if label else ""), *view, textui.paint(n),
                *[textui.paint(1) + b + textui.paint(1) for b in box], status]
        menu = self.menu(n - 2)[-(len(view) + 1):]
        for i, line in enumerate(menu):
            left[len(view) + 2 - len(menu) + i] = textui.paint(1) + line + textui.paint(1)
        scale = len(left) / room  # the bar runs the full height of the screen
        bar = textui.scrollbar(len(left), round(len(body) * scale), round(max(0, end - room) * scale))
        left = [row + cell for row, cell in zip(left, bar)]
        n += 1
        if side:
            def head(t): return (textui.W_ + ";1", t)
            info = [None, head("Context"), (textui.G_, f"{config.STATS['ctx']:,} tokens")]
            if config.CONTEXT:
                used = min(1, config.STATS["ctx"] / config.CONTEXT)
                info += [(textui.G_, f"{used:.0%} used"), (textui.W_, "█" * int(used * 26) + "·" * (26 - int(used * 26)))]
            info += [None, head("Usage"), (textui.G_, f"Tokens in:  {config.STATS['in']:,}"), (textui.G_, f"Tokens out: {config.STATS['out']:,}"),
                     (textui.G_, f"Requests:   {config.STATS['req']:,}"), None, head("Model"), (textui.G_, config.MODEL), None, head("Tools")]
            info += [(textui.G_, t) for t in ["bash", "build_tool", "loop", *toolbox.custom_tools()]]
            left = [l + textui.paint(side, ("", "  "), info[i] if i < len(info) and info[i] else ("", ""), bg=234)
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
        if self.queue:
            return self.queue.pop(0)
        size = None
        while True:
            if shutil.get_terminal_size() != size:
                size = shutil.get_terminal_size()
                self.draw()
            if not select.select([self.fd], [], [], 0.3)[0]:
                continue
            data = self.incoming()
            for k in re.findall(r"\x1b\[<?[0-9;]*[~A-Za-z]|.", data, re.S):
                if self.paste(k):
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
                        return self.expand(text)
                elif k in ("\x7f", "\b"):
                    self.backspace()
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
    info = " · ".join(filter(None, [head, "" if secs is None else f"{secs:.1f}s", f"{len(lines)} line{'s' * (len(lines) != 1)}"]))
    more = [f"… +{len(lines) - 3} lines"] if len(lines) > 3 else []
    return "\n".join([f"{status} ({info})", *(l[:200] for l in lines[:3]), *more])

def live():
    return state.UI.working() if state.UI else contextlib.nullcontext()

def emit(kind, text):
    if state.UI:
        state.UI.add(kind, text)
    else:
        print(text)
