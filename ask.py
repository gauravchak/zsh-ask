#!/usr/bin/env python3
"""Lightweight OpenAI-compatible terminal assistant for zsh-ask.

Pure stdlib, Python 3.9+ compatible (runs under ASK_PYTHON or system python3).
Talks to an OpenAI-compatible chat completions endpoint (default: local Brain
Gateway on :8001) with streaming SSE and a client-side tool loop (shared :8090
tools with Open-Meteo weather fallback, strictly read-only shell commands, and
local stack health probe).
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import platform
import shlex
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

DEFAULT_MODEL = os.environ.get("ASK_MODEL", "swift-qwen4-35b-a3b-oq4e")
DEFAULT_USER_ID = os.environ.get("ASK_USER_ID") or os.environ.get("USER") or "default"
DEFAULT_LOCATION = os.environ.get("ASK_LOCATION", "San Francisco, CA")
DEFAULT_COORDS = (37.7749, -122.4194)
MAX_TOOL_ROUNDS = 4
MAX_TOOL_OUTPUT_BYTES = 4096
MAX_SESSION_TURNS = 6
CACHE_DIR = pathlib.Path(os.environ.get("ASK_CACHE_DIR", str(pathlib.Path.home() / ".cache" / "zsh-ask")))
SESSION_FILE = CACHE_DIR / "last_session.json"

READONLY_BINARIES = frozenset(
    {
        "ls",
        "pwd",
        "date",
        "uptime",
        "df",
        "vm_stat",
        "hostname",
        "whoami",
        "uname",
        "which",
        "sw_vers",
        "sysctl",
        "ps",
        "lsof",
        "cat",
        "head",
        "tail",
        "wc",
        "grep",
        "rg",
        "find",
        "git",
        "stat",
        "du",
    }
)
READONLY_GIT_SUBCOMMANDS = frozenset(
    {"status", "log", "diff", "branch", "show", "rev-parse", "remote", "tag", "describe"}
)
FORBIDDEN_SHELL_CHARS = ("|", ";", "&&", "||", ">", "<", "`", "$(", "\n", "\r")
FORBIDDEN_FIND_FLAGS = frozenset({"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf"})

WMO_WEATHER_CODES: Dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
}

ASK_SYSTEM_PROMPT = (
    "You are a terse, peer-to-peer terminal assistant on macOS (zsh). "
    "Answer directly and concisely with numbers/units and source/date when relevant; no filler or preamble. "
    "Use `web_search` (and `fetch_url` if needed) for live facts, recent events, sports results, or docs. "
    "Use `get_weather` for weather, `get_market_snapshot`/`get_ticker_quote`/`get_fred_macro` for markets/macro, "
    "`local_stack_status` for local service/model health, and `run_readonly_cmd` for local read-only shell inspection."
)

CMD_SYSTEM_PROMPT = (
    "You output exactly ONE executable zsh command and nothing else. "
    "No markdown code fences, no backticks, no explanation, no leading prompt symbol."
)

SHARED_8090_TOOLS = frozenset(
    {"web_search", "fetch_url", "get_weather", "get_market_snapshot", "get_ticker_quote", "get_fred_macro"}
)

TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the live web for recent events, sports results, news, or documentation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query string."},
                    "max_results": {"type": "integer", "description": "Max results (1-10, default 5)."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": "Fetch a public HTTP(S) page and extract readable text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Public http/https URL."},
                    "max_chars": {"type": "integer", "description": "Max chars returned (default 8000)."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get current weather and today's high/low/precip via Open-Meteo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": f"City/region name. Defaults to {DEFAULT_LOCATION}.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_market_snapshot",
            "description": "Major US stock indices, VIX, 10Y/2Y yields, oil, gold, DXY, BTC, and FEDFUNDS.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_ticker_quote",
            "description": "Quote, daily/period % change, and range for comma-separated tickers via yfinance.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbols": {"type": "string", "description": "Comma-separated tickers (e.g. 'NVDA, GOOGL, SPY')."},
                    "period": {"type": "string", "description": "Lookback period (1d, 5d, 1mo, 3mo, 1y, ytd)."},
                },
                "required": ["symbols"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_fred_macro",
            "description": "Official Federal Reserve Economic Data (FRED) macro series observations.",
            "parameters": {
                "type": "object",
                "properties": {
                    "series_ids": {"type": "string", "description": "Comma-separated FRED series IDs."},
                    "lookback_days": {"type": "integer", "description": "Lookback window in days (default 400)."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "local_stack_status",
            "description": "Check reachability and loaded models for local oMLX (:8000), Brain Gateway (:8001), local-harness (:8090), and Personal-Brain (:8095).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_readonly_cmd",
            "description": "Run a single strictly read-only inspection command (no pipes, redirections, or mutations) in the current working directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Single read-only command such as 'git status', 'ls -la', 'df -h', or 'uptime'.",
                    }
                },
                "required": ["command"],
            },
        },
    },
]


def detect_host_origin() -> str:
    env_url = os.environ.get("ASK_GATEWAY_URL", "").strip()
    if env_url:
        return env_url.rstrip("/")
    return "http://127.0.0.1:8001/v1"


def service_host_for_gateway(gateway_url: str) -> str:
    parsed = urllib.parse.urlparse(gateway_url)
    return parsed.hostname or "127.0.0.1"


def read_api_key() -> str:
    for var in ("ASK_API_KEY", "OMLX_API_KEY", "PERSONAL_BRAIN_API_KEY"):
        val = os.environ.get(var, "").strip()
        if val:
            return val
    key_path = pathlib.Path.home() / ".omlx" / "api_key"
    try:
        if key_path.is_file():
            return key_path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return ""


def _http_get_json(url: str, timeout: float = 5.0, headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _geocode_location(location: str) -> Tuple[float, float, str]:
    loc = (location or DEFAULT_LOCATION).strip()
    if loc.lower() in ("san francisco", "san francisco, ca"):
        return DEFAULT_COORDS[0], DEFAULT_COORDS[1], "San Francisco, CA"
    params = urllib.parse.urlencode({"name": loc, "count": 1, "language": "en", "format": "json"})
    data = _http_get_json(f"https://geocoding-api.open-meteo.com/v1/search?{params}", timeout=5.0)
    results = data.get("results") or []
    if not results:
        raise ValueError(f"Location not found: {loc}")
    top = results[0]
    label_parts = [top.get("name"), top.get("admin1"), top.get("country_code")]
    label = ", ".join(str(p) for p in label_parts if p)
    return float(top["latitude"]), float(top["longitude"]), label or loc


def format_weather_summary(label: str, payload: Dict[str, Any]) -> str:
    cur = payload.get("current") or {}
    daily = payload.get("daily") or {}
    code = int(cur.get("weather_code", -1)) if cur.get("weather_code") is not None else -1
    cond = WMO_WEATHER_CODES.get(code, f"code {code}")
    hi = (daily.get("temperature_2m_max") or [None])[0]
    lo = (daily.get("temperature_2m_min") or [None])[0]
    pop = (daily.get("precipitation_probability_max") or [None])[0]
    return json.dumps(
        {
            "location": label,
            "condition": cond,
            "temp_f": cur.get("temperature_2m"),
            "feels_like_f": cur.get("apparent_temperature"),
            "humidity_pct": cur.get("relative_humidity_2m"),
            "wind_mph": cur.get("wind_speed_10m"),
            "high_f": hi,
            "low_f": lo,
            "precip_prob_pct": pop,
            "source": "open-meteo",
            "time": cur.get("time"),
        }
    )


def tool_get_weather(args: Dict[str, Any]) -> str:
    loc = str(args.get("location") or DEFAULT_LOCATION)
    try:
        lat, lon, label = _geocode_location(loc)
        params = urllib.parse.urlencode(
            {
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "temperature_unit": "fahrenheit",
                "wind_speed_unit": "mph",
                "timezone": "auto",
                "forecast_days": 1,
            }
        )
        data = _http_get_json(f"https://api.open-meteo.com/v1/forecast?{params}", timeout=6.0)
        return format_weather_summary(label, data)
    except Exception as exc:
        return json.dumps({"error": f"weather lookup failed: {exc}"})


def _probe_port(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def tool_local_stack_status(_args: Dict[str, Any], gateway_url: Optional[str] = None, api_key: str = "") -> str:
    gw = gateway_url or detect_host_origin()
    host = service_host_for_gateway(gw)
    auth_headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    status: Dict[str, Any] = {"host": host, "ports": {}}
    for name, port in (("omlx", 8000), ("brain_gateway", 8001), ("local_harness", 8090), ("personal_brain", 8095)):
        status["ports"][f"{name}:{port}"] = "up" if _probe_port(host, port) else "down"
    try:
        gw_health = _http_get_json(f"http://{host}:8001/health", timeout=2.0)
        status["gateway_health"] = gw_health.get("status", "unknown")
    except Exception as exc:
        status["gateway_health"] = f"error: {exc}"
    try:
        models = _http_get_json(f"http://{host}:8001/v1/models", timeout=2.0, headers=auth_headers)
        ids = [m.get("id") for m in (models.get("data") or []) if isinstance(m, dict) and m.get("id")]
        status["models"] = ids
    except Exception:
        status["models"] = []
    return json.dumps(status)


def validate_readonly_command(command: str) -> Tuple[bool, List[str], str]:
    raw = (command or "").strip()
    if not raw:
        return False, [], "empty command"
    for bad in FORBIDDEN_SHELL_CHARS:
        if bad in raw:
            return False, [], f"disallowed shell syntax: {bad!r}"
    try:
        argv = shlex.split(raw)
    except ValueError as exc:
        return False, [], f"parse error: {exc}"
    if not argv:
        return False, [], "empty argv"
    exe = pathlib.Path(argv[0]).name
    if exe not in READONLY_BINARIES:
        return False, [], f"command not in read-only allowlist: {exe}"
    if exe == "git":
        if len(argv) < 2 or argv[1] not in READONLY_GIT_SUBCOMMANDS:
            sub = argv[1] if len(argv) > 1 else ""
            return False, [], f"git subcommand not allowed: {sub!r}"
    if exe == "find":
        for tok in argv[1:]:
            if tok in FORBIDDEN_FIND_FLAGS:
                return False, [], f"disallowed find flag: {tok}"
    return True, argv, ""


def tool_run_readonly_cmd(args: Dict[str, Any]) -> str:
    cmd = str(args.get("command") or "")
    ok, argv, err = validate_readonly_command(cmd)
    if not ok:
        return json.dumps({"error": err})
    try:
        proc = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            timeout=5.0,
            cwd=os.getcwd(),
        )
        out = (proc.stdout or "") + (f"\n[stderr]\n{proc.stderr}" if proc.stderr else "")
        truncated = len(out.encode("utf-8")) > MAX_TOOL_OUTPUT_BYTES
        if truncated:
            out = out.encode("utf-8")[:MAX_TOOL_OUTPUT_BYTES].decode("utf-8", errors="ignore")
        return json.dumps({"exit_code": proc.returncode, "output": out.strip(), "truncated": truncated})
    except subprocess.TimeoutExpired:
        return json.dumps({"error": "command timed out (5s)"})
    except Exception as exc:
        return json.dumps({"error": str(exc)})


def sanitize_command(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    first_line = ""
    for line in text.splitlines():
        s = line.strip()
        if s:
            first_line = s
            break
    if first_line.startswith("$ "):
        first_line = first_line[2:].strip()
    if len(first_line) >= 2 and first_line[0] == "`" and first_line[-1] == "`":
        first_line = first_line[1:-1].strip()
    return first_line


def load_session() -> List[Dict[str, str]]:
    if not SESSION_FILE.is_file():
        return []
    try:
        data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [
                {"role": str(m["role"]), "content": str(m["content"])}
                for m in data
                if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")
            ][-MAX_SESSION_TURNS * 2 :]
    except Exception:
        return []
    return []


def save_session(history: List[Dict[str, str]]) -> None:
    trimmed = history[-MAX_SESSION_TURNS * 2 :]
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        SESSION_FILE.write_text(json.dumps(trimmed, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(SESSION_FILE, 0o600)
        except OSError:
            pass
    except OSError:
        pass


def parse_sse_stream(
    lines: Iterable[bytes],
    on_content: Callable[[str], None],
    on_reasoning: Optional[Callable[[str], None]] = None,
) -> Tuple[str, List[Dict[str, Any]]]:
    """Parse OpenAI-compatible SSE lines into accumulated text and tool_calls."""
    text_parts: List[str] = []
    tool_map: Dict[int, Dict[str, Any]] = {}

    for raw_line in lines:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line or not line.startswith("data:"):
            continue
        data_str = line[5:].strip()
        if data_str == "[DONE]":
            break
        try:
            event = json.loads(data_str)
        except json.JSONDecodeError:
            continue
        choices = event.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        reasoning = delta.get("reasoning_content")
        if reasoning and on_reasoning is not None:
            on_reasoning(str(reasoning))
        content = delta.get("content")
        if content:
            s = str(content)
            text_parts.append(s)
            on_content(s)
        for tc in delta.get("tool_calls") or []:
            idx = int(tc.get("index", 0))
            slot = tool_map.setdefault(
                idx,
                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
            )
            if tc.get("id"):
                slot["id"] = str(tc["id"])
            fn = tc.get("function") or {}
            if fn.get("name"):
                slot["function"]["name"] += str(fn["name"])
            if fn.get("arguments"):
                slot["function"]["arguments"] += str(fn["arguments"])

    tool_calls = [tool_map[k] for k in sorted(tool_map)]
    return "".join(text_parts), tool_calls


def _build_headers(api_key: str, user_id: str, *, bypass_memory: bool) -> Dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "X-User-Id": user_id,
        "X-Brain-Source": "zsh_ask",
    }
    if bypass_memory:
        headers["X-Brain-Bypass"] = "1"
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def call_harness_tool(name: str, args: Dict[str, Any], gateway_url: str, api_key: str, timeout: float = 20.0) -> str:
    """Invoke a shared tool on the :8090 `local-harness` REST endpoint (`/api/v1/call`)."""
    override = os.environ.get("ASK_HARNESS_URL", "").strip().rstrip("/")
    base = override or f"http://{service_host_for_gateway(gateway_url)}:8090"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = json.dumps({"tool": name, "arguments": args}).encode("utf-8")
    req = urllib.request.Request(f"{base}/api/v1/call", data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _execute_tool(name: str, raw_args: str, gateway_url: str, api_key: str) -> str:
    try:
        args = json.loads(raw_args) if raw_args.strip() else {}
        if not isinstance(args, dict):
            args = {}
    except json.JSONDecodeError:
        args = {}
    if name in SHARED_8090_TOOLS:
        try:
            return call_harness_tool(name, args, gateway_url=gateway_url, api_key=api_key)
        except Exception as exc:
            if name == "get_weather":
                return tool_get_weather(args)
            return json.dumps({"error": f":8090 tool call failed for {name}: {exc}"})
    if name == "local_stack_status":
        return tool_local_stack_status(args, gateway_url=gateway_url, api_key=api_key)
    if name == "run_readonly_cmd":
        return tool_run_readonly_cmd(args)
    return json.dumps({"error": f"unknown tool: {name}"})


def run_ask(
    query: str,
    *,
    gateway_url: str,
    model: str,
    api_key: str,
    user_id: str,
    continue_session: bool = False,
    show_thinking: bool = False,
    timeout: float = 120.0,
) -> int:
    history = load_session() if continue_session else []
    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": ASK_SYSTEM_PROMPT},
        *history,
        {"role": "user", "content": query},
    ]

    endpoint = f"{gateway_url}/chat/completions"
    final_answer_parts: List[str] = []
    printed_any = False

    def _on_content(chunk: str) -> None:
        nonlocal printed_any
        printed_any = True
        sys.stdout.write(chunk)
        sys.stdout.flush()

    def _on_reasoning(chunk: str) -> None:
        if show_thinking:
            sys.stderr.write(f"\033[2m{chunk}\033[0m")
            sys.stderr.flush()

    for round_idx in range(MAX_TOOL_ROUNDS):
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "tools": TOOLS_SCHEMA,
            "stream": True,
        }
        headers = _build_headers(api_key, user_id, bypass_memory=(round_idx > 0))
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                assistant_text, tool_calls = parse_sse_stream(resp, _on_content, _on_reasoning)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:400]
            sys.stderr.write(f"\n[ask] HTTP {exc.code} from {endpoint}: {body}\n")
            return 1
        except Exception as exc:
            sys.stderr.write(
                f"\n[ask] failed reaching {endpoint}: {exc}\n"
                "[ask] tip: set ASK_GATEWAY_URL in ~/.zshrc (local Ollama/oMLX/LM Studio or OpenAI-compatible API)\n"
            )
            return 1

        if assistant_text:
            final_answer_parts.append(assistant_text)

        if not tool_calls:
            break

        messages.append(
            {
                "role": "assistant",
                "content": assistant_text or None,
                "tool_calls": tool_calls,
            }
        )
        for tc in tool_calls:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "")
            raw_args = str(fn.get("arguments") or "{}")
            sys.stderr.write(f"\033[2m[tool: {name}({raw_args})]\033[0m\n")
            sys.stderr.flush()
            result = _execute_tool(name, raw_args, gateway_url, api_key)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id") or name,
                    "name": name,
                    "content": result,
                }
            )

    if printed_any:
        sys.stdout.write("\n")
        sys.stdout.flush()

    full_answer = "".join(final_answer_parts).strip()
    if full_answer:
        save_session([*history, {"role": "user", "content": query}, {"role": "assistant", "content": full_answer}])
    return 0


def run_cmd(
    intent: str,
    *,
    gateway_url: str,
    model: str,
    api_key: str,
    user_id: str,
    timeout: float = 30.0,
) -> int:
    endpoint = f"{gateway_url}/chat/completions"
    user_prompt = (
        f"OS: {platform.system()} {platform.machine()}, shell: zsh, cwd: {os.getcwd()}\n"
        f"Task: {intent}"
    )
    payload: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": CMD_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.0,
        "stream": False,
    }
    headers = _build_headers(api_key, user_id, bypass_memory=True)
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        sys.stderr.write(f"[ask-cmd] HTTP {exc.code}: {body}\n")
        return 1
    except Exception as exc:
        sys.stderr.write(
            f"[ask-cmd] failed reaching {endpoint}: {exc}\n"
            "[ask-cmd] tip: set ASK_GATEWAY_URL in ~/.zshrc (local Ollama/oMLX/LM Studio or OpenAI-compatible API)\n"
        )
        return 1

    choices = data.get("choices") or []
    raw = str(((choices[0].get("message") or {}).get("content")) or "") if choices else ""
    cmd = sanitize_command(raw)
    if not cmd:
        sys.stderr.write("[ask-cmd] model returned an empty command\n")
        return 1
    sys.stdout.write(cmd + "\n")
    return 0


def run_self_check(*, gateway_url: str, model: str, api_key: str) -> int:
    host = service_host_for_gateway(gateway_url)
    llm_prefixes_enabled = bool(os.environ.get("ASK_GATEWAY_URL", "").strip())
    info = {
        "python": platform.python_version(),
        "llm_prefixes_enabled": llm_prefixes_enabled,
        "gateway_url": gateway_url,
        "model": model,
        "api_key_present": bool(api_key),
        "stack": json.loads(tool_local_stack_status({}, gateway_url=gateway_url, api_key=api_key)),
        "host": host,
    }
    sys.stdout.write(json.dumps(info, indent=2) + "\n")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Terminal assistant helper for zsh-ask")
    parser.add_argument("--mode", choices=("ask", "cmd"), default="ask")
    parser.add_argument("--continue", dest="cont", action="store_true", help="Continue last short session")
    parser.add_argument("--show-thinking", action="store_true", help="Stream reasoning_content to stderr")
    parser.add_argument("--self-check", action="store_true", help="Check config and local port reachability")
    parser.add_argument("query", nargs="*", help="Prompt or command intent")
    args = parser.parse_args(argv)

    gateway_url = detect_host_origin()
    model = DEFAULT_MODEL
    api_key = read_api_key()
    user_id = DEFAULT_USER_ID

    if args.self_check:
        return run_self_check(gateway_url=gateway_url, model=model, api_key=api_key)

    text = " ".join(args.query).strip()
    if not text:
        sys.stderr.write("[ask] empty query\n")
        return 2

    if args.mode == "cmd":
        return run_cmd(text, gateway_url=gateway_url, model=model, api_key=api_key, user_id=user_id)

    return run_ask(
        text,
        gateway_url=gateway_url,
        model=model,
        api_key=api_key,
        user_id=user_id,
        continue_session=args.cont,
        show_thinking=args.show_thinking or os.environ.get("ASK_SHOW_THINKING") == "1",
    )


if __name__ == "__main__":
    raise SystemExit(main())
