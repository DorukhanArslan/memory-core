"""Bootstrap context budget, truncation and truncation reports.

Port of OpenClaw at the parity pin v2026.9.6:
``src/agents/embedded-agent-helpers/bootstrap.ts`` (``buildBootstrapContextFiles``,
``trimBootstrapContent``, ``trimAgentsBootstrapContent``, ``buildAgentsPolicyDigest``,
``clampToBudget``, the fixed ``USER_BOOTSTRAP_MAX_CHARS`` cap of 28630a9a650 #114819 and the
Traditional Chinese digest markers of dfc9678a516 #142915), ``src/agents/bootstrap-budget.ts``
(injection stats, budget analysis with ``effectiveFileLimit``, dae1aea7117 #136967, and the
compact truncation notice) and ``src/agents/bootstrap-budget-warning.ts`` (prompt warning lines
and signatures). All lengths are UTF-16 code units. Head and tail slices are surrogate-safe
(``sliceUtf16Safe``), like the final clamp. The numbers and keyword sets come from
``memory_core/bootstrap/_bootstrap_constants.py``, generated from the tag by
``scripts/extract_upstream_constants.py``.

``appendBootstrapPromptWarning`` is gone upstream (0b450013ea0, #130325: the truncation notice
goes into the system prompt as ``## Bootstrap Context Notice``), and so is its port.

Caller-supplied personal ``USER.md`` overlays are kept whole or skipped instead of
truncated (``personalUser``). Authenticated overlay discovery is not ported.
"""

from __future__ import annotations

import hashlib
import math
import re
from functools import cmp_to_key
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, ClassVar, Literal

from memory_core.bootstrap._bootstrap_constants import (
    AGENTS_POLICY_DIGEST_MAX_LINE_CHARS,
    AGENTS_POLICY_DIGEST_RATIO,
    AGENTS_POLICY_HEAD_RATIO,
    AGENTS_POLICY_TAIL_RATIO,
    BOOTSTRAP_HEAD_RATIO,
    BOOTSTRAP_TAIL_RATIO,
    DEFAULT_BOOTSTRAP_MAX_CHARS,
    DEFAULT_BOOTSTRAP_NEAR_LIMIT_RATIO,
    DEFAULT_BOOTSTRAP_PROMPT_WARNING_MAX_FILES,
    DEFAULT_BOOTSTRAP_PROMPT_WARNING_SIGNATURE_HISTORY_MAX,
    DEFAULT_BOOTSTRAP_TOTAL_MAX_CHARS,
    MIN_BOOTSTRAP_FILE_BUDGET_CHARS,
    MIN_BOOTSTRAP_TRIMMED_CONTENT_CHARS,
    POLICY_DIGEST_HIGH_PRIORITY_KEYWORDS,
    POLICY_DIGEST_HIGH_PRIORITY_UNBOUNDED_KEYWORDS,
    POLICY_DIGEST_KEYWORDS,
    POLICY_DIGEST_UNBOUNDED_KEYWORDS,
    USER_BOOTSTRAP_MAX_CHARS,
)
from memory_core.bootstrap._js import (
    JS_IU_WORD_CLASS,
    JS_NON_SPACE,
    JS_SPACE,
    js_iu_keyword_pattern,
    js_json_stringify,
    js_utf8_encode,
    js_trim,
    js_trim_end,
    locale_compare,
    slice_utf16_safe,
    truncate_utf16_safe,
    utf16_len,
)
from memory_core.bootstrap.files import WorkspaceBootstrapFile
from memory_core.config import DECEMBER_VERSIONS, OpenClawVersion
from memory_core.runtime_identity import MEMORY_CORE_RUNTIME_IDENTITY, RuntimeIdentity

__all__ = [
    "AGENTS_POLICY_DIGEST_MAX_LINE_CHARS",
    "AGENTS_POLICY_DIGEST_RATIO",
    "AGENTS_POLICY_HEAD_RATIO",
    "AGENTS_POLICY_TAIL_RATIO",
    "BOOTSTRAP_HEAD_RATIO",
    "BOOTSTRAP_TAIL_RATIO",
    "DEFAULT_BOOTSTRAP_MAX_CHARS",
    "DEFAULT_BOOTSTRAP_NEAR_LIMIT_RATIO",
    "DEFAULT_BOOTSTRAP_PROMPT_WARNING_MAX_FILES",
    "DEFAULT_BOOTSTRAP_PROMPT_WARNING_SIGNATURE_HISTORY_MAX",
    "DEFAULT_BOOTSTRAP_TOTAL_MAX_CHARS",
    "MIN_BOOTSTRAP_FILE_BUDGET_CHARS",
    "MIN_BOOTSTRAP_TRIMMED_CONTENT_CHARS",
    "USER_BOOTSTRAP_MAX_CHARS",
]

