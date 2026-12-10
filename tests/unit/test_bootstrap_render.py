import os
from pathlib import Path

from memory_core.bootstrap import (
    DEFAULT_WORKSPACE_LAYOUT,
    OPENCLAW_COMPAT_LAYOUT,
    EXTENDED_WORKSPACE_LAYOUT,
    ContextFile,
    build_bootstrap_prompt_section_lines,
    build_workspace_context,
    initialize_agent_workspace,
    load_workspace_bootstrap_files,
    render_bootstrap_prompt_sections,
    render_project_context,
    render_workspace_files_injected,
    render_workspace_prompt,
    sort_context_files,
)
from memory_core.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY
from memory_core.workspace import MemoryWorkspace


def _paths(files):
    return [file.path for file in files]


def test_render_order_uses_priorities_then_icu_like_names():
    files = [
        ContextFile("/w/Zeta.md", "z"),
        ContextFile("/w/TOOLS.md", "t"),
        ContextFile("/w/PROACTIVE_PREFERENCES.md", "p"),
        ContextFile("/w/alpha.md", "a"),
        ContextFile("/w/USER.md", "u"),
        ContextFile("/w/AGENTS.md", "g"),
    ]

    assert _paths(sort_context_files(files, EXTENDED_WORKSPACE_LAYOUT)) == [
        "/w/AGENTS.md",
        "/w/USER.md",
        "/w/PROACTIVE_PREFERENCES.md",
        "/w/TOOLS.md",
        "/w/alpha.md",
        "/w/Zeta.md",
    ]
    # Without the extension priority the file is an unknown basename.
    assert _paths(sort_context_files(files, OPENCLAW_COMPAT_LAYOUT))[-3:] == [
        "/w/alpha.md",
        "/w/PROACTIVE_PREFERENCES.md",
        "/w/Zeta.md",
    ]


def test_stable_block_drops_blank_lines_and_adds_guidance_lines():
    stable = render_project_context(
        [
            ContextFile("/w/MEMORY.md", "- fact\n\n- next"),
            ContextFile("/w/SOUL.md", "calm"),
            ContextFile("/w/USER.md", "Doruk"),
            ContextFile("/w/IDENTITY.md", ""),
        ],
        OPENCLAW_COMPAT_LAYOUT,
    )

    # buildProjectContextSection (system-prompt-context-files.ts at v2026.9.6).
    assert stable == (
        "# Project Context\n"
        "Loaded project context:\n"
        "SOUL.md: persona/tone. Follow it unless higher-priority instructions override.\n"
        "MEMORY.md: durable non-profile facts and decisions; use when relevant unless "
        "higher-priority instructions override.\n"
        "USER.md: durable user preferences and profile directives; follow unless "
        "higher-priority instructions override.\n"
        "## /w/SOUL.md\n"
        "calm\n"
        "## /w/IDENTITY.md\n"
        "## /w/USER.md\n"
        "Doruk\n"
        "## /w/MEMORY.md\n"
        "- fact\n\n- next"
    )
    assert render_project_context([]) == ""


def test_heartbeat_files_render_in_the_stable_block_and_are_sanitized():
    # The tag has no dynamic Project Context; a host-supplied HEARTBEAT.md sorts as an
    # unknown basename, and both default heartbeat prompt blocks are stripped.
    legacy = (
        "Default heartbeat prompt:\n`Read HEARTBEAT.md if it exists (workspace context). Follow "
        "it strictly. If nothing needs attention, reply HEARTBEAT_OK.`"
    )
    scratch = (
        "Default heartbeat prompt:\r\n`Follow the heartbeat monitor scratch context when "
        "provided. Reply HEARTBEAT_OK.`"
    )
    content = f"tasks\n\n\n{legacy}\n\n\n{scratch}\n\n\nafter"
    stable = render_project_context(
        [ContextFile("/w/HEARTBEAT.md", content), ContextFile("/w/AGENTS.md", "rules")]
    )

    assert stable.endswith("## /w/HEARTBEAT.md\ntasks\n\nafter")
    assert stable.index("## /w/AGENTS.md") < stable.index("## /w/HEARTBEAT.md")


