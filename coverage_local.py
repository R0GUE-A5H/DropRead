"""Measure the same source tree in independent local test processes."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def command(env, suite):
    if not env.get("DROPREAD_COVERAGE"):
        return [sys.executable]
    target = Path(env["DROPREAD_COVERAGE"]) / suite
    return [
        sys.executable,
        "-m",
        "coverage",
        "run",
        "--rcfile",
        str(target / "settings.ini"),
    ]


def measure(env):
    from coverage import Coverage

    from local_db import integration

    with TemporaryDirectory(dir=sys.prefix) as directory:
        root = Path(directory)
        env["DROPREAD_COVERAGE"] = directory
        suites = ["offline", "integration", "children"]
        for suite in suites:
            folder = root / suite
            folder.mkdir()
            (folder / "settings.ini").write_text(
                "[run]\nbranch=True\nparallel=True\nsource=src.ai_newsletter,briefing\npatch=_exit\ndata_file="
                + str(folder / ".coverage")
                + "\n"
            )
        subprocess.run(
            [*command(env, "offline"), "offline_tests.py"], env=env, check=True
        )
        integration(env)
        totals = {}
        for suite in [*suites, "combined"]:
            cov = Coverage(
                data_file=str(root / (suite + ".data")),
                branch=True,
                source=["src.ai_newsletter", "briefing"],
                config_file=False,
            )
            files = [
                str(f)
                for k in (suites if suite == "combined" else [suite])
                for f in (root / k).glob(".coverage.*")
            ]
            if not files:
                raise RuntimeError("Missing coverage for " + suite)
            cov.combine(data_paths=files, strict=True, keep=True)
            out = root / "report.json"
            cov.json_report(outfile=str(out))
            report = json.loads(out.read_text())
            totals[suite] = dict(processes=len(files), **report["totals"])
            if suite == "offline":
                summary = {
                    "totals": report["totals"],
                    "files": {
                        Path(k).as_posix(): v["summary"]
                        for k, v in report["files"].items()
                    },
                }
                Path("docs/rc-coverage-summary.json").write_text(
                    json.dumps(summary, indent=2)
                )
        Path("docs/rc-coverage-suites.json").write_text(json.dumps(totals, indent=2))
        print(totals["combined"])
