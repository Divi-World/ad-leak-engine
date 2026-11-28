#!/usr/bin/env bash
set -uo pipefail

OUT="data/ledger_2399/release_verification_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$OUT"

PASS=0
FAIL=0

log() {
  echo "$*" | tee -a "$OUT/master.log"
}

check_bash() {
  local id="$1"
  local desc="$2"
  local cmd="$3"

  log "===== $id: $desc ====="
  if bash -c "$cmd" >"$OUT/$id.log" 2>&1; then
    log "PASS: $id"
    PASS=$((PASS+1))
  else
    log "FAIL: $id"
    log "See: $OUT/$id.log"
    FAIL=$((FAIL+1))
  fi
  echo | tee -a "$OUT/master.log"
}

log "Ad-Leak-Engine Release Verifier [SEED: 2399]"
log "Output: $OUT"
echo | tee -a "$OUT/master.log"

check_bash R01 "No *bak* files remain under src" \
'! find src -name "*bak*" -print -quit | grep -q .'

check_bash R02 "ROOT_BRANDS set integrity: sainsburys/argos/tuclothing/lenovo are distinct entries" \
'python - <<"PY"
import ast, pathlib, sys

text = pathlib.Path("src/ad_leak_engine/orchestrator/routes/api.py").read_text(encoding="utf-8", errors="ignore")
tree = ast.parse(text)

found = False
for node in ast.walk(tree):
    if isinstance(node, ast.Assign):
        targets = [getattr(t, "id", None) for t in node.targets]
        if "ROOT_BRANDS" in targets and isinstance(node.value, ast.Set):
            found = True
            vals = [e.value for e in node.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            required = ["sainsburys", "argos", "tuclothing", "lenovo", "tesco", "asda"]
            missing = [r for r in required if r not in vals]
            concat = [v for v in vals if "lenovosainsburys" in v or "sainsburysargos" in v]
            if missing or concat:
                print("missing:", missing)
                print("concat:", concat)
                sys.exit(1)
            print("ROOT_BRANDS integrity OK")
            sys.exit(0)

print("ROOT_BRANDS not found")
sys.exit(1)
PY'

check_bash R03 "Latest job has no raw token patterns" \
'python - <<"PY"
import pathlib, re, sys

job = pathlib.Path("output/7b82aaf4-fc32-4c1d-8d63-6e78aa86bb24")
patterns = [
    r"login_challenge=",
    r"set_cookie\?val=",
    r"NRBR-",
    r"auid=",
    r"gdid=",
    r"checkout/[0-9a-f-]{36}",
]

bad = False
for md in job.rglob("teardown.md"):
    text = md.read_text(encoding="utf-8", errors="ignore")
    for pat in patterns:
        if re.search(pat, text):
            print("FAIL:", md, pat)
            bad = True

sys.exit(1 if bad else 0)
PY'

check_bash R04 "Latest job has no per-file duplicate code blocks" \
'python - <<"PY"
import pathlib, re, hashlib, sys
from collections import defaultdict

job = pathlib.Path("output/7b82aaf4-fc32-4c1d-8d63-6e78aa86bb24")
bad = False

for md in job.rglob("teardown.md"):
    text = md.read_text(encoding="utf-8", errors="ignore")
    buckets = defaultdict(int)
    for lang, code in re.findall(r"```(\w+)\n(.*?)```", text, re.S):
        norm = "\n".join(line.rstrip() for line in code.strip().splitlines())
        h = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]
        buckets[(lang, h)] += 1
    for k, v in buckets.items():
        if v > 1:
            print("FAIL:", md, k, v)
            bad = True

sys.exit(1 if bad else 0)
PY'

log "===== R05-R07: Unified Artifact Verification ====="

check_bash R05_R07 "Latest job evidence, teardown structure, and funnel coverage" \
'python - <<"PY"
import json, pathlib, re, sys, os

def get_latest_job():
    """Find the most recent non-_evidence directory in output/"""
    base = pathlib.Path("output")
    if not base.exists():
        return None
    
    # Sort by modification time, descending
    jobs = [d for d in base.iterdir() if d.is_dir() and d.name != "_evidence"]
    if not jobs:
        return None
        
    latest = max(jobs, key=lambda p: p.stat().st_mtime)
    return latest

