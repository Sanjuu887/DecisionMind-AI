import shutil
import subprocess
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).parents[2]


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("docker") is None, reason="Docker CLI is not installed")
def test_compose_configuration_validates() -> None:
    subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            str(REPOSITORY_ROOT / ".env.example"),
            "config",
            "--quiet",
        ],
        cwd=REPOSITORY_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
