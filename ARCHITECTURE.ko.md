<p align="center"><a href="./ARCHITECTURE.md">English</a> · <strong>한국어</strong> · <a href="./README.ko.md">README</a></p>

# `cubrid-tc-registry` 아키텍처

`cubrid-tc-registry`(`cubrid-tcr`)는 CUBRID CI 실패 분석, Known-Issue 판정, 블로커 준비 상태 추적을 담당하는 로컬 CLI이자 SQLite WAL 지식 저장소(`registry.sqlite3`)다. 이 문서는 코드베이스 모듈 구성, 데이터 모델, 순수 판정 엔진, 외부 어댑터 규약을 설명한다.

## 1. 범위와 생태계 배치

`cubrid-tcr`은 두 개의 독립적인 상위 CI 증거 도구 뒤에서 동작하며 웹 서버나 백그라운드 데몬을 두지 않는다.

- **상위 CI 소스**: GitHub Actions(`CUBRID/cubrid` `gha-ci.yml`)와 CUBRID 내부 HTTP 결과·증거 서버.
- **`cubrid-ci`**(Rust CLI): 단일 커밋(PR head, 임의 SHA, 또는 PR merge-base)의 SHA-256 인덱스 증거 번들을 스위트 시도 디렉터리(`attempts/<attempt>/<suite>/`)에 수집하고 오프라인 검증(`verify`)을 수행한다.
- **`cubrid-tc-chronicle`**(`cubrid-tcc`, Python CLI + 읽기 전용 Web UI): GitHub Actions와 내부 결과 저장소를 독자적으로 동기화해 `history.sqlite3`(Layout v5)와 `objects/`에 색인한다. `cubrid-ci` 번들은 읽지 않는다.
- **`cubrid-tc-registry`**(`cubrid-tcr`, Python CLI): 큐레이션된 테스트케이스 지식, 블로커, 사람 승인 규칙을 `registry.sqlite3`에 저장한다. `cubrid-tcc` 서브프로세스 JSON 출력과 `cubrid-ci` 스위트 시도 번들을 모두 소비하고, 실시간 JIRA REST, GitHub GraphQL, `cubrid-xref`, 로컬 `git` 조상 검사를 결합해 보수적인 판정(`check`)과 PR 언블록 계획(`unblock --pr`)을 출력한다.
- **외부 소비자**: `cubrid-tcr-patrol` 같은 읽기 전용 순찰·알림 도구는 `my-cubrid-workflow` 저장소에 따로 있으며 `cubrid-tcr blockers --json`과 `cubrid-tcr unblock --json` 출력을 사용한다.

## 2. 모듈 구성

`src/tcr` 패키지는 순수 판정·파싱 로직과 SQLite 저장소·외부 프로세스/네트워크 I/O를 분리한다(`src/tcr/__init__.py`에는 `__version__ = "0.2.1"`만 들어 있다).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="cubrid-tc-registry 모듈 아키텍처 다이어그램">
  </picture>
</p>

