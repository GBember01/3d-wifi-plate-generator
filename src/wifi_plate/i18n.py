"""Localized plaque strings (English and Brazilian Portuguese)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .wifi_spec import WifiValidationError


class Language(str, Enum):
    EN = "en"
    PT_BR = "pt-br"

    @classmethod
    def parse(cls, raw: str) -> "Language":
        key = raw.strip().lower().replace("_", "-")
        aliases = {
            "en": cls.EN,
            "en-us": cls.EN,
            "en-gb": cls.EN,
            "english": cls.EN,
            "pt-br": cls.PT_BR,
            "pt": cls.PT_BR,
            "portuguese": cls.PT_BR,
            "portugues": cls.PT_BR,
            "português": cls.PT_BR,
        }
        if key not in aliases:
            valid = ", ".join(lang.value for lang in cls)
            raise WifiValidationError(
                f"Unsupported language '{raw}'. Supported languages: {valid}"
            )
        return aliases[key]


@dataclass(frozen=True)
class PlateStrings:
    wifi_header: str
    password_label: str
    nfc_hint: str


PLATE_STRINGS: dict[Language, PlateStrings] = {
    Language.EN: PlateStrings(
        wifi_header="WI-FI",
        password_label="PASSWORD",
        nfc_hint="TAP NFC",
    ),
    Language.PT_BR: PlateStrings(
        wifi_header="WI-FI",
        password_label="SENHA",
        nfc_hint="APROXIME",
    ),
}


def get_plate_strings(language: Language) -> PlateStrings:
    return PLATE_STRINGS[language]
