"""
Extracts structured facts (pricing, dates, salaries, recognitions) from every
contract and employee source document, one LLM call per document. This is
extraction, not computation: the model reads a SINGLE document and copies or
directly derives fields from it - it never aggregates or sums across multiple
documents. That's build_metrics_pages.py's job, done in plain Python, so a total
or a count is never something an LLM had to eyeball across many pages at once
(the failure mode that motivated this - see evaluation/logs/).

Writes wiki_implementation/facts.json - a build artifact, not a wiki page (like
graph_data.json, it's gitignored and can be regenerated any time from
knowledge-base/ without touching wiki-vault/).
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from litellm import completion
from pydantic import BaseModel, Field

from wiki_implementation.build_wiki import parse_contract_filename

load_dotenv(override=True)

MODEL = "gpt-4.1-nano"
KNOWLEDGE_BASE = Path(__file__).parent.parent / "knowledge-base"
FACTS_PATH = Path(__file__).parent / "facts.json"
MAX_WORKERS = 8


class ContractFacts(BaseModel):
    tier: str | None = Field(
        default=None, description="Subscription tier/plan name (e.g. Professional, Business, "
        "Standard, Enterprise). Null if the contract isn't tiered."
    )
    monthly_fee: float | None = Field(
        default=None, description="The stated base/primary monthly fee in USD. If pricing "
        "steps up over the term, use the FIRST period's fee here and describe the schedule "
        "in pricing_notes. Null if no flat monthly figure is stated."
    )
    term_months: int | None = Field(default=None, description="Contract length in months, as stated.")
    total_contract_value: float | None = Field(
        default=None, description="Total contract value in USD for the full term, ONLY if "
        "explicitly stated in this document or directly derivable by summing/multiplying "
        "numbers stated in this same document (e.g. monthly fee x term months, or summing a "
        "stated pricing schedule). Null if not determinable from this document alone - never guess."
    )
    pricing_notes: str = Field(
        default="", description="Anything about pricing that doesn't fit the fields above: "
        "step-up schedules, per-user fees, volume discounts. Empty string if nothing unusual."
    )
    start_date: str | None = Field(
        default=None, description="Contract effective/start date, ISO format YYYY-MM-DD if stated, else null."
    )
    signatory_insurellm: str | None = Field(default=None, description="Who signed for Insurellm, if stated.")
    signatory_customer: str | None = Field(default=None, description="Who signed for the customer, if stated.")


class EmployeeFacts(BaseModel):
    # Named job_title, not title: "title" collides with JSON Schema's own metadata
    # keyword for the schema's name, and the model was echoing "EmployeeFacts" (the
    # class name) into it instead of extracting the employee's actual job title.
    job_title: str | None = Field(default=None, description="Current job title.")
    location: str | None = Field(default=None)
    current_salary: float | None = Field(
        default=None, description="Most recent stated base salary in USD, not counting bonus."
    )
    hire_date: str | None = Field(
        default=None, description="Date they started their CURRENT role or joined the company, "
        "ISO format YYYY-MM-DD if determinable, else null."
    )
    latest_performance_rating: float | None = Field(
        default=None, description="Most recent numeric performance rating, if stated (e.g. 4.9 from '4.9/5')."
    )
    recognitions: list[str] = Field(
        default_factory=list, description="Every named award AND every specific quantified "
        "achievement or metric improvement mentioned anywhere in the document, including ones "
        "listed as ordinary job bullet points rather than a formal award - e.g. a percentage, "
        "dollar figure, or count tied to something they did ('cut onboarding time by 20%', "
        "'closed $2M in new business', 'Employee of the Month'). Scan every bullet, not just "
        "sections titled Award/Recognition. Copy the wording closely; don't invent ones not in the text."
    )


def extract_contract(source: Path) -> dict:
    customer, product = parse_contract_filename(source)
    text = source.read_text(encoding="utf-8")
    response = completion(
        model=MODEL,
        messages=[
            {
                "role": "user",
                "content": f"Extract structured facts from this contract between Insurellm "
                f"and '{customer}' for the product '{product}'. Only use facts stated in this "
                f"document - never invent or estimate a number that isn't derivable from "
                f"it.\n\n{text}",
            }
        ],
        response_format=ContractFacts,
    )
    facts = ContractFacts.model_validate_json(response.choices[0].message.content).model_dump()
    facts["customer"] = customer  # trust the filename, not the model's own paraphrase
    facts["product"] = product
    facts["source"] = f"knowledge-base/contracts/{source.name}"
    return facts


def extract_employee(source: Path) -> dict:
    text = source.read_text(encoding="utf-8")
    response = completion(
        model=MODEL,
        messages=[
            {
                "role": "user",
                "content": f"Extract structured facts about this employee. Only use facts "
                f"stated in this document.\n\n{text}",
            }
        ],
        response_format=EmployeeFacts,
    )
    facts = EmployeeFacts.model_validate_json(response.choices[0].message.content).model_dump()
    facts["name"] = source.stem  # trust the filename, not the model's own paraphrase
    facts["source"] = f"knowledge-base/employees/{source.name}"
    return facts


def main():
    contracts = sorted((KNOWLEDGE_BASE / "contracts").glob("*.md"))
    employees = sorted((KNOWLEDGE_BASE / "employees").glob("*.md"))

    print(f"Extracting {len(contracts)} contracts...")
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        contract_facts = list(pool.map(extract_contract, contracts))

    print(f"Extracting {len(employees)} employees...")
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        employee_facts = list(pool.map(extract_employee, employees))

    FACTS_PATH.write_text(
        json.dumps({"contracts": contract_facts, "employees": employee_facts}, indent=2),
        encoding="utf-8",
    )

    missing_value = sum(1 for c in contract_facts if c["total_contract_value"] is None)
    missing_salary = sum(1 for e in employee_facts if e["current_salary"] is None)
    print(f"Done -> {FACTS_PATH}")
    print(f"  contracts: {len(contract_facts)} ({missing_value} missing total_contract_value)")
    print(f"  employees: {len(employee_facts)} ({missing_salary} missing current_salary)")


if __name__ == "__main__":
    main()