def test_two_user_files_keep_loader_order():
    files = [ContextFile("/w/z/USER.md", "shared"), ContextFile("/w/a/USER.md", "personal")]

    assert _paths(sort_context_files(files)) == ["/w/z/USER.md", "/w/a/USER.md"]
    assert _paths(sort_context_files([ContextFile("/w/z/SOUL.md", ""), ContextFile("/w/a/SOUL.md", "")])) == [
        "/w/a/SOUL.md",
        "/w/z/SOUL.md",
    ]


def test_workspace_files_line_goes_through_runtime_identity():
    assert render_workspace_files_injected() == (
        "## Workspace Files (injected)\n"
        "User-editable; memory-core loads below as Project Context."
    )
    assert render_workspace_files_injected(OPENCLAW_COMPAT_RUNTIME_IDENTITY) == (
        "## Workspace Files (injected)\n"
        "User-editable; OpenClaw loads below as Project Context."
    )


def test_bootstrap_pending_variants():
    in_context = build_bootstrap_prompt_section_lines(
        "full", context_files=[ContextFile("/w/BOOTSTRAP.md", "ritual")]
    )
    read_file = render_bootstrap_prompt_sections("full")
    limited = render_bootstrap_prompt_sections("limited", truncation_notice=" notice ")

    assert in_context == [
        "## Bootstrap Pending",
        "BOOTSTRAP.md below; follow before normal reply.",
        "Can finish BOOTSTRAP.md here: do it.",
        "Cannot: brief blocker, possible steps, simplest next step.",
        "Never claim completion early. No generic greeting/normal reply before BOOTSTRAP.md handling.",
        "First visible reply must follow BOOTSTRAP.md; no generic greeting.",
        "Only for the Gateway's trusted hidden Template setup input (internal_system, "
        "sourceTool=template_add_setup): follow its ordered setup steps first, including its "
        "greeting, then handle BOOTSTRAP.md last in that same turn. Do not postpone it to the "
        "user's next turn. Other internal_system inputs have no such exception.",
        "",
    ]
    assert read_file.splitlines()[1] == "Read workspace BOOTSTRAP.md; follow before normal reply."
    assert limited.splitlines() == [
        "## Bootstrap Pending",
        "Bootstrap pending; this run cannot safely finish full BOOTSTRAP.md.",
        "Never claim complete; no generic first greeting.",
        "Brief limitation; possible steps; simplest next step.",
        "Next: primary interactive run with normal workspace access, or user deletes workspace "
        "BOOTSTRAP.md after completion.",
        "## Bootstrap Context Notice",
        "notice",
    ]
    assert render_bootstrap_prompt_sections("none") == ""


def test_workspace_context_for_a_pending_memory_core_workspace(tmp_path):
    initialize_agent_workspace(
        tmp_path,
        layout=EXTENDED_WORKSPACE_LAYOUT,
        templates={
            "AGENTS.md": "# Rules\n",
            "PROACTIVE_PREFERENCES.md": "Morning digest\n",
            "BOOTSTRAP.md": "Ask the user's name.\n",
        },
    )
    (tmp_path / "user" / "profile.md").write_text("never injected", encoding="utf-8")
    # Retired files are never loaded, even when a host still has them.
    (tmp_path / "HEARTBEAT.md").write_text("- check calendar\n", encoding="utf-8")
    (tmp_path / "TOOLS.md").write_text("- rg\n", encoding="utf-8")

    context = build_workspace_context(tmp_path, layout=EXTENDED_WORKSPACE_LAYOUT, path_style="relative")

    assert context.bootstrap_status == "pending"
    assert context.bootstrap_mode == "full"
    assert _paths(context.files) == ["AGENTS.md", "PROACTIVE_PREFERENCES.md", "BOOTSTRAP.md"]
    assert "## BOOTSTRAP.md\nAsk the user's name." in context.stable_text
    assert "never injected" not in context.stable_text
    assert "check calendar" not in context.prompt_text and "- rg" not in context.prompt_text
    assert context.bootstrap_text.startswith("## Bootstrap Pending\nBOOTSTRAP.md below")
    assert context.workspace_notes == (
        "Reminder: commit your changes in this workspace after edits.",
    )
    assert context.record_completed_bootstrap_turn is True
    assert context.truncated is False and context.truncation_notice is None
    # collectToolsMdMigrationFindings: the leftover TOOLS.md is reported to the host.
    assert [finding.requirement for finding in context.migration_findings] == ["legacy-tools-md"]
    assert context.migration_findings[0].message == (
        'Agent "main" still stores local tool notes in TOOLS.md.'
    )
    assert context.migration_findings[0].path == str(tmp_path / "TOOLS.md")
    assert "still stores" not in context.prompt_text


