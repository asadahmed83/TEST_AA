"""Ask the shop assistant from the terminal.

One question:   python cli.py "Do you have the oxford shirt in L?"
Chat mode:      python cli.py
"""

import sys

from agent import run_agent


def main():
    if len(sys.argv) > 1:
        print(run_agent([{"role": "user", "content": " ".join(sys.argv[1:])}])["reply"])
        return

    print("Men's Clothing assistant. Type 'quit' to stop.")
    history = []
    while True:
        try:
            q = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q.lower() in ("quit", "exit"):
            break
        if not q:
            continue
        history.append({"role": "user", "content": q})
        result = run_agent(history)
        print(f"\nAssistant: {result['reply']}")
        if result["error"]:
            history.pop()  # don't keep failed turns
        else:
            history.append({"role": "assistant", "content": result["reply"]})


if __name__ == "__main__":
    main()
