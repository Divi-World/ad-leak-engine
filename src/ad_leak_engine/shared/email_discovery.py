"""Aggressive Email Discovery Module [SEED: 2399].

OPTIMIZED FOR SPEED:
- Uses curl_cffi for fast HTTP checks (skip 404s instantly).
- Limits probes to top 3 high-value paths.
- Shortens Playwright timeout to 10s for email hunting.
- Falls back to Playwright ONLY if curl_cffi hits WAF.
"""
import re
import logging
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

logger = logging.getLogger(__name__)

def _fast_http_fetch(url: str) -> tuple[int, str | None]:
    """Fast fetch using curl_cffi. Returns (status_code, html_or_none)."""
    try:
        from curl_cffi import requests as cffi_requests
        
        resp = cffi_requests.get(
            url, 
            impersonate="chrome120", 
            timeout=5, # Short timeout for speed
            allow_redirects=True
        )
        return resp.status_code, resp.text if resp.status_code == 200 else None
    except Exception:
        return 0, None

def _playwright_fast_fetch(url: str) -> str | None:
    """Fallback: Use Playwright with SHORT timeout for email discovery."""
    try:
        from playwright.sync_api import sync_playwright
        
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
            page = context.new_page()
            # Reduced timeout: 10s instead of 45s
            page.goto(url, wait_until="domcontentloaded", timeout=10000)
            html = page.content()
            browser.close()
            return html
    except Exception as e:
        logger.debug(f"Playwright fast fetch failed for {url}: {e}")
    return None

def discover_emails_from_page(html: str, base_url: str = "") -> list[str]:
    """Extract emails from HTML content using regex and mailto links."""
    if not html:
        return []

    # [SEED: 2399] Unescape JSON-escaped HTML before regex extraction.
    # Snapshots store HTML as JSON strings, so \u003e/\u003c/\u0026 leak into email matches.
    import json as _json
    import html as _html_mod
    if "\\u00" in html or "\\u003" in html:
        try:
            # Decode JSON escapes (\u003e etc.) in one pass
            html = _json.loads(f'"{html}"') if not html.startswith('"') else _json.loads(html)
        except Exception:
            # Fallback: regex-replace common escape sequences
            html = re.sub(r"\\u003c", "<", html)
            html = re.sub(r"\\u003e", ">", html)
            html = re.sub(r"\\u0026", "&", html)
            html = re.sub(r"\\/", "/", html)
    html = _html_mod.unescape(html)

    emails = set()
    
    # 1. Regex extraction
    pattern = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
    found = re.findall(pattern, html)
    for e in found:
        e = e.strip().lower()
        if _is_valid_business_email(e):
            emails.add(e)
            
    # 2. Mailto links
    mailto_pattern = r'href=["\']mailto:([^"\']+)'
    mailto_found = re.findall(mailto_pattern, html, re.IGNORECASE)
    for e in mailto_found:
        e = e.split('?')[0].strip().lower()
        if _is_valid_business_email(e):
            emails.add(e)

    # 3. Obfuscated emails: "info [at] domain [dot] com", HTML entities, spaced @
    obfuscation_patterns = [
        (r'([a-zA-Z0-9._%+-]+)\s*[\[\(\{]\s*at\s*[\]\)\}]\s*([a-zA-Z0-9.-]+)\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*([a-zA-Z]{2,})', 3),
        (r'([a-zA-Z0-9._%+-]+)\s*@\s*([a-zA-Z0-9.-]+)\s*\.\s*([a-zA-Z]{2,})', 3),
        (r'((?:&#\d+;)+)@([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})', 2),
    ]
    for pattern, group_count in obfuscation_patterns:
        for match in re.finditer(pattern, html, re.IGNORECASE):
            try:
                if group_count == 3:
                    email = f"{match.group(1)}@{match.group(2)}.{match.group(3)}".lower().strip()
                else:
                    local = re.sub(r'&#(\d+);', lambda m: chr(int(m.group(1))), match.group(1))
                    email = f"{local}@{match.group(2)}".lower().strip()
                if _is_valid_business_email(email):
                    emails.add(email)
                    logger.info(f"[EMAIL-OBFUSCATED] Decoded: {email}")
            except Exception:
                continue
            
    return list(emails)[:10]

