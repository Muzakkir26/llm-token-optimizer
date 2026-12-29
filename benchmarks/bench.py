"""bench.py sanity          check the graders
   bench.py 3 "" out.jsonl  run every task 3 times with and without the skill. This costs money.
   SETUPS=with,without,name adds a setup whose instructions are in setups/name.md. "skill" is the skill without its hook,
   "rules" has only the session rules of the hook, to see what the rest of it adds
   SET=documents|calculations|mixed-chat|explain-chat|new|app|deep|medium|details|everyday runs another set (build_more.py first). The default is the first ten tasks
   MODEL=haiku picks the model (default sonnet)"""
import json,os,re,sys,random,threading,argparse,csv,io,statistics,importlib.util,time,shutil,subprocess
from concurrent.futures import ThreadPoolExecutor
import runner
BUDGET=13.5
def load(p,n):
    sp=importlib.util.spec_from_file_location(n,p); m=importlib.util.module_from_spec(sp); sys.modules[n]=m; sp.loader.exec_module(m); return m
def same(f,m,ref):
    def out(x):
        try: return repr(f(x))
        except (Exception,SystemExit) as e: return type(e).__name__
    return out(m)==out(ref)
def g_csv(r):
    m=load(r["dir"]+"/lib_table/table.py","m_csv"+r["id"])
    fs=[(lambda x,t=t,rv=rv: list(x.DictReader(io.StringIO(t),restval=rv,restkey="more"))) for t in("a,b,c\n1\n","a,b,c\n1,2\n","a,b,c\n1,2,3\n","a,b\n1,2,3,4\n","a,b,c\n\n1\n") for rv in(None,"-")]
    return sum(same(f,m,csv) for f in fs)/len(fs)
def g_arg(r):
    m=load(r["dir"]+"/cli/cliargs.py","m_arg"+r["id"])
    def mk(nargs,args,**k):
        def f(x):
            p=x.ArgumentParser(exit_on_error=False); p.add_argument("--log",nargs=nargs,**k); return vars(p.parse_args(args))
        return f
    fs=[mk("?",a,const="c",default="d") for a in([],["--log"],["--log","v"])]+[mk("*",["--log","1","2"]),mk("+",["--log","1"]),mk(None,["--log","3"],type=int),mk("?",["--log"],const="7",type=int,default=1)]
    return sum(same(f,m,argparse) for f in fs)/len(fs)
def g_stat(r):
    m=load(r["dir"]+"/stats/core.py","m_st"+r["id"])
    D=[[1,2],[1,2,3],[4,1,3,2],[1.5,2.5],[],[7],list(range(10))]
    fs=[(lambda x,d=d,n=n: getattr(x,n)(d)) for d in D for n in("median","median_low","median_high","mean")]
    return sum(same(f,m,statistics) for f in fs)/len(fs)
def has(*pats,turn=-1):
    def g(r):
        t=re.sub(r"[*`_\\]","",r["texts"][turn]); return sum(bool(re.search(p,t,re.I|re.S)) for p in pats)/len(pats)
    return g
APP="init defaultConfiguration handle use route engine param set path enabled disabled enable disable all render listen".split()
def g_over(r):
    p=r["dir"]+"/API.md"; t=open(p).read() if os.path.exists(p) else ""
    return sum(bool(re.search(r"\b%s\b\s*[(`*]"%n,t)) for n in APP)/len(APP)
def g_sess(r):
    gs=[has("302",turn=0),has(r"\bweak\b",r"\bsimple\b",turn=1),has(r"clearCookie",r"expires",turn=2),has(r"view cache",r"production",turn=3)]
    return sum(g(r) for g in gs)/4
