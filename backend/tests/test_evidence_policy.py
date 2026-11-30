from rag.evidence_policy import assess_evidence, merge_evidence

D = dict(id='E1', url='https://example.org/a', content='test', sourceType='research', similarity=.85, productMatch=True)
AD = {'productName':'제품'}

def test_empty_and_manufacturer():
    assert not assess_evidence([], AD, '효능')[0]
    assert not assess_evidence([dict(D, sourceType='manufacturer')], AD, '효능')[0]

def test_direct_independent_sources():
    second = dict(D, id='E2', url='https://example.org/b')
    assert assess_evidence([D, second], AD, '효능')[0]
    assert not assess_evidence([D, dict(second, productMatch=False)], AD, '효능')[0]
    assert not assess_evidence([D, dict(second, claimSimilarity=.4)], AD, '효능')[0]

def test_merge():
    web = dict(D, url='https://example.org/b')
    result = merge_evidence([D], [dict(web, url=D['url']+'/'), web])
    assert len(result)==2
    assert result[0]['id']=='E1' and result[1]['id'].startswith('WEB_')
    assert result[1]['origin']=='tavily'
