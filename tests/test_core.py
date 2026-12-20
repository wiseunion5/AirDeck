"""
Portable core unit tests for AirDeck (runs on both Windows and Linux CI without ADB/display).
"""

from __future__ import annotations

import ast
import sys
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

    def test_scrcpy_launch_invariants(self) -> None:
        mgr = am.AdbScrcpyManager()
        mgr.scrcpy_path = "scrcpy.exe"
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
        # Wi-Fi/Tailscale must stay capped at balanced (no ping-pong to high)
        self.assertEqual(am.evaluate_adaptive_quality("balanced", "Wi-Fi", 4, jitter_ms=1), "hold")
        self.assertEqual(am.evaluate_adaptive_quality("balanced", "Tailscale", 12, jitter_ms=2), "hold")
        # USB upgrades to high
        self.assertEqual(am.evaluate_adaptive_quality("balanced", "USB", 0, jitter_ms=0), "up")
        # ICMP blocked networks never trigger false downgrade
        self.assertEqual(
            am.evaluate_adaptive_quality("balanced", "Wi-Fi", None, icmp_ever_ok=False),
            "hold",
        )
        # Real packet loss on ICMP-reachable host downgrades
        self.assertEqual(
            am.evaluate_adaptive_quality("balanced", "Wi-Fi", None, icmp_ever_ok=True),
            "down",
        )
        # Real stream frame drop downgrades immediately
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


class TestOtpAndNotificationParsing(unittest.TestCase):
    def test_extract_otp_code_valid_and_false_positives(self) -> None:
        self.assertEqual(am.extract_otp_code("Bank", "Kode OTP Anda adalah 482910. Berlaku 5 menit."), "482910")
        self.assertEqual(am.extract_otp_code("Auth", "Gunakan kode verifikasi 123-456 untuk login"), "123456")
        self.assertEqual(am.extract_otp_code("Security", "849201 is your security code"), "849201")
        # Must NOT extract across sentence boundaries or pick prices/phone numbers
        self.assertIsNone(am.extract_otp_code("Promo", "Gunakan kode promo! Tagihan Rp 150000."))
        self.assertIsNone(am.extract_otp_code("Info", "Hubungi CS 081234567890 untuk bantuan."))
        self.assertIsNone(am.extract_otp_code("Pinjaman", "Limit pinjaman 500000 cair sekarang"))
        self.assertIsNone(am.extract_otp_code("Chat", "Selamat pagi, rapat jam 10."))

    def test_parse_notification_blocks(self) -> None:
        mgr = am.AdbScrcpyManager()
        sample = (
            "NotificationRecord(0x1234 pkg=com.whatsapp user=UserHandle{0} id=1 tag=chat:99 key=0|com.whatsapp|1|chat:99|1000 flags=0x10)\n"
            "  android.title=SpannableStringBuilder (WhatsApp (OTP))\n"
            "  android.text=SpannableString (Halo, kode login (rahasia): 771829)\n"
        )
        items = mgr._parse_notification_blocks(sample)
        self.assertEqual(len(items), 1)
        uid, app_name, title, text = items[0]
        self.assertIn("com.whatsapp", uid)
        self.assertEqual(title, "WhatsApp (OTP)")
        self.assertEqual(am.extract_otp_code(title, text), "771829")


class TestPathSafetyAndDisplayDetection(unittest.TestCase):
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

    def test_find_virtual_display_id_matches_scrcpy_only(self) -> None:
        mgr = am.AdbScrcpyManager()
        mgr.active_mode = "virtual_display"
        mgr.active_virtual_display_id = None
        fake_dump = (
            'DisplayDeviceInfo{"Built-in Screen": displayId=0, width=720}\n'
            'LogicalDisplay mDisplayId=0\n'
            'DisplayDeviceInfo{"scrcpy": uniqueId="virtual:scrcpy", displayId=4, width=720}\n'
        )
        with mock.patch.object(mgr, "_run_adb", return_value=(0, fake_dump, "")):
            self.assertEqual(mgr.find_virtual_display_id("DEV1"), 4)


class TestBrandIconsAndUiIcons(unittest.TestCase):
    def test_brand_detection_word_boundaries(self) -> None:
        self.assertEqual(brand_icons.detect_brand_key(brand="Samsung", model="SM-S918B"), "samsung")
        self.assertEqual(brand_icons.detect_brand_key(brand="ASUS", model="ROG Phone 8"), "rog")
        # Word-boundary guard: 'Program' / 'Satellite' must not match 'rog' or 'itel'
        self.assertEqual(brand_icons.detect_brand_key(brand="Generic", model="Program Phone"), "android")
        self.assertEqual(brand_icons.detect_brand_key(brand="Generic", model="Satellite X1"), "android")

    def test_ui_icons_render_without_tk_window(self) -> None:
        try:
            import ui_icons
        except Exception as exc:
            self.skipTest(f"ui_icons unavailable in headless env: {exc}")
        for name in ("play", "stop", "wifi", "usb", "globe", "bell", "folder", "rotate", "moon"):
            img = ui_icons._draw_icon(name, "#FFFFFF", size=16)
            # 4x supersampled for crisp HiDPI downscaling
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
