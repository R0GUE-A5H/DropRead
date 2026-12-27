"""Exercise a transient three-question UI fixture without creating reviewer labels."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from review import reader_html, review_packet, score_v2


def check():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("http**://**/*", lambda route: route.abort())
        root = Path(tmp)
        full = root / "full.html"
        full.write_text(reader_html(review_packet()), encoding="utf8")
        page.goto(full.as_uri())
        expect(page.locator("#jump option")).to_have_count(125)
        expect(page.locator(".doc")).to_have_count(200)
        expect(page.locator("#export")).to_be_disabled()
        expect(page.locator("#claims")).to_be_empty()
        expect(page.locator("#range")).to_have_text("1–10")
        page.select_option("#size", "25")
        page.select_option("#jump", "28")
        expect(page.locator("#range")).to_have_text("26–50")
        demo = dict(
            version="test",
            corpus={"A": ["Fiction", "A sample sentence."]},
            answers={
                "Example": dict(
                    outcome="summary",
                    items=[
                        dict(type="claim", text="A different statement.", source="A")
                    ],
                ),
                "Absent": dict(outcome="abstain", items=[]),
                "Quoted": dict(
                    outcome="excerpt",
                    items=[dict(type="quote", text="A sample", source="A")],
                ),
            },
        )
        file = root / "test.html"
        file.write_text(reader_html(demo), encoding="utf8")
        page.goto(file.as_uri())
        page.locator(".doc input").check()
        page.locator("#enough select").select_option("yes")
        page.click("#reveal")
        expect(page.locator("#claims")).to_contain_text("A different statement.")
        expect(page.locator("#claims")).to_contain_text("A sample sentence.")
        for select, value in zip(
            page.locator("#claims select").all(), ["no", "no", "na"], strict=True
        ):
            select.select_option(value)
        page.click("#next")
        page.reload()
        expect(page.locator("#topic")).to_have_text("Absent")
        expect(page.locator("#status")).to_contain_text("1 of 3")
        page.check("#none")
        page.locator("#enough select").select_option("no")
        page.click("#reveal")
        page.locator("#claims select").select_option("yes")
        page.click("#next")
        page.locator(".doc input").check()
        page.locator("#enough select").select_option("yes")
        page.click("#reveal")
        expect(page.locator("#claims")).to_contain_text("no generated claim")
        for select, value in zip(
            page.locator("#claims select").all(), ["yes", "yes", "na"], strict=True
        ):
            select.select_option(value)
        page.click("summary")
        with page.expect_download() as download:
            page.click("#backup")
        backup = root / "backup.json"
        download.value.save_as(backup)
        page.check("#none")
        expect(page.locator("#export")).to_be_disabled()
        page.set_input_files("#restore", backup)
        with page.expect_download() as download:
            page.click("#export")
        with download.value.path().open(encoding="utf8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        scores = score_v2(
            rows,
            demo,
            {
                k: {
                    "Quoted": {"ids": ["A"], "ms": 2},
                    "Example": {"ids": ["A"], "ms": 1},
                    "Absent": {"ids": [], "ms": 1},
                }
                for k in ("bm25", "dense", "hybrid", "cross", "desktop")
            },
        )
        assert (
            len(scores["retrieval"]) == 5 and scores["judgments"]["support"]["no"] == 1
        )
        assert scores["judgments"]["fidelity"]["yes"] == 1
        assert not errors, errors
        browser.close()
        print("PASS blind collection, storage, backup, restore, CSV and scoring")


if __name__ == "__main__":
    check()
