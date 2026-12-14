import os
import tempfile
from pathlib import Path

from service.family_paths import (
    associated_relative_paths,
    family_title_violations,
    normalize_family_title,
    rfa_relative_with_title,
    rename_existing_files,
    rename_pairs,
    standardize_family_title,
    validate_family_title,
)


def test_validate_family_title():
    assert validate_family_title('  Door.rfa ') == 'Door'
    try:
        validate_family_title('../hack')
        raise AssertionError('expected ValueError')
    except ValueError:
        pass


def test_normalize_family_title():
    assert normalize_family_title('Valtec_VT-01') == 'VALTEC_VT.01'
    assert normalize_family_title('vm_santehnika') == 'VM_Santehnika'
    assert normalize_family_title('VALTEC_OK') == 'VALTEC_Ok'
    assert normalize_family_title('TRM Угольник переходной') == 'TRM_Угольник переходной'
    assert normalize_family_title('LG VRF Water') == 'LG_Vrf water'
    assert normalize_family_title('RFM Извещатель') == 'RFM_Извещатель'
    assert normalize_family_title('Вентилятор_канальный_D200') == 'Вентилятор канальный, D200'
    assert normalize_family_title('Клапан_обратный-ДУ50') == 'Клапан обратный, ДУ50'
    assert normalize_family_title('ADSK_Дверь') == 'ADSK_Дверь'
    assert normalize_family_title('ADSK Дверь') == 'ADSK_Дверь'
    assert normalize_family_title('EI Диффузор вытяжной') == 'EI_Диффузор вытяжной'
    assert normalize_family_title('ADSK ПереходникВоздуховодов КруглыйНаПрямоугольный') == (
        'ADSK_Переходник воздуховодов круглый на прямоугольный'
    )
    assert normalize_family_title('ADSK_M трубы') == 'ADSK_M_Трубы'
    assert normalize_family_title('ADSK_M оборудование тип') == 'ADSK_M_Оборудование тип'
    assert normalize_family_title('RBZ_Уго 2d узел дип') == 'RBZ_УГО_Узел 2D дип'
    assert normalize_family_title('RBZ_уго, R3 MC') == 'RBZ_УГО_R3, MC'
    assert normalize_family_title('Проводной датчик') == 'Датчик проводной'
    assert normalize_family_title('TRM_Насосная группа прямого контура') == (
        'TRM_Группа насосная прямого контура'
    )
    assert normalize_family_title('ADSK_Фасонная часть пп крестовина') == (
        'ADSK_Часть фасонная пп крестовина'
    )
    assert normalize_family_title('Клапан обратный') == 'Клапан обратный'
    assert normalize_family_title('Беспроводной комнатный датчик') == (
        'Датчик беспроводной комнатный'
    )
    assert normalize_family_title(
        'TRM_Мембранные расширительные баки для систем отопления'
    ) == 'TRM_Баки мембранные расширительные для систем отопления'
    assert normalize_family_title('ADSK_Условный вложенный лист прокат') == (
        'ADSK_Лист условный вложенный прокат'
    )
    assert normalize_family_title('Полнопроходной шаровой кран rommer') == (
        'Кран полнопроходной шаровой rommer'
    )
    assert normalize_family_title(
        'TRM_Циркуляционный, НАСОС ROMMER PROFI'
    ) == 'TRM_Насос циркуляционный, ROMMER PROFI'
    assert normalize_family_title(
        'VALTEC_V tc.540.н шрвв шкаф коллекторный встраиваемый высокий'
    ) == 'VALTEC_Шкаф коллекторный встраиваемый высокий шрвв, VTc.540.H'
    assert normalize_family_title('VALTEC_Vt.012 клиновая задвижка') == (
        'VALTEC_Задвижка клиновая, VT.012'
    )
    assert normalize_family_title(
        'VALTEC_Клапан запорно регулировочный, VT.042.G'
    ) == 'VALTEC_Клапан запорно регулировочный, VT.042.G'
    assert normalize_family_title('VALTEC_Блок коллекторный v, Tc.588.EMNX') == (
        'VALTEC_Блок коллекторный, VTc.588.EMNX'
    )
    assert normalize_family_title('VALTEC_Vrs25 4 180 насос циркуляционный') == (
        'VALTEC_Насос циркуляционный, VRS.25-4-180'
    )
    assert normalize_family_title('VALTEC_Vlf 15u счетчик водяной со сгонами') == (
        'VALTEC_Счетчик водяной со сгонами, VLF-15U'
    )
    assert normalize_family_title('VALTEC_Vt.020.n') == (
        'VALTEC_Клапан настроечный прямой, VT.020.N'
    )
    assert normalize_family_title('VALTEC_R.400') == (
        'VALTEC_Воздухоотводчик ручной радиаторный, R.400'
    )
    assert normalize_family_title('VALTEC_VT.245.N') == (
        'VALTEC_Кран шаровой муфтовый с дренажем и воздухоотводчиком, VT.245.N'
    )
    assert normalize_family_title(
        'VALTEC_V tc 594 emnx 0603 коллекторный блок'
    ) == 'VALTEC_Блок коллекторный, VTc.594.EMNX.0603'
    assert normalize_family_title(
        'VALTEC_V.f.t.r бак мембранный расширительный для отопит. систем'
    ) == 'VALTEC_Бак мембранный расширительный для отопит. систем, VT.F.R'
    assert normalize_family_title('Vt.020.n') == 'VALTEC_Клапан настроечный прямой, VT.020.N'
    assert normalize_family_title('NED_A 1 irned m') == (
        'NED_Секция фильтрования нагрева и вентилятора прямо, AIRNED-M A1'
    )
    assert normalize_family_title('NED_Voc ned') == 'NED_Вентилятор осевой подпора, VOC'
    assert normalize_family_title('NED_Frp, LITENED') == 'NED_Фильтр карманный, LITENED FRP'
    assert normalize_family_title('NED_Spn, 332') == 'NED_Плита опорная, SPN 332'
    g2 = normalize_family_title('NED_G2, AIRNED 6.1 8.1')
    assert g2 == (
        'NED_Секция рекуператора с промежуточным теплоносителем вытяжная, AIRNED-R G2 6.1 8.1'
    )
    assert normalize_family_title(g2) == g2
    assert normalize_family_title('VALTEC_Obratka, VTc.505.SS') == (
        'VALTEC_Коллектор из нержавеющей стали обратный, VTc.505.SS'
    )
    assert normalize_family_title('VALTEC_Podacha, VTc.505.SS') == (
        'VALTEC_Коллектор из нержавеющей стали подающий, VTc.505.SS'
    )
    assert normalize_family_title('EI_Гост 17376 2001 тройник переходной') == (
        'EI_Тройник переходной, ГОСТ 17376-2001'
    )
    assert normalize_family_title('EI_Гост 17375 01 отвод крутоизогнутый') == (
        'EI_Отвод крутоизогнутый, ГОСТ 17375-2001'
    )
    assert normalize_family_title('EI_Гост 10379 11 эллиптическая заглушка') == (
        'EI_Заглушка эллиптическая, ГОСТ 17379-2001'
    )
    assert normalize_family_title('EI_Обозначение оси 8 ММ') == 'EI_Обозначение оси 8мм'
    assert normalize_family_title('EI_Обозначение оси 8мм') == 'EI_Обозначение оси 8мм'
    assert normalize_family_title('valtec_клапан') == 'VALTEC_Клапан'
    assert 'ГОСТ 12820-80' in normalize_family_title(
        'ADSK_Деталь стальная сварная фланец исполнение, 1 ГОСТ12820 80'
    )
    assert normalize_family_title('VM_Диффузор 4апн-ксд вытяжка') == (
        'VM_Диффузор вытяжка, 4АПН-КСД'
    )
    assert normalize_family_title(
        'Воздухораспределитель со статической камерой 1впс-c приточный'
    ) == 'Воздухораспределитель со статической камерой приточный, 1ВПС-C'
    assert normalize_family_title('NED_Заслонка вертикальная, AIRNED-R K1') == (
        'NED_Заслонка вертикальная, AIRNED-R K1'
    )
    assert normalize_family_title('RBZ_УГО_Узел дип+ти, 2D') == 'RBZ_УГО_Узел 2D, ДИП+ТИ'
    assert normalize_family_title(
        'Ферма стропильные стальные, 18М ГОСТ 27579 88'
    ) == 'Ферма стропильные стальные 18м, ГОСТ 27579-88'
    assert normalize_family_title('EI_Ось 18 м') == 'EI_Ось 18м'
    assert normalize_family_title('Диффузор xyz_01 приточный') == 'Диффузор приточный, XYZ_01'
    assert normalize_family_title('Клапан a;12b прямой') == 'Клапан прямой, A;12B'
    assert normalize_family_title('Зонт круглый по т.с., 5.904 51') == (
        'Зонт круглый по т.с., 5.904 51'
    )
    assert normalize_family_title('Клапан_обратный-ДУ50') == 'Клапан обратный, ДУ50'


