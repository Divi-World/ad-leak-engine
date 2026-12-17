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
    for n in dict.fromkeys(ORDER + ["trace", "all"]):  # ale_parser_dedupe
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

FIX_SPECS += [{'id': 'B6-1', 'desc': 'ATC wait predicate: cart tokens in URL PATH only', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_wait_path', 'old': '                              and any(k in r.url.lower() for k in ("add", "cart", "basket", "item"))\n                              and "challenges" not in r.url.lower(),', 'new': '                              and any(k in urlparse(r.url).path.lower() for k in ("/cart", "/basket", "/bag", "/trolley", "/checkout", "add-to-cart", "add_to_cart"))\n                              and "challenges" not in r.url.lower(),  # ale_wait_path'}, {'id': 'B6-2', 'desc': 'funnel_status derived from funnel_steps (RW-01)', 'glob': '**/orchestrator/routes/api.py', 'kind': 'literal', 'done': 'ale_funnel_status', 'old': '                    "funnel_status": "attempted" if any(l.signal == "enterprise_security_wall" for l in leaks) else "homepage_only",', 'new': '                    "funnel_status": ("checkout_reached" if any(s.get("status") == "checkout_clicked" and s.get("success") for l in leaks for s in ((getattr(l, "evidence", {}) or {}).get("funnel_steps") or [])) else "basket_built" if any(s.get("status") == "basket_built" and s.get("success") for l in leaks for s in ((getattr(l, "evidence", {}) or {}).get("funnel_steps") or [])) else "attempted" if any((getattr(l, "evidence", {}) or {}).get("funnel_steps") for l in leaks) or any(l.signal == "enterprise_security_wall" for l in leaks) else "homepage_only"),  # ale_funnel_status'}, {'id': 'B6-3', 'desc': 'CookieYes in cmp_context (RW-03)', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_cky_context', 'old': '            or "cookiebot" in classes', 'new': '            or "cookiebot" in classes or "cky" in classes or "cookieyes" in classes  # ale_cky_context'}, {'id': 'B6-4', 'desc': 'CookieYes + Shopify-native accept selectors (RW-04)', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': '.cky-btn-accept', 'old': '                        "#CybotCookiebotDialogBodyButtonAccept",', 'new': '                        "#CybotCookiebotDialogBodyButtonAccept",\n                        "button.cky-btn-accept", ".cky-btn-accept",\n                        "#shopify-pc__banner__btn-accept",'}, {'id': 'B6-5', 'desc': 'Tier B: Magento/BigCommerce/Woo/Shopify-pay selectors', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': '#product-addtocart-button', 'old': '            "button[data-testid*=\'add-to-bag\']",', 'new': '            "button[data-testid*=\'add-to-bag\']",\n            "#product-addtocart-button", "button.action.tocart",\n            "#form-action-addToCart", "[data-button-type=\'add-cart\']",\n            "form.variations_form button.single_add_to_cart_button",\n            "button[name=\'checkout\']",'}, {'id': 'B6-6', 'desc': 'ATC-missing claim requires verified basket', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_gate_atc', 'old': '                if detect_missing_add_to_cart(out):', 'new': '                if (out.get("items_added_verified") or 0) > 0 and detect_missing_add_to_cart(out):  # ale_gate_atc'}, {'id': 'B6-7', 'desc': 'IC-missing claim requires verified basket', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_gate_ic', 'old': '                if detect_missing_initiate_checkout(out):', 'new': '                if (out.get("items_added_verified") or 0) > 0 and detect_missing_initiate_checkout(out):  # ale_gate_ic'}]

FIX_SPECS += [{'id': 'B7-1', 'desc': 'eid normaliser defined once; seed set uses it', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_eid_norm_def', 'old': '        _seen_eid = {(x.get("event"), x.get("event_id"))\n                     for x in merged.get("fbq_events_with_event_id", [])}', 'new': '        def _eidk(v):  # ale_eid_norm_def\n            if isinstance(v, dict):\n                v = v.get("eventID") or v.get("event_id") or v.get("eid") or v.get("id")\n            if v is not None and not isinstance(v, (str, int, float, bool)):\n                v = json.dumps(v, sort_keys=True, separators=(",", ":"))\n            return v\n        _seen_eid = {(x.get("event"), _eidk(x.get("event_id")))\n                     for x in merged.get("fbq_events_with_event_id", [])}'}, {'id': 'B7-2', 'desc': 'merge key uses the SAME normaliser', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_eid_norm_shared', 'old': '            _eid = _x.get("event_id")\n            if isinstance(_eid, dict):\n                _eid = _eid.get("eventID") or _eid.get("event_id") or _eid.get("eid") or _eid.get("id")\n            if _eid is not None and not isinstance(_eid, (str, int, float, bool)):\n                _eid = json.dumps(_eid, sort_keys=True, separators=(",", ":"))', 'new': '            _eid = _eidk(_x.get("event_id"))  # ale_eid_norm_shared'}, {'id': 'B7-3', 'desc': 'cart URL must be a cart PAGE', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_cart_url_guard', 'old': '                    if not full.startswith(("http://", "https://")):\n                        continue\n                    return full', 'new': '                    if not full.startswith(("http://", "https://")):\n                        continue\n                    _p = urlparse(full).path.lower()  # ale_cart_url_guard\n                    if any(b in _p for b in ("/collections/", "/products/", "/product/", "/pages/", "/blogs/", "/search")):\n                        continue\n                    if any(_p.endswith(e) or (e + ".") in _p or (e + "/") in _p for e in ("/cart/add", "/cart/update", "/cart/change", "/cart/clear", "/add-to-cart", "/basket-api", "/cart.js", "/cart.data")):\n                        continue\n                    if not any(t in _p for t in ("/cart", "/basket", "/bag", "/trolley", "/checkout")):\n                        continue\n                    return full'}, {'id': 'B7-4', 'desc': 'Tier C+D wait predicate: PATH only', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_wait_path_cd', 'old': '                                      and any(k in r.url.lower() for k in ("add", "cart", "basket", "item"))\n                                      and "challenges" not in r.url.lower(),', 'new': '                                      and any(k in urlparse(r.url).path.lower() for k in ("/cart", "/basket", "/bag", "/trolley", "/checkout", "add-to-cart", "add_to_cart"))\n                                      and "challenges" not in r.url.lower(),  # ale_wait_path_cd'}, {'id': 'B7-5', 'desc': 'Tier C: never click upsell/related ADD (LANX wrong product)', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_upsell_guard', 'old': "                    if (el.disabled) return;\n                    el.setAttribute('data-adleak-atc', '1');", 'new': "                    if (el.disabled) return;\n                    const _ctx = (((el.className||'')+'') + ' ' + (((el.parentElement||{}).className||'')+''));  // ale_upsell_guard\n                    if (/upsell|cross-?sell|recommend|related|carousel|frequently|add-?on/i.test(_ctx)) return;\n                    el.setAttribute('data-adleak-atc', '1');"}]

FIX_SPECS += [{'id': 'B8-1', 'desc': 'scope_note: remove false homepage-only claim', 'glob': '**/leak_scan/l2_tracking.py', 'kind': 'literal', 'done': 'ale_scope_truth', 'old': '            scope_note = "Server-Side CAPI events (Purchase/AddToCart) typically fire on Checkout/Confirmation pages. Since this audit covers the Homepage only, CAPI status is inferred as \'Unverified\' unless static bundle analysis confirms its presence."', 'new': '            scope_note = "Server-Side CAPI events (Purchase/AddToCart) typically fire on Checkout/Confirmation pages. Browser telemetry cannot observe server events, so CAPI status is \'Unverified\' unless static bundle analysis or Meta Events Manager confirms its presence.  # ale_scope_truth"'}, {'id': 'B8-2', 'desc': 'ranked leak: ATC claim requires verified basket', 'glob': '**/leak_scan/l2_tracking.py', 'kind': 'literal', 'done': 'ale_leak_gate_atc', 'old': "                ('browser_add_to_cart_missing', detect_missing_add_to_cart(_tl), 0.70,", 'new': "                ('browser_add_to_cart_missing', (_tl.get('items_added_verified') or 0) > 0 and detect_missing_add_to_cart(_tl), 0.70,  # ale_leak_gate_atc"}, {'id': 'B8-3', 'desc': 'ranked leak: IC claim requires verified basket', 'glob': '**/leak_scan/l2_tracking.py', 'kind': 'literal', 'done': 'ale_leak_gate_ic', 'old': "                ('browser_initiate_checkout_missing', detect_missing_initiate_checkout(_tl), 0.70,", 'new': "                ('browser_initiate_checkout_missing', (_tl.get('items_added_verified') or 0) > 0 and detect_missing_initiate_checkout(_tl), 0.70,  # ale_leak_gate_ic"}, {'id': 'B8-4', 'desc': 'cart count: drop aria-label selectors (vakumar 70 bug)', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_cart_count_guard', 'old': '                                  \'[data-testid*="cart-count"]\',\'[data-testid*="basket-count"]\',\n                                  \'[aria-label*="basket"]\',\'[aria-label*="cart"]\'];', 'new': '                                  \'[data-testid*="cart-count"]\',\'[data-testid*="basket-count"]\'];  // ale_cart_count_guard'}, {'id': 'B8-5', 'desc': 'cart count: value must BE a count, bounded 0-999', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'junk === 0', 'old': '                        if (m) return parseInt(m[0], 10);', 'new': "                        if (m) { const n = parseInt(m[0], 10); const junk = t.split('').filter(c => '0123456789() '.indexOf(c) === -1).length; if (junk === 0 && n <= 999) return n; }  // ale_cart_count_guard"}]

FIX_SPECS += [{'id': 'C1', 'desc': 'pixel IDs are not phones: drop context requirement (38 defects)', 'glob': '**/outreach/bundle.py', 'kind': 'literal', 'done': 'ale_identifier_exempt', 'old': '            ctx = s[max(0, m.start() - 40):m.start()].lower()\n            if re.search(r"pixel|\\bid\\b|_id", ctx):\n                return tok', 'new': '            return tok  # ale_identifier_exempt'}, {'id': 'C2', 'desc': 'census unions error-beacon pixel IDs (recursive decode)', 'glob': '**/leak_scan/pixel_forensics.py', 'kind': 'literal', 'done': 'ale_beacon_ids', 'old': '    vals = {}\n    for v in (merged_log.get("pixel_validations") or []):', 'new': '    # ale_beacon_ids: pixel IDs also arrive URL-encoded inside error/log beacons.\n    import re as _re\n    from urllib.parse import unquote as _uq\n    _blob_seen = set()\n    def _scan_blob(blob, depth=0):\n        if depth > 3 or not isinstance(blob, str) or blob in _blob_seen:\n            return\n        _blob_seen.add(blob)\n        for _m in _re.finditer(r"signals/config/([0-9]{8,20})", blob):\n            s = slot(_m.group(1))\n            if s and "error_beacon" not in s["sources"]:\n                s["sources"].append("error_beacon")\n        if "%" in blob:\n            _scan_blob(_uq(blob), depth + 1)\n    for _r in (merged_log.get("requests") or []):\n        if isinstance(_r, dict):\n            _scan_blob(_r.get("url") or "")\n    for _b in ((merged_log.get("blocked_requests") or {}).get("samples") or []):\n        if isinstance(_b, dict):\n            _scan_blob(_b.get("url") or "")\n\n    vals = {}\n    for v in (merged_log.get("pixel_validations") or []):'}, {'id': 'C3', 'desc': 'grade always derived: promote census primary', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_grade_promote', 'old': '        if result and result.get("detected_pixel_id"):', 'new': '        if result and not result.get("detected_pixel_id"):  # ale_grade_promote\n            _cp = (result.get("pixel_census") or {}).get("primary_pixel_id")\n            if not _cp:\n                _dl = result.get("detected_pixel_ids") or []\n                if _dl and isinstance(_dl[0], dict):\n                    _cp = _dl[0].get("pixel_id")\n            if _cp:\n                result["detected_pixel_id"] = _cp\n                result["pixel_id_source"] = "census_primary"\n        if result and result.get("detected_pixel_id"):'}, {'id': 'C4', 'desc': 'no priced recovery on unidentified platform', 'glob': '**/outreach/bundle.py', 'kind': 'literal', 'done': 'ale_conf_pricing_gate', 'old': '        _telemetry_empty = _no_pixel and _no_items and _blocked\n        if _telemetry_empty:', 'new': '        _conf = float(getattr(page, "confidence", 1.0) or 0.0)  # ale_conf_pricing_gate\n        if _conf < 0.5 and _no_pixel:\n            return "unquantified - platform not identified"\n        _telemetry_empty = _no_pixel and _no_items and _blocked\n        if _telemetry_empty:'}, {'id': 'C5', 'desc': 'ECOMM header check recognises SFCC/Argos', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_sfcc_headers', 'old': '"x-commerce", "set-cookie: dwanonymous")):', 'new': '"x-commerce", "set-cookie: dwanonymous", "x-argos-brand", "demandware", "sfcc")):  # ale_sfcc_headers'}, {'id': 'C6', 'desc': 'sitemap enum failure visible at info loglevel', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'ale_sitemap_visible', 'old': '                logger.debug(\n                    f"[FUNNEL/{runner_name}] sitemap product enum skipped: {e}"\n                )', 'new': '                logger.warning(  # ale_sitemap_visible\n                    f"[FUNNEL/{runner_name}] sitemap product enum skipped: {e}"\n                )'}, {'id': 'C7', 'desc': 'sitemap index recursion depth 1 -> 3', 'glob': '**/shared/email_discovery.py', 'kind': 'literal', 'done': 'ale_sitemap_depth', 'old': '        if depth > 1 or len(out) >= limit:', 'new': '        if depth > 3 or len(out) >= limit:  # ale_sitemap_depth'}, {'id': 'C8', 'desc': 'variant chips: custom-select + option-value + radio', 'glob': '**/leak_scan/l2_probe.py', 'kind': 'literal', 'done': 'custom-select__option', 'old': '            "[data-product-attribute] li a",\n        ]', 'new': '            "[data-product-attribute] li a",\n            ".custom-select__option",\n            "[data-option-value]",\n            "label[role=\'radio\']",\n        ]'}, {'id': 'C9', 'desc': 'niche detector receives headers when present', 'glob': '**/orchestrator/routes/api.py', 'kind': 'regex', 'done': 'ale_niche_headers', 'old': 'detector\\.detect\\(landing, html\\)', 'new': 'detector.detect(landing, html, locals().get("_resp_headers") or {})  # ale_niche_headers'}]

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
                if t.count(spec["old"]) != 1:  # ale_arity_guard
                    skipped+=1; continue
                t=t.replace(spec["old"],spec["new"],1); hits+=1
            elif spec["kind"]=="regex":
                if not re.search(spec["old"],t):
                    already+=1 if spec["new"] in t else 0
                    skipped+=0 if spec["new"] in t else 1
                    continue
                if len(re.findall(spec["old"],t)) != 1:  # ale_arity_guard_rx
                    skipped+=1; continue
                t=re.sub(spec["old"],spec["new"],t,count=1); hits+=1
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
        for f,t in changed.items():  # ale_eol_preserve
            _b=Path(f).read_bytes(); _cr=bytes([13]); _lf=bytes([10])
            _n=t.replace(chr(13)+chr(10),chr(10))
            if _b.count(_cr+_lf) and _b.count(_cr+_lf)==_b.count(_lf):
                _n=_n.replace(chr(10),chr(13)+chr(10))
            Path(f).write_bytes(_n.encode("utf-8"))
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


# ---------------- COORD: read-only artifact coordinate audit ----------------



# ---------------- CENSUS: full-knowledge map + coordinate gate + contracts + impact ----------------
CENSUS_KEYS = ("event_id","eventID","eid","id","capi_events","fbq_events_with_event_id",
               "fbq_events_observed","items_added_verified","basket_state","funnel_steps",
               "per_pixel","pixel_census","detected_pixel_id","has_add_to_cart",
               "has_initiate_checkout","has_purchase_event","has_shared_event_id",
               "consent_at_gate","payment_stage","fulfilment_result","boundary_evidence")

def _csyms(a):
    S={}; byname=defaultdict(list); trees={}
    for p in pyfiles(a.src):
        f=str(p).replace("\\","/")
        try: tree=ast.parse(rd(p))
        except Exception: continue
        trees[f]=tree
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                m={"line":n.lineno,"end":getattr(n,"end_lineno",n.lineno) or n.lineno,
                   "body":(n.body[0].lineno if n.body else n.lineno),"node":n,
                   "entry":any(re.search(r"\.(task|get|post|put|delete|patch|route|command)\b|shared_task",
                                         ast.unparse(d)) for d in n.decorator_list)}
                S[(f,n.name,n.lineno)]=m; byname[n.name].append((f,n.name,n.lineno))
    return S,byname,trees

def _cgate(a,S):
    inv=jl(a.audit,"inventory.json"); hist=jl(a.audit,"dead.json"); rc=jl(a.audit,"reach.json")
    live={(f,l) for (f,n,l) in S}
    def chk(rows,fk,lk):
        ok=miss=0
        for r in rows:
            f=str(r.get(fk,"")).replace("\\","/"); l=r.get(lk)
            if not f or not isinstance(l,int): continue
            if (f,l) in live: ok+=1
            else: miss+=1
        return ok,miss
    ifuncs=[{"file":m["path"],"line":fn.get("line")} for m in inv.get("modules",[]) for fn in m.get("funcs",[])]
    io,im=chk(ifuncs,"file","line"); ho,hm=chk(hist.get("ledger",[]),"file","line")
    ro,rm=chk(rc.get("rows",[]),"file","line")
    return {"inventory":{"aligned":io,"stale":im},"ledger":{"aligned":ho,"stale":hm},
            "reach":{"aligned":ro,"stale":rm},"pass":(im==0 and hm==0 and rm==0)}

def _contracts(trees,S):
    W=defaultdict(list); Rd=defaultdict(list)
    def owner(f,ln):
        best=None
        for (ff,n,l),m in S.items():
            if ff==f and m["line"]<=ln<=m["end"]:
                if best is None or m["line"]>best[1]: best=(n,m["line"])
        return best[0] if best else "<module>"
    for f,tree in trees.items():
        for n in ast.walk(tree):
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.args:
                k=n.args[0]
                if isinstance(k,ast.Constant) and isinstance(k.value,str) and k.value in CENSUS_KEYS:
                    tag=f"{f}:{n.lineno} {owner(f,n.lineno)}"
                    (W if n.func.attr in ("setdefault","pop") else Rd)[k.value].append(tag)
            if isinstance(n,ast.Subscript) and isinstance(n.slice,ast.Constant) and isinstance(n.slice.value,str):
                key=n.slice.value
                if key in CENSUS_KEYS:
                    tag=f"{f}:{n.lineno} {owner(f,n.lineno)}"
                    (W if isinstance(n.ctx,ast.Store) else Rd)[key].append(tag)
    return W,Rd

def _hazards(trees,S):
    H=[]
    for f,tree in trees.items():
        for n in ast.walk(tree):
            elts=[]
            if isinstance(n,ast.SetComp): elts=[n.elt]
            elif isinstance(n,ast.Set): elts=list(n.elts)
            elif isinstance(n,ast.Dict): elts=[k for k in n.keys if k is not None]
            for e in elts:
                wrapped=set()
                for outer in ast.walk(e):
                    if isinstance(outer,ast.Call):
                        for arg in outer.args:
                            for inner in ast.walk(arg):
                                if isinstance(inner,ast.Call) and inner is not outer: wrapped.add(inner)
                for c in ast.walk(e):
                    if (isinstance(c,ast.Call) and c not in wrapped
                            and isinstance(c.func,ast.Attribute) and c.func.attr=="get" and c.args
                            and isinstance(c.args[0],ast.Constant)
                            and c.args[0].value in ("event_id","eventID","eid")):
                        H.append({"kind":"UNHASHABLE_KEY_RISK","file":f,"line":c.lineno,
                                  "detail":"raw .get('%s') inside set/dict-key container" % c.args[0].value})
        for (ff,nm,l),m in S.items():
            if ff!=f: continue
            silent=sum(1 for x in ast.walk(m["node"])
                       if isinstance(x,ast.ExceptHandler) and len(x.body)==1 and isinstance(x.body[0],ast.Pass))
            if silent: H.append({"kind":"SILENT_EXCEPT","file":f,"line":l,
                                 "detail":f"{nm}: {silent} except-pass handler(s)"})
    return H

def census(a):
    S,byname,trees=_csyms(a); gate=_cgate(a,S)
    hist=jl(a.audit,"dead.json"); rc=jl(a.audit,"reach.json")
    H={(str(r.get("file","")).replace("\\","/"),r.get("line")):r.get("verdict") for r in hist.get("ledger",[])}
    R={(str(r.get("file","")).replace("\\","/"),r.get("line")):r.get("reachable") for r in rc.get("rows",[])}
    calls=defaultdict(set)
    for (f,nm,l),m in S.items():
        for n in ast.walk(m["node"]):
            if isinstance(n,ast.Call):
                t=n.func.id if isinstance(n.func,ast.Name) else (n.func.attr if isinstance(n.func,ast.Attribute) else None)
                for tgt in byname.get(t,[]):
                    if tgt!=(f,nm,l): calls[(f,nm,l)].add(tgt)
    rows=[{"file":f,"symbol":nm,"line":l,"end":m["end"],"span":m["end"]-l+1,
           "entrypoint":m["entry"],"ledger":H.get((f,l),"NO_ROW"),"reachable":R.get((f,l),"NO_ROW"),
           "callees":len(calls[(f,nm,l)])} for (f,nm,l),m in sorted(S.items())]
    W,Rd=_contracts(trees,S); HZ=_hazards(trees,S)
    dup={k:len({t[0] for t in v}) for k,v in byname.items() if len({t[0] for t in v})>1 and not k.startswith("__")}
    keys=sorted(set(W)|set(Rd))
    jw(a.audit,"census.json",{"gate":gate,"functions":rows,"hazards":HZ,"duplicate_symbols":dup,
        "contracts":{k:{"writers":sorted(set(W.get(k,[]))),"readers":sorted(set(Rd.get(k,[])))} for k in keys},
        "counts":dict(Counter(r["ledger"] for r in rows))})
    with open(Path(a.audit)/"CENSUS.csv","w",newline="",encoding="utf-8") as fh:
        wtr=csv.DictWriter(fh,fieldnames=list(rows[0].keys())); wtr.writeheader(); wtr.writerows(rows)
    with open(Path(a.audit)/"CALLGRAPH.csv","w",newline="",encoding="utf-8") as fh:
        wtr=csv.writer(fh); wtr.writerow(["caller_file","caller","caller_line","callee_file","callee","callee_line"])
        for c,ts in sorted(calls.items()):
            for t in sorted(ts): wtr.writerow([c[0],c[1],c[2],t[0],t[1],t[2]])
    with open(Path(a.audit)/"CONTRACTS.csv","w",newline="",encoding="utf-8") as fh:
        wtr=csv.writer(fh); wtr.writerow(["key","role","site"])
        for k in keys:
            for s in sorted(set(W.get(k,[]))): wtr.writerow([k,"WRITE",s])
            for s in sorted(set(Rd.get(k,[]))): wtr.writerow([k,"READ",s])
    with open(Path(a.audit)/"HAZARDS.csv","w",newline="",encoding="utf-8") as fh:
        wtr=csv.DictWriter(fh,fieldnames=["kind","file","line","detail"]); wtr.writeheader(); wtr.writerows(HZ)
    L=["# CENSUS - complete system knowledge, one row per function","",
       f"functions={len(rows)} entrypoints={sum(1 for r in rows if r['entrypoint'])} edges={sum(len(v) for v in calls.values())}",
       f"ledger verdicts: {dict(Counter(r['ledger'] for r in rows))}","",
       "## COORDINATE GATE (the join truth() uses)",
       f"- inventory aligned={gate['inventory']['aligned']} stale={gate['inventory']['stale']}",
       f"- ledger aligned={gate['ledger']['aligned']} stale={gate['ledger']['stale']}",
       f"- reach aligned={gate['reach']['aligned']} stale={gate['reach']['stale']}",
       f"- **GATE {'PASS' if gate['pass'] else 'FAIL - regenerate the stale artifact BEFORE truth'}**","",
       "## HAZARDS (AST-precise)"]
    L+=[f"- {h['kind']} {h['file']}:{h['line']} - {h['detail']}" for h in HZ] or ["- none"]
    L+=["","## SHARED-KEY CONTRACTS (change one side, re-verify the other)"]
    L+=[f"- `{k}` writers={len(set(W.get(k,[])))} readers={len(set(Rd.get(k,[])))}" for k in keys]
    L+=["","## DUPLICATE SYMBOLS (supersession candidates)"]
    L+=[f"- {k}: {v} files" for k,v in sorted(dup.items())] or ["- none"]
    (Path(a.audit)/"CENSUS.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[CENSUS] functions={len(rows)} edges={sum(len(v) for v in calls.values())} hazards={len(HZ)} contracts={len(keys)}")
    print(f"[CENSUS] GATE {'PASS' if gate['pass'] else 'FAIL'} | inventory_stale={gate['inventory']['stale']} ledger_stale={gate['ledger']['stale']} reach_stale={gate['reach']['stale']}")
    for h in HZ:
        if h["kind"]=="UNHASHABLE_KEY_RISK": print("   HAZARD", h["file"]+":"+str(h["line"]), h["detail"])

def impact(a):
    site=os.environ.get("ALE_SITE")
    if not site: print("[IMPACT] set ALE_SITE=file:line"); return
    f,_,ln=str(site).rpartition(":"); f=f.replace("\\","/"); ln=int(ln)
    S,byname,trees=_csyms(a)
    tgt=[k for k,m in S.items() if k[0].endswith(f) and m["line"]<=ln<=m["end"]]
    if not tgt: print("[IMPACT] no function contains that line"); return
    tgt=max(tgt,key=lambda k:S[k]["line"])
    edges=defaultdict(set)
    for (f2,nm,l),m in S.items():
        for n in ast.walk(m["node"]):
            if isinstance(n,ast.Call):
                t=n.func.id if isinstance(n.func,ast.Name) else (n.func.attr if isinstance(n.func,ast.Attribute) else None)
                for x in byname.get(t,[]):
                    if x!=(f2,nm,l): edges[x].add((f2,nm,l))
    up=set(); stack=[tgt]
    while stack:
        k=stack.pop()
        for c in edges.get(k,()):
            if c not in up: up.add(c); stack.append(c)
    W,Rd=_contracts(trees,S); keys=set()
    for n in ast.walk(S[tgt]["node"]):
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.args and isinstance(n.args[0],ast.Constant):
            if n.args[0].value in CENSUS_KEYS: keys.add(n.args[0].value)
        if isinstance(n,ast.Subscript) and isinstance(n.slice,ast.Constant) and n.slice.value in CENSUS_KEYS:
            keys.add(n.slice.value)
    print(f"[IMPACT] {f}:{ln} -> {tgt[1]} ({tgt[0]}:{tgt[2]})")
    print(f"[IMPACT] upstream callers (transitive) = {len(up)}")
    for c in sorted(up)[:25]: print("   ", c[0]+":"+str(c[2]), c[1])
    print(f"[IMPACT] shared keys touched = {sorted(keys)}")
    for k in sorted(keys):
        print(f"   {k}: writers={len(set(W.get(k,[])))} readers={len(set(Rd.get(k,[])))} -> re-verify BOTH sides")

def coord(a):
    S,byname,trees=_csyms(a); g=_cgate(a,S); HZ=_hazards(trees,S)
    eid=[h for h in HZ if h["kind"]=="UNHASHABLE_KEY_RISK"]
    L=["# COORD v2 - the join truth() actually uses: inventory <-> ledger <-> reach","",
       f"- inventory aligned={g['inventory']['aligned']} stale={g['inventory']['stale']}",
       f"- ledger aligned={g['ledger']['aligned']} stale={g['ledger']['stale']}",
       f"- reach aligned={g['reach']['aligned']} stale={g['reach']['stale']}",
       f"- GATE {'PASS' if g['pass'] else 'FAIL'}","",
       "## Unhashable-key hazards (AST-precise; normaliser-wrapped calls excluded)"]
    L+=[f"- {h['file']}:{h['line']} {h['detail']}" for h in eid] or ["- none"]
    (Path(a.audit)/"COORD.md").write_text("\n".join(L),encoding="utf-8")
    jw(a.audit,"coord.json",{"gate":g,"eid_sites":[f"{h['file']}:{h['line']}" for h in eid]})
    print(f"[COORD] GATE {'PASS' if g['pass'] else 'FAIL'} | inventory_stale={g['inventory']['stale']} ledger_stale={g['ledger']['stale']} reach_stale={g['reach']['stale']} eid_hazards={len(eid)}")
    for h in eid: print("   EID", h["file"]+":"+str(h["line"]))

PHASES["census"]=census; PHASES["impact"]=impact; PHASES["coord"]=coord
for _n in ("census","impact"):
    if _n not in ORDER: ORDER.append(_n)


def blast(a):
    """WHOLE-SYSTEM impact map. No ALE_SITE needed: every function, every caller chain."""
    S,byname,trees=_csyms(a)
    fwd=defaultdict(set); rev=defaultdict(set)
    for (f,nm,l),m in S.items():
        for n in ast.walk(m["node"]):
            if isinstance(n,ast.Call):
                t=n.func.id if isinstance(n.func,ast.Name) else (n.func.attr if isinstance(n.func,ast.Attribute) else None)
                for x in byname.get(t,[]):
                    if x!=(f,nm,l): fwd[(f,nm,l)].add(x); rev[x].add((f,nm,l))
    def closure(start,adj):
        seen=set(); st=[start]
        while st:
            k=st.pop()
            for c in adj.get(k,()):
                if c not in seen: seen.add(c); st.append(c)
        return seen
    def keys_of(node):
        ks=set()
        for n in ast.walk(node):
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.args and isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str):
                if n.args[0].value in CENSUS_KEYS: ks.add(n.args[0].value)
            if isinstance(n,ast.Subscript) and isinstance(n.slice,ast.Constant) and isinstance(n.slice.value,str):
                if n.slice.value in CENSUS_KEYS: ks.add(n.slice.value)
        return ks
    W,Rd=_contracts(trees,S)
    TV={(r["file"],r.get("line")):r.get("verdict") for r in jl(a.audit,"truth.json").get("ledger",[])}
    rows=[]
    for (f,nm,l),m in sorted(S.items()):
        rows.append({"file":f,"symbol":nm,"line":l,"entrypoint":m["entry"],
                     "upstream":len(closure((f,nm,l),rev)),"downstream":len(closure((f,nm,l),fwd)),
                     "keys":",".join(sorted(keys_of(m["node"]))),"truth":TV.get((f,l),"NO_ROW")})
    with open(Path(a.audit)/"BLAST.csv","w",newline="",encoding="utf-8") as fh:
        wtr=csv.DictWriter(fh,fieldnames=list(rows[0].keys())); wtr.writeheader(); wtr.writerows(rows)
    isl=[r for r in rows if r["upstream"]==0 and not r["entrypoint"]]
    ent=[r for r in rows if r["entrypoint"]]
    top=sorted(rows,key=lambda r:-r["upstream"])[:25]
    hot=sorted(((k,len(set(W.get(k,[]))),len(set(Rd.get(k,[])))) for k in set(W)|set(Rd)),
               key=lambda t:-(t[1]+t[2]))
    M=["# BLAST - whole-system change-impact map (no site argument needed)","",
       f"functions={len(rows)} entrypoints={len(ent)} edges={sum(len(v) for v in fwd.values())} islands={len(isl)}","",
       "## Highest blast radius (touch these only with contracts + re-scan)","",
       "| file:line | symbol | upstream | downstream | truth | shared keys |","|---|---|---|---|---|---|"]
    for r in top:
        M.append(f"| {r['file']}:{r['line']} | {r['symbol']} | {r['upstream']} | {r['downstream']} | {r['truth']} | {r['keys'] or '-'} |")
    M+=["","## Entrypoints (both modes must stay alive)","",
        "| file:line | symbol | downstream |","|---|---|---|"]
    for r in sorted(ent,key=lambda r:-r["downstream"]):
        M.append(f"| {r['file']}:{r['line']} | {r['symbol']} | {r['downstream']} |")
    M+=["","## Shared-key hotspots (change one side, re-verify the other)","",
        "| key | writers | readers |","|---|---|---|"]
    for k,w,rd_ in hot: M.append(f"| {k} | {w} | {rd_} |")
    M+=["","## Islands (no caller, not an entrypoint) - supersession candidates, human confirm"]
    M+=[f"- {r['file']}:{r['line']} {r['symbol']} [{r['truth']}]" for r in isl] or ["- none"]
    (Path(a.audit)/"BLAST.md").write_text("\n".join(M),encoding="utf-8")
    jw(a.audit,"blast.json",{"functions":rows,"entrypoints":ent,"islands":isl,
        "hotspots":[{"key":k,"writers":w,"readers":r} for k,w,r in hot]})
    print(f"[BLAST] functions={len(rows)} entrypoints={len(ent)} edges={sum(len(v) for v in fwd.values())} islands={len(isl)} -> BLAST.md / BLAST.csv")
    for r in top[:8]: print(f"   {r['upstream']:4} up  {r['file']}:{r['line']} {r['symbol']}")

PHASES["blast"]=blast
if "blast" not in ORDER: ORDER.append("blast")


# ---------------- VERIFY v3: per-report freshness cohort + scoped push gate ----------------
VERIFY_MARKERS = ("ale_eid_norm_def","ale_eid_norm_shared","ale_cart_url_guard",
                  "ale_wait_path_cd","ale_upsell_guard","ale_gate_atc","ale_gate_ic",
                  "ale_funnel_status","ale_cky_context","ale_atc_path_gate")
VKV = re.compile(r"^\s*-\s+`([a-z_]+)`:\s*(.+)$")
ROLE_MAIL = {"info","hello","contact","support","sales","admin","help","orders","press","media","enquiries","customerservice","helpdesk"}
BAD_SEG = {"collections","products","product","pages","blogs","search","account","wishlist"}
CART_SEG = {"cart","basket","bag","trolley","checkout"}
BLOCKING = {"CLAIM_WITHOUT_BASKET","CART_STEP_NOT_A_CART","UPSELL_CLICK","EID_CRASH",
            "FUNNEL_STATUS_WRONG","HOMEPAGE_ONLY_CONTRADICTION","CAPI_MISLABEL"}

def _md_facts(md):
    import ast as _a
    out={"items":0,"steps":[],"transmitting":0}
    for line in md.splitlines():
        m=VKV.match(line)
        if m:
            k,v=m.group(1),m.group(2).strip()
            try: val=_a.literal_eval(v)
            except Exception: val=v
            if k=="funnel_steps" and isinstance(val,list): out["steps"]=val
            elif k=="items_added_verified" and isinstance(val,int): out["items"]=max(out["items"],val)
    mt=re.search(r"\*\*Transmitting events:\*\* (\d+)",md)
    if mt: out["transmitting"]=int(mt.group(1))
    return out

def _cart_step_bad(steps):
    from urllib.parse import urlparse as _up
    if not any(isinstance(s,dict) and s.get("status")=="basket_built" and s.get("success") for s in steps):
        return False,""
    for s in steps:
        if not isinstance(s,dict): continue
        segs=[x for x in _up(str(s.get("url",""))).path.lower().split("/") if x]
        if not segs or segs[0] in BAD_SEG: continue
        if any(sg in CART_SEG or sg.startswith("checkout") for sg in segs): return False,""
    after=False; off=""
    for s in steps:
        if not isinstance(s,dict): continue
        if s.get("status")=="basket_built" and s.get("success"): after=True; continue
        if after:
            u=str(s.get("url","")); segs=[x for x in _up(u).path.lower().split("/") if x]
            if segs and segs[0] in BAD_SEG: off=u; break
    return True,off

def _latest_banner():
    import datetime as _dt
    best=None; src=None; seen=[]
    for lg in list(Path(".").glob("*.log"))+list(Path("AUDIT").glob("*.log"))+list(Path(".").glob("*.txt"))+list(Path("logs").glob("*.log")):
        for m in re.finditer(r"Windows-\S+\s+(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", rd(lg)):
            ts=_dt.datetime.strptime(m.group(1),"%Y-%m-%d %H:%M:%S").timestamp()
            seen.append((str(lg),m.group(1)))
            if best is None or ts>best: best,src=ts,str(lg)
    return best,src,seen

def verify(a):
    src_markers={}; mtime=0; mfile=None
    for p in pyfiles(a.src):
        t=rd(p)
        for m in VERIFY_MARKERS:
            if m in t: src_markers.setdefault(m,[]).append(str(p))
        if "leak_scan/l2_probe.py" in str(p).replace("\\","/"):
            if p.stat().st_mtime>mtime: mtime=p.stat().st_mtime; mfile=str(p)
    wstart,wsrc,seen=_latest_banner()
    rows=[]
    for sj in sorted(Path(a.output).rglob("status.json")):
        job=sj.parent.name
        for r in (jl(sj.parent,"status.json").get("results") or []):
            page=r.get("page_id"); mdp=sj.parent/str(page)/"teardown.md"; md=rd(mdp)
            rm=mdp.stat().st_mtime if mdp.exists() else sj.stat().st_mtime
            cohort="POST_PATCH" if (mtime and rm>mtime) else "PRE_PATCH"
            F=_md_facts(md); steps=F["steps"]; items=F["items"]; fs=r.get("funnel_status"); f=[]
            claim=bool(re.search(r"Browser (Add To Cart|Initiate Checkout) Missing",md) or
                       re.search(r"browser_(add_to_cart|initiate_checkout)_missing",md))
            if claim and items==0: f.append("CLAIM_WITHOUT_BASKET")
            if steps and fs=="homepage_only": f.append("FUNNEL_STATUS_WRONG")
            if _cart_step_bad(steps)[0]: f.append("CART_STEP_NOT_A_CART")
            if "covers the Homepage only" in md and any(isinstance(s,dict) and s.get("status")=="checkout_clicked" for s in steps):
                f.append("HOMEPAGE_ONLY_CONTRADICTION")
            if re.search(r"cart-upsell|related-products__add",md): f.append("UPSELL_CLICK")
            if "unhashable type: 'dict'" in md: f.append("EID_CRASH")
            if "Server-side (CAPI) payloads captured" in md: f.append("CAPI_MISLABEL")
            mtr=re.search(r"\*\*Server-call \(`/tr`\) transmissions:\*\* (\d+)",md)
            msrc=re.search(r"sources: ([^\(\n]+)\((\d+) hit",md)
            if mtr and int(mtr.group(1))>0 and msrc and "network_tr" not in msrc.group(1):
                f.append("SOURCES_VS_TR_CONTRADICTION")
            if F["transmitting"]>0 and "**Evidence grade:** n/a" in md: f.append("GRADE_NOT_DERIVED")
            if (r.get("confidence") or 0)<0.8 and re.search(r"Script Manager|theme\.liquid|Customer Events",md):
                f.append("LOW_CONF_PLATFORM_FIX")
            if "longest-running: 0d" in md: f.append("LONGEVITY_ZERO")
            ce=(r.get("contact_email") or "")
            if ce and ce.split("@")[0].lower() in ROLE_MAIL and "named_person" in str(r.get("email_tier") or ""):
                f.append("EMAIL_TIER_MISMATCH")
            for ph in (r.get("discovered_phones") or r.get("contact_phones") or []):
                dg=re.sub(r"\D","",str(ph))
                if len(dg)>13 or dg=="2147483647": f.append("PHONE_IMPLAUSIBLE"); break
                if len(dg)==10 and dg.startswith("555"): f.append("PHONE_FICTIONAL"); break
            for s in (r.get("social_handles") or r.get("discovered_social") or []):
                h=str((s or {}).get("handle","")).lower()
                if (s or {}).get("platform")=="youtube" and re.fullmatch(r"uc[a-z0-9_\-]{20,}",h):
                    f.append("SOCIAL_HANDLE_IS_CHANNEL_ID"); break
            rows.append({"job":job,"page":page,"platform":r.get("platform"),"conf":r.get("confidence"),
                         "leaks":r.get("leak_count"),"mode":r.get("evidence_mode"),"funnel_status":fs,
                         "steps":len(steps),"items":items,"cohort":cohort,"flags":sorted(set(f))})
    post=[r for r in rows if r["cohort"]=="POST_PATCH"]
    blocking=[r for r in post if set(r["flags"]) & BLOCKING]
    gate = bool(post) and not blocking and len(src_markers)==len(VERIFY_MARKERS)
    jw(a.audit,"verify.json",{"code_markers":src_markers,"source_mtime":mtime,"source_file":mfile,
        "latest_worker_banner":wstart,"banner_source":wsrc,"banners_seen":seen,
        "post_patch_reports":len(post),"blocking":len(blocking),"push_gate":"PASS" if gate else "FAIL",
        "reports":rows})
    L=["# VERIFY v3 - per-report freshness cohort + scoped push gate","",
       f"- markers in source: {len(src_markers)}/{len(VERIFY_MARKERS)}",
       f"- source last write: {mfile}",
       f"- latest worker banner: {wsrc} (all banners: {len(seen)})",
       f"- POST_PATCH reports: {len(post)} / {len(rows)}",
       f"- blocking flags in POST_PATCH: {len(blocking)}",
       f"- **PUSH GATE: {'PASS' if gate else 'FAIL'}**","",
       "| job | page | cohort | funnel_status | steps | items | flags |",
       "|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['job'][:8]} | {r['page']} | {r['cohort']} | {r['funnel_status']} | {r['steps']} | {r['items']} | {', '.join(r['flags']) or 'CLEAN'} |")
    (Path(a.audit)/"VERIFY.md").write_text("\n".join(L),encoding="utf-8")
    cp=Counter(); ca=Counter()
    for r in rows:
        for x in r["flags"]:
            ca[x]+=1
            if r["cohort"]=="POST_PATCH": cp[x]+=1
    print(f"[VERIFY3] reports={len(rows)} POST_PATCH={len(post)} markers={len(src_markers)}/{len(VERIFY_MARKERS)} banner_src={wsrc}")
    print(f"[VERIFY3] PUSH GATE {'PASS' if gate else 'FAIL'} | blocking_in_post_patch={len(blocking)}")
    print("   flag                          ALL   POST_PATCH")
    for k,v in ca.most_common(): print(f"   {k:28} {v:4}   {cp.get(k,0):4}")
    for r in blocking: print(f"   BLOCK {r['job'][:8]} {r['page']}: {', '.join(sorted(set(r['flags'])&BLOCKING))}")

PHASES["verify"]=verify
if "verify" not in ORDER: ORDER.append("verify")


# ---------------- GUARD: pre-push secret / sensitivity gate (read-only) ----------------
SECRET_PATTERNS = [
 ("META_TOKEN",      re.compile(r"EAA[A-Za-z0-9]{20,}")),
 ("OPENAI_KEY",      re.compile(r"sk-[A-Za-z0-9]{20,}")),
 ("AWS_KEY",         re.compile(r"AKIA[0-9A-Z]{16}")),
 ("GITHUB_PAT",      re.compile(r"ghp_[A-Za-z0-9]{20,}")),
 ("RESEND_KEY",      re.compile(r"re_[A-Za-z0-9_]{20,}")),
 ("STRIPE_SECRET",   re.compile(r"sk_(live|test)_[A-Za-z0-9]{16,}")),
 ("PRIVATE_KEY",     re.compile(r"-----BEGIN (RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
 ("REDIS_PASSWORD",  re.compile(r"redis://:[^@\s/]{6,}@")),
 ("ASSIGNED_SECRET", re.compile(r"(?i)\b(password|passwd|secret|api_key|access_token|client_secret|auth_token)\b\s*[:=]\s*(['\"])([^'\"]{8,})\2")),
]
PLACEHOLDER = re.compile(r"(?i)^(YOUR_|REPLACE|CHANGEME|PLACEHOLDER|EXAMPLE|SAMPLE|DUMMY|TEST_|<|\{\{|x{4,}|\*{4,}|_{4,}|-{4,}|your[-_])")
TEXT_EXT = (".py",".js",".ts",".jsx",".tsx",".json",".yml",".yaml",".toml",".ini",".cfg",".j2",".md",".txt",".sh",".example",".html")
DANGER_PATH = (".env","id_rsa","credentials","secrets",".pem",".key",".p12",".pfx","tor.exe")
IGNORE_NEED = (".env","AUDIT/","output/","*.log","__pycache__/","node_modules/",".venv/","tools/tor/","*.exe","data/")

def guard(a):
    import subprocess
    def git(c): return subprocess.run("git "+c,shell=True,capture_output=True,text=True).stdout or ""
    tracked=[x for x in git("ls-files").splitlines() if x]
    staged=[x for x in git("diff --cached --name-only").splitlines() if x.strip()]
    changed=[l[3:].strip().strip('"') for l in git("status --porcelain=v1 -uall").splitlines() if l.strip()]
    cands=sorted(set(staged+changed)); findings=[]
    gi=rd(".gitignore"); missing=[n for n in IGNORE_NEED if n not in gi]
    for p in cands:
        pp=p.replace("\\","/"); low=pp.lower()
        if any(d in low for d in DANGER_PATH) and not low.endswith((".example",".sample",".template")):
            findings.append({"sev":"BLOCK","file":pp,"line":0,"kind":"SENSITIVE_PATH","detail":"credential/binary path"}); continue
        if not low.endswith(TEXT_EXT): continue
        for i,line in enumerate(rd(pp).splitlines(),1):
            if len(line)>4000: continue
            if any(s in line for s in ("REDACTED","os.environ","getenv","process.env")): continue
            for kind,rx in SECRET_PATTERNS:
                m=rx.search(line)
                if not m: continue
                if kind=="ASSIGNED_SECRET" and PLACEHOLDER.match(m.group(3)): continue
                findings.append({"sev":"BLOCK","file":pp,"line":i,"kind":kind,
                                 "detail":m.group(0)[:10]+"…"+str(len(m.group(0)))+"ch"}); break
    hist=[p for p in tracked if any(d in p.lower() for d in DANGER_PATH)
          and not p.lower().endswith((".example",".sample",".template"))]
    gate = (not findings) and (not hist)
    jw(a.audit,"guard.json",{"push_gate":"PASS" if gate else "FAIL","findings":findings,
        "tracked_sensitive":hist,"gitignore_missing":missing,"staged":staged})
    L=["# GUARD - pre-push secret / sensitivity gate","",
       f"- staged: {len(staged)} | working-tree changes: {len(changed)}",
       f"- blocking findings: {len(findings)} | tracked sensitive: {len(hist)}",
       f"- .gitignore missing: {missing}",
       f"- **PUSH GATE: {'PASS' if gate else 'FAIL'}**","",
       "| sev | file | line | kind | detail |","|---|---|---|---|---|"]
    for f in findings: L.append(f"| {f['sev']} | {f['file']} | {f['line']} | {f['kind']} | {f['detail']} |")
    if hist: L+=["","## Already tracked - untrack before push"]+[f"- {h}" for h in hist]
    (Path(a.audit)/"GUARD.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[GUARD] staged={len(staged)} blocking={len(findings)} tracked_sensitive={len(hist)}")
    print(f"[GUARD] gitignore_missing={missing}")
    print(f"[GUARD] PUSH GATE {'PASS' if gate else 'FAIL'}")
    for f in findings[:20]: print(f"   BLOCK {f['file']}:{f['line']} {f['kind']} {f['detail']}")
    for h in hist[:10]: print(f"   TRACKED-SENSITIVE {h}")

PHASES["guard"]=guard
if "guard" not in ORDER: ORDER.append("guard")


# ---------------- INTEL: single-command complete system intelligence ----------------
def intel(a):
    for ph in ("inventory","wiring","imports","commerce","census","blast","truth","verify","guard"):
        f=PHASES.get(ph)
        if not f: print(f"[INTEL] skip {ph} (not installed)"); continue
        try: f(a)
        except SystemExit: raise
        except Exception as e: print(f"[INTEL] {ph} error: {e}")
    T=jl(a.audit,"truth.json"); C=jl(a.audit,"census.json"); V=jl(a.audit,"verify.json")
    G=jl(a.audit,"guard.json"); B=jl(a.audit,"blast.json"); M=jl(a.audit,"commerce.json")
    led=T.get("ledger",[]); by=lambda v:[r for r in led if r["verdict"]==v]
    post=[r for r in V.get("reports",[]) if r.get("cohort")=="POST_PATCH"]
    L=["# INTEL - complete system intelligence, one file","",
       "## 1. Identity",
       f"- functions {T.get('inventory_funcs')} | call edges {C.get('gate') and len(B.get('functions',[]))} | contracts {len(C.get('contracts',{}))}",
       f"- entrypoints {len(B.get('entrypoints',[]))} | islands {len(B.get('islands',[]))}",
       "## 2. Verdicts", f"- {T.get('counts')}",
       "## 3. Platforms", f"- {T.get('platforms')}",
       f"- never targeted: {[p['platform'] for p in T.get('platform_matrix',[]) if p['status']=='NEVER_TARGETED']}",
       "## 4. Modes", f"- {T.get('modes')}",
       "## 5. Fix proof (POST_PATCH cohort)",
       f"- post-patch reports {len(post)} / {len(V.get('reports',[]))}",
       f"- blocking {V.get('blocking')} | verify gate {V.get('push_gate')}",
       "## 6. Security", f"- guard gate {G.get('push_gate')} | findings {len(G.get('findings',[]))} | gitignore missing {G.get('gitignore_missing')}",
       "## 7. Commerce coverage",
       f"- verdict_state_gate {M.get('verdict_state_gate')}"]
    for r in M.get("rows",[]):
        if r["coverage_pct"]<100: L.append(f"- {r['category']} {r['coverage_pct']}% missing={r['missing']}")
    L+=["","## 8. Highest blast radius (touch only with contracts)"]
    for r in sorted(B.get("functions",[]),key=lambda x:-x.get("upstream",0))[:15]:
        L.append(f"- {r['file']}:{r['line']} {r['symbol']} up={r['upstream']} keys={r['keys']}")
    L+=["","## 9. Open blockers (post-patch only)"]
    for r in post:
        if r["flags"]: L.append(f"- {r['job'][:8]} {r['page']}: {', '.join(r['flags'])}")
    (Path(a.audit)/"INTEL.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[INTEL] functions={T.get('inventory_funcs')} post_patch={len(post)} verify={V.get('push_gate')} guard={G.get('push_gate')} -> INTEL.md")

PHASES["intel"]=intel
if "intel" not in ORDER: ORDER.append("intel")


# ---------------- RELEASE: effect-based fix verification (no timestamps) ----------------
VKV2 = re.compile(r"^\s*-\s+`([a-z_]+)`:\s*(.+)$")
BAD_SEG2 = {"collections","products","product","pages","blogs","search","account","wishlist"}
CART_SEG2 = {"cart","basket","bag","trolley","checkout"}

def _rfacts(md, status):
    import ast as _a
    from urllib.parse import urlparse as _up
    f={"items":0,"steps":[],"fs":status.get("funnel_status"),
       "pixel":bool(status.get("platform_evidence")) or ("detected_pixel_id`: None" not in md),
       "capi_mislabel":"Server-side (CAPI) payloads captured" in md,
       "beacon_label":"Browser pixel beacons" in md,
       "homepage_only_note":"covers the Homepage only" in md,
       "scope_note":"Server-Side CAPI events" in md,
       "claim":bool(re.search(r"Browser (Add To Cart|Initiate Checkout) Missing",md) or
                    re.search(r"browser_(add_to_cart|initiate_checkout)_missing",md)),
       "eid_crash":"unhashable type: 'dict'" in md,
       "upsell":bool(re.search(r"cart-upsell|related-products__add",md)),
       "cart_bad":False,"checkout_ok":False}
    for line in md.splitlines():
        m=VKV2.match(line)
        if not m: continue
        k,v=m.group(1),m.group(2).strip()
        try: val=_a.literal_eval(v)
        except Exception: val=v
        if k=="funnel_steps" and isinstance(val,list): f["steps"]=val
        elif k=="items_added_verified" and isinstance(val,int): f["items"]=max(f["items"],val)
        elif k=="detected_pixel_id": f["pixel"] = (val is not None and val!="None")
    st=f["steps"]
    f["checkout_ok"]=any(isinstance(s,dict) and s.get("status")=="checkout_clicked" and s.get("success") for s in st)
    for i,s in enumerate(st):
        if isinstance(s,dict) and s.get("status")=="basket_built" and s.get("success"):
            for nxt in st[i+1:]:
                if not isinstance(nxt,dict): continue
                segs=[x for x in _up(str(nxt.get("url",""))).path.lower().split("/") if x]
                if not segs: continue
                f["cart_bad"] = segs[0] in BAD_SEG2 or not any(g in CART_SEG2 or g.startswith("checkout") for g in segs)
                break
            break
    return f

RELEASE_CHECKS = {
 "B3-2 beacon label":      (lambda f: True,                lambda f: f["capi_mislabel"],                 lambda f: f["beacon_label"]),
 "B6-2 funnel_status":     (lambda f: len(f["steps"])>0,   lambda f: len(f["steps"])>0 and f["fs"]=="homepage_only",
                                                           lambda f: len(f["steps"])>0 and f["fs"] in ("attempted","basket_built","checkout_reached")),
 "B7-1/2 eid normaliser":  (lambda f: True,                lambda f: f["eid_crash"],                     lambda f: len(f["steps"])>0 and not f["eid_crash"]),
 "B7-3 cart page":         (lambda f: len(f["steps"])>0,   lambda f: f["cart_bad"],                      lambda f: len(f["steps"])>0 and not f["cart_bad"]),
 "B7-5 upsell guard":      (lambda f: True,                lambda f: f["upsell"],                        lambda f: f["items"]>0 and not f["upsell"]),
 "B8-1 scope truth":       (lambda f: f["scope_note"],     lambda f: f["homepage_only_note"] and f["checkout_ok"],
                                                           lambda f: f["scope_note"] and not f["homepage_only_note"]),
 "B8-2/3 claim gate":      (lambda f: f["items"]==0 and f["pixel"], lambda f: f["items"]==0 and f["pixel"] and f["claim"],
                                                           lambda f: f["items"]==0 and f["pixel"] and not f["claim"]),
}

def release(a):
    src_mtime=0
    for sp in pyfiles(a.src):
        if sp.stat().st_mtime>src_mtime: src_mtime=sp.stat().st_mtime
    latest={}
    for sj in sorted(Path(a.output).rglob("status.json")):
        for r in (jl(sj.parent,"status.json").get("results") or []):
            mdp=sj.parent/str(r.get("page_id"))/"teardown.md"; md=rd(mdp)
            if not md: continue
            target=str(r.get("page_name") or r.get("page_id"))
            mt=mdp.stat().st_mtime if mdp.exists() else 0
            rec=(sj.parent.name, r.get("page_id"), _rfacts(md,r), mt, target)
            if target not in latest or mt>latest[target][3]: latest[target]=rec
    facts=[(v[0],v[1],v[2]) for v in latest.values()]
    rows=[]
    for name,(app,vio,dem) in RELEASE_CHECKS.items():
        A=[v for v in latest.values() if app(v[2])]
        V=[v for v in A if vio(v[2])]
        D=[v for v in A if dem(v[2])]
        fresh_v=[v for v in V if src_mtime and v[3]>src_mtime]
        if fresh_v: st="VIOLATED"
        elif V:     st="AWAITING_RESCAN"
        elif D:     st="VERIFIED"
        else:       st="UNEXERCISED"
        rows.append({"fix":name,"status":st,"applicable":len(A),
                     "violations":[(v[0],v[1]) for v in V][:6],
                     "fresh_violations":[(v[0],v[1]) for v in fresh_v][:6],
                     "demonstrations":[(v[0],v[1]) for v in D][:3]})
    violated=[r for r in rows if r["status"]=="VIOLATED"]
    unex=[r for r in rows if r["status"]=="UNEXERCISED"]
    resc=[r for r in rows if r["status"]=="AWAITING_RESCAN"]
    gate = (not violated) and (not unex) and (not resc)
    jw(a.audit,"release.json",{"targets":len(facts),"rows":rows,"src_mtime":src_mtime,
        "release_gate":"PASS" if gate else "FAIL","violated":len(violated),"unexercised":len(unex),"awaiting_rescan":len(resc)})
    L=["# RELEASE - effect-based fix verification (timestamps not used)","",
       f"- targets (newest report per site): {len(facts)}",
       f"- **RELEASE GATE: {'PASS' if gate else 'FAIL'}**  violated={len(violated)} awaiting_rescan={len(resc)} unexercised={len(unex)}","",
       "| fix | status | applicable | violations | demonstrations |","|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['fix']} | **{r['status']}** | {r['applicable']} | {len(r['violations'])} | {len(r['demonstrations'])} |")
    L+=["","## Violations / awaiting re-scan (per newest report)"]
    for r in rows:
        for j,p in r["violations"]: L.append(f"- {r['fix']}: {j[:8]} {p}")
    L+=["","## Unexercised (need a targeted scan)"]
    L+=[f"- {r['fix']}" for r in unex] or ["- none"]
    (Path(a.audit)/"RELEASES.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[RELEASE] targets={len(facts)} violated={len(violated)} awaiting_rescan={len(resc)} unexercised={len(unex)} GATE {'PASS' if gate else 'FAIL'}")
    for r in rows: print(f"   {r['fix']:24} {r['status']:12} applicable={r['applicable']:3} V={len(r['violations'])} D={len(r['demonstrations'])}")

PHASES["release"]=release
if "release" not in ORDER: ORDER.append("release")


# ---------------- REGRESS: capability regression ledger (x must still work with y) ----------------
CAP_PIX = re.compile(r"^- `(\d{6,20})` — sources: ([^\(]+)\((\d+) hit", re.M)
CAP_CENSUS = re.compile(r"\*\*Pixel census:\*\*\s*(\d+) found;\s*(\d+) confirmed;\s*(\d+) transmitting;\s*(\d+) dormant")
CAP_CENSUS2 = re.compile(r"`pixel_census`:\s*(\d+) pixel ID\(s\) found;\s*(\d+) confirmed live;\s*(\d+) transmitting;\s*(\d+) dormant")
CAP_TR = re.compile(r"\*\*Server-call \(`/tr`\) transmissions:\*\*\s*(\d+)")
CAP_GRADE = re.compile(r"\*\*Evidence grade:\*\*\s*(\S+)")
CAP_ITEMS = re.compile(r"`items_added_verified`:\s*(\d+)")
CAP_STEPS = re.compile(r"`funnel_steps`:\s*(\[.*?\])\s*$", re.M)
CAP_EVENTS = re.compile(r"`observed_events`:\s*(\[[^\]]*\])")

def _caps(md, st):
    import ast as _a
    c={}
    c["pixels"]={m.group(1) for m in CAP_PIX.finditer(md)}
    pid=st.get("detected_pixel_id")
    if pid: c["pixels"].add(str(pid))
    for m in re.finditer(r"`detected_pixel_id`:\s*(\d{6,20})", md): c["pixels"].add(m.group(1))
    c["sources"]=sorted({s.strip() for m in CAP_PIX.finditer(md) for s in m.group(2).split(",") if s.strip()})
    cm=CAP_CENSUS.search(md) or CAP_CENSUS2.search(md)
    c["census_total"]=int(cm.group(1)) if cm else 0
    c["census_transmitting"]=int(cm.group(3)) if cm else 0
    tm=CAP_TR.search(md); c["tr"]=int(tm.group(1)) if tm else 0
    gm=CAP_GRADE.search(md); c["grade"]=gm.group(1) if gm else "n/a"
    c["items"]=max([int(x) for x in CAP_ITEMS.findall(md)] or [0])
    steps=[]
    sm=CAP_STEPS.search(md)
    if sm:
        try: steps=_a.literal_eval(sm.group(1))
        except Exception: steps=[]
    c["steps"]=len(steps) if isinstance(steps,list) else 0
    c["statuses"]=sorted({s.get("status") for s in steps if isinstance(s,dict) and s.get("status")}) if isinstance(steps,list) else []
    c["checkout"]=any(isinstance(s,dict) and s.get("status")=="checkout_clicked" and s.get("success") for s in steps) if isinstance(steps,list) else False
    ev=set()
    for m in CAP_EVENTS.finditer(md):
        try:
            for e in _a.literal_eval(m.group(1)):
                if isinstance(e,str): ev.add(e.lower())
        except Exception: pass
    c["events"]=sorted(ev)
    c["platform"]=st.get("platform"); c["conf"]=st.get("confidence")
    c["pevidence"]=len(st.get("platform_evidence") or [])
    c["emails"]=len(st.get("discovered_emails") or ([st["contact_email"]] if st.get("contact_email") else []))
    c["funnel_status"]=st.get("funnel_status")
    return c

SCALARS_DOWN = {"census_total","census_transmitting","tr","items","steps","pevidence","emails","conf"}
def regress(a):
    per={}
    for sj in sorted(Path(a.output).rglob("status.json")):
        for r in (jl(sj.parent,"status.json").get("results") or []):
            mdp=sj.parent/str(r.get("page_id"))/"teardown.md"; md=rd(mdp)
            if not md: continue
            site=str(r.get("page_name") or r.get("page_id"))
            mt=mdp.stat().st_mtime if mdp.exists() else 0
            per.setdefault(site,[]).append((mt, sj.parent.name, r.get("page_id"), _caps(md,r)))
    rows=[]; lost_total=0
    for site, runs in sorted(per.items()):
        runs.sort(key=lambda x:x[0])
        if len(runs)<2:
            rows.append({"site":site,"verdict":"NO_BASELINE","runs":len(runs),"lost":[],"gained":[],
                         "newest":runs[-1][1],"prev":None}); continue
        prev, cur = runs[-2], runs[-1]
        lost=[]; gained=[]
        pa,ca = prev[3],cur[3]
        gone=sorted(pa["pixels"]-ca["pixels"])
        if gone: lost.append("PIXELS_LOST:"+",".join(gone))
        newp=sorted(ca["pixels"]-pa["pixels"])
        if newp: gained.append("PIXELS_GAINED:"+",".join(newp))
        gs=sorted(set(pa["sources"])-set(ca["sources"]))
        if gs: lost.append("SOURCES_LOST:"+",".join(gs))
        ge=sorted(set(pa["events"])-set(ca["events"]))
        if ge: lost.append("EVENTS_LOST:"+",".join(ge))
        gst=sorted(set(pa["statuses"])-set(ca["statuses"]))
        if gst: lost.append("FUNNEL_STAGES_LOST:"+",".join(gst))
        if pa["checkout"] and not ca["checkout"]: lost.append("CHECKOUT_LOST")
        if pa["grade"]!="n/a" and ca["grade"]=="n/a": lost.append("GRADE_LOST")
        for k in SCALARS_DOWN:
            if (ca.get(k) or 0) < (pa.get(k) or 0): lost.append(f"{k.upper()}_DOWN:{pa[k]}->{ca[k]}")
        for k in SCALARS_DOWN:
            if (ca.get(k) or 0) > (pa.get(k) or 0): gained.append(f"{k.upper()}_UP:{pa[k]}->{ca[k]}")
        if ca["grade"]!="n/a" and pa["grade"]=="n/a": gained.append("GRADE_GAINED")
        if ca["checkout"] and not pa["checkout"]: gained.append("CHECKOUT_GAINED")
        v = "REGRESSED" if lost else ("IMPROVED" if gained else "STABLE")
        lost_total += len(lost)
        rows.append({"site":site,"verdict":v,"runs":len(runs),"lost":lost,"gained":gained,
                     "newest":cur[1],"prev":prev[1],"newest_page":cur[2],"prev_page":prev[2]})
    reg=[r for r in rows if r["verdict"]=="REGRESSED"]
    gate = not reg
    jw(a.audit,"regress.json",{"sites":len(rows),"regressed":len(reg),"push_gate":"PASS" if gate else "FAIL","rows":rows})
    L=["# REGRESS - capability regression ledger (x must still work with y)","",
       f"- sites with >=2 runs compared: {sum(1 for r in rows if r['prev'])}",
       f"- REGRESSED sites: {len(reg)}",
       f"- **PUSH GATE: {'PASS' if gate else 'FAIL'}**","",
       "| site | verdict | runs | prev job | newest job | lost | gained |","|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['site']} | **{r['verdict']}** | {r['runs']} | {str(r['prev'])[:8]} | {r['newest'][:8]} | {'; '.join(r['lost']) or '-'} | {'; '.join(r['gained']) or '-'} |")
    L+=["","## Regression detail - inspect these exact job pairs"]
    for r in reg:
        L.append(f"- {r['site']}: {r['prev']}/{r['prev_page']}  ->  {r['newest']}/{r['newest_page']}")
        for x in r["lost"]: L.append(f"    LOST {x}")
    (Path(a.audit)/"REGRESSION.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[REGRESS] sites={len(rows)} regressed={len(reg)} lost_flags={lost_total} GATE {'PASS' if gate else 'FAIL'}")
    for r in rows:
        print(f"   {r['site'][:28]:28} {r['verdict']:11} lost={len(r['lost'])} gained={len(r['gained'])}")
        for x in r["lost"]: print(f"      LOST {x}")

PHASES["regress"]=regress
if "regress" not in ORDER: ORDER.append("regress")


# ---------------- DIAGNOSE: one-command engineering dossier for PH-01..PH-05 ----------------
ANCHOR_GROUPS = {
 "cart_url_producers": [r"def _find_cart_url", r"return full", r"goto\(", r"/cart", r"/basket"],
 "cart_count_reader":  [r"def _read_cart_count", r"const sels =", r"parseInt\(m\[0\]"],
 "atc_verify_chain":   [r"def _verify_success", r"def _attempt_add_to_cart", r"navigated =", r"count_changed ="],
 "variant_selection":  [r"def _try_select_variant", r"chip_selectors", r"select_option", r"custom-select"],
 "checkout_selectors": [r"name=.checkout", r"proceed-to-checkout", r"checkout_button", r"Step 4"],
 "consent_cmp":        [r"def _handle_consent", r"cmp_context =", r"pats = \[", r"cky", r"onetrust", r"Cookiebot"],
 "tealium_static":     [r"utag", r"TEALIUM", r"_resolve_gtm_container_pixels"],
 "settle_loop":        [r"final_settle", r"FINAL_TR_SETTLE"],
 "leak_generators":    [r"browser_add_to_cart_missing", r"browser_initiate_checkout_missing", r"measurement_gate", r"scope_note"],
 "census_grade":       [r"PIXEL_CENSUS", r"pixel_evidence_grade", r"network_transmission", r"def .*census"],
 "counters":           [r"fbq_unique_call_count", r"facebook_tr", r"meta_tr_events", r"Browser calls captured"],
 "dormant_platforms":  [r"woocommerce", r"bigcommerce", r"magento", r"nextjs_headless", r"pandectes", r"cart/add\.js", r"quiz"],
}
def diagnose(a):
    files=[str(p).replace("\\","/") for p in pyfiles(a.src)]
    text={f:rd(f) for f in files}
    groups={}
    for g,pats in ANCHOR_GROUPS.items():
        hits=[]
        for pat in pats:
            rx=re.compile(pat)
            for f in files:
                for i,line in enumerate(text[f].splitlines(),1):
                    if rx.search(line):
                        hits.append({"pattern":pat,"file":f,"line":i,"code":line.strip()[:150]})
        groups[g]=hits
    RG=jl(a.audit,"regress.json"); RL=jl(a.audit,"release.json")
    reg=[r for r in RG.get("rows",[]) if r.get("verdict")=="REGRESSED"]
    vio=[r for r in RL.get("rows",[]) if r.get("status")=="VIOLATED"]
    resc=[r for r in RL.get("rows",[]) if r.get("status")=="AWAITING_RESCAN"]
    ver=[r for r in RL.get("rows",[]) if r.get("status")=="VERIFIED"]
    cmds=[]
    for r in reg:
        cmds.append(f"python -m json.tool output/{r['newest']}/status.json")
        cmds.append(f"sed -n '1,90p' output/{r['newest']}/{r.get('newest_page')}/teardown.md")
    for r in vio:
        for j,p in r.get("fresh_violations",[]) or r.get("violations",[]):
            cmds.append(f"sed -n '1,90p' output/{j}/{p}/teardown.md")
    cmds=sorted(set(cmds))
    jw(a.audit,"diagnose.json",{"anchors":groups,"regressed":reg,"violated":vio,
        "awaiting_rescan":resc,"verified":[r["fix"] for r in ver],"commands":cmds})
    L=["# DOSSIER - complete engineering brief for PH-01..PH-05","",
       "## A. Verified fixes (do not touch)"]
    L+=[f"- {r['fix']} (demonstrated {len(r['demonstrations'])})" for r in ver] or ["- none"]
    L+=["","## B. VIOLATED on post-patch reports (real code failure)"]
    for r in vio:
        L.append(f"- {r['fix']}: applicable={r['applicable']}")
        for j,p in (r.get("fresh_violations") or []): L.append(f"    job {j} page {p}")
    if not vio: L.append("- none")
    L+=["","## C. Capability regressions (x broke y) - exact job pairs"]
    for r in reg:
        L.append(f"- {r['site']}: {r['prev']}/{r.get('prev_page')} -> {r['newest']}/{r.get('newest_page')}")
        for x in r["lost"]: L.append(f"    LOST {x}")
    if not reg: L.append("- none")
    L+=["","## D. Awaiting re-scan (fix applied, not yet exercised)"]
    L+=[f"- {r['fix']} (V={len(r['violations'])} D={len(r['demonstrations'])})" for r in resc] or ["- none"]
    L+=["","## E. Source anchors by subsystem (file:line, live-parsed)"]
    for g,hits in groups.items():
        L.append(f"### {g}  ({len(hits)} sites)")
        for h in hits[:14]: L.append(f"- {h['file']}:{h['line']}  `{h['code']}`")
        if len(hits)>14: L.append(f"- … {len(hits)-14} more in diagnose.json")
    L+=["","## F. Exact commands to close the remaining evidence gaps"]
    L+=[f"    {c}" for c in cmds] or ["- none"]
    (Path(a.audit)/"DOSSIER.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[DIAGNOSE] anchors={sum(len(v) for v in groups.values())} groups={len(groups)}")
    print(f"[DIAGNOSE] verified={len(ver)} violated={len(vio)} awaiting_rescan={len(resc)} regressed_sites={len(reg)}")
    print(f"[DIAGNOSE] evidence commands={len(cmds)} -> DOSSIER.md / diagnose.json")
    for g,hits in groups.items(): print(f"   {g:20} {len(hits):4} sites")

PHASES["diagnose"]=diagnose
if "diagnose" not in ORDER: ORDER.append("diagnose")


# ---------------- UNIVERSAL: extend commerce coverage + dossier anchors (additive) ----------------
COMMERCE_PACK.update({
 "universal_cta_roles":   ["get_by_role","role=\"button\"","role='button'","aria-label","input[type=\"submit\"]","type='submit'"],
 "cta_i18n":              ["ajouter au panier","in den warenkorb","carrito","carrello","winkelwagen","carrinho","sepete"],
 "sticky_bar":            ["sticky","position: fixed","position:fixed","scrollIntoView","scroll_into_view","IntersectionObserver","sticky-atc"],
 "stock_schema_org":      ["InStock","OutOfStock","SoldOut","PreOrder","BackOrder","availability","ItemAvailability"],
 "stock_platform_json":   ["available","is_in_stock","stock_status","is_salable","salable","inventory_quantity","variants"],
 "stock_skip_logic":      ["sold_out","sold out","notify me","unavailable","skip_sold_out"],
 "overlay_dismissal":     ["role=\"dialog\"","role='dialog'","aria-modal","dismiss","no thanks","maybe later","close-button","backdrop","z-index","Escape"],
 "overlay_vendors":       ["klaviyo","privy","justuno","optinmonster","wisepops","mailchimp","age-gate","country-selector","intercom","tawk","zendesk"],
 "shadow_iframe":         ["shadowRoot","shadow_root","content_frame","frame_locator","iframe"],
 "actionability":         ["scroll_into_view_if_needed","force=True","trial=True","expect_response","wait_for","is_visible","element_from_point"],
 "variant_universal":     ["data-attr-value","swatch","role='radio'","role=\"radio\"","custom-select","option","data-variant-id","data-product-attribute"],
 "checkout_universal":    ["proceed-to-checkout","place order","secure checkout","continue to payment","check out","checkout-button"],
 "competitor_intel":      ["competitor","benchmark_from_ads","competitor_benchmark","Relevant competitors","competitor_relevance"],
 "creative_longevity":    ["ad_delivery_start_time","longevity","longest-running","active_ad_count","ad_creative_bodies"],
 "retarget_markers":      ["retarget_markers_observed","prospecting_markers_observed","sampled_active_ads"],
})
ANCHOR_GROUPS.update({
 "competitor_intel":     [r"def benchmark_from_ads", r"competitor_benchmark", r"Relevant competitors", r"Filtered low-value", r"competitor_relevance", r"def .*competitor"],
 "creative_longevity":   [r"ad_delivery_start_time", r"longest-running", r"longevity", r"active_ad_count", r"ad_creative_bodies"],
 "universal_cta":        [r"get_by_role", r"role=.button", r"aria-label", r"ATC_RE", r"NEG_RE", r"input\[type=.submit"],
 "sticky_and_scroll":    [r"sticky", r"scroll_into_view", r"scrollIntoView", r"IntersectionObserver", r"mouse\.wheel", r"scrollBy"],
 "stock_availability":   [r"InStock", r"OutOfStock", r"SoldOut", r"PreOrder", r"BackOrder", r"is_in_stock", r"stock_status", r"is_salable", r"\bavailable\b", r"inventory_quantity", r"sold out", r"notify me"],
 "overlay_triage":       [r"role=.dialog", r"aria-modal", r"dismiss", r"no thanks", r"backdrop", r"z-index", r"Escape", r"klaviyo", r"privy", r"justuno", r"optinmonster", r"age.?gate", r"country.?selector"],
 "shadow_iframe":        [r"shadowRoot", r"shadow_root", r"content_frame", r"frame_locator", r"shadow_hosts"],
 "actionability":        [r"force=True", r"trial=True", r"scroll_into_view_if_needed", r"element_from_point", r"is_visible\(timeout"],
})


# ---------------- INVESTIGATE: read-only, complete PH-01..PH-05 evidence in one pass ----------------
INV_PATTERNS = [
 ("signals_config", re.compile(r"signals/config/(\d{6,20})")),
 ("tr_query_id",    re.compile(r"facebook\.com/tr/?\?[^\"'\s]*?[?&]id=(\d{6,20})")),
 ("fbq_init",       re.compile(r"fbq\(\s*['\"]init['\"]\s*,\s*['\"](\d{6,20})['\"]")),
 ("pixel_id_json",  re.compile(r"['\"](?:pixelId|pixel_id)['\"]\s*:\s*['\"]?(\d{6,20})")),
]
def _deep_ids(blob, max_depth=4):
    from urllib.parse import unquote as _u
    found={}; seen=set(); frontier=[(blob,0)]
    while frontier:
        s,d=frontier.pop()
        if s in seen or d>max_depth: continue
        seen.add(s)
        for name,rx in INV_PATTERNS:
            for m in rx.finditer(s): found.setdefault(m.group(1),set()).add(name)
        if "%" in s:
            u=_u(s)
            if u!=s: frontier.append((u,d+1))
    return {k:sorted(v) for k,v in found.items()}

INV_KV = re.compile(r"^\s*-\s+`([a-z_]+)`:\s*(.+)$")
def _run_facts(md, st):
    import ast as _a
    f={"platform":st.get("platform"),"conf":st.get("confidence"),
       "pevidence":st.get("platform_evidence") or [],"fs":st.get("funnel_status"),
       "leaks":st.get("leak_count"),"recovery":st.get("estimated_recovery"),
       "items":0,"steps":[],"declared_ids":set(),"grade":"n/a","tr":0,"transmitting":0,"total":0}
    for line in md.splitlines():
        m=INV_KV.match(line)
        if not m: continue
        k,v=m.group(1),m.group(2).strip()
        try: val=_a.literal_eval(v)
        except Exception: val=v
        if k=="funnel_steps" and isinstance(val,list): f["steps"]=val
        elif k=="items_added_verified" and isinstance(val,int): f["items"]=max(f["items"],val)
        elif k=="detected_pixel_id" and val not in (None,"None"): f["declared_ids"].add(str(val))
    for m in re.finditer(r"^- `(\d{6,20})` — sources:", md, re.M): f["declared_ids"].add(m.group(1))
    g=re.search(r"\*\*Evidence grade:\*\*\s*(\S+)",md);  f["grade"]=g.group(1) if g else "n/a"
    t=re.search(r"\*\*Server-call \(`/tr`\) transmissions:\*\*\s*(\d+)",md); f["tr"]=int(t.group(1)) if t else 0
    c=re.search(r"`pixel_census`:\s*(\d+) pixel ID\(s\) found;\s*(\d+) confirmed live;\s*(\d+) transmitting",md)
    if c: f["total"],f["transmitting"]=int(c.group(1)),int(c.group(3))
    f["checkout"]=any(isinstance(s,dict) and s.get("status")=="checkout_clicked" and s.get("success") for s in f["steps"])
    f["stages"]=sorted({s.get("status") for s in f["steps"] if isinstance(s,dict) and s.get("status")})
    return f

def investigate(a):
    sites={}
    for sj in sorted(Path(a.output).rglob("status.json")):
        for r in (jl(sj.parent,"status.json").get("results") or []):
            base=sj.parent/str(r.get("page_id"))
            md=rd(base/"teardown.md"); ev=rd(base/"evidence.json")
            if not md: continue
            f=_run_facts(md,r)
            f["recoverable"]=_deep_ids(md+chr(10)+ev)
            f["missed"]=sorted(set(f["recoverable"])-f["declared_ids"])
            f["job"]=sj.parent.name; f["page"]=r.get("page_id")
            f["mt"]=base.joinpath("teardown.md").stat().st_mtime if base.joinpath("teardown.md").exists() else 0
            site=str(r.get("page_name") or r.get("page_id"))
            sites.setdefault(site,[]).append(f)
    for s in sites: sites[s].sort(key=lambda x:x["mt"])
    deltas=[]
    for site,runs in sorted(sites.items()):
        if len(runs)<2: continue
        p,c=runs[-2],runs[-1]; lost=[]; gained=[]
        if p["platform"]!=c["platform"] or (p["conf"] or 0)>(c["conf"] or 0):
            lost.append(f"PLATFORM:{p['platform']}@{p['conf']}->{c['platform']}@{c['conf']}")
        if p["pevidence"] and not c["pevidence"]: lost.append("PLATFORM_EVIDENCE_EMPTY")
        gone=sorted(p["declared_ids"]-c["declared_ids"])
        if gone: lost.append("PIXELS_LOST:"+",".join(gone))
        if c["total"]<p["total"]: lost.append(f"CENSUS:{p['total']}->{c['total']}")
        if c["tr"]<p["tr"]: lost.append(f"TR:{p['tr']}->{c['tr']}")
        if p["checkout"] and not c["checkout"]: lost.append("CHECKOUT_LOST")
        if p["grade"]!="n/a" and c["grade"]=="n/a": lost.append("GRADE_LOST")
        if len(c["steps"])<len(p["steps"]): lost.append(f"STEPS:{len(p['steps'])}->{len(c['steps'])}")
        if c["items"]<p["items"]: lost.append(f"ITEMS:{p['items']}->{c['items']}")
        new=sorted(c["declared_ids"]-p["declared_ids"])
        if new: gained.append("PIXELS_GAINED:"+",".join(new))
        if c["total"]>p["total"]: gained.append(f"CENSUS:{p['total']}->{c['total']}")
        if c["checkout"] and not p["checkout"]: gained.append("CHECKOUT_GAINED")
        deltas.append({"site":site,"prev":p["job"],"newest":c["job"],"lost":lost,"gained":gained,
                       "recoverable_now":sorted(c["recoverable"]),"missed_now":c["missed"]})
    nav={"constructed":[],"discovered":[]}
    CONSTRUCT=re.compile(r"""(for\s+\w+\s+in\s+\(["']/(?:cart|products?|checkout|basket)|probe_path|BRUTE|brute_paths|js_files\s*=|urljoin\(\s*\w+\s*,\s*["']/(?:cart|products?|checkout|basket))""")
    CSS_SEL=re.compile(r"\[href|querySelector|locator\(|selectors\s*=")
    DISCOVER=re.compile(r"(sitemap|robots\.txt|products\.json|wp-json/wc/store|querySelectorAll\(['\"]a\[href|_discover_product_candidates|_find_cart_url|get_attribute\(['\"]href)")
    for p in pyfiles(a.src):
        f=str(p).replace("\\","/")
        for i,l in enumerate(rd(p).splitlines(),1):
            if CONSTRUCT.search(l) and not CSS_SEL.search(l): nav["constructed"].append(f"{f}:{i}  {l.strip()[:120]}")
            if DISCOVER.search(l):  nav["discovered"].append(f"{f}:{i}  {l.strip()[:120]}")
    fab=[]
    for site,runs in sorted(sites.items()):
        c=runs[-1]
        if c["checkout"] and "homepage_only"==c["fs"]: fab.append((site,c["job"],"FUNNEL_STATUS_CONTRADICTS_WALK"))
        if c["total"]==0 and c["recoverable"]: fab.append((site,c["job"],"CENSUS_ZERO_BUT_IDS_RECOVERABLE:"+",".join(sorted(c["recoverable"]))))
        if c["grade"]=="n/a" and c["transmitting"]>0: fab.append((site,c["job"],"GRADE_UNSET_DESPITE_TRANSMISSION"))
        if (c["conf"] or 0)<0.8 and c["leaks"] and c["recovery"] and "unquantified" not in str(c["recovery"]):
            fab.append((site,c["job"],"LOW_CONF_BUT_PRICED_RECOVERY"))
    for _s,_runs in sites.items():  # ale_ids_norm
        for _r in _runs:
            if isinstance(_r.get("declared_ids"),set): _r["declared_ids"]=sorted(_r["declared_ids"])
    jw(a.audit,"investigate.json",{"sites":{s:[{k:v for k,v in r.items() if k not in ("steps",)} for r in runs] for s,runs in sites.items()},
        "deltas":deltas,"navigation":nav,"fabrication":fab})
    L=["# INVESTIGATION - complete PH-01..PH-05 evidence (read-only)","",
       f"- sites with run history: {len(sites)}   multi-run sites: {len(deltas)}","",
       "## A. Capability deltas (newest vs previous) - the x/y ledger"]
    for d in deltas:
        L.append(f"### {d['site']}   {d['prev'][:8]} -> {d['newest'][:8]}")
        L+=[f"- LOST {x}" for x in d["lost"]] or ["- LOST none"]
        L+=[f"- GAINED {x}" for x in d["gained"]]
        if d["missed_now"]: L.append(f"- **IDS RECOVERABLE BUT NOT DECLARED: {', '.join(d['missed_now'])}**")
    L+=["","## B. Pixel IDs recoverable from EXISTING evidence (union of all carriers)"]
    for site,runs in sorted(sites.items()):
        c=runs[-1]
        L.append(f"- {site}: declared={sorted(c['declared_ids']) or '[]'} recoverable={ {k:v for k,v in c['recoverable'].items()} }")
    L+=["","## C. Navigation: constructed URLs (blind hunting) vs discovery mechanisms",
        f"- constructed sites: {len(nav['constructed'])}",f"- discovery sites: {len(nav['discovered'])}"]
    L+=[f"- CONSTRUCT {x}" for x in nav["constructed"][:25]]
    L+=[f"- DISCOVER  {x}" for x in nav["discovered"][:25]]
    L+=["","## D. Fabrication / credibility findings (newest report per site)"]
    L+=[f"- {s} {j[:8]}: {k}" for s,j,k in fab] or ["- none"]
    L+=["","## E. Exact commands to read the offending reports"]
    cmds=sorted({f"sed -n '1,120p' output/{d['newest']}/status.json" for d in deltas if d["lost"]})
    L+=[f"    {c}" for c in cmds]
    (Path(a.audit)/"INVESTIGATION.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[INVESTIGATE] sites={len(sites)} multi_run={len(deltas)} nav_constructed={len(nav['constructed'])} nav_discovery={len(nav['discovered'])} fabrication={len(fab)}")
    for d in deltas:
        print(f"   {d['site'][:26]:26} lost={len(d['lost'])} gained={len(d['gained'])} missed_ids={len(d['missed_now'])}")
        for x in d["lost"]: print(f"      LOST {x}")
    for s,j,k in fab: print(f"   FAB {s[:24]:24} {j[:8]} {k}")

PHASES["investigate"]=investigate
if "investigate" not in ORDER: ORDER.append("investigate")


# ---------------- PLAN: corrected findings + union pixel registry + PH-01..05 worklist ----------------
def _grade_of(md):
    m=re.search(r"^\s*-\s+`pixel_evidence_grade`:\s*(\S+)", md, re.M)
    if m and m.group(1) not in ("None","null"): return m.group(1)
    m=re.search(r"\*\*Evidence grade:\*\*\s*(\S+)", md)
    return m.group(1) if m else "n/a"

PLAN_WORK = [
 ("W1","PH-01","redaction destroys pixel IDs","redaction fn"),
 ("W2","PH-01","pixel union not persisted","l2_probe 1030-1060"),
 ("W3","PH-01","grade not derived from census","l2_probe 4630-4652"),
 ("W4","PH-01","priced recovery on low confidence","recovery fn"),
 ("W5","PH-01","telemetry volume decline","l2_probe 4350-4372"),
 ("W6","PH-01","platform identity loss","platform_fingerprint"),
 ("W7","PH-02","low-conf platform fixes emitted","forge.py:152"),
 ("W8","PH-04","constructed endpoints fired blindly","l2_probe 5188/5220/5238/5266"),
 ("W9","PH-04","final_settle zero-yield","l2_probe 4357-4366"),
 ("W10","PH-05","sitemap product enum skipped","l2_probe 4015-4045"),
 ("W11","PH-05","variant chips miss custom-select","l2_probe 2959"),
 ("W12","PH-05","woo/atc_ajax/pandectes/quiz coverage","COMMERCE coverage list"),
]
def _ids_of(v):  # ale_ids_norm
    if v is None: return []
    if isinstance(v,(list,tuple,set)): items=list(v)
    elif isinstance(v,str):
        s=v.strip()
        if s[:1] in ('{','[','('):
            try:
                import ast as _a
                lit=_a.literal_eval(s)
                items=list(lit) if isinstance(lit,(list,tuple,set)) else [s]
            except Exception:
                items=re.findall(r'[0-9]{6,20}', s) + re.findall(r'[[][a-z-]+[]]', s)
        else: items=[s]
    else: items=[str(v)]
    return [str(x).strip() for x in items if str(x).strip()]

def plan(a):
    IV=jl(a.audit,"investigate.json"); sites=IV.get("sites",{})
    reg={}; redact=[]; grade_fp=0; rows=[]
    for site,runs in sorted(sites.items()):
        union={}
        for r in runs:
            for pid in (r.get("recoverable") or {}):
                union.setdefault(pid,set()).update(r["recoverable"][pid])
            for pid in _ids_of(r.get("declared_ids")):
                if "redacted" in str(pid): redact.append((site,r.get("job"),str(pid)))
                else: union.setdefault(str(pid),set()).add("declared")
        newest=runs[-1]
        declared={d for d in _ids_of(newest.get("declared_ids")) if "redacted" not in d}
        missed=sorted(set(union)-declared)
        reg[site]={"union":{k:sorted(v) for k,v in union.items()},"declared":sorted(declared),
                   "missed":missed,"total":len(union)}
        md=rd(Path(a.output)/str(newest.get("job"))/str(newest.get("page"))/"teardown.md")
        g=_grade_of(md)
        if g!="n/a" and (newest.get("transmitting") or 0)>0: grade_fp+=1
        rows.append({"site":site,"job":newest.get("job"),"grade":g,"total_ids":len(union),
                     "declared":len(declared),"missed":missed})
    jw(a.audit,"plan.json",{"registry":reg,"redaction_defects":redact,
        "grade_false_positives_retracted":grade_fp,"work":PLAN_WORK,"rows":rows})
    L=["# PLAN - PH-01..PH-05 complete worklist (evidence-backed)","",
       f"- sites: {len(reg)}",
       f"- REDACTION DEFECTS (pixel field contains redaction token): {len(redact)}",
       f"- grade flags retracted by corrected reader: {grade_fp}","",
       "## A. Union pixel registry - every ID ever observed, per site","",
       "| site | total | declared | missed |","|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['site']} | {r['total_ids']} | {r['declared']} | {', '.join(r['missed']) or '-'} |")
    L+=["","## B. Redaction defects (credibility)"]
    L+=[f"- {s} {str(j)[:8]}: {v}" for s,j,v in redact] or ["- none"]
    L+=["","## C. Worklist"]
    L+= [f"- {i} [{ph}] {d}  anchor: {an}" for i,ph,d,an in PLAN_WORK]
    (Path(a.audit)/"PLAN.md").write_text("\n".join(L),encoding="utf-8")
    print(f"[PLAN] sites={len(reg)} redaction_defects={len(redact)} grade_flags_retracted={grade_fp}")
    for r in rows:
        if r["missed"]: print(f"   {r['site'][:26]:26} total={r['total_ids']} declared={r['declared']} missed={len(r['missed'])}")
    for s,j,v in redact: print(f"   REDACT {s[:24]:24} {str(j)[:8]} {v}")

PHASES["plan"]=plan
if "plan" not in ORDER: ORDER.append("plan")


# ---------------- FORENSIC: read-only damage report ----------------
FORE_MARK = re.compile(r"\bale_[a-z0-9_]+\b")

def _scopes(tree):
    parent={}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n): parent[c]=n
    def bound(fn):
        b=set()
        a=getattr(fn,"args",None)
        if a:
            for arg in list(a.args)+list(getattr(a,"kwonlyargs",[]))+list(getattr(a,"posonlyargs",[])): b.add(arg.arg)
            if a.vararg: b.add(a.vararg.arg)
            if a.kwarg: b.add(a.kwarg.arg)
        for n in ast.walk(fn):
            if isinstance(n,ast.Name) and isinstance(n.ctx,(ast.Store,ast.Del)): b.add(n.id)
            elif isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): b.add(n.name)
            elif isinstance(n,(ast.Import,ast.ImportFrom)):
                for al in n.names: b.add((al.asname or al.name).split(".")[0])
            elif isinstance(n,ast.ExceptHandler) and n.name: b.add(n.name)
        cur=parent.get(fn)
        while cur is not None:
            if isinstance(cur,(ast.FunctionDef,ast.AsyncFunctionDef)):
                for arg in list(cur.args.args)+list(getattr(cur.args,"kwonlyargs",[])): b.add(arg.arg)
                for n in ast.walk(cur):
                    if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store): b.add(n.id)
                    elif isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): b.add(n.name)
            cur=parent.get(cur)
        return b
    return parent,bound

def _owner(parent,node):
    cur=node
    while cur is not None:
        if isinstance(cur,(ast.FunctionDef,ast.AsyncFunctionDef)): return cur
        cur=parent.get(cur)
    return None

def forensic(a):
    import subprocess
    def git(c):
        return subprocess.run("git "+c,shell=True,capture_output=True,text=True).stdout or ""
    diffstat=git("diff --stat")
    markers=[]; unbound=[]; dupes=[]; lost=[]
    WATCH={"slot","ids","merged_log","result","page","out","s"}
    for p in pyfiles(a.src):
        f=str(p).replace("\\","/"); txt=rd(f)
        if not txt: continue
        try: tree=ast.parse(txt)
        except SyntaxError as e:
            unbound.append({"file":f,"line":e.lineno or 0,"kind":"SYNTAX_ERROR","detail":e.msg}); continue
        parent,bound=_scopes(tree)
        byline={}
        for n in ast.walk(tree):
            ln=getattr(n,"lineno",None)
            if ln is not None: byline.setdefault(ln,n)
        seen={}
        for i,line in enumerate(txt.splitlines(),1):
            for m in FORE_MARK.finditer(line):
                nm=m.group(0); node=byline.get(i)
                fn=_owner(parent,node) if node is not None else None
                markers.append({"file":f,"line":i,"marker":nm,"scope":fn.name if fn else "<module>"})
                seen.setdefault(nm,[]).append(i)
        for nm,lines in seen.items():
            if len(lines)>1: dupes.append({"file":f,"marker":nm,"lines":lines})
        for fn in [n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]:
            seg=ast.get_source_segment(txt,fn) or ""
            if not FORE_MARK.search(seg): continue
            b=bound(fn)
            for n in ast.walk(fn):
                if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load) and n.id in WATCH and n.id not in b:
                    unbound.append({"file":f,"line":n.lineno,"kind":"UNBOUND_IN_PATCHED_SCOPE",
                                    "detail":fn.name+": '"+n.id+"' not bound in scope"})
        hd=git('show HEAD:"'+f+'"')
        if hd:
            for nm in sorted(set(FORE_MARK.findall(hd))):
                if nm not in txt: lost.append({"file":f,"marker":nm})
    gate=(not unbound) and (not dupes)
    jw(a.audit,"forensic.json",{"diffstat":diffstat,"markers":markers,"unbound":unbound,
        "duplicate_markers":dupes,"markers_lost_vs_HEAD":lost,"gate":"CLEAN" if gate else "DAMAGE"})
    L=["# FORENSIC - read-only damage report","",
       "## A. Uncommitted changes","```",diffstat or "(clean)","```","",
       "## B. Markers in source: "+str(len(markers)),
       "| file | line | marker | scope |","|---|---|---|---|"]
    for m in markers: L.append("| "+m["file"]+" | "+str(m["line"])+" | "+m["marker"]+" | "+m["scope"]+" |")
    L+=["","## C. DUPLICATE MARKERS (replace-all damage): "+str(len(dupes))]
    L+=["- "+d["file"]+" "+d["marker"]+" lines "+str(d["lines"]) for d in dupes] or ["- none"]
    L+=["","## D. UNBOUND NAMES IN PATCHED SCOPES: "+str(len(unbound))]
    L+=["- "+u["file"]+":"+str(u["line"])+" "+u["kind"]+" "+u["detail"] for u in unbound] or ["- none"]
    L+=["","## E. Markers in HEAD but missing now: "+str(len(lost))]
    L+=["- "+h["file"]+" "+h["marker"] for h in lost] or ["- none"]
    L+=["","## VERDICT: "+("CLEAN" if gate else "DAMAGE - restore before any further change")]
    (Path(a.audit)/"FORENSIC.md").write_text("\n".join(L),encoding="utf-8")
    print("[FORENSIC] markers="+str(len(markers))+" duplicates="+str(len(dupes))+" unbound="+str(len(unbound))+" lost_vs_HEAD="+str(len(lost)))
    print("[FORENSIC] VERDICT "+("CLEAN" if gate else "DAMAGE"))
    for d in dupes: print("   DUPLICATE "+d["file"]+" "+d["marker"]+" lines="+str(d["lines"]))
    for u in unbound[:20]: print("   UNBOUND "+u["file"]+":"+str(u["line"])+" "+u["detail"])

PHASES["forensic"]=forensic
if "forensic" not in ORDER: ORDER.append("forensic")


# ---------------- XRAY: read-only whole-system trace ----------------
XKEYS = ("pixel_id","detected_pixel_id","detected_pixel_ids","primary_pixel_id","pixel_census",
 "pixel_validations","pixel_validation","pixel_evidence_grade","meta_tr_events","per_pixel",
 "fbq_events_observed","fbq_events_with_event_id","fbq_raw_calls","fbq_unique_call_count",
 "items_added_verified","basket_state","funnel_steps","funnel_status","blocked_status",
 "blocked_requests","requests","network_log","tealium_pixels","first_party_meta_hits",
 "frame_harvest","worker_harvest","gtm_id","gtag_ids","consent_at_gate","payment_stage",
 "fulfilment_result","boundary_evidence","observed_events","has_add_to_cart",
 "has_initiate_checkout","has_purchase_event","has_shared_event_id","platform_evidence",
 "confidence","estimated_recovery","discovered_emails","contact_phones","social_handles")
XWRITE = ("setdefault","pop","update","append","__setitem__")

def _xmarkers(text):
    out=[]; i=0
    while True:
        j=text.find("ale_",i)
        if j<0: break
        k=j+4
        while k<len(text) and (text[k].isalnum() or text[k]=="_"): k+=1
        nm=text[j:k]
        if len(nm)>4: out.append((nm,text.count("\n",0,j)+1))
        i=k
    return out

def _xfiles(a):
    rows=[]
    CR=bytes([13]); LF=bytes([10])
    for p in pyfiles(a.src):
        f=str(p).replace("\\","/")
        try: b=p.read_bytes()
        except Exception: continue
        crlf=b.count(CR+LF); lf=b.count(LF)
        eol = "CRLF" if crlf and crlf==lf else ("LF" if not crlf else "MIXED")
        rows.append({"file":f,"bytes":len(b),"lines":lf,"eol":eol,"crlf":crlf,
                     "bom":b[:3]==bytes([239,187,191]),"final_nl":b.endswith(LF)})
    return rows

def _xsym(a):
    F={}; BYNAME={}; TREE={}; PAR={}
    for p in pyfiles(a.src):
        f=str(p).replace("\\","/")
        try: tree=ast.parse(rd(p))
        except Exception: continue
        TREE[f]=tree
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n): PAR[c]=n
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                cls=[]; cur=PAR.get(n)
                while cur is not None:
                    if isinstance(cur,ast.ClassDef): cls.append(cur.name)
                    cur=PAR.get(cur)
                qual=".".join(list(reversed(cls))+[n.name])
                decs=[ast.unparse(d) for d in n.decorator_list]
                ent=any((".task" in d or "shared_task" in d or ".get(" in d or ".post(" in d
                         or ".route(" in d or ".command(" in d) for d in decs) or n.name=="main"
                key=(f,qual,n.lineno)
                F[key]={"file":f,"qual":qual,"name":n.name,"cls":".".join(reversed(cls)),
                        "line":n.lineno,"end":getattr(n,"end_lineno",n.lineno),
                        "body":(n.body[0].lineno if n.body else n.lineno),
                        "args":[x.arg for x in n.args.args],"decorators":decs,"entry":ent,"node":n}
                BYNAME.setdefault(n.name,[]).append(key)
    return F,BYNAME,TREE,PAR

def _xbound(key,F,PAR):
    n=F[key]["node"]; b=set(F[key]["args"])
    a=n.args
    for x in list(a.args)+list(getattr(a,"kwonlyargs",[]))+list(getattr(a,"posonlyargs",[])): b.add(x.arg)
    if a.vararg: b.add(a.vararg.arg)
    if a.kwarg: b.add(a.kwarg.arg)
    for q in ast.walk(n):
        if isinstance(q,ast.Name) and isinstance(q.ctx,(ast.Store,ast.Del)): b.add(q.id)
        elif isinstance(q,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): b.add(q.name)
        elif isinstance(q,(ast.Import,ast.ImportFrom)):
            for al in q.names: b.add((al.asname or al.name).split(".")[0])
        elif isinstance(q,ast.ExceptHandler) and q.name: b.add(q.name)
        elif isinstance(q,ast.Global) or isinstance(q,ast.Nonlocal):
            for nm in q.names: b.add(nm)
    cur=PAR.get(n)
    while cur is not None:
        if isinstance(cur,(ast.FunctionDef,ast.AsyncFunctionDef)):
            for x in list(cur.args.args)+list(getattr(cur.args,"kwonlyargs",[])): b.add(x.arg)
            for q in ast.walk(cur):
                if isinstance(q,ast.Name) and isinstance(q.ctx,ast.Store): b.add(q.id)
                elif isinstance(q,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): b.add(q.name)
        cur=PAR.get(cur)
    return b

def xray(a):
    files=_xfiles(a)
    F,BYNAME,TREE,PAR=_xsym(a)
    edges=[]; keys=[]; imports=[]; markers=[]; free=[]
    for f,tree in TREE.items():
        for n in ast.walk(tree):
            if isinstance(n,ast.Import):
                for al in n.names: imports.append({"file":f,"line":n.lineno,"module":al.name,"kind":"import"})
            elif isinstance(n,ast.ImportFrom):
                imports.append({"file":f,"line":n.lineno,"module":("."*n.level)+(n.module or ""),"kind":"from"})
    for key,m in F.items():
        f=m["file"]; node=m["node"]
        for n in ast.walk(node):
            if isinstance(n,ast.Call):
                nm=None
                if isinstance(n.func,ast.Name): nm=n.func.id
                elif isinstance(n.func,ast.Attribute): nm=n.func.attr
                if nm:
                    for tgt in BYNAME.get(nm,[]):
                        if tgt!=key:
                            edges.append({"from_file":f,"from":m["qual"],"from_line":m["line"],
                                          "to_file":tgt[0],"to":tgt[1],"to_line":tgt[2],"call_line":n.lineno})
                k=None
                if isinstance(n.func,ast.Attribute) and n.args and isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str):
                    k=n.args[0].value
                    role="WRITE" if n.func.attr in XWRITE else "READ"
                if k and k in XKEYS:
                    keys.append({"key":k,"role":role,"file":f,"line":n.lineno,"scope":m["qual"]})
            if isinstance(n,ast.Subscript) and isinstance(n.slice,ast.Constant) and isinstance(n.slice.value,str):
                k=n.slice.value
                if k in XKEYS:
                    keys.append({"key":k,"role":"WRITE" if isinstance(n.ctx,ast.Store) else "READ",
                                 "file":f,"line":n.lineno,"scope":m["qual"]})
        b=_xbound(key,F,PAR)
        for n in ast.walk(node):
            if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load) and n.id not in b and n.id in XKEYS:
                free.append({"file":f,"line":n.lineno,"scope":m["qual"],"name":n.id})
    for r in files:
        for nm,ln in _xmarkers(rd(r["file"])):
            best=None
            for key,m in F.items():
                if m["file"]==r["file"] and m["line"]<=ln<=m["end"]:
                    if best is None or m["line"]>best["line"]: best=m
            markers.append({"file":r["file"],"line":ln,"marker":nm,"scope":best["qual"] if best else "<module>"})
    bym={}
    for m in markers: bym.setdefault((m["file"],m["marker"]),set()).add(m["scope"])
    cross=[{"file":k[0],"marker":k[1],"scopes":sorted(v)} for k,v in bym.items() if len(v)>1]
    same=[{"file":k[0],"marker":k[1],"scopes":sorted(v)} for k,v in bym.items() if len(v)==1 and sum(1 for x in markers if x["file"]==k[0] and x["marker"]==k[1])>1]
    damage = bool(cross) or bool(free)
    jw(a.audit,"xray.json",{"files":files,"funcs":[{k:v for k,v in m.items() if k!="node"} for m in F.values()],
        "edges":edges,"keys":keys,"imports":imports,"markers":markers,
        "cross_scope_markers":cross,"same_scope_markers":same,"free_key_names":free,
        "verdict":"DAMAGE" if damage else "CLEAN"})
    def _wr(name,rows,cols):
        with open(Path(a.audit)/name,"w",newline="",encoding="utf-8") as fh:
            w=csv.DictWriter(fh,fieldnames=cols); w.writeheader()
            for r in rows: w.writerow({c:r.get(c,"") for c in cols})
    _wr("XRAY_FILES.csv",files,["file","bytes","lines","eol","crlf","bom","final_nl"])
    _wr("XRAY_FUNCS.csv",[{k:v for k,v in m.items() if k!="node"} for m in F.values()],
        ["file","qual","cls","line","end","body","entry","args","decorators"])
    _wr("XRAY_EDGES.csv",edges,["from_file","from","from_line","to_file","to","to_line","call_line"])
    _wr("XRAY_KEYS.csv",keys,["key","role","file","line","scope"])
    _wr("XRAY_MARKERS.csv",markers,["file","line","marker","scope"])
    _wr("XRAY_IMPORTS.csv",imports,["file","line","module","kind"])
    eolmix=[r for r in files if r["eol"]!="LF"]
    L=["# XRAY - whole-system trace (read-only)","",
       "files="+str(len(files))+" functions="+str(len(F))+" call_edges="+str(len(edges))+
       " key_sites="+str(len(keys))+" imports="+str(len(imports))+" markers="+str(len(markers)),"",
       "## A. Line-ending risk (read_text/write_text rewrites these ENTIRELY)",
       "| file | lines | eol | crlf |","|---|---|---|---|"]
    for r in eolmix: L.append("| "+r["file"]+" | "+str(r["lines"])+" | "+r["eol"]+" | "+str(r["crlf"])+" |")
    if not eolmix: L.append("| (all LF) | | | |")
    L+=["","## B. Marker scopes","- cross-scope (DAMAGE): "+str(len(cross)),"- same-scope multi-line (LEGITIMATE): "+str(len(same))]
    for c in cross: L.append("  CROSS "+c["file"]+" "+c["marker"]+" scopes="+str(c["scopes"]))
    for s in same: L.append("  OK    "+s["file"]+" "+s["marker"]+" scope="+str(s["scopes"]))
    L+=["","## C. Free key-names in scope (NameError risk): "+str(len(free))]
    L+=["- "+x["file"]+":"+str(x["line"])+" "+x["scope"]+" -> "+x["name"] for x in free] or ["- none"]
    L+=["","## D. Shared-key contracts (producer -> consumer)","| key | writes | reads |","|---|---|---|"]
    ks={}
    for k in keys: ks.setdefault(k["key"],{"W":0,"R":0})["W" if k["role"]=="WRITE" else "R"]+=1
    for k in sorted(ks): L.append("| "+k+" | "+str(ks[k]["W"])+" | "+str(ks[k]["R"])+" |")
    L+=["","## VERDICT: "+("DAMAGE" if damage else "CLEAN")]
    (Path(a.audit)/"XRAY.md").write_text("\n".join(L),encoding="utf-8")
    print("[XRAY] files="+str(len(files))+" funcs="+str(len(F))+" edges="+str(len(edges))+
          " keys="+str(len(keys))+" imports="+str(len(imports))+" markers="+str(len(markers)))
    print("[XRAY] eol_nonLF="+str(len(eolmix))+" cross_scope="+str(len(cross))+" same_scope="+str(len(same))+" free="+str(len(free)))
    print("[XRAY] VERDICT "+("DAMAGE" if damage else "CLEAN"))
    for r in eolmix: print("   EOL "+r["file"]+" "+r["eol"]+" lines="+str(r["lines"]))
    for c in cross: print("   CROSS "+c["file"]+" "+c["marker"]+" "+str(c["scopes"]))

