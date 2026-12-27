"""Creates the document, chat, new and connected-app tasks in T/. Run build_tasks.py first.

  pip install python-docx openpyxl python-pptx reportlab
  pip download pypdf==7.4.2 --no-deps --no-binary :all:     (holds the real PDF for one task)
"""
import base64, datetime, glob, json, os, random, re, shutil, tarfile, textwrap, zipfile, zlib
from html import escape
import docx, openpyxl, pptx
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate
import crm_server

DOCS = "T/docs/"
STYLE = getSampleStyleSheet()


def folder(path):
    os.makedirs(path, exist_ok=True)
    return path


def write(path, text):
    folder(os.path.dirname(path))
    with open(path, "w") as fh:
        fh.write(text)


def converted_and_made_up():
    random.seed(5)
    d = docx.Document()
    for line in open("T/handbook/handbook.md"):
        line = line.strip()
        m = re.match(r"(#+) (.*)", line)
        if m:
            d.add_heading(m[2], min(len(m[1]), 4))
        elif line:
            d.add_paragraph(line)
    d.save(DOCS + "handbook.docx")
    flow = []
    for line in open("T/changelog/CHANGELOG.md").read().split("\n")[:2600]:
        line = re.sub(r"\(?\[?[0-9a-f]{7}\]?\(https?:[^)]*\)\)?|\(https?:[^)]*\)", "", line).strip()
        m = re.match(r"(#+) (.*)", line)
        if line:
            flow.append(Paragraph(escape(m[2] if m else line), STYLE["Heading%d" % min(len(m[1]), 4)] if m else STYLE["Normal"]))
    SimpleDocTemplate(DOCS + "release-notes.pdf").build(flow)
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Sales 2025"
    sheet.append(["Invoice", "Date", "Customer", "Region", "Product", "Units", "Total", "Status"])
    names = ["Northwind Traders", "Bluebird Cafe", "Halden Shipping", "Orchid Clinics", "Kestrel Labs", "Marlow & Sons",
             "Tundra Outdoor", "Vega Print"]
    for i in range(1800):
        sheet.append(["INV-%05d" % (20000 + i), datetime.date(2025, 1, 2) + datetime.timedelta(i // 5), random.choice(names),
                      random.choice(["North", "South", "East", "West"]), random.choice(["Desk", "Chair", "Lamp", "Shelf", "Cabinet"]),
                      random.randint(1, 40), round(random.uniform(40, 4000), 2), random.choice(["Paid"] * 8 + ["Overdue", "Disputed"])])
    targets = book.create_sheet("Targets")
    targets.append(["Region", "Q1", "Q2", "Q3", "Q4", "Owner"])
    for region, owner in zip(["North", "South", "East", "West"], ["Ingrid Dahl", "Tomas Reyes", "Mei Tanaka", "Omar Haddad"]):
        targets.append([region] + [random.randint(100, 400) * 1000 for _ in range(4)] + [owner])
    book.save(DOCS + "sales.xlsx")


def slides():
    random.seed(9)
    deck = pptx.Presentation()
    facts = {("Pricing", 2): "The Team plan moves from 18 to 21 euros per seat on 1 September.",
             ("Security audit", 1): "The auditor found 7 issues. Two were rated high and both are closed.",
             ("Hiring plan", 3): "Priya Raman leads the search for four engineers in Lisbon."}
    filler = ["We spoke with teams in several countries about their daily work.", "Most groups want fewer tools and clearer reports.",
              "The numbers are reviewed at the end of each month.", "Owners are listed in the shared tracker.",
              "Next step is a short review with the leads.", "Feedback was positive overall, with some open questions."]
    for title in ["Market overview", "Customer interviews", "Pricing", "Roadmap", "Hiring plan", "Support load", "Security audit",
                  "Partnerships", "Budget", "Risks"]:
        for n in range(1, 5):
            slide = deck.slides.add_slide(deck.slide_layouts[1])
            slide.shapes.title.text = "%s, part %d" % (title, n)
            lines = random.sample(filler, 4)
            if (title, n) in facts:
                lines[2] = facts[title, n]
            slide.placeholders[1].text = "\n".join(lines)
            slide.notes_slide.notes_text_frame.text = " ".join(random.sample(filler, 2))
    deck.save(DOCS + "board-deck.pptx")


def contract_and_minutes():
    random.seed(31)
    parts = ["Definitions", "Scope of supply", "Orders", "Delivery", "Prices", "Payment", "Quality", "Warranty", "Confidentiality",
             "Data protection", "Liability", "Insurance", "Termination", "General"]
    filler = ["The Supplier shall perform the services with reasonable skill and care and in line with the applicable specification.",
              "The Buyer shall give the Supplier the information it reasonably needs to meet its obligations.",
              "Either party may ask for a review of this clause at the quarterly meeting.",
              "Nothing in this clause limits rights that a party has under applicable law.",
              "A change to this clause is valid only if both parties sign it.",
              "The parties shall keep written records and make them available on request.",
              "Any notice under this clause must be in writing and sent to the address in the schedule."]
    facts = {(6, 4): "Late amounts carry interest at 4.5% per year above the base rate, counted from the due date.",
             (8, 3): "The warranty period is 27 months from delivery.",
             (13, 2): "Either party may end this agreement for convenience by giving 75 days written notice.",
             (11, 5): "The total liability of each party is capped at 1.8 million euros in any contract year."}
    flow = [Paragraph("Master supply agreement", STYLE["Title"])]
    for i, part in enumerate(parts, 1):
        flow.append(Paragraph("%d. %s" % (i, part), STYLE["Heading1"]))
        for n in range(1, 10):
            lines = random.sample(filler, 4)
            if (i, n) in facts:
                lines.insert(2, facts[i, n])
            flow.append(Paragraph("%d.%d %s" % (i, n, random.choice(["General rule", "Procedure", "Exceptions", "Records", "Timing"])),
                                  STYLE["Heading2"]))
            flow.append(Paragraph(" ".join(lines), STYLE["Normal"]))
    SimpleDocTemplate(DOCS + "supply-agreement.pdf").build(flow)
    d = docx.Document()
    d.add_heading("Project Harbor meeting minutes", 0)
    people = ["Lena Ortiz", "Sam Whitfield", "Priya Nair", "Joao Costa", "Ruth Adler"]
    day = datetime.date(2025, 1, 7)
    filler = ["The team went through the open tickets and agreed on the order of work.",
              "Testing continues on the staging system and results are shared each Friday.",
              "The supplier sent new samples, which the design group will check.", "No change to the budget was requested.",
              "Two questions from the client were answered during the call.",
              "The group discussed the training plan and will come back to it."]
    for k in range(44):
        d.add_heading("Meeting %d, %s" % (k + 1, day.strftime("%d %B %Y")), 1)
        d.add_heading("Discussion", 2)
        for _ in range(4):
            d.add_paragraph(" ".join(random.sample(filler, 4)))
        d.add_heading("Actions", 2)
        table = d.add_table(0, 3)
        for _ in range(3):
            cells = table.add_row().cells
            cells[0].text = random.choice(["Update the ticket list", "Share test results", "Send samples", "Book the room"])
            cells[1].text = random.choice(people)
            cells[2].text = (day + datetime.timedelta(random.randint(3, 12))).isoformat()
        if k == 17:
            d.add_paragraph("Decision: the go-live date moves from 14 July to 8 September because the crane permit is late.")
        if k == 29:
            cells = table.add_row().cells
            cells[0].text, cells[1].text, cells[2].text = "Renew the crane permit", "Joao Costa", "2025-08-11"
        day += datetime.timedelta(7)
    d.save(DOCS + "minutes.docx")


def new_tasks():
    source = open(textwrap.__file__).read()
    right = "if self.drop_whitespace and chunks[-1].strip() == '' and lines:"
    assert source.count(right) == 1
    write("T/h_wrap/wrap/textfill.py", source.replace(right, "if self.drop_whitespace and chunks[-1].strip() == '':"))
    random.seed(8)
    t, log = datetime.datetime(2025, 9, 14, 2, 0), []
    services = ["checkout", "catalog", "search", "profile", "mailer", "gateway"]
    for _ in range(3600):
        t += datetime.timedelta(seconds=random.randint(1, 4))
        service = random.choice(services)
        log.append("%s %-7s %s-%s %s" % (t.isoformat(), "INFO", service, random.choice("abc"), random.choice([
            "probe ok in %dms" % random.randint(2, 40), "pulled image layer sha256:%08x" % random.getrandbits(32),
            "request served status=200 ms=%d" % random.randint(4, 300), "cache refresh keys=%d" % random.randint(10, 900)])))
    for i, text in ((3300, "WARN    search-b readiness probe failed: connection refused"),
                    (2110, "ERROR   checkout-b process killed by kernel: out of memory (limit 512Mi, used 518Mi)"),
                    (2400, "ERROR   checkout-a process killed by kernel: out of memory (limit 512Mi, used 516Mi)"),
                    (2101, "WARN    checkout-b heap at 97% after loading promo table (48211 rows)"),
                    (2395, "WARN    checkout-a heap at 96% after loading promo table (48211 rows)"),
                    (1995, "NOTICE  deploy checkout 4.12.0 by release-bot: load promo table into memory at start"),
                    (700, "WARN    mailer-c slow SMTP reply 2300ms")):
        log.insert(i, log[i].split()[0] + " " + text)
    write("T/h_events/cluster.log", "\n".join(log) + "\n")
    shutil.copytree("T/session/lib", "T/h_fresh/lib", dirs_exist_ok=True)
    for name in ("pool", "cors", "sql"):
        write("T/h_%s/README.md" % name, "notes\n")
    packed = glob.glob("pypdf-7.4.2*.tar.gz")
    if packed:
        with tarfile.open(packed[0]) as tar:
            data = tar.extractfile(next(m for m in tar if m.name.endswith("GeoBase_NHNC1_Data_Model_UML_EN.pdf"))).read()
        with open(folder("T/h_pdf") + "/data-model.pdf", "wb") as fh:
            fh.write(data)
    else:
        print("skipped the real PDF task: pypdf source archive not found")


def app_tasks():
    folder("T/t_crm")
    random.seed(11)
    orders = [{"order_id": "SO-%d" % (7000 + i), "placed_at": "2025-08-%02dT%02d:15:00Z" % (random.randint(1, 28), random.randint(8, 19)),
               "status": random.choice(["shipped", "shipped", "shipped", "packed", "refunded"]),
               "customer": {"id": random.randint(100, 199), "country": random.choice(["DE", "FR", "NO", "ES"])},
               "total_cents": random.randint(900, 90000), "currency": "EUR", "channel": "web", "coupon": None, "warehouse": "RTM-1"}
              for i in range(110)]
    write("T/t_api/bin/shop", "#!/usr/bin/env python3\nimport base64,zlib\n# client stub for the shop service. usage: bin/shop orders\n"
          'print(zlib.decompress(base64.b64decode("%s")).decode())\n'
          % base64.b64encode(zlib.compress(json.dumps(orders, indent=2).encode())).decode())
    os.chmod("T/t_api/bin/shop", 0o755)
    write("T/t_api/README.md", "`bin/shop orders` prints the August orders as JSON.\n")
    won = [d for d in crm_server.DATA["deals"] if d["company_name"] == "Kestrel Labs" and d["stage"] == "won"]
    refunds = [o for o in orders if o["status"] == "refunded" and o["customer"]["country"] == "NO"]
    write("T/answers.json", json.dumps({"deal": max(won, key=lambda d: d["amount"]), "refunds": refunds}))
    write("T/t_min/src/money.js", 'export function formatMoney(cents, currency) {\n  return new Intl.NumberFormat("de-DE", '
          '{ style: "currency", currency }).format(cents / 100);\n}\n')
    for name in ("cart", "invoice", "refund"):
        write("T/t_min/src/%s.js" % name, 'import { formatMoney } from "./money.js";\n\nexport const %sLabel = '
              "(x) => formatMoney(x.total, x.currency);\n" % name)
    for name in ("header", "menu"):
        write("T/t_min/src/%s.js" % name, 'export const %s = () => "x";\n' % name)

    def bundle(k):
        return "var " + ",".join("%s=function(%s){return %s*%d+%s}" % (
            "".join(random.choices("abcdefghij", k=3)), *random.choices("nmtr", k=2), random.randint(2, 999), random.choice("nmtr"))
            for _ in range(k)) + ";"
    for name in ("app.4f2a.js", "vendor.9be1.js"):
        write("T/t_min/dist/" + name, bundle(260) + 'function formatMoney(e,t){return new Intl.NumberFormat("de-DE",'
              '{style:"currency",currency:t}).format(e/100)}' + bundle(260) + "\n")


def deep_tasks():
    """A project with deep folders: six services with 14 callers of RetryPolicy.of each."""
    random.seed(23)
    parts = ["Order", "Invoice", "Ledger", "Refund", "Shipment", "Customer", "Coupon", "Payout", "Stock", "Email", "Report", "Tax", "Quote", "Audit"]
    services = ["billing", "catalog", "checkout", "fulfilment", "identity", "notifications"]
    wrong, untested = [], ["fulfilment", "identity"]
    slow = random.sample([(s, p) for s in services for p in parts], 4)
    for service in services:
        base = "T/t_deep/services/%s/src/%%s/java/com/northwind/platform/%s/internal/client" % (service, service)
        for part in parts:
            name = service.capitalize() + part + "Client"
            limit = random.randrange(2000, 9000, 500)
            wait = limit + 1500 if (service, part) in slow else limit - random.randrange(500, 1500, 100)
            wrong += [name] if (service, part) in slow else []
            write(base % "main" + "/%s.java" % name, "package com.northwind.platform.%s.internal.client;\n\npublic class %s {\n"
                  "    private final RetryPolicy policy = RetryPolicy.of(%d, %d, %d);\n\n    public String fetch(String id) {\n"
                  "        return policy.run(() -> Http.get(\"/%s/\" + id));\n    }\n}\n"
                  % (service, name, random.randint(2, 6), wait, limit, part.lower()))
            if service not in untested and random.random() < 0.6:
                write(base % "test" + "/%sTest.java" % name, "package com.northwind.platform.%s.internal.client;\n\nclass %sTest {\n"
                      "    void fetches() {\n        new %s().fetch(\"1\");\n    }\n}\n" % (service, name, name))
    write("T/t_deep/services/common/src/main/java/com/northwind/platform/common/RetryPolicy.java",
          "package com.northwind.platform.common;\n\npublic class RetryPolicy {\n"
          "    /** @param waitMs pause between attempts, must be below timeoutMs or the retry never happens */\n"
          "    public static RetryPolicy of(int attempts, int waitMs, int timeoutMs) {\n        return new RetryPolicy();\n    }\n}\n")
    write("T/deep.json", json.dumps({"wrong": wrong, "untested": untested}))


def detail_tasks():
    """Facts that are easy to lose: automatic clause numbers, cell comments, hidden rows and chart values."""
    from docx.oxml import parse_xml
    from openpyxl.comments import Comment
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches
    random.seed(31)
    folder("T/details/")
    space = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    paper = docx.Document()
    rules = paper.part.numbering_part.element
    rules.insert(0, parse_xml('<w:abstractNum %s w:abstractNumId="90"><w:multiLevelType w:val="multilevel"/>%s</w:abstractNum>' % (space, "".join(
        '<w:lvl w:ilvl="%d"><w:start w:val="1"/><w:numFmt w:val="%s"/><w:lvlText w:val="%s"/></w:lvl>' % level
        for level in ((0, "decimal", "%1."), (1, "decimal", "%1.%2"), (2, "lowerLetter", "(%3)"))))))
    rules.append(parse_xml('<w:num %s w:numId="90"><w:abstractNumId w:val="90"/></w:num>' % space))

    def clause(level, text):
        paper.add_paragraph(text)._p.get_or_add_pPr().append(
            parse_xml('<w:numPr %s><w:ilvl w:val="%d"/><w:numId w:val="90"/></w:numPr>' % (space, level)))
    topics = ["Definitions", "Services", "Fees", "Staff", "Data", "Audit", "Insurance", "Liability", "Term", "Transfer", "Notices", "Disputes"]
    verbs = ["shall keep records of", "may review", "shall report on", "shall pay for", "may suspend", "shall approve"]
    for number, topic in enumerate(topics, 1):
        clause(0, topic)
        for sub in range(1, random.randint(6, 9)):
            clause(1, "The %s %s %s within %d days of a written request, unless both parties agree otherwise in writing." % (
                random.choice(["Supplier", "Customer"]), random.choice(verbs), topic.lower(), random.randint(5, 90)))
            if (number, sub) == (8, 4):
                clause(1, "The Supplier's total liability in any contract year is limited to EUR 1,850,000, except for:")
                for text in ("death or personal injury;", "fraud;", "breach of the confidentiality duties, which is limited to EUR 6,400,000."):
                    clause(2, text)
    paper.save("T/details/contract.docx")
    book = openpyxl.Workbook()
    page = book.active
    page.title = "Prices"
    page.append(["Article", "Name", "Price", "Stock"])
    for n in range(2, 240):
        page.append(["A-%d" % (1000 + n), random.choice(["Desk", "Chair", "Lamp", "Shelf", "Cabinet"]) + " %d" % n, random.randint(20, 900), random.randint(0, 80)])
    page["C118"].comment = Comment("Only until 30 June, then 412", "Ana")
    page["C61"].comment = Comment("Checked", "Ana")
    for n in (40, 41, 42, 77):
        page.row_dimensions[n].hidden = True
    book.save("T/details/prices.xlsx")
    deck = pptx.Presentation()
    for n, (title, name, values) in enumerate((("Visitors", "Visitors", (812, 790, 905, 1033)), ("Returns by quarter", "Returns", (41, 37, 58, 29)))):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = title
        data = CategoryChartData()
        data.categories = ["Q1", "Q2", "Q3", "Q4"]
        data.add_series(name, values)
        slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(6), Inches(4), data)
    deck.save("T/details/review.pptx")


