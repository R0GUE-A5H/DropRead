import argparse
import os
import subprocess
import sys

parser = argparse.ArgumentParser(
    description="Offline checks. Run dev setup to sync first."
)
parser.add_argument(
    "command",
    choices=[
        "providers",
        "monitoring",
        "monitoring-stop",
        "monitoring-status",
        "traces",
        "dashboard",
        "redis",
        "redis-stop",
        "review",
        "redis-test",
        "benchmark",
        "compare-pool",
        "app-bench",
        "answers",
        "retrieval",
        "rank-study",
        "calibrate",
        "release-drill",
        "coverage",
        "coverage-all",
        "verify",
        "keys",
        "original",
        "original-stop",
        "browser",
        "eval",
        "models",
        "bench",
        "setup",
        "up",
        "down",
        "demo",
        "restart",
        "logs",
        "integration",
        "test",
        "doctor",
        "check",
    ],
)
args = parser.parse_args()
env = {
    k: v
    for k, v in os.environ.items()
    if k.upper()
    in {
        "SYSTEMROOT",
        "PROCESSOR_ARCHITECTURE",
        "PROCESSOR_IDENTIFIER",
        "NUMBER_OF_PROCESSORS",
        "PATHEXT",
        "HOMEDRIVE",
        "HOMEPATH",
        "USERNAME",
        "PATH",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "COMSPEC",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMDATA",
        "WINDIR",
        "SYSTEMDRIVE",
    }
}
for key in "POSTGRES_USER POSTGRES_PASSWORD GROQ_API_KEY SERPER_API_KEY RESEND_API_KEY NEWSAPI_KEY LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET SECRET_KEY".split():
    env[key] = "fixture"
env.update(
    APP_ENV="offline",
    POSTGRES_HOST="127.0.0.1",
    POSTGRES_PORT="1",
    POSTGRES_DB="dropread_test",
    LANGFUSE_TRACING_ENABLED="false",
    LANGFUSE_BASE_URL="http://127.0.0.1:1",
    HF_HUB_OFFLINE="1",
    HF_HUB_DISABLE_TELEMETRY="1",
    TRANSFORMERS_OFFLINE="1",
    PYTHONDONTWRITEBYTECODE="1",
)
python = sys.executable
if args.command == "release-drill":
    from release_drill import drill

    drill(env)
    raise SystemExit(0)
if args.command == "calibrate":
    raise SystemExit(subprocess.call([python, "calibrate.py"], env=env))
if args.command == "rank-study":
    raise SystemExit(subprocess.call([python, "rank_study.py"], env=env))
if args.command == "retrieval":
    raise SystemExit(subprocess.call([python, "evaluation.py"], env=env))
if args.command == "compare-pool":
    raise SystemExit(subprocess.call([python, "compare_pool.py"], env=env))
if args.command == "coverage-all":
    from coverage_local import measure

    measure(env)
    raise SystemExit(0)
if args.command == "coverage":
    env["COVERAGE_FILE"] = os.path.join(sys.prefix, ".coverage")
    for flags in (
        ["run", "--branch", "--source=src.ai_newsletter,briefing", "offline_tests.py"],
        ["json", "-o", os.path.join(sys.prefix, "coverage.json")],
    ):
        subprocess.run([python, "-m", "coverage", *flags], env=env, check=True)
    import json
    from pathlib import Path

    report = json.loads((Path(sys.prefix) / "coverage.json").read_text())
    summary = {
        "totals": report["totals"],
        "files": {
            key.replace(chr(92), "/"): value["summary"]
            for key, value in report["files"].items()
        },
    }
    (Path("docs") / "coverage-summary.json").write_text(json.dumps(summary, indent=2))
    print(report["totals"])
    raise SystemExit(0)
if args.command == "review":
    raise SystemExit(subprocess.call([python, "review.py", "--large"], env=env))
if args.command.startswith("monitoring") or args.command in ("traces", "dashboard"):
    from desktop import configure, root

    docker = configure(env)[0]
    stack = [
        docker,
        "--context",
        "desktop-linux",
        "compose",
        "--env-file",
        "NUL",
        "-p",
        "dropread-metrics",
        "-f",
        "compose.monitor.yaml",
    ]
    marker = root / "monitor.enabled"
    if args.command == "monitoring-stop":
        marker.unlink(missing_ok=True)
        subprocess.run([*stack, "stop"], check=True, env=env)
    elif args.command == "monitoring-status":
        subprocess.run([*stack, "ps"], check=True, env=env)
    else:
        subprocess.run([*stack, "up", "-d"], check=True, env=env)
        marker.touch()
        print("http://127.0.0.1:13000/d/dropread/local  http://127.0.0.1:16686")
        if args.command in ("traces", "dashboard"):
            os.startfile(
                "http://127.0.0.1:16686"
                if args.command == "traces"
                else "http://127.0.0.1:13000/d/dropread/local"
            )
    raise SystemExit(0)
if args.command == "benchmark":
    args.command = "bench"
if args.command == "verify":
    for step in ("check", "integration", "redis-test", "up", "browser"):
        subprocess.run([python, "dev.py", step], check=True)
    raise SystemExit(0)
if args.command in ("redis", "redis-test", "redis-stop"):
    from desktop import configure

    compose = configure(env)
    if args.command == "redis-stop":
        subprocess.run([*compose, "stop", "redis"], env=env, check=True)
        raise SystemExit(0)
    subprocess.run([*compose, "up", "-d", "--wait", "redis"], env=env, check=True)
    if args.command == "redis-test":
        subprocess.run([python, "redis_check.py"], env=env, check=True)
    raise SystemExit(0)
if args.command in ("providers", "keys", "original", "original-stop"):
    from provider_local import command

    command(args.command, env)
    raise SystemExit(0)
if args.command in ("down", "restart"):
    from desktop import running
    from provider_local import stop

    reopen = running("original")

    stop()
if args.command == "browser":
    raise SystemExit(subprocess.call([python, "browser_check.py"], env=env))
if args.command in ("bench", "eval", "models"):
    raise SystemExit(subprocess.call([python, "measurement.py", args.command], env=env))
if args.command in ("setup", "up", "demo", "down", "restart", "logs"):
    from desktop import manage

    original_env = env.copy()
    manage(args.command, env)
    if args.command == "restart" and reopen:
        from provider_local import launch

        launch(original_env)
    raise SystemExit(0)
if args.command in ("integration", "app-bench", "answers"):
    from local_db import integration

    integration(env, benchmark=args.command if args.command != "integration" else None)
    raise SystemExit(0)
if args.command == "doctor":
    from desktop import manage

    manage("doctor", env)
commands = []
if args.command != "test":
    commands.extend(
        [
            [python, "-V"],
            ["uv", "pip", "check", "--python", python, "--no-cache"],
            [python, "-m", "alembic", "heads"],
        ]
    )
if args.command == "check":
    commands.extend(
        [
            [python, "-m", "ruff", *flags, "--no-cache"]
            for flags in [["check"], ["format", "--check"]]
        ]
    )
if args.command != "doctor":
    commands.append([python, "offline_tests.py"])
raise SystemExit(max(int(subprocess.run(c, env=env).returncode != 0) for c in commands))
