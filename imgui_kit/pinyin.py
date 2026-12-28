"""Cached fuzzy text & Chinese pinyin (full, initials, fuzzy-pinyin) matcher.

Zero hard dependencies: uses ``pypinyin`` when installed, and transparently
degrades to smart fuzzy/substring matching when ``pypinyin`` is absent.
"""

from __future__ import annotations

from functools import lru_cache
import re

try:
    from pypinyin import Style, lazy_pinyin
except Exception:  # pragma: no cover
    lazy_pinyin = None  # type: ignore[assignment]
    Style = None  # type: ignore[assignment]

_SEPARATORS = " _-.:/\\()[]{}+*&|<>="
MIN_SCORE = 30

_HAS_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_ASCII_QUERY_RE = re.compile(r"^[a-z0-9\s]+$")
_FUZZY_FINAL_G_RE = re.compile(r"([aei]n)g(?![aeiou])")


def _word_starts(text: str) -> set[int]:
    """Indexes that start a word: position 0, after a separator, or camelCase hump."""
    starts = {0}
    for i in range(1, len(text)):
        ch = text[i]
        prev = text[i - 1]
        if prev in _SEPARATORS:
            starts.add(i)
        elif ch.isupper() and prev.islower():
            starts.add(i)
        elif ch.isdigit() and not prev.isdigit():
            starts.add(i)
    return starts


def _score_one(token: str, text: str) -> int:
    """Score one query token against one text (0 = no match, up to 100)."""
    if not token or not text:
        return 0

    haystack = text.lower()
    needle = token.lower()
    starts = _word_starts(text)
    n = len(haystack)

    # 1) Contiguous substring hit
    pos = haystack.find(needle)
    if pos >= 0:
        length_bonus = 0
        if n - len(needle) < 5:
            length_bonus = 20
        elif n - len(needle) < 10:
            length_bonus = 10
        boundary = 10 if pos in starts else 0
        prefix = 15 if pos == 0 else 0
        tail = 5 if len(needle) == n else 0
        score = 55 + len(needle) * 4 + length_bonus + boundary + prefix + tail
        return min(100, score)

    # 2) Subsequence hit with word-boundary preference
    idxs: list[int] = []
    cursor = 0
    for ch in needle:
        i = haystack.find(ch, cursor)
        if i < 0:
            return 0
        stop = min(n, i + 10)
        for j in range(i, stop):
            if haystack[j] == ch and j in starts:
                i = j
                break
        idxs.append(i)
        cursor = i + 1

    span = idxs[-1] - idxs[0] + 1
    gaps = span - len(needle)
    runs = sum(1 for a, b in zip(idxs, idxs[1:]) if b == a + 1)
    boundary_hits = sum(1 for i in idxs if i in starts)

    density = 100.0 * (len(needle) + 1) / ((1 + idxs[0]) + (span + 1))
    score = (
        density * 0.55
        + boundary_hits * 7
        + runs * 5
        + (12 if idxs[0] in starts else 0)
        - gaps * 2
    )
    if score <= 0:
        return 0
    alignment = boundary_hits / len(needle)
    score *= 0.65 + 0.35 * alignment
    return min(95, int(score))


def match_score(query: str, text: str) -> int:
    """Score a (possibly multi-token) query against a single text (0..100)."""
    q = (query or "").strip()
    if not q:
        return 0
    tokens = q.split()
    if len(tokens) == 1:
        return _score_one(tokens[0], text)
    scores = [_score_one(t, text) for t in tokens]
    if any(s == 0 for s in scores):
        return 0
    return min(scores)


def _fuzzy_syllable(syl: str) -> str:
    """Normalize a single lowercase pinyin syllable with common Chinese fuzzy rules."""
    s = syl
    if s.startswith("zh"):
        s = "z" + s[2:]
    elif s.startswith("ch"):
        s = "c" + s[2:]
    elif s.startswith("sh"):
        s = "s" + s[2:]
    elif s.startswith("n"):
        s = "l" + s[1:]
    elif s.startswith("r"):
        s = "l" + s[1:]
    elif s.startswith("h"):
        s = "f" + s[1:]

    if s.endswith("ang"):
        s = s[:-1]
    elif s.endswith("eng"):
        s = s[:-1]
    elif s.endswith("ing"):
        s = s[:-1]
    return s


