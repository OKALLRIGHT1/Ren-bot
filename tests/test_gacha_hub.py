"""Comprehensive tests for unified multi-game gacha_hub plugin (HSR + Arknights: Endfield + FGO)."""

from __future__ import annotations

import base64
import json
import urllib.parse
from pathlib import Path
from typing import Any, Dict

import pytest
from PIL import Image

pytest.importorskip("plugins.gacha_hub.plugin", reason="optional gacha_hub plugin not installed")

from plugins.gacha_hub.games import (
    detect_game_from_payload,
    detect_url_and_game,
    endfield,
    fgo,
    hsr,
)
from plugins.gacha_hub.plugin import Plugin as GachaHubPlugin
from plugins.gacha_hub.renderer import render_report_card
from plugins.gacha_hub.store import GachaHubStore


class _DummyResp:
    def __init__(self, payload: Dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        return None

    def json(self) -> Dict[str, Any]:
        return self._payload


# ---------------------------------------------------------------------------
# 1. Honkai: Star Rail (HSR)
# ---------------------------------------------------------------------------


def test_hsr_cache_extraction_and_h5_url_normalization():
    url1 = "https://public-operation-hkrpg.mihoyo.com/common/gacha_record/api/getGachaLog?authkey=OLD111&gacha_type=11"
    url2 = "https://public-operation-hkrpg.mihoyo.com/common/gacha_record/api/getGachaLog?authkey=NEW222&gacha_type=11"
    blob = b"header1/0/" + url1.encode() + b"\x00junk1/0/" + url2.encode() + b"\x00tail"
    assert hsr.extract_url_from_cache_bytes(blob) == url2

    h5_url = "https://webstatic.mihoyo.com/hkrpg/event/e20211215gacha-v2/index.html?authkey=H5KEY&game_biz=hkrpg_cn"
    game_id, detected = detect_url_and_game(f"帮我查一下 {h5_url}")
    assert game_id == "hsr" and detected == h5_url
    api_url = hsr.build_pool_request_url(h5_url, "21", "getLdGachaLog", end_id="0")
    assert "public-operation-hkrpg.mihoyo.com/common/gacha_record/api/getLdGachaLog" in api_url
    assert "authkey=H5KEY" in api_url


def test_hsr_sync_analytics_and_uigf_roundtrip(tmp_path):
    store = GachaHubStore(tmp_path / "gacha.db", migrate_legacy_hsr=False)
    calls = []

    def fake_get(req_url: str, **kw):
        calls.append(req_url)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req_url).query)
        gt = qs["gacha_type"][0]
        if gt == "11":
            return _DummyResp(
                {
                    "retcode": 0,
                    "data": {
                        "region": "prod_gf_cn",
                        "region_time_zone": 8,
                        "list": [
                            {"uid": "100123456", "id": "3", "gacha_type": "11", "name": "星期日", "rank_type": "5", "time": "2026-11-20 12:00:03"},
                            {"uid": "100123456", "id": "2", "gacha_type": "11", "name": "姬子", "rank_type": "5", "time": "2026-11-20 12:00:02"},
                            {"uid": "100123456", "id": "1", "gacha_type": "11", "name": "停云", "rank_type": "4", "time": "2026-11-20 12:00:01"},
                        ],
                    },
                }
            )
        return _DummyResp({"retcode": 0, "data": {"region": "prod_gf_cn", "list": []}})

    url = "https://public-operation-hkrpg.mihoyo.com/common/gacha_record/api/getGachaLog?authkey=TEST"
    res = hsr.sync_from_url(url, store, delay_sec=0, http_get=fake_get)
    assert res["uid"] == "100123456" and res["inserted"] == 3

    analysis = hsr.analyze_account("100123456", store.get_items("hsr", "100123456"), store.get_account("hsr", "100123456"))
    assert analysis["total_pulls"] == 3 and analysis["total_5"] == 2
    char_pool = next(p for p in analysis["pools"] if p["gacha_type"] == "11")
    assert char_pool["win_rate"] == 0.0  # lost 50/50 to Himeko, then guaranteed Sunday
    assert char_pool["is_guaranteed"] is False

    # Export UIGF v4 and re-import into fresh DB
    exported, _ = store.export_generic_json("hsr", "100123456")
    assert detect_game_from_payload(exported) == "hsr"
    store2 = GachaHubStore(tmp_path / "gacha2.db", migrate_legacy_hsr=False)
    imp = hsr.import_data(exported, store2)
    assert imp["ok"] is True and imp["total_inserted"] == 3