DEFAULT_BOOTSTRAP_PROMPT_TRUNCATION_WARNING_MODE = "always"
AGENTS_BOOTSTRAP_FILENAME = "AGENTS.md"
USER_BOOTSTRAP_FILENAME = "USER.md"

BOOTSTRAP_TRUNCATION_NOTICE_LINES = (
    "[Bootstrap truncation warning]",
    "Some workspace bootstrap files were truncated before Project Context injection.",
    "Treat Project Context as partial and read the relevant files directly if details seem missing.",
)
USER_BOOTSTRAP_FIXED_CAP_LINE = (
    f"USER.md has a fixed {USER_BOOTSTRAP_MAX_CHARS}-character bootstrap cap; keep it compact."
)

BootstrapPromptWarningMode = Literal["off", "once", "always"]
BootstrapTruncationCause = Literal["per-file-limit", "total-limit"]


@dataclass(frozen=True)
class ContextFile:
    """One injected Project Context file (upstream ``EmbeddedContextFile``)."""

    path: str
    content: str
    personal_user: bool = False


@dataclass(frozen=True)
class TrimBootstrapResult:
    content: str
    truncated: bool
    max_chars: int
    original_length: int


# --- AGENTS.md policy digest (bootstrap.ts buildAgentsPolicyDigest) ----------------------

_POLICY_STRUCTURE_RE = re.compile(
    rf"^(?:#{{1,6}}|{JS_SPACE}*[-*+]|{JS_SPACE}*[0-9]+[.)]){JS_SPACE}+{JS_NON_SPACE}"
)
# Kept under the pin-era names for callers and the source check.
_POLICY_KEYWORDS = POLICY_DIGEST_KEYWORDS
_HIGH_PRIORITY_KEYWORDS = POLICY_DIGEST_HIGH_PRIORITY_KEYWORDS


def _keyword_regex(keywords: Iterable[str], unbounded: Iterable[str]) -> re.Pattern[str]:
    # JavaScript /\b(?:...)\b|(?:...)/iu: every bounded keyword starts and ends with a word
    # character, so \b reduces to "no /iu word character" on the outer side; the second group
    # (CJK prohibition terms, a red-circle emoji) has no case folding and no boundary.
    alternation = "|".join(js_iu_keyword_pattern(keyword) for keyword in keywords)
    bounded = rf"(?<![{JS_IU_WORD_CLASS}])(?:{alternation})(?![{JS_IU_WORD_CLASS}])"
    extra = "|".join(re.escape(keyword) for keyword in unbounded)
    return re.compile(f"{bounded}|(?:{extra})" if extra else bounded)


_POLICY_KEYWORD_RE = _keyword_regex(POLICY_DIGEST_KEYWORDS, POLICY_DIGEST_UNBOUNDED_KEYWORDS)
_HIGH_PRIORITY_RE = _keyword_regex(
    POLICY_DIGEST_HIGH_PRIORITY_KEYWORDS, POLICY_DIGEST_HIGH_PRIORITY_UNBOUNDED_KEYWORDS
)
_JS_WHITESPACE_RUN_RE = re.compile(f"{JS_SPACE}+")
_LINE_SPLIT_RE = re.compile(r"\r?\n")
_FENCE_RE = re.compile(f"^{JS_SPACE}*(?:`{{3,}}|~{{3,}})")


def _is_agents_bootstrap_file(file_name: str | None) -> bool:
    return file_name is not None and file_name.lower() == AGENTS_BOOTSTRAP_FILENAME.lower()


def _is_user_bootstrap_file(file_name: str | None) -> bool:
    return file_name is not None and file_name.lower() == USER_BOOTSTRAP_FILENAME.lower()


def _is_policy_digest_candidate(line: str) -> bool:
    if _POLICY_STRUCTURE_RE.search(line):
        return True
    return _POLICY_KEYWORD_RE.search(line) is not None


def _normalize_policy_digest_line(line: str) -> str:
    normalized = _JS_WHITESPACE_RUN_RE.sub(" ", js_trim(line))
    if utf16_len(normalized) <= AGENTS_POLICY_DIGEST_MAX_LINE_CHARS:
        return normalized
    return f"{truncate_utf16_safe(normalized, AGENTS_POLICY_DIGEST_MAX_LINE_CHARS - 1)}…"


@dataclass(frozen=True)
class _PolicyDigestCandidate:
    text: str
    high_priority: bool


@dataclass(frozen=True)
class _PolicyDigest:
    text: str
    omitted_lines: int


