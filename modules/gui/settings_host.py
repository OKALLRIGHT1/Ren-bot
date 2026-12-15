"""Compatibility for settings pages that still use in-process services."""

from __future__ import annotations


class LocalSettingsHost:
    """Created only when opening Settings. Delegate UI actions to the tray window."""

    def __init__(self, window, app):
        self._window = window
        self.app = app
        self.brain = app.brain
        self.plugin_manager = app.plugin_manager
        self.apply_asr_settings = app.apply_asr_settings

    def __getattr__(self, name):
        return getattr(self._window, name)