def _is_valid_business_email(email: str) -> bool:
    """Filter out noise, assets, and suspicious domains."""
    if not email or '@' not in email:
        return False

    local, domain = email.rsplit('@', 1)

    # [SEED: 2399] Reject JSON escape fragments (u003e, u003c, u0026 leaked from escaped HTML)
    if local.startswith(('u003', 'u002', 'u00a', 'u00b')):
        return False

    # Reject JavaScript event handler artifacts (e.g., @click.prevent, @submit)
    if any(handler in local for handler in ("click", "submit", "prevent", "stop", "change")):
        return False

    # Reject common noise
    noise_domains = ["example.com", "test.com", "localhost", "sentry.io", "bugsnag", "newrelic", "datadome"]
    if any(nd in domain for nd in noise_domains):
        return False

    # [SEED:2399] Exact-match placeholder domains. Deliberately separate from
    # the substring list above: 'domain.com' as a substring would also reject
    # legitimate hosts such as fashiondomain.com.
    if domain in {"domain.com"}:
        return False

    # [SEED: 2399] Reject free-mail providers on business landing pages
    # These are form-test artifacts or scraped placeholder addresses, not real business contacts.
    freemail_domains = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "aol.com",
                        "icloud.com", "protonmail.com", "mail.com", "yandex.com", "gmx.com"}
    if domain in freemail_domains:
        return False

    # [SEED: 2399] Reject malformed locals (leading/trailing punctuation, >80 chars)
    if not re.match(r"^[a-z0-9][a-z0-9._%+-]*$", local) or len(local) > 80:
        return False

    # Reject asset extensions
    if local.endswith(('.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.js', '.css')):
        return False

    # [ASSET_DOMAIN_2399] Asset filenames masquerade as emails: the extension
    # sits in the DOMAIN (photo_600x600@2x.jpg), which the local check misses.
    if domain.endswith(('.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.js',
                        '.css', '.woff', '.woff2', '.ttf', '.ico', '.pdf', '.zip',
                        '.mp4', '.webm', '.avif')):
        return False
    # A routable domain must end in an alphabetic TLD of at least two characters.
    if not re.search(r'\.[a-z]{2,}$', domain):
        return False

    return True

def discover_phone_numbers_from_page(html: str) -> list[str]:
    """
    Extracts phone numbers from HTML. Requires a context anchor to avoid
    matching SKU codes, timestamps, or other digit sequences.

    Anchors accepted:
    1. tel: links (the merchant explicitly marked this as a phone)
    2. Phone number preceded within 30 chars by "phone", "call", "tel", "contact", or "reach"
    3. International format (leading + with country code)
    """
    if not html:
        return []

    phones = set()

    # 1. tel: links — most reliable, the merchant intends these to be clickable
    tel_pattern = r'href=["\']tel:([+\d\s\-\(\)\.]{7,20})["\']'
    for match in re.findall(tel_pattern, html, re.IGNORECASE):
        cleaned = re.sub(r'[^\d+]', '', match)
        if 7 <= len(cleaned) <= 15:
            phones.add(cleaned)

    # 2. Context-anchored: "Phone: 555-123-4567" or "Call us at (555) 987-6543"
    # The anchor must appear within 40 chars before the number.
    context_pattern = re.compile(
        r'(?:phone|call|tel|telephone|contact|reach|dial|hotline|support)'
        r'[^0-9]{0,40}'
        r'(\+?\d[\d\s\-\(\)\.]{6,18}\d)',
        re.IGNORECASE
    )
    for match in context_pattern.finditer(html):
        cleaned = re.sub(r'[^\d+]', '', match.group(1))
        if 7 <= len(cleaned) <= 15:
            phones.add(cleaned)

    # 3. International format with explicit country code (leading +)
    intl_pattern = r'\+\d{10,15}'
    for match in re.findall(intl_pattern, html):
        phones.add(match)

    return sorted(phones)[:5]


