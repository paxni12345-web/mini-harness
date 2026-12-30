"""The chat completions client."""
import json
import re
import time
import urllib.request

from . import config, plugins, screen, state, toolbox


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

def countdown(seconds):
    """Wait out a rate limit, counting the seconds down."""
    if not state.UI:
        screen.emit("meta", f"rate limited, retrying in {seconds}s")
        return time.sleep(seconds)
    end = time.time() + seconds
    try:
        while (left := end - time.time()) > 0:
            state.UI.stream("meta", f"rate limited, retrying in {int(left + 0.999)}s (ctrl+c to stop)")
            time.sleep(min(0.1, left))
    finally:
        state.UI.drop_live()

def llm(messages):
    system = config.SYSTEM.read_text().replace("{self}", f"{config.SELF} (modules in {config.SELF.parent / 'mhlib'}/)").replace(
        "{system}", str(config.SYSTEM)).replace("{tools}", str(config.TOOLS))
    guide = config.SELF.parent / "mhlib" / "guide.md"
    if guide.exists():
        system += f"\nBefore multi-step work, read {guide} and follow it."
    plugins.load()
    system += "\nNever edit mh.py or mhlib/ in place: such changes are undone."
    if config.SELF_EDIT:
        system += (f"\nTo change your own source, edit the copy in {config.STAGE}. After the turn it is tested; "
                   "it replaces you only if it passes.")
    system += (f"\nTo add tools or /commands, write a .py file in {config.PLUGINS}; it loads by itself. It may define "
               "tools = {name: (description, {param: json_schema}, function(args_dict))} and "
               "commands = {'/name': (description, function(argument_string))}. Functions return a string.")
    if plugins.ERRORS:
        system += f"\nBroken plugins, fix them: {plugins.ERRORS}"
    custom = toolbox.custom_tools()
    tools = toolbox.CORE + [toolbox.schema(t["name"], t["description"], t["parameters"].get("properties", {}),
                           t["parameters"].get("required", [])) for t in custom.values()]
    tools += [toolbox.schema(name, desc, props, []) for name, (desc, props, _) in plugins.TOOLS.items()
              if name not in custom]
    body = {"model": config.MODEL, "tools": tools,
            "messages": [{"role": "system", "content": system}] + messages}
    if config.EFFORT:
        body["reasoning_effort"] = config.EFFORT
    if state.UI:
        body.update(stream=True, stream_options={"include_usage": True})
    attempt = 0
    while True:
        req = urllib.request.Request(f"{config.URL}/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Authorization": f"Bearer {config.KEY}"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                streaming = "event-stream" in r.headers.get("Content-Type", "")
                data = read_stream(r, state.UI.stream) if streaming else json.load(r)
            break
        except OSError as e:  # retry network errors, 429 and 5xx
            code = getattr(e, "code", 0)
            detail = e.read().decode(errors="replace")[:500] if code else str(e)
            if state.UI:
                state.UI.drop_live()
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
                countdown(wait)
                attempt += 1
                continue
            time.sleep(wait)
            attempt += 1
    u = data.get("usage") or {}
    config.STATS["req"] += 1
    config.STATS["ctx"] = u.get("prompt_tokens", 0)
    config.STATS["in"] += u.get("prompt_tokens", 0)
    config.STATS["out"] += u.get("completion_tokens", 0)
    return data["choices"][0]["message"]
