"""Self-check for build_metrics_pages.py's pure aggregation logic - the part that
replaces LLM arithmetic with plain Python, so it needs to be right. No API calls,
no filesystem, synthetic fixtures only."""

from wiki_implementation.build_metrics_pages import (
    clean_date,
    contract_count_by_product,
    customer_index_summary,
    employee_index_summary,
    extreme_contracts,
    salary_stats,
    total_value_by_product,
)

CONTRACTS = [
    {"customer": "A", "product": "Carllm", "total_contract_value": 100.0, "term_months": 12},
    {"customer": "B", "product": "Carllm", "total_contract_value": 200.0, "term_months": 24},
    {"customer": "C", "product": "Homellm", "total_contract_value": None, "term_months": 24},
    {"customer": "D", "product": "Homellm", "total_contract_value": 50.0, "term_months": 6},
]


def test_total_value_by_product_skips_missing_and_counts_them():
    totals, missing = total_value_by_product(CONTRACTS)
    assert totals == {"Carllm": 300.0, "Homellm": 50.0}
    assert missing == {"Homellm": 1}, "the None-valued Homellm contract must be counted, not silently dropped"


def test_contract_count_by_product():
    assert contract_count_by_product(CONTRACTS) == {"Carllm": 2, "Homellm": 2}


def test_extreme_contracts_reports_ties():
    longest = extreme_contracts(CONTRACTS, "term_months", pick_max=True)
    assert {c["customer"] for c in longest} == {"B", "C"}, "both 24-month contracts are a tie"

    shortest = extreme_contracts(CONTRACTS, "term_months", pick_max=False)
    assert [c["customer"] for c in shortest] == ["D"]


def test_extreme_contracts_ignores_missing_field():
    # None of these should crash or be selected just because None < everything.
    rows = [{"customer": "X", "term_months": None}, {"customer": "Y", "term_months": 5}]
    assert [c["customer"] for c in extreme_contracts(rows, "term_months", pick_max=False)] == ["Y"]


def test_extreme_contracts_empty_when_all_missing():
    rows = [{"customer": "X", "term_months": None}]
    assert extreme_contracts(rows, "term_months", pick_max=True) == []


def test_salary_stats():
    employees = [
        {"current_salary": 100.0},
        {"current_salary": 300.0},
        {"current_salary": None},
    ]
    stats = salary_stats(employees)
    assert stats == {"count": 2, "missing": 1, "min": 100.0, "max": 300.0, "avg": 200.0}


def test_clean_date_rejects_unfilled_template_placeholders():
    assert clean_date("2025-01-15") == "2025-01-15"
    assert clean_date("[Start Date]") == "—"
    assert clean_date(None) == "—"


def test_employee_index_summary_includes_the_routing_facts():
    full = employee_index_summary(
        {
            "job_title": "Data Engineer",
            "location": "Austin, Texas",
            "current_salary": 120000.0,
            "recognitions": ["Insurellm Innovator of the Year 2023 (IIOTY 2023)"],
        }
    )
    assert "Data Engineer" in full and "Austin, Texas" in full
    assert "$120,000" in full
    assert "IIOTY 2023" in full


def test_employee_index_summary_handles_missing_fields():
    summary = employee_index_summary(
        {"job_title": None, "location": None, "current_salary": None, "recognitions": []}
    )
    assert "None" not in summary, "missing fields must render as placeholders, not the string 'None'"


def test_customer_index_summary_includes_the_routing_facts():
    summary = customer_index_summary(
        {
            "product": "Bizllm",
            "tier": "Professional",
            "monthly_fee": 12000.0,
            "term_months": 12,
            "total_contract_value": 144000.0,
        }
    )
    assert "[[Bizllm]]" in summary
    assert "Professional tier" in summary
    assert "$12,000/mo" in summary
    assert "$144,000 total" in summary


if __name__ == "__main__":
    test_total_value_by_product_skips_missing_and_counts_them()
    test_contract_count_by_product()
    test_extreme_contracts_reports_ties()
    test_extreme_contracts_ignores_missing_field()
    test_extreme_contracts_empty_when_all_missing()
    test_salary_stats()
    test_clean_date_rejects_unfilled_template_placeholders()
    test_employee_index_summary_includes_the_routing_facts()
    test_employee_index_summary_handles_missing_fields()
    test_customer_index_summary_includes_the_routing_facts()
    print("OK")