def discover_social_handles_from_page(html: str) -> list[dict]:
    """
    Extracts social profile URLs and handles from HTML.
    Returns list of dicts with platform, handle, url — ready for direct copy/paste.
    """
    if not html:
        return []

    platforms = {
        "facebook": r'(?:https?:)?//(?:www\.)?facebook\.com/([A-Za-z0-9_\.\-]+)',
        "instagram": r'(?:https?:)?//(?:www\.)?instagram\.com/([A-Za-z0-9_\.]+)',
        "twitter": r'(?:https?:)?//(?:www\.)?(?:twitter|x)\.com/([A-Za-z0-9_]+)',
        "linkedin": r'(?:https?:)?//(?:www\.)?linkedin\.com/(?:company|in)/([A-Za-z0-9_\-]+)',
        "youtube": r'(?:https?:)?//(?:www\.)?youtube\.com/(?:c/|channel/|@)?([A-Za-z0-9_\-]+)',
        "tiktok": r'(?:https?:)?//(?:www\.)?tiktok\.com/@([A-Za-z0-9_\.]+)',
        "pinterest": r'(?:https?:)?//(?:www\.)?pinterest\.com/([A-Za-z0-9_\-]+)',
        "threads": r'(?:https?:)?//(?:www\.)?threads\.net/@([A-Za-z0-9_\.]+)',
    }

    # Reject platform-internal paths that are not real handles
    excluded_handles = {
        "sharer", "share", "intent", "login", "signup", "help", "policies",
        "terms", "privacy", "about", "business", "developers", "tr", "dialog",
        "plugins", "watch", "results", "hashtag", "explore",
    }

    found = {}
    for platform, pattern in platforms.items():
        for match in re.finditer(pattern, html, re.IGNORECASE):
            handle = match.group(1).strip("/").lower()
            if not handle or handle in excluded_handles:
                continue
            if len(handle) < 2 or len(handle) > 60:
                continue
            # Prefer first occurrence per platform
            if platform not in found:
                base_urls = {
                    "facebook": "https://facebook.com",
                    "instagram": "https://instagram.com",
                    "twitter": "https://x.com",
                    "linkedin": "https://linkedin.com/company",
                    "youtube": "https://youtube.com",
                    "tiktok": "https://tiktok.com",
                    "pinterest": "https://pinterest.com",
                    "threads": "https://threads.net",
                }
                prefix = "@" if platform in ("youtube", "tiktok", "threads") else ""
                found[platform] = {
                    "platform": platform,
                    "handle": handle,
                    "url": f"{base_urls[platform]}/{prefix}{handle}",
                }
    return list(found.values())

def crawl_contact_pages_smart(landing_url: str) -> list[str]:
    """
    SMART CRAWLER:
    1. Try top 3 paths with fast HTTP.
    2. If 404/403, skip immediately.
    3. If 200, extract emails.
    4. If WAF detected, retry once with Playwright (short timeout).
    """
    if not landing_url:
        return []
        
    parsed = urlparse(landing_url)
    if not parsed.scheme or not parsed.netloc:
        return []
        
    base_domain = f"{parsed.scheme}://{parsed.netloc}"
    
    # Top 3 highest probability paths only
    candidate_paths = [
        "/contact", 
        "/contact-us", 
        "/pages/contact-us"
    ]
    
    all_emails = set()
    
    def _probe_path(path: str) -> list[str]:
        url = base_domain + path
        status, html = _fast_http_fetch(url)
        
        if status == 200 and html:
            # Check for WAF markers in HTML
            if any(waf in html.lower() for waf in ["cloudflare", "just a moment", "turnstile", "datadome"]):
                # WAF hit, try Playwright fallback
                pw_html = _playwright_fast_fetch(url)
                if pw_html:
                    return discover_emails_from_page(pw_html, url)
            else:
                return discover_emails_from_page(html, url)
                
        elif status == 404 or status == 403:
            # Page doesn't exist or forbidden, skip fast
            return []
            
        return []

    # Parallelize probes for speed
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(_probe_path, p): p for p in candidate_paths}
        for future in as_completed(futures):
            try:
                emails = future.result(timeout=15) # Max 15s per thread group
                all_emails.update(emails)
                if len(all_emails) >= 3: # Found enough, stop early
                    break
            except Exception:
                continue
                
    return list(all_emails)[:10]

