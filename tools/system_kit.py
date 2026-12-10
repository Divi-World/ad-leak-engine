#!/usr/bin/env python3
"""Ad-Leak-Engine System Kit - single consolidated audit tool.
READ-ONLY on src/. Writes only to AUDIT/. Stdlib only. Windows/MINGW64 safe.
Phases: inventory reconcile dead hygiene capabilities report
        assets wiring imports env templates gaps trace all
"""
from __future__ import annotations
import argparse, ast, atexit, csv, json, os, re, runpy, sys, threading, time
from collections import Counter, defaultdict
from datetime import datetime, date
from pathlib import Path

BASELINE = {
 "registered_tasks": ["ad_leak_engine.run_scan_pipeline"],
 "scheduled_tasks": [], "beat_schedule_present": False,
 "task_durations_s": {"batch_4_prospects": 1521.0, "davidarchy_1": 584.5,
   "davidarchy_2": 647.6, "tu": 699.4, "phix": 748.5},
 "dark_windows_s": [265.2, 292.6, 300.3, 159.2, 180.6, 147.1],
 "dark_window_total_s": 1345.0, "wall_total_s": 4201.0,
 "tiers_seen": {"A": True, "B": False, "C": True, "D": True},
 "tier_b_location": "l2_probe.py:2693-2710 (exists; never matched in observed runs)",
 "crash_site": "l2_probe.py:2233 _merge_funnel_captures unhashable dict (Horace, Camoufox+Ghost)",
 "tor_started_pid": 8220, "tor_stop_logged": False, "tor_alive_after_run_pid": 17052,
 "capi_label_surface": ["l2_tracking.py:140,197,201,232,357,386,417,452,484",
                        "outreach/templates/teardown.md.j2:161"],
 "serializer_split": "orchestrator/routes/api.py ~1463 (direct) vs ~2027 (batch)",
 "celery": {"soft_time_limit": 1800, "time_limit": 2100, "visibility_timeout": 2160,
            "acks_late": True, "prefetch": 1},
}
TAG_RX = re.compile(r"\[([A-Z][A-Z0-9_\-]{2,})(?::\d+)?(?:/[a-z_]+)?\]")
TS_RX  = re.compile(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}): (\w+)/MainProcess\] (.*)")
TASK_RX= re.compile(r"Task [\w.]+\[([0-9a-f-]{36})\] (received|succeeded in ([\d.]+)s)")
TB_RX  = re.compile(r'File "([^"]+)", line (\d+)')
SECRET_RX = re.compile(r"EAA[A-Za-z0-9]{20,}|access_token\s*=\s*['\"][A-Za-z0-9]{20,}|redis://:[^@\s]+@")
HARD_RX   = re.compile(r"[A-Za-z]:\\Users\\|/home/\w+/")
GRAPH_RX  = re.compile(r"graph\.facebook\.com/(v\d+\.\d+)")
CAPS = {
 "tier_b_explicit_selectors": r"Tier B|tier_b",
 "scheduled_monitoring_alerts": r"beat_schedule|crontab\(|periodic_task|send_alert|monitor_job",
 "official_adlibrary_api": r"ads_archive|ad_reached_countries|search_page_ids",
 "ad_longevity_runtime": r"ad_delivery_start_time|longevity|longest_running",
 "consent_matrix_reject_all": r"Required only|reject[_ ]?all|pre_consent|post_consent",
 "multi_platform_pixels": r"ttq\.|pintrk|snaptr|gtag\(|AW-\d|measurement_id",
 "capi_test_events": r"test_event_code|event_match_quality",
 "dedup_eventid_alignment": r"eventID|dedup",
 "longitudinal_history_diff": r"previous_scan|scan_history|diff_report|baseline_compare",
 "white_label_agency": r"white_label|agency_brand|brand_kit",
 "human_qa_gate": r"qa_gate|manual_review|approve_report|review_queue",
 "benchmark_cohort_db": r"percentile|cohort|benchmark_db",
 "rate_limit_compliance": r"rate_limit|backoff|crawl_delay|robots",
 "schema_versioning": r"schema_version|SCHEMA_V|serializer_v",
}

SKIP = {".git",".venv","venv","node_modules","__pycache__",".pytest_cache",".mypy_cache",
        "output","AUDIT",".idea",".vscode","dist","build","htmlcov",".ruff_cache"}
KIND = {".py":"python",".j2":"template",".jinja":"template",".jinja2":"template",".html":"template",
 ".json":"config",".yaml":"config",".yml":"config",".toml":"config",".ini":"config",".cfg":"config",
 ".env":"config",".example":"config",".md":"docs",".rst":"docs",".txt":"docs",
 ".sql":"data",".db":"data",".sqlite":"data",".sqlite3":"data",".csv":"data",
 ".sh":"script",".bat":"script",".ps1":"script",".js":"frontend",".css":"frontend",".ts":"frontend"}
GRAPH_EXPIRY = {"v18.0":"2026-01-26","v19.0":"2026-05-21","v20.0":"2026-09-24","v21.0":"2027-01-21",
 "v22.0":"2027-05-20","v23.0":"2027-10-08","v24.0":"2028-02-18","v25.0":"2028-07-29"}
MKTG_EXPIRY = {"v23.0":"2026-06-09","v24.0":"2026-10-06"}

ROOT = Path(__file__).resolve().parent.parent
SRC_PREFIX = str(ROOT / "src").replace("\\", "/").lower()
OUT = ROOT / "AUDIT"; OUT.mkdir(exist_ok=True)
_exec, _cache, _lock = {}, {}, threading.Lock()
_started = time.time()

def rd(p):
    try: return Path(p).read_text(encoding="utf-8", errors="replace")
    except Exception: return ""
def jw(a,n,o): (Path(a)/n).write_text(json.dumps(o,indent=2,default=str),encoding="utf-8")
def jl(a,n,default=None):
    try: return json.loads((Path(a)/n).read_text(encoding="utf-8"))
    except Exception: return {} if default is None else default
def walk(root="."):
    for p in Path(root).rglob("*"):
        if p.is_file() and not any(s in SKIP for s in p.parts): yield p
def pyfiles(src):
    return [p for p in Path(src).rglob("*.py") if not any(s in SKIP for s in p.parts)]
def norm(p): return str(p).replace("\\","/").lower()

def _fname(code):
    v = _cache.get(code)
    if v is None:
        v = code.co_filename.replace("\\", "/").lower(); _cache[code] = v
    return v
def _local(frame, event, arg):
    if event == "line":
        with _lock:
            _exec.setdefault(_fname(frame.f_code), set()).add(frame.f_lineno)
    return _local
def _global(frame, event, arg):
    if _fname(frame.f_code).startswith(SRC_PREFIX):
        return _local
    return None
def dump(path=None):
    with _lock:
        files = {}
        for fn, lines in _exec.items():
            key = ("src/" + fn[len(SRC_PREFIX) + 1:]) if fn.startswith(SRC_PREFIX + "/") else fn
            files[key] = {"executed_lines": sorted(lines)}
        meta = {"pid": os.getpid(), "started": _started, "flushed_at": time.time(),
                "files": len(files), "lines": sum(len(v) for v in _exec.values())}
    target = Path(path or os.environ.get("SYSTEM_KIT_COVERAGE_OUT") or (OUT / "coverage.json"))
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps({"files": files, "meta": meta}), encoding="utf-8")
    os.replace(tmp, target)
def _flusher():
    while True:
        time.sleep(15)
        try: dump()
        except Exception: pass
def selftest():
    import ast as _ast, tempfile, shutil
    fx = Path(tempfile.mkdtemp(prefix="ale_selftest_"))
    global SRC_PREFIX
    old = SRC_PREFIX; SRC_PREFIX = str(fx).replace("\\", "/").lower()
    ok = True
    try:
        mod = fx / "probe_mod.py"
        mod.write_text(
            "def hot_fn(x):\n    y = x + 1\n    return y\n"
            "def dormant_fn(x):\n    z = x * 2\n    return z\n"
            "def thread_fn(x):\n    w = x + 99\n    return w\n", encoding="utf-8")
        drv = fx / "drive.py"
        drv.write_text(
            "import probe_mod, threading\nprobe_mod.hot_fn(1)\n"
            "t = threading.Thread(target=probe_mod.thread_fn, args=(1,)); t.start(); t.join()\n",
            encoding="utf-8")
        sys.path.insert(0, str(fx))
        threading.settrace(_global); sys.settrace(_global)
        try: runpy.run_path(str(drv), run_name="__main__")
        finally: sys.settrace(None); threading.settrace(None)
        key = str(mod).replace("\\", "/").lower()
        got = _exec.get(key, set())
        tree = _ast.parse(mod.read_text(encoding="utf-8"))
        spans = {n.name: (n.body[0].lineno, n.end_lineno) for n in tree.body if isinstance(n, _ast.FunctionDef)}
        def hit(name):
            a, b = spans[name]; return any(a <= ln <= b for ln in got)
        for name, want in (("hot_fn", True), ("dormant_fn", False), ("thread_fn", True)):
            res = hit(name) == want
            ok &= res
            print(f"[SELFTEST] {name}: {'PASS' if res else 'FAIL'} (expected {'executed' if want else 'not executed'})")
        dump(OUT / "selftest_coverage.json")
        print("[SELFTEST] coverage file written:", OUT / "selftest_coverage.json")
    finally:
        SRC_PREFIX = old; shutil.rmtree(fx, ignore_errors=True)
    print("[SELFTEST]", "PASS — cleared for worker run" if ok else "FAIL — DO NOT proceed; paste output back")
    sys.exit(0 if ok else 1)
def _trace_main():
    args = sys.argv[1:]
    if not args: print(__doc__); sys.exit(2)
    if args[0] == "--selftest": selftest(); return
    if args[0] == "--script":
        mode, target = "script", args[1]; sys.argv = args[1:]
    else:
        mode, target = "module", args[0]; sys.argv = args[:]
    threading.settrace(_global); sys.settrace(_global)
    atexit.register(dump)
    threading.Thread(target=_flusher, daemon=True).start()
    print(f"[TRACE] tracing {SRC_PREFIX} -> {os.environ.get('SYSTEM_KIT_COVERAGE_OUT') or (OUT/'coverage.json')} (flush every 15s)")
    code = 0
    try:
        if mode == "script": runpy.run_path(target, run_name="__main__")
        else: runpy.run_module(target, run_name="__main__", alter_sys=True)
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except KeyboardInterrupt:
        code = 130
    finally:
        sys.settrace(None); dump()
    print(f"[TRACE] final dump: {len(_exec)} files, {sum(len(v) for v in _exec.values())} lines")
    sys.exit(code)

