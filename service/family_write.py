"""Build add,write parameter configs from catalog rows."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

REVIT_2022_YEAR = 2022

MINIMUM_ADSK_PARAMS = (
    "ADSK_Наименование",
    "ADSK_Техническая характеристика",
    "ADSK_Марка",
    "ADSK_Код изделия",
    "ADSK_Завод-изготовитель",
    "ADSK_Единица измерения",
    "ADSK_Количество",
    "ADSK_Масса",
    "ADSK_Примечание",
)

EI_UUID_PARAM = "EI_UUID"
FAMILY_VERSION_PARAM = "ADSK_Версия семейства"
QUANTITY_PARAM = "ADSK_Количество"
QUANTITY_VALUE = "1"

_SPEC_KEYS = {
    "ADSK_Наименование": ("ADSK_Наименование", "name"),
    "ADSK_Техническая характеристика": ("ADSK_Техническая характеристика", "characteristic"),
    "ADSK_Марка": ("ADSK_Марка", "mark"),
    "ADSK_Код изделия": ("ADSK_Код изделия", "code"),
    "ADSK_Завод-изготовитель": ("ADSK_Завод-изготовитель", "manufacturer"),
    "ADSK_Единица измерения": ("ADSK_Единица измерения", "unit"),
    "ADSK_Количество": ("ADSK_Количество", "count"),
    "ADSK_Масса": ("ADSK_Масса", "mass"),
    "ADSK_Примечание": ("ADSK_Примечание",),
}


def nonempty_parameter_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def lookup_type_parameter(parameters: dict | None, adsk_name: str) -> str | None:
    source = parameters or {}
    for key in _SPEC_KEYS.get(adsk_name, (adsk_name,)):
        if key in source:
            return nonempty_parameter_value(source.get(key))
    return None


def write_parameter_definitions(family_id: str, family_version: str) -> list[tuple[str, str | None]]:
    definitions: list[tuple[str, str | None]] = [(name, None) for name in MINIMUM_ADSK_PARAMS]
    definitions.append((EI_UUID_PARAM, str(family_id)))
    definitions.append((FAMILY_VERSION_PARAM, str(family_version or "1.0.0")))
    return definitions


def build_write_types_dict(family_data: dict) -> dict:
    family_id = str(family_data.get("id") or "")
    family_version = str(family_data.get("family_version") or "1.0.0")
    types_data = family_data.get("types_data") or {}
    result = {}
    for key, data in types_data.items():
        payload = data or {}
        parameters = payload.get("parameters") or {}
        written: dict[str, str] = {}
        for adsk_name in MINIMUM_ADSK_PARAMS:
            if adsk_name == QUANTITY_PARAM:
                continue
            value = lookup_type_parameter(parameters, adsk_name)
            if value is not None:
                written[adsk_name] = value
        written[QUANTITY_PARAM] = QUANTITY_VALUE
        written[EI_UUID_PARAM] = family_id
        written[FAMILY_VERSION_PARAM] = family_version
        result[key] = {
            "name": payload.get("name") or key,
            "parameters": written,
        }
    return result


def write_mode_uses_batch(mode: str) -> bool:
    value = mode or ""
    return value == "read" or "write" in value


def rfa_saved_format_year(file_path: str) -> int | None:
    path = Path(file_path)
    if not path.is_file():
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    years: list[int] = []
    marker = "Format: ".encode("utf-16-le")
    index = data.find(marker)
    if index >= 0 and index + len(marker) + 8 <= len(data):
        year_text = data[index + len(marker): index + len(marker) + 8].decode("utf-16-le", errors="ignore").strip()
        if year_text.isdigit():
            years.append(int(year_text))

    years.extend(_window_years(data))

    plausible = [year for year in years if 2000 <= year <= 2035]
    return max(plausible) if plausible else None


def family_saved_by_later_revit(file_path: str, current_year: int = REVIT_2022_YEAR) -> bool:
    year = rfa_saved_format_year(file_path)
    return year is not None and year > current_year


_PRODUCT_YEAR = re.compile(
    r"(?:Autodesk Revit(?: Architecture| Structure| MEP)?|Revit Architecture|Revit Structure|Revit MEP)\s+(20\d{2})"
)
_BUILD_STAMP_YEAR = re.compile(r"(20\d{2})\d{4}_\d{4}")
_ISOLATED_YEAR = re.compile(r"(?<!\d)(?<!\d{8}_)(20\d{2})(?!\d)")


def _window_years(data: bytes) -> list[int]:
    years: list[int] = []
    stamp = "(x64)".encode("utf-16-le")
    search_from = 0
    while True:
        stamp_at = data.find(stamp, search_from)
        if stamp_at < 0:
            break
        years.extend(_utf16_catalog_years(data[max(0, stamp_at - 64):stamp_at]))
        search_from = stamp_at + len(stamp)

    for product in ("Autodesk Revit", "Revit Architecture", "Revit Structure", "Revit MEP"):
        encoded = product.encode("utf-16-le")
        search_from = 0
        while True:
            found = data.find(encoded, search_from)
            if found < 0:
                break
            years.extend(_utf16_catalog_years(data[found:found + 80]))
            search_from = found + len(encoded)
    return years


def _utf16_catalog_years(data: bytes) -> list[int]:
    years: list[int] = []
    for blob in (data, data[1:] if len(data) > 1 else b""):
        text = blob.decode("utf-16-le", errors="ignore")
        years.extend(int(match) for match in _PRODUCT_YEAR.findall(text))
        years.extend(int(match) for match in _BUILD_STAMP_YEAR.findall(text))
        years.extend(int(match) for match in _ISOLATED_YEAR.findall(text))
    return years
