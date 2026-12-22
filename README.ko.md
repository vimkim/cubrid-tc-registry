<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/hero-light.svg">
    <img src="./assets/readme/hero-light.svg" width="100%" alt="cubrid-tc-registry: CUBRID CI 테스트케이스 지식 저장소, 블로커 준비 상태 및 사람 승인 Known-Issue 판정 도구">
  </picture>
</p>

<p align="center"><a href="./README.md">English</a> · <strong>한국어</strong></p>

`cubrid-tc-registry`(`cubrid-tcr`)는 CUBRID CI 실패 시그니처, JIRA 이슈 링크, 분석 메모, 블로커, 사람 승인 Known-Issue 규칙을 SQLite WAL(`registry.sqlite3`)에 관리하는 Python CLI 도구다. `cubrid-tcc` 이력, `cubrid-ci` 시도 번들, JIRA, GitHub, `cubrid-xref`, 로컬 `git` 저장소를 조합해 보수적인 실패 판정과 PR 언블록 계획을 출력한다.

## 동작 방식

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="CLI, SQLite 저장소, cubrid-tcc 어댑터, cubrid-ci 시도 리더, 실시간 외부 리더, 판정 엔진, 블로커 준비 상태 엔진으로 구성된 cubrid-tc-registry 아키텍처">
  </picture>
</p>

`cubrid-tcr`은 CI 실행 로그를 중복 저장하지 않고 큐레이션된 지식만 `registry.sqlite3`에 보관한다. 실패를 점검할 때 `cubrid-tcc`의 실패 이력이나 `cubrid-ci`의 시도 번들을 읽고 실시간 JIRA 해결 상태, GitHub PR 머지 여부, `cubrid-xref` 연관 PR, `git` 조상 관계를 확인한 뒤 순수 판정 엔진과 블로커 준비 상태 엔진을 실행한다. `check` 판정을 바꾸는 `rule` 쓰기는 `--yes --approved-by` 사람 승인 관문을 거쳐야 반영된다.

CUBRID CI 생태계에서 세 도구는 각자 독립적인 역할을 맡는다.

| 도구 | 역할 | 주요 저장소 | 상위 CI 인프라 연동 |
|---|---|---|---|
| `cubrid-ci` (Rust CLI) | 단일 커밋의 SHA-256 인덱스 증거 번들 수집 및 오프라인 검증(`verify`) | 스위트 시도 디렉터리(`attempts/<attempt>/<suite>/`) | GitHub Actions(`CUBRID/cubrid` `gha-ci.yml`)와 내부 HTTP 결과/증거 서버에서 수집 |
| `cubrid-tc-chronicle` (`cubrid-tcc`, Python CLI + Web UI) | 여러 실행에 걸친 통과/실패 이력과 로그 색인 | `history.sqlite3`(Layout v5)와 `objects/` | GitHub Actions와 내부 결과 저장소를 독자적으로 동기화(`cubrid-ci` 번들은 읽지 않음) |
| `cubrid-tc-registry` (`cubrid-tcr`, Python CLI) | 테스트케이스 지식, 블로커, 사람 승인 규칙 관리 및 7종 판정·PR 언블록 안내 | `registry.sqlite3`(SQLite WAL, 10개 테이블) | `cubrid-tcc` JSON 출력과 `cubrid-ci` 시도 번들을 모두 소비하며 JIRA, GitHub, `cubrid-xref`, `git`과 연동 |

모듈 구성, 10개 테이블 스키마, 판정 결정 트리, 블로커 상태 머신, 어댑터 규약은 [ARCHITECTURE.ko.md](./ARCHITECTURE.ko.md)에서 자세히 다룬다.

## 빠른 시작

기본 `main` 체크아웃에서 `cubrid-tcr` CLI와 에이전트 스킬을 설치하거나 체크아웃 안에서 `uv`로 바로 실행한다.

```bash
just install
cubrid-tcr show cbrd_27179
cubrid-tcr check --case cbrd_27179 --suite shell --engine cd24a21 --stack-file core.txt
```

## 실행 결과 예시

