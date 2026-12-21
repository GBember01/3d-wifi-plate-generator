"""Parametric 3D-printable Wi-Fi QR + embedded NFC plaque generator."""

from .i18n import Language, PlateStrings, get_plate_strings
from .plate_builder import BuildResult, PlateConfig, build_plate, render_previews
from .wifi_spec import (
    NFCTagSpec,
    SecurityMode,
    ValidationReport,
    WifiConfig,
    WifiValidationError,
    validate_wifi_config,
)

__all__ = [
    "BuildResult",
    "Language",
    "NFCTagSpec",
    "PlateConfig",
    "PlateStrings",
    "SecurityMode",
    "ValidationReport",
    "WifiConfig",
    "WifiValidationError",
    "build_plate",
    "get_plate_strings",
    "render_previews",
    "validate_wifi_config",
]
