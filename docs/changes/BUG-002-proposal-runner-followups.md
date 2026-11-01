# BUG-002 온톨로지 제안 실행기·화면 후속 정리

- 상태: **구현 완료(2026-11-01).** 슈퍼바이저가 범위를 검토·승인했다
- 작성: 2026-11-01, bug-002 세션(worktree `D:\opms_wt\bug002`, test/temp 4418d2e 기준)
- 범위: 서버(`api/runner.py`, `proposals/apply.py`, `proposals/check.py`)와 웹(`pages/ReviewPage.tsx`, `pages/review/ProposalPanel.tsx`,
  `api/client.ts`). 계약(contracts.py), State, Issue 코드, Protocol, 저장소 스키마, 의존성, settings.yaml, ontology/는 바꾸지 않는다

CR-003 교차 검토에서 남긴 결함 1건과 사소한 문제 3건을 묶었다.

## 1. (결함) 제안 결과 기록이 실패하면 행이 running에 영원히 남는다

### 증상
제안 생성은 끝났는데 결과 기록(`running → draft|invalid`) 중 운영 DB 예외(예: sqlite `OperationalError: database is locked`)가 나면
제안 행이 `running`으로 남는다. 같은 키로 다시 요청하면(A-17) 같은 행을 돌려받고, 화면은 A-18 대기 시간이 다 될 때까지 기다린다.
서버를 다시 띄우기(fail_stale) 전에는 풀리지 않는다.

### 원인
`src/registry/api/runner.py`:

- 246행 `written = store.transition(pid, from_={"running"}, to=result.status, ...)`가 try 밖에 있다
- 예외는 `execute()`의 바깥 `except`(182~183행)까지 올라가 `log.exception("작업 기록 실패 …")`만 남긴다. 행을 failed로 바꾸는 곳이 없다
- 같은 구멍이 233행 `store.get(pid)`에도 있다(running으로 바꾼 직후 읽기 실패)

### 수정
- running으로 바꾼 뒤의 일(행 읽기 → 생성 → 결과 기록)을 `_finish_proposal`로 떼고, `_execute_proposal`이 그 호출을 try로 감싼다.
  예외가 나면 `log.exception` 뒤 `failed(internal)`로 바꾼다(행에는 닫힌 코드와 고정 문장만, E42 그대로)
- 실패 기록(`_fail_proposal`)마저 예외를 내면 로그만 남기고 둔다. 행은 running(또는 queued)으로 남고,
  서버 시작 정리(`fail_stale(server_restarted)`)나 `registry ontology proposal reset <proposal_id>`(ops_commands.PROPOSAL_RESET)로 정리한다.
  로그 문장에 이 명령을 적는다
- 생성 함수의 예외 분류(GenerateFailed → 그 코드, 그 밖 → internal)와 reset 패배 로그(전이가 False)는 그대로다
- 바꾸지 않는 것: `queued → running` 전이 자체의 예외. 이때 행은 queued로 남고 생성은 시작하지 않는다(바깥 except가 로그만 남긴다).
  running이 아니므로 `_fail_proposal`의 조건부 전이는 어차피 쓰지 않는다. 시작 정리·reset이 정리한다

### 테스트(`tests/unit/test_runner.py`)
- 결과 기록(`→ draft`)에서 `OperationalError`를 내는 가짜 저장소(SqlProposalStore를 감싸 그 전이만 실패시킴): 행이 `failed`,
  `error_code == "internal"`, error는 고정 문장, 로그에 예외가 남는다. 검토 건은 그대로 in_review
- 실패 기록마저 실패하는 가짜 저장소: 예외가 실행기 밖으로 나오지 않고 행은 running, 로그에 reset 명령 안내가 남는다
- 행 읽기(`get`)가 실패하는 경우도 failed(internal)

## 2. (사소) 화면의 제안 대기가 취소되지 않고, 시간 초과 뒤 다시 시작하지 않는다

### 증상
- 검토 화면을 떠나거나 다른 검토 건으로 옮겨도 A-18 폴링이 계속 돈다. 늦게 끝난 폴링이 `getDraft(옛 reviewId)` 결과로 `setDraft`를 불러
  지금 보고 있는 검토 건의 화면을 옛 검토 건으로 덮을 수 있다
- 300초가 지나 `PROPOSAL_TIMEOUT`(408)이 나면 오류 문구만 보이고, 제안이 아직 진행 중이어도 다시 확인할 방법이 없다
  (`waitingProposal` 가드와 `[pendingProposal, reviewId]` 의존성이 그대로라 효과가 다시 돌지 않는다. 새로 고침만 남는다)

### 원인
- `web/src/pages/ReviewPage.tsx` 60~69행: 효과에 정리 함수가 없다. 끝난 뒤 결과가 지금 reviewId의 것인지 보지 않는다
- `web/src/api/client.ts` 122행 `waitForProposal`: 취소 수단(AbortSignal)이 없다. 대기 시간 300_000은 기본 인자로 흩어져 있다

### 수정
- `client.ts`: 대기 간격·제한 시간을 이름 붙은 상수로 모은다(`ACTION_WAIT`, `PROPOSAL_WAIT`. 값은 그대로 500ms/120s, 1000ms/300s).
  `waitForProposal(proposalId, { signal, intervalMs, timeoutMs })`로 바꾸고, 신호가 오면 다음 요청을 보내지 않고 기다림도 끊고
  `AbortError`로 끝난다. `request()`는 선택 인자 `signal`을 fetch에 넘긴다(다른 호출은 그대로)
