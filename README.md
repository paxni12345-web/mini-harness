<p align="center"><img src="logo-clear.svg" alt="mini-harness logo" width="360"></p>

<h1 align="center">mini-harness</h1>

<p align="center">A tiny AI coding agent for your terminal that can edit itself.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3-3776AB" alt="Python 3">
  <img src="https://img.shields.io/badge/pip%20packages-none-brightgreen" alt="No pip packages needed">
</p>

<p align="center"><img src="demo.svg" alt="mh writing and running a FizzBuzz script in its chat screen" width="760"></p>

## What it does

- **Three core tools:** `bash` runs commands, `build_tool` makes new reusable tools, and `loop` repeats work until a check passes.
- **Edits itself:** the agent can change its own source, system prompt and tools.
- **Watch it code:** code appears live with line numbers, and edited files show a +/- diff.
- **Bring your own model:** works with OpenAI-compatible APIs that support tool calling.
- **Made for small screens too:** runs in a plain terminal, including Ubuntu under Termux.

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

## Working guide
`mhlib/guide.md` tells the agent how to plan, pick tools and check itself. Edit it to change that behaviour, or delete it to turn it off.

## Layout
`mh.py` starts the app; the code is in `mhlib/` (config, state, textui, screen, toolbox, model, runner, app).

Chats are saved in `~/.mh/history/`; type `/history` to resume one.
Type `/model` to switch model and thinking level.