def _fuzzy_query(q: str) -> str:
    """Apply global fuzzy normalization to a continuous ASCII query string."""
    s = q.lower().replace(" ", "")
    s = s.replace("zh", "z").replace("ch", "c").replace("sh", "s")
    s = s.replace("ang", "an").replace("eng", "en").replace("ing", "in")
    return s


def _fuzzy_query_candidates(q: str) -> list[tuple[str, float]]:
    """Return ``[(normalized_query, weight), ...]`` for ambiguous cross-syllable ``[aei]ng + vowel`` splits.

    - Candidate 1 (weight 0.90): only reduces ``ang/eng/ing`` when NOT followed by a vowel,
      preserving syllable-initial ``g`` (e.g. ``wange`` -> ``wange``, ``wangge`` -> ``wange``).
    - Candidate 2 (weight 0.88): global ``ang/eng/ing -> an/en/in`` reduction so valid splits
      like ``wang+e`` ("网额") or ``shang+an`` ("商案") also match, slightly behind Candidate 1 on ties.
    """
    base = q.lower().replace(" ", "")
    base = base.replace("zh", "z").replace("ch", "c").replace("sh", "s")
    if not base:
        return []
    cand1 = _FUZZY_FINAL_G_RE.sub(r"\1", base)
    cand2 = base.replace("ang", "an").replace("eng", "en").replace("ing", "in")
    if cand2 == cand1:
        return [(cand1, 0.90)]
    return [(cand1, 0.90), (cand2, 0.88)]


@lru_cache(maxsize=4096)
def _pinyin_forms(text: str) -> tuple[str, str, str, str]:
    """Return ``(full_py, initials, fuzzy_py, fuzzy_initials)`` for a Chinese-containing string."""
    if lazy_pinyin is None or not text or not _HAS_CJK_RE.search(text):
        return "", "", "", ""
    syls = [s.lower() for s in lazy_pinyin(text, style=Style.NORMAL, errors="default") if s.strip()]
    if not syls:
        return "", "", "", ""
    full_py = "".join(syls)
    initials = "".join(s[0] for s in syls if s)
    fuzzy_syls = [_fuzzy_syllable(s) for s in syls]
    fuzzy_py = "".join(fuzzy_syls)
    fuzzy_initials = "".join(s[0] for s in fuzzy_syls if s)
    return full_py, initials, fuzzy_py, fuzzy_initials


def fuzzy_pinyin_score(query: str, text: str) -> int:
    """Match ``query`` against ``text`` with direct fuzzy match + Chinese full/initials/fuzzy pinyin.

    Returns an integer score in ``0..100`` (``>= MIN_SCORE`` indicates a good match).
    When ``pypinyin`` is not installed, gracefully falls back to ``match_score(query, text)``.
    """
    best = match_score(query, text)
    if best >= 98 or lazy_pinyin is None:
        return best

    q_low = (query or "").strip().lower()
    if not q_low or not _ASCII_QUERY_RE.match(q_low):
        return best
    if not _HAS_CJK_RE.search(text):
        return best

    full_py, initials, fuzzy_py, fuzzy_initials = _pinyin_forms(text)
    if not full_py:
        return best

    q_compact = q_low.replace(" ", "")

    # 1. Exact/substring match on pinyin initials (e.g. "sb" -> "鼠标")
    if initials and q_compact in initials:
        sc = 92 if initials.startswith(q_compact) else 86
        if sc > best:
            best = sc

    # 2. Match on full pinyin (e.g. "shubiao" -> "鼠标")
    s_full = match_score(q_compact, full_py)
    if s_full >= MIN_SCORE:
        s_full = max(MIN_SCORE, int(s_full * 0.94))
        if s_full > best:
            best = s_full

    # 3. Fuzzy pinyin match with dual candidates for cross-syllable [aei]ng + vowel
    for fq, weight in _fuzzy_query_candidates(q_compact):
        if fuzzy_initials and fq in fuzzy_initials:
            if weight >= 0.90:
                sc = 88 if fuzzy_initials.startswith(fq) else 82
            else:
                sc = 86 if fuzzy_initials.startswith(fq) else 80
            if sc > best:
                best = sc
        s_fpy = match_score(fq, fuzzy_py)
        if s_fpy >= MIN_SCORE:
            s_fpy = max(MIN_SCORE, int(s_fpy * weight))
            if s_fpy > best:
                best = s_fpy

    return best
