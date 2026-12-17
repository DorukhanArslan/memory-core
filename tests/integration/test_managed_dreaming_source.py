"""Compare managed dreaming through the before-reply hook, including its published artifacts."""

import json
from dataclasses import replace

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.consolidation.managed_dreaming import (
    DREAMING_EVENT_TEXT, DreamingWorkspace, ManagedDreamingOptions, run_managed_dreaming_turn,
)
from memory_remains.consolidation.policy import DeepDreamingPolicy
from memory_remains.consolidation.store import phase_signal_store_path, read_canonical_phase_signal_store
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY

NOW = 1797076800000
DAY = "2026-12-12"
FACT = "The cobalt archive stores the approved kestrel inventory for winter."
FILES = ["MEMORY.md", "DREAMS.md", f"memory/{DAY}.md",
         *(f"memory/dreaming/{phase}/{DAY}.md" for phase in ("light", "rem", "deep"))]
GATES = [
    ("user", DREAMING_EVENT_TEXT, True),
    ("cron", "ordinary reminder", True),
    ("heartbeat", "text " + DREAMING_EVENT_TEXT, True),
    ("heartbeat", DREAMING_EVENT_TEXT, False),
    ("cron", DREAMING_EVENT_TEXT, False),
    ("heartbeat", DREAMING_EVENT_TEXT, True),
    ("cron", "before\r\n[cron:night] " + DREAMING_EVENT_TEXT + "\r\nafter", True),
]


def workspace(root):
    note = root / f"memory/{DAY}.md"
    note.parent.mkdir(parents=True)
    note.write_text(f"# {DAY}\n\n- {FACT}\n", encoding="utf-8")
    cfg = MemoryConfig(workspace_dir=root, flags=FeatureFlags(vector_search=False))
    memory = Memory.from_workspace(root, config=cfg, initialize=False)
    return DreamingWorkspace(cfg, memory.store, ("main",))


def turn(target, trigger, body, policy, **kwargs):
    return run_managed_dreaming_turn(trigger=trigger, cleaned_body=body, workspaces=[target],
                                     options=ManagedDreamingOptions(policy=policy, separate_reports=True),
                                     agent_id="main", session_key="agent:main:main", now_ms=lambda: NOW,
                                     identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY, **kwargs)


def observe(root, profile):
    name, promote, use_model = profile
    target = workspace(root)
    if name == "budget":
        (root / "MEMORY.md").write_text("Keep this owner-approved note.\n", encoding="utf-8")
        target = replace(target, memory_file_max_chars=120)
    if name == "failed report":
        reports = root / "memory" / "dreaming"
        reports.mkdir()
        (reports / "rem").write_text("occupied", encoding="utf-8")
    if name == "untrusted":
        relative = f"memory/{DAY}.md"
        provenance = MemoryArtifactProvenanceStore(root / "provenance.sqlite")
        provenance.record_write(workspace_dir=root, relative_path=relative, content_before="",
                                content_after=(root / relative).read_text(encoding="utf-8"),
                                origin_class="untrusted", observed_at=NOW)
        target = replace(target, artifact_provenance=provenance)
    calls = []

    def complete(request):
        calls.append(request["message"])
        return {"text": "A blue notebook rested beside the quiet pier."}

    policy = DeepDreamingPolicy(min_score=0 if promote else 1, min_recall_count=0 if promote else 100,
                                min_unique_queries=0)
    outcome = turn(target, "heartbeat", DREAMING_EVENT_TEXT, policy, complete=complete if use_model else None)
    return {
        "outcome": outcome, "calls": calls,
        "files": {name: (root / name).read_text(encoding="utf-8") if (root / name).exists() else None
                  for name in FILES},
        "signals": read_canonical_phase_signal_store(phase_signal_store_path(root), NOW)["entries"],
    }


def test_managed_turn_gates_and_published_phases(tmp_path, run_openclaw_probe):
    inputs = {"now": NOW, "day": DAY, "fact": FACT, "files": FILES, "gates": GATES,
              "profiles": [["diary", False, True], ["promote", True, False],
                           ["budget", True, False], ["untrusted", True, False], ["failed report", True, True]]}
    (tmp_path / "cases.json").write_text(json.dumps(inputs))
    target = workspace(tmp_path / "sdk-gates")
    gates = [turn(target, trigger, body, DeepDreamingPolicy(enabled=enabled, limit=0))
             for trigger, body, enabled in GATES]
    observed = {profile[0]: observe(tmp_path / ("sdk-" + profile[0]), profile) for profile in inputs["profiles"]}
    run_openclaw_probe(tmp_path, "extensions/memory-core/src", "openclaw_managed_dreaming.probe.ts",
                       DREAM_CASE_DIR=str(tmp_path), OPENCLAW_STATE_DIR=str(tmp_path / "state"))
    native = json.loads((tmp_path / "observed.json").read_bytes())
    assert native["gates"] == gates
    for name, value in observed.items():
        for field in ("outcome", "signals", "calls", "files"):
            assert value[field] == native[name][field], (name, field)
    assert len(observed["diary"]["calls"]) == len(observed["failed report"]["calls"]) == 1
    assert observed["failed report"]["files"]["MEMORY.md"] is None
    assert FACT in observed["promote"]["files"]["MEMORY.md"]
    assert observed["budget"]["files"]["MEMORY.md"] == "Keep this owner-approved note.\n"
    assert not observed["untrusted"]["signals"]
    assert all(FACT not in (text or "") for path, text in observed["untrusted"]["files"].items()
               if path != f"memory/{DAY}.md")


def test_cron_dispatch_rejection_is_local_to_each_workspace(tmp_path, caplog):
    targets = [workspace(tmp_path / name) for name in ("rejected", "partial", "accepted")]
    # The middle workspace also fails its REM report. Count that workspace only once.
    reports = tmp_path / "partial" / "memory" / "dreaming"
    reports.mkdir()
    (reports / "rem").write_text("occupied")
    submissions = []

    def submit(job):
        submissions.append(job)
        if len(submissions) <= 2:
            raise RuntimeError("queue full")

    caplog.set_level("INFO", logger="memory_remains.consolidation.managed_dreaming")
    result = run_managed_dreaming_turn(
        trigger="cron", cleaned_body=DREAMING_EVENT_TEXT, workspaces=targets, now_ms=lambda: NOW,
        options=ManagedDreamingOptions(separate_reports=True), submit_narrative=submit,
        complete=lambda request: {"text": "A new diary entry."},
    )
    assert result == {"handled": True, "reason": "memory-core: short-term dreaming processed"}
    assert "failed=2, degraded=0, narrativesPending=1" in caplog.text
    assert len(submissions) == 3
    assert submissions[-1]() == "completed"
    for target in targets:
        root = target.config.workspace_dir
        assert (root / "memory" / "dreaming" / "light" / f"{DAY}.md").is_file()
        diary = root / "DREAMS.md"
        published = diary.is_file() and "A new diary entry." in diary.read_text()
        assert published == (root.name == "accepted")
