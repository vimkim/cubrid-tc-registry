<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/hero-light.svg">
    <img src="./assets/readme/hero-light.svg" width="100%" alt="cubrid-tc-registry: curated testcase knowledge, blocker readiness, and human-approved verdicts for CUBRID CI">
  </picture>
</p>

<p align="center"><strong>English</strong> · <a href="./README.ko.md">한국어</a></p>

`cubrid-tc-registry` (`cubrid-tcr`) is a Python CLI and SQLite WAL knowledge store (`registry.sqlite3`) that manages CUBRID CI failure signatures, JIRA issue links, investigation notes, blockers, and human-approved known-issue rules. It evaluates CI failures against those records alongside `cubrid-tcc` history, `cubrid-ci` attempt bundles, JIRA, GitHub, `cubrid-xref`, and local `git` clones to output conservative verdicts and PR unblock plans.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="cubrid-tc-registry architecture showing CLI, SQLite store, cubrid-tcc adapter, cubrid-ci attempt reader, live readers, verdict engine, and readiness engine">
  </picture>
</p>

`cubrid-tcr` keeps all curated knowledge in `registry.sqlite3` without duplicating CI run logs. When checking a testcase or PR, it reads failure occurrences from `cubrid-tcc` (or suite attempt bundles from `cubrid-ci`), queries live JIRA issue resolution, GitHub PR merge state, `cubrid-xref` PR discovery, and `git` ancestry, and runs pure verdict and blocker readiness engines. Every write that changes `check` verdicts passes through the `--yes --approved-by` human gate.

`cubrid-tcr` sits downstream of the two independent upstream evidence tools in the CUBRID CI ecosystem:

| Tool | Role | Primary storage | Relationship to upstream CI |
|---|---|---|---|
| `cubrid-ci` (Rust CLI) | Collects crash-safe, SHA-256-indexed evidence bundles for one exact commit (`verify` checks bundles offline) | Suite attempt directories (`attempts/<attempt>/<suite>/`) | Reads GitHub Actions (`CUBRID/cubrid` `gha-ci.yml`) and CUBRID internal HTTP result/evidence servers |
| `cubrid-tc-chronicle` (`cubrid-tcc`, Python CLI + Web UI) | Indexes multi-run historical pass/fail occurrences and logs | `history.sqlite3` (Layout v5) and `objects/` | Independently syncs GitHub Actions and internal result stores (does not ingest `cubrid-ci` bundles) |
| `cubrid-tc-registry` (`cubrid-tcr`, Python CLI) | Stores curated testcase knowledge, blockers, and human-approved rules; emits 7 verdicts and PR unblock plans | `registry.sqlite3` (SQLite WAL, 10 tables) | Consumes both `cubrid-tcc` JSON output and `cubrid-ci` suite attempt bundles alongside JIRA, GitHub, `cubrid-xref`, and `git` |

Read [ARCHITECTURE.md](./ARCHITECTURE.md) for the full module map, 10-table SQLite schema, verdict decision tree, blocker readiness state machine, and external adapter contracts.

## Quickstart

Install the `cubrid-tcr` CLI and agent skill from the primary `main` checkout, or run directly inside a checkout with `uv`:

```bash
just install
cubrid-tcr show cbrd_27179
cubrid-tcr check --case cbrd_27179 --suite shell --engine cd24a21 --stack-file core.txt
```

## Proof

Verifying a single failure against a rule whose fix PR merged into `develop` after the tested commit (`cubrid-tcr check`):

```text
verdict: fix_missing
  rule rule-27179 (CBRD-28395 [blocker CBRD-28395]): fix_missing. CUBRID/cubrid#8601 (8f3a91c0d21e) merged on develop: GitHub compare: cd24a21 lacks CUBRID/cubrid fix 8f3a91c0d21e.
    not covered: Different assertion or stack frames
```

Querying active blockers as JSON for downstream automation (`cubrid-tcr blockers --key CBRD-28395 --json`):

```json
{
  "schema_version": 1,
  "target_branch": "develop",
  "blockers": [
    {
      "id": "CBRD-28395",
      "wait_keys": ["CBRD-28395"],
      "title": "vacuum slot assertion",
      "readiness": "READY",
      "unblock_action": "REBASE_ENGINE",
      "owner": "vimkim",
      "owner_source": "jira"
    }
  ],
  "missing_keys": [],
  "untracked_rules": []
}
```

