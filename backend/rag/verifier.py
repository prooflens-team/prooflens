import os
import json
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types, errors

if __package__:
    from .ad_context import (
        build_search_query,
        build_review_queries,
        get_test_conditions,
        review_ad_context
    )
else:
    from ad_context import (
        build_search_query,
        build_review_queries,
        get_test_conditions,
        review_ad_context
    )


if __package__:
    from .retriever import search_evidence, rerank_evidence
    from .web_search import search_web_evidence
    from .evidence_policy import assess_evidence, merge_evidence
    from .schemas import (
        VerificationResponse,
        EvidenceSource,
        VerifiedClaim
    )
else:
    from retriever import search_evidence, rerank_evidence
    from web_search import search_web_evidence
    from evidence_policy import assess_evidence, merge_evidence
    from schemas import (
        VerificationResponse,
        EvidenceSource,
        VerifiedClaim
    )


BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options=types.HttpOptions(
        timeout=20000,
        retry_options=types.HttpRetryOptions(
            attempts=1
        )
    )
)

MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-3.1-flash-lite"
)

PROMPT = (
    BASE_DIR / "prompts" / "verification.txt"
).read_text(encoding="utf-8-sig")

class GeminiVerificationError(RuntimeError):
    """Gemini API 장애로 광고 검증을 완료하지 못한 경우."""
    pass

def generate_with_retry(input_data, max_attempts=2):

    for attempt in range(1, max_attempts + 1):

        try:
            if os.getenv("PROOFLENS_API_LOG") == "1":
                print("PROOFLENS_API_CALL generate", file=sys.stderr, flush=True)
            return client.models.generate_content(
                model=MODEL,
                contents=json.dumps(
                    input_data,
                    ensure_ascii=False
                ),
                config=types.GenerateContentConfig(
                    system_instruction=PROMPT,
                    response_mime_type="application/json",
                    response_schema=VerificationResponse,
                    temperature=0.0
                )
            )

        except errors.APIError as e:

            retryable_codes = {
                500, 502, 503, 504
            }

            if e.code not in retryable_codes:
                raise

            if attempt >= max_attempts:
                raise GeminiVerificationError(
                    f"Gemini API 오류({e.code})로 "
                    "광고 검증을 완료하지 못했습니다."
                ) from e

            wait_seconds = 2 ** attempt

            print(
                f"[RETRY] Gemini API 오류 {e.code} "
                f"({attempt}/{max_attempts}) - "
                f"{wait_seconds}초 후 재시도",
                file=sys.stderr,
                flush=True
            )

            time.sleep(wait_seconds)

def search_contextual_evidence(claim_text, ad=None, claim=None):
    """광고 맥락 기반 검색 및 제품 관련 근거 우선 정렬."""

    ad = ad or {}
    claim = claim or {}

    # 1. 광고 주장 중심 검색
    primary_results = search_evidence(
        claim_text,
        top_k=10,
        min_similarity=0.65
    )

    primary_scores = {
        item["id"]: float(item.get("similarity") or 0.0)
        for item in primary_results
    }

    # 2. 제품 및 광고 맥락 중심 검색
    context_query = build_search_query(
        claim_text,
        ad,
        claim
    )

    context_results = []

    if context_query.strip() != claim_text.strip():

        context_results = search_evidence(
            context_query,
            top_k=10,
            min_similarity=0.65
        )

    # 3. 시험 조건 관련 보조 검색
    review_results = []

    review_queries = build_review_queries(
        ad,
        claim
    )

    for query in review_queries:

        results = search_evidence(
            query,
            top_k=2,
            min_similarity=0.65
        )

        review_results.extend(results)

    # 4. 검색 결과 병합
    merged = (
        primary_results
        + context_results
        + review_results
    )

    # 5. 제품명 및 브랜드 기반 재정렬
    ranked = rerank_evidence(
        merged,
        ad=ad,
        top_k=5
    )

    for item in ranked:
        item["claimSimilarity"] = primary_scores.get(item["id"], 0.0)

    # 6. 검색 결과 로그 출력
    for rank, item in enumerate(ranked, start=1):

        print(
            f"[SEARCH] {rank}위 | "
            f"{item['id']} | "
            f"유사도: {float(item.get('similarity', 0)):.4f} | "
            f"순위점수: {item['rankingScore']:.4f} | "
            f"제품일치: {item['productMatch']} | "
            f"브랜드일치: {item['brandMatch']} | "
            f"{item.get('title', '제목 없음')}",
            file=sys.stderr,
            flush=True
        )

    return ranked



def insufficient_result(
    claim_id,
    claim_text,
    findings=None
):

    detail = (
        "현재 검색 가능한 데이터베이스 및 웹 자료에서 "
        "해당 광고 주장을 검증할 수 있는 "
        "관련 근거자료를 찾지 못했습니다. "
        "이는 광고 주장이 허위라는 의미는 아닙니다."
    )

    if findings:

        detail += (
            "\n\n[광고 자체 정보 검토]\n"
            + "\n".join(findings)
        )

    return VerifiedClaim(
        id=claim_id,
        text=claim_text,
        status="INSUFFICIENT",
        summary="광고 주장을 뒷받침할 외부 근거자료가 부족합니다.",
        detail=detail,
        sources=[]
    ).model_dump()



