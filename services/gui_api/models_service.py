from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from modules.catalog_retarget import retarget_model_id, retarget_provider_name, serialized_catalog
from modules.model_catalog import (
    MODEL_PURPOSE_OPTIONS,
    ROUTE_TASK_OPTIONS,
    get_model_purposes,
    normalize_purposes,
)


def _load_json(path: Path, fallback: Dict[str, Any]) -> Dict[str, Any]:
    if not path.exists():
        return dict(fallback)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return dict(fallback)
    return data if isinstance(data, dict) else dict(fallback)


@serialized_catalog
def write_catalog_file(path: Path, data: Dict[str, Any]) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception:
        return False


@serialized_catalog
def save_desktop_catalog(data, version, rename, plugin_manager):
    """Accept a snapshot only if it still represents the file Qt edited."""
    import config
    from modules.catalog_retarget import retarget_model_references

    if not config.CUSTOM_MODELS_ENABLED:
        return {"ok": False, "error": "大脑未启用自定义模型配置。"}
    if not isinstance(data, dict) or not all(
        isinstance(data.get(k), dict) for k in ("models", "providers", "router")
    ):
        return {"ok": False, "error": "模型配置格式无效。"}
    path = Path(config.CUSTOM_MODELS_PATH)
    current = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
    if current != version:
        return {"ok": False, "error": "配置已被其他窗口修改，已重新读取。请核对后再保存。"}
    if rename:
        old, new = rename
        if not old or not new or old in data["models"] or new not in data["models"]:
            return {"ok": False, "error": "模型重命名无效。"}
    if not write_catalog_file(path, data):
        return {"ok": False, "error": "模型配置写入失败，原文件已保留。"}
    config.load_custom_models(force=True)
    if config.CUSTOM_MODELS_VERSION != hashlib.sha256(path.read_bytes()).hexdigest():
        return {"ok": False, "error": "文件已保存，大脑未能重新加载，请检查配置。"}
    if rename:
        retarget_model_references(old, new, plugin_manager=plugin_manager)
    return {"ok": True}


@dataclass
class SecretUpdate:
    action: str  # keep | replace | clear
    value: str = ""

    @classmethod
    def parse(cls, raw: Any) -> "SecretUpdate":
        if raw is None:
            return cls(action="keep")
        if isinstance(raw, str):
            text = raw.strip()
            if not text or text in {"********", "****", "[masked]", "***"}:
                return cls(action="keep")
            return cls(action="replace", value=text)
        if isinstance(raw, dict):
            action = str(raw.get("action") or "keep").strip().lower()
            if action not in {"keep", "replace", "clear"}:
                action = "keep"
            return cls(action=action, value=str(raw.get("value") or ""))
        return cls(action="keep")

    def apply(self, current: str) -> str:
        if self.action == "clear":
            return ""
        if self.action == "replace":
            return str(self.value or "")
        return str(current or "")


