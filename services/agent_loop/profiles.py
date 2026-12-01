"""Channel Profiles: Master Companion (Desktop/Private), QQ Contact Private, and QQ Group."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Literal, Optional

from core.extension_bus import resolve_channel_kind
from services.security.actor import ActorKind, resolve_actor_context


@dataclass(frozen=True)
class ChannelProfile:
    name: str
    mode: Literal["companion", "utility"]
    channel_kind: Literal["desktop", "qq_private", "qq_group"]
    stream_to_presenter: bool
    enable_core_memory: bool
    enable_affective_state: bool
    enable_multi_bubble: bool
    sync_with_desktop: bool = False
    allow_owner_private_context: bool = False
    is_owner_speaker: bool = False
    max_steps: int = 4
    caller_name: str = "agent_loop_companion"


COMPANION_DESKTOP_PROFILE = ChannelProfile(
    name="companion_desktop",
    mode="companion",
    channel_kind="desktop",
    stream_to_presenter=True,
    enable_core_memory=True,
    enable_affective_state=True,
    enable_multi_bubble=True,
    sync_with_desktop=True,
    allow_owner_private_context=True,
    is_owner_speaker=True,
    max_steps=4,
    caller_name="agent_loop_companion",
)

COMPANION_QQ_PRIVATE_PROFILE = ChannelProfile(
    name="companion_qq_private",
    mode="companion",
    channel_kind="qq_private",
    stream_to_presenter=False,  # QQ private paces bubbles via GatewaySender + qq_humanize
    enable_core_memory=True,
    enable_affective_state=True,
    enable_multi_bubble=True,
    sync_with_desktop=True,
    allow_owner_private_context=True,
    is_owner_speaker=True,
    max_steps=4,
    caller_name="agent_loop_companion",
)

COMPANION_QQ_CONTACT_PROFILE = ChannelProfile(
    name="companion_qq_contact",
    mode="companion",
    channel_kind="qq_private",
    stream_to_presenter=False,
    enable_core_memory=True,   # Scoped strictly to their own person_id (qq:<uid>)
    enable_affective_state=False,  # Never mutates or leaks Master's CompanionMind
    enable_multi_bubble=True,
    sync_with_desktop=False,
    allow_owner_private_context=False,
    is_owner_speaker=False,
    max_steps=4,
    caller_name="agent_loop_companion",
)

UTILITY_QQ_GROUP_OWNER_PROFILE = ChannelProfile(
    name="utility_qq_group_owner",
    mode="utility",
    channel_kind="qq_group",
    stream_to_presenter=False,
    enable_core_memory=False,          # Never leak Master private CoreMemory in public group
    enable_affective_state=False,
    enable_multi_bubble=False,
    sync_with_desktop=True,            # Recognizes Master & syncs Master's conversation session
    allow_owner_private_context=False, # Public room: no local desktop screen/tasks
    is_owner_speaker=True,
    max_steps=4,
    caller_name="agent_loop_utility",
)

UTILITY_QQ_GROUP_PROFILE = ChannelProfile(
    name="utility_qq_group",
    mode="utility",
    channel_kind="qq_group",
    stream_to_presenter=False,
    enable_core_memory=False,
    enable_affective_state=False,
    enable_multi_bubble=False,
    sync_with_desktop=False,
    allow_owner_private_context=False,
    is_owner_speaker=False,
    max_steps=4,
    caller_name="agent_loop_utility",
)


def resolve_channel_profile(
    ctx: Optional[Dict[str, Any]],
    *,
    output_profile: Optional[Dict[str, Any]] = None,
) -> ChannelProfile:
    kind = resolve_channel_kind(ctx)
    actor = resolve_actor_context(ctx)
    is_owner = actor.kind in {ActorKind.LOCAL, ActorKind.QQ_OWNER}

    if kind == "qq_group":
        return UTILITY_QQ_GROUP_OWNER_PROFILE if is_owner else UTILITY_QQ_GROUP_PROFILE
    if kind == "qq_private":
        return COMPANION_QQ_PRIVATE_PROFILE if is_owner else COMPANION_QQ_CONTACT_PROFILE

    out = output_profile or {}
    can_stream = bool(out.get("speak", True) or out.get("show_bubble", True))
    if not can_stream:
        return ChannelProfile(
            name="companion_desktop_silent",
            mode="companion",
            channel_kind="desktop",
            stream_to_presenter=False,
            enable_core_memory=True,
            enable_affective_state=True,
            enable_multi_bubble=True,
            sync_with_desktop=True,
            allow_owner_private_context=True,
            is_owner_speaker=True,
            max_steps=4,
            caller_name="agent_loop_companion",
        )
    return COMPANION_DESKTOP_PROFILE
