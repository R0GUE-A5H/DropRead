import json

import pytest

from review import review_packet, score_v2


@pytest.mark.parametrize("controls", [True, False])
def test_visible_material_only(controls):
    packet = review_packet(controls)
    assert set(packet) == {"answers", "corpus", "version"}
    assert packet["version"].startswith("v2-")
    assert len(packet["answers"]) == (48 if controls else 125)
    for answer in packet["answers"].values():
        assert set(answer) == {"outcome", "items"}
        assert bool(answer["items"]) == (answer["outcome"] != "abstain")
        for item in answer["items"]:
            assert set(item) == {"type", "source", "text"}
            assert item["source"] in packet["corpus"]
            assert item["type"] == ("claim" if controls else "quote")


def test_review_batch_validates_scope_and_separates_fidelity():
    data = dict(
        version="v2-test",
        corpus={"A": ["Title", "Body"]},
        answers={
            "Question": dict(
                outcome="excerpt", items=[dict(type="quote", text="Body", source="A")]
            )
        },
    )
    row = dict(
        version=data["version"],
        query="Question",
        relevant="A",
        sufficient="yes",
        complete="no",
        numeric="na",
        abstention="na",
        support="{}",
        fidelity=json.dumps({"0": "yes"}),
    )
    ranks = {
        k: {"Question": dict(ids=["A"], ms=1), "Other": dict(ids=[], ms=1)}
        for k in ("bm25", "dense", "hybrid", "cross", "desktop")
    }
    result = score_v2([row], data, ranks)
    assert len(result["retrieval"]) == 5
    assert not result["judgments"]["support"]
    assert result["judgments"]["fidelity"]["yes"] == 1
    for change in (
        dict(version="old"),
        dict(support=row["fidelity"]),
        dict(fidelity="{}"),
        dict(complete="na"),
        dict(relevant="X"),
    ):
        with pytest.raises(ValueError):
            score_v2([row | change], data, ranks)
    with pytest.raises(ValueError):
        score_v2([row, row], data, ranks)


def test_agreement_matches_by_question_and_skips_inapplicable_fields():
    from review import agreement

    packet = dict(
        version="v2-test",
        corpus={"A": [], "B": []},
        answers={
            "x": dict(outcome="excerpt", items=[dict(type="quote")]),
            "y": dict(outcome="abstain", items=[]),
        },
    )
    x = dict(
        version="v2-test",
        query="x",
        relevant="A B",
        sufficient="yes",
        complete="no",
        numeric="na",
        abstention="na",
        support="{}",
        fidelity='{"0":"yes"}',
    )
    y = dict(
        x,
        query="y",
        relevant="none",
        sufficient="no",
        complete="na",
        abstention="yes",
        fidelity="{}",
    )
    other = dict(x, relevant="B", fidelity='{"0":"no"}')
    result = agreement([x, y], [y, other], packet)
    assert result["document_set"]["matches"] == 1
    assert result["mean_nonempty_jaccard"] == 0.5
    assert result["fidelity"] == dict(matches=0, compared=1, rate=0)
    assert result["support"]["rate"] is None
    assert result["numeric"]["compared"] == 0
    for bad in (
        [x],
        [x, x],
        [x, dict(y, version="wrong")],
        [y, dict(x, fidelity="{}")],
    ):
        with pytest.raises(ValueError):
            agreement([x, y], bad, packet)
