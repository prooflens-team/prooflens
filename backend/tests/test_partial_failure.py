from unittest.mock import patch

import pytest
from google.genai import errors

from rag.run_rag import (
    analyze_claims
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

    def mock_verify(claim_id, claim_text, ad=None, claim=None, include_date_checks=True):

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
        "rag.verifier.search_web_evidence"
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
        "rag.verifier.search_web_evidence"
    ) as mock_web:

        result = analyze_claims(data)

        assert len(result["claims"]) == 2

        for claim in result["claims"]:
            assert claim["status"] == "UNVERIFIABLE"
            assert "시스템 오류" in claim["summary"]

        mock_web.assert_not_called()


def test_invalid_evidence_does_not_abort_other_claims():

    data = {
        "ad": {},
        "claims": [
            {"id": "c1", "text": "정상 광고 주장"},
            {"id": "c2", "text": "근거 ID 오류 주장"}
        ]
    }

    def mock_verify(claim_id, claim_text, ad=None, claim=None, include_date_checks=True):

        if claim_id == "c2":
            raise RuntimeError("AI가 존재하지 않는 근거자료 ID를 반환했습니다.")

        return {
            "id": claim_id,
            "text": claim_text,
            "status": "INSUFFICIENT",
            "summary": "근거 부족",
            "detail": "관련 근거가 부족합니다.",
            "sources": []
        }

    with patch("rag.run_rag.verify_claim", side_effect=mock_verify):
        result = analyze_claims(data)

    assert result["claims"][0]["status"] == "INSUFFICIENT"
    assert result["claims"][1]["status"] == "UNVERIFIABLE"
    assert "시스템 오류" in result["claims"][1]["summary"]


def test_quota_error_stops_remaining_claims():

    data = {
        "ad": {},
        "claims": [
            {"id": "c1", "text": "한도 초과 주장"},
            {"id": "c2", "text": "다음 주장"}
        ]
    }

    def mock_verify(claim_id, claim_text, ad=None, claim=None, include_date_checks=True):
        raise errors.APIError(429, {"error": {"message": "quota"}}, None)

    with patch("rag.run_rag.verify_claim", side_effect=mock_verify):
        with pytest.raises(RuntimeError, match="한도"):
            analyze_claims(data)