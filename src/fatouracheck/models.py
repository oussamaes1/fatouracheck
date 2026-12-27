"""An invoice as written on paper. Almost everything is optional: a checker must accept incomplete invoices."""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

CENT = Decimal("0.01")

Text = Annotated[str, Field(max_length=500)]
Number = Annotated[Decimal, Field(max_digits=18, decimal_places=6)]


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class Model(BaseModel):
    # Unknown fields are refused, so a typing mistake in a JSON file is not silently ignored.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Party(Model):
    name: Text = ""
    address: Text = ""
    ice: Text = ""
    tax_id: Text = Field("", description="IF, identifiant fiscal")
    business_tax_id: Text = Field("", description="Article number of the taxe professionnelle (patente)")
    trade_register: Text = Field("", description="RC, with the city")


class Line(Model):
    description: Text = ""
    quantity: Optional[Number] = None
    unit_price: Optional[Number] = Field(None, description="Before VAT")
    discount: Annotated[Number, Field(ge=0)] = Field(Decimal(0), description="Amount taken off the line, before VAT")
    vat_rate: Annotated[Number, Field(ge=0, le=100)] = Decimal(20)
    total: Optional[Number] = Field(None, description="Line total before VAT, as printed")

    def amount(self) -> Decimal:
        """The line total before VAT, calculated."""
        return cents((self.quantity or Decimal(0)) * (self.unit_price or Decimal(0)) - self.discount)


class Totals(Model):
    """Totals as printed on the invoice."""
    before_vat: Optional[Number] = None
    vat: Optional[Number] = None
    with_vat: Optional[Number] = None


class Payment(Model):
    method: Optional[Literal["cash", "cheque", "transfer", "card", "direct_debit", "bill", "other"]] = None
    reference: Text = ""


class Invoice(Model):
    number: Text = ""
    issue_date: Optional[date] = None
    due_date: Optional[date] = None
    currency: Annotated[str, Field(pattern="^[A-Z]{3}$")] = "MAD"
    seller_regime: Literal["standard", "auto_entrepreneur"] = "standard"
    client_type: Literal["business", "individual"] = "business"
    seller: Party = Party()
    client: Party = Party()
    lines: Annotated[List[Line], Field(max_length=1000)] = []
    totals: Totals = Totals()
    payment: Payment = Payment()
    exemption_reason: Text = Field("", description="Why there is no VAT, with the article: 'Article 92 du CGI'")

    def bases_by_rate(self) -> Dict[Decimal, Decimal]:
        """Amount before VAT for each VAT rate."""
        result: Dict[Decimal, Decimal] = {}
        for line in self.lines:
            rate = line.vat_rate.normalize()
            result[rate] = result.get(rate, Decimal(0)) + line.amount()
        return dict(sorted(result.items(), reverse=True))

    def computed_totals(self) -> Totals:
        bases = self.bases_by_rate()
        before = sum(bases.values(), Decimal(0))
        vat = sum((cents(base * rate / 100) for rate, base in bases.items()), Decimal(0))
        return Totals(before_vat=cents(before), vat=cents(vat), with_vat=cents(before + vat))
