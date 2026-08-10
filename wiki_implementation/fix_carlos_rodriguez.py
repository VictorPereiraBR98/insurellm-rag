"""One-off fix: wiki-vault/employees/Carlos Rodriguez.md came out of the original bulk
build with an empty body (frontmatter + heading only, no content) - the structured-output
call apparently returned a populated `summary` but an empty `content_markdown`. Regenerates
just this one page from its raw source, following the vault's Ingest workflow (update the
page, refresh index.md, log it) rather than rerunning the whole bulk build.
"""

from datetime import date

from build_wiki import (
    ENTITY_SYSTEM_PROMPT,
    KNOWLEDGE_BASE,
    WIKI,
    generate_page,
    load_existing_records,
    write_index,
    write_page,
)


def main():
    title = "Carlos Rodriguez"
    source = KNOWLEDGE_BASE / "employees" / f"{title}.md"
    text = source.read_text(encoding="utf-8")
    user_prompt = f"Source document (employee, entity name: {title}):\n\n{text}"
    page = generate_page(ENTITY_SYSTEM_PROMPT, user_prompt)
    assert page.content_markdown.strip(), "regeneration produced an empty page again"
    record = write_page(
        WIKI / "employees", "employee", page, f"knowledge-base/employees/{source.name}", title
    )

    records = [r for r in load_existing_records() if r.title != title] + [record]
    write_index(records)

    today = date.today().isoformat()
    with (WIKI / "log.md").open("a", encoding="utf-8") as f:
        f.write(
            f"## [{today}] update | Regenerated employees/Carlos Rodriguez.md - "
            "original bulk build left it empty (1 page)\n\n"
        )

    print(f"Done. {len(page.content_markdown)} chars written to {record.rel_path}")


if __name__ == "__main__":
    main()
