"""Rebuilds the files in examples/. The companies are invented."""
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

from fatouracheck import Invoice, ice_key

OUT = Path(__file__).parent.parent / "examples"
ice = lambda first: first + ice_key(first)  # noqa: E731

good = {
    "number": "FA-2026-0042", "issue_date": "2026-12-15", "due_date": "2027-01-14",
    "seller": {"name": "Atlas Exemple SARL", "address": "12 rue des Oliviers, Casablanca", "ice": ice("9990001110000"),
               "tax_id": "99000111", "business_tax_id": "99000222", "trade_register": "99333 Casablanca"},
    "client": {"name": "Riad Exemple SARL", "address": "5 avenue de la Menara, Marrakech", "ice": ice("9990002220000")},
    "lines": [
        {"description": "Création de site web", "quantity": "1", "unit_price": "8000", "vat_rate": "20", "total": "8000"},
        {"description": "Hébergement, par mois", "quantity": "12", "unit_price": "150", "vat_rate": "20", "total": "1800"},
        {"description": "Transport de matériel", "quantity": "2", "unit_price": "250", "vat_rate": "10", "total": "500"}],
    "totals": {"before_vat": "10300", "vat": "2010", "with_vat": "12310"},
    "payment": {"method": "transfer", "reference": "VIR-20261215"},
}
bad = json.loads(json.dumps(good))
bad["number"] = "FA-2026-0044"
bad["seller"].update(tax_id="", ice="999000111000099")
bad["client"]["ice"] = "99900022200"
bad["lines"][2]["vat_rate"] = "14"
bad["totals"].update(vat="2060", with_vat="12360")
bad["payment"] = {}


def write_pdf(data: dict, path: Path) -> None:
    style = getSampleStyleSheet()["Normal"]
    money = lambda v: f"{float(v):,.2f}".replace(",", " ").replace(".", ",")  # noqa: E731
    s, c, t = data["seller"], data["client"], data["totals"]
    day = lambda d: "/".join(reversed(d.split("-")))  # noqa: E731
    rows = [["Désignation", "Qté", "P.U. HT", "TVA", "Total HT"]] + [
        [x["description"], x["quantity"], money(x["unit_price"]), x["vat_rate"] + " %", money(x["total"])] for x in data["lines"]]
    text = lambda *lines: [Paragraph(line, style) for line in lines]  # noqa: E731
    SimpleDocTemplate(str(path), pagesize=A4, title=f"Facture {data['number']}", author="FatouraCheck", invariant=1).build([
        *text(f"<b>{s['name']}</b>", s["address"]), Spacer(1, 16),
        *text(f"<b>Facture N° {data['number']}</b>", f"Date : {day(data['issue_date'])}", f"Échéance : {day(data['due_date'])}"),
        Spacer(1, 16), *text(f"Client : {c['name']}", c["address"], f"ICE : {c['ice']}"), Spacer(1, 16),
        Table(rows, colWidths=[200, 50, 80, 50, 80], style=[("GRID", (0, 0), (-1, -1), 0.5, colors.grey)]), Spacer(1, 16),
        *text(f"Total HT : {money(t['before_vat'])} DH", f"TVA : {money(t['vat'])} DH", f"Total TTC : {money(t['with_vat'])} DH"),
        Spacer(1, 16), *text("Mode de paiement : virement"), Spacer(1, 40),
        *text(f"ICE : {s['ice']} - IF : {s['tax_id']} - RC : {s['trade_register']} - Taxe professionnelle : {s['business_tax_id']}")])


OUT.mkdir(exist_ok=True)
for name, data in (("good", good), ("bad", bad)):
    Invoice.model_validate(data)
    (OUT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
write_pdf(good, OUT / "good.pdf")
