# Token saver

A Claude skill that cuts token use without lowering answer quality. It has working rules for the
assistant and three scripts that need only Python 3.9 or later.

| Script | What it does |
|---|---|
| `skim.py` | Outlines a file with line numbers, maps a folder, or prints one function or section by name |
| `compress.py` | Shortens prose, logs and code comments, and reports the percentage saved |
| `count_tokens.py` | Estimates tokens and cost for a file or folder |

## Install

Upload `token-saver.skill` in the Skills settings of the Claude app, or copy the `token-saver`
folder to `~/.claude/skills/` for Claude Code. Remove any older skill named `token-saver` first.

Install `tiktoken` for closer token counts. Without it the scripts use a character-based estimate.

## Examples

```sh
python token-saver/scripts/skim.py src/
python token-saver/scripts/skim.py src/app.py --show main
npm test 2>&1 | python token-saver/scripts/compress.py - --as log
python token-saver/scripts/compress.py notes.txt --level 2
python token-saver/scripts/count_tokens.py src/ --price 3
```

## Develop

```sh
python -m unittest discover tests
rm -f token-saver.skill && zip -rX token-saver.skill token-saver -x '*__pycache__*'
```