Checking whether a PR's latest failures are unblocked on `develop` (`cubrid-tcr unblock --pr 8753`):

```text
PR #8753 (OPEN, base: develop, head: fix/my-pr)

shell: READY TO UNBLOCK (run 38868725373, engine cd24a21abcd0, tc develop@a1b2c3d4e5f6)
  - shell/_01_basic/cbrd_27179/cases/cbrd_27179.sh  (sig: sig-27179-oom) -> blocker CBRD-28395 [READY] [in tested: missing] owner: vimkim (jira)
  => action: rebase/merge develop into engine PR #8753
```

## Usage and configuration

### Reference records vs. verdict gate

`cubrid-tcr` separates freely writable reference records from the single record type that alters CI verdicts:

| Record | Purpose | Who can write | Changes `check` verdict? |
|---|---|---|---|
| `signature` | Failure pattern (innermost-first stack frames and/or required text substrings) | Person, agent, or script | No |
| `occurrence_signature` | Tags a specific `cubrid-tcc` failure (`run`, `shard`, `ordinal`) with a signature | Person, agent, or `--record` | No |
| `issue_link` | Relates a testcase to a JIRA key (`origin`, `tracks`, `suspected`, `fixed_by`) | Person or agent | Never |
| `note` | Append-only analysis note with optional `--ref` tags | Person or agent | No |
| `blocker` | Tracks culprit PR/commit, `fix_issue`, required/optional fix PRs, and owner | Person or agent | Reflected via linked `rule` and `unblock` |
| `rule` | Known-issue rule targeting one `--signature` or `--job-contains` substring | Human approval required (`--yes --approved-by`) | Yes (`known`, `known_job`, `fix_*`, `expired`, `unknown`) |
| `event` | Append-only audit log with timestamp, `actor`, command, `before`, and `after` JSON | System (automatic on write) | Audit only |

### Verdicts and conservative precedence

`cubrid-tcr check` returns one of seven verdicts:

| Verdict | Meaning | Next step |
|---|---|---|
| `no_match` | No active rule matched | Analyze as a new or untracked failure |
| `known` | Signature rule matched, unexpired, and JIRA is unresolved or required fix PR is unmerged | Tracked under the existing issue or blocker |
| `known_job` | Only a `--job-contains` rule matched (noisy job; individual symptom still needs analysis) | Inspect the specific testcase failure |
| `fix_missing` | Fix PR merged on target branch or JIRA resolved `Fixed`/`Done`, but tested commit lacks the fix | Rebase PR onto `develop` or sync TC branch and rerun |
| `fix_present` | Fix commit is already in the tested commit, yet the failure recurred | Re-analyze for incomplete fix or new regression |
| `expired` | Matched rule is past its `--expires` date | Re-verify and extend or retire the rule |
| `unknown` | Missing stack/failure text, `--offline`, JIRA/GitHub read error, or resolution outside `Fixed`/`Done` | Pass `--stack-file`, check network/auth, or inspect resolution |

When multiple rules match one failure, `check` picks the most conservative verdict in this order: `fix_present > expired > unknown > fix_missing > known > known_job`.

Online `check` requires `--engine-repo` or `TCR_ENGINE_REPO` pointing to a `CUBRID/cubrid` Git clone (otherwise it exits with code `2`). `check` never runs `git fetch` automatically; if the tested commit is absent from the local clone, `verdict.py` and `live.py` fall back to the read-only GitHub Compare API (`gh api repos/<repo>/compare/...`).

### Blockers and PR unblock tracking

Create and inspect blockers, manage their fix PRs, and verify PR unblock status:

```bash
cubrid-tcr blocker add CBRD-28395 --title "vacuum slot assertion" \
  --culprit engine#8537 --fix-issue CBRD-28395 \
  --pr engine#8601 --pr-optional tc-private#120 --signature sig-27179-oom
cubrid-tcr blocker update CBRD-28395 --owner vimkim --culprit-confidence confirmed
cubrid-tcr blocker show CBRD-28395 --live
cubrid-tcr blocker pr add CBRD-28395 engine#8610
cubrid-tcr blocker pr retire CBRD-28395 engine#8601 --reason "superseded by #8610"
cubrid-tcr blockers --affected-days 7 --json
cubrid-tcr unblock --pr 8753
```

