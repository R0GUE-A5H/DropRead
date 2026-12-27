import pytest

from review import packet, score


def test_review_is_blind_and_checks_support_separately():
    rows = packet(["solar", "jazz"])
    assert all(r["relevant"] == r["supported"] == "" for r in rows)
    with pytest.raises(ValueError):
        score(rows, ["solar", "jazz"])
    rows[0].update(relevant="S04", supported="no")
    rows[1].update(relevant="none", supported="na")
    result = score(rows, ["solar", "jazz"])
    assert result["valid_citations"] == 1
    assert result["unsupported_claims"] == 1
    assert result["abstentions"] == 1
    assert result["recall3"] == 1


def test_review_rejects_stale_or_fabricated_labels():
    rows = packet(["solar"])
    rows[0].update(relevant="S99", supported="yes")
    with pytest.raises(ValueError):
        score(rows, ["solar"])
    rows[0].update(relevant="S04", excerpt="changed")
    with pytest.raises(ValueError):
        score(rows, ["solar"])
