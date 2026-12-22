<p align="center"><strong>English</strong> · <a href="./ARCHITECTURE.ko.md">한국어</a> · <a href="./README.md">README</a></p>

# `cubrid-tc-registry` Architecture

`cubrid-tc-registry` (`cubrid-tcr`) is a local CLI and SQLite WAL knowledge store (`registry.sqlite3`) for CUBRID CI failure analysis, known-issue verdict evaluation, and blocker readiness tracking. This document describes its codebase layout, data model, pure decision engines, and external adapter contracts.

## 1. Scope and ecosystem placement

`cubrid-tcr` operates downstream of two independent upstream CI evidence tools and has no web server or background daemon:

- **Upstream CI sources**: GitHub Actions (`CUBRID/cubrid` `gha-ci.yml`) and CUBRID internal HTTP result and evidence servers.
- **`cubrid-ci`** (Rust CLI): collects crash-safe, SHA-256-indexed evidence bundles for one exact commit (PR head, arbitrary SHA, or PR merge-base) into suite attempt directories (`attempts/<attempt>/<suite>/`) and verifies them offline (`verify`).
- **`cubrid-tc-chronicle`** (`cubrid-tcc`, Python CLI + read-only Web UI): independently syncs GitHub Actions and internal result stores into `history.sqlite3` (Layout v5) and `objects/`. It does not ingest `cubrid-ci` bundles.
- **`cubrid-tc-registry`** (`cubrid-tcr`, Python CLI): stores curated testcase knowledge, blockers, and human-approved rules in `registry.sqlite3`. It consumes both `cubrid-tcc` subprocess JSON and `cubrid-ci` suite attempt bundles, combines them with live JIRA REST, GitHub GraphQL, `cubrid-xref`, and local `git` ancestry checks, and emits conservative verdicts (`check`) and PR unblock plans (`unblock --pr`).
- **External consumers**: read-only automation such as `cubrid-tcr-patrol` lives outside this repository in `my-cubrid-workflow` and reads `cubrid-tcr blockers --json` and `cubrid-tcr unblock --json`.

## 2. Module map

The `src/tcr` package separates pure decision and parsing logic from SQLite persistence and external process or network I/O (`src/tcr/__init__.py` holds only `__version__ = "0.2.1"`):

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="cubrid-tc-registry module architecture diagram">
  </picture>
</p>

| Module | Layer | Responsibility |
|---|---|---|
| `src/tcr/stack.py` | Pure core | Parses gdb detail and CTP summary backtraces (`parse_stacks`), computes SHA-256 digests (`digest`), and matches frames/text signatures (`is_subsequence`, `matches`) |
| `src/tcr/verdict.py` | Pure core + IO helpers | Pure `scope_matches` and `decide` verdict engine; thin `read_issue`, `read_fix`, `_read_fix_remote`, and `read_blocker_fix` adapters |
| `src/tcr/readiness.py` | Pure core | Pure 7-state blocker readiness machine (`evaluate_blocker`), 5-tier owner resolution (`resolve_owner`), and `unblock_action_for_repos` |
| `src/tcr/store.py` | Thin IO (SQLite) | SQLite WAL `Store`, 10-table `SCHEMA`, online migrations (`_migrate_signature`, `_migrate_v2`), idempotent writes, `event` audit log, `validate`, and `backup` |
| `src/tcr/chronicle.py` | Thin IO (subprocess) | Invokes `cubrid-tcc --json` with pinned per-command `SCHEMA` versions and runs `history` + `status` concurrently |
| `src/tcr/attempt.py` | Thin IO (filesystem) | Reads `cubrid-ci` suite attempt directories (`summary.json` v2/v3/v4 and `failures/*/metadata.json` v2) and maps CI suites to Chronicle and rule suites |
| `src/tcr/live.py` | Thin IO (HTTP / CLI / Git) | Reads JIRA REST via `httpx`, batches up to 40 PRs per `gh api graphql` call, discovers PRs via `cubrid-xref`, and checks commit ancestry via `git` or GitHub Compare |
| `src/tcr/view.py` | Pure assembly + Chronicle call | Merges `cubrid-tcc` history/status with local registry links, signatures, blockers, rules, and notes (`build`, `render`) |
| `src/tcr/render.py` | Presentation | Renders `blockers` and `unblock` reports using lazy-imported Rich tables/styles on TTYs or plain text when piped or `NO_COLOR` is set |
| `src/tcr/cli.py` | CLI dispatch & orchestration | Argument parser, read-only `Testcase(id=-1)` sentinel (`resolve`), batch caching in `_hits`, `check_attempt`, `cmd_blockers`, `cmd_unblock`, `cmd_rules`, and TOML `export` |