`blockers --json` exposes a `schema_version: 1` bridge contract for external consumers. Each blocker object provides `wait_keys` (ordered unique `[fix_issue, id]`), `readiness` (`READY`, `PARTIAL`, `IN_PROGRESS`, `NEEDS_FIX_PR`, `BRANCH_MISMATCH`, `UNTRACKED`, `UNKNOWN`), `unblock_action` (`REBASE_ENGINE`, `REBASE_ENGINE_AND_SYNC_TC`, `RERUN_OR_SYNC_TC`, `RETIRE_RULE`), and `owner`/`owner_source` (`jira > fix_pr > local > culprit > unassigned`). Passing `--key KEY` returns matching blockers (including retired ones) and reports unmatched keys in `missing_keys`.

`unblock --pr N` joins `cubrid-tcc failures --pr N --latest-run` with local tags, blockers, and rules to label each suite `NEEDS ANALYSIS`, `STILL BLOCKED`, or `READY TO UNBLOCK`.

### Batch checking `cubrid-ci` attempts

```bash
cubrid-tcr check --ci-attempt ~/.local/share/cubrid-ci-data/.../attempts/1/test_shell --record --json
```

`check --ci-attempt` reads `DIR/summary.json` (`schema_version` `2`, `3`, or `4`) and `DIR/failures/*/metadata.json` (`schema_version` `2`), using each shard's `shards[].build.sha` and `shards[].testcases.sha`. Version `4` summaries also name the selected `commit` and the `tested` revisions. `check` requires them to agree with every shard and copies both to its output, because a PR run tests a temporary merge of the PR head with its base. If `summary.json` carries `rerun.mode == "carried_forward"`, `check` surfaces that lineage and warns when the failure list belongs to the source attempt. For `test_sql_by_cci`, Chronicle has no matching suite, so `history.available` is `false` and `--record` is skipped, while matching `sql` signature rules and job rules still run. `--record` writes `occurrence_signature` only when `message.txt` matches exactly one registered signature (`added`, `unchanged`, `no_stack`, `no_single_match`, or `no_occurrence`).

### Signatures, links, notes, and rules

```bash
cubrid-tcr signature add cbrd_27179 --suite shell --id sig-27179-oom \
  --label "pgbuf_fix assertion" --frames pgbuf_fix_debug,heap_get_class_info --text "Assertion failed"
cubrid-tcr signature add cbrd_27179 --suite shell --id sig-27179-nok \
  --label "NOK timeout" --text "NOK" --text "timed out"
cubrid-tcr signature attach cbrd_27179 --suite shell --run 38868725373 --shard 01 --stack-file message.txt
cubrid-tcr link cbrd_27179 --suite shell --issue CBRD-28395 --relation tracks --signature sig-27179-oom
cubrid-tcr note cbrd_27179 --suite shell --body "Reproduced after PR #8537" --ref "PR#8537"

# Step 1: dry-run proposal (no DB write)
cubrid-tcr rule add --id rule-27179 --signature sig-27179-oom \
  --issue CBRD-28395 --blocker CBRD-28395 --not-covered "Other stack frames or assertions"
# Step 2: write after explicit human approval
cubrid-tcr rule add --id rule-27179 --signature sig-27179-oom \
  --issue CBRD-28395 --blocker CBRD-28395 --not-covered "Other stack frames or assertions" \
  --yes --approved-by vimkim

cubrid-tcr rules --audit
cubrid-tcr rule retire rule-27179 --reason "CBRD-28395 fixed and verified"
```

### Command reference