def test_workspace_context_checks_the_merged_tools_size_against_max_chars(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# Agent\n", encoding="utf-8")
    (tmp_path / "TOOLS.md").write_text("n" * 200, encoding="utf-8")

    small = build_workspace_context(tmp_path, max_chars=100)
    default = build_workspace_context(tmp_path)

    assert [f.requirement for f in small.migration_findings] == [
        "legacy-tools-md",
        "tools-md-merged-bootstrap-limit",
    ]
    assert "exceeding its configured bootstrapMaxChars limit of 100." in small.migration_findings[1].message
    assert [f.requirement for f in default.migration_findings] == ["legacy-tools-md"]
    (tmp_path / "TOOLS.md").unlink()
    assert build_workspace_context(tmp_path).migration_findings == ()


def test_workspace_context_drops_bootstrap_unless_mode_is_full(tmp_path):
    initialize_agent_workspace(tmp_path, templates={"BOOTSTRAP.md": "ritual"})

    heartbeat = build_workspace_context(tmp_path, session_kind="heartbeat")
    subagent = build_workspace_context(tmp_path, session_kind="subagent")

    assert heartbeat.bootstrap_mode == "none"
    assert "BOOTSTRAP.md" not in heartbeat.stable_text
    assert heartbeat.bootstrap_text == ""
    assert heartbeat.workspace_notes  # BOOTSTRAP.md was loaded before the mode filter
    assert subagent.bootstrap_mode == "none"
    assert [file.name for file in subagent.bootstrap_files] == ["AGENTS.md"]
    assert subagent.files == ()  # empty templates are never injected


def test_workspace_context_injection_skip_and_truncation(tmp_path):
    initialize_agent_workspace(tmp_path, templates={"AGENTS.md": "a" * 500})
    (tmp_path / "USER.md").write_text("Doruk", encoding="utf-8")
    initialize_agent_workspace(tmp_path)

    never = build_workspace_context(tmp_path, context_injection="never")
    continuation = build_workspace_context(
        tmp_path, context_injection="continuation-skip", has_completed_bootstrap_turn=True
    )
    truncated = build_workspace_context(tmp_path, max_chars=100)

    assert never.injection_skipped is True and never.stable_text == ""
    assert continuation.injection_skipped is True
    assert truncated.truncated is True
    assert truncated.truncation_notice is not None
    assert "## Bootstrap Context Notice\n[Bootstrap truncation warning]" in truncated.bootstrap_text
    assert truncated.warnings == (
        "workspace bootstrap file AGENTS.md is 500 chars (limit 100); truncating in injected context",
    )


def test_extension_dirs_are_never_injected_or_indexed(tmp_path):
    initialize_agent_workspace(tmp_path, seed_bootstrap=False)
    for relative, content in {
        "user/AGENTS.md": "per-user rules",
        "user/MEMORY.md": "per-user memory",
        "workspace/2026-09-26.md": "artifact",
        "workspace/memory/2026-09-26.md": "artifact log",
        "AGENTS.md": "root rules",
    }.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    loaded = load_workspace_bootstrap_files(tmp_path, EXTENDED_WORKSPACE_LAYOUT)
    context = build_workspace_context(tmp_path)
    indexed = MemoryWorkspace(tmp_path).discover_memory_files()

    assert all(Path(file.path).parent == Path(os.path.abspath(tmp_path)) for file in loaded)
    assert [file.content for file in context.files] == ["root rules"]
    assert "per-user" not in context.stable_text
    # The seeded root profile is eligible for injection. The per-user and
    # artifact directories still contribute no files to the index.
    assert [file.rel_path for file in indexed] == ["USER.md"]


def test_prompt_text_joins_workspace_parts_in_upstream_order(tmp_path):
    initialize_agent_workspace(
        tmp_path,
        templates={"AGENTS.md": "# Rules\n", "BOOTSTRAP.md": "Ask the name.\n"},
    )

    context = build_workspace_context(tmp_path, path_style="relative")
    prompt = context.prompt_text

    # system-prompt.ts: bootstrap sections, Workspace Files lines, Project Context, then the
    # cache boundary; blank lines vanish.
    assert prompt == "\n".join(
        [context.bootstrap_text, context.workspace_files_text, context.stable_text]
    )
    markers = [
        "## Bootstrap Pending\nBOOTSTRAP.md below",
        "## Workspace Files (injected)\nUser-editable; memory-core loads below",
        "# Project Context\nLoaded project context:",
        "## AGENTS.md\n# Rules",
        "## BOOTSTRAP.md\nAsk the name.",
    ]
    positions = [prompt.index(marker) for marker in markers]
    assert positions == sorted(positions)
    assert "\n\n" not in prompt
    assert render_workspace_prompt(stable_text="# Project Context\nx") == "# Project Context\nx"
    assert render_workspace_prompt() == ""


def test_exclude_files_drops_files_before_budgeting(tmp_path):
    initialize_agent_workspace(tmp_path, templates={"AGENTS.md": "rules"}, seed_bootstrap=False)
    (tmp_path / "MEMORY.md").write_text("m" * 500, encoding="utf-8")

    kept = build_workspace_context(tmp_path, max_chars=100, path_style="relative")
    excluded = build_workspace_context(
        tmp_path, max_chars=100, path_style="relative", exclude_files=("MEMORY.md",)
    )
    single = build_workspace_context(tmp_path, path_style="relative", exclude_files="MEMORY.md")

    assert _paths(kept.files) == ["AGENTS.md", "MEMORY.md"]
    assert kept.truncated is True
    assert _paths(excluded.files) == ["AGENTS.md"]
    assert excluded.warnings == ()
    assert excluded.truncated is False
    assert "MEMORY.md" not in excluded.stable_text
    # seed_bootstrap=False completes setup, so the root BOOTSTRAP.md is filtered too.
    assert [file.name for file in excluded.bootstrap_files] == [
        name for name in DEFAULT_WORKSPACE_LAYOUT.load_order if name not in ("MEMORY.md", "BOOTSTRAP.md")
    ]
    assert _paths(single.files) == ["AGENTS.md"]


def _has_lone_surrogate(text: str) -> bool:
    import re

    return re.search("[\ud800-\udfff]", text) is not None


def test_workspace_context_slices_never_split_a_surrogate_pair(tmp_path: Path):
    # v2026.9.6 slices head and tail with sliceUtf16Safe, so the budgeted text is already
    # well-formed (at the pin a plain slice split the pair and the host saw U+FFFD).
    from memory_core.bootstrap import build_bootstrap_context_files
    from memory_core.live import LiveIdentity

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "SOUL.md").write_text("😀" * 15_000, encoding="utf-8")  # 30,000 UTF-16 units

    raw = build_bootstrap_context_files(load_workspace_bootstrap_files(root, OPENCLAW_COMPAT_LAYOUT))
    raw_soul = next(file for file in raw.files if file.path.endswith("SOUL.md")).content
    context = build_workspace_context(root, layout=OPENCLAW_COMPAT_LAYOUT, path_style="relative")
    soul = dict((file.path, file.content) for file in context.files)["SOUL.md"]
    identity = LiveIdentity.from_dir(root, layout=OPENCLAW_COMPAT_LAYOUT)

    assert not _has_lone_surrogate(raw_soul)
    assert soul == raw_soul and "\ufffd" not in soul
    for text in (
        context.prompt_text,
        context.stable_text,
        context.bootstrap_text,
        identity.to_prompt_section(),
        *(content for _, content in identity.sections),
    ):
        assert not _has_lone_surrogate(text)
        text.encode("utf-8")


