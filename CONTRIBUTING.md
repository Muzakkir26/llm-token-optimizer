# Contributing

Bug reports with a small example file are the most useful contribution. Remove private data first.

## Change something

1. Python 3.9 or later, no required packages. `pip install pypdf ruff` for the PDF tests and the lint step.
2. Add a test in `tests/test_scripts.py` that fails without your change.
3. Run the checks:

   ```sh
   python -m unittest discover tests
   ruff check .
   python tools/package.py
   ```

   The last one rebuilds `llm-token-optimizer.skill`. A test fails if it does not match the source.
4. Add a line to `CHANGELOG.md`.

## Rules for the code

- A saving must never hide a fact without saying so. Say what was left out and where the full text is.
- If a script is not sure, it says so or leaves the text whole. It does not guess.
- The hook must never block work. If something fails, the tool call goes ahead as normal.
- Claims about cost need runs in `benchmarks/`, with the raw data.
