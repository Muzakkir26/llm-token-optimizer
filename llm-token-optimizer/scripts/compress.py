#!/usr/bin/env python3
"""Compress text for use as model input. Compressed text goes to stdout, token
counts and the percentage saved go to stderr.

Level 1  whitespace, blank lines, repeated lines, code comments (not directives such as noqa)
Level 2  level 1 + filler phrases, email closings, standard legal disclaimers
Level 3  level 2 + keep only the highest-scoring sentences (loses content)

Logs and command output (.log files, or --as log) have their own levels:
Level 1  colour codes, blank lines, exact repeats, progress bars that were drawn over
Level 2  level 1 + runs of lines that differ only in numbers. Lines that look like trouble stay
Level 3  only lines that look like trouble, the lines around them and stack traces, plus the
         start and end

Quoted text, URLs, inline code, fenced code and email addresses pass through
unchanged. Code and data files only ever get level 1, whatever level you ask for.
Compressed code is for reading. Do not write it back over the source.

A pipe hides whether the command before it failed. In Bash, start with set -o pipefail:
  set -o pipefail; npm test 2>&1 | compress.py - --as log
"""
import argparse
import io
import math
import os
import re
import sys
import tokenize
from collections import Counter

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves it out
from documents import SHEETS  # noqa: E402
from count_tokens import DATA_EXTS, DEFAULT_PRICE, count_tokens, method_note, read_text  # noqa: E402

EDIT = "\x00@\x00"  # marks where a phrase was changed, removed by tidy()

C_COMMENTS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".java", ".go", ".c", ".h",
              ".cc", ".cpp", ".hpp", ".cs", ".swift", ".kt", ".kts", ".scala", ".dart",
              ".rs", ".php", ".css", ".scss", ".less"}
JS_LIKE = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}
HASH_COMMENTS = {".sh", ".bash", ".zsh", ".rb", ".r", ".yaml", ".yml", ".toml"}
CODE = C_COMMENTS | HASH_COMMENTS | {".py", ".pyi", ".sql", ".html", ".xml", ".vue",
                                     ".svelte", ".lua", ".pl", ".ini"}


class Vault:
    """Swaps protected text for placeholders and puts it back at the end."""

    def __init__(self):
        self.items = []

    def hide(self, text):
        self.items.append(text)
        return "\x00%d\x00" % (len(self.items) - 1)

    def hide_all(self, pattern, text, flags=0):
        return re.sub(pattern, lambda m: self.hide(m.group()), text, flags=flags)

    def restore(self, text):
        while re.search(r"\x00\d+\x00", text):
            text = re.sub(r"\x00(\d+)\x00", lambda m: self.items[int(m.group(1))], text)
        return text


# ---------- code comments ----------

# Comments that tools act on. They change what the code does or how it is checked, so they stay.
DIRECTIVE = re.compile(
    # These only count without a space after the comment sign.
    r"(?-i://(?:go:\w|export \w+\s*$|line \S*\d)|(?://\s*)?#(?:end)?region\b)|"
    r"(?:#|//+|/\*+)[!@#\s]*(?:type:|noqa\b|pragma\b|pylint:|pyright:|ruff:|mypy:|flake8[:=]|isort:|fmt:|yapf:|nosec\b|cython:|"
    r"distutils:|\+build\s|nolint\b|ts-(?:ignore|expect-error|nocheck|check)\b|eslint(?:-\w|\s+[\w@/-]+:)|js[hl]int\s+\w+:|tslint:|"
    r"(?:biome|prettier|tflint|swift-format|vite)-ignore|(?:istanbul|c8|v8)\s+ignore|webpack\w+:|__PURE__|__NO_SIDE_EFFECTS__|"
    r"@jsx|@flow\b|\$Flow\w|sourceMappingURL=|<reference\s|<amd-|nosonar\b|noinspection\s|clang-(?:format|tidy)|iwyu pragma|safety:|"
    r"swiftlint:|ktlint-|detekt:|phpcs:|phpstan-|psalm-|stylelint-|scalafmt:|scalastyle:|@dart\s*=|language=|coverage:ignore|"
    r"ignore(?:_for_file)?:|ignore[- ](?:next|line|file|start|end|block)\b|shellcheck\s+\w+=|rubocop:|frozen_string_literal:|"
    r"typed:|yamllint\s+(?:dis|en)able|yaml-language-server:|syntax=|checkov:)",
    re.I | re.M)


def is_directive(comment):
    """Whether a # comment, or a second one behind it as in "# why  # noqa", is a directive."""
    return any(DIRECTIVE.match(comment, m.start()) for m in re.finditer("#", comment))


NESTED = {".rs", ".swift", ".kt", ".kts", ".scala", ".dart"}  # block comments can hold block comments
MULTILINE = {".rs", ".php"}  # a plain string may run over several lines