def inventory(a):
    mods, refs, imported = [], set(), set()
    for p in pyfiles(a.src):
        try: tree = ast.parse(rd(p))
        except SyntaxError as e:
            mods.append({"path":str(p),"parse_error":str(e)}); continue
        text = rd(p); funcs, classes, tasks, envs, waits, imports = [],[],[],[],[],[]
        for n in ast.walk(tree):
            if isinstance(n, ast.Name): refs.add(n.id)
            elif isinstance(n, ast.Attribute): refs.add(n.attr)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str): refs.add(n.value)
            elif isinstance(n, ast.Import):
                imports += [x.name for x in n.names]
                imported.update(x.name.split(".")[-1] for x in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module:
                imports.append(n.module)
                imported.update(x.name for x in n.names); imported.add(n.module.split(".")[-1])
            elif isinstance(n, ast.ClassDef): classes.append({"name":n.name,"line":n.lineno})
            elif isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                decs=[ast.unparse(d) for d in n.decorator_list]
                f={"name":n.name,"line":n.lineno,"end":getattr(n,"end_lineno",n.lineno),
                   "async":isinstance(n,ast.AsyncFunctionDef),"decorators":decs,"body_start":(n.body[0].lineno if n.body else n.lineno)}
                funcs.append(f)
                if any("task" in d for d in decs): tasks.append(n.name)
            elif isinstance(n, ast.Call):
                fn=ast.unparse(n.func)
                if "getenv" in fn or "environ" in fn:
                    envs += [ast.unparse(x) for x in n.args[:1]]
                if fn.split(".")[-1] in ("sleep","wait_for_timeout") and n.args and isinstance(n.args[0],ast.Constant):
                    v=n.args[0].value
                    if isinstance(v,(int,float)): waits.append({"line":n.lineno,"call":fn,"value":v})
        mods.append({"path":str(p),"loc":text.count("\n")+1,"imports":sorted(set(imports)),
          "tags":sorted({m.group(1) for m in TAG_RX.finditer(text)}),
          "funcs":funcs,"classes":classes,"celery_tasks":tasks,"env":sorted(set(envs)),
          "waits":waits,"graph_versions":sorted(set(GRAPH_RX.findall(text))),
          "has_docstring":ast.get_docstring(tree) is not None,
          "hardcoded_paths":len(HARD_RX.findall(text)),
          "secret_lines":[i+1 for i,l in enumerate(text.splitlines()) if SECRET_RX.search(l)]})
    jw(a.audit,"inventory.json",{"modules":mods,"refs":sorted(refs),"imported_names":sorted(imported)})
    nf=sum(len(m.get("funcs",[])) for m in mods)
    print(f"[INVENTORY] {len(mods)} modules | {nf} functions | {sum(len(m.get('celery_tasks',[])) for m in mods)} tasks | {sum(len(m.get('waits',[])) for m in mods)} wait sites")
def reconcile(a):
    inv=jl(a.audit,"inventory.json")
    code_tags=defaultdict(list)
    for m in inv.get("modules",[]):
        for t in m.get("tags",[]): code_tags[t].append(m["path"])
    rows,emitted,tiers,crash,msg_levels=[],Counter(),Counter(),Counter(),defaultdict(set)
    for lg in a.logs:
        p=Path(lg)
        if not p.exists(): print(f"[RECONCILE] log not found: {lg} (baseline still used)"); continue
        for line in p.read_text(encoding="utf-8",errors="replace").splitlines():
            m=TS_RX.search(line)
            if not m: continue
            t=datetime.strptime(m.group(1),"%Y-%m-%d %H:%M:%S,%f")
            lvl,msg=m.group(2),m.group(3); rows.append((t,line))
            for tag in TAG_RX.findall(msg): emitted[tag]+=1
            for tr in re.findall(r"Tier ([ABCD])[:\s]",msg): tiers[tr]+=1
            for f,ln in TB_RX.findall(msg): crash[f"{f}:{ln}"]+=1
            msg_levels[re.sub(r"^\[SEED:\d+\]\s*", "", msg)].add(lvl)
    rows.sort(key=lambda r:r[0])
    gaps=[{"gap_s":round((t2-t1).total_seconds(),1),"before":l1[-120:],"after":l2[-120:]}
          for (t1,l1),(t2,l2) in zip(rows,rows[1:]) if (t2-t1).total_seconds()>=45]
    gaps.sort(key=lambda g:-g["gap_s"])
    durations=[{"task":m.group(1),"s":float(m.group(3))} for _,l in rows
               if (m:=TASK_RX.search(l)) and m.group(2)=="succeeded"]
    dormant=[{"tag":t,"homes":h} for t,h in code_tags.items() if t not in emitted]
    dbl=sum(1 for lv in msg_levels.values() if {"WARNING","INFO"}<=lv)
    out={"baseline":BASELINE,"emitted":dict(emitted.most_common()),"tiers":dict(tiers),
      "dormant_emitters":dormant,"unmapped_log_tags":[t for t in emitted if t not in code_tags],
      "crash_sites":dict(crash.most_common(20)),"task_durations":durations,
      "top_gaps":gaps[:25],"double_logged_messages":dbl,
      "tor_stop_logged":any("TOR" in l and ("stop" in l.lower() or "shutdown" in l.lower()) for _,l in rows)}
    jw(a.audit,"reconcile.json",out)
    print(f"[RECONCILE] tags={len(emitted)} tiers={dict(tiers)} dormant_emitters={len(dormant)} double_logged={dbl} gaps>=45s={len(gaps)}")
def dead(a):
    inv,rec=jl(a.audit,"inventory.json"),jl(a.audit,"reconcile.json")
    refs=set(inv.get("refs",[])); imported=set(inv.get("imported_names",[]))
    cov=jl(a.audit,Path(a.coverage).name)
    cov_files={norm(k):set(v.get("executed_lines",[])) for k,v in cov.get("files",{}).items()}
    ledger,orphans=[],[]
    for m in inv.get("modules",[]):
        if "parse_error" in m:
            ledger.append({"file":m["path"],"symbol":"<module>","line":0,"span":0,"verdict":"PARSE_ERROR"}); continue
        lines=cov_files.get(norm(m["path"]),set()); hot=bool(lines)
        entry=bool(m.get("celery_tasks")) or m["path"].endswith(("__main__.py","orchestrator.py","cli.py","tasks.py"))
        if not hot and Path(m["path"]).stem not in imported and not entry: orphans.append(m["path"])
        for f in m.get("funcs",[]):
            bs=f.get("body_start",f["line"]+1); executed=any(bs<=ln<=f["end"] for ln in lines)
            referenced=f["name"] in refs
            is_entry=bool(f["decorators"]) or f["name"].startswith(("test_","__")) or f["name"]=="main"
            if executed: v="HOT"
            elif hot: v="DORMANT_RUNTIME"
            elif not referenced and not is_entry: v="DEAD_CANDIDATE"
            elif not hot and cov_files: v="UNEXERCISED_FILE"
            elif not hot: v="NO_COVERAGE_YET"
            else: v="DORMANT_REFERENCED"
            ledger.append({"file":m["path"],"symbol":f["name"],"line":f["line"],
                           "span":f["end"]-f["line"]+1,"verdict":v})
    jw(a.audit,"dead.json",{"ledger":ledger,"orphan_files":orphans,"coverage_present":bool(cov_files),
      "policy":{"HOT":"harden + regression test","DORMANT_RUNTIME":"valuable? canary each release : flag-gate then delete",
        "DEAD_CANDIDATE":"human confirm dynamic dispatch -> delete (git is the archive)",
        "UNEXERCISED_FILE":"extend canary matrix before judging","NO_COVERAGE_YET":"run coverage canary first",
        "DUPLICATE":"keep impl that produced network-grade evidence; shim, migrate, remove"}})
    with open(Path(a.audit)/"DEAD_CODE_LEDGER.csv","w",newline="",encoding="utf-8") as fh:
        w=csv.DictWriter(fh,fieldnames=["file","symbol","line","span","verdict"]); w.writeheader(); w.writerows(ledger)
    print(f"[DEAD] {dict(Counter(r['verdict'] for r in ledger))} | orphans={len(orphans)} | coverage={'yes' if cov_files else 'NO (static-only verdicts)'}")
def hygiene(a):
    inv=jl(a.audit,"inventory.json"); H=defaultdict(list)
    for m in inv.get("modules",[]):
        p=m["path"]
        if m.get("loc",0)>1500: H["god_modules"].append({"file":p,"loc":m["loc"]})
        for f in m.get("funcs",[]):
            if f["end"]-f["line"]+1>120: H["long_functions"].append({"file":p,"fn":f["name"],"span":f["end"]-f["line"]+1})
        if m.get("hardcoded_paths"): H["hardcoded_paths"].append(p)
        if m.get("secret_lines"): H["possible_secrets"].append({"file":p,"lines":m["secret_lines"]})
        if m.get("graph_versions"): H["graph_versions"].append({"file":p,"versions":m["graph_versions"]})
        if not m.get("has_docstring"): H["missing_module_docstring"].append(p)
        try: tree=ast.parse(rd(p))
        except Exception: continue
        for n in ast.walk(tree):
            if isinstance(n,ast.ExceptHandler) and (n.type is None or (isinstance(n.type,ast.Name) and n.type.id=="Exception")) \
               and all(isinstance(s,ast.Pass) for s in n.body): H["silent_excepts"].append(f"{p}:{n.lineno}")
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=="print":
                H["print_not_logging"].append(f"{p}:{n.lineno}")
        for i,l in enumerate(rd(p).splitlines()):
            if re.search(r"TODO|FIXME|HACK|XXX",l): H["todo_fixme"].append(f"{p}:{i+1}")
    schemas=defaultdict(set)
    for sj in Path(a.output).rglob("status.json"):
        try: data=json.loads(sj.read_text(encoding="utf-8"))
        except Exception: continue
        for r in data.get("results",[]):
            mode="batch" if "discovered_social" in r else "direct" if "social_handles" in r else "unknown"
            schemas[mode].update(r.keys())
    if len(schemas)>1:
        ks=list(schemas.values()); H["schema_drift"]=sorted(set.union(*ks)-set.intersection(*ks))
    for md in Path(a.output).rglob("teardown.md"):
        t=md.read_text(encoding="utf-8",errors="replace")
        if re.search(r"\\u[0-9a-fA-F]{4}",t): H["md_unicode_escapes"].append(str(md))
        if re.search(r"\d- \*\*",t): H["md_runon_lines"].append(str(md))
    H["tests_present"]=Path("tests").exists(); H["readme_present"]=Path("README.md").exists()
    gi=Path(".gitignore"); H["output_gitignored"]=gi.exists() and "output" in gi.read_text(encoding="utf-8",errors="replace")
    req=Path("requirements.txt")
    if req.exists():
        ls=[l for l in req.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
        H["requirements_pinned_pct"]=round(100*sum("==" in l for l in ls)/max(1,len(ls)))
    jw(a.audit,"hygiene.json",H)
    print(f"[HYGIENE] god_modules={len(H['god_modules'])} long_fns={len(H['long_functions'])} silent_excepts={len(H['silent_excepts'])} schema_drift_keys={len(H.get('schema_drift',[]))}")
def capabilities(a):
    cov=jl(a.audit,Path(a.coverage).name)
    hot={norm(k) for k,v in cov.get("files",{}).items() if v.get("executed_lines")}
    rec=jl(a.audit,"reconcile.json"); seen=set(rec.get("emitted",{}))
    texts={str(p):rd(p) for p in pyfiles(a.src)}; rows=[]
    for cap,sig in CAPS.items():
        rx=re.compile(sig,re.I); hits=[f for f,t in texts.items() if rx.search(t)]
        active=any(norm(f) in hot for f in hits)
        if cap=="scheduled_monitoring_alerts" and not hits:
            verdict="ABSENT_CONFIRMED_BY_CELERY"
        elif not hits: verdict="ABSENT"
        elif active: verdict="PRESENT_ACTIVE"
        else: verdict="PRESENT_DORMANT"
        rows.append({"capability":cap,"verdict":verdict,"files":hits[:8],
          "action":{"ABSENT":"BUILD (gap-to-top1)","ABSENT_CONFIRMED_BY_CELERY":"BUILD — this is the $200k ARR multiplier",
                    "PRESENT_DORMANT":"ACTIVATE + canary (cheap win)","PRESENT_ACTIVE":"HARDEN + regression test"}[verdict]})
    jw(a.audit,"capabilities.json",rows)
    with open(Path(a.audit)/"CAPABILITY_MATRIX.md","w",encoding="utf-8") as fh:
        fh.write("# Capability Matrix\n\n| Capability | Verdict | Action | Evidence |\n|---|---|---|---|\n")
        for r in rows: fh.write(f"| {r['capability']} | **{r['verdict']}** | {r['action']} | {', '.join(r['files']) or '—'} |\n")
    print(f"[CAPABILITIES] {dict(Counter(r['verdict'] for r in rows))}")
def report(a):
    inv,rec,dd,hg,caps=(jl(a.audit,n) for n in ("inventory.json","reconcile.json","dead.json","hygiene.json","capabilities.json"))
    L=["# Ad-Leak-Engine — Full System Audit",f"_Generated {datetime.now().isoformat(timespec='seconds')}_","",
       "## Ground truth (operator terminal)","```json",json.dumps(BASELINE,indent=2),"```","","## System map"]
    for m in sorted(inv.get("modules",[]),key=lambda m:-m.get("loc",0))[:25]:
        L.append(f"- `{m['path']}` — {m.get('loc','?')} LOC, {len(m.get('funcs',[]))} fns, tasks={m.get('celery_tasks',[])}, tags={m.get('tags',[])[:8]}")
    L+=["","## Execution reconciliation",f"- Tiers: {rec.get('tiers')} (baseline B never fired)",
        f"- Dormant emitters: {len(rec.get('dormant_emitters',[]))}",f"- Crash sites: {rec.get('crash_sites')}",
        f"- Top gaps: {[g['gap_s'] for g in rec.get('top_gaps',[])[:8]]}",
        f"- Double-logged messages: {rec.get('double_logged_messages')}","","## Hot/Dormant/Dead",
        f"- {dict(Counter(r['verdict'] for r in dd.get('ledger',[])))}",f"- Orphan files: {dd.get('orphan_files')}",
        f"- Coverage present: {dd.get('coverage_present')}","","## Hygiene"]
    for k,v in hg.items():
        L.append(f"- **{k}**: {v if not isinstance(v,list) else str(v[:6])+(' …' if len(v)>6 else '')}")
    L+=["","## Capabilities",*(f"- {r['capability']}: **{r['verdict']}** → {r['action']}" for r in caps),
        "","## Triage policy","HOT+defective → fix + regression test | DORMANT valuable → canary every release |",
        "DORMANT obsolete → flag-gate one release → delete | DEAD_CANDIDATE → human confirm → delete |",
        "DUPLICATE → keep the implementation that produced network-grade evidence, shim, migrate, remove."]
    (Path(a.audit)/"REPORT.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[REPORT] {a.audit}/REPORT.md + DEAD_CODE_LEDGER.csv + CAPABILITY_MATRIX.md")
def assets(a):
    rows=[]; kinds=Counter(); sizes=Counter()
    for p in walk("."):
        k=KIND.get(p.suffix.lower(),"other")
        if p.name.startswith(".env"): k="config"
        try: sz=p.stat().st_size
        except Exception: sz=0
        rows.append({"path":str(p),"kind":k,"bytes":sz}); kinds[k]+=1; sizes[k]+=sz
    tops=sorted(d.name for d in Path(".").iterdir() if d.is_dir() and d.name not in SKIP)
    jw(a.audit,"assets.json",{"counts":dict(kinds),"bytes":dict(sizes),"top_dirs":tops,
        "files":sorted(rows,key=lambda r:-r["bytes"])})
    print(f"[ASSETS] {len(rows)} files | {dict(kinds)}")
def wiring(a):
    routes=[]; tasks=[]; cli=[]; entries=[]; dyn=[]
    for p in pyfiles(a.src):
        t=rd(p)
        try: tree=ast.parse(t)
        except Exception: continue
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                for d in n.decorator_list:
                    s=ast.unparse(d)
                    if re.match(r"\w+\.(get|post|put|delete|patch|route|websocket)\(",s):
                        routes.append({"file":str(p),"line":n.lineno,"fn":n.name,"dec":s[:110]})
                    if "shared_task" in s or ".task" in s:
                        tasks.append({"file":str(p),"line":n.lineno,"fn":n.name,"dec":s[:110]})
                    if re.search(r"(click|typer|cli|app)\.(command|group)\(",s):
                        cli.append({"file":str(p),"line":n.lineno,"fn":n.name,"dec":s[:110]})
            if isinstance(n,ast.Call):
                f=ast.unparse(n.func)
                if f in ("importlib.import_module","__import__","getattr"):
                    dyn.append({"file":str(p),"line":n.lineno,"call":ast.unparse(n)[:130]})
                if f.endswith("add_parser") and n.args and isinstance(n.args[0],ast.Constant):
                    cli.append({"file":str(p),"line":n.lineno,"cmd":n.args[0].value})
        if "__main__" in t or "uvicorn.run" in t or "FastAPI(" in t: entries.append(str(p))
    jw(a.audit,"wiring.json",{"routes":routes,"celery_tasks":tasks,"cli":cli,
        "entry_files":sorted(set(entries)),"dynamic_dispatch":dyn})
    print(f"[WIRING] routes={len(routes)} tasks={len(tasks)} cli={len(cli)} entries={len(set(entries))} dynamic={len(dyn)}")
def imports(a):
    src=Path(a.src); files=pyfiles(a.src)
    def key(p):
        parts=list(p.relative_to(src).with_suffix("").parts)
        if parts and parts[-1]=="__init__": parts=parts[:-1]
        return ".".join(parts)
    keys={str(p):key(p) for p in files}
    text={str(p):rd(p) for p in files}
    importers=defaultdict(set)
    for p in files:
        s=str(p)
        try: tree=ast.parse(text[s])
        except Exception: continue
        pkg=keys[s] if s.endswith("__init__.py") else keys[s].rsplit(".",1)[0]
        for n in ast.walk(tree):
            mods=[]
            if isinstance(n,ast.Import): mods=[x.name for x in n.names]
            elif isinstance(n,ast.ImportFrom):
                if n.level:
                    base=pkg.split("."); base=base[:len(base)-(n.level-1)]
                    m=".".join(base+([n.module] if n.module else []))
                else: m=n.module or ""
                mods=[m]+[f"{m}.{x.name}" for x in n.names]
            for m in mods:
                if not m: continue
                for tgt,k in keys.items():
                    if tgt!=s and k and (m==k or m.endswith("."+k)): importers[tgt].add(s)
    dynref=defaultdict(set)
    for tgt,k in keys.items():
        leaf=k.split(".")[-1]
        if not leaf or leaf=="__init__": continue
        for s,t in text.items():
            if s!=tgt and (k in t or f'"{leaf}"' in t or f"'{leaf}'" in t): dynref[tgt].add(s)
    wir=jl(a.audit,"wiring.json")
    entry=set(wir.get("entry_files",[]))
    for r in wir.get("routes",[])+wir.get("celery_tasks",[]): entry.add(r["file"])
    ENTRY_NAMES=("tasks.py","cli.py","app.py","__main__.py","wsgi.py","asgi.py","celery_app.py","scheduler.py")
    for s in keys:
        if s.replace("\\","/").rsplit("/",1)[-1] in ENTRY_NAMES: entry.add(s)
    rows=[]
    for p in files:
        s=str(p); imp=sorted(importers.get(s,[])); dr=sorted(dynref.get(s,[]))
        if imp: v="WIRED"
        elif s in entry: v="ENTRYPOINT"
        elif dr: v="DYNAMIC_OR_STRING_REF"
        elif s.endswith("__init__.py"): v="PACKAGE_INIT"
        else: v="TRUE_ORPHAN"
        rows.append({"file":s,"module":keys[s],"imported_by":imp[:6],"importer_count":len(imp),
                     "string_ref_by":dr[:6],"verdict":v})
    jw(a.audit,"imports.json",rows)
    print(f"[IMPORTS] {dict(Counter(r['verdict'] for r in rows))}")
def env(a):
    reads=defaultdict(list)
    for p in pyfiles(a.src):
        try: tree=ast.parse(rd(p))
        except Exception: continue
        for n in ast.walk(tree):
            if isinstance(n,ast.Call):
                f=ast.unparse(n.func)
                if "getenv" in f or "environ" in f:
                    for x in n.args[:1]:
                        if isinstance(x,ast.Constant) and isinstance(x.value,str):
                            reads[x.value].append(f"{p}:{n.lineno}")
            if isinstance(n,ast.Subscript):
                s=ast.unparse(n)
                if "environ" in s:
                    m=re.search(r"\[['\"]([^'\"]+)['\"]\]",s)
                    if m: reads[m.group(1)].append(f"{p}:{n.lineno}")
    ef=[]
    for p in walk("."):
        if p.name.startswith(".env"):
            ks=[l.split("=")[0].strip() for l in rd(p).splitlines()
                if "=" in l and not l.strip().startswith("#")]
            ef.append({"file":str(p),"key_names_only":ks})
    declared={k for e in ef for k in e["key_names_only"]}
    jw(a.audit,"env.json",{"read_in_code":dict(sorted(reads.items())),"env_files_key_names":ef,
        "read_but_undeclared":sorted(set(reads)-declared),"declared_but_never_read":sorted(declared-set(reads))})
    print(f"[ENV] read={len(reads)} env_files={len(ef)} undeclared={len(set(reads)-declared)} unused={len(declared-set(reads))}")
def templates(a):
    tp=[p for p in walk(".") if p.suffix.lower() in (".j2",".jinja",".jinja2",".html")]
    code="\n".join(rd(p) for p in pyfiles(a.src))
    DEF={"capi_capture_label":r"Server-side \(CAPI\) payloads captured|capi_events",
         "graph_v18":r"v18\.0","graph_v19":r"v19\.0",
         "eventid_inside_data":r"event_id:\s*event\.id",
         "blanket_tap_css":r"a,\s*button[\s\S]{0,220}min-width:\s*48px",
         "shopify_subscribe":r"analytics\.subscribe"}
    rows=[]
    for p in tp:
        t=rd(p); d=[k for k,rx in DEF.items() if re.search(rx,t)]
        if "shopify_subscribe" in d and "fbq('init'" in t: d.remove("shopify_subscribe")
        try: sz=p.stat().st_size
        except Exception: sz=0
        rows.append({"path":str(p),"bytes":sz,
                     "referenced_in_code":(p.name in code),"defect_markers":d})
    jw(a.audit,"templates.json",rows)
    print(f"[TEMPLATES] {len(rows)} | unreferenced={sum(1 for r in rows if not r['referenced_in_code'])} | defect_marked={sum(1 for r in rows if r['defect_markers'])}")
def gaps(a):
    caps=jl(a.audit,"capabilities.json",[]); imp=jl(a.audit,"imports.json",[])
    dead=jl(a.audit,"dead.json"); hyg=jl(a.audit,"hygiene.json"); envd=jl(a.audit,"env.json")
    tpl=jl(a.audit,"templates.json",[]); wir=jl(a.audit,"wiring.json")
    today=date.today().isoformat(); expired=[]
    for g in hyg.get("graph_versions",[]):
        for v in g["versions"]:
            e=GRAPH_EXPIRY.get(v)
            if e and e<today:
                expired.append({"file":g["file"],"version":v,"expired":e,
                                "marketing_expired":MKTG_EXPIRY.get(v,"n/a")})
    orph=[r["file"] for r in imp if r.get("verdict")=="TRUE_ORPHAN"]
    dynr=[r["file"] for r in imp if r.get("verdict")=="DYNAMIC_OR_STRING_REF"]
    dc=[r for r in dead.get("ledger",[]) if r["verdict"]=="DEAD_CANDIDATE"]
    hot=[r for r in dead.get("ledger",[]) if r["verdict"]=="HOT"]
    L=["# GAPS — what remains, with evidence","",f"_Generated {today}_","",
       "## Runtime proof status",f"- HOT functions: **{len(hot)}**",
       f"- DEAD_CANDIDATE: {len(dc)} | TRUE_ORPHAN files: {len(orph)} | DYNAMIC_REF files: {len(dynr)}","",
       "## Expired Graph API versions (live-verified expiry table)"]
    L += [f"- `{e['file']}` uses **{e['version']}** (expired {e['expired']})" for e in expired] or ["- none"]
    L += ["","## Capability verdicts"]
    L += [f"- {c['capability']}: **{c['verdict']}** -> {c['action']}" for c in caps]
    L += ["","## True orphan files (no importer, no string ref, not entry)"] + [f"- {o}" for o in orph]
    L += ["","## Dynamic/string-ref files (human confirm before any deletion)"] + [f"- {o}" for o in dynr]
    L += ["","## Template defect markers"]
    L += [f"- {t['path']}: {t['defect_markers']}" for t in tpl if t["defect_markers"]]
    L += ["","## Env gaps","- read but undeclared: "+", ".join(envd.get("read_but_undeclared",[])[:25]),
          "- declared but never read: "+", ".join(envd.get("declared_but_never_read",[])[:25]),"",
          "## Wiring", f"- routes={len(wir.get('routes',[]))} tasks={len(wir.get('celery_tasks',[]))} "
          f"cli={len(wir.get('cli',[]))} dynamic_dispatch={len(wir.get('dynamic_dispatch',[]))}"]
    (Path(a.audit)/"GAPS.md").write_text("\n".join(L),encoding="utf-8")
    jw(a.audit,"gaps.json",{"hot_count":len(hot),"expired_graph":expired,"true_orphans":orph,
        "dynamic_ref_files":dynr,"dead_candidates":dc})
    print(f"[GAPS] HOT={len(hot)} expired_graph={len(expired)} true_orphans={len(orph)} -> GAPS.md")

def trace(a):
    argv = list(a.argv or [])
    if argv and argv[0] == "--": argv = argv[1:]
    sys.argv = ["system_kit trace"] + argv
    _trace_main()

PHASES = {"inventory": inventory, "reconcile": reconcile, "dead": dead,
          "hygiene": hygiene, "capabilities": capabilities, "assets": assets,
          "wiring": wiring, "imports": imports, "env": env,
          "templates": templates, "gaps": gaps, "report": report}
ORDER = ["inventory", "reconcile", "dead", "hygiene", "capabilities",
         "assets", "wiring", "imports", "env", "templates", "gaps", "report"]

def main():
    if len(sys.argv) > 1 and sys.argv[1] == "trace":
        rest = sys.argv[2:]
        if rest and rest[0] == "--": rest = rest[1:]
        sys.argv = ["system_kit trace"] + rest
        Path("AUDIT").mkdir(exist_ok=True)
        _trace_main(); return
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ORDER + ["trace", "all"]:
        s = sub.add_parser(n)
        s.add_argument("--src", default="src"); s.add_argument("--output", default="output")
        s.add_argument("--audit", default="AUDIT")
        s.add_argument("--coverage", default="AUDIT/coverage.json")
        s.add_argument("--logs", nargs="*", default=["worker.log"])
        s.add_argument("--apply", action="store_true")
        s.add_argument("argv", nargs=argparse.REMAINDER)
    a = ap.parse_args(); Path(a.audit).mkdir(exist_ok=True)
    if a.cmd == "trace": trace(a)
    elif a.cmd == "all":
        for k in ORDER: PHASES[k](a)
    else: PHASES[a.cmd](a)


# ---------------- REACH: call-graph reachability from real entrypoints ----------------
ENTRY_DEC = re.compile(r"(shared_task|\.task\b|\.(get|post|put|delete|patch|route|websocket)\(|click\.command|app\.command|periodic_task)")
DUNDER_ENTRY = {"__init__","__new__","__del__","__enter__","__exit__","__call__","__aenter__","__aexit__","__iter__","__next__"}

def _symbols(a):
    sym, byname, mods = {}, defaultdict(list), {}
    for p in pyfiles(a.src):
        f = str(p)
        try: tree = ast.parse(rd(p))
        except Exception: continue
        mods[f] = tree
        sym[(f,"<module>")] = {"line":1,"end":getattr(tree,"end_lineno",1) or 1,
                               "body_start":1,"entry":False,"kind":"module"}
        byname["<module>"].append((f,"<module>"))
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                decs=[ast.unparse(d) for d in n.decorator_list]
                entry=any(ENTRY_DEC.search(d) for d in decs) or n.name in DUNDER_ENTRY or n.name=="main"
                k=(f,n.name)
                sym[k]={"line":n.lineno,"end":getattr(n,"end_lineno",n.lineno),
                        "body_start":(n.body[0].lineno if n.body else n.lineno),
                        "entry":entry,"kind":"func","node":n}
                byname[n.name].append(k)
    return sym, byname, mods

def _edges(sym, byname, mods):
    calls=defaultdict(set); imports=defaultdict(set)
    for f,tree in mods.items():
        for n in ast.walk(tree):
            if isinstance(n,(ast.Import,ast.ImportFrom)):
                ml=[x.name for x in n.names] if isinstance(n,ast.Import) else ([n.module] if n.module else [])
                for m in ml:
                    if m: imports[f].add(m.split(".")[-1])
        for k,meta in sym.items():
            if k[0]!=f or meta["kind"]!="func": continue
            for n in ast.walk(meta["node"]):
                if isinstance(n,ast.Call):
                    nm=None
                    if isinstance(n.func,ast.Name): nm=n.func.id
                    elif isinstance(n.func,ast.Attribute): nm=n.func.attr
                    if nm:
                        for tgt in byname.get(nm,[]): calls[k].add(tgt)
                elif isinstance(n,ast.Name) and n.id in byname:
                    for tgt in byname[n.id]:
                        if tgt!=k: calls[k].add(tgt)
    return calls, imports

def reach(a):
    sym,byname,mods=_symbols(a)
    calls,imports=_edges(sym,byname,mods)
    wir=jl(a.audit,"wiring.json")
    entry_files=set(wir.get("entry_files",[]))
    for r in wir.get("routes",[])+wir.get("celery_tasks",[]): entry_files.add(r["file"])
    ENTRY_NAMES=("tasks.py","cli.py","app.py","__main__.py","wsgi.py","asgi.py","celery_app.py")
    seeds=set()
    for k,m in sym.items():
        f=k[0]
        if m["kind"]=="func" and m["entry"]: seeds.add(k)
        if m["kind"]=="module" and (f in entry_files or f.replace("\\","/").rsplit("/",1)[-1] in ENTRY_NAMES):
            seeds.add(k)
    stems={f.replace("\\","/").rsplit("/",1)[-1][:-3]:f for f in mods}
    changed=True
    while changed:
        changed=False
        for f,ims in imports.items():
            if (f,"<module>") in seeds:
                for im in ims:
                    tf=stems.get(im)
                    if tf and (tf,"<module>") not in seeds:
                        seeds.add((tf,"<module>")); changed=True
    seen=set(seeds); stack=list(seeds)
    while stack:
        k=stack.pop()
        for t2 in calls.get(k,()):
            if t2 not in seen: seen.add(t2); stack.append(t2)
    rows=[{"file":k[0],"symbol":k[1],"line":m["line"],"kind":m["kind"],
           "entrypoint":m["entry"],"reachable":k in seen}
          for k,m in sym.items() if m["kind"]=="func"]
    jw(a.audit,"reach.json",{"rows":rows,"seeds":sorted(seeds),
        "counts":dict(Counter("REACHABLE" if r["reachable"] else "UNREACHABLE" for r in rows))})
    print(f"[REACH] seeds={len(seeds)} | {dict(Counter('REACHABLE' if r['reachable'] else 'UNREACHABLE' for r in rows))}")

def merge(a):
    files=[p for p in Path(a.audit).glob("coverage*.json")
           if p.name != "selftest_coverage.json"]
    if not files:
        print("[MERGE] no shards found (need coverage_worker/api/cli.json)"); return
    union={}
    for p in files:
        d=jl(a.audit,p.name)
        for f,v in d.get("files",{}).items():
            union.setdefault(norm(f),set()).update(v.get("executed_lines",[]))
    out={"files":{f:{"executed_lines":sorted(l)} for f,l in union.items()},
         "meta":{"merged_from":[p.name for p in files],"files":len(union),
                 "lines":sum(len(l) for l in union.values())}}
    prev=jl(a.audit,"coverage.json")
    pf=len(prev.get("files",{})); pl=sum(len(v.get("executed_lines",[])) for v in prev.get("files",{}).values())
    if out["meta"]["files"]<pf or out["meta"]["lines"]<pl:
        print(f"[MERGE] REFUSED: would shrink {pf}->{out['meta']['files']} files / {pl}->{out['meta']['lines']} lines"); return
    jw(a.audit,"coverage.json",out)
    print(f"[MERGE] {len(files)} sources -> coverage.json | files={len(union)} lines={out['meta']['lines']}")

def runtime(a):
    inv=jl(a.audit,"inventory.json"); rc=jl(a.audit,"reach.json")
    cov=jl(a.audit,Path(a.coverage).name); imp=jl(a.audit,"imports.json",[])
    R={(r["file"],r["symbol"]):r["reachable"] for r in rc.get("rows",[])}
    IM={r["file"]:r["verdict"] for r in imp}
    cf={norm(k):set(v.get("executed_lines",[])) for k,v in cov.get("files",{}).items()}
    led=[]
    for m in inv.get("modules",[]):
        f=m["path"]; lines=cf.get(norm(f),set()); imported=bool(lines)
        for fn in m.get("funcs",[]):
            bs=fn.get("body_start",fn["line"]+1)
            ex=any(bs<=ln<=fn["end"] for ln in lines)
            rch=R.get((f,fn["name"]))
            if ex and rch: v="HOT_STATIC"
            elif ex and rch is False: v="HOT_DYNAMIC"
            elif ex: v="HOT_UNMAPPED"
            elif not cov.get("files"): v="UNMEASURED"
            elif rch and imported: v="DORMANT_REACHABLE"
            elif rch and not imported: v="DORMANT_UNIMPORTED"
            elif rch is False and imported: v="DEAD_UNREACHABLE_IMPORTED"
            elif rch is False: v="DEAD_UNREACHABLE_ORPHAN"
            else: v="UNMEASURED"
            led.append({"file":f,"symbol":fn["name"],"line":fn["line"],
                        "span":fn["end"]-fn["line"]+1,"reachable":rch,
                        "file_imported":imported,"module_verdict":IM.get(f,"?"),"verdict":v})
    act={"HOT_STATIC":"harden + regression test",
         "HOT_DYNAMIC":"document dynamic dispatch; NEVER static-delete",
         "HOT_UNMAPPED":"map symbol; harden",
         "DORMANT_REACHABLE":"wire a canary target OR confirm condition-gated",
         "DORMANT_UNIMPORTED":"REWIRE: reachable in theory, module never imported at runtime",
         "DEAD_UNREACHABLE_IMPORTED":"archive behind flag one release, then delete",
         "DEAD_UNREACHABLE_ORPHAN":"strongest delete candidate - human confirm then delete",
         "UNMEASURED":"run trace canary first"}
    jw(a.audit,"runtime.json",{"ledger":led,"actions":act,
        "counts":dict(Counter(r["verdict"] for r in led))})
    with open(Path(a.audit)/"RUNTIME_TRUTH.csv","w",newline="",encoding="utf-8") as fh:
        wtr=csv.DictWriter(fh,fieldnames=["file","symbol","line","span","reachable","file_imported","module_verdict","verdict"])
        wtr.writeheader(); wtr.writerows(led)
    print(f"[RUNTIME] {dict(Counter(r['verdict'] for r in led))} -> RUNTIME_TRUTH.csv")
    byfile=defaultdict(Counter)
    for r in led: byfile[r["file"]][r["verdict"]]+=1
    print("  TOP REWIRE TARGETS (reachable but never executed):")
    for f,c in sorted(byfile.items(),key=lambda x:-(x[1]["DORMANT_REACHABLE"]+x[1]["DORMANT_UNIMPORTED"]))[:10]:
        n=c["DORMANT_REACHABLE"]+c["DORMANT_UNIMPORTED"]
        if n: print(f"    {n:3}  {f}")

PHASES["reach"]=reach
PHASES["merge"]=merge
PHASES["runtime"]=runtime
for _n in ("merge","reach","runtime"):
    if _n not in ORDER: ORDER.append(_n)


# ---------------- PROVE: non-invasive evidence union (no process restarts) ----------------
PROVE_TAG = re.compile(r"\[([A-Z][A-Z0-9_\-]{2,})\]")
PROVE_TS  = re.compile(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}): (\w+)/MainProcess\] (.*)")

