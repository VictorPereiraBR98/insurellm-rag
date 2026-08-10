"""
Turns wiki_implementation/facts.json (see extract_facts.py) into two synthesis pages
with real, deterministically-computed tables and aggregates - totals, counts, ties,
min/max - instead of asking an LLM to eyeball-sum numbers across many retrieved
documents (the failure mode behind several eval log misses: a dropped customer in a
"total contract value" answer, an invented average, a missed tie).

All arithmetic here is plain Python over the extracted facts - no LLM call, so no
possibility of hallucinated math. The aggregates are deliberately generic (totals,
counts, full tables, ties) rather than shaped to any one eval question, so they
answer a whole class of "what's the shape of X" questions, not just the ones tested.

Run after extract_facts.py. Updates wiki-vault/index.md and appends to log.md,
following the vault's Ingest workflow - does not touch any other existing page.
"""

import re
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from pathlib import Path

from wiki_implementation.build_wiki import PageRecord, WIKI, load_existing_records, write_index

FACTS_PATH = Path(__file__).parent / "facts.json"


def total_value_by_product(contracts: list[dict]) -> tuple[dict[str, float], dict[str, int]]:
    """(total known value per product, count of contracts per product missing a value)."""
    totals: dict[str, float] = defaultdict(float)
    missing: dict[str, int] = defaultdict(int)
    for c in contracts:
        if c["total_contract_value"] is not None:
            totals[c["product"]] += c["total_contract_value"]
        else:
            missing[c["product"]] += 1
    return dict(totals), dict(missing)


def contract_count_by_product(contracts: list[dict]) -> dict[str, int]:
    return dict(Counter(c["product"] for c in contracts))


def extreme_contracts(contracts: list[dict], field: str, pick_max: bool) -> list[dict]:
    """All contracts tied for the min/max of `field`, ignoring ones missing it."""
    known = [c for c in contracts if c.get(field) is not None]
    if not known:
        return []
    target = max(c[field] for c in known) if pick_max else min(c[field] for c in known)
    return [c for c in known if c[field] == target]


def salary_stats(employees: list[dict]) -> dict:
    salaries = [e["current_salary"] for e in employees if e["current_salary"] is not None]
    return {
        "count": len(salaries),
        "missing": len(employees) - len(salaries),
        "min": min(salaries) if salaries else None,
        "max": max(salaries) if salaries else None,
        "avg": sum(salaries) / len(salaries) if salaries else None,
    }


def money(value: float | None) -> str:
    return f"${value:,.0f}" if value is not None else "—"


ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def clean_date(value: str | None) -> str:
    """Some source contracts have an unfilled template placeholder ('[Start Date]')
    instead of a real date; extraction sometimes copies it verbatim. Render only
    values that are actually ISO dates."""
    return value if value and ISO_DATE_RE.match(value) else "—"


