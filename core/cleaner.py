
import re
import os
import io
import zipfile
from pathlib import Path
from typing import Literal, Optional, Set, List, Tuple, Dict
from email import policy
from email.parser import BytesParser
from email.generator import BytesGenerator
from docx import Document

# Optional: Natasha
USE_NATASHA = True
_pymorphy = None
try:
    from natasha import (
        Segmenter, MorphVocab,
        NewsEmbedding, NewsMorphTagger, NewsNERTagger, Doc
    )
    _natasha_ok = True
    _segmenter = Segmenter()
    _morph_vocab = MorphVocab()
    _emb = NewsEmbedding()
    _morph_tagger = NewsMorphTagger(_emb)
    _ner_tagger = NewsNERTagger(_emb)
except Exception:
    _natasha_ok = False
    try:
        from pymorphy2 import MorphAnalyzer
        _pymorphy = MorphAnalyzer()
    except Exception:
        _pymorphy = None

SupportedType = Literal["docx", "txt", "eml"]

# --- Whitelist (не маскировать) ---
_default_whitelist = Path(__file__).resolve().parent.parent / "whitelist.txt"
_whitelist_file = Path(os.environ.get("WHITELIST_FILE", _default_whitelist))
try:
    with open(_whitelist_file, encoding="utf-8") as f:
        WHITELIST = {line.strip().lower() for line in f if line.strip()}
except FileNotFoundError:
    WHITELIST = set()

# Токенизация и маркеры белого списка
RE_WORD = re.compile(r"\b[\w-]+\b", re.UNICODE)

def _make_wl_mark(idx: int) -> str:
    s = ""
    while True:
        idx, rem = divmod(idx, 26)
        s = chr(ord('A') + rem) + s
        if idx == 0:
            break
        idx -= 1
    return f"__WL{s}__"

RE_WL_MARK = re.compile(r"__WL[A-Z]+__")


def _lemmatize(word: str) -> str:
    w = word.lower()
    lemma = w
    try:
        if globals().get("_morph_vocab"):
            lemma = _morph_vocab.lemmatize(w)
        elif _pymorphy:
            lemma = _pymorphy.normal_forms(w)[0]
    except Exception:
        lemma = w
    return lemma


def _protect_whitelist(text: str) -> Tuple[str, Dict[str, str]]:
    markers: Dict[str, str] = {}

    def _repl(m: re.Match) -> str:
        word = m.group(0)
        lemma = _lemmatize(word)
        if word.lower() in WHITELIST or lemma in WHITELIST:
            marker = _make_wl_mark(len(markers))
            markers[marker] = word
            return marker
        return word

    return RE_WORD.sub(_repl, text), markers


RE_DEF_TERM = re.compile(r'«([^»]+)»\s*[—\-–]')


def _protect_definitions(text: str, markers: Dict[str, str]) -> Tuple[str, Dict[str, str]]:
    def _repl(m: re.Match) -> str:
        term = m.group(1)
        clean_term = _restore_whitelist(term, markers)
        marker = _make_wl_mark(len(markers))
        markers[marker] = term
        return f'«{marker}»' + m.group(0)[len(m.group(1)) + 2:]
        markers[marker] = clean_term
        return f'«{marker}»' + m.group(0)[len(term) + 2:]
    return RE_DEF_TERM.sub(_repl, text), markers


def _restore_whitelist(text: str, markers: Dict[str, str]) -> str:
    for marker, word in reversed(list(markers.items())):
        text = text.replace(marker, word)
    return text

# --- Regex patterns ---
RE_EMAIL = re.compile(r'(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b')
RE_DOMAIN_ONLY = re.compile(r'(?i)(?<!\S)@[\w.-]+\.[A-Z]{2,}(?!\S)')
RE_URL = re.compile(r'(?i)\b(?:https?://|www\.)[\w.-]+\.[A-Z]{2,}(?:/[\w./?%&=+-]*)?')
RE_PHONE = re.compile(r'(?:(?:(?:\+7|8)\s?)?\(?\d{3}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2})')
RE_PASSPORT = re.compile(r'\b\d{4}\s?\d{6}\b')
RE_SNILS = re.compile(r'\b\d{3}-\d{3}-\d{3}\s?\d{2}\b')
RE_INN_10_12 = re.compile(r'\b\d{10}\b|\b\d{12}\b')
RE_OGRNIP = re.compile(r'\b\d{15}\b')
RE_OGRN = re.compile(r'\b\d{13}\b')
RE_BIC = re.compile(r'\b\d{9}\b')
RE_RS = re.compile(r'\b\d{20}\b')
RE_CARD = re.compile(r'\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b')
RE_UUID = re.compile(r'\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b', re.I)