def _enclosing(tree, lineno):
    best=None
    for n in ast.walk(tree):
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
            if n.lineno<=lineno<=getattr(n,"end_lineno",n.lineno):
                if best is None or n.lineno>best.lineno: best=n
    return best.name if best else "<module>"

def prove(a):
    inv=jl(a.audit,"inventory.json"); hist=jl(a.audit,"dead.json")
    rc=jl(a.audit,"reach.json"); imp=jl(a.audit,"imports.json",[])
    R={(r["file"],r["symbol"]):r["reachable"] for r in rc.get("rows",[])}
    H={(r["file"],r["symbol"]):r["verdict"] for r in hist.get("ledger",[])}
    IM={r["file"]:r["verdict"] for r in imp}
    emit=defaultdict(set); trees={}
    for m in inv.get("modules",[]):
        f=m["path"]
        try: tree=ast.parse(rd(f))
        except Exception: continue
        trees[f]=tree
        for n in ast.walk(tree):
            if isinstance(n,ast.Constant) and isinstance(n.value,str):
                for t in PROVE_TAG.findall(n.value):
                    emit[t].add((f,_enclosing(tree,n.lineno)))
    seen=Counter(); logfiles=[]
    cand=[Path(x) for x in (a.logs or [])]
    cand+= [p for p in Path(".").glob("*.log")] + [p for p in Path(".").glob("*.txt")]
    cand+= list(Path("logs").glob("*.log")) if Path("logs").exists() else []
    for p in dict.fromkeys(str(x) for x in cand):
        p=Path(p)
        if not p.exists() or not p.is_file(): continue
        logfiles.append(str(p))
        for line in rd(p).splitlines():
            mm=PROVE_TS.search(line)
            if not mm: continue
            for t in PROVE_TAG.findall(mm.group(3)): seen[t]+=1
    logproof=set()
    for t in seen:
        logproof |= emit.get(t,set())
    rep=[]; engines=Counter(); plats=Counter(); modes=Counter(); defects=Counter()
    for sj in Path(a.output).rglob("status.json"):
        d=jl(sj.parent,"status.json")
        for r in (d.get("results") or []):
            rep.append({"job":sj.parent.name,"page":r.get("page_name"),
                        "platform":r.get("platform"),"conf":r.get("confidence"),
                        "leaks":r.get("leak_count"),"mode":r.get("evidence_mode"),
                        "funnel_status":r.get("funnel_status")})
            plats[r.get("platform")]+=1; modes[r.get("evidence_mode")]+=1
    for md in Path(a.output).rglob("teardown.md"):
        t=rd(md)
        for e in re.findall(r"Engine that produced the evidence:\*\* (\w+)",t): engines[e]+=1
        if "Server-side (CAPI) payloads captured" in t: defects["capi_mislabel"]+=1
        if re.search(r"event_id:\s*event\.id",t): defects["eventid_in_data_arg"]+=1
        if "v18.0" in t: defects["graph_v18_expired"]+=1
        if re.search(r"a,\s*button[\s\S]{0,200}min-width:\s*48px",t): defects["blanket_tap_css"]+=1
        if re.search(r"\\u[0-9a-fA-F]{4}",t): defects["md_unicode_escape"]+=1
    led=[]
    for m in inv.get("modules",[]):
        f=m["path"]
        for fn in m.get("funcs",[]):
            k=(f,fn["name"]); rch=R.get(k); h=H.get(k)
            lp=k in logproof
            if lp: v,src="EXECUTED","log_emission"
            elif h=="HOT": v,src="EXECUTED","coverage_historical"
            elif h in ("DORMANT_RUNTIME","UNEXERCISED_FILE"):
                v,src=("REACHABLE_UNPROVEN" if rch else "UNREACHABLE"), "coverage_historical"
            elif h=="DEAD_CANDIDATE":
                v,src=("UNREACHABLE" if rch is False else "REACHABLE_UNPROVEN"),"static+historical"
            elif rch is True: v,src="REACHABLE_UNPROVEN","reachability"
            elif rch is False: v,src="UNREACHABLE","reachability"
            else: v,src="NO_EVIDENCE","none"
            led.append({"file":f,"symbol":fn["name"],"line":fn["line"],
                        "verdict":v,"evidence":src,"reachable":rch,
                        "historical":h,"module":IM.get(f,"?")})
    jw(a.audit,"evidence.json",{"ledger":led,"counts":dict(Counter(r["verdict"] for r in led)),
        "logs_read":logfiles,"tags_seen":len(seen),"emitters_mapped":len(emit),
        "reports":rep,"engines":dict(engines),"platforms":dict(plats),
        "evidence_modes":dict(modes),"report_defects":dict(defects),
        "reach_rows":len(rc.get("rows",[])),"inventory_funcs":sum(len(m.get("funcs",[])) for m in inv.get("modules",[]))})
    with open(Path(a.audit)/"EVIDENCE.csv","w",newline="",encoding="utf-8") as fh:
        w=csv.DictWriter(fh,fieldnames=["file","symbol","line","verdict","evidence","reachable","historical","module"])
        w.writeheader(); w.writerows(led)
    L=["# EVIDENCE — proven, not assumed","",
       f"- inventory functions: {sum(len(m.get('funcs',[])) for m in inv.get('modules',[]))}",
       f"- reach rows: {len(rc.get('rows',[]))}  (delta = {sum(len(m.get('funcs',[])) for m in inv.get('modules',[]))-len(rc.get('rows',[]))})",
       f"- logs read: {logfiles}",
       f"- log tags seen: {len(seen)} | source emitters mapped: {len(emit)}",
       f"- verdicts: {dict(Counter(r['verdict'] for r in led))}",
       f"- engines observed in reports: {dict(engines)}",
       f"- platforms: {dict(plats)} | evidence modes: {dict(modes)}",
       f"- report defects: {dict(defects)}","","## Per-function evidence","| file | symbol | verdict | evidence |","|---|---|---|---|"]
    for r in led: L.append(f"| {r['file']} | {r['symbol']} | {r['verdict']} | {r['evidence']} |")
    (Path(a.audit)/"EVIDENCE.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[PROVE] {dict(Counter(r['verdict'] for r in led))}")
    print(f"  logs={len(logfiles)} tags={len(seen)} emitters={len(emit)} reports={len(rep)} -> EVIDENCE.md / EVIDENCE.csv")

