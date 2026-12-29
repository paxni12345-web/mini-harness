import json, os, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
def tc(i, n, a): return {"role": "assistant", "content": None, "tool_calls": [{"id": i, "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}]}
d = tempfile.mkdtemp()
replies = [tc("1", "build_tool", {"name": "hi", "description": "d", "parameters": {"type": "object", "properties": {}}, "code": "#!/bin/sh\necho hello-from-tool"}),
           tc("2", "hi", {}),
           tc("3", "loop", {"goal": "make file", "check": f"test -f {d}/ok"}),
           tc("4", "bash", {"command": f"touch {d}/ok; echo key=$MH_API_KEY"}),
           {"role": "assistant", "content": "sub done"},
           {"role": "assistant", "content": "ALL DONE"}]
seen = []
class H(BaseHTTPRequestHandler):
    def do_POST(s):
        seen.append(json.loads(s.rfile.read(int(s.headers["Content-Length"]))))
        s.send_response(200); s.end_headers()
        s.wfile.write(json.dumps({"choices": [{"message": replies.pop(0)}]}).encode())
    def log_message(*a): pass
srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
env = dict(os.environ, MH_HOME=d, MH_MODEL="mock", MH_API_KEY="secret", MH_BASE_URL=f"http://127.0.0.1:{srv.server_port}")
out = subprocess.run([sys.executable, "mh.py", "go"], env=env, capture_output=True, text=True, timeout=60).stdout
dump = json.dumps(seen)
assert "ALL DONE" in out and "check passed after 1" in dump and "hello-from-tool" in dump and "key=secret" not in dump, out
print("OK")