def _policy_digest_candidates(content: str) -> list[_PolicyDigestCandidate]:
    """Source-ordered candidates; a candidate carries the prose line right above it.

    The framing prose and its candidate are one indivisible text unit; empty lines and code
    fences break the framing (``trimAgentsBootstrapContent``).
    """
    candidates: list[_PolicyDigestCandidate] = []
    last_prose: str | None = None
    for source_line in _LINE_SPLIT_RE.split(content):
        line = _normalize_policy_digest_line(source_line)
        if not line:
            last_prose = None
            continue
        if _FENCE_RE.match(line):
            last_prose = None
        elif _is_policy_digest_candidate(line):
            candidates.append(
                _PolicyDigestCandidate(
                    line if last_prose is None else f"{last_prose}\n{line}",
                    _HIGH_PRIORITY_RE.search(line) is not None,
                )
            )
            last_prose = None
        else:
            last_prose = line
    return candidates


def _build_agents_policy_digest(
    candidates: Sequence[_PolicyDigestCandidate], budget: int
) -> _PolicyDigest:
    if budget <= 0:
        return _PolicyDigest("", 0)
    selected: set[int] = set()
    used = 0

    def try_select(index: int) -> None:
        nonlocal used
        separator_chars = 1 if selected else 0
        length = utf16_len(candidates[index].text)
        if used + separator_chars + length > budget:
            return
        selected.add(index)
        used += separator_chars + length

    for index, candidate in enumerate(candidates):
        if candidate.high_priority:
            try_select(index)
    for index in range(len(candidates)):
        if index not in selected:
            try_select(index)
    lines = [candidate.text for index, candidate in enumerate(candidates) if index in selected]
    return _PolicyDigest("\n".join(lines), max(0, len(candidates) - len(selected)))


def _trim_agents_bootstrap_content(content: str, max_chars: int) -> TrimBootstrapResult:
    trimmed = js_trim_end(content)
    total = utf16_len(trimmed)
    if total <= max_chars:
        return TrimBootstrapResult(trimmed, False, max_chars, total)

    head_chars = math.floor(max_chars * AGENTS_POLICY_HEAD_RATIO)
    tail_chars = math.floor(max_chars * AGENTS_POLICY_TAIL_RATIO)
    digest_budget = math.floor(max_chars * AGENTS_POLICY_DIGEST_RATIO)
    candidates = _policy_digest_candidates(trimmed) if digest_budget > 0 else []
    digest = _build_agents_policy_digest(candidates, digest_budget)

    def render() -> str:
        parts = [
            slice_utf16_safe(trimmed, 0, head_chars),
            f"[...truncated, read {AGENTS_BOOTSTRAP_FILENAME} for full content...]",
            "[Policy digest from AGENTS.md]" if digest.text else "",
            digest.text,
            f"[...{digest.omitted_lines} more policy lines omitted...]"
            if digest.omitted_lines > 0
            else "",
            f"…(truncated {AGENTS_BOOTSTRAP_FILENAME}: kept {head_chars}+policy "
            f"{utf16_len(digest.text)}+{tail_chars} chars of {total})…",
            slice_utf16_safe(trimmed, -tail_chars) if tail_chars > 0 else "",
        ]
        return "\n".join(part for part in parts if part)

    rendered = render()
    while utf16_len(rendered) > max_chars and (tail_chars > 0 or head_chars > 1 or digest_budget > 0):
        overflow = utf16_len(rendered) - max_chars
        if tail_chars > 0:
            tail_chars = max(0, tail_chars - overflow)
        elif head_chars > 1:
            head_chars = max(1, head_chars - overflow)
        else:
            digest_budget = max(0, digest_budget - overflow)
            digest = _build_agents_policy_digest(candidates, digest_budget)
        rendered = render()

    if utf16_len(rendered) > max_chars:
        rendered = truncate_utf16_safe(rendered, max_chars)
    return TrimBootstrapResult(rendered, True, max_chars, total)


# --- generic truncation (bootstrap.ts trimBootstrapContent) ------------------------