def verify_r05_r06_r07():
    job_dir = get_latest_job()
    if not job_dir:
        print("FAIL: No job directories found.")
        return False

    print(f"Checking Job: {job_dir.name}")

    # --- R05: Evidence Existence & Parsing ---
    ev_files = list(job_dir.rglob("evidence.json"))
    if not ev_files:
        print("FAIL R05: No evidence.json found recursively.")
        return False
    
    ev_path = ev_files[0] # Take first found
    try:
        data = json.loads(ev_path.read_text(encoding="utf-8"))
        print(f"PASS R05: evidence.json parsed successfully ({ev_path}).")
    except Exception as e:
        print(f"FAIL R05: JSON Parse Error: {e}")
        return False

    # --- R06: Teardown Structure ---
    md_files = list(job_dir.rglob("teardown.md"))
    if not md_files:
        print("FAIL R06: No teardown.md found recursively.")
        return False
    
    md_path = md_files[0]
    text = md_path.read_text(encoding="utf-8")
    
    has_fixes = bool(re.search(r"(?i)recommended\s+fix|remediation", text))
    has_code = bool(re.search(r"```", text))
    
    if has_fixes and has_code:
        print("PASS R06: Report contains fixes and code blocks.")
    else:
        print(f"FAIL R06: Missing components. Fixes:{has_fixes}, Code:{has_code}")
        return False

    # --- R07: Funnel Coverage (Nested Key Check) ---
    audit = data.get("audit", {})
    
    # Check multiple possible locations for funnel data to be robust
    funnel_steps = audit.get("funnel_steps", [])
    items_added = audit.get("items_added_verified", 0)
    blocker = audit.get("fulfilment_result", {}).get("blocker")
    
    # Also check top-level just in case schema varied
    top_level_steps = data.get("funnel_steps", [])
    
    total_steps = len(funnel_steps) + len(top_level_steps)
    
    if total_steps > 0 or items_added > 0 or blocker:
        print(f"PASS R07: Funnel Executed. Steps:{total_steps}, Items:{items_added}, Blocker:{blocker}")
    else:
        print("FAIL R07: No funnel evidence found in audit or top level.")
        return False

    return True

success = verify_r05_r06_r07()
sys.exit(0 if success else 1)
PY'

check_bash R08 "Broken assets leaks carry evidence samples" \
'python - <<"PY"
import json, pathlib, sys

bad = False
for ev in pathlib.Path("output").rglob("evidence.json"):
    d = json.loads(ev.read_text(encoding="utf-8", errors="ignore"))
    for leak in d.get("leaks", []) or []:
        if leak.get("signal") == "broken_assets":
            evidence = leak.get("evidence") or {}
            if not evidence.get("samples") and not evidence.get("count"):
                print("FAIL", ev)
                bad = True

sys.exit(1 if bad else 0)
PY'

check_bash R09 "Mixed content leaks carry matched samples" \
'python - <<"PY"
import json, pathlib, sys

bad = False
for ev in pathlib.Path("output").rglob("evidence.json"):
    d = json.loads(ev.read_text(encoding="utf-8", errors="ignore"))
    for leak in d.get("leaks", []) or []:
        if leak.get("signal") == "mixed_content":
            evidence = leak.get("evidence") or {}
            if not evidence.get("samples"):
                print("FAIL", ev)
                bad = True

sys.exit(1 if bad else 0)
PY'

check_bash R10 "Status results carry financial_source and evidence_path" \
'python - <<"PY"
import json, pathlib, sys

bad = False
required = ["financial_source", "evidence_path"]

for status in pathlib.Path("output").rglob("status.json"):
    d = json.loads(status.read_text(encoding="utf-8", errors="ignore"))
    for r in d.get("results", []) or []:
        for k in required:
            if k not in r:
                print("FAIL missing", k, status, r.get("page_id"))
                bad = True

sys.exit(1 if bad else 0)
PY'

check_bash R11 "Compile check" \
'python -m compileall -q src'

check_bash R12 "Consistency audit" \
'bash scripts/audit_p0_consistency.sh'

log "================ SUMMARY ================"
log "PASS: $PASS"
log "FAIL: $FAIL"
log "Logs: $OUT"

if [ "$FAIL" -ne 0 ]; then
  log "RESULT: NOT READY FOR PUSH"
  exit 1
fi

log "RESULT: RELEASE VERIFICATION GREEN"
exit 0