import pytest
from Bang_Stick_Vault import db_to_display_date, display_to_db_date, normalize_text


def test_display_to_db_date_valid():
    assert display_to_db_date("12/31/2020") == "2020-12-31"


def test_display_to_db_date_empty():
    assert display_to_db_date("") == ""


def test_db_to_display_date_valid():
    assert db_to_display_date("2020-12-31") == "12/31/2020"


def test_db_to_display_date_empty():
    assert db_to_display_date("") == ""


def test_normalize_text_basic():
    assert normalize_text("Semi-Automatic") == "semi automatic"
    assert normalize_text("  MIXED_case--value__here ") == "mixed case value here"
    assert normalize_text(None) == ""