def trim_bootstrap_content(content: str, file_name: str, max_chars: int) -> TrimBootstrapResult:
    """Port of ``trimBootstrapContent``: trimEnd, then 75/25 head/tail truncation."""
    trimmed = js_trim_end(content)
    total = utf16_len(trimmed)
    if total <= max_chars:
        return TrimBootstrapResult(trimmed, False, max_chars, total)
    if _is_agents_bootstrap_file(file_name):
        return _trim_agents_bootstrap_content(content, max_chars)

    def full_marker(head: int, tail: int) -> str:
        return "\n".join(
            [
                "",
                f"[...truncated, read {file_name} for full content...]",
                f"…(truncated {file_name}: kept {head}+{tail} chars of {total})…",
                "",
            ]
        )

    def compact_marker(head: int, tail: int) -> str:
        return f"[…truncated {head}+{tail}/{total}]"

    def separator_chars(head: int, tail: int, marker: str) -> int:
        return (int(head > 0) + int(tail > 0)) if "\n" in marker else 0

    probe = full_marker(0, 0)
    full_budget = max_chars - utf16_len(probe) - separator_chars(1, 1, probe)
    marker_template: Callable[[int, int], str] = (
        full_marker if full_budget >= MIN_BOOTSTRAP_TRIMMED_CONTENT_CHARS else compact_marker
    )

    head_chars = 0
    tail_chars = 0
    marker = marker_template(head_chars, tail_chars)
    for _ in range(3):
        content_budget = max(
            0, max_chars - utf16_len(marker) - separator_chars(head_chars, tail_chars, marker)
        )
        next_head = math.floor(content_budget * BOOTSTRAP_HEAD_RATIO)
        next_tail = math.floor(content_budget * BOOTSTRAP_TAIL_RATIO)
        next_marker = marker_template(next_head, next_tail)
        if (
            next_head == head_chars
            and next_tail == tail_chars
            and utf16_len(next_marker) == utf16_len(marker)
        ):
            break
        head_chars, tail_chars, marker = next_head, next_tail, next_marker

    def rendered_length() -> int:
        return (
            head_chars
            + tail_chars
            + utf16_len(marker)
            + separator_chars(head_chars, tail_chars, marker)
        )

    while rendered_length() > max_chars and (tail_chars > 0 or head_chars > 0):
        overflow = rendered_length() - max_chars
        if tail_chars > 0:
            tail_chars = max(0, tail_chars - overflow)
        else:
            head_chars = max(0, head_chars - overflow)
        marker = marker_template(head_chars, tail_chars)

    if head_chars == 0 and tail_chars == 0 and total > 0:
        single_marker = marker_template(1, 0)
        if 1 + utf16_len(single_marker) + separator_chars(1, 0, single_marker) <= max_chars:
            head_chars = 1
            marker = single_marker

    head = slice_utf16_safe(trimmed, 0, head_chars)
    tail = slice_utf16_safe(trimmed, -tail_chars) if tail_chars > 0 else ""
    joiner = "\n" if "\n" in marker else ""
    rendered = joiner.join(part for part in (head, marker, tail) if part)
    if utf16_len(rendered) > max_chars:
        rendered = truncate_utf16_safe(rendered, max_chars)
    return TrimBootstrapResult(rendered, True, max_chars, total)


def clamp_to_budget(content: str, budget: int) -> str:
    """Port of ``clampToBudget`` (bootstrap.ts)."""
    if budget <= 0:
        return ""
    if utf16_len(content) <= budget:
        return content
    if budget <= 3:
        return truncate_utf16_safe(content, budget)
    return f"{truncate_utf16_safe(content, budget - 1)}…"


