"""Report persistence and live application separately to settings clients."""


def settings_apply_response(data, patch, apply, flag):
    data.update(saved=True, applied=False)
    if apply is None:
        return {"ok": True, "data": data}
    try:
        outcome = apply(patch) or {}
        error = outcome.get("error")
        if not error and (outcome.get("ok") is False or outcome.get(flag) is False):
            error = "runtime did not apply settings"
    except Exception as exc:
        error = str(exc) or type(exc).__name__
    if error:
        return {"ok": False, "error": f"apply_failed: {error}", "data": data}
    data["applied"] = True
    return {"ok": True, "data": data}
