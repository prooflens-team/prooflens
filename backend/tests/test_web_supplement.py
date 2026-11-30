"""Regression tests for retrieval BEFORE the verdict (no live APIs)."""
import json
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from rag.verifier import verify_claim, GeminiVerificationError
from rag.evidence_policy import assess_evidence, merge_evidence

DB = dict(id='E1', title='제품 연구', publisher='기관', year=2025, url='https://example.org/db', content='시험 결과', sourceType='research', similarity=.85, productMatch=True)
WEB = dict(title='시험성적서', publisher='기관', year=None, url='https://example.org/web', content='웹 시험 결과', sourceType='web')
AD = {'productName':'테스트 제품'}

def test_gate():
    assert not assess_evidence([], AD, '효능')[0]
    assert not assess_evidence([dict(DB, sourceType='manufacturer')], AD, '효능')[0]
    assert not assess_evidence([DB, dict(DB, id='E2', url='https://example.org/2', productMatch=False)], AD, '효능')[0]
    assert assess_evidence([DB, dict(DB, id='E2', url='https://example.org/2')], AD, '효능')[0]

def test_duplicate_url():
    assert len(merge_evidence([DB], [dict(WEB, url=DB['url']+'/')])) == 1

@pytest.mark.parametrize('database', [[], [DB]])
def test_web_before_verdict(database):
    calls=[]
    def search(*args):
        calls.append('db'); return database
    def web(*args):
        calls.append('web'); return {'evidence':[WEB]}
    def generate(data):
        calls.append('gemini')
        doc=next(d for d in data['evidence'] if d['origin']=='tavily')
        assert doc['content']==WEB['content']
        return SimpleNamespace(text=json.dumps(dict(status='SUPPORTED', summary='시험 확인', detail='시험 확인', evidenceIds=[doc['id']])))
    with patch('rag.verifier.search_contextual_evidence', side_effect=search), patch('rag.verifier.search_web_evidence', side_effect=web), patch('rag.verifier.generate_with_retry', side_effect=generate):
        result=verify_claim('c1','효능',AD)
    assert calls==['db','web','gemini']
    assert result['status']=='SUPPORTED' and result['sources'][0]['url']==WEB['url']

def test_sufficient_skips_web():
    with patch('rag.verifier.search_contextual_evidence', return_value=[DB,dict(DB,id='E2',url='https://example.org/2')]), patch('rag.verifier.search_web_evidence') as web, patch('rag.verifier.generate_with_retry', return_value=SimpleNamespace(text=json.dumps(dict(status='SUPPORTED',summary='ok',detail='ok',evidenceIds=['E1'])))):
        verify_claim('c1','효능',AD)
    web.assert_not_called()

def test_web_failure_falls_back():
    with patch('rag.verifier.search_contextual_evidence',return_value=[DB]), patch('rag.verifier.search_web_evidence',side_effect=TimeoutError), patch('rag.verifier.generate_with_retry',return_value=SimpleNamespace(text=json.dumps(dict(status='INSUFFICIENT',summary='ok',detail='ok',evidenceIds=['E1'])))) as generate:
        assert verify_claim('c1','효능',AD)['status']=='INSUFFICIENT'
    assert generate.call_args.args[0]['evidence'][0]['id']=='E1'

def test_gemini_failure_after_web():
    with patch('rag.verifier.search_contextual_evidence',return_value=[]), patch('rag.verifier.search_web_evidence',return_value={'evidence':[WEB]}) as web, patch('rag.verifier.generate_with_retry',side_effect=GeminiVerificationError('503')):
        with pytest.raises(GeminiVerificationError): verify_claim('c1','효능',AD)
    web.assert_called_once()
