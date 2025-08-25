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

