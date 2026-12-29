import json, time, urllib.request
from .config import EFFORT, KEY, MODEL, SELF, STATS, SYSTEM, TOOLS, URL
from .tools import CORE, custom_tools, schema

def llm(messages):
    system = SYSTEM.read_text().replace("{self}", str(SELF)).replace(
        "{system}", str(SYSTEM)).replace("{tools}", str(TOOLS))
    tools = CORE + [schema(t["name"], t["description"], t["parameters"].get("properties", {}),
                           t["parameters"].get("required", [])) for t in custom_tools().values()]
    body = {"model": MODEL, "tools": tools,
            "messages": [{"role": "system", "content": system}] + messages}
    if EFFORT:
        body["reasoning_effort"] = EFFORT
    req = urllib.request.Request(f"{URL}/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json",
                                  "Authorization": f"Bearer {KEY}"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                data = json.load(r)
            break
        except OSError as e:  # retry network errors, 429 and 5xx
            code = getattr(e, "code", 0)
            if attempt == 3 or (code and code != 429 and code < 500):
                detail = e.read().decode(errors="replace")[:500] if code else e
                raise RuntimeError(f"HTTP {code}: {detail}" if code else f"network: {detail}")
            time.sleep(2 ** attempt)
    u = data.get("usage") or {}
    STATS["req"] += 1
    STATS["ctx"] = u.get("prompt_tokens", 0)
    STATS["in"] += u.get("prompt_tokens", 0)
    STATS["out"] += u.get("completion_tokens", 0)
    return data["choices"][0]["message"]