def strip_python(src, vault):
    """Drop comments using Python's own tokenizer. Multi-line strings are hidden."""
    opens = {getattr(tokenize, n) for n in ("FSTRING_START", "TSTRING_START") if hasattr(tokenize, n)}
    closes = {getattr(tokenize, n) for n in ("FSTRING_END", "TSTRING_END") if hasattr(tokenize, n)}
    starts, pos = [], 0
    for line in src.splitlines(keepends=True):
        starts.append(pos)
        pos += len(line)
    starts.append(pos)

    def at(rowcol):
        return starts[rowcol[0] - 1] + rowcol[1]

    cuts, stack = [], []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in opens:
                stack.append(at(tok.start))
            elif tok.type in closes:
                begin = stack.pop()
                if not stack and "\n" in src[begin:at(tok.end)]:
                    cuts.append((begin, at(tok.end), True))
            elif stack:
                continue
            elif tok.type == tokenize.STRING and "\n" in tok.string:
                cuts.append((at(tok.start), at(tok.end), True))
            elif tok.type == tokenize.COMMENT and not is_directive(tok.string) and not (
                    tok.start[0] <= 2 and re.match(r"#!|#.*coding[:=]", tok.string)):
                cuts.append((at(tok.start), at(tok.end), False))
    except (tokenize.TokenError, SyntaxError):
        return None
    out, pos = [], 0
    for begin, end, keep in cuts:
        out.append(src[pos:begin])
        if keep:
            out.append(vault.hide(src[begin:end]))
        pos = end
    return "".join(out) + src[pos:]


def end_of_template(src, i):
    """Index just past the JS template literal that opens at src[i]."""
    i += 1
    while i < len(src):
        if src[i] == "\\":
            i += 2
        elif src[i] == "`":
            return i + 1
        elif src.startswith("${", i):
            depth, i = 1, i + 2
            while i < len(src) and depth:
                if src[i] == "`":
                    i = end_of_template(src, i)
                    continue
                if src[i] in "'\"":
                    i = end_of_string(src, i)
                    continue
                depth += {"{": 1, "}": -1}.get(src[i], 0)
                i += 1
        else:
            i += 1
    return i


def end_of_string(src, i, multiline=False):
    """Index just past the string that opens at src[i]. It ends with the line unless multiline."""
    quote, i = src[i], i + 1
    while i < len(src) and (multiline or src[i] != "\n"):
        if src[i] == "\\":
            i += 2
        elif src[i] == quote:
            return i + 1
        else:
            i += 1
    return i


def end_of_comment(src, i, nested):
    """Index just past the block comment that opens at src[i], or None if it never closes."""
    depth = 0
    for m in re.compile(r"/\*|\*/").finditer(src, i):
        if m.group() == "/*":
            depth += nested or not depth
        else:
            depth -= 1
        if not depth:
            return m.end()
    return None


def strip_c_like(src, ext, vault):
    if ext == ".go" and re.search(r'(?m)^import "C"', src):
        return None  # the comment above it is C code
    # Raw strings and heredocs need a real parser. Leave those files alone.
    if re.search(r'\bR"[^\s()\\]*\(|\br#*"|<<<|@"|@\$"|\$@"|#"', src):
        return None
    out, i, n = [], 0, len(src)
    while i < n:
        ch = src[i]
        if src.startswith('"""', i):
            end = src.find('"""', i + 3)
            end = n if end < 0 else end + 3
            out.append(vault.hide(src[i:end]))
        elif ch == "`":
            if ext in JS_LIKE:
                end = end_of_template(src, i)
            else:
                end = src.find("`", i + 1)
                end = n if end < 0 else end + 1
            out.append(vault.hide(src[i:end]))
        elif ch == "'" and ext == ".rs" and not RUST_CHAR.match(src, i):
            end = i + 1  # a lifetime such as 'a
            out.append(ch)
        elif ch == "'" and ext in C_FAMILY and i + 1 < n and src[i + 1].isalnum() and IN_NUMBER.search("".join(out[-40:])):
            end = i + 1  # a digit separator, as in 1'000
            out.append(ch)
        elif ch in "'\"":
            end = end_of_string(src, i, ext in MULTILINE)
            out.append(vault.hide(src[i:end]) if "\n" in src[i:end] else src[i:end])
        elif ext in (".css", ".scss", ".less") and re.compile(r"url\(\s*[^'\"\s]").match(src, i):
            end = src.find(")", i) + 1 or n
            out.append(src[i:end])
        elif src.startswith("/*", i):
            end = end_of_comment(src, i, ext in NESTED)
            if end is None:
                return None  # misread, so do not drop the rest of the file
            out.append(src[i:end] if DIRECTIVE.match(src, i) else "\n" if "\n" in src[i:end] else " ")
        elif src.startswith("//", i) and ext != ".css" and (i == 0 or src[i - 1] != ":"):
            end = src.find("\n", i)
            end = n if end < 0 else end
            if DIRECTIVE.match(src, i):
                out.append(src[i:end])
        elif ch == "/" and ext in JS_LIKE and starts_regex(out):
            m = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*").match(src, i)
            end = m.end() if m else i + 1
            out.append(src[i:end])
        else:
            end = i + 1
            out.append(ch)
        i = end
    return "".join(out)


RUST_CHAR = re.compile(r"'(?:\\(?:x[0-9a-fA-F]{2}|u\{[^}]*\}|.)|[^\\'\n])'")


C_FAMILY = {".c", ".h", ".cc", ".cpp", ".hpp"}
IN_NUMBER = re.compile(r"(?<![\w.'])\.?\d[\w.']*$")  # not the L of L'x' or the u8 of u8'x'