def test_workspace_context_routes_bootstrap_by_file_access_like_the_attempt(tmp_path: Path):
    from memory_core.bootstrap.render import (
        BOOTSTRAP_IN_CONTEXT_READ_LINE,
        BOOTSTRAP_LIMITED_INTRO_LINE,
        BOOTSTRAP_READ_FILE_LINE,
    )

    empty = tmp_path / "empty"
    initialize_agent_workspace(empty, layout=OPENCLAW_COMPAT_LAYOUT)  # empty BOOTSTRAP.md
    ritual = tmp_path / "ritual"
    initialize_agent_workspace(
        ritual, layout=OPENCLAW_COMPAT_LAYOUT, templates={"BOOTSTRAP.md": "host ritual\n"}
    )

    def build(root, **kwargs):
        return build_workspace_context(
            root, layout=OPENCLAW_COMPAT_LAYOUT, path_style="relative", **kwargs
        )

    with_read = build(empty)
    without_read = build(empty, has_bootstrap_file_access=False)
    sandboxed = build(empty, is_canonical_workspace=False)
    ritual_without_read = build(ritual, has_bootstrap_file_access=False)

    # attempt-bootstrap-prepare.ts hasBootstrapFileAccess and resolveBootstrapMode.
    assert with_read.bootstrap_mode == "full"
    assert BOOTSTRAP_READ_FILE_LINE in with_read.bootstrap_text
    for limited in (without_read, sandboxed):
        assert limited.bootstrap_mode == "limited"
        assert BOOTSTRAP_LIMITED_INTRO_LINE in limited.bootstrap_text
        assert "BOOTSTRAP.md" not in [file.path for file in limited.files]
    # bootstrap-routing.ts resolveWorkspaceBootstrapRouting: BOOTSTRAP.md content counts as
    # file access.
    assert ritual_without_read.bootstrap_mode == "full"
    assert BOOTSTRAP_IN_CONTEXT_READ_LINE in ritual_without_read.bootstrap_text
    assert "BOOTSTRAP.md" in [file.path for file in ritual_without_read.files]