| Command | Summary |
|---|---|
| `cubrid-tcr show CASE [--days N \| --all] [--live]` | Show Chronicle failure history (PR/branch/signature breakdown) plus links, signatures, blockers, rules, and notes |
| `cubrid-tcr check (--case CASE \| --job NAME) --engine SHA` | Evaluate one failure or noisy job against active rules (`--stack-file`, `--tc-sha`, `--offline`, `--no-context`) |
| `cubrid-tcr check --ci-attempt DIR [--record] [--offline]` | Batch-check every failure in a `cubrid-ci` attempt suite directory and optionally tag unique signature matches |
| `cubrid-tcr signature add CASE --id ID --label TEXT` | Register an innermost-first frame signature or text-only signature (`--frames`, `--text`) |
| `cubrid-tcr signature attach CASE --run ID --shard N --stack-file F` | Tag a Chronicle failure occurrence with a signature (`--signature`, `--attempt`) |
| `cubrid-tcr link CASE --issue KEY --relation R [--signature ID]` | Link a testcase to a `CBRD-*` or `CUBRIDQA-*` issue (`origin`, `tracks`, `suspected`, `fixed_by`) |
| `cubrid-tcr note CASE --body TEXT [--ref REF]... [--reason REASON]` | Append an analysis note to a testcase. `--reason` (`resolved`, `collateral`, `other-branch`, `unstable`, `no-issue`) records why the failure needs no new JIRA issue (use `no-issue` only for one-off transient environment errors, not recurring infra/CTP defects that need a `CUBRIDQA-*` issue); it holds only until the testcase fails again |
| `cubrid-tcr blocker add\|update\|show\|retire\|link\|pr ...` | Manage blockers, culprit metadata, required/optional fix PRs, and linked signatures or rules |
| `cubrid-tcr blockers [--key K]... [--branch B] [--ready-only] [--all]` | List blockers with live JIRA/PR readiness, owner, drift flags, and `--affected-days` open PRs |
| `cubrid-tcr unblock --pr N [--branch B] [--offline]` | Check whether a PR's latest failing suites are unblocked on the target branch |
| `cubrid-tcr rule add ...` / `rule retire ID --reason TEXT` | Dry-run or commit (`--yes --approved-by`) a known-issue rule, or retire an existing rule |
| `cubrid-tcr rules [--audit] [--all]` | List rules and audit expiry (`14` days), JIRA resolution, and blocker readiness |
| `cubrid-tcr validate` | Check foreign keys, cross-testcase tags, rule `tracks` links, and format invariants |
| `cubrid-tcr log [CASE] [--limit N]` | Print write audit records from the `event` table (default `50`) |
| `cubrid-tcr backup [--out PATH]` | Write a consistent SQLite snapshot (default `backups/registry-<UTC>.sqlite3`) |
| `cubrid-tcr export` | Dump all registry tables as TOML to stdout for review |

### Suites, exit codes, and environment variables

- **Suites**: writes and lookups accept `sql`, `medium`, `shell`, and CI aliases `test_sql`, `test_medium`, `test_shell`. `show` and `check` also accept `sql_by_cci` and `test_sql_by_cci`.
- **Exit codes**: `0` for normal completion and all `check` verdicts (`no_match`, `known`, `known_job`, `fix_missing`, `fix_present`, `expired`, `unknown`); `1` when `validate` detects invariant problems; `2` for invalid arguments, missing `--engine-repo`, or `RegistryError`/`OSError`/`ChronicleError` (including `cubrid-tcc` exit `3` ambiguous identity).
- **Global options**: `--database PATH`, `--actor NAME`, `--json`, and `--no-color` work before or after the subcommand.
- **Environment variables**:
  - `TCR_DB`: override default DB path (`$XDG_DATA_HOME/cubrid-tc-registry/registry.sqlite3` or `~/.local/share/cubrid-tc-registry/registry.sqlite3`).
  - `TCR_ACTOR`: override `actor` written to records and `event` (defaults to OS user).
  - `TCR_ENGINE_REPO`: default local `CUBRID/cubrid` clone path for `check`, `blocker`, `blockers`, and `unblock`.
  - `TCR_TC_PUBLIC_REPO` / `TCR_TC_PRIVATE_REPO`: local `CUBRID/cubrid-testcases` and `CUBRID/cubrid-testcases-private-ex` clone paths for TC fix checks.
  - `CUBRID_JIRA_USER` / `CUBRID_JIRA_PASSWORD`: optional JIRA basic auth credentials (falls back to `~/.netrc`, then anonymous access).
  - `NO_COLOR`: disable Rich colorized output when set to any non-empty value.

## Architecture and development

`cubrid-tcr` has no web server or background daemon. External read-only patrol and notification consumers such as `cubrid-tcr-patrol` live separately in `my-cubrid-workflow` and consume `cubrid-tcr blockers --json` and `cubrid-tcr unblock --json`. See [ARCHITECTURE.md](./ARCHITECTURE.md) and the workflow diagram at [assets/architecture/verdict-and-readiness-light.svg](./assets/architecture/verdict-and-readiness-light.svg) for internal module boundaries and SQLite schema details.

```bash
just verify           # Run unittest suite and ruff lint checks
just readme-diagrams  # Regenerate README and ARCHITECTURE SVGs from Archify JSON sources
just install          # Reinstall cubrid-tcr CLI and bundled skills from the primary main checkout
just install-skills   # Install skills/cubrid-tcr to ~/.agents, ~/.claude, ~/.codex, and ~/.gemini/config/skills
```

No `LICENSE` file is present in this repository yet.
