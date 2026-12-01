# One image, five roles: api, opc-sim, opc-agent, erp-sync, mock-erp.
# The compose file picks the role via the container command.
FROM python:3.13-slim

# uv installs from `uv.lock`, so the image carries the versions CI tested and
# not whatever the index serves on build day. The same uv as CI's lock check
# (`ci.yml`, `uv lock --check`), pinned by digest as well as by tag.
COPY --from=ghcr.io/astral-sh/uv:0.12.7@sha256:95f2aa1fe59274951cfe9b0cbc7972e879ff1004bc8945d130a32eb0dbd85945 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE NOTICE ./
COPY src ./src
COPY config ./config

# THE TWO PLANT PACKS, BECAUSE `pip install .` BELOW CANNOT BUILD A WHEEL
# WITHOUT THEM.
#
# `pyproject.toml` force-includes ten paths under `labs/multiplant/` so that the
# wheel carries the bottling and machining packs (#163, 2026-10-12), and
# hatchling copies whatever is on disk at build time. With those paths outside
# the image's build context the install stopped dead:
#
#   FileNotFoundError: Forced include not found:
#   /app/labs/multiplant/bottling/floor.json
#
# which is the red `image` job in the release rehearsal of 2026-10-12 12:30
# (run 38278749824) - the first run to build this file since #163, because
# until the `image` job was added to `ci.yml` nothing but a tag or a dispatch
# ever built the image.
#
# The same ten paths, written out, and not `COPY labs ./labs`: `labs/multiplant/
# */out/` is generated replay - 9.7 MB for bottling alone, generated from the
# seed in `line.json` on first start - and has no business in an image. The
# repository's `.dockerignore` keeps it out of the context as well.
#
# These lines and that table are two lists of the same ten paths, which is two
# lists that can drift. `tests/test_the_docker_image_carries_the_packs.py` reads
# both and fails the day a forced path is not copied here - from the checkout,
# in a second, with no Docker.
COPY labs/multiplant/bottling/plant.toml \
     labs/multiplant/bottling/line.json \
     labs/multiplant/bottling/floor.json \
     labs/multiplant/bottling/tag_map.json \
     ./labs/multiplant/bottling/
COPY labs/multiplant/bottling/masterdata ./labs/multiplant/bottling/masterdata
COPY labs/multiplant/machining/plant.toml \
     labs/multiplant/machining/line.json \
     labs/multiplant/machining/floor.json \
     labs/multiplant/machining/tag_map.json \
     ./labs/multiplant/machining/
COPY labs/multiplant/machining/masterdata ./labs/multiplant/machining/masterdata
# The cutlery plant, since it ships in the wheel (2026-11-12): the pack's own
# five paths, not the lab's scripts beside them.
COPY labs/cutlery/plant.toml \
     labs/cutlery/line.json \
     labs/cutlery/floor.json \
     labs/cutlery/tag_map.json \
     labs/cutlery/line_layout.json \
     ./labs/cutlery/
COPY labs/cutlery/masterdata ./labs/cutlery/masterdata
# The 3D line view's machine models (2026-11-14), named by line_layout.json.
COPY labs/cutlery/models ./labs/cutlery/models

# THE ASSISTANT FOLDERS, FOR THE SAME REASON. `pyproject.toml` force-includes
# every file under `skills/` so that `fsmes skills unpack` works inside the
# image with no checkout and no internet. Forty-eight paths, and one COPY of
# each directory rather than forty-eight lines: unlike `labs/`, nothing
# generated is ever written into these folders, and the one thing that appears
# in them on a developer machine - `scripts/__pycache__/` from running the
# profiler in place - is already excluded by `.dockerignore`, so the whole
# directory is the honest copy. A page added to a skill then needs no change
# here.
COPY skills/assistant ./skills/assistant
COPY skills/plant-from-your-mes ./skills/plant-from-your-mes

# From the lock, and refused if the lock no longer describes pyproject.toml
# (`--frozen` reads it without re-resolving; CI's `uv lock --check` keeps the
# two in step). `--no-editable` installs the package itself as a wheel into the
# environment, as `pip install .` did, so nothing at run time reads `src/`.
# Without the dev, docs and assistant extras: an image is a plant's MES.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
RUN uv sync --frozen --no-dev --no-editable --no-cache --extra postgres
ENV PATH="/app/.venv/bin:$PATH"

# An ordinary user, not root. The code and the environment stay root-owned
# and read-only to it; what it may write is the working directory itself
# (the SQLite file, `logs/`, the ERP exchange folders a plant points at it)
# and `/plant`, where `docker-compose.redundant.yml` mounts its volume - made
# here and owned by this user so a fresh named volume starts owned by it too.
# A fixed uid, so a host directory bound in can be given to it by number.
RUN groupadd --system --gid 10001 fsmes \
 && useradd --system --uid 10001 --gid fsmes --home-dir /home/fsmes --create-home \
            --shell /usr/sbin/nologin fsmes \
 && mkdir -p /plant /app/logs \
 && chown fsmes:fsmes /app /app/logs /plant
USER 10001:10001

EXPOSE 8000
CMD ["fsmes", "run-api", "--host", "0.0.0.0"]