def resolve_bootstrap_char_limit(value: object, default: int) -> int:
    """Port of ``resolveBootstrapMaxChars`` / ``resolveBootstrapTotalMaxChars``.

    ``bootstrap.ts resolveBootstrapCharLimit``: a finite number above 0 is floored; anything else
    (``None``, 0, a negative value, NaN, infinity, a non-number) falls back to
    ``default``. Upstream reads the value from agent config; hosts pass it here.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    if not math.isfinite(value) or value <= 0:
        return default
    return math.floor(value)


@dataclass(frozen=True)
class BootstrapContextFilesResult:
    files: tuple[ContextFile, ...]
    warnings: tuple[str, ...]


# The December original emits a file truncation log once per path, content and limit in the process.
_warned_truncations: set[tuple[str, bytes, int]] = set()
_warning_lock = Lock()


def _first_truncation(path: str, content: str, limit: int) -> bool:
    key = (path, hashlib.sha256(js_utf8_encode(content)).digest(), limit)
    with _warning_lock:
        if key in _warned_truncations:
            return False
        _warned_truncations.add(key)
    return True


def build_bootstrap_context_files(
    files: Sequence[WorkspaceBootstrapFile],
    *,
    max_chars: int = DEFAULT_BOOTSTRAP_MAX_CHARS,
    total_max_chars: int | None = None,
    openclaw_version: OpenClawVersion = "v2026.9.9",
) -> BootstrapContextFilesResult:
    """Port of ``buildBootstrapContextFiles`` (bootstrap.ts).

    Files are consumed in the given (load) order against a per-file cap and a
    shared total budget. USER.md (any case) is capped at ``min(max_chars, 4000)``
    (``USER_BOOTSTRAP_MAX_CHARS``). ``total_max_chars=None`` means
    ``max(max_chars, 60000)`` like upstream's option default.
    """
    total = max(
        1,
        math.floor(
            total_max_chars
            if total_max_chars is not None
            else max(max_chars, DEFAULT_BOOTSTRAP_TOTAL_MAX_CHARS)
        ),
    )
    remaining = total
    warnings: list[str] = []
    result: list[ContextFile] = []
    for file in files:
        if remaining <= 0:
            break
        path_value = js_trim(file.path) if isinstance(file.path, str) else ""
        if not path_value:
            warnings.append(
                f'skipping bootstrap file "{file.name}" — missing or invalid "path" field '
                '(hook may have used "filePath" instead)'
            )
            continue
        if file.missing:
            capped = clamp_to_budget(f"[MISSING] Expected at: {path_value}", remaining)
            if not capped:
                break
            remaining = max(0, remaining - utf16_len(capped))
            result.append(ContextFile(path_value, capped))
            continue
        if remaining < MIN_BOOTSTRAP_FILE_BUDGET_CHARS:
            warnings.append(
                f"remaining bootstrap budget is {remaining} chars "
                f"(<{MIN_BOOTSTRAP_FILE_BUDGET_CHARS}); skipping additional bootstrap files"
            )
            break
        file_budget = (
            min(max_chars, USER_BOOTSTRAP_MAX_CHARS) if _is_user_bootstrap_file(file.name) else max_chars
        )
        file_max_chars = max(1, min(file_budget, remaining))
        # Cutting a personal directive can change its meaning. Keep shared defaults
        # and leave this file's budget available for subsequent bootstrap files.
        if file.personal_user and utf16_len(js_trim_end(file.content or "")) > file_max_chars:
            warnings.append("Personal USER.md exceeds the bootstrap budget; using shared defaults.")
            continue
        trimmed = trim_bootstrap_content(file.content or "", file.name, file_max_chars)
        within_budget = clamp_to_budget(trimmed.content, remaining)
        if not within_budget:
            continue
        truncated = trimmed.truncated or utf16_len(within_budget) < utf16_len(trimmed.content)
        if truncated and (openclaw_version not in DECEMBER_VERSIONS or _first_truncation(path_value, file.content or "", file_max_chars)):
            warnings.append(
                f"workspace bootstrap file {file.name} is {trimmed.original_length} chars "
                f"(limit {trimmed.max_chars}); truncating in injected context"
            )
        remaining = max(0, remaining - utf16_len(within_budget))
        result.append(ContextFile(path_value, within_budget, personal_user=file.personal_user))
    return BootstrapContextFilesResult(tuple(result), tuple(warnings))


# --- bootstrap-budget.ts ----------------------------------------------------


@dataclass(frozen=True)
class BootstrapInjectionStat:
    name: str
    path: str
    missing: bool
    raw_chars: int
    injected_chars: int
    truncated: bool

    def to_openclaw_report(self) -> dict[str, Any]:
        result: dict[str, Any] = {"name": self.name, "path": self.path, "missing": self.missing, "rawChars": self.raw_chars,
                  "injectedChars": self.injected_chars, "truncated": self.truncated}
        origin = getattr(self, "origin", None)
        if origin is not None:
            result["origin"] = origin.copy()
        return result


@dataclass(frozen=True)
class BootstrapAnalyzedFile(BootstrapInjectionStat):
    effective_file_limit: int
    near_limit: bool
    causes: tuple[BootstrapTruncationCause, ...]

    def to_openclaw_report(self) -> dict[str, Any]:
        return {**super().to_openclaw_report(), "effectiveFileLimit": self.effective_file_limit,
                "nearLimit": self.near_limit, "causes": list(self.causes)}


@dataclass(frozen=True, kw_only=True)
class _SourcedInjectionStat(BootstrapInjectionStat):
    origin: dict[str, str]


@dataclass(frozen=True, kw_only=True)
class _SourcedAnalyzedFile(BootstrapAnalyzedFile):
    origin: dict[str, str]


@dataclass(frozen=True)
class BootstrapBudgetAnalysis:
    files: tuple[BootstrapAnalyzedFile, ...]
    truncated_files: tuple[BootstrapAnalyzedFile, ...]
    near_limit_files: tuple[BootstrapAnalyzedFile, ...]
    total_near_limit: bool
    has_truncation: bool
    raw_chars: int
    injected_chars: int
    truncated_chars: int
    bootstrap_max_chars: int
    bootstrap_total_max_chars: int
    near_limit_ratio: float
    openclaw_version: ClassVar[OpenClawVersion] = "v2026.9.9"

    def to_openclaw_report(self) -> dict[str, Any]:
        """Return the selected release's public budget diagnosis, including its exact totals."""
        totals: dict[str, int | float] = {"rawChars": self.raw_chars, "injectedChars": self.injected_chars,
                  "bootstrapMaxChars": self.bootstrap_max_chars, "bootstrapTotalMaxChars": self.bootstrap_total_max_chars}
        report: dict[str, Any] = {
            "truncatedFiles": [file.to_openclaw_report() for file in self.truncated_files],
            "nearLimitFiles": [file.to_openclaw_report() for file in self.near_limit_files],
            "totalNearLimit": self.total_near_limit, "hasTruncation": self.has_truncation, "totals": totals,
        }
        if self.openclaw_version == "v2026.9.9":
            report["files"] = [file.to_openclaw_report() for file in self.files]
            totals.update(truncatedChars=self.truncated_chars, nearLimitRatio=self.near_limit_ratio)
        return report


