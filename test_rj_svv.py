import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import rj_svv


class TestParseSVVLink(unittest.TestCase):
    def test_modern_share_link(self) -> None:
        url = "https://www.roblox.com/share?code=abc123XYZ&type=Server"
        parsed = rj_svv.parse_svv_link(url)
        self.assertEqual(parsed.kind, "share_link")
        self.assertEqual(parsed.share_code, "abc123XYZ")
        self.assertEqual(
            parsed.roblox_uri,
            "roblox://navigation/share_links?code=abc123XYZ&type=Server",
        )
        self.assertEqual(
            parsed.https_uri,
            "https://www.roblox.com/share?code=abc123XYZ&type=Server",
        )

    def test_legacy_vip_link(self) -> None:
        url = "https://www.roblox.com/games/2753915549/Blox-Fruits?privateServerLinkCode=9988776655"
        parsed = rj_svv.parse_svv_link(url)
        self.assertEqual(parsed.kind, "legacy_vip_link")
        self.assertEqual(parsed.place_id, "2753915549")
        self.assertEqual(parsed.link_code, "9988776655")
        self.assertEqual(
            parsed.roblox_uri,
            "roblox://placeId=2753915549&linkCode=9988776655",
        )
        self.assertEqual(
            parsed.https_uri,
            "https://www.roblox.com/games/2753915549?privateServerLinkCode=9988776655",
        )

    def test_shorthand_format(self) -> None:
        parsed = rj_svv.parse_svv_link("2753915549:1122334455")
        self.assertEqual(parsed.kind, "shorthand")
        self.assertEqual(parsed.roblox_uri, "roblox://placeId=2753915549&linkCode=1122334455")

    def test_direct_roblox_uri(self) -> None:
        uri = "roblox://navigation/share_links?code=xyz&type=Server"
        parsed = rj_svv.parse_svv_link(uri)
        self.assertEqual(parsed.kind, "direct_roblox_uri")
        self.assertEqual(parsed.get_uri("roblox_uri"), uri)
        self.assertEqual(parsed.get_uri("https_uri"), uri)

    def test_ro_blox_wrapper_af_dp(self) -> None:
        url = (
            "https://ro.blox.com/Ebh5?"
            "af_dp=roblox%3A%2F%2Fnavigation%2Fshare_links%3Fcode%3DTEST123%26type%3DServer"
            "&af_web_dp=https%3A%2F%2Fwww.roblox.com%2Fshare%3Fcode%3DTEST123%26type%3DServer"
        )
        parsed = rj_svv.parse_svv_link(url)
        self.assertEqual(parsed.kind, "ro_blox_wrapper")
        self.assertEqual(
            parsed.get_uri("roblox_uri"),
            "roblox://navigation/share_links?code=TEST123&type=Server",
        )
        self.assertEqual(
            parsed.get_uri("https_uri"),
            "https://www.roblox.com/share?code=TEST123&type=Server",
        )
        self.assertEqual(parsed.get_uri("raw_link"), url)

    def test_invalid_link_raises(self) -> None:
        with self.assertRaises(ValueError):
            rj_svv.parse_svv_link("")
        with self.assertRaises(ValueError):
            rj_svv.parse_svv_link("https://example.com/not-roblox")