| 모듈 | 계층 | 역할 |
|---|---|---|
| `src/tcr/stack.py` | 순수 코어 | gdb 상세 스택과 CTP 요약 스택 파싱(`parse_stacks`), SHA-256 다이제스트(`digest`), 프레임·텍스트 시그니처 매칭(`is_subsequence`, `matches`) |
| `src/tcr/verdict.py` | 순수 코어 + I/O 헬퍼 | 순수 `scope_matches`와 `decide` 판정 엔진, 얇은 `read_issue`, `read_fix`, `_read_fix_remote`, `read_blocker_fix` 어댑터 |
| `src/tcr/readiness.py` | 순수 코어 | 7상태 블로커 준비 머신(`evaluate_blocker`), 5단계 담당자 결정(`resolve_owner`), `unblock_action_for_repos` |
| `src/tcr/store.py` | 얇은 I/O (SQLite) | SQLite WAL `Store`, 10개 테이블 `SCHEMA`, 온라인 마이그레이션(`_migrate_signature`, `_migrate_v2`), 멱등 쓰기, `event` 감사 로그, `validate`, `backup` |
| `src/tcr/chronicle.py` | 얇은 I/O (서브프로세스) | 명령별 고정 `SCHEMA` 버전으로 `cubrid-tcc --json`을 호출하고 `history`와 `status`를 병렬 조회 |
| `src/tcr/attempt.py` | 얇은 I/O (파일시스템) | `cubrid-ci` 시도 디렉터리(`summary.json` v2/v3/v4, `failures/*/metadata.json` v2)를 읽고 CI 스위트를 Chronicle·규칙 스위트로 매핑 |
| `src/tcr/live.py` | 얇은 I/O (HTTP / CLI / Git) | `httpx` JIRA REST 조회, 40건 단위 `gh api graphql` 배치 조회, `cubrid-xref` PR 탐색, `git` 및 GitHub Compare 조상 확인 |
| `src/tcr/view.py` | 순수 조립 + Chronicle 호출 | `cubrid-tcc` 이력·상태와 로컬 레지스트리 레코드를 합쳐 종합 브리핑 조립(`build`, `render`) |
| `src/tcr/render.py` | 출력 렌더링 | TTY 환경에서는 Rich 표/스타일을 지연 임포트해 출력하고, 파이프 또는 `NO_COLOR` 설정 시 일반 텍스트로 출력 |
| `src/tcr/cli.py` | CLI 디스패치 및 오케스트레이션 | 인자 파서, 쓰기 방지 센티널 `Testcase(id=-1)`(`resolve`), `_hits` 배치 캐시, `check_attempt`, `cmd_blockers`, `cmd_unblock`, `cmd_rules`, TOML `export` |

## 3. 지식 모델과 참조 대 판정 안전 원칙

`cubrid-tcr`은 자유롭게 누적할 수 있는 참조 지식과 CI 판정을 바꾸는 규칙 사이에 엄격한 경계를 둔다.

- **참조 레코드 (자유 쓰기, 판정 비변경)**:
  - `testcase`: `(repository, suite, path, variant)` 정규 식별자. `SUITE_REPOSITORY`는 `sql`·`medium`을 `CUBRID/cubrid-testcases`로, `shell`을 `CUBRID/cubrid-testcases-private-ex`로 매핑한다.
  - `signature`: 안쪽 프레임 우선 `frames` 목록이나 `required_text` 부분 문자열로 정의한 실패 패턴.
  - `occurrence_signature`: `cubrid-tcc`의 단일 실패 건 `(repository, run_id, attempt, shard, testcase_id, ordinal)`에 `signature_id`와 `stack_digest`를 태깅한다.
  - `issue_link`: 테스트케이스와 `CBRD-*` 이슈를 `('origin', 'tracks', 'suspected', 'fixed_by')` 관계로 연결한다(선택적 `signature_id` 포함). `check` 판정을 바꾸지 않는다.
  - `note`: 선택적 `refs` JSON 목록과 소프트 은퇴 필드(`retired_at`, `retired_reason`)를 둔 누적 분석 메모.
  - `blocker`, `blocker_pr`, `blocker_signature`: `culprit_*` 메타데이터(`confirmed` 또는 `suspected`), `fix_issue`, `owner`, `target_branch`가 지정된 필수·선택 수정 PR, 연결된 시그니처를 1급 객체로 추적한다.
- **사람 승인 판정 관문 (`rule`)**:
  - `rule`은 `check`가 평가하는 유일한 레코드다. `cmd_rule_add`는 기본적으로 DB를 수정하지 않는 `dry_run` 미리보기를 출력하며, `--yes`와 `--approved-by <name>`이 모두 없으면 쓰기를 거부한다.
  - 모든 `rule`은 제외 범위를 명시하는 `--not-covered`, 정확히 하나의 대상(`--signature` XOR `--job-contains`), 최소 하나의 추적 한계(`--issue`, `--expires`, `--blocker` 중 하나 이상)를 요구한다.
  - `rule retire`는 행을 삭제하지 않고 `retired_at`과 `retired_reason`을 기록한다.
