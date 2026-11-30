from unittest.mock import patch
from rag.run_rag import supplement_web_evidence


def make_claim(status):
    return {
        "id": "c1",
        "text": "피부 저자극 테스트 완료",
        "status": status,
        "summary": "테스트 요약",
        "detail": "기존 검증 결과",
        "sources": []
    }


def make_web_result():
    return {
        "detail": "외부 검색 테스트 자료",
        "sources": [
            {
                "title": "테스트 자료",
                "publisher": "테스트 기관",
                "year": None,
                "url": "https://example.com/test"
            }
        ]
    }


# 판정 불가인 경우 외부 검색 실행
@patch("rag.run_rag.search_web_evidence")
def test_unverifiable_search(mock_search):
    mock_search.return_value = make_web_result()

    claims = [make_claim("UNVERIFIABLE")]
    result = supplement_web_evidence(claims, {})

    mock_search.assert_called_once()
    assert "외부 웹 검색 결과:" in result[0]["detail"]
    assert len(result[0]["sources"]) == 1


# 다른 판정에서는 외부 검색 미실행
@patch("rag.run_rag.search_web_evidence")
def test_other_status_skipped(mock_search):
    claims = [
        make_claim("SUPPORTED"),
        make_claim("CONFLICT"),
        make_claim("INSUFFICIENT")
    ]

    supplement_web_evidence(claims, {})

    mock_search.assert_not_called()


# 외부 검색 이후 기존 판정 유지
@patch("rag.run_rag.search_web_evidence")
def test_status_preserved(mock_search):
    mock_search.return_value = make_web_result()

    claims = [make_claim("UNVERIFIABLE")]
    result = supplement_web_evidence(claims, {})

    assert result[0]["status"] == "UNVERIFIABLE"


# 외부 검색 결과가 없는 경우
@patch("rag.run_rag.search_web_evidence")
def test_no_web_results(mock_search):
    mock_search.return_value = None

    claims = [make_claim("UNVERIFIABLE")]
    result = supplement_web_evidence(claims, {})

    assert result[0]["detail"] == "기존 검증 결과"
    assert result[0]["sources"] == []


# 외부 API 오류 발생 시 기존 결과 유지
@patch("rag.run_rag.search_web_evidence")
def test_web_search_error(mock_search):
    mock_search.side_effect = TimeoutError("API timeout")

    claims = [make_claim("UNVERIFIABLE")]
    result = supplement_web_evidence(claims, {})

    assert result[0]["status"] == "UNVERIFIABLE"
    assert result[0]["detail"] == "기존 검증 결과"


# 기존 근거자료와 중복되는 URL 제외
@patch("rag.run_rag.search_web_evidence")
def test_duplicate_source(mock_search):
    mock_search.return_value = make_web_result()

    claim = make_claim("UNVERIFIABLE")
    claim["sources"] = make_web_result()["sources"]

    result = supplement_web_evidence([claim], {})

    assert len(result[0]["sources"]) == 1


# 여러 판정 불가 주장 처리
@patch("rag.run_rag.search_web_evidence")
def test_multiple_claims(mock_search):
    mock_search.return_value = make_web_result()

    claims = [
        make_claim("UNVERIFIABLE"),
        make_claim("SUPPORTED"),
        make_claim("UNVERIFIABLE")
    ]

    result = supplement_web_evidence(claims, {})

    assert mock_search.call_count == 2
    assert len(result) == 3
    assert len(result[0]["sources"]) == 1
    assert len(result[1]["sources"]) == 0
    assert len(result[2]["sources"]) == 1