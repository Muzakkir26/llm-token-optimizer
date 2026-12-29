#!/usr/bin/env python3
"""Claude Code hook that saves tokens without relying on the model to remember.

  Start  Adds five short working rules to each new session, and how to read Word,
         Excel, PowerPoint, PDF and Jupyter files if the project has any.
  Read   The first time a session opens a whole file over 200 lines, Claude gets
         an outline instead and picks a range. Asking again returns the full file.
         `cat file` in a shell command is treated the same way.
  Bash   (and PowerShell) Long output from build, test, install and log commands is compressed.
         The full output is saved to a file and Claude is told where.
         JSON records become a table with the same data. Very long lines in
         search results are cut around the match. In a git diff, lock files and
         minified files are named but not printed.
  Apps   JSON from connected apps (MCP tools) becomes a table in the same way.

  hook.py --install             add it to ~/.claude/settings.json
  hook.py --install --project   add it to .claude/settings.local.json here
  hook.py --uninstall           remove it (add --project for the project file)

With no option it reads a hook event from stdin, which is how Claude Code runs it.
If anything goes wrong it stays silent and the tool call proceeds as normal.

Environment: LLM_TOKEN_OPTIMIZER_OFF=1 turns it off. LLM_TOKEN_OPTIMIZER_LINES (default 200) and
LLM_TOKEN_OPTIMIZER_TOKENS (default 6000) set how long a file must be to get an outline, and
LLM_TOKEN_OPTIMIZER_CHARS (default 8000) how long command output must be to get shortened.
"""
import json
import os
import sys

FOLDER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, FOLDER)  # python -I leaves it out
KEPT = os.path.join(os.path.expanduser("~"), ".cache", "llm-token-optimizer")


def keep_compiled():
    """Let Python keep the compiled scripts in the hook's own folder. Without it every call compiles them again."""
    try:
        os.makedirs(KEPT, mode=0o700, exist_ok=True)
        sys.pycache_prefix = os.path.join(KEPT, "compiled")
    except OSError:
        sys.dont_write_bytecode = True


SHELLS = ("Bash", "PowerShell")


def nothing_to_do(event):
    """Whether an event is surely too small or not meant for this hook. Most are. It is asked before the slow imports below."""
    from hook_common import limit
    kind, tool = event.get("hook_event_name"), str(event.get("tool_name"))
    args, answer = event.get("tool_input") or {}, event.get("tool_response")
    least = min(1500, limit("LLM_TOKEN_OPTIMIZER_CHARS", 8000), limit("LLM_TOKEN_OPTIMIZER_TOKENS", 6000))
    if kind == "PreToolUse":
        path = str(args.get("file_path") or "")
        return bool(args.get("offset") or args.get("limit") or args.get("pages")) or (
            # A document can hold much more text than it has bytes.
            os.path.splitext(path)[1].lower() in (".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".c", ".cpp", ".cs", ".rb",
                                                  ".php", ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".html", ".css", ".sh", ".ps1")
            and os.path.isfile(path) and os.path.getsize(path) < limit("LLM_TOKEN_OPTIMIZER_TOKENS", 6000))
    if kind == "PostToolUse" and tool in SHELLS and isinstance(answer, dict):
        return not answer.get("persistedOutputPath") and len(str(answer.get("stdout") or "")) < least
    if kind == "PostToolUse" and tool in ("Grep", "Glob") and isinstance(answer, dict):
        return len(str(answer.get("content") or "")) + len(str(answer.get("filenames") or "")) < least
    return False


def run_hook():
    """Answer one event. This part stays small, because Python compiles this file on every call and most events need nothing."""
    try:
        if os.environ.get("LLM_TOKEN_OPTIMIZER_OFF") == "1":
            return
        event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if nothing_to_do(event):
            return
        if os.environ.get("CLAUDE_PLUGIN_ROOT"):
            from hook_install import installed_by_hand
            if installed_by_hand():
                return
        from hook_events import answer
        result = answer(event)
        if result:
            print(json.dumps({"hookSpecificOutput": result}))
    except Exception as exc:  # a broken hook must never block work
        if os.environ.get("LLM_TOKEN_OPTIMIZER_DEBUG"):
            print("llm-token-optimizer hook: %r" % exc, file=sys.stderr)


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true", help="add the hook to your settings")
    group.add_argument("--uninstall", action="store_true", help="remove the hook from your settings")
    ap.add_argument("--project", action="store_true", help="use this project's settings.local.json")
    args = ap.parse_args()
    from hook_install import settings
    settings(args.project, args.install)


if __name__ == "__main__":
    keep_compiled()
    if len(sys.argv) == 1:
        run_hook()
    elif sys.argv[1:] == ["--cut"]:  # the helper process of hook_search.py
        from hook_search import cut_in_time
        cut_in_time()
    else:
        main()
