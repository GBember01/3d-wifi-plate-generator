"""Wi-Fi security mode specs, QR payload encoding, and QR + NFC capacity validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
import segno

# IEEE 802.11 / Wi-Fi Alliance protocol limits
SSID_MIN_BYTES = 1
SSID_MAX_BYTES = 32
WPA2_PSK_MIN_CHARS = 8
WPA2_PSK_MAX_CHARS = 63
WPA2_RAW_HEX_LEN = 64
WPA3_SAE_MIN_BYTES = 1
WPA3_SAE_RECOMMENDED_MIN_CHARS = 8
WPA3_SAE_MAX_BYTES = 63

# ISO/IEC 18004 Byte-mode capacity table for QR versions 1..10
# (max_bytes per error correction level)
QR_BYTE_CAPACITY: dict[int, dict[str, int]] = {
    1: {"L": 17, "M": 14, "Q": 11, "H": 7},
    2: {"L": 32, "M": 26, "Q": 20, "H": 14},
    3: {"L": 53, "M": 42, "Q": 32, "H": 24},
    4: {"L": 78, "M": 62, "Q": 46, "H": 34},
    5: {"L": 106, "M": 84, "Q": 60, "H": 44},
    6: {"L": 134, "M": 106, "Q": 74, "H": 58},
    7: {"L": 154, "M": 122, "Q": 86, "H": 64},
    8: {"L": 192, "M": 152, "Q": 108, "H": 84},
    9: {"L": 230, "M": 180, "Q": 130, "H": 98},
    10: {"L": 271, "M": 213, "Q": 151, "H": 119},
}

_HEX64_RE = re.compile(r"^[0-9A-Fa-f]{64}$")
_WIFI_QR_ESCAPE_CHARS = set('\\;,":')


class WifiValidationError(ValueError):
    """Raised when Wi-Fi credentials, QR size, or NFC tag capacity checks fail."""


class SecurityMode(str, Enum):
    WPA2 = "wpa2"
    WPA3 = "wpa3"
    WPA2_WPA3 = "wpa2-wpa3"
    OPEN = "open"
    OWE = "owe"
    OWE_TRANSITION = "owe-transition"

    @classmethod
    def parse(cls, raw: str) -> "SecurityMode":
        key = raw.strip().lower().replace("_", "-")
        aliases = {
            "wpa2": cls.WPA2,
            "wpa2-psk": cls.WPA2,
            "wpa2-personal": cls.WPA2,
            "wpa3": cls.WPA3,
            "wpa3-sae": cls.WPA3,
            "wpa3-personal": cls.WPA3,
            "sae": cls.WPA3,
            "wpa2-wpa3": cls.WPA2_WPA3,
            "wpa2/3": cls.WPA2_WPA3,
            "wpa2/wpa3": cls.WPA2_WPA3,
            "wpa2-wpa3-transition": cls.WPA2_WPA3,
            "transition": cls.WPA2_WPA3,
            "open": cls.OPEN,
            "nopass": cls.OPEN,
            "none": cls.OPEN,
            "owe": cls.OWE,
            "enhanced-open": cls.OWE,
            "owe-transition": cls.OWE_TRANSITION,
            "owe-tm": cls.OWE_TRANSITION,
        }
        if key not in aliases:
            valid = ", ".join(m.value for m in cls)
            raise WifiValidationError(
                f"Unknown security mode '{raw}'. Supported modes: {valid}"
            )
        return aliases[key]

    @property
    def requires_password(self) -> bool:
        return self in (
            SecurityMode.WPA2,
            SecurityMode.WPA3,
            SecurityMode.WPA2_WPA3,
        )

    @property
    def qr_auth_token(self) -> str:
        """ZXing / Wi-Fi Alliance QR T: parameter value."""
        if self in (SecurityMode.WPA2, SecurityMode.WPA2_WPA3):
            return "WPA"
        if self is SecurityMode.WPA3:
            return "SAE"
        # Open, OWE, and OWE Transition Mode all use T:nopass in Wi-Fi QR codes.
        # Clients negotiate OWE automatically via the AP's beacon RSN / OWE-TM IE.
        return "nopass"

    @property
    def wsc_auth_label(self) -> str:
        """Human-readable NFC Forum WSC (application/vnd.wfa.wsc) auth note."""
        if self is SecurityMode.WPA2:
            return "WPA2-Personal (0x0020) / AES"
        if self is SecurityMode.WPA2_WPA3:
            return "WPA2-Personal (0x0020) / AES (auto-upgrades to WPA3 on capable clients)"
        if self is SecurityMode.WPA3:
            return "WPA2/SAE note: legacy WSC lacks native SAE code; modern OSes upgrade or use WIFI: URI"
        if self is SecurityMode.OPEN:
            return "Open (0x0001) / None"
        if self is SecurityMode.OWE:
            return "Open (0x0001) / None (client auto-negotiates OWE via AP beacon)"
        return "Open (0x0001) / None (client follows OWE Transition Element to hidden OWE BSS)"


@dataclass(frozen=True)
class NFCTagSpec:
    """Physical and memory specification for a round embedded NFC sticker."""

    name: str
    user_memory_bytes: int
    diameter_mm: float = 25.0
    nominal_thickness_mm: float = 0.30

    @classmethod
    def from_preset(
        cls,
        preset: str,
        diameter_mm: float | None = None,
        thickness_mm: float | None = None,
    ) -> "NFCTagSpec":
        presets = {
            "ntag213": cls("NTAG213", user_memory_bytes=144, diameter_mm=25.0, nominal_thickness_mm=0.30),
            "ntag215": cls("NTAG215", user_memory_bytes=504, diameter_mm=25.0, nominal_thickness_mm=0.30),
            "ntag216": cls("NTAG216", user_memory_bytes=888, diameter_mm=25.0, nominal_thickness_mm=0.30),
        }
        key = preset.strip().lower()
        if key not in presets:
            raise WifiValidationError(
                f"Unknown NFC tag preset '{preset}'. Supported: {', '.join(presets)}"
            )
        base = presets[key]
        return cls(
            name=base.name,
            user_memory_bytes=base.user_memory_bytes,
            diameter_mm=base.diameter_mm if diameter_mm is None else diameter_mm,
            nominal_thickness_mm=(
                base.nominal_thickness_mm if thickness_mm is None else thickness_mm
            ),
        )


@dataclass(frozen=True)
class WifiConfig:
    ssid: str
    security: SecurityMode
    password: str | None = None
    hidden: bool = False
    error_correction: str = "M"


@dataclass(frozen=True)
class ValidationReport:
    config: WifiConfig
    tag: NFCTagSpec | None
    qr_payload: str
    qr_payload_bytes: int
    qr_version: int
    qr_modules: int
    qr_max_bytes_for_version: int
    qr_max_printable_version: int
    qr_max_printable_bytes: int
    qr_module_size_mm: float
    qr_size_mm: float
    qr_quiet_zone_mm: float
    nfc_wsc_bytes: int | None
    nfc_dual_ndef_bytes: int | None
    nfc_user_memory_bytes: int | None
    warnings: list[str] = field(default_factory=list)


def escape_wifi_qr_field(value: str) -> str:
    """Escape special characters per the ZXing / Wi-Fi Alliance QR specification."""
    out: list[str] = []
    for ch in value:
        if ch in _WIFI_QR_ESCAPE_CHARS:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def build_wifi_qr_payload(config: WifiConfig) -> str:
    """Build a spec-compliant WIFI: QR string for all 6 supported security modes."""
    parts = [f"T:{config.security.qr_auth_token}", f"S:{escape_wifi_qr_field(config.ssid)}"]
    if config.security.requires_password and config.password:
        parts.append(f"P:{escape_wifi_qr_field(config.password)}")
    if config.hidden:
        parts.append("H:true")
    return "WIFI:" + ";".join(parts) + ";;"


def calculate_wsc_ndef_bytes(ssid: str, password: str | None) -> int:
    """Exact Type-2 Tag byte footprint for a Wi-Fi Simple Configuration NDEF record.

    Includes NDEF TLV wrapper (0x03 + len + ... + 0xFE), NDEF record header for
    MIME type 'application/vnd.wfa.wsc', and WSC credential TLVs (network index,
    SSID, auth type, encryption type, network key, broadcast MAC).
    """
    ssid_b = len(ssid.encode("utf-8"))
    pw_b = len(password.encode("utf-8")) if password else 0

    # WSC credential inner TLVs:
    # Network Index (5) + SSID (4+ssid_b) + Auth (6) + Enc (6) + Key (4+pw_b) + MAC (10)
    cred_value_len = 5 + (4 + ssid_b) + 6 + 6 + (4 + pw_b) + 10
    wsc_payload_len = 4 + cred_value_len  # 0x100E container TLV header (4 bytes)

    # NDEF record header: flags(1) + type_len(1) + payload_len(1 if SR else 4) + type(23)
    ndef_header_len = 2 + (1 if wsc_payload_len <= 255 else 4) + len("application/vnd.wfa.wsc")
    ndef_msg_len = ndef_header_len + wsc_payload_len

    # Type-2 Tag TLV framing: 0x03 + length(1 if <=254 else 3) + msg + 0xFE(1)
    tlv_overhead = (2 if ndef_msg_len <= 254 else 4) + 1
    return ndef_msg_len + tlv_overhead


def calculate_dual_ndef_bytes(ssid: str, password: str | None, qr_payload: str) -> int:
    """Type-2 Tag footprint if storing BOTH WSC record + raw WIFI: Text record."""
    wsc_total = calculate_wsc_ndef_bytes(ssid, password)
    # Add a second NDEF Text record ("en" + qr_payload) inside the same NDEF message
    text_payload_len = 1 + 2 + len(qr_payload.encode("utf-8"))  # status + "en" + text
    text_rec_len = 2 + (1 if text_payload_len <= 255 else 4) + 1 + text_payload_len
    # Account for potential 1-byte -> 3-byte TLV length expansion when crossing 254 bytes
    wsc_msg = wsc_total - (3 if wsc_total <= 257 else 5)
    combined_msg = wsc_msg + text_rec_len
    tlv_overhead = (2 if combined_msg <= 254 else 4) + 1
    return combined_msg + tlv_overhead


def max_printable_qr_version(
    inner_canvas_width_mm: float,
    min_module_mm: float = 1.20,
    min_quiet_modules: float = 4.0,
) -> int:
    """Largest QR version (1..10) that fits inside inner_canvas_width_mm printably."""
    best = 0
    for version in sorted(QR_BYTE_CAPACITY):
        n = 17 + 4 * version
        total_modules = n + 2.0 * min_quiet_modules
        if total_modules * min_module_mm <= inner_canvas_width_mm + 1e-9:
            best = version
    return best


def compute_qr_layout_metrics(
    qr_modules: int,
    inner_canvas_width_mm: float,
    target_qr_size_mm: float = 59.40,
    min_module_mm: float = 1.20,
    max_module_mm: float = 2.20,
    min_quiet_modules: float = 4.0,
) -> tuple[float, float, float]:
    """Choose a clean, printable module size (mm) for a given QR matrix size.

    Returns (module_size_mm, qr_size_mm, quiet_zone_mm).
    """
    max_for_quiet = inner_canvas_width_mm / (qr_modules + 2.0 * min_quiet_modules)
    ideal = target_qr_size_mm / qr_modules
    module_size = min(ideal, max_for_quiet, max_module_mm)
    # Round down to 0.05 mm increments for clean CAD geometry
    module_size = int(module_size * 20.0) / 20.0
    if module_size < min_module_mm:
        raise WifiValidationError(
            f"QR matrix {qr_modules}x{qr_modules} requires {module_size:.2f} mm modules "
            f"to keep a {min_quiet_modules:g}-module quiet zone inside {inner_canvas_width_mm:.1f} mm, "
            f"which is below the {min_module_mm:.2f} mm printable minimum."
        )
    qr_size = qr_modules * module_size
    quiet_zone = (inner_canvas_width_mm - qr_size) / 2.0
    return module_size, qr_size, quiet_zone


def validate_ssid(ssid: str) -> int:
    """Validate IEEE 802.11 SSID rules and return its UTF-8 byte length."""
    if not ssid:
        raise WifiValidationError("SSID cannot be empty.")
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in ssid):
        raise WifiValidationError("SSID cannot contain ASCII control characters.")
    ssid_bytes = len(ssid.encode("utf-8"))
    if ssid_bytes < SSID_MIN_BYTES or ssid_bytes > SSID_MAX_BYTES:
        raise WifiValidationError(
            f"SSID '{ssid}' is {ssid_bytes} UTF-8 bytes; IEEE 802.11 limit is {SSID_MIN_BYTES}-{SSID_MAX_BYTES} bytes."
        )
    return ssid_bytes


def validate_password(password: str | None, security: SecurityMode) -> list[str]:
    """Validate password rules for `security` and return any non-fatal warnings."""
    warnings: list[str] = []
    if not security.requires_password:
        if password:
            raise WifiValidationError(
                f"Security mode '{security.value}' does not use a password, but a password was provided."
            )
        return warnings

    if not password:
        raise WifiValidationError(
            f"Security mode '{security.value}' requires a password."
        )
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in password):
        raise WifiValidationError("Password cannot contain ASCII control characters.")

    pw_bytes = len(password.encode("utf-8"))
    if security in (SecurityMode.WPA2, SecurityMode.WPA2_WPA3):
        is_raw_hex_psk = bool(_HEX64_RE.match(password))
        is_printable_ascii = all(0x20 <= ord(c) <= 0x7E for c in password)
        if not is_raw_hex_psk:
            if not is_printable_ascii:
                raise WifiValidationError(
                    f"Mode '{security.value}' requires printable ASCII characters (0x20-0x7E) "
                    "for WPA2-PSK compatibility (use 'wpa3' for UTF-8 SAE passphrases)."
                )
            if len(password) < WPA2_PSK_MIN_CHARS or len(password) > WPA2_PSK_MAX_CHARS:
                raise WifiValidationError(
                    f"Mode '{security.value}' password length is {len(password)}; "
                    f"must be {WPA2_PSK_MIN_CHARS}-{WPA2_PSK_MAX_CHARS} ASCII chars (or {WPA2_RAW_HEX_LEN} hex chars)."
                )
    elif security is SecurityMode.WPA3:
        if pw_bytes < WPA3_SAE_MIN_BYTES or pw_bytes > WPA3_SAE_MAX_BYTES:
            raise WifiValidationError(
                f"WPA3-SAE password is {pw_bytes} UTF-8 bytes; limit is {WPA3_SAE_MIN_BYTES}-{WPA3_SAE_MAX_BYTES} bytes."
            )
        if len(password) < WPA3_SAE_RECOMMENDED_MIN_CHARS:
            warnings.append(
                f"WPA3 password is only {len(password)} characters (8+ characters strongly recommended)."
            )
    return warnings


def validate_wifi_config(
    config: WifiConfig,
    tag: NFCTagSpec | None,
    inner_canvas_width_mm: float = 76.80,
    target_qr_size_mm: float = 59.40,
    min_module_mm: float = 1.20,
    max_qr_version: int | None = None,
    require_dual_ndef: bool = False,
) -> ValidationReport:
    """Validate individual parameter limits AND combined QR + NFC tag fit."""
    warnings: list[str] = []

    # 1. Error correction validation
    ec = config.error_correction.upper()
    if ec not in ("L", "M", "Q", "H"):
        raise WifiValidationError(
            f"Invalid QR error correction '{config.error_correction}'. Choose L, M, Q, or H."
        )

    # 2. SSID validation (IEEE 802.11: 1..32 UTF-8 bytes, no control chars)
    validate_ssid(config.ssid)

    # 3. Hidden SSID compatibility check
    if config.hidden and config.security is SecurityMode.OWE_TRANSITION:
        raise WifiValidationError(
            "OWE Transition Mode requires a broadcast public transition SSID (--hidden is invalid for owe-transition)."
        )

    # 4. Security-mode-specific password validation
    pw = config.password
    warnings.extend(validate_password(pw, config.security))

    # 5. Physical tag diameter check against plate width (only when NFC tag is enabled)
    if tag is not None:
        max_cavity_dia = inner_canvas_width_mm - 8.0
        if tag.diameter_mm <= 0 or tag.diameter_mm + 1.1 > max_cavity_dia:
            raise WifiValidationError(
                f"Tag diameter {tag.diameter_mm:.1f} mm does not fit safely inside plate canvas ({max_cavity_dia:.1f} mm max)."
            )
        if tag.nominal_thickness_mm <= 0 or tag.nominal_thickness_mm > 1.5:
            raise WifiValidationError(
                f"Tag thickness {tag.nominal_thickness_mm:.2f} mm out of expected embedded sticker range (0.05-1.50 mm)."
            )

    # 6. Combined QR code capacity & physical printability check
    payload = build_wifi_qr_payload(config)
    payload_bytes = len(payload.encode("utf-8"))

    max_phys_ver = max_printable_qr_version(
        inner_canvas_width_mm=inner_canvas_width_mm,
        min_module_mm=min_module_mm,
    )
    if max_qr_version is not None:
        if max_qr_version not in QR_BYTE_CAPACITY:
            raise WifiValidationError(
                f"max_qr_version must be between 1 and {max(QR_BYTE_CAPACITY)}, got {max_qr_version}."
            )
        effective_max_ver = min(max_phys_ver, max_qr_version)
    else:
        effective_max_ver = max_phys_ver

    if effective_max_ver < 1:
        raise WifiValidationError("Plate inner width is too narrow for any printable QR code.")

    max_printable_bytes = QR_BYTE_CAPACITY[effective_max_ver][ec]
    if payload_bytes > max_printable_bytes:
        raise WifiValidationError(
            f"Combined Wi-Fi QR payload is {payload_bytes} bytes, exceeding the max printable "
            f"Version {effective_max_ver} (EC-{ec}) capacity of {max_printable_bytes} bytes "
            f"(min module {min_module_mm:.2f} mm). Shorten SSID/password or lower --error-correction to L."
        )

    qr = segno.make(payload, error=ec)
    qr_ver = int(qr.version)
    if qr_ver > effective_max_ver:
        raise WifiValidationError(
            f"Encoded QR requires Version {qr_ver} ({17 + 4 * qr_ver}x{17 + 4 * qr_ver}), "
            f"exceeding max printable Version {effective_max_ver}."
        )
    qr_modules = 17 + 4 * qr_ver
    module_size, qr_size, quiet_zone = compute_qr_layout_metrics(
        qr_modules=qr_modules,
        inner_canvas_width_mm=inner_canvas_width_mm,
        target_qr_size_mm=target_qr_size_mm,
        min_module_mm=min_module_mm,
    )

    # 7. Combined NFC tag memory check (only when NFC tag is enabled)
    wsc_bytes: int | None = None
    dual_bytes: int | None = None
    tag_mem: int | None = None
    if tag is not None:
        wsc_bytes = calculate_wsc_ndef_bytes(config.ssid, pw)
        dual_bytes = calculate_dual_ndef_bytes(config.ssid, pw, payload)
        tag_mem = tag.user_memory_bytes
        if wsc_bytes > tag_mem:
            raise WifiValidationError(
                f"Combined Wi-Fi WSC NDEF record requires {wsc_bytes} bytes, exceeding "
                f"{tag.name} user memory ({tag_mem} bytes)."
            )
        if require_dual_ndef and dual_bytes > tag_mem:
            raise WifiValidationError(
                f"Dual NDEF (WSC + WIFI: text) requires {dual_bytes} bytes, exceeding "
                f"{tag.name} user memory ({tag_mem} bytes)."
            )
        if dual_bytes > tag_mem:
            warnings.append(
                f"WSC NDEF fits ({wsc_bytes}/{tag_mem} B), but dual WSC+Text NDEF "
                f"({dual_bytes} B) would exceed {tag.name} memory."
            )

    if config.security in (SecurityMode.OWE, SecurityMode.OWE_TRANSITION):
        warnings.append(
            f"Mode '{config.security.value}' encodes as T:nopass in QR (standard spec); "
            "clients negotiate OWE automatically from the AP beacon."
        )

    return ValidationReport(
        config=config,
        tag=tag,
        qr_payload=payload,
        qr_payload_bytes=payload_bytes,
        qr_version=qr_ver,
        qr_modules=qr_modules,
        qr_max_bytes_for_version=QR_BYTE_CAPACITY[qr_ver][ec],
        qr_max_printable_version=effective_max_ver,
        qr_max_printable_bytes=max_printable_bytes,
        qr_module_size_mm=module_size,
        qr_size_mm=qr_size,
        qr_quiet_zone_mm=quiet_zone,
        nfc_wsc_bytes=wsc_bytes,
        nfc_dual_ndef_bytes=dual_bytes,
        nfc_user_memory_bytes=tag_mem,
        warnings=warnings,
    )
