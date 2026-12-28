"""Two-layer Copy-on-Write TOML configuration store (repo defaults + local user override).

Design:
- ``repo_dir`` (typically ``<repo>/configs``) holds version-controlled default configs.
- ``user_dir`` (default ``<repo>/configs.local``, gitignored) holds per-machine overrides.
- Reads resolve ``user_dir/<rel>`` first (or merge via ``read_pair`` / ``deep_merge_dicts``).
- Writes target ``user_dir/<rel>`` so ``git pull`` never hits local config merge conflicts.
"""

from __future__ import annotations

from collections.abc import Collection
import os
from pathlib import Path
import shutil
from typing import Any, Callable

try:
    import tomllib
except ImportError:  # pragma: no cover - Python 3.10 fallback
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ImportError:
        tomllib = None  # type: ignore[assignment]

DEFAULT_LOCAL_DIR_NAME = "configs.local"


def read_toml_dict(path: Path | str) -> dict[str, Any]:
    """Read a TOML file as a dict, returning ``{}`` if missing or invalid."""
    p = Path(path)
    if not p.exists() or tomllib is None:
        return {}
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def deep_merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge two dicts (``override`` wins on leaf/non-dict collisions)."""
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge_dicts(out[k], v)
        else:
            out[k] = v
    return out


def merge_table_list(
    base_list: list[dict[str, Any]],
    override_list: list[dict[str, Any]],
    key_fn: Callable[[dict[str, Any]], Any],
) -> list[dict[str, Any]]:
    """Merge two lists of TOML table dicts by ``key_fn``.

    Items with matching keys are deep-merged in-place; new items are appended.
    """
    result: list[dict[str, Any]] = [dict(x) for x in base_list if isinstance(x, dict)]
    index_by_key: dict[Any, int] = {}
    for idx, item in enumerate(result):
        k = key_fn(item)
        if k is not None:
            index_by_key[k] = idx

    for item in override_list:
        if not isinstance(item, dict):
            continue
        k = key_fn(item)
        if k is not None and k in index_by_key:
            result[index_by_key[k]] = deep_merge_dicts(result[index_by_key[k]], item)
        else:
            if k is not None:
                index_by_key[k] = len(result)
            result.append(dict(item))
    return result


def _expand_dir(raw: str | Path) -> Path:
    return Path(os.path.expandvars(str(raw))).expanduser().resolve()


_CONFIG_STORE_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "direct": "仓库直编",
        "override": "已合并",
        "local_only": "仅本地",
        "default": "仓库默认",
        "missing": "未创建",
        "reset_direct": "当前处于仓库直编模式，无需还原",
        "reset_no_repo": "仓库中不存在默认模板 {rel}",
        "reset_already": "{rel} 当前已在使用仓库默认配置",
        "reset_err": "删除本地覆盖失败: {exc}",
        "reset_ok": "已还原 {rel} 为仓库默认配置",
        "sync_direct": "当前已直接编辑仓库配置，无需同步",
        "sync_no_local": "本地覆盖目录中不存在 {rel}",
        "sync_err": "同步到仓库失败: {exc}",
        "sync_ok": "已将 {rel} 同步回仓库默认目录",
    },
    "en": {
        "direct": "Direct Repo",
        "override": "Merged",
        "local_only": "Local Only",
        "default": "Repo Default",
        "missing": "Missing",
        "reset_direct": "Direct repo mode is active; no reset needed",
        "reset_no_repo": "Default template not found in repo: {rel}",
        "reset_already": "{rel} is already using the repo default",
        "reset_err": "Failed to delete local override: {exc}",
        "reset_ok": "Reset {rel} to repo default",
        "sync_direct": "Already editing repo config directly; no sync needed",
        "sync_no_local": "Local override not found: {rel}",
        "sync_err": "Failed to sync to repo: {exc}",
        "sync_ok": "Synced {rel} back to repo default directory",
    },
    "ja": {
        "direct": "リポジトリ直接編集",
        "override": "マージ済",
        "local_only": "ローカルのみ",
        "default": "リポジトリ既定",
        "missing": "未作成",
        "reset_direct": "リポジトリ直接編集モードのためリセット不要です",
        "reset_no_repo": "リポジトリに既定テンプレートが見つかりません: {rel}",
        "reset_already": "{rel} はすでにリポジトリ既定設定を使用しています",
        "reset_err": "ローカル上書きの削除に失敗しました: {exc}",
        "reset_ok": "{rel} をリポジトリ既定設定にリセットしました",
        "sync_direct": "すでにリポジトリ設定を直接編集しているため同期不要です",
        "sync_no_local": "ローカル上書きディレクトリに {rel} が存在しません",
        "sync_err": "リポジトリへの同期に失敗しました: {exc}",
        "sync_ok": "{rel} をリポジトリ既定ディレクトリへ同期しました",
    },
}


def _cs_tr(lang: str | None = None) -> dict[str, str]:
    from .widgets.base import current_lang

    return _CONFIG_STORE_I18N.get(current_lang(lang), _CONFIG_STORE_I18N["zh"])


class LayeredConfigStore:
    """Two-layer configuration path resolver with Copy-on-Write override semantics."""

    def __init__(
        self,
        repo_dir: Path | str,
        user_dir: Path | str | None = None,
        *,
        local_dir_name: str = DEFAULT_LOCAL_DIR_NAME,
    ) -> None:
        self.repo_dir = Path(repo_dir).resolve()
        if user_dir is None:
            self.user_dir = (self.repo_dir.parent / local_dir_name).resolve()
        else:
            self.user_dir = _expand_dir(user_dir)

    @classmethod
    def resolve(
        cls,
        repo_dir: Path | str,
        *,
        cli_config_dir: str | Path | None = None,
        env_var: str | None = None,
        local_dir_name: str = DEFAULT_LOCAL_DIR_NAME,
    ) -> LayeredConfigStore:
        """Create a store honoring priority: ``cli_config_dir`` > ``env_var`` > ``<parent>/<local_dir_name>``."""
        repo = Path(repo_dir).resolve()
        if cli_config_dir is not None and str(cli_config_dir).strip():
            user = _expand_dir(cli_config_dir)
        elif env_var and os.environ.get(env_var, "").strip():
            user = _expand_dir(os.environ[env_var].strip())
        else:
            user = (repo.parent / local_dir_name).resolve()
        return cls(repo_dir=repo, user_dir=user, local_dir_name=local_dir_name)

    @classmethod
    def single_dir(cls, configs_dir: Path | str) -> LayeredConfigStore:
        """Direct single-directory store where ``repo_dir == user_dir``."""
        p = Path(configs_dir).resolve()
        return cls(repo_dir=p, user_dir=p)

    @property
    def is_direct_repo_mode(self) -> bool:
        """True when ``user_dir`` points directly to ``repo_dir``."""
        return self.user_dir == self.repo_dir

    def ensure_user_dir(self) -> Path:
        """Create ``user_dir`` if it does not yet exist and return it."""
        self.user_dir.mkdir(parents=True, exist_ok=True)
        return self.user_dir

    @staticmethod
    def _norm_rel(rel_path: str | Path) -> Path:
        p = Path(rel_path)
        if p.is_absolute():
            raise ValueError(f"Expected relative config path, got absolute: {rel_path}")
        return p

    def user_path(self, rel_path: str | Path) -> Path:
        return self.user_dir / self._norm_rel(rel_path)

    def repo_path(self, rel_path: str | Path) -> Path:
        return self.repo_dir / self._norm_rel(rel_path)

    def read_path(self, rel_path: str | Path) -> Path:
        """Return ``user_dir/<rel>`` if it exists, else ``repo_dir/<rel>`` if it exists, else ``user_dir/<rel>``."""
        rel = self._norm_rel(rel_path)
        u = self.user_dir / rel
        if u.exists():
            return u
        r = self.repo_dir / rel
        if r.exists():
            return r
        return u

    def read_pair(self, rel_path: str | Path) -> tuple[Path | None, Path | None]:
        """Return ``(repo_path_if_exists, user_path_if_exists)`` for two-layer merging."""
        rel = self._norm_rel(rel_path)
        r = self.repo_dir / rel
        if self.is_direct_repo_mode:
            return (r if r.exists() else None, None)
        u = self.user_dir / rel
        return (r if r.exists() else None, u if u.exists() else None)

    def read_merged_toml(self, rel_path: str | Path) -> dict[str, Any]:
        """Read and deep-merge ``repo_dir/<rel>`` with ``user_dir/<rel>``."""
        repo_p, user_p = self.read_pair(rel_path)
        base = read_toml_dict(repo_p) if repo_p is not None else {}
        over = read_toml_dict(user_p) if user_p is not None else {}
        return deep_merge_dicts(base, over)

    def write_path(self, rel_path: str | Path) -> Path:
        """Always return the writable path in ``user_dir``."""
        return self.user_dir / self._norm_rel(rel_path)

    def rel_path(self, path: Path | str) -> str:
        """Convert an absolute path inside ``user_dir`` or ``repo_dir`` to a POSIX relative path."""
        resolved = Path(path).resolve()
        for root in (self.user_dir, self.repo_dir):
            try:
                return resolved.relative_to(root).as_posix()
            except ValueError:
                continue
        raise ValueError(f"{resolved} is outside both {self.user_dir} and {self.repo_dir}")

    def is_overridden(self, rel_path: str | Path) -> bool:
        """True when a local override exists in ``user_dir`` (and not in direct repo mode)."""
        if self.is_direct_repo_mode:
            return False
        return self.user_path(rel_path).exists()

    def has_repo_default(self, rel_path: str | Path) -> bool:
        return self.repo_path(rel_path).exists()

    def source_kind(self, rel_path: str | Path) -> str:
        """Return one of: ``'direct'``, ``'override'``, ``'local_only'``, ``'default'``, ``'missing'``."""
        if self.is_direct_repo_mode:
            return "direct" if self.repo_path(rel_path).exists() else "missing"
        in_user = self.user_path(rel_path).exists()
        in_repo = self.repo_path(rel_path).exists()
        if in_user and in_repo:
            return "override"
        if in_user:
            return "local_only"
        if in_repo:
            return "default"
        return "missing"

    def source_label(self, rel_path: str | Path, *, lang: str | None = None) -> str:
        tr = _cs_tr(lang)
        return tr[self.source_kind(rel_path)]

    def list_toml_files(
        self,
        *,
        subdir: str = "",
        recursive: bool = False,
        exclude_names: Collection[str] | None = None,
    ) -> list[tuple[str, Path]]:
        """Merge ``*.toml`` files from ``repo_dir`` and ``user_dir`` (``user_dir`` wins on collision)."""
        excl = {n.lower() for n in (exclude_names or ())}
        merged: dict[str, Path] = {}

        roots = [self.repo_dir] if self.is_direct_repo_mode else [self.repo_dir, self.user_dir]
        for root in roots:
            base = (root / subdir) if subdir else root
            if not base.exists():
                continue
            iterator = base.rglob("*.toml") if recursive else base.glob("*.toml")
            for p in iterator:
                if not p.is_file() or p.name.lower() in excl:
                    continue
                rel = p.relative_to(root).as_posix()
                merged[rel] = p.resolve()

        return sorted(merged.items(), key=lambda kv: kv[0].lower())

    def reset_to_default(self, rel_path: str | Path, *, lang: str | None = None) -> tuple[bool, str]:
        """Delete the local override file so reading falls back to ``repo_dir``."""
        tr = _cs_tr(lang)
        rel = self._norm_rel(rel_path)
        if self.is_direct_repo_mode:
            return False, tr["reset_direct"]
        u = self.user_dir / rel
        r = self.repo_dir / rel
        if not r.exists():
            return False, tr["reset_no_repo"].format(rel=rel.as_posix())
        if not u.exists():
            return False, tr["reset_already"].format(rel=rel.as_posix())
        try:
            u.unlink()
        except OSError as exc:
            return False, tr["reset_err"].format(exc=exc)
        return True, tr["reset_ok"].format(rel=rel.as_posix())

    def sync_to_repo(self, rel_path: str | Path, *, lang: str | None = None) -> tuple[bool, str]:
        """Copy the local override file back into ``repo_dir``."""
        tr = _cs_tr(lang)
        rel = self._norm_rel(rel_path)
        if self.is_direct_repo_mode:
            return False, tr["sync_direct"]
        u = self.user_dir / rel
        if not u.exists():
            return False, tr["sync_no_local"].format(rel=rel.as_posix())
        r = self.repo_dir / rel
        try:
            r.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(u, r)
        except OSError as exc:
            return False, tr["sync_err"].format(exc=exc)
        return True, tr["sync_ok"].format(rel=rel.as_posix())

    def display_user_dir(self) -> str:
        """Human-readable label for the active user config directory."""
        try:
            return self.user_dir.relative_to(self.repo_dir.parent).as_posix()
        except ValueError:
            return str(self.user_dir)
