import json
import sys
import time

from concurrent.futures import ThreadPoolExecutor

if __package__:
    from .verifier import verify_claim, GeminiVerificationError
    from .ad_context import review_ad_context
    from .web_search import search_web_evidence
else:
    from verifier import verify_claim, GeminiVerificationError
    from ad_context import review_ad_context
    from web_search import search_web_evidence


def validate_input(data):
    """광고 분석 결과의 입력 형식을 검증합니다."""

    if not isinstance(data, dict):
        raise ValueError("JSON 객체가 필요합니다.")

    ad = data.get("ad")
    claims = data.get("claims")

    if not isinstance(ad, dict):
        raise ValueError("광고 정보가 올바르지 않습니다.")

    if not isinstance(claims, list):
        raise ValueError("광고 주장은 배열이어야 합니다.")

    seen_ids = set()

    for claim in claims:

        if not isinstance(claim, dict):
            raise ValueError("광고 주장 형식이 올바르지 않습니다.")

        claim_id = claim.get("id")
        claim_text = claim.get("text")

        if not isinstance(claim_id, str) or not claim_id.strip():
            raise ValueError("광고 주장 ID가 올바르지 않습니다.")

        if claim_id in seen_ids:
            raise ValueError("중복된 광고 주장 ID입니다.")

        seen_ids.add(claim_id)

        if not isinstance(claim_text, str) or not claim_text.strip():
            raise ValueError("광고 주장 내용이 올바르지 않습니다.")

        for field in ("testIds", "sourceIds"):

            value = claim.get(field)

            if value is not None:

                if not isinstance(value, list):
                    raise ValueError(f"{field}는 배열이어야 합니다.")

                if not all(isinstance(item, str) for item in value):
                    raise ValueError(
                        f"{field}에는 문자열만 포함할 수 있습니다."
                    )

    return ad, claims


def build_check_before_buy(ad, verified_claims):
    """광고 정보와 검증 결과를 기반으로 구매 전 확인사항을 생성합니다."""

    check_before_buy = []

    # 1. 광고 자체 시험 정보 검토
    context_findings = review_ad_context(ad)
    check_before_buy.extend(context_findings)

    # 2. 외부 근거 검증 결과 확인
    statuses = {
        claim["status"]
        for claim in verified_claims
    }

    if "INSUFFICIENT" in statuses:
        check_before_buy.append(
            "광고에서 제시한 효능 및 안전성 주장과 "
            "사용 조건을 직접 뒷받침하는 시험자료를 확인하세요."
        )

    if "CONFLICT" in statuses:
        check_before_buy.append(
            "광고 주장과 근거자료 사이의 불일치 내용을 "
            "확인하세요."
        )

    if "UNVERIFIABLE" in statuses:
        check_before_buy.append(
            "제품의 공식 정보와 추가적인 효능 및 "
            "안전성 실증자료를 확인하세요."
        )

    if "SUPPORTED" in statuses:
        check_before_buy.append(
            "연구에 사용된 제품, 성분 농도 및 사용 조건이 "
            "실제 구매할 제품과 동일한지 확인하세요."
        )

    # 3. 구체적인 광고 주장이 없는 경우
    if not verified_claims:
        check_before_buy.append(
            "광고에서 검증할 수 있는 구체적인 "
            "효능 또는 안전성 주장을 찾지 못했습니다."
        )

    # 4. 중복 확인사항 제거
    return list(dict.fromkeys(check_before_buy))


def supplement_web_evidence(claims, ad):
    """판정 불가 주장에 외부 웹 참고자료를 추가합니다."""

    targets = [
        claim for claim in claims
        if claim.get("status") == "UNVERIFIABLE"
        and claim.get("summary")
        != "시스템 오류로 검증하지 못했습니다."
    ]

    if not targets:
        return claims

    def supplement(claim):

        try:
            result = search_web_evidence(
                claim["text"],
                ad
            )

            if not result:
                return

            claim["detail"] = (
                claim.get("detail", "")
                + "\n\n외부 웹 검색 결과:\n"
                + "아래 자료는 추가 참고자료이며, "
                + "광고 주장의 사실 여부가 검증된 것은 아닙니다.\n"
                + result["detail"]
            )

            sources = claim.setdefault("sources", [])

            existing_urls = {
                source.get("url")
                for source in sources
            }

            for source in result["sources"]:
                if source["url"] not in existing_urls:
                    sources.append(source)
                    existing_urls.add(source["url"])

        except Exception as error:
            print(
                f"[WEB SUPPLEMENT ERROR] {error}",
                file=sys.stderr,
                flush=True
            )

    # 최대 5개 주장에 대해 동시에 외부 검색
    with ThreadPoolExecutor(max_workers=5) as executor:
        list(executor.map(supplement, targets))

    return claims


