"""Settings from the environment and shared counters."""
import json
import os
from pathlib import Path


SELF = Path(__file__).resolve().parent.parent / "mh.py"
HOME = Path(os.environ.get("MH_HOME", Path.home() / ".mh"))
TOOLS, SYSTEM, SESSION = HOME / "tools", HOME / "system.md", HOME / "session.json"
URL = os.environ.get("MH_BASE_URL", "https://api.openai.com/v1").rstrip("/")
MODEL = os.environ.get("MH_MODEL", "")
KEY = os.environ.get("MH_API_KEY", "")
EFFORT = os.environ.get("MH_EFFORT", "")  # reasoning_effort, e.g. low, high, xhigh
BRIDGE_URL = os.environ.get("MH_BRIDGE_URL", "http://127.0.0.1:20129/v1").rstrip("/")
try:  # a saved choice wins over the environment; the free bridge is always honoured
    _saved = json.loads((HOME / "model.json").read_text())
    if (_saved["url"] in (URL, BRIDGE_URL) or "MH_BASE_URL" not in os.environ):
        URL, MODEL, EFFORT = _saved["url"], _saved["model"], _saved["effort"]
        KEY = KEY or "public"
except (OSError, ValueError, KeyError, TypeError):
    pass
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
VERSION = "1.2.1"
STATS = {"ctx": 0, "in": 0, "out": 0, "req": 0}
