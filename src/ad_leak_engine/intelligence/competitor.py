"""[SEED: 2399] Competitor Ad Library Intelligence.
Queries the FREE Meta Ad Library API to benchmark prospect against
top 3 competitors in their niche. No OAuth token required.
Creates extreme FOMO: "Your competitors are running 45 video ads, you are running 0."
"""
import httpx
import re


class CompetitorIntelligence:
    """Benchmarks prospect's ad activity against top competitors."""

    AD_LIBRARY_BASE = "https://graph.facebook.com/v26.0/ads_archive"

    def __init__(self, access_token: str = None):
        # [SEED: 2399] TOP 1 UPGRADE: Bypass API 401s entirely by using elite curl_cffi stealth
        # to scrape the public Ad Library UI. No token required.
        pass

    def get_page_ad_count(self, page_id: str, ad_type: str = "ALL") -> dict:
        # [SEED: 2399] Credibility guard:
        # Public ad counts require authenticated/verified access.
        # Do not fabricate zero counts through a tokenless Graph API bottleneck.
        return {
            "page_id": page_id,
            "ad_count": None,
            "page_name": "Unknown",
            "source": "graph_api_disabled_no_token",
        }

    def find_competitors_by_niche(self, niche: str, country: str = "CA", limit: int = 3) -> list[dict]:
        """[SEED: 2399] TOP 1 UPGRADE: Scrape public Ad Library UI via curl_cffi stealth."""
        url = f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={country}&q={niche.replace(' ', '%20')}"
        try:
            from curl_cffi import requests as cffi_requests
            import re as _re_comp
            resp = cffi_requests.get(url, impersonate="chrome120", timeout=20)
            if resp.status_code == 200:
                html = resp.text
                matches = _re_comp.findall(r'"page_name":"([^"]+)"', html)
                seen = set()
                competitors = []
                for name in matches:
                    if name not in seen and name.lower() not in ['meta', 'facebook', 'instagram']:
                        seen.add(name)
                        competitors.append({"page_id": name, "page_name": name})
                        if len(competitors) >= limit:
                            break
                return competitors
        except Exception:
            pass
        return []

    @staticmethod
    def _ad_field(ad, name, default=None):
        if isinstance(ad, dict):
            return ad.get(name, default)
        return getattr(ad, name, default)

    def _competitive_profile(self, ads: list) -> dict:
        """[SEED:2399] Observation-only creative/longevity profile of observed ads."""
        from collections import Counter
        from datetime import datetime, timezone
        import hashlib, re
        now = datetime.now(timezone.utc)
        runs, concepts = [], set()
        hooks, ctas, dests = Counter(), Counter(), Counter()
        video = proof = offer = 0
        OFFER = r"%\s*off|\bsale\b|free (shipping|delivery)|\bbogo\b|discount|code:"
        PROOF = r"review|testimonial|trustpilot|rated|verified|customers say"
        for ad in ads or []:
            body = str(self._ad_field(ad, "body") or "")
            low = body.lower()
            start = self._ad_field(ad, "start_date")
            if isinstance(start, str):
                try: start = datetime.fromisoformat(start.replace("Z", "+00:00"))
                except Exception: start = None
            if isinstance(start, datetime):
                if start.tzinfo is None: start = start.replace(tzinfo=timezone.utc)
                runs.append(max(0, (now - start).days))
            norm = re.sub(r"\s+", " ", body.strip().lower())[:160]
            if norm:
                concepts.add(hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12])
            head = norm[:120]
            if re.search(OFFER, head): hooks["offer-first"] += 1
            elif "?" in head: hooks["question"] += 1
            elif re.search(PROOF, head): hooks["testimonial/social-proof"] += 1
            elif re.search(r"\d+%|\d{2,}", head): hooks["stat/number-led"] += 1
            elif re.search(r"tired|struggling|stop |never again", head): hooks["problem-callout"] += 1
            elif re.search(r"\bi (built|started|made)\b|our (founder|story)", head): hooks["founder/origin"] += 1
            elif head: hooks["benefit/product-led"] += 1
            if re.search(PROOF, low): proof += 1
            if re.search(OFFER, low): offer += 1
            if str(self._ad_field(ad, "media_type") or "").upper() == "VIDEO": video += 1
            cta = str(self._ad_field(ad, "cta") or "").upper().replace(" ", "_")
            if cta: ctas[cta] += 1
            url = str(self._ad_field(ad, "landing_url") or "").lower()
            if re.search(r"/products?/|/pr/|/p/|/pdp", url): dests["product page"] += 1
            elif re.search(r"/collections?/|/category|/c/|/shop", url): dests["collection/category"] += 1
            elif url: dests["homepage/other"] += 1
        n = len(ads or [])
        bof = sum(v for k, v in ctas.items() if any(t in k for t in ("SHOP", "ORDER", "BUY")))
        tof = sum(v for k, v in ctas.items() if "LEARN" in k)
        return {
            "ads_observed": n,
            "distinct_concepts": len(concepts),
            "run_days_max": max(runs) if runs else None,
            "run_days_median": sorted(runs)[len(runs) // 2] if runs else None,
            "longevity_tiers": {
                "testing_under_14d": sum(1 for d in runs if d < 14),
                "proven_30_59d": sum(1 for d in runs if 30 <= d < 60),
                "winner_60d_plus": sum(1 for d in runs if d >= 60),
            },
            "dominant_hook": hooks.most_common(1)[0][0] if hooks else None,
            "hook_mix": dict(hooks),
            "video_share_pct": round(100 * video / n) if n else None,
            "social_proof_ads": proof,
            "offer_ads": offer,
            "cta_mix": dict(ctas),
            "funnel_bias": ("bottom-funnel" if bof > tof else "top-funnel" if tof > bof else "balanced") if (bof or tof) else None,
            "destination_mix": dict(dests),
        }

    def _edge_deltas(self, prospect: dict, peers: list) -> list:
        """[SEED:2399] What comparable peers do differently. Observation, not a performance claim."""
        from collections import Counter
        peers = [p for p in (peers or []) if p]
        out = []
        if not peers:
            return out
        def majority(key):
            vals = [p.get(key) for p in peers if p.get(key)]
            return Counter(vals).most_common(1)[0][0] if vals else None
        def dom_dest(p):
            d = p.get("destination_mix") or {}
            return max(d, key=d.get) if d else None
        ph, ch = prospect.get("dominant_hook"), majority("dominant_hook")
        if ch and ph and ch != ph:
            out.append(f"Peers lead with '{ch}' hooks; your sampled ads lead with '{ph}'.")
        elif ch and not ph:
            out.append(f"Peers lead with '{ch}' hooks; no hook signal observed in your sampled ads.")
        pv = prospect.get("video_share_pct")
        cvs = [p.get("video_share_pct") for p in peers if p.get("video_share_pct") is not None]
        if cvs and pv is not None and (sum(cvs) / len(cvs)) - pv >= 25:
            out.append(f"Peers run {round(sum(cvs)/len(cvs))}% video vs your {pv}% - format gap.")
        pw = (prospect.get("longevity_tiers") or {}).get("winner_60d_plus", 0)
        cw = sum((p.get("longevity_tiers") or {}).get("winner_60d_plus", 0) for p in peers)
        if cw and not pw:
            out.append(f"Peers have {cw} ad(s) running 60+ days (longevity proxy for a validated message); none observed in yours.")
        if sum(p.get("social_proof_ads", 0) for p in peers) and not prospect.get("social_proof_ads", 0):
            out.append("Peer ads carry social proof (reviews/ratings); none observed in yours.")
        if sum(p.get("offer_ads", 0) for p in peers) and not prospect.get("offer_ads", 0):
            out.append("Peer ads lead with a concrete offer; none observed in yours.")
        pd, cd = dom_dest(prospect), Counter([dom_dest(p) for p in peers if dom_dest(p)]).most_common(1)
        if pd and cd and cd[0][0] != pd:
            out.append(f"Peers send traffic to '{cd[0][0]}'; you send it to '{pd}'.")
        return out[:6]

    def _infer_creative_strategy(self, ads: list) -> str:
        """Analyzes ad bodies/media to guess strategy."""
        video_count = sum(1 for ad in ads if getattr(ad, "media_type", "") == "VIDEO")
        image_count = sum(1 for ad in ads if getattr(ad, "media_type", "") == "IMAGE")

        ugc_keywords = ["review", "testimonial", "unboxing", "real customer", "@"]
        promo_keywords = ["sale", "% off", "discount", "limited time", "flash"]

        text_blob = " ".join([getattr(ad, "body", "") or "" for ad in ads]).lower()

        has_ugc = any(kw in text_blob for kw in ugc_keywords)
        has_promo = any(kw in text_blob for kw in promo_keywords)

        if video_count > image_count:
            base = "Video-First"
        elif image_count > 0:
            base = "Static-Image"
        else:
            base = "Mixed/Multi-format"

        modifier = ""
        if has_ugc:
            modifier += "+UGC/Testimonial"
        if has_promo:
            modifier += "+Promotional Offer"

        return f"{base}{modifier}"

    def benchmark_from_ads(self, prospect_page_id: str, niche: str, country: str, ads: list) -> dict:
        from collections import defaultdict
        from urllib.parse import urlparse
        from ..shared.intent import classify_intent_from_text
        from ..shared.competitor_relevance import filter_competitors

        pages = defaultdict(lambda: {
            "page_id": "",
            "page_name": "Unknown",
            "ad_count": 0,
            "active_ad_count": 0,
            "media_types": set(),
            "spend_lower": 0.0,
            "spend_upper": 0.0,
            "landing_urls": [],
            "ads_sample": [],
        })

        for ad in ads or []:
            pid = getattr(ad, "page_id", None) or ""
            if not pid:
                continue

            entry = pages[pid]
            entry["page_id"] = pid
            entry["page_name"] = getattr(ad, "page_name", entry["page_name"]) or entry["page_name"]
            entry["ad_count"] += 1
            entry["ads_sample"].append(ad)

            status = getattr(ad, "status", "ACTIVE")
            if status == "ACTIVE":
                entry["active_ad_count"] += 1

            media_type = getattr(ad, "media_type", None)
            if media_type:
                entry["media_types"].add(media_type)

            landing = getattr(ad, "landing_url", None)
            if landing:
                entry["landing_urls"].append(landing)

            spend = getattr(ad, "spend", None)
            if isinstance(spend, (tuple, list)) and len(spend) == 2:
                try:
                    entry["spend_lower"] += float(spend[0] or 0)
                    entry["spend_upper"] += float(spend[1] or 0)
                except Exception:
                    pass

        stats = []
        for e in pages.values():
            stats.append({
                "page_id": e["page_id"],
                "page_name": e["page_name"],
                "ad_count": e["ad_count"],
                "active_ad_count": e["active_ad_count"],
                "media_types": sorted(e["media_types"]),
                "spend_lower": round(e["spend_lower"], 2),
                "spend_upper": round(e["spend_upper"], 2),
                "sample_landing_urls": e["landing_urls"][:3],
                "creative_strategy": self._infer_creative_strategy(e["ads_sample"]),
                "profile": self._competitive_profile(e["ads_sample"]),
                "ads_sample": e["ads_sample"],
            })

        prospect = next((s for s in stats if s["page_id"] == prospect_page_id), {
            "page_id": prospect_page_id,
            "page_name": "Unknown",
            "ad_count": 0,
            "active_ad_count": 0,
            "media_types": [],
            "spend_lower": 0.0,
            "spend_upper": 0.0,
            "sample_landing_urls": [],
            "creative_strategy": "No active creative observed",
            "ads_sample": [],
        })

        prospect_name = prospect.get("page_name") or ""
        prospect_url = (prospect.get("sample_landing_urls") or [""])[0]
        prospect_domain = urlparse(prospect_url).netloc.lower() if prospect_url else ""
        intent = classify_intent_from_text(f"{prospect_name} {prospect_url} {niche}")

        raw_competitors = sorted(
            [s for s in stats if s["page_id"] != prospect_page_id],
            key=lambda x: x["active_ad_count"],
            reverse=True,
        )

        kept_competitors, filtered_competitors, relevance_reasons = filter_competitors(
            prospect_intent=intent,
            prospect_name=prospect_name,
            prospect_domain=prospect_domain,
            competitors=raw_competitors,
            country=country,
            niche=niche,
        )

        kept_competitors = kept_competitors[:3]
        valid_counts = [c["active_ad_count"] for c in kept_competitors]
        prospect_ads = prospect["active_ad_count"]

        if kept_competitors:
            avg_competitor_ads = round(sum(valid_counts) / len(valid_counts), 1)
            gap = round(avg_competitor_ads - prospect_ads, 1)
            status = "observed_pool_benchmark"
        else:
            avg_competitor_ads = None
            gap = None
            status = "no_relevant_competitors_in_observed_pool"

        prospect_strategy = self._infer_creative_strategy([a for a in ads if getattr(a, "page_id", None) == prospect_page_id])
        prospect_profile = self._competitive_profile([a for a in ads if getattr(a, "page_id", None) == prospect_page_id])
        competitor_strategies = [
            self._infer_creative_strategy(c["ads_sample"])
            for c in kept_competitors
            if "ads_sample" in c
        ]

        metrics = {
            "prospect_ad_count": prospect_ads,
            "avg_competitor_ads": avg_competitor_ads,
            "total_competitor_ads": sum(valid_counts) if valid_counts else None,
            "gap": gap,
            "niche": niche,
            "country": country,
            "status": status,
            "prospect_creative_style": prospect_strategy,
            "top_competitor_styles": list(set(competitor_strategies))[:3],
            "prospect_profile": prospect_profile,
            "edge_deltas": self._edge_deltas(prospect_profile, [c.get("profile") or {} for c in kept_competitors]),
        }

        return {
            "prospect": prospect,
            "competitors": kept_competitors,
            "metrics": metrics,
            "coverage": {
                "observed_ads": len(ads or []),
                "observed_pages": len(stats),
                "relevant_competitors_used": len(kept_competitors),
                "filtered_competitors": len(filtered_competitors),
                "country": country,
                "niche": niche,
            },
            "relevance": {
                "prospect_intent": intent.get("primary"),
                "prospect_domain": prospect_domain,
                "filtered_count": len(filtered_competitors),
                "filtered_names": [c.get("page_name") for c in filtered_competitors][:10],
                "reasons": relevance_reasons[:10],
            },
            "source": "meta_ad_library_playwright_observed_pool",
        }

    def benchmark_prospect(self, prospect_page_id: str, niche: str, country: str = "CA") -> dict:
        """Full benchmark: prospect vs top 3 competitors.
        Returns dict with prospect stats and competitor comparison.
        """
        prospect = self.get_page_ad_count(prospect_page_id)
        competitors = self.find_competitors_by_niche(niche, country, limit=3)

        competitor_stats = []
        valid_counts = []

        for comp in competitors:
            stats = self.get_page_ad_count(comp["page_id"])
            competitor_stats.append(stats)
            if isinstance(stats.get("ad_count"), int):
                valid_counts.append(stats["ad_count"])

        prospect_ads = prospect.get("ad_count")
        has_hard_counts = isinstance(prospect_ads, int) and bool(valid_counts)

        if has_hard_counts:
            avg_competitor_ads = sum(valid_counts) / len(valid_counts)
            gap = avg_competitor_ads - prospect_ads
            metrics = {
                "prospect_ad_count": prospect_ads,
                "avg_competitor_ads": round(avg_competitor_ads, 1),
                "total_competitor_ads": sum(valid_counts),
                "gap": round(gap, 1),
                "niche": niche,
                "country": country,
            }
            source = "meta_ad_library_public"
        else:
            metrics = {
                "prospect_ad_count": None,
                "avg_competitor_ads": None,
                "total_competitor_ads": None,
                "gap": None,
                "niche": niche,
                "country": country,
                "status": "benchmark_unavailable_without_authenticated_access",
            }
            source = "stealth_ui_competitor_names_only"

        return {
            "prospect": prospect,
            "competitors": competitor_stats,
            "metrics": metrics,
            "source": source,
        }


def get_competitor_benchmark(page_id: str, niche: str = "skincare", country: str = "CA", observed_ads: list | None = None, prospect_tracking_architecture: str = "UNKNOWN") -> dict | None:
    """Return evidence-based competitor benchmark."""
    try:
        intelligence = CompetitorIntelligence()
        if observed_ads is not None:
            result = intelligence.benchmark_from_ads(page_id, niche, country, observed_ads)
            if result and isinstance(result, dict):
                result.setdefault("metrics", {})["prospect_tracking_architecture"] = prospect_tracking_architecture
            return result

        benchmark = intelligence.benchmark_prospect(page_id, niche, country)
        if benchmark and isinstance(benchmark, dict):
             benchmark.setdefault("metrics", {})["prospect_tracking_architecture"] = prospect_tracking_architecture
        return benchmark
    except Exception:
        return None