- **자동 `tracks` 링크 부수 효과**:
  - `Store.add_rule`(`src/tcr/store.py`)은 `--issue` 없이 `--blocker`를 지정하면 블로커의 `fix_issue`를 상속하고, `issue`와 `sig`가 모두 있으면 `issue_link(..., relation='tracks', signature_id=sig_id)`를 자동 생성하며 `blocker_signature`에도 연결한다.
  - `Store._link_blocker_signature`와 `Store.update_blocker`는 블로커에 `fix_issue`가 존재하거나 새로 지정될 때 연결된 시그니처에 대한 `tracks` 링크를 자동 추가한다.
- **추가 전용 감사 로그 (`event`)**:
  - 모든 쓰기 메서드는 `BEGIN IMMEDIATE` 트랜잭션 안에서 `_event(command, entity, key, before, after)`를 호출해 시각, `actor`, 명령어, 엔티티 키, JSON `before`/`after` 변경 전후를 기록한다.

## 4. 저장소 아키텍처 (`registry.sqlite3`)

`Store.__init__`은 SQLite를 `timeout=30`, `isolation_level=None`, `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`으로 연다. 모든 쓰기는 `Store.write()` 안에서 `BEGIN IMMEDIATE`로 시작하며 `BaseException` 시 롤백하고 정상 종료 시 커밋한다.

### 테이블과 제약 조건

`SCHEMA`는 `src/tcr/store.py`에 10개 테이블을 정의한다.

1. `testcase`: `UNIQUE (repository, suite, path, variant)`, `CHECK (suite IN ('sql', 'medium', 'shell'))`.
2. `signature`: `CHECK (json_array_length(frames) > 0 OR json_array_length(required_text) > 0)`.
3. `occurrence_signature`: `testcase(id)`와 `signature(id)`를 참조하는 복합 기본 키 `(repository, run_id, attempt, shard, testcase_id, ordinal)`.
4. `issue_link`: `CHECK (relation IN ('origin', 'tracks', 'suspected', 'fixed_by'))`와 `(testcase_id, issue, relation, COALESCE(signature_id, ''))` 기반 고유 인덱스 `issue_link_uniq`로 NULL `signature_id` 중복을 막는다. `_link`에 `signature_id`를 넘기면 기존 `NULL` 행을 제자리에서 갱신한다.
5. `note`: `refs TEXT NOT NULL DEFAULT '[]'`, `retired_at`, `retired_reason`.
6. `blocker`: `culprit_repo`(`KNOWN_REPOS`), `culprit_pr > 0`, `culprit_confidence IN ('confirmed', 'suspected')` CHECK 제약.
7. `blocker_pr`: 복합 기본 키 `(blocker_id, repository, pr_number)`, `repository`, `pr_number > 0`, `required IN (0, 1)` CHECK 제약, `retired_at` 소프트 은퇴 지원.
8. `blocker_signature`: 복합 기본 키 `(blocker_id, signature_id)`.
9. `rule`: `CHECK ((signature_id IS NULL) <> (job_contains IS NULL))` 및 `CHECK (issue IS NOT NULL OR expires IS NOT NULL OR blocker_id IS NOT NULL)`.
10. `event`: `(entity, entity_key)`에 `event_entity` 인덱스 생성.

### 경합 안전 온라인 마이그레이션, 검증 및 백업

- **`_migrate_signature`와 `_migrate_v2`**: 구버전 DB를 열면 자동으로 업그레이드한다(`PRAGMA user_version` 기준 `SCHEMA_VERSION = 2`). SQLite에서는 트랜잭션 안에서 `PRAGMA foreign_keys`를 바꿀 수 없으므로, 트랜잭션 밖에서 `foreign_keys=OFF`를 설정한 뒤 `BEGIN IMMEDIATE`를 잡고 `sqlite_master` 또는 `PRAGMA user_version`을 재확인해 동시 프로세스 경합을 피한다. 이후 변경 테이블(`signature`, `issue_link`, `rule`)을 재생성하고 `PRAGMA foreign_key_check`를 통과한 뒤 커밋하며 `finally`에서 `foreign_keys=ON`을 복구한다.
- **`validate()`**: `PRAGMA foreign_key_check`, `occurrence_signature`의 `testcase_id` 일치 여부, `issue`가 있는 활성 시그니처 규칙의 `tracks` 링크 존재 여부, 모든 테이블의 `CBRD-\d+` 키 형식, `7-40`자리 16진수 `culprit_commit`, `signature.required_text`의 JSON 배열 여부를 검사한다. 문제가 있으면 `cubrid-tcr validate`는 종료 코드 `1`로 끝난다.
- **`backup`과 `export`**: `backup`은 SQLite 온라인 백업 API(`self.db.backup(target)`)로 `backups/registry-<UTC>.sqlite3`(또는 `--out PATH`) 스냅샷을 저장한다. `export`는 `event`를 제외한 9개 테이블을 `rowid` 순으로 TOML 형식으로 출력한다.