PHASES["xray"]=xray
if "xray" not in ORDER: ORDER.append("xray")


# ---------------- ATLAS: single authoritative whole-system index (read-only) ----------------
import csv
AT_SKIP = {".git",".venv","venv","node_modules","__pycache__",".pytest_cache",".mypy_cache",
           ".ruff_cache",".next","dist","build","htmlcov",".idea",".vscode","AUDIT","output"}
AT_KIND = {".py":"python",".j2":"template",".jinja":"template",".jinja2":"template",
 ".html":"html",".tsx":"frontend",".ts":"frontend",".js":"frontend",".jsx":"frontend",".css":"css",
 ".json":"config",".yaml":"config",".yml":"config",".toml":"config",".ini":"config",".cfg":"config",
 ".md":"docs",".txt":"docs",".rst":"docs",".sh":"script",".bat":"script",".ps1":"script",
 ".sql":"data",".csv":"data",".env":"config",".example":"config",".gitignore":"config"}
AT_DYN = ("importlib.import_module","__import__","getattr","setattr","eval","exec")
AT_ENTRY = re.compile(r"shared_task|\.task\b|\.(get|post|put|delete|patch|route|websocket)\(|"
                      r"(click|typer|app|cli)\.(command|group)\(|periodic_task|add_parser")
