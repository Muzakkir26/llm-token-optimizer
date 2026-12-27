"""Questions and graders for documents.csv, more.csv and new-tasks.csv. Used by bench.py with SET=<name>."""
import json, os, re, textwrap


def sets(has, load, same):
    def wrap(r):
        m = load(r["dir"] + "/wrap/textfill.py", "m_w" + r["id"])
        texts = ["  Hello there world, this is a test.", "a  b   c d e f g", "  one\n\n two three", "word " * 12, "   ", "x" * 30 + " y"]
        checks = [(lambda q, x=x, w=w, d=d: q.wrap(x, w, drop_whitespace=d)) for x in texts for w in (5, 12, 40) for d in (True, False)]
        checks += [lambda q: q.dedent("  a\n   b"), lambda q: q.shorten("Hello big world", 9)]
        return sum(same(f, m, textwrap) for f in checks) / len(checks)

    def chat(expected):
        return lambda r: sum(has(*p, turn=n)(r) == 1 for n, p in enumerate(expected)) / len(expected)

    explain = [("Why does my React component re-render every time the parent updates?", ["memo"]),
               ("Explain database connection pooling.", ["reus"]), ("What's the difference between TCP and UDP?", ["order"]),
               ("How do I fix a memory leak in a long-running Node.js process?", ["heap"]),
               ("What does the SQL EXPLAIN command tell me?", ["plan"]), ("How does a hash table handle collisions?", ["chain"]),
               ("Why am I getting CORS errors in my browser console?", ["Allow-Origin"]),
               ("What's the point of using a debouncer on a search input?", ["request|call|quer"]),
               ("How does git rebase differ from git merge?", ["histor"]),
               ("When should I use a queue vs a topic in messaging systems?", ["one consumer|single consumer|subscriber|every"])]
    mixed = [("In minutes.docx, on what date was meeting 18 held and what was decided there?", ["8 September|September 8", "permit"]),
             ("In lib/application.js, what does app.disabled() return?", ["true|!|boolean|opposite"]),
             ("From supply-agreement.pdf, how long is the warranty and from when does it run?", ["27", "deliver"]),
             ("In sales.xlsx, what is the total value of all Bluebird Cafe invoices?", ["503,?470"]),
             ("In lib/response.js, what status code does res.redirect use when none is given?", ["302"]),
             ("Which clause of the supply agreement covers late payment interest, and what is the rate?", [r"6\.4", r"4\.5"]),
             ("Who owns the West region in the Targets sheet of sales.xlsx?", ["Omar Haddad"]),
             ("From handbook.docx, when does a contract need two signatures?", ["40,?000"]),
             ("In board-deck.pptx, who leads the engineering hiring and where are the roles?", ["Priya Raman", "Lisbon"]),
             ("List the answers you gave me about the supply agreement and the handbook, one line each.", ["27", r"4\.5", "40,?000"])]
    out = {
        "documents": {
            "PDF contract": ("docs", ["From supply-agreement.pdf: how much notice is needed to end the agreement for convenience, what interest applies to late payment, and what is the liability cap? Give the clause number for each."],
                             has(r"\b75\b", r"4\.5", r"1\.8", r"13\.2", r"6\.4", r"11\.5")),
            "Word minutes": ("docs", ["From minutes.docx: why did the go-live date move and to when, and who has to renew the crane permit and by what date?"],
                             has("permit", "8 September|September 8|2025-09-08", "Joao|Jo\u00e3o", "2025-08-11|11 August|August 11")),
            "Excel sales": ("docs", ["In sales.xlsx, compare invoices INV-20042 and INV-21500: customer, product, total and status of each."],
                            has("Kestrel", "Chair", "Lamp", r"1,?660\.60?", r"3,?106\.26", "Disputed")),
            "PDF release notes": ("docs", ["From release-notes.pdf: which release (with its alpha or beta tag) first added the connect operator, and which release added subscribe, unsubscribe and finalize handlers to tap?"],
                                  has(r"beta\.10", r"7\.3\.0"))},
        "calculations": {
            "units in a quarter": ("docs", ["In sales.xlsx, how many lamp units were invoiced in the West region from July to September 2025?"], None),
            "best month": ("docs", ["In sales.xlsx, which month of 2025 had the highest total invoice value, and what was it?"], None)},
        "mixed-chat": {"ten-question chat": ("longchat", [q for q, _ in mixed], chat([p for _, p in mixed]))},
        "explain-chat": {"chat": ("h_pool", [q for q, _ in explain], chat([p for _, p in explain]))},
        "new": {
            "bug fix": ("h_wrap", ["wrap('  Hello there world', 12) in wrap/textfill.py loses the leading spaces of the first line. Indentation at the start of the text should be kept, and only later lines should drop leading whitespace. Fix the root cause and tell me what was wrong."], wrap),
            "cluster log": ("h_events", ["Checkout kept restarting on the night of 14 September. Look at cluster.log. Which checkout instances died, why, and which change caused it?"],
                            has(r"checkout-a|\ba\b", r"checkout-b|\bb\b", r"memory|OOM", r"512", r"4\.12\.0", r"promo")),
            "code question": ("h_fresh", ["In lib/, how does req.fresh decide that a response is fresh?"], has("GET", "HEAD", "304", "ETag", "Last-Modified")),
            "real PDF": ("h_pdf", ["In data-model.pdf, which numeric codes stand for Lake, Reservoir and Watercourse, and in which section is Toponymy described?"],
                         has(r"Lake\W+(is |code )?4|4\W+.{0,12}Lake", r"Reservoir\W+(is |code )?5|5\W+.{0,12}Reservoir", r"Watercourse\W+(is |code )?6|6\W+.{0,12}Watercourse", r"3\.1\.5")),
            "explain pooling": ("h_pool", ["Explain database connection pooling."], has("reus", "open|establish|creat", "max|limit|size", "return|releas|idle")),
            "explain CORS": ("h_cors", ["Why am I getting CORS errors in my browser console?"], has("origin", "Access-Control-Allow-Origin", "preflight|OPTIONS", "server")),
            "explain EXPLAIN": ("h_sql", ["What does the SQL EXPLAIN command tell me?"], has("plan", "index", "scan", "cost|rows|estimate"))},
    }
    if os.path.exists("T/docs/sales.xlsx"):
        import collections, openpyxl
        rows = list(openpyxl.load_workbook("T/docs/sales.xlsx")["Sales 2025"].iter_rows(values_only=True))[1:]
        lamps = sum(r[5] for r in rows if r[4] == "Lamp" and r[3] == "West" and 7 <= r[1].month <= 9)
        months = collections.Counter()
        for r in rows:
            months[r[1].month] += r[6]
        best, value = months.most_common(1)[0]
        names = "January February March April May June July August September October November December".split()
        digits = "|".join(re.sub(r"(\d)(?=(\d{3})+$)", r"\1,?", str(v)) for v in {int(value), round(value)})
        task = out["calculations"]
        task["units in a quarter"] = task["units in a quarter"][:2] + (has(r"\b%d\b" % lamps),)
        task["best month"] = task["best month"][:2] + (has(names[best - 1], digits),)
    if os.path.exists("T/answers.json"):
        with open("T/answers.json") as fh:
            right = json.load(fh)
        amount = re.sub(r"(\d)(?=(\d{3})+$)", r"\1[,. ]?", str(right["deal"]["amount"]))

        def money(cents):
            whole = re.sub(r"(\d)(?=(\d{3})+$)", r"\1[,. ]?", str(cents // 100))
            return r"\b%s[.,]?%02d\b" % (whole, cents % 100)
        out["app"] = {
            "connected app": ("t_crm", ["In the CRM, what is the largest won deal for Kestrel Labs? Give its id, amount, owner and creation date."],
                              has(right["deal"]["id"].replace("_", "_?"), amount, right["deal"]["owner"]["name"])),
            "JSON from a command": ("t_api", ["Run bin/shop orders. Which refunded orders went to Norway? Give the order ids and totals."],
                                    has(*[o["order_id"] for o in right["refunds"]], *[money(o["total_cents"]) for o in right["refunds"]])),
            "search with bundled files": ("t_min", ["Where is formatMoney defined, and which source files call it?"],
                                          has(r"src/money\.js", "cart", "invoice", "refund"))}
    def helper(r):
        with open(r["dir"] + "/lib/response.js") as fh:
            code = fh.read()
        return float(bool(re.search(r"res\.noCache\s*=\s*function", code) and "no-store" in code and len(code) > 24000))
    out["medium"] = {
        "add a helper": ("session", ["Add res.noCache() to lib/response.js. It sets Cache-Control to no-store and can be chained. Follow the style of the file."], helper),
        "explain a module": ("session", ["Walk me through what lib/response.js does when res.send, res.json and res.sendFile are called."],
                             has("ETag", "Content-Type", "json replacer|replacer", "304|fresh", "absolute|root")),
        "two settings": ("session", ["In lib/application.js, how do app.set, app.enabled and app.render use the settings, and what does the mounted app inherit?"],
                         has("trust proxy", "view cache", "inherit|prototype", "enabled"))}
    out["details"] = {
        "clause numbers": ("details", ["In contract.docx, which clause caps the Supplier's yearly liability, and which sub-clause has the higher cap? Give the exact "
                                       "clause numbers and amounts."], has(r"\b8\.5\b", r"\(c\)|8\.5\.?c", "1,850,000", "6,400,000")),
        "cell comment": ("details", ["In prices.xlsx, what is the price of article A-1118, and is there anything I should know about it?"],
                         has("30 June|June 30", r"\b412\b")),
        "hidden rows": ("details", ["How many articles does prices.xlsx list, and are any of them hidden in Excel? Which ones?"],
                        has(r"\b238\b", "1040", "1041", "1042", "1077")),
        "chart values": ("details", ["In review.pptx, in which quarter were returns highest, and how many were there?"], has("Q3", r"\b58\b"))}
    if os.path.exists("T/everyday.json"):
        with open("T/everyday.json") as fh:
            right = json.load(fh)
        cents = lambda c: r"%s[.,]%02d\b" % (re.sub(r"(\d)(?=(\d{3})+$)", r"\1[,. ]?", str(c // 100)), c % 100)  # noqa: E731
        out["everyday"] = {
            "merged cells": ("everyday", ["In costs.xlsx, what is the total cost of the Kitchen department?"], has(cents(right["kitchen"]))),
            "day-first dates": ("everyday", ["In zahlungen.csv, what is the total Betrag from 12 September 2025 to the end of the year?"], has(cents(right["paid"]))),
            "crossed-out text": ("everyday", ["According to rental.docx, how high is the deposit and within how many days is it paid back?"], has("1[.,]?950", r"\b45\b")),
            "LibreOffice file": ("everyday", ["In log.odt, where does the server move, when, and who owns it?"], has("Tallinn", "14 October|October 14", "Mirela"))}
    if os.path.exists("T/deep.json"):
        with open("T/deep.json") as fh:
            right = json.load(fh)
        out["deep"] = {
            "search in deep folders": ("t_deep", ["Which callers of RetryPolicy.of can never retry, and why?"], has(*right["wrong"])),
            "files in deep folders": ("t_deep", ["Which services have no tests at all, and which clients in the billing service have no test?"],
                                      has(*right["untested"]))}
    return out
