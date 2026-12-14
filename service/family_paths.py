import os
import re
from pathlib import Path

_RFA_SUFFIX = re.compile(r'\.rfa$', re.IGNORECASE)
_BAD_TITLE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
SIDECAR_SUFFIXES = ('.jpg', '.jpeg', '.png', '.txt', '.ifc', '.ifc4')
_VENDOR_FOLD = {
    'valtec': 'VALTEC',
    'vm': 'VM',
    'ned': 'NED',
}

# PREFIX_Noun rest, SUFFIX  — RBG was specified; the library uses RBZ.
FAMILY_NAME_PREFIXES = (
    'ADSK', 'EI', 'RBG', 'RBZ', 'MV', 'VM',
    'TRM', 'VALTEC', 'RFM', 'LG', 'NED',
)
FAMILY_NAME_COMPOUND_TAILS = {
    'ADSK': ('M',),
    'RBZ': ('УГО', 'Уго'),
}
_PREFIX_PATTERN = '|'.join(sorted(FAMILY_NAME_PREFIXES, key=len, reverse=True))
_PREFIX_HEAD = re.compile(
    rf'^(?P<prefix>{_PREFIX_PATTERN})(?P<sep>_|\s+|-|)(?P<rest>.*)$',
    re.IGNORECASE,
)
_CAMEL = re.compile(
    r'(?<=[а-яёa-z])(?=[А-ЯЁA-Z])|(?<=[А-ЯЁA-Z])(?=[А-ЯЁA-Z][а-яёa-z])'
)
_ADJECTIVE_END = re.compile(
    r'(ный|ной|ский|цкий|ый|ой|ая|ое|ые)$',
    re.IGNORECASE,
)
VIOLATION_LABELS = {
    'prefix_separator': 'prefix not followed by _',
    'prefix_case': 'prefix not in canonical case',
    'body_underscore': 'underscore used outside the prefix',
    'noun_capital': 'first word is not Noun (capital then lowercase)',
    'other_capital': 'a later body word starts with a capital letter',
    'internal_capital': 'CamelCase / internal capital in a body word',
    'suffix_separator': 'numbers/acronyms at the end are not after a comma',
    'first_word_not_noun': 'first word looks like an adjective or acronym, not a noun',
}


def validate_family_title(title: str) -> str:
    name = (title or '').strip()
    if not name or name in ('.', '..') or _BAD_TITLE.search(name):
        raise ValueError('title must be a file name without path characters')
    if _RFA_SUFFIX.search(name):
        name = _RFA_SUFFIX.sub('', name)
    if not name:
        raise ValueError('title is required')
    return name


def split_known_prefix(name: str) -> tuple[str | None, str, str]:
    """Return (canonical_prefix or None, separator, remainder)."""
    match = _PREFIX_HEAD.match(name.strip())
    if not match:
        return None, '', name.strip()
    rest = match.group('rest')
    sep = match.group('sep')
    if sep == '' and rest[:1].isalpha() and ord(rest[0]) < 128:
        return None, '', name.strip()
    prefix = match.group('prefix').upper()
    tails = {item.upper() for item in FAMILY_NAME_COMPOUND_TAILS.get(prefix, ())}
    rest_stripped = rest.lstrip(' _-')
    head, remainder = _split_once(rest_stripped)
    head_key = head.strip('.,;:').upper()
    if head_key in tails:
        leftover = remainder
        if head.endswith((',', '.', ';', ':')) and leftover:
            leftover = leftover.lstrip()
        prefix = f'{prefix}_{head_key}'
        return prefix, '_', leftover
    return prefix, sep, rest


def _split_once(text: str) -> tuple[str, str]:
    parts = re.split(r'[\s_]+', (text or '').strip(), maxsplit=1)
    if not parts or not parts[0]:
        return '', ''
    if len(parts) == 1:
        return parts[0], ''
    return parts[0], parts[1]


_LABEL_PUNCT = frozenset('-+.:;_')
_LABEL_PUNCT_RE = re.compile(r'[-+.:;_]')
_PURE_NUMERIC_HYPHEN = re.compile(r'^\d+(?:[.,]\d+)?(?:-\d+)*$')


def _cyrillic_prose_word(part: str) -> bool:
    letters = ''.join(char for char in part if char.isalpha())
    if len(letters) < 4 or any(char.isdigit() for char in part):
        return False
    if not re.search(r'[А-Яа-яЁё]', part):
        return False
    return bool(re.search(r'[аеёиоуыэюя]', part.lower()))


def is_manufacturer_label_token(token: str) -> bool:
    """SKU / series mark. May include '-', '+', '.', ':', ';' and '_'."""
    if not token:
        return False
    if is_2d_token(token) or is_dimension_token(token):
        return False
    core = token.strip('()[]{}')
    low = core.lower()
    if low in {'мм', 'гост', 'gost'} or _canonical_unit(low) or is_dimension_token(core):
        return False
    if low.startswith('гост') or low.startswith('gost'):
        return False
    if _PURE_NUMERIC_HYPHEN.fullmatch(core):
        return False
    if re.fullmatch(r'(?:[А-Яа-яЁё]{1,3}\.)+[А-Яа-яЁё]{1,3}\.?', core):
        return False
    if not _LABEL_PUNCT_RE.search(core):
        return False
    parts = [part for part in re.split(r'[-+.:;_]+', core) if part]
    if not parts or any(_cyrillic_prose_word(part) for part in parts):
        return False
    return bool(re.search(r'[A-Za-zА-Яа-яЁё0-9]', core))


