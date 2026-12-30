#!/usr/bin/env python3
"""mh - a tiny self-modifying AI harness. This file is the launcher and referee:
the agent evolves mhlib/ through a tested copy, and cannot replace this file that way."""
import json
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIVE, PREV, PROBATION = ROOT / "mhlib", ROOT / ".prev", ROOT / ".probation"


def swap(src, dst):
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.bak"))


class Exam(BaseHTTPRequestHandler):
    """A fake model: asks for one bash call, then checks its result came back."""
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        results = [m["content"] for m in body["messages"] if m["role"] == "tool"]
        call = {"index": 0, "id": "1", "type": "function",
                "function": {"name": "bash", "arguments": json.dumps({"command": "echo referee-$((40+2))"})}}
        msg = {"role": "assistant", "tool_calls": [call]}
        if results:
            msg = {"role": "assistant", "content": "REFEREE-OK" if "referee-42" in results[-1] else "REFEREE-BAD"}
        if body.get("stream"):
            chunk = {"choices": [{"delta": msg, "finish_reason": "stop"}]}
            kind, data = "text/event-stream", f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
        else:
            kind, data = "application/json", json.dumps({"choices": [{"message": msg}]})
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(data.encode())

    def log_message(self, *args):
        pass


def check(code, timeout=60):
    """"" if this mhlib can start a terminal UI, run a tool, answer and exit; otherwise why not."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Exam)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as box:
        box = Path(box)
        shutil.copy(ROOT / "mh.py", box)
        swap(code, box / "mhlib")
        env = {k: v for k, v in os.environ.items() if not k.startswith("MH_") and "proxy" not in k.lower()}
        env.update(MH_HOME=str(box / "home"), MH_MODEL="referee", MH_API_KEY="none", TERM="xterm",
                   COLUMNS="100", LINES="30", MH_BASE_URL=f"http://127.0.0.1:{server.server_port}")
        main_fd, tty_fd = pty.openpty()
        proc = subprocess.Popen([sys.executable, str(box / "mh.py")], stdin=tty_fd, stdout=tty_fd,
                                stderr=tty_fd, env=env, cwd=box, start_new_session=True)
        seen, step, again, end = b"", 0, 0, time.time() + timeout
        while time.time() < end and proc.poll() is None:
            if select.select([main_fd], [], [], 0.1)[0]:
                seen = (seen + os.read(main_fd, 65536))[-200000:]
                if step == 0:
                    os.write(main_fd, b"go\r")
                    step = 1
            if step and b"REFEREE-OK" in seen and time.time() > again:
                os.write(main_fd, b"\x15/exit\r")  # repeated: it may still have been busy
                step, again = 2, time.time() + 1
        ok = step == 2 and proc.poll() == 0
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        os.close(main_fd)
        os.close(tty_fd)
    server.shutdown()
    server.server_close()
    tail = seen.decode("utf-8", "replace")[-600:]
    return "" if ok else f"failed the exam (reached step {step} of 2). Last output:\n{tail}"


if __name__ == "__main__":
    try:
        from mhlib.app import main
        main(check, swap)
    except Exception as e:
        if not (PROBATION.exists() and PREV.exists()):
            raise
        print(f"new version crashed ({type(e).__name__}: {e}); going back to the previous one", file=sys.stderr)
        swap(PREV, LIVE)
        PROBATION.unlink()
        args = sys.argv[1:] or ["--resume"]
        os.execv(sys.executable, [sys.executable, str(ROOT / "mh.py"), *args])
