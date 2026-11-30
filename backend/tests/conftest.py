import os
import pytest
os.environ.setdefault('GEMINI_API_KEY', 'test-not-used')

@pytest.fixture(autouse=True)
def disable_live_tavily(monkeypatch):
    from rag import web_search
    monkeypatch.setattr(web_search, 'API_KEY', None)