class _DecemberBudgetAnalysis(BootstrapBudgetAnalysis):
    openclaw_version: ClassVar[OpenClawVersion] = "v2026.12.3"


class _December4BudgetAnalysis(BootstrapBudgetAnalysis):
    openclaw_version: ClassVar[OpenClawVersion] = "v2026.12.4"


@dataclass(frozen=True)
class BootstrapPromptWarning:
    signature: str | None
    warning_shown: bool
    lines: tuple[str, ...]
    warning_signatures_seen: tuple[str, ...] = field(default_factory=tuple)


def _posix_basename(value: str) -> str:
    # path.posix.basename: trailing slashes are ignored; "/" yields "".
    return value.rstrip("/").rsplit("/", 1)[-1]


def build_bootstrap_injection_stats(
    bootstrap_files: Sequence[WorkspaceBootstrapFile],
    injected_files: Sequence[ContextFile],
    *,
    openclaw_version: OpenClawVersion = "v2026.9.9",
) -> tuple[BootstrapInjectionStat, ...]:
    """Port of ``buildBootstrapInjectionStats`` (bootstrap-budget.ts).

    Injected content is matched by source path only (basenames can repeat); a file without a
    name is named after its path's basename, or ``bootstrap``.
    """
    injected_by_path: dict[str, str] = {}
    for file in injected_files:
        path_value = js_trim(file.path) if isinstance(file.path, str) else ""
        if path_value:
            injected_by_path.setdefault(path_value, file.content)
    stats: list[BootstrapInjectionStat] = []
    for file in bootstrap_files:
        path_value = js_trim(file.path) if isinstance(file.path, str) else ""
        normalized_path = path_value.replace("\\", "/")
        name = (
            (js_trim(file.name) if isinstance(file.name, str) else "")
            or (_posix_basename(normalized_path) if normalized_path else "")
            or "bootstrap"
        )
        raw_chars = 0 if file.missing else utf16_len(js_trim_end(file.content or ""))
        injected = injected_by_path.get(path_value) if path_value else None
        injected_chars = utf16_len(injected) if injected else 0
        stat = BootstrapInjectionStat(
            name=name,
            path=path_value or name,
            missing=file.missing,
            raw_chars=raw_chars,
            injected_chars=injected_chars,
            truncated=(not file.missing) and injected_chars < raw_chars,
        )
        origin = getattr(file, "origin", None)
        if openclaw_version in DECEMBER_VERSIONS and origin is not None:
            stat = _SourcedInjectionStat(**vars(stat), origin=origin)
        stats.append(stat)
    return tuple(stats)


def _normalize_positive_limit(value: float) -> int:
    if not math.isfinite(value) or value <= 0:
        return 1
    return math.floor(value)


def effective_bootstrap_file_limit(name: str, bootstrap_max_chars: int) -> int:
    """Port of ``effectiveBootstrapFileLimit``: USER.md is capped at 4000."""
    if name.lower() == USER_BOOTSTRAP_FILENAME.lower():
        return min(bootstrap_max_chars, USER_BOOTSTRAP_MAX_CHARS)
    return bootstrap_max_chars


