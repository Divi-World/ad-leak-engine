#!/usr/bin/env bash
set -uo pipefail

OUT="data/ledger_2399/verification_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$OUT"

FAIL_COUNT=0
PASS_COUNT=0

log() {
  echo "$*" | tee -a "$OUT/master.log"
}

check() {
  local id="$1"
  local desc="$2"
  shift 2

  log "===== $id: $desc ====="

  if "$@" >"$OUT/$id.log" 2>&1; then
    log "PASS: $id"
    PASS_COUNT=$((PASS_COUNT + 1))
  else
    log "FAIL: $id"
    log "See: $OUT/$id.log"
    FAIL_COUNT=$((FAIL_COUNT + 1))
  fi

  echo | tee -a "$OUT/master.log"
}

check_bash() {
  local id="$1"
  local desc="$2"
  local cmd="$3"

  log "===== $id: $desc ====="

  if bash -c "$cmd" >"$OUT/$id.log" 2>&1; then
    log "PASS: $id"
    PASS_COUNT=$((PASS_COUNT + 1))
  else
    log "FAIL: $id"
    log "See: $OUT/$id.log"
    FAIL_COUNT=$((FAIL_COUNT + 1))
  fi

  echo | tee -a "$OUT/master.log"
}

log "Ad-Leak-Engine Applied-Fix Verifier [SEED: 2399]"
log "Output directory: $OUT"
echo | tee -a "$OUT/master.log"

# ------------------------------------------------------------------
# V01 — Backup pollution removed
# ------------------------------------------------------------------
check_bash V01 "No .bak or backuprecent files remain under src" \
'! find src -name "*.bak*" -print -quit | grep -q . && ! find src -name "*backuprecent*" -print -quit | grep -q .'

# ------------------------------------------------------------------
# V02 — Seed 2399 reproducibility gate
# ------------------------------------------------------------------
check_bash V02 "No forbidden seed=42 / Random(42) remains" \
'! grep -RnE "seed=42|Random\(42\)" src --include=*.py'

# ------------------------------------------------------------------
# V03 — Platform signatures include enterprise commerce platforms
# ------------------------------------------------------------------
check_bash V03 "platform_fingerprint/signatures.py contains SFCC/Demandware/Magento/Hybris/Commercetools" \
'grep -q "\"sfcc\"" src/ad_leak_engine/platform_fingerprint/signatures.py &&
 grep -q "\"demandware\"" src/ad_leak_engine/platform_fingerprint/signatures.py &&
 grep -q "\"magento\"" src/ad_leak_engine/platform_fingerprint/signatures.py &&
 grep -q "\"hybris\"" src/ad_leak_engine/platform_fingerprint/signatures.py &&
 grep -q "\"commercetools\"" src/ad_leak_engine/platform_fingerprint/signatures.py'

# ------------------------------------------------------------------
# V04 — Platform detector has enterprise commerce precedence
# ------------------------------------------------------------------
check_bash V04 "platform_fingerprint/detector.py contains enterprise commerce header precedence" \
'grep -qE "ENTERPRISE_HEADER_MAP|Enterprise commerce header|PHASE 0" src/ad_leak_engine/platform_fingerprint/detector.py'

# ------------------------------------------------------------------
# V05 — Platform detector no longer lets Next.js immediately override commerce platform
# ------------------------------------------------------------------
check_bash V05 "detector.py uses framework_candidate / commerce precedence instead of immediate nextjs return" \
'grep -q "framework_candidate" src/ad_leak_engine/platform_fingerprint/detector.py &&
 grep -q "_COMMERCE_PLATFORMS" src/ad_leak_engine/platform_fingerprint/detector.py'

# ------------------------------------------------------------------
# V06 — API header fallback is not blocked by high-confidence nextjs
# ------------------------------------------------------------------
check_bash V06 "api.py header fallback uses commerce-platform set, not only custom/conf < 0.85" \
'grep -q "_COMMERCE_PLATFORMS" src/ad_leak_engine/orchestrator/routes/api.py &&
 grep -q "platform not in _COMMERCE_PLATFORMS" src/ad_leak_engine/orchestrator/routes/api.py'