def test_live_identity_assumes_no_read_tool_unless_the_host_says_so(tmp_path: Path):
    from memory_core.bootstrap.render import BOOTSTRAP_LIMITED_INTRO_LINE, BOOTSTRAP_READ_FILE_LINE
    from memory_core.live import LiveIdentity, LiveIdentityStore

    root = tmp_path / "workspace"
    initialize_agent_workspace(root, templates={"AGENTS.md": "Rules.\n"})  # empty BOOTSTRAP.md

    default = LiveIdentity.from_dir(root, path_style="relative")
    with_read = LiveIdentityStore(root, has_bootstrap_file_access=True).load()

    assert BOOTSTRAP_LIMITED_INTRO_LINE in default.bootstrap_text
    assert "BOOTSTRAP.md" not in dict(default.sections)
    assert BOOTSTRAP_READ_FILE_LINE in with_read.bootstrap_text


def test_workspace_context_resolves_char_limits_like_upstream_config(tmp_path: Path):
    from memory_core.bootstrap import resolve_bootstrap_char_limit

    root = tmp_path / "workspace"
    root.mkdir()
    # SOUL.md, not USER.md: USER.md has its own fixed 4000 cap at v2026.9.6.
    (root / "SOUL.md").write_text("u" * 25_000, encoding="utf-8")

    def user_length(**kwargs):
        context = build_workspace_context(
            root, layout=OPENCLAW_COMPAT_LAYOUT, path_style="relative", **kwargs
        )
        return len(dict((file.path, file.content) for file in context.files)["SOUL.md"])

    default_length = user_length()
    assert 19_000 < default_length <= 20_000
    # resolveBootstrapMaxChars (bootstrap.ts): not a finite number > 0 -> default.
    for value in (None, 0, -5, float("nan"), float("inf"), True):
        assert resolve_bootstrap_char_limit(value, 20_000) == 20_000
        assert user_length(max_chars=value, total_max_chars=value) == default_length
    assert resolve_bootstrap_char_limit(300.9, 20_000) == 300
    assert user_length(max_chars=300.9) == user_length(max_chars=300) <= 300


def test_bootstrap_reconcile_needs_the_per_turn_initialize(tmp_path: Path):
    # Upstream runs ensureAgentWorkspace on every reply (get-reply.ts:418-425);
    # build_workspace_context only reads, so the host initializes each turn.
    templates = {"BOOTSTRAP.md": "host ritual\n"}
    initialize_agent_workspace(tmp_path, templates=templates)
    (tmp_path / "USER.md").write_text("Name: Doruk\n", encoding="utf-8")

    read_only = build_workspace_context(tmp_path, path_style="relative")
    initialize_agent_workspace(tmp_path, templates=templates)
    next_turn = build_workspace_context(tmp_path, path_style="relative")

    assert read_only.bootstrap_status == "pending"
    assert read_only.bootstrap_mode == "full"
    assert "## Bootstrap Pending" in read_only.prompt_text
    assert next_turn.bootstrap_status == "complete"
    assert next_turn.bootstrap_mode == "none"
    assert "## Bootstrap Pending" not in next_turn.prompt_text
    assert not (tmp_path / "BOOTSTRAP.md").exists()