# ---------------------------------------------------------------------------
# 2. Arknights: Endfield
# ---------------------------------------------------------------------------


def test_endfield_log_extraction_and_sync_char_weapon(tmp_path):
    log_file = tmp_path / "HGWebview.log"
    ef_url = "https://ef-webview.hypergryph.com/page/gacha_char?token=EFTOK_999&server_id=1&lang=zh-cn"
    log_file.write_text(f"[INFO] open webview: {ef_url}\n", encoding="utf-8")

    extracted, src = endfield.extract_local_url(str(log_file))
    assert extracted == ef_url and src == log_file

    game_id, pasted = detect_url_and_game(f"终末地抽卡 {ef_url}")
    assert game_id == "endfield" and pasted == ef_url

    store = GachaHubStore(tmp_path / "ef.db", migrate_legacy_hsr=False)

    def fake_get(req_url: str, **kw):
        parsed = urllib.parse.urlparse(req_url)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path.endswith("/api/record/char"):
            pt = qs.get("pool_type", [""])[0]
            seq = qs.get("seq_id", [""])[0]
            if pt == "E_CharacterGachaPoolType_Special" and not seq:
                return _DummyResp(
                    {
                        "code": 0,
                        "data": {
                            "uid": "900888777",
                            "hasMore": True,
                            "list": [
                                {"seqId": "105", "charName": "佩丽卡", "rarity": 6, "gachaTs": "1764000105000", "isUp": True},
                                {"seqId": "104", "charName": "陈千语", "rarity": 5, "gachaTs": "1764000104000"},
                            ],
                        },
                    }
                )
            if pt == "E_CharacterGachaPoolType_Special" and seq == "104":
                return _DummyResp(
                    {
                        "code": 0,
                        "data": {
                            "uid": "900888777",
                            "hasMore": False,
                            "list": [
                                {"seqId": "103", "charName": "狼卫", "rarity": 4, "gachaTs": "1764000103000"},
                            ],
                        },
                    }
                )
            return _DummyResp({"code": 0, "data": {"hasMore": False, "list": []}})

        if parsed.path.endswith("/api/record/weapon/pool"):
            return _DummyResp({"code": 0, "data": [{"poolId": "wp_01", "poolName": "熔锻武器池"}]})
        if parsed.path.endswith("/api/record/weapon"):
            return _DummyResp(
                {
                    "code": 0,
                    "data": {
                        "hasMore": False,
                        "list": [
                            {"seqId": "201", "weaponName": "宏愿", "rarity": 6, "gachaTs": "1764000201000"},
                        ],
                    },
                }
            )
        return _DummyResp({"code": 0, "data": {"list": []}})

    res = endfield.sync_from_url(ef_url, store, delay_sec=0, http_get=fake_get)
    assert res["uid"] == "900888777" and res["inserted"] == 4

    analysis = endfield.analyze_account(
        "900888777",
        store.get_items("endfield", "900888777"),
        store.get_account("endfield", "900888777"),
    )
    assert analysis["game"] == "endfield"
    assert analysis["total_pulls"] == 4
    assert analysis["total_5"] == 2  # 2 six-stars (1 char + 1 weapon)
    assert analysis["top_rarity_label"] == "6★"

    png = render_report_card(analysis, tmp_path / "ef_report.png")
    assert png.is_file()
    with Image.open(png) as im:
        assert im.size[0] == 1080 and im.size[1] > 400


# ---------------------------------------------------------------------------
# 3. Fate/Grand Order (FGO)
# ---------------------------------------------------------------------------


