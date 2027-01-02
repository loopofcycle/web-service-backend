from pathlib import Path

from service.family_write import (
    EI_UUID_PARAM,
    FAMILY_VERSION_PARAM,
    MINIMUM_ADSK_PARAMS,
    QUANTITY_PARAM,
    QUANTITY_VALUE,
    build_write_types_dict,
    family_saved_by_later_revit,
    rfa_saved_format_year,
    write_mode_uses_batch,
    write_parameter_definitions,
)
from service.revit_job import ADSK_READ_PARAMS, split_family_batches
from service.xml_generator import XMLgenerator


FAMILY_ID = "2a942791-e09a-4f0e-97f9-8d2768f9c97e"


def test_write_definitions_include_minimum_without_invented_defaults():
    names = [name for name, _value in write_parameter_definitions(FAMILY_ID, "1.0.0")]
    assert names[:9] == list(MINIMUM_ADSK_PARAMS)
    assert EI_UUID_PARAM in names
    assert FAMILY_VERSION_PARAM in names
    values = dict(write_parameter_definitions(FAMILY_ID, "1.0.0"))
    assert values["ADSK_Количество"] is None
    assert values["ADSK_Единица измерения"] is None
    assert values[EI_UUID_PARAM] == FAMILY_ID
    assert values[FAMILY_VERSION_PARAM] == "1.0.0"


def test_write_types_keep_database_values_and_always_set_identity():
    family_data = {
        "id": FAMILY_ID,
        "family_version": "1.0.0",
        "types_data": {
            "Кран писсуарный": {
                "name": "Кран писсуарный",
                "parameters": {
                    "ADSK_Наименование": "Кран писсуарный",
                    "ADSK_Техническая характеристика": None,
                    "ADSK_Марка": "",
                    "ADSK_Единица измерения": "шт.",
                    "ADSK_Количество": 1,
                    "ADSK_Масса": None,
                    "ADSK_Версия семейства": "old",
                },
            }
        },
    }
    types_dict = build_write_types_dict(family_data)
    params = types_dict["Кран писсуарный"]["parameters"]
    assert params["ADSK_Наименование"] == "Кран писсуарный"
    assert params["ADSK_Единица измерения"] == "шт."
    assert params[QUANTITY_PARAM] == QUANTITY_VALUE
    assert "ADSK_Марка" not in params
    assert "ADSK_Техническая характеристика" not in params
    assert "ADSK_Масса" not in params
    assert "ADSK_Примечание" not in params
    assert params[EI_UUID_PARAM] == FAMILY_ID
    assert params[FAMILY_VERSION_PARAM] == "1.0.0"


def test_write_identity_when_type_row_has_no_adsk_values():
    family_data = {
        "id": FAMILY_ID,
        "family_version": "1.0.0",
        "types_data": {
            " ": {
                "name": " ",
                "parameters": {
                    "ADSK_Наименование": None,
                    "name": None,
                },
            }
        },
    }
    params = build_write_types_dict(family_data)[" "]["parameters"]
    assert params == {
        QUANTITY_PARAM: QUANTITY_VALUE,
        EI_UUID_PARAM: FAMILY_ID,
        FAMILY_VERSION_PARAM: "1.0.0",
    }


def test_write_types_always_send_quantity_one():
    family_data = {
        "id": FAMILY_ID,
        "family_version": "1.0.0",
        "types_data": {
            "empty": {
                "name": "empty",
                "parameters": {"ADSK_Количество": None, "count": None},
            },
            "zero": {
                "name": "zero",
                "parameters": {"ADSK_Количество": 0},
            },
            "other": {
                "name": "other",
                "parameters": {"count": 4},
            },
        },
    }
    types_dict = build_write_types_dict(family_data)
    for type_name in ("empty", "zero", "other"):
        assert types_dict[type_name]["parameters"][QUANTITY_PARAM] == QUANTITY_VALUE


def test_write_and_read_use_one_revit_batch():
    assert write_mode_uses_batch("add,write") is True
    assert write_mode_uses_batch("read") is True
    ids = [f"id-{index}" for index in range(4)]
    assert split_family_batches(ids) == [ids]


def test_read_params_include_identity_fields():
    names = [name for name, _value in ADSK_READ_PARAMS]
    assert "ADSK_Примечание" in names
    assert EI_UUID_PARAM in names
    assert FAMILY_VERSION_PARAM in names
    assert dict(ADSK_READ_PARAMS)["ADSK_Количество"] is None


def test_xml_keeps_identity_values(tmp_path):
    xml_path = tmp_path / "params.xml"
    family_data = {
        "id": FAMILY_ID,
        "family_version": "1.0.0",
        "types_data": {
            "T1": {
                "name": "T1",
                "parameters": {"ADSK_Наименование": "Кран"},
            }
        },
    }
    XMLgenerator.generate_from_dict(
        file_path=str(xml_path),
        params_data=write_parameter_definitions(FAMILY_ID, "1.0.0"),
        types_dict=build_write_types_dict(family_data),
        fop_path="ФОП2021.txt",
    )
    text = xml_path.read_text(encoding="utf-8")
    assert "EI_UUID" in text
    assert FAMILY_ID in text
    assert "ADSK_Версия семейства" in text
    assert "1.0.0" in text
    assert "ADSK_Примечание" in text
    assert "<Value>1</Value>" in text
    assert "шт." not in text


def _write_utf16(path: Path, payload: bytes) -> None:
    path.write_bytes(payload)


def test_later_revit_year_from_x64_stamp(tmp_path):
    path = tmp_path / "later.rfa"
    blob = (
        b"\x04\x00"
        + "2024".encode("utf-16-le")
        + b"\x12\x00"
        + "20230830_0315(x64)".encode("utf-16-le")
    )
    _write_utf16(path, blob)
    assert rfa_saved_format_year(str(path)) == 2024
    assert family_saved_by_later_revit(str(path)) is True


def test_revit_2022_stamp_is_not_later(tmp_path):
    path = tmp_path / "ok.rfa"
    blob = (
        b"\x04\x00"
        + "2019".encode("utf-16-le")
        + b"\x12\x00"
        + "20220224_1700(x64)".encode("utf-16-le")
    )
    _write_utf16(path, blob)
    assert rfa_saved_format_year(str(path)) == 2022
    assert family_saved_by_later_revit(str(path)) is False


def test_revit_2011_product_string_is_not_later(tmp_path):
    path = tmp_path / "old.rfa"
    _write_utf16(path, "Autodesk Revit MEP 2011 (Build: 20100903_2115)".encode("utf-16-le"))
    assert rfa_saved_format_year(str(path)) == 2011
    assert family_saved_by_later_revit(str(path)) is False


def test_revit_2013_build_clock_2030_is_not_later(tmp_path):
    path = tmp_path / "revit2013.rfa"
    _write_utf16(
        path,
        "Autodesk Revit 2013 (Build: 20120221_2030(x64))".encode("utf-16-le"),
    )
    assert rfa_saved_format_year(str(path)) == 2013
    assert family_saved_by_later_revit(str(path)) is False