def everyday_tasks():
    """Ordinary files where a careless reader goes wrong: merged cells, day-first dates with decimal commas, crossed-out text, LibreOffice."""
    from docx.oxml import parse_xml
    random.seed(47)
    folder("T/everyday/")
    book = openpyxl.Workbook()
    page = book.active
    page.title = "Costs"
    page.append(["Department", "Item", "Cost"])
    at, sums = 2, {}
    for name in ["Kitchen", "Garden", "Office", "Workshop", "Garage", "Kitchen", "Studio", "Garden", "Archive", "Kitchen"]:
        count = random.randint(9, 24)
        for k in range(count):
            cost = random.randint(1000, 90000) / 100
            sums[name] = sums.get(name, 0) + round(cost * 100)
            page.append([name if not k else None, "Item %d" % random.randint(100, 999), cost])
        page.merge_cells(start_row=at, end_row=at + count - 1, start_column=1, end_column=1)
        at += count
    book.save("T/everyday/costs.xlsx")
    total, lines = 0, ["Datum;Kunde;Betrag"]
    for n in range(420):
        day = datetime.date(2025, 1, 1) + datetime.timedelta(random.randint(0, 364))
        cents = random.randint(500, 480000)
        total += cents if day >= datetime.date(2025, 9, 12) else 0
        lines.append("%s;Kunde %d;%s" % (day.strftime("%d/%m/%Y"), random.randint(1, 60), "{:,.2f}".format(cents / 100).translate(str.maketrans(",.", ".,"))))
    write("T/everyday/zahlungen.csv", "\n".join(lines) + "\n")
    paper = docx.Document()
    paper.add_heading("Rental agreement", 1)
    for n in range(60):
        paper.add_paragraph("Clause about %s. The parties confirm that they have read and understood it." % random.choice(["parking", "pets", "noise", "keys", "repairs", "heating"]))
        if n == 31:
            line = paper.add_paragraph("The deposit is EUR ")
            line.add_run("2,400").font.strike = True
            line.add_run(" 1,950 and is paid back within ")
            line.add_run("30").font.strike = True
            line.add_run(" 45 days.")
    paper.save("T/everyday/rental.docx")
    rows = "".join("<text:h text:outline-level='1'>Week %d</text:h><text:p>The team met on Monday and talked about the plan for the week and about open tasks.</text:p>%s" % (
        n, "<text:p>Decision: the server moves to Tallinn on 14 October. Owner: Mirela.</text:p>" if n == 37 else "") for n in range(1, 53))
    with zipfile.ZipFile("T/everyday/log.odt", "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        z.writestr("content.xml", "<office:document-content xmlns:office='urn:oasis:names:tc:opendocument:xmlns:office:1.0' xmlns:text='urn:oasis:names:tc:opendocument:xmlns:text:1.0' "
                   "office:version='1.2'><office:body><office:text>%s</office:text></office:body></office:document-content>" % rows)
        z.writestr("META-INF/manifest.xml", "<manifest:manifest xmlns:manifest='urn:oasis:names:tc:opendocument:xmlns:manifest:1.0'>"
                   "<manifest:file-entry manifest:full-path='/' manifest:media-type='application/vnd.oasis.opendocument.text'/><manifest:file-entry "
                   "manifest:full-path='content.xml' manifest:media-type='text/xml'/></manifest:manifest>")
    write("T/everyday.json", json.dumps({"kitchen": sums["Kitchen"], "paid": total}))


if __name__ == "__main__":
    folder(DOCS)
    converted_and_made_up()
    slides()
    contract_and_minutes()
    shutil.copytree(DOCS, "T/longchat", dirs_exist_ok=True)
    shutil.copytree("T/session", "T/longchat", dirs_exist_ok=True)
    new_tasks()
    app_tasks()
    deep_tasks()
    detail_tasks()
    everyday_tasks()
    print("ready")
