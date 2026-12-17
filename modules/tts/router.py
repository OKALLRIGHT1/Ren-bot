# modules/tts/router.py
import asyncio
import re
import time
from dataclasses import dataclass
from typing import Optional, Callable, Awaitable

from modules.tts.cloud import CloudTTS
from modules.tts.edge import EdgeTTS
from modules.state_machine import AgentStateMachine, AgentState
from modules.tts.stream_utils import StreamSentenceBuffer
from modules.live2d import stop_sound, estimate_bubble_display_ms  # 需要引入停止函数
from services.chat_support.text_splitter import split_chat_text_parts

try:
    from modules.llm import chat_with_ai
except ImportError:
    chat_with_ai = None

_GPTSOVITS_CLASS = None
_GPTSOVITS_IMPORT_ATTEMPTED = False


def _load_gptsovits_class(verbose: bool = False):
    global _GPTSOVITS_CLASS, _GPTSOVITS_IMPORT_ATTEMPTED
    if _GPTSOVITS_IMPORT_ATTEMPTED:
        return _GPTSOVITS_CLASS
    _GPTSOVITS_IMPORT_ATTEMPTED = True
    try:
        from modules.tts.gptsovits import GPTSoVITSTTS

        _GPTSOVITS_CLASS = GPTSoVITSTTS
    except Exception as e:
        _GPTSOVITS_CLASS = None
        if verbose:
            print(f"⚠️ [TTS] GPT-SoVITS 模块导入失败: {e}")
    return _GPTSOVITS_CLASS

try:
    from config import TTS_AUTO_TRANSLATE
except ImportError:
    TTS_AUTO_TRANSLATE = False

try:
    from services.runtime_health import report_runtime_health
except ImportError:
    report_runtime_health = None


@dataclass
class SpeakItem:
    text: str
    emotion: Optional[str]
    interrupt: bool
    split_long: bool
    chunk_chars: int
    show_bubble: bool
    append_ui: bool = False
    stream_id: int = 0


@dataclass
class AudioItem:
    audio_path: str
    duration: float
    text_for_bubble: str  # 显示在气泡里的原文（中文）
    emotion: str
    backend: object  # 对应的 TTS 实例 (gpt 或 edge)
    tail_padding: float = 0.5
    show_bubble: bool = True
    append_ui: bool = False
    stream_id: int = 0


def _split_text(text: str, max_chars: int) -> list[str]:
    return split_chat_text_parts(text, max_len=max_chars)


