# zsh-ask: progressive terminal intelligence plugin for Oh My Zsh or plain zsh.
#
# Always on (works out of the box with no LLM server):
#   #a <query>   Heavy/agentic turn via ASK_AGENT (auto-detects agy, claude, or opencode)
#
# Unlocked automatically once ASK_GATEWAY_URL is set in ~/.zshrc (local AI or OpenAI-compatible API):
#   # <query>    Fast streaming Q&A (memory + optional :8090 tools + read-only cmds)
#   #c <query>   Continue the last short # conversation
#   #! <intent>  Generate a single zsh command and load it into the prompt (never blind-exec)
#
# Single-line only — pasted multi-line commented blocks always pass through untouched.

typeset -g _ZSH_ASK_DIR="${${(%):-%x}:A:h}"

_zsh_ask_python() {
  if [[ -n "${ASK_PYTHON:-}" && -x "${ASK_PYTHON}" ]]; then
    print -r -- "${ASK_PYTHON}"
  else
    print -r -- python3
  fi
}

ask() {
  "$(_zsh_ask_python)" "${_ZSH_ASK_DIR}/ask.py" --mode ask -- "$*"
}

ask-c() {
  "$(_zsh_ask_python)" "${_ZSH_ASK_DIR}/ask.py" --mode ask --continue -- "$*"
}

ask-cmd() {
  "$(_zsh_ask_python)" "${_ZSH_ASK_DIR}/ask.py" --mode cmd -- "$*"
}

ask-check() {
  "$(_zsh_ask_python)" "${_ZSH_ASK_DIR}/ask.py" --self-check
}

_zsh_ask_llm_enabled() {
  [[ -n "${ASK_GATEWAY_URL:-}" ]]
}

_zsh_ask_resolve_agent() {
  if [[ -n "${ASK_AGENT:-}" ]]; then
    print -r -- "${ASK_AGENT}"
    return 0
  fi
  if (( $+commands[agy] )); then
    print -r -- agy
  elif (( $+functions[claude-local] || $+commands[claude] )); then
    print -r -- claude
  elif (( $+commands[opencode] )); then
    print -r -- opencode
  else
    return 1
  fi
}

ask-agent() {
  local query="$*"
  if [[ -n "${ASK_AGENT_CMD:-}" ]]; then
    local -a custom_cmd
    custom_cmd=("${(z)ASK_AGENT_CMD}")
    "${custom_cmd[@]}" "$query"
    return $?
  fi
  local agent
  if ! agent="$(_zsh_ask_resolve_agent)"; then
    print -u2 -- "[ask-agent] no supported CLI agent found (install agy, claude, or opencode, or set ASK_AGENT_CMD)"
    return 127
  fi
  case "$agent" in
    agy)
      agy -p "$query"
      ;;
    claude)
      if (( $+functions[claude-local] )); then
        claude-local -p "$query"
      else
        claude -p "$query"
      fi
      ;;
    opencode)
      opencode run "$query"
      ;;
    *)
      print -u2 -- "[ask-agent] unknown ASK_AGENT=${agent} (expected agy, claude, or opencode)"
      return 2
      ;;
  esac
}

# Only bind ZLE widget in interactive shells with a line editor.
if [[ -o interactive ]]; then
  if (( $+widgets[accept-line] )) && (( ! $+widgets[_zsh_ask_orig_accept_line] )); then
    zle -A accept-line _zsh_ask_orig_accept_line
  fi

  _zsh_ask_fallthrough() {
    if (( $+widgets[_zsh_ask_orig_accept_line] )); then
      zle _zsh_ask_orig_accept_line
    else
      zle .accept-line
    fi
  }

  _zsh_ask_accept_line() {
    # Never intercept multi-line pastes (e.g. commented shell snippets).
    if [[ "$BUFFER" == *$'\n'* ]]; then
      _zsh_ask_fallthrough
      return $?
    fi

    # Agent mode (#a <q>) is always enabled (no LLM server required).
    if [[ "$BUFFER" =~ '^[[:space:]]*#a[[:space:]]+(.+)$' ]]; then
      local orig="$BUFFER"
      local query="${match[1]}"
      print -s -- "$orig"
      zle -I
      ask-agent "$query"
      BUFFER=""
      CURSOR=0
      return 0
    fi

    # Fast LLM modes (#, #c, #!) activate only when ASK_GATEWAY_URL is configured.
    if _zsh_ask_llm_enabled; then
      # Command generation mode: #! <intent> -> load generated command into prompt.
      if [[ "$BUFFER" =~ '^[[:space:]]*#![[:space:]]+(.+)$' ]]; then
        local orig="$BUFFER"
        local intent="${match[1]}"
        print -s -- "$orig"
        zle -I
        local py cmd
        py="$(_zsh_ask_python)"
        cmd="$("$py" "${_ZSH_ASK_DIR}/ask.py" --mode cmd -- "$intent")"
        if [[ $? -eq 0 && -n "$cmd" ]]; then
          BUFFER="$cmd"
          CURSOR=${#BUFFER}
          return 0
        fi
        BUFFER="$orig"
        CURSOR=${#BUFFER}
        return 1
      fi

      # Chat / continue modes: # <q>, #c <q>
      if [[ "$BUFFER" =~ '^[[:space:]]*#(c?)[[:space:]]+(.+)$' ]]; then
        local orig="$BUFFER"
        local mode="${match[1]}"
        local query="${match[2]}"
        print -s -- "$orig"
        zle -I
        case "$mode" in
          c) ask-c "$query" ;;
          *) ask "$query" ;;
        esac
        BUFFER=""
        CURSOR=0
        return 0
      fi
    fi

    _zsh_ask_fallthrough
  }

  zle -N accept-line _zsh_ask_accept_line
fi
