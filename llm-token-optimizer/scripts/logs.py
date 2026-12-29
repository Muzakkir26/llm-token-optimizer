"""Shortens logs and command output, for compress.py and the hook. Apart from compress.py because the hook has to start fast."""
import re

ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])|[^\n]\x08")
SERIOUS = (r"segmentation (?:fault|violation)|core dumped|access violation|bus error|illegal instruction|double free|unhandled|"
           r"uncaught|\bSIG(?:SEGV|ABRT|BUS|ILL|KILL|FPE)\b|error|exception|fail|fatal|critical|panic|traceback|killed|abort|assert|segfault|crash|out of memory|\boom\b|"
           r"^\s*(?:[\u2715\u2717\u2718\u274c\u00d7]|not ok\b)|"  # how jest, mocha, vitest and TAP mark a failed test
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
