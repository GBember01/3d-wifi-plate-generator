"""Validation tests for all 6 Wi-Fi security modes, QR capacity, and NFC tag limits."""

from __future__ import annotations

import unittest

from wifi_plate.wifi_spec import (
    NFCTagSpec,
    SecurityMode,
    WifiConfig,
    WifiValidationError,
    build_wifi_qr_payload,
    validate_wifi_config,
)


class WifiSpecValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ntag215 = NFCTagSpec.from_preset("ntag215")
        self.ntag213 = NFCTagSpec.from_preset("ntag213")

    def test_all_six_modes_valid(self) -> None:
        cases = [
            (SecurityMode.WPA2, "HomeNet-2G", "Passw0rd!#", "T:WPA"),
            (SecurityMode.WPA3, "LabCore-6G", "Café!9#xQ~2", "T:SAE"),
            (SecurityMode.WPA2_WPA3, "CobaltMesh-5G", "k7!vR#9;pQ~2&mX:4$", "T:WPA"),
            (SecurityMode.OPEN, "PublicWifi", None, "T:nopass"),
            (SecurityMode.OWE, "Guest-OWE", None, "T:nopass"),
            (SecurityMode.OWE_TRANSITION, "LobbyGuest", None, "T:nopass"),
        ]
        for mode, ssid, pw, expected_token in cases:
            report = validate_wifi_config(
                WifiConfig(ssid=ssid, security=mode, password=pw),
                self.ntag215,
            )
            self.assertIn(expected_token, report.qr_payload)
            self.assertLessEqual(report.nfc_wsc_bytes, self.ntag215.user_memory_bytes)
            self.assertGreaterEqual(report.qr_module_size_mm, 1.20)

    def test_special_char_escaping(self) -> None:
        cfg = WifiConfig(
            ssid='My;Net:1,2\\3"4',
            security=SecurityMode.WPA2_WPA3,
            password='a;b:c,d\\e"f!9',
        )
        payload = build_wifi_qr_payload(cfg)
        self.assertEqual(
            payload,
            'WIFI:T:WPA;S:My\\;Net\\:1\\,2\\\\3\\"4;P:a\\;b\\:c\\,d\\\\e\\"f!9;;',
        )

    def test_ssid_limits(self) -> None:
        with self.assertRaises(WifiValidationError):
            validate_wifi_config(
                WifiConfig(ssid="", security=SecurityMode.OPEN), self.ntag215
            )
        # 32 bytes passes
        validate_wifi_config(
            WifiConfig(ssid="A" * 32, security=SecurityMode.OPEN), self.ntag215
        )
        # 33 bytes fails
        with self.assertRaises(WifiValidationError):
            validate_wifi_config(
                WifiConfig(ssid="A" * 33, security=SecurityMode.OPEN), self.ntag215
            )
        # Multi-byte UTF-8 exceeding 32 bytes fails even if len(str) < 32
        with self.assertRaises(WifiValidationError):
            validate_wifi_config(
                WifiConfig(ssid="é" * 17, security=SecurityMode.OPEN), self.ntag215
            )

    def test_password_rules_per_mode(self) -> None:
        # Open / OWE / OWE-Transition reject passwords
        for mode in (SecurityMode.OPEN, SecurityMode.OWE, SecurityMode.OWE_TRANSITION):
            with self.assertRaises(WifiValidationError):
                validate_wifi_config(
                    WifiConfig(ssid="OpenNet", security=mode, password="secret123"),
                    self.ntag215,
                )

        # WPA2 / WPA2-WPA3 require 8-63 ASCII or 64 hex
        for mode in (SecurityMode.WPA2, SecurityMode.WPA2_WPA3):
            with self.assertRaises(WifiValidationError):
                validate_wifi_config(
                    WifiConfig(ssid="Net", security=mode, password="short"),
                    self.ntag215,
                )
            with self.assertRaises(WifiValidationError):
                validate_wifi_config(
                    WifiConfig(ssid="Net", security=mode, password="café12345"),
                    self.ntag215,
                )
            # 64-char raw hex PSK passes
            validate_wifi_config(
                WifiConfig(ssid="Net", security=mode, password="a" * 64),
                self.ntag215,
            )
            # 64-char non-hex fails
            with self.assertRaises(WifiValidationError):
                validate_wifi_config(
                    WifiConfig(ssid="Net", security=mode, password="g" * 64),
                    self.ntag215,
                )

        # OWE-transition rejects hidden flag
        with self.assertRaises(WifiValidationError):
            validate_wifi_config(
                WifiConfig(ssid="Lobby", security=SecurityMode.OWE_TRANSITION, hidden=True),
                self.ntag215,
            )

    def test_combined_qr_capacity_limit(self) -> None:
        # Pinning max_qr_version=4 (62 bytes at EC-M) rejects 60-char password
        with self.assertRaises(WifiValidationError):
            validate_wifi_config(
                WifiConfig(
                    ssid="CobaltMesh-5G",
                    security=SecurityMode.WPA2_WPA3,
                    password="X" * 60,
                    error_correction="M",
                ),
                self.ntag215,
                max_qr_version=4,
            )
        # Same credentials pass when allowing auto QR scaling (Version 5/6)
        rep = validate_wifi_config(
            WifiConfig(
                ssid="CobaltMesh-5G",
                security=SecurityMode.WPA2_WPA3,
                password="X" * 60,
                error_correction="M",
            ),
            self.ntag215,
        )
        self.assertGreaterEqual(rep.qr_version, 5)
        self.assertGreaterEqual(rep.qr_module_size_mm, 1.20)

    def test_combined_nfc_tag_memory_limit(self) -> None:
        # 32-byte SSID + 63-byte password -> WSC NDEF = 162 bytes -> exceeds NTAG213 (144 B)
        cfg = WifiConfig(
            ssid="S" * 32,
            security=SecurityMode.WPA2_WPA3,
            password="P" * 63,
            error_correction="L",
        )
        with self.assertRaises(WifiValidationError):
            validate_wifi_config(cfg, self.ntag213)
        # Same combo easily fits on NTAG215 (504 B)
        rep = validate_wifi_config(cfg, self.ntag215)
        self.assertLessEqual(rep.nfc_wsc_bytes, 504)


if __name__ == "__main__":
    unittest.main()
