# mini-harness (`mh`)

A tiny AI harness with three tools: `bash`, `build_tool`, `loop`. The AI extends itself with tools and plugins; changes to the core must pass a test first.

## Install
```bash
curl -fsSL https://raw.githubusercontent.com/paxni12345-web/mini-harness/main/install.sh | bash
```

## Run
```bash
export MH_API_KEY=...          # any OpenAI-compatible API with tool calling
export MH_MODEL=...            # model id from your provider
export MH_BASE_URL=https://api.openai.com/v1   # optional
mh
```

## Warning
Commands run **without confirmation**, with your user's permissions. Run it in a container or VM, not on a machine with important data.

Set `MH_EFFORT=xhigh` (or another level your model supports) to send `reasoning_effort`.

Set `MH_CHECK='<bash command>'` to stop the agent finishing until the command exits 0 (up to 3 retries).

Set `MH_CONTEXT=128000` (your model context size) to show the context usage bar.

## Layers
- **Core** (`mh.py`, `mhlib/`): never edited in place. The agent edits a copy of `mhlib/` in `~/.mh/next`.
  After the turn, `mh.py` runs that copy against a fake model in a temporary folder (start the UI, run a tool,
  answer, exit). Pass: it takes over, and rolls back if it crashes within 3 turns. Fail: it is discarded.
  `MH_SELF_EDIT=0` turns this off.
- **Add-ons** (`~/.mh/tools`, `~/.mh/plugins`): the agent's own space. A plugin that fails is skipped and mh keeps running.

```python
# ~/.mh/plugins/hello.py
tools = {"shout": ("Upper-case a text.", {"text": {"type": "string"}}, lambda a: a["text"].upper())}
commands = {"/hello": ("Say hello", lambda arg: f"hello {arg}")}
```

This stops mistakes, not attacks. The test copy is not a security sandbox, plugins run inside mh (they can read the API key, and one that loops forever
hangs it), and `bash` can still write anywhere your user can.

## Working guide
`mhlib/guide.md` tells the agent how to plan, pick tools and check itself. Edit it to change that behaviour, or delete it to turn it off.

## Layout
`mh.py` starts the app; the code is in `mhlib/` (config, state, textui, screen, toolbox, plugins, model, runner, app).
