from rag.web_search import filter_web_results


def make_result(url, score, title="테스트 자료"):
    return {
        "url": url,
        "title": title,
        "content": "화장품 관련 테스트 자료입니다.",
        "score": score
    }


# 관련성이 낮은 자료 제외
def test_low_score_excluded():
    results = [
        make_result("https://example.com", 0.1)
    ]

    assert filter_web_results(results) == []


# 개인 블로그 제외
def test_blog_excluded():
    results = [
        make_result("https://blog.naver.com/test", 0.99)
    ]

    assert filter_web_results(results) == []


# SNS 제외
def test_social_media_excluded():
    results = [
        make_result("https://www.instagram.com/p/test", 0.99)
    ]

    assert filter_web_results(results) == []


# 기관 자료 우선순위 적용
def test_trusted_domain_priority():
    results = [
        make_result("https://example.com", 0.8),
        make_result("https://www.fda.gov/test", 0.7)
    ]

    filtered = filter_web_results(results)

    assert filtered[0]["trusted"] is True
    assert filtered[0]["domain"] == "www.fda.gov"


# 최대 3개 자료 반환
def test_max_results():
    results = [
        make_result(f"https://example.com/{i}", 0.9)
        for i in range(10)
    ]

    assert len(filter_web_results(results)) == 3


# 중복 URL 제외
def test_duplicate_url_excluded():
    results = [
        make_result("https://example.com/test", 0.9),
        make_result("https://example.com/test", 0.8)
    ]

    assert len(filter_web_results(results)) == 1


# 잘못된 URL 제외
def test_invalid_url_excluded():
    results = [
        make_result("javascript:alert(1)", 0.99)
    ]

    assert filter_web_results(results) == []


# 검색 결과가 없는 경우
def test_empty_results():
    assert filter_web_results([]) == []


# 신뢰 도메인을 사칭하는 주소 검증
def test_fake_trusted_domain():
    results = [
        make_result("https://fda.gov.example.com", 0.9)
    ]

    filtered = filter_web_results(results)

    assert filtered[0]["trusted"] is False
    
TEST_AD = {
    "brandName": "에이스노",
    "productName": "멀티 비타민 젠틀 퓨리파잉 클렌저"
}


def test_unrelated_product_excluded():
    results = [
        make_result(
            "https://example.com/test",
            0.9,
            "다른 브랜드의 클렌저"
        )
    ]

    assert filter_web_results(results, TEST_AD) == []


def test_matching_brand_allowed():
    results = [
        make_result(
            "https://example.com/test",
            0.8,
            "에이스노 클렌저 출시"
        )
    ]

    filtered = filter_web_results(results, TEST_AD)

    assert len(filtered) == 1
    assert filtered[0]["brandMatch"] is True


def test_matching_product_allowed():
    results = [
        make_result(
            "https://example.com/test",
            0.8,
            "멀티비타민 젠틀 퓨리파잉 클렌저"
        )
    ]

    filtered = filter_web_results(results, TEST_AD)

    assert len(filtered) == 1
    assert filtered[0]["productMatch"] is True


def test_trusted_general_evidence_allowed():
    results = [
        make_result(
            "https://www.fda.gov/test",
            0.8,
            "화장품 저자극 시험 기준"
        )
    ]

    filtered = filter_web_results(results, TEST_AD)

    assert len(filtered) == 1
    assert filtered[0]["trusted"] is True


def test_product_ranking_priority():
    results = [
        make_result(
            "https://example.com/brand",
            0.8,
            "에이스노 화장품"
        ),
        make_result(
            "https://example.com/product",
            0.75,
            "에이스노 멀티 비타민 젠틀 퓨리파잉 클렌저"
        )
    ]

    filtered = filter_web_results(results, TEST_AD)

    assert filtered[0]["productMatch"] is True