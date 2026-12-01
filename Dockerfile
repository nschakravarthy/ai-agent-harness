# The production image cannot be built unless the tests pass. Stage 3 runs
# them; stage 4 copies a file out of stage 3, which is what forces the build
# to go through it. There is no way to reach the runtime image around it.
#
# Stage 3 runs `ruff check .`, `mypy` and then `pytest tests`. It also installs
# Postgres for the integration tier (`docker build` has no compose network);
# none of that reaches the production image, which is built from stage 2.

# -------- Stage 1: Resolve dependencies with Poetry --------
FROM python:3.12-slim AS builder

ARG APP_ENV=production

ENV APP_ENV=${APP_ENV} \
    PYTHONFAULTHANDLER=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=random \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=on \
    PIP_DEFAULT_TIMEOUT=100

WORKDIR /tmp

# Install Poetry (specify version if desired, e.g., pip install poetry==1.8.2)
RUN pip install --no-cache-dir poetry==2.3.2 poetry-plugin-export

# Copy dependency files
COPY pyproject.toml ./
COPY poetry.lock ./

# Export dependencies to requirements.txt (no hashes for pip compatibility).
# Two sets: runtime only, and runtime plus the dev group that holds pytest.
# Keeping them apart is what keeps pytest out of the production image.
RUN poetry export -f requirements.txt --output requirements.txt --without-hashes \
 && poetry export -f requirements.txt --output requirements-dev.txt --without-hashes --with dev

# -------- Stage 2: Runtime dependencies, shared by test and production --------
FROM python:3.12-slim AS base

ENV DB_SERVER=postgres-db \
    DB_PORT=5432 \
    DB_NAME=testdb \
    DB_USER=testadmin \
    DB_PASSWORD=test1234

WORKDIR /code

# Copy requirements.txt from builder and install dependencies
COPY --from=builder /tmp/requirements.txt ./
RUN pip install --no-cache-dir --upgrade -r requirements.txt

# -------- Stage 3: Run the tests --------
FROM base AS test

# Dev dependencies go in before the source, so editing code does not
# reinstall pytest on every build.
COPY --from=builder /tmp/requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

# Same major version as the postgres-db service in docker-compose.yml, which
# Debian's own packages do not carry - hence the PGDG repository.
ENV PG_MAJOR=15
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-common \
 && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
 && apt-get install -y --no-install-recommends "postgresql-${PG_MAJOR}" \
 && rm -rf /var/lib/apt/lists/*

COPY . /code/

# An escape hatch for an emergency build: `--build-arg SKIP_TESTS=1`.
# It is off by default and leaves a trace in the image, so a skipped run
# cannot be mistaken for a passing one.
ARG SKIP_TESTS=0

# A new value re-runs the tests on an unchanged source tree. `make up` sets it.
ARG TEST_RUN_ID=

# Lint first (cheap, fails fast), then type-check (targets and settings in
# [tool.mypy] in pyproject.toml), then every test under tests/. Any one
# failing fails the build. After pytest, pass or fail, print how many tests
# ran and from which files (xunit1 is the report format that records files).
# BuildKit folds RUN output away on success; `--progress=plain` shows it.
RUN mkdir -p /test-report && \
    if [ "$SKIP_TESTS" = "1" ]; then \
        echo "SKIPPED via --build-arg SKIP_TESTS=1" > /test-report/result; \
    else \
        ruff check . && \
        mypy && \
        { pytest tests -o junit_family=xunit1 --junitxml=/test-report/junit.xml; \
          rc=$?; \
          python scripts/junit_summary.py /test-report/junit.xml || true; \
          [ "$rc" -eq 0 ]; } && \
        echo "PASSED" > /test-report/result; \
    fi

# Default command for the compose `tests` service, which re-runs the tiers
# that need services against the real compose stack.
CMD ["pytest", "-m", "integration or e2e"]

# -------- Stage 4: Production image --------
FROM base AS production

# Copy FastAPI application code
COPY . /code/

# This is the gate. Copying from `test` makes that stage part of this build,
# so a failing `pytest` fails `docker build` before the image exists.
COPY --from=test /test-report/result /code/.docker-test-result

# Expose FastAPI default port
EXPOSE 8000

# Run Alembic migrations and start the FastAPI app with Uvicorn
CMD ["sh", "-c", "alembic upgrade head && uvicorn api.main:app --host 0.0.0.0 --port 8000"]