수정 PR이 `develop`에 머지되었으나 테스트 커밋에 아직 들어가지 않은 실패를 점검할 때(`cubrid-tcr check`):

```text
verdict: fix_missing
  rule rule-27179 (CBRD-28395 [blocker CBRD-28395]): fix_missing. CUBRID/cubrid#8601 (8f3a91c0d21e) merged on develop: GitHub compare: cd24a21 lacks CUBRID/cubrid fix 8f3a91c0d21e.
    not covered: Different assertion or stack frames
```

외부 자동화 소비자를 위해 활성 블로커를 JSON으로 조회할 때(`cubrid-tcr blockers --key CBRD-28395 --json`):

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

특정 PR의 최신 실패가 `develop` 기준으로 언블록되었는지 확인할 때(`cubrid-tcr unblock --pr 8753`):

```text
PR #8753 (OPEN, base: develop, head: fix/my-pr)

shell: READY TO UNBLOCK (run 38868725373, engine cd24a21abcd0, tc develop@a1b2c3d4e5f6)
  - shell/_01_basic/cbrd_27179/cases/cbrd_27179.sh  (sig: sig-27179-oom) -> blocker CBRD-28395 [READY] [in tested: missing] owner: vimkim (jira)
  => action: rebase/merge develop into engine PR #8753
```

## 사용법과 설정

### 참조 기록과 판정 규칙의 분리

`cubrid-tcr`은 누구나 추가할 수 있는 참조 지식과 `check` 판정을 바꾸는 규칙을 분리한다.

| 레코드 | 역할 | 누가 기록하나요 | `check` 판정 변경 |
|---|---|---|---|
| `signature` | 실패 패턴(안쪽 프레임 우선 스택 목록, 필수 문자열, 또는 텍스트 전용 패턴) | 사람, 에이전트, 스크립트 | 변경 안 함 |
| `occurrence_signature` | `cubrid-tcc`의 특정 실패 건(`run`, `shard`, `ordinal`)에 시그니처 태깅 | 사람, 에이전트, `--record` | 변경 안 함 |
| `issue_link` | 테스트케이스와 JIRA 키 연결(`origin`, `tracks`, `suspected`, `fixed_by`) | 사람, 에이전트 | 절대 변경 안 함 |
| `note` | `--ref` 참조를 붙일 수 있는 누적 분석 메모 | 사람, 에이전트 | 변경 안 함 |
| `blocker` | 원인 PR/커밋(`culprit`), `fix_issue`, 필수/선택 수정 PR, 담당자 추적 | 사람, 에이전트 | 연결된 `rule`과 `unblock`에 반영 |
| `rule` | `--signature` 또는 `--job-contains` 대상의 Known-Issue 규칙 | 사람 승인 필수(`--yes --approved-by`) | 변경함(`known`, `known_job`, `fix_*`, `expired`, `unknown`) |
| `event` | 시각, `actor`, 명령어, 변경 전후 JSON을 남기는 누적 감사 로그 | 시스템 자동 기록 | 감사 전용 |

### 7가지 판정과 보수적 우선순위

`cubrid-tcr check`는 일곱 가지 판정 가운데 하나를 돌려준다.

| 판정값 | 의미 | 후속 조치 |
|---|---|---|
| `no_match` | 매칭된 활성 규칙이 없음 | 신규 또는 미분류 실패로 분석 |
| `known` | 시그니처 규칙에 매칭되고 만료 전이며 JIRA가 미해결이거나 필수 수정 PR이 미머지 상태 | 기존 이슈 또는 블로커에서 추적 |
| `known_job` | `--job-contains` 잡 규칙만 매칭됨(잡이 불안정하지만 개별 증상은 별도 분석 필요) | 해당 실패 증상 개별 확인 |
| `fix_missing` | 수정 PR이 대상 브랜치에 머지되었거나 JIRA가 `Fixed`/`Done`이지만 테스트 커밋에 수정이 없음 | PR을 `develop`으로 리베이스하거나 TC 브랜치 동기화 후 재실행 |
| `fix_present` | 테스트 커밋에 수정이 이미 포함되었는데도 다시 실패함 | 불완전한 수정이나 새 회귀 가능성 재분석 |
| `expired` | 매칭된 규칙의 `--expires` 기한이 지남 | 상태를 다시 확인하고 기한 연장 또는 은퇴 |
| `unknown` | 스택/실패 텍스트 없음, `--offline`, JIRA/GitHub 조회 오류, 또는 `Fixed`/`Done` 외 해결값 | `--stack-file` 전달, 네트워크/인증 점검, 해결값 확인 |