def _format_label(token: str) -> str:
    # ':' is a label mark but illegal in Windows file names.
    text = (token or '').replace(':', '.')
    return ''.join(char.upper() if char.isalpha() else char for char in text)


_DIM_TOKEN = re.compile(
    r'^(?P<head>[A-Za-zА-Яа-яЁё]*)(?P<num>\d+(?:[.,]\d+)?)(?:\s*)(?P<unit>мм|mm|м|m)$',
    re.I,
)


def _canonical_unit(unit: str) -> str | None:
    low = (unit or '').strip().lower()
    if low in {'мм', 'mm'}:
        return 'мм'
    if low in {'м', 'm'}:
        return 'м'
    return None


def is_2d_token(token: str) -> bool:
    return token.strip('()[]{}').upper() == '2D'


def format_2d_token(token: str) -> str:
    return '2D' if is_2d_token(token) else token


def parse_dimension_token(token: str) -> str | None:
    """Number+unit kept in the body as '8мм' / '18м' (no space, unit lowercase)."""
    core = (token or '').strip('()[]{}')
    match = _DIM_TOKEN.fullmatch(core)
    if not match:
        return None
    unit = _canonical_unit(match.group('unit'))
    if not unit:
        return None
    return f'{match.group("head").lower()}{match.group("num")}{unit}'


def is_dimension_token(token: str) -> bool:
    return parse_dimension_token(token) is not None


def is_suffix_token(token: str) -> bool:
    if is_2d_token(token) or is_dimension_token(token):
        return False
    if is_manufacturer_label_token(token):
        return True
    core = (token or '').strip('()[]{}.,;:+')
    if not core:
        return False
    if _canonical_unit(core) or is_dimension_token(core):
        return False
    if any(char.isdigit() for char in core):
        return True
    letters = [char for char in core if char.isalpha()]
    return len(letters) >= 2 and core == core.upper()


def _title_noun(word: str) -> str:
    if not word:
        return word
    return word[0].upper() + word[1:].lower()


def _looks_like_adjective(word: str) -> bool:
    if not word or not word[0].isalpha():
        return False
    if is_suffix_token(word) or len(word) <= 1:
        return False
    return bool(_ADJECTIVE_END.search(word))


def _looks_like_noun(word: str) -> bool:
    if not word or not word[0].isalpha():
        return False
    if is_suffix_token(word) or len(word) == 1:
        return False
    if _looks_like_adjective(word):
        return False
    return True


def _is_body_marker(word: str) -> bool:
    return is_2d_token(word) or is_dimension_token(word)


def _promote_first_noun(body: list[str], suffix: list[str]) -> tuple[list[str], list[str]]:
    """If the body starts with an adjective, move the first noun after the prefix."""
    if not body:
        return body, suffix
    lead: list[str] = []
    work = list(body)
    while work and _is_body_marker(work[0]):
        lead.append(work.pop(0))
    if not work:
        return body, suffix

    def with_markers(promoted: list[str]) -> list[str]:
        if not lead:
            return promoted
        return [promoted[0], *lead, *promoted[1:]] if promoted else lead

    if _looks_like_noun(work[0]) or not _looks_like_adjective(work[0]):
        return with_markers(work), suffix
    for index, word in enumerate(work):
        if _looks_like_noun(word):
            return with_markers([word, *work[:index], *work[index + 1:]]), suffix
    for index, word in enumerate(suffix):
        core = word.strip('()[]{}')
        if any(char.isdigit() for char in core):
            continue
        letters = ''.join(char for char in core if char.isalpha())
        if core == core.upper() and len(letters) <= 4:
            continue
        candidate = _title_noun(core)
        if not _looks_like_noun(candidate):
            continue
        new_suffix = suffix[:index] + suffix[index + 1:]
        return with_markers([candidate, *work]), new_suffix
    return with_markers(work), suffix