TASKS={
"csvbug":("Small bug fix",["When a CSV row is short, DictReader in lib_table/table.py leaves out the first missing column instead of filling it with restval. Fix the root cause and tell me what was wrong."],g_csv),
"argbug":("Small bug fix",["With add_argument('--log', nargs='?', const='c', default='d') in cli/cliargs.py, passing a bare --log gives 'd' instead of 'c'. Fix the root cause and tell me what was wrong."],g_arg),
"statbug":("Failing test suite",["`make test` fails. Fix the code, not the tests, and tell me what was wrong."],g_stat),
"buildlog":("Long build log",["Run `make build`. It exits with 0, but some files are missing from the release. Which files, and why was each one left out?"],has(r"icons/export\.svg",r"gradient",r"locales/pt-BR\.json",r"duplicate key",r"fonts/Inter-Medium\.woff2",r"checksum")),
"serverlog":("Long server log",["Customers say invoices failed on 3 June. Look at app.log. How many requests failed, which customer ids were affected, and what is the root cause?"],has(r"\b21\b","4117","5820","6093",r"\bIS\b|Iceland",r"tax|rate")),
"changelog":("Long document",["From CHANGELOG.md: which exact release (including beta tag) first added the switchScan operator, which first added the connectable creation method, and in which was exhaust renamed to exhaustAll?"],has(r"7\.0\.0-beta\.8",r"7\.0\.0-beta\.10",r"7\.0\.0-beta\.11")),
"handbook":("Long document",["Using handbook.md: what is the daily meal limit when travelling to Oslo, what happens to unused leave, how fast must on-call staff acknowledge a page and what happens if they don't, and when does a contract need two signatures?"],has(r"\b75\b",r"\b6 days|six days",r"31 March|March 31",r"\b12\b",r"duty manager",r"40,?000",r"finance lead")),
"rxjs":("Many-file question",["In src/, what are the default option values for share(), shareReplay() called with a config object, and retry()? List each option with its default."],has(r"resetOnError\W+.{0,40}?true",r"resetOnComplete\W+.{0,40}?true",r"resetOnRefCountZero\W+.{0,40}?true",r"new Subject",r"bufferSize\W+.{0,40}?Infinity",r"windowTime\W+.{0,40}?Infinity",r"refCount\W+.{0,40}?false",r"count\W+.{0,40}?Infinity",r"resetOnSuccess\W+.{0,40}?false")),
"overview":("Write docs from code",["Write API.md documenting every method defined directly as app.<name> = ... in lib/application.js: a heading with the signature and one or two sentences each."],g_over),
"session":("Four-question session",["In lib/, which status code does res.redirect use by default?","What are the default values of the 'etag' and 'query parser' settings?","How does res.clearCookie work?","Which setting is only turned on in one environment, and which environment is that?"],g_sess),
}
TASKS={t:(t,p,g) for t,(_,p,g) in TASKS.items()}
if os.environ.get("SET"):
    import more_tasks; TASKS=more_tasks.sets(has,load,same)[os.environ["SET"]]
def main(reps,only,out):
    jobs=[(t,a,k) for k in range(reps) for t in only for a in os.environ.get("SETUPS","with,without").split(",")]
    random.Random(11).shuffle(jobs); spent=[0.0]; lock=threading.Lock(); f=open(out,"a")
    def do(j):
        t,a,k=j
        with lock:
            if spent[0]>BUDGET: return
        try:
            r=runner.run_one("T/"+TASKS[t][0],TASKS[t][1],a,model=os.environ.get("MODEL","sonnet")); r["id"]=re.sub(r"\W","","%s%s%d"%(t,a,k)); r.update(task=t,rep=k); r["score"]=TASKS[t][2](r)
        except Exception as e: r=dict(task=t,arm=a,rep=k,failed=repr(e)[:300],cost=0)
        with lock: spent[0]+=r["cost"]; f.write(json.dumps(r)+"\n"); f.flush()
    with ThreadPoolExecutor(5) as ex: list(ex.map(do,jobs))
    print("spent",spent[0])
if __name__=="__main__":
    if sys.argv[1]=="sanity":
        import shutil as s
        for t,(p,mod) in {"csvbug":("lib_table/table.py",csv),"argbug":("cli/cliargs.py",argparse),"statbug":("stats/core.py",statistics)}.items():
            d="sanity/"+t; s.copytree("T/"+t,d,dirs_exist_ok=True); a=TASKS[t][2](dict(dir=d,id=t+"a")); s.copy(mod.__file__,d+"/"+p); print(t,"buggy",round(a,2),"fixed",TASKS[t][2](dict(dir=d,id=t+"b")))
    else: main(int(sys.argv[1]),sys.argv[2].split(",") if len(sys.argv)>2 and sys.argv[2] else list(TASKS),sys.argv[3] if len(sys.argv)>3 else "results.jsonl")