def analyze_bootstrap_budget(
    files: Sequence[BootstrapInjectionStat],
    *,
    bootstrap_max_chars: int,
    bootstrap_total_max_chars: int,
    near_limit_ratio: float | None = None,
    openclaw_version: OpenClawVersion = "v2026.9.9",
) -> BootstrapBudgetAnalysis:
    """Port of ``analyzeBootstrapBudget`` (bootstrap-budget.ts).

    Each file is judged against its effective limit (USER.md: 4000). ``total-limit`` is a cause
    only when the total budget left before the file was below that limit and below the file's
    raw size; missing-file markers consume that budget but stay out of the totals.
    """
    max_chars = _normalize_positive_limit(bootstrap_max_chars)
    total_max = _normalize_positive_limit(bootstrap_total_max_chars)
    ratio = (
        near_limit_ratio
        if openclaw_version not in DECEMBER_VERSIONS and isinstance(near_limit_ratio, int | float)
        and math.isfinite(near_limit_ratio)
        and 0 < near_limit_ratio < 1
        else DEFAULT_BOOTSTRAP_NEAR_LIMIT_RATIO
    )
    raw_chars = 0
    injected_chars = 0
    remaining_total = total_max
    analyzed: list[BootstrapAnalyzedFile] = []
    for file in files:
        effective_limit = effective_bootstrap_file_limit(file.name, max_chars)
        available_total = remaining_total
        remaining_total = max(0, remaining_total - file.injected_chars)
        analyzed_type = _SourcedAnalyzedFile if isinstance(file, _SourcedInjectionStat) else BootstrapAnalyzedFile
        if file.missing:
            analyzed.append(
                analyzed_type(
                    **vars(file), effective_file_limit=effective_limit, near_limit=False, causes=()
                )
            )
            continue
        raw_chars += file.raw_chars
        injected_chars += file.injected_chars
        causes: list[BootstrapTruncationCause] = []
        if file.truncated:
            if file.raw_chars > effective_limit:
                causes.append("per-file-limit")
            if available_total < effective_limit and file.raw_chars > available_total:
                causes.append("total-limit")
        analyzed.append(
            analyzed_type(
                **vars(file),
                effective_file_limit=effective_limit,
                near_limit=file.raw_chars >= math.ceil(effective_limit * ratio),
                causes=tuple(causes),
            )
        )
    truncated_files = tuple(file for file in analyzed if file.truncated)
    analysis_type = {"v2026.12.3": _DecemberBudgetAnalysis, "v2026.12.4": _December4BudgetAnalysis}.get(
        openclaw_version, BootstrapBudgetAnalysis
    )
    return analysis_type(
        files=tuple(analyzed),
        truncated_files=truncated_files,
        near_limit_files=tuple(file for file in analyzed if file.near_limit),
        total_near_limit=injected_chars >= math.ceil(total_max * ratio),
        has_truncation=bool(truncated_files),
        raw_chars=raw_chars,
        injected_chars=injected_chars,
        truncated_chars=max(0, raw_chars - injected_chars),
        bootstrap_max_chars=max_chars,
        bootstrap_total_max_chars=total_max,
        near_limit_ratio=ratio,
    )


def _truncation_signature(analysis: BootstrapBudgetAnalysis) -> str | None:
    if not analysis.has_truncation:
        return None
    files = [
        {
            "path": file.path or file.name,
            "rawChars": file.raw_chars,
            "injectedChars": file.injected_chars,
            "causes": sorted(file.causes),
        }
        for file in analysis.truncated_files
    ]

    def compare(left: dict, right: dict) -> int:
        path_cmp = locale_compare(left["path"], right["path"])
        if path_cmp != 0:
            return path_cmp
        if left["rawChars"] != right["rawChars"]:
            return left["rawChars"] - right["rawChars"]
        if left["injectedChars"] != right["injectedChars"]:
            return left["injectedChars"] - right["injectedChars"]
        return locale_compare("+".join(left["causes"]), "+".join(right["causes"]))

    files.sort(key=cmp_to_key(compare))
    return js_json_stringify(
        {
            "bootstrapMaxChars": analysis.bootstrap_max_chars,
            "bootstrapTotalMaxChars": analysis.bootstrap_total_max_chars,
            "files": files,
        }
    )


def _js_round(value: float) -> int:
    return math.floor(value + 0.5)