_VALTEC_SERIES = {
    'c': 'VTc',
    'r': 'VTr',
    'i': 'VTi',
    'p': 'VTp',
    'm': 'VTm',
}
_VALTEC_SKU_WORDS = {
    'bg', 'bs', 'combi', 'dual', 'ecomix', 'emn', 'emnx', 'gbc', 'gla',
    'icbox', 'inh', 'ins', 'ivcm', 'nrc', 'ner', 'picv', 'sg', 'sl', 'ss',
    'thermomix', 'valmix',
}
_CYR_TO_LAT = str.maketrans(
    'АВЕКМНОРСТХавекмнорстх',
    'ABEKMHOPCTXabekmhopctx',
)
_VALTEC_SKU_HEAD = re.compile(
    r'^(VTc|VTr|VTi|VTp|VTm|VT|VRS|VLF|VHM|TCY|R)\b'
)
# Official valtec.ru names for article-only families (noun-first body, extra suffix).
_VALTEC_SKU_TITLES = {
    'R.400': ('Воздухоотводчик ручной радиаторный', ()),
    'VT.020.N': ('Клапан настроечный прямой', ()),
    'VT.020.NER': ('Клапан настроечный прямой с переходом на евроконус', ()),
    'VT.041.G': ('Регулятор перепада давления', ()),
    'VT.042.G': ('Клапан запорно регулировочный настроечный', ()),
    'VT.043.G': ('Регулятор перепада давления регулируемый', ()),
    'VT.054.N': ('Клапан балансировочный с ручной настройкой', ()),
    'VT.245.N': ('Кран шаровой муфтовый с дренажем и воздухоотводчиком', ()),
    'VT.502.N': ('Воздухоотводчик автоматический самоуплотняющийся', ()),
    'VT.806.N': ('Кран шаровой для подключения манометра', ()),
    'VT.TM40.D': ('Манометр индикатор с нижним подключением', ()),
    'VT.TM40.VC': ('Манометр индикатор с верхним подключением', ()),
    'VT.TM50.D': ('Манометр индикатор с нижним подключением', ()),
    'VTc.510.BS.SG': ('Коллектор из стали с межосевым расстоянием выходов 100 мм', ()),
    'VTc.510.SS.06': ('Коллектор из нержавеющей стали', ('DN25',)),
    'VTc.510.SS.08': ('Коллектор из нержавеющей стали', ('DN40',)),
    'VTc.505.SS': ('Коллектор из нержавеющей стали', ()),
    'VTc.530.N': ('Тройник коллекторный для воздухоотводчика и дренажа', ()),
    'VTc.531.N': ('Отвод коллекторный латунный', ()),
    'VTc.560.NE': ('Коллектор латунный', ()),
    'VT.502.NA': ('Воздухоотводчик автоматический с боковым подключением', ()),
}


def _token_is_valtec_sku_fragment(token: str) -> bool:
    if not token:
        return False
    if re.search(r'[А-Яа-яЁё]{2,}', token):
        return False
    if re.fullmatch(r'[A-Za-z]+', token):
        lower = token.lower()
        if lower in _VALTEC_SKU_WORDS:
            return True
        return len(token) <= 3
    return bool(re.fullmatch(r'[A-Za-zА-Яа-яЁё0-9.\-()/]+', token))


def _count_valtec_sku_tokens(tokens: list[str]) -> int:
    count = 0
    for token in tokens:
        if not _token_is_valtec_sku_fragment(token):
            break
        count += 1
    return count


def _sku_segment(part: str) -> str:
    mapped = (part or '').translate(_CYR_TO_LAT)
    return ''.join(char.upper() if char.isalpha() else char for char in mapped)


def _dot_join_sku(rest: str) -> str:
    cleaned = re.sub(r'[,\s]+', '.', (rest or '').strip(' .,'))
    cleaned = re.sub(r'\.+', '.', cleaned).strip('.')
    if not cleaned:
        return ''
    return '.'.join(_sku_segment(part) for part in cleaned.split('.') if part)


def _canonical_valtec_sku(tokens: list[str]) -> str | None:
    if not tokens:
        return None
    first = tokens[0].replace(',', '')
    if re.match(r'^vt(?![srlihm])', first, re.I) and '-' in first:
        first = first.replace('-', '.')
    lower = first.lower()
    rest_tokens = tokens[1:]

    if re.fullmatch(r'v\.f\.t\.r', first, re.I):
        return 'VT.F.R'
    if re.fullmatch(r'vt\.a\.r', first, re.I):
        return 'VT.AR'
    glued_series = re.fullmatch(r'(vtc|vtr|vti|vtp|vtm)\.(.+)', first, re.I)
    if glued_series and not rest_tokens:
        series = _VALTEC_SERIES[glued_series.group(1)[2].lower()]
        tail = _dot_join_sku(glued_series.group(2))
        return f'{series}.{tail}' if tail else None

    vrs = re.fullmatch(r'vrs(\d+)', first, re.I)
    if vrs and len(rest_tokens) >= 2:
        return f'VRS.{vrs.group(1)}-{_sku_segment(rest_tokens[0])}-{rest_tokens[1]}'
    if lower == 'vrs' and rest_tokens:
        pump = re.fullmatch(r'(\d+)([a-z]*)', rest_tokens[0], re.I)
        if pump and len(rest_tokens) >= 2 and rest_tokens[1].isdigit():
            series = pump.group(1) + pump.group(2).upper()
            extra = f'-{rest_tokens[2]}' if len(rest_tokens) > 2 else ''
            return f'VRS.{series}-{_sku_segment(rest_tokens[1])}{extra}'
        return 'VRS.' + _dot_join_sku(' '.join(rest_tokens))

    if lower == 'vlf' and rest_tokens:
        parts = list(rest_tokens)
        extra = ''
        if parts and re.fullmatch(r'\d+(?:\(\d+\))?', parts[-1]):
            extra = '-' + parts.pop()
        return 'VLF-' + '-'.join(_sku_segment(part) for part in parts) + extra
    if lower == 'vhm' and rest_tokens:
        return 'VHM-' + '-'.join(_sku_segment(part) for part in rest_tokens)
    if lower == 'tcy' and rest_tokens:
        return 'TCY-' + '-'.join(_sku_segment(part) for part in rest_tokens)

    match = re.fullmatch(r'r\.(\d+)', first, re.I)
    if match and not rest_tokens:
        return f'R.{match.group(1)}'

    if lower == 'v' and rest_tokens:
        split = re.match(r'^t([cripm])[.\s]*(.*)$', rest_tokens[0], re.I)
        if split:
            series = _VALTEC_SERIES[split.group(1).lower()]
            tail = _dot_join_sku(' '.join([split.group(2), *rest_tokens[1:]]))
            return f'{series}.{tail}' if tail else None

    if re.match(r'^vt\b', first, re.I):
        if lower == 'vt':
            tail = _dot_join_sku(' '.join(rest_tokens))
        else:
            tail = _dot_join_sku(first[2:].lstrip('.') + ' ' + ' '.join(rest_tokens))
        return f'VT.{tail}' if tail else None
    return None


