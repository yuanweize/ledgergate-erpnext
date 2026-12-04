from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Party(Strict):
    name: str = Field(min_length=1, max_length=140)
    party_type: Literal["Company", "Individual", "Partnership"] = "Company"
    group: str = Field(min_length=1, max_length=140)
    territory: str | None = None
    tax_id: str | None = Field(default=None, max_length=140)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")


class Address(Strict):
    party_type: Literal["Customer", "Supplier"]
    party: str
    title: str
    line1: str
    city: str
    country: str
    line2: str | None = None
    postal_code: str | None = None


class Contact(Strict):
    party_type: Literal["Customer", "Supplier"]
    party: str
    first_name: str
    last_name: str | None = None
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class Line(Strict):
    item_code: str
    quantity: Decimal = Field(
        gt=0, max_digits=14, decimal_places=6, allow_inf_nan=False
    )
    rate: Decimal = Field(ge=0, max_digits=14, decimal_places=6, allow_inf_nan=False)
    description: str | None = Field(default=None, max_length=2000)


class Invoice(Strict):
    party: str
    posting_date: date
    due_date: date
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    conversion_rate: Decimal = Field(
        gt=0, max_digits=16, decimal_places=8, allow_inf_nan=False
    )
    lines: list[Line] = Field(min_length=1, max_length=100)
    expected_total: Decimal = Field(
        ge=0, max_digits=16, decimal_places=6, allow_inf_nan=False
    )
    tax_template: str | None = None
    tax_basis: str = Field(min_length=3, max_length=500)
    billing_address: str | None = None
    supplier_invoice_number: str | None = None
    supplier_invoice_date: date | None = None

    @model_validator(mode="after")
    def check(self):
        if self.due_date < self.posting_date:
            raise ValueError("Due date before posting date")
        return self


class Payment(Strict):
    party_type: Literal["Customer", "Supplier"]
    party: str
    posting_date: date
    paid_from: str
    paid_to: str
    paid_amount: Decimal = Field(
        gt=0, allow_inf_nan=False, max_digits=16, decimal_places=6
    )
    received_amount: Decimal = Field(
        gt=0, allow_inf_nan=False, max_digits=16, decimal_places=6
    )
    source_exchange_rate: Decimal = Field(gt=0, allow_inf_nan=False)
    target_exchange_rate: Decimal = Field(gt=0, allow_inf_nan=False)
    reference_no: str
    reference_date: date
