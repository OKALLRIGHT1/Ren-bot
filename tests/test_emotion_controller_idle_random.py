import asyncio

from modules.emotion_controller import EmotionController
from modules.state_machine import AgentState


def test_idle_random_motion_runs_only_when_idle(monkeypatch):
    calls = []

    async def fake_play_motion(mtn, motion_type=0, **kwargs):
        calls.append(("motion", mtn, motion_type, kwargs))

    monkeypatch.setattr("modules.live2d.play_motion", fake_play_motion)
    monkeypatch.setattr(
        "modules.live2d.pick_motion_candidate",
        lambda cfg: {"mtn": cfg["mtn"], "type": int(cfg.get("type", 0))},
    )

    controller = EmotionController(
        mapping={
            "idle_random": {"mtn": "idle-extra", "type": 0},
            "idle": {"mtn": "idle-base", "type": 1},
        }
    )

    async def run():
        controller.agent_state = AgentState.SPEAKING
        assert await controller.play_idle_random_once(return_idle_delay=0) is False
        controller.agent_state = AgentState.IDLE
        assert await controller.play_idle_random_once(return_idle_delay=0) is True

    asyncio.run(run())

    assert calls == [
        ("motion", "idle-extra", 0, {"source": "idle"}),
        ("motion", "idle-base", 1, {"source": "idle"}),
    ]


def test_emotion_controller_stays_dormant_when_live2d_disconnected(monkeypatch):
    calls = []

    async def fake_set_expression(exp_id, **kwargs):
        calls.append(("exp", exp_id, kwargs))

    async def fake_play_motion(mtn, motion_type=0, **kwargs):
        calls.append(("motion", mtn, motion_type, kwargs))

    monkeypatch.setattr("modules.live2d.set_expression", fake_set_expression)
    monkeypatch.setattr("modules.live2d.play_motion", fake_play_motion)
    monkeypatch.setattr(
        "modules.live2d.pick_motion_candidate",
        lambda cfg: {"mtn": cfg["mtn"], "type": int(cfg.get("type", 0))} if cfg.get("mtn") else None,
    )

    connected = {"value": False}
    controller = EmotionController(
        mapping={
            "happy": {"exp": 1, "mtn": "happy-mtn", "type": 0},
            "idle_random": {"mtn": "idle-extra", "type": 0},
            "idle": {"mtn": "idle-base", "type": 1},
        },
        is_active_fn=lambda: connected["value"],
    )

    async def run():
        await controller.request_emotion("happy", 0.8)
        assert controller.current_emotion == "happy"
        assert controller.current_intensity == 0.8
        assert await controller.play_idle_random_once(return_idle_delay=0) is False
        await controller.maybe_enter_idle()
        assert calls == []

        connected["value"] = True
        await controller.request_emotion("happy", 0.9)
        assert len(calls) == 2

    asyncio.run(run())