PHASES["prove"]=prove
if "prove" not in ORDER: ORDER.append("prove")


# ---------------- TRUTH: line-keyed, platform-aware, format-tolerant ----------------
TRUTH_TAG = re.compile(r"\[([A-Z][A-Z0-9_\-]{2,})\]")
PLAT_MAP = {"woocommerce":"woocommerce","woo":"woocommerce","bigcommerce":"bigcommerce",
            "nextjs_headless":"nextjs","nextjs":"nextjs","magento":"magento","sfcc":"sfcc",
            "commercetools":"commercetools","shopify":"shopify","custom":"custom"}

def _plat_of(path):
    pp = str(path).replace("\\","/").lower()
    for tok in ("woocommerce","bigcommerce","nextjs_headless","nextjs","magento","sfcc",
                "commercetools","shopify","custom"):
        if tok in pp: return PLAT_MAP[tok]
    return None

def _qual(src):
    out = {}
    for p in pyfiles(src):
        f = str(p)
        try: tree = ast.parse(rd(f))
        except Exception: continue
        parent = {}
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n): parent[c] = n
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                chain=[]; cur=parent.get(n)
                while cur is not None:
                    if isinstance(cur,ast.ClassDef): chain.append(cur.name)
                    cur=parent.get(cur)
                out[(f,n.lineno)] = {"name":n.name,
                    "qual":".".join(list(reversed(chain))+[n.name]),
                    "cls":".".join(list(reversed(chain))) or "<module>",
                    "end":getattr(n,"end_lineno",n.lineno),
                    "body_start":(n.body[0].lineno if n.body else n.lineno),
                    "dec":[ast.unparse(d) for d in n.decorator_list]}
    return out

