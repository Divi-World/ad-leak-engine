"""L3 Scanner: Detects site performance, UX, and checkout leaks."""
from ..shared.schemas import Page, Leak
from ..shared.interfaces import AbstractLeakScanner
from ..shared.constants import (
    LCP_MOBILE_THRESHOLD_MS, TTFB_THRESHOLD_MS, TAP_TARGET_MIN_PX, 
    CHECKOUT_MAX_STEPS, PIXEL_BLOCKING_SCRIPTS_MAX
)

class L3SiteScanner(AbstractLeakScanner):
    def tier(self) -> str:
        return "L3"

    def scan(self, page: Page) -> list[Leak]:
        leaks = []
        telemetry = page.raw.get("telemetry", {}) if page.raw else {}
        
        # 1. LCP Mobile > 2.5s
        lcp_ms = telemetry.get("lcp_mobile_ms")
        if lcp_ms is not None and lcp_ms > LCP_MOBILE_THRESHOLD_MS:
            leaks.append(Leak(
                page_id=page.id, tier="L3", signal="slow_lcp_mobile",
                severity=0.8,
                evidence={"lcp_mobile_ms": lcp_ms},
                recommendation=f"Mobile LCP is {lcp_ms}ms (target < 2500ms). Optimize largest element."
            ))
            
        # 2. TTFB > 800ms
        ttfb_ms = telemetry.get("ttfb_ms")
        if ttfb_ms is not None and ttfb_ms > TTFB_THRESHOLD_MS:
            leaks.append(Leak(
                page_id=page.id, tier="L3", signal="slow_ttfb",
                severity=0.7,
                evidence={"ttfb_ms": ttfb_ms},
                recommendation=f"TTFB is {ttfb_ms}ms (target < 800ms). Server response is slow."
            ))
            
        # 3. Tap targets < 48px
        min_tap_target = telemetry.get("min_tap_target_px")
        if min_tap_target is not None and min_tap_target < TAP_TARGET_MIN_PX:
            leaks.append(Leak(
                page_id=page.id, tier="L3", signal="small_tap_targets",
                severity=0.5,
                evidence={"min_tap_target_px": min_tap_target},
                recommendation="Mobile tap targets are too small (<48px). Increase padding."
            ))
            
        # 4. Checkout > 4 steps
        checkout_steps = telemetry.get("checkout_steps")
        if checkout_steps is not None and checkout_steps > CHECKOUT_MAX_STEPS:
            leaks.append(Leak(
                page_id=page.id, tier="L3", signal="checkout_friction",
                severity=0.8,
                evidence={"checkout_steps": checkout_steps},
                recommendation=f"Checkout has {checkout_steps} steps. Reduce to < 4 steps."
            ))
            
        # 5. Pixel-blocking scripts
        scripts_before_pixel = telemetry.get("scripts_before_pixel")
        if scripts_before_pixel is not None and scripts_before_pixel > PIXEL_BLOCKING_SCRIPTS_MAX:
            leaks.append(Leak(
                page_id=page.id, tier="L3", signal="pixel_blocking_scripts",
                severity=0.7,
                evidence={"scripts_before_pixel": scripts_before_pixel},
                recommendation="Too many third-party scripts blocking pixel. Defer non-critical JS."
            ))

        # [SEED: 2399] Advanced L3 Signals
        html_content = page.raw.get("html", "") if page.raw else ""
        url = page.url or ""
        net_log = page.raw.get("network_log", {}) if page.raw else {}
        
        if 'detect_no_mobile_viewport' in globals() and html_content and detect_no_mobile_viewport(html_content):
            leaks.append(Leak(page_id=page.id, tier="L3", signal="no_mobile_viewport", severity=0.9, recommendation="Add <meta name='viewport'> tag", evidence={}))

        if 'detect_broken_assets' in globals():
            broken = detect_broken_assets(net_log, page.url)
            if broken:
                leaks.append(Leak(
                    page_id=page.id, tier="L3", signal="broken_assets", severity=0.6,
                    recommendation="Fix 404s in critical path.",
                    evidence={"count": len(broken), "samples": broken[:5]}
                ))

        if 'detect_mixed_content' in globals() and html_content:
            mixed = detect_mixed_content(html_content)
            if mixed:
                leaks.append(Leak(
                    page_id=page.id, tier="L3", signal="mixed_content", severity=0.7,
                    recommendation="Serve all assets over HTTPS.",
                    evidence={"count": len(mixed), "samples": mixed}
                ))

        if 'detect_no_ssl' in globals() and detect_no_ssl(url):
            leaks.append(Leak(page_id=page.id, tier="L3", signal="no_ssl", severity=0.95, recommendation="Install valid SSL certificate", evidence={}))

        return leaks



def detect_no_mobile_viewport(html) -> bool:
    return '<meta name="viewport"' not in html.lower()

def detect_broken_assets(network_log, page_url: str = "") -> list[dict]:
    """Returns list of offenders instead of boolean."""
    from urllib.parse import urlparse
    offenders = []
    page_host = urlparse(page_url).netloc.lower() if page_url else ""
    
    for req in network_log.get("requests", []) or []:
        if not isinstance(req, dict): continue
        if req.get("status") != 404: continue
        
        url = str(req.get("url", ""))
        host = urlparse(url).netloc.lower()
        rt = req.get("rt") or req.get("resource_type") or "unknown"
        
        # Critical path filter
        critical = False
        if page_host and host == page_host: critical = True
        if rt in ("script", "stylesheet", "image", "document", "xhr", "fetch"): critical = True
        
        if critical:
            offenders.append({
                "url": url,
                "status": 404,
                "resource_type": rt,
                "host": host,
                "first_party": host == page_host
            })
    return offenders

def detect_mixed_content(html: str) -> list[dict]:
    """Returns matched insecure resources."""
    if not html or "https://" not in html: return []
    import re
    pattern = re.compile(r'(?:src|href|poster|srcset)\s*=\s*["\']http://(?!www\.w3\.org)([^"\']+)', re.IGNORECASE)
    offenders = []
    seen = set()
    for m in pattern.finditer(html):
        url = m.group(0)
        if url in seen: continue
        seen.add(url)
        offenders.append({"match": url[:200], "scheme": "http"})
    return offenders[:10]

def detect_no_ssl(url) -> bool:
    return url.startswith("http://")