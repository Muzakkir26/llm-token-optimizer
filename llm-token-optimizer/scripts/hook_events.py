"""What the hook answers to each event of Claude Code."""
import os
import sys

import tidy
from hook_common import limit
from hook_files import MAX_BYTES, may_show, outline_cats, outline_for, save_output
from hook_logs import fold_diffs, shrink_output
from hook_search import LISTING, SEARCH, cut_long_lines, group_paths

RULES = """Rules for this session, to save tokens without losing quality:
- Do independent steps in one turn: combine shell commands and tool calls.
- Search first, then read only the ranges you need. Do not print what you will not use.
- Edit in place. Do not reread a file after a successful edit.
- Reply with the answer first, in short plain sentences, and stop when it is covered. Leave out background, examples,
  options and offers nobody asked for, recaps, and anything the user already has.
- Finish the task, edits included, before you reply. Keep every test, check, warning and caveat that matters."""


def before_read(event):
    args = event["tool_input"]
    if not may_show(event, args.get("file_path", "")):
        return None
    if args.get("offset") or args.get("limit") or args.get("pages"):
        return None
    reason = outline_for(event, args.get("file_path", ""),
                         "Read the ranges you need with offset and limit. If you do need the whole file, "
                         "send the same Read again and it will go through.")
    return reason and {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                       "permissionDecisionReason": reason}


TABLE_NOTE = "[llm-token-optimizer: the same JSON data, rewritten as a table to save tokens]\n"


def after_search(event):
    """Claude Code's own Grep and Glob."""
    response = event.get("tool_response")
    if not isinstance(response, dict):
        return None
    if isinstance(response.get("content"), str) and response["content"]:
        new = group_paths(response["content"], folder=event.get("cwd"))
        return new and {"hookEventName": "PostToolUse", "updatedToolOutput": dict(response, content=new)}
    names = response.get("filenames")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return None
    new = group_paths("\n".join(names), listing=True)
    return new and {"hookEventName": "PostToolUse", "updatedToolOutput": dict(response, filenames=new.split("\n"))}


def after_app(event):
    """JSON text from an MCP tool."""
    blocks = event.get("tool_response")
    if isinstance(blocks, str):
        new = tidy.shorter(blocks)
        return new and {"hookEventName": "PostToolUse", "updatedToolOutput": TABLE_NOTE + new}
    if not isinstance(blocks, list):
        return None
    out, changed = [], False
    for block in blocks:
        new = isinstance(block, dict) and block.get("type") == "text" and tidy.shorter(block.get("text") or "")
        out.append(dict(block, text=TABLE_NOTE + new) if new else block)
        changed = changed or bool(new)
    return {"hookEventName": "PostToolUse", "updatedToolOutput": out} if changed else None


def after_bash(event):
    response = event.get("tool_response")
    if not isinstance(response, dict) or response.get("isImage") or not isinstance(response.get("stdout"), str):
        return None
    if response.get("interrupted") or any(
            response.get(k) for k in ("exit_code", "exitCode", "returncode", "hiddenRunFailure")):
        return None  # the cause of a failure can be on any line
    stdout, path = response["stdout"], response.get("persistedOutputPath")
    if path:
        # Claude Code cut this output short and saved the rest. Errors are often at
        # the end, so work from the saved file or not at all.
        if os.path.getsize(path) > 10 * MAX_BYTES:
            return None
        with open(path, encoding="utf-8", errors="replace") as fh:
            stdout = fh.read()
    command = event["tool_input"].get("command", "")
    new = {k: v for k, v in response.items() if not k.startswith("persistedOutput")}
    # When Claude Code has saved the output, it shows a preview that is shorter than an outline.
    swapped = stdout if path else outline_cats(event, command, stdout)
    if swapped != stdout:
        new["stdout"] = swapped
        return {"hookEventName": "PostToolUse", "updatedToolOutput": new}
    lighter = None if tidy.PRINTS_FILE.search(command) else tidy.shorter(stdout)
    lighter = TABLE_NOTE + lighter if lighter else None
    power = event.get("tool_name") == "PowerShell"  # it quotes in another way than the search code expects
    cut = None if lighter else fold_diffs(command, stdout) or (None if power else cut_long_lines(command, stdout))
    if cut:
        lighter = "[llm-token-optimizer: %s. Full output: %s]\n%s" % (cut[1], path or save_output(event, stdout), cut[0])
    if not path and (SEARCH.search(command) or LISTING.search(command)):
        lighter = group_paths(lighter or stdout, bool(LISTING.search(command)), event.get("cwd")) or lighter
    # Claude Code shows only a preview of output it has saved, so do not send more than that costs.
    if lighter and (not path or len(lighter) < limit("LLM_TOKEN_OPTIMIZER_CHARS", 8000)):
        new["stdout"] = lighter
        return {"hookEventName": "PostToolUse", "updatedToolOutput": new}
    shrunk = shrink_output(command, stdout)
    if shrunk is None:
        return None
    short, done = shrunk
    if not path:
        path = save_output(event, stdout)
    note = ("[llm-token-optimizer: %d lines shortened to %d. %s. Full output: %s]\n"
            % (stdout.count("\n") + 1, short.count("\n") + 1, done, path))
    new["stdout"] = note + short
    return {"hookEventName": "PostToolUse", "updatedToolOutput": new}


def find_documents(root, budget=3000):
    """Documents in the top three folder levels. Stops early in huge projects."""
    from documents import DOCUMENTS
    found = []
    for path, folders, files in os.walk(root):
        depth = os.path.relpath(path, root).count(os.sep) + (path != root)
        folders[:] = sorted(d for d in folders if d[0] != "." and d not in ("node_modules", "vendor", "venv")) if depth < 2 else []
        budget -= len(files) + 1
        found += [os.path.relpath(os.path.join(path, f), root) for f in sorted(files)
                  if os.path.splitext(f)[1].lower() in DOCUMENTS and f[0] not in ".~"]
        if budget < 0 or len(found) > 50:
            break
    return found


def session_start(event):
    rules, found = RULES, find_documents(event.get("cwd") or os.getcwd())
    if found:
        from documents import SHEETS
        skim_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skim.py")
        rules += ('\n- This folder has documents: %s%s. To look something up in one, run "%s" "%s" FILE --find '
                  "'word1|word2' with every term you need. Without --find it prints an outline. --lines A-B prints a part."
                  % (", ".join(found[:6]), " and more" if len(found) > 6 else "", sys.executable, skim_py))
        if any(os.path.splitext(f)[1].lower() in SHEETS for f in found):
            rules += (" To filter, count or add up a spreadsheet, run table.py from the same folder: "
                      "FILE --where 'Col=x' --where 'Date=2025-06' --sum Col --by Col. Without options it lists the columns.")
    return {"hookEventName": "SessionStart", "additionalContext": rules}


def answer(event):
    """What to print for an event, or None to leave everything as it is."""
    kind, tool = event.get("hook_event_name"), str(event.get("tool_name"))
    if kind == "SessionStart":
        return session_start(event)
    if kind == "PreToolUse" and tool == "Read":
        return before_read(event)
    if kind == "PostToolUse":
        handler = {"Grep": after_search, "Glob": after_search, "Bash": after_bash, "PowerShell": after_bash}.get(tool)
        handler = after_app if tool.startswith("mcp__") else handler
        return handler and handler(event)
    return None
