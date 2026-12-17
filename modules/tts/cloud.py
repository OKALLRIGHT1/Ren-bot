"""Cloud TTS & voice-cloning backend (OpenAI-compatible / SiliconFlow CosyVoice / Fish Audio).

Synthesizes MP3 audio asynchronously via aiohttp with zero local GPU/CPU load
and delegates Live2D playback to the shared EdgeTTS player implementation.
"""
from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Optional, Tuple

import aiohttp

from core.logger import get_logger
from modules.tts.edge import CACHE_DIR

logger = get_logger()

try:
    import miniaudio
except Exception:
    miniaudio = None


class CloudTTS:
    """Async HTTP TTS synthesizer supporting OpenAI-compatible & Fish Audio APIs."""

    def __init__(
        self,
        *,
        provider: str = "openai_compatible",
        api_base: str = "https://api.siliconflow.cn/v1",
        api_key: str = "",
        model: str = "FunAudioLLM/CosyVoice2-0.5B",
        voice: str = "",
        speed: float = 1.0,
        max_chars: int = 250,
        timeout_sec: float = 25.0,
        method: str = "POST",
        headers_json: str = "",
        body_template: str = "",
        player_delegate: Any = None,
    ):
        self.provider = str(provider or "openai_compatible").strip().lower()
        self.api_base = str(api_base or "").strip().rstrip("/")
        self.api_key = str(api_key or "").strip()
        self.model = str(model or "").strip()
        self.voice = str(voice or "").strip()
        self.method = str(method or "POST").strip().upper()
        if self.method not in {"POST", "GET"}:
            self.method = "POST"
        self.headers_json = str(headers_json or "").strip()
        self.body_template = str(body_template or "").strip()
        try:
            self.speed = max(0.5, min(2.0, float(speed or 1.0)))
        except Exception:
            self.speed = 1.0
        self.max_chars = max(20, int(max_chars or 250))
        self.timeout_sec = max(5.0, float(timeout_sec or 25.0))
        self._player = player_delegate
        self.last_error: str = ""

    @property
    def ready(self) -> bool:
        if self.provider == "custom_http":
            return bool(self.api_base)
        if not self.api_key:
            return False
        if self.provider == "fish_audio":
            return bool(self.api_base or "https://api.fish.audio")
        return bool(self.api_base and self.model)

    def _clip(self, text: str) -> str:
        t = (text or "").strip()
        if len(t) > self.max_chars:
            t = t[: self.max_chars].rstrip()
        return t

    def _estimate_duration_sec(self, mp3_path: str, text: str) -> float:
        if miniaudio is not None:
            try:
                decoded = miniaudio.decode_file(
                    mp3_path, output_format=miniaudio.SampleFormat.FLOAT32
                )
                dur = (
                    len(decoded.samples)
                    / 4.0
                    / max(1, decoded.nchannels)
                    / max(1, decoded.sample_rate)
                )
                return float(max(0.3, min(60.0, dur)))
            except Exception:
                pass
        return max(1.2, min(25.0, len(text) / 5.0))

    def _resolve_endpoint(self) -> str:
        if self.provider == "custom_http":
            return self.api_base
        if self.provider == "fish_audio":
            base = self.api_base or "https://api.fish.audio"
            if base.endswith("/v1/tts") or base.endswith("/tts"):
                return base
            if base.endswith("/v1"):
                return f"{base}/tts"
            return f"{base}/v1/tts"
        base = self.api_base or "https://api.siliconflow.cn/v1"
        if base.endswith("/audio/speech"):
            return base
        if base.endswith("/v1"):
            return f"{base}/audio/speech"
        return f"{base}/v1/audio/speech"

    def _render_custom_template(self, obj: Any, values: dict[str, Any]) -> Any:
        if isinstance(obj, str):
            out = obj
            for k, v in values.items():
                out = out.replace("{" + k + "}", str(v))
            return out
        if isinstance(obj, list):
            return [self._render_custom_template(item, values) for item in obj]
        if isinstance(obj, dict):
            return {k: self._render_custom_template(v, values) for k, v in obj.items()}
        return obj

    async def synthesize(
        self, text: str, emotion: Optional[str] = None
    ) -> Tuple[Optional[str], float]:
        self.last_error = ""
        clean = self._clip(text)
        if not clean:
            return None, 0.0
        if self.provider != "custom_http" and not self.api_key:
            self.last_error = "未配置云端 TTS API Key"
            return None, 0.0
        if not self.api_base and self.provider == "custom_http":
            self.last_error = "未配置自定义 TTS 接口 URL"
            return None, 0.0

        url = self._resolve_endpoint()
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.headers_json:
            try:
                extra_headers = json.loads(self.headers_json)
                if isinstance(extra_headers, dict):
                    for hk, hv in extra_headers.items():
                        headers[str(hk)] = str(hv)
            except Exception as exc:
                self.last_error = f"自定义 Headers JSON 无效: {exc}"
                return None, 0.0

        params: Optional[dict[str, str]] = None
        body: Optional[dict[str, Any]] = None
        if self.provider == "custom_http":
            tpl_values = {
                "text": clean,
                "voice": self.voice,
                "model": self.model,
                "emotion": str(emotion or "neutral"),
                "speed": self.speed,
            }
            if self.method == "GET":
                params = {"text": clean}
                if self.voice:
                    params["voice"] = self.voice
                if self.model:
                    params["model"] = self.model
                headers.pop("Content-Type", None)
            elif self.body_template:
                try:
                    parsed = json.loads(self.body_template)
                    body = self._render_custom_template(parsed, tpl_values)
                except Exception as exc:
                    self.last_error = f"自定义 Body JSON 模板无效: {exc}"
                    return None, 0.0
            else:
                body = {"text": clean}
                if self.voice:
                    body["voice"] = self.voice
                if self.model:
                    body["model"] = self.model
        elif self.provider == "fish_audio":
            if self.model:
                headers["model"] = self.model
            body = {
                "text": clean,
                "format": "mp3",
            }
            if self.voice:
                body["reference_id"] = self.voice
        else:
            body = {
                "model": self.model or "FunAudioLLM/CosyVoice2-0.5B",
                "input": clean,
                "response_format": "mp3",
                "speed": self.speed,
            }
            if self.voice:
                body["voice"] = self.voice

        os.makedirs(CACHE_DIR, exist_ok=True)
        fd, out_path = tempfile.mkstemp(prefix="cloud_tts_", suffix=".mp3", dir=CACHE_DIR)
        os.close(fd)
        try:
            timeout = aiohttp.ClientTimeout(total=self.timeout_sec)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                req_kwargs: dict[str, Any] = {"headers": headers}
                if self.method == "GET" and self.provider == "custom_http":
                    req_kwargs["params"] = params
                    ctx = session.get(url, **req_kwargs)
                else:
                    req_kwargs["json"] = body
                    ctx = session.post(url, **req_kwargs)
                async with ctx as resp:
                    raw = await resp.read()
                    if resp.status >= 400:
                        detail = raw.decode("utf-8", errors="ignore").strip()[:240]
                        self.last_error = f"HTTP {resp.status}: {detail or resp.reason}"
                        logger.warning(f"[CloudTTS] {self.provider} failed: {self.last_error}")
                        try:
                            os.remove(out_path)
                        except OSError:
                            pass
                        return None, 0.0
                    if len(raw) < 128:
                        self.last_error = "云端返回音频数据为空"
                        try:
                            os.remove(out_path)
                        except OSError:
                            pass
                        return None, 0.0
                    # Detect WAV header and rename extension so playback & MIME detection stay accurate
                    if raw[:4] == b"RIFF":
                        wav_path = out_path[:-4] + ".wav"
                        try:
                            os.remove(out_path)
                        except OSError:
                            pass
                        out_path = wav_path
                    with open(out_path, "wb") as fp:
                        fp.write(raw)
            duration = self._estimate_duration_sec(out_path, clean)
            return out_path, duration
        except Exception as exc:
            self.last_error = str(exc)
            logger.warning(f"[CloudTTS] {self.provider} error: {exc}")
            try:
                if os.path.exists(out_path):
                    os.remove(out_path)
            except OSError:
                pass
            return None, 0.0

    async def play(
        self,
        audio_path: str,
        duration: float,
        emotion: Optional[str] = None,
        *,
        on_start=None,
    ) -> None:
        if self._player is not None and hasattr(self._player, "play"):
            await self._player.play(audio_path, duration, emotion=emotion, on_start=on_start)