def _is_canonical_valtec_sku(word: str) -> bool:
    return bool(word and _VALTEC_SKU_HEAD.match(word))


def _looks_like_model_code(word: str) -> bool:
    if not word or not word.isalpha() or not 3 <= len(word) <= 6:
        return False
    vowels = sum(1 for char in word.lower() if char in 'аеёиоуыэюяaeiouy')
    return vowels == 0


def _defer_latin_model_codes(body: list[str]) -> list[str]:
    codes = []
    rest = []
    leading = True
    for word in body:
        if leading and _looks_like_model_code(word) and word.lower() not in _VALTEC_SKU_WORDS:
            codes.append(word)
            continue
        leading = False
        rest.append(word)
    if not rest:
        return body
    return rest + codes


def _restructure_valtec(body: list[str], suffix: list[str]) -> tuple[list[str], list[str]]:
    """Move a confirmed Valtec article code to the suffix and put the noun first."""
    sku = None
    new_body = body
    new_suffix = suffix

    leading = _count_valtec_sku_tokens(body)
    if leading:
        candidate = _canonical_valtec_sku(body[:leading])
        if candidate:
            sku = candidate
            new_body = body[leading:]
            new_suffix = suffix[:]

    if sku is None and body and all(_token_is_valtec_sku_fragment(token) for token in body):
        combined = body + suffix
        leading = _count_valtec_sku_tokens(combined)
        candidate = _canonical_valtec_sku(combined[:leading])
        if candidate:
            sku = candidate
            new_body = combined[leading:]
            new_suffix = []

    if sku is None:
        trail = 0
        while trail < len(body) and _token_is_valtec_sku_fragment(body[-(trail + 1)]):
            trail += 1
        suffix_head = _count_valtec_sku_tokens(suffix)
        sku_tokens = body[len(body) - trail:] + suffix[:suffix_head]
        candidate = _canonical_valtec_sku(sku_tokens)
        if candidate:
            sku = candidate
            new_body = body[:len(body) - trail]
            new_suffix = suffix[suffix_head:]

    if not sku:
        return _promote_first_noun(body, suffix)

    new_suffix = [token for token in new_suffix if token.upper() != sku.upper()]
    if not new_body:
        new_body = [sku]
    else:
        new_body = _defer_latin_model_codes(new_body)
        new_suffix.append(sku)
        new_body, new_suffix = _promote_first_noun(new_body, new_suffix)
    return _apply_valtec_sku_title(sku, new_body, new_suffix)


def _valtec_sku_title_entry(sku: str):
    if sku in _VALTEC_SKU_TITLES:
        return _VALTEC_SKU_TITLES[sku]
    parts = sku.rsplit('.', 1)
    if len(parts) == 2 and parts[1].isdigit():
        return _VALTEC_SKU_TITLES.get(parts[0])
    return None


def _apply_valtec_sku_title(
    sku: str, body: list[str], suffix: list[str]
) -> tuple[list[str], list[str]]:
    latin = {
        'obratka': 'обратный',
        'podacha': 'подающий',
    }
    if len(body) == 1 and body[0].lower() in latin:
        entry = _valtec_sku_title_entry(sku)
        phrase = (entry[0] if entry else 'Коллектор') + ' ' + latin[body[0].lower()]
        extra = entry[1] if entry else ()
        words = phrase.replace('-', ' ').split()
        new_suffix = [token for token in extra if token]
        new_suffix.extend(token for token in suffix if token.upper() != sku.upper())
        new_suffix.append(sku)
        return _promote_first_noun(words, new_suffix)
    if len(body) != 1 or not _is_canonical_valtec_sku(body[0]):
        return body, suffix
    entry = _valtec_sku_title_entry(sku)
    if not entry:
        return body, suffix
    phrase, extra = entry
    words = phrase.replace('-', ' ').split()
    new_suffix = [token for token in extra if token]
    new_suffix.extend(token for token in suffix if token.upper() != sku.upper())
    new_suffix.append(sku)
    return _promote_first_noun(words, new_suffix)