def test_fgo_base64_toplogin_import_and_analysis(tmp_path):
    toplogin_dict = {
        "cache": {
            "replaced": {
                "userGame": [
                    {"userId": 100100100, "friendCode": "123,456,789", "name": "立香", "stone": 420, "lv": 150}
                ],
                "userItem": [{"itemId": 4001, "num": 35}],
                "userSvt": [
                    {"id": 1, "svtId": 504500, "lv": 90, "maxLv": 90, "treasureDeviceLv1": 2, "createdAt": 1700000000},
                    {"id": 2, "svtId": 704000, "lv": 100, "maxLv": 90, "treasureDeviceLv1": 5, "createdAt": 1710000000},
                    {"id": 3, "svtId": 2800100, "lv": 90, "maxLv": 90, "treasureDeviceLv1": 1, "createdAt": 1720000000},
                    {"id": 4, "svtId": 9400123, "lv": 100, "maxLv": 100},  # Craft Essence -> must be filtered out!
                ],
                "userGacha": [{"gachaId": 8801, "name": "摩根复刻卡池", "drawNum": 110}],
            }
        }
    }
    encoded_body = urllib.parse.quote(
        base64.b64encode(json.dumps(toplogin_dict, ensure_ascii=False).encode("utf-8")).decode("ascii")
    )

    assert detect_game_from_payload(encoded_body) == "fgo"
    store = GachaHubStore(tmp_path / "fgo.db", migrate_legacy_hsr=False)
    imp = fgo.import_data(encoded_body, store)
    assert imp["ok"] is True and imp["primary_uid"] == "123,456,789"

    analysis = fgo.analyze_account(
        "123,456,789",
        store.get_items("fgo", "123,456,789"),
        store.get_account("fgo", "123,456,789"),
    )
    assert analysis["game"] == "fgo"
    assert analysis["nickname"] == "立香"
    assert analysis["total_pulls"] == 110
    assert analysis["total_5"] == 8  # NP2 + NP5 + NP1 = 8 SSR copies
    ssr_pool = next(p for p in analysis["pools"] if p["gacha_type"] == "box_ssr")
    names = {item["name"] for item in ssr_pool["five_stars"]}
    assert "阿尔托莉雅·卡斯特" in names and "摩根" in names and "奥伯龙" in names
    assert len(names) == 3  # Craft Essence excluded

    png = render_report_card(analysis, tmp_path / "fgo_report.png")
    assert png.is_file()


# ---------------------------------------------------------------------------
# 4. Unified Plugin & WebUI Multi-Game Operations + QQ Group Isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unified_plugin_multi_game_qq_and_web_actions(tmp_path):
    plugin = GachaHubPlugin()
    plugin.store = GachaHubStore(tmp_path / "hub.db", migrate_legacy_hsr=False)

    # Import HSR via unified web action
    st, res = plugin.handle_gacha_web_action(
        "import",
        {
            "game": "hsr",
            "data": {
                "uid": "100999888",
                "list": [
                    {"id": "1", "gacha_type": "11", "name": "流萤", "rank_type": "5", "time": "2026-11-01 10:00:00"}
                ],
            },
        },
    )
    assert st == 200 and res["ok"] is True and res["data"]["game"] == "hsr"

    # Import Endfield via unified web action (auto-detected)
    st_ef, res_ef = plugin.handle_gacha_web_action(
        "import",
        {
            "game": "auto",
            "data": {
                "uid": "EF_888",
                "list": [
                    {"seqId": "1", "poolType": "E_CharacterGachaPoolType_Special", "charName": "佩丽卡", "rarity": 6}
                ],
            },
        },
    )
    assert st_ef == 200 and res_ef["ok"] is True and res_ef["data"]["game"] == "endfield"

    # Import FGO via raw_text
    fgo_json = json.dumps(
        {
            "userGame": {"friendCode": "999888777", "name": "咕哒子", "stone": 120},
            "userSvt": [{"id": 1, "svtId": 504500, "lv": 90, "maxLv": 90, "treasureDeviceLv1": 1}],
        }
    )
    st_fgo, res_fgo = plugin.handle_gacha_web_action("import", {"game": "fgo", "raw_text": fgo_json})
    assert st_fgo == 200 and res_fgo["ok"] is True and res_fgo["data"]["game"] == "fgo"

    # Overview lists all 3 games with 1 account each
    st_ov, res_ov = plugin.handle_gacha_web_action("overview", {"game": "hsr"})
    assert st_ov == 200
    counts = {g["id"]: g["account_count"] for g in res_ov["data"]["games"]}
    assert counts == {"hsr": 1, "endfield": 1, "fgo": 1}

    # QQ group query masks UID and returns gateway_image dict
    qq_ctx = {
        "source": "qq_gateway",
        "channel_meta": {"message_type": "group", "group_id": "12345", "user_id": "1", "is_owner": True},
    }
    out = await plugin.run("星铁抽卡", qq_ctx)
    assert isinstance(out, dict) and out["__type__"] == "gateway_image"
    assert "100***888" in out["caption"]
    assert Path(out["image_path"]).is_file()

    # Non-owner QQ user cannot read owner's HSR account
    guest_ctx = {
        "source": "qq_gateway",
        "channel_meta": {"message_type": "group", "group_id": "12345", "user_id": "999", "is_owner": False},
    }
    guest_out = await plugin.run("终末地抽卡", guest_ctx)
    assert isinstance(guest_out, str) and "链接" in guest_out

    # Backward-compatible legacy alias works
    st_legacy, res_legacy = plugin.handle_hsr_gacha_web_action("overview", {})
    assert st_legacy == 200 and res_legacy["data"]["active_uid"] == "100999888"


