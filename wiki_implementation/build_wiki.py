"""
One-shot bootstrap: reads every raw source in knowledge-base/ and writes a
cross-referenced wiki into wiki-vault/. See wiki-vault/CLAUDE.md for the
schema this produces and for how the wiki should be maintained afterwards.

This is a bulk build for a static corpus, not an incremental ingest loop —
rerunning it overwrites the vault's generated pages.
"""

import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from litellm import completion
from pydantic import BaseModel, Field

load_dotenv(override=True)

MODEL = "gpt-4.1-nano"
KNOWLEDGE_BASE = Path(__file__).parent.parent / "knowledge-base"
WIKI = Path(__file__).parent.parent / "wiki-vault"
PRODUCTS = ["Bizllm", "Carllm", "Claimllm", "Healthllm", "Homellm", "Lifellm", "Markellm", "Rellm"]
MAX_WORKERS = 8


class WikiPage(BaseModel):
    summary: str = Field(
        description="One plain-text sentence for a wiki index entry - no markdown, no [[links]]"
    )
    tags: list[str] = Field(description="2-5 short lowercase tags")
    content_markdown: str = Field(
        description="Full wiki page body in markdown. Do NOT include an H1 title line - start "
        "directly with the first section. Use [[Double Bracket Links]] for every person, "
        "product, or customer company mentioned by name, even if that page doesn't exist yet. "
        "Never use bold (**Name**) as a substitute for a link - every mention of an entity's "
        "name, including the first one, must be a [[wikilink]], not bold text."
    )


@dataclass
class PageRecord:
    category: str
    title: str
    rel_path: str
    summary: str
    tags: list[str] = field(default_factory=list)


ENTITY_SYSTEM_PROMPT = """You are building a wiki page for an internal knowledge base about \
Insurellm, an insurance-tech company. You will be given one raw source document. Rewrite it \
into a clean, well-organized wiki page:
- Preserve every concrete fact (dates, names, dollar amounts, percentages) - never invent \
anything the source doesn't support.
- Use [[Double Bracket Links]] for any person, product, or customer company mentioned by \
name, so the wiki can cross-reference them later.
- Keep the structure scannable: short sections with headers, matching the source's own \
sections where sensible."""

SYNTHESIS_SYSTEM_PROMPT = """You are maintaining a wiki about Insurellm, an insurance-tech \
company. You will be given a set of existing wiki pages in one category. Write a single \
cross-cutting synthesis page that summarizes the shape of this category as a whole \
(comparisons, groupings, counts) and links to every individual page with [[Double Bracket \
Links]]. Every single page name must appear at least once as a [[wikilink]] - never bold \
(**Name**) instead of a link, that breaks the wiki's cross-referencing. Only state what the \
pages support - if you're inferring something (e.g. a rough grouping), say so explicitly as \
an inference."""


def generate_page(system_prompt: str, user_prompt: str) -> WikiPage:
    response = completion(
        model=MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format=WikiPage,
    )
    return WikiPage.model_validate_json(response.choices[0].message.content)


def safe_filename(title: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "-", title).strip()


def strip_leading_h1(text: str) -> str:
    lines = text.lstrip().split("\n", 1)
    if lines[0].startswith("# "):
        return lines[1].lstrip("\n") if len(lines) > 1 else ""
    return text.lstrip()


def write_page(
    category_dir: Path, category: str, page: WikiPage, source_rel: str | None, title: str
) -> PageRecord:
    """title is the caller-supplied ground-truth entity name, used for both the filename and
    frontmatter - never trust the model's own title choice for this, since a collision (e.g.
    two documents both being "about Insurellm") silently overwrites one page with another."""
    category_dir.mkdir(parents=True, exist_ok=True)
    frontmatter = [
        "---",
        f'title: "{title}"',
        f"type: {category}",
        f"tags: [{', '.join(page.tags)}]",
    ]
    if source_rel:
        frontmatter.append(f'source: "{source_rel}"')
    frontmatter.append("---")
    body = strip_leading_h1(page.content_markdown)
    content = "\n".join(frontmatter) + f"\n\n# {title}\n\n{body}\n"

    filename = f"{safe_filename(title)}.md"
    (category_dir / filename).write_text(content, encoding="utf-8")
    rel_path = f"{category_dir.name}/{filename}"
    return PageRecord(category=category, title=title, rel_path=rel_path, summary=page.summary, tags=page.tags)