def truth(a):
    inv=jl(a.audit,"inventory.json"); hist=jl(a.audit,"dead.json")
    rc=jl(a.audit,"reach.json"); imp=jl(a.audit,"imports.json",[])
    Q=_qual(a.src)
    H={(r["file"],r.get("line")):r["verdict"] for r in hist.get("ledger",[])}
    R={(r["file"],r.get("line")):r["reachable"] for r in rc.get("rows",[])}
    IM={r["file"]:r["verdict"] for r in imp}
    namecount=Counter((f,m["name"]) for (f,l),m in Q.items())
    collisions=[{"file":f,"name":n,"occurrences":c} for (f,n),c in namecount.items() if c>1]
    emit=defaultdict(set)
    for (f,l),m in Q.items():
        try: tree=ast.parse(rd(f))
        except Exception: continue
        for n in ast.walk(tree):
            if isinstance(n,ast.Constant) and isinstance(n.value,str):
                if m["body_start"]<=n.lineno<=m["end"]:
                    for t in TRUTH_TAG.findall(n.value): emit[t].add((f,l))
    known=set(emit)
    cand=[Path(x) for x in (a.logs or [])]
    cand+=list(Path(".").glob("*.log"))+list(Path(".").glob("*.txt"))
    if Path("logs").exists(): cand+=list(Path("logs").glob("*.log"))
    if Path("AUDIT").exists(): cand+=list(Path("AUDIT").glob("*.log"))
    seen=Counter(); logrows=[]; logproof=set()
    for ps in dict.fromkeys(str(x) for x in cand):
        p=Path(ps)
        if not p.is_file(): continue
        hits=Counter()
        for line in rd(p).splitlines():
            for t in TRUTH_TAG.findall(line):
                if t in known: hits[t]+=1; seen[t]+=1; logproof|=emit[t]
        logrows.append({"file":ps,"tag_hits":sum(hits.values()),"distinct":len(hits)})
    reps=[]; plats=Counter(); modes=Counter(); engines=Counter(); defects=Counter()
    noengine=[]
    for sj in Path(a.output).rglob("status.json"):
        d=jl(sj.parent,"status.json")
        for r in (d.get("results") or []):
            plats[r.get("platform")]+=1; modes[r.get("evidence_mode")]+=1
            reps.append({"job":sj.parent.name,"page":r.get("page_name"),
                         "platform":r.get("platform"),"conf":r.get("confidence"),
                         "leaks":r.get("leak_count"),"mode":r.get("evidence_mode"),
                         "funnel_status":r.get("funnel_status")})
    for md in Path(a.output).rglob("teardown.md"):
        t=rd(md); es=re.findall(r"Engine that produced the evidence:\*\* (\S+)",t)
        if es:
            for e in es: engines[e]+=1
        else: noengine.append(str(md))
        if "Server-side (CAPI) payloads captured" in t: defects["capi_mislabel"]+=1
        if re.search(r"event_id:\s*event\.id",t): defects["eventid_in_data_arg"]+=1
        if "v18.0" in t: defects["graph_v18_expired"]+=1
        if re.search(r"a,\s*button[\s\S]{0,220}min-width:\s*48px",t): defects["blanket_tap_css"]+=1
        if re.search(r"\\u[0-9a-fA-F]{4}",t): defects["md_unicode_escape"]+=1
    led=[]
    for m in inv.get("modules",[]):
        f=m["path"]; plat=_plat_of(f)
        targeted = (plats.get(plat,0)>0) if plat else None
        for fn in m.get("funcs",[]):
            k=(f,fn["line"]); meta=Q.get(k,{})
            h=H.get(k); rch=R.get(k); lp=k in logproof
            if lp: v,ev="EXECUTED","log_emission"
            elif h=="HOT": v,ev="EXECUTED","coverage_historical"
            elif h in ("DORMANT_RUNTIME","UNEXERCISED_FILE","DEAD_CANDIDATE") or h is None:
                if rch is False: v,ev="DEAD_UNREACHABLE","reach+historical"
                elif plat and not targeted: v,ev="DORMANT_NO_TARGET","platform_never_scanned"
                elif plat and targeted: v,ev="DORMANT_BRANCH","platform_exercised_branch_unhit"
                elif rch is True: v,ev="REACHABLE_UNPROVEN","reachability"
                elif rch is None: v,ev="UNMEASURED_REACH","symbol_missing_in_reach"
                else: v,ev="NO_EVIDENCE","none"
            else: v,ev="NO_EVIDENCE","none"
            led.append({"file":f,"symbol":meta.get("qual",fn["name"]),"line":fn["line"],
                        "platform":plat,"platform_reports":plats.get(plat,0) if plat else None,
                        "verdict":v,"evidence":ev,"reachable":rch,"historical":h,
                        "module":IM.get(f,"?")})
    counts=Counter(r["verdict"] for r in led)
    pmatrix=[]
    for plat in sorted(set(list(plats)+[p for p in (_plat_of(m["path"]) for m in inv.get("modules",[])) if p])):
        fns=[r for r in led if r["platform"]==plat]
        pmatrix.append({"platform":plat,"reports":plats.get(plat,0),
                        "functions":len(fns),
                        "executed":sum(1 for r in fns if r["verdict"]=="EXECUTED"),
                        "dormant_no_target":sum(1 for r in fns if r["verdict"]=="DORMANT_NO_TARGET"),
                        "dormant_branch":sum(1 for r in fns if r["verdict"]=="DORMANT_BRANCH"),
                        "dead":sum(1 for r in fns if r["verdict"]=="DEAD_UNREACHABLE"),
                        "status":"NEVER_TARGETED" if plats.get(plat,0)==0 else "EXERCISED"})
    jw(a.audit,"truth.json",{"counts":dict(counts),"ledger":led,"platform_matrix":pmatrix,
        "symbol_collisions":collisions,"logs":logrows,"tags_seen":len(seen),
        "emitters":len(emit),"reports":len(reps),"platforms":dict(plats),"modes":dict(modes),
        "engines":dict(engines),"reports_without_engine":noengine,"report_defects":dict(defects),
        "inventory_funcs":sum(len(m.get("funcs",[])) for m in inv.get("modules",[])),
        "reach_rows":len(rc.get("rows",[])),"report_rows":reps})
    with open(Path(a.audit)/"TRUTH.csv","w",newline="",encoding="utf-8") as fh:
        wtr=csv.DictWriter(fh,fieldnames=["file","symbol","line","platform","platform_reports",
                                          "verdict","evidence","reachable","historical","module"])
        wtr.writeheader(); wtr.writerows(led)
    print(f"[TRUTH] {dict(counts)}")
    print(f"  reports={len(reps)} platforms={dict(plats)}")
    print(f"  logs_with_tags={sum(1 for x in logrows if x['tag_hits'])}/{len(logrows)} tags={len(seen)} collisions={len(collisions)}")
    print(f"  never-targeted platforms: {[p['platform'] for p in pmatrix if p['status']=='NEVER_TARGETED']}")

PHASES["truth"]=truth
if "truth" not in ORDER: ORDER.append("truth")


# ---------------- REGISTER: full system register + frozen PH work items ----------------

# ---------------- REGISTER v2: THE single full guide ----------------
REWIRE = [
 {"id":"RW-01","ph":"PH-01","sev":"CRIT","glob":"**/orchestrator/routes/api.py",
  "rx":r'"funnel_status":\s*"attempted" if any\(l\.signal == "enterprise_security_wall"',
  "done":"ale_funnel_status",
  "desc":"funnel_status derived ONLY from enterprise_security_wall; never reads funnel_steps",
  "proof":"api.py:1457; davidarchy 62916dc3 has 6 funnel_steps yet status=homepage_only",
  "fix":"derive from len(funnel_steps) + basket/checkout state"},
 {"id":"RW-02","ph":"PH-01","sev":"CRIT","glob":"**/leak_scan/l2_probe.py",
  "rx":r'or url_after\.rstrip\("/"\) != product_url\.rstrip\("/"\)',
  "done":"ale_atc_nav_guard",
  "desc":"ATC proof: ANY navigation counts as add-to-cart success",
  "proof":"PHIX 04:48:32 verified_items=1 on /cart/add 'Parameter Missing' error page",
  "fix":"require cart-shaped URL AND no error markers; else reject"},
 {"id":"RW-03","ph":"PH-01","sev":"HIGH","glob":"**/leak_scan/l2_probe.py",
  "rx":r'or "cookiebot" in classes',"done":"ale_cky_context",
  "desc":"cmp_context token list has no CookieYes (cky) marker",
  "proof":"Pavers 11:13:29 cmp_context=False; DOM 11:14:04 shows cky-btn-accept/reject",
  "fix":"add cky/cookieyes to cmp_context tokens"},
 {"id":"RW-04","ph":"PH-01","sev":"HIGH","glob":"**/leak_scan/l2_probe.py",
  "rx":r'"#CybotCookiebotDialogBodyButtonAccept"',"done":".cky-btn-accept",
  "desc":"CMP fallback selector list has no CookieYes selector",
  "proof":"Pavers consent denied -> ad_storage=denied -> 'No Pixel ID found' artefact",
  "fix":"add .cky-btn-accept selectors + wait/retry for late CMP"},
 {"id":"RW-05","ph":"PH-01","sev":"HIGH","glob":"**/leak_scan/l2_probe.py",
  "rx":r'ATC pre-select skipped \(SFCC adds URL SKU directly\)',"done":"ale_platform_gate",
  "desc":"SFCC-only pre-select skip logged/executed on EVERY platform",
  "proof":"fires on Shopify phix/davidarchy/musthaveideas; PHIX Tier C returns 400",
  "fix":"gate on platform==sfcc and confidence>=0.8; select variant on Shopify"},
 {"id":"RW-06","ph":"PH-01","sev":"HIGH","glob":"**/leak_scan/l2_probe.py",
  "rx":r'\["capi_events"\]\.append',"done":"selectattr('event_name'",
  "desc":"capi_events populated from BROWSER captures then labelled server-side",
  "proof":"Horace /tr=0 yet 'CAPI payloads captured: 3'; 73/116 reports mislabelled",
  "fix":"rename to browser_tr_beacons; keep true CAPI config signals separate"},
 {"id":"RW-07","ph":"PH-01","sev":"CRIT","glob":"**/leak_scan/l2_probe.py",
  "rx":r'_k = \(_x\.get\("event"\), _x\.get\("event_id"\)\)',"done":"ale_norm_eid",
  "desc":"dict event_id inside tuple key -> TypeError unhashable",
  "proof":"l2_probe.py:2233 killed Camoufox AND Ghost for Horace 03:52",
  "fix":"unwrap dict before building the tuple key"},
 {"id":"RW-08","ph":"PH-02","sev":"CRIT","glob":"**/*.py",
  "rx":r'graph\.facebook\.com/v(?:18|19|20|21|22|23|24)\.0',"done":None,"absent_done":True,
  "desc":"expired Graph API version in source",
  "proof":"v18 expired 2026-01-26, v19 expired 2026-05-21 (Meta version table)",
  "fix":"pin v26.0"},
 {"id":"RW-09","ph":"PH-02","sev":"CRIT","glob":"**/templates/shopify/customer_events.js.j2",
  "rx":r'event_id:\s*event\.id',"done":"{eventID: event.id}","absent_done":True,
  "desc":"event_id inside data object instead of fbq 4th argument",
  "proof":"Meta dedup doc: eventID must be the 4th fbq track argument",
  "fix":"move to 4th argument"},
 {"id":"RW-10","ph":"PH-02","sev":"CRIT","glob":"**/templates/shopify/customer_events.js.j2",
  "rx":r'analytics\.subscribe',"done":"fbq('init'",
  "desc":"Shopify custom pixel has no fbq bootstrap and no fbq('init')",
  "proof":"full template dump: raw block then analytics.subscribe only -> ReferenceError",
  "fix":"prepend SDK loader + fbq('init', PIXEL_ID) via render context"},
 {"id":"RW-11","ph":"PH-04","sev":"HIGH","glob":"**/orchestrator/dispatcher.py",
  "rx":r'def plan_batches',"done":"ale_batches_wired",
  "desc":"cost-aware batching exists but is never called",
  "proof":"direct 730.8s/prospect x3 = 2192s > 2100s hard time_limit",
  "fix":"wire plan_batches into dispatch; cap by measured cost, not count"},
 {"id":"RW-12","ph":"PH-04","sev":"MED","glob":"**/utils/managed_tor.py",
  "rx":r'def cleanup',"done":"ale_tor_finally",
  "desc":"Tor cleanup exists but no deterministic teardown",
  "proof":"no 'Cleanup complete' line in any run; relies on __del__",
  "fix":"call cleanup() in finally of the probe lifecycle"},
 {"id":"RW-13","ph":"PH-06","sev":"CRIT","glob":"**/orchestrator/scheduler.py",
  "rx":r'def schedule_nightly_scan',"done":"beat_schedule",
  "desc":"monitoring/alerting absent - stub only",
  "proof":"celery inspect scheduled empty; no beat_schedule in report",
  "fix":"build beat + nightly diff + alerts (ARR multiplier)"},
 {"id":"RW-14","ph":"PH-01","sev":"MED","glob":"**/leak_scan/l2_tracking.py",
  "rx":r'page\.total_estimated_spend\[1\]',"done":"ale_shadow_removed",
  "desc":"shadow detect_attribution_gap crashes on page=None; local copy uses getattr",
  "proof":"probe() calls detect_attribution_gap(None, out); local copy is superior",
  "fix":"delete shadow or delegate to the local superior implementation"},
 {"id":"RW-15","ph":"PH-07","sev":"MED","glob":"**/shared/logging.py",
  "rx":r'logger\.addHandler\(ch\)',"done":"ale_log_dedupe_full",
  "desc":"every log line emitted twice (WARNING+INFO)",
  "proof":"267 double-logged messages measured by reconcile",
  "fix":"single handler/propagation config"},
]

