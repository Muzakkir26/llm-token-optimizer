"""Readers for LibreOffice files, e-mail, e-books and RTF. documents.py calls them. Each returns plain text."""
import email
import email.policy
import posixpath
import re
from html.parser import HTMLParser
from urllib.parse import unquote
from xml.etree import ElementTree

from documents import HIDDEN, DocumentError, Package, attr, cell_text, child, counted, letters, local, merged_note, plain, ranges


# ---------- LibreOffice (OpenDocument) ----------

class Open(Package):
    def content(self, name="content.xml"):
        manifest = self.zip.read("META-INF/manifest.xml") if "META-INF/manifest.xml" in self.names else b""
        if b"encryption-data" in manifest:
            raise DocumentError("the file needs a password")
        root = self.xml(name)
        if root is None and name == "content.xml":
            raise DocumentError("no document inside")
        return root


def odf_text(node):
    """Visible text under a node, with notes and comments where they stand."""
    out = [node.text or ""]
    for c in node:
        name = local(c)
        if name == "s":
            out.append(" " * min(int(attr(c, "c") or 1), 200))
        elif name in ("tab", "line-break"):
            out.append("\t" if name == "tab" else "\n")
        elif name == "note":
            out.append(" [note: %s]" % " ".join(odf_text(child(c, "note-body")).split()) if child(c, "note-body") is not None else "")
        elif name == "annotation":
            who = child(c, "creator")
            body = " ".join(" ".join(odf_text(p) for p in c if local(p) in ("p", "list")).split())
            out.append(" [comment%s: %s]" % (" by " + who.text if who is not None and who.text else "", body))
        elif name == "a":
            text, to = odf_text(c), attr(c, "href") or ""
            out.append(text + (" <%s>" % to if "://" in to and to not in text else ""))
        elif name == "object" and c.get("told"):
            out.append("\n" + c.get("told") + "\n")
        elif name == "list-item" and child(c, "number") is not None and child(c, "number").text:
            out.append(child(c, "number").text.strip() + " " + odf_text(c))
        elif name not in ("tracked-changes", "note-citation", "annotation-end", "desc", "title", "number"):
            text = odf_text(c)
            out.append(text + ("\n" if name in ("p", "h") and text else ""))
        out.append(c.tail or "")
    return "".join(out)


def struck_styles(root):
    """Names of the styles that cross text out."""
    return {attr(s, "name") for s in root.iter() if local(s) == "style"
            for p in s if local(p) == "text-properties" and (attr(p, "text-line-through-style") or "none") != "none"}


def cross_out(root):
    struck = struck_styles(root)
    for span in root.iter() if struck else []:
        if local(span) == "span" and attr(span, "style-name") in struck and "".join(span.itertext()).strip():
            span.text = "~~" + (span.text or "")
            if len(span):
                span[-1].tail = (span[-1].tail or "") + "~~"
            else:
                span.text += "~~"


def number_lists(root, more=None):
    """Work out the numbers of numbered lists, and add them as text:number elements, where some programs write them anyway."""
    rules = {}
    for source in (more, root):
        for style in source.iter() if source is not None else []:
            if local(style) == "list-style":
                rules[attr(style, "name")] = {int(attr(v, "level") or 1): v for v in style}
    counts, last = {}, {}

    def visit(node, level, name, now):
        for c in node:
            kind = local(c)
            if kind == "list":
                own = attr(c, "style-name") or name
                if level:
                    visit(c, level + 1, own, now)
                    continue
                before = attr(c, "continue-list")
                state = counts.get(before) if before else last.get(own) if attr(c, "continue-numbering") == "true" else None
                state = state if state is not None else {}
                last[own] = counts[c.get("{http://www.w3.org/XML/1998/namespace}id")] = state
                visit(c, 1, own, state)
            elif kind == "list-item" and level:
                rule = rules.get(name, {}).get(level)
                if any(local(k) != "list" for k in c):  # an item that only holds a deeper list has no number of its own
                    start = attr(c, "start-value") or (attr(rule, "start-value") if rule is not None else None)
                    now[level] = int(attr(c, "start-value") or now.get(level, int(start or 1) - 1) + 1)
                    for deeper in [k for k in now if k > level]:
                        del now[deeper]
                    if rule is not None and local(rule) == "list-level-style-number" and child(c, "number") is None and attr(rule, "num-format"):
                        shape = attr(rule, "num-list-format")
                        if not shape:
                            shown = int(attr(rule, "display-levels") or 1)
                            shape = (attr(rule, "num-prefix") or "") + ".".join("%%%d%%" % k for k in range(level - shown + 1, level + 1)) + (attr(rule, "num-suffix") or "")

                        def part(m):
                            k = int(m.group(1))
                            of = rules[name].get(k)
                            kinds = {"a": "lowerLetter", "A": "upperLetter", "i": "lowerRoman", "I": "upperRoman", "1": "decimal"}
                            first = int(attr(of, "start-value") or 1) if of is not None else 1
                            return counted(now.get(k, first), kinds.get(attr(of, "num-format") if of is not None else "", "none"))
                        number = ElementTree.Element("number")
                        number.text = re.sub(r"%(\d+)%", part, shape)
                        c.insert(0, number)
                visit(c, level, name, now)
            else:
                visit(c, 0 if kind in ("table-cell", "text-box") else level, name, now)
    visit(root, 0, None, {})


