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
import argparse
import faulthandler
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import warnings
from itertools import islice

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves it out


def limit(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def nothing_to_do(event):
    """Whether an event is surely too small or not meant for this hook. Most are. It is asked before the slow imports below."""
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


SHELLS = ("Bash", "PowerShell")
EVENT = None  # the event, once it has been read
if __name__ == "__main__" and len(sys.argv) == 1:
    if os.environ.get("LLM_TOKEN_OPTIMIZER_OFF") == "1":
        sys.exit()
    try:
        EVENT = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if nothing_to_do(EVENT):
            sys.exit()
    except Exception as exc:  # a broken hook must never block work
        if os.environ.get("LLM_TOKEN_OPTIMIZER_DEBUG"):
            print("llm-token-optimizer hook: %r" % exc, file=sys.stderr)
        sys.exit()

from compress import compress_log  # noqa: E402
import count_tokens as counter  # noqa: E402
from count_tokens import count_tokens, is_dense  # noqa: E402
from documents import DOCUMENTS, SHEETS  # noqa: E402
import skim  # noqa: E402
import tidy  # noqa: E402

counter._encoder_tried = True  # the estimate is enough here, and tiktoken may try to download a file on every call

RULES = """Rules for this session, to save tokens without losing quality:
- Do independent steps in one turn: combine shell commands and tool calls.
- Search first, then read only the ranges you need. Do not print what you will not use.
- Edit in place. Do not reread a file after a successful edit.
- Reply with the answer first, in short plain sentences, and stop when it is covered. Leave out background, examples,
  options and offers nobody asked for, recaps, and anything the user already has.
- Finish the task, edits included, before you reply. Keep every test, check, warning and caveat that matters."""
CACHE = os.path.join(os.path.expanduser("~"), ".cache", "llm-token-optimizer")
SKIP_EXTS = {".pdf", ".ipynb", ".eml", ".rtf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
MAX_BYTES = 5_000_000
# Commands whose output is a log. Anything else, such as a diff, is left alone.
NOISY = re.compile(
    r"(?:^|[;&|(]\s*|\b(?:sudo|time|timeout\s+\S+|env|npx|uv run|poetry run|python3?\s+-m)\s+|\s*\w+=\S*\s+)"
    r"(?:(?:npm|pnpm|yarn|bun)\s+(?:i|install|ci|add|run|test|build|audit)\b|pip3?\s+install|uv\s+(?:sync|pip)|"
    r"pytest|unittest|tox|nox|jest|vitest|mocha|playwright|cypress|cargo\s+(?:build|test|check|clippy|run)|"
    r"go\s+(?:build|test|vet|mod)|make|cmake|ninja|bazel|mvn|(?:\./)?gradlew?|tsc|webpack|vite|eslint|"
    r"docker(?:\s+compose|-compose)?\s+(?:build|logs|up|pull)|kubectl\s+logs|terraform\s+(?:init|plan|apply)|"
    r"gradle|sbt|phpunit|rspec|bunx|composer\s+(?:install|update|require)|poetry\s+(?:install|update|add)|(?:conda|mamba)\s+install|"
    r"deno\s+test|turbo\s+\w+|nx\s+\w+|mix\s+(?:test|compile|deps\.get)|next\s+build|flutter\s+(?:build|test|pub)|ansible-playbook|"
    r"helm\s+(?:install|upgrade)|(?:winget|choco|scoop)\s+(?:install|upgrade|update)|python3?\s+manage\.py\s+test|"
    r"journalctl|dmesg|apt(?:-get)?\s+\w+|brew\s+\w+|bundle\s+\w+|dotnet\s+\w+|swift\s+(?:build|test)|xcodebuild)\b", re.M)
VERBATIM = re.compile(r"\b(?:cat|sed|awk|jq|diff|git\s+(?:diff|show|log|blame)|curl|compress\.py|Get-Content|Select-String)\b|--json\b|<<|"
                      r"(?:^|[;&|(]\s*)(?:gc|type|sls)\s", re.M)


def private_dir(path):
    os.makedirs(CACHE, mode=0o700, exist_ok=True)
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def marker(event, path):
    """The empty file that records an outline: one per file version, per session and per sub-agent."""
    who = "%s|%s" % (event.get("session_id", ""), event.get("agent_id", ""))
    what = "%s|%s" % (os.path.normcase(os.path.realpath(path)), os.stat(path).st_mtime_ns)
    folder = private_dir(os.path.join(CACHE, "seen", hashlib.sha256(who.encode()).hexdigest()[:16]))
    return os.path.join(folder, hashlib.sha256(what.encode()).hexdigest()[:24])


def was_shown(event, path):
    return os.path.exists(marker(event, path))


def first_time(event, path):
    try:
        os.close(os.open(marker(event, path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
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


def outline_for(event, path, how):
    """Return an outline to show in place of a long file, or None to show the file."""
    ext = skim.ext_of(path)
    if ext in SKIP_EXTS or not os.path.isfile(path) or os.path.getsize(path) > MAX_BYTES:
        return None
    # The cheap checks come first. A token is never less than one byte, and most files are too short.
    least_lines, least_tokens = limit("LLM_TOKEN_OPTIMIZER_LINES", 200), limit("LLM_TOKEN_OPTIMIZER_TOKENS", 6000)
    if ext not in DOCUMENTS and os.path.getsize(path) < least_tokens:
        return None
    text = skim.load(path)
    lines, tokens = text.count("\n") + 1, count_tokens(text, is_dense(path))
    if lines <= least_lines or tokens < least_tokens or was_shown(event, path):
        return None
    summary, items = skim.outline(text, ext, 60)
    shown, omitted = skim.fit(items, 60, summary.startswith("headings:"))
    while len(shown) > 1 and sum(len(skim.clip(t, 140)) + 2 * d + 12 for d, _, t in shown) > 7500:
        shown, omitted = shown[:-1], omitted + 1
    body = "\n".join("%s%s %s" % ("  " * d, w, skim.clip(t, 140)) for d, w, t in shown)
    # A whole read must cost clearly more than the outline, or this saves nothing. An outline costs an extra turn, and
    # for shorter files Claude mostly went on to read the whole file anyway.
    if tokens < 3 * count_tokens(body, True):
        return None
    if not first_time(event, path):
        return None
    clean_up()
    return ("llm-token-optimizer: %s has %d lines (about %d tokens), so here is its outline instead.\n%s\n%s\n%s%s"
            % (path, lines, tokens, how, summary, body,
               "\n... %d entries omitted" % omitted if omitted else ""))


def may_show(event, path):
    """This hook runs before Claude Code checks permissions, so never show a file the user blocked or
    would be asked about: only files inside the project that no deny or ask rule could match."""
    real, root = os.path.realpath(path), os.path.realpath(event.get("cwd") or os.getcwd())
    base = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or root)
    if not any(os.path.normcase(real).startswith(os.path.normcase(r.rstrip("/\\") + os.sep)) for r in (root, base)):
        return False
    files = ["/etc/claude-code/managed-settings.json", "/Library/Application Support/ClaudeCode/managed-settings.json",
             r"C:\Program Files\ClaudeCode\managed-settings.json",
             os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "settings.json")]
    for folder in {base, root}:
        files += [os.path.join(folder, ".claude", n) for n in ("settings.json", "settings.local.json")]
    for name in files:
        try:
            with open(name, encoding="utf-8-sig") as fh:
                rules = json.load(fh).get("permissions") or {}
            blocked = list(rules.get("deny") or []) + list(rules.get("ask") or [])
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError, TypeError):
            return False  # unreadable settings: stay out of the way
        for rule in blocked:
            m = re.fullmatch(r"Read(?:\((.*)\))?", str(rule).strip())
            if not m:
                continue
            # Matched anywhere in the path. Too broad is safe, it only means a normal Read.
            glob = re.sub(r"^(?:~|\.)?/+", "", (m.group(1) or "*").replace("\\", "/"))
            regex = "".join({"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(t, re.escape(t))
                            for t in re.findall(r"\*\*/|\*\*|\*|\?|[^*?]+", glob.rstrip("/")))
            if any(re.search("(?:^|/)%s(?:/|$)" % regex, p.replace("\\", "/"), re.I)
                   for p in (real, os.path.abspath(path))) or re.search(r"[\[\]{}!]", glob):
                return False
    return True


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


CAT = re.compile(r"(?:^|[;&\n(])\s*(cd|cat|nl)\s+([^;&|<>()\n]+?)\s*(?=$|[;)\n]|&&|\|\|)")
GET_CONTENT = re.compile(r"(?:^|[;&\n(])\s*(cd|Set-Location|cat|gc|type|Get-Content)\s+([^;&|<>()\n]+?)\s*(?=$|[;)\n]|&&|\|\|)", re.I)


def powershell_words(text):
    """The words of a PowerShell command. A backslash is a plain character there. ValueError if they change what is printed."""
    words, out = ["".join(m) for m in re.findall(r"'([^']*)'|\"([^\"$`]*)\"|([^\s'\"]+)", text)], []
    while words:
        word = words.pop(0)
        if word.lower() == "-encoding" and words:
            words.pop(0)
        elif word.lower() not in ("-raw", "-path", "-literalpath"):
            if word[:1] == "-" or re.search(r"[$`,@]", word):
                raise ValueError(word)
            out.append(word)
    return out


def outline_cats(event, command, stdout):
    """Swap each long file printed by a plain `cat file` or `Get-Content file` for its outline."""
    power, original = event.get("tool_name") == "PowerShell", stdout
    stdout = stdout.replace("\r\n", "\n") if power else stdout
    again = "Read the ranges you need with offset and limit. If you do need the whole file, run the same command again." if power else \
        "Print the ranges you need with sed -n 'A,Bp'. If you do need the whole file, run cat again."
    swapped = False
    folders = [event.get("cwd") or os.getcwd()]
    for m in (GET_CONTENT if power else CAT).finditer(command):
        try:
            names = powershell_words(m.group(2)) if power else shlex.split(m.group(2))
        except ValueError:
            continue
        if not names:
            continue
        if m.group(1).lower() in ("cd", "set-location"):
            folders.insert(0, os.path.join(folders[0], os.path.expanduser(names[0])))
            continue
        flags = "".join(n[1:] for n in names if re.fullmatch(r"-[A-Za-z]+", n))
        if flags not in (("ba",) if m.group(1) == "nl" else ("", "n")):
            continue
        numbered, before = m.group(1) == "nl" or flags == "n", 0
        names = [n for n in names if n and n[0] != "-"]
        names = [g for n in names for g in (sorted(glob.glob(n if os.path.isabs(n) else os.path.join(folders[0], n)))
                                            if re.search(r"[*?]", n) else [n])]
        for name in names:
            if os.name == "nt":  # Git Bash writes C:\ as /c/
                name = re.sub(r"^/([A-Za-z])/", r"\1:/", name)
            path = next((p for p in (os.path.normpath(os.path.join(f, os.path.expanduser(name))) for f in folders)
                         if os.path.isfile(p)), None)
            if not path or os.path.getsize(path) > MAX_BYTES:
                continue
            with open(path, encoding="utf-8", errors="replace", newline="") as fh:
                text = fh.read()
            if numbered:  # the way cat -n and nl -ba print it
                rows = text.replace("\r\n", "\n").split("\n")
                rows = rows[:-1] if rows[-1] == "" else rows
                text = "\n".join("%6d\t%s" % (before + n, row) for n, row in enumerate(rows, 1))
                before += len(rows)
            text = text.strip("\r\n")  # Claude Code trims blank lines around output
            if text not in stdout:  # Windows line endings may be gone from the output
                text = text.replace("\r\n", "\n")
            if text not in stdout:  # or the spaces before the first line number
                text = text.strip()
            # Only swap text that is really there, so other output is never touched.
            if text and text in stdout:
                note = outline_for(event, path, again)
                if note:
                    stdout, swapped = stdout.replace(text, "[%s]" % note, 1), True
    return stdout if swapped else original


GIT_DIFF = re.compile(r"\bgit\s+(?:-\S+\s+)*(?:-C\s+\S+\s+)?(?:diff|show|log|stash\s+show)\b")
MADE_BY_TOOLS = re.compile(
    r"(?:^|/)(?:package-lock\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|bun\.lock|deno\.lock|Cargo\.lock|poetry\.lock|uv\.lock|"
    r"pdm\.lock|Pipfile\.lock|composer\.lock|Gemfile\.lock|Podfile\.lock|pubspec\.lock|mix\.lock|flake\.lock|packages\.lock\.json|go\.sum|"
    r"[^/]+\.min\.(?:js|css)|[^/]+\.(?:js|css)\.map)$")


def fold_diffs(command, stdout):
    """(a diff without the lines of lock files and minified files, what was done), or None."""
    if len(stdout) < 3000 or not GIT_DIFF.search(command):
        return None
    out, folded, name, hidden = [], [], None, 0

    def close():
        nonlocal hidden
        if hidden:
            out.append("[%d lines of %s not shown]" % (hidden, name))
            folded.append(name)
        hidden = 0
    for line in stdout.split("\n"):
        m = re.match(r"diff --git a/.+ b/(.+?)\r?$", line)
        if m:
            close()
            name = m.group(1) if MADE_BY_TOOLS.search(m.group(1)) and os.path.basename(m.group(1)) not in command else None
        elif name and (line[:1] in (" ", "+", "-", "@", "\\") and not re.match(r"(?:---|\+\+\+) ", line)):
            hidden += 1
            continue
        elif name and not re.match(r"(?:index|new|deleted|old|similarity|rename|copy|Binary|---|\+\+\+)\b|(?:---|\+\+\+) ", line):
            close()
            name = None  # the diff is over: the next commit, or what another command printed
        out.append(line)
    close()
    if not folded:
        return None
    return "\n".join(out), "the changes in %d generated file%s are left out (%s)" % (
        len(folded), "" if len(folded) == 1 else "s", ", ".join(list(dict.fromkeys(folded))[:5]))


def shrink_output(command, stdout):
    """Return (compressed output, what was done to it), or None if it should be left alone."""
    if len(stdout) < limit("LLM_TOKEN_OPTIMIZER_CHARS", 8000) or not NOISY.search(command) or VERBATIM.search(command):
        return None
    short, done = compress_log(stdout, 2, []), "Runs of similar lines were cut, and progress bars drawn over, nothing else"
    if len(short) > limit("LLM_TOKEN_OPTIMIZER_CHARS", 8000):
        short = compress_log(stdout, 3, [])
        done = ("Kept: the start, the end, and lines that look like errors or warnings with the lines around them. "
                "Other lines were cut, so search the full output if the cause is not here")
    return (short, done) if len(short) < 0.7 * len(stdout) else None


TABLE_NOTE = "[llm-token-optimizer: the same JSON data, rewritten as a table to save tokens]\n"


SEARCH = re.compile(r"(?:^|[;&|(]\s*)(git\s+grep|[ef]?grep|rg|ag)\b", re.M)


def first_command(text):
    """The text up to the first unquoted |, ;, && or ) or the end of the line."""
    quote, i = "", 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and quote != "'":
            i += 1
        elif quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch in "|;)\n" or text.startswith("&&", i):
            return text[:i]
        i += 1
    return text


TOKEN = re.compile(r"\\.|\[\^?\]?(?:\[:\w+:\]|\\.|[^\]\\])*\]|\(\?(?:[:=!]|<[=!])?|.", re.S)


def same_in_python(term, posix):
    """Whether Python surely finds the same places as grep (posix) or rg, ag and grep -P (not posix)."""
    tokens = TOKEN.findall(term)
    for n, token in enumerate(tokens):
        after = tokens[n + 1] if n + 1 < len(tokens) else ""
        if token[0] == "\\":
            if token[1:].isalnum() and token[1:] not in ("wWsSbB" if posix else "wWsSbBdDt") or posix and token[1:] in "'`\\":
                return False  # back references, and letters that mean something else
        elif token[0] == "[":
            if len(token) == 1 or re.search(r"\[|&&|~~|--", token[1:]) or re.search(r"\\" if posix else r"\\[^\WwWsSdDtnr]", token):
                return False  # named classes and set operations
        elif token in ("(?", "^", "\n") or (token == "+" and n and tokens[n - 1] in ("*", "+", "?", "}")):
            return False
        elif token == "$" and after not in ("", "|", ")", "\\|", "\\)"):
            return False  # most likely a shell variable, whose value is not known here
    return True


def search_pattern(command):
    """What a grep, rg or ag command looks for, as a regular expression. None or ValueError if unclear."""
    m = SEARCH.search(command)
    tool = m.group(1)
    grep = "grep" in tool
    takes_value = set("ABCmefdD" if grep else "ABCmefgtTEjMrd" if tool == "rg" else "ABCmGpW")
    long_value = re.compile(r"--(?:(?:after-|before-)?context|max-\w+|glob|iglob|type(?:-\w+)?|include|exclude(?:-dir)?|file|"
                            r"threads|encoding|replace|color|colors|sort|sortr|engine|pre|ignore|ignore-dir|path-to-ignore|"
                            r"binary-files|directories|devices|label|depth|file-search-regex)$")
    words, found, plain, flags, i = shlex.split(first_command(command[m.end():])), [], [], "", 0
    while i < len(words):
        word, i = words[i], i + 1
        if word == "--":
            plain += words[i:i + 1]
            break
        if word.startswith("--"):
            name, given, value = word.partition("=")
            if name == "--regexp":
                found.append(value if given else words[i])
                i += not given
            elif not given and long_value.match(name):
                i += 1
            if name in ("--file", "--replace", "--multiline"):
                raise ValueError(name)
            flags += {"--fixed-strings": "F", "--literal": "F", "--extended-regexp": "E", "--perl-regexp": "P"}.get(name, "")
        elif len(word) > 1 and word[0] == "-":
            for n, letter in enumerate(word[1:], 2):
                if letter in ("f" if grep else "frUQ" if tool == "rg" else "Q"):
                    raise ValueError(letter)  # words from a file, changed output, or a mode not handled here
                if letter in takes_value:
                    value, i = (word[n:], i) if word[n:] else (words[i], i + 1)
                    if letter == "e":
                        found.append(value)
                    break
                flags += letter
        elif word:
            plain.append(word)
    terms = found or plain[:1]
    if not terms:
        return None
    if any(re.search(r"\$[\w{('\"]|`", t) and "'%s'" % t not in command for t in terms):
        raise ValueError("a shell variable")
    if "F" in flags or tool == "fgrep":
        if any("\n" in t for t in terms):
            raise ValueError("two lines")
        return "|".join(map(re.escape, terms))
    posix, joined = grep and "P" not in flags, "|".join(terms)
    # Of several alternatives grep takes the longest and Python the first, which matters once one can be of any length.
    if not all(same_in_python(t, posix) for t in terms) or (posix and "|" in joined and re.search(r"[*+{]", joined)):
        raise ValueError("not the same in Python")
    if grep and tool != "egrep" and not re.search("[EP]", flags):  # basic syntax: \| means or, | is a plain character
        terms = [re.sub(r"\\?[|(){}+?]", lambda m: m.group()[1:] or "\\" + m.group(), t) for t in terms]
    return "|".join(terms)


# The file name and line number in front of a search result. A name with spaces needs a line number or a
# folder and an ending, or code such as `var a = {b:` would look like one.
PLACE = re.compile(r"(?:[A-Za-z]:(?=[/\\]))?(?:[^:\n]{1,200}:\d+:|[^:\s]{1,200}:(?:\d+:)?|[^:\n]{0,200}[/\\][^:\n]{0,200}\.\w{1,8}:)?")


def search_patterns(command):
    """[the regular expressions of every search in a command, the same for any case]. [] if one of them is unclear."""
    terms, at, smart = [], 0, False  # smart: the tool may ignore case without being told to
    for _ in range(20):
        m = SEARCH.search(command, at)
        if not m:
            break
        options = first_command(command[m.end():])
        at = m.end() + len(options)
        bare = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "''", options)  # the options without quoted text
        if re.search(r"\s(?:-[a-df-zA-Z]*v|--invert-match\b)", bare):
            continue  # it removes lines, so its words are not in the output
        term = search_pattern(command[m.start():])
        if not term:
            return []
        smart = smart or m.group(1) == "ag" or (m.group(1) == "rg" and bool(os.environ.get("RIPGREP_CONFIG_PATH")))
        term = re.sub(r"\\[<>]", r"\\b", term)
        terms.append(term)
    any_case = smart or re.search(r"\s(?:-[a-zA-Z]*[iyS]|--ignore-case\b|--smart-case\b)", command)
    return [[re.compile(t, f) for t in terms] for f in ([re.I] if any_case else [0, re.I])] if terms else []


SHOWN = 3000  # characters kept of one long line
# Another command that prints files: its long lines are not search results.
PRINTS = re.compile(r"(?:^|&&|[;\n(]|\bxargs\s+(?:-\S+\s+)*)\s*(?:cat|nl|head|tail|less|sed|awk|curl|wget|jq|echo\s+[\"']?\$)\b")


def cut_line(line, patterns):
    """(line with only its matches and the text around them, matches left out), or None if it is safer kept whole."""
    start = PLACE.match(line).end()
    text = line[start:]  # without the file name, which could change what is found at the start
    for group in patterns:
        spans = []
        for p in group:
            spans += [(start + m.start(), start + m.end()) for m in islice(p.finditer(text), 5000)]
            if any(m.start() < start < m.end() for m in islice(p.finditer(line, 0, start + 1000), 500)):
                return None  # what looked like a file name is part of the match
        if spans:
            break
    else:
        return None
    if len(group) > 1:  # two searches can find the same place
        merged = []
        for a, b in sorted(spans):
            if merged and a < merged[-1][1]:
                merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
            else:
                merged.append((a, b))
        spans = merged
    if len(spans) >= 5000 or any(b == a or b - a > 1000 for a, b in spans):
        return None
    windows, left_out = [], 0
    for a, b in spans:
        a, b = max(start, a - 200), min(len(line), b + 300)
        if windows and a <= windows[-1][1]:
            grown = [windows[-1][0], max(b, windows[-1][1])]
            size = sum(y - x for x, y in windows[:-1]) + grown[1] - grown[0]
            if size <= SHOWN:
                windows[-1] = grown
                continue
        elif sum(y - x for x, y in windows) + b - a <= SHOWN:
            windows.append([a, b])
            continue
        left_out += 1
    if sum(b - a for a, b in windows) > 0.8 * len(line):
        return None
    text = line[:start] + ("" if windows[0][0] == start else "... ") + " ... ".join(line[a:b] for a, b in windows)
    text += "" if windows[-1][1] == len(line) else " ..."
    return "%s [%d characters and %d %s in this line%s]" % (
        text, len(line), len(spans), "match" if len(spans) == 1 else "matches",
        ", %d NOT shown" % left_out if left_out else ""), left_out


def cut_long_lines(command, stdout):
    """Shorten search results from minified files, which have thousands of characters on one line.

    Returns (text, what was done), or None. A line stays whole if its matches cannot be found for certain."""
    if len(stdout) < 3000 or not SEARCH.search(command) or PRINTS.search(command):
        return None
    lines = stdout.split("\n")
    if not any(len(ln) > 2000 for ln in lines):
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            patterns = search_patterns(command)
            # A pattern that repeats something can take minutes. Python cannot stop one, but it can stop a process.
            if any(re.search(r"[*+?{]", p.pattern) for group in patterns for p in group):
                done = subprocess.run([sys.executable, os.path.abspath(__file__), "--cut"], timeout=SECONDS + 3, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, input=json.dumps([command, lines]).encode("ascii"))
                return tuple(json.loads(done.stdout.decode("ascii"))) if done.returncode == 0 and done.stdout else None
            return cut_lines(lines, patterns)
    except (subprocess.SubprocessError, OSError, ValueError, IndexError, OverflowError, RecursionError, re.error):
        return None


SECONDS = 2


def cut_in_time():
    """The helper process that cut_long_lines starts. It ends itself when the time is up, without output."""
    faulthandler.dump_traceback_later(SECONDS, exit=True)
    warnings.simplefilter("ignore")
    command, lines = json.loads(sys.stdin.buffer.read())
    result = cut_lines(lines, search_patterns(command))
    faulthandler.cancel_dump_traceback_later()
    if result:
        print(json.dumps(result))


def cut_lines(lines, patterns):
    cut = left_out = 0
    for i, line in enumerate(lines):
        short = cut_line(line, patterns) if len(line) > 2000 and patterns else None
        if short:
            lines[i], cut, left_out = short[0], cut + 1, left_out + short[1]
    if not cut:
        return None
    return "\n".join(lines), "%d very long line%s cut to the text around the matches%s" % (
        cut, "" if cut == 1 else "s", ". %d matches are NOT shown" % left_out if left_out else ", and every match is shown")


LISTING = re.compile(r"(?:^|[;&|(]\s*)(?:find|fd|fdfind|git\s+ls-files|(?:rg|ag|[ef]?grep|git\s+grep)\b[^|;&]*\s(?:-[a-zA-Z]*l|--files))\b", re.M)
GROUP_NOTE = "[llm-token-optimizer: the same lines, grouped. Indented lines belong to the file or folder above them]\n"
DRIVE = r"(?:[A-Za-z]:(?=[/\\]))?"
# path:12:text or path:text. A line around a match is path-12-text.
FOUND = re.compile(r"(?:(%s[^:\n]{1,250}):(?=\d+:)|(%s[^\s:]*[/\\.][^\s:]*):)" % (DRIVE, DRIVE))
LONGER_NAME = re.compile(r"(?:\d+:)?[^\s:/\\()\"'=]*\.\w{1,8}:")  # the rest of a name that has a colon in it
IN_FOLDER = re.compile(r"(%s[^:\n]{0,250}[/\\])[^/\\:\n]+" % DRIVE)


def runs(lines, key, header):
    """Put neighbouring lines with the same key(line) = (name, rest) under one header.

    Headers and grouped lines come back as tuples, so that a second pass leaves them alone."""
    out, i = [], 0
    while i < len(lines):
        name, rest = key(lines[i])
        group, j = [rest], i + 1
        while name and j < len(lines):
            step = 2 if lines[j] == "--" and j + 1 < len(lines) else 1  # grep puts -- between separate places
            other, rest = key(lines[j + step - 1])
            if other != name:
                break
            group += ([None] if step == 2 else []) + [rest]
            j += step
        if name and len(group) > 1:
            out.append((header % name,))
            out += [("--" if g is None else "  " + g,) for g in group]
        else:
            out.append(lines[i])
            j = i + 1
        i = j
    return out


def group_paths(text, listing=False, folder=None):
    """Search results or a file list with each repeated path written once, or None if that saves little.

    A line whose file name is not certain stays as it is."""
    lines = text.split("\n")
    if len(text) < 1500 or any(ln[:2] == "  " for ln in lines):  # indented lines could be taken for grouped ones
        return None

    exists = {}

    def is_file(name):
        if name not in exists:  # never look up a network path that some text happens to hold
            exists[name] = bool(folder) and name[:2] not in ("//", "\\\\") and os.path.isfile(os.path.join(folder, name))
        return exists[name]

    def named(line):
        """(name, end of the name, whether a line number follows), or None."""
        m = FOUND.match(line)
        name = m and (m.group(1) or m.group(2))
        if not name or not re.search(r"[/\\.]", name):
            return None
        if not is_file(name):
            colons = [c.start() for c in islice(re.finditer(":", line[:300]), 6) if c.start() >= m.end()]
            if LONGER_NAME.match(line, m.end()) or any(is_file(line[:c]) for c in colons):
                return None
        return name, m.end(), bool(m.group(1))

    # In path-12-text the path could itself hold -12-, as in 2024-12-31-notes.md, so only names seen before a colon count.
    known = set() if listing else {f[0] for f in map(named, lines) if f and f[2]}

    def by_file(line):
        if listing or isinstance(line, tuple):
            return None, line
        found = named(line)
        around = [d for d in re.finditer(r"-(?=\d+-)", line[:300]) if line[:d.start()] in known] if known else []
        if around:
            return (None, line) if len(around) > 1 or (found and found[2]) else (line[:around[0].start()], line[around[0].end():])
        return (found[0], line[found[1]:]) if found else (None, line)

    def by_folder(line):
        m = None if isinstance(line, tuple) else IN_FOLDER.match(line)
        # In search results the folder has to end before the first colon, and in a list the line is only a path.
        if not m or (listing and m.end() < len(line)) or (not listing and line[m.end():m.end() + 1] != ":"):
            return None, line
        return m.group(1), line[m.end(1):]

    new = "\n".join(ln[0] if isinstance(ln, tuple) else ln for ln in runs(runs(lines, by_file, "%s:"), by_folder, "%s"))
    return GROUP_NOTE + new if len(new) + len(GROUP_NOTE) < 0.85 * len(text) else None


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


def save_output(event, text):
    name = hashlib.sha256((text + str(event.get("tool_use_id"))).encode("utf-8", "replace")).hexdigest()[:12]
    path = os.path.join(private_dir(os.path.join(CACHE, "output")), "%s.log" % name)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "w",
                   encoding="utf-8", errors="replace") as fh:
        fh.write(text)
    clean_up()
    return path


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
        skim_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skim.py")
        rules += ('\n- This folder has documents: %s%s. To look something up in one, run "%s" "%s" FILE --find '
                  "'word1|word2' with every term you need. Without --find it prints an outline. --lines A-B prints a part."
                  % (", ".join(found[:6]), " and more" if len(found) > 6 else "", sys.executable, skim_py))
        if any(os.path.splitext(f)[1].lower() in SHEETS for f in found):
            rules += (" To filter, count or add up a spreadsheet, run table.py from the same folder: "
                      "FILE --where 'Col=x' --where 'Date=2025-06' --sum Col --by Col. Without options it lists the columns.")
    return {"hookEventName": "SessionStart", "additionalContext": rules}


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


def run_hook():
    try:
        if os.environ.get("CLAUDE_PLUGIN_ROOT") and installed_by_hand():
            return
        event = EVENT
        kind = (event.get("hook_event_name"), event.get("tool_name"))
        handler = {("PostToolUse", "Grep"): after_search, ("PostToolUse", "Glob"): after_search,
                   ("PreToolUse", "Read"): before_read, ("PostToolUse", "Bash"): after_bash,
                   ("PostToolUse", "PowerShell"): after_bash,
                   ("SessionStart", None): session_start}.get(kind)
        if kind[0] == "PostToolUse" and str(kind[1]).startswith("mcp__"):
            handler = after_app
        result = handler(event) if handler else None
        if result:
            print(json.dumps({"hookSpecificOutput": result}))
    except Exception as exc:  # a broken hook must never block work
        if os.environ.get("LLM_TOKEN_OPTIMIZER_DEBUG"):
            print("llm-token-optimizer hook: %r" % exc, file=sys.stderr)


# ---------- install ----------

def is_ours(handler):
    # The second name is what early versions were called. Matching it lets an upgrade replace them.
    return bool(re.search(r"(?:llm-token-optimizer|token-saver)[^\"]*[/\\]hook\.py", str(handler.get("command", ""))))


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
            command = '"%s" "%s"' % (sys.executable.replace("\\", "/"), os.path.abspath(__file__).replace("\\", "/"))
            groups.append({"matcher": matcher,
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


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--install", action="store_true", help="add the hook to your settings")
    group.add_argument("--uninstall", action="store_true", help="remove the hook from your settings")
    group.add_argument("--cut", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--project", action="store_true", help="use this project's settings.local.json")
    args = ap.parse_args()
    if args.cut:
        cut_in_time()
    elif args.install or args.uninstall:
        settings(args.project, args.install)
    elif args.project:
        ap.error("--project needs --install or --uninstall")
    else:
        run_hook()


if __name__ == "__main__":
    main()