def starts_regex(out):
    before = "".join(out[-40:]).rstrip()
    if before.endswith(")"):  # a regex after `if (...)`, a division after any other bracket
        depth, k = 0, len(out)
        while k and len(out) - k < 5000:
            k -= 1
            depth += {")": 1, "(": -1}.get(out[k], 0)
            if not depth and out[k] == "(":
                return bool(re.search(r"\b(?:if|while|for|with)\s*$", "".join(out[max(0, k - 10):k])))
        return False
    return (not before or before[-1] in "(,=:[!&|?{};+-*%~^<>"
            or bool(re.search(r"\b(?:return|typeof|case|in|of|void|delete|throw|else|do)$", before)))


def comment_start(line):
    """Index of the # that opens a comment, or None if there is none or a quote makes it unclear."""
    if line.lstrip().startswith("#"):
        return line.index("#")
    if "`" in line or re.search(r"\\['\"]", line):
        return None
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and line[i - 1].isspace() and line[i + 1:i + 2].isspace():
            return i
        elif ch == "#" and line[i - 1].isspace() and DIRECTIVE.match(line, i):
            return i
    return None


def quoted_lines(lines):
    """Numbers of the shell lines that start inside a quoted string, or None if the last quote never closes."""
    quote, found = "", set()
    for n, line in enumerate(lines):
        if quote:
            found.add(n)
        i = 0
        while i < len(line):
            ch = line[i]
            if ch == "\\" and quote != "'":
                i += 1
            elif quote:
                quote = "" if ch == quote else quote
            elif ch in "'\"":
                quote = ch
            elif ch == "#" and (i == 0 or line[i - 1] in " \t;"):
                break
            i += 1
    return None if quote else found


def strip_hash(src, ext):
    # Heredocs and YAML block scalars can hold lines that only look like comments.
    if "<<" in src or '"""' in src or "'''" in src or "=begin" in src:
        return None
    if ext in (".yaml", ".yml") and re.search(r"(?m)[|>][+-]?\d?[ \t]*$", src):
        return None
    lines = src.split("\n")
    quoted = quoted_lines(lines) if ext in (".sh", ".bash", ".zsh") else set()
    if quoted is None:
        return None
    for n, line in enumerate(lines):
        if n == 0 and line.startswith("#!") or n in quoted:
            continue
        at = comment_start(line)
        if at is not None and not is_directive(line[at:]):
            lines[n] = line[:at].rstrip()
    return "\n".join(lines)


def compress_code(src, ext, notes):
    vault, stripped = Vault(), None
    if ext in (".py", ".pyi"):
        stripped = strip_python(src, vault)
    elif ext in C_COMMENTS:
        stripped = strip_c_like(src, ext, vault)
    elif ext in HASH_COMMENTS:
        stripped = strip_hash(src, ext)
    if stripped is None:
        # Without a safe parse, blank lines may sit inside strings. Change nothing.
        notes.append("comments kept: cannot strip them safely from this file")
        return src
    lines = [ln.rstrip() for ln in stripped.split("\n")]
    return vault.restore("\n".join(ln for ln in lines if ln))


def compress_data(text, ext):
    if ext == ".json":  # whitespace outside strings has no meaning in JSON
        return re.sub(r'("(?:\\.|[^"\\])*")|\s+', lambda m: m.group(1) or "", text)
    if ext in (".csv", ".tsv") and text.count('"') % 2:
        return text
    return re.sub(r'("(?:""|[^"])*")|\n\s*\n', lambda m: m.group(1) or "\n", text).strip("\n")


# ---------- logs and command output ----------

ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])|[^\n]\x08")
SERIOUS = (r"segmentation (?:fault|violation)|core dumped|access violation|bus error|illegal instruction|double free|unhandled|"
           r"uncaught|\bSIG(?:SEGV|ABRT|BUS|ILL|KILL|FPE)\b|error|exception|fail|fatal|critical|panic|traceback|killed|abort|assert|segfault|crash|out of memory|\boom\b|"
           r"caused? ?by|\bcause:|^E\s|\b(?:ENOENT|EACCES|EPERM|EEXIST|EADDRINUSE|ECONN[A-Z]+|ETIMEDOUT|EPIPE|ENOSPC|ENOMEM|"
           r"ENOTFOUND|EHOSTUNREACH|ERESOLVE|EMFILE|ELIFECYCLE)\b|\bHTTP\S*\s+5\d\d\b|\bstatus(?:[ _]?code)?[\"']?[=:\s]+5\d\d\b|"
           r"\"\s5\d\d\b|\bexit(?:ed)?(?: with)?(?: code| status)?[=:\s]+[1-9]")
