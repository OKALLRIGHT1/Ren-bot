import pytest

from integrations.chat_gateway import ChatGateway, NapCatOneBotAdapter


def test_napcat_normalizes_friend_recall_notice():
    adapter = NapCatOneBotAdapter(owner_user_ids=["10001"])
    event = adapter.normalize_notice(
        {
            "post_type": "notice",
            "notice_type": "friend_recall",
            "user_id": 10001,
            "message_id": 12345,
        }
    )

    assert event is not None
    assert event.event_type == "qq_private_recall"
    assert event.session_id == "private:10001"
    assert event.metadata["message_id"] == "12345"


def test_napcat_normalizes_input_status_notice():
    adapter = NapCatOneBotAdapter(owner_user_ids=["10001"])
    event = adapter.normalize_notice(
        {
            "post_type": "notice",
            "notice_type": "input_status",
            "user_id": 10001,
            "status": "typing",
        }
    )

    assert event is not None
    assert event.event_type == "qq_private_typing"
    assert event.session_id == "private:10001"
    assert event.metadata["is_typing"] is True


@pytest.mark.asyncio
async def test_gateway_dispatches_notice_handlers():
    gateway = ChatGateway()
    gateway.register_adapter(NapCatOneBotAdapter(owner_user_ids=["10001"]))
    seen = []

    async def handler(event):
        seen.append(event)

    gateway.on_notice(handler)
    result = await gateway.dispatch_incoming(
        "napcat_qq",
        {
            "post_type": "notice",
            "notice_type": "friend_recall",
            "user_id": 10001,
            "message_id": 12345,
        },
    )

    assert result is None
    assert len(seen) == 1
    assert seen[0].event_type == "qq_private_recall"


@pytest.mark.asyncio
async def test_napcat_fetch_forward_message_uses_action_sender():
    calls = []

    async def sender(action, params, timeout):
        calls.append((action, params, timeout))
        return {
            "ok": True,
            "response": {
                "data": {
                    "messages": [
                        {
                            "sender": {"nickname": "A"},
                            "message": [{"type": "text", "data": {"text": "第一条"}}],
                        },
                        {
                            "sender": {"nickname": "B"},
                            "message": [{"type": "text", "data": {"text": "第二条"}}],
                        },
                    ]
                }
            },
        }

    adapter = NapCatOneBotAdapter(ws_action_sender=sender)
    result = await adapter.fetch_forward_message("private:10001", "forward-id")

    assert result["ok"] is True
    assert calls[0][0] == "get_forward_msg"
    assert result["items"] == [
        {"sender_name": "A", "text": "第一条", "images": []},
        {"sender_name": "B", "text": "第二条", "images": []},
    ]


@pytest.mark.asyncio
async def test_napcat_ws_empty_reason_does_not_http_fallback():
    calls = []

    async def sender(action, params, timeout):
        calls.append(action)
        return {"ok": False, "reason": "", "transport": "websocket"}

    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="http://127.0.0.1:9",
        reply_enabled=True,
    )
    result = await adapter._send_action(
        "group:499413574",
        "send_group_msg",
        {"group_id": 499413574, "message": []},
    )

    assert calls == ["send_group_msg"]
    assert result["ok"] is True
    assert result["assumed_success"] is True
    assert result["transport"] == "websocket_assumed"


@pytest.mark.asyncio
async def test_napcat_ws_not_connected_still_allows_http_fallback(monkeypatch):
    async def sender(action, params, timeout):
        return {
            "ok": False,
            "reason": "ws_not_connected",
            "transport": "websocket",
            "action": action,
        }

    posted = []

    def fake_urlopen(req, timeout=0):
        posted.append(req.full_url)

        class Resp:
            status = 200

            def read(self):
                return b'{"status":"ok","retcode":0}'

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return Resp()

    monkeypatch.setattr(
        "integrations.chat_gateway.napcat.request.urlopen", fake_urlopen
    )
    adapter = NapCatOneBotAdapter(
        ws_action_sender=sender,
        api_base="http://127.0.0.1:3000",
        reply_enabled=True,
    )
    result = await adapter._send_action(
        "group:499413574",
        "send_group_msg",
        {"group_id": 499413574, "message": []},
    )

    assert posted
    assert result["ok"] is True
    assert result["transport"] == "http"


def test_napcat_extracts_url_from_json_card_component():
    adapter = NapCatOneBotAdapter(owner_user_ids=["10001"])
    event = adapter.normalize_event(
        {
            "post_type": "message",
            "message_type": "private",
            "self_id": 20000,
            "user_id": 10001,
            "message_id": 1,
            "message": [
                {
                    "type": "json",
                    "data": {
                        "data": '{"meta":{"news":{"jumpUrl":"https://www.bilibili.com/video/BV123"}}}'
                    },
                }
            ],
        }
    )

    assert event is not None
    assert "https://www.bilibili.com/video/BV123" in event.text
    assert event.metadata["qq_card_links"] == ["https://www.bilibili.com/video/BV123"]


