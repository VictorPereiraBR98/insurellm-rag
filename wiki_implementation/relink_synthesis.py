"""One-off fix: build_wiki.py's synthesis prompt used to let the model fall back to
**bold** text instead of [[wikilinks]] for some entity names. That prompt is now fixed;
this script rebuilds only the 3 synthesis pages against it, reusing the 76 already-correct
entity pages from disk (no LLM calls, no re-run risk for those). Then refreshes index.md
and appends a log.md entry per the vault's Ingest workflow."""

from datetime import date

from build_wiki import WIKI, build_synthesis_page, load_existing_records, write_index


def main():
    entity_records = [r for r in load_existing_records() if r.category != "synthesis"]
    products = [r for r in entity_records if r.category == "product"]
    customers = [r for r in entity_records if r.category == "customer"]
    employees = [r for r in entity_records if r.category == "employee"]

    synthesis_records = [
        build_synthesis_page("Product Portfolio Overview", products, WIKI / "products"),
        build_synthesis_page("Customer Base Overview", customers, WIKI / "customers"),
        build_synthesis_page("Org Overview", employees, WIKI / "employees"),
    ]

    write_index(entity_records + synthesis_records)

    today = date.today().isoformat()
    with (WIKI / "log.md").open("a", encoding="utf-8") as f:
        f.write(f"## [{today}] update | Re-linked synthesis pages, bold names replaced with [[wikilinks]] (3 pages)\n\n")

    print("Done.")


if __name__ == "__main__":
    main()
