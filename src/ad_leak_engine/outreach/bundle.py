"""Outreach package assembly [SEED: 2399]."""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from ..shared.schemas import Page, Leak, Fix, OutreachPack
from ..shared.interfaces import AbstractOutreachBuilder
from .message_gen import MessageGenerator
from .compliance import ComplianceChecker

import json
import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qsl, urlencode
from pathlib import Path

from ..shared.logging import get_logger
from ..shared.constants import SEED_NUMBER

logger = get_logger("ad_leak_engine.outreach.bundle")

TEMPLATE_DIR = Path(__file__).parent / "templates"

# --- [SEED:2399] Client-facing redaction helpers -----------------------------

_SENSITIVE_QUERY_KEYS = {
    "token",
    "access_token",
    "login_challenge",
    "challenge",
    "val",
    "cookie",
    "set_cookie",
    "session",
    "sid",
    "event_id",
    "auid",
    "gdid",
    "did",
    "rnd",
    "nrbr",
    "optanonconsent",
    "eupubconsent-v2",
    "tcfd",
    "gcd",
    "gcs",
    "dma_cps",
    "tag_exp",
    "tids",
    "data",
    "ref",
    "url",
    "dl",
    "rl",
    "queueittoken",
}


# [SEED: 2399] Checkout session tokens live in URL PATH segments, which
# query-key redaction cannot reach. Both SFCC dashed-UUID and Shopify
# opaque-token forms are live identifiers and must never reach a client.
_PATH_TOKEN_RE = re.compile(
    r"(?i)(/checkouts?/(?:cn/)?)"
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|[A-Za-z0-9]{20,})"
)


def _redact_url(url: str) -> str:
    if not url:
        return ""

    try:
        parsed = urlparse(str(url))
        query = []

        for k, v in parse_qsl(parsed.query, keep_blank_values=True):
            if k.lower() in _SENSITIVE_QUERY_KEYS:
                query.append((k, "***REDACTED***"))
            else:
                query.append((k, v[:32] + "..." if len(v) > 32 else v))

        redacted_query = urlencode(query)
        path = parsed.path
        path = _PATH_TOKEN_RE.sub(r"\1[checkout-redacted]", path)

        if len(path) > 160:
            path = path[:160] + "..."

        base = f"{parsed.scheme}://{parsed.netloc}{path}"

        if redacted_query:
            base += f"?{redacted_query}"

        return base

    except Exception:
        return str(url)[:160] + "..."


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_TOKEN_RE = re.compile(r"(?i)(token|challenge|session|cookie|val|event_id|auid|gdid)=([^&\s\"']+)")


def _redact_text(text: str) -> str:
    if not text:
        return ""

    s = str(text)
    s = _EMAIL_RE.sub("[email-redacted]", s)
    def _phone_sub(m):
        tok = m.group(0)
        digits = re.sub(r"\D", "", tok)
        # [SEED: 2399][U1a] 15-16 digit platform identifiers (Meta pixel IDs) are
        # not phone numbers; they feed the census join and every fix generator.
        if len(digits) >= 15 and tok == digits:
            ctx = s[max(0, m.start() - 40):m.start()].lower()
            if re.search(r"pixel|\bid\b|_id", ctx):
                return tok
        return "[phone-redacted]"

    s = _PHONE_RE.sub(_phone_sub, s)
    s = _TOKEN_RE.sub(lambda m: f"{m.group(1)}=[redacted]", s)

    return s[:500]


# [SEED: 2399] Platform identifiers are not PII. Phone-style redaction must
# never rewrite them: pixel IDs feed all five fix generators and the census
# join (v.pixel_id == p.pixel_id) in teardown.md.j2. Keys already pass through
# plain; exempting the values makes keys and values agree.
_IDENTIFIER_KEYS = {
    "pixel_id", "detected_pixel_id", "primary_pixel_id", "id",
    "gtag_ids", "gtm_id", "ad_id", "page_id", "variant_id", "product_id",
    "event_id", "event_ids", "container_id", "account_id", "act_id",
    "detected_pixel_ids", "dormant_pixel_ids", "pixel_ids", "transmitting_pixel_ids",
}


