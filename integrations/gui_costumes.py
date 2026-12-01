"""WebSocket commands for the Live2D costume picker and renderer."""


def change_by_path(payload, change_costume):
    path = str(payload.get("path") or "").strip()
    config = payload.get("config") if isinstance(payload.get("config"), dict) else {}
    if path:
        change_costume(path, config)


async def send_list(ws, send, build_costumes):
    try:
        payload = {"type": "costumes", **build_costumes()}
        await send(ws, payload)
    except Exception as exc:
        await send(
            ws,
            {
                "type": "status",
                "text": f"Fetch costume list failed: {exc}",
                "level": "error",
            },
        )


async def apply_by_name(payload, ws, send, change_costume):
    costume_name = str(
        payload.get("value")
        or payload.get("costume")
        or payload.get("name")
        or ""
    ).strip()
    if not costume_name:
        await send(
            ws,
            {
                "type": "status",
                "text": "Costume name is empty",
                "level": "warn",
            },
        )
        return
    try:
        from modules.character_manager import character_manager

        active_id = character_manager.data.get("active_id")
        char = (character_manager.data.get("characters") or {}).get(
            active_id or ""
        )
        costumes = (char or {}).get("costumes") or {}
        costume_entry = costumes.get(costume_name)
        if costume_entry is None:
            await send(
                ws,
                {
                    "type": "status",
                    "text": "Costume not found",
                    "level": "warn",
                },
            )
            return
        if isinstance(costume_entry, dict):
            path = str(costume_entry.get("path") or "")
        else:
            path = str(costume_entry)
        if not path:
            await send(
                ws,
                {
                    "type": "status",
                    "text": "Costume path empty",
                    "level": "warn",
                },
            )
            return
        runtime_cfg = character_manager.get_costume_runtime_config(
            active_id, costume_name
        )
        character_manager.set_current_costume_name(active_id, costume_name)
        change_costume(path, runtime_cfg)
        await send(
            ws,
            {
                "type": "status",
                "text": f"Switched to {costume_name}",
                "level": "info",
            },
        )
        await send(
            ws,
            {
                "type": "character",
                "name": str((char or {}).get("name") or ""),
                "costume": costume_name,
            },
        )
    except Exception as exc:
        await send(
            ws,
            {
                "type": "status",
                "text": f"Switch costume failed: {exc}",
                "level": "error",
            },
        )


async def open_picker(ui, ws, send):
    if not ui:
        await send(ws, {"type": "status", "text": "Qt GUI ??????????", "level": "warn"})
        return
    try:
        if hasattr(ui, "_on_quick_costume_clicked"):
            ui._on_quick_costume_clicked()
        await send(ws, {"type": "status", "text": "???????", "level": "info"})
    except Exception as exc:
        await send(ws, {"type": "status", "text": f"Switch costume failed: {exc}", "level": "error"})