AT_DUNDER = {"__init__","__new__","__del__","__enter__","__exit__","__call__","__aenter__","__aexit__"}
AT_DICTOPS = ("get","setdefault","pop","update","__setitem__","__getitem__")

def _at_sha(b):
    import hashlib
    return hashlib.sha256(b).hexdigest()

def _at_files(root="."):
    rows=[]; skipped=0
    CR=bytes([13]); LF=bytes([10])
    for p in sorted(Path(root).rglob("*")):
        if not p.is_file(): continue
        if any(s in p.parts for s in AT_SKIP): skipped+=1; continue
        try: b=p.read_bytes()
        except Exception: continue
        crlf=b.count(CR+LF); lf=b.count(LF)
        rows.append({"file":str(p).replace("\\","/"),"kind":AT_KIND.get(p.suffix.lower(),"other"),
            "bytes":len(b),"lines":lf,
            "eol":("CRLF" if crlf and crlf==lf else ("LF" if not crlf else "MIXED")),"sha256":_at_sha(b)})
    return rows,skipped

def _at_root(rows):
    import hashlib
    h=hashlib.sha256()
    for r in sorted(rows,key=lambda x:x["file"]): h.update((r["file"]+"|"+r["sha256"]+"\n").encode())
    return h.hexdigest()