def test_fgo_gzip_base64_toplogin_and_qr_login_manager(tmp_path):
    import gzip
    import time as _time
    from plugins.gacha_hub.games.fgo_qr import FgoCnClient, FgoQrLoginManager

    # 1. Verify multi-layer gzip + base64 + URL encoding + userSvtStorage decoding
    raw_toplogin = {
        "response": [{"nid": "login", "resCode": "00", "success": {}}],
        "cache": {
            "serverTime": 1764000000,
            "replaced": {
                "userGame": [
                    {"userId": 888001, "friendCode": "100123456789", "name": "藤丸立香", "stone": 300, "lv": 160}
                ],
                "userItem": [{"itemId": 4001, "num": 20}],
                "userSvt": [
                    {"id": 10, "svtId": 504500, "lv": 90, "treasureDeviceLv1": 3, "createdAt": 1700000000},
                ],
                "userSvtStorage": [
                    {"id": 11, "svtId": 704000, "lv": 90, "treasureDeviceLv1": 2, "createdAt": 1710000000},
                ],
                "userGacha": [{"gachaId": 5001, "num": 90}],
            },
        },
    }
    gz_bytes = gzip.compress(json.dumps(raw_toplogin, ensure_ascii=False).encode("utf-8"))
    wrapped = urllib.parse.quote(base64.b64encode(gz_bytes).decode("ascii"))
    decoded = fgo.decode_toplogin_payload(wrapped)
    assert isinstance(decoded, dict) and decoded["cache"]["replaced"]["userGame"][0]["name"] == "藤丸立香"

    # 2. Full mock B-server QR -> membercenter -> login -> toplogin -> SQLite import flow
    store = GachaHubStore(tmp_path / "fgo_qr.db", migrate_legacy_hsr=False)
    proto_file = tmp_path / "fgo_protocol.json"

    poll_count = [0]

    def fake_post(url: str, fields: Dict[str, str]) -> bytes:
        if "qrcode.login/generate/v3" in url:
            return json.dumps(
                {
                    "code": 0,
                    "data": {
                        "ticket": "TKT_12345",
                        "redirect_url": "https://passport.bilibili.com/h5-app/passport/login/scan",
                        "game_base_id": "100",
                    },
                }
            ).encode("utf-8")
        if "qrcode.login/status/v3" in url:
            poll_count[0] += 1
            if poll_count[0] == 1:
                return json.dumps({"code": 710000}).encode("utf-8")
            return json.dumps(
                {"code": 0, "data": {"uid": "123456", "access_key": "SECRET_KEY", "uname": "Master"}}
            ).encode("utf-8")
        if "logintomembercenter.php" in url:
            return base64.b64encode(
                json.dumps(
                    {"response": [{"resCode": "00", "success": {"dateVer": "1", "dataVer": "2", "rguid": "11", "rgusk": "abc"}}]}
                ).encode("utf-8")
            )
        if "login.php" in url:
            return base64.b64encode(
                json.dumps(
                    {"response": [{"resCode": "00", "success": {"sguid": "888001", "sgusk": "xyz", "nickname": "藤丸立香"}}]}
                ).encode("utf-8")
            )
        if "ac.php" in url:
            return wrapped.encode("utf-8")
        raise AssertionError(f"unexpected url: {url}")

    mgr = FgoQrLoginManager(
        store,
        protocol_path=proto_file,
        client_factory=lambda cfg, srv: FgoCnClient(cfg, srv, http_post=fake_post),
    )
    assert mgr.status()["protocol_configured"] is False

    mgr.save_protocol(
        {
            "version": "2.129.0",
            "sdk_base": {
                "merchant_id": "1",
                "game_id": "2",
                "app_id": "3",
                "server_id": "4",
                "version": "5",
                "sdk_type": "6",
            },
            "sdk_key": "TESTSDKKEY123456",
            "development_code": "TESTDEVCODE123456",
            "session_prefix": "TESTPREFIX123456",
        }
    )
    assert mgr.status()["protocol_configured"] is True

    st = mgr.start(server="android", owner_key="owner", poll_interval=0.05, wait_for_qr_sec=2.0)
    assert st["phase"] in {"waiting_scan", "waiting_confirm", "game_handoff", "importing", "complete"}

    deadline = _time.monotonic() + 5.0
    while _time.monotonic() < deadline:
        cur = mgr.status()
        if cur["phase"] in {"complete", "error"}:
            break
        _time.sleep(0.05)

    final_st = mgr.status()
    assert final_st["phase"] == "complete", final_st
    assert final_st["imported_uid"] == "100123456789"
    # Both userSvt (Castoria) and userSvtStorage (Morgan) were imported
    items = store.get_items("fgo", "100123456789")
    names = {r["name"] for r in items}
    assert "阿尔托莉雅·卡斯特" in names and "摩根" in names