def _deep_redact(obj, depth=0):
    """Recursively scrub URLs, Tokens, PII, and Raw Bodies from Evidence."""
    if depth > 5: return "[depth_limit]"
    
    if isinstance(obj, dict):
        clean = {}
        for k, v in obj.items():
            lk = str(k).lower()
            # HARD BLOCKS: Never expose raw bodies or auth tokens
            if lk in {"raw_body", "post_body", "request_body", "response_body", "login_challenge", "token", "session_id"}:
                clean[k] = "[REDACTED_SENSITIVE_BUFFER]"
                continue
            
            # RECURSE VALUES
            if lk in _IDENTIFIER_KEYS:
                if isinstance(v, list):
                    clean[k] = [x if isinstance(x, (str, int))
                                else _deep_redact(x, depth+1) for x in v]
                elif isinstance(v, dict):
                    clean[k] = _deep_redact(v, depth+1)
                else:
                    clean[k] = v
                continue
            clean[k] = _deep_redact(v, depth+1)
        return clean
        
    elif isinstance(obj, list):
        return [_deep_redact(x, depth+1) for x in obj[:20]] # Cap lists
        
    elif isinstance(obj, str):
        s = obj.strip().lower()
        if s.startswith(("http://", "https://")):
            return _redact_url(obj) # Use existing URL redactor
        
        # TEXT REDACTION (Emails, Phones, Generic Tokens)
        return _redact_text(obj)
        
    return obj


def _summarize_blocked_requests(items: list) -> dict:
    if not isinstance(items, list):
        return {"count": 0, "note": "unavailable"}

    by_host = {}
    by_failure = {}
    samples = []

    for item in items:
        if not isinstance(item, dict):
            continue

        url = _redact_url(item.get("url", ""))
        host = urlparse(url).netloc or "unknown"
        failure = str(item.get("failure") or item.get("status") or "unknown")

        by_host[host] = by_host.get(host, 0) + 1
        by_failure[failure] = by_failure.get(failure, 0) + 1

        if len(samples) < 5:
            samples.append({
                "url": url,
                "method": item.get("method"),
                "resource_type": item.get("rt") or item.get("resource_type"),
                "failure": failure,
            })

    return {
        "count": len(items),
        "top_hosts": dict(sorted(by_host.items(), key=lambda x: x[1], reverse=True)[:8]),
        "failure_classes": by_failure,
        "samples": samples,
        "note": "Raw blocked-request buffers are retained only in internal redacted evidence, not client markdown.",
    }


_RAW_HEAVY_LEAK_KEYS = {
    "network_requests",
    "blocked_requests",
    "payment_stage",
    "boundary_evidence",
    "consent_at_gate",
    "funnel_steps",
    "tracking_diagnostics",
    "auth_page_evidence",
    "checkout_snapshot",
    "basket_state",
    "fulfilment_steps",
    "consent_events",
    "consent_result",
    "fbq_raw_calls",
    "request_attempts",
    "requests",
}


