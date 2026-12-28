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

## Code Architecture & Consistency Rules

When adding new modules, widgets, or features to `imgui_kit/`:

1. **Centralized Trilingual i18n (`imgui_kit/i18n.py` + `imgui_kit/locales/{zh,en,ja}.py`)**:
   - **NEVER** hardcode Chinese/Japanese UI string literals or define new per-module `_I18N` dicts inside library modules (enforced by an AST guard in `tests/test_widgets.py`).
   - Always retrieve UI text via `from imgui_kit.i18n import t` (e.g. `t("common.close", lang)` or `t("<module>.<key>", lang)`).
   - Reuse existing `common.*` keys (`common.ok`, `common.cancel`, `common.close`, `common.refresh`, `common.browse`, `common.copy`, `common.clear`, `common.save`, `common.search`, `common.undo`, `common.redo`, etc.) instead of duplicating common words.
   - Whenever adding new keys, add them to **all three** files (`imgui_kit/locales/zh.py`, `en.py`, `ja.py`) in sync; `tests/test_widgets.py` asserts exact key parity across all three locales.
2. **Unified Scalable Vector Icons (`imgui_kit/widgets/icons.py`)**:
   - Add all reusable `ImDrawList` vector icons to `_GLYPH_DRAWERS` in `imgui_kit/widgets/icons.py` using the scalable signature `(dl, cx, cy, r, col)` (never duplicate icon drawers in `toolbar.py` or other widgets).
   - Register user-selectable icons in `_ICON_ORDER` and add their `icon.<key>` labels to `locales/{zh,en,ja}.py`.
3. **Widget API & ImGui 1.93 Consistency**:
   - Resource-owning widgets (GL textures, audio streams, OS handles) must provide a `destroy()` method.
   - Use `tooltip: TextOrFn = ""` as the primary keyword argument name for hover tooltips (optionally accepting `tooltip_text` as a backward-compatible alias where needed).
   - On `imgui-bundle 1.93+` `ImDrawList`, always pass `thickness` **before** `flags` (`add_rect`, `add_polyline`, `path_stroke`).
   - Export all new public classes/functions in `imgui_kit/__init__.py` (and `imgui_kit/widgets/__init__.py` for widgets) and keep `__all__` in sync.
