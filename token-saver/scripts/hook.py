#!/usr/bin/env python3
"""Claude Code hook that saves tokens without relying on the model to remember.

  Read   The first time a session opens a whole file over 200 lines, Claude gets
         an outline instead and picks a range. Asking again returns the full file.
  Bash   Long output from build, test, install and log commands is compressed.
         The full output is saved to a file and Claude is told where.

  hook.py --install             add it to ~/.claude/settings.json
  hook.py --install --project   add it to .claude/settings.local.json here
  hook.py --uninstall           remove it (add --project for the project file)

With no option it reads a hook event from stdin, which is how Claude Code runs it.
If anything goes wrong it stays silent and the tool call proceeds as normal.

Environment: TOKEN_SAVER_OFF=1 turns it off, TOKEN_SAVER_LINES (default 200) and
TOKEN_SAVER_CHARS (default 8000) set the limits for files and command output.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time

sys.dont_write_bytecode = True
from compress import compress_log  # noqa: E402
from count_tokens import count_tokens, is_dense  # noqa: E402
import skim  # noqa: E402

CACHE = os.path.join(os.path.expanduser("~"), ".cache", "token-saver")
SKIP_EXTS = {".pdf", ".ipynb", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
MAX_BYTES = 5_000_000
# Commands whose output is a log. Anything else, such as a diff, is left alone.
NOISY = re.compile(
    r"(?:^|[;&|(]\s*|\b(?:sudo|time|timeout\s+\S+|env|npx|uv run|poetry run|python3?\s+-m)\s+|\s*\w+=\S*\s+)"
    r"(?:(?:npm|pnpm|yarn|bun)\s+(?:i|install|ci|add|run|test|build|audit)\b|pip3?\s+install|uv\s+(?:sync|pip)|"
    r"pytest|unittest|tox|nox|jest|vitest|mocha|playwright|cypress|cargo\s+(?:build|test|check|clippy|run)|"
    r"go\s+(?:build|test|vet|mod)|make|cmake|ninja|bazel|mvn|(?:\./)?gradlew?|tsc|webpack|vite|eslint|"
    r"docker(?:\s+compose|-compose)?\s+(?:build|logs|up|pull)|kubectl\s+logs|terraform\s+(?:init|plan|apply)|"
    r"journalctl|dmesg|apt(?:-get)?\s+\w+|brew\s+\w+|bundle\s+\w+|dotnet\s+\w+|swift\s+(?:build|test)|xcodebuild)\b", re.M)
VERBATIM = re.compile(r"\b(?:cat|sed|awk|jq|diff|git\s+(?:diff|show|log|blame)|curl|compress\.py)\b|--json\b|<<")


def limit(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def private_dir(path):
    os.makedirs(CACHE, mode=0o700, exist_ok=True)
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def first_time(event, path):
    """True once per file version, per session and per sub-agent."""
    who = "%s|%s" % (event.get("session_id", ""), event.get("agent_id", ""))
    what = "%s|%s" % (path, os.stat(path).st_mtime_ns)
    folder = private_dir(os.path.join(CACHE, "seen", hashlib.sha256(who.encode()).hexdigest()[:16]))
    try:
        os.close(os.open(os.path.join(folder, hashlib.sha256(what.encode()).hexdigest()[:24]),
                         os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        return True
    except FileExistsError:
        return False


def clean_up(days=7):
    """Remove this hook's own files once they are a week old."""
    for group in ("seen", "output"):
        root = os.path.join(CACHE, group)
        for name in os.listdir(root) if os.path.isdir(root) else []:
            path = os.path.join(root, name)
            if time.time() - os.lstat(path).st_mtime > days * 86400:
                shutil.rmtree(path) if group == "seen" and not os.path.islink(path) else os.unlink(path)


def before_read(event):
    args = event["tool_input"]
    path = args.get("file_path", "")
    ext = os.path.splitext(path)[1].lower()
    if args.get("offset") or args.get("limit") or args.get("pages") or ext in SKIP_EXTS:
        return None
    if not os.path.isfile(path) or os.path.getsize(path) > MAX_BYTES:
        return None
    text = skim.load(path)
    lines, tokens = text.count("\n") + 1, count_tokens(text, is_dense(path))
    summary, items = skim.outline(text, ext, 60)
    shown, omitted = skim.fit(items, 60)
    body = "\n".join("%s%s %s" % ("  " * d, w, skim.clip(t, 140)) for d, w, t in shown)
    # A whole read must cost clearly more than the outline, or this saves nothing.
    if lines <= limit("TOKEN_SAVER_LINES", 200) or tokens < 3 * count_tokens(body, True) or tokens < 1500:
        return None
    if not first_time(event, path):
        return None
    clean_up()
    reason = ("token-saver: %s has %d lines (about %d tokens), so here is its outline instead.\n"
              "Read the ranges you need with offset and limit. If you do need the whole file, "
              "send the same Read again and it will go through.\n%s\n%s%s"
              % (path, lines, tokens, summary, body[:7500],
                 "\n... %d entries omitted" % omitted if omitted else ""))
    return {"hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": reason}