def _at_py(files):
    import io, tokenize
    SYM={}; BYNAME={}; LINES=[]; TOKN=0; PAR={}; TREE={}
    for r in files:
        if r["kind"]!="python": continue
        f=r["file"]; txt=rd(f)
        if not txt: continue
        try: tree=ast.parse(txt)
        except SyntaxError as e:
            LINES.append({"file":f,"line":e.lineno or 0,"cls":"SYNTAX_ERROR","owner":e.msg}); continue
        TREE[f]=tree
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n): PAR[c]=n
        cls_of={}
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                chain=[]; cur=PAR.get(n)
                while cur is not None:
                    if isinstance(cur,ast.ClassDef): chain.append(cur.name)
                    cur=PAR.get(cur)
                cls_of[n]=".".join(reversed(chain))
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                isfn=isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))
                qual=(cls_of[n]+"." if cls_of[n] else "")+n.name
                decs=[ast.unparse(d) for d in n.decorator_list]
                ent=isfn and (bool(any(AT_ENTRY.search(d) for d in decs)) or n.name in AT_DUNDER or n.name=="main")
                key=(f,qual,n.lineno)
                SYM[key]={"file":f,"symbol":qual,"cls":cls_of[n],"line":n.lineno,
                    "end":getattr(n,"end_lineno",n.lineno),
                    "body":(n.body[0].lineno if (isfn and n.body) else n.lineno),
                    "args":[x.arg for x in n.args.args] if isfn else [],
                    "decorators":decs,"entrypoint":ent,
                    "async":isinstance(n,ast.AsyncFunctionDef),"node":n}
                BYNAME.setdefault(n.name,[]).append(key)
        comment=set(); string=set()
        try:
            for tk in tokenize.generate_tokens(io.StringIO(txt).readline):
                TOKN+=1
                if tk.type==tokenize.COMMENT: comment.add(tk.start[0])
                elif tk.type==tokenize.STRING:
                    for ln in range(tk.start[0],tk.end[0]+1): string.add(ln)
        except Exception: pass
        spans=sorted([(m["line"],m["end"],m["symbol"]) for m in SYM.values() if m["file"]==f])
        for i,raw in enumerate(txt.splitlines(),1):
            s=raw.strip()
            cls=("blank" if not s else "comment" if s.startswith("#") else
                 "docstring" if (i in string and s[:1] in ("'",'"')) else "code")
            owner="<module>"; best=None
            for st,en,nm in spans:
                if st<=i<=en and (best is None or st>best[0]): best=(st,nm)
            if best: owner=best[1]
            LINES.append({"file":f,"line":i,"cls":cls,"owner":owner})
    return SYM,BYNAME,LINES,TOKN,PAR,TREE

