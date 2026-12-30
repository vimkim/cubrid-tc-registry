"""Read one suite directory of a CI attempt collected by `cubrid-ci`."""

import json
from pathlib import Path

from .store import RegistryError

# summary.json 3 adds `commit` and `rerun` (the source attempt of a rerun) to version 2.
# 4 requires `commit` and `tested` (the Engine, testcase, and testtools revisions); `rerun` is
# optional. A PR run tests a temporary merge of the PR head, so `tested.engine.sha` can differ from
# `commit`.
SUMMARY_VERSIONS = (2, 3, 4)
METADATA_VERSIONS = (2,)
# CI suite name -> Chronicle suite. test_sql_by_cci has no Chronicle suite.
CHRONICLE_SUITE = {"test_sql": "sql", "test_medium": "medium", "test_shell": "shell",
                   "test_sql_by_cci": None}
# CI suite name -> registry testcase suite for signature rule lookup.
RULE_SUITE = {"test_sql": "sql", "test_medium": "medium", "test_shell": "shell",
              "test_sql_by_cci": "sql"}


def _read(path: Path, what: str, versions: tuple[int, ...]) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise RegistryError(f"cannot read {what} {path}: {e}") from e
    if data.get("schema_version") not in versions:
        raise RegistryError(f"{path} has schema_version {data.get('schema_version')!r};"
                            f" this cubrid-tcr reads {', '.join(map(str, versions))}")
    return data


def _tested(summary: dict, path: Path) -> dict:
    """Return the v4 `tested` object after it agrees with `commit` and every shard."""
    try:
        commit, tested = summary["commit"], summary["tested"]
        engine, testcases = tested["engine"], tested["testcases"]
        selected = engine["merge"]["head"] if "merge" in engine else engine["sha"]
        revisions = (engine["sha"], testcases["sha"])
        shards = [(s["index"], (s["build"]["sha"], s["testcases"]["sha"]))
                  for s in summary["shards"]]
    except (KeyError, TypeError) as e:
        raise RegistryError(f"{path} has incomplete tested revisions: {e!r}") from e
    if selected != commit:
        raise RegistryError(f"{path}: the tested Engine {engine['sha']} is for {selected},"
                            f" not for the selected commit {commit}")
    for index, found in shards:
        if found != revisions:
            raise RegistryError(f"{path}: shard {index} ran Engine and testcases {found},"
                                f" but `tested` names {revisions}")
    return tested


def load(directory: str) -> dict:
    """Return the attempt header and one record per failure, with its message text.

    `engine_sha` is the shard's tested Engine commit (`shards[].build.sha`), not the workflow head.
    """
    root = Path(directory)
    summary = _read(root / "summary.json", "summary", SUMMARY_VERSIONS)
    suite = summary.get("suite")
    if suite not in CHRONICLE_SUITE:
        raise RegistryError(f"unknown CI suite {suite!r} in {root / 'summary.json'}")
    tested = (_tested(summary, root / "summary.json")
              if summary["schema_version"] >= 4 else None)
    shas = {s["index"]: s["build"]["sha"] for s in summary["shards"]}
    tc_info = {s["index"]: (s.get("testcases") or {}) for s in summary["shards"]}
    merge_info = (tested.get("engine") or {}).get("merge") if tested else None
    engine_parents = (
        tuple(s for s in (merge_info.get("head"), merge_info.get("base")) if s)
        if isinstance(merge_info, dict)
        else ()
    )
    failures = []
    for entry in summary["failures"]:
        folder = root / "failures" / entry["stable_id"]
        meta = _read(folder / "metadata.json", "failure metadata", METADATA_VERSIONS)
        if meta["shard"] not in shas:
            raise RegistryError(f"{folder}: shard {meta['shard']} is not in summary.json shards")
        message = root / meta["message_path"]
        tc_meta = tc_info.get(meta["shard"]) or {}
        failures.append({
            "suite": suite,
            "path": meta["name"],
            "run": summary["run_id"],
            "attempt": summary["attempt"],
            "shard": meta["shard"],
            "engine_sha": shas[meta["shard"]],
            "engine_parents": engine_parents,
            "testcase_sha": tc_meta.get("sha"),
            "testcase_branch": tc_meta.get("branch"),
            "result": meta["result"],
            "message": message.read_text(errors="replace") if message.is_file() else "",
        })
    header = {"dir": str(root), "suite": suite, "run": summary["run_id"],
              "attempt": summary["attempt"], "schema_version": summary["schema_version"],
              "ci_state": summary.get("ci_state"),
              "collection_state": summary.get("collection_state")}
    if tested:
        header |= {"commit": summary["commit"], "tested": tested}
    if summary.get("rerun"):
        # A carried_forward rerun ran no cases. Its failures are in the source attempt.
        header["rerun"] = summary["rerun"]
    return {"header": header, "failures": failures}