def parse_contract_filename(path: Path) -> tuple[str, str]:
    match = re.match(r"^Contract with (.+) for (.+)$", path.stem)
    customer, product_raw = match.group(1), match.group(2)
    product = next((p for p in PRODUCTS if product_raw.startswith(p)), product_raw)
    return customer, product


def build_simple_category(folder: str, category: str, category_dir: Path) -> list[PageRecord]:
    sources = sorted((KNOWLEDGE_BASE / folder).glob("*.md"))

    def process(source: Path) -> PageRecord:
        text = source.read_text(encoding="utf-8")
        if category == "company":
            # These 4 docs are all "about Insurellm" from different angles - the entity name
            # alone isn't a unique title, so disambiguate by facet.
            title = f"Insurellm — {source.stem.replace('_', ' ').replace('-', ' ').title()}"
        else:
            # Source filename already IS the canonical entity name (person/product) - trust
            # it over anything the model might paraphrase.
            title = source.stem
        user_prompt = f"Source document ({category}, entity name: {title}):\n\n{text}"
        page = generate_page(ENTITY_SYSTEM_PROMPT, user_prompt)
        return write_page(category_dir, category, page, f"knowledge-base/{folder}/{source.name}", title)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        records = list(pool.map(process, sources))
    print(f"  {category}: {len(records)} pages")
    return records


def build_customer_pages() -> list[PageRecord]:
    sources = sorted((KNOWLEDGE_BASE / "contracts").glob("*.md"))
    category_dir = WIKI / "customers"

    def process(source: Path) -> PageRecord:
        customer, product = parse_contract_filename(source)
        text = source.read_text(encoding="utf-8")
        user_prompt = (
            f"Source document (contract): this is a contract between Insurellm and the "
            f"customer '{customer}' for Insurellm's product [[{product}]]. Title the page "
            f"after the CUSTOMER, not the contract or the product. Summarize contract terms, "
            f"pricing/support tier, key dates, and renewal terms.\n\n{text}"
        )
        page = generate_page(ENTITY_SYSTEM_PROMPT, user_prompt)
        return write_page(category_dir, "customer", page, f"knowledge-base/contracts/{source.name}", customer)

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        records = list(pool.map(process, sources))
    print(f"  customers: {len(records)} pages")
    return records


def build_synthesis_page(name: str, records: list[PageRecord], category_dir: Path) -> PageRecord:
    pages_text = "\n\n---\n\n".join(
        f"# {r.title}\n{(category_dir.parent / r.rel_path).read_text(encoding='utf-8')}" for r in records
    )
    user_prompt = f"Existing wiki pages ({len(records)} total):\n\n{pages_text}"
    page = generate_page(SYNTHESIS_SYSTEM_PROMPT, user_prompt)
    record = write_page(WIKI / "synthesis", "synthesis", page, None, name)
    print(f"  synthesis: {name} -> {record.rel_path}")
    return record


def build_company_hub(facet_records: list[PageRecord]) -> PageRecord:
    """Deterministic hub page, not LLM-titled: every other page in the vault links the
    company by its exact name, [[Insurellm]], but the 4 facet docs are titled "Insurellm —
    About" etc, so nothing was ever titled exactly "Insurellm" and every one of those links
    dangled. This page is that resolution target."""
    lines = ["Insurellm is an insurance-tech company. See its facets:", ""]
    for r in sorted(facet_records, key=lambda r: r.title):
        lines.append(f"- [[{r.title}]] — {r.summary}")
    body = "\n".join(lines) + "\n"
    frontmatter = ['---', 'title: "Insurellm"', "type: company", "tags: [company, hub]", "---"]
    content = "\n".join(frontmatter) + "\n\n# Insurellm\n\n" + body
    (WIKI / "company" / "Insurellm.md").write_text(content, encoding="utf-8")
    return PageRecord(
        category="company",
        title="Insurellm",
        rel_path="company/Insurellm.md",
        summary="Company hub page - the [[Insurellm]] link target used throughout the wiki.",
    )


FRONTMATTER_RE = re.compile(r'^---\ntitle:\s*"(.+?)"\ntype:\s*(\w+)', re.MULTILINE)
INDEX_LINE_RE = re.compile(r"^- \[\[(.+?)\]\] — (.*)$")
ALL_CATEGORY_DIRS = ["company", "products", "employees", "customers", "synthesis"]


