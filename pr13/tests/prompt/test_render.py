from app.prompts import estimate_tokens, load_template, truncate_to_budget


def test_template_has_version_and_params() -> None:
    t = load_template()
    assert "version: v1" in t
    assert "{{user_text}}" in t
    assert "<<<UNTRUSTED_NOTE>>>" in t


def test_truncate() -> None:
    long = "слово " * 5000
    cut = truncate_to_budget(long, 50)
    assert estimate_tokens(cut) <= 55
    assert cut.endswith("…")
