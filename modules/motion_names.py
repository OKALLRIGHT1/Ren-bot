"""Live2D motion names and model motion groups."""


def normalize_motion_name(raw_motion_name: str) -> str:
    name = str(raw_motion_name or "").strip()
    if not name:
        return ""
    if ":" in name:
        return name
    return f"Motion:{name}"


def is_generic_motion_group(group_name: str) -> bool:
    group = str(group_name or "").strip().lower()
    return group in {"", "motion", "motions", "idle", "tapbody"}


def iter_motion_groups(raw_motion_refs):
    if isinstance(raw_motion_refs, dict):
        for group_name, items in raw_motion_refs.items():
            if isinstance(items, list):
                yield str(group_name), items
        return
    if isinstance(raw_motion_refs, list):
        yield "Motion", raw_motion_refs