class TTSRouter:
    def __init__(
        self,
        edge_cfg: dict,
        verbose: bool = True,
        log_each_utterance: bool = False,
        bubble_sender: Optional[
            Callable[[str, Optional[str], Optional[int]], Awaitable[None]]
        ] = None,
        line_sender: Optional[Callable[[str], Awaitable[None]]] = None,
        go_idle_fn: Optional[Callable[[], Awaitable[None]]] = None,
        split_long_default: bool = True,
        chunk_chars_default: int = 90,
        state_machine: Optional[AgentStateMachine] = None,
        enable_lip_sync: Optional[bool] = None,
        rhubarb_path: Optional[str] = None,
        lip_sync_smooth_window: Optional[int] = None,
    ):
        self.edge = EdgeTTS(**edge_cfg)
        self.verbose = bool(verbose)
        self.log_each_utterance = bool(log_each_utterance)
        self.bubble_sender = bubble_sender
        self.line_sender = line_sender
        self.go_idle_fn = go_idle_fn
        self.split_long_default = bool(split_long_default)
        self.chunk_chars_default = int(chunk_chars_default)
        self.segment_pause_sec = 0.18
        self.final_pause_sec = 0.50
        self.text_linger_sec = 0.35
        self.sm = state_machine

        cfg_enable_lip_sync = bool(edge_cfg.get("enable_lip_sync", False))
        cfg_rhubarb_path = edge_cfg.get("rhubarb_path", "./tools/rhubarb/rhubarb.exe")
        cfg_lip_sync_smooth_window = int(edge_cfg.get("lip_sync_smooth_window", 3))

        self.enable_lip_sync = (
            cfg_enable_lip_sync if enable_lip_sync is None else bool(enable_lip_sync)
        )
        self.rhubarb_path = cfg_rhubarb_path if rhubarb_path is None else rhubarb_path
        self.lip_sync_smooth_window = (
            cfg_lip_sync_smooth_window
            if lip_sync_smooth_window is None
            else int(lip_sync_smooth_window)
        )

        self.gpt = None
        self.cloud: Optional[CloudTTS] = None
        self.provider_config: dict = {"provider": "auto"}
        self.sources: list[dict] = []
        self._source_backends: dict[str, CloudTTS] = {}
        self._last_used_source: str = ""
        self._last_source_error: str = ""
        self._active = "edge"
        self.role_tts_config = {}
        self._probe_interval_sec = 300.0
        self._last_probe_at = 0.0
        self._last_probe_error = ""
        self._fallback_warned = False
        self._last_fallback_reason = ""
        self._health_fail_streak = 0

        self._q: asyncio.Queue[SpeakItem] = asyncio.Queue()  # 文本队列
        self._audio_q: asyncio.Queue[AudioItem] = asyncio.Queue()  # 音频队列 (流水线)

        self._worker_task: Optional[asyncio.Task] = None
        self._player_task: Optional[asyncio.Task] = None  # 新增：播放线程
        self._interrupt_event = asyncio.Event()

        self._current_stream_id = 0
        self._stream_buffer: Optional[StreamSentenceBuffer] = None
        self._stream_append_ui = False
        self._emo_tag_any_re = re.compile(
            r"<\s*/?\s*(?:emo(?:tion)?|happy|sad|angry|shy|flustered|confused|neutral|think|idle)\b[^>]*>",
            flags=re.IGNORECASE,
        )
        self._cmd_re = re.compile(r"\[CMD:.*?\]", flags=re.DOTALL)
        self.enabled = True

    def _report_tts_health(self, *, ok: bool) -> None:
        # 连续失败才标记故障，避免单次网络抖动就打扰；恢复时上报一次。
        if report_runtime_health is None:
            return
        try:
            if ok:
                had_failure = self._health_fail_streak > 0
                self._health_fail_streak = 0
                if had_failure:
                    report_runtime_health("tts", "healthy", "语音合成已恢复")
                return
            self._health_fail_streak += 1
            if self._health_fail_streak == 2:
                report_runtime_health(
                    "tts",
                    "offline",
                    "语音合成失败，暂时发不出声音",
                    details={
                        "active_backend": self._active,
                        "consecutive_failures": self._health_fail_streak,
                    },
                )
        except Exception:
            pass

    def _ensure_gpt_instance(self):
        if self.gpt is not None:
            return
        gptsovits_cls = _load_gptsovits_class(verbose=self.verbose)
        if gptsovits_cls is None:
            return
        try:
            self.gpt = gptsovits_cls(
                enable_lip_sync=self.enable_lip_sync,
                rhubarb_path=self.rhubarb_path,
                lip_sync_smooth_window=self.lip_sync_smooth_window,
            )
        except Exception as e:
            if self.verbose:
                print(f"⚠️ [TTS] GPT-SoVITS 延迟初始化失败: {e}")
            self.gpt = None

    def _sanitize_tts_text(self, text: str) -> str:
        t = (text or "").strip()
        if not t:
            return ""
        t = self._cmd_re.sub("", t)
        t = self._emo_tag_any_re.sub("", t)
        return t.strip()

    def _has_pending_output(self) -> bool:
        # 流式回复在 stop_stream 前允许短暂“队列见底”，这时还不能判定为彻底播完。
        return (
            self._stream_buffer is not None
            or (not self._q.empty())
            or (not self._audio_q.empty())
        )

    def _ensure_worker(self):
        if not self._worker_task or self._worker_task.done():
            self._worker_task = asyncio.create_task(
                self._synthesis_loop()
            )  # 改名：合成循环
        if not self._player_task or self._player_task.done():
            self._player_task = asyncio.create_task(
                self._player_loop()
            )  # 新增：播放循环

    def _utterance_display_ms(self, item: AudioItem, audio_sec: float) -> int:
        linger_ms = int(max(0.0, float(self.text_linger_sec)) * 1000)
        audio_ms = int(max(0.0, float(audio_sec)) * 1000)
        return max(audio_ms + linger_ms, 400)

    async def _emit_utterance(self, item: AudioItem, display_ms: int) -> None:
        text = str(item.text_for_bubble or "").strip()
        if not text:
            return
        if item.append_ui and self.line_sender:
            await self.line_sender(text)
        if item.show_bubble and self.bubble_sender:
            await self.bubble_sender(text, item.emotion, display_ms)

    def _resolve_tail_padding(self, item: AudioItem) -> float:
        padding = float(getattr(item, "tail_padding", self.final_pause_sec) or 0.0)
        padding = max(0.0, padding)

        # 同一轮里已经明确还有后续音频时，尽量缩短句间停顿；
        # 真正收尾时仍保留更稳妥的尾缓冲。
        if padding <= self.segment_pause_sec:
            return padding
        if not self._audio_q.empty() or not self._q.empty():
            return self.segment_pause_sec
        return padding

    def _switch_to(self, backend: str, reason: str = ""):
        if backend == self._active:
            return
        self._active = backend
        if self.verbose:
            label = {
                "gpt": "GPT-SoVITS",
                "cloud": f"Cloud-TTS({(self.provider_config or {}).get('provider', 'cloud')})",
                "edge": "Edge-TTS",
            }.get(backend, backend)
            print(f"🔁 [TTS] 切换后端 -> {label} ({reason})")

    def apply_sources_config(self, sources: Optional[list[dict]]) -> dict:
        """Hot-apply an ordered list of TTS sources (priority = list order)."""
        cleaned: list[dict] = []
        backends: dict[str, CloudTTS] = {}
        valid_types = {"edge", "openai_compatible", "fish_audio", "gptsovits", "custom_http"}
        for idx, item in enumerate(sources or []):
            if not isinstance(item, dict):
                continue
            src_type = str(item.get("type") or "edge").strip().lower()
            if src_type not in valid_types:
                continue
            src_id = str(item.get("id") or f"tts_{idx}").strip() or f"tts_{idx}"
            entry = {
                "id": src_id,
                "name": str(item.get("name") or src_id).strip() or src_id,
                "type": src_type,
                "enabled": bool(item.get("enabled", True)),
                "voice": str(item.get("voice") or "").strip(),
                "rate": str(item.get("rate") or "+0%").strip() or "+0%",
                "api_base": str(item.get("api_base") or "").strip(),
                "api_key": str(item.get("api_key") or "").strip(),
                "model": str(item.get("model") or "").strip(),
                "speed": float(item.get("speed") or 1.0),
                "method": str(item.get("method") or "POST").strip().upper(),
                "headers_json": str(item.get("headers_json") or "").strip(),
                "body_template": str(item.get("body_template") or "").strip(),
            }
            cleaned.append(entry)
            if src_type in {"openai_compatible", "fish_audio", "custom_http"}:
                backends[src_id] = CloudTTS(
                    provider=src_type,
                    api_base=entry["api_base"],
                    api_key=entry["api_key"],
                    model=entry["model"],
                    voice=entry["voice"],
                    speed=entry["speed"],
                    method=entry["method"],
                    headers_json=entry["headers_json"],
                    body_template=entry["body_template"],
                    max_chars=getattr(self.edge, "max_chars", 250),
                    player_delegate=self.edge,
                )
            elif src_type == "edge" and entry["enabled"]:
                if entry["voice"]:
                    self.edge.voice = entry["voice"]
                if entry["rate"]:
                    self.edge.rate = entry["rate"]
            elif src_type == "gptsovits" and entry["enabled"] and entry["api_base"]:
                import os as _os

                _os.environ["GPTSOVITS_BASE"] = entry["api_base"]
        self.sources = cleaned
        self._source_backends = backends
        first_enabled = next((s for s in cleaned if s["enabled"]), None)
        if first_enabled:
            target = (
                "gpt"
                if first_enabled["type"] == "gptsovits"
                else ("edge" if first_enabled["type"] == "edge" else "cloud")
            )
            self._switch_to(target, f"主来源: {first_enabled['name']}")
        return self.tts_status()

    async def _synthesize_from_source(
        self,
        source: dict,
        clean_text: str,
        emotion: Optional[str] = None,
        *,
        allow_gpt_probe: bool = True,
    ) -> tuple[Optional[str], float, Optional[object], str]:
        src_type = source.get("type")
        src_id = source.get("id", "")
        src_name = source.get("name", src_id)

        if src_type == "edge":
            prev_voice, prev_rate = self.edge.voice, self.edge.rate
            try:
                if source.get("voice"):
                    self.edge.voice = str(source["voice"])
                if source.get("rate"):
                    self.edge.rate = str(source["rate"])
                path, dur = await self.edge.synthesize(clean_text)
                if path:
                    return path, dur, self.edge, ""
                return None, 0.0, None, f"{src_name}: Edge-TTS 合成失败"
            finally:
                self.edge.voice, self.edge.rate = prev_voice, prev_rate

        if src_type in {"openai_compatible", "fish_audio", "custom_http"}:
            backend = self._source_backends.get(src_id)
            if backend is None:
                return None, 0.0, None, f"{src_name}: 后端未初始化"
            if not backend.ready:
                return None, 0.0, None, f"{src_name}: 缺少 API Key 或接口配置"
            path, dur = await backend.synthesize(clean_text, emotion)
            if path:
                return path, dur, backend, ""
            return None, 0.0, None, f"{src_name}: {backend.last_error or '合成失败'}"

        if src_type == "gptsovits":
            if source.get("api_base"):
                import os as _os

                _os.environ["GPTSOVITS_BASE"] = str(source["api_base"])
            if allow_gpt_probe and self.role_tts_config:
                prev_enabled = self.enabled
                try:
                    self.enabled = True
                    self.probe_role_tts()
                finally:
                    self.enabled = prev_enabled
            if self.gpt and getattr(self.gpt, "ready", False):
                text_to_speak = clean_text
                if (
                    TTS_AUTO_TRANSLATE
                    and len(clean_text) > 1
                    and self._current_prompt_lang() in {"ja", "jp", "japanese"}
                ):
                    jp = await self._translate_to_jp(clean_text)
                    if jp and len(jp) > 1:
                        text_to_speak = jp
                path, dur = await self.gpt.synthesize(text_to_speak, emotion)
                if path:
                    return path, dur, self.gpt, ""
                return None, 0.0, None, f"{src_name}: GPT-SoVITS 合成失败"
            return None, 0.0, None, f"{src_name}: {self._last_probe_error or 'GPT-SoVITS 服务未运行'}"

        return None, 0.0, None, f"{src_name}: 未知来源类型 {src_type}"

    async def _synthesize_via_sources_chain(
        self,
        clean_text: str,
        emotion: Optional[str] = None,
        *,
        source_id: Optional[str] = None,
    ) -> tuple[Optional[str], float, Optional[object]]:
        self._last_source_error = ""
        if source_id:
            target = next((s for s in self.sources if s["id"] == source_id), None)
            if target is None:
                self._last_source_error = f"未找到指定 TTS 来源: {source_id}"
                return None, 0.0, None
            path, dur, backend, err = await self._synthesize_from_source(
                target, clean_text, emotion
            )
            if path:
                self._last_used_source = target["name"]
                return path, dur, backend
            self._last_source_error = err
            return None, 0.0, None

        errors: list[str] = []
        enabled_list = [s for s in self.sources if s.get("enabled")]
        if not enabled_list:
            self._last_source_error = "当前没有启用的 TTS 来源"
            return None, 0.0, None

        for src in enabled_list:
            path, dur, backend, err = await self._synthesize_from_source(
                src, clean_text, emotion
            )
            if path:
                self._last_used_source = src["name"]
                self._last_fallback_reason = "；".join(errors) if errors else ""
                return path, dur, backend
            if err:
                errors.append(err)
        self._last_source_error = "；".join(errors) or "所有已启用的 TTS 来源均合成失败"
        return None, 0.0, None

    def apply_provider_config(self, cfg: Optional[dict] = None) -> dict:
        """Hot-apply user-selected TTS provider & model configuration."""
        raw = dict(cfg) if isinstance(cfg, dict) else {}
        provider = str(raw.get("provider") or "auto").strip().lower()
        if provider not in {"auto", "edge", "openai_compatible", "fish_audio", "gptsovits"}:
            provider = "auto"
        self.provider_config = dict(raw, provider=provider)

        edge_voice = str(raw.get("edge_voice") or "").strip()
        if edge_voice:
            self.edge.voice = edge_voice
        edge_rate = str(raw.get("edge_rate") or "").strip()
        if edge_rate:
            self.edge.rate = edge_rate

        if provider in {"openai_compatible", "fish_audio"}:
            default_base = (
                "https://api.fish.audio"
                if provider == "fish_audio"
                else "https://api.siliconflow.cn/v1"
            )
            default_model = (
                "s1" if provider == "fish_audio" else "FunAudioLLM/CosyVoice2-0.5B"
            )
            self.cloud = CloudTTS(
                provider=provider,
                api_base=str(raw.get("cloud_api_base") or default_base).strip(),
                api_key=str(raw.get("cloud_api_key") or "").strip(),
                model=str(raw.get("cloud_model") or default_model).strip(),
                voice=str(raw.get("cloud_voice") or "").strip(),
                speed=float(raw.get("cloud_speed") or 1.0),
                max_chars=getattr(self.edge, "max_chars", 250),
                player_delegate=self.edge,
            )
            if self.cloud.ready:
                self._switch_to("cloud", f"已切换至云端 TTS ({provider})")
            else:
                self._switch_to("edge", "云端 TTS 未填写 API Key，暂用 Edge-TTS")
        else:
            self.cloud = None
            if provider == "edge":
                self._switch_to("edge", "已指定 Edge-TTS")
            elif provider in {"auto", "gptsovits"}:
                gpt_base = str(raw.get("gpt_api_base") or "").strip()
                if gpt_base:
                    import os as _os

                    _os.environ["GPTSOVITS_BASE"] = gpt_base
                if self.role_tts_config:
                    self.apply_role_tts_config(self.role_tts_config)
                elif provider == "auto":
                    self._switch_to("edge", "等待角色 TTS 配置")
        return self.tts_status()

    def apply_role_tts_config(self, cfg: Optional[dict] = None):
        cfg = cfg if isinstance(cfg, dict) else {}
        self.role_tts_config = cfg
        provider = str((self.provider_config or {}).get("provider") or "auto").strip().lower()
        if provider in {"openai_compatible", "fish_audio"}:
            if self.cloud and self.cloud.ready:
                self._switch_to("cloud", f"云端 TTS ({provider})")
            else:
                self._switch_to("edge", "云端 TTS 未就绪")
            return
        if provider == "edge":
            self._switch_to("edge", "已指定 Edge-TTS")
            return
        if not self.enabled:
            self._last_probe_at = 0.0
            self._switch_to("edge", "语音已关闭")
            return
        if cfg.get("enabled"):
            self._ensure_gpt_instance()
        if self.gpt and hasattr(self.gpt, "apply_runtime_config"):
            self.gpt.apply_runtime_config(cfg)
            self._last_probe_at = time.time()
            self._last_probe_error = str(getattr(self.gpt, "last_error", "") or "")
            if cfg.get("enabled") and getattr(self.gpt, "ready", False):
                self._fallback_warned = False
                self._last_fallback_reason = ""
                self._switch_to("gpt", "角色TTS配置生效")
                return
        if cfg.get("enabled"):
            reason = self._last_probe_error or "GPT-SoVITS 当前未就绪"
            self._last_fallback_reason = reason
            if self.verbose and not self._fallback_warned:
                print(f"⚠️ [TTS] 角色TTS已启用，但 {reason}，回退到 Edge-TTS")
                self._fallback_warned = True
        self._switch_to("edge", "角色TTS未就绪")

    def probe_role_tts(self, *, force: bool = False) -> dict:
        cfg = self.role_tts_config if isinstance(self.role_tts_config, dict) else {}
        if not self.enabled or not cfg.get("enabled"):
            return self.tts_status()
        now = time.time()
        if (
            not force
            and self._active == "gpt"
            and getattr(self.gpt, "ready", False)
        ):
            return self.tts_status()
        if (
            not force
            and self._last_probe_at
            and now - self._last_probe_at < self._probe_interval_sec
        ):
            return self.tts_status()
        self.apply_role_tts_config(cfg)
        return self.tts_status()

    def tts_status(self) -> dict:
        cfg = self.role_tts_config if isinstance(self.role_tts_config, dict) else {}
        provider = str((self.provider_config or {}).get("provider") or "auto").strip().lower()
        enabled = bool(cfg.get("enabled"))
        gpt_ready = bool(self.gpt and getattr(self.gpt, "ready", False))
        cloud_ready = bool(self.cloud and self.cloud.ready)
        backend = self._active
        fallback = (
            provider in {"auto", "gptsovits"} and enabled and backend != "gpt"
        ) or (
            provider in {"openai_compatible", "fish_audio"} and backend != "cloud"
        )
        return {
            "enabled": enabled,
            "provider": provider,
            "backend": backend,
            "display": self._last_used_source or ("edge(fallback)" if fallback else backend),
            "gpt_ready": gpt_ready,
            "cloud_ready": cloud_ready,
            "cloud_error": str(self._last_source_error or getattr(self.cloud, "last_error", "") or ""),
            "last_used_source": self._last_used_source,
            "enabled_sources_count": sum(1 for s in self.sources if s.get("enabled")),
            "edge_voice": str(getattr(self.edge, "voice", "") or ""),
            "edge_rate": str(getattr(self.edge, "rate", "+0%") or "+0%"),
            "reason": self._last_fallback_reason if (fallback or self._last_fallback_reason) else "",
            "last_error": self._last_source_error or self._last_probe_error,
            "last_probe_at": self._last_probe_at,
        }

    def _current_prompt_lang(self) -> str:
        cfg = self.role_tts_config if isinstance(self.role_tts_config, dict) else {}
        return str(cfg.get("prompt_lang") or "ja").strip().lower()

    async def _translate_to_jp(self, text: str) -> str:
        if not text or not chat_with_ai:
            return text
        try:
            prompt = f"""
Task: Convert input text into **natural, spoken Japanese** (Anime girl style).
Rules:
1. Translate Chinese/English sentences to natural Japanese.
2. Keep the meaning and length close to the original. Do not add fillers, explanations, or extra commentary.
3. **CRITICAL**: Convert English terms/names (Python, API) to **Katakana** (パイソン, エーピーアイ).
4. Tone: cute, casual.
5. Output only the translated Japanese text. No labels, no quotes, no markdown.
Input: "{text}"
Output:
"""
            jp_text = await asyncio.to_thread(
                chat_with_ai,
                [{"role": "user", "content": prompt}],
                task_type="translation",
                caller="tts_translate",
            )
            return self._clean_translated_text(jp_text)
        except Exception:
            return text

    def _clean_translated_text(self, text: str) -> str:
        raw = str(text or "").replace("\r", "\n").strip()
        if not raw:
            return ""
        raw = re.sub(r"```(?:\w+)?\n?|```", "", raw)
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        if not lines:
            return ""
        cleaned: list[str] = []
        skip_prefixes = (
            "input:",
            "input：",
            "原文:",
            "原文：",
            "输入:",
            "输入：",
            "text:",
            "text：",
        )
        label_re = re.compile(
            r"^(?:output|translation|translated text|japanese|jp|ja|日文|翻译|翻訳|訳文|出力|结果)\s*[:：]\s*",
            flags=re.IGNORECASE,
        )
        for line in lines:
            low = line.lower()
            if low.startswith(skip_prefixes):
                continue
            line = label_re.sub("", line).strip()
            line = line.strip(" \"'“”‘’「」『』")
            if not line:
                continue
            cleaned.append(line)
        if not cleaned:
            return re.sub(r"\s+", " ", raw).strip(" \"'“”‘’「」『』")
        return "\n".join(cleaned).strip()

    # ==================== 接口逻辑 ====================

    async def synthesize_once(
        self,
        text: str,
        emotion: Optional[str] = None,
        *,
        ignore_desktop_mute: bool = False,
        source_id: Optional[str] = None,
    ) -> tuple[Optional[str], float]:
        if not self.enabled and not ignore_desktop_mute:
            return None, 0.0
        clean = self._sanitize_tts_text(text)
        if not clean:
            return None, 0.0

        if self.sources:
            path, duration, _backend = await self._synthesize_via_sources_chain(
                clean, emotion, source_id=source_id
            )
            return path, duration

        provider = str((self.provider_config or {}).get("provider") or "auto").strip().lower()

        if provider in {"openai_compatible", "fish_audio"} and self.cloud and self.cloud.ready:
            path, duration = await self.cloud.synthesize(clean, emotion)
            if path:
                return path, duration
            self._last_fallback_reason = self.cloud.last_error or "云端 TTS 合成失败"

        if provider == "edge":
            return await self.edge.synthesize(clean)

        if self.enabled or provider == "gptsovits":
            self.probe_role_tts()
            text_to_speak = clean
            if (
                self.gpt
                and self._active == "gpt"
                and TTS_AUTO_TRANSLATE
                and len(clean) > 1
                and self._current_prompt_lang() in {"ja", "jp", "japanese"}
            ):
                jp = await self._translate_to_jp(clean)
                if jp and len(jp) > 1:
                    text_to_speak = jp

            if self.gpt and self._active == "gpt":
                path, duration = await self.gpt.synthesize(text_to_speak, emotion)
                if path:
                    return path, duration
                self._switch_to("edge", "GPT外发合成失败")

        return await self.edge.synthesize(clean)

    def start_stream(self, *, append_ui: bool = False):
        self._ensure_worker()
        self._current_stream_id += 1
        self._interrupt_event.set()  # 打断旧的
        self._stream_append_ui = bool(append_ui)

        # 清空所有队列
        while not self._q.empty():
            self._q.get_nowait()
            self._q.task_done()
        while not self._audio_q.empty():
            item = self._audio_q.get_nowait()
            # 尝试删除未播放的文件
            try:
                import os

                if os.path.exists(item.audio_path):
                    os.remove(item.audio_path)
            except:
                pass
            self._audio_q.task_done()

        self._stream_buffer = StreamSentenceBuffer(
            max_chars=self.chunk_chars_default if self.split_long_default else None
        )
        if self.verbose:
            print(f"🌊 [TTS] 流式会话开始 ID={self._current_stream_id}")

    async def feed_stream(self, chunk: str, emotion: Optional[str] = None):
        if self._stream_buffer is None:
            self.start_stream(append_ui=self._stream_append_ui)
        for sentence in self._stream_buffer.feed(chunk):
            await self._add_stream_item(sentence, emotion)

    async def stop_stream(self, emotion: Optional[str] = None):
        if self._stream_buffer:
            for sentence in self._stream_buffer.close():
                await self._add_stream_item(sentence, emotion)
            self._stream_buffer = None

    async def _add_stream_item(self, text: str, emotion: str | None):
        clean = self._sanitize_tts_text(text)
        if not clean:
            return
        item = SpeakItem(
            text=clean,
            emotion=emotion,
            interrupt=False,
            split_long=self.split_long_default,
            chunk_chars=self.chunk_chars_default,
            show_bubble=True,
            append_ui=self._stream_append_ui,
        )
        await self._q.put(item)

    async def say(
        self,
        text: str,
        emotion: Optional[str] = None,
        *,
        interrupt: bool = True,
        split_long=None,
        chunk_chars=None,
        show_bubble=True,
        append_ui=False,
    ):
        if not self.enabled:
            if append_ui and self.line_sender:
                parts = _split_text(
                    self._sanitize_tts_text(text),
                    int(self.chunk_chars_default if chunk_chars is None else chunk_chars),
                )
                for part in parts:
                    await self.line_sender(part)
            return
        text = self._sanitize_tts_text(text)
        if not text:
            return
        self._ensure_worker()

        if interrupt:
            if self.verbose:
                print("🛑 [TTS] 收到打断请求")
            self._interrupt_event.set()
            # 立即停止当前声音
            await stop_sound()

            self._current_stream_id += 1
            self._stream_buffer = None

        item = SpeakItem(
            text=text,
            emotion=emotion,
            interrupt=interrupt,
            split_long=self.split_long_default
            if split_long is None
            else bool(split_long),
            chunk_chars=self.chunk_chars_default
            if chunk_chars is None
            else int(chunk_chars),
            show_bubble=show_bubble,
            append_ui=bool(append_ui),
            stream_id=self._current_stream_id,
        )
        await self._q.put(item)

    # ==================== 🧵 线程 1: 翻译与合成 (生产者) ====================
    async def _synthesis_loop(self):
        print("🔧 [TTS Synthesis] 合成线程启动")
        while True:
            try:
                item = await self._q.get()

                if item.stream_id and item.stream_id != self._current_stream_id:
                    self._q.task_done()
                    continue

                if not self.enabled:
                    self._q.task_done()
                    while not self._audio_q.empty():
                        try:
                            self._audio_q.get_nowait()
                            self._audio_q.task_done()
                        except Exception:
                            break
                    continue

                # 处理打断逻辑
                if item.interrupt:
                    while not self._q.empty():
                        self._q.get_nowait()
                        self._q.task_done()
                    while not self._audio_q.empty():
                        self._audio_q.get_nowait()
                        self._audio_q.task_done()

                self._interrupt_event.clear()

                segments = [item.text]
                if item.split_long:
                    segments = _split_text(item.text, item.chunk_chars) or [item.text]

                for idx, seg in enumerate(segments):
                    if item.stream_id and item.stream_id != self._current_stream_id:
                        break
                    if self._interrupt_event.is_set():
                        break
                    is_last_segment = idx == (len(segments) - 1)
                    tail_padding = (
                        self.final_pause_sec
                        if is_last_segment
                        else self.segment_pause_sec
                    )

                    # 1. 准备文本 (中译日)
                    text_to_speak = seg
                    if (
                        self.gpt
                        and self._active == "gpt"
                        and TTS_AUTO_TRANSLATE
                        and len(seg) > 1
                        and self._current_prompt_lang() in {"ja", "jp", "japanese"}
                    ):
                        jp = await self._translate_to_jp(seg)
                        if jp and len(jp) > 1:
                            if self.verbose:
                                print(f"🈯 [TTS] 翻译: {seg[:10]} -> {jp[:10]}")
                            text_to_speak = jp

                    # 2. 合成音频 (不播放)
                    audio_path = None
                    duration = 0.0
                    backend = None
                    if self.sources:
                        path, dur, used_backend = await self._synthesize_via_sources_chain(
                            seg, item.emotion
                        )
                        if path and used_backend is not None:
                            audio_path = path
                            duration = dur
                            backend = used_backend
                    else:
                        provider = str((self.provider_config or {}).get("provider") or "auto").strip().lower()

                        # 尝试云端 TTS
                        if (
                            provider in {"openai_compatible", "fish_audio"}
                            and self.cloud
                            and self.cloud.ready
                        ):
                            path, dur = await self.cloud.synthesize(seg, item.emotion)
                            if path:
                                audio_path = path
                                duration = dur
                                backend = self.cloud
                            else:
                                self._last_fallback_reason = self.cloud.last_error or "云端TTS合成失败"

                        # 尝试 GPT
                        if not audio_path and provider in {"auto", "gptsovits"} and self.gpt and self._active == "gpt":
                            path, dur = await self.gpt.synthesize(
                                text_to_speak, item.emotion
                            )
                            if path:
                                audio_path = path
                                duration = dur
                                backend = self.gpt
                            else:
                                self._switch_to("edge", "GPT生成失败")
                                text_to_speak = seg  # 回退中文

                        # 尝试 Edge
                        if not audio_path and (not self._interrupt_event.is_set()):
                            if self._active != "edge":
                                self._switch_to("edge")
                            path, dur = await self.edge.synthesize(seg)  # Edge读中文
                            if path:
                                audio_path = path
                                duration = dur
                                backend = self.edge

                    # 健康上报：合成成功或失败（用户主动打断不算失败）
                    if audio_path:
                        self._report_tts_health(ok=True)
                    elif not self._interrupt_event.is_set():
                        self._report_tts_health(ok=False)

                    # 3. 推入音频队列 (如果生成成功)
                    if audio_path:
                        audio_item = AudioItem(
                            audio_path=audio_path,
                            duration=duration,
                            text_for_bubble=seg,  # 气泡显示原文
                            emotion=item.emotion,
                            backend=backend,
                            tail_padding=tail_padding,
                            show_bubble=item.show_bubble,
                            append_ui=item.append_ui,
                            stream_id=item.stream_id,
                        )
                        await self._audio_q.put(audio_item)
                        if self.verbose:
                            print(f"📦 [TTS] 音频已入队 ({duration:.1f}s)")

                    # 如果全部生成失败，推入一个"静默"项用于显示气泡
                    elif not self._interrupt_event.is_set():
                        # 兜底：只显示气泡
                        est_dur = max(2.0, len(seg) * 0.3)
                        await self._audio_q.put(
                            AudioItem(
                                None,
                                est_dur,
                                seg,
                                item.emotion,
                                None,
                                tail_padding=tail_padding,
                                show_bubble=item.show_bubble,
                                append_ui=item.append_ui,
                                stream_id=item.stream_id,
                            )
                        )

                self._q.task_done()
            except Exception as e:
                print(f"💥 [Synthesis] 错误: {e}")
                await asyncio.sleep(1)

    # ==================== 🧵 线程 2: 播放与气泡 (消费者) ====================
    async def _player_loop(self):
        print("🔊 [TTS Player] 播放线程启动")
        while True:
            try:
                # 获取下一个待播放的音频
                item: AudioItem = await self._audio_q.get()

                if item.stream_id and item.stream_id != self._current_stream_id:
                    if item.audio_path:
                        try:
                            import os

                            if os.path.exists(item.audio_path):
                                os.remove(item.audio_path)
                        except Exception:
                            pass
                    self._audio_q.task_done()
                    continue

                # 再次检查打断
                if self._interrupt_event.is_set():
                    if item.audio_path:
                        try:
                            import os

                            if os.path.exists(item.audio_path):
                                os.remove(item.audio_path)
                        except:
                            pass
                    self._audio_q.task_done()
                    continue

                if self.sm:
                    await self.sm.set_state(AgentState.SPEAKING, backend=self._active)

                if item.audio_path and item.backend:
                    # play_audio_file 里可能先做口型分析；气泡必须等播放指令发出后再计时。
                    await item.backend.play_audio_file(
                        item.audio_path, self._interrupt_event, item.emotion
                    )

                    # TTS 核心规则：
                    # 1) 文本分段是为了流水线合成/连续播，不能等整段合成完才开口；
                    # 2) 段间等待与气泡时长都以真实音频时长为准，不要用字数估算拖慢下一段。
                    audio_sec = max(0.0, float(item.duration or 0.0))
                    display_ms = self._utterance_display_ms(item, audio_sec)
                    wait_time = max(
                        audio_sec + self._resolve_tail_padding(item),
                        display_ms / 1000.0,
                    )
                    await self._emit_utterance(item, display_ms)

                    # 中间段短停顿、收尾段更稳；文字略长于语音，上一句结束再发下一句。
                    slept = 0.0
                    while slept < wait_time:
                        if self._interrupt_event.is_set():
                            try:
                                from modules.live2d import stop_sound

                                await stop_sound()
                            except Exception:
                                pass
                            break
                        await asyncio.sleep(0.1)
                        slept += 0.1
                else:
                    # 合成失败的静默兜底：按字数估一段时长，至少保证气泡可见。
                    from modules.text_lip_sync import estimate_text_speech_duration

                    speech_ms = int(
                        estimate_text_speech_duration(item.text_for_bubble) * 1000
                    ) + 450
                    read_ms = estimate_bubble_display_ms(item.text_for_bubble)
                    ms = max(speech_ms, int(read_ms))
                    ms = max(1800, min(ms, 12000))
                    display_ms = max(ms, self._utterance_display_ms(item, ms / 1000.0))
                    await self._emit_utterance(item, display_ms)
                    await asyncio.sleep(display_ms / 1000.0)

                # 任务完成
                self._audio_q.task_done()

                # 检查是否全部播完且没有新任务
                if (not self._has_pending_output()) and not self._interrupt_event.is_set():
                    # 给下一段极短的合成/入队留一点缓冲，避免段与段之间误判为彻底结束。
                    await asyncio.sleep(0.25)
                if (not self._has_pending_output()) and not self._interrupt_event.is_set():
                    if self.verbose:
                        print("✅ [TTS Player] 队列清空，返回空闲状态")
                    if self.sm:
                        await self.sm.set_state(AgentState.IDLE, reason="all_done")
                    if self.go_idle_fn:
                        try:
                            import config
                            linger = float(getattr(config, "TTS_EMOTION_LINGER_SEC", 15.0) or 0.0)
                        except Exception:
                            linger = 15.0
                        if linger > 0:
                            async def _delayed_go_idle(delay: float):
                                await asyncio.sleep(delay)
                                if self.sm and self.sm.state != AgentState.IDLE:
                                    return
                                try:
                                    await self.go_idle_fn()
                                except Exception:
                                    pass
                            asyncio.create_task(_delayed_go_idle(linger))
                        else:
                            await self.go_idle_fn()

            except Exception as e:
                print(f"💥 [Player] 错误: {e}")
                await asyncio.sleep(1)