SERIOUS_LINE = re.compile(SERIOUS, re.I)
TROUBLE = re.compile(SERIOUS + r"|warn|denied|refused|rejected|timed? ?out|cannot|can't|could not|unable|not found|no such|"
                     r"missing|invalid|undefined|unexpected|unresolved|unreachable|mismatch|conflict|corrupt|violat|deprecat|"
                     r"\bnot (?:met|set|satisfied|installed|applied|executed|supported|allowed|permitted|ready|run|defined|configured|"
                     r"available|enough)\b|\b(?:did|does|do|was|were|has|have)(?: not|n't) (?:be |been )?(?:run|start|complet|finish|match|"
                     r"exist|meet|met|respond|compile|load|pass|support|build|execut|appl|set|install)|"
                     r"\b(?:below|under|over|above|exceed\w*)\b.{0,40}\b(?:threshold|minimum|maximum|limit|quota|budget|required)\b|"
                     r"vulnerab|\bCVE-\d|insecure|\bunmet\b|incompatible|unsupported|unsatisf|roll(?:ed|ing) back|\bin use\b|"
                     r"\bis required\b|\brequires a peer|\bno tests? (?:ran|found|were)|\b0 tests? ran|pending migration|"
                     r"skipp|\bexpected\b|\bactual\b|(?:\bHTTP\S*\s+|\bstatus(?:[ _]?code)?[\"']?[=:\s]+|\"\s)"
                     r"(?:401|403|404|408|409|422|429)\b", re.I)
FATAL = re.compile(r"fatal|panic|\boom\b|out of memory|killed|segfault|segmentation (?:fault|violation)|core dumped|access violation|SIGSEGV", re.I)
# Lines of a stack trace: Python, Java, JavaScript, C#, Rust and Go.
FRAME = re.compile(r"\s*File \"|\s+at \S|\s*\d+: +0x|\s*\.\.\. \d+ more|\s+\S+\.\w+:\d+|\s*-->? \S+:\d+|\s*\d* \| |\s*[\^~]{2,}")
STAMP = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?|\b\d\d:\d\d:\d\d(?:[.,]\d+)?\b")


def last_drawn(line):
    """What is left on screen of a line that was drawn over with carriage returns, and any trouble it showed on the way."""
    parts = [p for p in line.split("\r") if p.strip()]
    return [p for p in parts[:-1] if TROUBLE.search(p)] + parts[-1:]


def compress_log(text, level, notes):
    text = ANSI.sub("", text).replace("\r\n", "\n")
    lines = [ln.rstrip() for ln in text.split("\n")]
    if "\r" in text:
        drawn = sum(ln.count("\r") for ln in lines)
        lines = [p.rstrip() for ln in lines for p in (last_drawn(ln) if "\r" in ln else [ln])]
        notes.append("progress updates that were drawn over: up to %d hidden" % drawn)
    lines = [ln for ln in lines if ln]

    def key(line):
        if level == 1:
            return line
        line = STAMP.sub("<t>", line)
        if TROUBLE.search(line) or FRAME.match(line):
            return line  # two errors with different numbers are different errors
        line = re.sub(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,}\b", "#", line)  # hashes and ids
        return re.sub(r"\d+(?:[.,:]\d+)*", "#", re.sub(r"[#=>.\-\u2588\u2501 ]{4,}", " ", line))

    out, i, hidden = [], 0, 0
    while i < len(lines):
        j, k = i + 1, key(lines[i])
        while j < len(lines) and key(lines[j]) == k:
            j += 1
        run = j - i
        if run > 1 and len(set(lines[i:j])) == 1:
            out.append("%s  [x%d]" % (lines[i], run))
            hidden += run - 1
        elif run > 3:
            out += [lines[i], "[... %d similar lines]" % (run - 2), lines[j - 1]]
            hidden += run - 2
        else:
            out += lines[i:j]
        i = j
    if hidden:
        notes.append("repeated or similar lines hidden: %d" % hidden)
    if level == 3 and len(out) > 20:
        keep = set(range(3)) | set(range(len(out) - 10, len(out)))
        serious = [bool(SERIOUS_LINE.search(line)) for line in out]
        few = sum(serious) <= 8  # the cause is often a few lines before the error
        for n, line in enumerate(out):
            if serious[n]:
                before = 8 if few else 5 if FATAL.search(line) else 2
                keep |= set(range(max(0, n - before), min(len(out), n + 3)))
                end = n + 1
                while end < len(out) and end - n < 60 and (FRAME.match(out[end]) or FRAME.match(out[end - 1])):
                    end += 1
                keep |= set(range(n, min(end + 1, len(out))))  # one more, for the message under the trace
            elif TROUBLE.search(line):
                keep |= set(range(max(0, n - 2), min(len(out), n + 3)))
        short, last = [], -1
        for n in sorted(keep):
            if n > last + 1:
                short.append("[... %d lines]" % (n - last - 1))
            short.append(out[n])
            last = n
        notes.append("level 3 kept %d of %d lines: content was removed" % (len(keep), len(out)))
        out = short
    return "\n".join(out)


# ---------- level 2 rules ----------