def charts(pack, root):
    """Note the numbers of embedded charts on the frames that show them."""
    for frame in root.iter():
        if local(frame) == "object" and attr(frame, "href"):
            try:
                inside = pack.xml(posixpath.normpath(attr(frame, "href")) + "/content.xml")
            except DocumentError:
                inside = None
            chart = next((n for n in inside.iter() if local(n) == "chart"), None) if inside is not None else None
            if chart is None:
                continue
            title, rows = child(chart, "title"), []
            for row in (r for r in chart.iter() if local(r) == "table-row"):
                rows.append("| %s |" % " | ".join(cell_text(odf_text(c)) for c in row if local(c) == "table-cell"))
            frame.set("told", "\n".join(["[Chart%s]" % (": " + " ".join(odf_text(title).split()) if title is not None else "")] + rows[:200]))


def odf_blocks(parent, out, depth=0):
    for node in parent:
        name = local(node)
        if name == "h":
            text = " ".join(odf_text(node).split())
            number = child(node, "number")
            if text:
                out.append("%s %s%s\n" % ("#" * min(int(attr(node, "outline-level") or 1), 6), number.text + " " if number is not None and number.text else "", text))
        elif name == "p":
            text = odf_text(node).strip("\n")
            if text.strip():
                out.append(plain(text) + ("\n" if not depth else ""))
        elif name == "list":
            for item in (i for i in node if local(i) in ("list-item", "list-header")):
                rows, number = [], child(item, "number")
                odf_blocks([c for c in item if local(c) != "number"], rows, depth + 1)
                if rows and all(local(c) in ("list", "number") for c in item):
                    out += rows  # it only holds a deeper list
                elif rows:
                    out.append((number.text.strip() if number is not None and number.text else "-") + " " + rows[0])
                    out += rows[1:]
            if not depth:
                out.append("")
        elif name == "table":
            for row in (r for r in node.iter() if local(r) == "table-row"):
                out.append("| %s |" % " | ".join(cell_text(odf_text(c)) for c in row if local(c) == "table-cell"))
            out.append("")
        elif name == "object" and node.get("told"):
            out.append(node.get("told") + "\n")
        elif name in ("section", "text", "index-body", "table-of-content", "frame", "text-box"):
            odf_blocks(node, out, depth)


def read_odt(path):
    pack, out = Open(path), []
    root, lost = pack.content(), []
    try:
        styles = pack.content("styles.xml")
    except DocumentError:
        styles = None
        lost.append("\nWARNING, could not be read: the headers and footers. The file is damaged there")
    cross_out(root)
    number_lists(root, styles)
    charts(pack, root)
    odf_blocks(child(root, "body", "text"), out)
    out += lost
    rows = []
    for node in styles.iter() if styles is not None else []:
        if local(node) in ("header", "footer", "header-first", "footer-first", "header-left", "footer-left"):
            text = " ".join(odf_text(node).split())
            if text:
                rows.append("- [%s] %s" % (local(node).split("-")[0].capitalize(), text))
    if rows:
        out += ["\n# Headers and footers\n"] + list(dict.fromkeys(rows))
    return "\n".join(out)