# Контекстные суммы
RE_AMOUNT_CTX = re.compile(r'(?i)(?P<prefix>\b(стоимость|цена|ставка|оклад|зарплат[аы]?|вознаграждение|плат[её]ж|сумма|fee|amount|budget)\b[^0-9]{0,20})(?P<num>\d{1,3}(?:[ \u00A0]?\d{3})*(?:[.,]\d{1,2})?)')

# Даты в числовых форматах (dd/mm/yy, mm.dd.yyyy и т.п.)
RE_DATE_NUMERIC = re.compile(r'\b(?:\d{1,2}[./-]\d{1,2}[./-](?:\d{2}|\d{4})|\d{4}[./-]\d{1,2}[./-]\d{1,2})(?:[T\s]\d{2}:\d{2}:\d{2})?\b')
# Даты с названиями месяцев ("дд" месяц гг)
_MONTHS = "января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"
RE_DATE_TEXT = re.compile(
    rf'(?<!\d)["«»“”]?\d{{1,2}}["«»“”]?(?:\s|\u00A0)?(?:{_MONTHS})(?:\s|\u00A0)?\d{{2,4}}\b',
    re.I,
)

# Договор/Доверенность «№ … от дд.мм.гггг»
RE_CONTRACT = re.compile(rf'(?i)\b((?:договор|контракт)|{RE_WL_MARK.pattern})\s*№\s*([A-Za-zА-Яа-я0-9\-_/]+)(\s*от\s*(\d{{2}}\.\d{{2}}\.\d{{4}}))?')
RE_POA = re.compile(rf'(?i)\b(доверенн(?:ость|ости)|{RE_WL_MARK.pattern})\s*№\s*([A-Za-zА-Яа-я0-9\-_/]+)(\s*от\s*(\d{{2}}\.\d{{2}}\.\d{{4}}))?')

# Паспорт: код подразделения ddd-ddd (в контексте)
RE_PASSPORT_DIV = re.compile(r'(?i)(код подразделения)\s*[:№]?\s*(\d{3}-\d{3})')
# Паспорт: дата выдачи
RE_PASSPORT_DATE = re.compile(r'(?i)(дата выдачи|выдан(?:а|))\s*[:]?[\s]*(\d{2}\.\d{2}\.\d{4})')
# Паспорт: орган выдачи
RE_PASSPORT_ISSUER = re.compile(r'(?i)(орган выдачи|уфмс|овд)\s*[:\-]?\s*([A-Za-zА-Яа-яё0-9 .,"«»\-]+)')

# Дата рождения (контекст)
RE_BIRTHDATE = re.compile(r'(?i)(дата рождения|рожд[.\s:]*)\s*(\d{2}\.\d{2}\.\d{4})')

# Адреса после ключевых слов
RE_ADDRESS_CTX = re.compile(
    r'(?i)(\b(?:адрес|юридический адрес|фактический адрес|почтовый адрес|адрес регистрации|адрес проживания|адрес фактического проживания|адрес места нахождения|адрес местонахождения)\b\s*[:\-–]\s*)([^\n\r]*)'
)

# Общие адресные конструкции (улица/пр-т/шоссе и номера домов/квартир)
RE_ADDRESS_GENERIC = re.compile(
    r'(?ix)'
    r'(?:\b\d{6},\s*)?'
    r'(?:(?:г\.|город)\s*[^,\n]+,\s*)?'
    r'(?:ул\.|улица|пр-?т|проспект|ш\.|шоссе|пер\.|переулок|б-р|бульвар|наб\.|набережная|пр-д|проезд|пл\.|площадь|аллея|дорога|тракт|трасса|кв-л|квартал|мкр\.|микрорайон|тупик)'
    r'\s*[^,\n]+'
    r'(?:,\s*(?:(?:д\.|дом)\s*)?\d+[\w/-]*)?'
    r'(?:,\s*(?:к\.|корп\.|корпус)\s*\d+[\w/-]*)?'
    r'(?:,\s*(?:стр\.|строение)\s*\d+[\w/-]*)?'
    r'(?:,\s*(?:кв\.|квартира|оф\.|офис|помещ\.|помещение)\s*\d+[\w/-]*)?'
)

