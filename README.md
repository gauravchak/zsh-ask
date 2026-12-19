# zsh-ask

Lightweight, pure-stdlib terminal intelligence for Zsh. Talk to your local (or LAN-hosted) OpenAI-compatible LLM directly from your shell prompt using `#`, `#c`, `#!`, and `#a` — with streaming responses, optional shared tools, strictly read-only local inspection, and zero third-party Python dependencies.

Works out of the box with [`m5-family-ai`](https://github.com/gauravchak/m5-family-ai) (Brain Gateway on `:8001` + shared tools harness on `:8090`), as well as any OpenAI-compatible `/v1/chat/completions` endpoint (oMLX, Ollama, vLLM, LM Studio, llama.cpp, etc.).

## Quick Start: Prompt Prefixes

| Prefix | Mode | What it does |
| :--- | :--- | :--- |
| `# <query>` | **Ask** | Streams a terse answer straight to your terminal (with tool calling for web search, weather, markets, stack health, and read-only shell inspection). |
| `#c <query>` | **Continue** | Continues the previous `#` conversation (keeps the last 6 turns in `~/.cache/zsh-ask/last_session.json`). |
| `#! <intent>` | **Command gen** | Generates a single executable `zsh` command and loads it into your prompt buffer so you can review/edit before pressing Enter (**never blind-executes**). |
| `#a <query>` | **Agent** | Hands off a heavier or multi-step task to your configured CLI agent (`agy`, `claude` / `claude-local`, or `opencode`). |

> **Multi-line pastes are safe:** Only single-line inputs are intercepted. Pasting a multi-line script with `#` comments passes through to Zsh normally.

### Onboarding Examples

Try these right after reloading your shell (`exec zsh`):

```zsh
# --- 1. Fast Q&A (#) ---
# what is the weather right now?
# who won the last australian open
# how is NVDA doing today?
# what is using the most disk space in my home dir?
# check local stack status

# --- 2. Multi-turn follow-up (#c) ---
# compare Python asyncio vs threading for I/O-bound HTTP requests
#c show a 10-line asyncio example using TaskGroup
#c now add a semaphore limiting concurrency to 5

# --- 3. Generate a command without blind-executing (#!) ---
#! find the 10 largest files under the current directory
# -> loads: find . -type f -exec du -h {} + | sort -rh | head -n 10
#    Review/edit it in your prompt, then press Enter to run (or Ctrl-C to cancel).

#! show which process is listening on port 8001
#! squash the last 3 git commits interactively

# --- 4. Delegate to a full coding agent (#a) ---
#a summarize the git diff in this repo and suggest edge-case tests
#a inspect why test_ask.py failed and propose a minimal fix
```

All modes are also available as regular shell functions (`ask`, `ask-c`, `ask-cmd`, `ask-check`, `ask-agent`) if you prefer not to use `#` prefixes or want to call them in pipelines.

---

## Prerequisites

- **Zsh** (macOS default shell, or Linux with `zsh`)
- **Python 3.9+** (pure standard library — no `pip install` or virtualenv required)
- An **OpenAI-compatible endpoint** serving `/v1/chat/completions` (defaults to `http://127.0.0.1:8001/v1`)
- *(Optional)* A `:8090` harness exposing `POST /api/v1/call` for `web_search`, `fetch_url`, `get_weather`, `get_market_snapshot`, `get_ticker_quote`, and `get_fred_macro` (if `:8090` is unavailable, `get_weather` falls back directly to Open-Meteo and `run_readonly_cmd` / `local_stack_status` still work locally)

---

## Installation

### 1. Clone the repository

```zsh
mkdir -p ~/code
git clone https://github.com/gauravchak/zsh-ask.git ~/code/zsh-ask
chmod +x ~/code/zsh-ask/ask.py
```

### 2. Wire into Zsh

#### Option A: With Oh My Zsh

Symlink the repo into your Oh My Zsh custom plugins directory:

```zsh
ln -sfn ~/code/zsh-ask "${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/ask"
```

Add `ask` to the `plugins=(...)` list in `~/.zshrc` (preserving your existing plugins):

```zsh
plugins=(git ask)
```

#### Option B: Plain Zsh (without Oh My Zsh)

Append this line to `~/.zshrc`:

```zsh
source ~/code/zsh-ask/ask.plugin.zsh
```

### 3. Configure your endpoint & credentials

Add any overrides you need to `~/.zshrc`:

#### Local server (same machine, default `:8001`)

If your gateway runs locally on `http://127.0.0.1:8001/v1`, you only need your API key (either in `~/.omlx/api_key` with `chmod 600` or exported as `ASK_API_KEY`):

```zsh
export ASK_MODEL="swift-qwen4-35b-a3b-oq4e"   # or your loaded model ID
export ASK_LOCATION="San Francisco, CA"       # default weather city
```

#### Thin client (e.g., laptop pointing at a home Mac mini / LAN server)

No local servers or LaunchAgents needed on the laptop — just point `ASK_GATEWAY_URL` at your server:

```zsh
export ASK_GATEWAY_URL="http://your-server.local:8001/v1"
# Optional: only needed if mDNS (.local) doesn't resolve on your network:
# export ASK_GATEWAY_URL="http://192.168.1.50:8001/v1"
# export ASK_HARNESS_URL="http://192.168.1.50:8090"
export ASK_USER_ID="your-name"
export ASK_LOCATION="Your City, ST"
```

#### Ollama / LM Studio / generic OpenAI-compatible server

```zsh
# Example: local Ollama
export ASK_GATEWAY_URL="http://127.0.0.1:11434/v1"
export ASK_MODEL="qwen2.5:14b"
```

### 4. Reload your shell

```zsh
exec zsh
```

---

## Configuration Reference

| Environment Variable | Default | Description |
| :--- | :--- | :--- |
| `ASK_GATEWAY_URL` | `http://127.0.0.1:8001/v1` | OpenAI-compatible base URL (used for `/chat/completions`, `/models`, and health checks). |
| `ASK_HARNESS_URL` | `http://<gateway-host>:8090` | Optional override for the shared tools REST endpoint (`POST /api/v1/call`). |
| `ASK_MODEL` | `swift-qwen4-35b-a3b-oq4e` | Model ID sent in chat completion requests. |
| `ASK_API_KEY` | Reads `OMLX_API_KEY`, `PERSONAL_BRAIN_API_KEY`, or `~/.omlx/api_key` | Bearer token for gateway and harness requests (leave unset if your endpoint requires no auth). |
| `ASK_USER_ID` | `$USER` | Sent via `X-User-Id` header for per-user memory isolation. |
| `ASK_LOCATION` | `San Francisco, CA` | Default city for `get_weather`. |
| `ASK_AGENT` | `agy` | Backend for `#a`: `agy`, `claude` (uses `claude-local` if defined), or `opencode`. |
| `ASK_AGENT_CMD` | *(unset)* | Custom command prefix for `#a` (overrides `ASK_AGENT`). |
| `ASK_PYTHON` | `python3` | Explicit Python 3.9+ executable path. |
| `ASK_SHOW_THINKING` | `0` | Set to `1` to stream `reasoning_content` to stderr in dim text. |
| `ASK_CACHE_DIR` | `~/.cache/zsh-ask` | Directory where `last_session.json` (mode `0600`) is stored for `#c`. |

---

## Safety & Design Notes

- **Strictly read-only local tool execution**: `run_readonly_cmd` executes with `shell=False` against an explicit read-only binary allowlist (`ls`, `pwd`, `df`, `ps`, `lsof`, `cat`, `head`, `tail`, `rg`, `grep`, `find`, `git`, etc.), blocks all shell metacharacters (`|`, `;`, `&&`, `||`, `>`, `<`, `` ` ``, `$(`), restricts `git` to read-only subcommands (`status`, `log`, `diff`, `branch`, `show`, `rev-parse`, `remote`, `tag`, `describe`), and forbids destructive `find` flags (`-delete`, `-exec`, `-ok`).
- **No blind command execution**: `#!` only populates Zsh's `BUFFER` — you always see and confirm the command before it runs.
- **ZLE prompt redraw**: `ask.plugin.zsh` deliberately calls `zle -I` *without* `zle reset-prompt` or `zle redisplay` afterward so Zsh does not emit `\e[A\e[J` and erase streamed answers.

---

## Verification & Testing

```zsh
# 1. Verify Zsh plugin syntax
zsh -n ~/code/zsh-ask/ask.plugin.zsh

# 2. Run unit tests (offline, stdlib only)
python3 -m unittest discover -s ~/code/zsh-ask -p 'test_*.py' -v

# 3. Check gateway reachability, API key detection, and loaded models
ask-check
# (or: python3 ~/code/zsh-ask/ask.py --self-check)
```
