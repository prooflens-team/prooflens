from unittest.mock import patch

from rag.run_rag import (
    analyze_claims,
    supplement_web_evidence
)
from rag.verifier import GeminiVerificationError


def test_partial_failure_preserves_results():

    data = {
        "ad": {},
        "claims": [
            {"id": "c1", "text": "정상 광고 주장"},
            {"id": "c2", "text": "API 오류 발생 주장"}
        ]
    }

    def mock_verify(claim_id, claim_text, ad=None, claim=None, **kwargs):

        if claim_id == "c2":
            raise GeminiVerificationError("503 Test Error")

        return {
            "id": claim_id,
            "text": claim_text,
            "status": "SUPPORTED",
            "summary": "검증 성공",
            "detail": "정상적으로 검증되었습니다.",
            "sources": []
        }

    with patch(
        "rag.run_rag.verify_claim",
        side_effect=mock_verify
    ), patch(
        "rag.run_rag.search_web_evidence"
    ) as mock_web:

        result = analyze_claims(data)

        assert len(result["claims"]) == 2
        assert result["claims"][0]["id"] == "c1"
        assert result["claims"][0]["status"] == "SUPPORTED"

        failed = result["claims"][1]

        assert failed["id"] == "c2"
        assert failed["status"] == "UNVERIFIABLE"
        assert "시스템 오류" in failed["summary"]

        mock_web.assert_not_called()


def test_system_error_skips_web_search():

    claims = [
        {
            "id": "c1",
            "text": "테스트 광고 주장",
            "status": "UNVERIFIABLE",
            "summary": "시스템 오류로 검증하지 못했습니다.",
            "detail": "Gemini API 오류",
            "sources": []
        }
    ]

    with patch(
        "rag.run_rag.search_web_evidence"
    ) as mock_web:

        result = supplement_web_evidence(claims, {})

        mock_web.assert_not_called()

        assert result == claims


def test_all_claims_fail_gracefully():

    data = {
        "ad": {},
        "claims": [
            {"id": "c1", "text": "광고 주장 1"},
            {"id": "c2", "text": "광고 주장 2"}
        ]
    }

    with patch(
        "rag.run_rag.verify_claim",
        side_effect=GeminiVerificationError("504 Test Error")
    ), patch(
        "rag.run_rag.search_web_evidence"
    ) as mock_web:

        result = analyze_claims(data)

        assert len(result["claims"]) == 2

        for claim in result["claims"]:
            assert claim["status"] == "UNVERIFIABLE"
            assert "시스템 오류" in claim["summary"]

        mock_web.assert_not_called()