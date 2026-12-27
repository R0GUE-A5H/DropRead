from pathlib import Path


def test_original_source_navigation():
    for page in ("index", "dashboard"):
        html = Path(f"frontend/{page}.html").read_text(encoding="utf8")
        assert 'href="https://github.com/R0GUE-A5H/DropRead"' in html


def test_source_budget_is_profile_specific(monkeypatch):
    from src.ai_newsletter.core.config import Settings

    for profile, limit in (("production", 12), ("desktop", 30), ("local", 12)):
        monkeypatch.setenv("APP_ENV", profile)
        assert Settings.model_construct().news_page_num == limit
    assert Settings.model_construct(news_page_num=7).news_page_num == 7
