"""One-off: reverts employee/customer index summaries back to the original LLM
narrative ones (from git HEAD's index.md), undoing build_metrics_pages.py's
fact-dense replacement. Measured result: it helped holistic-question routing but
made individual-entity lookups (relationship/spanning) measurably worse - net
regression, not a net win. Keeps routing_notes.md and the two metrics synthesis
pages, which are unaffected by this revert.
"""

import re
import subprocess
from dataclasses import replace
from datetime import date

from build_wiki import WIKI, load_existing_records, write_index

INDEX_LINE_RE = re.compile(r"^- \[\[(.+?)\]\] — (.*)$")
SECTION_RE = re.compile(r"^## (\w+)")
SECTION_TO_CATEGORY = {"Employee": "employee", "Customer": "customer"}


def original_summaries() -> dict[str, str]:
    """title -> summary, for employee/customer entries only, from the last commit."""
    text = subprocess.run(
        ["git", "show", "HEAD:wiki-vault/index.md"], cwd=WIKI.parent, capture_output=True, check=True
    ).stdout.decode("utf-8")
    summaries = {}
    category = None
    for line in text.splitlines():
        section = SECTION_RE.match(line)
        if section:
            category = SECTION_TO_CATEGORY.get(section.group(1))
            continue
        match = INDEX_LINE_RE.match(line)
        if match and category:
            summaries[match.group(1)] = match.group(2)
    return summaries


def main():
    originals = original_summaries()
    records = []
    reverted = 0
    for r in load_existing_records():
        if r.category in ("employee", "customer") and r.title in originals:
            r = replace(r, summary=originals[r.title])
            reverted += 1
        records.append(r)
    write_index(records)

    today = date.today().isoformat()
    with (WIKI / "log.md").open("a", encoding="utf-8") as f:
        f.write(
            f"## [{today}] update | Reverted {reverted} employee/customer index summaries "
            "to the original narrative ones - fact-dense summaries measurably hurt "
            "relationship/spanning scores despite helping holistic; routing_notes.md kept\n\n"
        )

    print(f"Done. Reverted {reverted} summaries.")


if __name__ == "__main__":
    main()
