"""
Portable core unit tests for AirDeck (runs on both Windows and Linux CI without ADB/display).
"""

from __future__ import annotations

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import adb_manager as am
import brand_icons


class TestSyntaxAndInvariants(unittest.TestCase):
    def test_all_python_sources_parse_cleanly(self) -> None:
        modules = [
            "app.py",
            "adb_manager.py",
            "brand_icons.py",
            "ui_icons.py",
            "win_drop.py",
            "win_security.py",
            "make_icon.py",
        ]
        for mod in modules:
            src = (ROOT / mod).read_text(encoding="utf-8")
            ast.parse(src, filename=mod)

    def test_default_config_has_v23_keys(self) -> None:
        self.assertIn("battery_alerts_enabled", am.DEFAULT_CONFIG)
        self.assertTrue(am.DEFAULT_CONFIG["battery_alerts_enabled"])
        self.assertEqual(am.DEFAULT_CONFIG["mode"], "virtual_screen_off")
        self.assertEqual(am.DEFAULT_CONFIG["quality"], "auto")

    def test_scrcpy_launch_invariants_without_clobbering_log(self) -> None:
        mgr = am.AdbScrcpyManager()
        mgr.scrcpy_path = "scrcpy.exe"
        mgr.write_scrcpy_log = False
        captured_cmds = []

        class DummyProc:
            stdout = []

            def poll(self):
                return 0

            def wait(self, timeout=None):
                return 0

        with (
            mock.patch(
                "subprocess.Popen",
                side_effect=lambda cmd, **kw: (captured_cmds.append(cmd), DummyProc())[1],
            ),
            mock.patch.object(mgr, "_prepare_stealth_brightness"),
        ):
            ok, _ = mgr.start_scrcpy("DEV1", mode="virtual_screen_off", power_off_on_close=True)
            self.assertTrue(ok)
        self.assertTrue(captured_cmds)
        self.assertIn("--hwdec=disabled", captured_cmds[0])
        self.assertNotIn("--power-off-on-close", captured_cmds[0])

    def test_make_icon_targets_airdeck_assets(self) -> None:
        src = (ROOT / "make_icon.py").read_text(encoding="utf-8")
        self.assertIn('"airdeck.png"', src)
        self.assertIn('"airdeck.ico"', src)
        self.assertNotIn('"kloning_hp.', src)


