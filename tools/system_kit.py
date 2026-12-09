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

if __name__ == "__main__": main()