class TestConfigAndSorting(unittest.TestCase):
    def test_natural_sort(self) -> None:
        pkgs = [
            "com.roblox.client10",
            "com.roblox.client2",
            "com.roblox.client",
            "com.roblox.client1",
        ]
        self.assertEqual(
            sorted(pkgs, key=rj_svv.natural_sort_key),
            [
                "com.roblox.client",
                "com.roblox.client1",
                "com.roblox.client2",
                "com.roblox.client10",
            ],
        )

    def test_parse_tab_selection(self) -> None:
        self.assertEqual(rj_svv.parse_tab_selection("all", 4), [0, 1, 2, 3])
        self.assertEqual(rj_svv.parse_tab_selection("", 3), [0, 1, 2])
        self.assertEqual(rj_svv.parse_tab_selection("1,3", 4), [0, 2])
        self.assertEqual(rj_svv.parse_tab_selection("2-4,1", 5), [1, 2, 3, 0])
        self.assertEqual(rj_svv.parse_tab_selection("99", 3), [])

    def test_config_roundtrip_and_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "config.json")
            cfg = rj_svv.load_config(path)
            self.assertTrue(os.path.exists(path))
            cfg["svv_link"] = "2753915549:12345"
            del cfg["watchdog"]["startup_grace_sec"]
            rj_svv.save_config(cfg, path)

            reloaded = rj_svv.load_config(path)
            self.assertEqual(reloaded["svv_link"], "2753915549:12345")
            self.assertEqual(
                reloaded["watchdog"]["startup_grace_sec"],
                rj_svv.DEFAULT_CONFIG["watchdog"]["startup_grace_sec"],
            )