def read_odp(path):
    pack, out = Open(path), []
    root = pack.content()
    cross_out(root)
    number_lists(root)
    charts(pack, root)
    for n, page in enumerate((p for p in root.iter() if local(p) == "page"), 1):
        title, lines, notes = "", [], []

        def visit(node):
            nonlocal title
            for c in node:
                if local(c) == "notes":
                    notes.extend(odf_text(b).strip() for b in c.iter() if local(b) == "text-box")
                elif attr(c, "class") == "title" and not title:
                    title = " ".join(odf_text(c).split())
                elif local(c) == "object" and c.get("told"):
                    lines.append(c.get("told"))
                elif local(c) in ("text-box", "table"):
                    odf_blocks([c], lines, 1)
                elif local(c) == "annotation":
                    lines.append("Comment: " + " ".join(" ".join(odf_text(p) for p in c if local(p) in ("p", "list")).split()))
                elif local(c) in ("custom-shape", "rect", "ellipse", "line"):
                    odf_blocks(c, lines, 1)
                else:
                    visit(c)
        visit(page)
        out += ["# Slide %d%s\n" % (n, ": " + title if title else "")] + lines
        if any(notes):
            out += ["", "Notes: " + "\n".join(filter(None, notes))]
        out.append("")
    return "\n".join(out)


def odf_value(cell):
    """The value of a cell in the form the other scripts expect."""
    kind = attr(cell, "value-type")
    text = "\n".join(odf_text(p) for p in cell if local(p) == "p")
    if kind in ("float", "currency", "percentage"):
        value = attr(cell, "value") or text
        return text if re.fullmatch(r"0\d+", text) else value  # keep 01234 as it is shown
    if kind == "date":
        value = attr(cell, "date-value") or text
        return re.sub(r"\.0+$", "", value.replace("T", " ")).replace(" 00:00:00", "")
    if kind == "time":
        m = re.fullmatch(r"(-?)PT(\d+)H(\d+)M(\d+)(?:[.,]\d+)?S", attr(cell, "time-value") or "")
        return "%s%d:%s:%s" % (m.group(1), int(m.group(2)), m.group(3), m.group(4)) if m else text
    if kind == "boolean":
        return (attr(cell, "boolean-value") or text).upper()
    return text


def read_ods(path):
    root, out = Open(path).content(), []
    unseen_styles = {attr(s, "name") for s in root.iter() if local(s) == "style" for p in s
                     if local(p) == "table-properties" and attr(p, "display") == "false"}
    for sheet in (t for t in child(root, "body", "spreadsheet") if local(t) == "table"):
        name = attr(sheet, "name")
        out.append("# Sheet: %s%s" % (name, " (hidden)" if attr(sheet, "style-name") in unseen_styles else ""))
        at, notes, hidden, merged, shares, money = 0, [], set(), [], {}, {}
        for row in (r for r in sheet.iter() if local(r) == "table-row"):
            times, cells, col, width = int(attr(row, "number-rows-repeated") or 1), [], 0, 0
            for cell in row:
                if local(cell) not in ("table-cell", "covered-table-cell"):
                    continue
                again, value = int(attr(cell, "number-columns-repeated") or 1), " ".join(odf_value(cell).split("\n"))
                note, ref = child(cell, "annotation"), letters(col + 1) + str(at + 1)
                if note is not None:
                    notes.append("- Comment on %s: %s" % (ref, " ".join(" ".join(odf_text(p) for p in note if local(p) in ("p", "list")).split())))
                down = int(attr(cell, "number-rows-spanned") or 1)
                if down > 1:
                    merged.append("%s:%s%d" % (ref, letters(col + 1), at + down))
                if value:
                    if attr(cell, "value-type") == "percentage":
                        shares.setdefault(col + 1, value)
                    if attr(cell, "currency"):
                        money.setdefault(attr(cell, "currency"), set()).add(col + 1)
                    if col - width > 20:
                        cells.append("%s=%s" % (ref, value))
                    else:
                        cells += [""] * (col - width) + [value] * min(again, 1000)
                    width = col + min(again, 1000)
                    if again > 1000:
                        notes.append("- WARNING, cell %s is repeated %d times to the right. Only 1000 are listed" % (ref, again))
                col += again
            if attr(row, "visibility") in ("collapse", "filter") and cells:
                hidden.update(range(at + 1, at + min(times, 10000) + 1))
            for k in range(min(times, 10000) if cells else 0):
                out.append("%d: %s" % (at + k + 1, ",".join('"%s"' % c.replace('"', '""') if re.search('[",]', c) else c for c in cells)))
            if cells and times > 10000:
                notes.append("- WARNING, row %d is repeated down to row %d. Only 10000 of these rows are listed" % (at + 1, at + times))
            at += times
        HIDDEN[name] = hidden
        out += merged_note(name, merged)
        if shares:
            out.append("- Percentages, given here as fractions (0.075 is 7.5%%): column %s" % ", ".join(letters(c) for c in sorted(shares)[:30]))
        if money:
            out.append("- Currency: %s" % "; ".join("%s in column %s" % (sign, ", ".join(letters(c) for c in sorted(cols)[:30])) for sign, cols in list(money.items())[:9]))
        if hidden:
            out.append("- Hidden rows, listed above like the others: %s" % ", ".join(ranges(hidden).split(", ")[:30]))
        out += notes + [""]
    return "\n".join(out)


