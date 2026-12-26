"""Bill fields. No name, address, reference or meter numbers are collected."""
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class PrintedCharges(BaseModel):
    """Amounts exactly as printed on the bill, in rupees."""
    model_config = ConfigDict(extra="forbid")

    energy: Optional[Decimal] = None
    fixed: Optional[Decimal] = None
    surcharge: Optional[Decimal] = None
    fca: Optional[Decimal] = None
    fca_taxes: Optional[Decimal] = None
    qta: Optional[Decimal] = None
    duty: Optional[Decimal] = None
    gst: Optional[Decimal] = None
    tv_fee: Optional[Decimal] = None
    income_tax: Optional[Decimal] = None


class HistoryRow(BaseModel):
    """One row of the bill's usage history."""
    model_config = ConfigDict(extra="forbid")

    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    units: int = Field(ge=0)
    bill: Optional[Decimal] = None


class Bill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: Optional[str] = None
    billing_month: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}$")
    tariff_code: Optional[str] = None
    protected: Optional[bool] = None
    sanctioned_load_kw: Optional[Decimal] = Field(None, ge=0)
    previous_reading: Optional[int] = Field(None, ge=0)
    present_reading: Optional[int] = Field(None, ge=0)
    multiplier: int = Field(1, ge=1)
    units: Optional[int] = Field(None, ge=0)
    fca_units: Optional[int] = Field(None, ge=0, description="Units the fuel adjustment applies to")
    printed: PrintedCharges = Field(default_factory=PrintedCharges)
    arrears: Decimal = Decimal("0")
    total_payable: Optional[Decimal] = Field(None, description="Amount due within the due date")
    previous_units: Optional[int] = Field(None, ge=0)
    previous_total: Optional[Decimal] = None
    history: list[HistoryRow] = Field(default_factory=list)
    solar_net_metering: bool = False
    duty_rate: Optional[str] = Field(None, description="Electricity duty rate exactly as printed, e.g. 1.5% or NA%")
    duty_exempt: bool = Field(False, description="The bill shows the electricity duty rate as NA")
    pro_rata: bool = Field(False, description="Bill is marked pro-rata, so its rates or units may be blended")
