# Token saver

A Claude skill that cuts token use without lowering answer quality. It has working rules for the
assistant and five scripts that need only Python 3.9 or later.

| Script | What it does |
|---|---|
| `skim.py` | Outlines a file with line numbers, maps a folder, or prints one function or section by name |
| `compress.py` | Shortens prose, logs and code comments, and reports the percentage saved |
| `count_tokens.py` | Estimates tokens and cost for a file or folder |
| `hook.py` | Makes Claude Code apply `skim.py` and `compress.py` automatically |
| `audit.py` | Shows where the tokens went in a Claude Code session and what was avoidable |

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

## Automatic mode for Claude Code

```sh
python ~/.claude/skills/token-saver/scripts/hook.py --install
```

This adds three hooks to `~/.claude/settings.json` after making a backup. Use `--project` to change only
the current project, and `--uninstall` to remove them. Start a new session afterwards.

- **Session start.** Adds five short working rules, about 150 tokens.
- **Files over 200 lines.** The first full read, or plain `cat`, returns an outline. Repeating it returns the file.
- **Build, test, install and log commands.** Output over 8,000 characters is shortened. Error and
  warning lines stay, and the full output is saved to a file. Diffs, `cat` and JSON are left alone.

Commands that exit with an error are not shortened. If the hook itself fails, the call goes ahead as
normal. Set `TOKEN_SAVER_OFF=1` to turn it off, or `TOKEN_SAVER_LINES` and `TOKEN_SAVER_CHARS` to
change the limits. Files the hook saves are kept in `~/.cache/token-saver` and removed after a week.

## See where tokens went

```sh
python ~/.claude/skills/token-saver/scripts/audit.py --last 5
```

Run it in a project folder. It reads Claude Code's transcripts on your machine and sends nothing anywhere.

## Develop

```sh
python -m unittest discover tests
rm -f token-saver.skill && zip -rX token-saver.skill token-saver -x '*__pycache__*'
```
