import json


import re


from pathlib import Path


import sqlite3


from equivalence.automation_job_dreaming_inputs import KEY, dreaming_input


from equivalence.automation_job_outcomes_native import portable_jobs


from equivalence.automation_job_state import wire


from equivalence.automation_job_state_native import _digest


from memory_remains.automation import AutomationJob, FileAutomationStore


from memory_remains.consolidation.dreaming_automation import reconcile_dreaming_jobs, repair_dreaming_jobs


def _check(case):
    if wire(case["input"]) != wire(dreaming_input()):
        raise ValueError("The managed dreaming case must contain the complete frozen sequence")


def _backup_rows(file, original, store_path):
    if file.is_symlink() or not file.is_file() or not file.name.endswith(".bak"):
        raise ValueError("Missing verified Doctor backup")
    if not original:
        return json.loads(file.read_bytes())["jobs"]
    jobs = []
    with sqlite3.connect(file.as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        if db.execute("pragma integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Original SQLite backup failed integrity checking")
        for definition, state, updated in db.execute(
            "SELECT job_json,state_json,runtime_updated_at_ms FROM cron_jobs WHERE store_key=? ORDER BY sort_order",
            (str(store_path),)):
            job = json.loads(definition)
            job["state"] = json.loads(state)
            if updated is not None:
                job["updatedAtMs"] = updated
            jobs.append(job)
    return jobs


def _backup_digests(raw, store_path, original):
    return {path: _digest(Path(path).read_bytes()) for row in raw["phases"] for path in row["backups"]
            if _owned_backup(Path(path), store_path, original)}


def _owned_backup(path, store, original):
    parent = store.parents[1] / "state" if original else store.parent
    base = r"openclaw\.sqlite\.doctor-cron-[0-9]+-" if original else re.escape(store.name) + r"\.doctor-cron-"
    if (not path.is_absolute() or path.parent != parent
            or not re.fullmatch(base + r"[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}\.bak", path.name)):
        raise ValueError("Invalid managed dreaming backup provenance")
    return True


def _observe(spec, raw, store_path, original, *, retained=None, recorded=None, digests=None):
    supplied, minted = {job["id"] for job in spec["jobs"]}, {}
    previous = raw["initial"]["jobs"]
    if previous != spec["jobs"]:
        raise ValueError("Dreaming job seed did not persist exactly")
    phases = []
    seen_backups = set()
    for step, row in zip(spec["phases"], raw["phases"], strict=True):
        if row["before"]["jobs"] != previous or row["operation"] != step["operation"]:
            raise ValueError("A dreaming phase did not observe the preceding store")
        previous = row["after"]["jobs"]
        backups = [Path(path) for path in row["backups"]]
        backup = None
        if backups:
            [file] = backups
            _owned_backup(file, store_path, original)
            if str(file) in seen_backups:
                raise ValueError("Doctor reused a backup identity")
            seen_backups.add(str(file))
            physical = retained / file.relative_to(recorded) if recorded is not None else file
            if not physical.is_file() or physical.resolve(strict=True) != physical or physical.stat().st_nlink != 1:
                raise ValueError("Doctor backup is unavailable or is not an independent retained file")
            if digests is not None and _digest(physical.read_bytes()) != digests.get(str(file)):
                raise ValueError("Retained Doctor backup changed since capture")
            backup = _backup_rows(physical, original, store_path)
            if backup != row["before"]["jobs"]:
                raise ValueError("Doctor backup does not contain the complete pre-repair job set")
        storage = "SQLite" if original else "JSON"
        command = "openclaw doctor --fix" if original else "repair_dreaming_jobs()"
        def message(text):
            text = text.replace(f" in {store_path} ", " in <automation-store> ")
            text = text.replace(f" after a verified {storage} backup.", " after a verified <store> backup.")
            text = text.replace(f"run {command}. Runtime reconciliation", "run <repair-command>. Runtime reconciliation")
            if backups:
                text = text.replace(f"{storage} backup: {file}.", "<store> backup: <verified-backup>.")
            return text
        receipt = row["receipt"]
        if receipt is not None:
            receipt = {k: [message(s) for s in v] if isinstance(v, list) else v for k, v in receipt.items()}
        phases.append({"operation": row["operation"], "receipt": receipt,
                       "jobs": portable_jobs(previous, supplied, minted),
                       "logs": [{**entry, "message": message(entry["message"])} for entry in row["logs"]],
                       "backupJobs": None if backup is None else portable_jobs(backup, supplied, minted)})
    if digests is not None and set(digests) != seen_backups:
        raise ValueError("Unexpected extra or missing Doctor backup")
    return {"name": spec["name"], "phases": phases}


def run_sdk(case, directory):
    _check(case)
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    observations, raws = [], []
    for spec in case["input"]["scenarios"]:
        root = directory / spec["name"]
        root.mkdir()
        store = FileAutomationStore(root)
        store.save_jobs([AutomationJob.from_json(row) for row in spec["jobs"]])
        phases = []
        raw = {"initial": {"jobs": [row.to_json() for row in store.list_jobs()]}, "phases": phases}
        for index, step in enumerate(spec["phases"]):
            store = FileAutomationStore(root)
            cfg = {"plugins": {"entries": {"memory-core": {"config": {"dreaming": step["dreaming"]}}}}}
            before = {"jobs": [row.to_json() for row in store.list_jobs()]}
            previous_backups = set(store.path.parent.glob("*.bak"))
            logs, receipt = [], None
            if step["operation"] == "reconcile":
                logs = reconcile_dreaming_jobs(store, cfg, now_ms=case["input"]["nowMs"] + index)
            else:
                receipt = repair_dreaming_jobs(store, cfg, preview=step["operation"] == "doctor-preview")
            phases.append({"operation": step["operation"], "before": before,
                           "after": {"jobs": [row.to_json() for row in store.list_jobs()]}, "logs": logs, "receipt": receipt,
                           "backups": sorted(str(p) for p in set(store.path.parent.glob("*.bak")) - previous_backups)})
        observations.append(_observe(spec, raw, store.path, False))
        raws.append({"store": str(store.path), "data": raw, "backupSha256": _backup_digests(raw, store.path, False)})
    raw = {"scenarios": raws}
    actual = {"scenarios": observations}
    validate_raw(case, raw, actual, original=False)
    (directory / "python-raw.json").write_bytes(wire([raw]))
    return actual


def validate_observation(case, output):
    _check(case)
    scenarios = case["input"]["scenarios"]
    for spec, observed in zip(scenarios, output["scenarios"], strict=True):
        if spec["name"] != observed["name"]:
            raise ValueError("Wrong managed dreaming scenario")
        unowned = [r for r in spec["jobs"] if r["id"] in {"operator", "elsewhere"}]
        for expected, stage in zip(spec["phases"], observed["phases"], strict=True):
            if stage["operation"] != expected["operation"] or any(r not in stage["jobs"] for r in unowned):
                raise ValueError("A dreaming operation replaced a user-authored job or changed phase")
        phases = observed["phases"]
        owned = [[job for job in phase["jobs"] if job.get("declarationKey") == KEY] for phase in phases]
        if spec["name"] == "lifecycle":
            first, second, updated = (rows[0] for rows in owned[:3])
            if ([len(rows) for rows in owned] != [1, 1, 1, 0] or first != second or first["id"] != updated["id"]
                    or first["schedule"]["expr"] != "0 3 * * *" or first["payload"]["kind"] != "agentTurn"
                    or updated["schedule"] != {"kind": "cron", "expr": "17 4 * * *", "tz": "Europe/Istanbul"}
                    or updated["state"]["nextRunAtMs"] == first["state"]["nextRunAtMs"]):
                raise ValueError("Managed dreaming add, reopen, update or removal did not occur")
        elif spec["name"] == "managed-edits":
            if (owned[0] != owned[1] or len(owned[0]) != 1 or owned[0][0]["id"] != "duplicate"
                    or owned[0][0]["payload"].get("timeoutSeconds") != 55):
                raise ValueError("Managed dreaming lost the selected declaration or operator fields")
        else:
            repaired = next(stage for stage in phases if stage["operation"] == "doctor-repair")
            if (repaired["backupJobs"] != spec["jobs"] or len(repaired["receipt"]["changes"]) != 1
                    or not repaired["receipt"]["warnings"]):
                raise ValueError("Managed dreaming Doctor did not retain its full backup or ownership warning")
            if spec["name"] == "historical":
                pre, post = phases[1], phases[2]
                survivor = next(job for job in post["jobs"] if job["id"] == "previous-deep")
                if (pre["jobs"] != spec["jobs"] or len(post["jobs"]) != 3 or post["jobs"] != phases[3]["jobs"]
                        or survivor.get("declarationKey") != KEY or survivor["state"] != spec["jobs"][1]["state"]):
                    raise ValueError("Historical dreaming repair disturbed state, IDs or ownership")
            elif len(repaired["jobs"]) != len(unowned):
                raise ValueError("Disabled dreaming Doctor did not retire the historical job")


def validate_raw(case, raw, output, *, original, retained_directory=None, recorded_directory=None):
    validate_observation(case, output)
    if (retained_directory is None) != (recorded_directory is None):
        raise ValueError("Dreaming evidence relocation requires both retained and recorded roots")
    recorded = Path(recorded_directory) if recorded_directory is not None else None
    retained = Path(retained_directory) if retained_directory is not None else None
    if retained is not None and (not retained.is_absolute() or retained.resolve(strict=True) != retained
                                 or not recorded.is_absolute() or ".." in recorded.parts):
        raise ValueError("Managed dreaming evidence must use an absolute owned root")
    for spec, source, observed in zip(case["input"]["scenarios"], raw["scenarios"], output["scenarios"], strict=True):
        store = Path(source["store"])
        if recorded is not None:
            suffix = Path(spec["name"]) / ("state/cron/jobs.json" if original else ".memory-remains/automation.json")
            valid = {suffix, Path("managed-dreaming") / suffix} if original else {suffix}
            if store.relative_to(recorded) not in valid:
                raise ValueError("Dreaming source store escaped its recorded scenario")
        if original:
            for record in source["data"]["phases"]:
                if (record["operation"] == "reconcile" and record["registeredServices"] != ["memory-core-dreaming"]
                        or record["operation"] == "doctor-repair" and not record["backups"]):
                    raise ValueError("The original managed dreaming service or Doctor did not execute")
        if _observe(spec, source["data"], store, original, retained=retained, recorded=recorded,
                    digests=source["backupSha256"]) != observed:
            raise ValueError("Managed dreaming public observations differ from their actual receipts")