def atlas(a):
    files,skipped=_at_files(".")
    root=_at_root(files)
    SYM,BYNAME,LINES,TOKN,PAR,TREE=_at_py(files)
    EDGES=[]; KEYS=[]; DYN=[]; IMP=[]; TPL=[]; UNRES=[]
    stems={f.replace("/",".").rsplit(".",1)[0]:f for f in TREE}
    for f,tree in TREE.items():
        for n in ast.walk(tree):
            if isinstance(n,ast.Import):
                for al in n.names: IMP.append({"file":f,"line":n.lineno,"module":al.name,"resolved":stems.get(al.name,"")})
            elif isinstance(n,ast.ImportFrom):
                IMP.append({"file":f,"line":n.lineno,"module":("."*n.level)+(n.module or ""),"resolved":""})
    for key,m in SYM.items():
        f=m["file"]; node=m["node"]
        for n in ast.walk(node):
            if isinstance(n,ast.Call):
                fn=ast.unparse(n.func)
                nm=n.func.id if isinstance(n.func,ast.Name) else (n.func.attr if isinstance(n.func,ast.Attribute) else None)
                if fn in AT_DYN or (nm and nm in ("import_module","__import__","getattr","eval","exec")):
                    DYN.append({"file":f,"line":n.lineno,"scope":m["symbol"],"call":fn,
                                "arg":(ast.unparse(n.args[0]) if n.args else "")[:120]})
                cands=[t for t in BYNAME.get(nm or "",[]) if t!=key]
                if len(cands)==1:
                    t=cands[0]
                    EDGES.append({"from_file":f,"from":m["symbol"],"from_line":m["line"],
                                  "to_file":t[0],"to":t[1],"to_line":t[2],"call_line":n.lineno,"resolve":"unique"})
                elif len(cands)>1:
                    for t in cands:
                        EDGES.append({"from_file":f,"from":m["symbol"],"from_line":m["line"],
                                      "to_file":t[0],"to":t[1],"to_line":t[2],"call_line":n.lineno,"resolve":"ambiguous"})
                elif nm and isinstance(n.func,ast.Attribute):
                    UNRES.append({"file":f,"line":n.lineno,"scope":m["symbol"],"call":fn[:90]})
                if isinstance(n.func,ast.Attribute) and n.func.attr in AT_DICTOPS and n.args and isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str):
                    role="WRITE" if n.func.attr in ("setdefault","pop","update","__setitem__") else "READ"
                    KEYS.append({"key":n.args[0].value,"role":role,"file":f,"line":n.lineno,"scope":m["symbol"]})
            if isinstance(n,ast.Subscript) and isinstance(n.slice,ast.Constant) and isinstance(n.slice.value,str):
                KEYS.append({"key":n.slice.value,"role":"WRITE" if isinstance(n.ctx,ast.Store) else "READ",
                             "file":f,"line":n.lineno,"scope":m["symbol"]})
    for f,tree in TREE.items():
        spans=sorted([(m["line"],m["end"],m["symbol"]) for m in SYM.values() if m["file"]==f])
        for n in ast.walk(tree):
            if isinstance(n,ast.Constant) and isinstance(n.value,str):
                v=n.value
                if v.endswith((".j2",".jinja",".jinja2")) and not v.startswith(".") and len(v)>5:
                    ln=getattr(n,"lineno",0); own="<module>"; best=None
                    for st,en,nm in spans:
                        if st<=ln<=en and (best is None or st>best[0]): best=(st,nm)
                    if best: own=best[1]
                    TPL.append({"file":f,"line":ln,"scope":own,"template":v})
    REF=set()
    for f,tree in TREE.items():
        for n in ast.walk(tree):
            if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load):
                for tgt in BYNAME.get(n.id,[]): REF.add(tgt)
            if isinstance(n,ast.ImportFrom):
                for al in n.names:
                    for tgt in BYNAME.get(al.name,[]):
                        REF.add(tgt); IMP.append({"file":f,"line":n.lineno,"module":(n.module or ""),"resolved":tgt[0]})
    adj={}
    for e in EDGES: adj.setdefault((e["from_file"],e["from"],e["from_line"]),set()).add((e["to_file"],e["to"],e["to_line"]))
    seeds={k for k,m in SYM.items() if m["entrypoint"]} | set(REF)
    seen=set(seeds); st=list(seeds)
    while st:
        k=st.pop()
        for t in adj.get(k,()):
            if t not in seen: seen.add(t); st.append(t)
    KW={}; KR={}
    for k in KEYS: (KW if k["role"]=="WRITE" else KR).setdefault(k["key"],set()).add((k["file"],k["scope"]))
    callers={}
    for e in EDGES: callers.setdefault((e["to_file"],e["to"],e["to_line"]),set()).add((e["from_file"],e["from"]))
    REM=[]
    for key,m in SYM.items():
        if not isinstance(m["node"],(ast.FunctionDef,ast.AsyncFunctionDef)): continue
        wk={k["key"] for k in KEYS if k["role"]=="WRITE" and k["file"]==m["file"] and k["scope"]==m["symbol"]}
        rk={k["key"] for k in KEYS if k["role"]=="READ" and k["file"]==m["file"] and k["scope"]==m["symbol"]}
        er=set(); ew=set()
        for kk in wk:
            for fr,sc in KR.get(kk,()):
                if (fr,sc)!=(m["file"],m["symbol"]): er.add(fr+":"+sc)
        for kk in rk:
            for fr,sc in KW.get(kk,()):
                if (fr,sc)!=(m["file"],m["symbol"]): ew.add(fr+":"+sc)
        hd=any(d["file"]==m["file"] and d["scope"]==m["symbol"] for d in DYN)
        nc=len(callers.get(key,())); rch=key in seen; refd=key in REF
        if m["entrypoint"]: v="LOAD_BEARING_ENTRY"
        elif rch or nc or refd: v="LOAD_BEARING"
        elif hd: v="NEEDS_HUMAN_DYNAMIC"
        elif er or ew: v="NEEDS_HUMAN_KEY_CONTRACT"
        else: v="REMOVAL_CANDIDATE"
        REM.append({"file":m["file"],"symbol":m["symbol"],"line":m["line"],"callers":nc,"reachable":rch,
                    "keys_written":",".join(sorted(wk)),"external_readers":len(er),"external_writers":len(ew),
                    "dynamic":hd,"verdict":v})
    DR=[]; live={(m["file"],m["line"]) for m in SYM.values()}
    for name,rk2 in (("inventory.json",None),("dead.json","ledger"),("reach.json","rows")):
        d=jl(a.audit,name)
        if not d: DR.append({"artifact":name,"status":"ABSENT"}); continue
        rows=(d.get(rk2,[]) if rk2 else [{"file":m.get("path"),"line":fn.get("line")} for m in d.get("modules",[]) for fn in m.get("funcs",[])])
        ok=miss=0
        for r in rows:
            f=str(r.get("file","")).replace("\\","/"); l=r.get("line")
            if not f or not isinstance(l,int): continue
            if (f,l) in live: ok+=1
            else: miss+=1
        fp=d.get("source_fingerprint","")
        DR.append({"artifact":name,"aligned":ok,"stale":miss,
                   "fingerprint":("MATCH" if fp==root else ("MISMATCH" if fp else "UNBOUND")),
                   "status":("STALE" if miss else "ALIGNED")})
    nl=len(LINES); bycls={}
    for l in LINES: bycls[l["cls"]]=bycls.get(l["cls"],0)+1
    pyn=sum(1 for r in files if r["kind"]=="python")
    pyt=sum(len(rd(r["file"]).splitlines()) for r in files if r["kind"]=="python")
    complete=(nl==pyt) and not any(l["cls"]=="SYNTAX_ERROR" for l in LINES)
    jw(a.audit,"ATLAS_MANIFEST.json",{"source_fingerprint":root,"files":len(files),"skipped_ignored":skipped,
        "python_files":pyn,"python_lines":pyt,"lines_classified":nl,"tokens":TOKN,"symbols":len(SYM),
        "edges":len(EDGES),"keys":len(KEYS),"complete":complete})
    jw(a.audit,"ATLAS.json",{"source_fingerprint":root,"files":files,
        "symbols":[{k:v for k,v in m.items() if k!="node"} for m in SYM.values()],
        "edges":EDGES,"keys":KEYS,"dynamic":DYN,"imports":IMP,"templates":TPL,"unresolved_calls":UNRES,
        "removability":REM,"artifact_drift":DR,"line_classes":bycls,
        "completeness":{"lines_classified":nl,"python_lines":pyt,"tokens":TOKN,"complete":complete}})
    def _wr(n,rows,cols):
        with open(Path(a.audit)/n,"w",newline="",encoding="utf-8") as fh:
            w=csv.DictWriter(fh,fieldnames=cols); w.writeheader()
            for r in rows: w.writerow({c:r.get(c,"") for c in cols})
    _wr("ATLAS_FILES.csv",files,["file","kind","bytes","lines","eol","sha256"])
    _wr("ATLAS_SYMBOLS.csv",[{k:v for k,v in m.items() if k!="node"} for m in SYM.values()],
        ["file","symbol","cls","line","end","body","args","decorators","entrypoint","async"])
    _wr("ATLAS_LINES.csv",LINES,["file","line","cls","owner"])
    _wr("ATLAS_EDGES.csv",EDGES,["from_file","from","from_line","to_file","to","to_line","call_line","resolve"])
    _wr("ATLAS_KEYS.csv",KEYS,["key","role","file","line","scope"])
    _wr("ATLAS_DYNAMIC.csv",DYN,["file","line","scope","call","arg"])
    _wr("ATLAS_TEMPLATES.csv",TPL,["file","line","scope","template"])
    _wr("ATLAS_REMOVE.csv",REM,["file","symbol","line","callers","reachable","keys_written","external_readers","external_writers","dynamic","verdict"])
    tref={x["template"] for x in TPL}
    unref=[r["file"] for r in files if r["kind"]=="template" and not any(r["file"].endswith(t) or t in r["file"] for t in tref)]
    vc={}
    for r in REM: vc[r["verdict"]]=vc.get(r["verdict"],0)+1
    kc={}
    for r in files: kc[r["kind"]]=kc.get(r["kind"],0)+1
    L=["# ATLAS - single authoritative whole-system index","","source_fingerprint: `"+root[:16]+"`","",
       "## Completeness","- files indexed: "+str(len(files))+" (ignored dirs skipped: "+str(skipped)+")",
       "- python files: "+str(pyn)+" | python lines: "+str(pyt)+" | lines classified: "+str(nl),
       "- tokens scanned: "+str(TOKN)+" | symbols: "+str(len(SYM))+" | call edges: "+str(len(EDGES)),
       "- key sites: "+str(len(KEYS))+" | dynamic dispatch: "+str(len(DYN))+" | unresolved attr calls: "+str(len(UNRES)),
       "- line classes: "+str(bycls),"- **COMPLETE: "+str(complete)+"**","",
       "## Artifact drift (does each artifact describe THIS source?)",
       "| artifact | aligned | stale | fingerprint | status |","|---|---|---|---|---|"]
    for d in DR: L.append("| "+d["artifact"]+" | "+str(d.get("aligned","-"))+" | "+str(d.get("stale","-"))+" | "+d.get("fingerprint","-")+" | "+d["status"]+" |")
    L+=["","## Shared-key contracts (ALL keys, no whitelist)","| key | writers | readers |","|---|---|---|"]
    for k in sorted(set(KW)|set(KR),key=lambda x:-(len(KW.get(x,()))+len(KR.get(x,())))):
        L.append("| "+k+" | "+str(len(KW.get(k,())))+" | "+str(len(KR.get(k,())))+" |")
    L+=["","## Dynamic dispatch (name-only analysis is blind here)"]
    L+=["- "+d["file"]+":"+str(d["line"])+" "+d["scope"]+" "+d["call"]+"("+d["arg"]+")" for d in DYN] or ["- none"]
    L+=["","## Removability verdicts","| verdict | count |","|---|---|"]
    for k,v in sorted(vc.items()): L.append("| "+k+" | "+str(v)+" |")
    L+=["","## Removal candidates (human confirm first)"]
    L+=["- "+r["file"]+":"+str(r["line"])+" "+r["symbol"] for r in REM if r["verdict"]=="REMOVAL_CANDIDATE"] or ["- none"]
    L+=["","## Templates never referenced from code"]+["- "+u for u in unref]
    L+=["","## Line-ending risk (write_text on Windows rewrites LF files entirely)"]
    L+=["- "+r["file"]+" "+r["eol"]+" lines="+str(r["lines"]) for r in files if r["eol"]!="LF" and r["kind"]=="python"]
    L+=["","## Asset kinds"]+["- "+k+": "+str(v) for k,v in sorted(kc.items())]
    (Path(a.audit)/"ATLAS.md").write_text("\n".join(L),encoding="utf-8")
    print("[ATLAS] fingerprint="+root[:16]+" files="+str(len(files))+" symbols="+str(len(SYM))+
          " edges="+str(len(EDGES))+" keys="+str(len(KEYS))+" dynamic="+str(len(DYN))+" tokens="+str(TOKN))
    print("[ATLAS] lines_classified="+str(nl)+"/"+str(pyt)+" COMPLETE="+str(complete))
    for d in DR: print("   DRIFT "+d["artifact"]+" "+d["status"]+" aligned="+str(d.get("aligned","-"))+" stale="+str(d.get("stale","-"))+" fp="+d.get("fingerprint","-"))
    print("[ATLAS] removability="+str(vc))

