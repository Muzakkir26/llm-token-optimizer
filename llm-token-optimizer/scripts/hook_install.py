"""Adds the hook to the settings of Claude Code, and removes it."""
import json
import os
import re
import shutil
import sys


HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hook.py")


def is_ours(handler):
    # The second name is what early versions were called. Matching it lets an upgrade replace them.
    return bool(re.search(r"(?:llm-token-optimizer|token-saver)[^\"]*[/\\]hook\.py", "\n".join(map(str, [handler.get("command", "")] + list(handler.get("args") or [])))))


def installed_by_hand():
    """Whether settings.json already runs this hook, so the plugin does not do everything twice."""
    folder = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    here = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), ".claude")
    for path in (os.path.join(folder, "settings.json"), os.path.join(here, "settings.local.json")):
        try:
            with open(path, encoding="utf-8-sig") as fh:
                groups = json.load(fh).get("hooks", {}).get("SessionStart", [])
            if any(is_ours(h) for g in groups for h in g.get("hooks", [])):
                return True
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return False


def settings(project, install):
    path = (os.path.join(os.getcwd(), ".claude", "settings.local.json") if project
            else os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "settings.json"))
    data = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8-sig") as fh:
                raw = fh.read()
            data = json.loads(raw) if raw.strip() else {}
        except ValueError as exc:
            sys.exit("hook: %s is not valid JSON (%s). Nothing was changed." % (path, exc))
        if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
            sys.exit("hook: %s has an unexpected shape. Nothing was changed." % path)
    before = json.dumps(data)
    hooks = data.setdefault("hooks", {})
    installed = any(is_ours(h) for groups in hooks.values() for group in groups for h in group.get("hooks", []))
    for name, matcher in (("SessionStart", "startup|clear|compact"), ("PreToolUse", "Read"), ("PostToolUse", "Bash|PowerShell|Grep|Glob|mcp__.*")):
        groups = []
        for group in hooks.get(name, []):
            rest = [h for h in group.get("hooks", []) if not is_ours(h)]
            if len(rest) == len(group.get("hooks", [])):
                groups.append(group)
            elif rest:
                groups.append(dict(group, hooks=rest))
        if install:
            # With "args" no shell is involved, so it works the same in Git Bash, PowerShell and sh, whatever the path.
            # -I and -S: nothing from the project's Python settings or packages is loaded, which is safer and faster.
            command, script = (p.replace("\\", "/") for p in (sys.executable, HOOK))
            groups.append({"matcher": matcher,
                           "hooks": [{"type": "command", "command": command, "args": ["-I", "-S", script], "timeout": 15}]})
        hooks[name] = groups
        if not groups:
            del hooks[name]
    if not hooks:
        del data["hooks"]
    if json.dumps(data) == before:
        print("No change needed in %s" % path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # The backup is the file from before the first install. Later runs keep it.
    if install and os.path.exists(path) and not (installed and os.path.exists(path + ".llm-token-optimizer.bak")):
        shutil.copy2(path, path + ".llm-token-optimizer.bak")
        print("Backup: %s.llm-token-optimizer.bak" % path)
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