def parse_sitemap_for_contacts(landing_url: str) -> list[str]:
    """Parse sitemap.xml to find high-value contact URLs."""
    if not landing_url:
        return []
        
    parsed = urlparse(landing_url)
    if not parsed.scheme or not parsed.netloc:
        return []
        
    base_domain = f"{parsed.scheme}://{parsed.netloc}"
    sitemap_url = base_domain + "/sitemap.xml"
    
    contact_urls = []
    
    # Fast check sitemap first
    status, sm_content = _fast_http_fetch(sitemap_url)
    
    if status == 200 and sm_content and "<urlset" in sm_content.lower():
        try:
            root = ET.fromstring(sm_content)
            ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
            for loc_elem in root.findall(".//sm:loc", ns):
                if loc_elem.text:
                    full_url = loc_elem.text.strip()
                    low = full_url.lower()
                    if any(kw in low for kw in ["contact", "about", "team", "staff", "policy", "legal"]):
                        contact_urls.append(full_url)
        except Exception as e:
            logger.debug(f"Sitemap parsing failed: {e}")
            
    return contact_urls[:5] # Limit further


def parse_sitemap_for_products(landing_url: str, limit: int = 8) -> list[str]:
    """[SEED: 2399] Enumerate product URLs from sitemap.

    Mirrors parse_sitemap_for_contacts exactly (_fast_http_fetch + ET + sm
    namespace + .//sm:loc + keyword filter + slice). Two additions are general
    correctness, not site-specific guesses:
      - handles <sitemapindex> by recursing one level into child sitemaps
        (the contacts parser silently returns [] on an index);
      - filters against the SAME vocabulary the funnel already uses in
        _find_product_link / _discover_product_candidates, so no new platform
        URL shape is invented here.
    """
    if not landing_url:
        return []
    parsed = urlparse(landing_url)
    if not parsed.scheme or not parsed.netloc:
        return []

    base_domain = f"{parsed.scheme}://{parsed.netloc}"
    PRODUCT_MARKERS = ("/product/", "/products/", "/item/", "/p/", "/pd/", "/dp/")
    out, seen = [], set()
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

    def _harvest(sm_url: str, depth: int):
        if depth > 1 or len(out) >= limit:
            return
        status, content = _fast_http_fetch(sm_url)
        if status != 200 or not content:
            return
        low = content.lower()
        try:
            root = ET.fromstring(content)
        except Exception as e:
            logger.debug(f"Product sitemap parse failed {sm_url}: {e}")
            return

        if "<sitemapindex" in low:
            for loc in root.findall(".//sm:sitemap/sm:loc", ns):
                if loc.text:
                    _harvest(loc.text.strip(), depth + 1)
            return

        if "<urlset" in low:
            for loc in root.findall(".//sm:loc", ns):
                if not loc.text:
                    continue
                u = loc.text.strip()
                if any(m in u.lower() for m in PRODUCT_MARKERS) and u not in seen:
                    seen.add(u)
                    out.append(u)
                    if len(out) >= limit:
                        return

    _harvest(base_domain + "/sitemap.xml", 0)
    return out[:limit]


def discover_emails_aggressively(landing_url: str, initial_html: str | None = None) -> list[str]:
    """
    Main Entry Point for Phase 5.1 (Optimized).
    Combines quick scan, smart crawling, and sitemap probing.
    Returns deduplicated list of up to 10 candidate emails.
    """
    discovered = set()
    
    # 1. Quick scan of provided HTML (if any)
    if initial_html:
        quick_emails = discover_emails_from_page(initial_html, landing_url)
        discovered.update(quick_emails)
        
    # 2. If sparse, use SMART crawler (fast HTTP + limited PW)
    if len(discovered) < 3:
        crawled = crawl_contact_pages_smart(landing_url)
        discovered.update(crawled)
        
    # 3. If still sparse, check sitemap for hidden URLs (max 5 probes)
    if len(discovered) < 3:
        sitemap_contacts = parse_sitemap_for_contacts(landing_url)
        for su in sitemap_contacts[:3]: # Limit to 3 more
            status, s_html = _fast_http_fetch(su)
            if status == 200 and s_html:
                # Check WAF
                if any(waf in s_html.lower() for waf in ["cloudflare", "just a moment", "turnstile"]):
                    s_html = _playwright_fast_fetch(su)
                    
                if s_html:
                    s_emails = discover_emails_from_page(s_html, su)
                    discovered.update(s_emails)
                    if len(discovered) >= 5:
                        break
                    
    # Final Dedupe & Cap
    result = sorted(list(discovered))[:10]
    logger.info(f"[EMAIL-DISCOVERY] Found {len(result)} candidates for {landing_url}")
    return result