class OutreachBuilder(AbstractOutreachBuilder):
    """Assembles the complete client-facing teardown package."""

    def __init__(self, output_dir: str = "output"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.message_gen = MessageGenerator()
        self.compliance = ComplianceChecker()
        self.env = Environment(
            loader=FileSystemLoader(str(TEMPLATE_DIR)),
            autoescape=False,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        # [SEED:2399] Last audit dict harvested during teardown generation;
        # consumed by build() to emit machine-readable evidence.json.
        self._last_audit: dict = {}

    def build(self, page: Page, leaks: list[Leak], fixes: list[Fix], financial_data: dict | None = None) -> OutreachPack:
        """Assemble teardown, message, and evidence into an OutreachPack."""
        # [SEED: 2399] QUALITY GATE: Validate all fix code blocks before assembly
        # Prevents malformed Liquid/JS/PHP snippets reaching client-facing teardowns
        from ..fix_forge.validation import validate_fix
        valid_fixes = []
        for fix in fixes:
            if validate_fix(fix):
                valid_fixes.append(fix)
            else:
                logger.warning(f"[OUTREACH] Fix rejected by validation: {getattr(fix, 'template_name', 'unknown')}")
        fixes = valid_fixes

        # [SEED:2399] Collapse duplicate fixes before ranking/rendering. Two fixes
        # with the same platform+language+location+normalized code are the same
        # remediation; the surviving copy absorbs the duplicate's signal so no
        # detector contribution is silently lost.
        fixes = self._dedupe_fixes(fixes, leaks)

        # Rank leaks by severity (highest first)
        # [SEED:2399] Learned-weight prioritisation. Additive: severity/confidence
        # values are never altered; the score is exposed in evidence for auditability.
        # Any degraded weights state falls back to neutral 1.0 — a scan never breaks.
        from ..leak_scan.scoring import calculate_priority_score
        try:
            from ..self_improve.weights import load_weights
            _w = load_weights()
            _w = _w if isinstance(_w, dict) else {}
        except Exception:
            _w = {}

        def _weight_for(_l):
            _t = _w.get(getattr(_l, "tier", "")) or {}
            _v = _t.get(getattr(_l, "signal", ""), 1.0)
            try:
                _v = float(_v)
            except (TypeError, ValueError):
                _v = 1.0
            return _v if _v > 0 else 1.0

        for _l in leaks:
            _wv = _weight_for(_l)
            _sc = calculate_priority_score(_l, _wv)
            _ev = getattr(_l, "evidence", None)
            if isinstance(_ev, dict):
                _ev["priority_score"] = round(_sc, 4)
                _ev["applied_weight"] = _wv

        leaks = sorted(
            leaks,
            key=lambda l: (calculate_priority_score(l, _weight_for(l)), l.severity),
            reverse=True,
        )

        # Calculate recovery BEFORE generating teardown so it can be passed in
        estimated_recovery = self._estimate_recovery(page, leaks, financial_data=financial_data)
        teardown_md = self._generate_teardown(page, leaks, fixes, estimated_recovery, financial_data=financial_data)
        exec_summary = self.message_gen.generate_executive_summary(page, leaks)
        message_text = self.message_gen.generate_message(page, leaks, fixes)

        self.compliance.validate(message_text)

        page_dir = self.output_dir / page.id
        page_dir.mkdir(parents=True, exist_ok=True)

        teardown_path = page_dir / "teardown.md"
        teardown_path.write_text(teardown_md, encoding="utf-8")

        message_path = page_dir / "message.txt"
        message_path.write_text(message_text, encoding="utf-8")

        # [SEED:2399] Machine-readable, redacted evidence snapshot.
        _audit = self._last_audit
        evidence_path = page_dir / "evidence.json"

        # [SEED: 2399] SANITIZE EVIDENCE PAYLOAD BEFORE WRITING TO DISK
        # This ensures NO raw tokens/UUIDs ever touch evidence.json
        
        # 1. Start with the raw audit/network log
        _raw_audit = page.raw.get("network_log", {}) if isinstance(page.raw, dict) else {}
        
        # 2. Apply deep redaction recursively
        _sanitized_audit = _deep_redact(_raw_audit)
        
        # 3. Explicitly strip CAPI raw bodies if they survived recursion (belt-and-suspenders)
        if isinstance(_sanitized_audit, dict):
            for evt in (_sanitized_audit.get("capi_events") or []):
                if isinstance(evt, dict) and "raw_body" in evt:
                    evt["raw_body"] = "[REDACTED_CAPI_BODY]"
            
            # Strip any remaining login_challenge/auth tokens in URLs
            def _scrub_urls(obj):
                if isinstance(obj, str) and ("login_challenge=" in obj or "checkout/" in obj):
                    return _redact_url(obj)
                elif isinstance(obj, dict):
                    return {k: _scrub_urls(v) for k, v in obj.items()}
                elif isinstance(obj, list):
                    return [_scrub_urls(x) for x in obj]
                return obj
            
            _sanitized_audit = _scrub_urls(_sanitized_audit)

        # 4. Construct final payload
        evidence_payload = {
            "seed": SEED_NUMBER,
            "page_id": page.id,
            "page_name": page.name,
            "prospect_url": page.url,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "platform": getattr(page, "platform", None),
            "platform_confidence": getattr(page, "confidence", None),
            "platform_evidence": getattr(page, "platform_evidence", None),
            "estimated_recovery": estimated_recovery,
            "audit": _sanitized_audit, # <--- USE SANITIZED AUDIT HERE
            "leaks": [
                {
                    "id": getattr(leak, "id", None),
                    "tier": getattr(leak, "tier", None),
                    "signal": getattr(leak, "signal", None),
                    "severity": getattr(leak, "severity", None),
                    "recommendation": _redact_text(getattr(leak, "recommendation", "")),
                    "evidence": _deep_redact(getattr(leak, "evidence", {})), # <--- SANITIZE LEAK EVIDENCE TOO
                }
                for leak in leaks
            ],
            "fixes": [
                {
                    "id": getattr(fix, "id", None),
                    "leak_id": getattr(fix, "leak_id", None),
                    "platform": getattr(fix, "platform", None),
                    "language": getattr(fix, "language", None),
                    "location": getattr(fix, "location", None),
                    "template_name": getattr(fix, "template_name", None),
                    "recommendation": _redact_text(getattr(fix, "recommendation", "")),
                    "code_sha256": hashlib.sha256(
                        str(getattr(fix, "code", "")).encode("utf-8")
                    ).hexdigest()[:16],
                }
                for fix in fixes
            ],
        }
        
        # 5. Write to disk
        with open(evidence_path, "w", encoding="utf-8") as ef:
            json.dump(evidence_payload, ef, indent=2, default=str, ensure_ascii=False)

        evidence_paths = [str(teardown_path), str(message_path), str(evidence_path)]

        return OutreachPack(
            page_id=page.id,
            page_name=page.name,
            prospect_url=page.url,
            teardown_markdown=teardown_md,
            executive_summary=exec_summary,
            leaks_found=leaks,
            fixes=fixes,
            evidence_paths=evidence_paths,
            message_text=message_text,
            estimated_recovery=estimated_recovery,
        )

    def _dedupe_fixes(self, fixes: list, leaks: list | None = None) -> list:
        """
        [SEED: 2399] CONSOLIDATE IDENTICAL CODE WITHOUT DESTROYING GUIDANCE.
        
        Logic:
        1. Group fixes by their ACTUAL code_blocks fingerprint (filename+location+hash).
        2. If multiple fixes share the SAME code block, keep ONE canonical fix.
        3. Append the OTHER fixes' markdown_guide/recommendations to the canonical fix 
           so no advice is lost.
        4. Fixes with NO code blocks (strategy-only) are NEVER deduped.
        """
        import hashlib
        
        # Map leak_id -> leak object for context retrieval
        leak_map = {}
        for l in (leaks or []):
            lid = getattr(l, "id", None)
            if lid:
                leak_map[lid] = l

        seen_hashes = {} # hash_key -> canonical_fix_object
        out = []

        for fix in fixes:
            blocks = getattr(fix, "code_blocks", []) or []
            
            # STRATEGY FIXES (No Code): Always keep unique
            if not blocks:
                out.append(fix)
                continue

            # Compute Fingerprint of Actual Code Blocks
            fp_parts = []
            for b in blocks:
                if not isinstance(b, dict): continue
                code = str(b.get("code", "")).strip()
                fname = str(b.get("filename", ""))
                loc = str(b.get("location", ""))
                lang = str(b.get("language", ""))
                
                # Normalize whitespace for hashing
                norm_code = "\n".join(line.rstrip() for line in code.splitlines())
                h = hashlib.sha256(f"{fname}|{loc}|{lang}|{norm_code}".encode()).hexdigest()[:16]
                fp_parts.append(h)
            
            if not fp_parts:
                out.append(fix)
                continue
                
            key = tuple(sorted(fp_parts)) # Order-independent
            
            if key not in seen_hashes:
                # First occurrence: Keep as canonical
                seen_hashes[key] = fix
                out.append(fix)
            else:
                # Duplicate Code Block: Merge Advice into Canonical
                canonical = seen_hashes[key]
                
                # Get context from the current fix's associated leak
                leak_id = getattr(fix, "leak_id", None)
                related_leak = leak_map.get(leak_id)
                
                signal_name = getattr(related_leak, "signal", "Additional Finding") if related_leak else "Duplicate Fix"
                rec_text = getattr(related_leak, "recommendation", "") if related_leak else ""
                
                # Append distinct advice to canonical markdown_guide
                addition = f"\n\n### ALSO RESOLVES: {signal_name}\n{rec_text}"
                
                # Prevent infinite recursion/double-add
                if signal_name not in canonical.markdown_guide:
                    canonical.markdown_guide += addition
                    
                # Merge verification steps uniquely
                existing_steps = set(canonical.verification_steps)
                new_steps = set(fix.verification_steps)
                canonical.verification_steps = list(existing_steps.union(new_steps))

        return out

    def _generate_teardown(self, page: Page, leaks: list[Leak], fixes: list[Fix], estimated_recovery: str, financial_data: dict | None = None) -> str:
        # [SEED: 2399] EVIDENCE SANITIZATION (Strip raw logs for C-Level readability)
        for leak in leaks:
            ev = getattr(leak, "evidence", None)
            if not isinstance(ev, dict):
                continue

            if "network_requests" in ev and isinstance(ev["network_requests"], list):
                reqs = ev["network_requests"]
                pixel_detected = any(
                    "facebook" in str(r.get("url", "")).lower()
                    or "fbq" in str(r.get("url", "")).lower()
                    or "fbevents" in str(r.get("url", "")).lower()
                    for r in reqs
                    if isinstance(r, dict)
                )
                waf_detected = any(
                    "cloudflare" in str(r.get("url", "")).lower()
                    or "challenge" in str(r.get("url", "")).lower()
                    or "akamai" in str(r.get("url", "")).lower()
                    for r in reqs
                    if isinstance(r, dict)
                )
                summary = f"Analyzed {len(reqs)} network requests. "
                if waf_detected:
                    summary += "WAF/Bot Protection detected. "
                summary += f"Meta Pixel: {'Detected' if pixel_detected else 'MISSING'}."
                ev["network_requests"] = summary

            if "blocked_requests" in ev and isinstance(ev["blocked_requests"], list):
                ev["blocked_requests"] = _summarize_blocked_requests(ev["blocked_requests"])

            # DEEP SANITIZE ALL REMAINING EVIDENCE KEYS
            # This catches payment_stage.url, guest_recon.login_challenge, etc.
            ev_sanitized = _deep_redact(ev)
            
            # Overwrite evidence with sanitized version ONLY IF it contained sensitive data
            # (Optimization: Only replace if changed, but safe bet is always replace for client view)
            setattr(leak, 'evidence', ev_sanitized)

            for key in ("payment_stage", "boundary_evidence", "consent_at_gate"):
                if key in ev and isinstance(ev[key], (dict, list)):
                    ev[key] = _redact_text(json.dumps(ev[key], default=str))[:800]

            if "funnel_steps" in ev and isinstance(ev["funnel_steps"], list):
                safe_steps = []
                for step in ev["funnel_steps"][:20]:
                    if isinstance(step, dict):
                        safe_steps.append({
                            "step": step.get("step"),
                            "status": step.get("status"),
                            "url": _redact_url(step.get("url", "")),
                            "fbq_calls": step.get("fbq_calls"),
                            "note": _redact_text(str(step.get("note", "")))[:180],
                        })
                ev["funnel_steps"] = safe_steps

            for key in _RAW_HEAVY_LEAK_KEYS:
                if key in ev and isinstance(ev[key], str) and len(ev[key]) > 1000:
                    ev[key] = _redact_text(ev[key])[:800]

        # [SEED:2399] Harvest the measured audit context from the leaks themselves.
        # No signature change: every detector leak already carries this evidence.
        _audit = {}
        # [SEED:2399] Authoritative source: the probe output already on page.raw.
        _raw = getattr(page, "raw", None)
        _nl = {}
        if isinstance(_raw, dict):
            if isinstance(_raw.get("network_log"), dict):
                _nl = _raw["network_log"]
            elif _raw.get("detected_pixel_id") or _raw.get("pixel_fired"):
                _nl = _raw
        _INTERNAL = {
            "_meta_prev",
            "requests",
            "request_attempts",
            "fbq_raw_calls",
            "session_fingerprint",
            "step_budget_exhausted",
            "meta_observations_by_step",
            "tracking_diagnostics",
            "basket_state",
            "fulfilment_steps",
            "funnel_steps",
            "checkout_snapshot",
            "auth_page_evidence",
            "consent_events",
            "consent_result",
            "blocked_requests",
            "payment_stage",
            "boundary_evidence",
            "consent_at_gate",
        }
        for _k, _v in (_nl or {}).items():
            if _k in _INTERNAL or _k.startswith("_"):
                continue
            if _v not in (None, [], {}, ""):
                _audit[_k] = _v

        _keys = ("pixel_census", "per_pixel_verdicts", "per_pixel", "gtag_ids",
                 "guest_recon", "payment_stage", "checkout_blockers",
                 "frame_harvest", "worker_harvest", "consent_at_gate",
                 "pixel_evidence_grade", "items_added_verified",
                 "fulfilment_result", "detected_pixel_ids")
        for _lk in leaks:
            _ev = getattr(_lk, "evidence", None)
            if not isinstance(_ev, dict):
                continue
            for _k in _keys:
                if _k in _ev and _k not in _audit and _ev[_k] not in (None, [], {}, ""):
                    _audit[_k] = _ev[_k]
        # Client-facing readability: replace heavy structures with a summary line.
        _heavy = {"pixel_census": "pixels", "per_pixel_verdicts": None,
                  "per_pixel": None, "frame_harvest": None, "worker_harvest": None,
                  "checkout_blockers": None, "detected_pixel_ids": None}
        for _lk in leaks:
            _ev = getattr(_lk, "evidence", None)
            if not isinstance(_ev, dict):
                continue
            for _k in list(_ev.keys()):
                if _k not in _heavy:
                    continue
                _v = _ev[_k]
                if _k == "pixel_census" and isinstance(_v, dict):
                    _ev[_k] = (f"{_v.get('total_ids', 0)} pixel ID(s) found; "
                               f"{_v.get('confirmed_real', 0)} confirmed live; "
                               f"{_v.get('transmitting', 0)} transmitting; "
                               f"{_v.get('static_only', 0)} dormant. See census below.")
                elif isinstance(_v, (list, dict)):
                    _ev[_k] = f"{len(_v)} item(s) — see detailed section below."

        # [SEED:2399] Stash audit for build() to emit evidence.json.
        self._last_audit = dict(_audit)

        template = self.env.get_template("teardown.md.j2")
        return template.render(page=page, leaks=leaks, fixes=fixes,
                               estimated_recovery=estimated_recovery,
                               audit=_audit, financial_data=financial_data)

    def _estimate_recovery(self, page: Page, leaks: list[Leak], financial_data: dict | None = None) -> str:
        # [SEED: 2399] Cannot quantify recovery from unmeasured telemetry.
        # Without this gate a WAF-blocked scan prices its own blind spot.
        if (getattr(page, 'raw', None) or {}).get('_telemetry_failed'):
            _has_pixel = any(
                (getattr(_l, 'evidence', None) or {}).get('detected_pixel_id')
                or (getattr(_l, 'evidence', None) or {}).get('detected_pixel_ids')
                for _l in leaks
            )
            if not _has_pixel:
                return "unquantified — telemetry blocked by site security"

        # [SEED: 2399] Telemetry can succeed yet capture nothing (WAF interstitial).
        # Resolve flat or nested network_log exactly as api.py does.
        _raw = getattr(page, 'raw', None) or {}
        _nl = _raw.get('network_log') if isinstance(_raw.get('network_log'), dict) else _raw
        _no_pixel = not (_nl.get('detected_pixel_id')
                         or (_nl.get('pixel_census') or {}).get('total_ids'))
        _no_items = not (_nl.get('items_added_verified') or 0)
        _blocked = bool(_nl.get('blocked_status'))
        _telemetry_empty = _no_pixel and _no_items and _blocked
        if _telemetry_empty:
            return "unquantified — no telemetry evidence captured"

        # [SEED: 2399] HARD FINANCIAL DATA (Graph API Insights)
        if financial_data and financial_data.get("actual_spend"):
            spend = financial_data["actual_spend"]
            roas = financial_data.get("actual_roas", 0)
            cpa = financial_data.get("actual_cpa")
            # Conservative recovery: 15-25% efficiency gain (industry standard)
            recovery_low = round(spend * 0.15, 0)
            recovery_high = round(spend * 0.25, 0)
            return f"${recovery_low:,.0f}-${recovery_high:,.0f}/mo recovery (based on actual ${spend:,.0f} spend, {roas}x ROAS)"
        # Fallback: enhanced heuristic estimation
        # 1. HOLY GRAIL: If OAuth granted actual spend, use it for lethal precision
        if page.actual_monthly_spend and page.actual_monthly_spend > 0:
            high_sev_count = sum(1 for l in leaks if l.severity >= 0.8)
            med_sev_count = sum(1 for l in leaks if 0.5 <= l.severity < 0.8)

            # Industry standard: broken tracking inflates CPA by 15-30%
            inflation_rate = (high_sev_count * 0.20) + (med_sev_count * 0.10)
            inflation_rate = min(inflation_rate, 0.50)  # Cap at 50%

            recovery = page.actual_monthly_spend * inflation_rate
            return f"${recovery:,.0f}/month potential recovery (Based on verified ${page.actual_monthly_spend:,.0f}/mo actual spend)"

        # 2. FALLBACK: Meta Ad Library estimated spend range
        spend_range = page.total_estimated_spend
        if not spend_range or spend_range == (0, 0):
            high_sev = sum(1 for l in leaks if l.severity >= 0.8)
            med_sev = sum(1 for l in leaks if 0.5 <= l.severity < 0.8)
            recovery = (high_sev * 1000) + (med_sev * 300)
            return f"${recovery:,}/month potential recovery"

        spend_midpoint = (spend_range[0] + spend_range[1]) / 2
        high_sev_count = sum(1 for l in leaks if l.severity >= 0.8)
        med_sev_count = sum(1 for l in leaks if 0.5 <= l.severity < 0.8)

        inflation_rate = (high_sev_count * 0.20) + (med_sev_count * 0.10)
        inflation_rate = min(inflation_rate, 0.50)

        recovery = spend_midpoint * inflation_rate
        return f"${recovery:,.0f}/month potential recovery (based on ${spend_range[0]:,.0f}-${spend_range[1]:,.0f} Meta spend)"