_NED_AIRNED_SECTIONS = {
    'A1': 'Секция фильтрования нагрева и вентилятора прямо',
    'A2': 'Секция фильтрования нагрева и вентилятора вверх',
    'B1': 'Секция гибкой вставки',
    'B2': 'Секция гибкой вставки',
    'C1': 'Секция водяного охлаждения',
    'E1': 'Секция электрического нагрева',
    'F1': 'Секция фильтрования',
    'F3': 'Секция смешения и фильтрования',
    'F4': 'Секция забора воздуха сверху и фильтрования',
    'F11': 'Секция фильтрования',
    'G1': 'Секция рекуператора с промежуточным теплоносителем приточная',
    'G2': 'Секция рекуператора с промежуточным теплоносителем вытяжная',
    'H05': 'Секция шумоглушения',
    'H1': 'Секция шумоглушения',
    'H105': 'Секция шумоглушения укороченная',
    'H2': 'Секция шумоглушения удлинённая',
    'K1': 'Заслонка вертикальная',
    'K2': 'Заслонка горизонтальная',
    'K7': 'Заслонка боковая',
    'K1U': 'Заслонка торцевая утепленная',
    'K2U': 'Заслонка верхняя утепленная',
    'N1': 'Секция водяного нагрева',
    'N2': 'Секция фильтрования и водяного нагрева',
    'N3': 'Секция смешения фильтрования и водяного нагрева',
    'N5': 'Секция фильтрования и водяного нагрева',
    'P0': 'Панель торцевая глухая',
    'P1': 'Панель торцевая с гибкой вставкой',
    'P2': 'Панель торцевая верхняя с гибкой вставкой',
    'P5': 'Панель торцевая без гибкой вставки',
    'P7': 'Панель боковая с гибкой вставкой',
    'R1': 'Секция пластинчатого рекуператора',
    'R2': 'Секция роторного регенератора',
    'R3': 'Секция пластинчатого рекуператора',
    'R1R3': 'Секция пластинчатого рекуператора',
    'S1': 'Секция смешения',
    'S2': 'Секция смешения двухэтажная',
    'S3': 'Секция разделительная входа резервного вентилятора',
    'S4': 'Секция разделительная выхода резервного вентилятора',
    'S7': 'Секция смешения',
    'T1': 'Секция водяного нагрева и водяного охлаждения',
    'T2': 'Секция водяного нагрева и фреонового охлаждения',
    'T3': 'Секция фильтрования нагрева и водяного охлаждения',
    'T4': 'Секция фильтрования нагрева и фреонового охлаждения',
    'T5': 'Секция фильтрования нагрева и водяного охлаждения',
    'T6': 'Секция фильтрования нагрева и фреонового охлаждения',
    'U1': 'Секция увлажнения',
    'U1.1': 'Секция увлажнения',
    'U2': 'Секция увлажнения',
    'U23': 'Секция увлажнения',
    'V1': 'Секция вентилятора прямо',
    'V2': 'Секция вентилятора вверх',
    'Z1': 'Секция промежуточная',
    'Z2': 'Секция забора воздуха сверху',
}
_NED_LITENED_OVERRIDE = {
    'G1': 'Вентилятор с выхлопом прямо',
    'G2': 'Вентилятор с выхлопом вверх',
    'VRS': 'Вентилятор шумоизолированный',
}
_NED_PRODUCTS = {
    'CHR': 'Заслонка регулирующая',
    'EA': 'Нагреватель электрический',
    'FH': 'Фильтр',
    'FRC': 'Фильтр кассетный',
    'FRP': 'Фильтр карманный',
    'FRU': 'Фильтр карманный укороченный',
    'FRPDM': 'Фильтр карманный',
    'FRPM': 'Фильтр карманный',
    'FRUDM': 'Фильтр карманный укороченный',
    'FRUM': 'Фильтр карманный укороченный',
    'LB': 'Секция бактерицидная',
    'RF': 'Охладитель фреоновый',
    'RW': 'Охладитель водяной',
    'VR': 'Вентилятор радиальный',
    'VRN': 'Вентилятор радиальный',
    'VRS': 'Вентилятор шумоизолированный',
    'WH': 'Нагреватель водяной',
    'TOS': 'Клапан обратный',
    'KVR': 'Вентилятор канальный радиальный',
    'KWH': 'Нагреватель водяной канальный',
    'KRF': 'Охладитель фреоновый канальный',
    'KRW': 'Охладитель водяной канальный',
    'KEA': 'Нагреватель электрический канальный',
    'KNK': 'Шумоглушитель канальный',
    'KFC': 'Фильтр кассетный канальный',
    'KFP': 'Фильтр карманный канальный',
    'KCH': 'Заслонка регулирующая канальная',
    'KON': 'Клапан обратный канальный',
    'HTK': 'Хомут быстроразъемный',
    'VOC': 'Вентилятор осевой подпора',
    'VOP': 'Вентилятор крышный осевой подпора',
    'SPN': 'Плита опорная',
    'GBA': 'Чиллер моноблочный с воздушным охлаждением конденсатора',
    'NKA': 'Чиллер с воздушным охлаждением конденсатора',
    'CB': 'Секция подмеса сбоку',
    'CV': 'Секция подмеса сверху',
    'NCU': 'Секция',
    'NK': 'Шумоглушитель',
    'PS': 'Секция промежуточная',
    'PSD': 'Секция промежуточная удлинённая',
    'PSK': 'Секция промежуточная',
    'P0': 'Панель торцевая глухая',
    'REC': 'Рекуператор пластинчатый',
    'REN': 'Рекуператор пластинчатый напольный',
    'REP': 'Рекуператор пластинчатый подвесной',
    'RGP': 'Рекуператор',
    'RGV': 'Рекуператор',
    'RRS': 'Рекуператор',
    'ND': 'Установка вентиляционная',
}
_VALTEC_BARE_SKU = re.compile(
    r'^(v\s*,?\s*t[cripm]?[\s.]|vt[cripm]?\.|r\.\d)',
    re.I,
)


