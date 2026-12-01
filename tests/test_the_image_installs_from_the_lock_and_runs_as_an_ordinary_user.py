"""The container image installs the locked versions and does not run as root.

A string check on `docker/Dockerfile`, from a checkout, in a second. The
`image` job in `ci.yml` builds and runs the image on every pull request and
asks it for its uid; this test is the cheap half that names what is wrong.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
DOCKERFILE = REPO / "docker" / "Dockerfile"


@pytest.fixture(autouse=True)
def only_from_a_checkout():
    if not DOCKERFILE.is_file():
        pytest.skip("installed package: docker/ only exists in a checkout")


def instructions() -> list[str]:
    """The Dockerfile's instructions, continuation lines joined, comments gone."""
    joined, out = "", []
    for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("#"):
            continue
        joined += line.rstrip().removesuffix("\\") + " "
        if not line.rstrip().endswith("\\"):
            if joined.strip():
                out.append(" ".join(joined.split()))
            joined = ""
    return out


def test_the_image_copies_the_lock_file_and_installs_from_it_without_re_resolving():
    steps = instructions()
    assert any(s.startswith("COPY ") and " uv.lock " in s for s in steps)
    installs = [s for s in steps if s.startswith("RUN ") and "uv sync" in s]
    assert installs and "--frozen" in installs[0]
    assert not any(s.startswith("RUN ") and "pip install" in s for s in steps), \
        "a pip install ignores uv.lock"


def test_the_image_ends_as_a_user_that_is_not_root():
    users = [s.split(None, 1)[1] for s in instructions() if s.startswith("USER ")]
    assert users, "no USER: the image runs as root"
    last = users[-1].split(":")[0]
    assert last not in ("root", "0")


def test_the_uv_the_image_installs_with_is_pinned_by_digest():
    pulls = [s for s in instructions() if s.startswith("COPY --from=") and "uv" in s]
    assert pulls and "@sha256:" in pulls[0]
