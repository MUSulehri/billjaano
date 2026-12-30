from bill import build
from checks import MATCH, MISMATCH, READY, REVIEW, UNKNOWN, reading_problems, review_reasons, run_checks, status
from tests.samples import SAMPLE, SUMMARY, changed


def results(data):
    return [check.result for check in run_checks(build(data))]


def test_a_good_bill_is_ready():
    assert results(SAMPLE) == [MATCH] * 4 and status(build(SAMPLE)) == READY and reading_problems(build(SAMPLE)) == []


def test_a_combined_tax_cannot_be_checked_but_is_ready():
    assert results(SUMMARY) == [MATCH, MATCH, UNKNOWN, MATCH] and status(build(SUMMARY)) == READY
    assert reading_problems(build(SUMMARY)) == []


def test_one_rupee_is_a_match_and_more_is_not():
    assert results(changed(SUMMARY, current_bill="2401"))[3] == MATCH
    data = changed(SUMMARY, current_bill="2401.01")
    assert results(data)[3] == MISMATCH and status(build(data)) == REVIEW


def test_multiplying_factor_is_applied():
    row = {"mf": "40", "previous": "10", "current": "15", "units": "200"}
    assert results(changed(SUMMARY, meter_rows=[row]))[0] == MATCH


def test_missing_due_date_or_amount_needs_review():
    assert status(build(changed(SAMPLE, due_date=None))) == REVIEW
    assert status(build(changed(SAMPLE, payable_within_due_date=None))) == REVIEW


def test_the_reasons_for_review_are_in_plain_words():
    assert review_reasons(build(SAMPLE)) == []
    assert review_reasons(build(changed(SUMMARY, current_bill="2500", due_date=None))) == [
        "The due date could not be read.", "Charges and taxes don't add up to the current bill. Difference: PKR 100."]


def test_separate_fpa_explains_the_gap_without_blaming_anyone():
    bill = build(changed(SUMMARY, total_charges="2200", charge_lines=[{"label": "Cost of electricity", "amount": "2200"}]))
    check = run_checks(bill)[3]
    assert check.result == MISMATCH and "equals the gap" in check.detail and "review" in check.detail
    assert reading_problems(bill) == []


def test_reading_problems_find_a_wrong_digit():
    assert any("late payment" in p for p in reading_problems(build(changed(SUMMARY, late_payment=[
        {"until": "05-OCT-26", "surcharge": "100", "payable": "2,790"}, {"surcharge": "200", "payable": "2,800"}]))))
    assert any("add up" in p for p in reading_problems(build(changed(SUMMARY, arrears="500"))))