def load_existing_records() -> list[PageRecord]:
    """Reconstructs PageRecords from already-written pages, no LLM calls - used by one-off
    patch scripts that only need to touch a subset of the vault."""
    summaries = {}
    for line in (WIKI / "index.md").read_text(encoding="utf-8").splitlines():
        match = INDEX_LINE_RE.match(line)
        if match:
            summaries[match.group(1)] = match.group(2)

    records = []
    for category_dir in ALL_CATEGORY_DIRS:
        for path in (WIKI / category_dir).glob("*.md"):
            text = path.read_text(encoding="utf-8")
            match = FRONTMATTER_RE.search(text)
            title, category = match.group(1), match.group(2)
            rel_path = f"{category_dir}/{path.name}"
            records.append(
                PageRecord(category=category, title=title, rel_path=rel_path, summary=summaries.get(title, ""))
            )
    return records


def write_index(all_records: list[PageRecord]) -> None:
    lines = ["# Index", "", "Catalog of every page in this wiki, grouped by category.", ""]

    routing_notes_path = WIKI / "routing_notes.md"
    if routing_notes_path.exists():
        lines.append("## Routing Notes")
        lines.append("")
        lines.append(routing_notes_path.read_text(encoding="utf-8").strip())
        lines.append("")

    for category in ["company", "product", "customer", "employee", "synthesis"]:
        group = [r for r in all_records if r.category == category]
        if not group:
            continue
        lines.append(f"## {category.capitalize()} ({len(group)})")
        lines.append("")
        for r in sorted(group, key=lambda r: r.title):
            lines.append(f"- [[{r.title}]] — {r.summary}")
        lines.append("")
    (WIKI / "index.md").write_text("\n".join(lines), encoding="utf-8")


def write_log(batches: list[tuple[str, int]]) -> None:
    today = date.today().isoformat()
    lines = ["# Log", ""]
    for label, count in batches:
        lines.append(f"## [{today}] ingest | {label} ({count} pages)")
        lines.append("")
    (WIKI / "log.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    for name in ["company", "products", "employees", "customers", "synthesis"]:
        shutil.rmtree(WIKI / name, ignore_errors=True)

    print("Building entity pages...")
    all_records: list[PageRecord] = []
    company_records = build_simple_category("company", "company", WIKI / "company")
    all_records += company_records
    all_records.append(build_company_hub(company_records))
    all_records += build_simple_category("products", "product", WIKI / "products")
    all_records += build_simple_category("employees", "employee", WIKI / "employees")
    all_records += build_customer_pages()

    print("Building synthesis pages...")
    products = [r for r in all_records if r.category == "product"]
    customers = [r for r in all_records if r.category == "customer"]
    employees = [r for r in all_records if r.category == "employee"]

    synthesis_records = [
        build_synthesis_page("Product Portfolio Overview", products, WIKI / "products"),
        build_synthesis_page("Customer Base Overview", customers, WIKI / "customers"),
        build_synthesis_page("Org Overview", employees, WIKI / "employees"),
    ]
    all_records += synthesis_records

    print("Writing index and log...")
    write_index(all_records)
    write_log(
        [
            ("Company docs", 4),
            ("Product summaries", 8),
            ("Employee records", 32),
            ("Customer contracts", 32),
            ("Synthesis pages", len(synthesis_records)),
        ]
    )
    print(f"Done. {len(all_records)} pages written to {WIKI}")


if __name__ == "__main__":
    import sys

    if "--rebuild-from-scratch" not in sys.argv:
        print(
            "Refusing to run: this DELETES and regenerates every page in wiki-vault/ from\n"
            "knowledge-base/, discarding any hand-applied fixes or additions made since the\n"
            "last bulk build (e.g. patch_company_hub.py, relink_synthesis.py, the extracted-\n"
            "facts synthesis pages). Use the Ingest workflow in wiki-vault/CLAUDE.md for\n"
            "incremental updates instead.\n\n"
            "If you really do mean to rebuild the whole vault from scratch, re-run with:\n"
            "  uv run python wiki_implementation/build_wiki.py --rebuild-from-scratch"
        )
        sys.exit(1)
    main()
