"""Exercise migrations only on a new, ephemeral loopback cluster."""

import secrets
import shutil
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg2

from coverage_local import command


def use_container():
    return not all(
        shutil.which(tool)
        for tool in ("initdb", "pg_ctl", "pg_dump", "createdb", "pg_restore")
    )


def integration(env, benchmark=False):
    host, port, user = "127.0.0.1", "55432", "dropread_test"
    password = secrets.token_hex(24)
    env.update(
        DROPREAD_LOCAL="fixtures",
        POSTGRES_HOST=host,
        POSTGRES_PORT=port,
        POSTGRES_USER=user,
        POSTGRES_DB=user,
        POSTGRES_PASSWORD=password,
        PGSSLMODE="disable",
    )

    def run(*args):
        subprocess.run(args, env=env, check=True)

    with TemporaryDirectory(prefix="dropread-", dir=Path(sys.prefix).parent) as tmp:
        data = Path(tmp) / "pg"
        container = None
        docker = ["docker", "--context", "desktop-linux"]
        if use_container():
            container = subprocess.check_output(
                [
                    *docker,
                    "run",
                    "--rm",
                    "-d",
                    "-p",
                    f"{host}:{port}:5432",
                    "-e",
                    "POSTGRES_USER",
                    "-e",
                    "POSTGRES_DB",
                    "-e",
                    "POSTGRES_PASSWORD",
                    "pgvector/pgvector:pg18",
                ],
                env=env,
                text=True,
            ).strip()
        else:
            pw = Path(tmp) / "pw"
            pw.write_text(password)
            run(
                "initdb",
                "-D",
                data,
                "-U",
                user,
                "--auth=scram-sha-256",
                f"--pwfile={pw}",
                "-E",
                "UTF8",
                "--locale=C",
            )
            pw.unlink()
            run(
                "pg_ctl",
                "-D",
                data,
                "-l",
                Path(tmp) / "postgres.log",
                "-o",
                f"-h {host} -p {port}",
                "-w",
                "start",
            )
        try:
            if container:
                for _ in range(90):
                    try:
                        with closing(
                            psycopg2.connect(
                                host=host,
                                port=port,
                                user=user,
                                password=password,
                                dbname=user,
                                connect_timeout=2,
                            )
                        ):
                            break
                    except psycopg2.OperationalError:
                        time.sleep(0.5)
                else:
                    raise TimeoutError("Disposable PostgreSQL failed to start")
            else:
                conn = psycopg2.connect(
                    host=host,
                    port=port,
                    user=user,
                    password=password,
                    dbname="postgres",
                )
                conn.autocommit = True
                with conn.cursor() as cur:
                    cur.execute("show data_directory")
                    if not data.samefile(cur.fetchone()[0]):
                        raise RuntimeError("Unexpected server")
                    cur.execute("CREATE DATABASE dropread_test")
                conn.close()
            run(sys.executable, "-m", "alembic", "upgrade", "head")
            if benchmark == "answers":
                run(sys.executable, "answer_check.py")
                return
            if benchmark:
                run(sys.executable, "application_bench.py")
                return
            run(sys.executable, "-m", "alembic", "downgrade", "-1")
            with closing(
                psycopg2.connect(
                    host=host, port=port, user=user, password=password, dbname=user
                )
            ) as legacy:
                legacy.autocommit = True
                with legacy.cursor() as cur:
                    cur.execute("""
                        INSERT INTO users(id,email,name) VALUES(gen_random_uuid(),'legacy@example.invalid','Fixture');
                        INSERT INTO digests(id,user_id,title,content,status,delivery_time,delivery_day)
                        SELECT gen_random_uuid(),id,'Legacy','Retained','ready','08:00','Monday' FROM users;
                        INSERT INTO scheduled_mail(digest_id,subscription,slot,state)
                        SELECT id,id,now(),'indeterminate' FROM digests
                    """)
                    run(sys.executable, "-m", "alembic", "upgrade", "head")
                    cur.execute(
                        "SELECT state,attempts,generation_token,lease_until FROM scheduled_mail"
                    )
                    assert cur.fetchall() == [("indeterminate", 0, None, None)]
                    cur.execute("UPDATE scheduled_mail SET state='generating'")
                    refusal = subprocess.run(
                        [sys.executable, "-m", "alembic", "downgrade", "-1"],
                        env=env,
                        capture_output=True,
                    )
                    assert (
                        refusal.returncode
                        and b"Drain generation jobs" in refusal.stderr
                    )
                    cur.execute("UPDATE scheduled_mail SET state='indeterminate'")
                    run(sys.executable, "-m", "alembic", "downgrade", "-1")
                    cur.execute(
                        "SELECT state,content FROM scheduled_mail JOIN digests ON digest_id=id"
                    )
                    assert cur.fetchall() == [("indeterminate", "Retained")]
                    cur.execute(
                        "DELETE FROM users WHERE email='legacy@example.invalid'"
                    )
                    print(
                        "PASS legacy delivery round trip and active downgrade refusal"
                    )
            run(sys.executable, "-m", "alembic", "upgrade", "head")
            run(sys.executable, "-m", "alembic", "check")

            run(*command(env, "integration"), "application_bench.py", "--smoke")
            run(*command(env, "integration"), "db_checks.py")
            run(*command(env, "integration"), "scheduler_check.py")
            env.update(PGHOST=host, PGPORT=port, PGUSER=user, PGPASSWORD=password)

            def utility(tool, *args):
                if container:
                    run(
                        *docker,
                        "exec",
                        "-u",
                        "postgres",
                        container,
                        tool,
                        "-U",
                        user,
                        *args,
                    )
                else:
                    run(tool, *args)

            backup = "/tmp/fixture.dump" if container else Path(tmp) / "fixture.dump"
            utility("pg_dump", "-Fc", "-f", backup, user)
            utility("createdb", "dropread_restore")
            utility("pg_restore", "--exit-on-error", "-d", "dropread_restore", backup)
            with (
                psycopg2.connect(
                    host=host,
                    port=port,
                    user=user,
                    password=password,
                    dbname="dropread_restore",
                ) as restored,
                restored.cursor() as cur,
            ):
                cur.execute(
                    "SELECT count(*) FROM demo.outbox WHERE captured IS NOT NULL"
                )
                assert cur.fetchone() == (1,)
            print("PASS backup and restore")
            for phase in ("stop", "resume"):
                run(*command(env, "integration"), "resume_check.py", phase)
        finally:
            if container:
                run(*docker, "rm", "-f", container)
            else:
                run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