# ---------- web pages inside e-mail and e-books ----------

class Page(HTMLParser):
    """Turn HTML into text with Markdown headings."""
    BLOCKS = {"p", "div", "br", "tr", "ul", "ol", "table", "section", "article", "blockquote", "pre", "dd", "dt", "figcaption", "hr"}
    UNSEEN = {"script", "style", "template", "title"}
    HEAD = UNSEEN | {"meta", "link", "base", "noscript", "object"}  # any other tag means that the head is over

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.link, self.lists, self.in_head = [], 0, None, [], False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.in_head = tag == "head" or self.in_head and tag in self.HEAD  # </head> is optional in HTML
        if tag in self.UNSEEN:
            self.skip += 1
        elif re.fullmatch("h[1-6]", tag):
            self.out.append("\n\n%s " % ("#" * int(tag[1])))
        elif tag == "li":
            count = self.lists[-1] if self.lists else None
            self.out.append("\n%s " % ("-" if count is None else "%d." % count))
            if count is not None:
                self.lists[-1] += 1
        elif tag in self.BLOCKS:
            self.out.append("\n")
            if tag in ("ul", "ol"):
                self.lists.append(int(attrs.get("start") or 1) if tag == "ol" and re.fullmatch(r"\d{0,6}", attrs.get("start") or "") else 1 if tag == "ol" else None)
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag == "a" and re.match("https?://", attrs.get("href") or ""):
            self.link = attrs["href"]
        elif tag == "img" and (attrs.get("alt") or "").strip():
            self.out.append("[Picture: %s]" % attrs["alt"].strip()[:300])
        elif tag in ("del", "s", "strike"):
            self.out.append("~~")

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False
        elif tag in self.UNSEEN:
            self.skip = max(0, self.skip - 1)
        elif re.fullmatch("h[1-6]", tag) or tag == "p":
            self.out.append("\n\n")
        elif tag in ("ul", "ol") and self.lists:
            self.lists.pop()
            self.out.append("\n")
        elif tag in self.BLOCKS:
            self.out.append("\n")
        elif tag == "a" and self.link:
            if len(self.link) <= 200 and self.link not in "".join(self.out[-3:]):
                self.out.append(" <%s>" % self.link)
            self.link = None
        elif tag in ("del", "s", "strike"):
            self.out.append("~~")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", data))


def html_text(source):
    page = Page()
    page.feed(source)
    page.close()
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", "".join(page.out))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def read_epub(path):
    pack, out = Package(path), []
    holder = pack.xml("META-INF/container.xml")
    book = next((r.get("full-path") for r in (holder.iter() if holder is not None else []) if local(r) == "rootfile"), None)
    root = pack.xml(book) if book else None
    if root is None:
        raise DocumentError("no e-book inside")
    if "META-INF/encryption.xml" in pack.names and b"adobe" in pack.zip.read("META-INF/encryption.xml").lower():
        raise DocumentError("the e-book is copy protected")
    names = {i.get("id"): posixpath.normpath(posixpath.join(posixpath.dirname(book), unquote(i.get("href", "")))) for i in root.iter() if local(i) == "item"}
    for ref in (i.get("idref") for i in root.iter() if local(i) == "itemref"):
        if names.get(ref) in pack.names:
            text = html_text(pack.zip.read(names[ref]).decode("utf-8", "replace"))
            out += [text, ""] if text else []
        else:
            out.append("WARNING, a chapter is missing from the file\n")
    return "\n".join(out)


def read_eml(path):
    with open(path, "rb") as fh:
        mail = email.message_from_binary_file(fh, policy=email.policy.default)
    if not mail.keys():
        raise DocumentError("not a readable e-mail")
    return mail_text(mail)


