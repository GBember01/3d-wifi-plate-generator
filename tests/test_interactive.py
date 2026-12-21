"""Tests for interactive mode and secure password handling."""

from __future__ import annotations

import io
from pathlib import Path
import unittest
from unittest.mock import patch

from wifi_plate.cli import main as cli_main
from wifi_plate.i18n import Language, get_plate_strings
from wifi_plate.interactive import run_interactive
from wifi_plate.wifi_spec import SecurityMode, WifiValidationError


class InteractiveModeTests(unittest.TestCase):
    def test_quick_wpa2_wpa3_defaults_flow(self) -> None:
        inputs = iter([
            "CobaltMesh-5G",  # SSID
            "",               # Security default (1 = wpa2-wpa3)
            "",               # Hidden? default N
            "",               # Language default (1 = en)
            "",               # Embedded NFC cavity? default Y
            "",               # Customize advanced? default N
            "c",              # Check only
        ])
        secrets = iter([
            "k7!vR#9;pQ~2&mX:4$",
            "k7!vR#9;pQ~2&mX:4$",
        ])
        session = run_interactive(
            input_fn=lambda _: next(inputs),
            secret_fn=lambda _: next(secrets),
        )
        self.assertEqual(session.wifi.ssid, "CobaltMesh-5G")
        self.assertIs(session.wifi.security, SecurityMode.WPA2_WPA3)
        self.assertEqual(session.wifi.password, "k7!vR#9;pQ~2&mX:4$")
        self.assertFalse(session.wifi.hidden)
        self.assertIs(session.plate.language, Language.EN)
        self.assertTrue(session.plate.embed_cavity)
        self.assertTrue(session.check_only)
        self.assertEqual(session.tag.name, "NTAG215")

    def test_owe_skips_password_and_owe_transition_skips_hidden(self) -> None:
        inputs = iter([
            "LobbyGuest",  # SSID
            "5",           # owe-transition
            "2",           # pt-br
            "",            # Embedded NFC cavity? default Y
            "",            # Customize advanced? default N
            "",            # Proceed default Build
        ])
        session = run_interactive(
            input_fn=lambda _: next(inputs),
            secret_fn=lambda _: self.fail("Should not prompt for password on OWE Transition"),
        )
        self.assertIs(session.wifi.security, SecurityMode.OWE_TRANSITION)
        self.assertIsNone(session.wifi.password)
        self.assertFalse(session.wifi.hidden)
        self.assertIs(session.plate.language, Language.PT_BR)
        self.assertTrue(session.plate.embed_cavity)
        self.assertFalse(session.check_only)

    def test_no_cavity_skips_all_tag_questions(self) -> None:
        prompts_seen: list[str] = []
        inputs = iter([
            "PlainQRNet",  # SSID
            "6",           # open
            "",            # Hidden? default N
            "",            # Language default en
            "n",           # Include embedded NFC cavity? NO
            "y",           # Customize advanced options? YES
            "L",           # QR error correction
            "auto",        # Max QR version
            "0.20",        # Layer height
            "84",          # Plate width
            "",            # Output dir default
            "",            # Filename default
            "n",           # STEP = no
            "n",           # Preview = no
            "c",           # Check only
        ])

        def recording_input(prompt: str) -> str:
            prompts_seen.append(prompt)
            return next(inputs)

        session = run_interactive(
            input_fn=recording_input,
            secret_fn=lambda _: self.fail("Open network should not ask for password"),
        )
        self.assertFalse(session.plate.embed_cavity)
        self.assertIsNone(session.report.tag)
        self.assertIsNone(session.report.nfc_wsc_bytes)
        # Ensure none of the tag-adjacent questions were asked in advanced mode
        joined = "\n".join(prompts_seen).lower()
        self.assertNotIn("tag chip", joined)
        self.assertNotIn("tag diameter", joined)
        self.assertNotIn("tag thickness", joined)
        self.assertNotIn("dual ndef", joined)

    def test_validation_retry_on_bad_ssid_and_password_mismatch(self) -> None:
        inputs = iter([
            "",              # Empty SSID -> rejected
            "A" * 33,        # Too long SSID -> rejected
            "ValidNet",      # Valid SSID
            "3",             # wpa2
            "y",             # Hidden = yes
            "pt-br",         # Language by name
            "y",             # Embedded NFC cavity = yes (main flow)
            "y",             # Customize advanced = yes
            "2",             # NTAG213
            "25",            # diameter
            "0.3",           # thickness
            "n",             # dual ndef
            "L",             # EC-L
            "4",             # max QR version 4
            "0.20",          # layer height
            "84",            # plate width
            "custom_out",    # out dir
            "my_plate",      # basename
            "n",             # no step
            "y",             # preview
            "b",             # build
        ])
        secrets = iter([
            "short",          # Too short for WPA2 -> rejected
            "GoodPass!99",    # First entry
            "WrongConfirm",   # Mismatch -> retry
            "GoodPass!99",    # Valid entry
            "GoodPass!99",    # Valid confirm
        ])
        session = run_interactive(
            input_fn=lambda _: next(inputs),
            secret_fn=lambda _: next(secrets),
        )
        self.assertEqual(session.wifi.ssid, "ValidNet")
        self.assertIs(session.wifi.security, SecurityMode.WPA2)
        self.assertEqual(session.wifi.password, "GoodPass!99")
        self.assertTrue(session.wifi.hidden)
        self.assertIs(session.plate.language, Language.PT_BR)
        self.assertEqual(session.tag.name, "NTAG213")
        self.assertEqual(session.wifi.error_correction, "L")
        self.assertEqual(session.plate.max_qr_version, 4)
        self.assertEqual(session.out_dir, Path("custom_out"))
        self.assertEqual(session.basename, "my_plate")
        self.assertFalse(session.export_step)
        self.assertTrue(session.preview)

    def test_language_parsing_and_strings(self) -> None:
        self.assertIs(Language.parse("en"), Language.EN)
        self.assertIs(Language.parse("PT_BR"), Language.PT_BR)
        self.assertIs(Language.parse("portugues"), Language.PT_BR)
        self.assertEqual(get_plate_strings(Language.EN).password_label, "PASSWORD")
        self.assertEqual(get_plate_strings(Language.EN).nfc_hint, "TAP NFC")
        self.assertEqual(get_plate_strings(Language.PT_BR).password_label, "SENHA")
        self.assertEqual(get_plate_strings(Language.PT_BR).nfc_hint, "APROXIME")
        with self.assertRaises(WifiValidationError):
            Language.parse("klingon")

    def test_cli_password_stdin_redacts_output(self) -> None:
        buf = io.StringIO()
        with (
            patch("sys.stdin", io.StringIO("s3cr3t!P@ss;9\n")),
            patch("sys.stdout", buf),
        ):
            rc = cli_main([
                "--ssid", "SafeNet",
                "--security", "wpa2-wpa3",
                "--password-stdin",
                "--check-only",
            ])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertNotIn("s3cr3t!P@ss;9", out)
        self.assertIn("Password      : <hidden>", out)
        self.assertIn("Validation PASSED.", out)


if __name__ == "__main__":
    unittest.main()