RE_POSTAL_INDEX = re.compile(r'(?i)(почтовый\s+индекс|индекс\w*)(\s*[:№-]?\s*)(\d{6})')

# Организационно-правовые формы (Россия и Беларусь)
ORG_FORMS = [
    'Публичное акционерное общество',
    'Открытое акционерное общество',
    'Закрытое акционерное общество',
    'Акционерное общество',
    'Общество с ограниченной ответственностью',
    'Автономная некоммерческая организация',
    'Некоммерческая организация',
    'Федеральное государственное бюджетное учреждение',
    'Федеральное государственное унитарное предприятие',
    'Государственное унитарное предприятие',
    'Муниципальное унитарное предприятие',
    'Товарищество собственников жилья',
    'Жилищно-строительный кооператив',
    'Общество с дополнительной ответственностью',
    'Частное унитарное предприятие',
    'Индивидуальный предприниматель',
    'ООО', 'АО', 'ПАО', 'НАО', 'ОАО', 'ЗАО', 'АНО', 'НКО',
    'ФГУП', 'ГУП', 'МУП', 'ТСЖ', 'ЖСК', 'ФГБУ', 'ОДО', 'ЧУП', 'ИП',
    'Фонд', 'Ассоциация', 'Союз', 'ЧОП', 'Банк', 'Компания'
]
_ORG_FORMS_RE = '(?:' + '|'.join(sorted(ORG_FORMS, key=len, reverse=True)) + ')'
RE_ORG_GENERIC = re.compile(
    rf'(?i)({_ORG_FORMS_RE})\s+([«"\']?)([^"»\n]+)([»"\']?)'
)
RE_ORG_IN_QUOTES = re.compile(
    rf'(?i)({_ORG_FORMS_RE})\s+(«[^»]*(?:«[^»]*»[^»]*)*»)',
    re.UNICODE,
)
RE_ADDRESS_TOKENS = re.compile(r'(?i)\b(\d{6}|г\.|город|ул\.|улица|пр-?т|проспект|ш\.|шоссе|пер\.|переулок|б-р|бульвар|наб\.|набережная|пр-д|проезд|пл\.|площадь|кв\.|квартира|д\.|дом|корп\.|корпус|стр\.|строение)')
RE_PER_CONTEXT = re.compile(r'(?i)\b(фио|гр\.|паспорт)\b')
RE_ORG_MARKER = re.compile(rf'(?i)\b(?:{_ORG_FORMS_RE}|банк|компания)\b')
RE_FIO_INITIALS = re.compile(r'\b[А-ЯЁ][а-яё]+\s+[А-ЯЁ]\.\s?[А-ЯЁ]\.[^\S\n]?')
RE_FIO_FULL = re.compile(r'\b[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\b')
RE_FIO_SURNAME_NAME = re.compile(r'\b[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\b')

# Повторяющиеся маркеры
RE_MASKED_MULTI = re.compile(r'\[MASKED\](?:[\s,;]*\[MASKED\])+')

_MASKED = '[MASKED]'
_DATE = '[DATE]'
MASKS = {
    'EMAIL': _MASKED,
    'PHONE': _MASKED,
    'PASSPORT': _MASKED,
    'SNILS': _MASKED,
    'INN': _MASKED,
    'OGRN': _MASKED,
    'OGRNIP': _MASKED,
    'BIC': _MASKED,
    'ACC': _MASKED,
    'CARD': _MASKED,
    'AMOUNT': _MASKED,
    'NAME': _MASKED,
    'ORG': _MASKED,
    'ADDRESS': _MASKED,
    'UUID': _MASKED,
    'CONTRACT': _MASKED,
    'POA': _MASKED,
    'PASSPORT_DIV': _MASKED,
    'PASSPORT_ISSUER': _MASKED,
    'DATE': _DATE,
    'BIRTHDATE': _DATE,
    'PASSPORT_DATE': _DATE,
}

