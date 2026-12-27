import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from fatouracheck import Invoice, check, check_series, ice_key, ice_problem
from fatouracheck.messages import LANGUAGES, MESSAGES

EXAMPLES = Path(__file__).parent.parent / "examples"
TODAY = date(2026, 12, 27)


def load(name="good", **changes):
    data = json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))
    for path, value in changes.items():
        target, *rest = path.split("__")
        node = data
        while rest:
            node, target = node[int(target) if target.isdigit() else target], rest.pop(0)
        node[int(target) if target.isdigit() else target] = value
    return Invoice.model_validate(data)


def codes(invoice, severity=None):
    return {f.code for f in check(invoice, today=TODAY) if severity in (None, f.severity)}


# Numbers printed as examples in public guides to the ICE
@pytest.mark.parametrize("ice", ["001234567000062", "003976749000084", "0039 7674 9000 084"])
def test_valid_ice(ice):
    assert ice_problem(ice) is None


@pytest.mark.parametrize("ice,problem", [("003976749000085", "key"), ("003976794000084", "key"), ("12345", "format"),
                                         ("00397674900008A", "format"), ("٠٠٣٩٧٦٧٤٩٠٠٠٠٨٤", "format")])
def test_bad_ice(ice, problem):
    assert ice_problem(ice) == problem


def test_every_single_digit_mistake_in_an_ice_is_found():
    ice = "003976749000084"
    for i in range(15):
        for digit in "0123456789".replace(ice[i], ""):
            assert ice_problem(ice[:i] + digit + ice[i + 1:]) == "key"
    assert all(int(f"{n:013d}" + ice_key(f"{n:013d}")) % 97 == 0 for n in range(300))


def test_good_example_is_clean():
    assert codes(load()) == set()


def test_bad_example():
    assert codes(load("bad")) == {"if_missing", "ice_key", "ice_format", "vat_rate", "vat_wrong", "with_vat_wrong",
                                  "payment_missing"}


@pytest.mark.parametrize("change,code", [
    ({"number": ""}, "number_missing"), ({"issue_date": None}, "date_missing"), ({"seller__name": " "}, "seller_name"),
    ({"seller__ice": ""}, "seller_ice_missing"), ({"seller__business_tax_id": ""}, "tp_missing"),
    ({"client__name": ""}, "client_name"), ({"client__address": ""}, "client_address"),
    ({"client__ice": ""}, "client_ice_missing"), ({"lines": []}, "no_lines"),
    ({"lines__0__description": ""}, "line_description"), ({"lines__0__quantity": None}, "line_quantity"),
    ({"lines__0__unit_price": None}, "line_price"), ({"lines__0__total": "7999"}, "line_total"),
    ({"lines__0__discount": "9000"}, "line_negative"), ({"totals__vat": None}, "vat_total_missing"),
    ({"totals__before_vat": "10299"}, "before_vat_wrong"), ({"totals__with_vat": "12000"}, "with_vat_wrong"),
])
def test_errors(change, code):
    assert code in codes(load(**change), "error")


@pytest.mark.parametrize("change,code", [
    ({"seller__trade_register": ""}, "rc_missing"), ({"issue_date": "2027-01-02"}, "date_future"),
    ({"due_date": "2026-12-01"}, "due_before_issue"), ({"payment__reference": ""}, "payment_reference"),
    ({"totals__with_vat": None}, "with_vat_missing"), ({"client__ice": "999000111000015"}, "same_ice"),
])
def test_warnings(change, code):
    assert codes(load(**change)) == {code} and codes(load(**change), "warning") == {code}


def test_private_client_needs_no_ice():
    assert codes(load(client_type="individual", client__ice="")) == set()


def test_old_vat_rates_are_accepted_on_old_invoices():
    old = {"lines__2__vat_rate": "14", "totals__vat": "2030", "totals__with_vat": "12330"}
    assert codes(load(**old)) == {"vat_rate"}
    assert codes(load(**old, issue_date="2025-12-31")) == set()


def test_no_vat_needs_a_reason():
    free = {"lines__2__vat_rate": "0", "totals__vat": "1960", "totals__with_vat": "12260"}
    assert codes(load(**free)) == {"exemption_missing"}
    assert codes(load(**free, exemption_reason="Article 92 du CGI")) == set()


def test_auto_entrepreneur():
    data = {"number": "1", "issue_date": "2026-12-01", "seller_regime": "auto_entrepreneur", "seller": {"name": "A"},
            "client": {"name": "B"}, "lines": [{"description": "x", "quantity": 1, "unit_price": 100, "vat_rate": 0}],
            "totals": {"before_vat": 100, "with_vat": 100}, "payment": {"method": "cash"}}
    assert codes(Invoice.model_validate(data)) == {"cash_stamp"}
    data["lines"][0]["vat_rate"] = 20
    assert "ae_vat" in codes(Invoice.model_validate(data))


def test_rounding():
    lines = [{"description": "x", "quantity": "3", "unit_price": "0.335", "vat_rate": "20"}] * 3
    invoice = load(lines=lines, totals={"before_vat": "3.03", "vat": "0.61", "with_vat": "3.64"})
    assert invoice.computed_totals().before_vat == Decimal("3.03")
    assert codes(invoice) == set()
    assert "vat_wrong" in codes(load(lines=lines, totals={"before_vat": "3.03", "vat": "0.66", "with_vat": "3.64"}))


@pytest.mark.parametrize("change", [{"nubmer": "1"}, {"lines__0__quantity": "NaN"}, {"lines__0__quantity": "Infinity"},
                                    {"lines__0__quantity": "1e400"}, {"lines__0__vat_rate": "-5"}, {"currency": "dh"}])
def test_impossible_values_are_refused(change):
    with pytest.raises(ValidationError):
        load(**change)


def test_series():
    def found(*numbers):
        return [(f.code, f.message) for f in check_series(list(numbers))]
    assert found("FA-2026-001", "FA-2026-002", "FA-2027-001") == []
    assert found("9/2026", "10/2026", "2025", "2026") == []
    assert found("A1", "A1")[0][0] == "series_repeated"
    assert "FA-2026-0043" in found("FA-2026-0042", "FA-2026-0044")[0][1]
    assert "A-02 to A-08" in found("A-01", "A-09")[0][1]


@pytest.mark.parametrize("code", MESSAGES)
def test_messages_use_the_same_values_in_every_language(code):
    import string
    fields = [{name for _, name, _, _ in string.Formatter().parse(text) if name} for text in MESSAGES[code]]
    assert len(MESSAGES[code]) == len(LANGUAGES) and fields[0] == fields[1] == fields[2] and all(MESSAGES[code])
