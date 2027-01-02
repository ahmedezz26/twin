"""scripts/deploy.sh: without Langfuse's public key it would switch the live twin's monitoring off, so it has to stop first.

`aws`, `terraform` and `docker` are stand-ins that only write down how they were called. The one for `docker` fails,
so a deploy that is allowed to start ends at its first step, the image.
"""

import subprocess
from pathlib import Path

import pytest

REPO_DIR = Path(__file__).parent.parent.parent

FAKE = """#!/bin/bash
echo "$(basename "$0") $*" >> "$(dirname "$0")/calls"
[ "$(basename "$0")" != docker ]
"""


class Deploy:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        for name in ("aws", "terraform", "docker"):
            (folder / name).write_text(FAKE)
            (folder / name).chmod(0o755)

    def __call__(self, **variables: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 (our own script, nothing from outside)
            [str(REPO_DIR / "scripts/deploy.sh"), "dev"],
            # Nothing else from this computer: no login, and no folder in which the real commands are
            env={"PATH": f"{self.folder}:/usr/bin:/bin", "HOME": str(self.folder), **variables},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def has_started(self) -> bool:
        return (self.folder / "calls").exists()


@pytest.fixture
def deploy(tmp_path):
    return Deploy(tmp_path)


@pytest.mark.parametrize("variables", [{}, {"TF_VAR_langfuse_public_key": ""}, {"WITHOUT_MONITORING": ""}])
def test_without_the_key_it_stops_before_anything_happens(deploy, variables):
    result = deploy(**variables)

    assert result.returncode != 0
    assert "TF_VAR_langfuse_public_key" in result.stderr
    assert "WITHOUT_MONITORING=yes" in result.stderr  # the way for those who really want it
    assert not deploy.has_started()


@pytest.mark.parametrize("variables", [{"TF_VAR_langfuse_public_key": "pk-lf-example"}, {"WITHOUT_MONITORING": "yes"}])
def test_with_the_key_or_a_clear_wish_it_goes_on(deploy, variables):
    result = deploy(**variables)

    assert deploy.has_started()
    assert "WITHOUT_MONITORING=yes" not in result.stderr


def test_the_workflow_hands_both_over():
    workflow = (REPO_DIR / ".github/workflows/deploy.yml").read_text()

    assert "TF_VAR_langfuse_public_key: ${{ secrets.LANGFUSE_PUBLIC_KEY }}" in workflow
    assert "WITHOUT_MONITORING: ${{ vars.WITHOUT_MONITORING }}" in workflow
