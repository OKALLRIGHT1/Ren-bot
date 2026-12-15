import asyncio
import random

import pytest

from integrations.chat_gateway import ChatGateway, NapCatOneBotAdapter


class _FakeClock:
    def __init__(self, start: float = 100.0):
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)
        self.now += delay


@pytest.mark.asyncio
async def test_outbound_pacing_enforces_min_interval_and_sliding_window():
    clock = _FakeClock(100.0)
    sent: list[tuple[str, float]] = []

    async def sender(action, params, timeout):
        sent.append((action, clock.now))
        return {"ok": True, "transport": "websocket"}

    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="",
        reply_enabled=True,
        allow_group=True,
        min_send_interval_sec=1.0,
        send_jitter_max_sec=0.0,
        group_rate_limit_count=2,
        group_rate_limit_window_sec=10.0,
        clock_fn=clock,
        sleep_fn=clock.sleep,
        rng=random.Random(0),
    )

    assert (await adapter.send_text("group:1001", "一"))["ok"] is True
    assert clock.sleeps == []

    # Second send right away waits min_send_interval_sec = 1.0s
    assert (await adapter.send_text("group:1001", "二"))["ok"] is True
    assert len(clock.sleeps) == 1
    assert clock.sleeps[0] == pytest.approx(1.0)

    # Third send hits 2-per-10s group sliding window, waits until first send expires
    assert (await adapter.send_text("group:1001", "三"))["ok"] is True
    assert len(clock.sleeps) == 2
    assert clock.sleeps[1] >= 9.0
    assert sent[2][1] - sent[0][1] >= 10.0


@pytest.mark.asyncio
async def test_risk_circuit_breaker_trips_and_recovers_after_cooldown():
    clock = _FakeClock(100.0)
    calls = 0

    async def sender(action, params, timeout):
        nonlocal calls
        calls += 1
        if calls <= 2:
            return {
                "ok": False,
                "reason": "retcode:1200",
                "transport": "websocket",
                "response": {"status": "failed", "retcode": 1200, "message": "send failed"},
            }
        return {"ok": True, "transport": "websocket"}

    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="",
        reply_enabled=True,
        allow_group=True,
        min_send_interval_sec=0.0,
        send_jitter_max_sec=0.0,
        circuit_breaker_threshold=2,
        circuit_breaker_cooldown_sec=60.0,
        clock_fn=clock,
        sleep_fn=clock.sleep,
    )

    r1 = await adapter.send_text("group:1001", "a")
    r2 = await adapter.send_text("group:1001", "b")
    assert r1["ok"] is False
    assert r2["ok"] is False
    assert adapter.get_risk_guard_status()["circuit_open"] is True

    # Blocked immediately without hitting upstream sender
    r3 = await adapter.send_text("group:1001", "c")
    assert r3["ok"] is False
    assert r3["reason"] == "risk_circuit_open"
    assert calls == 2

    # Advance past cooldown -> allows probe and closes circuit on success
    clock.now += 61.0
    r4 = await adapter.send_text("group:1001", "d")
    assert r4["ok"] is True
    assert calls == 3
    assert adapter.get_risk_guard_status()["circuit_open"] is False


@pytest.mark.asyncio
async def test_send_voice_stops_on_business_rejection_and_uses_generous_timeout(tmp_path):
    voice_file = tmp_path / "sample.wav"
    voice_file.write_bytes(b"RIFF0000WAVE")
    calls = []

    async def sender(action, params, timeout):
        calls.append((action, params, timeout))
        return {
            "ok": False,
            "reason": "retcode:1200",
            "transport": "websocket",
            "response": {"status": "failed", "retcode": 1200, "message": "risk rejected"},
        }

    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="",
        reply_enabled=True,
        min_send_interval_sec=0.0,
        send_jitter_max_sec=0.0,
        media_send_timeout_sec=25.0,
    )
    adapter.allowed_file_roots = [tmp_path.resolve()]

    result = await adapter.send_voice("private:10001", str(voice_file))
    assert result["ok"] is False
    # Must NOT spray 6 variants + HTTP fallback on QQ-side rejection
    assert len(calls) == 1
    assert calls[0][2] == 25.0


@pytest.mark.asyncio
async def test_send_voice_falls_back_once_on_local_path_error_and_remembers(tmp_path):
    voice_file = tmp_path / "sample.wav"
    voice_file.write_bytes(b"RIFF0000WAVE")
    calls = []

    async def sender(action, params, timeout):
        calls.append(params["message"][0]["data"]["file"])
        if params["message"][0]["data"]["file"].startswith("file://"):
            return {
                "ok": False,
                "reason": "retcode:1200",
                "transport": "websocket",
                "response": {"status": "failed", "retcode": 1200, "message": "ENOENT: invalid file uri"},
            }
        return {"ok": True, "transport": "websocket"}

    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="",
        reply_enabled=True,
        min_send_interval_sec=0.0,
        send_jitter_max_sec=0.0,
    )
    adapter.allowed_file_roots = [tmp_path.resolve()]

    first = await adapter.send_voice("private:10001", str(voice_file))
    assert first["ok"] is True
    assert len(calls) == 2
    # Next call should go straight to the remembered working variant
    second = await adapter.send_voice("private:10001", str(voice_file))
    assert second["ok"] is True
    assert len(calls) == 3
    assert not calls[2].startswith("file://")


