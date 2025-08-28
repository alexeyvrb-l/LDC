import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import cleaner


def test_contract_and_date():
    text = 'Договор №123 от 01.02.2020'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result == 'Договор [MASKED] от [DATE]'


def test_fio_pattern():
    text = 'Иванов И.И. подписал акт'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result.startswith('[MASKED]')


def test_org_in_quotes():
    text = 'ООО "Ромашка", именуемое в дальнейшем "Подрядчик"'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result.startswith('ООО «[MASKED]»')
    assert 'Подрядчик' in result



def test_definition_terms_restore():
    text = (
        '«Заявка» – приложение к Договору\n'
        '«Контактный email» – адрес для связи'
    )
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result == text
    assert '__WL' not in result


def test_address_with_building_and_room():
    text = 'Адрес: 115280, г. Москва, ул. Ленинская Слобода, д. 26, стр. 28, помещ. 94.'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result == 'Адрес: [MASKED].'


def test_two_part_name():
    text = 'Ответственный — Сидорова Мария, г.р.: 26.06.1999.'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert '[MASKED]' in result and 'Сидорова' not in result


def test_iso_date_and_reserve():
    text = 'ISO формат: 2025-03-14T18:22:01, резерв 2024-11-30.'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result == 'ISO формат: [DATE], резерв [DATE].'


def test_postal_indices():
    text = 'Индекс: 143026. Почтовый индекс 125047 указан в шапке. Отправка по индексу 190000.'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result == 'Индекс: [MASKED]. Почтовый индекс [MASKED] указан в шапке. Отправка по индексу [MASKED].'


def test_payment_amount():
    text = 'Платёж: 1 250 000 руб. (БИК 044525225; р/с 40702810900000000000).'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result.startswith('Платёж: [MASKED]')


def test_date_with_angle_quotes():
    text = '«19» августа 2025 года'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result == '[DATE] года'


def test_url_masking():
    text = 'Посетите www.inpglooo.com для информации'
    result = cleaner.mask_text(text, cleaner.ALL_TYPES)
    assert result == 'Посетите [MASKED] для информации'

