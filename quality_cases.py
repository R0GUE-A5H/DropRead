"""Standalone development examples. No frozen topics, relevance labels or model output."""

PROJECTS = [
    ("Harbor bridge", "Steel decking", "foundation cracks"),
    ("Valley clinic", "Scanning equipment", "shipping disruption"),
    ("Atlas bakery", "New ovens", "permit checks"),
    ("Beacon theatre", "Stage lighting", "electrical faults"),
    ("Maple reservoir", "Intake pipes", "heavy rain"),
    ("Delta ferry", "Safety equipment", "fog"),
    ("Orchid shelter", "Heated kennels", "a staffing shortage"),
    ("Pioneer courthouse", "Courtroom seating", "a contract dispute"),
    ("Birch pottery", "Clay kilns", "power cuts"),
    ("Lake stadium", "Floodlights", "drainage issues"),
    ("Central observatory", "Optical lenses", "supplier shortages"),
    ("Ridge trail", "Footpaths", "erosion"),
]


def development():
    docs = {}
    labels = {}
    for i, (subject, item, reason) in enumerate(PROJECTS):
        pairs = [
            (
                f"How much funding did {subject} receive?",
                "Grant award",
                f"{subject} received a grant of {12 + i} million pounds for {item.lower()}.",
            ),
            (
                f"Why was {subject} delayed?",
                "Revised opening",
                f"The opening of {subject} was postponed because of {reason}.",
            ),
            (
                f"{subject} repairs",
                "Engineering update",
                f"Engineers repaired the entrance at {subject} and replaced worn hinges.",
            ),
            (
                f"{subject} ticket prices",
                "Visitor report",
                f"The manager of {subject} recorded a steady rise in visitors.",
            ),
        ]
        for j, (query, title, text) in enumerate(pairs):
            key = f"dev-{i}-{j}"
            docs[key] = (subject + " " + title, text)
            labels[query] = [key] if j != 3 else []
    return docs, labels


# Independently written paraphrases with same-entity distractors.
PARAPHRASES = [
    (
        "Who acquired Meadow Press?",
        "Aster Media bought Meadow Press from its founders.",
        "Meadow Press released a collection of travel journals.",
    ),
    (
        "Cedar park accessibility",
        "Cedar park added wheelchair ramps at both entrances.",
        "Cedar park added an outdoor stage for summer concerts.",
    ),
    (
        "Granite tunnel closure",
        "Granite tunnel will shut to traffic during overnight inspections.",
        "Granite tunnel traffic increased during the holidays.",
    ),
    (
        "North marina expansion",
        "North marina will double its capacity by adding two docks.",
        "North marina is preparing for a winter storm.",
    ),
    (
        "Aurora ferry cancellations",
        "Aurora ferry sailings were suspended due to high winds.",
        "Aurora ferry crews practiced a rescue drill.",
    ),
    (
        "Boulder lodge hiring",
        "Boulder lodge seeks fifteen new employees for the winter season.",
        "Boulder lodge served breakfast to fifteen visitors.",
    ),
    (
        "Pine hospital security",
        "Pine hospital introduced entry badges to prevent unauthorized access.",
        "Pine hospital added beds to the emergency department.",
    ),
    (
        "Opal winery exports",
        "Opal winery shipped its first bottles to customers overseas.",
        "Opal winery introduced a new tasting menu.",
    ),
    (
        "River district conservation",
        "River district protected local wetlands from construction.",
        "River district voted to replace traffic lights.",
    ),
    (
        "Atlas bakery ownership",
        "Atlas bakery was purchased by the staff cooperative.",
        "Atlas bakery tested new recipes for bread.",
    ),
    (
        "Eagle college scholarships",
        "Eagle college offered tuition grants to first generation students.",
        "Eagle college announced its spring graduation schedule.",
    ),
    (
        "Crystal hall capacity",
        "Crystal hall can accommodate up to eight hundred guests.",
        "Crystal hall has a new director of operations.",
    ),
]