def _glue_ned_tokens(tokens: list[str]) -> list[str]:
    glued = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        nxt = tokens[index + 1] if index + 1 < len(tokens) else ''
        if re.fullmatch(r'[A-Za-z]', token) and re.fullmatch(r'\d+(?:\.\d+)?[A-Za-z]?', nxt):
            glued.append(token + nxt)
            index += 2
            continue
        low = token.lower().replace('-', '')
        airned = re.fullmatch(r'AIRNED(?:-([MR]))?', token.upper())
        if airned:
            glued.append(token.upper() if airned.group(1) else 'AIRNED')
            index += 1
            continue
        if low in {'irned', 'airned'}:
            glued.append('AIRNED')
        elif low == 'litened':
            glued.append('LITENED')
        elif low == 'ned':
            pass
        elif low == 'chiller':
            pass
        elif low == 'ahu':
            glued.append('AHU')
        else:
            glued.append(token)
        index += 1
    return glued


def _restructure_ned(body: list[str], suffix: list[str]) -> tuple[list[str], list[str]]:
    tokens = _glue_ned_tokens(body + suffix)
    series = None
    leftover = []
    for token in tokens:
        upper = token.upper()
        airned = re.fullmatch(r'AIRNED(?:-([MR]))?', upper)
        if airned:
            series = f'AIRNED-{airned.group(1)}' if airned.group(1) else 'AIRNED'
            continue
        if upper == 'LITENED':
            series = 'LITENED'
            continue
        leftover.append(token)
    if series == 'AIRNED':
        variant = None
        kept = []
        for token in leftover:
            if variant is None and token.upper() in {'M', 'R'} and not re.search(r'\d', token):
                variant = token.upper()
                continue
            kept.append(token)
        leftover = kept
        if variant is None and any(token in {'6.1', '7.1', '8.1'} for token in leftover):
            variant = 'R'
        if variant:
            series = f'AIRNED-{variant}'
    codes = []
    extras = []
    for token in leftover:
        if re.search(r'[А-Яа-яЁё]', token):
            continue
        key = token.upper()
        if key in _NED_AIRNED_SECTIONS or key in _NED_PRODUCTS or key in _NED_LITENED_OVERRIDE:
            codes.append(key)
        else:
            extras.append(key if re.fullmatch(r'[A-Z0-9.]+', key) else token)
    phrase = None
    if series and series.startswith('LITENED') and codes and codes[0] in _NED_LITENED_OVERRIDE:
        phrase = _NED_LITENED_OVERRIDE[codes[0]]
    elif series and series.startswith('AIRNED') and codes and codes[0] in _NED_AIRNED_SECTIONS:
        phrase = _NED_AIRNED_SECTIONS[codes[0]]
    elif codes and codes[0] in _NED_PRODUCTS:
        phrase = _NED_PRODUCTS[codes[0]]
    elif codes and codes[0] in _NED_AIRNED_SECTIONS:
        phrase = _NED_AIRNED_SECTIONS[codes[0]]
    if not phrase:
        return _promote_first_noun(body, suffix)
    words = phrase.replace('-', ' ').split()
    new_suffix = []
    if series:
        new_suffix.append(series)
    new_suffix.extend(codes)
    new_suffix.extend(extras)
    return _promote_first_noun(words, new_suffix)


def _split_word_separators(token: str) -> list[str]:
    parts: list[str] = []
    for chunk in token.split('_'):
        if not chunk:
            continue
        if is_manufacturer_label_token(chunk):
            parts.append(chunk)
            continue
        parts.extend(piece for piece in chunk.split('-') if piece)
    return parts


def _tokenize_body(text: str) -> list[str]:
    tokens: list[str] = []
    for piece in (text or '').split():
        if is_manufacturer_label_token(piece):
            tokens.append(piece)
            continue
        split_camel = _CAMEL.sub(' ', piece)
        for part in split_camel.split():
            if is_manufacturer_label_token(part):
                tokens.append(part)
            else:
                tokens.extend(_split_word_separators(part))
    return tokens


def parse_family_title(title: str) -> dict:
    raw = (title or '').strip()
    prefix, sep, rest = split_known_prefix(raw)
    work = rest if prefix is not None else raw
    if ',' in work:
        body_text, suffix_text = work.split(',', 1)
        body_tokens = _tokenize_body(body_text)
        suffix_tokens = _tokenize_body(suffix_text)
    else:
        body_tokens = _tokenize_body(work)
        suffix_tokens = []
        while len(body_tokens) > 1 and is_suffix_token(body_tokens[-1]):
            suffix_tokens.insert(0, body_tokens.pop())
    return {
        'prefix': prefix,
        'separator': sep,
        'body_tokens': body_tokens,
        'suffix_tokens': suffix_tokens,
        'raw': raw,
    }


def _underscore_is_illegal(body_raw: str) -> bool:
    for token in (body_raw or '').split():
        if '_' in token and not is_manufacturer_label_token(token):
            return True
    return False