# (phrase, replacement). A space matches any run of whitespace. Phrases that end
# in ',' also match without the comma. Every rule must keep the meaning: no
# hedges (may, might, I think) and no words that flip under "not".
RULES = [
    # wordy connectors
    ("in order to", "to"),
    ("in order for", "for"),
    ("so as to", "to"),
    ("due to the fact that", "because"),
    ("owing to the fact that", "because"),
    ("in light of the fact that", "because"),
    ("in view of the fact that", "because"),
    ("for the reason that", "because"),
    ("because of the fact that", "because"),
    ("given the fact that", "given that"),
    ("in spite of the fact that", "although"),
    ("despite the fact that", "although"),
    ("in the event that", "if"),
    ("under circumstances in which", "when"),
    ("until such time as", "until"),
    ("at this point in time", "now"),
    ("at the present time", "now"),
    ("at that point in time", "then"),
    ("in the near future", "soon"),
    ("during the course of", "during"),
    ("in the process of", ""),
    ("prior to", "before"),
    ("subsequent to", "after"),
    ("for the purpose of", "for"),
    ("for the purposes of", "for"),
    ("with regard to", "about"),
    ("with regards to", "about"),
    ("in regard to", "about"),
    ("pertaining to", "about"),
    ("with the exception of", "except"),
    ("in close proximity to", "near"),
    ("in the vicinity of", "near"),
    ("by means of", "by"),
    ("in addition to this,", "also,"),
    ("regardless of whether or not", "regardless of whether"),
    # quantities and time
    ("a large number of", "many"),
    ("a significant number of", "many"),
    ("a small number of", "a few"),
    ("the majority of", "most"),
    ("on a daily basis", "daily"),
    ("on a weekly basis", "weekly"),
    ("on a monthly basis", "monthly"),
    ("on a regular basis", "regularly"),
    ("in a timely manner", "promptly"),
    ("each and every", "every"),
    ("first and foremost,", "first,"),
    # weak verbs
    ("has the ability to", "can"),
    ("have the ability to", "can"),
    ("is able to", "can"),
    ("are able to", "can"),
    ("make use of", "use"),
    ("makes use of", "uses"),
    ("making use of", "using"),
    ("utilize", "use"),
    ("utilizes", "uses"),
    ("utilized", "used"),
    ("utilizing", "using"),
    ("take into consideration", "consider"),
    ("takes into consideration", "considers"),
    ("take into account", "consider"),
    ("made a decision to", "decided to"),
    ("make a decision to", "decide to"),
    ("come to the conclusion that", "conclude that"),
    ("came to the conclusion that", "concluded that"),
    ("is in need of", "needs"),
    ("are in need of", "need"),
    # redundant pairs
    ("absolutely essential", "essential"),
    ("completely eliminate", "eliminate"),
    ("end result", "result"),
    ("final outcome", "outcome"),
    ("past history", "history"),
    ("future plans", "plans"),
    ("advance planning", "planning"),
    ("basic fundamentals", "fundamentals"),
    # filler, deleted
    ("it is important to note that", ""),
    ("it is important to remember that", ""),
    ("it is important to mention that", ""),
    ("it is worth noting that", ""),
    ("it is worth mentioning that", ""),
    ("it's worth noting that", ""),
    ("it's important to note that", ""),
    ("it should be noted that", ""),
    ("it should be mentioned that", ""),
    ("it goes without saying that", ""),
    ("please note that", ""),
    ("please be advised that", ""),
    ("please be aware that", ""),
    ("i would like to point out that", ""),
    ("i just wanted to let you know that", ""),
    ("i am writing to inform you that", ""),
    ("i wanted to let you know that", ""),
    ("we would like to inform you that", ""),
    ("as you may already know,", ""),
    ("as you may know,", ""),
    ("as you are probably aware,", ""),
    ("as previously mentioned,", ""),
    ("as mentioned previously,", ""),
    ("as i mentioned earlier,", ""),
    ("as a matter of fact,", ""),
    ("needless to say,", ""),
    ("when all is said and done,", ""),
    ("in today's fast-paced world,", ""),
    ("basically,", ""),
    ("of course,", ""),
]

_table = {" ".join(p.rstrip(",").split()): (r, p.endswith(",")) for p, r in RULES}
_alternatives = "|".join(re.escape(p).replace(r"\ ", r"\s+")
                         for p in sorted(_table, key=len, reverse=True))
PHRASES = re.compile(
    # Not part of a longer name, path, call or hyphenated word, and not negated.
    r"(?:(?P<lead>,[ \t]*)|(?<![\w.\-/\\$@#])(?<!\bnot\s)(?<!n't\s))"
    r"(?P<phrase>%s)(?![\w(=\-/\\]|\.\w|'\w)(?P<comma>,?)" % _alternatives, re.I)

QUANTITIES = {"many", "a few", "most"}
# Words that are safe to capitalise. Anything else could be a name such as npm.
COMMON = set("""a an the this that these those it its we you they he she i there here if when while
because although before after during until to for from in on at by of with without all any each every
some many most few no not our your their my his her what which who how why where now then also soon
first next can may must should will would could do does did is are was were has have had as and or but
so both only use please let near about except since once decide consider""".split())


def apply_phrases(text):
    """Deletions run first: they can expose a wordy phrase at a sentence start."""
    for deleting in (True, False, True):
        text = run_rules(text, deleting)
    return text


