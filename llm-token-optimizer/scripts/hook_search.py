"""The hook on search results: very long lines are cut around the matches, and repeated paths are written once."""
import faulthandler
import json
import os
import re
import shlex
import sys
import warnings
from itertools import islice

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


SECONDS = 2
HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hook.py")


def cut_long_lines(command, stdout):
    """Shorten search results from minified files, which have thousands of characters on one line.

    Returns (text, what was done), or None. A line stays whole if its matches cannot be found for certain."""
    if len(stdout) < 3000 or not SEARCH.search(command) or PRINTS.search(command):
        return None
    lines = stdout.split("\n")
    if not any(len(ln) > 2000 for ln in lines):
        return None
    import subprocess  # here, because most events do not need it and the hook has to start fast
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            patterns = search_patterns(command)
            # A pattern that repeats something can take minutes. Python cannot stop one, but it can stop a process.
            if any(re.search(r"[*+?{]", p.pattern) for group in patterns for p in group):
                done = subprocess.run([sys.executable, "-I", "-S", HOOK, "--cut"], timeout=SECONDS + 3, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, input=json.dumps([command, lines]).encode("ascii"))
                return tuple(json.loads(done.stdout.decode("ascii"))) if done.returncode == 0 and done.stdout else None
            return cut_lines(lines, patterns)
    except (subprocess.SubprocessError, OSError, ValueError, IndexError, OverflowError, RecursionError, re.error):
        return None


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
