Scale swarm to 10 shards (Phase 7 gate)
Implement 10 missing detection signals (Section 6)
Create missing orchestrator routes (scan.py, leads.py, health.py, feedback.py)
Build orchestrator/scheduler.py for scan scheduling
Build self_heal/retry_policy.py with backoff strategies
Build self_heal/health_monitor.py for metrics collection
Build shared/user_agents.py for UA rotation
Build shared/metrics.py for counter collection
Build persistence/cache.py with TTL strategy
Build persistence/storage.py for evidence storage
Create scripts/export_leads.sh
Implement TLS fingerprint randomization
Implement header randomization
Verify nightly scan workflow
Run 100 concurrent scan load test
Verify 1,000-page gate
Generate API documentation
Implement fix effectiveness tracking (30-day re-scan)





🚀 STEP-BY-STEP IMPLEMENTATION PLAN (Pre-Deployment)
To elevate this system to a Top 1 Service and justify an $80k–$200k valuation before adding user auth or payments, execute these steps in exact order.
Phase 1: Eliminate Polling & Polish Code (Week 1)
Action 1.1: Remove the 8 unused imports identified by Pylint to achieve a perfect 10/10 score.
Action 1.2: Implement Server-Sent Events (SSE) in src/ad_leak_engine/orchestrator/routes/api.py.
Command: Create a new endpoint @router.get("/api/v1/scan/stream/{job_id}") that yields JSON status updates as the swarm dispatcher processes each page.
Result: Frontend switches from setInterval polling to a single EventSource connection. Zero unnecessary HTTP requests.
Phase 2: Reframe Financials for "Top 1" Credibility (Week 1)
Action: The system honestly uses heuristics when the Meta API is unavailable. Do not remove this; it is a valuable fallback. However, rebrand the output.
Implementation: In src/ad_leak_engine/orchestrator/routes/api.py and outreach/bundle.py, change the output string from "heuristic" to "benchmark_estimated".
Result: Maintains technical honesty while presenting the data as professional, agency-grade intelligence rather than a "guess."
Phase 3: Prove Live Scraping in CI/CD (Week 2)
Action: The system must prove it can bypass bot detection in a production environment.
Implementation: Create .github/workflows/ci.yml. Configure it to run pytest --run-live. Inject residential proxy credentials (e.g., BrightData or Smartproxy) via GitHub Secrets (${{ secrets.PROXY_URL }}).
Result: Provides undeniable, automated proof to any acquirer that the scraping engine is robust and not just a local mock.
Phase 4: Introduce Multi-Tenant State Management (Week 3)
Action: Decouple the scraping workload from the API response to handle concurrent users.
Implementation:
Add redis and celery to requirements.txt.
Create src/ad_leak_engine/orchestrator/tasks.py to handle the trigger_scan logic asynchronously.
Store final job states and file paths (output/{uuid}/teardown.md) in a lightweight SQLite database (via SQLAlchemy) instead of relying solely on the file system.
Result: The system can now handle 50+ concurrent audits without blocking the API or mixing up job IDs.