규칙 여러 개가 한 번에 매칭되면 `fix_present > expired > unknown > fix_missing > known > known_job` 순서로 더 보수적인 판정이 전체 `verdict`가 된다.

온라인 `check`는 `CUBRID/cubrid` Git 체크아웃을 가리키는 `--engine-repo` 또는 `TCR_ENGINE_REPO`가 필요하다(미지정 시 종료 코드 `2`). `check`는 `git fetch`를 자동으로 실행하지 않으며, 테스트 커밋이 로컬 체크아웃에 없으면 `verdict.py`와 `live.py`가 읽기 전용 GitHub Compare API(`gh api repos/<repo>/compare/...`)로 대체 확인한다.

### 블로커와 PR 언블록 추적

블로커를 등록·갱신하고 수정 PR과 언블록 가능 여부를 확인한다.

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

`blockers --json`은 외부 소비자를 위한 `schema_version: 1` 브리지 규약을 제공한다. 각 블로커 항목에는 중복 없는 순서 목록 `wait_keys`(`[fix_issue, id]`), `readiness`(`READY`, `PARTIAL`, `IN_PROGRESS`, `NEEDS_FIX_PR`, `BRANCH_MISMATCH`, `UNTRACKED`, `UNKNOWN`), `unblock_action`(`REBASE_ENGINE`, `REBASE_ENGINE_AND_SYNC_TC`, `RERUN_OR_SYNC_TC`, `RETIRE_RULE`), `owner`/`owner_source`(`jira > fix_pr > local > culprit > unassigned`)가 담긴다. `--key KEY`를 주면 은퇴한 블로커까지 포함해 찾고 찾지 못한 키는 `missing_keys`에 반환한다.

`unblock --pr N`은 `cubrid-tcc failures --pr N --latest-run` 결과와 로컬 태그, 블로커, 규칙을 결합해 스위트별 상태를 `NEEDS ANALYSIS`, `STILL BLOCKED`, `READY TO UNBLOCK` 가운데 하나로 판정한다.

### `cubrid-ci` 시도 일괄 검사

```bash
cubrid-tcr check --ci-attempt ~/.local/share/cubrid-ci-data/.../attempts/1/test_shell --record --json
```

`check --ci-attempt`는 `DIR/summary.json`(`schema_version` `2`, `3`, `4`)과 `DIR/failures/*/metadata.json`(`schema_version` `2`)을 읽고 각 샤드의 `shards[].build.sha`와 `shards[].testcases.sha`를 사용한다. 버전 `4`에는 선택한 `commit`과 `tested` 리비전도 들어 있다. PR 실행은 PR head와 base를 임시로 머지한 커밋을 테스트하므로, `check`는 이 값들이 모든 샤드와 일치하는지 확인하고 출력에 함께 싣는다. `summary.json`에 `rerun.mode == "carried_forward"`가 들어 있으면 재실행 계보를 표시하고 실패 목록이 원본 시도에 있음을 알린다. `test_sql_by_cci`는 Chronicle 스위트가 없어 `history.available`이 `false`로 나오고 `--record`를 건너뛰지만, 매칭되는 `sql` 시그니처 규칙과 잡 규칙은 정상 평가한다. `--record`는 `message.txt`가 해당 테스트케이스 시그니처 중 정확히 1개와 매칭될 때만 `occurrence_signature`를 저장한다(`added`, `unchanged`, `no_stack`, `no_single_match`, `no_occurrence`).

### 시그니처, 링크, 메모, 규칙 관리

