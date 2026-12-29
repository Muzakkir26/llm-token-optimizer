# Contributing

Bug reports with a small example file are the most useful contribution. Remove private data first.

## Change something

1. Python 3.9 or later, no required packages. `pip install pypdf ruff` for the PDF tests and the lint step.
2. Add a test in `tests/test_scripts.py` that fails without your change.
3. Run the checks:

   ```sh
   python tests/run.py
   ruff check .
   python tools/package.py
   ```

   The last one rebuilds `llm-token-optimizer.skill`. A test fails if it does not match the source.
4. Add a line to `CHANGELOG.md`.

To release, set the same version in `plugin.json`, `README.md` and `CHANGELOG.md`, then push a tag such as `v1.9.0`.

Ideas for benchmark tasks are welcome too: so far the author chose them all.

## Rules for the code

- A saving must never hide a fact without saying so. Say what was left out and where the full text is.
- If a script is not sure, it says so or leaves the text whole. It does not guess.
- The hook must never block work. If something fails, the tool call goes ahead as normal.
- The hook runs on every tool call. Import a module where it is used if most events do not need it.
- Claims about cost need runs in `benchmarks/`, with the raw data.