class TestExecutorAndBatchJoin(unittest.TestCase):
    def test_shell_argv_modes(self) -> None:
        for mode, prefix in [("root", "su"), ("shizuku", "rish"), ("direct", "sh")]:
            ex = rj_svv.AndroidExecutor(mode=mode)
            self.assertEqual(ex.build_shell_argv("id"), [prefix, "-c", "id"])

    def test_launch_uri_quotes_ampersand(self) -> None:
        ex = rj_svv.AndroidExecutor(mode="direct")
        ex.run = MagicMock(return_value=MagicMock(returncode=0, stdout="Starting: Intent", stderr=""))
        ok, _ = ex.launch_uri(
            "com.roblox.client1",
            "roblox://navigation/share_links?code=AAA&type=Server",
        )
        self.assertTrue(ok)
        called_cmd = ex.run.call_args[0][0]
        self.assertIn("'roblox://navigation/share_links?code=AAA&type=Server'", called_cmd)
        self.assertIn("-p com.roblox.client1", called_cmd)

    def test_join_all_tabs_with_override(self) -> None:
        ex = rj_svv.AndroidExecutor(mode="direct")
        ex.force_stop = MagicMock(return_value=(True, ""))
        ex.launch_uri = MagicMock(return_value=(True, "ok"))

        cfg = {
            "svv_link": "https://www.roblox.com/share?code=GLOBAL&type=Server",
            "uri_mode": "roblox_uri",
            "launch_delay_sec": 0,
            "force_stop_before_join": True,
            "post_stop_delay_sec": 0,
            "tabs": [
                {"package": "com.roblox.c1", "label": "T1", "enabled": True, "svv_override": ""},
                {"package": "com.roblox.c2", "label": "T2", "enabled": False, "svv_override": ""},
                {"package": "com.roblox.c3", "label": "T3", "enabled": True, "svv_override": "123:456"},
            ],
        }
        ok, total = rj_svv.join_all_tabs(ex, cfg)
        self.assertEqual((ok, total), (2, 2))
        self.assertEqual(ex.force_stop.call_count, 2)
        ex.launch_uri.assert_any_call(
            "com.roblox.c1",
            "roblox://navigation/share_links?code=GLOBAL&type=Server",
        )
        ex.launch_uri.assert_any_call(
            "com.roblox.c3",
            "roblox://placeId=123&linkCode=456",
        )

    def test_list_packages_filters_and_sorts(self) -> None:
        ex = rj_svv.AndroidExecutor(mode="direct")
        sample = (
            "package:com.android.settings\n"
            "package:com.roblox.client10\n"
            "package:com.roblox.client2\n"
            "package:com.delta.executor\n"
        )
        ex.run = MagicMock(return_value=MagicMock(returncode=0, stdout=sample, stderr=""))
        pkgs = ex.list_packages(["roblox", "delta"])
        self.assertEqual(
            pkgs,
            ["com.delta.executor", "com.roblox.client2", "com.roblox.client10"],
        )
        all_3p = ex.list_packages([], third_party_only=True)
        self.assertEqual(len(all_3p), 4)
        self.assertIn("pm list packages -3", ex.run.call_args[0][0])

    def test_discover_app_cloner_random_package_and_fallback_launch(self) -> None:
        ex = rj_svv.AndroidExecutor(mode="direct")
        query_out = (
            "priority=0 preferredOrder=0\n"
            "  vip.hfyphqvv/com.roblox.client.ActivityProtocolLaunch\n"
            "  com.roblox.client/com.roblox.client.ActivityProtocolLaunch\n"
        )
        pm_out = "package:com.roblox.client\n"
        dumpsys_vip = "Bundle[{com.applisto.appcloner.name=DeltaVNGCloneVIP(ZM) 01, com.applisto.appcloner.originalName=Roblox}]"

        def fake_run(cmd: str, timeout: float = 15.0):
            if "query-activities" in cmd:
                return MagicMock(returncode=0, stdout=query_out, stderr="")
            if "pm list packages" in cmd:
                return MagicMock(returncode=0, stdout=pm_out, stderr="")
            if "dumpsys package vip.hfyphqvv" in cmd:
                return MagicMock(returncode=0, stdout=dumpsys_vip, stderr="")
            if "dumpsys package com.roblox.client" in cmd:
                return MagicMock(returncode=0, stdout="", stderr="")
            if "-p vip.hfyphqvv" in cmd:
                return MagicMock(returncode=1, stdout="", stderr="Error: Activity not found")
            if "-n vip.hfyphqvv/com.roblox.client.ActivityProtocolLaunch" in cmd:
                return MagicMock(returncode=0, stdout="Starting: Intent", stderr="")
            return MagicMock(returncode=1, stdout="", stderr="")

        ex.run = MagicMock(side_effect=fake_run)
        tabs = ex.discover_roblox_tabs(["roblox"])
        self.assertEqual(
            tabs,
            [
                ("com.roblox.client", ""),
                ("vip.hfyphqvv", "DeltaVNGCloneVIP(ZM) 01"),
            ],
        )
        ok, _ = ex.launch_uri("vip.hfyphqvv", "roblox://navigation/share_links?code=ABC&type=Server")
        self.assertTrue(ok)

    def test_cookie_normalize_verify_and_sqlite_inject(self) -> None:
        raw = "Cookie: .ROBLOSECURITY=_|WARNING:-DO-NOT-SHARE-THIS; other=1"
        self.assertEqual(rj_svv.normalize_cookie(raw), "_|WARNING:-DO-NOT-SHARE-THIS")

        fake_resp = MagicMock()
        fake_resp.read.return_value = json.dumps(
            {"id": 987654, "name": "NeymonAcc", "displayName": "Neymon"}
        ).encode("utf-8")
        fake_resp.__enter__ = MagicMock(return_value=fake_resp)
        fake_resp.__exit__ = MagicMock(return_value=False)
        with patch.object(rj_svv.urllib.request, "urlopen", return_value=fake_resp):
            uid, uname, dname = rj_svv.verify_roblox_cookie(raw)
        self.assertEqual((uid, uname, dname), (987654, "NeymonAcc", "Neymon"))

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "Cookies")
            conn = sqlite3.connect(db_path)
            conn.execute(
                """
                CREATE TABLE cookies(
                    creation_utc INTEGER NOT NULL,
                    host_key TEXT NOT NULL,
                    top_frame_site_key TEXT NOT NULL,
                    name TEXT NOT NULL,
                    value TEXT NOT NULL,
                    encrypted_value BLOB NOT NULL,
                    path TEXT NOT NULL,
                    expires_utc INTEGER NOT NULL,
                    is_secure INTEGER NOT NULL,
                    is_httponly INTEGER NOT NULL,
                    last_access_utc INTEGER NOT NULL,
                    has_expires INTEGER NOT NULL,
                    is_persistent INTEGER NOT NULL,
                    priority INTEGER NOT NULL,
                    samesite INTEGER NOT NULL,
                    source_scheme INTEGER NOT NULL,
                    source_port INTEGER NOT NULL,
                    last_update_utc INTEGER NOT NULL,
                    source_type INTEGER NOT NULL,
                    has_cross_site_ancestor INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO cookies VALUES (1,'.roblox.com','','.ROBLOSECURITY','OLD',X'','/',2,1,1,1,1,1,1,0,2,443,1,0,0)"
            )
            conn.commit()
            conn.close()

            rj_svv.inject_cookie_into_sqlite(db_path, raw, now_unix=1700000000.0)

            conn = sqlite3.connect(db_path)
            rows = conn.execute(
                "SELECT host_key, name, value, is_secure, is_httponly FROM cookies WHERE name='.ROBLOSECURITY' ORDER BY host_key"
            ).fetchall()
            conn.close()
            self.assertEqual(
                rows,
                [
                    (".roblox.com", ".ROBLOSECURITY", "_|WARNING:-DO-NOT-SHARE-THIS", 1, 1),
                    (".robloxapp.vnggames.com", ".ROBLOSECURITY", "_|WARNING:-DO-NOT-SHARE-THIS", 1, 1),
                ],
            )
            self.assertEqual(rj_svv.read_cookie_from_sqlite(db_path), "_|WARNING:-DO-NOT-SHARE-THIS")

            existing_xml = (
                "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n"
                "<map>\n"
                '    <string name="other_key">keep_me</string>\n'
                '    <string name=".ROBLOSECURITY">OLD_CK</string>\n'
                "</map>\n"
            )
            new_xml = rj_svv.build_native_cookie_prefs_xml(existing_xml, raw, now_ms=1700000000000)
            self.assertIn('name="other_key">keep_me<', new_xml)
            self.assertIn('name="__migrated_from_webview_v5__" value="true"', new_xml)
            self.assertEqual(rj_svv.read_cookie_from_native_xml(new_xml), "_|WARNING:-DO-NOT-SHARE-THIS")

            self.assertEqual(
                rj_svv.format_tab_name({"package": "vip.hfyphqvv", "label": "Delta 01", "username": "NeymonAcc"}),
                "NeymonAcc",
            )
            self.assertEqual(
                rj_svv.format_tab_name({"package": "vip.hfyphqvv", "label": "Delta 01", "username": ""}),
                "Delta 01 (Chưa log acc)",
            )

    def test_gofile_parse_wt_and_list_files(self) -> None:
        self.assertEqual(rj_svv.parse_gofile_id("https://gofile.io/d/AbCd12"), "AbCd12")
        self.assertEqual(rj_svv.parse_gofile_id("AbCd12"), "AbCd12")
        with self.assertRaises(ValueError):
            rj_svv.parse_gofile_id("https://example.com/d/AbCd12")

        wt = rj_svv.gofile_generate_wt("tok123", user_agent="UA", salt="salt", now_unix=14400 * 10)
        self.assertEqual(len(wt), 64)

        resp_acct = MagicMock()
        resp_acct.read.return_value = json.dumps({"status": "ok", "data": {"token": "guest_tok"}}).encode()
        resp_acct.__enter__ = MagicMock(return_value=resp_acct)
        resp_acct.__exit__ = MagicMock(return_value=False)

        resp_list = MagicMock()
        resp_list.read.return_value = json.dumps(
            {
                "status": "ok",
                "data": {
                    "children": {
                        "id10": {"id": "id10", "type": "file", "name": "Clone 10.apk", "size": 100, "link": "https://s/10"},
                        "id2": {"id": "id2", "type": "file", "name": "Clone 2.apk", "size": 100, "link": "https://s/2"},
                        "id1": {"id": "id1", "type": "file", "name": "Clone 1.apk", "size": 100, "link": "https://s/1"},
                        "dir": {"id": "dir", "type": "folder", "name": "sub"},
                    }
                },
            }
        ).encode()
        resp_list.__enter__ = MagicMock(return_value=resp_list)
        resp_list.__exit__ = MagicMock(return_value=False)

        with patch.object(rj_svv.urllib.request, "urlopen", side_effect=[resp_acct, resp_list]) as mock_open:
            tok, files = rj_svv.gofile_list_files("https://gofile.io/d/AbCd12", password="secret")

        self.assertEqual(tok, "guest_tok")
        self.assertEqual([f["name"] for f in files], ["Clone 1.apk", "Clone 2.apk", "Clone 10.apk"])
        second_req = mock_open.call_args_list[1][0][0]
        self.assertIn("password=", second_req.full_url)

    def test_delete_clone_files_and_uninstall_tabs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "config.json")
            clones_dir = rj_svv.get_clone_files_dir(cfg_path)
            os.makedirs(clones_dir, exist_ok=True)
            for name in ("Clone 10.apk", "Clone 1.apk", "Clone 2.apk"):
                with open(os.path.join(clones_dir, name), "wb") as f:
                    f.write(b"apk")

            listed = rj_svv.list_downloaded_clone_files(clones_dir)
            self.assertEqual(
                [os.path.basename(p) for p, _ in listed],
                ["Clone 1.apk", "Clone 2.apk", "Clone 10.apk"],
            )
            deleted, total = rj_svv.delete_selected_clone_files(listed, [0, 2])
            self.assertEqual((deleted, total), (2, 2))
            remaining = rj_svv.list_downloaded_clone_files(clones_dir)
            self.assertEqual([os.path.basename(p) for p, _ in remaining], ["Clone 2.apk"])

            ex = rj_svv.AndroidExecutor(mode="root")
            ex.force_stop = MagicMock(return_value=(True, ""))
            ex.run = MagicMock(return_value=MagicMock(returncode=0, stdout="Success", stderr=""))
            cfg = {
                "tabs": [
                    {"package": "vip.a1", "label": "C1", "username": "Acc1", "enabled": True},
                    {"package": "vip.a2", "label": "C2", "username": "Acc2", "enabled": True},
                ]
            }
            rj_svv.save_config(cfg, cfg_path)
            ok_cnt, tot = rj_svv.uninstall_selected_tabs(ex, cfg["tabs"], [0], cfg, cfg_path)
            self.assertEqual((ok_cnt, tot), (1, 1))
            self.assertEqual([t["package"] for t in cfg["tabs"]], ["vip.a2"])

    def test_prompt_input_strips_crlf_double_newline(self) -> None:
        with (
            patch.object(rj_svv.os, "name", "posix"),
            patch.object(rj_svv.sys.stdin, "isatty", return_value=True),
            patch.object(rj_svv.sys.stdin, "fileno", return_value=0),
            patch.object(rj_svv.os, "read", return_value=b"1\n\n"),
            patch.object(rj_svv, "_drain_crlf_remainder"),
        ):
            self.assertEqual(rj_svv.prompt_input("Pick: "), "1")

        link = b"https://www.roblox.com/share?code=ABC&type=Server\r\n"
        with (
            patch.object(rj_svv.os, "name", "posix"),
            patch.object(rj_svv.sys.stdin, "isatty", return_value=True),
            patch.object(rj_svv.sys.stdin, "fileno", return_value=0),
            patch.object(rj_svv.os, "read", return_value=link),
            patch.object(rj_svv, "_drain_crlf_remainder"),
        ):
            self.assertEqual(
                rj_svv.prompt_input("Paste: "),
                "https://www.roblox.com/share?code=ABC&type=Server",
            )

        with (
            patch.object(rj_svv.os, "name", "posix"),
            patch.object(rj_svv.sys.stdin, "isatty", return_value=True),
            patch.object(rj_svv.sys.stdin, "fileno", return_value=0),
            patch.object(rj_svv.os, "read", side_effect=[b"\n", b"\r\n", link]),
            patch.object(rj_svv, "_drain_crlf_remainder"),
        ):
            self.assertEqual(
                rj_svv.prompt_input("Paste: ", allow_empty=False),
                "https://www.roblox.com/share?code=ABC&type=Server",
            )


if __name__ == "__main__":
    unittest.main()