@pytest.mark.asyncio
async def test_send_image_no_base64_retry_on_upstream_rejection(tmp_path):
    img = tmp_path / "pic.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    calls = []

    async def sender(action, params, timeout):
        calls.append(params["message"][0]["data"]["file"])
        return {
            "ok": False,
            "reason": "retcode:1200",
            "transport": "websocket",
            "response": {"status": "failed", "retcode": 1200, "message": "account restricted"},
        }

    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="",
        reply_enabled=True,
        allow_group=True,
        min_send_interval_sec=0.0,
        send_jitter_max_sec=0.0,
    )
    adapter.allowed_file_roots = [tmp_path.resolve()]

    res = await adapter.send_image("group:1001", str(img))
    assert res["ok"] is False
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_send_image_retries_base64_on_local_path_error(tmp_path):
    img = tmp_path / "pic.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    calls = []

    async def sender(action, params, timeout):
        file_arg = params["message"][0]["data"]["file"]
        calls.append(file_arg)
        if file_arg.startswith("file://"):
            return {
                "ok": False,
                "reason": "retcode:1200",
                "transport": "websocket",
                "response": {"status": "failed", "retcode": 1200, "message": "ENOENT no such file"},
            }
        return {"ok": True, "transport": "websocket"}

    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="",
        reply_enabled=True,
        allow_group=True,
        min_send_interval_sec=0.0,
        send_jitter_max_sec=0.0,
    )
    adapter.allowed_file_roots = [tmp_path.resolve()]

    res = await adapter.send_image("group:1001", str(img))
    assert res["ok"] is True
    assert len(calls) == 2
    assert calls[1].startswith("data:image/png;base64,")


@pytest.mark.asyncio
async def test_query_single_flight_and_ttl_cache():
    clock = _FakeClock(100.0)
    calls = 0
    gate = asyncio.Event()

    async def sender(action, params, timeout):
        nonlocal calls
        calls += 1
        await gate.wait()
        return {
            "ok": True,
            "transport": "websocket",
            "response": {
                "data": {
                    "messages": [
                        {
                            "self_id": 20000,
                            "user_id": 10001,
                            "time": 1700000000,
                            "message_id": 55,
                            "message": [{"type": "text", "data": {"text": "hello"}}],
                        }
                    ]
                }
            },
        }

    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="",
        history_cache_ttl_sec=15.0,
        clock_fn=clock,
    )

    t1 = asyncio.create_task(adapter.fetch_recent_history("group:1001", limit=20))
    t2 = asyncio.create_task(adapter.fetch_recent_history("group:1001", limit=20))
    await asyncio.sleep(0)
    gate.set()
    r1, r2 = await asyncio.gather(t1, t2)
    assert r1["ok"] is True and r2["ok"] is True
    assert calls == 1

    # Within TTL -> served from cache
    r3 = await adapter.fetch_recent_history("group:1001", limit=20)
    assert r3["ok"] is True
    assert r3.get("cached") is True
    assert calls == 1

    # After TTL -> fetches fresh
    clock.now += 20.0
    r4 = await adapter.fetch_recent_history("group:1001", limit=20)
    assert r4["ok"] is True
    assert calls == 2


@pytest.mark.asyncio
async def test_status_action_cooldowns_deduplicate_rapid_calls():
    clock = _FakeClock(100.0)
    calls = []

    async def sender(action, params, timeout):
        calls.append(action)
        return {"ok": True, "transport": "websocket"}

    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="",
        input_status_cooldown_sec=8.0,
        mark_read_cooldown_sec=3.0,
        online_status_cooldown_sec=30.0,
        clock_fn=clock,
    )

    assert (await adapter.set_input_status("private:10001"))["ok"] is True
    skipped_typing = await adapter.set_input_status("private:10001")
    assert skipped_typing["ok"] is True and skipped_typing.get("skipped") is True

    assert (await adapter.mark_private_read("private:10001", message_id="99"))["ok"] is True
    skipped_read = await adapter.mark_private_read("private:10001", message_id="99")
    assert skipped_read["ok"] is True and skipped_read.get("skipped") is True

    assert (await adapter.set_online_status(10, 0, 0))["ok"] is True
    skipped_online = await adapter.set_online_status(10, 0, 0)
    assert skipped_online["ok"] is True and skipped_online.get("skipped") is True

    assert calls == ["set_input_status", "mark_msg_as_read", "set_online_status"]

    # After cooldown expires, calls pass through again
    clock.now += 35.0
    assert (await adapter.set_input_status("private:10001")).get("skipped") is None
    assert (await adapter.set_online_status(10, 0, 0)).get("skipped") is None
    assert len(calls) == 5


@pytest.mark.asyncio
async def test_gateway_deduplicates_duplicate_notices_from_dual_ws():
    gateway = ChatGateway()
    gateway.register_adapter(NapCatOneBotAdapter(owner_user_ids=["10001"]))
    seen = []

    async def handler(notice):
        seen.append(notice)

    gateway.on_notice(handler)
    payload = {
        "post_type": "notice",
        "notice_type": "friend_recall",
        "user_id": 10001,
        "message_id": 12345,
    }
    await gateway.dispatch_incoming("napcat_qq", payload)
    await gateway.dispatch_incoming("napcat_qq", payload)
    assert len(seen) == 1
