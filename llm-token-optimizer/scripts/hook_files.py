"""The hook on long files: an outline instead of the text, and the files the hook keeps itself."""
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import time

from hook_common import CACHE, limit, private_dir

SKIP_EXTS = {".pdf", ".ipynb", ".eml", ".rtf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
MAX_BYTES = 5_000_000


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
            try:
                if time.time() - os.lstat(path).st_mtime > days * 86400:
                    shutil.rmtree(path) if group == "seen" and not os.path.islink(path) else os.unlink(path)
            except OSError:
                continue  # in use, or another session has just removed it


def save_output(event, text):
    name = hashlib.sha256((text + str(event.get("tool_use_id"))).encode("utf-8", "replace")).hexdigest()[:12]
    path = os.path.join(private_dir(os.path.join(CACHE, "output")), "%s.log" % name)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "w",
                   encoding="utf-8", errors="replace") as fh:
        fh.write(text)
    clean_up()
    return path


def outline_for(event, path, how):
    """Return an outline to show in place of a long file, or None to show the file."""
    import skim  # here, because most events do not need it and the hook has to start fast
    import count_tokens as counter
    from documents import DOCUMENTS
    counter._encoder_tried = True  # the estimate is enough here, and tiktoken may try to download a file on every call
    ext = skim.ext_of(path)
    if ext in SKIP_EXTS or not os.path.isfile(path) or os.path.getsize(path) > MAX_BYTES:
        return None
    # The cheap checks come first. A token is never less than one byte, and most files are too short.
    least_lines, least_tokens = limit("LLM_TOKEN_OPTIMIZER_LINES", 200), limit("LLM_TOKEN_OPTIMIZER_TOKENS", 6000)
    if ext not in DOCUMENTS and os.path.getsize(path) < least_tokens:
        return None
    text = skim.load(path)
    lines, tokens = text.count("\n") + 1, counter.count_tokens(text, counter.is_dense(path))
    if lines <= least_lines or tokens < least_tokens or was_shown(event, path):
        return None
    summary, items = skim.outline(text, ext, 60)
    shown, omitted = skim.fit(items, 60, summary.startswith("headings:"))
    while len(shown) > 1 and sum(len(skim.clip(t, 140)) + 2 * d + 12 for d, _, t in shown) > 7500:
        shown, omitted = shown[:-1], omitted + 1
    body = "\n".join("%s%s %s" % ("  " * d, w, skim.clip(t, 140)) for d, w, t in shown)
    # A whole read must cost clearly more than the outline, or this saves nothing. An outline costs an extra turn, and
    # for shorter files Claude mostly went on to read the whole file anyway.
    if tokens < 3 * counter.count_tokens(body, True):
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
            # Claude Code writes C:\ as /c/ in rules, so look for both.
            names = [p.replace("\\", "/") for p in (real, os.path.abspath(path))]
            names += [re.sub(r"^([A-Za-z]):", r"/\1", p) for p in names]
            if any(re.search("(?:^|/)%s(?:/|$)" % regex, p, re.I) for p in names) or re.search(r"[\[\]{}!]", glob):
                return False
    return True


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
