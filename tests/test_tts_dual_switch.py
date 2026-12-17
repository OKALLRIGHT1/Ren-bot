"""Unit tests for decoupled desktop/QQ TTS switches and cloud TTS provider routing."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from modules.tts.cloud import CloudTTS
from modules.tts.router import TTSRouter


def _make_router() -> TTSRouter:
    return TTSRouter(
        edge_cfg={
            "voice": "zh-CN-XiaoyiNeural",
            "rate": "+0%",
            "volume": "+0%",
            "enabled": True,
            "use_live2d_player": False,
        },
        verbose=False,
    )


def test_qq_voice_synthesizes_even_when_desktop_tts_muted():
    router = _make_router()
    router.edge.synthesize = AsyncMock(return_value=("fake_edge.mp3", 1.5))
    router.enabled = False

    # Normal desktop synthesis respects mute.
    path_desk, dur_desk = asyncio.run(router.synthesize_once("桌面测试"))
    assert path_desk is None and dur_desk == 0.0

    # QQ gateway synthesis bypasses desktop mute independently.
    path_qq, dur_qq = asyncio.run(
        router.synthesize_once("QQ语音测试", ignore_desktop_mute=True)
    )
    assert path_qq == "fake_edge.mp3"
    assert dur_qq == 1.5
    router.edge.synthesize.assert_awaited_once()


def test_cloud_tts_provider_routing_and_fallback():
    router = _make_router()
    router.enabled = False
    router.edge.synthesize = AsyncMock(return_value=("fallback_edge.mp3", 1.2))

    # Switch to SiliconFlow CosyVoice (OpenAI-compatible)
    status = router.apply_provider_config(
        {
            "provider": "openai_compatible",
            "cloud_api_base": "https://api.siliconflow.cn/v1",
            "cloud_api_key": "sk-test-token",
            "cloud_model": "FunAudioLLM/CosyVoice2-0.5B",
            "cloud_voice": "speech:tomori:demo",
            "cloud_speed": 1.05,
        }
    )
    assert status["provider"] == "openai_compatible"
    assert status["backend"] == "cloud"
    assert status["cloud_ready"] is True
    assert router.cloud is not None
    assert router.cloud._resolve_endpoint() == "https://api.siliconflow.cn/v1/audio/speech"

    router.cloud.synthesize = AsyncMock(return_value=("cloud_out.mp3", 2.1))
    path, dur = asyncio.run(router.synthesize_once("你好呀", ignore_desktop_mute=True))
    assert path == "cloud_out.mp3"
    assert dur == 2.1

    # When cloud synthesis fails, cleanly falls back to Edge-TTS.
    router.cloud.synthesize = AsyncMock(return_value=(None, 0.0))
    path_fb, dur_fb = asyncio.run(router.synthesize_once("你好呀", ignore_desktop_mute=True))
    assert path_fb == "fallback_edge.mp3"
    assert dur_fb == 1.2


def test_fish_audio_endpoint_resolution():
    fish = CloudTTS(
        provider="fish_audio",
        api_base="https://api.fish.audio",
        api_key="fa-key",
        model="s1",
        voice="ref-123",
    )
    assert fish.ready is True
    assert fish._resolve_endpoint() == "https://api.fish.audio/v1/tts"


def test_ordered_tts_sources_priority_skip_disabled_and_fallback():
    router = _make_router()
    router.enabled = False
    router.edge.synthesize = AsyncMock(return_value=("edge_ok.mp3", 1.1))

    router.apply_sources_config(
        [
            {
                "id": "disabled_first",
                "name": "停用的第一来源",
                "type": "openai_compatible",
                "enabled": False,
                "api_base": "https://api.siliconflow.cn/v1",
                "api_key": "sk-1",
                "model": "FunAudioLLM/CosyVoice2-0.5B",
            },
            {
                "id": "cloud_primary",
                "name": "主云端来源",
                "type": "fish_audio",
                "enabled": True,
                "api_base": "https://api.fish.audio",
                "api_key": "fa-1",
                "model": "s1",
                "voice": "ref-abc",
            },
            {
                "id": "edge_fallback",
                "name": "Edge 兜底",
                "type": "edge",
                "enabled": True,
                "voice": "zh-CN-XiaoyiNeural",
                "rate": "+0%",
            },
        ]
    )
    router._source_backends["disabled_first"].synthesize = AsyncMock(
        side_effect=AssertionError("disabled source must not be called")
    )
    router._source_backends["cloud_primary"].synthesize = AsyncMock(
        return_value=("fish_ok.mp3", 2.0)
    )

    # 1. Uses first enabled source (#2)
    path, dur = asyncio.run(router.synthesize_once("测试顺序", ignore_desktop_mute=True))
    assert path == "fish_ok.mp3" and dur == 2.0
    assert router.tts_status()["last_used_source"] == "主云端来源"

    # 2. When #2 fails, automatically falls back to #3 (Edge)
    router._source_backends["cloud_primary"].synthesize = AsyncMock(return_value=(None, 0.0))
    router._source_backends["cloud_primary"].last_error = "HTTP 429"
    path2, dur2 = asyncio.run(router.synthesize_once("测试回退", ignore_desktop_mute=True))
    assert path2 == "edge_ok.mp3" and dur2 == 1.1
    assert router.tts_status()["last_used_source"] == "Edge 兜底"
    assert "HTTP 429" in router.tts_status()["reason"]

    # 3. Single-source test targets only the requested source_id
    path3, _ = asyncio.run(
        router.synthesize_once("单源测试", ignore_desktop_mute=True, source_id="cloud_primary")
    )
    assert path3 is None
    assert "HTTP 429" in router.tts_status()["last_error"]


def test_custom_http_template_rendering():
    custom = CloudTTS(
        provider="custom_http",
        api_base="http://127.0.0.1:8000/tts",
        voice="tomori",
        body_template='{"text": "{text}", "speaker": "{voice}", "emo": "{emotion}"}',
    )
    assert custom.ready is True
    rendered = custom._render_custom_template(
        {"text": "{text}", "speaker": "{voice}", "emo": "{emotion}"},
        {"text": "你好", "voice": "tomori", "emotion": "happy"},
    )
    assert rendered == {"text": "你好", "speaker": "tomori", "emo": "happy"}