def run_rules(text, deleting):
    def swap(m):
        phrase = " ".join(m.group("phrase").split())
        new, takes_comma = _table[phrase.lower()]
        if deleting != (new == ""):
            return m.group()
        lead, comma = m.group("lead") or "", m.group("comma")
        before = text[:m.start("phrase")].rstrip(" \t")
        at_start = not before or before[-1] in ".!?:\n" or bool(re.search(r"(?m)^\s*(?:[-*+>]|\d+[.)])$", before))
        # Capitals in mid-sentence, or in a run of capitalised words, suggest a name.
        first_upper = phrase[0].isupper() and phrase != phrase.lower().replace("i ", "I ")
        if first_upper and not at_start:
            return m.group()
        after = text[m.end():]
        if phrase.lower() == "in the process of" and not re.search(r"(?:\b(?:am|is|are|was|were|be|been)|'(?:m|s|re))$", before, re.I):
            return m.group()  # "errors in the process of hiring"
        if phrase.lower() == "have the ability to" and re.search(
                r"\b(?:to|not|may|might|must|will|would|should|could|can|do|does|did)$|n't$", before, re.I):
            return m.group()  # "will have the ability to"
        if new in QUANTITIES and re.match(r"\s+(?:the|this|that|these|those|my|our|your|his|her|its|their|them|us|it|you)\b", after, re.I):
            new += " of"
        if takes_comma:
            if not comma and not at_start:
                return m.group()  # "of course" inside another phrase
            if new:
                comma = ","
            elif comma:
                if not lead and not at_start:
                    return m.group()  # "matter of course, ..."
                comma, lead = "", ""  # ", of course," is one parenthetical
        elif not new and at_start:
            comma = ""  # "Please note that, ..."
        if new and at_start and first_upper:
            new = new[0].upper() + new[1:]
        cap = "^" if at_start and first_upper and not new else ""
        return lead + EDIT + cap + new + comma

    return tidy(PHRASES.sub(swap, text))


def tidy(text):
    mark = re.escape(EDIT)
    text = re.sub(r"(%s\^?)[ \t]+" % mark, r"\1", text)
    text = re.sub(r"(?<=\w)(?=%s\w)" % mark, " ", text)

    def article(m):
        word = m.group(3).lower()
        vowel = word[0] in "aeiou" and not re.match(r"uni|us[eu]|eu|one\b|once\b|uti", word)
        vowel = vowel or bool(re.match(r"hour|honest|honou?r|heir", word))
        return m.group(1) + ("n" if vowel else "") + m.group(2) + EDIT + m.group(3)

    text = re.sub(r"\b([Aa])n?(\s+)%s([A-Za-z]+)" % mark, article, text)

    def capital(m):
        word = m.group(1)
        return word.capitalize() if word in COMMON else word

    text = re.sub(mark + r"\^([a-z]+)\b", capital, text)
    text = re.sub(mark + r"\^?", "", text)
    text = re.sub(r"[ \t]+([,.;:!?])(?=\s|$)", r"\1", text)
    text = re.sub(r"(?m)(?<=\S)[ \t]{2,}", " ", text)
    return re.sub(r"[ \t]+$", "", text, flags=re.M)


# ---------- level 2 boilerplate ----------

COPYRIGHT = re.compile(r"\s*(?:(?:\u00a9|\(c\)|copyright)[^.!?]{0,80}[.,]?\s*)?all rights reserved[.!]?\s*$", re.I)
DISCLAIMER = re.compile(
    r"\bif you are not (?:the|an) (?:named |intended )+(?:recipient|addressee)\b[^.]*"
    r"\b(?:notify (?:us|me|the sender)|delete|destroy|disclos\w+|disseminat\w+|distribut\w+|copy(?:ing)?|prohibited|unlawful)\b|"
    r"(?:e-?mail|message|communication)[^.]*\b(?:confidential|privileged)\b[^.]*"
    r"\b(?:intended|addressee|solely|attachments?)\b|received this (?:e-?mail|message|communication) in error|"
    r"consider the environment before printing|"
    r"^\s*(?:sent from my \w+|get outlook for \w+|unsubscribe\b[^.]{0,60}|"
    r"(?:to unsubscribe|click here to unsubscribe)\b.*|view (?:this email )?in (?:your )?browser)[.!]?\s*$",
    re.I | re.S)
PLEASANTRY = re.compile(
    r"^\s*(?:i hope (?:this|that|you|all)[^.!?]{0,60}(?:well|finds you[^.!?]*)|"
    r"(?:please )?(?:do not|don't) hesitate to (?:contact|reach out to|ask|call|email) ?(?:me|us)?(?: (?:if|with|should)[^.!?]*)?|"
    r"(?:please )?feel free to (?:contact|reach out to|ask) ?(?:me|us)?(?: (?:if|with|should)[^.!?]*)?|"
    r"(?:please )?let (?:me|us) know if you have any (?:further |other |additional )?questions[^.!?]{0,30}|"
    r"(?:if you have any (?:further |other )?questions,? )(?:please )?(?:do not hesitate|don't hesitate|feel free) to (?:contact|reach out to|ask|call|email) ?(?:me|us)?|"
    r"thank you (?:very much |so much )?(?:in advance )?for your (?:time|attention|patience|consideration|understanding)[^.!?]{0,40}|"
    r"(?:i|we) look forward to hearing from you[^.!?]{0,20})[.!]?\s*$", re.I)
SIGN_OFF = re.compile(
    r"\s*(?:--|(?:(?:best|kind|warm|many)\s+)?(?:regards|wishes|thanks)|best|sincerely(?: yours)?|"
    r"yours (?:sincerely|truly|faithfully)|cheers|thank you|respectfully),?\s*$", re.I)
