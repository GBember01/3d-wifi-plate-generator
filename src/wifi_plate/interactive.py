"""Interactive guided wizard for wifi-plate (keeps SSIDs & passwords out of shell history)."""

from __future__ import annotations

from dataclasses import dataclass
import getpass
from pathlib import Path
from typing import Callable

from .i18n import Language
from .plate_builder import PlateConfig
from .wifi_spec import (
    NFCTagSpec,
    SecurityMode,
    ValidationReport,
    WifiConfig,
    WifiValidationError,
    validate_password,
    validate_ssid,
    validate_wifi_config,
)

InputFn = Callable[[str], str]
SecretFn = Callable[[str], str]

_SECURITY_MENU: list[tuple[SecurityMode, str]] = [
    (SecurityMode.WPA2_WPA3, "WPA2/WPA3 Transition Mode (recommended)"),
    (SecurityMode.WPA3, "WPA3-Personal (SAE)"),
    (SecurityMode.WPA2, "WPA2-Personal (PSK)"),
    (SecurityMode.OWE, "Enhanced Open (OWE, no password)"),
    (SecurityMode.OWE_TRANSITION, "OWE Transition Mode (no password)"),
    (SecurityMode.OPEN, "Plain Open (no password)"),
]

_TAG_MENU: list[tuple[str, str]] = [
    ("ntag215", "NTAG215 — 504 bytes user memory (default)"),
    ("ntag213", "NTAG213 — 144 bytes user memory"),
    ("ntag216", "NTAG216 — 888 bytes user memory"),
]

_LANG_MENU: list[tuple[Language, str]] = [
    (Language.EN, "English (WI-FI / PASSWORD / TAP NFC)"),
    (Language.PT_BR, "Português (Brasil) (WI-FI / SENHA / APROXIME)"),
]


@dataclass(frozen=True)
class InteractiveSession:
    wifi: WifiConfig
    tag: NFCTagSpec
    plate: PlateConfig
    out_dir: Path
    basename: str | None
    export_step: bool
    preview: bool
    require_dual_ndef: bool
    check_only: bool
    report: ValidationReport


def _prompt_yes_no(prompt: str, default: bool, input_fn: InputFn) -> bool:
    hint = "Y/n" if default else "y/N"
    while True:
        raw = input_fn(f"{prompt} [{hint}]: ").strip().lower()
        if not raw:
            return default
        if raw in ("y", "yes"):
            return True
        if raw in ("n", "no"):
            return False
        print("  Please answer 'y' or 'n'.")


def _prompt_float(
    prompt: str, default: float, min_val: float, max_val: float, input_fn: InputFn
) -> float:
    while True:
        raw = input_fn(f"{prompt} (default: {default:g}): ").strip()
        if not raw:
            return default
        try:
            val = float(raw)
        except ValueError:
            print("  Please enter a valid number.")
            continue
        if not (min_val <= val <= max_val):
            print(f"  Value must be between {min_val:g} and {max_val:g}.")
            continue
        return val


def _prompt_int_optional(
    prompt: str, default: int | None, min_val: int, max_val: int, input_fn: InputFn
) -> int | None:
    default_label = "auto" if default is None else str(default)
    while True:
        raw = input_fn(f"{prompt} (default: {default_label}): ").strip().lower()
        if not raw:
            return default
        if raw in ("auto", "none"):
            return None
        try:
            val = int(raw)
        except ValueError:
            print(f"  Please enter an integer between {min_val} and {max_val}, or 'auto'.")
            continue
        if not (min_val <= val <= max_val):
            print(f"  Value must be between {min_val} and {max_val}.")
            continue
        return val