def test_family_title_violations():
    assert family_title_violations('EI_Диффузор вытяжной') == []
    assert family_title_violations('ADSK_M_Трубы') == []
    assert family_title_violations('Датчик проводной') == []
    assert 'prefix_separator' in family_title_violations('ADSK Дверь')
    assert 'prefix_separator' in family_title_violations('ADSK_M трубы')
    assert 'internal_capital' in family_title_violations('ADSK ПереходникВоздуховодов')
    assert 'other_capital' in family_title_violations('Клапан Обратный')
    assert 'suffix_separator' in family_title_violations('Клапан обратный ДУ50')
    assert 'first_word_not_noun' in family_title_violations('Проводной датчик')
    assert standardize_family_title('RBZ Марка Электрооборудование') == 'RBZ_Марка электрооборудование'
    assert standardize_family_title('Проводной датчик') == 'Датчик проводной'


def test_associated_and_rename_pairs():
    old = 'cat/ADSK_Door.rfa'
    assert 'cat/ADSK_Door.jpg' in associated_relative_paths(old)
    assert 'cat/ADSK_Door.txt' in associated_relative_paths(old)
    assert 'cat/ADSK_Door.ifc4' in associated_relative_paths(old)
    assert rfa_relative_with_title(old, 'NewDoor') == 'cat/NewDoor.rfa'
    pairs = dict(rename_pairs(old, 'NewDoor'))
    assert pairs['cat/ADSK_Door.rfa'] == 'cat/NewDoor.rfa'
    assert pairs['cat/ADSK_Door.txt'] == 'cat/NewDoor.txt'


