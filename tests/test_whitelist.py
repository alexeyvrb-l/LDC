import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import cleaner

def test_whitelist_marker_restoration():
    # override whitelist to contain the word 'услуг'
    cleaner.WHITELIST = {'услуг'}
    text = 'Стоимость Услуг по Договору'
    result = cleaner.mask_text(text, {'amounts'})
    assert result == text