ABBREV = re.compile(r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|vs|etc|e\.g|i\.e|No|Fig|Inc|Ltd|Co|Corp|approx|al"
                    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)|\b[A-Z])\.$")


def split_sentences(text):
    parts, last = [], 0
    for m in re.finditer(r"(?<=[.!?])[)\]]*\s+(?=[\"'(\[]?[A-Z0-9\x00])", text):
        if not ABBREV.search(text[last:m.start() + 1].rstrip()):
            parts.append(text[last:m.end()])
            last = m.end()
    parts.append(text[last:])
    return [p for p in parts if p.strip()]


def is_boilerplate(sentence):
    """Standard wording only. A sentence that carries a number or an address is a fact."""
    return bool(COPYRIGHT.match(sentence)
                or (DISCLAIMER.search(sentence) or PLEASANTRY.match(sentence)) and not re.search(r"\d", sentence))


def drop_boilerplate(text):
    """Work paragraph by paragraph, before blank lines go."""
    paras = []
    for para in re.split(r"\n[ \t]*\n", text):
        if COPYRIGHT.match(para) or DISCLAIMER.search(para) or re.search(r"all rights reserved|hesitate|feel free|hope|let (?:me|us) know|thank you|look forward", para, re.I):
            kept = []
            for line_group in re.split(r"(?<=[.!?,:])\n", para):
                sents = split_sentences(line_group)
                keep = [s for s in sents if not is_boilerplate(s)]
                if keep:
                    kept.append("".join(keep).rstrip())
            para = "\n".join(kept)
        if para.strip():
            paras.append(para)
    lines = "\n\n".join(paras).split("\n")
    # Closing signature: drop the "Kind regards" line, keep the name and contact details.
    for i in range(len(lines) - 1, max(-1, len(lines) - 14), -1):
        if SIGN_OFF.match(lines[i]):
            tail = [ln.strip() for ln in lines[i + 1:] if ln.strip()]
            if lines[i].strip() == "--" and (len(tail) > 7 or any(len(t) >= 70 or re.search(r"[.!?]$", t) for t in tail)):
                continue  # a divider between paragraphs
            del lines[i]
            break
    return "\n".join(lines)


# ---------- prose ----------