## 3. Knowledge model and the reference vs. verdict safety contract

`cubrid-tcr` enforces a strict boundary between freely writable reference knowledge and rules that alter CI verdicts:

- **Reference records (open write, zero verdict impact)**:
  - `testcase`: canonical `(repository, suite, path, variant)` identity. `SUITE_REPOSITORY` maps `sql` and `medium` to `CUBRID/cubrid-testcases` and `shell` to `CUBRID/cubrid-testcases-private-ex`.
  - `signature`: named failure shape holding innermost-first `frames` and/or `required_text` substrings.
  - `occurrence_signature`: tags one `cubrid-tcc` failure occurrence `(repository, run_id, attempt, shard, testcase_id, ordinal)` with a `signature_id` and `stack_digest`.
  - `issue_link`: relates a testcase to a `CBRD-*` issue with `relation` in `('origin', 'tracks', 'suspected', 'fixed_by')` and optional `signature_id`. Never affects `check`.
  - `note`: append-only investigation note with optional `refs` JSON list and soft-retirement columns (`retired_at`, `retired_reason`).
  - `blocker`, `blocker_pr`, `blocker_signature`: first-class outage objects tracking `culprit_*` metadata (`confirmed` or `suspected`), `fix_issue`, `owner`, required/optional fix PRs with `target_branch`, and linked signatures.
- **Human-approved verdict gate (`rule`)**:
  - `rule` is the only record type evaluated by `check`. `cmd_rule_add` defaults to a non-mutating `dry_run` JSON/text preview and rejects writes unless both `--yes` and `--approved-by <name>` are supplied.
  - Every `rule` requires `--not-covered` explaining what failures the rule excludes, plus an exact target (`--signature` XOR `--job-contains`) and at least one tracking bound (`--issue`, `--expires`, or `--blocker`).
  - `rule retire` sets `retired_at` and `retired_reason` while preserving history.
- **Automatic `tracks` side effects**:
  - `Store.add_rule` (`src/tcr/store.py`) inherits `fix_issue` from `--blocker` when `--issue` is omitted, auto-creates an `issue_link(..., relation='tracks', signature_id=sig_id)` when both `issue` and `sig` exist, and links `(blocker_id, sig_id)` in `blocker_signature`.
  - `Store._link_blocker_signature` and `Store.update_blocker` auto-create `tracks` links for linked signatures whenever the blocker has a `fix_issue`.
- **Append-only audit trail (`event`)**:
  - Every mutating method wraps its changes in `BEGIN IMMEDIATE` and calls `_event(command, entity, key, before, after)` to record timestamp, `actor`, command, entity key, and JSON `before`/`after` diffs.

## 4. Storage architecture (`registry.sqlite3`)

`Store.__init__` configures SQLite with `timeout=30`, `isolation_level=None`, `PRAGMA journal_mode=WAL`, and `PRAGMA foreign_keys=ON`. All writes execute inside `Store.write()`, which opens `BEGIN IMMEDIATE`, rolls back on `BaseException`, and commits on exit.

### Tables and constraints

`SCHEMA` defines 10 tables in `src/tcr/store.py`:

1. `testcase`: `UNIQUE (repository, suite, path, variant)`, `CHECK (suite IN ('sql', 'medium', 'shell'))`.
2. `signature`: `CHECK (json_array_length(frames) > 0 OR json_array_length(required_text) > 0)`.
3. `occurrence_signature`: composite primary key `(repository, run_id, attempt, shard, testcase_id, ordinal)` referencing `testcase(id)` and `signature(id)`.
4. `issue_link`: `CHECK (relation IN ('origin', 'tracks', 'suspected', 'fixed_by'))` and unique index `issue_link_uniq` on `(testcase_id, issue, relation, COALESCE(signature_id, ''))` so nullable `signature_id` rows deduplicate properly. Calling `_link` with `signature_id=sig_id` upgrades an existing `NULL`-signature row in place.
5. `note`: `refs TEXT NOT NULL DEFAULT '[]'`, `retired_at`, `retired_reason`.
6. `blocker`: `CHECK` constraints on `culprit_repo` (`KNOWN_REPOS`), `culprit_pr > 0`, and `culprit_confidence IN ('confirmed', 'suspected')`.
7. `blocker_pr`: composite primary key `(blocker_id, repository, pr_number)`, `CHECK` on `repository`, `pr_number > 0`, `required IN (0, 1)`, soft-retirable via `retired_at`.
8. `blocker_signature`: composite primary key `(blocker_id, signature_id)`.
9. `rule`: `CHECK ((signature_id IS NULL) <> (job_contains IS NULL))` and `CHECK (issue IS NOT NULL OR expires IS NOT NULL OR blocker_id IS NOT NULL)`.
10. `event`: indexed on `(entity, entity_key)` via `event_entity`.

### Race-safe online migrations, validation, and backup

- **`_migrate_signature` and `_migrate_v2`**: older databases are upgraded automatically on open (`SCHEMA_VERSION = 2` in `PRAGMA user_version`). Because `PRAGMA foreign_keys` cannot change inside a transaction, both migrations turn `foreign_keys=OFF`, acquire `BEGIN IMMEDIATE`, re-read `sqlite_master` or `PRAGMA user_version` to guard against a concurrent migrator, rebuild changed tables (`signature`, `issue_link`, `rule`), run `PRAGMA foreign_key_check` before `COMMIT`, and restore `foreign_keys=ON` in `finally`.
- **`validate()`**: checks `PRAGMA foreign_key_check`, verifies `occurrence_signature` matches the `signature`'s `testcase_id`, verifies active signature rules with an `issue` have a matching `tracks` row in `issue_link`, validates `CBRD-\d+` keys across all tables, validates `7-40` hex `culprit_commit` SHAs, and verifies `signature.required_text` decodes to a JSON list. Non-empty problems cause `cubrid-tcr validate` to exit `1`.
- **`backup` and `export`**: `backup` uses SQLite's online `self.db.backup(target)` API into `backups/registry-<UTC>.sqlite3` (or `--out PATH`). `export` prints all 9 data tables (excluding `event`) ordered by `rowid` as reviewable TOML.

## 5. Stack parsing, signature matching, and pure 7-verdict engine

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/architecture/verdict-and-readiness-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/architecture/verdict-and-readiness-light.svg">
    <img src="./assets/architecture/verdict-and-readiness-light.svg" width="100%" alt="Human rule gate, verdict.decide() decision workflow, and multi-rule precedence">
  </picture>
</p>

### Stack parsing and matching (`src/tcr/stack.py`)

- `parse_stacks(text)` scans lines with `_GDB_FRAME` first (`#N [0xADDR in ]func (`), falling back to `_CTP_FRAME` (`#N\tfunc\t`) only if no gdb frames appear. Because CTP logs print both gdb detail and summary blocks for a core dump, trying gdb first avoids duplicate matches while still splitting multi-core logs whenever frame `#0` starts a new list.
- `matches(text, frames, required_text)` requires every string in `required_text` to appear in `text`. If `frames` is empty (a text-only NOK signature), that alone matches. Otherwise `is_subsequence(frames, stack)` checks that all requested frames appear in innermost-first order in at least one parsed stack.

### Scope and `verdict.decide()` (`src/tcr/verdict.py`)

