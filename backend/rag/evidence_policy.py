"""Conservative pre-verification retrieval gate; not a truth classifier."""
import hashlib
import re
from urllib.parse import urlsplit

MIN_STRONG_SIMILARITY = 0.75
INDEPENDENT_TYPES = {"research", "government", "report"}
SPECIFIC = re.compile(r"인증|신고|테스트|시험|임상|등급|완료|\d|certif|test|clinical", re.I)


def assess_evidence(documents, ad, claim_text, claim=None):
    """Require direct independent evidence for product-specific claims.

    Similarity is a retrieval heuristic, not proof of efficacy.
    """
    claim = claim or {}
    product_specific = bool(ad.get("productName") or ad.get("brandName")) or bool(SPECIFIC.search(claim_text)) or claim.get("claimType") in {"SAFETY", "CERTIFICATION", "TEST"}
    strong = [d for d in documents if d.get("sourceType") in INDEPENDENT_TYPES
              and float(d.get("claimSimilarity", d.get("similarity")) or 0) >= MIN_STRONG_SIMILARITY
              and str(d.get("content") or "").strip() and d.get("url")]
    if product_specific:
        # General studies and manufacturer descriptions never close this gate.
        direct = [d for d in strong if d.get("productMatch") and d.get("sourceType") in {"research", "government"}]
        sufficient = len({url_key(d["url"]) for d in direct}) >= 2
    else:
        sufficient = len({url_key(d["url"]) for d in strong}) >= 2
    return sufficient, "DB evidence sufficient" if sufficient else "DB evidence insufficient; search web before verdict"


def url_key(url):
    parts = urlsplit(url)
    return (parts.netloc.lower().removeprefix("www."), parts.path.rstrip("/"), parts.query)


def merge_evidence(database, web):
    """Keep DB IDs and assign stable, distinct IDs to web excerpts."""
    merged, seen_urls, seen_ids = [], set(), set()
    for origin, documents in (("supabase", database), ("tavily", web)):
        for document in documents:
            if not document.get("url") or not str(document.get("content") or "").strip():
                continue
            key = url_key(document["url"])
            if key in seen_urls:
                continue
            item = dict(document, origin=origin)
            if origin == "tavily":
                item["id"] = "WEB_" + hashlib.sha256(document["url"].encode()).hexdigest()[:20]
                while item["id"] in seen_ids:
                    item["id"] += "_"
            if item["id"] in seen_ids:
                continue
            seen_urls.add(key)
            seen_ids.add(item["id"])
            merged.append(item)
    return merged
