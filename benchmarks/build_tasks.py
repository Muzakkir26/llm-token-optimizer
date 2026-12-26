"""Creates the task folders in T/. Needs node_modules here: npm i rxjs@7.8.2 express"""
import os,re,shutil,random,statistics,csv,argparse
N="node_modules/"; random.seed(7)
def w(p,t): os.makedirs(os.path.dirname(p),exist_ok=True); open(p,"w").write(t)
def mut(p,a,b):
    s=open(p).read(); assert s.count(a)==1,(p,a,s.count(a)); open(p,"w").write(s.replace(a,b))
os.makedirs("T",exist_ok=False)
# 1 csv bug
os.makedirs("T/csvbug/lib_table"); w("T/csvbug/lib_table/__init__.py",""); shutil.copy(csv.__file__,"T/csvbug/lib_table/table.py")
mut("T/csvbug/lib_table/table.py","            for key in self.fieldnames[lr:]:\n                d[key] = self.restval","            for key in self.fieldnames[lr + 1:]:\n                d[key] = self.restval")
# 2 argparse bug
os.makedirs("T/argbug/cli"); w("T/argbug/cli/__init__.py",""); shutil.copy(argparse.__file__,"T/argbug/cli/cliargs.py")
mut("T/argbug/cli/cliargs.py","                value = action.const","                value = action.default")
# 3 statistics bug with noisy failing tests
os.makedirs("T/statbug/stats"); w("T/statbug/stats/__init__.py",""); shutil.copy(statistics.__file__,"T/statbug/stats/core.py")
s=open("T/statbug/stats/core.py").read(); i=s.index("def median("); j=s.index("\ndef ",i+5); body=s[i:j]; a="return (data[i - 1] + data[i]) / 2"; assert body.count(a)==1
open("T/statbug/stats/core.py","w").write(s[:i]+body.replace(a,"return (data[i] + data[i]) / 2")+s[j:])
w("T/statbug/tests/__init__.py","")
w("T/statbug/tests/test_core.py",'''import unittest
from stats.core import mean, median, pstdev


class Core(unittest.TestCase):
    pass


def make(kind, n):
    def test(self):
        data = list(range(n, n + 5 + n % 9))
        if kind == "mean":
            self.assertEqual(mean(data), sum(data) / len(data))
        elif kind == "median":
            self.assertEqual(median(data), (data[0] + data[-1]) / 2)
        else:
            self.assertGreaterEqual(pstdev(data), 0)
    return test


for kind in ("mean", "median", "pstdev"):
    for n in range(80):
        setattr(Core, "test_%s_%03d" % (kind, n), make(kind, n))
''')
w("T/statbug/Makefile","test:\n\t@python3 -B -m unittest discover -v -s . 2>&1\n")
# 4 build log
w("T/buildlog/Makefile","build:\n\t@python3 tools/build.py\n")
bad={"icons/export.svg":"unsupported gradient on line 14","locales/pt-BR.json":"duplicate key 'checkout.title'","fonts/Inter-Medium.woff2":"checksum mismatch"}
rows=[]; names=[f"{d}/{x}-{n}.{e}" for d,x,e in(("icons","glyph","svg"),("locales","part","json"),("scripts","chunk","js"),("styles","block","css")) for n in range(300)]
random.shuffle(names); at=sorted(random.sample(range(150,1100),3)); k=0
for n,x in enumerate(names):
    rows.append(f"[{n+1:04d}/1203] pack {x} {random.randint(200,90000)} bytes in {random.randint(1,40)} ms")
    if k<3 and n==at[k]:
        f,why=list(bad.items())[k]; rows.append(f"warning: skipped {f}: {why}"); k+=1
    if n in(77,610): rows.append("warning: browserslist data is 7 months old")
rows.append("release written to dist/ (1200 files)")
w("T/buildlog/tools/output.txt","\n".join(rows)+"\n"); 
w("T/buildlog/tools/build.py","import os\nprint(open(os.path.join(os.path.dirname(__file__), 'output.txt')).read(), end='')\n")
# 5 server log
rows=[]; cust=[4117,5820,6093]; hits=set(random.sample(range(800,5600),21))
for n in range(6000):
    t="2025-06-03 %02d:%02d:%02d"%(8+n//1500,(n//25)%60,(n*2)%60)
    if n in hits:
        c=random.choice(cust); r=f"r{n:05d}"
        rows+= [f"{t} INFO  [{r}] POST /v2/invoices customer={c}",f"{t} ERROR [{r}] TaxRateError: no rate for region 'IS' (table version 2025-05)",f"{t} INFO  [{r}] 500 in {random.randint(20,90)} ms"]
    elif n%997==5: rows.append(f"{t} WARN  pool: connection recycled after 3600 s")
    else: rows.append(f"{t} INFO  [r{n:05d}] {random.choice(['GET /v2/items','GET /v2/orders','POST /v2/invoices'])} customer={random.randint(4000,7000)} 200 in {random.randint(3,60)} ms")
w("T/serverlog/app.log","\n".join(rows)+"\n"); print("customers present",{c:sum(f"customer={c}\n" in "\n".join(rows)+"\n" for _ in [0]) for c in cust})
# 6 changelog
os.makedirs("T/changelog"); shutil.copy(N+"rxjs/CHANGELOG.md","T/changelog/CHANGELOG.md")
L=open("T/changelog/CHANGELOG.md").read().split("\n")
for ln in(411,324,306): print(ln,L[ln-1][:60],"=>",next(x for x in reversed(L[:ln]) if re.match(r"#+ \[",x))[:60])
print([ (n,x[:80]) for n,x in enumerate(L,1) if re.search(r"add(s|ed)? .*(switchScan|connectable\b|exhaustAll)",x)])
# 7 handbook
topics=["Travel","Expenses","Leave","Equipment","Security","Hiring","Training","Remote work","Facilities","Procurement","Benefits","Conduct","Data handling","On-call","Vendors"]
filler=["Managers review requests in the order they arrive and reply in the ticket.","Keep a copy of the approval with the request.","Ask the operations desk if a case is not covered here.","Requests made outside the ticket system are not tracked.","Exceptions are recorded with the name of the approver and the date.","The form asks for a cost centre, a reason and the dates involved.","Teams in other regions follow local law where it is stricter.","This part is reviewed twice a year by the policy group."]
out=["# Staff handbook",""]
facts={("Expenses",4):"Meals while travelling are repaid up to 62 euros a day, or 75 euros in Zurich and Oslo.",("Leave",7):"Unused leave carries over to the next year, up to 6 days, and lapses on 31 March.",("On-call",3):"On-call staff must acknowledge a page within 12 minutes. If they do not, the page goes to the duty manager.",("Vendors",8):"Contracts above 40,000 euros need two signatures, one of them from the finance lead."}
for t in topics:
    out+=[f"## {t}",""]
    for n in range(1,11):
        out+=[f"### {t} {n}: {random.choice(['scope','process','limits','approval','records','exceptions'])}",""]
        ps=[" ".join(random.choice(filler) for _ in range(4)) for _ in range(3)]
        if (t,n) in facts: ps[1]=ps[1]+" "+facts[(t,n)]+" "+random.choice(filler)
        for p in ps: out+=[p,""]
w("T/handbook/handbook.md","\n".join(out))
# 8 rxjs, 9-10 express
shutil.copytree(N+"rxjs/src","T/rxjs/src"); shutil.copytree(N+"express/lib","T/overview/lib"); shutil.copytree(N+"express/lib","T/session/lib")