# ------------------------------------------------------------------
# V07 — API fix-platform mapping routes SFCC/Demandware/Magento/Hybris to custom
# ------------------------------------------------------------------
check_bash V07 "api.py maps sfcc/demandware/magento/hybris/commercetools to custom generator" \
'grep -q "\"sfcc\": *\"custom\"" src/ad_leak_engine/orchestrator/routes/api.py &&
 grep -q "\"demandware\": *\"custom\"" src/ad_leak_engine/orchestrator/routes/api.py &&
 grep -q "\"magento\": *\"custom\"" src/ad_leak_engine/orchestrator/routes/api.py &&
 grep -q "\"hybris\": *\"custom\"" src/ad_leak_engine/orchestrator/routes/api.py &&
 grep -q "\"commercetools\": *\"custom\"" src/ad_leak_engine/orchestrator/routes/api.py'

# ------------------------------------------------------------------
# V08 — Bundle sanitizer has URL redaction helpers
# ------------------------------------------------------------------
check_bash V08 "outreach/bundle.py contains redaction helpers" \
'grep -q "_redact_url" src/ad_leak_engine/outreach/bundle.py &&
 grep -q "_SENSITIVE_QUERY_KEYS" src/ad_leak_engine/outreach/bundle.py'

# ------------------------------------------------------------------
# V09 — Bundle sanitizer handles blocked_requests, not only network_requests
# ------------------------------------------------------------------
check_bash V09 "outreach/bundle.py sanitizes blocked_requests" \
'grep -q "blocked_requests" src/ad_leak_engine/outreach/bundle.py &&
 grep -q "_summarize_blocked_requests" src/ad_leak_engine/outreach/bundle.py'

# ------------------------------------------------------------------
# V10 — Bundle writes machine-readable evidence.json
# ------------------------------------------------------------------
check_bash V10 "outreach/bundle.py writes evidence.json" \
'grep -q "evidence.json" src/ad_leak_engine/outreach/bundle.py &&
 grep -q "evidence_payload" src/ad_leak_engine/outreach/bundle.py'

# ------------------------------------------------------------------
# V11 — Bundle has proper logger import/definition
# ------------------------------------------------------------------
check_bash V11 "outreach/bundle.py defines logger before using logger.warning" \
'grep -q "get_logger" src/ad_leak_engine/outreach/bundle.py ||
 grep -q "^logger = " src/ad_leak_engine/outreach/bundle.py'

# ------------------------------------------------------------------
# V12 — L2 tracking has live transmission evidence override
# ------------------------------------------------------------------
check_bash V12 "l2_tracking.py contains _live_transmission_evidence override" \
'grep -q "_live_transmission_evidence" src/ad_leak_engine/leak_scan/l2_tracking.py'

# ------------------------------------------------------------------
# V13 — L2 tracking does not emit telemetry_blind_spot when live transmission evidence exists
# ------------------------------------------------------------------
check_bash V13 "l2_tracking.py branches away from telemetry_blind_spot on live evidence" \
'grep -q "partial_observation_after_escalation" src/ad_leak_engine/leak_scan/l2_tracking.py ||
 grep -q "PARTIAL_AFTER_ESCALATION" src/ad_leak_engine/leak_scan/l2_tracking.py ||
 grep -q "enterprise_security_wall" src/ad_leak_engine/leak_scan/l2_tracking.py'

# ------------------------------------------------------------------
# V14 — Big-brand detector includes Sainsburys/Argos/TU family
# ------------------------------------------------------------------
check_bash V14 "api.py ROOT_BRANDS or aliases include sainsburys/argos/tuclothing" \
'grep -qE "\"sainsburys\"|\"argos\"|\"tuclothing\"" src/ad_leak_engine/orchestrator/routes/api.py'

