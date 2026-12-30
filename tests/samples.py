"""Transcripts used by the tests. SAMPLE holds the figures of KESC_0008, the example bill in the participant guide."""
import copy

SAMPLE = {
    "provider": "KE", "tariff": "A1-R", "sanctioned_load": "3", "category": "STAR", "bill_month": "Apr-26",
    "reading_date": "03-Apr-26", "issue_date": "07-Apr-2026", "due_date": "21st Apr 2026",
    "meter_rows": [{"label": "Energy", "mf": None, "previous": "8819", "current": "8970", "units": "151"}],
    "units_consumed": "151",
    "charge_lines": [{"label": "Fixed Charges", "amount": "900.00"},
                     {"label": "Variable Upto 100 Units (Protected)", "amount": "1,054.00"},
                     {"label": "Variable Upto 200 Units (Protected)", "amount": "663.51"},
                     {"label": "Uniform Quarterly Adjustment", "amount": "52.91"},
                     {"label": "FCA :Feb-26", "amount": "125.27"},
                     {"label": "Additional Surcharge (PHL)", "amount": "64.93"}],
    "total_charges": "2,860.62",
    "tax_lines": [{"label": "Electricity Duty", "amount": "29.41"}, {"label": "Sales Tax u/s 3(1)*", "amount": "520.21"},
                  {"label": "MUCT (KMC)", "amount": "20.00"}],
    "total_taxes": "569.62", "current_bill": "3,430.24", "arrears": "-0.53", "payable_within_due_date": "3,430",
    "late_payment": [{"until": "24-Apr", "surcharge": "143.03", "payable": "3,574"},
                     {"until": "24-Apr-26", "surcharge": "286.06", "payable": "3,716"}],
    "total_fpa": None, "fpa_month": "FCA :Feb-26", "fpa_units": "88", "fpa_rate": "1.4235",
    "net_metering_text": None, "paid_stamp_amount": None,
    "history": [{"month": m, "units": u} for m, u in zip(
        "Apr May Jun Jul Aug Sep Oct Nov Dec Jan Feb Mar Apr".split(),
        "141 138 197 239 203 176 173 187 124 96 88 115 151".split())],
    "payment_history": [{"month": "03/26", "bill": "2,577.31", "payment": "2577.00"},
                        {"month": "02/26", "bill": "2,782.51", "payment": "2783.00"},
                        {"month": "01/26", "bill": "2,780.55", "payment": "2780.00"}],
}

# An invented bill in the LESCO and IESCO summary layout, with one unpaid month.
SUMMARY = {
    "provider": "IESC", "tariff": "A-1A(01)", "sanctioned_load": "2", "category": "Protected", "bill_month": "SEP 26",
    "reading_date": "20 SEP 26", "issue_date": "21 SEP 26", "due_date": "02 OCT 26",
    "meter_rows": [{"mf": "1", "previous": "1000.4", "current": "1100.2", "units": "100"}], "units_consumed": "100",
    "charge_lines": [{"label": "Total Electricity Charges", "amount": "3000"}, {"label": "Subsidies", "amount": "1000"}],
    "total_charges": "2000", "tax_lines": [], "total_taxes": "400", "current_bill": "2400", "arrears": "0",
    "payable_within_due_date": "2600",
    "late_payment": [{"until": "Till 05-OCT-26", "surcharge": "100", "payable": "2,700"},
                     {"until": "After 05-OCT-26", "surcharge": "200", "payable": "2,800"}],
    "total_fpa": "200", "fpa_sentence": "آپ کے اس بل میں جولائی 26 کے صرف شدہ یونٹس 170", "fpa_units": "170",
    "history": [{"month": f"{m}{y}", "units": u, "bill": b, "payment": p} for m, y, u, b, p in (
        ("Sep", 25, "80", "1000", "1000"), ("Oct", 25, "90", "1000", "1000"), ("Nov", 25, "60", "1000", "1000"),
        ("Dec", 25, "50", "1000", "1000"), ("Jan", 26, "50", "1000", "1000"), ("Feb", 26, "50", "1000", "1000"),
        ("Mar", 26, "60", "1000", "1000"), ("Apr", 26, "70", "1000", "1000"), ("May", 26, "80", "1000", "0"),
        ("Jun", 26, "150", "3000", "3000"), ("Jul", 26, "170", "3000", "3000"), ("Aug", 26, "130", "3000", "3000"))],
}


def changed(sample: dict, **fields) -> dict:
    return {**copy.deepcopy(sample), **fields}