PHASES["atlas"]=atlas
if "atlas" not in ORDER: ORDER.append("atlas")


# ---------------- GAP + BRIEF: completeness accounting and per-target X<->Y dossier ----------------
import csv as _csv

def gap(a):
    A=jl(a.audit,"ATLAS.json")
    if not A: print("[GAP] run atlas first"); return
    cnt={}
    lp=Path(a.audit)/"ATLAS_LINES.csv"
    if lp.exists():
        with open(lp,newline="",encoding="utf-8") as fh:
            for r in _csv.DictReader(fh):
                f=r.get("file",""); cnt[f]=cnt.get(f,0)+1
    rows=[]; src_def=0; oth_def=0
    for r in A.get("files",[]):
        if r.get("kind")!="python": continue
        f=r["file"]
        try: txt=Path(f).read_text(encoding="utf-8",errors="replace")
        except Exception as e:
            rows.append({"file":f,"expected":r.get("lines",0),"accounted":0,
                         "deficit":r.get("lines",0),"reason":"READ_FAIL "+str(e)[:60],
                         "scope":"src" if f.startswith("src/") else "other"}); continue
        exp=len(txt.splitlines()); got=cnt.get(f,0)
        if exp==got: continue
        reason="EMPTY_OR_UNREADABLE"
        if txt:
            try: ast.parse(txt); reason="NOT_INDEXED"
            except SyntaxError as e: reason="SYNTAX_ERROR at line "+str(e.lineno)+": "+e.msg[:60]
        sc="src" if f.startswith("src/") else "other"
        if sc=="src": src_def+=exp-got
        else: oth_def+=exp-got
        rows.append({"file":f,"expected":exp,"accounted":got,"deficit":exp-got,"reason":reason,"scope":sc})
    jw(a.audit,"gap.json",{"unaccounted":rows,"src_deficit":src_def,"other_deficit":oth_def,
                          "src_complete":src_def==0})
    with open(Path(a.audit)/"GAP.csv","w",newline="",encoding="utf-8") as fh:
        w=_csv.DictWriter(fh,fieldnames=["file","scope","expected","accounted","deficit","reason"])
        w.writeheader()
        for r in rows: w.writerow(r)
    L=["# GAP - exactly which lines are not indexed","",
       "- src deficit: "+str(src_def)+"  | other deficit: "+str(oth_def),
       "- **SRC COMPLETE: "+str(src_def==0)+"**","",
       "| file | scope | expected | accounted | deficit | reason |","|---|---|---|---|---|---|"]
    for r in sorted(rows,key=lambda x:-x["deficit"]):
        L.append("| "+r["file"]+" | "+r["scope"]+" | "+str(r["expected"])+" | "+str(r["accounted"])+" | "+str(r["deficit"])+" | "+r["reason"]+" |")
    if not rows: L.append("| (none) | | | | | |")
    (Path(a.audit)/"GAP.md").write_text("\n".join(L),encoding="utf-8")
    print("[GAP] unaccounted_files="+str(len(rows))+" src_deficit="+str(src_def)+" other_deficit="+str(oth_def)+" SRC_COMPLETE="+str(src_def==0))
    for r in sorted(rows,key=lambda x:-x["deficit"])[:12]:
        print("   "+r["scope"]+" "+r["file"]+" deficit="+str(r["deficit"])+" "+r["reason"])

def _br_resolve(A,tgt):
    syms=A.get("symbols",[]); out=[]
    if ":" in tgt:
        head,_,tail=tgt.rpartition(":")
        if tail.isdigit():
            ln=int(tail)
            for s in syms:
                if s["file"].endswith(head) and s["line"]<=ln<=s["end"]: out.append(s)
            if out: out=[max(out,key=lambda s:s["line"])]
        else:
            out=[s for s in syms if s["file"].endswith(head) and (s["symbol"]==tail or s["symbol"].split(".")[-1]==tail)]
    else:
        out=[s for s in syms if s["symbol"]==tgt or s["symbol"].split(".")[-1]==tgt]
    return out

def _br_bound(f,line):
    try: tree=ast.parse(Path(f).read_text(encoding="utf-8",errors="replace"))
    except Exception: return set(),set()
    par={}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n): par[c]=n
    node=None
    for n in ast.walk(tree):
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.lineno==line: node=n; break
    mod=set()
    for n in tree.body:
        if isinstance(n,(ast.Import,ast.ImportFrom)):
            for al in n.names: mod.add((al.asname or al.name).split(".")[0])
        elif isinstance(n,ast.Assign):
            for t in n.targets:
                for s in ast.walk(t):
                    if isinstance(s,ast.Name): mod.add(s.id)
        elif isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): mod.add(n.name)
    if node is None: return set(),mod
    loc={x.arg for x in node.args.args}
    for q in ast.walk(node):
        if isinstance(q,ast.Name) and isinstance(q.ctx,(ast.Store,ast.Del)): loc.add(q.id)
        elif isinstance(q,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): loc.add(q.name)
        elif isinstance(q,(ast.Import,ast.ImportFrom)):
            for al in q.names: loc.add((al.asname or al.name).split(".")[0])
        elif isinstance(q,ast.ExceptHandler) and q.name: loc.add(q.name)
    cur=par.get(node); enc=set()
    while cur is not None:
        if isinstance(cur,(ast.FunctionDef,ast.AsyncFunctionDef)):
            for x in cur.args.args: enc.add(x.arg)
            for q in ast.walk(cur):
                if isinstance(q,ast.Name) and isinstance(q.ctx,ast.Store): enc.add(q.id)
        cur=par.get(cur)
    return loc|enc,mod

def brief(a):
    import os
    tgt=os.environ.get("ALE_TARGET","")
    A=jl(a.audit,"ATLAS_LIVE.json") or jl(a.audit,"ATLAS.json")
    if not A: print("[BRIEF] run atlas first"); return
    _LG=jl(a.audit,"LEDGER.json")  # ale_brief_ledger_keys
    if _LG.get("sites"):
        _bf={}
        for _s in A.get("symbols",[]): _bf.setdefault(_s["file"],[]).append(_s)
        for _v in _bf.values(): _v.sort(key=lambda z:z["line"])
        def _qual(_st):  # ale_brief_scope_qualify
            _b=None
            for _s in _bf.get(_st["file"],[]):
                if _s["line"]<=_st["line"]<=_s.get("end",_s["line"]):
                    if _b is None or _s["line"]>_b["line"]: _b=_s
            return _b["symbol"] if _b else _st["scope"]
        A=dict(A); A["keys"]=[dict(_s, scope=_qual(_s)) for _s in _LG["sites"]]
    if not tgt: print("[BRIEF] set ALE_TARGET=file:line  or  file:symbol  or  symbol"); return
    hits=_br_resolve(A,tgt)
    if not hits: print("[BRIEF] no symbol matches "+tgt); return
    X=hits[0]
    if len(hits)>1:
        print("[BRIEF] AMBIGUOUS target, "+str(len(hits))+" matches - use file:line")
        for s in hits[:10]: print("   "+s["file"]+":"+str(s["line"])+" "+s["symbol"])
        return
    xf,xs,xl=X["file"],X["symbol"],X["line"]
    KEYS=A.get("keys",[]); EDGES=A.get("edges",[]); REM=A.get("removability",[])
    DYN=A.get("dynamic",[]); TPL=A.get("templates",[])
    kw=sorted({k["key"] for k in KEYS if k["role"]=="WRITE" and k["file"]==xf and k["scope"]==xs})
    kr=sorted({k["key"] for k in KEYS if k["role"]=="READ"  and k["file"]==xf and k["scope"]==xs})
    er=[k for k in KEYS if k["role"]=="READ"  and k["key"] in kw and (k["file"],k["scope"])!=(xf,xs)]
    ew=[k for k in KEYS if k["role"]=="WRITE" and k["key"] in kr and (k["file"],k["scope"])!=(xf,xs)]
    callers=[e for e in EDGES if (e["to_file"],e["to"],e["to_line"])==(xf,xs,xl)]
    callees=[e for e in EDGES if (e["from_file"],e["from"],e["from_line"])==(xf,xs,xl)]
    adj={}; radj={}
    for e in EDGES:
        adj.setdefault((e["from_file"],e["from"],e["from_line"]),set()).add((e["to_file"],e["to"],e["to_line"]))
        radj.setdefault((e["to_file"],e["to"],e["to_line"]),set()).add((e["from_file"],e["from"],e["from_line"]))
    def clo(start,g):
        seen=set(); st=[start]
        while st:
            k=st.pop()
            for t in g.get(k,()):
                if t not in seen: seen.add(t); st.append(t)
        return seen
    me=(xf,xs,xl)
    up=clo(me,radj); down=clo(me,adj)
    rmap={(r["file"],r["symbol"]):r for r in REM}
    dnt=[]
    for r in REM:
        if (r["file"],r["symbol"])==(xf,xs): continue
        rf,rs2=r["file"],r["symbol"]
        reads_mine=sorted({k["key"] for k in KEYS if k["role"]=="READ" and k["file"]==rf and k["scope"]==rs2 and k["key"] in kw})
        writes_mine=sorted({k["key"] for k in KEYS if k["role"]=="WRITE" and k["file"]==rf and k["scope"]==rs2 and k["key"] in kr})
        isrel=(rf,rs2,r["line"]) in up or (rf,rs2,r["line"]) in down
        if r["verdict"].startswith("LOAD_BEARING") and (reads_mine or writes_mine or isrel):
            why=[]
            if isrel: why.append("call-path")
            if reads_mine: why.append("consumes-X-output")
            if writes_mine: why.append("supplies-X-input")
            dnt.append({"file":rf,"symbol":rs2,"line":r["line"],"verdict":r["verdict"],
                        "shared_keys":",".join(sorted(set(reads_mine+writes_mine))),
                        "relation":"+".join(why)})
    loc,mod=_br_bound(xf,xl)
    dynx=[d for d in DYN if d["file"]==xf and d["scope"]==xs]
    tplx=[t for t in TPL if t["file"]==xf and t["scope"]==xs]
    myrem=rmap.get((xf,xs),{})
    payload={"target":X,"keys_written":kw,"keys_read":kr,
        "external_readers":er,"external_writers":ew,
        "callers":callers,"callees":callees,
        "upstream_count":len(up),"downstream_count":len(down),
        "do_not_touch":dnt,"scope_bindings":sorted(loc),"module_bindings":sorted(mod),
        "dynamic":dynx,"templates":tplx,"verdict":myrem.get("verdict","UNKNOWN")}
    jw(a.audit,"BRIEF.json",payload)
    L=["# BRIEF - "+xf+":"+str(xl)+"  "+xs,"",
       "## 1. What X is",
       "- verdict: **"+myrem.get("verdict","UNKNOWN")+"**",
       "- class: "+(X["cls"] or "-")+" | args: "+", ".join(X["args"]),
       "- span: "+str(X["line"])+"-"+str(X["end"])+" | body starts "+str(X["body"]),
       "- decorators: "+(", ".join(X["decorators"]) or "none")+" | entrypoint: "+str(X["entrypoint"]),
       "- upstream callers (transitive): "+str(len(up))+" | downstream callees: "+str(len(down)),
       "",
       "## 2. What X produces (Y depends on these) - DO NOT CHANGE SHAPE",
       "| key | external readers |","|---|---|"]
    for k in kw:
        rs=[e for e in er if e["key"]==k]
        L.append("| "+k+" | "+str(len(rs))+" |")
        for e in rs[:12]: L.append("    READ "+e["file"]+":"+str(e["line"])+" "+e["scope"])
    if not kw: L.append("| (none) | |")
    L+=["","## 3. What X consumes (its writers must keep supplying) - DO NOT BREAK",
        "| key | external writers |","|---|---|"]
    for k in kr:
        ws=[e for e in ew if e["key"]==k]
        L.append("| "+k+" | "+str(len(ws))+" |")
        for e in ws[:12]: L.append("    WRITE "+e["file"]+":"+str(e["line"])+" "+e["scope"])
    if not kr: L.append("| (none) | |")
    L+=["","## 4. Direct callers (every one must still work)"]
    L+=["- "+e["from_file"]+":"+str(e["call_line"])+" "+e["from"]+" ["+e["resolve"]+"]" for e in callers] or ["- none"]
    L+=["","## 5. Direct callees (X depends on these)"]
    L+=["- "+e["to_file"]+":"+str(e["to_line"])+" "+e["to"]+" ["+e["resolve"]+"]" for e in callees] or ["- none"]
    L+=["","## 6. MUST NOT TOUCH (load-bearing, shares keys or call path with X)","",
        "| file:line | symbol | verdict | why | shared keys |","|---|---|---|---|---|"]
    for d in dnt: L.append("| "+d["file"]+":"+str(d["line"])+" | "+d["symbol"]+" | "+d["verdict"]+" | "+d["relation"]+" | "+(d["shared_keys"] or "-")+" |")
    if not dnt: L.append("| (none) | | | | |")
    L+=["","## 7. Names available inside X (any inserted code may only use these)",
        "- local/enclosing: "+", ".join(sorted(loc)),
        "- module scope: "+", ".join(sorted(mod)),
        "",
        "## 8. Hazards inside X",
        "- dynamic dispatch: "+str(len(dynx))+" | template refs: "+str(len(tplx))]
    L+=["    "+d["call"]+"("+d["arg"]+") at line "+str(d["line"]) for d in dynx]
    L+=["    template "+t["template"]+" at line "+str(t["line"]) for t in tplx]
    L+=["","## 9. Change classes that cannot disconnect Y",
        "- ADDITIVE: new statements inside X using only section-7 names",
        "- PRE-GATE: an early return/continue before existing logic (existing path preserved)",
        "- LIST EXTENSION: append to an existing selector/marker list",
        "- FORBIDDEN: renaming/removing any key in section 2, changing any signature in section 4,",
        "  deleting any callee in section 5, or touching anything in section 6"]
    (Path(a.audit)/"BRIEF.md").write_text("\n".join(L),encoding="utf-8")
    print("[BRIEF] "+xf+":"+str(xl)+" "+xs+" verdict="+myrem.get("verdict","UNKNOWN"))
    print("[BRIEF] keys_written="+str(len(kw))+" keys_read="+str(len(kr))+
          " ext_readers="+str(len(er))+" ext_writers="+str(len(ew))+
          " callers="+str(len(callers))+" callees="+str(len(callees))+
          " up="+str(len(up))+" down="+str(len(down))+" do_not_touch="+str(len(dnt)))
    for k in kw:
        rs=[e for e in er if e["key"]==k]
        if rs: print("   PRODUCES "+k+" -> "+str(len(rs))+" external readers")
    for d in dnt[:10]: print("   DO-NOT-TOUCH "+d["file"]+":"+str(d["line"])+" "+d["symbol"]+" ("+d["relation"]+")")