def render_contract_metrics(contracts: list[dict]) -> str:
    totals, missing = total_value_by_product(contracts)
    counts = contract_count_by_product(contracts)
    longest = extreme_contracts(contracts, "term_months", pick_max=True)
    shortest = extreme_contracts(contracts, "term_months", pick_max=False)
    biggest = extreme_contracts(contracts, "total_contract_value", pick_max=True)

    lines = [
        "Computed directly from every contract's extracted terms - not summarized by an "
        "LLM, so every total and tie below is exact given the data extracted from each "
        "contract (see each row's `source`). A missing value means the source contract "
        "didn't state a flat figure the extraction could use without guessing.",
        "",
        "## Total Contract Value by Product",
        "",
        "| Product | Contracts | Total Value (known) | Missing a stated value |",
        "|---|---|---|---|",
    ]
    for product in sorted(counts):
        lines.append(
            f"| [[{product}]] | {counts[product]} | {money(totals.get(product))} | "
            f"{missing.get(product, 0)} |"
        )

    def ties_line(label: str, rows: list[dict], field: str, fmt) -> list[str]:
        if not rows:
            return [f"- **{label}:** no contract has a stated value."]
        value = fmt(rows[0][field])
        names = ", ".join(f"[[{c['customer']}]] ({c['product']})" for c in rows)
        tie_note = " (tied)" if len(rows) > 1 else ""
        return [f"- **{label}:** {value}{tie_note} — {names}"]

    lines += [
        "",
        "## Notable Contracts",
        "",
        *ties_line("Longest contract", longest, "term_months", lambda v: f"{v} months"),
        *ties_line("Shortest contract", shortest, "term_months", lambda v: f"{v} months"),
        *ties_line("Highest total value", biggest, "total_contract_value", money),
        "",
        "## All Contracts",
        "",
        "| Customer | Product | Tier | Monthly Fee | Term | Total Value | Start Date |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in sorted(contracts, key=lambda c: c["customer"]):
        lines.append(
            f"| [[{c['customer']}]] | [[{c['product']}]] | {c['tier'] or '—'} | "
            f"{money(c['monthly_fee'])} | {c['term_months'] or '—'} mo | "
            f"{money(c['total_contract_value'])} | {clean_date(c['start_date'])} |"
        )
    return "\n".join(lines) + "\n"


def render_compensation_metrics(employees: list[dict]) -> str:
    stats = salary_stats(employees)
    with_recognitions = [e for e in employees if e["recognitions"]]

    lines = [
        "Computed directly from every employee's extracted HR facts - not summarized by "
        "an LLM. A missing salary/rating means the source record didn't state one.",
        "",
        "## Salary Overview",
        "",
        f"- **Employees with a stated salary:** {stats['count']} of {len(employees)} "
        f"({stats['missing']} missing)",
        f"- **Range:** {money(stats['min'])} – {money(stats['max'])}",
        f"- **Average:** {money(stats['avg'])}",
        "",
        "## All Employees",
        "",
        "| Name | Title | Location | Salary | Latest Rating |",
        "|---|---|---|---|---|",
    ]
    for e in sorted(employees, key=lambda e: e["name"]):
        rating = f"{e['latest_performance_rating']}/5" if e["latest_performance_rating"] else "—"
        lines.append(
            f"| [[{e['name']}]] | {e['job_title'] or '—'} | {e['location'] or '—'} | "
            f"{money(e['current_salary'])} | {rating} |"
        )

    lines += [
        "",
        "## Awards & Recognitions",
        "",
        f"{len(with_recognitions)} of {len(employees)} employees have at least one named "
        "award or quantified achievement on record:",
        "",
    ]
    for e in sorted(with_recognitions, key=lambda e: e["name"]):
        for item in e["recognitions"]:
            lines.append(f"- [[{e['name']}]]: {item}")
    return "\n".join(lines) + "\n"


def employee_index_summary(e: dict) -> str:
    """A fact-dense one-liner for index.md, built straight from extracted facts instead
    of an LLM narrative - guarantees the concrete fact (salary, award) that a routing
    question needs is actually present, instead of hoping a summarization pass kept it."""
    base = f"{e['job_title'] or 'Employee'} in {e['location'] or 'an unspecified location'}"
    salary = f", {money(e['current_salary'])}" if e["current_salary"] is not None else ""
    award = f"; {e['recognitions'][0]}" if e["recognitions"] else ""
    return f"{base}{salary}{award}."


def customer_index_summary(c: dict) -> str:
    tier = f"{c['tier']} tier" if c["tier"] else "contract"
    fee = f", {money(c['monthly_fee'])}/mo" if c["monthly_fee"] is not None else ""
    term = f", {c['term_months']} mo" if c["term_months"] is not None else ""
    total = f" ({money(c['total_contract_value'])} total)" if c["total_contract_value"] is not None else ""
    return f"[[{c['product']}]] customer, {tier}{fee}{term}{total}."


def patch_entity_summaries(records: list[PageRecord], data: dict) -> list[PageRecord]:
    """Replace employee/customer index summaries with fact-dense ones from facts.json,
    in place of the original LLM narrative summaries (which sometimes dropped exactly
    the fact a routing question needed - see wiki-vault/CLAUDE.md's Routing notes)."""
    employee_facts = {e["name"]: e for e in data["employees"]}
    customer_facts = {c["customer"]: c for c in data["contracts"]}
    patched = []
    for r in records:
        if r.category == "employee" and r.title in employee_facts:
            r = replace(r, summary=employee_index_summary(employee_facts[r.title]))
        elif r.category == "customer" and r.title in customer_facts:
            r = replace(r, summary=customer_index_summary(customer_facts[r.title]))
        patched.append(r)
    return patched


def write_metrics_page(
    title: str, tags: list[str], summary: str, body: str, category_dir: Path
) -> PageRecord:
    category_dir.mkdir(parents=True, exist_ok=True)
    frontmatter = ["---", f'title: "{title}"', "type: synthesis", f"tags: [{', '.join(tags)}]", "---"]
    content = "\n".join(frontmatter) + f"\n\n# {title}\n\n{body}"
    (category_dir / f"{title}.md").write_text(content, encoding="utf-8")
    return PageRecord(
        category="synthesis",
        title=title,
        rel_path=f"{category_dir.name}/{title}.md",
        summary=summary,
    )


def main():
    import json

    data = json.loads(FACTS_PATH.read_text(encoding="utf-8"))

    contract_record = write_metrics_page(
        "Contract Metrics",
        ["contracts", "pricing", "metrics"],
        "Full pricing table for every customer contract (tier, monthly fee, term, total "
        "value, start date), plus total contract value by product, contract counts by "
        "product, and the longest/shortest/highest-value contracts.",
        render_contract_metrics(data["contracts"]),
        WIKI / "synthesis",
    )
    compensation_record = write_metrics_page(
        "Compensation & Recognition",
        ["employees", "compensation", "awards", "metrics"],
        "Full table of every employee's title, location, salary, and latest performance "
        "rating, plus salary range/average across the company, and every named award or "
        "quantified achievement (e.g. a percentage or dollar-figure result) on record per employee.",
        render_compensation_metrics(data["employees"]),
        WIKI / "synthesis",
    )

    records = [
        r for r in load_existing_records() if r.title not in (contract_record.title, compensation_record.title)
    ]
    records = patch_entity_summaries(records, data)
    write_index(records + [contract_record, compensation_record])

    refreshed = sum(1 for r in records if r.category in ("employee", "customer"))
    today = date.today().isoformat()
    with (WIKI / "log.md").open("a", encoding="utf-8") as f:
        f.write(
            f"## [{today}] update | Added synthesis/Contract Metrics.md and "
            "synthesis/Compensation & Recognition.md; replaced employee/customer index "
            f"summaries with fact-dense ones from extracted facts ({refreshed} refreshed); "
            "added routing_notes.md, now inlined into index.md\n\n"
        )

    print(
        f"Done. Wrote {contract_record.rel_path} and {compensation_record.rel_path}, "
        f"refreshed {refreshed} index summaries"
    )


if __name__ == "__main__":
    main()
