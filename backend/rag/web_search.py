import os
import re
import json
import sys
import requests

from pathlib import Path
from urllib.parse import urlparse
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

API_KEY = os.getenv("TAVILY_API_KEY")
API_URL = "https://api.tavily.com/search"

MAX_RESULTS = 3
MIN_SCORE = 0.3

BLOCKED_DOMAINS = [
    "blog.naver.com",
    "m.blog.naver.com",
    "kin.naver.com",
    "instagram.com",
    "facebook.com",
    "threads.com",
    "threads.net",
    "tiktok.com",
    "youtube.com",
    "youtu.be",
    "quora.com",
    "reddit.com",
    "tistory.com",
    "unpa.me",
    "coupang.com",
    "scribd.com"
]

TRUSTED_DOMAINS = [
    "pubmed.ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov",
    "fda.gov",
    "mfds.go.kr",
    "europa.eu",
    "who.int",
    "kcia.or.kr",
    "certification-vegan.org",
    "ewg.org",
    "doi.org",
    "sciencedirect.com",
    "springer.com",
    "wiley.com"
]


def get_domain(url):
    return (urlparse(url).hostname or "").lower()


def matches_domain(domain, domains):
    return any(
        domain == item or domain.endswith("." + item)
        for item in domains
    )


def normalize_text(value):
    """공백, 특수문자 및 대소문자 차이를 제거합니다."""

    if not isinstance(value, str):
        return ""

    return re.sub(
        r"[\W_]+",
        "",
        value.casefold()
    )


def get_product_match(title, content, ad=None):
    """검색 자료에서 제품명과 브랜드명 일치 여부를 확인합니다."""

    ad = ad or {}

    product_name = normalize_text(
        ad.get("productName")
    )

    brand_name = normalize_text(
        ad.get("brandName")
    )

    searchable_text = normalize_text(
        f"{title} {content}"
    )

    product_match = (
        len(product_name) >= 4
        and product_name in searchable_text
    )

    brand_match = (
        len(brand_name) >= 2
        and brand_name in searchable_text
    )

    return product_match, brand_match


def filter_web_results(results, ad=None):
    """관련성 및 출처 기준에 따라 검색 자료를 필터링합니다."""

    ad = ad or {}

    filtered = []
    seen_urls = set()

    has_product_context = (
        len(normalize_text(ad.get("productName"))) >= 4
        or len(normalize_text(ad.get("brandName"))) >= 2
    )

    for result in results:

        url = result.get("url") or ""
        title = result.get("title") or ""
        content = result.get("content") or ""
        score = float(result.get("score") or 0)

        domain = get_domain(url)

        # 정상적인 웹 주소인지 확인
        if urlparse(url).scheme not in ("http", "https"):
            continue

        if not domain or not content:
            continue

        # 중복 URL 제외
        if url in seen_urls:
            continue

        # SNS 및 블로그 제외
        if matches_domain(domain, BLOCKED_DOMAINS):
            continue

        # 관련성이 낮은 자료 제외
        if score < MIN_SCORE:
            continue

        trusted = matches_domain(
            domain,
            TRUSTED_DOMAINS
        )

        product_match, brand_match = get_product_match(
            title,
            content,
            ad
        )

        # 일반 웹 자료는 제품 또는 브랜드 일치 필요
        if has_product_context and not trusted:

            if len(normalize_text(ad.get("productName"))) >= 4:
                if not product_match:
                    continue
            elif not brand_match:
                continue

        # 검색 결과 우선순위 계산
        ranking_score = score

        if trusted:
            ranking_score += 0.2

        if product_match:
            ranking_score += 0.15

        if brand_match:
            ranking_score += 0.05

        filtered.append({
            "title": title or "외부 웹 검색 자료",
            "url": url,
            "domain": domain,
            "content": content,
            "score": score,
            "rankingScore": ranking_score,
            "trusted": trusted,
            "productMatch": product_match,
            "brandMatch": brand_match
        })

        seen_urls.add(url)

    filtered.sort(
        key=lambda item: item["rankingScore"],
        reverse=True
    )

    return filtered[:MAX_RESULTS]


def search_web_evidence(claim_text, ad=None):
    """Tavily를 이용하여 추가 웹 참고자료를 검색합니다."""

    ad = ad or {}

    brand_name = ad.get("brandName") or ""
    product_name = ad.get("productName") or ""

    query = (
        f"{brand_name} {product_name} "
        f"{claim_text}"
    ).strip()

    if not API_KEY:
        print(
            "[WEB SEARCH] API KEY 없음",
            file=sys.stderr,
            flush=True
        )
        return None

    try:
        response = requests.post(
            API_URL,
            headers={
                "Authorization": f"Bearer {API_KEY}",
                "Content-Type": "application/json"
            },
            json={
                "query": query,
                "search_depth": "basic",
                "max_results": 10,
                "include_answer": False,
                "include_raw_content": False,
                "auto_parameters": False,
                "exclude_domains": BLOCKED_DOMAINS
            },
            timeout=5
        )

        response.raise_for_status()
        data = response.json()

        raw_results = data.get("results", [])

        results = filter_web_results(
            raw_results,
            ad
        )

        print(
            f"[WEB SEARCH] 검색 후보 "
            f"{len(raw_results)}개 → "
            f"최종 {len(results)}개",
            file=sys.stderr,
            flush=True
        )

        sources = []
        details = []
        evidence = []

        for result in results:

            if result["trusted"]:
                source_label = "우선 검토 출처"

            elif result["productMatch"]:
                source_label = "제품 관련 웹 참고자료"

            elif result["brandMatch"]:
                source_label = "브랜드 관련 웹 참고자료"

            else:
                source_label = "일반 웹 참고자료"

            sources.append({
                "title": result["title"],
                "publisher": (
                    f"{result['domain']} ({source_label})"
                ),
                "year": None,
                "url": result["url"]
            })

            evidence.append({
                **sources[-1],
                "content": result["content"][:2000],
                "sourceType": "web",
                "origin": "tavily",
                "searchScore": result["score"],
                "productMatch": result["productMatch"],
                "trustedDomain": result["trusted"],
            })

            details.append(
                f"[{source_label}] "
                f"{result['title']}: "
                f"{result['content'][:300]}"
            )

            print(
                f"[WEB SEARCH] "
                f"관련성: {result['score']:.4f} | "
                f"순위 점수: {result['rankingScore']:.4f} | "
                f"제품 일치: {result['productMatch']} | "
                f"브랜드 일치: {result['brandMatch']} | "
                f"{result['title']}",
                file=sys.stderr,
                flush=True
            )

        if not sources:
            return None

        return {
            "detail": "\n".join(details),
            "sources": sources,
            "evidence": evidence
        }

    except Exception as error:

        print(
            f"[WEB SEARCH ERROR] "
            f"{type(error).__name__}",
            file=sys.stderr,
            flush=True
        )

        return None


if __name__ == "__main__":

    result = search_web_evidence(
        "프랑스 이브비건 인증 완료",
        {
            "brandName": "에이스노",
            "productName": "멀티 비타민 젠틀 퓨리파잉 클렌저"
        }
    )

    print(json.dumps(
        result,
        ensure_ascii=False,
        indent=2
    ))