def protect(text, vault):
    text = vault.hide_all(r"^([ \t]*)(`{3,}|~{3,})[^\n]*\n(?:.*?\n)??[ \t]*\2[`~]*[ \t]*$", text, re.M | re.S)
    text = vault.hide_all(r"(?<!`)(`+)(?!`)(?:[^\n]|\n(?!\s*\n))+?(?<!`)\1(?!`)", text)
    text = vault.hide_all(r"^[ \t]*>[^\n]*", text, re.M)                     # quoted lines
    text = vault.hide_all(r"\b(?:[a-z][a-z0-9+.\-]*://|www\.)[^\s<>\"']*[^\s<>\"'.,;:!?)\]]", text, re.I)
    text = vault.hide_all(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+", text)          # email addresses
    text = vault.hide_all(r'"(?:[^"\n]|\n(?!\s*\n))+"|\u201c[^\u201d]+\u201d|\u00ab[^\u00bb]+\u00bb', text)
    return vault.hide_all(r"(?<![\w'])'(?=\S)[^'\n]*(?:(?<=\w)'(?=\w)[^'\n]*)*(?<=\S)'(?!\w)|\u2018[^\u2019\n]+\u2019(?!\w)", text)


def squeeze_prose(text, notes):
    out, seen, dropped = [], set(), 0
    prev = None
    for line in text.split("\n"):
        line = line.rstrip()
        if not line:
            continue
        indent = re.match(r"[ \t]*", line).group()
        body = line[len(indent):]
        is_list = re.match(r"(?:[-*+]|\d+[.)])\s", body)
        if len(indent.expandtabs(4)) >= 4 and not is_list:
            out.append(line)  # could be an indented code block
            prev = line
            continue
        body = re.sub(r"[ \t\u00a0]+", " ", body)
        line = (indent if is_list else "") + body
        if body.startswith("#"):
            seen = set()  # the same line under another heading can mean something else
        has_words = re.search(r"[A-Za-z]{2}|\x00", body)
        table = body.startswith("|")
        if has_words and not table and (line == prev or (len(body) >= 40 and body in seen)):
            dropped += 1
            continue
        seen.add(body)
        prev = line
        out.append(line)
    if dropped:
        notes.append("repeated lines dropped: %d" % dropped)
    return "\n".join(out)


STOP = COMMON | set("""be been being than into over under more less such other them us me him own same too
just up down out off again further very between through against nor""".split())


def summarize(text, ratio, notes):
    """Keep the highest-scoring sentences, in their original order."""
    units = []  # [text, separator, is_candidate]
    lines, i = text.split("\n"), 0
    fixed = re.compile(r"\s*(?:#|\||\x00\d+\x00\s*$)|[ \t]{4,}|\s*[-=*_]{3,}\s*$")
    item = re.compile(r"\s*(?:[-*+]|\d+[.)])\s")
    while i < len(lines):
        if fixed.match(lines[i]):
            units.append([lines[i], "\n", False])
            i += 1
            continue
        block = [lines[i]]
        # Join hard-wrapped lines: a long line without end punctuation goes on.
        while (i + 1 < len(lines) and len(lines[i]) >= 50 and not re.search(r"[.!?:]$", lines[i])
               and not fixed.match(lines[i + 1]) and not item.match(lines[i + 1])):
            i += 1
            block.append(lines[i])
        i += 1
        sents = split_sentences("\n".join(block))
        for n, sent in enumerate(sents):
            units.append([sent.strip(), "\n" if n == len(sents) - 1 else " ", True])
    cands = [n for n, u in enumerate(units) if u[2]]
    if len(cands) < 5:
        notes.append("level 3 skipped: fewer than 5 sentences")
        return text
    bags = {n: Counter(w for w in re.findall(r"[^\W\d_][\w'-]+", units[n][0].lower()) if w not in STOP)
            for n in cands}
    docs = Counter(w for bag in bags.values() for w in bag)
    corpus = Counter()
    for bag in bags.values():
        corpus.update(bag)
    scores, after_heading = {}, True
    for n in range(len(units)):
        if n not in bags:
            after_heading = True
            continue
        bag, sent = bags[n], units[n][0]
        # Words central to the whole text score high, words in every sentence do not.
        weight = sum(corpus[w] * math.log(1 + len(cands) / docs[w]) for w in bag)
        score = weight / math.sqrt(len(bag) + 3)
        score *= 1 + 0.25 * min(3, len(re.findall(r"\d[\d.,]*", re.sub(r"\x00\d+\x00", "", sent))))
        if re.search(r"\b(?:not|never|no|must|cannot|except|unless|only|deadline|required|decided)\b|n't\b", sent, re.I):
            score *= 1.25
        if after_heading:
            score *= 1.3
        scores[n], after_heading = score, False
    budget = ratio * sum(len(units[n][0]) for n in cands)
    keep, used = set(), 0
    for n in sorted(cands, key=lambda k: -scores[k]):
        size = len(units[n][0])
        if not keep or used + size <= budget:
            keep.add(n)
            used += size
    notes.append("level 3 kept %d of %d sentences: content was removed" % (len(keep), len(cands)))
    out = ""
    for n, (body, sep, cand) in enumerate(units):
        if not cand or n in keep:
            out += body + sep
        elif sep == "\n" and out and not out.endswith("\n"):
            out = out.rstrip() + "\n"
    return out.strip("\n")


def compress(text, level=2, ext="", ratio=0.5):
    """Return (compressed text, notes)."""
    notes = []
    if ext == ".log":
        return compress_log(text, level, notes), notes
    if "\0" in text:  # not real text, and the placeholders of Vault use this character
        return text, ["looks like binary data: left unchanged"]
    if ext in SHEETS:
        ext = ".csv"
    if ext in DATA_EXTS - HASH_COMMENTS - {".ini", ".log"} or ext in CODE:
        if level > 1:
            notes.append("code or data: used level 1, since levels 2 and 3 are for prose")
        if ext in CODE:
            return compress_code(text, ext, notes), notes
        return compress_data(text, ext), notes
    vault = Vault()
    text = protect(text, vault)
    if level >= 2:
        text = drop_boilerplate(text)
    text = squeeze_prose(text, notes)
    if level >= 2:
        text = by_section(text)
    if level >= 3:
        text = summarize(text, ratio, notes)
    return vault.restore(text), notes


def by_section(text):
    """Apply the phrase rules, but leave headings and table rows alone."""
    out, block = [], []
    for line in text.split("\n") + ["#"]:
        if line.startswith(("#", "|")):
            if block:
                out.append(apply_phrases("\n".join(block)))
                block = []
            out.append(line)
        else:
            block.append(line)
    return "\n".join(out[:-1])


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", help="file to compress, or - for stdin")
    ap.add_argument("--level", type=int, choices=[1, 2, 3], default=2, help="default: 2")
    ap.add_argument("--ratio", type=float, default=0.5,
                    help="level 3: share of the prose to keep, 0-1 (default: 0.5)")
    ap.add_argument("--as", dest="ext", metavar="EXT",
                    help="treat the input as this file type, e.g. --as py for code or --as log for command output on stdin")
    ap.add_argument("--model", choices=list(DEFAULT_PRICE), default="claude",
                    help="model family for the token counts (default: claude)")
    args = ap.parse_args()
    if not 0 < args.ratio <= 1:
        ap.error("--ratio must be above 0 and at most 1")
    ext = args.ext or os.path.splitext(args.file)[1]
    ext = ("." + ext.lstrip(".")).lower() if ext else ""
    try:
        text = read_text(args.file)
    except (ValueError, OSError) as exc:
        sys.exit("compress: %s: %s" % (args.file, exc))
    result, notes = compress(text, args.level, ext, args.ratio)
    print(result)
    sys.stdout.flush()
    dense = ext in CODE | DATA_EXTS | {".log"}
    before = count_tokens(text, dense, args.model)
    after = count_tokens(result, dense, args.model)
    for note in notes:
        print("note: " + note, file=sys.stderr)
    print("tokens: %d -> %d, saved %.1f%% | %s" % (
        before, after, 100 * (before - after) / before if before else 0, method_note(args.model)),
        file=sys.stderr)


if __name__ == "__main__":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