def mask_model_row(model_id: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    row = dict(cfg) if isinstance(cfg, dict) else {}
    api_key = str(row.pop("api_key", "") or "")
    purposes = get_model_purposes(row)
    return {
        "id": str(model_id),
        "model": str(row.get("model") or ""),
        "base_url": str(row.get("base_url") or ""),
        "provider": str(row.get("provider") or ""),
        "api_style": str(row.get("api_style") or ""),
        "api_mode": str(row.get("api_mode") or ""),
        "api_key_env": str(row.get("api_key_env") or ""),
        "purposes": purposes,
        "has_api_key": bool(api_key.strip()),
        "embedding_dimension": row.get("embedding_dimension"),
        "embedding_api_url": str(row.get("embedding_api_url") or ""),
        "embedding_endpoint_path": row.get("embedding_endpoint_path") or "",
        "embedding_provider": row.get("embedding_provider") or "",
        "embedding_timeout": row.get("embedding_timeout"),
        "endpoint_path": row.get("endpoint_path") or "",
        "edit_endpoint_path": row.get("edit_endpoint_path") or "",
        "notes": str(row.get("notes") or ""),
    }


def normalize_provider_row(provider_id: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    row = dict(cfg) if isinstance(cfg, dict) else {}
    api_key = str(row.pop("api_key", "") or "")
    return {
        "id": str(provider_id),
        "base_url": str(row.get("base_url") or ""),
        "has_api_key": bool(api_key.strip()),
        "notes": str(row.get("notes") or ""),
    }


class ModelsCatalogService:
    def __init__(
        self,
        catalog_path: Path,
        *,
        plugins_dir: Optional[Path] = None,
        plugin_manager: Any = None,
        update_runtime: bool = False,
    ) -> None:
        self.path = Path(catalog_path)
        self.plugins_dir = Path(plugins_dir) if plugins_dir else None
        self.plugin_manager = plugin_manager
        self.update_runtime = bool(update_runtime)

    def _empty(self) -> Dict[str, Any]:
        return {"models": {}, "router": {}, "providers": {}}

    def _load(self) -> Dict[str, Any]:
        data = _load_json(self.path, self._empty())
        models = data.get("models") if isinstance(data.get("models"), dict) else {}
        router = data.get("router") if isinstance(data.get("router"), dict) else {}
        providers = data.get("providers") if isinstance(data.get("providers"), dict) else {}
        return {"models": models, "router": router, "providers": providers}

    def _write(self, data: Dict[str, Any]) -> bool:
        return write_catalog_file(self.path, data)

    def list_catalog(self) -> Dict[str, Any]:
        data = self._load()
        models = [
            mask_model_row(model_id, cfg if isinstance(cfg, dict) else {})
            for model_id, cfg in sorted(data["models"].items(), key=lambda item: str(item[0]))
        ]
        providers = [
            normalize_provider_row(provider_id, cfg if isinstance(cfg, dict) else {})
            for provider_id, cfg in sorted(
                data["providers"].items(), key=lambda item: str(item[0])
            )
        ]
        router = {
            str(task): [str(x) for x in chain if str(x).strip()]
            if isinstance(chain, list)
            else []
            for task, chain in data["router"].items()
        }
        return {
            "models": models,
            "providers": providers,
            "router": router,
            "purpose_options": [
                {"id": purpose_id, "label": label}
                for purpose_id, label in MODEL_PURPOSE_OPTIONS
            ],
            "route_tasks": [
                {
                    "id": task_id,
                    "label": label,
                    "description": description,
                    "purposes": list(purposes),
                    "allow_untagged": allow_untagged,
                }
                for task_id, label, description, purposes, allow_untagged in ROUTE_TASK_OPTIONS
            ],
        }

    @serialized_catalog
    def upsert_model(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        model_id = str(payload.get("id") or payload.get("model_id") or "").strip()
        if not model_id:
            return {"ok": False, "error": "invalid_model_id"}
        data = self._load()
        original_id = str(
            payload.get("original_id") or payload.get("from_id") or ""
        ).strip()
        if original_id and original_id != model_id:
            renamed = retarget_model_id(
                original_id,
                model_id,
                models=data["models"],
                router=data["router"],
                plugins_dir=self.plugins_dir,
                update_runtime=self.update_runtime,
                plugin_manager=self.plugin_manager,
            )
            if not renamed.get("ok"):
                return renamed
        current = dict(data["models"].get(model_id) or {})
        secret = SecretUpdate.parse(payload.get("api_key"))
        if "model" in payload:
            current["model"] = str(payload.get("model") or "").strip()
        else:
            current["model"] = str(current.get("model") or "").strip()
        if "base_url" in payload:
            current["base_url"] = str(payload.get("base_url") or "").strip()
        else:
            current["base_url"] = str(current.get("base_url") or "").strip()
        if "provider" in payload:
            prov_val = str(payload.get("provider") or "").strip()
            if prov_val:
                current["provider"] = prov_val
            else:
                current.pop("provider", None)
        if "api_style" in payload:
            style_val = str(payload.get("api_style") or "").strip()
            if style_val:
                current["api_style"] = style_val
            else:
                current.pop("api_style", None)
        if "api_mode" in payload:
            mode_val = str(payload.get("api_mode") or "").strip()
            if mode_val:
                current["api_mode"] = mode_val
            else:
                current.pop("api_mode", None)
        if "api_key_env" in payload:
            env_val = str(payload.get("api_key_env") or "").strip()
            if env_val:
                current["api_key_env"] = env_val
            else:
                current.pop("api_key_env", None)
        if "purposes" in payload or "purpose" in payload:
            purposes = payload.get("purposes")
            if purposes is None and payload.get("purpose") is not None:
                purposes = [payload.get("purpose")]
            current["purposes"] = normalize_purposes(purposes)
        for key in (
            "embedding_dimension",
            "embedding_api_url",
            "embedding_endpoint_path",
            "embedding_provider",
            "embedding_timeout",
            "endpoint_path",
            "edit_endpoint_path",
            "notes",
        ):
            if key in payload:
                val = payload.get(key)
                if val is None or (isinstance(val, str) and not val.strip()):
                    current.pop(key, None)
                else:
                    current[key] = val.strip() if isinstance(val, str) else val
        current["api_key"] = secret.apply(str(current.get("api_key") or ""))
        if not current["api_key"]:
            current.pop("api_key", None)
        data["models"][model_id] = current
        if not self._write(data):
            return {"ok": False, "error": "write_failed"}
        return {"ok": True, "data": self.list_catalog()}

    def resolve_probe_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Resolve unsaved model/provider form fields against stored secrets for probing."""
        import os

        data = self._load()
        target_id = str(
            payload.get("original_id")
            or payload.get("id")
            or payload.get("model_id")
            or ""
        ).strip()
        stored_model = (
            dict(data["models"].get(target_id) or {})
            if target_id and isinstance(data["models"].get(target_id), dict)
            else {}
        )
        provider_id = str(
            payload.get("provider")
            if "provider" in payload
            else stored_model.get("provider") or ""
        ).strip()
        stored_provider = (
            dict(data["providers"].get(provider_id) or {})
            if provider_id and isinstance(data["providers"].get(provider_id), dict)
            else {}
        )
        # If probing a provider directly via provider_id / original_id
        if not stored_model and not provider_id and target_id:
            if isinstance(data["providers"].get(target_id), dict):
                stored_provider = dict(data["providers"].get(target_id) or {})

        base_url = str(payload.get("base_url") or "").strip()
        if not base_url:
            base_url = str(stored_provider.get("base_url") or "").strip()

        secret = SecretUpdate.parse(payload.get("api_key"))
        if secret.action == "replace":
            api_key = secret.value
        elif secret.action == "clear":
            api_key = ""
        else:
            api_key = str(stored_model.get("api_key") or "").strip()
            if not api_key:
                api_key = str(stored_provider.get("api_key") or "").strip()

        if not api_key:
            env_spec = str(
                payload.get("api_key_env") or stored_model.get("api_key_env") or ""
            ).strip()
            for env_name in [x.strip() for x in env_spec.split(",") if x.strip()]:
                env_val = os.getenv(env_name, "").strip()
                if env_val:
                    api_key = env_val
                    break

        return {
            "base_url": base_url,
            "api_key": api_key,
            "model": str(payload.get("model") or "").strip(),
            "api_style": str(payload.get("api_style") or "").strip(),
        }

    @serialized_catalog
    def delete_model(self, model_id: str) -> Dict[str, Any]:
        model_id = str(model_id or "").strip()
        if not model_id:
            return {"ok": False, "error": "invalid_model_id"}
        data = self._load()
        if model_id not in data["models"]:
            return {"ok": False, "error": "not_found"}
        data["models"].pop(model_id, None)
        for task, chain in list(data["router"].items()):
            if isinstance(chain, list):
                data["router"][task] = [str(x) for x in chain if str(x) != model_id]
        if not self._write(data):
            return {"ok": False, "error": "write_failed"}
        return {"ok": True, "data": self.list_catalog()}

    @serialized_catalog
    def upsert_provider(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        provider_id = str(payload.get("id") or payload.get("provider_id") or "").strip()
        if not provider_id:
            return {"ok": False, "error": "invalid_provider_id"}
        data = self._load()
        original_id = str(
            payload.get("original_id") or payload.get("from_id") or ""
        ).strip()
        if original_id and original_id != provider_id:
            renamed = retarget_provider_name(
                original_id,
                provider_id,
                models=data["models"],
                providers=data["providers"],
            )
            if not renamed.get("ok"):
                return renamed
        current = dict(data["providers"].get(provider_id) or {})
        secret = SecretUpdate.parse(payload.get("api_key"))
        if "base_url" in payload:
            current["base_url"] = str(payload.get("base_url") or "").strip()
        if "notes" in payload:
            current["notes"] = str(payload.get("notes") or "")
        current["api_key"] = secret.apply(str(current.get("api_key") or ""))
        if not current["api_key"]:
            current.pop("api_key", None)
        data["providers"][provider_id] = current
        if not self._write(data):
            return {"ok": False, "error": "write_failed"}
        return {"ok": True, "data": self.list_catalog()}

    @serialized_catalog
    def delete_provider(self, provider_id: str) -> Dict[str, Any]:
        provider_id = str(provider_id or "").strip()
        if not provider_id:
            return {"ok": False, "error": "invalid_provider_id"}
        data = self._load()
        if provider_id not in data["providers"]:
            return {"ok": False, "error": "not_found"}
        data["providers"].pop(provider_id, None)
        if not self._write(data):
            return {"ok": False, "error": "write_failed"}
        return {"ok": True, "data": self.list_catalog()}

    @serialized_catalog
    def save_router(self, router: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(router, dict):
            return {"ok": False, "error": "invalid_router"}
        data = self._load()
        known = set(data["models"].keys())
        cleaned: Dict[str, List[str]] = {}
        for task, chain in router.items():
            task_name = str(task or "").strip()
            if not task_name:
                continue
            if not isinstance(chain, list):
                cleaned[task_name] = []
                continue
            cleaned[task_name] = [
                str(item).strip()
                for item in chain
                if str(item).strip() and str(item).strip() in known
            ]
        # Older settings pages send only the five visible routes. A supplied [] still clears an override.
        for task in ("daily_summary", "heartbeat_eval"):
            if task not in cleaned and task in data["router"]:
                cleaned[task] = data["router"][task]
        data["router"] = cleaned
        if not self._write(data):
            return {"ok": False, "error": "write_failed"}
        return {"ok": True, "data": self.list_catalog()}
