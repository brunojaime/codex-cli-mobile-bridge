from backend.app.novelties.model import clean


def test_a_date_is_not_a_phone_number():
    assert clean("busqueda-2026-12-23-1 del 2026-12-23 14:30") == "busqueda-2026-12-23-1 del 2026-12-23 14:30"


def test_phones_mails_and_long_numbers_stay_hidden():
    for private in ("0280 455-0000", "+54 9 280 4550000", "ana@demo.invalid", "4509953566233704", "20-11111111-2"):
        assert clean(f"dato {private}") == "dato (dato)"