class TestNetworkAndDeviceLogic(unittest.TestCase):
    def test_cgnat_tailscale_detection(self) -> None:
        self.assertTrue(am.is_tailscale_serial("100.64.0.1:5555"))
        self.assertTrue(am.is_tailscale_serial("100.100.42.9:5555"))
        self.assertTrue(am.is_tailscale_serial("100.127.255.254:5555"))
        self.assertFalse(am.is_tailscale_serial("100.63.255.254:5555"))
        self.assertFalse(am.is_tailscale_serial("100.128.0.1:5555"))
        self.assertFalse(am.is_tailscale_serial("192.0.2.10:5555"))
        self.assertFalse(am.is_tailscale_serial("RF8N123456A"))

    def test_pick_initial_quality(self) -> None:
        self.assertEqual(am.pick_initial_quality("USB", None), "high")
        self.assertEqual(am.pick_initial_quality("Wi-Fi", None), "balanced")
        self.assertEqual(am.pick_initial_quality("Wi-Fi", 25), "balanced")
        self.assertEqual(am.pick_initial_quality("Wi-Fi", 120), "low")
        self.assertEqual(am.pick_initial_quality("Wi-Fi", 220), "ultralow")
        self.assertEqual(am.pick_initial_quality("Tailscale", None), "low")
        self.assertEqual(am.pick_initial_quality("Tailscale", 30), "balanced")
        self.assertEqual(am.pick_initial_quality("Tailscale", 180), "ultralow")

    def test_adaptive_quality_anti_ping_pong(self) -> None:
        self.assertEqual(am.evaluate_adaptive_quality("balanced", "Wi-Fi", 4, jitter_ms=1), "hold")
        self.assertEqual(am.evaluate_adaptive_quality("balanced", "Tailscale", 12, jitter_ms=2), "hold")
        self.assertEqual(am.evaluate_adaptive_quality("balanced", "USB", 0, jitter_ms=0), "up")
        self.assertEqual(
            am.evaluate_adaptive_quality("balanced", "Wi-Fi", None, icmp_ever_ok=False),
            "hold",
        )
        self.assertEqual(
            am.evaluate_adaptive_quality("balanced", "Wi-Fi", None, icmp_ever_ok=True),
            "down",
        )
        self.assertEqual(
            am.evaluate_adaptive_quality("balanced", "Wi-Fi", 15, lag_events=3),
            "down",
        )

    def test_group_devices_prefers_usb_over_wifi_and_tailscale(self) -> None:
        mgr = am.AdbScrcpyManager()
        raw = [
            am.DeviceInfo(serial="100.64.0.5:5555", state="device", model="Android Phone", connection_type="Tailscale", hw_id="HW1"),
            am.DeviceInfo(serial="192.0.2.50:5555", state="device", model="Android Phone", connection_type="Wi-Fi", hw_id="HW1"),
            am.DeviceInfo(serial="USB12345", state="device", model="Android Phone", connection_type="USB", hw_id="HW1"),
            am.DeviceInfo(serial="192.0.2.60:5555", state="device", model="Pixel 8", connection_type="Wi-Fi", hw_id="HW2"),
        ]
        grouped = mgr.group_devices(raw)
        self.assertEqual(len(grouped), 2)
        dev1 = next(d for d in grouped if d.hw_id == "HW1")
        self.assertEqual(dev1.serial, "USB12345")
        self.assertEqual(dev1.connection_type, "USB")
        self.assertEqual(dev1.available_transports, ("USB", "Wi-Fi", "Tailscale"))

    def test_tailscale_peer_discovery_respects_backend_state_and_online_filter(self) -> None:
        mgr = am.AdbScrcpyManager()
        stopped_json = json.dumps({"BackendState": "Stopped", "Peer": {}})
        mixed_json = json.dumps({
            "BackendState": "Running",
            "Peer": {
                "p1": {"OS": "android", "Online": False, "HostName": "OldPhone", "TailscaleIPs": ["100.64.0.2"]},
                "p2": {"OS": "android", "Online": True, "HostName": "LivePhone", "TailscaleIPs": ["100.64.0.3"]},
            },
        })
        with mock.patch.object(mgr, "_find_tailscale_exe", return_value="tailscale"):
            with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=stopped_json)):
                ok, peers, _ = mgr.find_tailscale_android_peers()
                self.assertFalse(ok)
                self.assertEqual(peers, [])
            with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=mixed_json)):
                ok_on, peers_on, _ = mgr.find_tailscale_android_peers(online_only=True)
                self.assertTrue(ok_on)
                self.assertEqual(peers_on, [("LivePhone", "100.64.0.3")])


class TestOtpAndNotificationParsing(unittest.TestCase):
    def test_extract_otp_code_valid_and_false_positives(self) -> None:
        self.assertEqual(am.extract_otp_code("Bank", "Kode OTP Anda adalah 482910. Berlaku 5 menit."), "482910")
        self.assertEqual(am.extract_otp_code("Auth", "Gunakan kode verifikasi 123-456 untuk login"), "123456")
        self.assertEqual(am.extract_otp_code("Security", "849201 is your security code"), "849201")
        self.assertIsNone(am.extract_otp_code("Promo", "Gunakan kode promo! Tagihan Rp 150000."))
        self.assertIsNone(am.extract_otp_code("Info", "Hubungi CS 081234567890 untuk bantuan."))
        self.assertIsNone(am.extract_otp_code("Pinjaman", "Limit pinjaman 500000 cair sekarang"))
        self.assertIsNone(am.extract_otp_code("Chat", "Selamat pagi, rapat jam 10."))

    def test_parse_multiline_notification_blocks_and_bigtext(self) -> None:
        mgr = am.AdbScrcpyManager()
        sample = (
            "NotificationRecord(0x1234 pkg=com.whatsapp user=UserHandle{0} id=1 tag=chat:99 key=0|com.whatsapp|1|chat:99|1000 flags=0x10)\n"
            "  android.title=SpannableStringBuilder (WhatsApp (OTP))\n"
            "  android.text=String (Pesan baru)\n"
            "  android.bigText=SpannableString (Info Keamanan Akun\n"
            "Jangan bagikan ke siapa pun.\n"
            "Kode login (rahasia): 771829)\n"
            "  android.subText=null\n"
        )
        items = mgr._parse_notification_blocks(sample)
        self.assertEqual(len(items), 1)
        uid, _app_name, title, text = items[0]
        self.assertIn("com.whatsapp", uid)
        self.assertEqual(title, "WhatsApp (OTP)")
        self.assertIn("771829", text)
        self.assertEqual(am.extract_otp_code(title, text), "771829")

    def test_dynamic_notification_round_robin_no_starvation(self) -> None:
        mgr = am.AdbScrcpyManager()
        list_out = "\n".join(f"0|com.whatsapp|{i}|null|1000" for i in range(1, 8))
        fetched_batches = []

        def fake_adb(args, timeout=6):
            if args[-1] == "list":
                return 0, list_out, ""
            fetched_batches.append(args[-1])
            return 0, "", ""

        with mock.patch.object(mgr, "_run_adb", side_effect=fake_adb):
            mgr.fetch_notifications("DEV1", hw_id="HW1")  # baseline seed
            fetched_batches.clear()
            mgr.fetch_notifications("DEV1", hw_id="HW1")  # poll A (items 1..5)
            mgr.fetch_notifications("DEV1", hw_id="HW1")  # poll B (rotates to include 6 & 7!)

        self.assertEqual(len(fetched_batches), 2)
        combined = "\n".join(fetched_batches)
        self.assertIn("0|com.whatsapp|6|", combined)
        self.assertIn("0|com.whatsapp|7|", combined)


