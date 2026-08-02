"""One-off fix: adds the missing company/Insurellm.md hub page (see build_company_hub's
docstring in build_wiki.py) to the already-built vault, no LLM calls. Refreshes index.md
and appends a log.md entry per the vault's Ingest workflow."""

from datetime import date

from build_wiki import WIKI, build_company_hub, load_existing_records, write_index


def main():
    records = load_existing_records()
    company_records = [r for r in records if r.category == "company"]
    hub_record = build_company_hub(company_records)
    write_index(records + [hub_record])

    today = date.today().isoformat()
    with (WIKI / "log.md").open("a", encoding="utf-8") as f:
        f.write(f"## [{today}] update | Added company/Insurellm.md hub page - resolves every dangling [[Insurellm]] link (1 page)\n\n")

    print("Done.")


if __name__ == "__main__":
    main()