1. `scope_matches(rule, job=..., stack_text=..., signature=...)` returns `"match"` or `"miss"` for `--job-contains` rules, `"no_stack"` when `stack_text is None` or a frame signature receives text with no parsed stack frames, and `"match"`/`"miss"` via `stack.matches` otherwise.
2. `decide()` evaluates one rule deterministically:
   - `scope == "miss"` returns `None`.
   - `rule["expires"] < today` returns `expired`.
   - `scope == "no_stack"` returns `unknown`.
   - When `blocker_fix` is present (`read_blocker_fix` found all active required blocker PRs merged on their `target_branch`): a non-`Fixed`/`Done` JIRA resolution overrides to `unknown`; `blocker_fix.present is None` returns `unknown`; `True` returns `fix_present`; `False` returns `fix_missing`.
   - When `rule["issue"] is None`: returns `known` (using `open_blocker_reason` if a blocker has unmerged required PRs, or `effective_blocker`, or expiry-only wording).
   - Otherwise checks `IssueFacts`: unreadable returns `unknown`; `resolution is None` returns `known`; resolution outside `{"Fixed", "Done"}` returns `unknown`; `fix` (`read_fix` / `_read_fix_remote`) maps `None -> unknown`, `True -> fix_present`, `False -> fix_missing`.
   - Whenever `decide()` emits `known` for a `job_contains` rule, `hit()` rewrites it to `known_job` and adds the per-symptom analysis notice.

### Precedence, `--record`, and `rules --audit` (`src/tcr/cli.py`)

- `_overall(hits)` returns `"no_match"` when no rule hits, or picks the minimum index in `["fix_present", "expired", "unknown", "fix_missing", "known", "known_job"]` so re-analysis signals always outrank known-issue suppression.
- Under `check --ci-attempt --record`, `_record` evaluates all registered signatures on the testcase against `message.txt` and calls `store.attach` only when `len(cands) == 1` and Chronicle holds exactly one failed occurrence for `(run_id, shard)` (`added`, `unchanged`, `no_stack`, `no_single_match`, or `no_occurrence`).
- `rules --audit` fetches live JIRA issues and blocker PRs, flags rules expiring within `EXPIRY_WARN_DAYS = 14` days, flags rules whose JIRA issue is `Fixed`/`Done`, flags rules whose linked blocker is `READY`, and surfaces all blocker drift flags.

## 6. Blocker readiness state machine and PR unblock workflow

`readiness.evaluate_blocker()` (`src/tcr/readiness.py`) computes one of seven readiness states:

| Readiness state | Condition |
|---|---|
| `READY` | All active required PRs merged on `target_branch`, or (with no required PRs) JIRA is `Fixed`/`Done` and local `origin/develop` has `[<fix_issue>]` commits |
| `PARTIAL` | At least one required PR merged on `target_branch` and at least one is still `OPEN`/`DRAFT`, with no `BRANCH_MISMATCH` |
| `IN_PROGRESS` | Required PRs are `OPEN`/`DRAFT` (or unpinned `cubrid-xref` PRs are `OPEN`) |
| `BRANCH_MISMATCH` | Required PR merged into a branch other than `target_branch`, with no `OPEN`/`DRAFT` PR remaining |
| `NEEDS_FIX_PR` | `fix_issue` is set, but no active required PR is open/merged (including all closed unmerged) |
| `UNTRACKED` | Neither required PRs nor `fix_issue` are set |
| `UNKNOWN` | `--offline` or any required PR failed to read |

