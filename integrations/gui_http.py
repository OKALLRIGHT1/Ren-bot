from __future__ import annotations

from modules.motion_names import normalize_motion_name, is_generic_motion_group, iter_motion_groups
import asyncio
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from aiohttp import web
from integrations.gui_media import GuiMediaRegistry, MediaTicketError
from modules.runtime_settings import RuntimeSettingsError, edit_runtime_settings
from modules.paths import data_path, memory_dir
from modules.security_redaction import is_secret_setting


LIVE2D_ACTIVITY_SOURCE = "live2d-tauri"


class GuiHttpServer:
    SECRET_MASK = "__LIVE2D_SECRET_MASK__"
    PORT_FALLBACK_COUNT = 8

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8097,
        path_prefix: str = "/gui",
        logger: Optional[Any] = None,
        app_ref: Optional[Any] = None,
        access_token: str = "",
        media_registry: Optional[GuiMediaRegistry] = None,
    ):
        self.host = str(host or "127.0.0.1").strip() or "127.0.0.1"
        self.port = int(port)
        self.path_prefix = self._normalize_prefix(path_prefix)
        self.logger = logger
        self.app_ref = app_ref
        self.access_token = str(access_token or "").strip()
        self._settings_version_key = secrets.token_bytes(32)
        self.media_registry = media_registry or GuiMediaRegistry()
        self._started_ts = time.time()
        self._login_failures: Dict[str, list[float]] = {}
        self._webui_dist_dir = Path(__file__).resolve().parent.parent / "webui" / "dist"

        self._thread: Optional[threading.Thread] = None
        self._server_loop: Optional[asyncio.AbstractEventLoop] = None
        self._runner: Optional[web.AppRunner] = None
        self._site: Optional[web.TCPSite] = None
        self._ready = threading.Event()
        self._start_error: Optional[BaseException] = None

    @staticmethod
    def _normalize_prefix(path_prefix: str) -> str:
        value = str(path_prefix or "/gui").strip() or "/gui"
        if not value.startswith("/"):
            value = "/" + value
        return value.rstrip("/") or "/"

    def _api_path(self, suffix: str) -> str:
        trimmed = str(suffix or "").strip()
        if not trimmed.startswith("/"):
            trimmed = "/" + trimmed
        if self.path_prefix == "/":
            return trimmed
        return f"{self.path_prefix}{trimmed}"

    def _http_url(self) -> str:
        return f"http://{self.host}:{self.port}{self.path_prefix}"

    def activity_ingest_url(self) -> str:
        return f"{self._http_url()}/activity-ingest"

    def _candidate_ports(self) -> list[int]:
        if self.port <= 0:
            return [self.port]
        max_port = 65535
        candidates = [self.port]
        for offset in range(1, self.PORT_FALLBACK_COUNT + 1):
            candidate = self.port + offset
            if candidate <= max_port:
                candidates.append(candidate)
        candidates.append(0)
        return candidates

    def _apply_bound_port(self, requested_port: int) -> None:
        if requested_port != 0 or self._site is None:
            return
        server = getattr(self._site, "_server", None)
        sockets = getattr(server, "sockets", None) or []
        if not sockets:
            return
        try:
            self.port = int(sockets[0].getsockname()[1])
        except Exception:
            self.port = requested_port

    @staticmethod
    def _json_response(payload: Dict[str, Any], status: int = 200) -> web.Response:
        return web.json_response(
            payload, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False)
        )

    def _cors_headers(self, request: web.Request, response: web.StreamResponse) -> None:
        origin = str(request.headers.get("Origin") or "").strip()
        if self._origin_allowed(origin):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
        elif not origin:
            response.headers["Access-Control-Allow-Origin"] = f"http://{self.host}:{self.port}"
        response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type,Authorization,X-GUI-Token,X-Runtime-Settings-Version"

    def _origin_allowed(self, origin: str) -> bool:
        if not origin:
            return False
        try:
            parsed = urlparse(origin)
        except Exception:
            return False
        if parsed.scheme not in {"http", "https"}:
            return False
        if (
            parsed.username
            or parsed.password
            or parsed.params
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            return False
        hostname = (parsed.hostname or "").strip().lower()
        if hostname not in {"127.0.0.1", "localhost", "::1", str(self.host).lower()}:
            return False
        default_port = 443 if parsed.scheme == "https" else 80
        try:
            origin_port = parsed.port
        except ValueError:
            return False
        resolved_port = int(origin_port or default_port)
        return resolved_port in {int(self.port), 5173}

    WEBUI_COOKIE_NAME = "suzu_webui_session"
    WEBUI_SESSION_TTL_SEC = 7 * 86400

    @staticmethod
    def _is_loopback_ip(raw_ip: str) -> bool:
        val = str(raw_ip or "").strip().strip("[]")
        if not val:
            return False
        if val.lower() == "localhost":
            return True
        try:
            return ipaddress.ip_address(val).is_loopback
        except ValueError:
            return False

    @classmethod
    def _is_truly_local_request(cls, request: web.Request) -> bool:
        """Return True ONLY for direct local loopback browsers.

        Crucially returns False when traffic arrives through a local reverse proxy
        or tunnel (frp / SakuraFrp / Cloudflare Tunnel / nginx), where request.remote
        is 127.0.0.1 but Host is a remote domain or X-Forwarded-For / CF-Connecting-IP
        contains a remote client IP.
        """
        peer = str(getattr(request, "remote", "") or "").strip()
        if not cls._is_loopback_ip(peer):
            return False

        # Any proxy forwarding header with non-loopback client marks request as remote
        for hdr in ("CF-Connecting-IP", "True-Client-IP", "X-Real-IP", "X-Forwarded-For", "Forwarded"):
            raw_hdr = str(request.headers.get(hdr) or "").strip()
            if not raw_hdr:
                continue
            if hdr == "Forwarded":
                return False
            first_ip = raw_hdr.split(",")[0].strip()
            if not cls._is_loopback_ip(first_ip):
                return False

        raw_host = str(request.headers.get("Host") or "").strip()
        if raw_host:
            host_only = raw_host
            if host_only.startswith("["):
                host_only = host_only.split("]", 1)[0].lstrip("[")
            elif ":" in host_only:
                host_only = host_only.rsplit(":", 1)[0]
            if not cls._is_loopback_ip(host_only):
                return False
        return True

    def _effective_webui_token(self) -> str:
        from services.gui_api.monitor_service import get_effective_webui_remote_token

        return get_effective_webui_remote_token(self.access_token)

    def _token_fingerprint(self) -> str:
        tok = self._effective_webui_token()
        return hashlib.sha256(tok.encode("utf-8")).hexdigest()[:16] if tok else "none"

    def _sign_webui_session(self, *, is_local: bool) -> str:
        exp = int(time.time()) + self.WEBUI_SESSION_TTL_SEC
        scope = "local" if is_local else "remote"
        fp = self._token_fingerprint()
        payload = f"{scope}.{exp}.{fp}"
        sig = hmac.new(
            self._settings_version_key, payload.encode("utf-8"), hashlib.sha256
        ).hexdigest()[:32]
        return f"{payload}.{sig}"

    def _has_valid_session_cookie(self, request: web.Request) -> bool:
        cookie = str(request.cookies.get(self.WEBUI_COOKIE_NAME) or "").strip()
        if not cookie:
            return False
        parts = cookie.split(".")
        if len(parts) != 4:
            return False
        scope, exp_str, fp, sig = parts
        try:
            exp = int(exp_str)
        except ValueError:
            return False
        if exp < int(time.time()):
            return False
        # Remote requests cannot reuse a local-only bootstrap cookie; token rotation invalidates all remote cookies
        if not self._is_truly_local_request(request) and scope != "remote":
            return False
        if fp != self._token_fingerprint():
            return False
        payload = f"{scope}.{exp_str}.{fp}"
        expected = hmac.new(
            self._settings_version_key, payload.encode("utf-8"), hashlib.sha256
        ).hexdigest()[:32]
        return secrets.compare_digest(sig, expected)

    def _set_session_cookie(
        self, request: web.Request, response: web.StreamResponse, *, is_local: bool
    ) -> None:
        is_https = (
            request.scheme == "https"
            or str(request.headers.get("X-Forwarded-Proto") or "").lower() == "https"
        )
        response.set_cookie(
            self.WEBUI_COOKIE_NAME,
            self._sign_webui_session(is_local=is_local),
            max_age=self.WEBUI_SESSION_TTL_SEC,
            path="/",
            httponly=True,
            samesite="Lax",
            secure=is_https,
        )

    def _is_public_webui_route(self, request: web.Request) -> bool:
        path = str(request.path or "")
        if path in {"/", "/webui", "/webui/"} or path.startswith("/webui/"):
            return True
        if path in {
            self._api_path("/health"),
            self._api_path("/auth/status"),
            self._api_path("/auth/local-bootstrap"),
            self._api_path("/auth/login"),
            self._api_path("/auth/logout"),
        }:
            return True
        return False

    def _extract_token(self, request: web.Request) -> str:
        header_token = str(request.headers.get("X-GUI-Token") or "").strip()
        if header_token:
            return header_token
        auth = str(request.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return ""

    def _request_authorized(self, request: web.Request) -> bool:
        if self._is_public_webui_route(request):
            return True
        if self._has_valid_session_cookie(request):
            return True
        provided = self._extract_token(request)
        if not provided:
            return False
        if self.access_token and secrets.compare_digest(provided, self.access_token):
            return True
        remote_tok = self._effective_webui_token()
        if remote_tok and secrets.compare_digest(provided, remote_tok):
            return True
        return False

    @web.middleware
    async def _cors_middleware(self, request: web.Request, handler):
        if request.method == "OPTIONS":
            response = web.Response(status=204)
            self._cors_headers(request, response)
            return response
        try:
            response = await handler(request)
        except web.HTTPException as exc:
            # Convert framework HTML/plain errors into JSON so Enhanced never
            # receives "404: Not Found" text payloads that break JSON parsers.
            if int(exc.status) in {404, 405}:
                response = self._json_response(
                    {
                        "ok": False,
                        "error": (
                            "route_not_found"
                            if int(exc.status) == 404
                            else "method_not_allowed"
                        ),
                        "path": str(request.rel_url.path or request.path or ""),
                        "method": str(request.method or ""),
                        "hint": "后端路由不存在或方法不支持。请重启 Python 后端以加载最新 GUI API。",
                    },
                    status=int(exc.status),
                )
            else:
                raise
        self._cors_headers(request, response)
        return response

    @web.middleware
    async def _auth_middleware(self, request: web.Request, handler):
        if request.method == "OPTIONS":
            return await handler(request)
        if not self._request_authorized(request):
            return self._json_response({"ok": False, "error": "unauthorized"}, status=401)
        return await handler(request)

    @staticmethod
    def _load_json(
        path: Path, fallback: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        if fallback is None:
            fallback = {}
        if not path.exists():
            return dict(fallback)
        try:
            with path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else dict(fallback)
        except Exception:
            return dict(fallback)

    @staticmethod
    def _save_json(path: Path, data: Dict[str, Any]) -> bool:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return True
        except Exception:
            return False

    @staticmethod
    def _normalize_path_value(value: str) -> str:
        if not value:
            return ""
        return str(value).replace("\\", "/").rstrip("/")

    @staticmethod
    def _join_path(*parts: str) -> str:
        cleaned = [GuiHttpServer._normalize_path_value(p) for p in parts if p]
        return "/".join([p for p in cleaned if p])

    @classmethod
    def _is_secret_key(cls, key: str) -> bool:
        return is_secret_setting(key)

    @classmethod
    def _mask_secret_value(cls, value: Any) -> Any:
        if isinstance(value, str) and value:
            return cls.SECRET_MASK
        return value

    @classmethod
    def _mask_secrets(
        cls,
        value: Any,
        parent_key: str = "",
        parent_is_secret: bool = False,
    ) -> Any:
        if isinstance(value, dict):
            masked: Dict[str, Any] = {}
            for key, item in value.items():
                key_text = str(key)
                secret_setting = is_secret_setting(key_text, item)
                if secret_setting and isinstance(item, dict):
                    masked[key] = cls._mask_secrets(
                        item,
                        key_text,
                        parent_is_secret=True,
                    )
                elif secret_setting:
                    masked[key] = cls._mask_secret_value(item)
                else:
                    child_parent = (
                        parent_key
                        if key_text == "default" and parent_is_secret
                        else key_text
                    )
                    masked[key] = cls._mask_secrets(
                        item,
                        child_parent,
                        parent_is_secret=parent_is_secret and key_text == "default",
                    )
            return masked
        if isinstance(value, list):
            return [
                cls._mask_secrets(item, parent_key, parent_is_secret)
                for item in value
            ]
        if parent_is_secret or cls._is_secret_key(parent_key):
            return cls._mask_secret_value(value)
        return value

    @classmethod
    def _restore_masked_secrets(
        cls,
        incoming: Any,
        current: Any,
        parent_key: str = "",
        parent_is_secret: bool = False,
    ) -> Any:
        if isinstance(incoming, dict):
            existing = current if isinstance(current, dict) else {}
            restored: Dict[str, Any] = {}
            for key, value in incoming.items():
                key_text = str(key)
                secret_setting = is_secret_setting(key_text, value)
                child_parent = (
                    parent_key
                    if key_text == "default" and parent_is_secret
                    else key_text
                )
                restored[key] = cls._restore_masked_secrets(
                    value,
                    existing.get(key),
                    child_parent,
                    parent_is_secret=(
                        secret_setting
                        if isinstance(value, dict)
                        else parent_is_secret and key_text == "default"
                    ),
                )
            return restored
        if isinstance(incoming, list):
            existing_items = current if isinstance(current, list) else []
            restored_list = []
            for index, item in enumerate(incoming):
                existing_item = (
                    existing_items[index] if index < len(existing_items) else None
                )
                restored_list.append(
                    cls._restore_masked_secrets(
                        item,
                        existing_item,
                        parent_key,
                        parent_is_secret,
                    )
                )
            return restored_list
        if (
            isinstance(incoming, str)
            and incoming == cls.SECRET_MASK
            and (parent_is_secret or cls._is_secret_key(parent_key))
            and isinstance(current, str)
        ):
            return current
        return incoming

    @staticmethod
    def _find_backend_root(start_dir: Optional[str] = None) -> Optional[str]:
        candidates: list[str] = []
        if start_dir:
            normalized = GuiHttpServer._normalize_path_value(start_dir)
            if normalized:
                parts = normalized.split("/")
                min_depth = max(2, len(parts) - 6)
                for i in range(len(parts), min_depth - 1, -1):
                    base = "/".join(parts[:i])
                    candidates.append(GuiHttpServer._join_path(base, "live2d-llm"))

        cwd = GuiHttpServer._normalize_path_value(os.getcwd())
        if cwd:
            candidates.append(cwd)
        candidates.append("./live2d-llm")

        for candidate in candidates:
            if not candidate:
                continue
            if os.path.exists(candidate):
                return GuiHttpServer._normalize_path_value(candidate)
        return None

    def _build_paths(self, root: str) -> Dict[str, str]:
        return {
            "customModels": data_path("custom_models.json"),
            "runtimeSettings": data_path("runtime_settings.json"),
            "characters": data_path("characters.json"),
            "mcpConfig": self._join_path(root, "plugins", "mcp_tools", "config.json"),
        }

    def _get_memory_store(self):
        try:
            mem = Path(memory_dir())
            os.environ["MEMORY_DIR"] = str(mem)
            os.environ["MEMORY_SQLITE_PATH"] = str(mem / "memory.sqlite")
            import importlib.util

            module_path = (
                Path(__file__).resolve().parent.parent / "modules" / "memory_sqlite.py"
            )
            spec = importlib.util.spec_from_file_location(
                "gui_http_memory_sqlite", module_path
            )
            if spec is None or spec.loader is None:
                return None
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            return module.get_memory_store()
        except Exception:
            return None

    def _get_brain(self):
        chat_service = (
            getattr(self.app_ref, "chat_service", None) if self.app_ref is not None else None
        )
        brain = getattr(chat_service, "brain", None)
        if brain is not None:
            return brain
        return getattr(self.app_ref, "brain", None) if self.app_ref is not None else None

    def _get_memory_core(self):
        brain = self._get_brain()
        memory_core = getattr(brain, "memory_core", None) if brain is not None else None
        if memory_core is not None:
            return memory_core
        store = self._get_memory_store()
        if store is None:
            return None
        try:
            from config import MEMORY_SETTINGS
            from modules.memory_core import MemoryCoreService

            core = MemoryCoreService(store, settings=MEMORY_SETTINGS)
            core.initialize()
            return core
        except Exception:
            return None

    def _memory_gui_service(self):
        from services.gui_api.memory_service import MemoryGuiService

        return MemoryGuiService(memory_core=self._get_memory_core(), brain=self._get_brain())

    def _diary_gui_service(self):
        from services.gui_api.diary_service import DiaryGuiService

        root = self._find_backend_root(os.getcwd()) or os.getcwd()
        return DiaryGuiService(
            store=self._get_memory_store(),
            export_root=Path(root) / "output",
        )

    def _knowledge_gui_service(self):
        from services.gui_api.knowledge_service import KnowledgeGuiService

        root = self._find_backend_root(os.getcwd()) or os.getcwd()
        return KnowledgeGuiService(
            plugin_manager=self._get_plugin_manager(),
            brain=self._get_brain(),
            write_root=Path(root) / "knowledge_docs",
        )

    def _saved_settings_applier(self):
        apply = getattr(self.app_ref, "apply_saved_external_settings", None)
        return apply or getattr(self.app_ref, "apply_external_settings", None)

    def _sedentary_gui_service(self):
        from modules.runtime_settings import load_runtime_settings, update_runtime_settings
        from services.gui_api.sedentary_service import SedentaryGuiService

        apply_settings = self._saved_settings_applier()
        return SedentaryGuiService(
            load_runtime=load_runtime_settings,
            update_runtime=update_runtime_settings,
            apply_settings=apply_settings,
        )

    def _sedentary_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"runtime_store_unavailable", "screen_sensor_unavailable"}:
            return 503
        if error.startswith("apply_failed"):
            return 500
        if error in {"empty_payload"}:
            return 400
        return 400

    def _info_sources_gui_service(self):
        from services.gui_api.info_sources_service import InfoSourcesGuiService

        root = self._find_backend_root(os.getcwd()) or os.getcwd()
        source_root = Path(root) / "data" / "info_sources"
        secret_store = None
        try:
            from modules.plugin_secret_store import PluginSecretStore

            secret_store = PluginSecretStore()
        except Exception:
            secret_store = None
        return InfoSourcesGuiService(source_root=source_root, secret_store=secret_store)

    def _info_sources_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"secret_store_unavailable"}:
            return 503
        if error in {
            "invalid_id",
            "invalid_provider",
            "empty_text",
            "empty_payload",
        }:
            return 400
        if "not found" in error.lower() or error in {"not_found"}:
            return 404
        return 400

    def _expression_library_gui_service(self):
        from modules.runtime_settings import load_runtime_settings, update_runtime_settings
        from services.gui_api.expression_library_service import ExpressionLibraryGuiService

        return ExpressionLibraryGuiService(
            store=self._get_memory_store(),
            load_runtime=load_runtime_settings,
            update_runtime=update_runtime_settings,
        )

    def _expression_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"memory_store_unavailable", "runtime_store_unavailable"}:
            return 503
        if error in {"not_found"}:
            return 404
        if error in {"invalid_id", "empty_fields", "empty_ids", "empty_payload"}:
            return 400
        return 400

    def _meme_pack_gui_service(self):
        from services.gui_api.meme_pack_service import MemePackGuiService

        return MemePackGuiService(plugin_manager=self._get_plugin_manager())

    def _meme_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"meme_store_unavailable"}:
            return 503
        if error in {"not_found"}:
            return 404
        if error in {"invalid_id", "empty_ids"}:
            return 400
        return 400

    def _asr_gui_service(self):
        from services.gui_api.asr_service import AsrGuiService

        apply_settings = None
        app = self.app_ref
        if app is not None and hasattr(app, "apply_asr_settings"):
            apply_settings = app.apply_asr_settings
        return AsrGuiService(apply_settings=apply_settings)

    def _sensor_prompts_gui_service(self):
        from services.gui_api.sensor_prompts_service import SensorPromptsGuiService

        return SensorPromptsGuiService()

    def _theme_gui_service(self):
        from modules.runtime_settings import load_runtime_settings, update_runtime_settings
        from services.gui_api.theme_service import ThemeGuiService

        themes = {}
        default_theme = ""
        try:
            from modules.gui import styles as styles_mod

            themes = dict(getattr(styles_mod, "THEMES", {}) or {})
            default_theme = str(getattr(styles_mod, "DEFAULT_THEME_NAME", "") or "")
        except Exception:
            themes = {}
            default_theme = ""
        return ThemeGuiService(
            load_runtime=load_runtime_settings,
            update_runtime=update_runtime_settings,
            themes=themes,
            default_theme=default_theme,
        )

    def _qq_gateway_gui_service(self):
        from modules.runtime_settings import load_runtime_settings, update_runtime_settings
        from services.gui_api.qq_gateway_service import QqGatewayGuiService

        apply_settings = self._saved_settings_applier()
        return QqGatewayGuiService(
            load_runtime=load_runtime_settings,
            update_runtime=update_runtime_settings,
            apply_settings=apply_settings,
        )

    def _external_services_gui_service(self):
        from services.gui_api.external_services_service import ExternalServicesGuiService

        return ExternalServicesGuiService()

    def _external_services_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error == "write_failed":
            return 500
        if error in {
            "command_required",
            "command_not_found",
            "cwd_not_found",
            "start_timeout",
            "process_exited",
            "invalid_service_id",
            "empty_services",
            "ensure_failed",
            "stop_failed",
        }:
            return 400
        return 400

    def _theme_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"runtime_store_unavailable"}:
            return 503
        if error in {"empty_payload", "invalid_theme", "invalid_palette"}:
            return 400
        return 400

    def _qq_gateway_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"runtime_store_unavailable"}:
            return 503
        if error.startswith("apply_failed"):
            return 500
        return 400

    def _app_rules_gui_service(self):
        from services.gui_api.app_rules_service import AppRulesGuiService

        root = self._find_backend_root(os.getcwd()) or os.getcwd()
        return AppRulesGuiService(rules_path=Path(root) / "data" / "app_category_rules.json")

    def _app_rules_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"empty_payload", "save_failed"}:
            return 400
        return 400

    def _logs_gui_service(self):
        from services.gui_api.logs_service import LogsGuiService

        root = self._find_backend_root(os.getcwd()) or os.getcwd()
        return LogsGuiService(log_dir=Path(root) / "logs")

    def _logs_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"invalid_name", "log_not_allowed", "path_escape"}:
            return 400
        return 400

    def _status_screen_gui_service(self):
        from services.gui_api.status_screen_service import StatusScreenGuiService

        root = self._find_backend_root(os.getcwd()) or os.getcwd()
        app = self.app_ref
        status_text_getter = None
        publish = None
        load_config = None
        save_config_fn = None
        if app is not None:
            if hasattr(app, "get_display_mqtt_status_text"):
                status_text_getter = app.get_display_mqtt_status_text
            if hasattr(app, "publish_display_state"):
                publish = app.publish_display_state
            if hasattr(app, "load_display_state_config"):
                load_config = app.load_display_state_config
            if hasattr(app, "save_display_state_config"):
                save_config_fn = app.save_display_state_config
        return StatusScreenGuiService(
            config_path=Path(root) / "data" / "display_state_config.json",
            status_text_getter=status_text_getter,
            publish=publish,
            load_config=load_config,
            save_config_fn=save_config_fn,
        )

    def _status_screen_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"publish_unavailable"}:
            return 503
        if error in {
            "empty_payload",
            "save_failed",
            "publish_failed",
            "empty_image",
            "image_not_found",
            "image_read_failed",
            "invalid_image_base64",
            "convert_failed",
            "pillow_unavailable",
        }:
            return 400
        return 400

    def _knowledge_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {
            "plugin_manager_unavailable",
            "brain_unavailable",
            "plugin_or_brain_unavailable",
            "ingest_unavailable",
        }:
            return 503
        if error in {"empty_query", "invalid_path", "empty_dirs", "empty_fields"}:
            return 400
        return 400

    def _diary_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"not_found", "no_diaries"}:
            return 404
        if error in {"memory_store_unavailable"}:
            return 503
        if error in {"empty_fields", "invalid_id"}:
            return 400
        return 400

    def _memory_result_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error in {"not_found"}:
            return 404
        if error in {"memory_core_unavailable", "brain_unavailable"}:
            return 503
        if error in {"empty_content", "invalid_id"}:
            return 400
        return 400

    def _get_plugin_manager(self):
        return getattr(self.app_ref, "plugin_manager", None)

    def _request_work_session_status_refresh(self) -> None:
        app = self.app_ref
        ui = getattr(app, "qt_ui", None) if app is not None else None
        if ui is None:
            return
        refresh_request = getattr(ui, "request_work_session_status_refresh", None)
        if callable(refresh_request):
            refresh_request()
            return
        refresh = getattr(ui, "refresh_work_session_status", None)
        if callable(refresh):
            refresh()

    def _build_runtime_status(self) -> Dict[str, Any]:
        app = self.app_ref
        sensor = getattr(app, "screen_sensor", None) if app is not None else None
        health = getattr(app, "runtime_health", None) if app is not None else None

        health_snapshot: Dict[str, Any] = {
            "overall": "healthy",
            "components": {},
        }
        if health is not None and hasattr(health, "snapshot"):
            try:
                candidate = health.snapshot()
                if isinstance(candidate, dict):
                    health_snapshot = candidate
            except Exception:
                health_snapshot = {"overall": "degraded", "components": {}}

        work_session: Dict[str, Any] = {}
        latest_rust_event: Dict[str, Any] = {}
        if sensor is not None and hasattr(sensor, "get_current_work_session"):
            try:
                data = sensor.get_current_work_session()
                work_session = data if isinstance(data, dict) else {}
            except Exception as exc:
                work_session = {"error": str(exc)}
        if sensor is not None and hasattr(sensor, "_recent_rust_events"):
            try:
                events = sensor._recent_rust_events(limit=1)
                if events:
                    latest = events[0]
                    latest_rust_event = latest if isinstance(latest, dict) else {}
            except Exception as exc:
                latest_rust_event = {"error": str(exc)}

        components = health_snapshot.get("components", {})
        if not isinstance(components, dict):
            components = {}
        rust_health = components.get("rust_activity", {})
        if not isinstance(rust_health, dict):
            rust_health = {}
        rust_state = str(
            rust_health.get("effective_state") or rust_health.get("state") or ""
        )

        companion_state: Dict[str, Any] = {}
        try:
            import config as runtime_config
            from modules.character_manager import character_manager

            active_id = str((character_manager.data or {}).get("active_id") or "").strip()
            active = character_manager.get_active_character() or {}
            costumes_map = active.get("costumes") if isinstance(active.get("costumes"), dict) else {}
            current_costume = str(
                character_manager.get_current_costume_name(active_id)
                if active_id
                else active.get("current_costume") or ""
            ).strip()
            qq_voice_enabled = False
            qq_voice_prob = 5
            tts_provider = "auto"
            tts_backend = "edge"
            if self.app_ref is not None and hasattr(self.app_ref, "get_tts_settings_snapshot"):
                try:
                    tts_snap = self.app_ref.get_tts_settings_snapshot()
                    qq_voice_enabled = bool(tts_snap.get("qq_voice_reply_enabled", False))
                    qq_voice_prob = int(tts_snap.get("qq_voice_reply_probability", 5) or 0)
                    tts_provider = str(tts_snap.get("provider") or "auto")
                    tts_backend = str((tts_snap.get("status") or {}).get("backend") or "edge")
                except Exception:
                    pass
            companion_state = {
                "dnd": bool(getattr(runtime_config, "DND_MODE", False)),
                "tts": bool(getattr(runtime_config, "TTS_ENABLED", False)),
                "qq_voice": qq_voice_enabled,
                "qq_voice_probability": qq_voice_prob,
                "tts_provider": tts_provider,
                "tts_backend": tts_backend,
                "voice": bool(
                    getattr(getattr(self.app_ref, "voice_sensor", None), "running", False)
                ),
                "character_id": active_id,
                "character_name": str(active.get("name") or "助手").strip() or "助手",
                "current_costume": current_costume,
                "costumes": sorted(str(k) for k in costumes_map.keys() if str(k).strip()),
            }
        except Exception:
            companion_state = {}

        try:
            from services.device_routing import get_device_routing_status

            device_routing = get_device_routing_status()
        except Exception:
            device_routing = {}

        return {
            "overall": str(health_snapshot.get("overall") or "healthy"),
            "components": components,
            "screen_sensor": {
                "bound": sensor is not None,
                "use_rust_events_only": bool(
                    getattr(sensor, "use_rust_events_only", False)
                )
                if sensor is not None
                else False,
                "mode": "rust_only" if sensor is not None else "disabled",
                "activity_stale": rust_state in {"degraded", "offline"},
            },
            "work_session": work_session,
            "latest_rust_event": latest_rust_event,
            "companion_state": companion_state,
            "device_routing": device_routing,
        }

    def _get_event_logger_path(self, _root: str) -> Path:
        return Path(data_path("events.sqlite"))

    @staticmethod
    def _extract_expression_id(name: str, file_name: str) -> Optional[int]:
        for text in [name or "", file_name or ""]:
            cleaned = str(text or "").strip().replace("\\", "/")
            cleaned = cleaned.rsplit("/", 1)[-1]
            cleaned = re.sub(r"\.exp\d+\.json$", "", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\.[a-z0-9]+$", "", cleaned, flags=re.IGNORECASE)
            nums = re.findall(r"\d+", cleaned)
            if nums:
                try:
                    return int(nums[-1])
                except Exception:
                    pass
        return None

    @staticmethod
    def _motion_name_from_file(file_name: str) -> str:
        raw = str(file_name or "").replace("\\", "/").strip()
        if not raw:
            return ""
        name = raw.rsplit("/", 1)[-1]
        name = re.sub(r"\.motion3\.json$", "", name, flags=re.IGNORECASE)
        name = re.sub(r"\.mtn$", "", name, flags=re.IGNORECASE)
        name = re.sub(r"\.[a-z0-9]+$", "", name, flags=re.IGNORECASE)
        return name.strip()

    def _parse_model_meta(self, model_path: str) -> Dict[str, Any]:
        motions = []
        expressions = []
        if not model_path:
            return {"motions": motions, "expressions": expressions}

        try:
            path = str(model_path).replace("\\", "/")
            abs_path = Path(path)
            if not abs_path.is_absolute():
                root = self._find_backend_root(os.getcwd())
                if root:
                    abs_path = Path(root) / path
            with abs_path.open("r", encoding="utf-8") as f:
                data = json.load(f)

            refs = data.get("FileReferences", {}) if isinstance(data, dict) else {}
            motion_refs = refs.get("Motions", {}) if isinstance(refs, dict) else {}
            for group_name, motion_items in iter_motion_groups(motion_refs):
                for idx, item in enumerate(motion_items):
                    if not isinstance(item, dict):
                        continue
                    file_name = str(item.get("File") or item.get("file") or "").strip()
                    raw_name = (
                        item.get("Name")
                        or item.get("name")
                        or item.get("mtn")
                        or self._motion_name_from_file(file_name)
                    )
                    motion_name = (
                        str(raw_name).strip() if raw_name else f"{group_name}:{idx}"
                    )
                    motion_name = normalize_motion_name(motion_name)
                    motions.append(
                        {
                            "name": motion_name,
                            "group": str(group_name),
                            "index": int(idx),
                        }
                    )

            if not motions and isinstance(data, dict):
                legacy_motions = data.get("motions", {})
                for group_name, motion_items in iter_motion_groups(legacy_motions):
                    for idx, item in enumerate(motion_items):
                        if isinstance(item, dict):
                            file_name = str(item.get("file") or item.get("File") or "").strip()
                            raw_name = item.get("name") or item.get("Name") or item.get("mtn")
                            if not raw_name and not is_generic_motion_group(group_name):
                                raw_name = group_name
                            if not raw_name:
                                raw_name = self._motion_name_from_file(file_name)
                        else:
                            raw_name = (
                                group_name
                                if not is_generic_motion_group(group_name)
                                else self._motion_name_from_file(str(item)) or str(item)
                            )
                        motion_name = (
                            str(raw_name).strip() if raw_name else f"{group_name}:{idx}"
                        )
                        motions.append(
                            {
                                "name": motion_name,
                                "group": str(group_name),
                                "index": int(idx),
                            }
                        )

            expr_items = refs.get("Expressions", []) if isinstance(refs, dict) else []
            if isinstance(expr_items, list):
                for idx, item in enumerate(expr_items):
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("Name") or item.get("name") or "").strip()
                    file_name = str(item.get("File") or item.get("file") or "").strip()
                    exp_id = int(idx)
                    label = name or file_name or f"exp_{idx}"
                    expressions.append(
                        {
                            "label": label,
                            "name": name,
                            "file": file_name,
                            "exp_id": exp_id,
                        }
                    )
        except Exception:
            pass

        return {"motions": motions, "expressions": expressions}

    def _get_character_costume_meta(
        self, root: str, character_id: str, costume_name: str
    ) -> Dict[str, Any]:
        characters = self._load_json(
            Path(self._build_paths(root)["characters"]),
            {"active_id": "", "characters": {}},
        )
        char_map = characters.get("characters") or {}
        active_id = str(characters.get("active_id") or "")
        target_id = str(character_id or active_id or "").strip()
        char = char_map.get(target_id) or {}
        costumes = char.get("costumes") or {}
        target_costume = str(costume_name or char.get("current_costume") or "").strip()
        costume = costumes.get(target_costume) or {}

        path = ""
        if isinstance(costume, dict):
            path = str(costume.get("path") or "")
            emotion_map = costume.get("emotion_map") or {}
        else:
            path = str(costume or "")
            emotion_map = {}

        meta = self._parse_model_meta(path)
        default_emotion_keys = []
        default_emotion_map = {}
        try:
            character_module = self._load_local_module(
                "gui_http_character_manager_meta", ["modules", "character_manager.py"]
            )
            default_emotion_keys = list(
                getattr(character_module, "DEFAULT_EMOTION_KEYS", []) or []
            )
        except Exception:
            default_emotion_keys = []

        try:
            config_module = self._load_local_module(
                "gui_http_config_meta", ["config.py"]
            )
            default_emotion_map = getattr(config_module, "EMO_TO_LIVE2D", {}) or {}
        except Exception:
            default_emotion_map = {}

        return {
            "character_id": target_id,
            "active_id": active_id,
            "costume": target_costume,
            "path": path,
            "emotion_map": emotion_map if isinstance(emotion_map, dict) else {},
            "default_emotion_keys": default_emotion_keys,
            "default_emotion_map": default_emotion_map
            if isinstance(default_emotion_map, dict)
            else {},
            "motions": meta.get("motions") or [],
            "expressions": meta.get("expressions") or [],
        }

    def _load_local_module(self, name: str, relative_parts: list[str]):
        import importlib.util

        module_path = Path(__file__).resolve().parent.parent.joinpath(*relative_parts)
        spec = importlib.util.spec_from_file_location(name, module_path)
        if spec is None or spec.loader is None:
            raise ImportError(name)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    @staticmethod
    def _sanitize_plugin_item(item: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "trigger": str(item.get("trigger") or ""),
            "name": str(item.get("name") or item.get("trigger") or ""),
            "type": str(item.get("type") or "react"),
            "description": str(item.get("description") or ""),
            "enabled": bool(item.get("enabled", True)),
            "version": str(item.get("version") or ""),
            "author": str(item.get("author") or ""),
            "access_control": item.get("access_control") or {},
            "access_summary": str(item.get("access_summary") or ""),
        }

    def _list_plugins(self) -> list[Dict[str, Any]]:
        manager = self._get_plugin_manager()
        if manager is None or not hasattr(manager, "get_all_plugins_info"):
            return []
        try:
            rows = manager.get_all_plugins_info() or []
            return [
                self._sanitize_plugin_item(item)
                for item in rows
                if isinstance(item, dict)
            ]
        except Exception:
            return []

    def _serialize_plugin_config(self, trigger: str) -> Dict[str, Any]:
        manager = self._get_plugin_manager()
        if manager is None or not hasattr(manager, "get_plugin_config"):
            return {}
        try:
            config = manager.get_plugin_config(trigger) or {}
            if not isinstance(config, dict):
                return {}
            return self._mask_secrets(config)
        except Exception:
            return {}

    def _serialize_plugin_config_schema(self, trigger: str) -> Dict[str, Any]:
        manager = self._get_plugin_manager()
        if manager is None or not hasattr(manager, "get_plugin_config_schema"):
            return {}
        try:
            schema = manager.get_plugin_config_schema(trigger) or {}
            return schema if isinstance(schema, dict) else {}
        except Exception:
            return {}

    def _save_plugin_config(
        self, trigger: str, payload: Dict[str, Any]
    ) -> tuple[bool, str]:
        manager = self._get_plugin_manager()
        if manager is None or not hasattr(manager, "save_plugin_config"):
            return False, "plugin_manager_unavailable"
        trigger = str(trigger or "").strip()
        if not trigger:
            return False, "invalid_trigger"
        current = (
            manager.get_plugin_config(trigger)
            if hasattr(manager, "get_plugin_config")
            else {}
        )
        if not isinstance(current, dict):
            current = {}
        merged = self._restore_masked_secrets(payload, current)
        try:
            ok = bool(manager.save_plugin_config(trigger, merged))
            return (True, "") if ok else (False, "save_failed")
        except Exception as exc:
            return False, str(exc)

    def _set_plugin_enabled(self, trigger: str, enabled: bool) -> tuple[bool, str]:
        manager = self._get_plugin_manager()
        if manager is None:
            return False, "plugin_manager_unavailable"
        trigger = str(trigger or "").strip()
        if not trigger:
            return False, "invalid_trigger"
        try:
            ok = (
                manager.enable_plugin(trigger)
                if enabled
                else manager.disable_plugin(trigger)
            )
            if not ok:
                return False, "plugin_not_found"
            return True, ""
        except Exception as exc:
            return False, str(exc)

    def _reload_plugin(self, trigger: str) -> tuple[bool, str]:
        manager = self._get_plugin_manager()
        if manager is None or not hasattr(manager, "reload_plugin"):
            return False, "plugin_manager_unavailable"
        trigger = str(trigger or "").strip()
        if not trigger:
            return False, "invalid_trigger"
        try:
            ok = bool(manager.reload_plugin(trigger))
            return (True, "") if ok else (False, "reload_failed")
        except Exception as exc:
            return False, str(exc)

    def _scan_dependencies(self, root: str) -> Dict[str, Any]:
        try:
            dep_module = self._load_local_module(
                "gui_http_dependency_check", ["modules", "dependency_check.py"]
            )

            plugins_dir = self._join_path(root, "plugins")
            rows = dep_module.scan_missing_dependencies(plugins_dir)
            return {
                "rows": rows,
                "install_command": dep_module.build_install_command(rows),
            }
        except Exception as exc:
            return {
                "rows": [],
                "install_command": "",
                "error": str(exc),
            }

    def _install_dependencies(self, root: str, confirm: bool = False) -> Dict[str, Any]:
        try:
            dep_module = self._load_local_module(
                "gui_http_dependency_check_install", ["modules", "dependency_check.py"]
            )

            plugins_dir = self._join_path(root, "plugins")
            rows = dep_module.scan_missing_dependencies(plugins_dir)
            install_command = dep_module.build_install_command(rows)
            if not rows:
                return {
                    "ok": "1",
                    "message": "no missing dependencies",
                    "rows": rows,
                    "install_command": install_command,
                }
            if not confirm:
                return {
                    "ok": "0",
                    "code": "confirmation_required",
                    "message": "dependency installation requires confirm=true",
                    "rows": rows,
                    "install_command": install_command,
                }
            return dep_module.install_missing(rows, timeout=900)
        except Exception as exc:
            return {"ok": "0", "message": str(exc)}

    def _list_memory_items(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "list_items"):
            return {
                "items": [],
                "error": "memory_store_unavailable",
                "deprecated": True,
                "use": "/memory/core/*",
                "allowed_types": ["todo"],
            }
        try:
            type_filter = str(payload.get("type") or "todo").strip()
            include_legacy = str(payload.get("include_legacy") or "").strip() in {
                "1",
                "true",
                "yes",
            }
            if not type_filter and not include_legacy:
                type_filter = "todo"
            items = store.list_items(
                status=str(payload.get("status") or "active"),
                type_=type_filter if not include_legacy else str(payload.get("type") or ""),
                query=str(payload.get("query") or ""),
                limit=int(payload.get("limit") or 200),
                offset=int(payload.get("offset") or 0),
            )
            return {
                "items": items,
                "deprecated": True,
                "use": "/memory/core/*",
                "allowed_types": ["todo"],
                "note": "memory_items is a task store (todo); semantic memory is memory_records",
            }
        except Exception as exc:
            return {"items": [], "error": str(exc), "deprecated": True}

    def _list_memory_episodes(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "list_episodes"):
            return {"episodes": [], "error": "memory_store_unavailable"}
        try:
            rows = store.list_episodes(
                status=str(payload.get("status") or "active"),
                query=str(payload.get("query") or ""),
                limit=int(payload.get("limit") or 50),
                offset=int(payload.get("offset") or 0),
            )
            return {"episodes": rows}
        except Exception as exc:
            return {"episodes": [], "error": str(exc)}

    def _list_qq_profiles(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "list_qq_user_profiles"):
            return {"profiles": [], "error": "memory_store_unavailable"}
        try:
            rows = store.list_qq_user_profiles(
                query=str(payload.get("query") or ""),
                limit=int(payload.get("limit") or 300),
                owner_only=bool(payload.get("owner_only")),
            )
            return {"profiles": rows}
        except Exception as exc:
            return {"profiles": [], "error": str(exc)}

    def _upsert_qq_profile(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "upsert_qq_user_profile"):
            return {"error": "memory_store_unavailable"}
        try:
            profile = payload.get("profile") or payload
            result = store.upsert_qq_user_profile(profile)
            if not result:
                return {"error": "save_failed"}
            return {"profile": result}
        except Exception as exc:
            return {"error": str(exc)}

    def _delete_qq_profile(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "delete_qq_user_profile"):
            return {"error": "memory_store_unavailable"}
        user_id = str(payload.get("user_id") or "").strip()
        if not user_id:
            return {"error": "invalid_user_id"}
        try:
            ok = bool(store.delete_qq_user_profile(user_id))
            return {
                "ok": ok,
                "user_id": user_id,
                "error": "delete_failed" if not ok else "",
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _list_recent_events(self, root: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        db_path = self._get_event_logger_path(root)
        if not db_path.exists():
            return {"events": []}
        limit = max(1, min(200, int(payload.get("limit") or 50)))
        try:
            import sqlite3

            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT ts_iso, type, name, payload_json FROM events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            conn.close()
            events = []
            for row in rows:
                events.append(
                    {
                        "ts_iso": row["ts_iso"],
                        "type": row["type"],
                        "name": row["name"],
                        "payload": json.loads(row["payload_json"] or "{}"),
                    }
                )
            return {"events": events}
        except Exception as exc:
            return {"events": [], "error": str(exc)}

    def _list_outbound_records(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        gateway = getattr(self.app_ref, "chat_gateway", None) if self.app_ref is not None else None
        tracker = getattr(gateway, "outbound_tracker", None)
        if tracker is None or not hasattr(tracker, "recent"):
            return {"records": [], "error": "outbound_tracker_unavailable"}
        limit = max(1, min(500, int(payload.get("limit") or 50)))
        try:
            return {"records": tracker.recent(limit=limit)}
        except Exception as exc:
            return {"records": [], "error": str(exc)}

    def _list_reply_effects(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        chat_service = (
            getattr(self.app_ref, "chat_service", None) if self.app_ref is not None else None
        )
        brain = getattr(chat_service, "brain", None)
        memory_core = getattr(brain, "memory_core", None)
        if memory_core is None:
            return {"records": [], "stats": {}, "error": "memory_core_unavailable"}
        limit = max(1, min(500, int(payload.get("limit") or 50)))
        session_id = str(payload.get("session_id") or "").strip()
        try:
            return {
                "records": memory_core.list_feedback(limit=limit, session_id=session_id),
                "stats": memory_core.feedback_stats(limit=max(limit, 200), session_id=session_id),
            }
        except Exception as exc:
            return {"records": [], "stats": {}, "error": str(exc)}

    def _get_deferred_tool_stats(self) -> Dict[str, Any]:
        manager = self._get_plugin_manager()
        if manager is None or not hasattr(manager, "get_deferred_tool_stats"):
            return {"stats": {}, "error": "plugin_manager_unavailable"}
        try:
            return {"stats": manager.get_deferred_tool_stats()}
        except Exception as exc:
            return {"stats": {}, "error": str(exc)}

    def _delete_memory_item(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "delete_item"):
            return {"error": "memory_store_unavailable"}
        item_id = str(payload.get("id") or "").strip()
        if not item_id:
            return {"error": "invalid_id"}
        try:
            ok = bool(store.delete_item(item_id))
            if not ok:
                return {"error": "not_found"}
            return {"id": item_id, "deleted": True}
        except Exception as exc:
            return {"error": str(exc)}

    def _upsert_memory_item(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "upsert_item"):
            return {"error": "memory_store_unavailable", "deprecated": True}
        try:
            item = dict(payload.get("item") or payload or {})
            tp = str(item.get("type") or "todo").strip() or "todo"
            if tp not in {"todo"}:
                return {
                    "error": "type_not_allowed",
                    "message": "memory_items only accepts type=todo; use Memory Core for semantic memory",
                    "allowed_types": ["todo"],
                    "deprecated": True,
                    "use": "/memory/core/*",
                }
            item["type"] = "todo"
            item_id = store.upsert_item(item)
            return {
                "item": store.get_item(item_id),
                "deprecated": True,
                "allowed_types": ["todo"],
            }
        except Exception as exc:
            return {"error": str(exc), "deprecated": True}

    def _delete_episode(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "delete_episode"):
            return {"error": "memory_store_unavailable"}
        episode_id = str(payload.get("id") or "").strip()
        if not episode_id:
            return {"error": "invalid_id"}
        try:
            ok = bool(store.delete_episode(episode_id))
            if not ok:
                return {"error": "not_found"}
            return {"id": episode_id, "deleted": True}
        except Exception as exc:
            return {"error": str(exc)}

    def _upsert_episode(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "upsert_episode"):
            return {"error": "memory_store_unavailable"}
        try:
            item = payload.get("episode") or payload
            episode_id = store.upsert_episode(item)
            return {"episode": store.get_episode(episode_id)}
        except Exception as exc:
            return {"error": str(exc)}

    def _list_transcript(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "list_transcript"):
            return {"rows": [], "error": "memory_store_unavailable"}
        try:
            role = str(payload.get("role") or "").strip()
            rows = store.list_transcript(
                role=None if not role or role == "(all)" else role,
                query=str(payload.get("query") or ""),
                limit=int(payload.get("limit") or 200),
                offset=int(payload.get("offset") or 0),
            )
            return {"rows": rows}
        except Exception as exc:
            return {"rows": [], "error": str(exc)}

    def _delete_transcript(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None:
            return {"error": "memory_store_unavailable"}
        tr_id = payload.get("id")
        if tr_id in (None, ""):
            return {"error": "invalid_id"}
        try:
            ok = (
                bool(store.delete_transcript(int(tr_id)))
                if hasattr(store, "delete_transcript")
                else False
            )
            return {
                "ok": ok,
                "id": int(tr_id),
                "error": "delete_failed" if not ok else "",
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _clear_transcript(self) -> Dict[str, Any]:
        store = self._get_memory_store()
        if store is None or not hasattr(store, "clear_transcript"):
            return {"error": "memory_store_unavailable"}
        try:
            count = int(store.clear_transcript())
            if count < 0:
                return {"error": "clear_failed"}
            return {"ok": True, "deleted": count}
        except Exception as exc:
            return {"error": str(exc)}

    def _collect_dashboard(self, root: str) -> Dict[str, Any]:
        plugin_rows = self._list_plugins()
        dep_data = self._scan_dependencies(root)
        memory_data = self._list_memory_items({"status": "active", "limit": 12})
        episode_data = self._list_memory_episodes({"status": "active", "limit": 8})
        qq_data = self._list_qq_profiles({"limit": 50})
        event_data = self._list_recent_events(root, {"limit": 20})
        transcript_data = self._list_transcript({"limit": 80})
        return {
            "plugins": plugin_rows,
            "dependencies": dep_data,
            "memory": memory_data,
            "episodes": episode_data,
            "qqProfiles": qq_data,
            "events": event_data,
            "transcript": transcript_data,
        }

    def _runtime_settings_version(self, settings: Dict[str, Any]) -> str:
        content = json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()
        return hmac.digest(self._settings_version_key, content, "sha256").hex()

    def _load_data_snapshot(self, root: str) -> Dict[str, Any]:
        paths = self._build_paths(root)
        custom_models = self._load_json(
            Path(paths["customModels"]), {"models": {}, "router": {}, "providers": {}}
        )
        runtime_settings = self._load_json(Path(paths["runtimeSettings"]), {})
        characters = self._load_json(
            Path(paths["characters"]), {"active_id": "", "characters": {}}
        )
        mcp_config = self._load_json(Path(paths["mcpConfig"]), {})
        return {
            "root": root,
            "paths": paths,
            "customModels": self._mask_secrets(custom_models),
            "runtimeSettings": self._mask_secrets(runtime_settings),
            "runtimeSettingsVersion": self._runtime_settings_version(runtime_settings),
            "characters": self._mask_secrets(characters),
            "mcpConfig": self._mask_secrets(mcp_config),
        }


    def _models_service(self, root: str):
        from services.gui_api.models_service import ModelsCatalogService

        paths = self._build_paths(root)
        return ModelsCatalogService(
            Path(paths["customModels"]),
            plugins_dir=Path(root) / "plugins",
            plugin_manager=self._get_plugin_manager(),
            update_runtime=True,
        )

    async def _handle_models_get(self, _request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        data = self._models_service(root).list_catalog()
        return self._json_response({"ok": True, "data": data})

    async def _handle_models_upsert(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        result = self._models_service(root).upsert_model(payload)
        if not result.get("ok"):
            code = 400 if result.get("error") != "write_failed" else 500
            return self._json_response(result, status=code)
        self._reload_custom_models()
        original_id = str(payload.get("original_id") or payload.get("from_id") or "").strip()
        new_id = str(payload.get("id") or payload.get("model_id") or "").strip()
        if original_id and new_id and original_id != new_id:
            self._forget_live_model_id(original_id)
        return self._json_response(result)

    async def _handle_models_delete(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        model_id = str(payload.get("id") or payload.get("model_id") or "").strip()
        result = self._models_service(root).delete_model(model_id)
        if not result.get("ok"):
            code = 404 if result.get("error") == "not_found" else 400
            if result.get("error") == "write_failed":
                code = 500
            return self._json_response(result, status=code)
        self._reload_custom_models()
        self._forget_live_model_id(model_id)
        return self._json_response(result)

    async def _handle_providers_upsert(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        result = self._models_service(root).upsert_provider(payload)
        if not result.get("ok"):
            code = 400 if result.get("error") != "write_failed" else 500
            return self._json_response(result, status=code)
        self._reload_custom_models()
        original_id = str(payload.get("original_id") or payload.get("from_id") or "").strip()
        new_id = str(payload.get("id") or payload.get("provider_id") or "").strip()
        if original_id and new_id and original_id != new_id:
            self._forget_live_provider_id(original_id)
        return self._json_response(result)

    async def _handle_providers_delete(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        provider_id = str(payload.get("id") or payload.get("provider_id") or "").strip()
        result = self._models_service(root).delete_provider(provider_id)
        if not result.get("ok"):
            code = 404 if result.get("error") == "not_found" else 400
            if result.get("error") == "write_failed":
                code = 500
            return self._json_response(result, status=code)
        self._reload_custom_models()
        self._forget_live_provider_id(provider_id)
        return self._json_response(result)

    async def _handle_models_router_save(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        router = payload.get("router") if isinstance(payload.get("router"), dict) else payload
        result = self._models_service(root).save_router(router if isinstance(router, dict) else {})
        if not result.get("ok"):
            code = 400 if result.get("error") != "write_failed" else 500
            return self._json_response(result, status=code)
        self._reload_custom_models()
        return self._json_response(result)

    async def _handle_models_probe(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        cfg = self._models_service(root).resolve_probe_config(
            payload if isinstance(payload, dict) else {}
        )
        from modules.llm_probe import probe_model_endpoint

        result = await asyncio.to_thread(probe_model_endpoint, cfg)
        return self._json_response({"ok": True, "data": result})

    def _runtime_config_module(self):
        """Return the live process config module (same object old Qt GUI imports).

        Do not load config.py under an alternate module name: that creates a
        second PROVIDERS/MODELS/LLM_ROUTER namespace and Enhanced GUI writes would
        never show up in the legacy settings dialog until full restart.
        """
        import config as runtime_config

        return runtime_config

    def _forget_live_model_id(self, model_id: str) -> None:
        model_id = str(model_id or "").strip()
        if not model_id:
            return
        try:
            models = getattr(self._runtime_config_module(), "MODELS", None)
            if isinstance(models, dict):
                models.pop(model_id, None)
        except Exception:
            pass

    def _forget_live_provider_id(self, provider_id: str) -> None:
        provider_id = str(provider_id or "").strip()
        if not provider_id:
            return
        try:
            providers = getattr(self._runtime_config_module(), "PROVIDERS", None)
            if isinstance(providers, dict):
                providers.pop(provider_id, None)
        except Exception:
            pass

    def _reload_custom_models(self) -> None:
        try:
            runtime_config = self._runtime_config_module()
            if hasattr(runtime_config, "load_custom_models"):
                runtime_config.load_custom_models(force=True)
        except Exception:
            if self.logger is not None:
                try:
                    self.logger.exception("reload custom models failed")
                except Exception:
                    pass

    def _characters_service(self, root: str):
        from services.gui_api.characters_service import CharactersService

        paths = self._build_paths(root)
        return CharactersService(Path(paths["characters"]))

    def _reload_characters(self) -> None:
        if self.app_ref is None:
            return
        try:
            from modules.character_manager import character_manager

            character_manager.load()
        except Exception:
            try:
                character_module = self._load_local_module(
                    "gui_http_character_manager",
                    ["modules", "character_manager.py"],
                )
                character_module.character_manager.load()
            except Exception:
                pass
        try:
            apply_asr = getattr(self.app_ref, "apply_asr_settings", None)
            if callable(apply_asr):
                apply_asr()
        except Exception:
            pass

    def _character_write_status(self, result: Dict[str, Any]) -> int:
        error = str(result.get("error") or "")
        if error == "write_failed":
            return 500
        if error in {"not_found", "costume_not_found"}:
            return 404
        if error in {
            "cannot_delete_active",
            "cannot_delete_last_costume",
            "invalid_costume",
            "badge_not_found",
            "image_not_found",
            "invalid_image",
            "image_copy_failed",
        }:
            return 400
        return 400

    async def _handle_characters_list(self, _request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        data = self._characters_service(root).list_characters()
        return self._json_response({"ok": True, "data": data})

    async def _handle_characters_get(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        character_id = str(request.query.get("id") or request.query.get("character_id") or "").strip()
        result = self._characters_service(root).get_character(character_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        return self._json_response(result)

    async def _handle_characters_upsert(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        result = self._characters_service(root).upsert_character(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        self._reload_characters()
        return self._json_response(result)

    async def _handle_characters_delete(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        character_id = str(payload.get("id") or payload.get("character_id") or "").strip()
        result = self._characters_service(root).delete_character(character_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        self._reload_characters()
        return self._json_response(result)

    async def _handle_characters_activate(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        character_id = str(payload.get("id") or payload.get("character_id") or "").strip()
        result = self._characters_service(root).activate_character(character_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        self._reload_characters()
        return self._json_response(result)

    async def _handle_characters_costume_upsert(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        character_id = str(payload.get("character_id") or payload.get("id") or "").strip()
        result = self._characters_service(root).upsert_costume(character_id, payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        self._reload_characters()
        return self._json_response(result)

    async def _handle_characters_costume_delete(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        character_id = str(payload.get("character_id") or payload.get("id") or "").strip()
        costume_name = str(payload.get("name") or payload.get("costume") or "").strip()
        result = self._characters_service(root).delete_costume(character_id, costume_name)
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        self._reload_characters()
        return self._json_response(result)

    async def _handle_characters_costume_wear(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        character_id = str(payload.get("character_id") or payload.get("id") or "").strip()
        costume_name = str(payload.get("name") or payload.get("costume") or "").strip()
        result = self._characters_service(root).set_current_costume(character_id, costume_name)
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        self._reload_characters()
        return self._json_response(result)

    async def _handle_characters_badge_current(
        self, _request: web.Request
    ) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        result = self._characters_service(root).get_current_badge()
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        return self._json_response(result)

    async def _handle_characters_badge_get(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        character_id = str(
            request.query.get("character_id") or request.query.get("id") or ""
        ).strip()
        costume_name = str(
            request.query.get("costume") or request.query.get("costume_name") or ""
        ).strip()
        result = self._characters_service(root).get_badge(character_id, costume_name)
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        return self._json_response(result)

    async def _handle_characters_badge_import(
        self, request: web.Request
    ) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        result = self._characters_service(root).import_badge(
            str(payload.get("character_id") or payload.get("id") or ""),
            str(payload.get("source_path") or payload.get("path") or ""),
            costume_name=str(
                payload.get("costume") or payload.get("costume_name") or ""
            ),
            scale=payload.get("scale", 1.0),
            offset_x=payload.get("offset_x", 0.0),
            offset_y=payload.get("offset_y", 0.0),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        self._reload_characters()
        return self._json_response(result)

    async def _handle_characters_badge_update(
        self, request: web.Request
    ) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        result = self._characters_service(root).update_badge(
            str(payload.get("character_id") or payload.get("id") or ""),
            costume_name=str(
                payload.get("costume") or payload.get("costume_name") or ""
            ),
            scale=payload.get("scale", 1.0),
            offset_x=payload.get("offset_x", 0.0),
            offset_y=payload.get("offset_y", 0.0),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        self._reload_characters()
        return self._json_response(result)

    async def _handle_characters_badge_clear(
        self, request: web.Request
    ) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        result = self._characters_service(root).clear_badge(
            str(payload.get("character_id") or payload.get("id") or ""),
            costume_name=str(
                payload.get("costume") or payload.get("costume_name") or ""
            ),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._character_write_status(result))
        self._reload_characters()
        return self._json_response(result)

    async def _handle_health(self, _request: web.Request) -> web.Response:
        return self._json_response(
            {
                "ok": True,
                "service": "gui_http",
                "api_version": "enhanced-gui-1",
                "features": [
                    "models",
                    "characters",
                    "memory-core",
                    "diary",
                    "knowledge",
                    "plugins-settings",
                    "sedentary",
                    "info-sources",
                    "expression-library",
                    "meme-pack",
                    "theme",
                    "qq-gateway",
                    "app-rules",
                    "logs",
                    "status-screen",
                ],
            }
        )

    def _monitor_service(self):
        svc = getattr(self, "_cached_monitor_service", None)
        if svc is None:
            from services.gui_api.monitor_service import MonitorService

            svc = MonitorService(app_ref=self.app_ref, started_ts=self._started_ts)
            self._cached_monitor_service = svc
        return svc

    def _client_key_for_rate_limit(self, request: web.Request) -> str:
        xff = str(request.headers.get("X-Forwarded-For") or "").strip()
        if xff:
            return xff.split(",")[0].strip()
        return str(
            request.headers.get("CF-Connecting-IP")
            or request.headers.get("X-Real-IP")
            or request.remote
            or "unknown"
        ).strip()

    def _check_login_rate_limited(self, client_key: str) -> bool:
        now = time.time()
        window = [ts for ts in self._login_failures.get(client_key, []) if now - ts < 300.0]
        self._login_failures[client_key] = window
        return len(window) >= 10

    def _record_login_failure(self, client_key: str) -> None:
        now = time.time()
        window = [ts for ts in self._login_failures.get(client_key, []) if now - ts < 300.0]
        window.append(now)
        self._login_failures[client_key] = window

    async def _handle_auth_status(self, request: web.Request) -> web.Response:
        is_local = self._is_truly_local_request(request)
        has_cookie = self._has_valid_session_cookie(request)
        provided = self._extract_token(request)
        token_ok = bool(
            provided
            and (
                (self.access_token and secrets.compare_digest(provided, self.access_token))
                or (
                    self._effective_webui_token()
                    and secrets.compare_digest(provided, self._effective_webui_token())
                )
            )
        )
        authed = bool(has_cookie or token_ok)
        from modules.runtime_settings import load_runtime_settings
        from services.gui_api.monitor_service import WEBUI_REMOTE_ENABLED_KEY

        rt = load_runtime_settings()
        return self._json_response(
            {
                "ok": True,
                "authenticated": authed,
                "is_local": is_local,
                "requires_login": not authed,
                "remote_enabled": bool(rt.get(WEBUI_REMOTE_ENABLED_KEY, False)),
                "listen_host": self.host,
                "listen_port": self.port,
            }
        )

    async def _handle_auth_local_bootstrap(self, request: web.Request) -> web.Response:
        if not self._is_truly_local_request(request):
            return self._json_response(
                {
                    "ok": False,
                    "error": "forbidden_remote_bootstrap",
                    "message": "非本地访问必须使用访问令牌登录。",
                },
                status=403,
            )
        resp = self._json_response({"ok": True, "authenticated": True, "is_local": True})
        self._set_session_cookie(request, resp, is_local=True)
        return resp

    async def _handle_auth_login(self, request: web.Request) -> web.Response:
        client_key = self._client_key_for_rate_limit(request)
        if self._check_login_rate_limited(client_key):
            return self._json_response(
                {
                    "ok": False,
                    "error": "too_many_attempts",
                    "message": "失败次数过多，请 5 分钟后再试。",
                },
                status=429,
            )
        try:
            body = await request.json()
        except Exception:
            body = {}
        token = str((body or {}).get("token") or "").strip()
        expected = self._effective_webui_token()
        if not token or not expected or not secrets.compare_digest(token, expected):
            self._record_login_failure(client_key)
            return self._json_response(
                {
                    "ok": False,
                    "error": "invalid_token",
                    "message": "访问令牌无效，请在桌面端「开发者 → Token 用量」查看或重置令牌。",
                },
                status=401,
            )
        self._login_failures.pop(client_key, None)
        resp = self._json_response(
            {
                "ok": True,
                "authenticated": True,
                "is_local": self._is_truly_local_request(request),
            }
        )
        self._set_session_cookie(request, resp, is_local=False)
        return resp

    async def _handle_auth_logout(self, request: web.Request) -> web.Response:
        resp = self._json_response({"ok": True, "authenticated": False})
        resp.del_cookie(self.WEBUI_COOKIE_NAME, path="/")
        return resp

    async def _handle_monitor_overview(self, request: web.Request) -> web.Response:
        days_raw = str(request.query.get("days") or "1").strip()
        days = None if days_raw in {"", "all", "0"} else max(1, min(365, int(days_raw)))
        model_filter = str(request.query.get("model") or "__all__").strip()
        task_type = str(request.query.get("task_type") or "").strip() or None
        data = await asyncio.to_thread(
            self._monitor_service().get_overview,
            days=days,
            model_filter=model_filter,
            task_type=task_type,
        )
        has_gacha = self._gacha_web_action() is not None
        data["capabilities"] = {"gacha_hub": has_gacha, "hsr_gacha": has_gacha}
        return self._json_response(data)

    async def _handle_monitor_recent(self, request: web.Request) -> web.Response:
        days_raw = str(request.query.get("days") or "7").strip()
        days = None if days_raw in {"", "all", "0"} else max(1, min(365, int(days_raw)))
        limit = max(1, min(500, int(request.query.get("limit") or 120)))
        model_filter = str(request.query.get("model") or "__all__").strip()
        task_type = str(request.query.get("task_type") or "").strip() or None
        data = await asyncio.to_thread(
            self._monitor_service().get_recent,
            limit=limit,
            days=days,
            model_filter=model_filter,
            task_type=task_type,
        )
        return self._json_response(data)

    async def _handle_monitor_pricing_get(self, request: web.Request) -> web.Response:
        data = await asyncio.to_thread(self._monitor_service().get_pricing)
        return self._json_response(data)

    async def _handle_monitor_pricing_save(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        items = (body or {}).get("items") or []
        data = await asyncio.to_thread(self._monitor_service().save_pricing, items)
        return self._json_response(data)

    async def _handle_monitor_clear(self, request: web.Request) -> web.Response:
        data = await asyncio.to_thread(self._monitor_service().clear_usage)
        return self._json_response(data)

    async def _handle_monitor_control(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        action = str((body or {}).get("action") or "").strip()
        payload = (body or {}).get("payload") or {}
        data = await asyncio.to_thread(
            self._monitor_service().apply_remote_control, action, payload
        )
        return self._json_response(data, status=200 if data.get("ok") else 400)

    async def _handle_monitor_remote_get(self, request: web.Request) -> web.Response:
        data = await asyncio.to_thread(
            self._monitor_service().get_remote_access_config,
            host=self.host,
            port=self.port,
            fallback_token=self.access_token,
        )
        return self._json_response(data)

    async def _handle_monitor_remote_save(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            body = {}
        data = await asyncio.to_thread(
            self._monitor_service().save_remote_access_config,
            body or {},
            fallback_token=self.access_token,
        )
        return self._json_response(data, status=200 if data.get("ok") else 400)

    async def _handle_root_redirect(self, request: web.Request) -> web.StreamResponse:
        raise web.HTTPFound("/webui/")

    async def _handle_webui_static(self, request: web.Request) -> web.StreamResponse:
        dist_root = self._webui_dist_dir.resolve()
        tail = str(request.match_info.get("tail") or "").lstrip("/")
        if not dist_root.exists() or not (dist_root / "index.html").exists():
            return web.Response(
                text=(
                    "<html><body style='background:#0b1120;color:#e2e8f0;font-family:sans-serif;padding:40px'>"
                    "<h2>Suzu WebUI 尚未构建</h2>"
                    "<p>请在 <code>webui/</code> 目录运行 <code>npm install && npm run build</code> 后刷新。</p>"
                    "</body></html>"
                ),
                content_type="text/html",
                status=503,
            )
        target = (dist_root / tail).resolve() if tail else (dist_root / "index.html")
        try:
            target.relative_to(dist_root)
        except ValueError:
            return web.Response(status=403, text="Forbidden")
        if not target.exists() or target.is_dir():
            target = dist_root / "index.html"
        ctype, _enc = mimetypes.guess_type(str(target))
        headers = {"Cache-Control": "no-cache" if target.name == "index.html" else "public, max-age=3600"}
        return web.FileResponse(path=target, headers=headers)

    async def _handle_not_found(self, request: web.Request) -> web.Response:
        return self._json_response(
            {
                "ok": False,
                "error": "route_not_found",
                "path": str(request.rel_url.path or request.path or ""),
                "method": str(request.method or ""),
                "hint": "后端路由不存在。请重启 Python 后端以加载最新 GUI API。",
            },
            status=404,
        )

    async def _handle_runtime_status(self, _request: web.Request) -> web.Response:
        return self._json_response({"ok": True, "data": self._build_runtime_status()})

    async def _handle_runtime_control(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        action = str(payload.get("action") or "").strip().lower()
        if action not in {"shutdown", "restart"}:
            return self._json_response(
                {"ok": False, "error": "invalid_action"}, status=400
            )
        control = getattr(self.app_ref, "request_runtime_control", None)
        if not callable(control):
            return self._json_response(
                {"ok": False, "error": "runtime_control_unavailable"}, status=409
            )
        ok, error = control(action)
        if not ok:
            return self._json_response(
                {"ok": False, "error": str(error or "runtime_control_failed")},
                status=409,
            )
        return self._json_response({"ok": True, "action": action})

    async def _handle_runtime_companion(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        action = str(payload.get("action") or "").strip().lower()
        app_ref = self.app_ref
        if app_ref is None:
            return self._json_response(
                {"ok": False, "error": "runtime_unavailable"}, status=503
            )
        try:
            if action == "mode":
                preset = str(payload.get("mode") or payload.get("preset") or "").strip()
                if not preset:
                    return self._json_response(
                        {"ok": False, "error": "missing_mode"}, status=400
                    )
                fn = getattr(app_ref, "_apply_mode_preset", None)
                if not callable(fn):
                    return self._json_response(
                        {"ok": False, "error": "mode_unavailable"}, status=409
                    )
                result_msg = fn(preset)
                return self._json_response(
                    {
                        "ok": True,
                        "message": str(result_msg or ""),
                        "data": self._build_runtime_status(),
                    }
                )
            if action == "dnd":
                enabled = bool(payload.get("enabled"))
                fn = getattr(app_ref, "set_dnd_mode", None)
                if not callable(fn):
                    return self._json_response(
                        {"ok": False, "error": "dnd_unavailable"}, status=409
                    )
                fn(enabled)
                return self._json_response(
                    {"ok": True, "data": self._build_runtime_status()}
                )
            if action == "tts":
                enabled = bool(payload.get("enabled"))
                fn = getattr(app_ref, "set_tts_enabled", None)
                if not callable(fn):
                    return self._json_response(
                        {"ok": False, "error": "tts_unavailable"}, status=409
                    )
                fn(enabled)
                return self._json_response(
                    {"ok": True, "data": self._build_runtime_status()}
                )
            if action == "qq_voice":
                enabled = bool(payload.get("enabled"))
                prob = payload.get("probability")
                fn = getattr(app_ref, "set_qq_voice_reply_enabled", None)
                if not callable(fn):
                    return self._json_response(
                        {"ok": False, "error": "qq_voice_unavailable"}, status=409
                    )
                res_qq = fn(enabled, int(prob) if prob is not None else None)
                return self._json_response(
                    {
                        "ok": True,
                        "message": (
                            f"已开启 QQ 线上语音回复（概率 {res_qq.get('probability', 5)}%）"
                            if res_qq.get("enabled")
                            else "已关闭 QQ 线上语音回复"
                        ),
                        "data": self._build_runtime_status(),
                    }
                )
            if action == "costume":
                costume_name = str(
                    payload.get("costume") or payload.get("name") or ""
                ).strip()
                if not costume_name:
                    return self._json_response(
                        {"ok": False, "error": "missing_costume"}, status=400
                    )
                from modules.character_manager import character_manager

                active_id = str((character_manager.data or {}).get("active_id") or "").strip()
                if not active_id or not character_manager.set_current_costume_name(
                    active_id, costume_name
                ):
                    return self._json_response(
                        {"ok": False, "error": f"costume_not_found:{costume_name}"},
                        status=404,
                    )
                sync_fn = getattr(app_ref, "sync_active_character_live2d", None)
                if callable(sync_fn):
                    sync_fn(force=True)
                return self._json_response(
                    {"ok": True, "data": self._build_runtime_status()}
                )
            if action == "device_target":
                from services.device_routing import (
                    TARGET_LABELS,
                    set_default_device_target,
                )

                raw_target = str(payload.get("target") or "").strip()
                try:
                    saved = set_default_device_target(raw_target)
                except ValueError:
                    return self._json_response(
                        {"ok": False, "error": "invalid_device_target"}, status=400
                    )
                label = TARGET_LABELS.get(saved, saved)
                return self._json_response(
                    {
                        "ok": True,
                        "message": f"默认设备已切换为：{label}",
                        "data": self._build_runtime_status(),
                    }
                )
            if action == "device_metrics":
                from services.device_routing import (
                    normalize_target,
                    resolve_device_target,
                )
                from services.host_device_ops import (
                    collect_host_metrics,
                    format_metrics_report,
                )

                raw_target = str(payload.get("target") or "").strip()
                override = normalize_target(raw_target, default="") if raw_target else None
                if override not in {"client", "brain"}:
                    override = None
                scope = str(payload.get("scope") or "all").strip().lower() or "all"
                res = resolve_device_target(override, capability="metrics")
                if res.error:
                    return self._json_response(
                        {"ok": False, "error": res.error}, status=409
                    )
                if res.target == "client":
                    rpc = await asyncio.to_thread(
                        res.bridge.request_device,
                        "metrics",
                        {"scope": scope},
                    )
                    if not rpc.get("ok"):
                        return self._json_response(
                            {
                                "ok": False,
                                "error": str(rpc.get("error") or "主电脑硬件读取失败"),
                            },
                            status=502,
                        )
                    metrics = rpc.get("data") if isinstance(rpc.get("data"), dict) else {}
                else:
                    metrics = await asyncio.to_thread(collect_host_metrics, scope)
                report = format_metrics_report(
                    scope,
                    metrics,
                    host_label=res.host_label,
                    fallback_note=res.fallback_note,
                )
                return self._json_response(
                    {
                        "ok": True,
                        "message": report,
                        "data": self._build_runtime_status(),
                    }
                )
            return self._json_response(
                {"ok": False, "error": "invalid_action"}, status=400
            )
        except Exception as exc:
            return self._json_response(
                {"ok": False, "error": str(exc)}, status=500
            )

    async def _handle_settings_get(self, _request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        snapshot = self._load_data_snapshot(root)
        return self._json_response({"ok": True, "data": snapshot})

    async def _handle_dashboard_get(self, _request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        return self._json_response({"ok": True, "data": self._collect_dashboard(root)})

    async def _read_payload(self, request: web.Request) -> Dict[str, Any]:
        try:
            payload = await request.json(loads=json.loads)
        except Exception:
            return {}
        return payload if isinstance(payload, dict) else {}

    async def _handle_settings_save(
        self, request: web.Request, section: str
    ) -> web.Response:
        payload = await self._read_payload(request)
        if not payload:
            return self._json_response(
                {"ok": False, "error": "empty_payload"}, status=400
            )

        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )

        paths = self._build_paths(root)
        target = paths.get(section)
        if not target:
            return self._json_response(
                {"ok": False, "error": "invalid_section"}, status=400
            )

        if section == "runtimeSettings":
            # Plain POSTs are top-level patches. A snapshot editor can replace the
            # full object by returning its companion version, checked under the lock.
            expected = request.headers.get("X-Runtime-Settings-Version")

            changed_keys = set()

            def edit(current):
                if expected is not None and expected != self._runtime_settings_version(current):
                    raise web.HTTPConflict()
                restored = self._restore_masked_secrets(payload, current)
                updated = restored if expected is not None else {**current, **restored}
                if expected is None:
                    # A client may retry a persisted patch whose live apply failed.
                    changed_keys.update(restored)
                changed_keys.update(key for key in current.keys() | updated.keys()
                                    if key not in current or key not in updated or current[key] != updated[key])
                return updated

            try:
                await asyncio.to_thread(edit_runtime_settings, edit, path=Path(target))
            except web.HTTPConflict:
                return self._json_response({"ok": False, "error": "stale_runtime_settings"}, status=409)
            except (RuntimeSettingsError, OSError, ValueError, TypeError):
                return self._json_response({"ok": False, "error": "write_failed"}, status=500)
        else:
            from contextlib import nullcontext
            from modules.catalog_retarget import CATALOG_LOCK

            with CATALOG_LOCK if section == "customModels" else nullcontext():
                current_payload = self._load_json(Path(target), {})
                payload = self._restore_masked_secrets(payload, current_payload)
                if not self._save_json(Path(target), payload):
                    return self._json_response(
                        {"ok": False, "error": "write_failed"}, status=500
                    )

        if self.app_ref is not None:
            try:
                if section == "customModels":
                    self._reload_custom_models()
                elif section == "runtimeSettings":
                    apply_saved = getattr(self.app_ref, "apply_saved_external_settings", None)
                    result = apply_saved(changed_keys) if apply_saved else self.app_ref.apply_external_settings()
                    if isinstance(result, dict) and result.get("error"):
                        return self._json_response({"ok": False, "saved": True, "error": "saved_but_apply_failed"}, status=500)
                elif section == "characters":
                    character_module = self._load_local_module(
                        "gui_http_character_manager",
                        ["modules", "character_manager.py"],
                    )
                    character_manager = character_module.character_manager
                    character_manager.load()
            except Exception:
                if section == "runtimeSettings":
                    return self._json_response({"ok": False, "saved": True, "error": "saved_but_apply_failed"}, status=500)

        snapshot = self._load_data_snapshot(root)
        return self._json_response({"ok": True, "data": snapshot})

    async def _handle_character_costume_meta(
        self, request: web.Request
    ) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        character_id = str(request.query.get("character_id") or "").strip()
        costume_name = str(request.query.get("costume") or "").strip()
        data = self._get_character_costume_meta(root, character_id, costume_name)
        return self._json_response({"ok": True, "data": data})

    async def _handle_character_preview_motion(
        self, request: web.Request
    ) -> web.Response:
        payload = await self._read_payload(request)
        motion_name = str(
            payload.get("motion_name") or payload.get("name") or ""
        ).strip()
        motion_type = int(payload.get("motion_type") or payload.get("type") or 0)
        if not motion_name:
            return self._json_response(
                {"ok": False, "error": "invalid_motion"}, status=400
            )
        try:
            if self.app_ref is not None and hasattr(
                self.app_ref, "on_gui_preview_motion"
            ):
                self.app_ref.on_gui_preview_motion(motion_name, motion_type)
            return self._json_response(
                {
                    "ok": True,
                    "data": {"motion_name": motion_name, "motion_type": motion_type},
                }
            )
        except Exception as exc:
            return self._json_response({"ok": False, "error": str(exc)}, status=400)

    async def _handle_character_preview_expression(
        self, request: web.Request
    ) -> web.Response:
        payload = await self._read_payload(request)
        exp_id = payload.get("exp_id")
        if exp_id is None:
            return self._json_response(
                {"ok": False, "error": "invalid_expression"}, status=400
            )
        try:
            exp_id_int = int(exp_id)
            if self.app_ref is not None and hasattr(
                self.app_ref, "on_gui_preview_expression"
            ):
                self.app_ref.on_gui_preview_expression(exp_id_int)
            return self._json_response({"ok": True, "data": {"exp_id": exp_id_int}})
        except Exception as exc:
            return self._json_response({"ok": False, "error": str(exc)}, status=400)

    def _plugins_gui_service(self):
        from services.gui_api.plugins_service import PluginsGuiService

        return PluginsGuiService(manager=self._get_plugin_manager())

    async def _handle_plugin_list(self, _request: web.Request) -> web.Response:
        result = self._plugins_gui_service().list_plugins()
        if not result.get("ok"):
            # fallback to legacy sanitize list for partial managers
            return self._json_response(
                {"ok": True, "data": {"plugins": self._list_plugins()}}
            )
        return self._json_response(result)

    async def _handle_plugin_toggle(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        trigger = str(payload.get("trigger") or "").strip()
        enabled = bool(payload.get("enabled"))
        ok, error = self._set_plugin_enabled(trigger, enabled)
        status = 200 if ok else 400
        listed = self._plugins_gui_service().list_plugins()
        plugins = listed.get("data", {}).get("plugins") if listed.get("ok") else self._list_plugins()
        return self._json_response(
            {"ok": ok, "error": error, "data": {"plugins": plugins}},
            status=status,
        )

    async def _handle_plugin_reload(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        trigger = str(payload.get("trigger") or "").strip()
        ok, error = self._reload_plugin(trigger)
        status = 200 if ok else 400
        listed = self._plugins_gui_service().list_plugins()
        plugins = listed.get("data", {}).get("plugins") if listed.get("ok") else self._list_plugins()
        return self._json_response(
            {"ok": ok, "error": error, "data": {"plugins": plugins}},
            status=status,
        )

    async def _handle_plugin_config_get(self, request: web.Request) -> web.Response:
        trigger = str(request.query.get("trigger") or "").strip()
        if not trigger:
            return self._json_response(
                {"ok": False, "error": "invalid_trigger"}, status=400
            )
        result = self._plugins_gui_service().get_config(trigger)
        if result.get("ok"):
            return self._json_response(result)
        data = self._serialize_plugin_config(trigger)
        schema = self._serialize_plugin_config_schema(trigger)
        return self._json_response({"ok": True, "data": {"config": data, "schema": schema}})

    async def _handle_plugin_config_schema_get(
        self, request: web.Request
    ) -> web.Response:
        trigger = str(request.query.get("trigger") or "").strip()
        if not trigger:
            return self._json_response(
                {"ok": False, "error": "invalid_trigger"}, status=400
            )
        schema = self._serialize_plugin_config_schema(trigger)
        return self._json_response({"ok": True, "data": {"schema": schema}})

    async def _handle_plugin_config_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        trigger = str(payload.get("trigger") or "").strip()
        # Structured form save path: { trigger, settings: { field: value } }
        if isinstance(payload.get("settings"), dict) and "config" not in payload:
            result = self._plugins_gui_service().save_settings(trigger, payload.get("settings") or {})
            if not result.get("ok"):
                return self._json_response(result, status=400)
            listed = self._plugins_gui_service().list_plugins()
            plugins = (
                listed.get("data", {}).get("plugins")
                if listed.get("ok")
                else self._list_plugins()
            )
            data = dict(result.get("data") or {})
            data["plugins"] = plugins
            return self._json_response({"ok": True, "data": data})
        config = (
            payload.get("config")
            if isinstance(payload.get("config"), dict)
            else payload
        )
        if not isinstance(config, dict):
            config = {}
        # Prefer structured raw save with secret restore when service available.
        service_result = self._plugins_gui_service().save_raw_config(trigger, config)
        if service_result.get("ok"):
            listed = self._plugins_gui_service().list_plugins()
            plugins = (
                listed.get("data", {}).get("plugins")
                if listed.get("ok")
                else self._list_plugins()
            )
            data = dict(service_result.get("data") or {})
            data["plugins"] = plugins
            return self._json_response({"ok": True, "data": data})
        ok, error = self._save_plugin_config(trigger, config)
        listed = self._plugins_gui_service().list_plugins()
        plugins = (
            listed.get("data", {}).get("plugins")
            if listed.get("ok")
            else self._list_plugins()
        )
        return self._json_response(
            {
                "ok": ok,
                "error": error,
                "data": {
                    "config": self._serialize_plugin_config(trigger),
                    "plugins": plugins,
                },
            },
            status=200 if ok else 400,
        )

    def _market_bundled_sets(self) -> tuple[set[str], set[str]]:
        manager = self._get_plugin_manager()
        if manager is None:
            return set(), set()
        root = os.path.abspath(getattr(manager, "plugin_dir", "") or "")
        identifiers: set[str] = set()
        triggers: set[str] = set()
        if root and os.path.isdir(root):
            for name in os.listdir(root):
                if name.startswith("_") or name.startswith("."):
                    continue
                if os.path.isdir(os.path.join(root, name)):
                    identifiers.add(name)
        for trigger, path in (getattr(manager, "plugin_roots", None) or {}).items():
            try:
                folder = os.path.abspath(path)
                if root and os.path.commonpath([folder, root]) == root:
                    triggers.add(str(trigger))
                    identifiers.add(os.path.basename(folder))
            except ValueError:
                continue
        return identifiers, triggers

    def _decorate_market_listings(
        self, listings: List[Dict[str, Any]], installed_root: str
    ) -> List[Dict[str, Any]]:
        from modules.gui.user_ia import capability_group, capability_group_label
        from modules.plugin_market import market_status, read_installed_version

        bundled_ids, bundled_triggers = self._market_bundled_sets()
        decorated: List[Dict[str, Any]] = []
        for item in listings:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id") or "")
            trigger = str(item.get("trigger") or "")
            group = capability_group(trigger)
            status = market_status(
                item,
                bundled_ids=bundled_ids,
                bundled_triggers=bundled_triggers,
                installed_root=installed_root,
            )
            installed_ver = ""
            if status in {"installed", "update"}:
                installed_ver = read_installed_version(Path(installed_root) / pid)
            decorated.append(
                {
                    **item,
                    "group": group,
                    "group_label": capability_group_label(group),
                    "status": status,
                    "installed_version": installed_ver,
                }
            )
        return decorated

    async def _handle_plugin_market_catalog(self, request: web.Request) -> web.Response:
        from modules.plugin_market import (
            PluginMarketError,
            default_catalog_cache_path,
            default_installed_root,
            fetch_catalog,
            http_get,
            load_cached_catalog,
            save_cached_catalog,
        )

        refresh = str(request.query.get("refresh") or "").strip().lower() in {"1", "true", "yes"}
        cache_path = default_catalog_cache_path()
        installed_root = default_installed_root()
        warning = ""
        from_cache = False

        def _load_sync():
            nonlocal warning, from_cache
            if not refresh:
                cached = load_cached_catalog(cache_path)
                if cached:
                    from_cache = True
                    return cached
            try:
                payload, listings = fetch_catalog(http_get)
                try:
                    save_cached_catalog(cache_path, payload)
                except OSError:
                    pass
                return listings
            except PluginMarketError as exc:
                warning = str(exc)
                cached = load_cached_catalog(cache_path)
                if cached:
                    from_cache = True
                    return cached
                raise

        try:
            listings = await asyncio.to_thread(_load_sync)
        except PluginMarketError as exc:
            return self._json_response(
                {"ok": False, "error": str(exc), "data": {"items": []}}, status=502
            )
        except Exception as exc:
            return self._json_response(
                {"ok": False, "error": f"读取插件市场失败：{exc}", "data": {"items": []}},
                status=500,
            )

        items = self._decorate_market_listings(listings, installed_root)
        return self._json_response(
            {
                "ok": True,
                "data": {
                    "items": items,
                    "count": len(items),
                    "from_cache": from_cache,
                    "warning": warning,
                },
            }
        )

    async def _handle_plugin_market_install(self, request: web.Request) -> web.Response:
        from modules.plugin_market import (
            PluginMarketError,
            default_catalog_cache_path,
            default_installed_root,
            fetch_catalog,
            http_get,
            install_from_github,
            load_cached_catalog,
            save_cached_catalog,
        )

        payload = await self._read_payload(request)
        plugin_id = str(payload.get("id") or "").strip()
        if not plugin_id:
            return self._json_response({"ok": False, "error": "缺少插件 ID"}, status=400)

        cache_path = default_catalog_cache_path()
        installed_root = default_installed_root()
        bundled_ids, bundled_triggers = self._market_bundled_sets()

        def _install_sync():
            listings = load_cached_catalog(cache_path)
            target = next((it for it in listings if it.get("id") == plugin_id), None)
            if target is None:
                raw_payload, listings = fetch_catalog(http_get)
                try:
                    save_cached_catalog(cache_path, raw_payload)
                except OSError:
                    pass
                target = next((it for it in listings if it.get("id") == plugin_id), None)
            if target is None:
                raise PluginMarketError(f"插件市场中未找到插件：{plugin_id}")
            install_from_github(
                target,
                installed_root=installed_root,
                bundled_ids=bundled_ids,
                bundled_triggers=bundled_triggers,
            )
            return target, listings

        try:
            target, listings = await asyncio.to_thread(_install_sync)
        except PluginMarketError as exc:
            return self._json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return self._json_response({"ok": False, "error": f"安装失败：{exc}"}, status=500)

        manager = self._get_plugin_manager()
        if manager is not None and hasattr(manager, "load_plugins"):
            try:
                await asyncio.to_thread(manager.load_plugins)
            except Exception:
                pass

        items = self._decorate_market_listings(listings, installed_root)
        return self._json_response(
            {
                "ok": True,
                "message": f"已完成安装「{target.get('name') or plugin_id}」并热加载生效",
                "data": {"items": items},
            }
        )

    async def _handle_plugin_market_uninstall(self, request: web.Request) -> web.Response:
        from modules.plugin_market import (
            PluginMarketError,
            default_catalog_cache_path,
            default_installed_root,
            load_cached_catalog,
            uninstall_plugin,
        )

        payload = await self._read_payload(request)
        plugin_id = str(payload.get("id") or "").strip()
        if not plugin_id:
            return self._json_response({"ok": False, "error": "缺少插件 ID"}, status=400)

        cache_path = default_catalog_cache_path()
        installed_root = default_installed_root()

        try:
            await asyncio.to_thread(uninstall_plugin, plugin_id, installed_root)
        except PluginMarketError as exc:
            return self._json_response({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            return self._json_response({"ok": False, "error": f"移除失败：{exc}"}, status=500)

        manager = self._get_plugin_manager()
        if manager is not None and hasattr(manager, "load_plugins"):
            try:
                await asyncio.to_thread(manager.load_plugins)
            except Exception:
                pass

        listings = load_cached_catalog(cache_path)
        items = self._decorate_market_listings(listings, installed_root)
        return self._json_response(
            {
                "ok": True,
                "message": f"已移除插件「{plugin_id}」",
                "data": {"items": items},
            }
        )

    async def _handle_dependency_scan(self, _request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        return self._json_response({"ok": True, "data": self._scan_dependencies(root)})

    async def _handle_dependency_install(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = await self._read_payload(request)
        confirm = bool(payload.get("confirm") or payload.get("confirmed"))
        result = self._install_dependencies(root, confirm=confirm)
        ok = str(result.get("ok", "0")) == "1"
        status = 200 if ok else 500
        if result.get("code") == "confirmation_required":
            status = 409
        return self._json_response(
            {"ok": ok, "data": result, "error": result.get("message", "")},
            status=status,
        )

    async def _handle_knowledge_list(self, _request: web.Request) -> web.Response:
        result = self._knowledge_gui_service().list_dirs()
        if not result.get("ok"):
            return self._json_response(result, status=self._knowledge_result_status(result))
        return self._json_response(result)

    async def _handle_knowledge_save_dirs(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        dirs = payload.get("dirs") if isinstance(payload.get("dirs"), list) else payload
        result = self._knowledge_gui_service().save_dirs(dirs)
        if not result.get("ok"):
            return self._json_response(result, status=self._knowledge_result_status(result))
        return self._json_response(result)

    async def _handle_knowledge_stats(self, _request: web.Request) -> web.Response:
        result = self._knowledge_gui_service().stats()
        if not result.get("ok"):
            return self._json_response(result, status=self._knowledge_result_status(result))
        return self._json_response(result)

    async def _handle_knowledge_search(self, request: web.Request) -> web.Response:
        query = str(request.query.get("query") or request.query.get("q") or "").strip()
        if not query:
            payload = await self._read_payload(request)
            query = str(payload.get("query") or payload.get("q") or "").strip()
            limit = int(payload.get("limit") or 5)
        else:
            limit = int(request.query.get("limit") or 5)
        result = self._knowledge_gui_service().search(query, limit=limit)
        if not result.get("ok"):
            return self._json_response(result, status=self._knowledge_result_status(result))
        return self._json_response(result)

    async def _handle_knowledge_import(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        path = str(payload.get("path") or "").strip()
        result = await asyncio.to_thread(
            self._knowledge_gui_service().import_file, path
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._knowledge_result_status(result))
        return self._json_response(result)

    async def _handle_knowledge_rebuild(self, _request: web.Request) -> web.Response:
        # Collection rebuild can touch Chroma on disk; keep the event loop free.
        result = await asyncio.to_thread(self._knowledge_gui_service().rebuild)
        if not result.get("ok"):
            return self._json_response(result, status=self._knowledge_result_status(result))
        return self._json_response(result)

    async def _handle_knowledge_delete_dirs(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        dirs = payload.get("dirs") if isinstance(payload.get("dirs"), list) else []
        result = await asyncio.to_thread(
            self._knowledge_gui_service().delete_by_dirs, dirs
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._knowledge_result_status(result))
        return self._json_response(result)

    async def _handle_knowledge_learn(self, _request: web.Request) -> web.Response:
        # Long-running ingest must not block the aiohttp event loop.
        result = await asyncio.to_thread(
            self._knowledge_gui_service().learn_configured_dirs
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._knowledge_result_status(result))
        return self._json_response(result)

    async def _handle_knowledge_create_doc(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._knowledge_gui_service().create_doc(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._knowledge_result_status(result))
        return self._json_response(result)

    async def _handle_diary_list(self, request: web.Request) -> web.Response:
        result = self._diary_gui_service().list_diaries(
            query=str(request.query.get("query") or ""),
            limit=int(request.query.get("limit") or 500),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._diary_result_status(result))
        return self._json_response(result)

    async def _handle_diary_get(self, request: web.Request) -> web.Response:
        diary_id = str(request.query.get("id") or request.query.get("diary_id") or "").strip()
        result = self._diary_gui_service().get_diary(diary_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._diary_result_status(result))
        return self._json_response(result)

    async def _handle_diary_upsert(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._diary_gui_service().upsert_diary(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._diary_result_status(result))
        return self._json_response(result)

    async def _handle_diary_delete(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        diary_id = str(payload.get("id") or payload.get("diary_id") or "").strip()
        result = self._diary_gui_service().delete_diary(diary_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._diary_result_status(result))
        return self._json_response(result)

    async def _handle_diary_export(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        ids = payload.get("ids") if isinstance(payload.get("ids"), list) else None
        result = self._diary_gui_service().export_markdown(
            query=str(payload.get("query") or ""),
            ids=ids,
            path=str(payload.get("path") or ""),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._diary_result_status(result))
        return self._json_response(result)

    def _gacha_web_action(self):
        manager = self._get_plugin_manager()
        disabled = getattr(manager, "disabled_plugins", set())
        fallback = None
        for trigger, plugin in dict(getattr(manager, "plugins", {}) or {}).items():
            if trigger in disabled:
                continue
            action = getattr(plugin, "handle_gacha_web_action", None)
            if callable(action):
                return action
            legacy = getattr(plugin, "handle_hsr_gacha_web_action", None)
            if fallback is None and callable(legacy):
                fallback = legacy
        return fallback

    def _hsr_gacha_web_action(self):
        return self._gacha_web_action()

    async def _handle_gacha(self, request: web.Request) -> web.StreamResponse:
        action = request.match_info["operation"]
        params = await self._read_payload(request) if request.method == "POST" else dict(request.query)
        handler = self._gacha_web_action()
        if handler is None:
            return self._json_response({"ok": False, "error": "plugin_unavailable"}, status=503)
        try:
            status, data = await asyncio.to_thread(handler, action, params)
            if action == "report-image" and status == 200:
                return web.FileResponse(path=data, headers={"Cache-Control": "no-store"})
            if action == "capture-ca" and status == 200:
                return web.FileResponse(
                    path=data,
                    headers={
                        "Content-Type": "application/x-x509-ca-cert",
                        "Content-Disposition": 'attachment; filename="SuzuGachaCA.crt"',
                        "Cache-Control": "no-store",
                    },
                )
            return self._json_response(data, status=status)
        except Exception as exc:
            return self._json_response({"ok": False, "error": str(exc)}, status=500)

    async def _handle_hsr_gacha(self, request: web.Request) -> web.StreamResponse:
        return await self._handle_gacha(request)

    def _info_sources_gui_service(self):
        from services.gui_api.info_sources_service import InfoSourcesGuiService
        from services.info_sources.defaults import SOURCE_ROOT
        from services.info_sources.factory import secret_store

        try:
            store = secret_store()
        except Exception:
            store = None
        return InfoSourcesGuiService(source_root=SOURCE_ROOT, secret_store=store)

    def _info_gateway_default_city(self) -> tuple[str, bool]:
        from services.info_sources.factory import setting_value

        manager = self._get_plugin_manager()
        if manager is None:
            return "", False
        disabled = set(getattr(manager, "disabled_plugins", ()) or ())
        enabled = "info_gateway" not in disabled
        plugin = (getattr(manager, "plugins", {}) or {}).get("info_gateway")
        if plugin is not None:
            return setting_value(getattr(plugin, "settings", {}), "default_city"), enabled
        cfg = (getattr(manager, "plugin_configs", {}) or {}).get("info_gateway") or {}
        return setting_value(cfg.get("settings"), "default_city"), enabled

    async def _handle_info_sources_overview(self, request: web.Request) -> web.Response:
        provider_id = str(request.query.get("provider_id") or "").strip()
        service = self._info_sources_gui_service()
        result = await asyncio.to_thread(service.list_overview, provider_id)
        if not result.get("ok"):
            return self._json_response(result, status=400)
        city, plugin_enabled = self._info_gateway_default_city()
        data = dict(result.get("data") or {})
        data["default_city"] = city
        data["plugin_enabled"] = plugin_enabled
        return self._json_response({"ok": True, "data": data})

    async def _handle_info_sources_endpoint_get(self, request: web.Request) -> web.Response:
        endpoint_id = str(request.query.get("id") or request.query.get("endpoint_id") or "").strip()
        provider_id = str(request.query.get("provider_id") or "").strip()
        service = self._info_sources_gui_service()
        result = await asyncio.to_thread(service.get_endpoint, endpoint_id, provider_id=provider_id)
        return self._json_response(result, status=200 if result.get("ok") else 404)

    async def _handle_info_sources_endpoint_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        service = self._info_sources_gui_service()
        result = await asyncio.to_thread(service.save_endpoint, payload)
        return self._json_response(result, status=200 if result.get("ok") else 400)

    async def _handle_info_sources_provider_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        service = self._info_sources_gui_service()
        result = await asyncio.to_thread(service.save_provider, payload)
        return self._json_response(result, status=200 if result.get("ok") else 400)

    async def _handle_info_sources_draft(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        text = str(payload.get("text") or "")
        service = self._info_sources_gui_service()
        result = await asyncio.to_thread(service.build_draft, text)
        return self._json_response(result, status=200 if result.get("ok") else 400)

    async def _handle_info_sources_token(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        service = self._info_sources_gui_service()
        result = await asyncio.to_thread(service.update_token, payload)
        return self._json_response(result, status=200 if result.get("ok") else 400)

    async def _handle_info_sources_settings_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        default_city = str(payload.get("default_city") or "").strip()
        result = self._plugins_gui_service().save_settings(
            "info_gateway", {"default_city": default_city}
        )
        if not result.get("ok"):
            return self._json_response(result, status=400)
        city, plugin_enabled = self._info_gateway_default_city()
        return self._json_response(
            {"ok": True, "data": {"default_city": city or default_city, "plugin_enabled": plugin_enabled}}
        )

    async def _handle_info_sources_test(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        service = self._info_sources_gui_service()
        result = await service.test_endpoint(payload)
        return self._json_response(result, status=200 if result.get("ok") else 400)

    async def _handle_info_sources_query(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        service = self._info_sources_gui_service()
        default_city, _ = self._info_gateway_default_city()
        result = await service.quick_query(payload, default_city=default_city)
        return self._json_response(result, status=200 if result.get("ok") else 400)

    async def _handle_memory_core_list(self, request: web.Request) -> web.Response:
        result = self._memory_gui_service().list_core_records(
            status=str(request.query.get("status") or "active"),
            person_id=str(request.query.get("person_id") or ""),
            category_id=str(request.query.get("category_id") or "all"),
            query=str(request.query.get("query") or ""),
            limit=int(request.query.get("limit") or 500),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_core_profile(self, request: web.Request) -> web.Response:
        result = self._memory_gui_service().get_profile_overview(
            person_id=str(request.query.get("person_id") or "owner"),
            limit=int(request.query.get("limit") or 500),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_core_get(self, request: web.Request) -> web.Response:
        record_id = str(request.query.get("id") or request.query.get("record_id") or "").strip()
        result = self._memory_gui_service().get_core_record(record_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_core_upsert(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._memory_gui_service().upsert_core_record(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_core_delete(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        record_id = str(payload.get("id") or payload.get("record_id") or "").strip()
        result = self._memory_gui_service().delete_core_record(record_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_core_category(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        record_id = str(payload.get("id") or payload.get("record_id") or "").strip()
        category_id = str(payload.get("category_id") or payload.get("category_override") or "")
        result = self._memory_gui_service().set_category_override(record_id, category_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_vector_status(self, _request: web.Request) -> web.Response:
        result = self._memory_gui_service().vector_status()
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_vector_rebuild(self, _request: web.Request) -> web.Response:
        result = self._memory_gui_service().rebuild_vector_index()
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_embedding_test(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._memory_gui_service().test_embedding(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_embedding_get(self, _request: web.Request) -> web.Response:
        result = self._memory_gui_service().get_embedding_selection()
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_embedding_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._memory_gui_service().save_embedding_selection(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_ollama_status(self, _request: web.Request) -> web.Response:
        result = self._memory_gui_service().get_ollama_status()
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_memory_ollama_ensure(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = await asyncio.to_thread(
            self._memory_gui_service().ensure_ollama, payload
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._memory_result_status(result))
        return self._json_response(result)

    async def _handle_external_services_list(self, _request: web.Request) -> web.Response:
        result = self._external_services_gui_service().list_services()
        if not result.get("ok"):
            return self._json_response(
                result, status=self._external_services_result_status(result)
            )
        return self._json_response(result)

    async def _handle_external_services_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._external_services_gui_service().save_services(payload)
        if not result.get("ok"):
            return self._json_response(
                result, status=self._external_services_result_status(result)
            )
        return self._json_response(result)

    async def _handle_external_services_ensure(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = await asyncio.to_thread(
            self._external_services_gui_service().ensure, payload
        )
        if not result.get("ok"):
            return self._json_response(
                result, status=self._external_services_result_status(result)
            )
        return self._json_response(result)

    async def _handle_external_services_stop(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = await asyncio.to_thread(
            self._external_services_gui_service().stop, payload
        )
        if not result.get("ok"):
            return self._json_response(
                result, status=self._external_services_result_status(result)
            )
        return self._json_response(result)

    async def _handle_memory_items(self, request: web.Request) -> web.Response:
        payload = dict(request.query)
        return self._json_response(
            {"ok": True, "data": self._list_memory_items(payload)}
        )

    async def _handle_memory_item_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        data = self._upsert_memory_item(payload)
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 400,
        )

    async def _handle_memory_item_delete(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        data = self._delete_memory_item(payload)
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 400,
        )

    async def _handle_memory_episodes(self, request: web.Request) -> web.Response:
        payload = dict(request.query)
        return self._json_response(
            {"ok": True, "data": self._list_memory_episodes(payload)}
        )

    async def _handle_memory_episode_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        data = self._upsert_episode(payload)
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 400,
        )

    async def _handle_memory_episode_delete(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        data = self._delete_episode(payload)
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 400,
        )

    async def _handle_transcript_list(self, request: web.Request) -> web.Response:
        payload = dict(request.query)
        return self._json_response({"ok": True, "data": self._list_transcript(payload)})

    async def _handle_transcript_delete(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        data = self._delete_transcript(payload)
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 400,
        )

    async def _handle_transcript_clear(self, _request: web.Request) -> web.Response:
        data = self._clear_transcript()
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 400,
        )

    async def _handle_qq_profiles(self, request: web.Request) -> web.Response:
        payload = dict(request.query)
        data = self._list_qq_profiles(payload)
        return self._json_response({"ok": True, "data": data})

    async def _handle_qq_profile_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        data = self._upsert_qq_profile(payload)
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 400,
        )

    async def _handle_qq_profile_delete(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        data = self._delete_qq_profile(payload)
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 400,
        )

    async def _handle_events(self, request: web.Request) -> web.Response:
        root = self._find_backend_root(os.getcwd())
        if not root:
            return self._json_response(
                {"ok": False, "error": "backend_not_found"}, status=404
            )
        payload = dict(request.query)
        return self._json_response(
            {"ok": True, "data": self._list_recent_events(root, payload)}
        )

    async def _handle_outbound_records(self, request: web.Request) -> web.Response:
        payload = dict(request.query)
        data = self._list_outbound_records(payload)
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 503,
        )

    async def _handle_reply_effects(self, request: web.Request) -> web.Response:
        payload = dict(request.query)
        data = self._list_reply_effects(payload)
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 503,
        )

    async def _handle_deferred_tool_stats(self, _request: web.Request) -> web.Response:
        data = self._get_deferred_tool_stats()
        ok = not data.get("error")
        return self._json_response(
            {"ok": ok, "data": data, "error": data.get("error", "")},
            status=200 if ok else 503,
        )

    async def _handle_activity_events(self, request: web.Request) -> web.Response:
        store = self._get_memory_store()
        if store is None:
            return self._json_response(
                {"ok": False, "error": "memory_store_unavailable"}, status=500
            )
        payload = dict(request.query)
        limit = max(1, min(5000, int(payload.get("limit", 200) or 200)))
        date_str = str(payload.get("date") or "").strip()
        try:
            rows = store.list_activity_events(limit=limit, date_str=date_str)
            return self._json_response({"ok": True, "data": rows})
        except Exception as exc:
            return self._json_response(
                {"ok": False, "error": f"activity_events_failed: {exc}"},
                status=500,
            )


    async def _handle_activity_config(self, _request: web.Request) -> web.Response:
        app = self.app_ref
        if app is not None and hasattr(app, "get_activity_client_config"):
            try:
                data = app.get_activity_client_config()
            except Exception as exc:
                return self._json_response(
                    {"ok": False, "error": f"activity_config_unavailable: {exc}"},
                    status=500,
                )
            if not isinstance(data, dict):
                return self._json_response(
                    {"ok": False, "error": "activity_config_invalid"},
                    status=500,
                )
            return self._json_response({"ok": True, "data": dict(data)})

        # Fallback when app_ref is missing methods (e.g. partial stubs in tests).
        settings: Dict[str, Any] = {}
        if app is not None and hasattr(app, "_load_runtime_settings"):
            try:
                loaded = app._load_runtime_settings()
                if isinstance(loaded, dict):
                    settings = loaded
            except Exception:
                settings = {}

        from modules.external_settings import activity_client_config

        data = activity_client_config(settings)
        return self._json_response({"ok": True, "data": data})

    async def _handle_sedentary_get(self, _request: web.Request) -> web.Response:
        result = self._sedentary_gui_service().get_settings()
        if not result.get("ok"):
            return self._json_response(result, status=self._sedentary_result_status(result))
        return self._json_response(result)

    async def _handle_sedentary_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._sedentary_gui_service().save_settings(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._sedentary_result_status(result))
        return self._json_response(result)

    async def _handle_sedentary_preview(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._sedentary_gui_service().preview(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._sedentary_result_status(result))
        return self._json_response(result)

    async def _handle_sedentary_ack(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = str(payload.get("result") or "dismiss").strip().lower()
        if result not in {"snooze", "dismiss", "disabled"}:
            result = "dismiss"
        app = self.app_ref
        ack = getattr(app, "acknowledge_sedentary_popup", None) if app is not None else None
        if callable(ack):
            outcome = ack(result)
            if isinstance(outcome, dict) and not outcome.get("ok", True):
                return self._json_response(
                    outcome, status=self._sedentary_result_status(outcome)
                )
            return self._json_response(
                outcome
                if isinstance(outcome, dict)
                else {"ok": True, "data": {"result": result}}
            )
        sensor = getattr(app, "screen_sensor", None) if app is not None else None
        if sensor is None or not hasattr(sensor, "acknowledge_sedentary_popup"):
            return self._json_response(
                {"ok": False, "error": "screen_sensor_unavailable"},
                status=503,
            )
        sensor.acknowledge_sedentary_popup(result)
        return self._json_response({"ok": True, "data": {"result": result}})

    async def _handle_info_sources_list(self, request: web.Request) -> web.Response:
        provider_id = str(request.query.get("provider_id") or request.query.get("provider") or "").strip()
        result = self._info_sources_gui_service().list_overview(provider_id=provider_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._info_sources_result_status(result))
        return self._json_response(result)

    async def _handle_info_sources_endpoint_get(self, request: web.Request) -> web.Response:
        endpoint_id = str(request.query.get("id") or request.query.get("endpoint_id") or "").strip()
        provider_id = str(request.query.get("provider_id") or request.query.get("provider") or "").strip()
        result = self._info_sources_gui_service().get_endpoint(endpoint_id, provider_id=provider_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._info_sources_result_status(result))
        return self._json_response(result)

    async def _handle_info_sources_endpoint_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._info_sources_gui_service().save_endpoint(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._info_sources_result_status(result))
        return self._json_response(result)

    async def _handle_info_sources_token(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._info_sources_gui_service().update_token(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._info_sources_result_status(result))
        return self._json_response(result)

    async def _handle_info_sources_draft(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        text = str(payload.get("text") or payload.get("doc") or "").strip()
        result = self._info_sources_gui_service().build_draft(text)
        if not result.get("ok"):
            return self._json_response(result, status=self._info_sources_result_status(result))
        return self._json_response(result)

    async def _handle_info_sources_test(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = await self._info_sources_gui_service().test_endpoint(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._info_sources_result_status(result))
        return self._json_response(result)

    async def _handle_expression_list(self, request: web.Request) -> web.Response:
        result = self._expression_library_gui_service().list_patterns(
            character_name=str(request.query.get("character_name") or "").strip(),
            scene=str(request.query.get("scene") or "").strip(),
            query=str(request.query.get("query") or request.query.get("q") or "").strip(),
            enabled_only=str(request.query.get("enabled_only") or "").strip().lower()
            in {"1", "true", "yes"},
            limit=int(request.query.get("limit") or 500),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._expression_result_status(result))
        return self._json_response(result)

    async def _handle_expression_get(self, request: web.Request) -> web.Response:
        pattern_id = str(request.query.get("id") or "").strip()
        result = self._expression_library_gui_service().get_pattern(pattern_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._expression_result_status(result))
        return self._json_response(result)

    async def _handle_expression_upsert(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._expression_library_gui_service().upsert_pattern(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._expression_result_status(result))
        return self._json_response(result)

    async def _handle_expression_delete(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        pattern_id = str(payload.get("id") or request.query.get("id") or "").strip()
        result = self._expression_library_gui_service().delete_pattern(pattern_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._expression_result_status(result))
        return self._json_response(result)

    async def _handle_expression_set_enabled(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        ids = payload.get("ids") if isinstance(payload.get("ids"), list) else []
        if not ids and payload.get("id"):
            ids = [payload.get("id")]
        result = self._expression_library_gui_service().set_enabled(
            ids, bool(payload.get("enabled", True))
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._expression_result_status(result))
        return self._json_response(result)

    async def _handle_expression_runtime_get(self, _request: web.Request) -> web.Response:
        result = self._expression_library_gui_service().get_runtime()
        if not result.get("ok"):
            return self._json_response(result, status=self._expression_result_status(result))
        return self._json_response(result)

    async def _handle_expression_runtime_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._expression_library_gui_service().save_runtime(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._expression_result_status(result))
        return self._json_response(result)

    async def _handle_meme_list(self, request: web.Request) -> web.Response:
        result = self._meme_pack_gui_service().list_assets(
            query=str(request.query.get("query") or request.query.get("q") or "").strip(),
            include_disabled=str(request.query.get("include_disabled") or "1")
            .strip()
            .lower()
            not in {"0", "false", "no"},
            limit=int(request.query.get("limit") or 500),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._meme_result_status(result))
        return self._json_response(result)

    async def _handle_meme_get(self, request: web.Request) -> web.Response:
        asset_id = str(request.query.get("id") or "").strip()
        result = self._meme_pack_gui_service().get_asset(asset_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._meme_result_status(result))
        return self._json_response(result)

    async def _handle_meme_file(self, request: web.Request) -> web.StreamResponse:
        asset_id = str(request.query.get("id") or "").strip()
        if not asset_id:
            return self._json_response({"ok": False, "error": "missing_id"}, status=400)
        result = self._meme_pack_gui_service().get_asset(asset_id)
        if not result.get("ok"):
            return self._json_response(result, status=self._meme_result_status(result))
        data = result.get("data") or {}
        asset = data.get("asset") if isinstance(data.get("asset"), dict) else data
        file_path = str(asset.get("file_path") or "").strip()
        if not file_path:
            return self._json_response({"ok": False, "error": "file_not_found"}, status=404)
        path = Path(file_path).expanduser()
        if not path.is_file():
            return self._json_response({"ok": False, "error": "file_not_found"}, status=404)
        import mimetypes

        mime, _ = mimetypes.guess_type(str(path))
        if not str(mime or "").startswith("image/"):
            return self._json_response({"ok": False, "error": "unsupported_media"}, status=415)
        resp = web.FileResponse(path=path)
        resp.headers["Cache-Control"] = "private, max-age=3600"
        return resp

    async def _handle_meme_update(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._meme_pack_gui_service().update_asset(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._meme_result_status(result))
        return self._json_response(result)

    async def _handle_meme_set_enabled(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        ids = payload.get("ids") if isinstance(payload.get("ids"), list) else []
        if not ids and payload.get("id") is not None:
            ids = [payload.get("id")]
        result = self._meme_pack_gui_service().set_enabled(ids, bool(payload.get("enabled", True)))
        if not result.get("ok"):
            return self._json_response(result, status=self._meme_result_status(result))
        return self._json_response(result)

    async def _handle_meme_delete(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        ids = payload.get("ids") if isinstance(payload.get("ids"), list) else []
        if not ids and payload.get("id") is not None:
            ids = [payload.get("id")]
        result = self._meme_pack_gui_service().delete_assets(
            ids, delete_files=bool(payload.get("delete_files", False))
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._meme_result_status(result))
        return self._json_response(result)

    async def _handle_meme_stats(self, _request: web.Request) -> web.Response:
        result = self._meme_pack_gui_service().stats()
        if not result.get("ok"):
            return self._json_response(result, status=self._meme_result_status(result))
        return self._json_response(result)

    async def _handle_tts_config_get(self, _request: web.Request) -> web.Response:
        app_ref = self.app_ref
        if app_ref is None or not hasattr(app_ref, "get_tts_settings_snapshot"):
            return self._json_response(
                {"ok": False, "error": "tts_config_unavailable"}, status=503
            )
        return self._json_response({"ok": True, "data": app_ref.get_tts_settings_snapshot()})

    async def _handle_tts_config_save(self, request: web.Request) -> web.Response:
        app_ref = self.app_ref
        if app_ref is None or not hasattr(app_ref, "save_tts_settings"):
            return self._json_response(
                {"ok": False, "error": "tts_config_unavailable"}, status=503
            )
        payload = await self._read_payload(request)
        try:
            saved = app_ref.save_tts_settings(payload)
            return self._json_response(
                {"ok": True, "data": saved, "runtime": self._build_runtime_status()}
            )
        except Exception as exc:
            return self._json_response({"ok": False, "error": str(exc)}, status=400)

    async def _handle_tts_test(self, request: web.Request) -> web.Response:
        app_ref = self.app_ref
        tts_obj = getattr(app_ref, "tts", None) if app_ref is not None else None
        if tts_obj is None:
            return self._json_response(
                {"ok": False, "error": "tts_not_initialized"}, status=503
            )
        payload = await self._read_payload(request)
        sample_text = str(
            payload.get("text") or "你好呀，这是当前语音合成模型的测试声音。"
        ).strip()[:120]
        source_id = str(payload.get("source_id") or "").strip() or None
        if not sample_text:
            return self._json_response({"ok": False, "error": "empty_text"}, status=400)
        t0 = time.monotonic()
        audio_path = None
        try:
            audio_path, duration = await tts_obj.synthesize_once(
                sample_text, ignore_desktop_mute=True, source_id=source_id
            )
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            if not audio_path or not os.path.isfile(audio_path):
                status = tts_obj.tts_status() if hasattr(tts_obj, "tts_status") else {}
                err = status.get("last_error") or status.get("cloud_error") or status.get("reason") or "语音合成未返回音频"
                return self._json_response({"ok": False, "error": str(err)}, status=502)
            import base64 as _base64

            raw = Path(audio_path).read_bytes()
            ext = Path(audio_path).suffix.lower()
            mime = "audio/wav" if ext == ".wav" else "audio/mpeg"
            b64 = _base64.b64encode(raw).decode("ascii")
            status = tts_obj.tts_status() if hasattr(tts_obj, "tts_status") else {}
            return self._json_response(
                {
                    "ok": True,
                    "data": {
                        "audio_data_url": f"data:{mime};base64,{b64}",
                        "duration_sec": round(float(duration or 0.0), 2),
                        "elapsed_ms": elapsed_ms,
                        "size_bytes": len(raw),
                        "provider": status.get("provider") or "auto",
                        "backend": status.get("last_used_source") or status.get("backend") or "edge",
                        "reason": status.get("reason") or "",
                    },
                }
            )
        except Exception as exc:
            return self._json_response({"ok": False, "error": str(exc)}, status=500)
        finally:
            if audio_path:
                try:
                    os.remove(audio_path)
                except OSError:
                    pass

    async def _handle_asr_get(self, _request: web.Request) -> web.Response:
        result = self._asr_gui_service().get_settings()
        if not result.get("ok"):
            return self._json_response(result, status=400)
        return self._json_response(result)

    async def _handle_asr_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._asr_gui_service().save_settings(payload)
        if not result.get("ok"):
            return self._json_response(result, status=400)
        return self._json_response(result)

    async def _handle_asr_preview(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._asr_gui_service().preview(payload)
        if not result.get("ok"):
            return self._json_response(result, status=400)
        return self._json_response(result)

    async def _handle_sensor_prompts_get(self, _request: web.Request) -> web.Response:
        result = self._sensor_prompts_gui_service().get_settings()
        if not result.get("ok"):
            return self._json_response(result, status=400)
        return self._json_response(result)

    async def _handle_sensor_prompts_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._sensor_prompts_gui_service().save_settings(payload)
        if not result.get("ok"):
            return self._json_response(result, status=400)
        return self._json_response(result)

    async def _handle_sensor_prompts_preview(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._sensor_prompts_gui_service().preview(payload)
        if not result.get("ok"):
            return self._json_response(result, status=400)
        return self._json_response(result)

    async def _handle_theme_get(self, _request: web.Request) -> web.Response:
        result = self._theme_gui_service().list_themes()
        if not result.get("ok"):
            return self._json_response(result, status=self._theme_result_status(result))
        return self._json_response(result)

    async def _handle_theme_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._theme_gui_service().save(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._theme_result_status(result))
        return self._json_response(result)

    async def _handle_qq_gateway_get(self, _request: web.Request) -> web.Response:
        result = self._qq_gateway_gui_service().get_settings()
        if not result.get("ok"):
            return self._json_response(result, status=self._qq_gateway_result_status(result))
        return self._json_response(result)

    async def _handle_qq_gateway_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._qq_gateway_gui_service().save_settings(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._qq_gateway_result_status(result))
        return self._json_response(result)

    async def _handle_app_rules_list(self, _request: web.Request) -> web.Response:
        result = self._app_rules_gui_service().list_rules()
        if not result.get("ok"):
            return self._json_response(result, status=self._app_rules_result_status(result))
        return self._json_response(result)

    async def _handle_app_rules_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        rules = payload.get("rules") if isinstance(payload.get("rules"), list) else payload
        result = self._app_rules_gui_service().save_rules(rules)
        if not result.get("ok"):
            return self._json_response(result, status=self._app_rules_result_status(result))
        return self._json_response(result)

    async def _handle_app_rules_test(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._app_rules_gui_service().test_match(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._app_rules_result_status(result))
        return self._json_response(result)

    async def _handle_logs_list(self, _request: web.Request) -> web.Response:
        result = self._logs_gui_service().list_logs()
        if not result.get("ok"):
            return self._json_response(result, status=self._logs_result_status(result))
        return self._json_response(result)

    async def _handle_logs_tail(self, request: web.Request) -> web.Response:
        name = str(request.query.get("name") or "").strip()
        if not name:
            payload = await self._read_payload(request)
            name = str(payload.get("name") or "").strip()
            max_bytes = payload.get("max_bytes")
        else:
            max_bytes = request.query.get("max_bytes")
        try:
            max_bytes_i = int(max_bytes) if max_bytes not in (None, "") else None
        except Exception:
            max_bytes_i = None
        result = self._logs_gui_service().tail(name, max_bytes=max_bytes_i)
        if not result.get("ok"):
            return self._json_response(result, status=self._logs_result_status(result))
        return self._json_response(result)

    async def _handle_status_screen_get(self, _request: web.Request) -> web.Response:
        result = self._status_screen_gui_service().get_config()
        if not result.get("ok"):
            return self._json_response(result, status=self._status_screen_result_status(result))
        return self._json_response(result)

    async def _handle_status_screen_save(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._status_screen_gui_service().save_config(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._status_screen_result_status(result))
        return self._json_response(result)

    async def _handle_status_screen_test(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._status_screen_gui_service().test_publish(payload)
        if not result.get("ok"):
            return self._json_response(result, status=self._status_screen_result_status(result))
        return self._json_response(result)

    async def _handle_status_screen_convert(self, request: web.Request) -> web.Response:
        payload = await self._read_payload(request)
        result = self._status_screen_gui_service().convert_image(
            path=str(payload.get("path") or "").strip(),
            image_base64=str(payload.get("image_base64") or payload.get("image") or ""),
            size=int(payload.get("size") or 32),
        )
        if not result.get("ok"):
            return self._json_response(result, status=self._status_screen_result_status(result))
        return self._json_response(result)

    async def _handle_activity_ingest(self, request: web.Request) -> web.Response:
        store = self._get_memory_store()
        if store is None:
            return self._json_response(
                {"ok": False, "error": "memory_store_unavailable"}, status=500
            )
        try:
            payload = await request.json(loads=json.loads)
        except Exception as exc:
            return self._json_response(
                {"ok": False, "error": f"bad_json: {exc}"}, status=400
            )
        if not isinstance(payload, dict):
            return self._json_response(
                {"ok": False, "error": "payload_must_be_object"}, status=400
            )
        source = str(payload.get("source") or "").strip()
        if source != LIVE2D_ACTIVITY_SOURCE:
            return self._json_response(
                {
                    "ok": False,
                    "error": "invalid_activity_source",
                    "expected": LIVE2D_ACTIVITY_SOURCE,
                },
                status=400,
            )
        try:
            if hasattr(store, "ingest_activity_event"):
                result = store.ingest_activity_event(payload)
            else:
                store.add_activity_event(payload)
                result = {"latest": False, "historized": True}
            chat = getattr(self.app_ref, "chat_service", None)
            presence = getattr(chat, "desktop_presence", None)
            if presence is not None:
                presence.observe(payload)
            self._request_work_session_status_refresh()
            return self._json_response({"ok": True, **result})
        except Exception as exc:
            return self._json_response(
                {"ok": False, "error": f"save_failed: {exc}"}, status=500
            )

    async def _handle_media_download(self, request: web.Request) -> web.Response:
        ticket = str(request.match_info.get("ticket") or "").strip()
        if not ticket:
            return self._json_response(
                {"ok": False, "error": "ticket_required"}, status=400
            )
        try:
            opened = self.media_registry.consume(ticket)
        except MediaTicketError as exc:
            return self._json_response(
                {"ok": False, "error": str(exc)}, status=404
            )
        except Exception as exc:
            return self._json_response(
                {"ok": False, "error": f"media_unavailable: {exc}"}, status=500
            )
        return web.FileResponse(
            path=opened.path,
            headers={
                "Content-Type": opened.media_type,
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def _async_start(self) -> None:
        app = web.Application(middlewares=[self._cors_middleware, self._auth_middleware])
        app.router.add_get(self._api_path("/health"), self._handle_health)
        # Keep /health also available without trailing prefix mismatches for probes.
        app.router.add_get(
            self._api_path("/runtime/status"), self._handle_runtime_status
        )
        app.router.add_post(
            self._api_path("/runtime/control"), self._handle_runtime_control
        )
        app.router.add_get(self._api_path("/settings"), self._handle_settings_get)
        app.router.add_get(self._api_path("/models"), self._handle_models_get)
        app.router.add_post(self._api_path("/models/upsert"), self._handle_models_upsert)
        app.router.add_post(self._api_path("/models/delete"), self._handle_models_delete)
        app.router.add_post(self._api_path("/models/providers/upsert"), self._handle_providers_upsert)
        app.router.add_post(self._api_path("/models/providers/delete"), self._handle_providers_delete)
        app.router.add_post(self._api_path("/models/router"), self._handle_models_router_save)
        app.router.add_post(self._api_path("/models/probe"), self._handle_models_probe)
        app.router.add_get(self._api_path("/dashboard"), self._handle_dashboard_get)
        app.router.add_get(self._api_path("/characters"), self._handle_characters_list)
        app.router.add_get(self._api_path("/characters/get"), self._handle_characters_get)
        app.router.add_post(self._api_path("/characters/upsert"), self._handle_characters_upsert)
        app.router.add_post(self._api_path("/characters/delete"), self._handle_characters_delete)
        app.router.add_post(self._api_path("/characters/activate"), self._handle_characters_activate)
        app.router.add_post(
            self._api_path("/characters/costumes/upsert"),
            self._handle_characters_costume_upsert,
        )
        app.router.add_post(
            self._api_path("/characters/costumes/delete"),
            self._handle_characters_costume_delete,
        )
        app.router.add_post(
            self._api_path("/characters/costumes/wear"),
            self._handle_characters_costume_wear,
        )
        app.router.add_get(
            self._api_path("/characters/badge/current"),
            self._handle_characters_badge_current,
        )
        app.router.add_get(
            self._api_path("/characters/badge"),
            self._handle_characters_badge_get,
        )
        app.router.add_post(
            self._api_path("/characters/badge/import"),
            self._handle_characters_badge_import,
        )
        app.router.add_post(
            self._api_path("/characters/badge/update"),
            self._handle_characters_badge_update,
        )
        app.router.add_post(
            self._api_path("/characters/badge/clear"),
            self._handle_characters_badge_clear,
        )
        app.router.add_get(
            self._api_path("/characters/costume-meta"),
            self._handle_character_costume_meta,
        )
        app.router.add_post(
            self._api_path("/characters/preview-motion"),
            self._handle_character_preview_motion,
        )
        app.router.add_post(
            self._api_path("/characters/preview-expression"),
            self._handle_character_preview_expression,
        )
        app.router.add_get(self._api_path("/plugins"), self._handle_plugin_list)
        app.router.add_post(
            self._api_path("/plugins/toggle"), self._handle_plugin_toggle
        )
        app.router.add_post(
            self._api_path("/plugins/reload"), self._handle_plugin_reload
        )
        app.router.add_get(
            self._api_path("/plugins/config"), self._handle_plugin_config_get
        )
        app.router.add_get(
            self._api_path("/plugins/config/schema"),
            self._handle_plugin_config_schema_get,
        )
        app.router.add_post(
            self._api_path("/plugins/config"), self._handle_plugin_config_save
        )
        app.router.add_post(
            self._api_path("/plugins/settings"), self._handle_plugin_config_save
        )
        app.router.add_get(
            self._api_path("/dependencies"), self._handle_dependency_scan
        )
        app.router.add_post(
            self._api_path("/dependencies/install"), self._handle_dependency_install
        )
        app.router.add_get(self._api_path("/diary"), self._handle_diary_list)
        app.router.add_get(self._api_path("/diary/get"), self._handle_diary_get)
        app.router.add_post(self._api_path("/diary/upsert"), self._handle_diary_upsert)
        app.router.add_post(self._api_path("/diary/delete"), self._handle_diary_delete)
        app.router.add_post(self._api_path("/diary/export"), self._handle_diary_export)
        app.router.add_get(self._api_path("/knowledge"), self._handle_knowledge_list)
        app.router.add_get(self._api_path("/knowledge/stats"), self._handle_knowledge_stats)
        app.router.add_get(self._api_path("/knowledge/search"), self._handle_knowledge_search)
        app.router.add_post(self._api_path("/knowledge/search"), self._handle_knowledge_search)
        app.router.add_post(self._api_path("/knowledge/dirs"), self._handle_knowledge_save_dirs)
        app.router.add_post(self._api_path("/knowledge/import"), self._handle_knowledge_import)
        app.router.add_post(self._api_path("/knowledge/rebuild"), self._handle_knowledge_rebuild)
        app.router.add_post(
            self._api_path("/knowledge/delete-dirs"), self._handle_knowledge_delete_dirs
        )
        app.router.add_post(self._api_path("/knowledge/learn"), self._handle_knowledge_learn)
        app.router.add_post(
            self._api_path("/knowledge/create-doc"), self._handle_knowledge_create_doc
        )
        app.router.add_get(self._api_path("/memory/core"), self._handle_memory_core_list)
        app.router.add_get(
            self._api_path("/memory/core/profile"), self._handle_memory_core_profile
        )
        app.router.add_get(self._api_path("/memory/core/get"), self._handle_memory_core_get)
        app.router.add_post(
            self._api_path("/memory/core/upsert"), self._handle_memory_core_upsert
        )
        app.router.add_post(
            self._api_path("/memory/core/delete"), self._handle_memory_core_delete
        )
        app.router.add_post(
            self._api_path("/memory/core/category"), self._handle_memory_core_category
        )
        app.router.add_get(
            self._api_path("/memory/vector/status"), self._handle_memory_vector_status
        )
        app.router.add_post(
            self._api_path("/memory/vector/rebuild"), self._handle_memory_vector_rebuild
        )
        app.router.add_post(
            self._api_path("/memory/embedding/test"), self._handle_memory_embedding_test
        )
        app.router.add_get(
            self._api_path("/memory/embedding"), self._handle_memory_embedding_get
        )
        app.router.add_post(
            self._api_path("/memory/embedding"), self._handle_memory_embedding_save
        )
        app.router.add_get(
            self._api_path("/memory/ollama"), self._handle_memory_ollama_status
        )
        app.router.add_post(
            self._api_path("/memory/ollama/ensure"), self._handle_memory_ollama_ensure
        )
        app.router.add_get(
            self._api_path("/external-services"), self._handle_external_services_list
        )
        app.router.add_post(
            self._api_path("/external-services"), self._handle_external_services_save
        )
        app.router.add_post(
            self._api_path("/external-services/ensure"),
            self._handle_external_services_ensure,
        )
        app.router.add_post(
            self._api_path("/external-services/stop"),
            self._handle_external_services_stop,
        )
        app.router.add_get(self._api_path("/memory/items"), self._handle_memory_items)
        app.router.add_post(
            self._api_path("/memory/items/upsert"), self._handle_memory_item_save
        )
        app.router.add_post(
            self._api_path("/memory/items/delete"), self._handle_memory_item_delete
        )
        app.router.add_get(
            self._api_path("/memory/episodes"), self._handle_memory_episodes
        )
        app.router.add_post(
            self._api_path("/memory/episodes/upsert"), self._handle_memory_episode_save
        )
        app.router.add_post(
            self._api_path("/memory/episodes/delete"),
            self._handle_memory_episode_delete,
        )
        app.router.add_get(
            self._api_path("/memory/transcript"), self._handle_transcript_list
        )
        app.router.add_post(
            self._api_path("/memory/transcript/delete"), self._handle_transcript_delete
        )
        app.router.add_post(
            self._api_path("/memory/transcript/clear"), self._handle_transcript_clear
        )
        app.router.add_get(self._api_path("/qq/profiles"), self._handle_qq_profiles)
        app.router.add_post(
            self._api_path("/qq/profiles/upsert"), self._handle_qq_profile_save
        )
        app.router.add_post(
            self._api_path("/qq/profiles/delete"), self._handle_qq_profile_delete
        )
        app.router.add_get(self._api_path("/qq/gateway"), self._handle_qq_gateway_get)
        app.router.add_post(self._api_path("/qq/gateway"), self._handle_qq_gateway_save)
        app.router.add_get(self._api_path("/asr"), self._handle_asr_get)
        app.router.add_post(self._api_path("/asr"), self._handle_asr_save)
        app.router.add_post(self._api_path("/asr/preview"), self._handle_asr_preview)
        app.router.add_get(
            self._api_path("/sensor-prompts"), self._handle_sensor_prompts_get
        )
        app.router.add_post(
            self._api_path("/sensor-prompts"), self._handle_sensor_prompts_save
        )
        app.router.add_post(
            self._api_path("/sensor-prompts/preview"),
            self._handle_sensor_prompts_preview,
        )
        app.router.add_get(self._api_path("/theme"), self._handle_theme_get)
        app.router.add_post(self._api_path("/theme"), self._handle_theme_save)
        app.router.add_get(self._api_path("/app-rules"), self._handle_app_rules_list)
        app.router.add_post(self._api_path("/app-rules"), self._handle_app_rules_save)
        app.router.add_post(self._api_path("/app-rules/test"), self._handle_app_rules_test)
        app.router.add_get(self._api_path("/logs"), self._handle_logs_list)
        app.router.add_get(self._api_path("/logs/tail"), self._handle_logs_tail)
        app.router.add_post(self._api_path("/logs/tail"), self._handle_logs_tail)
        app.router.add_get(self._api_path("/status-screen"), self._handle_status_screen_get)
        app.router.add_post(self._api_path("/status-screen"), self._handle_status_screen_save)
        app.router.add_post(
            self._api_path("/status-screen/test"), self._handle_status_screen_test
        )
        app.router.add_post(
            self._api_path("/status-screen/convert"),
            self._handle_status_screen_convert,
        )
        app.router.add_get(self._api_path("/events"), self._handle_events)
        app.router.add_get(self._api_path("/outbound"), self._handle_outbound_records)
        app.router.add_get(self._api_path("/reply-effects"), self._handle_reply_effects)
        app.router.add_get(
            self._api_path("/deferred-tools/stats"), self._handle_deferred_tool_stats
        )
        app.router.add_get(
            self._api_path("/activity-events"), self._handle_activity_events
        )
        app.router.add_get(
            self._api_path("/activity-config"), self._handle_activity_config
        )
        app.router.add_get(self._api_path("/sedentary"), self._handle_sedentary_get)
        app.router.add_post(self._api_path("/sedentary"), self._handle_sedentary_save)
        app.router.add_post(
            self._api_path("/sedentary/preview"), self._handle_sedentary_preview
        )
        app.router.add_post(self._api_path("/sedentary/ack"), self._handle_sedentary_ack)
        app.router.add_get(self._api_path("/info-sources"), self._handle_info_sources_list)
        app.router.add_get(
            self._api_path("/info-sources/endpoint"),
            self._handle_info_sources_endpoint_get,
        )
        app.router.add_post(
            self._api_path("/info-sources/endpoint"),
            self._handle_info_sources_endpoint_save,
        )
        app.router.add_post(
            self._api_path("/info-sources/token"), self._handle_info_sources_token
        )
        app.router.add_post(
            self._api_path("/info-sources/draft"), self._handle_info_sources_draft
        )
        app.router.add_post(
            self._api_path("/info-sources/test"), self._handle_info_sources_test
        )
        app.router.add_get(
            self._api_path("/expression-library"), self._handle_expression_list
        )
        app.router.add_get(
            self._api_path("/expression-library/get"), self._handle_expression_get
        )
        app.router.add_post(
            self._api_path("/expression-library/upsert"), self._handle_expression_upsert
        )
        app.router.add_post(
            self._api_path("/expression-library/delete"), self._handle_expression_delete
        )
        app.router.add_post(
            self._api_path("/expression-library/set-enabled"),
            self._handle_expression_set_enabled,
        )
        app.router.add_get(
            self._api_path("/expression-library/runtime"),
            self._handle_expression_runtime_get,
        )
        app.router.add_post(
            self._api_path("/expression-library/runtime"),
            self._handle_expression_runtime_save,
        )
        app.router.add_get(self._api_path("/meme-pack"), self._handle_meme_list)
        app.router.add_get(self._api_path("/meme-pack/get"), self._handle_meme_get)
        app.router.add_get(self._api_path("/meme-pack/file"), self._handle_meme_file)
        app.router.add_get(self._api_path("/meme-pack/stats"), self._handle_meme_stats)
        app.router.add_post(self._api_path("/meme-pack/update"), self._handle_meme_update)
        app.router.add_post(
            self._api_path("/meme-pack/set-enabled"), self._handle_meme_set_enabled
        )
        app.router.add_post(self._api_path("/meme-pack/delete"), self._handle_meme_delete)
        app.router.add_get(self._api_path("/tts/config"), self._handle_tts_config_get)
        app.router.add_post(self._api_path("/tts/config"), self._handle_tts_config_save)
        app.router.add_post(self._api_path("/tts/test"), self._handle_tts_test)
        app.router.add_post(
            self._api_path("/activity-ingest"), self._handle_activity_ingest
        )
        app.router.add_get(
            self._api_path("/media/{ticket}"), self._handle_media_download
        )
        app.router.add_route("OPTIONS", "/{tail:.*}", self._handle_health)
        app.router.add_post(
            self._api_path("/settings/custom_models"),
            lambda request: self._handle_settings_save(request, "customModels"),
        )
        app.router.add_post(
            self._api_path("/settings/runtime"),
            lambda request: self._handle_settings_save(request, "runtimeSettings"),
        )
        app.router.add_post(
            self._api_path("/settings/characters"),
            lambda request: self._handle_settings_save(request, "characters"),
        )
        app.router.add_post(
            self._api_path("/settings/mcp"),
            lambda request: self._handle_settings_save(request, "mcpConfig"),
        )
        app.router.add_get(
            self._api_path("/plugin-market/catalog"), self._handle_plugin_market_catalog
        )
        app.router.add_post(
            self._api_path("/plugin-market/install"), self._handle_plugin_market_install
        )
        app.router.add_post(
            self._api_path("/plugin-market/uninstall"), self._handle_plugin_market_uninstall
        )
        app.router.add_get(
            self._api_path("/gacha/{operation:overview|export|report-image|game-qr-status|fgo-qr-status|fgo-helper-status|capture-status|capture-ca}"), self._handle_gacha
        )
        app.router.add_post(
            self._api_path("/gacha/{operation:sync|import|delete|game-qr-start|game-qr-cancel|fgo-qr-start|fgo-qr-cancel|fgo-protocol-save|fgo-helper-launch|fgo-helper-stop|fgo-helper-config|capture-start|capture-stop}"), self._handle_gacha
        )
        app.router.add_get(
            self._api_path("/hsr-gacha/{operation:overview|export|report-image}"), self._handle_hsr_gacha
        )
        app.router.add_post(
            self._api_path("/hsr-gacha/{operation:sync|import|delete}"), self._handle_hsr_gacha
        )
        # Info Sources / Info Gateway Hub
        app.router.add_get(
            self._api_path("/info-sources/overview"), self._handle_info_sources_overview
        )
        app.router.add_get(
            self._api_path("/info-sources/endpoint"), self._handle_info_sources_endpoint_get
        )
        app.router.add_post(
            self._api_path("/info-sources/endpoint"), self._handle_info_sources_endpoint_save
        )
        app.router.add_post(
            self._api_path("/info-sources/provider"), self._handle_info_sources_provider_save
        )
        app.router.add_post(
            self._api_path("/info-sources/draft"), self._handle_info_sources_draft
        )
        app.router.add_post(
            self._api_path("/info-sources/token"), self._handle_info_sources_token
        )
        app.router.add_post(
            self._api_path("/info-sources/settings"), self._handle_info_sources_settings_save
        )
        app.router.add_post(
            self._api_path("/info-sources/test"), self._handle_info_sources_test
        )
        app.router.add_post(
            self._api_path("/info-sources/query"), self._handle_info_sources_query
        )
        # WebUI Auth, Observability Dashboard, Remote Control & Static SPA Hosting
        app.router.add_post(
            self._api_path("/runtime/companion"), self._handle_runtime_companion
        )
        app.router.add_get(self._api_path("/auth/status"), self._handle_auth_status)
        app.router.add_post(
            self._api_path("/auth/local-bootstrap"), self._handle_auth_local_bootstrap
        )
        app.router.add_post(self._api_path("/auth/login"), self._handle_auth_login)
        app.router.add_post(self._api_path("/auth/logout"), self._handle_auth_logout)
        app.router.add_get(self._api_path("/monitor/overview"), self._handle_monitor_overview)
        app.router.add_get(self._api_path("/monitor/recent"), self._handle_monitor_recent)
        app.router.add_get(self._api_path("/monitor/pricing"), self._handle_monitor_pricing_get)
        app.router.add_post(self._api_path("/monitor/pricing"), self._handle_monitor_pricing_save)
        app.router.add_post(self._api_path("/monitor/clear"), self._handle_monitor_clear)
        app.router.add_post(self._api_path("/monitor/control"), self._handle_monitor_control)
        app.router.add_get(
            self._api_path("/monitor/remote-config"), self._handle_monitor_remote_get
        )
        app.router.add_post(
            self._api_path("/monitor/remote-config"), self._handle_monitor_remote_save
        )
        app.router.add_get("/", self._handle_root_redirect)
        app.router.add_get("/webui", self._handle_webui_static)
        app.router.add_get("/webui/{tail:.*}", self._handle_webui_static)
        # Catch-all JSON 404 for unknown /gui paths (after concrete routes).
        not_found = self._api_path("/{tail:.*}")
        app.router.add_get(not_found, self._handle_not_found)
        app.router.add_post(not_found, self._handle_not_found)
        app.router.add_put(not_found, self._handle_not_found)
        app.router.add_delete(not_found, self._handle_not_found)

        requested_port = self.port
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        last_bind_error: Optional[BaseException] = None
        for candidate_port in self._candidate_ports():
            try:
                self.port = candidate_port
                self._site = web.TCPSite(self._runner, self.host, self.port)
                await self._site.start()
                self._apply_bound_port(candidate_port)
                if self.logger:
                    if self.port != requested_port:
                        self.logger.warning(
                            f"GUI HTTP port {requested_port} unavailable; "
                            f"listening on fallback {self.port}"
                        )
                    self.logger.info(f"GUI HTTP listening on {self._http_url()}")
                return
            except OSError as exc:
                last_bind_error = exc
                self._site = None
                if self.logger:
                    self.logger.warning(
                        f"GUI HTTP bind failed on {self.host}:{candidate_port}: {exc}"
                    )

        try:
            await self._runner.cleanup()
        finally:
            self._runner = None
            self._site = None
            self.port = requested_port
        if last_bind_error is not None:
            raise last_bind_error
        raise RuntimeError("GUI HTTP failed to bind")

    async def _async_shutdown(self) -> None:
        if self._runner is not None:
            try:
                await self._runner.cleanup()
            finally:
                self._runner = None
                self._site = None

    def start(self) -> None:
        if self._thread is not None:
            return

        def _worker():
            loop = None
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._server_loop = loop
                loop.run_until_complete(self._async_start())
            except BaseException as exc:
                self._start_error = exc
                self._ready.set()
                return

            self._ready.set()
            try:
                loop.run_forever()
            finally:
                try:
                    if loop:
                        loop.run_until_complete(self._async_shutdown())
                finally:
                    if loop:
                        loop.close()
                    self._server_loop = None

        self._ready.clear()
        self._start_error = None
        self._thread = threading.Thread(target=_worker, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)
        if self._start_error is not None:
            thread = self._thread
            self._thread = None
            if thread and thread.is_alive():
                thread.join(timeout=0.2)
            raise RuntimeError(str(self._start_error))

    def stop(self) -> None:
        if self._thread is None or self._server_loop is None:
            self._thread = None
            self._server_loop = None
            return

        loop = self._server_loop
        thread = self._thread

        try:
            stopper = asyncio.run_coroutine_threadsafe(self._async_shutdown(), loop)
            stopper.result(timeout=5.0)
        except Exception:
            pass
        finally:
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
            if thread.is_alive():
                thread.join(timeout=5.0)
            self._thread = None
            self._server_loop = None
