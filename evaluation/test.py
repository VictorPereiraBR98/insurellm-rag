import json
from pathlib import Path
from pydantic import BaseModel, Field

EVALUATION_DIR = Path(__file__).parent


class TestQuestion(BaseModel):
    """A test question with expected keywords and reference answer."""

    question: str = Field(description="The question to ask the agent")
    keywords: list[str] = Field(description="Evidence keywords associated with the reference answer")
    reference_answer: str = Field(description="The reference answer for this question")
    category: str = Field(description="Question category (e.g., direct_fact, spanning, temporal)")


def load_tests(dataset: str | Path = "short") -> list[TestQuestion]:
    """Load short tests by default, or an explicit `short`, `full`, or JSONL path."""
    if isinstance(dataset, Path) or str(dataset).lower().endswith(".jsonl"):
        test_path = Path(dataset)
        if not test_path.is_absolute():
            test_path = test_path if test_path.is_file() else EVALUATION_DIR / test_path
    elif dataset == "short":
        test_path = EVALUATION_DIR / "short_tests.jsonl"
    elif dataset == "full":
        test_path = EVALUATION_DIR / "tests.jsonl"
    else:
        raise ValueError("dataset must be 'short', 'full', or a JSONL file path")

    tests = []
    with open(test_path, "r", encoding="utf-8") as f:
        for line in f:
            data = json.loads(line.strip())
            tests.append(TestQuestion(**data))
    return tests
