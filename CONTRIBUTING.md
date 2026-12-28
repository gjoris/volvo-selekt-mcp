# Contributing

Thanks for helping. This server reads the Volvo Selekt Belgium stock through
the undocumented Codeweavers API, so changes should keep it **read-only**,
**polite** (at least 1 s between requests) and **safe**: everything downloaded is
untrusted data that is parsed, never executed.

## Setup

```bash
uv sync
uv run pytest
```

## How we work

1. **Open or pick an issue** that describes the problem and what "done" means.
2. **Branch** from `main`: `feat/…`, `fix/…`, `test/…`, `docs/…`, `chore/…`.
3. **Test first (TDD/BDD).**
   - Behaviour that a user of the tools can see gets a Gherkin scenario in
     `tests/features/*.feature`, with steps in `tests/test_bdd.py`. These
     scenarios run against the fake API in `tests/fake_codeweavers.py`. Extend
     the fake rather than calling the real API.
   - Internal logic gets unit tests in `tests/test_parse.py`, `tests/test_client.py`
     or `tests/test_edges.py`.
   - Write the failing test, watch it fail, then write the code.
4. **Keep coverage at 100 %.** `uv run pytest` fails below 100 % line and branch
   coverage. Do not add `pragma: no cover`. If a branch cannot be reached, remove it.
5. **Check the real API** when you touch requests or parsing:
   `uv run pytest -m live --no-cov`, and for the stdio path
   `uv run python scripts/smoke_stdio.py`. Live tests load the website at most
   once; selekt.volvocars.be answers HTTP 429 when it is loaded too often.
6. **Commits** are atomic, one line, in [Conventional Commits](https://www.conventionalcommits.org/)
   style (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `build:`, `ci:`, `chore:`).
7. **Open a pull request** that says what changed, why, and how it was tested, and
   links the issue (`Closes #n`). CI must be green before merging. Pull requests
   are merged with "Rebase and merge" to keep the atomic commits.

## Releasing

Versions follow [Semantic Versioning](https://semver.org/). The changelog follows
[Keep a Changelog](https://keepachangelog.com/).

1. On a branch `chore/release-X.Y.Z`:
   - `uv version X.Y.Z` (updates `pyproject.toml` and `uv.lock`);
   - move the entries under `## [Unreleased]` in `CHANGELOG.md` to a new
     `## [X.Y.Z] - YYYY-MM-DD` section and update the links at the bottom.
2. Open a pull request, wait for green CI, merge it.
3. Tag the merge on `main` and push the tag:

   ```bash
   git switch main && git pull --ff-only
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```

4. The `release` workflow checks that the tag matches the package version and
   that the changelog has a section for it. It runs the tests, builds the wheel
   and sdist with `uv build`, and publishes a GitHub release with those files and
   the changelog section as notes.

The package is not published to PyPI. Install from a release or from a clone (see README).