def family_title_violations(title: str) -> list[str]:
    parsed = parse_family_title(title)
    raw = parsed['raw']
    prefix = parsed['prefix']
    violations: list[str] = []

    if prefix:
        if not raw.startswith(prefix):
            violations.append('prefix_case')
        if not raw.startswith(f'{prefix}_'):
            violations.append('prefix_separator')
        body_raw = raw.split(',', 1)[0]
        prefix_head = f'{prefix}_' if raw.startswith(f'{prefix}_') else prefix
        if body_raw.startswith(prefix_head):
            body_raw = body_raw[len(prefix_head):]
        if _underscore_is_illegal(body_raw):
            violations.append('body_underscore')
    else:
        if _underscore_is_illegal(raw.split(',', 1)[0]):
            violations.append('body_underscore')

    original_body = raw.split(',', 1)[0]
    if prefix:
        original_body = re.sub(
            rf'^{re.escape(prefix)}(_|\s+|-|)',
            '',
            original_body,
            count=1,
            flags=re.I,
        )
    if any(_CAMEL.search(word) for word in re.split(r'[\s_]+', original_body) if word):
        violations.append('internal_capital')

    body = parsed['body_tokens']
    if not body:
        violations.append('noun_capital')
        return list(dict.fromkeys(violations))

    first = body[0]
    if first != _title_noun(first) or not first[0].isupper():
        violations.append('noun_capital')
    if not _looks_like_noun(first):
        violations.append('first_word_not_noun')
    if _CAMEL.search(first):
        violations.append('internal_capital')

    for word in body[1:]:
        if word[:1].isupper() and any(char.isalpha() for char in word):
            violations.append('other_capital')
        if _CAMEL.search(word):
            violations.append('internal_capital')

    has_comma = ',' in raw
    if parsed['suffix_tokens'] and not has_comma:
        violations.append('suffix_separator')

    return list(dict.fromkeys(violations))


# Official designations confirmed on gost/docs sites for numbers used in this library.
_GOST_CANON = {
    '17376': '17376-2001',
    '17375': '17375-2001',
    '17378': '17378-2001',
    '17379': '17379-2001',
    '10704': '10704-91',
    '3262': '3262-75',
    '10379': '17379-2001',  # elliptic cap; library file uses 10379-11
    '12820': '12820-80',
}
_GOST_HEAD = re.compile(r'^(гост|gost)(.*)$', re.I)
_MM_TAIL = re.compile(r'^(.*?)(\d+(?:[.,]\d+)?)мм$', re.I)
_MM_UNIT = re.compile(r'^\d+(?:[.,]\d+)?\s*мм$', re.I)
_GOST_UNIT = re.compile(r'^ГОСТ(?:\s+\S+)?$')


def _canonical_gost(number: str, year: str | None) -> str:
    if number in _GOST_CANON:
        return _GOST_CANON[number]
    if not year:
        return number
    if len(year) == 2 and int(year) <= 30:
        year = f'20{year}'
    return f'{number}-{year}'


def _split_embedded_gost_mm(token: str) -> list[str]:
    text = (token or '').strip()
    if not text:
        return []
    match = _GOST_HEAD.match(text)
    if match and match.group(2):
        rest = match.group(2).lstrip(' -_')
        parts = ['ГОСТ']
        if rest:
            parts.extend(_split_embedded_gost_mm(rest) or [rest])
        return parts
    match = re.fullmatch(r'(\d+(?:[хx]\d+)*)(мм|mm|м|m)', text, re.I)
    if match and _canonical_unit(match.group(2)):
        return [match.group(1), match.group(2)]
    return [text]


def _glue_gost_and_mm(tokens: list[str]) -> list[str]:
    flat: list[str] = []
    for token in tokens:
        flat.extend(_split_embedded_gost_mm(token))
    glued: list[str] = []
    index = 0
    while index < len(flat):
        token = flat[index]
        if token.lower() in {'гост', 'gost'}:
            numbers = []
            cursor = index + 1
            while cursor < len(flat) and re.fullmatch(r'\d+', flat[cursor]) and len(numbers) < 2:
                numbers.append(flat[cursor])
                cursor += 1
            if numbers:
                glued.append('ГОСТ ' + _canonical_gost(numbers[0], numbers[1] if len(numbers) > 1 else None))
                index = cursor
                continue
            glued.append('ГОСТ')
            index += 1
            continue
        unit = _canonical_unit(flat[index + 1]) if index + 1 < len(flat) else None
        if re.fullmatch(r'\d+(?:[.,]\d+)?', token) and unit:
            glued.append(f'{token}{unit}')
            index += 2
            continue
        if _canonical_unit(token):
            unit = _canonical_unit(token)
            if glued and re.search(r'\d$', glued[-1].split()[-1]) and parse_dimension_token(glued[-1] + unit):
                glued[-1] = glued[-1] + unit
            else:
                glued.append(unit or token)
            index += 1
            continue
        dimension = parse_dimension_token(token)
        if dimension:
            glued.append(dimension)
            index += 1
            continue
        glued.append(token)
        index += 1
    return glued


def _format_mm_token(word: str) -> str:
    dimension = parse_dimension_token(word)
    if dimension:
        return dimension
    unit = _canonical_unit(word)
    return unit or word


def _format_body_token(word: str, first: bool) -> str:
    if word.startswith('ГОСТ'):
        return word
    if is_2d_token(word):
        return '2D'
    if parse_dimension_token(word) or _canonical_unit(word):
        return _format_mm_token(word)
    if _is_canonical_valtec_sku(word):
        return word
    if is_manufacturer_label_token(word):
        return _format_label(word)
    if first:
        return _title_noun(word)
    return word.lower()


def _format_suffix_token(word: str) -> str:
    if word.startswith('ГОСТ'):
        return word
    if is_2d_token(word):
        return '2D'
    if parse_dimension_token(word) or _canonical_unit(word):
        return _format_mm_token(word)
    if _is_canonical_valtec_sku(word):
        return word
    if is_manufacturer_label_token(word):
        return _format_label(word)
    return word