```bash
cubrid-tcr signature add cbrd_27179 --suite shell --id sig-27179-oom \
  --label "pgbuf_fix assertion" --frames pgbuf_fix_debug,heap_get_class_info --text "Assertion failed"
cubrid-tcr signature add cbrd_27179 --suite shell --id sig-27179-nok \
  --label "NOK timeout" --text "NOK" --text "timed out"
cubrid-tcr signature attach cbrd_27179 --suite shell --run 38868725373 --shard 01 --stack-file message.txt
cubrid-tcr link cbrd_27179 --suite shell --issue CBRD-28395 --relation tracks --signature sig-27179-oom
cubrid-tcr note cbrd_27179 --suite shell --body "Reproduced after PR #8537" --ref "PR#8537"

# 1단계: 드라이런 확인 (DB에 쓰지 않음)
cubrid-tcr rule add --id rule-27179 --signature sig-27179-oom \
  --issue CBRD-28395 --blocker CBRD-28395 --not-covered "Other stack frames or assertions"
# 2단계: 사람 승인 후 기록
cubrid-tcr rule add --id rule-27179 --signature sig-27179-oom \
  --issue CBRD-28395 --blocker CBRD-28395 --not-covered "Other stack frames or assertions" \
  --yes --approved-by vimkim

cubrid-tcr rules --audit
cubrid-tcr rule retire rule-27179 --reason "CBRD-28395 fixed and verified"
```

### 전체 명령어 표

| 명령어 | 설명 |
|---|---|
| `cubrid-tcr show CASE [--days N \| --all] [--live]` | Chronicle 실패 이력(PR/브랜치/시그니처 요약)과 링크, 시그니처, 블로커, 규칙, 메모 출력 |
| `cubrid-tcr check (--case CASE \| --job NAME) --engine SHA` | 단건 실패나 잡 단위 노이즈를 활성 규칙과 대조(`--stack-file`, `--tc-sha`, `--offline`, `--no-context`) |
| `cubrid-tcr check --ci-attempt DIR [--record] [--offline]` | `cubrid-ci` 시도 스위트 디렉터리의 모든 실패를 일괄 판정하고 유일 매칭 시 시그니처 태깅 |
| `cubrid-tcr signature add CASE --id ID --label TEXT` | 안쪽 프레임 우선 스택 시그니처 또는 텍스트 전용 시그니처 등록(`--frames`, `--text`) |
| `cubrid-tcr signature attach CASE --run ID --shard N --stack-file F` | Chronicle 실패 건에 시그니처 연결(`--signature`, `--attempt`) |
| `cubrid-tcr link CASE --issue KEY --relation R [--signature ID]` | 테스트케이스와 `CBRD-*` 또는 `CUBRIDQA-*` 이슈 연결(`origin`, `tracks`, `suspected`, `fixed_by`) |
| `cubrid-tcr note CASE --body TEXT [--ref REF]... [--reason REASON]` | 테스트케이스에 분석 메모 추가. `--reason`(`resolved`, `collateral`, `other-branch`, `unstable`, `no-issue`)은 새 JIRA 이슈가 필요 없는 사유를 기록하며(`no-issue`는 조치가 필요 없는 일회성 환경 오류에만 사용, 재발 가능한 인프라·CTP 결함은 `CUBRIDQA-*` 이슈 연결), 그 TC가 다시 실패하기 전까지만 유효하다 |
| `cubrid-tcr blocker add\|update\|show\|retire\|link\|pr ...` | 블로커, 원인 메타데이터, 필수/선택 수정 PR, 연결된 시그니처·규칙 관리 |
| `cubrid-tcr blockers [--key K]... [--branch B] [--ready-only] [--all]` | 블로커의 실시간 JIRA/PR 준비 상태, 담당자, 드리프트 플래그, `--affected-days` 오픈 PR 조회 |
| `cubrid-tcr unblock --pr N [--branch B] [--offline]` | PR의 최신 실패 스위트가 대상 브랜치 기준으로 언블록되었는지 확인 |
| `cubrid-tcr rule add ...` / `rule retire ID --reason TEXT` | Known-Issue 규칙 드라이런·승인 등록(`--yes --approved-by`) 및 은퇴 |
| `cubrid-tcr rules [--audit] [--all]` | 규칙 목록 조회 및 만료(`14`일 이내), JIRA 해결값, 블로커 상태 감사 |
| `cubrid-tcr validate` | 외래 키, 교차 테스트케이스 태그, `tracks` 링크, 형식 불변식 검사 |
| `cubrid-tcr log [CASE] [--limit N]` | `event` 테이블 쓰기 감사 로그 조회(기본 `50`건) |
| `cubrid-tcr backup [--out PATH]` | SQLite 일관성 스냅샷 저장(기본 `backups/registry-<UTC>.sqlite3`) |
| `cubrid-tcr export` | 검토용으로 모든 레지스트리 테이블을 TOML 형식으로 표준 출력 |

