import pytest

from src.ai_newsletter.orchestration.evidence import (
    answers,
    evidence_sentences,
    supported,
)


@pytest.mark.parametrize(
    "question,text,expected",
    [
        (
            "How much did Maple clinic cost?",
            "Maple clinic cost $240,000 in 2025.",
            True,
        ),
        (
            "How much did Maple clinic cost?",
            "Maple clinic cost estimates rose 14% in 2025.",
            False,
        ),
        ("When did Atlas museum open?", "Atlas museum opened in 2024.", True),
        (
            "When did Atlas museum open?",
            "Atlas museum opened with 2024 visitors.",
            False,
        ),
        ("When did Atlas museum open?", "Atlas museum opened on 2024-08-21.", True),
        (
            "How many vans did River depot order?",
            "River depot ordered 14 vans in 2025.",
            True,
        ),
        (
            "How many vans did River depot order?",
            "River depot ordered vans in 2025.",
            False,
        ),
        (
            "What percentage did Delta sales increase?",
            "Delta sales increased 8 percent.",
            True,
        ),
        (
            "What percentage did Delta sales increase?",
            "Delta sales increased by 8 units.",
            False,
        ),
        (
            "Why was Atlas airport closed?",
            "Atlas airport closed following a storm.",
            False,
        ),
        (
            "Why was Atlas airport closed?",
            "Atlas airport closed due to flooding.",
            True,
        ),
        ("When did Atlas museum open?", "Atlas museum may open in 2027.", False),
        ("When did Atlas museum open?", "Atlas museum did not open in 2025.", False),
        ("When did Atlas museum open?", "Atlas museum opened.", False),
    ],
)
def test_requested_type(question, text, expected):
    assert answers(question, text) is expected


@pytest.mark.parametrize(
    "claim,source,expected",
    [
        ("Orion bought Linden.", "Linden was bought by Orion.", True),
        ("Orion acquired Linden.", "Orion was acquired by Linden.", False),
        ("Orion acquired Linden.", "Linden may acquire Orion.", False),
        ("Orion acquired Linden.", "Orion plans to acquire Linden.", False),
        ("Orion acquired Linden.", "Orion did not acquire Linden.", False),
        (
            "Orion acquired Linden.",
            "Linden acquired Orion. Orion acquired Summit.",
            False,
        ),
        ("Pine sold Atlas to Cedar.", "Cedar sold Atlas to Pine.", False),
        ("Pine sold Atlas to Cedar.", "Pine sold Atlas to Cedar.", True),
        ("Pine bought Atlas from Cedar.", "Cedar bought Atlas from Pine.", False),
        ("Pine defeated Cedar.", "Cedar defeated Pine.", False),
        (
            "Metro funding reached 18 million pounds.",
            "Metro funding reached 18 billion pounds.",
            False,
        ),
        (
            "Metro funding reached $18 million.",
            "Metro funding reached €18 million.",
            False,
        ),
        ("Metro funding grew 18%.", "Metro funding grew 18 million dollars.", False),
        ("Metro ordered 18 trucks.", "Metro ordered 18 buses and 12 trucks.", False),
        ("Metro closed because of flooding.", "Metro closed after flooding.", False),
        ("Metro station opened.", "Metro station is expected to open.", False),
        ("Metro station opened.", "Metro station opened yesterday.", True),
    ],
)
def test_factual_support(claim, source, expected):
    assert supported(claim + " [S01]", {"S01": source}) is expected


def test_conflicting_totals_fail_closed():
    pages = {
        "a": {"content": "River depot ordered 15 vans."},
        "b": {"content": "River depot ordered 19 vans."},
    }
    assert not evidence_sentences(pages, list(pages), "River depot ordered vans")