def shrink_output(command, stdout):
    """Return the compressed output, or None if it should be left alone."""
    if len(stdout) < limit("TOKEN_SAVER_CHARS", 8000) or not NOISY.search(command) or VERBATIM.search(command):
        return None
    short = compress_log(stdout, 2, [])
    if len(short) > limit("TOKEN_SAVER_CHARS", 8000):
        short = compress_log(stdout, 3, [])
    return short if len(short) < 0.7 * len(stdout) else None


def after_bash(event):
    response = event.get("tool_response")
    if not isinstance(response, dict) or response.get("isImage") or not isinstance(response.get("stdout"), str):
        return None
    stdout, path = response["stdout"], response.get("persistedOutputPath")
    if path:
        # Claude Code cut this output short and saved the rest. Errors are often at
        # the end, so work from the saved file or not at all.
        if os.path.getsize(path) > 10 * MAX_BYTES:
            return None
        with open(path, encoding="utf-8", errors="replace") as fh:
            stdout = fh.read()
    short = shrink_output(event["tool_input"].get("command", ""), stdout)
    if short is None:
        return None
    if not path:
        name = hashlib.sha256((stdout + str(event.get("tool_use_id"))).encode("utf-8", "replace")).hexdigest()[:12]
        path = os.path.join(private_dir(os.path.join(CACHE, "output")), "%s.log" % name)
        with os.fdopen(os.open(path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "w",
                       encoding="utf-8", errors="replace") as fh:
            fh.write(stdout)
        clean_up()
    note = ("[token-saver: %d lines shortened to %d. Error and warning lines are kept. Full output: %s]\n"
            % (stdout.count("\n") + 1, short.count("\n") + 1, path))
    new = {k: v for k, v in response.items() if not k.startswith("persistedOutput")}
    new["stdout"] = note + short
    return {"hookEventName": "PostToolUse", "updatedToolOutput": new}


def run_hook():
    try:
        if os.environ.get("TOKEN_SAVER_OFF") == "1":
            return
        event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        kind = (event.get("hook_event_name"), event.get("tool_name"))
        handler = {("PreToolUse", "Read"): before_read, ("PostToolUse", "Bash"): after_bash}.get(kind)
        result = handler(event) if handler else None
        if result:
            print(json.dumps({"hookSpecificOutput": result}))
    except Exception as exc:  # a broken hook must never block work
        if os.environ.get("TOKEN_SAVER_DEBUG"):
            print("token-saver hook: %r" % exc, file=sys.stderr)


# ---------- install ----------

def is_ours(handler):
    return bool(re.search(r"token-saver[^\"]*[/\\]hook\.py", str(handler.get("command", ""))))


def settings(project, install):
    path = (os.path.join(os.getcwd(), ".claude", "settings.local.json") if project
            else os.path.join(os.path.expanduser("~"), ".claude", "settings.json"))
    data = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                raw = fh.read()
            data = json.loads(raw) if raw.strip() else {}
        except ValueError as exc:
            sys.exit("hook: %s is not valid JSON (%s). Nothing was changed." % (path, exc))
        if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
            sys.exit("hook: %s has an unexpected shape. Nothing was changed." % path)
    before = json.dumps(data)
    hooks = data.setdefault("hooks", {})
    for name in ("PreToolUse", "PostToolUse"):
        groups = []
        for group in hooks.get(name, []):
            rest = [h for h in group.get("hooks", []) if not is_ours(h)]
            if len(rest) == len(group.get("hooks", [])):
                groups.append(group)
            elif rest:
                groups.append(dict(group, hooks=rest))
        if install:
            command = '"%s" "%s"' % (sys.executable.replace("\\", "/"), os.path.abspath(__file__).replace("\\", "/"))
            groups.append({"matcher": "Read" if name == "PreToolUse" else "Bash",
                           "hooks": [{"type": "command", "command": command, "timeout": 15}]})
        hooks[name] = groups
        if not groups:
            del hooks[name]
    if not hooks:
        del data["hooks"]
    if json.dumps(data) == before:
        print("No change needed in %s" % path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        shutil.copy2(path, path + ".token-saver.bak")
        print("Backup: %s.token-saver.bak" % path)
    target = os.path.realpath(path)
    with open(target + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    if os.path.exists(target):
        shutil.copymode(target, target + ".tmp")
    os.replace(target + ".tmp", target)
    print("%s %s" % ("Installed in" if install else "Removed from", path))
    if install:
        print("Keep this folder where it is: %s" % os.path.dirname(os.path.abspath(__file__)))
        print("Start a new Claude Code session, then check it with /hooks")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--install", action="store_true", help="add the hook to your settings")
    group.add_argument("--uninstall", action="store_true", help="remove the hook from your settings")
    ap.add_argument("--project", action="store_true", help="use this project's settings.local.json")
    args = ap.parse_args()
    if args.install or args.uninstall:
        settings(args.project, args.install)
    elif args.project:
        ap.error("--project needs --install or --uninstall")
    else:
        run_hook()


if __name__ == "__main__":
    main()
