"""scripts/migrate.sh, which the deploy runs before the new code goes live: against a real PostgreSQL,
with a stand-in for the `aws` command, so nothing reaches AWS or the live database."""

import os
import re
import subprocess
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config

REPO_DIR = Path(__file__).parent.parent.parent


@pytest.fixture
def migrate(tmp_path, empty_database):
    """Runs the script; SSM holds `stored` (None: the parameter is missing)"""

    def run(stored: str | None = empty_database, **environment: str) -> subprocess.CompletedProcess[str]:
        (tmp_path / "address").write_text(stored or "")
        fake_aws = tmp_path / "aws"
        answer = f'cat "{tmp_path}/address"' if stored else "echo ParameterNotFound >&2; exit 254"
        fake_aws.write_text(f'#!/bin/bash\necho "$@" > "{tmp_path}/asked"\n{answer}\n')
        fake_aws.chmod(0o755)
        inherited = {
            name: value for name, value in os.environ.items() if name not in ("DATABASE_URL", "GITHUB_ACTIONS")
        }
        return subprocess.run(  # noqa: S603 (our own script, nothing from outside)
            [str(REPO_DIR / "scripts/migrate.sh"), "dev"],
            env=inherited | {"PATH": f"{tmp_path}:{os.environ['PATH']}"} | environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    run.asked = tmp_path / "asked"  # type: ignore[attr-defined]
    return run


def test_brings_an_older_database_up_to_date(migrate, empty_database, monkeypatch):
    assert migrate().returncode == 0  # from empty to the newest version
    newest = version(empty_database)
    monkeypatch.setenv("DATABASE_URL", empty_database)
    command.downgrade(Config(toml_file=REPO_DIR / "backend/pyproject.toml"), "-1")
    assert version(empty_database) != newest

    result = migrate()

    assert result.returncode == 0, result.stderr
    assert "/twin/dev/database_url" in migrate.asked.read_text()
    assert version(empty_database) == newest


def version(address):
    with psycopg.connect(address) as connection:
        return connection.execute("SELECT version_num FROM alembic_version").fetchone()


def test_running_it_again_changes_nothing(migrate):
    assert migrate().returncode == 0
    assert "(head)" in migrate().stdout


def test_uses_the_direct_address(migrate):
    """Neon's pooled address has `-pooler` in its name; migrations need the one without it"""
    result = migrate("postgresql://twin:hidden-password@ep-test-pooler.invalid:5432/twin")

    assert result.returncode != 0
    assert "ep-test.invalid" in result.stderr
    assert "hidden-password" not in result.stdout + result.stderr


def test_a_missing_address_stops_the_deploy(migrate):
    """Without the check, Alembic would fall back to the local database and the deploy would go on"""
    result = migrate(None)

    assert result.returncode != 0
    assert "/twin/dev/database_url" in result.stderr


def test_a_failure_on_github_shows_no_details(migrate, empty_database):
    """The logs of a public repository are public, and PostgreSQL's error can quote a visitor's chat"""
    assert migrate().returncode == 0
    with psycopg.connect(empty_database) as connection:
        connection.execute("UPDATE alembic_version SET version_num = '0002'")  # `sessions` exists already: 0003 fails

    on_github, on_the_laptop = migrate(GITHUB_ACTIONS="true"), migrate()

    assert on_github.returncode != 0 and on_the_laptop.returncode != 0
    assert "already exists" in on_the_laptop.stdout + on_the_laptop.stderr
    assert "already exists" not in on_github.stdout + on_github.stderr


def test_the_deploy_migrates_before_the_new_code_goes_live():
    script = (REPO_DIR / "scripts/deploy.sh").read_text()
    steps = [
        re.search(p, script, re.MULTILINE) for p in (r"^IMAGE_URI=", r"^\./scripts/migrate\.sh ", r"^terraform apply ")
    ]

    assert all(steps), "a step is missing: update the patterns in this test"
    positions = [step.start() for step in steps if step]
    assert positions == sorted(positions)
