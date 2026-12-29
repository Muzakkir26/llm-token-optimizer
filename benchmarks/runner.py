"""run_one(template_dir, prompts, arm) -> dict with cost, tokens, final texts and workdir."""
import json, os, shutil, subprocess, sys, uuid
HERE=os.path.dirname(os.path.abspath(__file__)); SKILL=os.path.join(os.path.dirname(HERE),"llm-token-optimizer")
def prepare(template, arm):
    d=os.path.join(HERE,"runs",uuid.uuid4().hex[:10],"work"); shutil.copytree(template,d)
    g=lambda *a: subprocess.run(["git","-c","user.name=x","-c","user.email=x@x",*a],cwd=d,capture_output=True)
    g("init","-q"); g("add","-A"); g("commit","-qm","base")
    open(d+"/.git/info/exclude","a").write(".claude\n")
    if arm not in("with","without","skill","rules"):  # any other setup is a CLAUDE.md file in setups/
        if not os.path.exists(HERE+"/setups/"+arm+".md"): raise FileNotFoundError("write the instructions of this setup in benchmarks/setups/%s.md first"%arm)
        open(d+"/.git/info/exclude","a").write("CLAUDE.md\n"); shutil.copy(HERE+"/setups/"+arm+".md",d+"/CLAUDE.md")
    if arm in("with","skill","rules"):
        shutil.copytree(SKILL,d+"/.claude/skills/llm-token-optimizer",ignore=shutil.ignore_patterns("__pycache__"))
        if arm in("with","rules"): subprocess.run([sys.executable,".claude/skills/llm-token-optimizer/scripts/hook.py","--install","--project"],cwd=d,capture_output=True,check=True)
        if arm=="rules":  # only the session rules: no outlines and no shortened output
            p=d+"/.claude/settings.local.json"; s=json.load(open(p,encoding="utf-8")); s["hooks"]={"SessionStart":s["hooks"]["SessionStart"]}; json.dump(s,open(p,"w",encoding="utf-8"))
    return d
def run_one(template, prompts, arm, model="sonnet", cap="0.8"):
    d=prepare(template,arm); out=dict(arm=arm,dir=d,cost=0,turns=0,output=0,cached=0,written=0,fresh=0,texts=[],hook=0,skill=0); sid=None
    for i,p in enumerate(prompts):
        cmd=["claude","-p",p,"--model",model,"--setting-sources","project,local","--strict-mcp-config","--allowedTools","Read","Edit","Write","Bash","Grep","Glob","Skill","--max-budget-usd",cap,"--output-format","stream-json","--verbose"]
        if template.endswith("t_crm"):  # the connected app
            app=json.dumps({"mcpServers":{"crm":{"command":sys.executable,"args":[os.path.join(HERE,"crm_server.py")]}}})
            at=cmd.index("--allowedTools"); cmd[at:at+1]=["--mcp-config",app,"--allowedTools","mcp__crm__list_deals"]
        if sid: cmd+=["--resume",sid]
        r=subprocess.run(cmd,cwd=d,capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=420)
        open(os.path.dirname(d)+"/log%d.jsonl"%i,"w").write(r.stdout)
        rows=[json.loads(l) for l in r.stdout.splitlines() if l.startswith("{")]
        e=[x for x in rows if x.get("type")=="result"][-1]; sid=e["session_id"]; u=e["usage"]
        out["cost"]=e["total_cost_usd"]  # a resumed session reports its running total
        out["turns"]+=e["num_turns"]; out["output"]+=u["output_tokens"]
        out["cached"]+=u["cache_read_input_tokens"]; out["written"]+=u["cache_creation_input_tokens"]; out["fresh"]+=u["input_tokens"]
        out["texts"].append(e.get("result") or ""); out["err"]=e.get("is_error")
        for x in rows:
            for b in (x.get("message") or {}).get("content") or []:
                if isinstance(b,dict) and b.get("type")=="tool_result" and "llm-token-optimizer: " in str(b.get("content")): out["hook"]+=1
                if isinstance(b,dict) and b.get("type")=="tool_use" and b["name"]=="Skill": out["skill"]+=1
    return out