- `ReviewPage.tsx`: 효과마다 `AbortController`를 만들고 정리 함수에서 끊는다(언마운트·reviewId 변경·제안 id 변경). 끊긴 대기의 결과와
  오류는 무시한다(`setDraft`·`setError`를 부르지 않는다). `waitingProposal` ref는 필요 없어져 지운다(StrictMode 이중 실행도 정리 함수가 막는다)
- 시간 초과: `waitForAction`과 같이 오류 문구를 그대로 보인다. 추가로 그 제안 id를 기억해 제안 카드에 '다시 확인' 버튼을 그린다.
  누르면 오류를 지우고 대기를 다시 시작한다(첫 A-18이 곧바로 지금 상태를 읽는다). 진행 중이 아니게 되면 버튼은 사라진다.
  자동으로 무한히 다시 시작하지 않는다(서버가 running에 갇힌 경우 끝없이 폴링하지 않게. 1번 수정으로 그 경우는 드물어진다)
- 바꾸지 않는 것: 계약, A-16 대기(`waitForAction`) 동작, 판단 기준(진행 중 여부는 서버 상태 `PROPOSAL_IN_FLIGHT`만 본다)

### 테스트(vitest)
- `web/src/test/proposalWait.test.tsx`(직접 만든 fetch 대역. A-18 응답을 테스트가 늦게 풀어 준다):
  - 다른 검토 건으로 옮긴 뒤 옛 제안의 A-18이 끝나도 옛 검토 건의 A-04를 다시 부르지 않고 화면도 새 검토 건 그대로다
  - 언마운트 뒤 옛 A-18이 끝나도 A-04를 다시 부르지 않는다
  - 제한 시간이 지나면 시간 초과 문구와 '다시 확인'이 보이고, 누르면 A-18을 다시 묻고 끝난 제안으로 화면을 다시 그린다
- `waitForProposal` 단위: 신호를 끊으면 다음 요청 없이 AbortError, 제한 시간이 지나면 PROPOSAL_TIMEOUT

## 3. (사소) sync 뒤 표시하지 않은 approved 제안을 다시 apply하면 엉뚱한 안내가 나온다

### 증상
`registry ontology sync --allow-dirty`처럼 sync 뒤 mark-synced를 하지 않으면 제안은 approved로 남는다. 이때 다시 apply하면
"운영 DB에는 approved인데 ontology/에 이 제안의 조각이 없다. git 기록을 확인한다"(커밋한 뒤) 또는
"ontology/가 배포된 원본도 … 아니다"(커밋 전)가 나온다. 실제로는 이미 반영이 끝났고 할 일은 `mark-synced`다.

### 원인
`src/registry/proposals/apply.py` 736~737행: 3(a) 판정(`p.fresh`)은 '원본 == Neo4j 현재'만 본다. sync가 끝나 Neo4j 현재가 이미 이 제안을
담고 있는 경우를 구분하지 않는다. 커밋하지 않았으면 그 전에 `_prepare`(634행)가 일반 오류로 멈춘다.

### 수정
- `apply_proposal`에서 상태가 approved이고 `new_codes`가 비어 있지 않으며 모두 Neo4j 현재 스냅샷에 있으면(`synced.current_codes`.
  mark-synced의 applied 판정과 같은 기준) `_prepare` 전에 멈추고 `ops_commands.PROPOSAL_MARK_SYNCED`를 안내한다. 아무것도 쓰지 않는다.
  E40(커밋 안 된 반영을 운영 기록으로 남기지 않는다)에 맞춰 '커밋 전이면 커밋 먼저'를 함께 적는다. PRD 11절 apply 항목에 한 문장 더한다
- 바꾸지 않는 것: 조각이 정말 없는 경우(git으로 되돌림)의 기존 문구와 거부

### 테스트(`tests/unit/test_proposal_apply.py`)
- apply 뒤 Neo4j 현재를 반영 결과(0.4.0)로 바꾼 환경에서 다시 apply: 커밋한 경우·커밋 전(대상 파일이 변경으로 보임) 모두 mark-synced 안내,
  원본 바이트와 행 상태(approved) 그대로
- 기존 `test_approved_without_fragment_is_refused`는 그대로 통과(조각 없음 문구 유지)

## 4. (정리) 쓰지 않는 상수 제거

`src/registry/proposals/check.py` 46~48행 `PRE_CODES`·`COMPILE_CODES`·`ADDITIVE_CODES`는 src·tests·docs·web·eval·scripts 어디서도 쓰지 않는다.
지우고, 검사 코드 목록은 같은 자리의 주석으로 남긴다. `is_valid_name`·`TERMINAL_STATUSES`·`total_changes`는 테스트와 공개 도우미가 써서 둔다.

## 결정
- D1. 1번은 결과 기록뿐 아니라 running 뒤의 행 읽기까지 같은 try로 묶는다. 같은 증상(running 고착)의 같은 원인이라서다
- D2. 실패 기록마저 실패하면 더 시도하지 않는다(같은 DB가 잠겨 있을 가능성이 크고, 재시도 루프는 실행기를 붙잡는다). 시작 정리·reset이 복구 경로다
- D3. 2번 시간 초과 뒤에는 자동 재시작 대신 '다시 확인' 버튼을 둔다. 대기 시간 상수는 바꾸지 않고 이름만 붙여 한곳에 모은다
- D4. 3번 판정은 mark-synced와 같은 함수(`current_codes`)와 같은 조건(new_codes ⊆ 현재)을 쓴다. 충돌(approved끼리 코드가 겹침)이어도 같은 안내를 하고,
  충돌 보고는 mark-synced 출력과 reconcile 검사 9에 맡긴다