# Mapping of UI types to internal mask keys
TYPE_TO_MASKS = {
    'arbitrary_dates': {'DATE'},
    'person_names': {'NAME'},
    'organization_names': {'ORG'},
    'addresses': {'ADDRESS'},
    'emails': {'EMAIL'},
    'phones': {'PHONE'},
    'passport_data': {'PASSPORT', 'SNILS', 'PASSPORT_DIV', 'PASSPORT_DATE', 'PASSPORT_ISSUER'},
    'birth_dates': {'BIRTHDATE'},
    'organization_details': {'INN', 'OGRN', 'OGRNIP'},
    'bank_details': {'BIC', 'ACC', 'CARD', 'UUID'},
    'amounts': {'AMOUNT'},
    'contracts': {'CONTRACT'},
    'poa': {'POA'},
}
ALL_TYPES = set(TYPE_TO_MASKS.keys())

def natasha_mask(text: str, mask_keys: Set[str]) -> str:
    if not _natasha_ok:
        return text
    doc = Doc(text)
    doc.segment(_segmenter)
    doc.tag_morph(_morph_tagger)
    doc.tag_ner(_ner_tagger)
    spans = list(doc.spans)
    # Normalize
    for span in spans:
        span.normalize(_morph_vocab)
    # Replace from end to start to keep offsets
    spans_sorted = sorted(spans, key=lambda s: s.start, reverse=True)
    out = text
    for s in spans_sorted:
        value = out[s.start:s.stop]
        normalized = s.normal.lower() if getattr(s, "normal", None) else value.lower()
        lemma = normalized
        morph_vocab = globals().get("_morph_vocab")
        try:
            if morph_vocab:
                lemma = morph_vocab.lemmatize(value.lower())
            elif _pymorphy:
                lemma = _pymorphy.normal_forms(value)[0]
            else:
                raise Exception
        except Exception:
            lemma = normalized
        if normalized in WHITELIST or lemma in WHITELIST:
            continue
        if s.type == 'PER' and 'NAME' in mask_keys:
            tokens = list(s.tokens)
            tags = [getattr(t, 'tag', '') for t in tokens]
            texts = [t.text for t in tokens]
            has_surn = any('Surn' in t for t in tags)
            has_name = any('Name' in t for t in tags)
            has_patr = any('Patr' in t for t in tags)
            fio_pattern = False
            if len(tokens) == 3:
                if has_surn and has_name and has_patr:
                    fio_pattern = True
                if re.match(r'^[А-ЯЁ][а-яё]+$', texts[0]) and re.match(r'^[А-ЯЁ]\.\s?$', texts[1]) and re.match(r'^[А-ЯЁ]\.\s?$', texts[2]):
                    fio_pattern = True
            if re.match(r'^[А-ЯЁ][а-яё]+\s+[А-ЯЁ]\.\s?[А-ЯЁ]\.\s*$', value):
                fio_pattern = True
            context = out[max(0, s.start - 50): s.stop + 50]
            if fio_pattern or (has_surn and (has_name or has_patr)) or RE_PER_CONTEXT.search(context):
                out = out[:s.start] + MASKS['NAME'] + out[s.stop:]
        elif s.type == 'ORG' and 'ORG' in mask_keys:
            context = out[max(0, s.start - 50): s.stop + 50]
            if RE_ORG_MARKER.search(context):
                out = out[:s.start] + MASKS['ORG'] + out[s.stop:]
        elif s.type in ('LOC', 'GPE') and 'ADDRESS' in mask_keys:
            context = out[max(0, s.start - 50): s.stop + 50]
            if RE_ADDRESS_TOKENS.search(context):
                out = out[:s.start] + MASKS['ADDRESS'] + out[s.stop:]
    return out

def mask_legal(text: str, mask_keys: Set[str]) -> Tuple[str, List[Tuple[int, int]]]:
    exclude_dates: List[Tuple[int, int]] = []
    if 'CONTRACT' in mask_keys:
        def _contract_sub(m):
            word = m.group(1)
            prefix = word if RE_WL_MARK.match(word) else word.capitalize()
            return f"{prefix} {MASKS['CONTRACT']}" + (f" от {MASKS['DATE']}" if m.group(4) else "")
        text = RE_CONTRACT.sub(_contract_sub, text)
    else:
        if 'DATE' in mask_keys:
            for m in RE_CONTRACT.finditer(text):
                if m.group(4):
                    exclude_dates.append((m.start(4), m.end(4)))
    if 'POA' in mask_keys:
        def _poa_sub(m):
            word = m.group(1)
            prefix = word if RE_WL_MARK.match(word) else 'Доверенность'
            return f"{prefix} {MASKS['POA']}" + (f" от {MASKS['DATE']}" if m.group(4) else "")
        text = RE_POA.sub(_poa_sub, text)
    else:
        if 'DATE' in mask_keys:
            for m in RE_POA.finditer(text):
                if m.group(4):
                    exclude_dates.append((m.start(4), m.end(4)))
    return text, exclude_dates


