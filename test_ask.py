"""Unit tests for zsh-ask (stdlib unittest, Python 3.9+ compatible)."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ask  # noqa: E402


class TestValidateReadonlyCommand(unittest.TestCase):
    def test_allows_safe_commands(self) -> None:
        for cmd in ("ls -la", "git status", "git log -n 5", "df -h", "uptime", "find . -maxdepth 2 -name '*.py'"):
            ok, argv, err = ask.validate_readonly_command(cmd)
            self.assertTrue(ok, f"expected {cmd!r} allowed, got err={err!r}")
            self.assertTrue(len(argv) >= 1)

    def test_blocks_shell_chaining_and_redirection(self) -> None:
        for cmd in ("ls | wc -l", "git status; rm -rf /", "cat a && echo b", "ls > out.txt", "echo $(whoami)"):
            ok, _, _ = ask.validate_readonly_command(cmd)
            self.assertFalse(ok, f"expected {cmd!r} blocked")

    def test_blocks_mutating_binaries_and_git_subcommands(self) -> None:
        for cmd in ("rm -rf tmp", "mv a b", "git commit -m hi", "git push", "find . -delete", "find . -exec rm {} +"):
            ok, _, _ = ask.validate_readonly_command(cmd)
            self.assertFalse(ok, f"expected {cmd!r} blocked")


class TestSanitizeCommand(unittest.TestCase):
    def test_strips_fences_prompt_and_explanation(self) -> None:
        self.assertEqual(ask.sanitize_command("```zsh\n$ lsof -i :8000\n```"), "lsof -i :8000")
        self.assertEqual(ask.sanitize_command("`git status -s`"), "git status -s")
        self.assertEqual(ask.sanitize_command("df -h\nThis shows disk usage."), "df -h")
        self.assertEqual(ask.sanitize_command("   "), "")


class TestParseSSEStream(unittest.TestCase):
    def test_accumulates_content_and_reasoning(self) -> None:
        lines = [
            b'data: {"choices":[{"delta":{"reasoning_content":"think "}}]}\n',
            b'data: {"choices":[{"delta":{"content":"62"}}]}\n',
            b'data: {"choices":[{"delta":{"content":"F clear"}}]}\n',
            b"data: [DONE]\n",
        ]
        seen = []
        reasoning = []
        text, calls = ask.parse_sse_stream(lines, seen.append, reasoning.append)
        self.assertEqual(text, "62F clear")
        self.assertEqual(seen, ["62", "F clear"])
        self.assertEqual(reasoning, ["think "])
        self.assertEqual(calls, [])

    def test_accumulates_chunked_tool_calls(self) -> None:
        lines = [
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"get_weather","arguments":"{\\"loc"}}]}}]}\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"ation\\":\\"San Francisco, CA\\"}"}}]}}]}\n',
            b"data: [DONE]\n",
        ]
        text, calls = ask.parse_sse_stream(lines, lambda _: None)
        self.assertEqual(text, "")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["id"], "call_1")
        self.assertEqual(calls[0]["function"]["name"], "get_weather")
        self.assertEqual(json.loads(calls[0]["function"]["arguments"]), {"location": "San Francisco, CA"})


class TestFormatWeatherSummary(unittest.TestCase):
    def test_formats_open_meteo_payload(self) -> None:
        payload = {
            "current": {
                "temperature_2m": 61.5,
                "apparent_temperature": 60.0,
                "relative_humidity_2m": 54,
                "weather_code": 2,
                "wind_speed_10m": 8.4,
                "time": "2026-12-19T13:00",
            },
            "daily": {
                "temperature_2m_max": [64.0],
                "temperature_2m_min": [48.2],
                "precipitation_probability_max": [10],
            },
        }
        out = json.loads(ask.format_weather_summary("San Francisco, CA", payload))
        self.assertEqual(out["location"], "San Francisco, CA")
        self.assertEqual(out["condition"], "Partly cloudy")
        self.assertEqual(out["temp_f"], 61.5)
        self.assertEqual(out["high_f"], 64.0)
        self.assertEqual(out["low_f"], 48.2)
        self.assertEqual(out["source"], "open-meteo")


class TestHarnessToolRouting(unittest.TestCase):
    def test_routes_web_search_to_8090_rest(self) -> None:
        with mock.patch.object(ask, "call_harness_tool", return_value='{"results":[{"title":"AO"}]}') as m:
            out = ask._execute_tool("web_search", '{"query":"australian open 2026"}', "http://127.0.0.1:8001/v1", "tok")
        self.assertEqual(out, '{"results":[{"title":"AO"}]}')
        m.assert_called_once_with(
            "web_search",
            {"query": "australian open 2026"},
            gateway_url="http://127.0.0.1:8001/v1",
            api_key="tok",
        )

    def test_weather_falls_back_locally_when_8090_down(self) -> None:
        with mock.patch.object(ask, "call_harness_tool", side_effect=OSError("down")):
            with mock.patch.object(ask, "tool_get_weather", return_value='{"temp_f":61}') as fb:
                out = ask._execute_tool("get_weather", '{"location":"San Francisco, CA"}', "http://127.0.0.1:8001/v1", "tok")
        self.assertEqual(out, '{"temp_f":61}')
        fb.assert_called_once()


class TestDetectHostOrigin(unittest.TestCase):
    def test_defaults_to_localhost_and_respects_env(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ASK_GATEWAY_URL", None)
            self.assertEqual(ask.detect_host_origin(), "http://127.0.0.1:8001/v1")
        with mock.patch.dict(os.environ, {"ASK_GATEWAY_URL": "http://my-server.local:8001/v1/"}, clear=False):
            self.assertEqual(ask.detect_host_origin(), "http://my-server.local:8001/v1")


class TestSelfCheck(unittest.TestCase):
    def test_reports_llm_prefixes_enabled_flag(self) -> None:
        import io

        with mock.patch.object(ask, "tool_local_stack_status", return_value='{"host":"127.0.0.1","ports":{}}'):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("ASK_GATEWAY_URL", None)
                buf = io.StringIO()
                with mock.patch.object(sys, "stdout", buf):
                    rc = ask.run_self_check(gateway_url="http://127.0.0.1:8001/v1", model="m", api_key="")
                self.assertEqual(rc, 0)
                self.assertFalse(json.loads(buf.getvalue())["llm_prefixes_enabled"])

            with mock.patch.dict(os.environ, {"ASK_GATEWAY_URL": "http://127.0.0.1:11434/v1"}, clear=False):
                buf = io.StringIO()
                with mock.patch.object(sys, "stdout", buf):
                    rc = ask.run_self_check(gateway_url="http://127.0.0.1:11434/v1", model="m", api_key="")
                self.assertEqual(rc, 0)
                self.assertTrue(json.loads(buf.getvalue())["llm_prefixes_enabled"])


if __name__ == "__main__":
    unittest.main()