class TestPathSafetyLockAndDisplayDetection(unittest.TestCase):
    def test_delete_phone_path_blocks_system_roots(self) -> None:
        mgr = am.AdbScrcpyManager()
        for dangerous in ("/", "/sdcard", "/sdcard/", "//sdcard", "/storage/emulated/0", "/sdcard/Android/.."):
            ok, msg = mgr.delete_phone_path("DEV1", dangerous)
            self.assertFalse(ok, f"Expected block for {dangerous}")
            self.assertTrue(bool(msg))

    def test_create_phone_dir_blocks_traversal(self) -> None:
        mgr = am.AdbScrcpyManager()
        ok, _ = mgr.create_phone_dir("DEV1", "/sdcard/Download/../evil")
        self.assertFalse(ok)
        ok2, _ = mgr.create_phone_dir("DEV1", "/")
        self.assertFalse(ok2)

    def test_push_blocks_drive_root_and_pull_sanitizes_dos_names(self) -> None:
        mgr = am.AdbScrcpyManager()
        ok_root, _ = mgr.push_file_to_phone("DEV1", "")
        self.assertFalse(ok_root)
        if sys.platform == "win32":
            ok_drv, _ = mgr.push_file_to_phone("DEV1", "C:\\")
            self.assertFalse(ok_drv)

        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "_NUL.txt").write_text("existing", encoding="utf-8")
            with mock.patch.object(mgr, "_run_adb", return_value=(0, "", "")):
                ok_p, _, saved = mgr.pull_file_from_phone("DEV1", "/sdcard/Download/NUL.txt", local_dir=td)
                self.assertTrue(ok_p)
                self.assertIsNotNone(saved)
                self.assertEqual(Path(saved).name, "_NUL (1).txt")

    def test_directory_symlink_classified_as_folder(self) -> None:
        mgr = am.AdbScrcpyManager()
        ls_out = (
            "lrwxrwxrwx 1 root root 21 2026-12-20 10:00 Documents -> /storage/emulated/0/Documents\n"
            "-rw-rw---- 1 root everybody 512 2026-12-20 10:01 cat.txt\n"
        )

        def fake_adb(args, timeout=10):
            if "ls -lt" in args[-1]:
                return 0, ls_out, ""
            if "[ -d " in args[-1]:
                return 0, "0\n", ""
            return 0, "", ""

        with mock.patch.object(mgr, "_run_adb", side_effect=fake_adb):
            ok, entries, _ = mgr.list_phone_dir_detailed("DEV1", "/sdcard")
            self.assertTrue(ok)
            self.assertEqual(entries[0][:2], ("Documents", True))
            self.assertEqual(entries[1][:2], ("cat.txt", False))

    def test_find_virtual_display_id_requires_running_scrcpy(self) -> None:
        mgr = am.AdbScrcpyManager()
        mgr.active_mode = "virtual_display"
        mgr.active_virtual_display_id = 4
        # When scrcpy is NOT running, stale ID must be cleared and None returned
        self.assertIsNone(mgr.find_virtual_display_id("DEV1"))
        self.assertIsNone(mgr.active_virtual_display_id)

        fake_dump = (
            'DisplayDeviceInfo{"Built-in Screen": displayId=0, width=720}\n'
            'LogicalDisplay mDisplayId=0\n'
            'DisplayDeviceInfo{"scrcpy": uniqueId="virtual:scrcpy", displayId=4, width=720}\n'
        )
        with (
            mock.patch.object(mgr, "is_scrcpy_running", return_value=True),
            mock.patch.object(mgr, "_run_adb", return_value=(0, fake_dump, "")),
        ):
            self.assertEqual(mgr.find_virtual_display_id("DEV1"), 4)

    def test_stealth_brightness_force_dim_has_no_unquoted_case_alternation(self) -> None:
        mgr = am.AdbScrcpyManager()
        cmds = []
        with mock.patch.object(
            mgr,
            "_run_adb",
            side_effect=lambda args, timeout=4: (cmds.append(args[-1]), (0, "INVALID|128|null", ""))[1],
        ):
            mgr._prepare_stealth_brightness("DEV1", force_dim=True, hw_id="HW1")
        self.assertTrue(cmds)
        self.assertNotIn("[0-9]*|0", cmds[0])
        self.assertIn('case "$m" in 0|1)', cmds[0])
        self.assertNotIn("HW1", mgr._saved_brightness)

    def test_inline_lock_detection_and_percent_s_password_escape(self) -> None:
        mgr = am.AdbScrcpyManager()
        inline_dump = "  KeyguardServiceDelegate: showing=true occluded=false\n"
        with mock.patch.object(mgr, "_run_adb", return_value=(0, inline_dump, "")):
            self.assertTrue(mgr.is_device_locked("DEV1"))

        sent = []
        with (
            mock.patch.object(mgr, "is_device_locked", return_value=True),
            mock.patch.object(mgr, "get_screen_size", return_value=(720, 1600)),
            mock.patch.object(mgr, "_run_adb", side_effect=lambda args, timeout=10: (sent.append(args[-1]), (0, "", ""))[1]),
        ):
            ok, _ = mgr.unlock_with_pin("DEV1", "ab%scd")
            self.assertTrue(ok)
        self.assertIn("input text 'ab'; input text '%'; input text 's'; input text 'cd'", sent[0])


