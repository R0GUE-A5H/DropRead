"""Offline regression cases for DropRead. Run from the checkout with pytest.
Four negative cases reproduce false positives on the answer-quality release.
The four paired controls guard against solving the problem by rejecting everything.
These are development examples. Keep them outside the frozen evaluation set.
"""

import pytest

from src.ai_newsletter.orchestration.evidence import answers, supported


@pytest.mark.parametrize(
    "question, sentence, expected",
    [
        pytest.param(
            "How much funding did Harbor bridge receive?",
            "Harbor bridge received funding for repairs in 2026.",
            False,
            id="year-does-not-give-grant-amount",
        ),
        pytest.param(
            "How much funding did Harbor bridge receive?",
            "Harbor bridge received funding of 18 million pounds in 2026.",
            True,
            id="amount-and-year",
        ),
        pytest.param(
            "When was Harbor bridge approved?",
            "Harbor bridge was approved by a vote of 18 to 4.",
            False,
            id="vote-count-is-not-a-date",
        ),
        pytest.param(
            "When was Harbor bridge approved?",
            "Harbor bridge was approved on Monday by a vote of 18 to 4.",
            True,
            id="weekday-and-vote-count",
        ),
        pytest.param(
            "Why was Harbor bridge delayed?",
            "Harbor bridge was delayed after Monday’s meeting for reasons that remain unclear.",
            False,
            id="sequence-without-cause",
        ),
        pytest.param(
            "Why was Harbor bridge delayed?",
            "Harbor bridge was delayed because the supplier missed a deadline.",
            True,
            id="explicit-cause",
        ),
    ],
)
def test_requested_detail(question, sentence, expected):
    assert answers(question, sentence) is expected


@pytest.mark.parametrize(
    "claim, expected",
    [
        pytest.param("Alpha acquired Beta.", False, id="buyer-and-seller-reversed"),
        pytest.param("Beta acquired Alpha.", True, id="correct-buyer-and-seller"),
    ],
)
def test_acquisition_direction(claim, expected):
    assert supported(f"{claim} [S01]", {"S01": "Beta acquired Alpha."}) is expected