### 스위트, 종료 코드 및 환경변수

- **스위트**: 쓰기와 조회 명령은 `sql`, `medium`, `shell` 및 CI 별칭 `test_sql`, `test_medium`, `test_shell`을 받는다. `show`와 `check`는 `sql_by_cci`, `test_sql_by_cci`도 받는다.
- **종료 코드**: `0`은 정상 완료와 모든 `check` 판정(`no_match`, `known`, `known_job`, `fix_missing`, `fix_present`, `expired`, `unknown`); `1`은 `validate`가 무결성 오류를 발견한 경우; `2`는 잘못된 인자, `--engine-repo` 미지정, 또는 `RegistryError`/`OSError`/`ChronicleError`(`cubrid-tcc`의 종료 코드 `3` 모호한 식별자 오류 포함)다.
- **전역 옵션**: `--database PATH`, `--actor NAME`, `--json`, `--no-color`는 서브커맨드 앞뒤 어디에나 둘 수 있다.
- **환경변수**:
  - `TCR_DB`: 기본 DB 경로 재정의(`$XDG_DATA_HOME/cubrid-tc-registry/registry.sqlite3` 또는 `~/.local/share/cubrid-tc-registry/registry.sqlite3`).
  - `TCR_ACTOR`: 레코드와 `event`에 기록되는 `actor` 재정의(기본값은 OS 사용자명).
  - `TCR_ENGINE_REPO`: `check`, `blocker`, `blockers`, `unblock`에서 사용할 로컬 `CUBRID/cubrid` 클론 경로.
  - `TCR_TC_PUBLIC_REPO` / `TCR_TC_PRIVATE_REPO`: TC 수정 반영 여부 확인 시 사용할 `CUBRID/cubrid-testcases` 및 `CUBRID/cubrid-testcases-private-ex` 로컬 클론 경로.
  - `CUBRID_JIRA_USER` / `CUBRID_JIRA_PASSWORD`: 선택적 JIRA 기본 인증 정보(없으면 `~/.netrc`, 이어서 익명 접근 시도).
  - `NO_COLOR`: 비어 있지 않은 값을 설정하면 Rich 색상 출력을 끈다.

## 아키텍처와 개발

`cubrid-tcr`에는 웹 서버나 백그라운드 데몬이 없다. `cubrid-tcr-patrol` 같은 읽기 전용 순찰·알림 소비자는 `my-cubrid-workflow` 저장소에 따로 있으며 `cubrid-tcr blockers --json`과 `cubrid-tcr unblock --json` 출력을 소비한다. 내부 모듈 경계와 SQLite 스키마 상세는 [ARCHITECTURE.ko.md](./ARCHITECTURE.ko.md)와 [assets/architecture/verdict-and-readiness-light.svg](./assets/architecture/verdict-and-readiness-light.svg)에서 확인할 수 있다.

```bash
just verify           # unittest 스위트 및 ruff 린트 실행
just readme-diagrams  # Archify JSON 소스에서 README 및 ARCHITECTURE SVG 재생성
just install          # 기본 main 체크아웃에서 cubrid-tcr CLI 및 동봉 스킬 재설치
just install-skills   # skills/cubrid-tcr를 ~/.agents, ~/.claude, ~/.codex, ~/.gemini/config/skills에 설치
```

이 저장소에는 아직 `LICENSE` 파일이 없다.
