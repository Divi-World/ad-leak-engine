GENERIC_LOW_VALUE_COMPETITOR_TERMS = (
    "community",
    "insider",
    "relief",
    "support community",
    "senior health",
    "cholesterol",
    "wellness community",
    "daily health",
    "health tips",
    "remedy",
    "cure",
)

NON_ECOMMERCE_GENERIC_RISK_INTENTS = {
    "hospital_clinic",
    "nonprofit_donation",
    "school",
    "finance",
}


def filter_competitors(
    prospect_intent: dict | str | None,
    prospect_name: str,
    prospect_domain: str,
    competitors: list[dict],
    country: str | None = None,
    niche: str | None = None,
) -> tuple[list[dict], list[dict], list[str]]:
    if isinstance(prospect_intent, dict):
        intent = prospect_intent.get("primary") or "unknown"
    else:
        intent = prospect_intent or "unknown"

    from ..orchestrator.routes.api import (
        is_big_brand_domain, _EXPANSION_MAP, NICHE_TAXONOMY,
    )

    # [SEED: 2399][P5] Reuse the prospect STRICT SEMANTIC GUARD signal derivation.
    _signals = []
    _excluded = []
    if niche:
        _k_clean = str(niche).lower().strip()
        _k_words = [w for w in _k_clean.split() if len(w) > 2]
        _signals = list(_k_words)
        _matched = False
        if _k_clean in _EXPANSION_MAP:
            _signals.extend(_EXPANSION_MAP[_k_clean]); _matched = True
        else:
            for _key, _vals in _EXPANSION_MAP.items():
                if _key in _k_clean or _k_clean in _key:
                    _signals.extend(_vals); _matched = True
        if not _matched:
            for _key, _vals in _EXPANSION_MAP.items():
                if any(w in _vals for w in _k_words):
                    _signals.extend(_vals)
        _signals = list(set(_signals))
        for _tk, _negs in NICHE_TAXONOMY.items():
            if _tk == "default":
                continue
            if _k_clean in _tk or any(w in _tk for w in _k_words):
                _excluded.extend(_negs)
        _excluded = list(set(_excluded))

    kept = []
    filtered = []
    reasons = []

    prospect_blob = f"{prospect_name} {prospect_domain}".lower()
    geo_mismatch_warning = False

    if (country or "").upper() == "CA" and (
        ".in" in prospect_domain
        or "bangalore" in prospect_blob
        or "india" in prospect_blob
    ):
        geo_mismatch_warning = True
        reasons.append("Country filter is CA but prospect appears India-based; observed-pool competitor geo relevance is weak.")

    for c in competitors or []:
        name = ""
        if isinstance(c, dict):
            name = str(c.get("page_name") or "")
        else:
            name = str(c)

        low = name.lower()

        # [SEED: 2399][P5] Big-brand / marketplace advertisers are not comparable
        # SMB benchmarks (observed in production: Alibaba.com, Amazon.ca).
        _cand = [name]
        if isinstance(c, dict):
            _cand.append(str(c.get("page_id") or ""))
            _cand.extend(str(u) for u in (c.get("sample_landing_urls") or []))
        _brand_hit = next((v for v in _cand if v and is_big_brand_domain(v)), None)
        if _brand_hit is not None:
            filtered.append(c)
            reasons.append(f"Filtered big-brand/marketplace competitor (non-comparable for SMB): {name} [matched: {_brand_hit}]")
            continue

        # [SEED:2399][P5] Trade/B2B advertisers sell to a different buyer, not SMB consumers.
        if "b2b" in low or "wholesale marketplace" in low or "supplier directory" in low:
            filtered.append(c)
            reasons.append(f"Filtered trade/B2B advertiser (different buyer, not a consumer peer): {name}")
            continue

        # [SEED: 2399][P5] Niche relevance from the peer's own name / landing URLs / ad copy.
        if _signals:
            _corpus = low
            if isinstance(c, dict):
                _corpus += " " + " ".join(str(u) for u in (c.get("sample_landing_urls") or []))
                for _ad in (c.get("ads_sample") or []):
                    if isinstance(_ad, dict):
                        _corpus += " " + str(_ad.get("body") or "") + " " + str(_ad.get("title") or "")
                    else:
                        _corpus += " " + str(getattr(_ad, "body", "") or "") + " " + str(getattr(_ad, "title", "") or "")
            _corpus = _corpus.lower()
            _neg_hit = next((x for x in _excluded if x in _corpus), None)
            if _neg_hit:
                filtered.append(c)
                reasons.append(f"Filtered out-of-niche competitor for niche={niche}: {name} [exclusion: {_neg_hit}]")
                continue
            if not any(s in _corpus for s in _signals):
                filtered.append(c)
                reasons.append(f"Filtered out-of-niche competitor for niche={niche}: {name} [no niche signal]")
                continue

        if intent in NON_ECOMMERCE_GENERIC_RISK_INTENTS and any(term in low for term in GENERIC_LOW_VALUE_COMPETITOR_TERMS):
            filtered.append(c)
            reasons.append(f"Filtered generic/low-value competitor for intent={intent}: {name}")
            continue

        kept.append(c)

    if not kept and competitors:
        reasons.append("No relevant competitors remained after relevance filtering.")

    return kept, filtered, reasons