## 5. 스택 파싱, 시그니처 매칭 및 순수 7종 판정 엔진

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/architecture/verdict-and-readiness-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/architecture/verdict-and-readiness-light.svg">
    <img src="./assets/architecture/verdict-and-readiness-light.svg" width="100%" alt="사람 승인 규칙 관문, verdict.decide() 결정 흐름 및 다중 규칙 우선순위">
  </picture>
</p>

### 스택 파싱과 매칭 (`src/tcr/stack.py`)

- `parse_stacks(text)`는 먼저 gdb 상세 패턴(`_GDB_FRAME`: `#N [0xADDR in ]func (`)으로 줄을 훑고, gdb 프레임이 없을 때만 CTP 요약 패턴(`_CTP_FRAME`: `#N\tfunc\t`)으로 폴백한다. CTP 로그가 같은 코어 덤프를 gdb 상세와 요약 두 형식으로 모두 출력하므로 중복 매칭을 피하기 위한 설계다. `#0` 프레임이 나올 때마다 새 스택 목록을 시작하므로 다중 코어 로그도 분리된다.
- `matches(text, frames, required_text)`는 `required_text`의 모든 부분 문자열이 `text`에 포함되어야 통과한다. `frames`가 비어 있는 텍스트 전용 NOK 시그니처는 그것으로 매칭되며, `frames`가 있으면 `is_subsequence(frames, stack)`로 안쪽 프레임 우선 부분 수열이 파싱된 스택 중 하나에 존재하는지 확인한다.

### 스코프와 `verdict.decide()` (`src/tcr/verdict.py`)

1. `scope_matches(rule, job=..., stack_text=..., signature=...)`는 `--job-contains` 규칙이면 `"match"`/`"miss"`, `stack_text is None`이거나 프레임 시그니처인데 스택 프레임이 파싱되지 않으면 `"no_stack"`, 그 외에는 `stack.matches` 결과에 따라 `"match"`/`"miss"`를 돌려준다.
2. `decide()`는 단일 규칙을 결정론적으로 평가한다.
   - `scope == "miss"`면 `None` 반환.
   - `rule["expires"] < today`면 `expired`.
   - `scope == "no_stack"`이면 `unknown`.
   - `blocker_fix`가 있으면(`read_blocker_fix`가 활성 필수 블로커 PR이 모두 대상 브랜치에 머지되었음을 확인): JIRA 해결값이 `Fixed`/`Done` 외의 값이면 `unknown`으로 덮어쓰고, `blocker_fix.present is None`이면 `unknown`, `True`면 `fix_present`, `False`면 `fix_missing`을 반환한다.
   - `rule["issue"] is None`이면 `open_blocker_reason`이나 `effective_blocker`, 또는 만료일 문구와 함께 `known`을 반환한다.
   - 그 외에는 `IssueFacts`를 본다. 읽을 수 없으면 `unknown`, `resolution is None`이면 `known`, `{"Fixed", "Done"}` 밖이면 `unknown`, `fix`(`read_fix` / `_read_fix_remote`)가 `None -> unknown`, `True -> fix_present`, `False -> fix_missing`으로 매핑된다.
   - `decide()`가 `job_contains` 규칙에 `known`을 내면 `hit()`가 이를 `known_job`으로 바꾸고 개별 증상 분석 안내 문구를 덧붙인다.

### 우선순위, `--record`, `rules --audit` (`src/tcr/cli.py`)

