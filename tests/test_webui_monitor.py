"""Tests for WebUI Observability API, Reasoning Tokens, and Remote Token Auth (frp/Cloudflare Tunnel safe)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace

import aiohttp
import pytest

from core.llm.usage_store import TokenUsageStore
from integrations.gui_http import GuiHttpServer
from services.chat_support.snapshot import extract_usage
from services.gui_api.monitor_service import MonitorService


def test_extract_usage_captures_reasoning_tokens_across_protocols():
    oa = extract_usage(
        {
            "usage": {
                "prompt_tokens": 500,
                "completion_tokens": 300,
                "total_tokens": 800,
                "prompt_tokens_details": {"cached_tokens": 400},
                "completion_tokens_details": {"reasoning_tokens": 180},
            }
        },
        "openai",
    )
    assert oa["cached_tokens"] == 400
    assert oa["reasoning_tokens"] == 180

    resp = extract_usage(
        {
            "usage": {
                "input_tokens": 200,
                "output_tokens": 150,
                "input_tokens_details": {"cached_tokens": 120},
                "output_tokens_details": {"reasoning_tokens": 90},
            }
        },
        "openai_responses",
    )
    assert resp["cached_tokens"] == 120
    assert resp["reasoning_tokens"] == 90

    gem = extract_usage(
        None,
        "gemini_native",
        raw_json={
            "usageMetadata": {
                "promptTokenCount": 600,
                "cachedContentTokenCount": 450,
                "thoughtsTokenCount": 210,
                "candidatesTokenCount": 310,
                "totalTokenCount": 910,
            }
        },
    )
    assert gem["cached_tokens"] == 450
    assert gem["reasoning_tokens"] == 210


def test_dashboard_analytics_rpm_tpm_health_timeline_and_breakdown(tmp_path):
    store = TokenUsageStore(db_path=tmp_path / "dash.sqlite")
    now_dt = datetime(2026, 11, 26, 10, 25)
    store.record_call(
        ts=datetime(2026, 11, 26, 10, 12).timestamp(),
        model_key="deepseek",
        transport="openai",
        task_type="default",
        caller="agent_loop_companion",
        success=True,
        duration_ms=800,
        prompt_tokens=1000,
        cached_tokens=700,
        reasoning_tokens=120,
        completion_tokens=220,
    )
    store.record_call(
        ts=datetime(2026, 11, 26, 10, 15).timestamp(),
        model_key="deepseek",
        transport="openai",
        task_type="default",
        caller="agent_loop_companion",
        success=False,
        duration_ms=1200,
        error="HTTP 429 rate_limit",
    )

    data = store.query_dashboard_analytics(days=1, now=now_dt)
    assert data["kpi"]["calls"] == 2
    assert data["kpi"]["fail_calls"] == 1
    assert data["kpi"]["calls_30m"] == 2
    assert data["kpi"]["rpm_30m"] == round(2 / 30.0, 2)
    assert data["token_breakdown"]["uncached_input"] == 300
    assert data["token_breakdown"]["cached"] == 700
    assert data["token_breakdown"]["reasoning"] == 120
    assert data["token_breakdown"]["output"] == 100
    assert len(data["recent_failures"]) == 1
    assert "429" in data["recent_failures"][0]["error"]

    # Slot 10:10..10:19 has 1 ok + 1 fail -> status == "warn"
    cell_1010 = next(
        c for c in data["health_timeline"]["cells"] if c["hour"] == 10 and c["slot"] == 1
    )
    assert cell_1010["status"] == "warn"
    assert cell_1010["ok"] == 1 and cell_1010["fail"] == 1
    assert len(cell_1010["models"]) == 1
    assert cell_1010["models"][0]["model_key"] == "deepseek"
    assert cell_1010["models"][0]["ok"] == 1
    assert cell_1010["models"][0]["fail"] == 1
    assert "429" in cell_1010["models"][0]["last_error"]


@pytest.mark.asyncio
async def test_webui_remote_auth_blocks_tunnel_bypass_and_allows_token_login(tmp_path, monkeypatch):
    from modules import runtime_settings as rs_mod

    monkeypatch.setattr(rs_mod, "RUNTIME_SETTINGS_PATH", tmp_path / "rt.json")
    rs_mod.save_runtime_settings({"webui_remote_token": "super-secret-remote-token-99"})

    store = TokenUsageStore(db_path=tmp_path / "http_usage.sqlite")
    store.record_call(
        model_key="grok",
        transport="openai",
        task_type="default",
        caller="agent_loop_companion",
        prompt_tokens=800,
        cached_tokens=500,
        completion_tokens=120,
    )

    dnd_state = {"enabled": False}
    fake_app = SimpleNamespace(
        set_dnd_mode=lambda val: dnd_state.__setitem__("enabled", bool(val)),
        chat_service=None,
        runtime_health=None,
        loop=None,
    )
    server = GuiHttpServer(
        host="127.0.0.1",
        port=0,
        path_prefix="/gui",
        app_ref=fake_app,
        access_token="local-gui-token",
    )
    server._cached_monitor_service = MonitorService(
        app_ref=fake_app,
        store=store,
        configured_models_getter=lambda: ["grok", "deepseek"],
    )
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"

        # 1. Simulate frp / Cloudflare Tunnel: TCP peer is 127.0.0.1, BUT Host is remote domain
        #    and X-Forwarded-For is a public IP -> MUST be detected as remote & block local-bootstrap!
        tunnel_headers = {
            "Host": "suzu.example.com",
            "X-Forwarded-For": "203.0.113.42",
        }
        async with aiohttp.ClientSession(
            cookie_jar=aiohttp.CookieJar(unsafe=True)
        ) as remote_sess:
            async with remote_sess.get(f"{base}/gui/auth/status", headers=tunnel_headers) as r:
                st = await r.json()
                assert st["is_local"] is False
                assert st["authenticated"] is False

            # Remote cannot use local-bootstrap!
            async with remote_sess.post(
                f"{base}/gui/auth/local-bootstrap", headers=tunnel_headers
            ) as r:
                assert r.status == 403

            # Unauthenticated remote cannot access monitor overview or plugin market!
            async with remote_sess.get(
                f"{base}/gui/monitor/overview", headers=tunnel_headers
            ) as r:
                assert r.status == 401
            async with remote_sess.get(
                f"{base}/gui/plugin-market/catalog", headers=tunnel_headers
            ) as r:
                assert r.status == 401

            # Wrong token fails with 401
            async with remote_sess.post(
                f"{base}/gui/auth/login",
                headers=tunnel_headers,
                json={"token": "wrong-token"},
            ) as r:
                assert r.status == 401

            # Valid remote token sets HttpOnly cookie and unlocks overview + remote control!
            async with remote_sess.post(
                f"{base}/gui/auth/login",
                headers=tunnel_headers,
                json={"token": "super-secret-remote-token-99"},
            ) as r:
                assert r.status == 200
                body = await r.json()
                assert body["ok"] is True

            async with remote_sess.get(
                f"{base}/gui/monitor/overview?days=7", headers=tunnel_headers
            ) as r:
                assert r.status == 200
                ov = await r.json()
                assert ov["kpi"]["total_tokens"] == 920
                assert ov["kpi"]["cached_tokens"] == 500

            async with remote_sess.post(
                f"{base}/gui/monitor/control",
                headers=tunnel_headers,
                json={"action": "set_dnd", "payload": {"enabled": True}},
            ) as r:
                assert r.status == 200
                assert dnd_state["enabled"] is True

            # Logout revokes session
            async with remote_sess.post(
                f"{base}/gui/auth/logout", headers=tunnel_headers
            ) as r:
                assert r.status == 200
            async with remote_sess.get(
                f"{base}/gui/monitor/overview", headers=tunnel_headers
            ) as r:
                assert r.status == 401

        # 2. Direct truly local browser CAN auto-bootstrap cleanly without entering token
        async with aiohttp.ClientSession(
            cookie_jar=aiohttp.CookieJar(unsafe=True)
        ) as local_sess:
            async with local_sess.get(f"{base}/gui/auth/status") as r:
                st = await r.json()
                assert st["is_local"] is True
            async with local_sess.post(f"{base}/gui/auth/local-bootstrap") as r:
                assert r.status == 200
            async with local_sess.get(f"{base}/gui/monitor/overview?days=7") as r:
                assert r.status == 200
                ov = await r.json()
                assert ov["ok"] is True
            async with local_sess.get(f"{base}/gui/plugin-market/catalog?refresh=0") as r:
                assert r.status == 200
                cat = await r.json()
                assert cat["ok"] is True
                assert isinstance(cat["data"]["items"], list)
    finally:
        server.stop()