PHASE 5: INTELLIGENCE DEPTH & DIRECT AUDIT ENGINE
Goal: Maximize email capture rate, deepen fix specificity for modern stacks, and enable direct URL/ID auditing.
5.1 Aggressive Email Discovery Integration
Objective: Lift Tier 1 email hit rate from ~40% to >80%.
Action:
Integrate shared/email_discovery.py (created earlier) fully into orchestrator/routes/api.py.
Implement Sitemap-Aware Contact Crawler: Fetch /sitemap.xml, parse for /contact, /about, /team, /leadership.
Implement Deep Page Probing: Stealth-fetch these discovered URLs using existing _fetch_html_resilient / Playwright stack.
Extract emails via Regex + JSON-LD + Mailto links from all probed pages, not just landing page.
Feed all candidates into select_best_email() for final scoring.
5.2 Headless & Enterprise Fix Generators
Objective: Provide actionable code for Next.js, Vercel, Sitecore, Adobe Experience Manager.
Action:
Extend fix_forge/platforms/ with new modules:
nextjs_headless.py: Generates useEffect hooks or _app.tsx modifications for Meta Pixel initialization on hydration. Includes Server-Side Rendering (SSR) safe patterns.
sitecore_aem.py: Generates generic GTM container injection snippets suitable for enterprise tag managers used by Sitecore/AEM implementations.
Update platform_fingerprint/detector.py to recognize Next.js markers (__NEXT_DATA__, vercel.app) and Enterprise CMS headers.
Route detected platforms to specific fix generators.
5.3 Direct Audit API Endpoint
Objective: Allow users to audit any website/page ID instantly without keyword search.
Action:
Add new endpoint: POST /api/v1/audit/direct.
Payload: { "url": "https://example.com", "page_id": "optional_fb_page_id" }.
Logic:
If url provided: Skip Ad Library discovery. Go straight to L2/L3 scanning of that URL.
If page_id provided: Use existing competitor/ad library logic to fetch ads for that specific page, then scan landing pages.
Merge results into standard OutreachPack format.
Frontend UI: Add "Direct Audit" tab/input field.
PHASE 6: VISUAL POLISH & REPORTING SUITE
Goal: Transform raw data into compelling, sales-ready visual assets.
6.1 HTML Report Generator
Objective: Replace Markdown teardowns with styled, interactive HTML reports.
Action:
Create Jinja2 template report.html.j2.
Include CSS framework (Tailwind or Bootstrap) for professional look.
Visual Elements:
Severity Heatmap: Color-coded badges (Red/Orange/Yellow/Green).
Financial Impact Chart: Bar chart comparing "Current Estimated Loss" vs. "Post-Fix Recovery."
Competitor Benchmark Graph: Radar or bar chart showing prospect vs. top competitors' ad volume/spend (if available).
Code Snippet Viewer: Syntax-highlighted blocks for fixes (Prism.js or Highlight.js).
Export functionality: Generate PDF from HTML using WeasyPrint or Playwright PDF rendering.
6.2 Executive Summary Refinement
Objective: Make the first 3 seconds count for busy executives.
Action:
Enhance message_gen.py to produce a "One-Pager" executive summary at the top of every report.
Key metrics bolded: Total Leaks Found, Est. Monthly Revenue Loss, Top Priority Fix.
Tone adjustment: More consultative, less robotic. "Here is exactly where you are bleeding money..."
PHASE 7: INFRASTRUCTURE, AUTH & BILLING (COMMERCIALIZATION)
Goal: Deploy as a secure, multi-tenant SaaS product.
(This is essentially the old Phase 5, moved down)
7.1 Dockerization & Orchestration
Containerize Uvicorn, Celery Worker, Redis, Postgres.
docker-compose.yml for dev/prod parity.
Environment variable management for secrets.
7.2 Database Migration (SQLite → PostgreSQL)
Async SQLAlchemy setup.
Tenant isolation schema (tenant_id foreign keys everywhere).
Migration scripts.
7.3 Authentication & Authorization
NextAuth/Clerk integration for frontend.
JWT middleware for backend API protection.
RBAC: Admin, Agency User, Single Seat User.
7.4 Billing Integration (Stripe)
Product tiers: Starter, Pro, Enterprise.
Credit-based system (1 scan = 1 credit).
Webhooks for payment success/failure -> update DB quota.
7.5 Outreach Automation & Domain Setup
Connect Resend/SendGrid for automated email dispatch.
Configure SPF/DKIM/DMARC for adleakengine.com.
Unsubscribe/opt-out compliance handling.



Phase 1: RW-1 ✅ · RW-2 Deduplicator · RW-3 ConnectionPool · RW-4 lead-flow actor · RW-5 shard partitioning
Phase 2: UP-1 popup hardening · UP-2 human behaviour · UP-3 Next.js templates · UP-4 signal routing (23 undispatched) · UP-5 hard-block retry · UP-6 Woo pixel_not_firing 0 blocks · UP-7 L3 0 blocks
Phase 3: BL-1 scheduler … BL-16 direct-mode financial enrichment
Phase 4: HY-1 Tor URL … HY-11 working-tree artefacts
Phase 5: HO-1 Docker … HO-10 health
Phase 6: confirmed LEAVE — MultiPageCrawler, PixelProbe, SessionHandshake, EvidenceStorage, get_random_ua, parse_html_to_ads, health_check methods, detect_cms/get_fix_context
Owner decisions: OD-1 history purge · OD-2 gitignore · OD-3 breaker 5/300 vs 1/60 · OD-4 get_backoff placement


