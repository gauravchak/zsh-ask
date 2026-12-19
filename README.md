# zsh-ask

Progressive, pure-stdlib terminal intelligence for Zsh. Start on **Day 1** with `#a` using whatever CLI coding agent you already have (`agy`, `claude`, or `opencode`) — **no local AI server required**. Whenever you're ready for sub-second inline answers and command generation, uncomment `ASK_GATEWAY_URL` in `~/.zshrc` (local Ollama / LM Studio / [`m5-family-ai`](https://github.com/gauravchak/m5-family-ai), or any cloud OpenAI-compatible API) to automatically unlock `#`, `#c`, and `#!`.

Zero third-party Python dependencies (Python 3.9+ stdlib only).

---

## How the Progressive Setup Works

| Stage | What you need | Prefixes unlocked |
| :--- | :--- | :--- |
| **1. Out of the box** *(default)* | Just Zsh + any CLI agent (`agy`, `claude`, or `opencode`) | **`#a`** — delegate tasks to your CLI agent from the prompt. `#`, `#c`, `#!` stay **off** so normal `#` comments pass through untouched. |
| **2. Unlock fast inline AI** | Uncomment `ASK_GATEWAY_URL` in `~/.zshrc` (local AI or cloud OpenAI-compatible API) | **`#`** (streaming Q&A), **`#c`** (multi-turn follow-up), and **`#!`** (generate a zsh command into your prompt — never blind-executes). |
| **3. Optional tools harness** | Point `ASK_GATEWAY_URL` at an [`m5-family-ai`](https://github.com/gauravchak/m5-family-ai) server (`:8001` + `:8090`) | Adds live `web_search`, `fetch_url`, `get_weather`, `get_market_snapshot`, `get_ticker_quote`, and `get_fred_macro` on top of built-in read-only shell inspection and Open-Meteo weather fallback. |

> **Multi-line pastes are always safe:** Only single-line inputs are intercepted. Pasting a multi-line script with `#` comments passes straight through to Zsh.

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

```zsh
ln -sfn ~/code/zsh-ask "${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/ask"
```

Add `ask` to `plugins=(...)` in `~/.zshrc` (preserving your existing plugins):

```zsh
plugins=(git ask)
```

#### Option B: Plain Zsh (without Oh My Zsh)

Append this line to `~/.zshrc`:

```zsh
source ~/code/zsh-ask/ask.plugin.zsh
```

### 3. Reload your shell — Stage 1 (`#a`) is live immediately

```zsh
exec zsh
```

Try it right away (auto-detects `agy`, `claude` / `claude-local`, or `opencode` — or pin one with `export ASK_AGENT=claude`):

```zsh
#a summarize the git diff in this repo and flag any edge cases
```

---

## Stage 2: Unlock `#`, `#c`, and `#!` (Optional)

`#`, `#c`, and `#!` are **off by default** so users without an LLM endpoint never hit connection errors. To enable them, add **one** of the blocks below to `~/.zshrc` and run `exec zsh`:

```zsh
# --- Option 1: Local Ollama ---
# export ASK_GATEWAY_URL="http://127.0.0.1:11434/v1"
# export ASK_MODEL="qwen2.5:14b"

# --- Option 2: Local LM Studio ---
# export ASK_GATEWAY_URL="http://127.0.0.1:1234/v1"
# export ASK_MODEL="your-loaded-model"

# --- Option 3: Local or LAN m5-family-ai (oMLX :8000 / Brain Gateway :8001 / Harness :8090) ---
# export ASK_GATEWAY_URL="http://127.0.0.1:8001/v1"          # same machine
# export ASK_GATEWAY_URL="http://your-server.local:8001/v1"  # thin client on LAN
# export ASK_MODEL="swift-qwen4-35b-a3b-oq4e"
# export ASK_USER_ID="your-name"
# export ASK_LOCATION="San Francisco, CA"
# (Reads bearer token from ~/.omlx/api_key automatically, or set ASK_API_KEY)

# --- Option 4: Cloud OpenAI-compatible API (OpenAI, OpenRouter, Groq, etc.) ---
# export ASK_GATEWAY_URL="https://api.openai.com/v1"
# export ASK_MODEL="gpt-4o-mini"
# export ASK_API_KEY="sk-..."
```

> **Tip for LAN thin clients:** If mDNS (`.local`) doesn't resolve on your network, point `ASK_GATEWAY_URL` (and optionally `ASK_HARNESS_URL`) directly at your server's LAN IP (e.g., `http://192.168.1.50:8001/v1`).

---

## Onboarding Examples (`#a`, `#`, `#c`, `#!`)

### `#a` — Agent Mode *(enabled out of the box)*

Hands off heavier, multi-step, or repo-aware work to `agy`, `claude` (`claude-local`), or `opencode`:

```zsh
#a review the git diff in this repo and suggest edge-case tests
#a inspect why the test suite failed and propose a minimal fix
#a explain how authentication is wired in this codebase
```

### `#` — Fast Streaming Q&A *(enabled once `ASK_GATEWAY_URL` is set)*

Terse, streaming answers with tool calling (read-only local inspection, weather, plus live web/market tools when backed by `:8090`):

```zsh
# what is the weather right now?
# who won the last australian open
# how is NVDA doing today?
# what is using the most disk space in this directory?
# check local stack status
```

### `#c` — Continue Last Conversation *(enabled once `ASK_GATEWAY_URL` is set)*

Multi-turn follow-ups using the last 6 turns saved in `~/.cache/zsh-ask/last_session.json`:

```zsh
# compare Python asyncio vs threading for I/O-bound HTTP requests
#c show a 10-line asyncio example using TaskGroup
#c now add a semaphore limiting concurrency to 5
```

### `#!` — Command Generator *(enabled once `ASK_GATEWAY_URL` is set)*

Turns plain English into a single executable `zsh` command and **loads it into your prompt buffer** — never blind-executes:

```zsh
#! find the 10 largest files under the current directory
# -> loads: find . -type f -exec du -h {} + | sort -rh | head -n 10
#    Review or edit in place, then press Enter to run (or Ctrl-C to cancel).

#! show which process is listening on port 8001
#! squash the last 3 git commits interactively
```

All modes are also available as standard shell functions (`ask-agent`, `ask`, `ask-c`, `ask-cmd`, `ask-check`).

---

## Configuration Reference

| Environment Variable | Default | Description |
| :--- | :--- | :--- |
| `ASK_AGENT` | Auto-detect (`agy` → `claude` → `opencode`) | CLI agent backend for `#a`. |
| `ASK_AGENT_CMD` | *(unset)* | Custom command prefix for `#a` (overrides `ASK_AGENT`). |
| `ASK_GATEWAY_URL` | *(unset; gates `#`, `#c`, `#!`)* | OpenAI-compatible base URL. Setting this enables `#`, `#c`, and `#!` in the prompt. |
| `ASK_HARNESS_URL` | `http://<gateway-host>:8090` | Optional override for the shared tools REST endpoint (`POST /api/v1/call`). |
| `ASK_MODEL` | `swift-qwen4-35b-a3b-oq4e` | Model ID sent to `/chat/completions`. |
| `ASK_API_KEY` | Reads `OMLX_API_KEY`, `PERSONAL_BRAIN_API_KEY`, or `~/.omlx/api_key` | Bearer token for gateway/harness requests (leave unset if not required). |
| `ASK_USER_ID` | `$USER` | Sent via `X-User-Id` header for per-user memory isolation. |
| `ASK_LOCATION` | `San Francisco, CA` | Default city for `get_weather`. |
| `ASK_PYTHON` | `python3` | Explicit Python 3.9+ executable path. |
| `ASK_SHOW_THINKING` | `0` | Set to `1` to stream `reasoning_content` to stderr in dim text. |
| `ASK_CACHE_DIR` | `~/.cache/zsh-ask` | Directory where `last_session.json` (mode `0600`) is stored for `#c`. |

---

## Safety & Design Notes

- **Non-intrusive by default**: Without `ASK_GATEWAY_URL`, only `#a` intercepts the prompt — `#`, `#c`, and `#!` pass through untouched.
- **Strictly read-only local tool execution**: `run_readonly_cmd` runs with `shell=False` against an explicit read-only binary allowlist (`ls`, `pwd`, `df`, `ps`, `lsof`, `cat`, `head`, `tail`, `rg`, `grep`, `find`, `git`, etc.), blocks all shell metacharacters (`|`, `;`, `&&`, `||`, `>`, `<`, `` ` ``, `$(`), restricts `git` to read-only subcommands, and forbids destructive `find` flags (`-delete`, `-exec`, `-ok`).
- **No blind command execution**: `#!` only populates Zsh's `BUFFER` — you always review and confirm before running.
- **ZLE prompt redraw**: `ask.plugin.zsh` deliberately calls `zle -I` *without* `zle reset-prompt` or `zle redisplay` afterward so Zsh does not emit `\e[A\e[J` and erase streamed output.

---

## Verification & Testing

```zsh
# 1. Verify Zsh plugin syntax
zsh -n ~/code/zsh-ask/ask.plugin.zsh

# 2. Run offline unit tests (stdlib only)
python3 -m unittest discover -s ~/code/zsh-ask -p 'test_*.py' -v

# 3. Check whether #, #c, #! are enabled, plus gateway reachability & loaded models
ask-check
```