def mail_text(mail, depth=1):
    out = ["%s E-mail: %s\n" % ("#" * min(depth, 6), " ".join(str(mail["subject"] or "(no subject)").split()))]
    out += ["%s: %s" % (k, " ".join(str(mail[k]).split())) for k in ("From", "To", "Cc", "Date") if mail[k]]
    body = mail.get_body(("plain", "html"))
    if body is not None:
        try:
            text = body.get_content()
        except (LookupError, UnicodeError):
            text = (body.get_payload(decode=True) or b"").decode("utf-8", "replace")
        out += ["", html_text(text) if body.get_content_subtype() == "html" else plain(text.strip()), ""]
    else:
        out.append("\n(no text in this e-mail)\n")
    for part in mail.iter_attachments() if mail.is_multipart() else []:
        if part.get_content_type() == "message/rfc822" and depth < 6:
            out += [mail_text(part.get_content(), depth + 1)]
        else:
            size = len(part.get_payload(decode=True) or b"")
            out.append("[Attachment, not read: %s, %d bytes]" % (part.get_filename() or part.get_content_type(), size))
    return "\n".join(out)


# ---------- RTF ----------

SKIPPED = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "themedata", "listtable", "listoverridetable", "generator", "xmlnstbl",
           "rsidtbl", "latentstyles", "datastore", "fldinst", "nonshppict", "filetbl", "revtbl", "pgptbl"}
WORDS = {"par": "\n", "line": "\n", "sect": "\n", "page": "\n", "tab": "\t", "cell": " | ", "row": "\n", "emdash": "\u2014", "endash": "\u2013",
         "lquote": "\u2018", "rquote": "\u2019", "ldblquote": "\u201c", "rdblquote": "\u201d", "bullet": "\u2022"}
RTF = re.compile(rb"\\([a-zA-Z]+)(-?\d{1,10})? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z'])|([{}])|([^\\{}\r\n]+)")


def read_rtf(path):
    with open(path, "rb") as fh:
        data = fh.read()
    if not data.lstrip().startswith(b"{\\rtf"):
        raise DocumentError("not a readable RTF file")
    page = re.search(rb"\\ansicpg(\d+)", data)
    coding = "cp" + page.group(1).decode() if page else "cp1252"
    try:
        b"".decode(coding)
        "".encode(coding)
    except LookupError:
        coding = "cp1252"
    out, stack, skip, wide, pending, struck, run = [], [], False, 1, 0, False, b""

    def text(piece):
        if piece.strip() and struck:
            piece = "~~%s~~" % piece
        out.append(piece)
    at = 0
    while at < len(data):
        m = RTF.match(data, at)
        if not m:
            at += 1
            continue
        at = m.end()
        word, value, byte, sign, brace, chars = m.groups()
        if run and byte is None:  # bytes of one character can be spread over several codes
            text(run.decode(coding, "replace"))
            run = b""
        if brace == b"{":
            stack.append((skip, wide, struck))
        elif brace == b"}":
            if stack:
                skip, wide, struck = stack.pop()
        elif word:
            word = word.decode()
            if word == "bin":
                at += max(0, int(value or 0))
            elif word in SKIPPED:
                skip = True
            elif word == "uc":
                wide = int(value or 1)
            elif word in ("strike", "striked"):
                struck = value != b"0"
            elif word == "plain":
                struck = False
            elif skip:
                pass
            elif word == "u" and value:
                out.append(chr(int(value) % 65536))
                pending = wide
            elif word in WORDS:
                out.append(WORDS[word])
        elif sign == b"*":
            skip = True
        elif skip:
            pass
        elif byte is not None:
            if pending:
                pending -= 1
            else:
                run += bytes([int(byte, 16)])
        elif sign:
            out.append({b"~": " ", b"_": "-", b"\n": "\n", b"\r": "\n"}.get(sign, sign.decode("latin-1") if sign in b"\\{}" else ""))
        elif chars:
            piece = chars.decode(coding, "replace")
            text(piece[pending:])
            pending = 0
    text(run.decode(coding, "replace"))  # a file that was cut off
    joined = "".join(out).encode("utf-16", "surrogatepass").decode("utf-16", "replace").replace("~~~~", "")
    lines = [re.sub(r" \| $", "", ln) for ln in joined.split("\n")]
    return "\n".join("| %s |" % ln if " | " in ln else plain(ln) for ln in lines)