- `_overall(hits)`는 매칭된 규칙이 없으면 `"no_match"`를, 있으면 `["fix_present", "expired", "unknown", "fix_missing", "known", "known_job"]`에서 가장 작은 인덱스를 골라 재분석이 필요한 판정이 항상 억제 판정보다 앞서게 한다.
- `check --ci-attempt --record`의 `_record`는 `message.txt`가 해당 테스트케이스 시그니처 중 정확히 1개(`len(cands) == 1`)와 매칭되고 Chronicle에도 해당 `(run_id, shard)`의 실패 건이 정확히 1건일 때만 `store.attach`를 호출한다(`added`, `unchanged`, `no_stack`, `no_single_match`, `no_occurrence`).
- `rules --audit`은 실시간 JIRA 이슈와 블로커 PR을 조회해 `EXPIRY_WARN_DAYS = 14`일 이내 만료 예정, JIRA `Fixed`/`Done` 해결, 연결 블로커 `READY` 상태, 블로커 드리프트 플래그를 함께 표시한다.

## 6. 블로커 준비 상태 머신과 PR 언블록 워크플로

`readiness.evaluate_blocker()`(`src/tcr/readiness.py`)는 일곱 가지 준비 상태를 계산한다.

| 준비 상태 | 조건 |
|---|---|
| `READY` | 모든 활성 필수 PR이 `target_branch`에 머지됨, 또는 필수 PR 없이 JIRA가 `Fixed`/`Done`이고 로컬 `origin/develop`에 `[<fix_issue>]` 커밋이 있음 |
| `PARTIAL` | 일부 필수 PR은 `target_branch`에 머지되었고 나머지는 `OPEN`/`DRAFT`이며 `BRANCH_MISMATCH`가 없음 |
| `IN_PROGRESS` | 필수 PR이 `OPEN`/`DRAFT` 상태이거나, 미고정 `cubrid-xref` 탐색 PR 중 `OPEN` PR이 있음 |
| `BRANCH_MISMATCH` | 필수 PR이 `target_branch`가 아닌 다른 브랜치에 머지되었고 남은 `OPEN`/`DRAFT` PR이 없음 |
| `NEEDS_FIX_PR` | `fix_issue`는 있지만 열려 있거나 머지된 활성 필수 PR이 없음(모두 미머지 종료된 경우 포함) |
| `UNTRACKED` | 필수 PR도 없고 `fix_issue`도 없음 |
| `UNKNOWN` | `--offline` 상태이거나 필수 PR 중 하나 이상을 읽지 못함 |

- **담당자 우선순위 (`resolve_owner`)**: `1. jira`(읽기 가능하고 `"unassigned"`가 아닌 JIRA 담당자) > `2. fix_pr`(`cubrid-tc-sync-bot*`를 제외한 첫 번째 PR 작성자) > `3. local`(`blocker["owner"]`) > `4. culprit`(`culprit_author`) > `5. unassigned`.
- **언블록 행동 (`unblock_action_for_repos`)**: `CUBRID/cubrid` + TC 저장소 -> `REBASE_ENGINE_AND_SYNC_TC`, 엔진만 -> `REBASE_ENGINE`, TC 저장소만 -> `RERUN_OR_SYNC_TC`, 필수 PR 없음 -> `RETIRE_RULE`.
- **드리프트 플래그**: `target_branch`에 PR이 머지됐는데 JIRA가 미해결일 때, JIRA가 `Fixed`/`Done`인데 필수 PR이 미머지일 때, JIRA 해결값이 `Fixed`/`Done`이 아닐 때, 은퇴한 블로커를 활성 규칙이 여전히 참조할 때, `cubrid-xref`가 미고정 PR을 발견했을 때 플래그를 붙인다.
- **`blockers --json` 브리지 규약**: `schema_version: 1`, `target_branch`, `blockers`(중복 없는 순서 목록 `wait_keys: [fix_issue, id]` 포함), `missing_keys`(매칭 안 된 `--key` 인자), `untracked_rules`를 반환한다.
- **`unblock --pr N` 스위트별 종합 판정**: `cubrid-tcc failures --pr N --latest-run` 결과를 로컬 태그, 블로커, 규칙과 결합하고 `READY` 블로커에는 실시간 `read_blocker_fix`를 실행해 각 스위트를 분류한다.
  - `NEEDS ANALYSIS`: 미분류 실패가 있거나 `fix_presence == "present"`인 실패가 있는 경우.
  - `STILL BLOCKED`: 미분류/이미 반영된 실패는 없지만 아직 준비되지 않은 블로커나 단독 규칙이 남아 있는 경우.
  - `READY TO UNBLOCK`: 모든 실패가 `READY` 블로커에 속하고 `fix_presence != "present"`여서 `rebase/merge` 및 `sync tc/pr-*` / `rerun` 행동을 안내하는 경우.