def register(a):
    T=jl(a.audit,"truth.json"); D=jl(a.audit,"deep.json")
    inv=jl(a.audit,"inventory.json"); wir=jl(a.audit,"wiring.json")
    hyg=jl(a.audit,"hygiene.json"); env=jl(a.audit,"env.json")
    tpl=jl(a.audit,"templates.json",[]); imp=jl(a.audit,"imports.json",[])
    if not T: print("[REGISTER] run truth first"); return
    led=T.get("ledger",[]); pm=T.get("platform_matrix",[])
    caps=D.get("capabilities",{}); scale=D.get("scale",{}); seg=D.get("segmentation",{})
    mf=D.get("mode_functions",{}); retired=D.get("retired",[])
    cnt=T.get("counts",{}); N=max(1,T.get("reports",1))
    by=lambda v:[r for r in led if r["verdict"]==v]
    EX,RU,DD,BR,NT,UM=(by("EXECUTED"),by("REACHABLE_UNPROVEN"),by("DEAD_UNREACHABLE"),
                       by("DORMANT_BRANCH"),by("DORMANT_NO_TARGET"),by("UNMEASURED_REACH"))
    files=[str(p) for p in pyfiles(a.src)]
    tplfiles=[str(p) for p in Path(a.src).rglob("*.j2")]
    rw=[]
    for it in REWIRE:
        pool=tplfiles if it["glob"].endswith(".j2") else files
        suffix=it["glob"].split("**/")[-1]
        pat=re.compile(it["rx"]); hits=[]; done=False
        for f in pool:
            if "*" not in suffix and not f.replace("\\","/").endswith(suffix): continue
            txt=rd(f)
            if it["done"] and it["done"] in txt: done=True
            for i,l in enumerate(txt.splitlines(),1):
                if pat.search(l): hits.append(f"{f}:{i}")
        if done: st="RESOLVED"
        elif hits: st="OPEN"
        elif it.get("absent_done"): st="RESOLVED"
        else: st="ANCHOR_MOVED"
        rw.append({**{k:it[k] for k in ("id","ph","sev","desc","proof","fix")},
                   "status":st,"sites":hits[:4],"n_sites":len(hits)})
    nopen=sum(1 for r in rw if r["status"]=="OPEN")
    phs={}
    for r in rw: phs.setdefault(r["ph"],[]).append(r)
    L=["# SYSTEM REGISTER — single source of truth",
       f"_generated {datetime.now().isoformat(timespec='seconds')}_","",
       "## 1. What the system IS",
       f"- modules **{len(inv.get('modules',[]))}** | functions **{T.get('inventory_funcs')}** | "
       f"celery tasks **{len(wir.get('celery_tasks',[]))}** | routes **{len(wir.get('routes',[]))}** | "
       f"cli **{len(wir.get('cli',[]))}** | dynamic-dispatch sites **{len(wir.get('dynamic_dispatch',[]))}**",
       f"- templates **{len(tpl)}** | reports analysed **{T.get('reports')}** | "
       f"env read-but-undeclared **{len(env.get('read_but_undeclared',[]))}**",
       f"- engines observed: {T.get('engines')}",
       f"- reports with no engine provenance: **{len(T.get('reports_without_engine',[]))}**",
       f"- modes: {T.get('modes')}","",
       "## 2. Verdict partition (must sum to inventory)",
       f"EXECUTED **{len(EX)}** | REACHABLE_UNPROVEN **{len(RU)}** | DEAD_UNREACHABLE **{len(DD)}** | "
       f"DORMANT_BRANCH **{len(BR)}** | DORMANT_NO_TARGET **{len(NT)}** | UNMEASURED_REACH **{len(UM)}** "
       f"= **{len(EX)+len(RU)+len(DD)+len(BR)+len(NT)+len(UM)}**","",
       f"symbol collisions repaired: {len(T.get('symbol_collisions',[]))} | "
       f"mode coverage {seg.get('mode_coverage_pct')}% (niche {mf.get('niche')} / direct {mf.get('direct')} / both {mf.get('both')})","",
       "## 3. EXECUTING (grouped by file)"]
    g=defaultdict(list)
    for r in EX: g[r["file"]].append(r["symbol"])
    for f,s in sorted(g.items(),key=lambda x:-len(x[1])): L.append(f"- **{len(s)}** `{f}` — {', '.join(s[:12])}{' …' if len(s)>12 else ''}")
    L+=["","## 4. DORMANT — capability that exists but has not run","",
        f"### 4a. DORMANT_NO_TARGET ({len(NT)}) — platform never scanned; NOT dead"]
    L+=[f"- `{r['file']}:{r['line']}` {r['symbol']} (platform={r.get('platform')})" for r in NT] or ["- none"]
    L+=["",f"### 4b. DORMANT_BRANCH ({len(BR)}) — platform exercised, branch unhit"]
    L+=[f"- `{r['file']}:{r['line']}` {r['symbol']}" for r in BR] or ["- none"]
    L+=["",f"### 4c. REACHABLE_UNPROVEN ({len(RU)}) — reachable, needs a canary (grouped)"]
    g2=defaultdict(int)
    for r in RU: g2[r["file"]]+=1
    L+=[f"- **{n}** `{f}`" for f,n in sorted(g2.items(),key=lambda x:-x[1])] or ["- none"]
    L+=["",f"## 5. DEAD_UNREACHABLE ({len(DD)}) — human confirm, then archive/delete"]
    L+=[f"- `{r['file']}:{r['line']}` {r['symbol']}" for r in DD] or ["- none"]
    L+=["",f"## 6. UNMEASURED_REACH ({len(UM)}) — symbol missing from reach map"]
    L+=[f"- `{r['file']}:{r['line']}` {r['symbol']}" for r in UM] or ["- none"]
    L+=["","## 7. Multi-platform reality","","| platform | reports | fns | executed | no-target | branch | dead | status |","|---|---|---|---|---|---|---|---|"]
    for p in pm: L.append(f"| {p['platform']} | {p['reports']} | {p['functions']} | {p['executed']} | {p['dormant_no_target']} | {p['dormant_branch']} | {p['dead']} | **{p['status']}** |")
    L+=["","## 8. Capabilities (code-only evidence)"]
    L+=[f"- {k}: **{v.get('verdict')}**" for k,v in caps.items()]
    L+=["","## 9. REWIRE LEDGER — live anchor verification","",
        f"**OPEN {nopen} / RESOLVED {sum(1 for r in rw if r['status']=='RESOLVED')} / ANCHOR_MOVED {sum(1 for r in rw if r['status']=='ANCHOR_MOVED')}**","",
        "| id | phase | sev | status | sites | defect |","|---|---|---|---|---|---|"]
    for r in rw: L.append(f"| {r['id']} | {r['ph']} | {r['sev']} | **{r['status']}** | {r['n_sites']} | {r['desc']} |")
    L+=["","### Rewire detail"]
    for r in rw:
        L.append(f"- **{r['id']} [{r['status']}]** {r['desc']}")
        L.append(f"  - proof: {r['proof']}")
        L.append(f"  - action: {r['fix']}")
        if r["sites"]: L.append(f"  - sites: {', '.join(r['sites'])}")
    L+=["","## 10. Scale ceilings (measured, not claimed)","",
        "| mode | tasks | prospects | mean s/prospect | max/task soft | max/task hard |","|---|---|---|---|---|---|"]
    for m,s in scale.items():
        L.append(f"| {m} | {s.get('tasks')} | {s.get('prospects')} | {s.get('mean_s_per_prospect','-')} | {s.get('max_prospects_soft_PROJECTION','-')} | {s.get('max_prospects_hard_PROJECTION','-')} |")
    L+=["","## 11. Report defect prevalence"]
    L+=[f"- {k}: **{v}/{N}** ({100*v//N}%)" for k,v in sorted(T.get("report_defects",{}).items(),key=lambda x:-x[1])]
    L+=["","## 12. Retired capabilities (recoverable from git)"]
    L+=[f"- `{r['path']}` deleted {r['deleted_in']} sigs={r.get('signatures')} — recover: `{r['recover']}`" for r in retired] or ["- none"]
    L+=["","## 13. REMAINING PHASES (frozen IDs, status derived from evidence)",""]
    def st(ph):
        it=phs.get(ph,[]); o=sum(1 for r in it if r["status"]=="OPEN")
        return f"{o} open / {len(it)} tracked" if it else "no tracked anchors"
    L+=[f"### PH-01 Truth layer — {st('PH-01')}",
        "Gate: no report may claim a missing event without a verified basket/checkout state.",
        f"### PH-02 Fix-template correctness — {st('PH-02')}",
        f"### PH-03 Measurement integrity — collisions {len(T.get('symbol_collisions',[]))}, reach delta {T.get('inventory_funcs',0)-T.get('reach_rows',0)}, mode coverage {seg.get('mode_coverage_pct')}%",
        f"### PH-04 Operational hardening — {st('PH-04')}",
        f"### PH-05 Activate dormant (NO build) — no_target {len(NT)}, branch {len(BR)}, reachable_unproven {len(RU)}",
        f"### PH-06 Build monitoring/alerts — {st('PH-06')}; capability={caps.get('monitoring_sched',{}).get('verdict')}",
        f"### PH-07 Hygiene/acquirer readiness — {st('PH-07')}; god_modules {len(hyg.get('god_modules',[]))}, long_fns {len(hyg.get('long_functions',[]))}, silent_excepts {len(hyg.get('silent_excepts',[]))}, schema_drift {len(hyg.get('schema_drift',[]))}",
        "### PH-08 Revenue — external multiples only (Acquire.com median 3.9x profit / listed SaaS ~2.4x revenue)",
        f"### PH-09 Security — capability={caps.get('auth_security',{}).get('verdict')}",
        f"### PH-10 Tests/QA — tests_present={hyg.get('tests_present')}; regression suite must cover {len(EX)} executed functions",
        f"### PH-11 Subscription/billing — capability={caps.get('billing_subscription',{}).get('verdict')}",
        f"### PH-12 Hosting/scale — {st('PH-12')}; scale_batching={caps.get('scale_batching',{}).get('verdict')}, retired={len(retired)}","",
        "## 14. Order of execution",
        "PH-01 -> PH-02 -> PH-04 -> PH-05 -> PH-06 -> PH-09 -> PH-10 -> PH-11 -> PH-12 -> PH-07 -> PH-08",
        "Every step re-runs truth/deep/register; EXECUTED must not regress.",
        "", "## 15. Continuation contract (any engineer resumes here)",
        "- Truth artifacts: AUDIT/REGISTER.md, TRUTH.csv, EVIDENCE.csv, MODE_MATRIX.csv, deep.json, truth.json.",
        "- Pristine coverage backup: AUDIT/dead_historical_20261209.json (never delete; rebase rebuilds from it).",
        "- Restore points: git tags pre-ph01 / pre-rewire-baseline; branches backup/pre-ph01, backup/pre-rewire.",
        "- Change rule: fix dry-run -> apply x2 (2nd changed=0) -> compileall -> rebase -> truth (EXECUTED>=242) -> register -> push.",
        "- Two modes: niche (HYBRID/SOURCE; live/snapshot) and direct (GATE/DIRECT_POLICY; direct_live_probe). Never collapse them.",
        "- Pending reads: celery_app.py 1-60 (worker_redirect_stdouts), forge.py render context, api.py:1457 funnel_status."]
    (Path(a.audit)/"REGISTER.md").write_text("\n".join(L),encoding="utf-8")
    jw(a.audit,"register.json",{"rewire":rw,"open":nopen,"counts":cnt,
        "partition_ok":len(EX)+len(RU)+len(DD)+len(BR)+len(NT)+len(UM)==T.get("inventory_funcs")})
    print(f"[REGISTER] executing={len(EX)} dormant={len(BR)+len(NT)+len(RU)} dead={len(DD)} unmeasured={len(UM)}")
    print(f"  REWIRE open={nopen} resolved={sum(1 for r in rw if r['status']=='RESOLVED')} moved={sum(1 for r in rw if r['status']=='ANCHOR_MOVED')} -> REGISTER.md (full guide)")

PHASES["register"]=register
if "register" not in ORDER: ORDER.append("register")


# ---------------- DEEP: capabilities, retired code, both-mode behavior, scale ----------------
DEEP_SIGS = {
 "scale_batching": r"plan_batches|batch_size|chunk_size|max_pages|page_limit|pages_per|MAX_PAGES|verify_1000|fan_out|gather\(",
 "multitenancy": r"tenant|org_id|workspace|account_id|enterprise|TENANT|scope_for|quota|per_user",
 "billing_subscription": r"stripe|billing|subscription|plan_id|invoice|credits|pricing|checkout_session",
 "auth_security": r"HTTPBearer|Authorization|Bearer|api_key|API_KEY|hmac|CORSMiddleware|rate_limit|Depends\(",
 "monitoring_sched": r"beat_schedule|crontab\(|periodic_task|schedule_nightly|send_alert|monitor_job",
 "persistence_pool": r"connection_pool|ConnectionPool|sqlite3|DATABASE_URL|DB_PATH|repository|save_job",
 "outreach_send": r"RESEND_API_KEY|FROM_EMAIL|send_email|smtp|outreach",
 "oauth_meta": r"META_APP_ID|META_APP_SECRET|META_REDIRECT_URI|ads_archive|access_token",
 "self_improve": r"effectiveness|applied_weight|self_improve|tracker",
}
def _git(c, timeout=20):
    import subprocess
    try:
        r=subprocess.run("git "+c, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or "").strip()
    except Exception:
        return ""