def verify_claim(
    claim_id,
    claim_text,
    ad=None,
    claim=None,
    include_date_checks=True,
):

    if not isinstance(claim_text, str) or not claim_text.strip():
        raise ValueError("광고 주장이 비어 있습니다.")

    ad = ad or {}
    claim = claim or {}

    total_start = time.perf_counter()

    # 1. 광고 자체 정보 검토
    findings = review_ad_context(
        ad,
        claim,
        include_date_checks=include_date_checks,
    )

    # 2. 광고 맥락 기반 근거자료 검색
    search_start = time.perf_counter()

    print(
        "[1/3] 광고 맥락 기반 근거자료 검색 중...",
        file=sys.stderr,
        flush=True
    )

    evidence = search_contextual_evidence(
        claim_text,
        ad,
        claim
    )

    search_elapsed = time.perf_counter() - search_start

    print(
        f"[2/3] 근거자료 {len(evidence)}개 검색 완료 "
        f"({search_elapsed:.2f}초)",
        file=sys.stderr,
        flush=True
    )

    # 3. 판정 전에 근거 충분성을 평가하고 필요한 경우 웹 검색
    sufficient, reason = assess_evidence(evidence, ad, claim_text, claim)
    print(f"[EVIDENCE GATE] {reason}", file=sys.stderr, flush=True)
    web_documents = []
    if not sufficient:
        try:
            web_result = search_web_evidence(claim_text, ad)
            web_documents = (web_result or {}).get("evidence", [])
        except Exception as error:
            print(f"[WEB SEARCH ERROR] {type(error).__name__}", file=sys.stderr)
    evidence = merge_evidence(evidence, web_documents)

    # 3. 외부 근거가 없는 경우
    if not evidence:

        result = insufficient_result(
            claim_id,
            claim_text,
            findings
        )

        print(
            f"[TIME] 전체 검증 시간: "
            f"{time.perf_counter() - total_start:.2f}초",
            file=sys.stderr,
            flush=True
        )

        return result

    # 4. Gemini 입력 데이터 구성
    input_data = {
        "ad": {
            "brandName": ad.get("brandName"),
            "productName": ad.get("productName"),
            "category": ad.get("category"),
            "targetAudience": ad.get("targetAudience"),
            "ingredients": ad.get("ingredients", []),
            "conditions": claim.get("conditions", []),
            "testConditions": get_test_conditions(
                ad,
                claim
            )
        },
        "claim": claim_text,
        "claimType": claim.get("claimType"),
        "adReview": findings,
        "evidence": evidence
    }

    # 5. Gemini 광고 검증
    print(
        "[3/3] Gemini 광고 검증 중...",
        file=sys.stderr,
        flush=True
    )

    gemini_start = time.perf_counter()

    response = generate_with_retry(input_data)

    gemini_elapsed = time.perf_counter() - gemini_start

    print(
        f"[TIME] Gemini 응답 시간: {gemini_elapsed:.2f}초",
        file=sys.stderr,
        flush=True
    )

    if not response.text:
        raise RuntimeError("Gemini 검증 결과가 없습니다.")

    verification = VerificationResponse.model_validate_json(
        response.text
    )

    # 6. 실제 검색된 근거자료 ID만 출처로 사용
    evidence_map = {
        item["id"]: item
        for item in evidence
    }

    valid_ids = [
        evidence_id
        for evidence_id in verification.evidenceIds
        if evidence_id in evidence_map
    ]

    invalid_ids = [
        evidence_id
        for evidence_id in verification.evidenceIds
        if evidence_id not in evidence_map
    ]

    if invalid_ids:
        print(
            f"[EVIDENCE ID] 검색 결과에 없는 ID {len(invalid_ids)}개 제외",
            file=sys.stderr,
            flush=True
        )

    if (
        verification.status in ["SUPPORTED", "CONFLICT"]
        and not valid_ids
    ):

        raise RuntimeError(
            "AI가 존재하지 않는 근거자료 ID를 반환했습니다."
            if invalid_ids
            else "검증 판정에 필요한 근거자료가 없습니다."
        )

    # 7. 실제 DB 자료에서 출처 정보 구성
    sources = []
    seen_urls = set()

    for evidence_id in valid_ids:

        document = evidence_map[evidence_id]

        if document["url"] in seen_urls:
            continue

        seen_urls.add(document["url"])

        sources.append(
            EvidenceSource(
                title=document["title"],
                publisher=document["publisher"],
                year=document["year"],
                url=document["url"]
            )
        )

    # 8. 외부 근거 검증과 광고 자체 검토 결과 결합
    detail = verification.detail

    if findings:

        detail += (
            "\n\n[광고 자체 정보 검토]\n"
            + "\n".join(findings)
        )

    result = VerifiedClaim(
        id=claim_id,
        text=claim_text,
        status=verification.status,
        summary=verification.summary,
        detail=detail,
        sources=sources
    ).model_dump()

    # 9. 전체 검증 시간 측정
    print(
        f"[TIME] 전체 검증 시간: "
        f"{time.perf_counter() - total_start:.2f}초",
        file=sys.stderr,
        flush=True
    )

    return result



if __name__ == "__main__":

    print("===== PROOFLENS 광고 주장 검증 테스트 =====")

    try:
        claim = input("\n검증할 광고 주장을 입력하세요: ")

        result = verify_claim("c1", claim)

        print("\n===== 광고 검증 결과 =====")

        print(
            json.dumps(
                result,
                ensure_ascii=False,
                indent=4
            )
        )

    except Exception as e:

        print(
            f"[ERROR] {type(e).__name__}",
            file=sys.stderr,
            flush=True
        )

        print(
            json.dumps(
                {
                    "success": False,
                    "error": "광고 근거 검증 중 오류가 발생했습니다."
                },
                ensure_ascii=False,
                indent=4
            )
        )

        sys.exit(1)