def analyze_claims(data):
    """광고 주장별 RAG 검증 및 광고 맥락 분석을 수행합니다."""

    total_start = time.perf_counter()

    # 1. 입력 검증
    ad, claims = validate_input(data)

    print(
        f"[RAG] 전체 광고 주장 {len(claims)}개 검증 시작",
        file=sys.stderr,
        flush=True
    )

    # 2. 개별 광고 주장 검증 함수
    def process_claim(claim):

        claim_start = time.perf_counter()

        claim_id = claim["id"]
        claim_text = claim["text"]

        print(
            f"[RAG] {claim_id} 검증 시작",
            file=sys.stderr,
            flush=True
        )

        try:
            result = verify_claim(
                claim_id=claim_id,
                claim_text=claim_text,
                ad=ad,
                claim=claim
            )

        except GeminiVerificationError as error:

            print(
                f"[RAG PARTIAL ERROR] "
                f"{claim_id}: {error}",
                file=sys.stderr,
                flush=True
            )

            result = {
                "id": claim_id,
                "text": claim_text,
                "status": "UNVERIFIABLE",
                "summary": "시스템 오류로 검증하지 못했습니다.",
                "detail": (
                    "Gemini API의 일시적인 오류로 "
                    "광고 주장 검증을 완료하지 못했습니다. "
                    "이는 근거자료가 부족하거나 "
                    "광고 주장이 허위라는 의미가 아닙니다. "
                    "잠시 후 다시 분석해 주세요."
                ),
                "sources": []
            }

        elapsed = time.perf_counter() - claim_start

        print(
            f"[RAG] {claim_id} 검증 완료: "
            f"{result['status']} ({elapsed:.2f}초)",
            file=sys.stderr,
            flush=True
        )

        return result

    # 3. 최대 3개 광고 주장 병렬 검증
    verification_start = time.perf_counter()

    with ThreadPoolExecutor(max_workers=2) as executor:
        verified_claims = list(
            executor.map(process_claim, claims)
        )

    print(
        f"[TIME] 병렬 RAG 검증 시간: "
        f"{time.perf_counter() - verification_start:.2f}초",
        file=sys.stderr,
        flush=True
    )

    # 4. 외부 웹 검색 참고자료 보완
    web_start = time.perf_counter()

    verified_claims = supplement_web_evidence(
        verified_claims,
        ad
    )

    print(
        f"[TIME] 외부 웹 검색 시간: "
        f"{time.perf_counter() - web_start:.2f}초",
        file=sys.stderr,
        flush=True
    )

    # 5. 구매 전 확인사항 생성
    check_before_buy = build_check_before_buy(
        ad,
        verified_claims
    )

    # 6. 최종 결과 구성
    result = {
        "ad": ad,
        "claims": verified_claims,
        "checkBeforeBuy": check_before_buy,
        "disclaimer": (
            "본 분석은 수집된 근거자료와 광고에 표시된 "
            "정보를 기반으로 한 AI 분석 결과이며, "
            "제품의 효능이나 안전성 또는 광고의 위법성을 "
            "확정하지 않습니다. 광고에 표시된 시험 정보는 "
            "원본 시험성적서와 별도로 확인해야 합니다."
        )
    }

    # 7. 전체 처리 시간 측정
    total_elapsed = time.perf_counter() - total_start

    print(
        f"[TIME] 전체 RAG 처리 시간: {total_elapsed:.2f}초",
        file=sys.stderr,
        flush=True
    )

    return result


def main():

    try:
        sys.stdin.reconfigure(encoding="utf-8-sig")
        sys.stdout.reconfigure(encoding="utf-8")

        data = json.loads(sys.stdin.read())

        result = analyze_claims(data)

        print(json.dumps({
            "success": True,
            "result": result
        }, ensure_ascii=False))

        return 0

    except json.JSONDecodeError:
        error_message = "올바른 JSON 입력이 아닙니다."

    except ValueError:
        error_message = "광고 분석 결과의 입력 형식이 올바르지 않습니다."

    except TimeoutError:
        error_message = "광고 검증 요청 시간이 초과되었습니다."

    except Exception as e:

        print(
            f"[RAG ERROR] {type(e).__name__}",
            file=sys.stderr,
            flush=True
        )

        error_message = "광고 근거 검증 중 오류가 발생했습니다."

    print(json.dumps({
        "success": False,
        "error": error_message
    }, ensure_ascii=False))

    return 1


if __name__ == "__main__":
    sys.exit(main())
