"""scripts/destroy.sh, which deletes a whole environment: it has to ask first.

`aws` and `terraform` are stand-ins that only write down how they were called, and the script finds no other ones.
"""

import re
import subprocess
from pathlib import Path

import pytest

REPO_DIR = Path(__file__).parent.parent.parent
ADDRESS = "https://example.invalid"

STATE = """data.aws_caller_identity.current
aws_api_gateway_method.backend["GET /conversations"]
aws_api_gateway_method.backend["GET /health"]
aws_lambda_function.backend"""

FAKE = f"""#!/bin/bash
echo "$(basename "$0") $*" >> "$(dirname "$0")/calls"
echo "$AWS_REGION" >> "$(dirname "$0")/regions"
case "$*" in
    "workspace list") printf '  default\\n* dev\\n  test\\n' ;;
    "state list") echo '{STATE}' ;;
    "output -raw cloudfront_url") printf '{ADDRESS}' ;;
    "sts get-caller-identity"*) echo 000000000000 ;;
esac
"""


class Destroy:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        for name in ("aws", "terraform"):
            (folder / name).write_text(FAKE)
            (folder / name).chmod(0o755)

    def __call__(self, environment: str, typed: str = "", **variables: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 (our own script, nothing from outside)
            [str(REPO_DIR / "scripts/destroy.sh"), environment],
            # Nothing else from this computer: no login, and no folder in which the real commands are
            env={"PATH": f"{self.folder}:/usr/bin:/bin", "HOME": str(self.folder), **variables},
            input=typed,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def deleted(self) -> list[str]:
        calls = self.folder / "calls"
        lines = calls.read_text().splitlines() if calls.exists() else []
        return [line for line in lines if line.startswith(("aws s3 rm", "terraform destroy"))]


@pytest.fixture
def destroy(tmp_path):
    return Destroy(tmp_path)


@pytest.mark.parametrize("typed", ["", "\n", "yes\n", "y\n", "test\n", "DEV\n"])
def test_without_the_exact_name_nothing_is_deleted(destroy, typed):
    result = destroy("dev", typed)

    assert result.returncode != 0
    assert "Nothing was deleted" in result.stdout
    assert destroy.deleted() == []


def test_with_the_name_it_deletes(destroy):
    result = destroy("dev", "dev\n")

    assert result.returncode == 0, result.stderr
    first, second = destroy.deleted()
    assert first.startswith("aws s3 rm s3://twin-dev-frontend-")
    assert second.startswith("terraform destroy") and "environment=dev" in second


def test_it_shows_first_what_would_be_gone(destroy):
    shown = destroy("dev", "no\n").stdout

    assert "1 aws_lambda_function\n" in shown
    assert "2 aws_api_gateway_method\n" in shown  # counted: the live environment has more than 50 entries
    assert "data" not in re.findall(r"^ +\d+ (\w+)", shown, re.MULTILINE)  # only read, never deleted
    assert ADDRESS in shown


def test_on_github_the_workflow_has_asked_already(destroy):
    assert destroy("dev", GITHUB_ACTIONS="true", CONFIRM="test").returncode != 0
    assert destroy("dev", GITHUB_ACTIONS="true").returncode != 0
    assert destroy.deleted() == []

    assert destroy("dev", GITHUB_ACTIONS="true", CONFIRM="dev").returncode == 0
    assert len(destroy.deleted()) == 2
    workflow = (REPO_DIR / ".github/workflows/destroy.yml").read_text()
    assert "CONFIRM: ${{ inputs.confirm }}" in workflow


def test_a_forgotten_variable_does_not_answer_for_you(destroy):
    assert destroy("dev", CONFIRM="dev").returncode != 0
    assert destroy.deleted() == []


def test_an_unknown_environment_is_refused_at_once(destroy):
    assert destroy("live", "live\n").returncode != 0
    assert not (destroy.folder / "calls").exists()


@pytest.mark.parametrize(
    ("variables", "region"), [({}, "eu-north-1"), ({"DEFAULT_AWS_REGION": "eu-west-1"}, "eu-west-1")]
)
def test_terraform_and_aws_are_told_the_region(destroy, variables, region):
    destroy("dev", "dev\n", **variables)

    # Otherwise they take the one from the computer's own settings. The first call only asks for the account's number
    assert set((destroy.folder / "regions").read_text().splitlines()[1:]) == {region}