def _restore_body_markers(body: list[str], suffix: list[str]) -> tuple[list[str], list[str]]:
    """Keep 2D and number+unit measures in the body, not after the comma."""
    markers: list[str] = []
    rest: list[str] = []
    for token in suffix:
        if is_2d_token(token):
            markers.append('2D')
        elif parse_dimension_token(token):
            markers.append(parse_dimension_token(token) or token)
        else:
            rest.append(token)
    if not markers:
        return body, suffix
    seen_2d = any(is_2d_token(token) for token in body)
    new_body = list(body)
    for token in markers:
        if is_2d_token(token) and seen_2d:
            continue
        new_body.append(token)
        if is_2d_token(token):
            seen_2d = True
    return new_body, rest


def standardize_family_title(title: str) -> str:
    parsed = parse_family_title(title)
    body = parsed['body_tokens']
    suffix = parsed['suffix_tokens']
    if not body and suffix:
        body = [suffix.pop(0)]
    if not body:
        return validate_family_title(title)

    if (parsed['prefix'] or '').upper() == 'VALTEC':
        body, suffix = _restructure_valtec(body, suffix)
    elif (parsed['prefix'] or '').upper() == 'NED':
        body, suffix = _restructure_ned(body, suffix)
    else:
        body, suffix = _promote_first_noun(body, suffix)
    if not body:
        return validate_family_title(title)
    body = _glue_gost_and_mm(body)
    suffix = _glue_gost_and_mm(suffix)
    extracted = [token for token in body if token.startswith('ГОСТ ')]
    body = [token for token in body if not token.startswith('ГОСТ ')]
    suffix = extracted + suffix
    if not body:
        if extracted:
            body = [suffix.pop(0)]
        else:
            return validate_family_title(title)
    body, suffix = _promote_first_noun(body, suffix)
    kept: list[str] = []
    labels: list[str] = []
    for token in body:
        if is_manufacturer_label_token(token):
            labels.append(token)
        else:
            kept.append(token)
    if kept:
        body, suffix = kept, labels + suffix
    body, suffix = _restore_body_markers(body, suffix)
    if not body:
        return validate_family_title(title)
    if _is_canonical_valtec_sku(body[0]) or body[0].startswith('ГОСТ'):
        noun = body[0]
    else:
        noun = _format_body_token(body[0], True)
    rest = [_format_body_token(word, False) for word in body[1:]]
    core = ' '.join([noun, *rest]).strip()
    prefix = (parsed['prefix'] or '').upper()
    if prefix:
        core = f'{prefix}_{core}'
    if suffix:
        core = f'{core}, {" ".join(_format_suffix_token(token) for token in suffix)}'
    return validate_family_title(core)


def normalize_family_title(title: str) -> str:
    name = ' '.join((title or '').split())
    match = re.match(r'^([A-Za-z]+)([_\s].*)?$', name)
    if match:
        folded = _VENDOR_FOLD.get(match.group(1).lower())
        if folded:
            name = folded + (match.group(2) or '')
    if not name.upper().startswith('VALTEC') and _VALTEC_BARE_SKU.match(name):
        name = 'VALTEC_' + name
    return standardize_family_title(name)


def rfa_relative_with_title(old_relative: str, new_title: str) -> str:
    folder = os.path.dirname(old_relative.replace('\\', '/'))
    file_name = f'{new_title}.rfa'
    if not folder or folder == '.':
        return file_name
    return f'{folder}/{file_name}'


def associated_relative_paths(rfa_relative: str) -> list[str]:
    normalized = rfa_relative.replace('\\', '/')
    stem = _RFA_SUFFIX.sub('', normalized)
    paths = [normalized]
    lower_map = {path.lower(): path for path in paths}
    for suffix in SIDECAR_SUFFIXES:
        candidate = stem + suffix
        if candidate.lower() not in lower_map:
            paths.append(candidate)
            lower_map[candidate.lower()] = candidate
    return paths


def rename_pairs(old_relative: str, new_title: str) -> list[tuple[str, str]]:
    new_rfa = rfa_relative_with_title(old_relative, new_title)
    old_paths = associated_relative_paths(old_relative)
    new_paths = associated_relative_paths(new_rfa)
    return list(zip(old_paths, new_paths))


def rename_existing_files(storage_root: str, old_relative: str, new_title: str) -> list[dict]:
    root = Path(storage_root)
    renamed = []
    for old_rel, new_rel in rename_pairs(old_relative, new_title):
        src = root / old_rel.replace('/', os.sep)
        dst = root / new_rel.replace('/', os.sep)
        if not src.is_file():
            continue
        try:
            same_file = src.resolve() == dst.resolve()
        except OSError:
            same_file = False
        if not same_file and src.name.lower() == dst.name.lower() and src.parent == dst.parent:
            same_file = True
        if same_file and src.name == dst.name:
            continue
        if dst.exists() and not same_file:
            raise FileExistsError(new_rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if same_file:
            tmp = src.with_name(src.name + '.__rename__')
            os.rename(src, tmp)
            os.rename(tmp, dst)
        else:
            os.rename(src, dst)
        renamed.append({'from': old_rel, 'to': new_rel})
    return renamed
