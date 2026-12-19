# imgui-kit Release & Maintenance Rules

## Version Release Checklist

Whenever releasing a new version (`X.Y.Z`) of `imgui-kit`, **all of the following must be updated in sync** before creating the GitHub Release:

1. **Bump version consistently in all 4 files** (enforced by `.github/workflows/publish.yml`):
   - `pyproject.toml`: `version = "X.Y.Z"`
   - `imgui_kit/__init__.py`: `__version__ = "X.Y.Z"`
   - `llms.txt`: header line `# imgui-kit vX.Y.Z — Complete AI / LLM Coding Reference`
   - `docs/ai-reference.md`: must stay identical to `llms.txt`
2. **Sync documentation & AI reference**:
   - Ensure any newly added or changed public widgets, hooks, or APIs are documented in `llms.txt` (including Top-Level Imports), `docs/ai-reference.md`, `docs/` (`docs/index.md`, `docs/widgets.md`, etc.), and `README.md`.
3. **Commit, push, and publish GitHub Release**:
   - Commit all changes cleanly and push to `origin main`.
   - Always use a new version tag `vX.Y.Z` pointing to the latest `main` commit (never reuse an older tag).
   - Create the GitHub Release (e.g. `gh release create vX.Y.Z --repo ruoyu0088/imgui-kit --target main --title vX.Y.Z --generate-notes`), which automatically triggers `.github/workflows/publish.yml` to build, verify, and publish to PyPI via Trusted Publishing (OIDC).
   - Confirm both `Publish to PyPI` and `Deploy MkDocs Documentation` GitHub Actions workflows succeed.