Phase R1 — Social Handle Fallback in Contact Field
Evidence: davidarchy scan returns emails=0 socials=5 phones=4
Gap: When emails=0, the contact_email field in OutreachPack still shows empty/null instead of falling back to facebook.com/DavidArchyWear
Action: In api.py post-scan assembly, if discovered_emails == [], populate contact_email from first social handle in page.raw['socials']
File: src/ad_leak_engine/orchestrator/routes/api.py (contact assembly section)
Phase R2 — Business Language Report Rewrite
Evidence: Logs still emit tracking_architecture: BROWSER_ONLY, capi_sniffer_status: ACTIVE_URL_ONLY, forensic_note, pixel_validation: real_pixel_confirmed_by_config
Gap: Teardown markdown contains raw technical keys, not business sentences
Action: In outreach/bundle.py _generate_teardown(), map technical fields to human-readable paragraphs
Example: "Meta Pixel Status: Your Pixel (2272585813006350) is confirmed active via network config bundle. However, no server-side (CAPI) backup is visible. On iPhones and ad-blocker browsers, 20–30% of conversion data may be silently lost."
Phase R3 — Report Credibility & Value Audit (Leak Weighting)
Evidence: davidarchy shows leak_count=7, fix_count=6 but includes L3 UX issues (small tap targets) alongside critical tracking gaps
Gap: No severity differentiation between "Missing Purchase Event" (revenue leak) and "Small Tap Targets" (cosmetic)
Action: Add business_impact_score field to each leak object. Weight: tracking/attribution = 1.0, funnel = 0.8, creative = 0.5, UX = 0.2
File: src/ad_leak_engine/outreach/bundle.py (leak sorting/assembly)
Phase R4 — Prospect Qualification Signal
Evidence: Guard matrix exists (133 big brands), is_big_brand_domain function at line 634
Gap: No "enterprise detected" or "low trust" flag surfaced in report
Action: Add prospect_qualification section to teardown:
If domain matches guard list → "Outside SMB target — enterprise brand"
If email=0 AND socials=0 → "Low contact viability"
If WAF blocked all vectors → "High-security site — limited evidence grade"
PRIORITY TIER 2: Intelligence Depth
Phase I1 — Evidence-Backed Competitor Intelligence
Evidence: Niche audit found 100 ads but competitor benchmark shows global giants (SHEIN, Alibaba) for small boutiques
Gap: filter_competitors in shared/competitor_relevance.py (marked refs=1, exists) not being invoked in the competitor selection path
Action: After Ad Library scrape, apply size-band filter. Compare only advertisers with similar active ad count (±3x of prospect)
File: src/ad_leak_engine/intelligence/competitor.py → find_competitors_by_niche()
Phase I2 — Ad Creative & Copy Fingerprinting
Evidence: 100 ads scraped, but no analysis of media type (IMAGE/VIDEO/CAROUSEL) or copy variation
Gap: no_video_creative, no_ab_variation leaks use generic boilerplate
Action: Parse media_type field from scraped ads. Count unique body strings. Generate specific recommendation with competitor stats
File: src/ad_leak_engine/leak_scan/l1_creative.py
Phase I3 — Email Quality Verification (Localized)
Evidence: assistenza@ecobioboutique.it scored 50 (fallback) because Italian role names missing
Gap: email_tiering.py dictionary only covers English role prefixes
Action: Add localized role names for top 10 languages (IT: assistenza, info; ES: atencion, contacto; FR: contact, infos; DE: kontakt, info; PT: atendimento; NL: klantenservice)
File: src/ad_leak_engine/shared/email_tiering.py
PRIORITY TIER 3: Financial & Infrastructure
Phase F1 — Financial Output Rebranding
Evidence: RoadMap specifies changing "heuristic" → "benchmark_estimated"
Gap: Not yet applied in output strings
Action: Global replace in api.py and bundle.py: "heuristic" → "benchmark_estimated" in all user-facing output fields
Constraint: Internal logic unchanged. Only display strings modified.
Phase F2 — SSE Stream Endpoint Activation
Evidence: stream_scan_status exists at api.py:2178 (marked refs=0 = external caller only)
Gap: Frontend still polls via setInterval (per RoadMap Phase 1.2)
Action: Verify endpoint returns text/event-stream. Frontend switches to EventSource. No backend change needed if endpoint already functional.
Command: curl -N -H "Authorization: Bearer dev_key_2399" http://127.0.0.1:8000/api/v1/scan/stream/{job_id}
Phase F3 — Multi-Tenant State (SQLite via SQLAlchemy)
Evidence: Current system stores job state in filesystem (output/{uuid}/)
Gap: No persistent job registry, no concurrent user isolation
Action: Create persistence/job_store.py with SQLAlchemy model. Store: job_id, tenant_id, url, status, created_at, completed_at, output_path, leak_count, fix_count
Dependency: Already have redis and celery in requirements (proven by worker startup)
Phase F4 — CI/CD Live Scraping Proof
Evidence: WAF bypass works on some sites (davidarchy, noyskincare) but fails on others (beautyfrombees, boots, iherb)
Gap: No automated proof for acquirer that engine handles real-world blocking
Action: .github/workflows/ci.yml with pytest --run-live targeting known-accessible domains. Proxy credentials via ${{ secrets.PROXY_URL }}
PRIORITY TIER 4: Visual & Commercial
Phase V1 — HTML Report Generator (Jinja2)
Evidence: Current output is teardown.md (markdown)
Gap: No styled, interactive report for executive consumption
Action: templates/report.html.j2 with Tailwind CSS, severity heatmap, financial chart, code snippet viewer (Prism.js)
Phase V2 — Executive Summary One-Pager
Evidence: generate_executive_summary exists in message_gen.py (marked refs=1)
Gap: Output not yet formatted as "first 3 seconds" hook
Action: Bold metrics: Total Leaks, Est. Monthly Loss, Top Priority Fix. Consultative tone.
Phase C1 — Dockerization
Phase C2 — PostgreSQL Migration
Phase C3 — Auth (JWT + RBAC)
Phase C4 — Stripe Billing
Phase C5 — Outreach Automation (Resend/SendGrid)