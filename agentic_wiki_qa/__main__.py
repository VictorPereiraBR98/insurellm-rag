import argparse

from agentic_wiki_qa.answer import answer_question


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask the progressive-disclosure wiki agent.")
    parser.add_argument("question", nargs="+", help="Question to answer")
    args = parser.parse_args()
    result = answer_question(" ".join(args.question))
    print(result.answer)
    if result.sources:
        print("\nSources:")
        for source in result.sources:
            print(f"- {source}")
    print(f"\nRun metadata: {result.metadata}")


if __name__ == "__main__":
    main()