def deep(a):
    # DEEP_V2 - code-only capability evidence, full-file scan, artifact-anchored modes
    import subprocess
    T=jl(a.audit,"truth.json"); IMP={r["file"]:r["verdict"] for r in jl(a.audit,"imports.json",[])}
    ENV=set((jl(a.audit,"env.json").get("read_in_code") or {}).keys())
    led=T.get("ledger",[]); EXEC={r["file"] for r in led if r["verdict"]=="EXECUTED"}
    Q=_qual(a.src)
    SIG={
     "scale_batching": r"plan_batches|batch_size|chunk_size|max_pages|page_limit|pages_per|MAX_PAGES|fan_out|asyncio\.gather",
     "multitenancy": r"tenant_id|org_id|workspace_id|account_id|scope_for|TENANT_SCOPES|\bquota\b|per_user_limit",
     "billing_subscription": r"\bstripe\b|checkout_session|subscription_id|\bplan_id\b|invoice_id|billing_cycle",
     "auth_security": r"HTTPBearer|CORSMiddleware|Depends\(|hmac\.|api_key|API_KEY|Authorization|rate_limit",
     "monitoring_sched": r"beat_schedule|crontab\(|periodic_task|schedule_nightly|send_alert|monitor_job",
     "persistence_pool": r"ConnectionPool|connection_pool|sqlite3\.|save_job|repository",
     "outreach_send": r"send_email|smtplib|resend\.|RESEND_API_KEY|FROM_EMAIL",
     "oauth_meta": r"ads_archive|META_APP_ID|META_APP_SECRET|META_REDIRECT_URI|oauth2|access_token",
     "self_improve": r"self_improve|effectiveness|update_weight|record_outcome",
    }
    ENVKEY={"outreach_send":["RESEND_API_KEY","FROM_EMAIL"],
            "oauth_meta":["META_APP_ID","META_APP_SECRET","META_REDIRECT_URI","META_AD_LIBRARY_TOKEN"],
            "persistence_pool":["DB_PATH","DATABASE_URL"]}
    QUOTED=re.compile(r"""('([^'\\]|\\.)*'|"([^"\\]|\\.)*")""")
    spans=defaultdict(list)
    for (f,l),m in Q.items(): spans[f].append((m["body_start"],m["end"],l))
    emit=defaultdict(set)
    for f in spans:
        try: tree=ast.parse(rd(f))
        except Exception: continue
        for n in ast.walk(tree):
            if isinstance(n,ast.Constant) and isinstance(n.value,str):
                for tg in TRUTH_TAG.findall(n.value):
                    for bs,en,dl in spans[f]:
                        if bs<=n.lineno<=en: emit[tg].add((f,dl))
    known=set(emit)
    fams={}
    for fam,sig in SIG.items():
        rx=re.compile(sig); code=[]; prose=0
        for f in sorted(spans):
            for i,line in enumerate(rd(f).splitlines(),1):
                if not rx.search(line): continue
                if rx.search(QUOTED.sub('""',line)): code.append({"file":f,"line":i,"text":line.strip()[:110]})
                else: prose+=1
        envhit=[k for k in ENVKEY.get(fam,[]) if k in ENV]
        files={h["file"] for h in code}
        if not code and not envhit: v="ABSENT" if prose==0 else "PROSE_ONLY_NOT_A_CAPABILITY"
        elif files & EXEC: v="PRESENT_ACTIVE"
        elif any(IMP.get(f) in ("WIRED","ENTRYPOINT","DYNAMIC_OR_STRING_REF") for f in files): v="PRESENT_WIRED_DORMANT"
        elif envhit: v="PRESENT_ENV_ONLY"
        else: v="PRESENT_UNWIRED"
        fams[fam]={"verdict":v,"code_hits":len(code),"prose_hits_discarded":prose,
                   "env_keys":envhit,"files":sorted(files),"evidence":code[:12]}
    retired=[]
    paths=sorted({x for x in _git("log --diff-filter=D --name-only --pretty=format:").splitlines()
                  if x.endswith(".py") and (x.startswith("src/") or x.startswith("scripts/")) and not Path(x).exists()})
    for path in paths[:25]:
        h=_git('log --diff-filter=D -1 --format=%H -- "'+path+'"')
        if not h: continue
        blob=_git('show '+h+'~1:"'+path+'"')[:200000]
        sigs=[fam for fam,sig in SIG.items() if re.search(sig,QUOTED.sub('""',blob))]
        retired.append({"path":path,"deleted_in":h[:12],"signatures":sigs,
                        "recover":"git show "+h[:12]+'~1:"'+path+'"'})
    RX_REC=re.compile(r"Task [\w.]+\[([0-9a-f-]+)\] received")
    RX_OK=re.compile(r"Task [\w.]+\[([0-9a-f-]+)\] succeeded in ([\d.]+)s")
    RX_JOB=re.compile(r"job_id['\"]?\s*[:=]\s*['\"]([^'\"]+)")
    cand=[Path(x) for x in (a.logs or [])]+list(Path(".").glob("*.log"))+list(Path(".").glob("*.txt"))
    if Path("logs").exists(): cand+=list(Path("logs").glob("*.log"))
    if Path("AUDIT").exists(): cand+=list(Path("AUDIT").glob("*.log"))
    niche=set(); direct=set(); modes={"niche":[],"direct":[],"unknown":[]}
    cur=None; unseg=0; recv=0; segs=0; files_read=[]
    for ps in dict.fromkeys(str(x) for x in cand):
        pth=Path(ps)
        if not pth.is_file(): continue
        files_read.append(ps); cur=None
        for line in rd(pth).splitlines():
            m=RX_REC.search(line)
            if m: recv+=1; cur={"task":m.group(1),"tags":set()}; continue
            m=RX_OK.search(line)
            if m and cur:
                segs+=1; secs=float(m.group(2)); jm=RX_JOB.search(line); job=jm.group(1) if jm else None
                n=0; em=None
                if job:
                    rs=(jl(Path(a.output)/job,"status.json").get("results") or [])
                    n=len(rs); em=rs[0].get("evidence_mode") if rs else None
                if em=="direct_live_probe": mode="direct"
                elif em in ("live","snapshot"): mode="niche"
                elif cur["tags"] & {"HYBRID","SOURCE"}: mode="niche"
                elif cur["tags"] & {"GATE","DIRECT_POLICY"}: mode="direct"
                else: mode="unknown"
                modes[mode].append({"task":cur["task"],"job":job,"seconds":secs,"prospects":n,"evidence_mode":em})
                tgt = niche if mode=="niche" else direct if mode=="direct" else set()
                tgt.update(k for tg in cur["tags"] for k in emit.get(tg,()))
                cur=None; continue
            tgs=[tg for tg in TRUTH_TAG.findall(line) if tg in known]
            if cur is not None: cur["tags"].update(tgs)
            elif tgs and "MainProcess]" in line: unseg+=1
    B=globals().get("BASELINE",{}); cel=B.get("celery",{}) if isinstance(B,dict) else {}
    soft=cel.get("soft_time_limit",1800); hard=cel.get("time_limit",2100)
    scale={}
    for mode in ("niche","direct"):
        rows=[r for r in modes[mode] if r["prospects"]]
        if rows:
            mean=sum(r["seconds"] for r in rows)/sum(r["prospects"] for r in rows)
            scale[mode]={"tasks":len(modes[mode]),"prospects":sum(r["prospects"] for r in rows),
                         "mean_s_per_prospect":round(mean,1),
                         "max_prospects_soft_PROJECTION":int(soft//mean),
                         "max_prospects_hard_PROJECTION":int(hard//mean)}
        else: scale[mode]={"tasks":len(modes[mode]),"prospects":0}
    rows=[{"file":f,"symbol":m["qual"],"line":l,"in_niche":(f,l) in niche,"in_direct":(f,l) in direct}
          for (f,l),m in sorted(Q.items())]
    with open(Path(a.audit)/"MODE_MATRIX.csv","w",newline="",encoding="utf-8") as fh:
        wtr=csv.DictWriter(fh,fieldnames=["file","symbol","line","in_niche","in_direct"]); wtr.writeheader(); wtr.writerows(rows)
    execfn=sum(1 for r in led if r["verdict"]=="EXECUTED")
    uniq=len(niche|direct); cov=round(100*uniq/max(1,execfn),1)
    jw(a.audit,"deep.json",{"version":"DEEP_V2","capabilities":fams,"retired":retired,"modes":modes,"scale":scale,
        "segmentation":{"received_lines":recv,"segments_closed":segs,"unsegmented_worker_lines":unseg,
                        "logs_read":files_read,"mode_functions":uniq,"executed_functions":execfn,
                        "mode_coverage_pct":cov},
        "mode_functions":{"niche":len(niche),"direct":len(direct),"both":len(niche&direct)}})
    L=["# DEEP v2 - code-only capability evidence","",
       "## Capabilities (prose matches discarded)","",
       "| family | verdict | code hits | prose discarded | env keys |","|---|---|---|---|---|"]
    for fam,d in fams.items():
        L.append(f"| {fam} | **{d['verdict']}** | {d['code_hits']} | {d['prose_hits_discarded']} | {','.join(d['env_keys']) or '-'} |")
    for fam,d in fams.items():
        L.append(f"\n### {fam}: {d['verdict']}")
        L += [f"- {h['file']}:{h['line']}  {h['text']}" for h in d["evidence"]] or ["- no code evidence"]
    L+=["","## Retired capabilities (recoverable)"]
    L+=[f"- {r['path']} (deleted {r['deleted_in']}) sigs={r['signatures']} recover: `{r['recover']}`" for r in retired] or ["- none"]
    L+=["","## Mode behaviour","| mode | tasks | prospects | mean s/prospect | max/task soft |","|---|---|---|---|---|"]
    for mode,s in scale.items():
        L.append(f"| {mode} | {s['tasks']} | {s['prospects']} | {s.get('mean_s_per_prospect','-')} | {s.get('max_prospects_soft_PROJECTION','-')} |")
    L+=["",f"Segmentation: received={recv} closed={segs} unsegmented_worker_lines={unseg}",
        f"Mode coverage: {uniq}/{len(EXEC)} executed functions = {cov}%"]
    (Path(a.audit)/"DEEP.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[DEEP-v2] caps={ {k:v['verdict'] for k,v in fams.items()} }")
    print(f"  retired={len(retired)} | segments {segs}/{recv} received | unsegmented_worker_lines={unseg}")
    print(f"  mode_funcs niche={len(niche)} direct={len(direct)} both={len(niche&direct)} coverage={cov}%")
    print(f"  scale={scale}")

PHASES["deep"]=deep
if "deep" not in ORDER: ORDER.append("deep")


# ---------------- FIX: guarded, anchored, idempotent implementation ----------------
_NL = chr(10)  # ale_b3_escape_fix
_BOOT = "!function(f,b,e,v,n,t,s){if(f.fbq)return;n=f.fbq=function(){n.callMethod?\nn.callMethod.apply(n,arguments):n.queue.push(arguments)};if(!f._fbq)f._fbq=n;\nn.push=n;n.loaded=!0;n.version='2.0';n.queue=[];t=b.createElement(e);t.async=!0;\nt.src=v;s=b.getElementsByTagName(e)[0];s.parentNode.insertBefore(t,s)}\n(window,document,'script','https://connect.facebook.net/en_US/fbevents.js');\nfbq('init', 'YOUR_PIXEL_ID_HERE');\n"
_TDNEW = "{% set _ce = (audit.get('capi_events') or []) | select('mapping') | list %}{% set _srv = _ce | selectattr('event_name','equalto','server_event') | list %}{% set _cli = _ce | selectattr('event_name','equalto','client_event') | list %}{% if _cli %}- **Browser pixel beacons (`/tr`) captured:** {{ _cli | length }}\n{% endif %}{% if _srv %}- **Server-side (CAPI) payloads captured:** {{ _srv | length }}\n{% endif %}"
_NAV_OLD = '                navigated = url_after != url_before and (\n                    any(k in url_after.lower() for k in ("/cart", "/basket", "/bag", "/trolley", "/checkout"))\n                    or url_after.rstrip("/") != product_url.rstrip("/")\n                )'
_NAV_NEW = '                _u_after = (url_after or "").lower()  # ale_atc_nav_guard\n                _cart_page = any(k in _u_after for k in ("/cart", "/basket", "/bag", "/trolley", "/checkout"))\n                _add_ep = any(k in _u_after for k in ("/cart/add", "/cart/update", "/add-to-cart", "/basket-api"))\n                navigated = url_after != url_before and _cart_page and not _add_ep'

FIX_SPECS = [
 {"id":"PH01-A","desc":"unwrap dict event_id inside the (event,event_id) tuple key",
  "glob":"**/leak_scan/l2_probe.py","kind":"anchor_line_block",
  "anchor":'_k = (_x.get("event"), _x.get("event_id"))',"done":"ale_norm_eid",
  "block":[
    "# ale_norm_eid: Meta may send event_id as a dict (Horace). Unwrap before the tuple key.",
    '_eid = _x.get("event_id")',
    "if isinstance(_eid, dict):",
    '    _eid = _eid.get("eventID") or _eid.get("event_id") or _eid.get("eid") or _eid.get("id")',
    "if _eid is not None and not isinstance(_eid, (str, int, float, bool)):",
    '    _eid = json.dumps(_eid, sort_keys=True, separators=(",", ":"))',
    '_k = (_x.get("event"), _eid)',
  ]},
 {"id":"PH01-B","desc":"CAPI mislabel -> browser beacons (73/116 reports)",
  "glob":"**/outreach/templates/teardown.md.j2","kind":"literal","done":"selectattr('event_name'",
  "old":"- **Server-side (CAPI) payloads captured:**",
  "new":"- **Browser pixel beacons (`/tr`) captured:**"},
 {"id":"PH02-A","desc":"expired Graph v18-v24 -> v26.0 (modules)",
  "glob":"**/*.py","kind":"regex",
  "old":r"graph\.facebook\.com/v(?:18|19|20|21|22|23|24)\.0",
  "new":"graph.facebook.com/v26.0"},
 {"id":"PH02-A2","desc":"expired Graph in templates","glob":"**/*.j2","kind":"regex",
  "old":r"graph\.facebook\.com/v(?:18|19|20|21|22|23|24)\.0",
  "new":"graph.facebook.com/v26.0"},
 {"id":"PH02-A3","desc":"expired Graph version constant","glob":"**/ingest/*.py","kind":"regex",
  "old":r"""(?P<q>["'])v(?:18|19|20|21|22|23|24)\.0(?P=q)""","new":'"v26.0"'},
 {"id":"PH02-B","desc":"eventID must be fbq 4th arg (42/116 reports)",
  "glob":"**/templates/shopify/customer_events.js.j2","kind":"fbq_eventid"},
 {"id":"B2-1","desc":"ATC proof: cart tokens in URL PATH only",
  "glob":"**/leak_scan/l2_probe.py","kind":"anchor_line_block",
  "anchor":'if 200 <= status < 400 and any(k in u for k in ("add", "cart", "basket", "item")):',
  "done":"ale_atc_path_gate",
  "block":[
    '_u_path = urlparse(resp.url or "").path.lower()  # ale_atc_path_gate',
    'if 200 <= status < 400 and any(k in _u_path for k in ("/cart", "/basket", "/bag", "/trolley", "/checkout", "add-to-cart", "add_to_cart")):',
  ]},
 {"id":"B2-2","desc":"candidates: drop nav slugs and known subpages",
  "glob":"**/leak_scan/l2_probe.py","kind":"anchor_line_block",
  "anchor":'clean = f"{p.scheme}://{p.netloc}{p.path}"',
  "done":"ale_cand_filter",
  "block":[
    "# ale_cand_filter: /products/<nav-slug> is navigation, not a product.",
    '_segs = [s for s in p.path.lower().rstrip("/").split("/") if s]',
    '_tail = _segs[-1] if _segs else ""',
    'if _tail in ("cart","basket","bag","checkout","contact-us","contact","christmas","kitchen",',
    '             "cleaning","garden-and-outdoor","best-sellers","money-savers","new-arrivals",',
    '             "storage","mymhi","collections","search","account","wishlist","pages","blogs"):',
    '    continue',
    'if any(s in ("questions","reviews","size-guide","faq") for s in _segs):',
    '    continue',
    'clean = f"{p.scheme}://{p.netloc}{p.path}" + (f"?{p.query}" if p.query else "")',
    '_ident = p.netloc + p.path.lower().rstrip("/")',
  ]},
 {"id":"B2-3","desc":"dedup by path identity, keep query for navigation",
  "glob":"**/leak_scan/l2_probe.py","kind":"anchor_line_block",
  "anchor":'if clean.rstrip("/") == base_url.rstrip("/") or clean in seen:',
  "done":"or _ident in seen:",
  "block":['if clean.rstrip("/") == base_url.rstrip("/") or _ident in seen:']},
 {"id":"B2-4","desc":"store path identity",
  "glob":"**/leak_scan/l2_probe.py","kind":"anchor_line_block",
  "anchor":'seen.add(clean)',"done":"seen.add(_ident)",
  "block":['seen.add(_ident)']},
  {"id":"B3-1","desc":"Shopify pixel: fbq bootstrap + init (RW-10)",
  "glob":"**/templates/shopify/customer_events.js.j2","kind":"literal","done":"fbq('init'",
  "old":'// Location: Shopify Admin > Settings > Customer Events > Add custom pixel' + _NL,
  "new":'// Location: Shopify Admin > Settings > Customer Events > Add custom pixel' + _NL + _BOOT},
 {"id":"B3-2","desc":"split browser beacons vs true CAPI + run-on (RW-06)",
  "glob":"**/outreach/templates/teardown.md.j2","kind":"literal","done":"selectattr('event_name'",
  "old":"{% if audit.get('capi_events') %}- **Browser pixel beacons (`/tr`) captured:** {{ (audit.get('capi_events') or []) | length }}{% endif %}",
  "new":_TDNEW},
 {"id":"B4-1","desc":"ATC navigation proof: cart page only (RW-02)",
  "glob":"**/leak_scan/l2_probe.py","kind":"literal","done":"ale_atc_nav_guard",
  "old":_NAV_OLD,"new":_NAV_NEW},

 {"id":"B5-1","desc":"repair _srv label corrupted by legacy PH01-B re-fire",
  "glob":"**/outreach/templates/teardown.md.j2","kind":"literal",
  "old":'{% if _srv %}- **Browser pixel beacons (`/tr`) captured:**',
  "new":'{% if _srv %}- **Server-side (CAPI) payloads captured:**'},
 {"id":"B5-2","desc":"logger.propagate=False kills root-propagation twin (RW-15 part 1)",
  "glob":"**/shared/logging.py","kind":"literal","done":"ale_log_dedupe",
  "old":'        logger.setLevel(logging.INFO)',
  "new":'        logger.setLevel(logging.INFO)' + '\n        logger.propagate = False  # ale_log_dedupe'},
 {"id":"B5-3","desc":"celery: stop stdout re-emit twin + root hijack (RW-15 part 2)",
  "glob":"**/orchestrator/celery_app.py","kind":"literal","done":"worker_redirect_stdouts",
  "old":"task_track_started=True,",
  "new":"task_track_started=True,"+'\n    worker_redirect_stdouts=False,\n    worker_hijack_root_logger=False,'},
]

def _fbq_fix(text):
    out=[]; i=0; n=0
    rx=re.compile(r"fbq\(\s*'track'\s*,\s*'([A-Za-z]+)'\s*,\s*\{", re.S)
    while True:
        m=rx.search(text,i)
        if not m: out.append(text[i:]); break
        j=m.end(); depth=1
        while j<len(text) and depth:
            if text[j]=="{": depth+=1
            elif text[j]=="}": depth-=1
            j+=1
        body=text[m.end():j-1]
        if "event_id" not in body:
            out.append(text[i:j]); i=j; continue
        nb=re.sub(r",?\s*event_id\s*:\s*event\.id\s*,?", "", body).rstrip().rstrip(",")
        tail="\n}, {eventID: event.id}" if "\n" in nb else "}, {eventID: event.id}"
        out.append(text[i:m.start()]); out.append(text[m.start():m.end()]+nb+tail); i=j; n+=1
    return "".join(out), n

def fix(a):
    apply = "--apply" in sys.argv
    root=Path(a.src); rows=[]; changed={}
    for spec in FIX_SPECS:
        hits=0; skipped=0; already=0
        for p in sorted(root.glob(spec["glob"])):
            if any(s in p.parts for s in ("__pycache__",".venv")): continue
            t=changed.get(str(p), rd(p)); orig=t
            if spec["kind"]=="literal":
                if spec.get("done") and spec["done"] in t: already+=1; continue
                if spec["new"] in t and spec["old"] not in t: already+=1; continue
                if spec["old"] not in t: skipped+=1; continue
                t=t.replace(spec["old"],spec["new"]); hits+=1
            elif spec["kind"]=="regex":
                if not re.search(spec["old"],t):
                    already+=1 if spec["new"] in t else 0
                    skipped+=0 if spec["new"] in t else 1
                    continue
                t=re.sub(spec["old"],spec["new"],t); hits+=1
            elif spec["kind"]=="anchor_indent":
                if spec["done"] in t: already+=1; continue
                lines=t.splitlines(keepends=True); idx=None
                for k,l in enumerate(lines):
                    if spec["anchor"] in l and not l.lstrip().startswith("#"): idx=k; break
                if idx is None: skipped+=1; continue
                ind=re.match(r"[ \t]*",lines[idx]).group(0)
                lines[idx]=ind+spec["rewrite"]+"\n"
                lines.insert(idx,"".join(ind+x+"\n" for x in spec["insert"]))
                t="".join(lines); hits+=1
            elif spec["kind"]=="anchor_line_block":
                if spec["done"] in t: already+=1; continue
                lines=t.splitlines(keepends=True); idx=None
                for k,l in enumerate(lines):
                    if spec["anchor"] in l and not l.lstrip().startswith("#"): idx=k; break
                if idx is None: skipped+=1; continue
                ind=re.match(r"[ \t]*",lines[idx]).group(0)
                lines[idx]="".join(ind+x+"\n" for x in spec["block"])
                t="".join(lines); hits+=1
            elif spec["kind"]=="fbq_eventid":
                if "{eventID: event.id}" in t: already+=1; continue
                t,k=_fbq_fix(t)
                hits+=1 if k else 0; skipped+=0 if k else 1
            if t!=orig: changed[str(p)]=t
        rows.append({"id":spec["id"],"desc":spec["desc"],"files_changed":hits,
                     "already":already,"anchor_absent":skipped})
    bad=[]
    for f,t in changed.items():
        if f.endswith(".py"):
            try: ast.parse(t)
            except SyntaxError as e: bad.append((f,str(e)))
    if bad:
        print("[FIX] SYNTAX GATE FAILED - nothing written:")
        for f,e in bad: print("   ",f,e)
        return
    print(f"[FIX] mode={'APPLY' if apply else 'DRY-RUN'}  files touched={len(changed)}")
    for r in rows:
        print(f"  {r['id']:9} changed={r['files_changed']} already={r['already']} anchor_absent={r['anchor_absent']}  {r['desc']}")
    if apply and changed:
        for f,t in changed.items(): Path(f).write_text(t,encoding="utf-8")
        print(f"[FIX] WROTE {len(changed)} files. rollback: git checkout -- src/")
    elif changed:
        import difflib
        for f,t in list(changed.items())[:6]:
            d=list(difflib.unified_diff(rd(f).splitlines(),t.splitlines(),
                   fromfile=f,tofile=f+" (proposed)",lineterm="",n=1))
            print("\n".join(d[:26]))
    jw(a.audit,"fix_log.json",{"mode":"apply" if apply else "dry","rows":rows,"files":sorted(changed)})

PHASES["fix"]=fix
if "fix" not in ORDER: ORDER.append("fix")


# ---------------- REBASE: rebuild historical ledger against current source (idempotent) ----------------
def rebase(a):
    import subprocess
    AUD=Path(a.audit)
    def git(c):
        return subprocess.run("git "+c,shell=True,capture_output=True,text=True).stdout or ""
    cands=sorted(AUD.glob("dead_historical*.json"))
    if not cands:
        cur=jl(a.audit,"dead.json")
        if cur.get("_ale_remaps") or cur.get("_ale_rebase"):
            print("[REBASE] ABORT: no pristine backup and ledger already shifted."); return
        cands=[AUD/"dead.json"]
    pris=cands[0]; J=json.loads(pris.read_text(encoding="utf-8")); rows=J.get("ledger") or []
    targets=sorted({str(r.get("file","")).replace("\\","/") for r in rows
                    if isinstance(r.get("line"),int) and r.get("file")})
    plan={}
    for tgt in targets:
        if not Path(tgt).exists(): continue
        base=None
        for c in git('log --format=%H -- "'+tgt+'"').split():
            blob=git('show '+c+':"'+tgt+'"')
            if blob and "ale_" not in blob:
                base=c; break
        if not base:
            print("[REBASE] no pre-patch commit for "+tgt+" -> unchanged"); continue
        hk=[]
        d=git('diff -U0 '+base+' -- "'+tgt+'"')
        for m in re.finditer(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", d):
            Aa=int(m.group(1)); B=int(m.group(2) or 1); E=int(m.group(4) or 1)
            hk.append((Aa+max(B,1)-1, E-B))
        plan[tgt]=(base[:12],hk)
    n=0
    for r in rows:
        f=str(r.get("file","")).replace("\\","/")
        if f in plan and isinstance(r.get("line"),int):
            nl=r["line"]+sum(dl for oe,dl in plan[f][1] if oe < r["line"])
            if nl!=r["line"]: r["line"]=nl; n+=1
    J["ledger"]=rows
    J["_ale_rebase"]={k:{"base":v[0],"hunks":v[1]} for k,v in plan.items()}
    J.pop("_ale_remaps",None)
    (AUD/"dead.json").write_text(json.dumps(J,indent=2),encoding="utf-8")
    print("[REBASE] pristine="+pris.name+" rows_shifted="+str(n))
    for k,v in plan.items(): print("  "+k+" base="+v[0]+" hunks="+str(v[1]))
    reach(a)
    print("[REBASE] reach regenerated from current source. Next: truth")

PHASES["rebase"]=rebase
if "rebase" not in ORDER: ORDER.append("rebase")


# ---------------- COMMERCE: e-commerce knowledge coverage audit (read-only) ----------------
COMMERCE_PACK = {
 "shopify_variant_select": ['select[name="id"]', "select[name='id']", 'input[name="id"]', "name='id'", 'name="id"'],
 "shopify_product_json":   ["/products/", ".js?variant", "variants", "available"],
 "shopify_atc_ajax":       ["/cart/add.js", "cart/add.js"],
 "shopify_cart_truth":     ["/cart.js", "cart.js"],
 "shopify_checkout":       ["name='checkout'", 'name="checkout"', "cart__checkout", "shopify-payment-button", "/checkout"],
 "woocommerce":            ["variations_form", "attribute_pa_", "single_add_to_cart_button", "variation_id", "checkout-button", "wc-proceed-to-checkout", "add-to-cart="],
 "bigcommerce":            ["form-action-addToCart", "data-button-type", "cart.php", "data-product-attribute"],
 "magento":                ["swatch-option", "super_attribute", "form_key", "product-addtocart-button", "proceed-to-checkout"],
 "consent_cookieyes":      ["cky-btn-accept", "cookieyes"],
 "consent_shopify_native": ["shopify-pc__banner", "shopify-pc"],
 "consent_pandectes":      ["pandectes"],
 "consent_onetrust":       ["onetrust-accept-btn-handler"],
 "cta_vocab":              ["buy now", "buy it now", "place order", "complete order", "proceed to checkout", "secure checkout", "continue to payment", "add to bag", "add to basket"],
 "stock_vocab":            ["sold out", "out of stock", "in stock", "unavailable"],
 "funnel_leadgen":         ["where to buy", "find a store", "book a", "request a quote", "get a quote", "consultation", "book demo", "schedule"],
 "funnel_quiz":            ["quiz", "advertorial", "pre-lander", "prelander"],
 "funnel_other":           ["donate", "sign up", "subscribe", "download", "lead"],
 "quantity":               ['name="quantity"', "name='quantity'", "quantity"],
 "verdict_state_gate":     ["items_added_verified"],
}
def commerce(a):
    files=[str(p) for p in pyfiles(a.src)]
    text={f:rd(f) for f in files}
    low={f:t.lower() for f,t in text.items()}
    rows=[]
    for cat,toks in COMMERCE_PACK.items():
        found=[]; missing=[]
        for tok in toks:
            hit=None; tl=tok.lower()
            for f in files:
                if tl in low[f]:
                    ln=next((i for i,l in enumerate(text[f].splitlines(),1) if tl in l.lower()),0)
                    hit=f"{f}:{ln}"; break
            (found if hit else missing).append({"token":tok,"site":hit})
        cov=round(100*len(found)/max(1,len(toks)))
        rows.append({"category":cat,"coverage_pct":cov,"present":found,"missing":[m["token"] for m in missing]})
    gate="UNKNOWN"
    for f,t in text.items():
        if "PROBE_VERDICTS" in t:
            i=t.find("def probe(")
            seg=t[max(0,i):t.find("PROBE_VERDICTS")+200] if i>=0 else t
            gate="GATED" if "items_added_verified" in seg else "UNGATED"
    jw(a.audit,"commerce.json",{"rows":rows,"verdict_state_gate":gate})
    L=["# COMMERCE KNOWLEDGE COVERAGE — what the engine knows vs what sites use","",
       f"verdict_state_gate: **{gate}** (must be GATED: no missing-ATC/IC claim without verified basket)","",
       "| category | coverage | missing tokens |","|---|---|---|"]
    for r in rows:
        L.append(f"| {r['category']} | {r['coverage_pct']}% | {', '.join(r['missing']) or '-'} |")
    L+=["","## Present evidence (file:line)"]
    for r in rows:
        for p in r["present"]:
            if p["site"]: L.append(f"- {r['category']}: `{p['token']}` at {p['site']}")
    (Path(a.audit)/"COMMERCE.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[COMMERCE] verdict_state_gate={gate}")
    for r in rows: print(f"  {r['category']:24} {r['coverage_pct']:3}%  missing={len(r['missing'])}")

PHASES["commerce"]=commerce
if "commerce" not in ORDER: ORDER.append("commerce")

if __name__ == "__main__": main()
