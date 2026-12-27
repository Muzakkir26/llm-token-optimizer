---
name: llm-token-optimizer
description: "Cuts input and output tokens while aiming to keep answers just as good. Has a ready-made reader for Word (.docx), Excel (.xlsx), PowerPoint (.pptx), PDF and Jupyter files: load it first for any question about one. Use it whenever the user mentions tokens, usage, limits, cost or their Claude bill, asks where their tokens went or how many tokens something is, or wants a task done cheaply, briefly or with low token use. Also use it for long files, long logs, large folders and long chats."
license: MIT
---

# LLM Token Optimizer

Get the same answer with fewer tokens. If a saving would drop a fact, a warning or a step the user
needs, skip the saving. It is never a reason to skip a test or a check.

## Scripts

They are in this skill's `scripts` folder. Run them directly. Do not read their source or check `--help` first.
On Windows, use `python` if `python3` is not found.

```sh
# A fact from Word, Excel, PowerPoint, PDF, LibreOffice, e-mail (.eml), .epub, .rtf, Jupyter or any text file
python3 scripts/skim.py <file or folder> --find "word1|word2"
# What a document, long file or folder holds. Then one part: --show <function, section or sheet> or --lines 40-90
python3 scripts/skim.py <file or folder>
# Count, filter or add up rows of an Excel or CSV file
python3 scripts/table.py <file> --where "Region=East" --sum Total --by Product
# Output over about 100 lines. pipefail keeps the command's own exit code
set -o pipefail; <command> 2>&1 | python3 scripts/compress.py - --as log
# JSON with many records, as a table with the same data
<command> | python3 scripts/tidy.py -
# Shorter prose for a prompt or summary. Levels: references/compress.md
python3 scripts/compress.py <file or ->
# Token count and cost
python3 scripts/count_tokens.py <file, folder or -> --model sonnet
# Claude Code: where this user's tokens went
python3 scripts/audit.py --last 5
# Claude Code: make this automatic, only if the user asks
python3 scripts/hook.py --install
```

- `--find` is a regular expression. Put every fact you need into one search.
- A line of `table.py` that starts with CAREFUL or NOT can change the answer. Check it or pass it on.
- Line numbers in documents refer to the extracted text, so use `--lines`, not Read.
- Pictures and scanned pages have no text. If the answer may be in one, open the page itself.
- Charts in Word and PowerPoint, comments, form fields, headers and footers are included. Charts in Excel are not, only their cells.
- `~~text~~` is crossed out in the document. Do not report it as valid.
- PDF needs `pip install pypdf` or `pdftotext`. Ask before installing.
- If a message starting with `llm-token-optimizer:` replaces a file, read the ranges you need, or repeat the
  Read to get the whole file.

## Output

Answer first. No preamble, filler or closing recap. Point to what the user already has ("line 42") instead
of repeating it. If they ask for detail or a full file, give it.

| Request | Length |
|---|---|
| Simple question | 1-3 sentences |
| How-to | Up to 7 steps |
| Code change | The diff or changed lines, plus 1-2 sentences |
| Comparison | A table and a one-line recommendation |
| Report | What the user asked for, conclusion first |

## Input

- Search for a name or string. Outline a file over 500 lines, then read only the ranges you need.
- Never reread a file that has not changed.
- Limit output at the source: narrow patterns, `head`, quiet flags, `--stat`.

## Work

- Edit in place, and send independent tool calls together in one turn.
- Stop searching once every part of the answer has a source.
- Do inline work yourself. Each sub-agent loads its own context.
- If a wrong guess would mean redoing the task, ask one question first.

## Long context

Past about 50k tokens, write this summary, work from it, and update it when something changes:

```
STATE
Goal: <one line>
Decisions: <choice and reason>
Open: <what is left>
Key facts: <paths, IDs, names, numbers, commands, copied exactly>
```

## Token budget

Before a whole folder, a file over 1,000 lines, or a prompt that runs many times, run `count_tokens.py` and pick
the cheapest approach that still answers: search, then outline and ranges, then compress, then read it all.
What you read is sent again on every later turn. If even the cheapest is large, tell the user first.

## Building an AI app?

Read [references/techniques.md](references/techniques.md) for caching, retrieval, routing and output limits.

## Final checklist

- Is the answer in the first line, with nothing repeated or left to cut?
- Are all numbers, names, warnings and caveats still there?