class TestBrandIconsAndUiIcons(unittest.TestCase):
    def test_brand_detection_word_boundaries(self) -> None:
        self.assertEqual(brand_icons.detect_brand_key(brand="Samsung", model="SM-S918B"), "samsung")
        self.assertEqual(brand_icons.detect_brand_key(brand="ASUS", model="ROG Phone 8"), "rog")
        self.assertEqual(brand_icons.detect_brand_key(brand="Generic", model="Program Phone"), "android")
        self.assertEqual(brand_icons.detect_brand_key(brand="Generic", model="Satellite X1"), "android")

    def test_ui_icons_render_without_tk_window(self) -> None:
        try:
            import ui_icons
        except Exception as exc:
            self.skipTest(f"ui_icons unavailable in headless env: {exc}")
        for name in ("play", "stop", "wifi", "usb", "globe", "bell", "folder", "rotate", "moon"):
            img = ui_icons._draw_icon(name, "#FFFFFF", size=16)
            self.assertEqual(img.size, (64, 64))
            self.assertIsNotNone(img.getbbox(), f"Icon {name} rendered empty")


@unittest.skipUnless(sys.platform == "win32", "Windows-only security tests")
class TestWindowsSecurity(unittest.TestCase):
    def test_dpapi_roundtrip(self) -> None:
        import win_security

        secret = "123456"
        blob = win_security.encrypt_secret(secret)
        self.assertTrue(blob)
        self.assertNotIn(secret, blob)
        self.assertTrue(win_security.verify_pin_match(secret, blob))
        self.assertFalse(win_security.verify_pin_match("000000", blob))


if __name__ == "__main__":
    unittest.main()
