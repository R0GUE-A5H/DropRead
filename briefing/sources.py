"""Synthetic corpus. All claims are verbatim excerpts."""

import re

CORPUS = {
    "S01": (
        "Python asyncio",
        "The example crawler limits simultaneous downloads with a semaphore.",
    ),
    "S02": (
        "Python testing",
        "The sample suite replaces network clients with deterministic fixtures.",
    ),
    "S03": (
        "PostgreSQL indexes",
        "The demo database uses a cosine index for vector search.",
    ),
    "S04": (
        "Solar energy",
        "The pilot school stores midday solar output in batteries.",
    ),
    "S05": (
        "Space exploration",
        "The simulated rover maps crater walls with stereo cameras.",
    ),
    "S06": ("AI safety", "The test assistant abstains when its source set is empty."),
    "S07": (
        "Climate science",
        "The field team samples coastal temperature each morning.",
    ),
    "S08": (
        "Urban transport",
        "The sample city links two rail stations with a bicycle route.",
    ),
    "S09": (
        "Ocean research",
        "The survey records whale calls using underwater microphones.",
    ),
    "S10": (
        "Robotics",
        "The warehouse prototype stops when a safety sensor is blocked.",
    ),
}


def tokens(text):
    return set(re.findall(r"[a-z0-9]+", text.lower())) - set(
        "the a in with for is on of and to".split()
    )


def rank(topic):
    query = tokens(topic)
    scores = {
        key: len(query & tokens(title + " " + body))
        for key, (title, body) in CORPUS.items()
    }
    return sorted((k for k in scores if scores[k]), key=lambda k: -scores[k])


def qualified(topic):
    query = tokens(topic)
    return [
        key
        for key in rank(topic)
        if len(query & tokens(" ".join(CORPUS[key]))) > len(query) / 2
    ]


def render(topic):
    return (
        "\n\n".join(
            f"[{k}] {CORPUS[k][0]}\n{CORPUS[k][1]}" for k in qualified(topic)[:3]
        )
        or "No supporting sources in this sample. Try Python or solar energy."
    )