def test_napcat_group_at_preserves_targets_self_metadata():
    """群消息去掉展示用 @ 后，仍应把 at_me 传给下游插件权限判断。"""
    adapter = NapCatOneBotAdapter(
        owner_user_ids=["10001"],
        allow_group=True,
        group_require_at=True,
        filter_mode="off",
    )
    event = adapter.normalize_event(
        {
            "post_type": "message",
            "message_type": "group",
            "self_id": 2594777156,
            "user_id": 10001,
            "group_id": 499413574,
            "message_id": 99,
            "raw_message": "[CQ:at,qq=2594777156] 帮我查一下有没有什么东西不用反而容易坏",
            "message": [
                {"type": "at", "data": {"qq": "2594777156"}},
                {
                    "type": "text",
                    "data": {"text": " 帮我查一下有没有什么东西不用反而容易坏"},
                },
            ],
            "sender": {"nickname": "主人", "card": ""},
        }
    )

    assert event is not None
    assert event.text == "帮我查一下有没有什么东西不用反而容易坏"
    assert event.metadata["targets_self"] is True
    assert event.metadata["at_me"] is True
    assert event.metadata["is_mentioned"] is True
    assert event.metadata["message_type"] == "group"


def test_napcat_group_reply_slash_command_strips_replied_author_at():
    """群聊回复消息发送 /去水印 时，QQ 会自动插入 reply + @原发送者；应放行并还原为 /去水印。"""
    adapter = NapCatOneBotAdapter(
        owner_user_ids=["10001"],
        allow_group=True,
        group_require_at=True,
        filter_mode="off",
        group_no_at_keywords=["/去水印"],
    )
    event = adapter.normalize_event(
        {
            "post_type": "message",
            "message_type": "group",
            "self_id": 2594777156,
            "user_id": 10001,
            "group_id": 499413574,
            "message_id": 101,
            "message": [
                {"type": "reply", "data": {"id": "444"}},
                {"type": "at", "data": {"qq": "222222"}},
                {"type": "text", "data": {"text": " /去水印"}},
            ],
            "sender": {"nickname": "主人", "card": ""},
        }
    )

    assert event is not None
    assert event.text == "/去水印"
    assert event.metadata["reply"]["message_id"] == "444"


def test_napcat_group_reply_cq_string_slash_command_without_keywords():
    """CQ 字符串形式的群聊回复斜杠命令也应被 _allow_group_without_at 放行并剥离前置包装。"""
    adapter = NapCatOneBotAdapter(
        owner_user_ids=["10001"],
        allow_group=True,
        group_require_at=True,
        filter_mode="off",
        group_no_at_keywords=[],
    )
    event = adapter.normalize_event(
        {
            "post_type": "message",
            "message_type": "group",
            "self_id": 2594777156,
            "user_id": 10001,
            "group_id": 499413574,
            "message_id": 102,
            "raw_message": "[CQ:reply,id=555][CQ:at,qq=222222] /去水印",
            "message": "[CQ:reply,id=555][CQ:at,qq=222222] /去水印",
            "sender": {"nickname": "主人", "card": ""},
        }
    )

    assert event is not None
    assert event.text == "/去水印"
    assert event.metadata["reply"]["message_id"] == "555"


def test_napcat_group_reply_normal_text_keeps_replied_author_at():
    """非命令的普通群聊回复保留 @原发送者，不误改语义。"""
    adapter = NapCatOneBotAdapter(
        owner_user_ids=["10001"],
        allow_group=True,
        group_require_at=False,
        filter_mode="off",
    )
    event = adapter.normalize_event(
        {
            "post_type": "message",
            "message_type": "group",
            "self_id": 2594777156,
            "user_id": 10001,
            "group_id": 499413574,
            "message_id": 103,
            "message": [
                {"type": "reply", "data": {"id": "444"}},
                {"type": "at", "data": {"qq": "222222"}},
                {"type": "text", "data": {"text": " 哈哈哈"}},
            ],
            "sender": {"nickname": "主人", "card": ""},
        }
    )

    assert event is not None
    assert event.text == "@222222 哈哈哈"


def test_plugin_manager_group_no_at_keywords_skips_disabled_plugins():
    from modules.plugin_manager import PluginManager

    pm = PluginManager()
    pm.plugin_configs = {
        "enabled_direct": {
            "type": "direct",
            "aliases": ["/去水印"],
            "access_control": {"allow_remote_qq": True, "allow_group_without_at": True},
        },
        "disabled_direct": {
            "type": "direct",
            "aliases": ["新三国"],
            "access_control": {"allow_remote_qq": True, "allow_group_without_at": True},
        },
    }
    pm.disabled_plugins = {"disabled_direct"}

    keywords = pm.get_group_no_at_keywords()
    assert "/去水印" in keywords
    assert "新三国" not in keywords
    assert "disabled_direct" not in keywords