def prompt_password_secure(
    security: SecurityMode,
    secret_fn: SecretFn = getpass.getpass,
    confirm: bool = True,
) -> str:
    """Prompt securely (no echo) for a Wi-Fi password and validate it against `security`."""
    while True:
        pw = secret_fn("  Password (hidden input): ")
        try:
            warnings = validate_password(pw, security)
        except WifiValidationError as exc:
            print(f"  Error: {exc}")
            continue
        for w in warnings:
            print(f"  Warning: {w}")
        if confirm:
            pw2 = secret_fn("  Confirm password: ")
            if pw != pw2:
                print("  Passwords did not match. Please try again.")
                continue
        return pw


def _prompt_ssid(default: str | None, input_fn: InputFn) -> str:
    suffix = f" (default: {default})" if default else ""
    while True:
        raw = input_fn(f"  SSID (1-32 UTF-8 bytes){suffix}: ")
        ssid = raw if raw != "" else (default or "")
        try:
            validate_ssid(ssid)
        except WifiValidationError as exc:
            print(f"  Error: {exc}")
            continue
        return ssid


def _prompt_security(default: SecurityMode, input_fn: InputFn) -> SecurityMode:
    default_idx = next(
        (i + 1 for i, (m, _) in enumerate(_SECURITY_MENU) if m is default), 1
    )
    for idx, (mode, desc) in enumerate(_SECURITY_MENU, start=1):
        marker = "*" if idx == default_idx else " "
        print(f"  {marker}[{idx}] {mode.value:<15} {desc}")
    while True:
        raw = input_fn(f"  Select [1-{len(_SECURITY_MENU)}] (default: {default_idx}): ").strip()
        if not raw:
            return _SECURITY_MENU[default_idx - 1][0]
        if raw.isdigit():
            choice = int(raw)
            if 1 <= choice <= len(_SECURITY_MENU):
                return _SECURITY_MENU[choice - 1][0]
        try:
            return SecurityMode.parse(raw)
        except WifiValidationError:
            print(f"  Enter a number 1-{len(_SECURITY_MENU)} or a valid mode name.")


def _prompt_tag_preset(default: str, input_fn: InputFn) -> str:
    default_idx = next(
        (i + 1 for i, (k, _) in enumerate(_TAG_MENU) if k == default.lower()), 1
    )
    for idx, (_, desc) in enumerate(_TAG_MENU, start=1):
        print(f"    [{idx}] {desc}")
    while True:
        raw = input_fn(f"  Tag chip [1-{len(_TAG_MENU)}] (default: {default_idx}): ").strip().lower()
        if not raw:
            return _TAG_MENU[default_idx - 1][0]
        if raw.isdigit() and 1 <= int(raw) <= len(_TAG_MENU):
            return _TAG_MENU[int(raw) - 1][0]
        if raw in ("ntag213", "ntag215", "ntag216"):
            return raw
        print(f"  Enter 1-{len(_TAG_MENU)} or ntag213/ntag215/ntag216.")


def _prompt_language(default: Language, input_fn: InputFn) -> Language:
    default_idx = next(
        (i + 1 for i, (lang, _) in enumerate(_LANG_MENU) if lang is default), 1
    )
    for idx, (lang, desc) in enumerate(_LANG_MENU, start=1):
        marker = "*" if idx == default_idx else " "
        print(f"  {marker}[{idx}] {lang.value:<7} {desc}")
    while True:
        raw = input_fn(f"  Plaque language [1-{len(_LANG_MENU)}] (default: {default_idx}): ").strip()
        if not raw:
            return _LANG_MENU[default_idx - 1][0]
        if raw.isdigit() and 1 <= int(raw) <= len(_LANG_MENU):
            return _LANG_MENU[int(raw) - 1][0]
        try:
            return Language.parse(raw)
        except WifiValidationError:
            print(f"  Enter 1-{len(_LANG_MENU)}, 'en', or 'pt-br'.")


def _prompt_ec(default: str, input_fn: InputFn) -> str:
    while True:
        raw = input_fn(f"  QR error correction [L/M/Q/H] (default: {default}): ").strip().upper()
        if not raw:
            return default
        if raw in ("L", "M", "Q", "H"):
            return raw
        print("  Choose L (7%), M (15%), Q (25%), or H (30%).")


