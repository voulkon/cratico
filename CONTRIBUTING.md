# Contributing to Crati.Co

*Διαβάστε αυτό σε άλλες γλώσσες: [English](CONTRIBUTING.md) | [Ελληνικά](CONTRIBUTING.el.md) (coming soon)*

## Table of Contents

- [Quick Start](#quick-start)
- [Running Tests](#running-tests)
- [How Can I Contribute?](#how-can-i-contribute)
- [Coding Standards](#coding-standards)
- [Commit Guidelines](#commit-guidelines)
- [Workflow (Issue → Branch → PR → CI → Merge)](#workflow-issue--branch--pr--ci--merge)
- [Pull Request Process](#pull-request-process)
- [Branch Strategy](#branch-strategy)
- [Review Process](#review-process)
- [Recognition](#recognition)
- [Questions?](#questions)
- [License](#license)

## Quick Start

### Prerequisites

**Essential:**

- Docker 20.10+
- Docker Compose 2.0+
- Git

**Optional (for local development without Docker):**

- Python 3.11+
- Node 18+

### Start the stack

1. **Clone the repository**

   ```bash
   git clone https://github.com/voulkon/cratico.git
   cd cratico
   ```

2. **Create environment file**

   ```bash
   DEV_MODE=true scripts/ci/create_env_file.sh .env_files/.env.local.secrets
   ```

   The script fills every required variable with safe local values and turns `DEBUG` on. The summary it prints lists each variable with its source: `fixed` for values the script sets, `dummy` for placeholder secrets, and `secret` when you supplied the variable in the environment. The summary never prints values. Nothing else needs editing for a local stack, and `.env_files/` is gitignored.

3. **Start all services**

   ```bash
   docker-compose -f docker/docker-compose.yml --env-file=.env_files/.env.local.secrets up -d
   ```

   In VS Code you can run the same command from the task picker: `F1` -> `Tasks: Run Task` -> `Docker Compose (with DB) Up (Minimal)`.

   The backend container runs migrations, feature-flag initialization, and
   `collectstatic` on every start (`backend/entrypoint.sh`), and creates the
   superuser when `DJANGO_SUPERUSER_PASSWORD` is set. The generated env file
   sets that password, so no manual setup step is needed. To run migrations
   manually after adding new ones while the stack is already up:

   ```bash
   docker-compose exec backend python manage.py migrate
   ```

   To create a different superuser:

   ```bash
   docker-compose exec backend python manage.py createsuperuser
   ```

4. **Access the application**

   - Frontend: http://localhost (served by nginx)
   - Backend API: http://localhost/api/ (direct: http://localhost:8000/api/)
   - API docs (Swagger): http://localhost/api/docs/ (direct: http://localhost:8000/api/docs/)
   - Admin panel: http://localhost/admin/ (direct: http://localhost:8000/api/admin/)
   - Flower (Celery): http://localhost:5555 (HTTP basic auth from `FLOWER_BASIC_AUTH`; the generated env sets `ci:ci`)

   With the env file from step 2 the admin login is `ci-admin` /
   `ci-admin-password`. The backend has no route at `/`, so the bare
   `http://localhost:8000/` returns 404; use the `/api/` paths above.
   `http://localhost:3000` is only the local React dev server (`npm start` or
   the `Start Frontend` VS Code task): the `frontend` compose service publishes
   no host port and is reached through nginx.

5. **Fill the database with real data**

   A fresh stack has the schema and the feature flags, but no decisions. Dashboards, search, entities, and analytics stay empty until decisions are imported.

   The fastest useful dataset is one recent low-volume day imported through the real pipeline:

   ```bash
   docker-compose -f docker/docker-compose.yml \
     --env-file=.env_files/.env.local.secrets \
     exec backend python manage.py seed_quickstart
   ```

   `seed_quickstart`:

   1. Reads the official daily counts for the last month.
   2. Picks the most recent completed day with 100 to 1,000 decisions. Recent weekdays usually carry 25,000 or more, so this normally selects a weekend or holiday. Override it with `--min-count`, `--max-count`, or `--date YYYY-MM-DD`.
   3. Applies the light feature-flag profile: `POST_IMPORT_ORCHESTRATOR_ENABLED` and `ANALYTICS_WARMUP_ENABLED` are turned on, while `EXTRACT_THE_DOCS_FROM_PDFS`, `HAVE_AFM_FETCH_JOB`, `COUNTERPART_RECOVERY_ENABLED`, and `POST_IMPORT_AMOUNT_VERIFICATION_ENABLED` are turned off. Pass `--full` to enable PDF extraction, GEMI enrichment, and amount verification instead.
   4. Queues a normal global `DAILY` ImportJob.

   The `worker` service does the rest:

   ```mermaid
   flowchart LR
       A["seed_quickstart"] --> B["Fetch + chunk in Redis"]
       B --> C["Import decisions + organizations"]
       C --> D["Enrich per decision"]
       D --> E["Warm analytics caches"]
   ```

   In the light profile the per-decision task skips the PDF download and GEMI queue, and the tail skips verification and counterpart recovery, so decisions are queryable as chunks finish and dashboards warm shortly after the job completes. With `--full`, the per-decision PDF and GEMI work competes with the post-import chain on the same worker, which is why that path takes several minutes. Full pipeline diagram with flags and stages: [docs/en/IMPORT_PIPELINE.md](docs/en/IMPORT_PIPELINE.md).

   Watch progress at http://localhost/admin/core/importjob/ or in Flower at http://localhost:5555 (basic auth `ci:ci` with the generated env). A day of 1,000 decisions becomes about 100 chunks. The command prints a status line for the queued job, for example:

   ```text
   Target date: 2026-12-20 (sunday, 852 official decisions)
   Enabled: POST_IMPORT_ORCHESTRATOR_ENABLED, ANALYTICS_WARMUP_ENABLED
   Disabled: POST_IMPORT_AMOUNT_VERIFICATION_ENABLED, EXTRACT_THE_DOCS_FROM_PDFS, HAVE_AFM_FETCH_JOB, COUNTERPART_RECOVERY_ENABLED
   Queued ImportJob #1 for 2026-12-20
     Status: fetching
   ```

   The post-import warmup is scheduled with a 60-second countdown after the job completes, so dashboards can populate about a minute after the job shows completed. With `--full`, the per-decision document extraction, GEMI enrichment, and amount verification run too; expect several minutes for ~1,000 decisions.

   `--dry-run` resolves the date (or the hourly window) and shows which flags would change without queueing anything. `--full` enables the heavy stages, `--no-post-import` leaves the feature flags alone. `make sample-data` runs the same command, and `make sample-data ARGS="--max-count 500"` keeps the slice smaller.

#### Seed today with a small hourly import

The daily seed picks a past low-volume day. To get today's data with a small fetch window, add `--hourly`:

```bash
docker-compose -f docker/docker-compose.yml \
  --env-file=.env_files/.env.local.secrets \
  exec backend python manage.py seed_quickstart --hourly --window-minutes 15
```

`--hourly` seeds today through the normal `HOURLY` import path:

1. It moves the `decisions_hourly` watermark back so the fetch window covers only the last `--window-minutes` (default 15, minimum 10, maximum 1440). The hourly task recomputes its window from the watermark when it starts, so the job fetches exactly that span ending at the enqueue time.
2. It applies the same light (or `--full`) feature-flag profile as the daily path.
3. It queues a global `HOURLY` ImportJob for today. `--window-minutes` requires `--hourly`, `--hourly` cannot be combined with `--date`, and an active `HOURLY` job for today is reused instead of creating a duplicate.

The pipeline is the same: Celery fetch, Redis chunks, importer, and pipeline. When the job completes, the hourly post-import orchestrator runs after a 5-minute countdown: it warms today's analytics cache window and checks notifications (when `POST_IMPORT_NOTIFICATIONS_ENABLED` is on). Amount verification uses the import-time window (`fetch_started_at` to completion); the light profile turns it off. Hourly runs do not recompute entity rankings or invalidate browse caches.

You can queue the same hourly seed from the Django admin: open http://localhost/admin/core/importjob/ and click **Seed Today (Hourly)**. The form lets you set the window length and choose whether to apply the light profile. It queues the job and returns to the Import Jobs changelist with the status message.

`seed_quickstart` does not preload dictionaries or the full organization list. The importer creates only what the imported decisions reference. Add reference data when you need filter dropdowns and the organization browser:

   ```bash
   docker-compose ... exec backend python manage.py seed_data --dictionaries
   docker-compose ... exec backend python manage.py seed_data --dictionary-items
   docker-compose ... exec backend python manage.py seed_data --types
   docker-compose ... exec backend python manage.py seed_data --organizations --lite 100
   ```

   `seed_data --types` makes one API call per act type and is slow. Run it only when you need the full type list.

   `seed_data --decisions` is not part of this path. It imports decisions with `DecisionImporter` directly, so it skips the orchestrator and never starts the post-import work.

   For more history, import individual days with `python manage.py import_decisions_daily --date YYYY-MM-DD`, or enable `AUTO_BACKFILL_ENABLED` in the Django admin feature flag page. With backfill on, each completed import queues the next oldest missing day.

   OpenSearch is off in the default dev environment (`INDEX_THE_OPENSEARCH=false`), so search uses PostgreSQL. That is expected. The generated env also keeps `LIGHT_WORKER=true`, which uses PyMuPDF for text extraction and keeps the worker image small.

   #### Reset the database

   `seed_quickstart` is safe to rerun. It queues another import for the chosen day (an active hourly job for today is reused). To start from an empty database, remove the compose volumes and boot again. This deletes all local data:

   ```bash
   docker-compose -f docker/docker-compose.yml --env-file=.env_files/.env.local.secrets down -v
   make stack-up
   make sample-data
   ```

   Back up PostgreSQL first if you want to return to the current state. Redis, RabbitMQ, and OpenSearch hold rebuildable state, so the database dump is the only one worth keeping:

   ```bash
   docker-compose -f docker/docker-compose.yml --env-file=.env_files/.env.local.secrets exec -T db \
     sh -c 'pg_dump --clean --if-exists -U "$POSTGRES_USER" "$POSTGRES_DB"' \
     | gzip > cratico-backup.sql.gz

   gunzip -c cratico-backup.sql.gz | docker-compose -f docker/docker-compose.yml \
     --env-file=.env_files/.env.local.secrets exec -T db \
     sh -c 'psql -U "$POSTGRES_USER" "$POSTGRES_DB"'
   ```

### Minimal Setup (Pocket Version)

For contributors focusing on specific features, you can run a minimal setup:

```bash
# Start only essential services. worker runs imports; beat runs scheduled ones.
docker-compose -f docker/docker-compose.yml --env-file=.env_files/.env.local.secrets up \
  backend db redis worker beat
```

This starts only the backend, database, Redis, the import worker, and the scheduler. It is enough for API development, tests, and `seed_quickstart`.

## Running Tests

The project has three test tracks. Pick the one that matches what you're comfortable with. All three run automatically on every PR (see `.github/workflows/pr-tests.yml`).

### Backend (pytest, mostly unit tests)

Tests live next to the code they cover, in per-app `tests/` packages (`backend/api/tests/`, `backend/core/tests/`, `backend/notifications/tests/`, ...). Shared factories and fixtures are in `backend/conftest.py`.

```bash
# Full suite (inside the running stack)
docker-compose exec backend pytest

# With coverage
docker-compose exec backend pytest --cov=api --cov=core

# Only fast tests that don't need a database (great for quick iteration)
docker-compose exec backend pytest -m fast

# Postgres-specific tests (requires the db service)
docker-compose exec backend pytest -m requires_postgresql

# Integration tests
docker-compose exec backend pytest -m integration

# A single file / test
docker-compose exec backend pytest api/tests/test_some_module.py -k test_name
```

Available markers (`backend/pytest.ini`, enforced with `--strict-markers`): `fast`, `slow`, `super_slow`, `requires_postgresql`, `impossible`, `integration`, `benchmark`, `live_api` (gated behind `--run-live` and skipped by default).

CI note: fast no-DB tests and Postgres tests run as separate workflows, so please mark tests that need the database with `requires_postgresql`.

### Frontend (Jest unit tests)

Tests are co-located with components in `frontend/src/**/__tests__/` and `*.test.js` files.

```bash
docker-compose exec frontend npm test

# With coverage
npm test -- --coverage --watchAll=false

# A single file, in watch mode during development
npm test -- src/pages/__tests__/LoginPage.test.js
```

### E2E (Playwright)

E2E specs live in `frontend/e2e/` and run against a real Docker stack. Playwright does not start the stack itself. `make e2e`/`make e2e-headed` accept `SPEC="..."` to scope to specific files (default: all specs).

```bash
# 1. Boot an isolated CI-style stack (separate compose project + volumes)
make stack-up-ci ENV_FILE=.env_files/.env.ci

# 2. Run the E2E suite (or `make e2e-headed` to watch the browser)
make e2e
# ...or scope to specific specs:
make e2e SPEC="e2e/auth.spec.js e2e/clerk.spec.js"

# 3. Tear it down
make stack-down-ci ENV_FILE=.env_files/.env.ci

# Or against your already-running dev stack
cd frontend && npx playwright test --headed
```

The auth matrix (`auth.spec.js`, `clerk.spec.js`) supports two configurations: dual-auth (Clerk + Django) and Django-only, selected via `USE_CLERK_AUTH` and `CLERK_*` env vars. See `docs/en/AUTHENTICATION_FALLBACK.md` and `frontend/playwright.config.ts`.

**Free-access & throttling** (`free-access-throttling.spec.js`) needs its own stack shape: the rate limiter is a no-op under `DEBUG=True`. `scripts/ci/create_env_file.sh` supports two opt-in flags that flip `DEBUG` off and shape the security config:

```bash
# Suites A (free access) + B (429 rate limiter), auto-ban OFF
ENABLE_THROTTLE_E2E=true scripts/ci/create_env_file.sh .env_files/.env.ci-throttling
make stack-up-ci ENV_FILE=.env_files/.env.ci-throttling
make e2e SPEC="e2e/free-access-throttling.spec.js"
make stack-down-ci ENV_FILE=.env_files/.env.ci-throttling

# Suite C (403 auto-ban), MUST be grep-scoped: suite A's real browser
# navigation shares the low velocity threshold and will self-ban the
# runner's own gateway IP for 24h if it runs alongside suite C.
ENABLE_AUTOBAN_E2E=true scripts/ci/create_env_file.sh .env_files/.env.ci-autoban
make stack-up-ci ENV_FILE=.env_files/.env.ci-autoban
make e2e SPEC="e2e/free-access-throttling.spec.js --grep 'suite C'"
make stack-down-ci ENV_FILE=.env_files/.env.ci-autoban
```

Every spec self-skips (not fails) when the stack it needs isn't up. Check `test.skip(...)` calls at the top of each `describe` block. VS Code tasks (`Tasks: Run Task`) automate all of the above: `E2E: Boot + Run Throttle Suites (A+B)`, `E2E: Boot + Run Autoban Suite (C)`, and their matching teardown tasks.

In CI, all three suites run as one `e2e` job with a `strategy.matrix` (`.github/workflows/pr-tests.yml`), sharing the `.github/actions/e2e-suite` composite action for setup/boot/run/teardown/artifacts. **Add a new E2E suite by adding a matrix entry, not a new job.** This job is currently **non-blocking** (`continue-on-error: true`).

### Coverage gate on PRs

Backend PRs are checked with a **diff coverage** gate: changed lines must be covered at or above a threshold, reported via `scripts/ci/diff_cover.sh` and commented on the PR. If your PR fails it, add tests for the lines you changed.

### A good first contribution

- Backend: pick an untested module in `backend/api/` or `backend/core/`, add `test_*.py` with pytest markers and factory_boy fixtures from `conftest.py`.
- Frontend: add tests for an uncovered component or hook in `frontend/src/`.
- E2E: add a spec in `frontend/e2e/` covering a happy path (login, list, detail view) that runs in both auth rows if possible.

## How Can I Contribute?

Keep issues, reviews, and discussions civil. Harassment, personal attacks, or discrimination get you blocked from the project.

### Reporting Bugs

Check the [existing issues](https://github.com/voulkon/cratico/issues) first to avoid duplicates.

When creating a bug report, include:

- Clear and descriptive title
- Steps to reproduce the issue
- Expected behavior vs actual behavior
- Screenshots if applicable
- Environment details (OS, Docker version, etc.)
- Relevant logs or error messages

**Use the bug report template:**

```markdown
**Describe the bug**
A clear description of the bug.

**To Reproduce**
1. Go to '...'
2. Click on '...'
3. See error

**Expected behavior**
What you expected to happen.

**Environment:**
- OS: [e.g., Ubuntu 22.04]
- Docker version: [e.g., 20.10.17]
- Browser (if applicable): [e.g., Chrome 120]

**Additional context**
Any other relevant information.
```

### Suggesting Features

Open a feature request with:

- Clear and descriptive title
- Detailed description of the proposed feature
- Use cases and benefits
- Possible implementation approach (if you have ideas)
- Examples from similar projects (if applicable)

### Code Contributions

1. **Fork the repository**
2. **Create a feature branch** from `dev`
   ```bash
   git checkout -b feature/amazing-feature
   ```
3. **Make your changes** following our coding standards
4. **Test your changes** thoroughly
5. **Commit your changes** with clear commit messages
6. **Push to your fork**
7. **Open a Pull Request** to the `dev` branch

See [Workflow](#workflow-issue--branch--pr--ci--merge) for the full issue-to-merge loop.

### Documentation

Documentation improvements are always welcome. This includes:

- Fixing typos or unclear explanations
- Adding examples or use cases
- Improving existing guides
- Creating new tutorials
- Adding diagrams or visualizations

**Documentation structure:**

```
docs/
├── en/               # English documentation
│   ├── ARCHITECTURE.md
│   ├── DEPLOYMENT.md
│   └── ...
└── el/               # Greek documentation (Ελληνικά)
    └── ...
```

### Translations

The documentation is being translated to Greek (Ελληνικά). Contributions are welcome.

#### Translation Guidelines

1. **Choose a document to translate**
   - Check the [translation status](docs/README.md#translation-status)
   - Priority: README → Quick Start → Deployment Guide
2. **Create or update the Greek version**
   - For main files: `README.el.md`, `CONTRIBUTING.el.md`
   - For docs: `docs/el/FILENAME.md`
3. **Translation standards**
   - Keep technical terms in English when commonly used (e.g., "Docker", "API")
   - Maintain the same structure as the original
   - Update code examples to include Greek comments where helpful
   - Preserve all links (they should point to English docs if Greek version doesn't exist)
4. **Mark translation status**
   - Add frontmatter or comment indicating translation date
   - Note the English version you translated from (commit hash is ideal)

#### Translation Workflow

```bash
# 1. Create a branch for translation
git checkout -b translate/greek-deployment-guide

# 2. Create the translated file
# For example: docs/el/DEPLOYMENT.md

# 3. Add translation metadata at the top
# Original: docs/en/DEPLOYMENT.md (commit: abc123)
# Translated on: 2026-03-05

# 4. Translate the content

# 5. Update docs/README.md to reflect new translation

# 6. Commit and push
git add docs/el/DEPLOYMENT.md docs/README.md
git commit -m "Add Greek translation of Deployment Guide"
git push origin translate/greek-deployment-guide

# 7. Open Pull Request
```

#### Translation Review

- Translations should be reviewed by at least one native speaker
- Technical accuracy is paramount
- Maintain consistent terminology throughout translations

## Roadmap

For a list of project directions and areas where contributions are most welcome, see the [Roadmap](docs/en/ROADMAP.md).

## Coding Standards

### Python (Backend)

- Follow [PEP 8](https://pep8.org/) style guide
- Use [Black](https://black.readthedocs.io/) for code formatting
- Use [isort](https://pycqa.github.io/isort/) for import sorting
- Add type hints where possible
- Write docstrings for classes and functions
- Maximum line length: 100 characters

**Example:**

```python
from typing import List, Optional

def process_document(document_id: int, force: bool = False) -> Optional[dict]:
    """
    Process a document by extracting text and indexing.

    Args:
        document_id: The ID of the document to process
        force: Whether to force reprocessing

    Returns:
        Dictionary with processing results, or None if failed
    """
    # Implementation
    pass
```

### JavaScript/React (Frontend)

- Use ES6+ syntax
- Follow [Airbnb JavaScript Style Guide](https://github.com/airbnb/javascript)
- Use [ESLint](https://eslint.org/) and [Prettier](https://prettier.io/)
- Use functional components with hooks
- Write PropTypes or TypeScript types
- Maximum line length: 100 characters

**Example:**

```javascript
import React from 'react';
import PropTypes from 'prop-types';

const DocumentCard = ({ document, onSelect }) => {
  return (
    <div className="document-card" onClick={() => onSelect(document.id)}>
      <h3>{document.title}</h3>
      <p>{document.summary}</p>
    </div>
  );
};

DocumentCard.propTypes = {
  document: PropTypes.object.isRequired,
  onSelect: PropTypes.func.isRequired,
};

export default DocumentCard;
```

### Docker & Configuration

- Keep Dockerfiles simple and well-commented
- Use multi-stage builds when appropriate
- Pin dependency versions
- Document environment variables

## Commit Guidelines

We follow the [Conventional Commits](https://www.conventionalcommits.org/) specification.

### Commit Message Format

```
<type>(<scope>): <subject>

<body>

<footer>
```

### Types

- **feat**: New feature
- **fix**: Bug fix
- **docs**: Documentation changes
- **style**: Code style changes (formatting, missing semicolons, etc.)
- **refactor**: Code refactoring
- **perf**: Performance improvements
- **test**: Adding or updating tests
- **chore**: Maintenance tasks
- **ci**: CI/CD changes

### Examples

```bash
# Feature
git commit -m "feat(search): add semantic search with pgvector"

# Bug fix
git commit -m "fix(api): handle null values in document metadata"

# Documentation
git commit -m "docs(deployment): add multi-server setup guide"

# Translation
git commit -m "docs(i18n): add Greek translation of README"
```

## Workflow (Issue → Branch → PR → CI → Merge)

Every change follows this loop:

1. **Pick or open an issue**. All work starts from an issue. Use the issue templates (`.github/ISSUE_TEMPLATE/`). Assign yourself.
2. **Create a branch from `dev`**, named after the issue:
   ```bash
   git checkout dev && git pull origin dev
   git checkout -b feat/<issue#>-short-description
   ```

   Prefixes: `feat/`, `fix/`, `perf/`, `chore/`, `docs/`.
3. **Work in small commits** using conventional commit messages (`feat:`, `fix:`, `perf:`, `chore:`, `docs:`).
4. **Open a PR against `dev`** with the body referencing the issue (`Closes #<issue#>`, which auto-closes it on merge).
5. **CI must pass** before merge. Two workflows run on backend changes:
   - **Backend CI** (`.github/workflows/ci.yml`): fast tests without DB access (`pytest -m fast -k "not django_db"`)
   - **Database Tests** (`.github/workflows/db-ci.yml`): fast tests requiring Postgres, runs on model/migration changes
6. **Merge to `dev`** (squash). The issue closes automatically.

Only after CI is green and the PR is merged can an issue be considered tackled.

## Pull Request Process

1. **Update your branch** with the latest `dev` branch

   ```bash
   git checkout dev
   git pull origin dev
   git checkout your-feature-branch
   git rebase dev
   ```

2. **Ensure all tests pass**

   ```bash
   pytest
   npm test
   ```

3. **Update documentation** if needed
4. **Fill out the PR template** completely
5. **Request review** from maintainers
6. **Address review comments** promptly
7. **Squash commits** if requested

### PR Title Format

Use the same format as commit messages:

```
feat(component): add new feature
fix(api): resolve bug in endpoint
docs(readme): improve installation instructions
```

### PR Description Template

```markdown
## Description
Brief description of changes

## Type of Change
- [ ] Bug fix
- [ ] New feature
- [ ] Documentation update
- [ ] Translation
- [ ] Refactoring
- [ ] Other (please describe):

## Related Issues
Closes #123
Related to #456

## Testing
- [ ] All existing tests pass
- [ ] Added new tests
- [ ] Manual testing completed

## Screenshots (if applicable)

## Checklist
- [ ] Code follows project style guidelines
- [ ] Documentation updated
- [ ] Tests added/updated
- [ ] All tests pass
- [ ] Commit messages follow conventions
```

## Branch Strategy

- **`main`**: Production-ready code, stable releases
- **`dev`**: Development branch, integration happens here
- **`feature/*`**: New features
- **`fix/*`**: Bug fixes
- **`docs/*`**: Documentation updates
- **`translate/*`**: Translations

## Review Process

- PRs require at least one approval from a maintainer
- Translations require review from a native speaker
- Large changes may require multiple reviewers
- CI checks must pass before merging

## Recognition

Contributors will be recognized in:

- GitHub contributors list
- CONTRIBUTORS.md file
- Release notes (for significant contributions)

## Questions?

- Open a [GitHub Discussion](https://github.com/voulkon/cratico/discussions)

## License

By contributing, you agree that your contributions will be licensed under the GNU AGPL v3 License.