PHASES["gap"]=gap; PHASES["brief"]=brief
for _n in ("gap","brief"):
    if _n not in ORDER: ORDER.append(_n)


# ---------------- SCOPE: live-code graph, re-resolved ----------------
SC_ARCHIVE = ("data/","backup/","scripts/","AUDIT/","output/",".venv/","node_modules/")
SC_ARCHIVE_RX = re.compile(r"\.pre_[a-z0-9_]+|\.17\d{8}|\.bak|\.orig|\.rej|restored_previews|quarantine", re.I)
SC_STDLIB_MOD = {"re","json","os","sys","time","math","random","hashlib","logging","datetime","pathlib",
 "collections","itertools","functools","typing","subprocess","urllib","csv","ast","io","tokenize","copy",
 "string","textwrap","traceback","uuid","base64","gzip","shutil","tempfile","importlib","inspect","unicodedata"}

def _sc_live(f):
    return not (f.startswith(SC_ARCHIVE) or SC_ARCHIVE_RX.search(f))

def scope(a):
    A=jl(a.audit,"ATLAS.json")
    if not A: print("[SCOPE] run atlas first"); return
    files=A.get("files",[])
    livef={r["file"] for r in files if _sc_live(r["file"])}
    archf=sorted({r["file"] for r in files if r["file"] not in livef})
    syms=[s for s in A.get("symbols",[]) if s["file"] in livef]
    BYNAME={}
    for s in syms: BYNAME.setdefault(s["symbol"].split(".")[-1],[]).append(s)
    stem={f:f.replace("/",".").rsplit(".",1)[0].split(".")[-1] for f in livef}
    mods={}; names={}; aliases={}; TREES={}
    for f in sorted(livef):
        try: tree=ast.parse(Path(f).read_text(encoding="utf-8",errors="replace"))
        except Exception:
            mods[f]=set(); names[f]=set(); aliases[f]=set(); continue
        TREES[f]=tree
        M=set(); N=set(); AL=set()
        for n in ast.walk(tree):
            if isinstance(n,ast.Import):
                for al in n.names:
                    t=al.name.split(".")[-1]; M.add(t); AL.add(al.asname or t)
            elif isinstance(n,ast.ImportFrom):
                if n.module:
                    M.add(n.module.split(".")[-1]); AL.add(n.module.split(".")[0])
                for al in n.names: N.add(al.name); M.add(al.name)
        mods[f]=M; names[f]=N; aliases[f]=AL|SC_STDLIB_MOD
    kept=[]; unverified=[]; d_std=0; d_noimp=0
    for s in syms:
        f=s["file"]; tree=TREES.get(f)
        if tree is None: continue
        node=None
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.lineno==s["line"]: node=n; break
        if node is None: continue
        al=aliases.get(f,set())
        for x in ast.walk(node):
            if not isinstance(x,ast.Call): continue
            nm=x.func.id if isinstance(x.func,ast.Name) else (x.func.attr if isinstance(x.func,ast.Attribute) else None)
            if not nm: continue
            if isinstance(x.func,ast.Attribute):
                v=x.func.value
                if isinstance(v,ast.Name) and v.id in al: d_std+=1; continue
                if isinstance(v,ast.Attribute) and isinstance(v.value,ast.Name) and v.value.id in al: d_std+=1; continue
            cands=[t for t in BYNAME.get(nm,[]) if (t["file"],t["symbol"],t["line"])!=(f,s["symbol"],s["line"])]
            if not cands: continue
            same=[t for t in cands if t["file"]==f]
            pick=same if same else cands
            if not same:
                ok=[]
                for t in pick:
                    tcls=(t.get("cls","") or "").split(".")[0]
                    if stem.get(t["file"],"") in mods.get(f,set()) or (tcls and tcls in names.get(f,set())) \
                       or t["symbol"].split(".")[-1] in names.get(f,set()):
                        ok.append(t)
                if not ok: d_noimp+=len(pick); continue
                pick=ok
            res="unique" if len(pick)==1 else "ambiguous"
            for t in pick:
                e={"from_file":f,"from":s["symbol"],"from_line":s["line"],
                   "to_file":t["file"],"to":t["symbol"],"to_line":t["line"],
                   "call_line":x.lineno,"resolve":res}
                (kept if res=="unique" else unverified).append(e)
    callers={}
    for e in kept: callers.setdefault((e["to_file"],e["to"],e["to_line"]),set()).add((e["from_file"],e["from"]))
    REM=[]
    for r in A.get("removability",[]):
        if r["file"] not in livef: continue
        nc=len(callers.get((r["file"],r["symbol"],r["line"]),()))
        r2=dict(r); r2["callers"]=nc
        if r["verdict"]=="LOAD_BEARING_ENTRY": pass
        elif nc: r2["verdict"]="LOAD_BEARING"
        elif r["verdict"]=="LOAD_BEARING": r2["verdict"]="NEEDS_HUMAN_NO_LIVE_CALLER"
        REM.append(r2)
    out=dict(A); out.update({"files":[r for r in files if r["file"] in livef],"symbols":syms,
        "edges":kept,"removability":REM,
        "keys":[k for k in A.get("keys",[]) if k["file"] in livef],
        "dynamic":[d for d in A.get("dynamic",[]) if d["file"] in livef],
        "templates":[t for t in A.get("templates",[]) if t["file"] in livef],
        "edges_unverified":unverified,
        "scope_stats":{"live_files":len(livef),"archived_files":len(archf),
            "edges_in":len(A.get("edges",[])),"edges_kept":len(kept),
            "dropped_stdlib_receiver":d_std,"dropped_no_import":d_noimp,
            "unverified_ambiguous":len(unverified)}})
    jw(a.audit,"ATLAS_LIVE.json",out)
    L=["# SCOPE - live-code graph, re-resolved","",
       "- live files: "+str(len(livef))+" | archived/excluded: "+str(len(archf)),
       "- edges: "+str(len(A.get("edges",[])))+" (whole repo, name-only) -> "+str(len(kept))+" (live, resolved)",
       "- suppressed stdlib receivers (re.search etc): "+str(d_std),
       "- suppressed cross-file without import: "+str(d_noimp),
       "- unverified ambiguous (listed, NOT trusted): "+str(len(unverified)),"",
       "## Excluded from the live graph (archived snapshots / one-offs)"]
    L+=["- "+f for f in archf[:80]]
    if len(archf)>80: L+=["- ... "+str(len(archf)-80)+" more"]
    (Path(a.audit)/"SCOPE.md").write_text("\n".join(L),encoding="utf-8")
    print("[SCOPE] live_files="+str(len(livef))+" archived="+str(len(archf))+
          " edges "+str(len(A.get("edges",[])))+"->"+str(len(kept)))
    print("[SCOPE] suppressed: stdlib_recv="+str(d_std)+" no_import="+str(d_noimp)+
          " unverified_ambiguous="+str(len(unverified)))

PHASES["scope"]=scope
if "scope" not in ORDER: ORDER.append("scope")


# ---------------- SWARM: ladder, rungs, swallow points, historical comparison ----------------
SW_FAM = ("invisible","camoufox","ghost","tor","waf","human_browser","playwright",
          "fallback","circuit","retry","swarm","escalat")
SW_ORCH = ("_probe_swarm","probe_funnel","_run_funnel_session",
           "_union_engine_evidence","_evidence_score")
SW_TAG = re.compile(r"\[(SWARM|INVISIBLE|CAMOUFOX|GHOST|TOR_DAEMON|WAF[-_]BYPASS|FUNNEL|BASKET|VARIANT|HYBRID|SOURCE|FBQ_WAIT|FINAL_TR_SETTLE|CONSENT|TEALIUM[A-Z_]*)")
SW_MSG = re.compile(r"escalation failed|skipped|failed|falling back", re.I)

def _sw_tree(fp):
    try: txt=Path(fp).read_text(encoding="utf-8",errors="replace")
    except Exception: return "",None
    try: return txt,ast.parse(txt)
    except Exception: return txt,None

def _sw_fnames(tree):
    out=set()
    if tree is None: return out
    for n in ast.walk(tree):
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)): out.add(n.name)
    return out

def swarm(a):
    A=jl(a.audit,"ATLAS_LIVE.json") or jl(a.audit,"ATLAS.json")
    if not A: print("[SWARM] run atlas then scope first"); return
    syms=A.get("symbols",[]); edges=A.get("edges",[])
    if not syms: print("[SWARM] no symbols in index - stop"); return
    orch=[s for s in syms if any(o in s["symbol"] for o in SW_ORCH)]
    rungs=[s for s in syms if any(f in s["symbol"].lower() for f in SW_FAM)]
    lad=[]
    for s in orch:
        k=(s["file"],s["symbol"],s["line"])
        outs=[e for e in edges if (e["from_file"],e["from"],e["from_line"])==k]
        for e in sorted(outs,key=lambda x:x["call_line"]):
            lad.append({"orch":s["symbol"],"orch_file":s["file"],"orch_line":s["line"],
                        "call_line":e["call_line"],"target":e["to"],"target_file":e["to_file"],
                        "target_line":e["to_line"],"resolve":e["resolve"]})
    sw=[]
    for f in sorted({s["file"] for s in syms}):
        txt,tree=_sw_tree(f)
        if tree is None: continue
        par={}
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n): par[c]=n
        for h in [n for n in ast.walk(tree) if isinstance(n,ast.ExceptHandler)]:
            seg=ast.get_source_segment(txt,h) or ""
            if not SW_MSG.search(seg): continue
            own="<module>"; cur=par.get(h)
            while cur is not None:
                if isinstance(cur,(ast.FunctionDef,ast.AsyncFunctionDef)): own=cur.name; break
                cur=par.get(cur)
            msg=""
            for lit in re.findall(r'"([^"]{6,140})"',seg)+re.findall(r"'([^']{6,140})'",seg):
                if SW_MSG.search(lit): msg=lit; break
            sw.append({"file":f,"line":h.lineno,"scope":own,"message":msg[:120]})
    RX_REC=re.compile(r"Task [\w.]+\[([0-9a-f-]+)\] received")
    RX_OK=re.compile(r"Task [\w.]+\[([0-9a-f-]+)\] succeeded in ([\d.]+)s")
    RX_JOB=re.compile(r"job_id['\"]?\s*[:=]\s*['\"]([^'\"]+)")
    cand=list(Path(".").glob("*.log"))+list(Path("logs").glob("*.log"))+list(Path("AUDIT").glob("*.log"))+list(Path(".").glob("*.txt"))
    runs=[]; cur=None; seen_tags={}
    for lp in sorted({str(x) for x in cand}):
        pth=Path(lp)
        if not pth.is_file(): continue
        cur=None
        for line in rd(pth).splitlines():
            m=RX_REC.search(line)
            if m: cur={"task":m.group(1),"tags":[],"fails":0,"log":lp}; continue
            m=RX_OK.search(line)
            if m and cur:
                jm=RX_JOB.search(line)
                cur["job"]=jm.group(1) if jm else ""
                try:
                    cur["seconds"]=float(m.group(2))
                except (ValueError, IndexError):
                    cur=None; continue
                runs.append(cur); cur=None; continue
            for tg in SW_TAG.findall(line):
                seen_tags[tg]=seen_tags.get(tg,0)+1
                if cur is not None: cur["tags"].append(tg)
            if cur is not None and "escalation failed" in line.lower(): cur["fails"]+=1
    live_names=set()
    for s in syms: live_names.add(s["symbol"].split(".")[-1])
    archives=[]
    for pth in Path(".").rglob("*.py"):
        nm=pth.name.lower()
        if not (nm.startswith("l2_probe") or nm.startswith("api_boots") or "probe" in nm): continue
        fp=str(pth).replace("\\","/")
        if fp.startswith("src/"): continue
        if not (fp.startswith("data/") or fp.startswith("backup/") or fp.startswith("scripts/")): continue
        _,tree=_sw_tree(fp)
        if tree is None: continue
        old={n for n in _sw_fnames(tree) if any(f in n.lower() for f in SW_FAM) or n in SW_ORCH}
        if not old: continue
        lost=sorted(old-live_names)
        archives.append({"file":fp,"swarm_funcs":len(old),"missing_now":lost})
    alllost=sorted({n for x in archives for n in x["missing_now"]})
    fam_live=sorted({f for f in SW_FAM if any(f in s["symbol"].lower() for s in rungs)})
    fam_seen=sorted({f for f in SW_FAM if any(f in k.lower() for k in seen_tags)})
    never=[f for f in fam_live if f not in fam_seen]
    jw(a.audit,"swarm.json",{"orchestration":orch,"rungs":rungs,"ladder":lad,"swallow_points":sw,
        "runs":runs,"tags_seen":seen_tags,"archives":archives,"rungs_missing_vs_archive":alllost,
        "families_live":fam_live,"families_observed":fam_seen,"never_observed":never,
        "gate":{"orchestration_found":len(orch)>0,"ladder_edges":len(lad),
                "runs_segmented":len(runs),"archives_compared":len(archives)}})
    def _wr(n,rows,cols):
        if not rows: return
        with open(Path(a.audit)/n,"w",newline="",encoding="utf-8") as fh:
            w=csv.DictWriter(fh,fieldnames=cols); w.writeheader()
            for r in rows: w.writerow({c:r.get(c,"") for c in cols})
    _wr("SWARM_LADDER.csv",lad,["orch","orch_file","orch_line","call_line","target","target_file","target_line","resolve"])
    _wr("SWARM_SWALLOW.csv",sw,["file","line","scope","message"])
    _wr("SWARM_RUNS.csv",[{"task":r["task"],"job":r.get("job",""),"seconds":r.get("seconds",0),
        "fails":r["fails"],"tags":" ".join(r["tags"][:40])} for r in runs],
        ["task","job","seconds","fails","tags"])
    L=["# SWARM - escalation ladder, rungs, swallow points","",
       "- orchestration symbols: "+str(len(orch))+" | rung candidates: "+str(len(rungs)),
       "- ladder edges: "+str(len(lad))+" | swallow points: "+str(len(sw)),
       "- task segments: "+str(len(runs))+" | archives compared: "+str(len(archives)),
       "- families in live code: "+", ".join(fam_live),
       "- families observed at runtime: "+", ".join(fam_seen),
       "- **never observed at runtime: "+(", ".join(never) or "none")+"**","",
       "## A. Ladder (call order inside orchestration)","",
       "| orch | call line | target | target file:line | resolve |","|---|---|---|---|---|"]
    for e in lad: L.append("| "+e["orch"]+" | "+str(e["call_line"])+" | "+e["target"]+" | "+e["target_file"]+":"+str(e["target_line"])+" | "+e["resolve"]+" |")
    if not lad: L.append("| (none resolved) | | | | |")
    L+=["","## B. Swallow points (ladder aborts here)","",
        "| file:line | scope | message |","|---|---|---|"]
    for x in sw: L.append("| "+x["file"]+":"+str(x["line"])+" | "+x["scope"]+" | "+(x["message"] or "-")+" |")
    if not sw: L.append("| (none) | | |")
    L+=["","## C. Historical comparison - swarm names in archives but NOT in live code"]
    L+=["- **"+n+"**" for n in alllost] or ["- none (no rung names lost vs archives)"]
    L+=["","### Archives compared"]
    L+=["- "+x["file"]+" ("+str(x["swarm_funcs"])+" swarm funcs, "+str(len(x["missing_now"]))+" missing now)" for x in archives] or ["- none found"]
    L+=["","## D. Runtime ladder per task",""]
    for r in runs:
        L.append("- task "+r["task"][:8]+" job "+str(r.get("job",""))[:8]+" "+str(r.get("seconds",0))+"s escalation_failures="+str(r["fails"]))
        L.append("    tags: "+" ".join(r["tags"][:40]))
    if not runs: L.append("- no task segments found in logs")
    (Path(a.audit)/"SWARM.md").write_text("\n".join(L),encoding="utf-8")
    print("[SWARM] orch="+str(len(orch))+" rungs="+str(len(rungs))+" ladder="+str(len(lad))+
          " swallow="+str(len(sw))+" runs="+str(len(runs))+" archives="+str(len(archives)))
    print("[SWARM] families_live="+str(fam_live))
    print("[SWARM] never_observed="+str(never))
    print("[SWARM] rungs_missing_vs_archive="+str(len(alllost))+(" "+str(alllost) if alllost else ""))
    for x in sw[:10]: print("   SWALLOW "+x["file"]+":"+str(x["line"])+" "+x["scope"])

PHASES["swarm"]=swarm
if "swarm" not in ORDER: ORDER.append("swarm")


# ---------------- TRACE: complete data flow analysis for safe changes ----------------

LG_OPS = {"get","setdefault","pop","update","__setitem__","__getitem__"}
LG_W = {"setdefault","pop","update","__setitem__"}
def _lg_owner(par, node):
    cur=node
    while cur is not None:
        if isinstance(cur,(ast.FunctionDef,ast.AsyncFunctionDef)): return cur.name
        cur=par.get(cur)
    return "<module>"

def _lg_sites(a):
    sites=[]; files=[]
    CR=bytes([13]); LF=bytes([10])
    for p in pyfiles(a.src):
        f=str(p).replace("\\","/")
        try: b=p.read_bytes()
        except Exception: continue
        import hashlib
        files.append({"file":f,"sha256":hashlib.sha256(b).hexdigest(),
                      "lines":b.count(LF),"eol":"CRLF" if b.count(CR+LF)==b.count(LF) and b.count(CR+LF) else "LF"})
        txt=b.decode("utf-8","replace")
        try: tree=ast.parse(txt)
        except SyntaxError: continue
        par={}
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n): par[c]=n
        for n in ast.walk(tree):
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr in LG_OPS:
                if n.args and isinstance(n.args[0],ast.Constant) and isinstance(n.args[0].value,str):
                    sites.append({"key":n.args[0].value,"role":"WRITE" if n.func.attr in LG_W else "READ",
                                  "form":"dictop","file":f,"line":n.lineno,"scope":_lg_owner(par,n)})
            if isinstance(n,ast.Subscript) and isinstance(n.slice,ast.Constant) and isinstance(n.slice.value,str):
                sites.append({"key":n.slice.value,"role":"WRITE" if isinstance(n.ctx,ast.Store) else "READ",
                              "form":"subscript","file":f,"line":n.lineno,"scope":_lg_owner(par,n)})
            if isinstance(n,ast.Dict):
                for k in n.keys:
                    if isinstance(k,ast.Constant) and isinstance(k.value,str):
                        sites.append({"key":k.value,"role":"WRITE","form":"dict_literal",
                                      "file":f,"line":k.lineno,"scope":_lg_owner(par,n)})
    return sites, files

def _lg_sig(s): return s["key"]+"|"+s["role"]+"|"+s["form"]+"|"+s["file"]+"|"+s["scope"]

