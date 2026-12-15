"""Shared custom_models.json load/save for provider and model pages."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtWidgets

from modules.catalog_retarget import (
    provider_label,
    retarget_model_id,
    retarget_provider_name,
)

__all__ = [
    "catalog_path",
    "provider_label",
    "reload_model_catalog",
    "retarget_model_id",
    "retarget_provider_name",
    "save_model_catalog",
]


def _catalog_refs():
    try:
        from config import CUSTOM_MODELS_PATH, LLM_ROUTER, MODELS, PROVIDERS
    except ImportError:
        return {}, {}, {}, "data/custom_models.json"
    return MODELS, LLM_ROUTER, PROVIDERS, CUSTOM_MODELS_PATH


def reload_model_catalog() -> None:
    try:
        import config as runtime_config

        if hasattr(runtime_config, "load_custom_models"):
            runtime_config.load_custom_models(force=True)
    except Exception:
        pass


def desktop_writer(parent):
    if parent is None:
        return None
    host = getattr(parent.window(), "main_app", None)
    return getattr(host, "save_catalog", None)


def save_model_catalog(parent=None, *, rename=None) -> bool:
    models, router, providers, path = _catalog_refs()
    data = {"models": models, "router": router, "providers": providers}
    writer = desktop_writer(parent)
    try:
        if writer is None:
            from services.gui_api.models_service import write_catalog_file

            if not write_catalog_file(Path(path), data):
                raise OSError("无法写入模型配置。")
        else:
            import config
            result = writer(data, config.CUSTOM_MODELS_VERSION, rename)
            if not result.get("ok"):
                raise RuntimeError(result["error"])
            reload_model_catalog()
        return True
    except Exception as exc:
        if writer is not None:
            reload_model_catalog()
        if parent is not None:
            QtWidgets.QMessageBox.critical(parent, "保存失败", str(exc))
        return False


def catalog_path() -> str:
    return _catalog_refs()[3]