def format_bootstrap_truncation_warning_lines(
    analysis: BootstrapBudgetAnalysis,
    *,
    max_files: int | None = None,
    identity: RuntimeIdentity = MEMORY_CORE_RUNTIME_IDENTITY,
    openclaw_version: OpenClawVersion | None = None,
) -> tuple[str, ...]:
    """Port of ``formatBootstrapTruncationWarningLines`` (bootstrap-budget-warning.ts).

    A USER.md cut by its fixed cap gets upstream's "fixed 4000-character bootstrap cap" line;
    the configurable-limit line is added only when a limit the host can raise applied (a file
    other than USER.md, a per-file limit below 4000, or the total budget). That line names
    OpenClaw's ``agents.defaults.bootstrap*MaxChars`` config keys upstream; it comes from
    ``identity`` (verbatim with ``OPENCLAW_COMPAT_RUNTIME_IDENTITY``, memory-core's own wording by
    default).
    """
    if not analysis.has_truncation:
        return ()
    if (openclaw_version or analysis.openclaw_version) in DECEMBER_VERSIONS:
        return ("\n".join(BOOTSTRAP_TRUNCATION_NOTICE_LINES),)
    limit = (
        math.floor(max_files)
        if isinstance(max_files, int | float) and math.isfinite(max_files) and max_files > 0
        else DEFAULT_BOOTSTRAP_PROMPT_WARNING_MAX_FILES
    )
    duplicate_counts: dict[str, int] = {}
    for file in analysis.truncated_files:
        duplicate_counts[file.name] = duplicate_counts.get(file.name, 0) + 1
    top_files = analysis.truncated_files[:limit]
    lines: list[str] = []
    for file in top_files:
        pct = (
            _js_round(((file.raw_chars - file.injected_chars) / file.raw_chars) * 100)
            if file.raw_chars > 0
            else 0
        )
        cause_text = ", ".join(
            "max/file" if cause == "per-file-limit" else "max/total" for cause in file.causes
        )
        name_label = (
            f"{file.name} ({file.path})"
            if duplicate_counts.get(file.name, 0) > 1 and js_trim(file.path)
            else file.name
        )
        lines.append(
            f"{name_label}: {file.raw_chars} raw -> {file.injected_chars} injected "
            f"(~{max(0, pct)}% removed{f'; {cause_text}' if cause_text else ''})."
        )
    if len(analysis.truncated_files) > len(top_files):
        lines.append(f"+{len(analysis.truncated_files) - len(top_files)} more truncated file(s).")
    if any(file.name.lower() == "agents.md" for file in analysis.truncated_files):
        lines.append(
            "AGENTS.md was truncated; read the full AGENTS.md before relying on scoped policy."
        )
    if any(
        file.name.lower() == "user.md"
        and file.effective_file_limit == USER_BOOTSTRAP_MAX_CHARS
        and "per-file-limit" in file.causes
        for file in analysis.truncated_files
    ):
        lines.append(USER_BOOTSTRAP_FIXED_CAP_LINE)
    if any(
        file.name.lower() != "user.md"
        or file.effective_file_limit < USER_BOOTSTRAP_MAX_CHARS
        or "total-limit" in file.causes
        for file in analysis.truncated_files
    ):
        lines.append(identity.bootstrap_truncation_limits_line)
    return tuple(lines)


def _normalize_seen_signatures(signatures: Iterable[str] | None) -> list[str]:
    result: list[str] = []
    for signature in signatures or ():
        value = js_trim(signature) if isinstance(signature, str) else ""
        if value and value not in result:
            result.append(value)
    return result


def _append_seen_signature(signatures: list[str], signature: str) -> list[str]:
    if not js_trim(signature) or signature in signatures:
        return signatures
    appended = [*signatures, signature]
    return appended[-DEFAULT_BOOTSTRAP_PROMPT_WARNING_SIGNATURE_HISTORY_MAX:]


def build_bootstrap_prompt_warning(
    analysis: BootstrapBudgetAnalysis,
    *,
    mode: BootstrapPromptWarningMode = DEFAULT_BOOTSTRAP_PROMPT_TRUNCATION_WARNING_MODE,
    previous_signature: str | None = None,
    seen_signatures: Iterable[str] | None = None,
    max_files: int | None = None,
    identity: RuntimeIdentity = MEMORY_CORE_RUNTIME_IDENTITY,
    openclaw_version: OpenClawVersion | None = None,
) -> BootstrapPromptWarning:
    """Port of ``buildBootstrapPromptWarning`` (bootstrap-budget-warning.ts).

    ``identity`` picks the wording of the config-limit line (see
    :func:`format_bootstrap_truncation_warning_lines`).
    """
    signature = _truncation_signature(analysis)
    seen = _normalize_seen_signatures(seen_signatures)
    if previous_signature and previous_signature not in seen:
        seen = _append_seen_signature(seen, previous_signature)
    if (openclaw_version or analysis.openclaw_version) in DECEMBER_VERSIONS:
        return BootstrapPromptWarning(
            signature=signature, warning_shown=bool(signature),
            lines=("\n".join(BOOTSTRAP_TRUNCATION_NOTICE_LINES),) if signature else (),
            warning_signatures_seen=tuple(_append_seen_signature(seen, signature) if signature else seen),
        )
    has_seen = bool(signature and signature in seen)
    shown = mode != "off" and bool(signature) and (mode == "always" or not has_seen)
    signatures_seen = (
        _append_seen_signature(seen, signature) if signature and mode != "off" else seen
    )
    return BootstrapPromptWarning(
        signature=signature,
        warning_shown=shown,
        lines=format_bootstrap_truncation_warning_lines(
            analysis, max_files=max_files, identity=identity, openclaw_version=openclaw_version
        )
        if shown
        else (),
        warning_signatures_seen=tuple(signatures_seen),
    )


def build_bootstrap_prompt_warning_notice(warning_lines: Iterable[str] | None) -> str | None:
    """Port of ``buildBootstrapPromptWarningNotice`` (bootstrap-budget.ts)."""
    if not any(js_trim(line) for line in (warning_lines or ())):
        return None
    return "\n".join(BOOTSTRAP_TRUNCATION_NOTICE_LINES)