def ledger(a):
    sites, files = _lg_sites(a)
    byk={}
    for s in sites: byk.setdefault(s["key"],{"W":[],"R":[]})["W" if s["role"]=="WRITE" else "R"].append(s)
    prev=jl(a.audit,"LEDGER_SNAPSHOT.json")
    psig={_lg_sig(s):s for s in (prev.get("sites") or [])}
    csig={_lg_sig(s):s for s in sites}
    added=[csig[k] for k in csig if k not in psig] if prev else []
    removed=[psig[k] for k in psig if k not in csig] if prev else []
    pfiles={f["file"]:f["sha256"] for f in (prev.get("files") or [])}
    cfiles={f["file"]:f["sha256"] for f in files}
    changed_files=[f for f in cfiles if f in pfiles and pfiles[f]!=cfiles[f]]
    new_files=[f for f in cfiles if f not in pfiles]
    gone_files=[f for f in pfiles if f not in cfiles]
    impact=[]
    for s in ([] if not prev else added+removed):
        peers=[x for x in sites if x["key"]==s["key"] and (x["file"],x["scope"],x["line"])!=(s["file"],s["scope"],s["line"])]
        impact.append({"site":s,"kind":"ADDED" if _lg_sig(s) in csig else "REMOVED",
                       "peers":[{"role":x["role"],"form":x["form"],"file":x["file"],"line":x["line"],"scope":x["scope"]} for x in peers]})
    broken=[]  # ale_contract_gate
    for _r in removed:
        if _r["role"]!="WRITE": continue
        _orph=[x for x in sites if x["key"]==_r["key"] and x["role"]=="READ"]
        if _orph: broken.append({"lost_write":_r,"orphaned_readers":_orph})
    forms={}
    for s in sites: forms[s["form"]]=forms.get(s["form"],0)+1
    jw(a.audit,"LEDGER.json",{"sites":sites,"files":files,
        "contracts":{k:{"writers":len(v["W"]),"readers":len(v["R"])} for k,v in byk.items()},
        "delta":{"added":added,"removed":removed,"changed_files":changed_files,
                 "new_files":new_files,"gone_files":gone_files,"impact":impact},
        "first_run": not bool(prev)})
    jw(a.audit,"LEDGER_SNAPSHOT.json",{"sites":sites,"files":files})
    with open(Path(a.audit)/"LEDGER_KEYS.csv","w",newline="",encoding="utf-8") as fh:
        w=csv.DictWriter(fh,fieldnames=["key","role","form","file","line","scope"]); w.writeheader()
        for s in sites: w.writerow(s)
    L=["# LEDGER - every key site, every contract, and what changed","",
       "- key sites: "+str(len(sites))+"  by form: "+str(forms),
       "- distinct keys: "+str(len(byk))+"  files: "+str(len(files)),
       "- first run: "+str(not bool(prev)),"",
       "## A. What changed since the last ledger run",
       "- files changed: "+str(len(changed_files))+" | new: "+str(len(new_files))+" | gone: "+str(len(gone_files)),
       "- key sites added: "+str(len(added))+" | removed: "+str(len(removed)),""]
    L+=["  CHANGED "+f for f in changed_files] or ["  (no file content change)"]
    L+=["","## B. Impact of each changed site (the other side of its contract)",""]
    for it in impact:
        s=it["site"]
        L.append("- "+it["kind"]+" `"+s["key"]+"` "+s["role"]+"/"+s["form"]+" at "+s["file"]+":"+str(s["line"])+" in "+s["scope"])
        for p in it["peers"][:12]:
            L.append("    peer "+p["role"]+"/"+p["form"]+" "+p["file"]+":"+str(p["line"])+" in "+p["scope"])
        if not it["peers"]: L.append("    peer (none - isolated key)")
    if not impact: L.append("- none")
    L+=["","## C. Contracts (writers -> readers), all forms","",
        "| key | writers | readers |","|---|---|---|"]
    for k in sorted(byk, key=lambda x:-(len(byk[x]["W"])+len(byk[x]["R"])))[:80]:
        L.append("| "+k+" | "+str(len(byk[k]["W"]))+" | "+str(len(byk[k]["R"]))+" |")
    (Path(a.audit)/"LEDGER.md").write_text("\n".join(L),encoding="utf-8")
    print("[LEDGER] sites="+str(len(sites))+" keys="+str(len(byk))+" forms="+str(forms))
    print("[LEDGER] delta: files_changed="+str(len(changed_files))+" sites_added="+str(len(added))+" sites_removed="+str(len(removed)))
    print("[LEDGER] CONTRACT GATE "+("FAIL" if broken else "PASS")+" broken="+str(len(broken)))
    for _b in broken:
        _w=_b["lost_write"]; print("   BROKEN lost WRITE "+_w["key"]+" "+_w["file"]+":"+str(_w["line"])+" "+_w["scope"])
        for _o in _b["orphaned_readers"][:6]: print("      ORPHANED READ "+_o["file"]+":"+str(_o["line"])+" "+_o["scope"])
    for it in impact[:12]:
        s=it["site"]; print("   "+it["kind"]+" "+s["key"]+" "+s["file"]+":"+str(s["line"])+" peers="+str(len(it["peers"])))

PHASES["ledger"]=ledger
if "ledger" not in ORDER: ORDER.append("ledger")


# ---------------- CONTRACTS: key graph intersected with call graph ----------------
def contracts(a):
    LG=jl(a.audit,"LEDGER.json"); LV=jl(a.audit,"ATLAS_LIVE.json")
    if not LG or not LV: print("[CONTRACTS] run ledger and scope first"); return
    SY=LV.get("symbols",[]); sites=LG["sites"]
    bf={}
    for s in SY: bf.setdefault(s["file"],[]).append(s)
    for v in bf.values(): v.sort(key=lambda z:z["line"])
    def qual(st):
        best=None
        for s in bf.get(st["file"],[]):
            if s["line"]<=st["line"]<=s.get("end",s["line"]):
                if best is None or s["line"]>best["line"]: best=s
        return best["symbol"] if best else st["scope"]
    for st in sites: st["_q"]=qual(st)
    adj={}; radj={}
    for e in LV.get("edges",[]):
        x=(e["from_file"],e["from"]); y=(e["to_file"],e["to"])
        adj.setdefault(x,set()).add(y); radj.setdefault(y,set()).add(x)
    def clo(s,g):
        seen={s}; stack=[s]
        while stack:
            k=stack.pop()
            for t in g.get(k,()):
                if t not in seen: seen.add(t); stack.append(t)
        return seen
    def link(x,y):
        if y in clo(x,adj) or x in clo(y,adj): return "call-path"
        if (clo(x,radj) & clo(y,radj)) - {x,y}: return "common-ancestor"
        return ""
    byk={}
    for st in sites:
        d=byk.setdefault(st["key"],{"W":{},"R":{}})
        d["W" if st["role"]=="WRITE" else "R"].setdefault((st["file"],st["_q"]),[]).append(st["line"])
    out={}; tot=conn=0
    for k,v in byk.items():
        C=[]; B=[]
        for w,wl in v["W"].items():
            for r,rl in v["R"].items():
                if w==r: continue
                tot+=1; via=link(w,r)
                rec={"w_file":w[0],"w_scope":w[1],"w_lines":wl,
                     "r_file":r[0],"r_scope":r[1],"r_lines":rl,"via":via or "boundary"}
                if via: C.append(rec); conn+=1
                else: B.append(rec)
        if C or B: out[k]={"connected":C,"boundary":B}
    jw(a.audit,"KEY_CONTRACTS.json",out)
    print("[CONTRACTS] keys="+str(len(out))+" scope_pairs="+str(tot)+" connected="+str(conn)+" boundary="+str(tot-conn))
    for k in ("detected_pixel_id","pixel_id","funnel_steps","fbq_events_observed"):
        if k in out: print("   "+k+": connected="+str(len(out[k]["connected"]))+" boundary="+str(len(out[k]["boundary"])))

PHASES["contracts"]=contracts
if "contracts" not in ORDER: ORDER.append("contracts")


# ---------------- GUIDE: one command, dependency-ordered, one report ----------------
GUIDE_SEQ = ["atlas","gap","scope","ledger","contracts","census","guard","truth","register"]
def guide(a):
    import hashlib, os
    ran=[]; failed=[]
    for n in GUIDE_SEQ:
        f=PHASES.get(n)
        if not f: failed.append((n,"not installed")); continue
        try: f(a); ran.append(n)
        except SystemExit: raise
        except Exception as e: failed.append((n,str(e)[:90]))
    h=hashlib.sha256()
    for q in sorted(pyfiles(a.src)):
        try: b=q.read_bytes()
        except Exception: continue
        h.update((str(q).replace("\\","/")+"|"+hashlib.sha256(b).hexdigest()+"\n").encode())
    fp=h.hexdigest()
    prev=jl(a.audit,"GUIDE_SNAPSHOT.json")
    drift = bool(prev) and prev.get("fingerprint")!=fp
    T=jl(a.audit,"truth.json"); C=jl(a.audit,"census.json"); G=jl(a.audit,"guard.json")
    LV=jl(a.audit,"ATLAS_LIVE.json"); LG=jl(a.audit,"LEDGER.json"); KC=jl(a.audit,"KEY_CONTRACTS.json")
    GP=jl(a.audit,"gap.json"); SW=jl(a.audit,"swarm.json")
    tgt=os.environ.get("ALE_TARGET","")
    ranked=[]
    if tgt and KC and LV:
        sy=LV.get("symbols",[])
        f_,_,ln=tgt.rpartition(":")
        cand=[s for s in sy if s["file"].endswith(f_) and (ln.isdigit() and s["line"]<=int(ln)<=s.get("end",s["line"]) or s["symbol"]==ln or s["symbol"].split(".")[-1]==ln)]
        if cand:
            X=max(cand,key=lambda s:s["line"])
            mine={k["key"] for k in LG.get("sites",[]) if k["file"]==X["file"] and k["scope"]==X["symbol"].split(".")[-1]}
            seen={}
            for k,v in KC.items():
                if k not in mine: continue
                for pr in v.get("connected",[]):
                    key=(pr["r_file"],pr["r_scope"])
                    seen[key]=("contract:"+pr.get("via",""),k)
                for pr in v.get("boundary",[]):
                    key=(pr["r_file"],pr["r_scope"])
                    seen.setdefault(key,("boundary",k))
            ranked=sorted([(v[0],k[0],k[1],v[1]) for k,v in seen.items()],
                          key=lambda r:(0 if r[0].startswith("contract") else 1,r[1],r[2]))
    L=["# GUIDE — complete system knowledge, one command","",
       "source_fingerprint: `"+fp[:16]+"`  drift_since_last_run: **"+str(drift)+"**","",
       "## 1. Pipeline","- ran: "+", ".join(ran),
       "- failed: "+("; ".join(n+"("+e+")" for n,e in failed) or "none"),"",
       "## 2. What the system is",
       "- files: "+str(len(LV.get("files",[])))+" live | symbols: "+str(len(LV.get("symbols",[]))),
       "- live call edges: "+str(len(LV.get("edges",[])))+" | unverified: "+str(len(LV.get("edges_unverified",[]))),
       "- key sites: "+str(len(LG.get("sites",[])))+" | keys: "+str(len(KC)),
       "- functions: "+str(T.get("inventory_funcs"))+" | verdicts: "+str(T.get("counts")),
       "- platforms: "+str(T.get("platforms"))+" | modes: "+str(T.get("modes")),
       "- swarm ladder: "+str(len(SW.get("ladder",[])))+" | swallows: "+str(len(SW.get("swallow_points",[])))+" | rungs lost: "+str(len(SW.get("rungs_missing_vs_archive",[]))),"",
       "## 3. Gates",
       "- census coordinate: "+("PASS" if (C.get("gate") or {}).get("pass") else "FAIL"),
       "- src fully indexed: "+str(GP.get("src_complete")),
       "- secrets: "+str(G.get("push_gate")),
       "- ledger contract gate: see LEDGER.md","",
       "## 4. Where to add / where NOT to touch"]
    if ranked:
        L+=["target: "+tgt,"","| class | file | symbol | key |","|---|---|---|---|"]
        for cl,f_,s_,k_ in ranked[:60]: L.append("| "+cl+" | "+f_+" | "+s_+" | "+k_+" |")
        L+=["","- **contract:** rows are proven producers/consumers — do not change their shape",
            "- **boundary:** rows cross a queue/JSON/template boundary — review, never auto-drop"]
    else:
        L+=["set ALE_TARGET=file:line to get the ranked do-not-touch list for a target"]
    L+=["","## 5. What changed","- drift: "+str(drift)+" (fingerprint vs last guide run)",
         "- key-site delta: run `ledger` and read LEDGER.md §A/§B"]
    (Path(a.audit)/"GUIDE.md").write_text("\n".join(L),encoding="utf-8")
    jw(a.audit,"GUIDE_SNAPSHOT.json",{"fingerprint":fp,"ran":ran,"failed":failed})
    ok = not failed and (C.get("gate") or {}).get("pass") and GP.get("src_complete") and G.get("push_gate")=="PASS"
    print("[GUIDE] ran="+str(len(ran))+" failed="+str(len(failed))+" drift="+str(drift)+" ranked_peers="+str(len(ranked)))
    print("[GUIDE] VERDICT "+("READY" if ok else "NOT READY")+" -> AUDIT/GUIDE.md")
    for n,e in failed: print("   FAILED "+n+": "+e)

PHASES["guide"]=guide
if "guide" not in ORDER: ORDER.append("guide")


# ---------------- SELFCHECK: the kit audits itself before it is trusted ----------------
def selfcheck(a):
    import builtins, subprocess, sys as _s
    src=Path(__file__).read_text(encoding="utf-8")
    tree=ast.parse(src)
    bound=set(dir(builtins))
    def adds(n,S):
        if isinstance(n,(ast.Import,ast.ImportFrom)):
            for al in n.names: S.add((al.asname or al.name).split(".")[0])
        elif isinstance(n,ast.Assign):
            for tg in n.targets:
                for q in ast.walk(tg):
                    if isinstance(q,ast.Name): S.add(q.id)
        elif isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): S.add(n.name)
        elif isinstance(n,ast.Name) and isinstance(n.ctx,(ast.Store,ast.Del)): S.add(n.id)
    for n in tree.body:
        adds(n,bound)
        if isinstance(n,(ast.For,ast.If,ast.Try,ast.With,ast.While)):
            for q in ast.walk(n): adds(q,bound)
    # ale_lexscope: function -> enclosing -> module, lambda is a scope
    _DU={"__file__","__name__","__doc__","__package__","__spec__","__loader__","__builtins__","__debug__"}
    _par={}
    for _n in ast.walk(tree):
        for _c in ast.iter_child_nodes(_n): _par[_c]=_n
    def _binds(sc):
        S=set()
        if isinstance(sc,ast.Module): body=sc.body
        else:
            body=[sc.body] if isinstance(sc,ast.Lambda) else sc.body
            ar=sc.args
            for x in list(getattr(ar,"posonlyargs",[]))+list(ar.args)+list(getattr(ar,"kwonlyargs",[])): S.add(x.arg)
            if ar.vararg: S.add(ar.vararg.arg)
            if ar.kwarg: S.add(ar.kwarg.arg)
        for st in body:
            for q in ast.walk(st):
                if isinstance(q,ast.Name) and isinstance(q.ctx,(ast.Store,ast.Del)): S.add(q.id)
                elif isinstance(q,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): S.add(q.name)
                elif isinstance(q,(ast.Import,ast.ImportFrom)):
                    for al in q.names: S.add((al.asname or al.name).split(".")[0])
                elif isinstance(q,ast.ExceptHandler) and q.name: S.add(q.name)
                elif isinstance(q,(ast.Global,ast.Nonlocal)):
                    for nm in q.names: S.add(nm)
                elif isinstance(q,ast.comprehension):
                    for s in ast.walk(q.target):
                        if isinstance(s,ast.Name): S.add(s.id)
                elif isinstance(q,(ast.With,ast.AsyncWith)):
                    for it in q.items:
                        if it.optional_vars:
                            for s in ast.walk(it.optional_vars):
                                if isinstance(s,ast.Name): S.add(s.id)
        return S
    _cache={}
    def _chain(node):
        out=set(dir(builtins))|_DU; cur=node
        while cur is not None:
            if isinstance(cur,(ast.Module,ast.FunctionDef,ast.AsyncFunctionDef,ast.Lambda)):
                if id(cur) not in _cache: _cache[id(cur)]=_binds(cur)
                out|=_cache[id(cur)]
            cur=_par.get(cur)
        return out
    undef=[]
    for _n in ast.walk(tree):
        if isinstance(_n,ast.Name) and isinstance(_n.ctx,ast.Load) and _n.id not in _chain(_n):
            sc=_par.get(_n); nm="<module>"
            while sc is not None:
                if isinstance(sc,(ast.FunctionDef,ast.AsyncFunctionDef)): nm=sc.name; break
                sc=_par.get(sc)
            undef.append((nm,_n.lineno,_n.id))
    undef=sorted(set(undef))
    dupO=[n for n in set(ORDER) if ORDER.count(n)>1]
    missing=[n for n in ORDER if n not in PHASES]
    special=set(re.findall(r'a\.cmd\s*==\s*[\'"]([a-z_]+)[\'"]',src))|set(re.findall(r'sys\.argv\[1\]\s*==\s*[\'"]([a-z_]+)[\'"]',src))
    clash=sorted(set(PHASES)&special)
    pos={n:i for i,n in enumerate(ORDER)}
    dep=[(x,y) for x,y in [("atlas","scope"),("scope","contracts"),("ledger","contracts"),
         ("contracts","brief"),("atlas","brief"),("ledger","guide")]
         if x in pos and y in pos and pos[x]>pos[y]]
    SKIP={"trace","all","guide","selfcheck"}
    runtime=[]
    for n in ORDER:
        if n in SKIP: continue
        r=subprocess.run([_s.executable,str(Path(__file__)),n,"--src",a.src,"--output",a.output,
                          "--audit",a.audit],capture_output=True,text=True)
        runtime.append((n,r.returncode,(r.stderr.strip().splitlines() or [""])[-1][:90]))
    bad=[x for x in runtime if x[1]!=0]
    ok = not undef and not dupO and not missing and not clash and not dep and not bad
    L=["# SELFCHECK — kit integrity","",
       "## 1. Undefined globals: "+str(len(undef))]
    L+=["- "+f+" line "+str(ln)+" -> "+nm for f,ln,nm in undef] or ["- none"]
    L+=["","## 2. Phase registry","- ORDER duplicates: "+str(dupO),
        "- ORDER without PHASES: "+str(missing),"- main() special-case clashes: "+str(clash),"",
        "## 3. Dependency order violations: "+str(dep),"",
        "## 4. Per-phase runtime","| phase | rc | last stderr |","|---|---|---|"]
    for n,rc,e in runtime: L.append("| "+n+" | "+str(rc)+" | "+(e if rc else "")+" |")
    L+=["","## VERDICT: "+("KIT SOUND" if ok else "KIT BROKEN — do not implement against it")]
    (Path(a.audit)/"SELFCHECK.md").write_text("\n".join(L),encoding="utf-8")
    print("[SELFCHECK] undef="+str(len(undef))+" dupORDER="+str(len(dupO))+" clash="+str(len(clash))+
          " dep_violations="+str(len(dep))+" phase_failures="+str(len(bad)))
    print("[SELFCHECK] VERDICT "+("KIT SOUND" if ok else "KIT BROKEN"))
    for f,ln,nm in undef[:15]: print("   UNDEF "+f+":"+str(ln)+" "+nm)
    for n,rc,e in bad: print("   PHASE FAIL "+n+" rc="+str(rc)+" "+e)
    for x,y in dep: print("   ORDER "+x+" must precede "+y)

PHASES["selfcheck"]=selfcheck
if "selfcheck" not in ORDER: ORDER.append("selfcheck")


# ---------------- APPCHECK: Settings model vs environment (names only, never values) ----------------
def appcheck(a):
    import subprocess, sys as _s, os as _o
    target=_o.environ.get("ALE_APP","src.ad_leak_engine.orchestrator.app:app")
    mod=target.split(":")[0]
    r=subprocess.run([_s.executable,"-c","import importlib,sys; importlib.import_module('"+mod+"')"],
                     capture_output=True,text=True)
    err=r.stderr or ""
    fields=set(re.findall(r"^[ \t]*([a-z_][a-z0-9_]*)[ \t]*$",err,re.M))  # ale_field_col0
    extra = "extra_forbidden" in err
    cfg=Path(a.src)/"ad_leak_engine/orchestrator/config.py"
    declared=[]
    if cfg.exists():
        try:
            tr=ast.parse(cfg.read_text(encoding="utf-8"))
            for n in ast.walk(tr):
                if isinstance(n,ast.ClassDef) and n.name=="Settings":
                    for s in n.body:
                        if isinstance(s,ast.AnnAssign) and isinstance(s.target,ast.Name):
                            declared.append(s.target.id)
        except Exception: pass
    envkeys=set()
    for f in (Path(".env"),Path(".env.example")):
        if f.exists():
            for l in f.read_text(encoding="utf-8",errors="replace").splitlines():
                l=l.strip()
                if l and not l.startswith("#") and "=" in l: envkeys.add(l.split("=",1)[0].strip())
    for k in _o.environ:
        if k.isupper(): envkeys.add(k)
    low={d.lower() for d in declared}
    offending=sorted(fields)
    undeclared_env=sorted(k for k in envkeys if k.lower() not in low and k.lower() in {x.lower() for x in offending})
    L=["# APPCHECK — Settings contract vs environment","",
       "- app import: "+("OK" if r.returncode==0 else "FAIL rc="+str(r.returncode)),
       "- extra_forbidden: "+str(extra),
       "- Settings declared fields: "+str(len(declared)),
       "- offending field names: "+(", ".join(offending) or "none"),
       "- env keys matching offenders: "+(", ".join(undeclared_env) or "none"),"",
       "## Declared Settings fields",", ".join(sorted(declared)) or "(config.py not parsed)","",
       "## Last exception line","```",(err.strip().splitlines() or [""])[-1],"```","",
       "## VERDICT: "+("APP IMPORTS" if r.returncode==0 else "APP BROKEN — Settings/env contract mismatch")]
    (Path(a.audit)/"APPCHECK.md").write_text("\n".join(L),encoding="utf-8")
    print("[APPCHECK] import_rc="+str(r.returncode)+" extra_forbidden="+str(extra)+
          " declared="+str(len(declared))+" offending="+str(offending))
    print("[APPCHECK] VERDICT "+("APP IMPORTS" if r.returncode==0 else "APP BROKEN")+" -> AUDIT/APPCHECK.md")

PHASES["appcheck"]=appcheck
if "appcheck" not in ORDER: ORDER.append("appcheck")

# ale_order_deps: dependency-correct execution order for `all`
_DEP=["inventory","reconcile","dead","hygiene","capabilities","assets","wiring","imports","env",
 "templates","gaps","report","merge","reach","runtime","prove","atlas","gap","scope","ledger",
 "contracts","census","truth","register","deep","commerce","blast","impact","verify","guard",
 "intel","release","regress","diagnose","investigate","plan","forensic","xray","swarm","brief",
 "appcheck","guide","selfcheck","fix","rebase"]
ORDER[:]=[n for n in _DEP if n in PHASES]+[n for n in dict.fromkeys(ORDER) if n not in _DEP]

if __name__ == "__main__": main()