def mask_address_context(text: str, mask_keys: Set[str]) -> str:
    if 'ADDRESS' not in mask_keys:
        return text

    def _addr_sub(m):
        tail = m.group(2)
        prefix = ''
        rest = tail
        while True:
            m_marker = RE_WL_MARK.match(rest)
            if not m_marker:
                break
            prefix += m_marker.group(0)
            rest = rest[m_marker.end():]
            m_delim = re.match(r'[:\s,-]*', rest)
            if m_delim:
                prefix += m_delim.group(0)
                rest = rest[m_delim.end():]
        if rest.strip():
            ending = ''
            stripped = rest.rstrip()
            if stripped and stripped[-1] in '.!?':
                ending = stripped[-1]
            return f"{m.group(1)}{prefix}{MASKS['ADDRESS']}{ending}"
        return m.group(1) + tail

    return RE_ADDRESS_CTX.sub(_addr_sub, text)


def mask_passport_context(text: str, mask_keys: Set[str], exclude_dates: List[Tuple[int, int]]) -> Tuple[str, List[Tuple[int, int]]]:
    if 'PASSPORT_DIV' in mask_keys:
        text = RE_PASSPORT_DIV.sub(lambda m: f"{m.group(1)} {MASKS['PASSPORT_DIV']}", text)
    if 'PASSPORT_DATE' in mask_keys:
        text = RE_PASSPORT_DATE.sub(lambda m: f"{m.group(1)} {MASKS['PASSPORT_DATE']}", text)
    else:
        if 'DATE' in mask_keys:
            for m in RE_PASSPORT_DATE.finditer(text):
                exclude_dates.append((m.start(2), m.end(2)))
    if 'PASSPORT_ISSUER' in mask_keys:
        def _issuer_sub(m):
            prefix = m.group(1)
            return f"{prefix} {MASKS['PASSPORT_ISSUER']}"
        text = RE_PASSPORT_ISSUER.sub(_issuer_sub, text)
    return text, exclude_dates


def mask_dates(text: str, mask_keys: Set[str], exclude_dates: List[Tuple[int, int]]) -> Tuple[str, List[Tuple[int, int]]]:
    if 'BIRTHDATE' in mask_keys:
        text = RE_BIRTHDATE.sub(lambda m: f"{m.group(1)} {MASKS['BIRTHDATE']}", text)
    else:
        if 'DATE' in mask_keys:
            for m in RE_BIRTHDATE.finditer(text):
                exclude_dates.append((m.start(2), m.end(2)))
    if 'DATE' in mask_keys:
        def _date_sub(m):
            s, e = m.start(), m.end()
            for rs, re_ in exclude_dates:
                if s < re_ and e > rs:
                    return m.group(0)
            return MASKS['DATE']
        text = RE_DATE_NUMERIC.sub(_date_sub, text)
        text = RE_DATE_TEXT.sub(_date_sub, text)
    return text, exclude_dates


