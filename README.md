# Wi-Fi QR + Embedded NFC Plaque Generator

Parametric 3D-printable Wi-Fi QR code plaque generator built with [`build123d`](https://github.com/gumyr/build123d). Generates watertight `.stl`, multi-body `.3mf`, and editable `.step` files with an internal cavity for embedding a round NFC sticker (e.g., **NTAG215**) mid-print.

Designed for FDM printing on a **Bambu Lab A1** (`0.4 mm` nozzle, `0.20 mm` layers) and works cleanly with **manual filament swaps (no AMS required)** as well as multi-color AMS Lite setups.

---

## Example Renders

| With Embedded NFC Cavity (`en`) | Without NFC Cavity (`--no-cavity`) |
| :---: | :---: |
| ![WPA2/WPA3 English with NFC](docs/images/wpa2_wpa3_top.png) | ![WPA2/WPA3 without NFC](docs/images/wpa2_wpa3_no_nfc_top.png) |

| Português (`--lang pt-br`) | Isometric (Raised Relief + NFC Badge) |
| :---: | :---: |
| ![WPA2/WPA3 PT-BR](docs/images/wpa2_wpa3_ptbr_top.png) | ![WPA2/WPA3 Isometric](docs/images/wpa2_wpa3_iso.png) |

| OWE Passwordless (Auto-Centered) | WPA3 Long Password (Auto-Wrapped + V5 QR) |
| :---: | :---: |
| ![OWE Top](docs/images/owe_top.png) | ![WPA3 Wrapped Top](docs/images/wpa3_wrapped_top.png) |

### Internal NTAG215 Cavity Cross-Section
Cutaway through the center of the QR code showing the `0.80 mm` bottom wall, `Ø26.10 × 0.60 mm` embedded NFC sticker pocket, `1.00 mm` roof, and `0.60 mm` raised relief:

![Internal NFC Cavity Cross-Section](docs/images/cavity_section.png)

*(The symmetrical contactless wave badge `(( TAP NFC ))` / `(( APROXIME ))` is added automatically when the embedded NFC cavity is enabled, and replaced by a plain solid divider when `--no-cavity` is used.)*

---

## Features

- **Interactive-first workflow (zero shell-history leakage):** Running `uv run wifi-plate` launches a guided wizard with hidden password input (`getpass`) + confirmation, per-field validation, and redacted console summaries so SSIDs and passwords never land in bash history
- **Automatic NFC indicator & localization (`en` / `pt-br`):** Adds a crisp contactless wave icon + localized tap cue (`TAP NFC` / `APROXIME`) in the divider whenever an NFC cavity is included (omitted with `--no-cavity`), and localizes plaque labels (`PASSWORD` / `SENHA`)
- **6 Wi-Fi security modes:** `wpa2`, `wpa3`, `wpa2-wpa3` (transition), `open`, `owe`, and `owe-transition`
- **Strict spec & capacity validation:**
  - Enforces IEEE 802.11 SSID (1–32 UTF-8 bytes) and mode-specific password rules (8–63 ASCII / 64 hex for WPA2 & transition, 1–63 UTF-8 bytes for WPA3-SAE, forbidden for Open/OWE/OWE-Transition)
  - Properly backslash-escapes `\`, `;`, `,`, `:`, and `"` in Wi-Fi QR payloads
  - Verifies combined payload fits within a printable QR code (`>= 1.20 mm` modules, `>= 4`-module quiet zone)
  - Verifies combined Type-2 NDEF Wi-Fi Simple Configuration (`application/vnd.wfa.wsc`) record fits inside `NTAG213` (144 B), `NTAG215` (504 B), or `NTAG216` (888 B) user memory
- **100% manifold QR geometry:** Exact B-rep contour builder with `0.04 mm` black-edge inset (eliminates diagonal corner pinches and compensates for dark-filament XY bloom) + automated bit-for-bit 3D module verification
- **Adaptive typography:** Automatically scales and wraps long SSIDs/passwords while keeping stroke widths printable on a `0.4 mm` nozzle, and omits the `PASSWORD` block on Open/OWE networks

---

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (Python 3.12+ managed automatically)
- *(Optional)* [OpenSCAD](https://openscad.org/) in `PATH` if you want `--preview` PNG renders

## Setup

```bash
uv sync
```

## How to Run

### Interactive Mode *(Recommended — Default)*

Run `wifi-plate` with no arguments to launch the guided wizard. Your SSID and password are never passed as command-line arguments, never saved in shell history, and passwords are entered with hidden echo + confirmation:

```bash
uv run wifi-plate
```

You can also pre-enable options like OpenSCAD PNG previews while still entering credentials interactively:

```bash
uv run wifi-plate --preview
```

Example interactive walkthrough:
```text
============================================================
  Wi-Fi QR + Embedded NFC Plaque Generator (Interactive)
  Credentials stay out of shell history and process args.
============================================================

1. Wi-Fi Network
  SSID (1-32 UTF-8 bytes): CobaltMesh-5G

2. Security Mode
  *[1] wpa2-wpa3       WPA2/WPA3 Transition Mode (recommended)
   [2] wpa3            WPA3-Personal (SAE)
   [3] wpa2            WPA2-Personal (PSK)
   [4] owe             Enhanced Open (OWE, no password)
   [5] owe-transition  OWE Transition Mode (no password)
   [6] open            Plain Open (no password)
  Select [1-6] (default: 1): 1
  Password (hidden input):
  Confirm password:
  Hidden SSID? [y/N]:

3. Plaque Language
  *[1] en      English (WI-FI / PASSWORD / TAP NFC)
   [2] pt-br   Português (Brasil) (WI-FI / SENHA / APROXIME)
  Plaque language [1-2] (default: 1): 1

4. Embedded NFC Tag
  Include embedded NFC tag cavity (and NFC badge)? [Y/n]: Y

5. Advanced & Output Options
  Current: Lang=en | NTAG215 Ø25mm×0.3mm | 0.2mm layers | EC-M | STL+3MF+STEP -> out/
  Customize advanced tag, plate, or output options? [y/N]:

Proceed? [B]uild 3D models / [C]heck only (exit) / [R]e-enter (default: B): B
```

### Non-Interactive / Scripted Mode

CLI flags remain available for automation or quick Open/OWE runs. If you omit `--password` on a passworded network in an interactive terminal, `wifi-plate` will still prompt securely via hidden input; for scripts, use `--password-stdin`:

```bash
# Prompts securely for password (not saved in shell history)
uv run wifi-plate --ssid "CobaltMesh-5G" --security wpa2-wpa3 --lang pt-br --preview

# Read password from stdin (useful for password managers / scripts)
pass show home/wifi | head -n1 | uv run wifi-plate \
  --ssid "CobaltMesh-5G" --security wpa2-wpa3 --password-stdin

# OWE (Enhanced Open), OWE Transition Mode, or Plain Open (no password)
uv run wifi-plate --ssid "GuestLounge-OWE" --security owe
uv run wifi-plate --ssid "LobbyGuest" --security owe-transition
uv run wifi-plate --ssid "PublicBench" --security open

# Validate parameters, QR capacity, and NFC byte budget only (no 3D build)
uv run wifi-plate --ssid "GuestLounge-OWE" --security owe --check-only
```

### CLI Options

| Flag | Default | Description |
|---|---|---|
| `-i`, `--interactive` | auto | Force interactive mode (default when `--ssid`/`--security` are omitted) |
| `--ssid` | prompt | Wi-Fi network name (1–32 UTF-8 bytes) |
| `-s`, `--security` | prompt | `wpa2`, `wpa3`, `wpa2-wpa3`, `open`, `owe`, `owe-transition` |
| `-p`, `--password` | prompt | Password (prefer interactive mode or `--password-stdin`) |
| `--password-stdin` | `false` | Read password from first line of stdin (avoids shell history) |
| `--hidden` | `false` | Mark SSID hidden (`H:true`; disallowed on `owe-transition`) |
| `-l`, `--lang` | `en` | Plaque text language: `en` or `pt-br` |
| `-e`, `--error-correction` | `M` | QR error correction level: `L`, `M`, `Q`, `H` |
| `--max-qr-version` | auto | Optional cap on QR version (`1`–`10`) |
| `--tag` | `ntag215` | NFC chip preset for memory checks (`ntag213`, `ntag215`, `ntag216`) |
| `--tag-diameter` | `25.0` | Round NFC sticker diameter in mm |
| `--tag-thickness` | `0.30` | Estimated sticker thickness (incl. IC bump) in mm |
| `--no-cavity` | `false` | Solid base plate without an NFC cavity |
| `--layer-height` | `0.20` | Target FDM layer height in mm |
| `--label-font` | auto | Optional path to bold sans-serif TTF/OTF font |
| `--mono-font` | auto | Optional path to bold monospace TTF/OTF font |
| `--out-dir` | `out` | Output directory |
| `--no-step` | `false` | Skip `.step` export for faster builds |
| `--preview` | `false` | Render top & isometric PNG previews via OpenSCAD |
| `--check-only` | `false` | Run all validation checks without generating 3D geometry |
| `--show-secrets` | `false` | Show unredacted password/QR string in console output |

---

## Supported Security Modes

| `--security` | Mode | Password | QR `T:` Token |
|---|---|---|---|
| `wpa2` | WPA2-Personal (PSK) | 8–63 ASCII or 64 hex | `WPA` |
| `wpa3` | WPA3-Personal (SAE) | 1–63 UTF-8 bytes | `SAE` |
| `wpa2-wpa3` | WPA2/WPA3 Transition | 8–63 ASCII or 64 hex | `WPA` |
| `open` | Plain Open | Forbidden | `nopass` |
| `owe` | Enhanced Open (RFC 8110) | Forbidden | `nopass` |
| `owe-transition` | OWE Transition Mode | Forbidden (`--hidden` invalid) | `nopass` |

*(Per the Wi-Fi QR spec, `owe` and `owe-transition` encode as `T:nopass`; clients negotiate OWE automatically from the AP beacon.)*

---

## Printing Guide (Bambu Lab A1 — No AMS Required)

All Z dimensions are exact multiples of `0.20 mm`:

| Layers | Z Range (mm) | Feature / Action |
|---|---|---|
| 1–4 | `0.00 – 0.80` | Solid bottom wall (white/light filament) + `0.40 mm` anti-elephant-foot chamfer |
| 5–7 | `0.80 – 1.40` | Open circular NFC cavity (`Ø26.10 × 0.60 mm` for a `25 mm` sticker) |
| **Layer 8** | **`1.40`** | **Pause #1:** Drop NTAG215 sticker **adhesive-side down** into the cavity, press flat gently, resume |
| 8–12 | `1.40 – 2.40` | 1 bridging layer + 4 solid top layers (`1.00 mm` roof) |
| **Layer 13** | **`2.40`** | **Pause #2 (Manual Swap):** Unload light filament → load dark filament → purge clean → resume |
| 13–15 | `2.40 – 3.00` | Raised QR code, frame, divider, and credentials (`0.60 mm`) |

**Slicer checklist (OrcaSlicer / Bambu Studio):**
- Load `out/<name>.stl` for single-extruder manual swaps (or `out/<name>.3mf` and click **Yes** to load as a single multi-part object if using an AMS Lite).
- Use `0.20mm Standard @BBL A1` (`0.20 mm` initial + standard layer height), **Supports: OFF**, **Wall generator: Arachne**.
- Use the same filament type (e.g., PLA + PLA) for both colors.

---

## Running Tests

```bash
uv run python -m unittest discover -s tests -v
```

---

## AI Disclosure

This project — including the parametric `build123d` CAD code, manifold QR geometry builder, Wi-Fi/NFC validation logic, test suite, and documentation — was designed and generated with AI assistance (**Google Antigravity / Gemini**) under the author's direction and review.