def test_fgo_desktop_helper_auto_imports_and_kills_process(tmp_path):
    import time as _time
    from plugins.gacha_hub.games.fgo_helper import FgoDesktopHelperManager

    fake_exe = tmp_path / "FGOStatDesktop.exe"
    fake_exe.write_bytes(b"MZ")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    helper_data = tmp_path / "helper_data"

    killed = []

    class _FakeProc:
        pid = 99999

        def __init__(self):
            self._alive = True

        def poll(self):
            return None if self._alive else 0

    procs = []

    def fake_popen(cmd, **kw):
        p = _FakeProc()
        procs.append((cmd, p))
        return p

    def fake_kill(p):
        p._alive = False
        killed.append(p)

    store = GachaHubStore(tmp_path / "helper.db", migrate_legacy_hsr=False)
    mgr = FgoDesktopHelperManager(
        store,
        config_path=tmp_path / "helper_cfg.json",
        inbox_dir=inbox,
        helper_data_dir=helper_data,
        extra_watch_dirs=[],
        popen_fn=fake_popen,
        kill_fn=fake_kill,
    )

    mgr.save_exe_path(str(fake_exe))
    st = mgr.launch(poll_interval=0.05)
    assert st["running"] is True and st["phase"] == "running"
    assert len(procs) == 1

    # Simulate user scanning QR in FGOStatDesktop and saving JSON to inbox
    export_file = inbox / "fgo_export.json"
    export_file.write_text(
        json.dumps(
            {
                "response": [{"nid": "login", "resCode": "00", "success": {}}],
                "cache": {
                    "serverTime": 1764000100,
                    "replaced": {
                        "userGame": [{"userId": 1, "friendCode": "100999888777", "name": "Master", "stone": 180}],
                        "userSvt": [{"id": 1, "svtId": 2800100, "lv": 90, "treasureDeviceLv1": 1}],
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    deadline = _time.monotonic() + 5.0
    while _time.monotonic() < deadline:
        cur = mgr.status()
        if cur["phase"] in {"complete", "error"}:
            break
        _time.sleep(0.05)

    done = mgr.status()
    assert done["phase"] == "complete", done
    assert done["running"] is False
    assert done["imported_uid"] == "100999888777"
    # Process was killed automatically immediately upon import!
    assert len(killed) == 1 and procs[0][1]._alive is False
    assert any(r["name"] == "奥伯龙" for r in store.get_items("fgo", "100999888777"))

    # Also verify manual stop kills immediately
    st2 = mgr.launch(poll_interval=0.05)
    assert st2["running"] is True
    stopped = mgr.stop()
    assert stopped["phase"] == "stopped" and stopped["running"] is False
    assert len(killed) == 2 and procs[1][1]._alive is False


def test_capture_proxy_ca_selective_hosts_and_live_toplogin_auto_stop(tmp_path):
    import socket
    import time as _time
    from cryptography import x509
    from plugins.gacha_hub.capture_proxy import (
        GachaCaptureProxyManager,
        LocalCertificateAuthority,
        should_intercept_host,
    )

    # 1. Verify selective host allowlist (never intercepts WeChat/Apple/Bilibili SDK)
    assert should_intercept_host("public-operation-hkrpg.mihoyo.com", "all") is True
    assert should_intercept_host("ef-webview.hypergryph.com", "all") is True
    assert should_intercept_host("line3-s2-bili-fate.bilibiligame.net", "all") is True
    assert should_intercept_host("line3-s2-ios-fate.bilibiligame.net", "fgo") is True
    assert should_intercept_host("line3-sdk-center-login-sh.biligame.net", "all") is False
    assert should_intercept_host("weixin.qq.com", "all") is False
    assert should_intercept_host("apple.com", "all") is False

    # 2. Verify Root CA & leaf cert generation (iOS-safe validity <= 398 days + SAN DNSName)
    ca = LocalCertificateAuthority(tmp_path / "ca")
    der = ca.get_ca_der_bytes()
    root_cert = x509.load_der_x509_certificate(der)
    assert "Suzu GachaHub Local CA" in root_cert.subject.rfc4514_string()
    ctx = ca.get_server_ssl_context("line3-s2-bili-fate.bilibiligame.net")
    assert ctx is not None
    leaf_cert = x509.load_pem_x509_certificate(
        (tmp_path / "ca" / "leaves" / "line3-s2-bili-fate.bilibiligame.net.pem").read_bytes()
    )
    assert (leaf_cert.not_valid_after_utc - leaf_cert.not_valid_before_utc).days <= 398

    # 3. Live proxy startup, /ca.crt download, FGO toplogin capture & auto-stop
    store = GachaHubStore(tmp_path / "proxy.db", migrate_legacy_hsr=False)
    mgr = GachaCaptureProxyManager(store, ca_dir=tmp_path / "ca")
    st = mgr.start(target_game="fgo", port=0, bind_host="127.0.0.1", timeout_sec=30.0)
    assert st["running"] is True and st["port"] > 0 and st["ca_qr_data_url"].startswith("data:image/png;base64,")

    try:
        # Fetch /ca.crt directly from the running proxy port
        with socket.create_connection(("127.0.0.1", st["port"]), timeout=3.0) as s:
            s.sendall(b"GET /ca.crt HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            chunks = []
            while True:
                part = s.recv(4096)
                if not part:
                    break
                chunks.append(part)
        raw_http = b"".join(chunks)
        assert b"200 OK" in raw_http and b"application/x-x509-ca-cert" in raw_http

        # Simulate intercepted FGO toplogin exchange -> auto-import & auto-shutdown
        toplogin_json = json.dumps(
            {
                "response": [{"nid": "login", "resCode": "00", "success": {}}],
                "cache": {
                    "serverTime": 1764000500,
                    "replaced": {
                        "userGame": [{"userId": 777, "friendCode": "100555666777", "name": "Master抓包", "stone": 240}],
                        "userSvt": [{"id": 1, "svtId": 504500, "lv": 90, "treasureDeviceLv1": 3}],
                        "userGacha": [{"gachaId": 9001, "num": 60}],
                    },
                },
            },
            ensure_ascii=False,
        ).encode("utf-8")
        encoded = urllib.parse.quote(base64.b64encode(toplogin_json).decode("ascii")).encode("ascii")

        import asyncio as _asyncio

        gen = mgr._generation
        fut = _asyncio.run_coroutine_threadsafe(
            mgr._inspect_exchange(
                scheme="https",
                host="line3-s2-bili-fate.bilibiligame.net",
                path="/rongame_beta/rgfate/60_1001/ac.php?_userId=777&_key=toplogin",
                req_body=b"key=toplogin",
                resp_body=encoded,
                gen=gen,
            ),
            mgr._loop,
        )
        fut.result(timeout=5.0)

        deadline = _time.monotonic() + 5.0
        while _time.monotonic() < deadline:
            cur = mgr.status()
            if cur["phase"] == "complete" and not cur["running"]:
                break
            _time.sleep(0.05)

        final_st = mgr.status()
        assert final_st["phase"] == "complete", final_st
        assert final_st["running"] is False  # Auto-stopped immediately!
        assert final_st["captured_uid"] == "100555666777"
        assert any(r["name"] == "阿尔托莉雅·卡斯特" for r in store.get_items("fgo", "100555666777"))
    finally:
        mgr.stop()


def test_hsr_and_endfield_official_qr_login_managers(tmp_path):
    import time as _time
    from plugins.gacha_hub.games.endfield_qr import EndfieldHypergryphQrClient, EndfieldQrLoginManager
    from plugins.gacha_hub.games.hsr_qr import HsrMiyousheQrClient, HsrQrLoginManager

    # --- 1. HSR Miyoushe QR -> stoken -> roles -> genAuthKey -> sync ---
    store = GachaHubStore(tmp_path / "qr_hub.db", migrate_legacy_hsr=False)
    hsr_polls = [0]

    def hsr_post(url, **kw):
        if "panda/qrcode/fetch" in url:
            return _DummyResp(
                {"retcode": 0, "data": {"url": "https://user.mihoyo.com/qr_code_in_game.html?ticket=TKT_HSR"}}
            )
        if "panda/qrcode/query" in url:
            hsr_polls[0] += 1
            if hsr_polls[0] == 1:
                return _DummyResp({"retcode": 0, "data": {"stat": "Scanned"}})
            return _DummyResp(
                {
                    "retcode": 0,
                    "data": {
                        "stat": "Confirmed",
                        "payload": {"raw": json.dumps({"uid": "12345", "token": "GAME_TOK"})},
                    },
                }
            )
        if "getTokenByGameToken" in url:
            return _DummyResp(
                {"retcode": 0, "data": {"token": {"token": "STOK_ABC"}, "user_info": {"aid": "12345", "mid": "MID_1"}}}
            )
        if "genAuthKey" in url:
            assert "stoken=STOK_ABC" in kw["headers"]["Cookie"]
            assert kw["headers"]["DS"]
            return _DummyResp({"retcode": 0, "data": {"authkey": "REAL_AUTH_KEY", "authkey_ver": 1, "sign_type": 2}})
        raise AssertionError(f"unexpected hsr post: {url}")

    def hsr_get(url, **kw):
        if "getUserGameRolesByStoken" in url:
            return _DummyResp(
                {
                    "retcode": 0,
                    "data": {
                        "list": [
                            {"game_biz": "hkrpg_cn", "game_uid": "100888999", "region": "prod_gf_cn", "nickname": "开拓者", "level": 70}
                        ]
                    },
                }
            )
        raise AssertionError(f"unexpected hsr get: {url}")

    seen_hsr_urls = []

    def fake_hsr_sync(url, st_store, **kw):
        seen_hsr_urls.append(url)
        st_store.upsert_items(
            "hsr",
            "100888999",
            [{"id": "1", "gacha_type": "11", "name": "星期日", "rank_type": "5", "time": "2026-12-01 20:00:00"}],
        )
        return {"uid": "100888999", "inserted": 1, "total": 1, "region": "prod_gf_cn"}

    hsr_mgr = HsrQrLoginManager(
        store,
        client_factory=lambda: HsrMiyousheQrClient(http_get=hsr_get, http_post=hsr_post),
        sync_fn=fake_hsr_sync,
    )
    hsr_mgr.start(poll_interval=0.05, wait_for_qr_sec=2.0)
    deadline = _time.monotonic() + 5.0
    while _time.monotonic() < deadline:
        cur = hsr_mgr.status()
        if cur["phase"] in {"complete", "error"}:
            break
        _time.sleep(0.05)

    hsr_final = hsr_mgr.status()
    assert hsr_final["phase"] == "complete", hsr_final
    assert hsr_final["imported_uid"] == "100888999"
    assert seen_hsr_urls and "authkey=REAL_AUTH_KEY" in seen_hsr_urls[0]
    assert store.get_account("hsr", "100888999")["nickname"] == "开拓者"

    # --- 2. Endfield Hypergryph QR -> token_by_scan_code -> oauth2 grant -> u8_token -> sync ---
    ef_polls = [0]

    def ef_post(url, **kw):
        if "gen_scan/login" in url:
            return _DummyResp({"status": 0, "data": {"scanId": "SCAN_1", "scanUrl": "hypergryph://scan_login?scanId=SCAN_1"}})
        if "token_by_scan_code" in url:
            return _DummyResp({"status": 0, "data": {"token": "HG_TOK_1"}})
        if "oauth2/v2/grant" in url:
            assert kw["json"]["appCode"] == "be36d44aa36bfb5b"
            return _DummyResp({"status": 0, "data": {"token": "GRANT_TOK_1", "uid": "EF_UID_9"}})
        if "u8_token_by_uid" in url:
            return _DummyResp({"status": 0, "data": {"token": "U8_TOK_FINAL"}})
        raise AssertionError(f"unexpected ef post: {url}")

    def ef_get(url, **kw):
        if "scan_status" in url:
            ef_polls[0] += 1
            if ef_polls[0] == 1:
                return _DummyResp({"status": 101, "msg": "已扫码"})
            return _DummyResp({"status": 0, "data": {"scanCode": "SCODE_1"}})
        if "binding_list" in url:
            return _DummyResp(
                {
                    "status": 0,
                    "data": {
                        "list": [
                            {
                                "appCode": "endfield",
                                "bindingList": [
                                    {"uid": "EF_UID_9", "roles": [{"serverId": "1", "nickname": "管理员"}]}
                                ],
                            }
                        ]
                    },
                }
            )
        raise AssertionError(f"unexpected ef get: {url}")

    seen_ef_urls = []

    def fake_ef_sync(url, st_store, **kw):
        seen_ef_urls.append(url)
        st_store.upsert_items(
            "endfield",
            "EF_UID_9",
            [{"id": "10", "gacha_type": "E_CharacterGachaPoolType_Special", "name": "佩丽卡", "rank_type": "6"}],
        )
        return {"uid": "EF_UID_9", "inserted": 1, "total": 1}

    ef_mgr = EndfieldQrLoginManager(
        store,
        client_factory=lambda: EndfieldHypergryphQrClient(http_get=ef_get, http_post=ef_post),
        sync_fn=fake_ef_sync,
    )
    ef_mgr.start(poll_interval=0.05, wait_for_qr_sec=2.0)
    deadline = _time.monotonic() + 5.0
    while _time.monotonic() < deadline:
        cur = ef_mgr.status()
        if cur["phase"] in {"complete", "error"}:
            break
        _time.sleep(0.05)

    ef_final = ef_mgr.status()
    assert ef_final["phase"] == "complete", ef_final
    assert ef_final["imported_uid"] == "EF_UID_9"
    assert seen_ef_urls and "token=U8_TOK_FINAL" in seen_ef_urls[0]
    assert store.get_account("endfield", "EF_UID_9")["nickname"] == "管理员"
