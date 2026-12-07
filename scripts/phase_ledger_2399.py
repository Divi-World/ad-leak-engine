"""Phase ledger [SEED: 2399] — APPLIED/PENDING from source markers only."""
from pathlib import Path

F = {
    "probe": "src/ad_leak_engine/leak_scan/l2_probe.py",
    "bundle": "src/ad_leak_engine/outreach/bundle.py",
    "api": "src/ad_leak_engine/orchestrator/routes/api.py",
    "schemas": "src/ad_leak_engine/shared/schemas.py",
    "verify": "scripts/verify_applied_2399.sh",
    "msg": "src/ad_leak_engine/outreach/message_gen.py",
    "rel": "src/ad_leak_engine/shared/competitor_relevance.py",
    "l3": "src/ad_leak_engine/leak_scan/l3_scanner.py",
    "tc": "src/ad_leak_engine/leak_scan/telemetry_collector.py",
}
T = {k: Path(v).read_text(encoding="utf-8", errors="replace") for k, v in F.items()}

# (id, description, file, marker, mode)  mode: present=APPLIED, absent=APPLIED
ROWS = [
    ("P1",  "import convention unified",        "probe", "from src.ad_leak_engine", "absent"),
    ("U1a", "identifier redaction exemption",   "bundle", "_IDENTIFIER_KEYS", "present"),
    ("P2a", "checkout path token redaction",    "bundle", "_PATH_TOKEN_RE", "present"),
    ("P2b", "V23 matches raw tokens only",      "verify", "auid=[^[%*]", "present"),
    ("P3a", "Page platform fields declared",    "schemas", "platform_evidence: list", "present"),
    ("P3a", "platform assigned at build",       "api", "page.platform = platform", "present"),
    ("P3b", "synthetic ad removed",             "api", "fake_ad = RawAd(", "absent"),
    ("P2c", "telemetry-failure flag set",       "api", "_telemetry_failed", "present"),
    ("P2c", "recovery gate on flag",            "bundle", "unquantified", "present"),
    ("P2d", "recovery gate on zero-evidence",   "bundle", "_telemetry_empty", "present"),
    ("P4",  "contact appendix redacted",        "api", "_redact_text(_appendix", "present"),
    ("P5",  "competitor brand guard",           "rel", "is_big_brand_domain", "present"),
    ("P6",  "leak id serialized",               "bundle", '"id": getattr(leak, "id"', "present"),
    ("P6",  "fix leak_id serialized",           "bundle", '"leak_id": getattr(fix', "present"),
    ("P6b", "leak/fix id uniqueness", "schemas", "uuid4", "present"),
    ("P5b", "spend-gated recovery", "bundle", "actual_monthly_spend", "present"),
    ("P7",  "payment stage from PCI frames",    "probe", "pci.shopifyinc", "present"),
    ("P8",  "ATC dedupe / verify hardened",     "probe", "_atc_already_added", "present"),
    ("P9",  "L3 analyzer browser reuse",        "tc", "reuse_page", "present"),
    ("P10", "message carries recovery figure",  "msg", "estimated_recovery", "present"),
    ("P12", "enterprise platform generators",   "api", '"magento": "magento"', "present"),
    ("P14", "stage timing instrumentation",     "api", "stage_timings", "present"),
    ("P16", "niche deep-scan timeout live",     "api", "is_direct_local = True", "present"),
]

print(f"{'PHASE':6s} {'STATE':8s} {'COUNT':>5s}  DESCRIPTION")
print("-" * 78)
applied = pending = 0
for pid, desc, fk, marker, mode in ROWS:
    n = T[fk].count(marker)
    ok = (n > 0) if mode == "present" else (n == 0)
    state = "APPLIED" if ok else "PENDING"
    applied += ok; pending += (not ok)
    print(f"{pid:6s} {state:8s} {n:5d}  {desc}")
print("-" * 78)
print(f"APPLIED={applied}  PENDING={pending}")