---
name: llm-token-optimizer
description: "Cuts input and output tokens without lowering answer quality. Has a ready-made reader for Word (.docx), Excel (.xlsx), PowerPoint (.pptx), PDF and Jupyter files: load it first for any question about one. Use it whenever the user mentions tokens, usage, limits, cost or their Claude bill, asks where their tokens went or how many tokens something is, or wants a task done cheaply, briefly or with low token use. Also use it for long files, long logs, large folders and long chats."
license: MIT
---

# LLM Token Optimizer

Get the same answer with fewer tokens. If a saving would drop a fact, a warning
or a step the user needs, skip the saving.

## Scripts

Run them by path from this skill's folder. Do not read their source. `--help` lists the options.

| When | Run |
|---|---|
| New folder or codebase | `python scripts/skim.py <folder>` |
| Before opening a file over 200 lines | `python scripts/skim.py <file> [--max 60]` |
| Word, Excel, PowerPoint, PDF or Jupyter file | `python scripts/skim.py <file>`, then `--lines 40-90` or `--show <name>` |
| You need one function, class, key or section | `python scripts/skim.py <file> --show <name>` |
| A command will print more than about 100 lines | `<command> 2>&1 \| python scripts/compress.py - --as log` |
| Before putting long prose into a prompt or summary | `python scripts/compress.py <file or -> [--level 1\|2\|3]` |
| Before a big task, or to find what is large | `python scripts/count_tokens.py <file, folder or -> [--model gpt\|claude] [--price USD]` |
| The user asks where their tokens went (Claude Code) | `python scripts/audit.py [--last 5]` |
| The user asks for this to happen automatically (Claude Code) | `python scripts/hook.py --install [--project]` |

Only install the hook when the user asks, because it edits their settings file. If a message starting
with `llm-token-optimizer:` replaces a file, read the ranges you need, or repeat the Read to get the whole file.

Document line numbers refer to the extracted text, so use `--lines`, not Read. PDF needs `pip install pypdf`
or `pdftotext`: ask before installing. Pictures, charts and scanned pages have no text. If the answer may be in
one, open the page itself.

`compress.py` levels (default 2):

| Level | Prose | Logs and command output |
|---|---|---|
| 1 | Whitespace, repeated lines | Colour codes, exact repeats |
| 2 | Adds filler, signatures, disclaimers | Adds runs of lines that differ only in numbers. Error and warning lines stay |
| 3 | Keeps about half the sentences | Keeps errors and warnings with nearby lines, plus the start and end |

- Code and data files get level 1 whatever you ask for.
- Level 3 loses content. Use it for background reading, never for contracts, specs, instructions or anything you will quote.
- If you only need to know what failed, use log level 3. Level 2 saves little unless the output repeats itself.
- Log level 2 hides the middle of a run. If you are comparing the numbers in it, such as timings, use level 1.
- A pipe hides the command's exit code. When success matters, put `set -o pipefail;` in front.
- `compress.py` prints the whole result. To read a file yourself, `skim.py` costs less.
- Never write compressed text back over the source file.

## Output

- Give the answer first.
- No preamble, no filler, no closing recap.
- Never repeat content the user already has. Point to it: "line 42", "step 3 above".
- For code changes, show a diff or the changed lines, not the whole file.
- Target lengths:

| Request | Length |
|---|---|
| Simple question | 1-3 sentences |
| How-to | A list of up to 7 steps |
| Code change | The diff plus 1-2 sentences |
| Comparison | A table plus a one-line recommendation |
| Report or analysis | As long as the user asked for, conclusion first |

If the user asks for detail or a full file, give it.

## Input

- Over 200 lines: run `skim.py` first, then read only the line ranges you need, or use `--show`.
- Looking for one name or string: search for it and skip the outline.
- Never re-read a file that has not changed.
- When fetching a web page, ask for only the facts you need.
- Limit large command output at the source: `head`, `tail`, `grep`, quiet flags, `--stat`.

## Work

- Edit in place. Do not rewrite a file to change part of it.
- Send independent tool calls together in one turn.
- Stop searching once every part of the answer has a source.
- Do not start a sub-agent for work you can do inline. Each one loads its own context.
- If a wrong guess would mean redoing the task, ask one question first.

Saving tokens is not a reason to skip a test or a check.

## Long context

Once the conversation passes about 50k tokens, write a state summary and work from it instead of
the earlier turns. Update it when something changes.

```
STATE
Goal: <one line>
Decisions: <choice and reason, one line each>
Open: <what is left>
Key facts: <paths, IDs, names, numbers, commands, copied exactly>
```

## Token budget

Before a big task (a whole folder, a file over 1,000 lines, or the same prompt run many times):

1. Run `count_tokens.py` on the input.
2. Compare the approaches, for example:

| Approach | Rough input cost |
|---|---|
| Read everything | the full count |
| Map the folder, then skim and read ranges | up to 60 lines per call, plus the ranges |
| Search, then read around the matches | the matches, plus the ranges |
| Compress at level 2, then read | the "after" count it prints |

3. Pick the cheapest one that still answers the question. If even that is large, tell the user the
   estimate before you start.

A file you read stays in context and is sent again on every later turn. Over 20 turns, a 10k-token
file adds about 200k input tokens, although cached tokens are billed at a lower rate.

The counts are estimates. The script prints the method it used.

## Building an AI app?

Read [references/techniques.md](references/techniques.md) for caching, retrieval, prompt compression,
model routing, structured output and output limits. Skip it for other tasks.

## Final checklist

- Can any sentence be cut without losing meaning?
- Is the answer in the first line?
- Did I repeat anything the user already has?
- Are all numbers, names, warnings and caveats still there?