def test_rename_existing_sidecars():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / 'cat').mkdir()
        (root / 'cat' / 'Old.rfa').write_bytes(b'rfa')
        (root / 'cat' / 'Old.jpg').write_bytes(b'jpg')
        (root / 'cat' / 'Old.txt').write_text('catalog', encoding='utf-8')
        renamed = rename_existing_files(str(root), 'cat/Old.rfa', 'New')
        assert (root / 'cat' / 'New.rfa').is_file()
        assert (root / 'cat' / 'New.jpg').is_file()
        assert (root / 'cat' / 'New.txt').is_file()
        assert not (root / 'cat' / 'Old.rfa').exists()
        assert {item['to'] for item in renamed} == {'cat/New.rfa', 'cat/New.jpg', 'cat/New.txt'}


def test_rename_case_only_same_parent():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / 'Door.rfa').write_bytes(b'rfa')
        renamed = rename_existing_files(str(root), 'Door.rfa', 'door')
        names = {path.name for path in root.iterdir()}
        assert 'door.rfa' in names or 'Door.rfa' in names
        if os.name != 'nt':
            assert (root / 'door.rfa').is_file()
            assert renamed and renamed[0]['to'] == 'door.rfa'


def test_rename_case_only_on_insensitive_fs():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / 'Valtec_Pipe.rfa').write_bytes(b'rfa')
        renamed = rename_existing_files(str(root), 'Valtec_Pipe.rfa', 'VALTEC_Pipe')
        names = {path.name for path in root.iterdir()}
        assert 'VALTEC_Pipe.rfa' in names or 'Valtec_Pipe.rfa' in names
        if os.name != 'nt':
            assert (root / 'VALTEC_Pipe.rfa').is_file()
            assert renamed and renamed[0]['to'] == 'VALTEC_Pipe.rfa'
