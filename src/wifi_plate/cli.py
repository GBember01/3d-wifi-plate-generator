"""CLI for generating Wi-Fi QR + embedded NFC plaques on demand.

Running `wifi-plate` with no arguments (or with `-i` / `--interactive`) launches
the guided interactive wizard so SSIDs and passwords never appear in shell history.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

from .i18n import Language
from .interactive import prompt_password_secure, run_interactive
from .plate_builder import BuildResult, PlateConfig, build_plate, render_previews
from .wifi_spec import (
    NFCTagSpec,
    SecurityMode,
    ValidationReport,
    WifiConfig,
    WifiValidationError,
    validate_wifi_config,
)


def _slugify(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_").lower()
    return slug or "wifi_qr_plate"


def print_validation_report(report: ValidationReport, redact_secrets: bool = False) -> None:
    cfg = report.config
    print("=== Wi-Fi & Capacity Validation ===")
    print(f"Security Mode : {cfg.security.value} (QR T:{cfg.security.qr_auth_token})")
    print(f"SSID          : {cfg.ssid} ({len(cfg.ssid.encode('utf-8'))}/32 UTF-8 bytes)")
    if cfg.security.requires_password and cfg.password is not None:
        pw_display = "<hidden>" if redact_secrets else cfg.password
        print(
            f"Password      : {pw_display} "
            f"({len(cfg.password)} chars / {len(cfg.password.encode('utf-8'))} UTF-8 bytes)"
        )
    else:
        print("Password      : <none> (open/OWE)")
    print(f"Hidden SSID   : {'yes' if cfg.hidden else 'no'}")
    if redact_secrets and cfg.security.requires_password:
        print(f"QR Payload    : <redacted; {report.qr_payload_bytes} UTF-8 bytes>")
    else:
        print(f"QR Payload    : {report.qr_payload}")
    print(
        f"QR Code       : Version {report.qr_version} ({report.qr_modules}x{report.qr_modules}), "
        f"EC-{cfg.error_correction.upper()}, {report.qr_payload_bytes}/{report.qr_max_bytes_for_version} B "
        f"(plate max: V{report.qr_max_printable_version} = {report.qr_max_printable_bytes} B)"
    )
    print(
        f"QR Geometry   : {report.qr_size_mm:.2f} mm @ {report.qr_module_size_mm:.2f} mm/module "
        f"(quiet zone {report.qr_quiet_zone_mm:.2f} mm)"
    )
    if report.tag is not None:
        print(
            f"NFC Tag       : {report.tag.name} (Ø{report.tag.diameter_mm:.1f} mm, ~{report.tag.nominal_thickness_mm:.2f} mm) | "
            f"WSC NDEF: {report.nfc_wsc_bytes}/{report.nfc_user_memory_bytes} B | "
            f"Dual (WSC+Text): {report.nfc_dual_ndef_bytes}/{report.nfc_user_memory_bytes} B"
        )
        print(f"NFC WSC Note  : {cfg.security.wsc_auth_label}")
    else:
        print("NFC Tag       : <disabled> (no cavity)")
    for w in report.warnings:
        print(f"WARNING       : {w}")


def _print_build_summary(
    result: BuildResult, plate: PlateConfig, tag: NFCTagSpec, previews: list[Path]
) -> None:
    print("\n=== Built Plate & Print Plan ===")
    print(
        f"Plate Size    : {result.plate_width_mm:.1f} x {result.plate_height_mm:.1f} x {result.total_thickness_mm:.2f} mm "
        f"(base {result.base_thickness_mm:.2f} mm)"
    )
    print(
        f"Text Layout   : SSID {len(result.ssid_lines)}L @ {result.ssid_font_mm:.1f} mm"
        + (
            f" | Password {len(result.password_lines)}L @ {result.password_font_mm:.1f} mm"
            if result.password_lines
            else " | Password: none"
        )
    )
    if result.pause_cavity_layer is not None:
        print(
            f"NFC Cavity    : Ø{result.cavity_diameter_mm:.2f} x {result.cavity_height_mm:.2f} mm "
            f"@ (0.0, {result.cavity_center_y_mm:.2f})"
        )
        print(
            f"Print Pauses  : {plate.layer_height_mm:.2f} mm layers -> "
            f"Pause #1 at Layer {result.pause_cavity_layer} (insert {tag.name}) | "
            f"Pause #2 at Layer {result.color_swap_layer} (manual filament swap)"
        )
    else:
        print(
            f"Print Pauses  : {plate.layer_height_mm:.2f} mm layers -> "
            f"Pause at Layer {result.color_swap_layer} (manual filament swap)"
        )
    print(f"Exported STL  : {result.stl_path}")
    print(f"Exported 3MF  : {result.threemf_path}")
    if result.step_path:
        print(f"Exported STEP : {result.step_path}")
    for p_path in previews:
        print(f"Preview PNG   : {p_path}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="wifi-plate",
        description=(
            "Generate 3D-printable Wi-Fi QR + embedded NFC plaques (STL, 3MF, STEP). "
            "Run with no arguments to launch Interactive Mode (recommended — keeps SSID & password out of shell history)."
        ),
    )
    p.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="Launch interactive guided mode (default when --ssid/--security are omitted)",
    )
    p.add_argument("--ssid", default=None, help="Wi-Fi network name (1-32 UTF-8 bytes)")
    p.add_argument(
        "--security",
        "-s",
        default=None,
        help="Security mode: wpa2, wpa3, wpa2-wpa3, open, owe, owe-transition",
    )
    p.add_argument(
        "--password",
        "-p",
        default=None,
        help="Wi-Fi password (prefer interactive mode or --password-stdin to avoid shell history)",
    )
    p.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read Wi-Fi password from the first line of stdin (avoids shell history)",
    )
    p.add_argument("--hidden", action="store_true", help="Mark SSID as hidden (H:true)")
    p.add_argument(
        "-l",
        "--lang",
        default="en",
        help="Plaque text language: en (default) or pt-br",
    )
    p.add_argument(
        "--error-correction",
        "-e",
        default="M",
        choices=["L", "M", "Q", "H", "l", "m", "q", "h"],
        help="QR error correction level (default: M)",
    )
    p.add_argument(
        "--max-qr-version",
        type=int,
        default=None,
        help="Optional upper bound on QR version (1-10)",
    )

    # NFC tag options
    p.add_argument(
        "--tag",
        default="ntag215",
        choices=["ntag213", "ntag215", "ntag216"],
        help="NFC tag chip preset for memory validation (default: ntag215 = 504 B)",
    )
    p.add_argument(
        "--tag-diameter",
        type=float,
        default=25.0,
        help="Round NFC sticker diameter in mm (default: 25.0)",
    )
    p.add_argument(
        "--tag-thickness",
        type=float,
        default=0.30,
        help="Estimated NFC sticker thickness incl. chip bump in mm (default: 0.30)",
    )
    p.add_argument(
        "--no-cavity",
        action="store_true",
        help="Omit internal NFC cavity (solid base plate)",
    )
    p.add_argument(
        "--require-dual-ndef",
        action="store_true",
        help="Fail validation if dual WSC + WIFI: text NDEF exceeds tag memory",
    )

    # Plate / printer options
    p.add_argument(
        "--layer-height",
        type=float,
        default=0.20,
        help="FDM layer height in mm (default: 0.20 for Bambu Lab A1)",
    )
    p.add_argument(
        "--plate-width",
        type=float,
        default=84.0,
        help="Plate width in mm (default: 84.0)",
    )
    p.add_argument(
        "--min-module",
        type=float,
        default=1.20,
        help="Minimum printable QR module size in mm (default: 1.20 for 0.4 mm nozzle)",
    )
    p.add_argument(
        "--label-font",
        default=None,
        help="Optional path to bold sans-serif TTF/OTF font for headers",
    )
    p.add_argument(
        "--mono-font",
        default=None,
        help="Optional path to bold monospace TTF/OTF font for SSID & password",
    )

    # Output options
    p.add_argument(
        "--out-dir",
        type=Path,
        default=Path("out"),
        help="Output directory (default: ./out)",
    )
    p.add_argument(
        "--name",
        default=None,
        help="Output file basename (default: derived from SSID & security mode)",
    )
    p.add_argument(
        "--no-step",
        action="store_true",
        help="Skip STEP export (faster when only STL/3MF are needed)",
    )
    p.add_argument(
        "--preview",
        action="store_true",
        help="Render top & isometric PNG previews using OpenSCAD",
    )
    p.add_argument(
        "--check-only",
        action="store_true",
        help="Validate parameters, QR capacity, and NFC tag budget without building 3D geometry",
    )
    p.add_argument(
        "--show-secrets",
        action="store_true",
        help="Print password & raw QR payload in console output (redacted in interactive mode by default)",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    use_interactive = args.interactive or (args.ssid is None and args.security is None)

    try:
        language = Language.parse(args.lang)

        if use_interactive:
            default_sec = (
                SecurityMode.parse(args.security)
                if args.security is not None
                else SecurityMode.WPA2_WPA3
            )
            session = run_interactive(
                default_ssid=args.ssid,
                default_security=default_sec,
                default_hidden=args.hidden,
                default_language=language,
                default_ec=args.error_correction.upper(),
                default_tag_preset=args.tag,
                default_tag_diameter=args.tag_diameter,
                default_tag_thickness=args.tag_thickness,
                default_embed_cavity=not args.no_cavity,
                default_layer_height=args.layer_height,
                default_plate_width=args.plate_width,
                default_min_module=args.min_module,
                default_max_qr_version=args.max_qr_version,
                default_label_font=args.label_font,
                default_mono_font=args.mono_font,
                default_out_dir=args.out_dir,
                default_basename=args.name,
                default_export_step=not args.no_step,
                default_preview=args.preview,
                default_require_dual_ndef=args.require_dual_ndef,
                report_printer=lambda rep, redact: print_validation_report(
                    rep, redact_secrets=redact and not args.show_secrets
                ),
            )
            if session.check_only or args.check_only:
                print("Validation PASSED.")
                return 0

            basename = (
                session.basename
                or f"wifi_{_slugify(session.wifi.ssid)}_{session.wifi.security.value.replace('-', '_')}"
            )
            print("\nBuilding 3D models & verifying QR geometry...")
            result = build_plate(
                wifi=session.wifi,
                tag=session.tag,
                plate=session.plate,
                out_dir=session.out_dir,
                basename=basename,
                export_step_file=session.export_step,
                require_dual_ndef=session.require_dual_ndef,
            )
            previews = (
                render_previews(result, session.out_dir, basename)
                if session.preview
                else []
            )
            _print_build_summary(result, session.plate, session.tag, previews)
            return 0

        # Non-interactive CLI mode
        if not args.ssid or not args.security:
            parser.error(
                "Both --ssid and --security are required in non-interactive mode "
                "(or run with no arguments for Interactive Mode)."
            )
        if args.password is not None and args.password_stdin:
            parser.error("Cannot combine --password with --password-stdin.")

        mode = SecurityMode.parse(args.security)
        password = args.password
        redact_output = False

        if args.password_stdin:
            password = sys.stdin.readline().rstrip("\r\n")
            redact_output = not args.show_secrets
        elif mode.requires_password and password is None and sys.stdin.isatty():
            # Secure fallback: avoid forcing users to put --password in shell history
            password = prompt_password_secure(mode, confirm=True)
            redact_output = not args.show_secrets

        wifi = WifiConfig(
            ssid=args.ssid,
            security=mode,
            password=password,
            hidden=args.hidden,
            error_correction=args.error_correction.upper(),
        )
        tag = NFCTagSpec.from_preset(
            args.tag,
            diameter_mm=args.tag_diameter,
            thickness_mm=args.tag_thickness,
        )
        plate = PlateConfig(
            plate_width_mm=args.plate_width,
            layer_height_mm=args.layer_height,
            embed_cavity=not args.no_cavity,
            min_qr_module_mm=args.min_module,
            max_qr_version=args.max_qr_version,
            language=language,
            label_font_path=args.label_font,
            mono_font_path=args.mono_font,
        )

        if args.check_only:
            report = validate_wifi_config(
                config=wifi,
                tag=tag if plate.embed_cavity else None,
                inner_canvas_width_mm=plate.inner_canvas_width_mm,
                target_qr_size_mm=plate.target_qr_size_mm,
                min_module_mm=plate.min_qr_module_mm,
                max_qr_version=plate.max_qr_version,
                require_dual_ndef=args.require_dual_ndef,
            )
            print_validation_report(report, redact_secrets=redact_output)
            print("Validation PASSED.")
            return 0

        basename = args.name or f"wifi_{_slugify(args.ssid)}_{mode.value.replace('-', '_')}"
        result = build_plate(
            wifi=wifi,
            tag=tag,
            plate=plate,
            out_dir=args.out_dir,
            basename=basename,
            export_step_file=not args.no_step,
            require_dual_ndef=args.require_dual_ndef,
        )
        print_validation_report(result.report, redact_secrets=redact_output)
        previews = render_previews(result, args.out_dir, basename) if args.preview else []
        _print_build_summary(result, plate, tag, previews)
        return 0

    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        return 130
    except WifiValidationError as exc:
        print(f"VALIDATION ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