- **Owner precedence (`resolve_owner`)**: `1. jira` (JIRA assignee if readable and not `"unassigned"`) > `2. fix_pr` (first readable non-bot PR author, skipping `cubrid-tc-sync-bot*`) > `3. local` (`blocker["owner"]`) > `4. culprit` (`culprit_author`) > `5. unassigned`.
- **Unblock actions (`unblock_action_for_repos`)**: `CUBRID/cubrid` + TC repo -> `REBASE_ENGINE_AND_SYNC_TC`; engine only -> `REBASE_ENGINE`; TC repo only -> `RERUN_OR_SYNC_TC`; no required PRs -> `RETIRE_RULE`.
- **Drift flags**: emitted when a PR merged on `target_branch` while JIRA is unresolved, when JIRA is `Fixed`/`Done` while required PRs remain unmerged, when JIRA resolution is outside `Fixed`/`Done`, when a retired blocker still backs active rules, or when `cubrid-xref` finds unpinned PRs.
- **`blockers --json` bridge contract**: emits `schema_version: 1`, `target_branch`, `blockers` (each with ordered unique `wait_keys: [fix_issue, id]`), `missing_keys` (unmatched `--key` args), and `untracked_rules`.
- **`unblock --pr N` per-suite synthesis**: fetches `cubrid-tcc failures --pr N --latest-run`, matches each failed occurrence to local tags, blockers, and rules, checks live `read_blocker_fix` for `READY` blockers, and assigns each suite:
  - `NEEDS ANALYSIS`: any unclassified failure or any failure with `fix_presence == "present"`.
  - `STILL BLOCKED`: no unclassified/present failures, at least one unready blocker or standalone rule.
  - `READY TO UNBLOCK`: all failures map to `READY` blockers with `fix_presence != "present"`, synthesizing exact `rebase/merge` and `sync tc/pr-*` / `rerun` steps.

## 7. External adapters and operational invariants

- **`chronicle.py`**: invokes `cubrid-tcc <cmd> --json` with `TIMEOUT = 300` s and enforces exact `schema_version` checks (`find: 2`, `history: 2`, `explain: 2`, `status: 1`, `coverage: 1`, `failures: 1`) plus required keys. `history_and_status()` queries `history` and `status` in parallel (`ThreadPoolExecutor(max_workers=2)`). `cubrid-tcc` exit `3` (`ambiguous_identity`) raises `AmbiguousTestcase`, which `cli.py` maps to exit `2`.
- **`attempt.py`**: accepts `summary.json` `schema_version` `2`, `3` (which adds `commit` and `rerun`), or `4` (which adds `tested`, checked against `commit` and every shard by `_tested`) and `metadata.json` `schema_version` `2`. Uses `shards[].build.sha` and `shards[].testcases.sha`, surfaces `rerun.mode == "carried_forward"`, and separates `CHRONICLE_SUITE` (`test_sql_by_cci -> None`) from `RULE_SUITE` (`test_sql_by_cci -> "sql"`).
- **`live.py`**:
  - `read_prs_batch()` splits PR tuples into GraphQL alias chunks of `40` (`_graphql_chunk`).
  - `read_issue_live()` resolves JIRA auth from `CUBRID_JIRA_USER`/`CUBRID_JIRA_PASSWORD` then `~/.netrc`. On HTTP `401`/`403` with configured credentials, it tries at most one unauthenticated fallback and never retries with alternate credentials to prevent JIRA CAPTCHA lockout.
  - `discover_prs_for_issue()` runs `cubrid-xref --refresh --json` and filters out closed unmerged draft PRs authored by `cubrid-tc-sync-bot*`.
  - `check_commit_in_target()` checks local clones first (`git merge-base --is-ancestor`, never running `git fetch`), falling back to cached `gh_compare_behind_by()` (`gh api repos/<repo>/compare/<fix>...<target>`).
- **Read-only sentinel and key normalization**:
  - `resolve(..., create=False)` and `cmd_unblock` return `Testcase(-1, ...)` when a testcase is absent from `registry.sqlite3`, ensuring `show`, `check`, `unblock`, and `log` never create rows.
  - `Store.attach()` stores `attempt = occurrence["attempt"] or 0` because Chronicle `attempt` can be `None` while SQLite's `PRIMARY KEY` column is `NOT NULL`. `Store.occurrence_tags()` keys its returned lookup map by `(repository, run_id, shard, ordinal)` without `attempt`, matching Chronicle's unresolved `attempt = None` model while the SQLite table primary key retains `attempt`.
  - `_shard_key()` in `cli.py` strips leading zeros (`"01" -> "1"`, `"00" -> "0"`) so `cubrid-ci` zero-padded shard labels match Chronicle integer shard keys.
