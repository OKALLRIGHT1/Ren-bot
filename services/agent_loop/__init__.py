"""Unified Event-Driven AgentLoop with Companion and Utility Channel Profiles."""

from services.agent_loop.profiles import (
    ChannelProfile,
    COMPANION_DESKTOP_PROFILE,
    COMPANION_QQ_PRIVATE_PROFILE,
    UTILITY_QQ_GROUP_PROFILE,
    resolve_channel_profile,
)
from services.agent_loop.runner import AgentTurnOutcome, TurnInput, UnifiedAgentLoop

__all__ = [
    "AgentTurnOutcome",
    "COMPANION_DESKTOP_PROFILE",
    "COMPANION_QQ_PRIVATE_PROFILE",
    "ChannelProfile",
    "TurnInput",
    "UTILITY_QQ_GROUP_PROFILE",
    "UnifiedAgentLoop",
    "resolve_channel_profile",
]