def run_interactive(
    *,
    default_ssid: str | None = None,
    default_security: SecurityMode = SecurityMode.WPA2_WPA3,
    default_hidden: bool = False,
    default_language: Language = Language.EN,
    default_ec: str = "M",
    default_tag_preset: str = "ntag215",
    default_tag_diameter: float = 25.0,
    default_tag_thickness: float = 0.30,
    default_embed_cavity: bool = True,
    default_layer_height: float = 0.20,
    default_plate_width: float = 84.0,
    default_min_module: float = 1.20,
    default_max_qr_version: int | None = None,
    default_label_font: str | None = None,
    default_mono_font: str | None = None,
    default_out_dir: Path = Path("out"),
    default_basename: str | None = None,
    default_export_step: bool = True,
    default_preview: bool = False,
    default_require_dual_ndef: bool = False,
    report_printer: Callable[[ValidationReport, bool], None] | None = None,
    input_fn: InputFn = input,
    secret_fn: SecretFn = getpass.getpass,
) -> InteractiveSession:
    """Run the interactive configuration & validation wizard."""
    print("============================================================")
    print("  Wi-Fi QR + Embedded NFC Plaque Generator (Interactive)")
    print("  Credentials stay out of shell history and process args.")
    print("============================================================")

    ssid_hint = default_ssid
    security_hint = default_security
    hidden_hint = default_hidden
    language = default_language
    ec = default_ec.upper()
    tag_preset = default_tag_preset.lower()
    tag_diameter = default_tag_diameter
    tag_thickness = default_tag_thickness
    embed_cavity = default_embed_cavity
    layer_height = default_layer_height
    plate_width = default_plate_width
    min_module = default_min_module
    max_qr_version = default_max_qr_version
    out_dir = default_out_dir
    basename = default_basename
    export_step = default_export_step
    preview = default_preview
    require_dual_ndef = default_require_dual_ndef

    while True:
        print("\n1. Wi-Fi Network")
        ssid = _prompt_ssid(ssid_hint, input_fn)
        ssid_hint = ssid

        print("\n2. Security Mode")
        security = _prompt_security(security_hint, input_fn)
        security_hint = security

        password: str | None = None
        if security.requires_password:
            password = prompt_password_secure(security, secret_fn=secret_fn, confirm=True)
        else:
            print(f"  Mode '{security.value}' uses no password.")

        if security is SecurityMode.OWE_TRANSITION:
            hidden = False
            print("  Hidden SSID: disabled (OWE Transition Mode requires broadcast SSID).")
        else:
            hidden = _prompt_yes_no("  Hidden SSID?", default=hidden_hint, input_fn=input_fn)
            hidden_hint = hidden

        print("\n3. Plaque Language")
        language = _prompt_language(language, input_fn)

        print("\n4. Embedded NFC Tag")
        embed_cavity = _prompt_yes_no(
            "  Include embedded NFC tag cavity (and NFC badge)?",
            default=embed_cavity,
            input_fn=input_fn,
        )

        print("\n5. Advanced & Output Options")
        cavity_summary = (
            f"{tag_preset.upper()} Ø{tag_diameter:g}mm×{tag_thickness:g}mm"
            if embed_cavity
            else "No NFC cavity"
        )
        formats_summary = "STL+3MF+STEP" if export_step else "STL+3MF"
        if preview:
            formats_summary += "+PNG"
        print(
            f"  Current: Lang={language.value} | {cavity_summary} | {layer_height:g}mm layers | "
            f"EC-{ec} | {formats_summary} -> {out_dir}/"
        )
        adv_prompt = (
            "  Customize advanced tag, plate, or output options?"
            if embed_cavity
            else "  Customize advanced plate or output options?"
        )
        if _prompt_yes_no(adv_prompt, default=False, input_fn=input_fn):
            if embed_cavity:
                tag_preset = _prompt_tag_preset(tag_preset, input_fn)
                tag_diameter = _prompt_float(
                    "  Round tag diameter (mm)", tag_diameter, 5.0, 60.0, input_fn
                )
                tag_thickness = _prompt_float(
                    "  Estimated tag thickness incl. chip bump (mm)",
                    tag_thickness,
                    0.05,
                    1.50,
                    input_fn,
                )
                require_dual_ndef = _prompt_yes_no(
                    "  Require dual NDEF (WSC + WIFI: text) fit on tag?",
                    default=require_dual_ndef,
                    input_fn=input_fn,
                )
            ec = _prompt_ec(ec, input_fn)
            max_qr_version = _prompt_int_optional(
                "  Max QR version [1-10 or auto]", max_qr_version, 1, 10, input_fn
            )
            layer_height = _prompt_float(
                "  FDM layer height (mm)", layer_height, 0.08, 0.40, input_fn
            )
            plate_width = _prompt_float(
                "  Plate width (mm)", plate_width, 60.0, 200.0, input_fn
            )
            raw_dir = input_fn(f"  Output directory (default: {out_dir}): ").strip()
            if raw_dir:
                out_dir = Path(raw_dir)
            raw_name = input_fn(
                f"  Output filename base (default: {basename or 'auto from SSID'}): "
            ).strip()
            if raw_name:
                basename = raw_name
            export_step = _prompt_yes_no(
                "  Export editable STEP file?", default=export_step, input_fn=input_fn
            )
            preview = _prompt_yes_no(
                "  Render OpenSCAD PNG previews?", default=preview, input_fn=input_fn
            )

        wifi = WifiConfig(
            ssid=ssid,
            security=security,
            password=password,
            hidden=hidden,
            error_correction=ec,
        )
        tag = NFCTagSpec.from_preset(
            tag_preset,
            diameter_mm=tag_diameter,
            thickness_mm=tag_thickness,
        )
        plate = PlateConfig(
            plate_width_mm=plate_width,
            layer_height_mm=layer_height,
            embed_cavity=embed_cavity,
            min_qr_module_mm=min_module,
            max_qr_version=max_qr_version,
            language=language,
            label_font_path=default_label_font,
            mono_font_path=default_mono_font,
        )

        try:
            report = validate_wifi_config(
                config=wifi,
                tag=tag if embed_cavity else None,
                inner_canvas_width_mm=plate.inner_canvas_width_mm,
                target_qr_size_mm=plate.target_qr_size_mm,
                min_module_mm=plate.min_qr_module_mm,
                max_qr_version=plate.max_qr_version,
                require_dual_ndef=require_dual_ndef,
            )
        except WifiValidationError as exc:
            print(f"\nVALIDATION ERROR: {exc}")
            if _prompt_yes_no("  Try again with adjusted inputs?", default=True, input_fn=input_fn):
                continue
            raise

        print()
        if report_printer is not None:
            report_printer(report, True)

        while True:
            action = input_fn(
                "\nProceed? [B]uild 3D models / [C]heck only (exit) / [R]e-enter (default: B): "
            ).strip().lower()
            if action in ("", "b", "build", "y", "yes"):
                return InteractiveSession(
                    wifi=wifi,
                    tag=tag,
                    plate=plate,
                    out_dir=out_dir,
                    basename=basename,
                    export_step=export_step,
                    preview=preview,
                    require_dual_ndef=require_dual_ndef,
                    check_only=False,
                    report=report,
                )
            if action in ("c", "check"):
                return InteractiveSession(
                    wifi=wifi,
                    tag=tag,
                    plate=plate,
                    out_dir=out_dir,
                    basename=basename,
                    export_step=export_step,
                    preview=preview,
                    require_dual_ndef=require_dual_ndef,
                    check_only=True,
                    report=report,
                )
            if action in ("r", "re-enter", "retry", "n", "no"):
                break
            print("  Choose B (build), C (check only), or R (re-enter).")