# ------------------------------------------------------------------
# V15 — Big-brand functional test
# ------------------------------------------------------------------
check_bash V15 "is_big_brand_domain returns True for Tu/Argos/Sainsburys and False for SMB prospects" \
'python - <<"PY"
from src.ad_leak_engine.orchestrator.routes.api import is_big_brand_domain

tests = {
    "https://tuclothing.sainsburys.co.uk": True,
    "https://www.argos.co.uk": True,
    "https://sainsburys.co.uk": True,
    "https://phixclothing.com": False,
    "https://beautyfrombees.ca": False,
    "https://hikoco.co.nz": False,
    "https://davidarchy.com": False,
    "https://www.rhodeskin.com": False,
    "https://shop.noyskincare.com/collections/kits": False,
}

failed = False
for url, expected in tests.items():
    actual = is_big_brand_domain(url)
    status = "OK" if actual == expected else "FAIL"
    if actual != expected:
        failed = True
    print(f"{status}: {url} expected={expected} actual={actual}")

raise SystemExit(1 if failed else 0)
PY'

# ------------------------------------------------------------------
# V16 — L2 probe request-binding helper exists
# ------------------------------------------------------------------
check_bash V16 "l2_probe.py contains _attach_requests helper" \
'grep -q "_attach_requests" src/ad_leak_engine/leak_scan/l2_probe.py'

# ------------------------------------------------------------------
# V17 — L2 probe AST audit: no suspect returns before requests bind
# ------------------------------------------------------------------
check_bash V17 "AST audit shows no suspect network_log returns before requests binding" \
'python - <<"PY"
import ast, pathlib, sys

p = pathlib.Path("src/ad_leak_engine/leak_scan/l2_probe.py")
tree = ast.parse(p.read_text(encoding="utf-8"))

targets = {
    "_probe_with_camoufox",
    "_probe_with_invisible",
    "_probe_with_ghost_protocol",
}

bad = False

for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name in targets:
        returns = []
        bind = None

        for sub in ast.walk(node):
            if isinstance(sub, ast.Return):
                val = sub.value
                # Accept direct network_log return or helper return self._attach_requests(...)
                if getattr(val, "id", None) == "network_log":
                    returns.append(("direct", sub.lineno))
                elif isinstance(val, ast.Call):
                    func = val.func
                    if isinstance(func, ast.Attribute) and func.attr == "_attach_requests":
                        returns.append(("helper", sub.lineno))

            if isinstance(sub, ast.Assign):
                for t in sub.targets:
                    if isinstance(t, ast.Subscript):
                        try:
                            if t.value.id == "network_log" and t.slice.value == "requests":
                                if bind is None or sub.lineno < bind:
                                    bind = sub.lineno
                        except Exception:
                            pass

        # Suspect = direct return before first explicit bind, unless helper is used.
        suspect = []
        for kind, lineno in returns:
            if kind == "direct" and (bind is None or lineno < bind):
                suspect.append(lineno)

        print(node.name, "returns", returns, "first_bind", bind, "suspect", suspect)
        if suspect:
            bad = True

raise SystemExit(1 if bad else 0)
PY'

# ------------------------------------------------------------------
# V18 — Fix deduplication helper exists
# ------------------------------------------------------------------
check_bash V18 "bundle.py or fix_forge contains fix deduplication" \
'grep -q "_dedupe_fixes" src/ad_leak_engine/outreach/bundle.py ||
 grep -q "dedupe" src/ad_leak_engine/fix_forge/forge.py ||
 grep -q "dedupe" src/ad_leak_engine/fix_forge/markdown.py'

# ------------------------------------------------------------------
# V19 — Next.js template supports leaks context
# ------------------------------------------------------------------
check_bash V19 "nextjs guide template handles leaks list" \
'grep -q "{% if leaks %}" src/ad_leak_engine/fix_forge/templates/nextjs/guide.md.j2 ||
 grep -q "{% for leak in leaks %}" src/ad_leak_engine/fix_forge/templates/nextjs/guide.md.j2'

