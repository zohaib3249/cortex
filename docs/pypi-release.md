# PyPI release setup

Cortex publishes to [PyPI](https://pypi.org/) from GitHub Actions (`.github/workflows/release.yml`).

**Starting version:** `0.0.1` (in `pyproject.toml`)

## When versions bump

| Trigger | Bump |
|---------|------|
| Push or merge to **`main`** or **`master`** | **patch** (`0.0.1` → `0.0.2`) after `v0.0.1` already exists |
| First push (no `vX.Y.Z` tag yet) | Publish **`0.0.1`** without bumping |
| **Actions → Release → Run workflow** | You choose **patch**, **minor**, or **major** |

Commits whose message starts with `chore(release):` do **not** trigger another release (avoids infinite loops).

After a successful run:

1. `pyproject.toml` version is updated on the branch  
2. Git tag `vX.Y.Z` is pushed  
3. Wheel + sdist are published to PyPI  
4. A GitHub Release is created with generated notes  

## 1. Create a PyPI account

1. Register at [pypi.org](https://pypi.org/account/register/) (and [test.pypi.org](https://test.pypi.org/) for dry runs).  
2. Enable **2FA** on the account (required for publishing).  

### Package name

| What | Name |
|------|------|
| **PyPI distribution** (`pip install …`) | **`agentcortex`** |
| **CLI command** | **`cortex`** |
| **Python imports** | **`cortex`**, **`core`**, **`skills`** (unchanged) |
| **GitHub repo** | **`zohaib3249/cortex`** |

Only `[project].name` in `pyproject.toml` is `agentcortex`. The installed package still exposes the `cortex` module and `cortex` CLI via `[project.scripts]`.

### Readme files

| File | Shown on |
|------|----------|
| `README.md` | **GitHub** — clone, develop, contribute |
| `README.pypi.md` | **PyPI** — `pip install agentcortex`, end-user quick start |

`pyproject.toml` sets `readme = "README.pypi.md"` so the PyPI project page does not duplicate the GitHub developer readme.

## 2. Trusted Publishing (recommended)

No long-lived API token in GitHub if you use OIDC.

### On PyPI

1. Open your project (or **Publishing** → **Add a new pending publisher** before the first upload).  
2. **Add a new pending publisher** (or **Manage publishers** on an existing project):  
   - **PyPI Project Name:** `agentcortex` (must match `pyproject.toml`)  
   - **Owner:** your GitHub user or org  
   - **Repository name:** `cortex` (this repo)  
   - **Workflow name:** `release.yml`  
   - **Environment name:** leave blank unless you use a GitHub Environment (see below)  

3. Save. The first successful run of the Release workflow can claim the project if it was pending.

Docs: [PyPI trusted publishers](https://docs.pypi.org/trusted-publishers/)

### On GitHub

The workflow already sets:

```yaml
permissions:
  id-token: write
  contents: write
```

No `PYPI_API_TOKEN` secret is required when Trusted Publishing is configured.

### Optional: GitHub Environment `pypi`

For approval gates, create **Settings → Environments → pypi** and add the same name in PyPI’s publisher config. Then add to the `release` job in `release.yml`:

```yaml
environment: pypi
```

## 3. API token fallback

If you do not use Trusted Publishing:

1. PyPI → **Account settings** → **API tokens** → **Add API token** (scope: entire account or project `agentcortex`).  
2. GitHub repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**  
   - Name: `PYPI_API_TOKEN`  
   - Value: `pypi-…`  

`pypa/gh-action-pypi-publish` uses the token when OIDC is not available.

## 4. Test build locally

No `setup.py` is required — packaging is defined in **`pyproject.toml`** with `build-backend = "setuptools.build_meta"`.

```bash
python -m pip install --upgrade pip build setuptools wheel
python -m build
pip install dist/*.whl
cortex --help
```

CI runs the same steps on every push/PR (`.github/workflows/ci.yml`).

## 5. Manual release (local)

```bash
python .github/scripts/bump_version.py patch   # or minor / major
pip install build
python -m build
twine upload dist/*   # needs twine + PyPI credentials
git add pyproject.toml && git commit -m "chore(release): vX.Y.Z"
git tag vX.Y.Z && git push && git push origin vX.Y.Z
```

## 6. TestPyPI (optional)

Add a second job or workflow that publishes to TestPyPI with a separate trusted publisher or `TEST_PYPI_API_TOKEN`, and install with:

```bash
pip install -i https://test.pypi.org/simple/ agentcortex
```

## Troubleshooting

| Issue | Fix |
|-------|-----|
| `File already exists` | Version was not bumped; bump and re-run |
## Troubleshooting

| Symptom | Cause | Fix |
|---------|--------|-----|
| `tag 'vX.Y.Z' already exists` | Re-run after tag was created | Workflow now skips existing tags; delete stale tag on GitHub if needed |
| `non-fast-forward` push | Remote has newer commits (e.g. prior `chore(release):` push) | Workflow now `git pull --rebase` before push |
| `invalid-publisher` | PyPI trusted publisher name/repo/workflow mismatch | Use **agentcortex**, repo `zohaib3249/cortex`, workflow `release.yml`, branch `master` |
| Project name taken / too similar | Another PyPI project owns the name | Request transfer from the owner, or use a distinct name in `pyproject.toml` |

### Reset release tags (start over)

```bash
# Delete all release tags on GitHub (replace repo if needed)
gh api -X DELETE repos/zohaib3249/cortex/git/refs/tags/v0.0.1
gh api -X DELETE repos/zohaib3249/cortex/git/refs/tags/v0.0.2

# Set pyproject.toml version = "0.0.1", push, then run Release workflow
```
| Loop of release commits | Ensure `chore(release):` commits are excluded (already in workflow) |
| Permission denied on push | **Settings → Actions → General** → allow GITHUB_TOKEN write access |