def mask_identifiers(text: str, mask_keys: Set[str]) -> str:
    if 'UUID' in mask_keys:
        text = RE_UUID.sub(MASKS['UUID'], text)
    if 'AMOUNT' in mask_keys:
        text = RE_AMOUNT_CTX.sub(lambda m: m.group('prefix') + MASKS['AMOUNT'], text)
    if 'EMAIL' in mask_keys:
        text = RE_EMAIL.sub(MASKS['EMAIL'], text)
        text = RE_DOMAIN_ONLY.sub(MASKS['EMAIL'], text)
        text = RE_URL.sub(MASKS['EMAIL'], text)
    if 'PHONE' in mask_keys:
        text = RE_PHONE.sub(MASKS['PHONE'], text)
    if 'PASSPORT' in mask_keys:
        text = RE_PASSPORT.sub(MASKS['PASSPORT'], text)
    if 'SNILS' in mask_keys:
        text = RE_SNILS.sub(MASKS['SNILS'], text)
    if 'CARD' in mask_keys:
        text = RE_CARD.sub(MASKS['CARD'], text)
    if 'ACC' in mask_keys:
        text = RE_RS.sub(MASKS['ACC'], text)
    if 'BIC' in mask_keys:
        text = RE_BIC.sub(MASKS['BIC'], text)
    if 'ORG' in mask_keys:
        text = RE_ORG_IN_QUOTES.sub(lambda m: f"{m.group(1)} «{MASKS['ORG']}»", text)
        def _org_generic_sub(m: re.Match) -> str:
            if MASKS['ORG'] in m.group(0):
                return m.group(0)
            quote = m.group(2) or m.group(4)
            if quote:
                return f"{m.group(1)} «{MASKS['ORG']}»"
            return f"{m.group(1)} {MASKS['ORG']}"
        text = RE_ORG_GENERIC.sub(_org_generic_sub, text)
    if 'ADDRESS' in mask_keys:
        text = RE_ADDRESS_GENERIC.sub(MASKS['ADDRESS'], text)
        text = RE_POSTAL_INDEX.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASKS['ADDRESS']}", text)
    if 'OGRNIP' in mask_keys:
        text = RE_OGRNIP.sub(MASKS['OGRNIP'], text)
    if 'OGRN' in mask_keys:
        text = RE_OGRN.sub(MASKS['OGRN'], text)
    if 'INN' in mask_keys:
        text = RE_INN_10_12.sub(MASKS['INN'], text)
    return text


def mask_fio_regex(text: str, mask_keys: Set[str]) -> str:
    if 'NAME' not in mask_keys:
        return text
    text = RE_FIO_INITIALS.sub(MASKS['NAME'], text)
    text = RE_FIO_FULL.sub(MASKS['NAME'], text)
    text = RE_FIO_SURNAME_NAME.sub(MASKS['NAME'], text)
    return text

def mask_text(text: str, enabled_types: Set[str]) -> str:
    if not text:
        return text
    mask_keys: Set[str] = set()
    for ttype in enabled_types:
        mask_keys.update(TYPE_TO_MASKS.get(ttype, set()))
    t, markers = _protect_whitelist(text)
    t, markers = _protect_definitions(t, markers)
    t, exclude = mask_legal(t, mask_keys)
    t = mask_address_context(t, mask_keys)
    t, exclude = mask_passport_context(t, mask_keys, exclude)
    t, exclude = mask_dates(t, mask_keys, exclude)
    t = mask_identifiers(t, mask_keys)
    t = mask_fio_regex(t, mask_keys)
    t = natasha_mask(t, mask_keys)
    t = RE_MASKED_MULTI.sub(MASKS['ADDRESS'], t)
    t = _restore_whitelist(t, markers)
    return t

# --- DOCX helpers ---

def _clean_docx_text(doc: Document, enabled: Set[str]):
    def _process(container):
        for p in container.paragraphs:
            if p.text:
                p.text = mask_text(p.text, enabled)
        for table in container.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text:
                        cell.text = mask_text(cell.text, enabled)

    _process(doc)
    for section in doc.sections:
        _process(section.header)
        _process(section.footer)

def _strip_revisions_comments_docx(in_path: str, out_path: str):
    # Open docx as zip, filter XML
    with zipfile.ZipFile(in_path, 'r') as zin:
        with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.startswith('word/') and item.filename.endswith('.xml'):
                    text = data.decode('utf-8', errors='ignore')
                    # Remove comments and references
                    text = re.sub(r'<w:commentRangeStart[^>]*/>', '', text)
                    text = re.sub(r'<w:commentRangeEnd[^>]*/>', '', text)
                    text = re.sub(r'<w:commentReference[^>]*/>', '', text)
                    # Remove tracked changes
                    text = re.sub(r'</?w:ins[^>]*>', '', text)
                    text = re.sub(r'</?w:del[^>]*>', '', text)
                    text = re.sub(r'</?w:moveFrom[^>]*>', '', text)
                    text = re.sub(r'</?w:moveTo[^>]*>', '', text)
                    data = text.encode('utf-8')
                # Skip comments.xml entirely
                if item.filename in ('word/comments.xml', 'word/commentsExtended.xml'):
                    continue
                zout.writestr(item, data)

