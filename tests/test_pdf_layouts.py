"""Invoices are laid out in many ways. Each one here is drawn, read back and checked."""
import io
from datetime import date

import pytest
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.platypus import Table

from fatouracheck.pdf import read_pdf, read_text
from fatouracheck.rules import check

STYLES = {"grid": [("GRID", (0, 0), (-1, -1), 0.5, colors.black)], "rows": [("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.grey)],
          "heading": [("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)], "nothing": []}
HEAD = ["Atlas Exemple SARL", "12 rue des Oliviers, Casablanca", "FACTURE N° FA-2026-0042", "Date : 15/12/2026"]
CLIENT = ["Client : Riad Exemple SARL", "5 avenue de la Menara, Marrakech", "ICE : 999000222000025"]
FOOT = ["Mode de paiement : Virement", "ICE : 999000111000015 - IF : 99000111 - TP : 99000222 - RC : 99333 Casablanca"]
ROWS = [["Désignation", "Qté", "P.U HT", "TVA", "Total HT"], ["Création de site web", "1", "8 000,00", "20%", "8 000,00"],
        ["avec un formulaire", "", "", "", ""], ["Hébergement mensuel", "12", "150,00", "20%", "1 800,00"]]
NO_RATE = [["Désignation", "Quantité", "Prix unitaire", "Montant HT"], ["Nuitée d'hôtel", "4", "500,00", "2 000,00"]]


def totals(before, vat, total, label="TVA 20%"):
    return [f"Total HT : {before} DH", f"{label} : {vat} DH", f"Total TTC : {total} DH"]


def read(style="nothing", rows=ROWS, sums=totals("9 800,00", "1 960,00", "11 760,00"), head=HEAD, client=CLIENT, foot=FOOT):
    buffer = io.BytesIO()
    page, y = canvas.Canvas(buffer, pagesize=A4), 800
    for text in head + client:
        page.drawString(40, y, text)
        y -= 15
    table = Table(rows, colWidths=[200, 60, 80, 60, 80][:len(rows[0])], style=STYLES[style])
    y -= table.wrap(0, 0)[1] + 10
    table.drawOn(page, 40, y)
    for text in [""] + sums + [""] + foot:
        page.drawString(40, y, text)
        y -= 15
    page.save()
    return read_pdf(buffer.getvalue())


def errors(invoice):
    return [f.code for f in check(invoice, today=date(2026, 12, 31)) if f.severity == "error"]


@pytest.mark.parametrize("style", STYLES)
def test_tables_with_and_without_borders(style):
    invoice = read(style)
    assert errors(invoice) == []
    assert [(line.description[:8], line.quantity, line.unit_price) for line in invoice.lines] == [("Création", 1, 8000), ("Hébergem", 12, 150)]


@pytest.mark.parametrize("style", STYLES)
def test_rate_written_only_in_the_totals(style):
    invoice = read(style, NO_RATE, totals("2 000,00", "200,00", "2 200,00", "TVA 10%"))
    assert errors(invoice) == [] and invoice.lines[0].vat_rate == 10


def test_column_with_the_amount_of_vat():
    rows = [["Désignation", "Qté", "P.U HT", "TVA", "Total HT"], ["Cahier", "2", "100,00", "40,00", "200,00"]]
    assert errors(read(rows=rows, sums=totals("200,00", "40,00", "240,00"))) == []


def test_mistakes_are_still_found():
    assert errors(read(sums=totals("9 800,00", "1 900,00", "11 700,00"))) == ["vat_wrong", "with_vat_wrong"]
    rows = [ROWS[0], ["Transport", "2", "100,00", "14%", "200,00"]]
    assert errors(read(rows=rows, sums=totals("200,00", "28,00", "228,00", "TVA 14%"))) == ["vat_rate"]


def test_auto_entrepreneur():
    invoice = read(rows=NO_RATE, sums=["Total HT : 2 000,00", "Total TTC : 2 000,00"], client=["Client : Riad Exemple SARL"],
                   head=["Sara Exemple - Auto-entrepreneur", "3 rue Atlas, Fès", "Facture N° 7", "Date : 02/11/2026"],
                   foot=["TVA non applicable, article 91 du CGI", "Paiement : espèces"])
    assert errors(invoice) == []
    assert (invoice.number, invoice.seller_regime, invoice.payment.method) == ("7", "auto_entrepreneur", "cash")


@pytest.mark.parametrize("text, expected", [
    ("Date : 15 décembre 2026", date(2026, 12, 15)), ("Casablanca, le 1er décembre 2026\nÉchéance : 31/12/2026", date(2026, 12, 1)),
    ("Date  N°\n15/12/2026  42", date(2026, 12, 15)), ("Date d'échéance : 31/12/2026", None), ("Livré 01/12/2026\nPayé 03/12/2026", None),
    ("Date : 31/02/2026", None),
])
def test_dates(text, expected):
    assert read_text(text).issue_date == expected


@pytest.mark.parametrize("text, method, reference", [
    ("Réglé par chèque n° 123456", "cheque", "123456"), ("Règlement : carte bancaire", "card", ""),
    ("Conditions de paiement : 30 jours\nMode de règlement : virement", "transfer", ""), ("Payable à réception", None, ""),
])
def test_payment(text, method, reference):
    payment = read_text(text).payment
    assert (payment.method, payment.reference) == (method, reference)


def test_a_title_alone_is_not_followed_by_the_number():
    assert read_text("FACTURE\n12 rue des Oliviers").number == ""