## 7. 외부 어댑터와 운영 불변식

- **`chronicle.py`**: `TIMEOUT = 300`초로 `cubrid-tcc <cmd> --json`을 실행하며 명령별 `schema_version`(`find: 2`, `history: 2`, `explain: 2`, `status: 1`, `coverage: 1`, `failures: 1`)과 필수 키를 검증한다. `history_and_status()`는 `ThreadPoolExecutor(max_workers=2)`로 `history`와 `status`를 병렬 조회한다. `cubrid-tcc`의 종료 코드 `3`(`ambiguous_identity`)은 `AmbiguousTestcase`로 올라가 `cli.py`에서 종료 코드 `2`로 변환된다.
- **`attempt.py`**: `summary.json`의 `schema_version` `2`, `3`(`commit`과 `rerun` 추가), `4`(`tested` 추가, `_tested`가 `commit` 및 모든 샤드와의 일치를 확인)와 `metadata.json`의 `schema_version` `2`를 읽는다. 워크플로우 HEAD 대신 `shards[].build.sha`와 `shards[].testcases.sha`를 사용하고 `rerun.mode == "carried_forward"`를 보고하며, `CHRONICLE_SUITE`(`test_sql_by_cci -> None`)와 `RULE_SUITE`(`test_sql_by_cci -> "sql"`)를 구분한다.
- **`live.py`**:
  - `read_prs_batch()`는 PR 목록을 `40`개씩 묶어 GitHub GraphQL 별칭 쿼리(`_graphql_chunk`)로 조회한다.
  - `read_issue_live()`는 `CUBRID_JIRA_USER`/`CUBRID_JIRA_PASSWORD` 또는 `~/.netrc` 인증을 사용한다. 인증된 요청이 `401`/`403`을 받으면 JIRA CAPTCHA 잠금을 피하려고 다른 자격 증명으로 재시도하지 않고 익명 요청 1회만 시도한다.
  - `discover_prs_for_issue()`는 `cubrid-xref --refresh --json` 결과를 읽으며 `cubrid-tc-sync-bot*`가 만든 미머지 닫힌 초안 PR을 걸러낸다.
  - `check_commit_in_target()`은 `git fetch`를 실행하지 않고 로컬 체크아웃(`git merge-base --is-ancestor`)을 먼저 확인한 뒤 커밋이 없으면 캐시된 `gh_compare_behind_by()`(`gh api repos/<repo>/compare/<fix>...<target>`)로 폴백한다.
- **읽기 전용 센티널과 키 정규화**:
  - `resolve(..., create=False)`와 `cmd_unblock`은 DB에 없는 테스트케이스에 대해 `Testcase(-1, ...)`를 반환하므로 `show`, `check`, `unblock`, `log`가 레코드를 쓰지 않는다.
  - `Store.attach()`는 Chronicle의 `attempt`가 `None`일 수 있지만 SQLite `PRIMARY KEY`가 `NOT NULL`이므로 `occurrence["attempt"] or 0`으로 정규화한다. SQLite 테이블 기본 키에는 `attempt`를 유지하지만 `Store.occurrence_tags()` 반환 맵의 키는 Chronicle의 미해석 `attempt = None` 모델에 맞춰 `attempt` 없이 `(repository, run_id, shard, ordinal)`을 사용한다.
  - `cli.py`의 `_shard_key()`는 선행 0을 제거(`"01" -> "1"`, `"00" -> "0"`)해 `cubrid-ci`의 0 패딩 샤드 문자열과 Chronicle 정수 샤드 키를 일치시킨다.