# ------------------------------------------------------------------
# V20 — Shopify template supports singular/plural or consolidated leak context
# ------------------------------------------------------------------
check_bash V20 "shopify guide template handles leak/leaks context safely" \
'grep -q "{% if leak %}" src/ad_leak_engine/fix_forge/templates/shopify/guide.md.j2 ||
 grep -q "{% if leaks %}" src/ad_leak_engine/fix_forge/templates/shopify/guide.md.j2'

# ------------------------------------------------------------------
# V21 — Feedback route wired to self-improvement
# ------------------------------------------------------------------
check_bash V21 "feedback.py calls process_reply and/or log_niche_result" \
'grep -q "process_reply" src/ad_leak_engine/orchestrator/routes/feedback.py ||
 grep -q "log_niche_result" src/ad_leak_engine/orchestrator/routes/feedback.py'

# ------------------------------------------------------------------
# V22 — Taxonomy includes fashion/fitness/health precise buckets
# ------------------------------------------------------------------
check_bash V22 "NICHE_TAXONOMY contains fashion_apparel / fitness_gym / health_wellness" \
'grep -q "fashion_apparel" src/ad_leak_engine/orchestrator/routes/api.py &&
 grep -q "fitness_gym" src/ad_leak_engine/orchestrator/routes/api.py &&
 grep -q "health_wellness" src/ad_leak_engine/orchestrator/routes/api.py'

# ------------------------------------------------------------------
# V23 — No raw sensitive tokens in client-facing teardown markdown
# ------------------------------------------------------------------
check_bash V23 "No login_challenge/set_cookie val/NRBR/auid/gdid/checkout UUID in output teardown.md" \
'! grep -RnE "login_challenge=[^[%*]|set_cookie\?val=[^[%*]|NRBR-[^[%*]|auid=[^[%*]|gdid=[^[%*]|checkout/[0-9a-f-]{36}" output --include=teardown.md'

# ------------------------------------------------------------------
# V24 — Machine-readable evidence artifacts exist
# ------------------------------------------------------------------
check_bash V24 "At least one evidence.json exists under output" \
'find output -name evidence.json -print -quit | grep -q .'

# ------------------------------------------------------------------
# V25 — No per-file duplicate code blocks in generated teardowns
# ------------------------------------------------------------------
check_bash V25 "No duplicate code blocks inside the same teardown.md" \
'python - <<"PY"
import re, hashlib, pathlib, sys
from collections import defaultdict

bad = False

for md in pathlib.Path("output").rglob("teardown.md"):
    text = md.read_text(encoding="utf-8", errors="ignore")
    buckets = defaultdict(int)

    for lang, code in re.findall(r"```(\w+)\n(.*?)```", text, re.S):
        norm = "\n".join(line.rstrip() for line in code.strip().splitlines())
        h = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]
        buckets[(lang, h)] += 1

    for k, v in buckets.items():
        if v > 1:
            print("PER-FILE DUPLICATE:", md, k, "COUNT", v)
            bad = True

raise SystemExit(1 if bad else 0)
PY'

# ------------------------------------------------------------------
# V26 — Compile check
# ------------------------------------------------------------------
check V26 "Python compile check passes" python -m compileall -q src

# ------------------------------------------------------------------
# V27 — Existing P0 consistency audit
# ------------------------------------------------------------------
check V27 "Existing audit_p0_consistency.sh passes" bash scripts/audit_p0_consistency.sh

log "================ SUMMARY ================"
log "PASS: $PASS_COUNT"
log "FAIL: $FAIL_COUNT"
log "Logs: $OUT"

if [ "$FAIL_COUNT" -ne 0 ]; then
  log "RESULT: NOT READY FOR PUSH"
  exit 1
fi

log "RESULT: VERIFICATION GREEN"
exit 0