def _remove_images_docx(doc: Document):
    parts = [doc]
    for section in doc.sections:
        parts.extend([section.header, section.footer])
    for part in parts:
        if hasattr(part, 'inline_shapes'):
            for shape in list(part.inline_shapes):
                shape._inline.getparent().remove(shape._inline)
        for paragraph in part.paragraphs:
            for run in list(paragraph.runs):
                if run._element.xpath('.//w:drawing'):
                    run._element.getparent().remove(run._element)


def _strip_images_from_docx_zip(path: Path):
    tmp_zip = path.with_name(path.stem + "_noimg" + path.suffix)
    with zipfile.ZipFile(path, 'r') as zin:
        with zipfile.ZipFile(tmp_zip, 'w', zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename.startswith('word/media/'):
                    continue
                data = zin.read(item.filename)
                if item.filename == '[Content_Types].xml':
                    text = data.decode('utf-8', errors='ignore')
                    text = re.sub(r'<Override PartName="/word/media/[^>]+"[^>]*/>', '', text)
                    data = text.encode('utf-8')
                elif item.filename.startswith('word/_rels/') and item.filename.endswith('.rels'):
                    text = data.decode('utf-8', errors='ignore')
                    text = re.sub(r'<Relationship[^>]+Target="media/[^>]+"[^>]*/>', '', text)
                    data = text.encode('utf-8')
                zout.writestr(item, data)
    os.replace(tmp_zip, path)


def _clean_docx(path: str, enabled: Set[str], remove_images: bool = False) -> str:
    doc = Document(path)
    if remove_images:
        _remove_images_docx(doc)
    _clean_docx_text(doc, enabled)
    p = Path(path)
    tmp = p.with_name(f"{p.stem}_tmp{p.suffix}")
    doc.save(tmp)
    if remove_images:
        _strip_images_from_docx_zip(tmp)
    out = p.with_name(f"{p.stem}_cleaned{p.suffix}")
    _strip_revisions_comments_docx(str(tmp), str(out))
    try:
        os.remove(tmp)
    except Exception:
        pass
    return str(out)

# --- TXT ---
def _clean_txt(path: str, enabled: Set[str]) -> str:
    p = Path(path)
    with p.open("r", encoding="utf-8", errors="ignore") as f:
        data = f.read()
    data = mask_text(data, enabled)
    out = p.with_name(f"{p.stem}_cleaned{p.suffix}")
    with out.open("w", encoding="utf-8") as f:
        f.write(data)
    return str(out)

# --- EML ---
def _clean_eml(path: str, enabled: Set[str], remove_images: bool = False) -> str:
    p = Path(path)
    with p.open("rb") as f:
        msg = BytesParser(policy=policy.default).parse(f)

    def process_part(part):
        if part.get_content_maintype() == "text":
            payload = part.get_content()
            if isinstance(payload, bytes):
                try:
                    payload = payload.decode(part.get_content_charset() or "utf-8", errors="ignore")
                except Exception:
                    payload = payload.decode("utf-8", errors="ignore")
            payload = mask_text(payload, enabled)
            part.set_content(payload, subtype=part.get_content_subtype(), charset="utf-8")

    if msg.is_multipart():
        new_parts = []
        for part in msg.iter_parts():
            if remove_images and part.get_content_maintype() == "image":
                continue
            process_part(part)
            new_parts.append(part)
        msg.set_payload(new_parts)
    else:
        if remove_images and msg.get_content_maintype() == "image":
            msg.set_content("", subtype="plain")
        else:
            process_part(msg)

    out = p.with_name(f"{p.stem}_cleaned{p.suffix}")
    with out.open("wb") as f:
        BytesGenerator(f, policy=policy.default).flatten(msg)
    return str(out)

def clean_file(
    src_path: str,
    profile: str = "generic",
    enabled_types: Optional[Set[str]] = None,
    remove_images: bool = False,
) -> str:
    enabled = enabled_types if enabled_types is not None else ALL_TYPES
    suffix = src_path.lower().split(".")[-1]
    if suffix == "docx":
        return _clean_docx(src_path, enabled, remove_images)
    elif suffix == "txt":
        return _clean_txt(src_path, enabled)
    elif suffix == "eml":
        return _clean_eml(src_path, enabled, remove_images)
    else:
        raise ValueError("Unsupported format")
