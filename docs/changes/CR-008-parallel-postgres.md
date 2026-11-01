# CR-008 여러 문서 병렬 처리와 PostgreSQL 도입 범위

- 상태: **v2(교차 검토 [25]·[db] 반영, 슈퍼바이저 결정 반영, 2026-11-01)**
- v2 변경 요약:
  1. D1(표시 번호 중복)을 기존 결함 **BUG-004**로 따로 적었다(1.5절: 증상·원인·재현·수정·테스트). U1에서 고친다
  2. `review_task.review_no`·`source_doc.doc_no` **고유 인덱스**를 U1에 넣는다. 기존 DB에 중복이 있으면 만들지 않고 경고 로그 + reconcile **검사 10(가번호)**으로 보고한다(P20)
  3. 처리 상태의 상호 배제를 넓혔다. 웹 재개(A-06·A-07·A-12·A-13)와 CLI `resume`·`retry`도 `transition_review_task`로 들어간다. 실행기는 실패를 조건부로만 쓰고, `RunAlreadyStarted`는 상태를 덮지 않는다(P18·P19, [db] R3)
  4. 정적 검사 대상을 `Session(`·`.begin(`·`.connect(`·`exec_driver_sql`로 넓혔다. 읽기 세션은 flush·commit하면 실패한다(P7, [db] R1)
  5. 긴 CLI 쓰기: `migrate review-payloads`는 행마다 커밋하고, 긴 명령은 서버를 끄고 실행한다(P21, [db] R2)
  6. Neo4j 잠금 표에 공유 노드(`:Class`·`:Concept`·`:Supplier`)를 더했다. 불변식 '공유 노드에 관계를 만드는 트랜잭션은 `:OntologyVersion`을 먼저 잡는다'와 예약·폐기 테스트를 넣었다(I4·6.3, [db] R4)
  7. P5 근거에 `SqliteSaver` 안내('does not scale to multiple threads')와 그래도 쓰는 판단을 적고, langgraph 업그레이드 회귀 테스트·DECISIONS 항목을 더했다([25] R1)
  8. 데모 저장소 RLock은 `register_part` 전체(깊은 복사~예약 전환)를 감싸고 정적으로 확인한다([25] R2)
  9. 부하 확인은 `tests/load/`·마커 `load`로 기본 실행에서 뺀다(P22, [25] R4). 통과하면 `runner_workers` 기본값을 2로 올리고, 못 하면 1로 둔다(P23, S1)
  10. **8.4절 '다른 CR이 따를 규칙'**을 새로 두었다. CR-008 U1을 2차 묶음 맨 앞에 머지한다([25] R3, S6)
  11. 9.2 M3에 임대 펜싱(하트비트·결과 쓰기 조건, `lease_seconds` 검증, 하트비트 스레드), 꺼내기 고유 위반 롤백 테스트, `JobQueue`를 `registry/jobs.py`로 옮기는 후속을 더했다. M5 outbox에 멱등 키 `(review_id, type)` 고유를 더했다([db] B1·B2, [25] 사소)
  12. WAL 전환이 잠금으로 실패하면 계속하고 다음 연결에서 다시 시도한다(P6, [db] 사소)
  13. 9.4 '정할 것'에 슈퍼바이저 답을 적었다(S2 실제 모델 측정은 하지 않음, S3 F1은 후속, S4 의존성 승인은 사용자 몫)
- 작성: 2026-11-01, 2차 묶음 설계 세션(슈퍼바이저 opms-56 지시, `batch2-brief.md`). 사용자가 미결 결정을 슈퍼바이저에게 위임했다고 지침으로 전달받았다
- 원문 이슈: **#9 여러 문서 병렬 처리**, **#12 PostgreSQL 도입 범위**
- 기준: test/temp `4418d2e`(CR-003 U7 머지 뒤), docs/PRD.md(앵커로 참조), CLAUDE.md, docs/DECISIONS.md, CR-003 설계서(형식)
- 이 문서의 성격: **결정과 이전 계획이 중심이다.** 구현 범위는 새 의존성이 필요 없고 CLAUDE.md를 어기지 않는 것만이다. CLAUDE.md '하지 말 것'에 따라 PostgreSQL은 이번에 넣지 않는다.
  **'승인 필요(의존성)'이라고 표시한 항목은 이번 묶음에서 구현하지 않는다.** 9.2절 전체가 그렇다
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'. 슈퍼바이저 위임으로 확정을 요청한다):
  - Protocol(S5 승인): `OpsRepo`에 선언 둘을 더한다. `transition_review_task`(조건부 상태 전이)와 `duplicate_display_numbers`(reconcile 검사 10)이고, 구현은 `SqlOpsRepo`다. 실행기 대기열 Protocol `JobQueue`를 새로 둔다(`api/job_queue.py`. 노드는 보지 않는다). 기존 시그니처는 바꾸지 않는다
  - settings.yaml 새 키 `api.runner_workers`(U2에서 1, U5 load 확인이 통과하면 2. P23)
  - 운영 DB 스키마: 고유 인덱스 `uq_review_task_review_no`·`uq_source_doc_doc_no`(중복이 없을 때만 만든다, P20). 표·열은 바꾸지 않는다
  - 운영 DB 동작: SQLite **파일** DB를 WAL 모드로 열고, 쓰기 트랜잭션을 `BEGIN IMMEDIATE`로 시작한다. `migrate review-payloads --apply`는 한 트랜잭션이 아니라 행마다 커밋한다(P21)
  - CLI 동작: `registry resume`은 in_review일 때만, `registry retry`는 failed일 때만 시작한다. 재시작으로 processing에 남은 건을 위해 `registry retry --from-processing`을 둔다(P18)
  - 테스트 설정: `pyproject.toml`의 `testpaths`·`markers`(마커 `load`, P22)
  - PRD 문장: 1절 범위 표(130·132·136행), #web-api(A-02·A-06·A-07·A-12·A-13 행, '실행기'), #ops-db(1043행), #runtime('동시성', '시작 정리와 프로세스 하나 전제', 'migrate review-payloads', 운영 순서, reconcile 검사 10), 마지막 절(2238행)
- **바꾸지 않는 것**: State 필드, Issue 코드, interrupt payload(`ReviewPayload`), resume 형식, `contracts.py`(**계약 변경 없음.** C0 계약 단위에 이 CR 몫은 없다), Neo4j 그래프 모델, 의존성, uvicorn worker 1개 전제, `ontology/`, gold 기대값, LLM 호출 수·프롬프트

---

## 1. 배경과 현재 코드

### 1.1 이슈

- #9: 여러 문서를 올리면 한 건씩 차례로 처리돼, 마지막 문서는 앞 문서들이 다 끝날 때까지 기다린다
- #12: PRD는 뼈대 이후 운영 DB를 PostgreSQL로 옮기고 다중 프로세스·작업 큐로 간다고만 적었다(PRD:132·136·2238). 언제, 무엇을, 어떤 조건으로 옮길지 정해야 한다

### 1.2 현재 코드

| 위치 | 지금 동작 |
|---|---|
| `web/src/pages/UploadPage.tsx:66-84` | `start()`가 파일마다 `await uploadDocument`(A-01) → `await processDocument`(A-02)를 차례로 부른다. 첫 오류에서 반복을 멈추고 `setError`·`setBusy(false)`. 이미 올린 파일도 목록에 그대로 남는다 |
| `src/registry/api/runner.py:1-12, 140-156` | 작업 스레드 하나(`registry-runner`)와 메모리 `deque` 대기열. `_loop`가 그 스레드 안에서 `open_graph()`를 열고 작업을 FIFO로 돌린다 |
| `src/registry/api/runner.py:105-136` | `slot()`이 자리를 잡고, `submit()`이 파이프라인 작업이면 review_task를 무조건 `processing`으로 바꾼 뒤 넣는다 |
| `src/registry/api/app.py:1-11, 35-54` | uvicorn worker 1개 전제. 시작 때 `fail_stale`(queued·running 제안 → failed) → `Runner(...)` → `start()` |
| `src/registry/context.py:101-110` / `src/registry/cli.py:69-77` | 체크포인터는 `SqliteSaver(data/checkpoints.sqlite)`. CLI `_pipeline`이 같은 코드를 따로 갖고 있다 |
| langgraph-checkpoint-sqlite 3.1.2 `SqliteSaver` | 연결 하나(`check_same_thread=False`) + `threading.Lock`. 모든 접근이 `cursor()`의 잠금 안이다(`__init__.py:100, 188-208`). `setup()`이 `PRAGMA journal_mode=WAL` |
| `src/registry/stores/ops_repo.py:395-406` | 운영 DB 엔진. 파일 SQLite는 `create_engine(url)` 그대로다. 측정: `data/ops.sqlite`는 `journal_mode=delete`, `busy_timeout=5000`(pysqlite 기본 5초). SQLAlchemy 2.1.6 pysqlite는 레거시 트랜잭션(첫 DML 직전에만 BEGIN, `sqlalchemy/dialects/sqlite/pysqlite.py:702-709`) |
| `src/registry/stores/ops_repo.py:418-426` | `next_display_no`: `s.get(..., with_for_update=True)` 뒤 UPDATE. SQLite는 `FOR UPDATE`를 내지 않는다 |
| `src/registry/api/requests.py:109-119` | A-02: 상태를 읽고(`PROCESSABLE`) → 자리 → `submit`. 읽기와 쓰기가 원자적이지 않다 |
| `src/registry/api/requests.py:167-199` | 재개(A-06 등): `action_id = f(review_id, review_round)`가 `api_action` 기본키라 이중 요청이 무해하다 |
| `src/registry/service.py:152-156, 204-214` | `_start_guard`: 체크포인터에 thread가 있으면 `RunAlreadyStarted` |
| `src/registry/stores/product_repo.py:233-252, 295-351` | 예약: `:Sequence` 잠금 먼저. 등록: `:OntologyVersion` 잠금 → (신규) `:DedupeLock` → `:Part` … 자기 예약 |
| `src/registry/stores/neo4j_client.py:33-39` | 호출마다 세션 하나, `execute_read`·`execute_write`(드라이버가 일시 오류를 다시 돌린다) |
| `src/registry/stores/memory_product_repo.py:127-200` | 데모 백엔드의 제품 저장소. 잠금이 없다. `register_part`는 `master`를 깊은 복사해 고친 뒤 통째로 바꾼다 |
| PRD:130·132·136 | '병렬 처리', '다중 프로세스 동시 실행', '다중 프로세스 작업 큐'는 뼈대 범위 밖 |
| PRD:638, 1043, 1109, 1114 | 실행기는 작업 스레드 하나. 운영 DB는 `DATABASE_URL`만 바꿔 PostgreSQL로. 뼈대는 단일 프로세스(SQLite 쓰기 경합) |

### 1.3 시간은 어디에 쓰이나(LLM을 부르지 않고 기록으로 확인)

근거: DECISIONS:771 '실제 API 확인(10/31)', DECISIONS:783 'request_timeout 다시 정하기(D18)'.

| 항목 | 값 |
|---|---|
| spec_01~08 8건, 첫 검토까지 | **63.2초**(작업 스레드 하나라 차례로) |
| 단계 평균 | map_class **3.8초**, extract **5.4초**, normalize~review는 관측 간격 0.1초보다 짧음 |
| LLM 지연(성공 84건) | class_mapping 중앙값 3.15~3.36초, extract 중앙값 4.09~4.12초, 전체 최댓값 5.07초 |
| 대기 최대 | **54.9초**(일곱 번째 문서) |
| A-01·A-02 요청 | A-02는 대기열에 넣기만 한다. 반영(A-12) 0.14초. 업로드 요청은 파일 쓰기·운영 DB 몇 행이라 1초 미만 |

해석:
- 문서 하나에 약 9.2초, 그중 **97% 이상이 LLM 응답 대기(네트워크 I/O)**다. CPU는 거의 쓰지 않는다
- 한 문서 안에서는 extract가 map_class의 클래스를 써야 해서 노드를 병렬로 돌릴 수 없다. reasoning_effort는 이미 low다
- 사용자가 기다리는 시간은 대부분 **대기열 대기**다. 그래서 효과가 있는 방법은 **여러 문서를 동시에 처리하는 것**이고, I/O 대기라 스레드로 충분하다
- 화면 업로드를 병렬로 바꿔도 줄어드는 시간은 8건에 1초 미만이다. 병목이 아니다
- 추정(공급자 rate limit에 닿지 않고 호출 지연이 그대로라는 가정. U5 load 확인은 가짜 LLM이라 이 가정을 확인하지 못한다. 실제 모델 측정은 후속 F6): 작업 스레드 N개면 소요 ≈ ⌈8/N⌉ × 9.2초. N=2 약 37초, N=4 약 18초. 마지막 문서의 대기는 54.9초 → N=4에서 약 9초

### 1.4 조사에서 확인한 결함

작업 스레드를 늘리기 전에 고쳐야 할 것들이다. D1·D2·D3·D7·D10은 **지금도 있다**. FastAPI의 `def` 라우트는 스레드 풀에서 동시에 돌기 때문이다.

| 번호 | 결함 | 근거 | 이 CR |
|---|---|---|---|
| D1 | **표시 번호 중복** = **BUG-004**(1.5절) | 지금도 생기는 기존 결함이다. 작업 스레드 수와 상관없다 | U1 고침 |
| D2 | **A-02 이중 제출** | 두 요청이 동시에 `uploaded`를 읽으면 둘 다 start 작업을 넣는다. 두 번째 작업은 `RunAlreadyStarted` → 실행기가 검토 건을 `failed`로 덮는다(runner.py:200-206). 첫 작업은 `in_review`로 끝났는데도 그렇다. 차례로 두 번 보내면 이미 409다(상태가 processing). 작업 스레드가 둘 이상이면 두 작업이 같은 thread에서 **동시에** 돌 수 있다(LLM 중복 호출, 체크포인트 섞임) | U3 고침 |
| D3 | **저장분 유실** | `take_draft_edits_into_action`(ops_repo.py:669-684)이 저장분을 트랜잭션 밖에서 읽고(첫 DML 전), INSERT 뒤 그 검토 건의 저장분을 **모두** 지운다. 그 사이에 커밋된 `save_draft_edits`는 작업에 담기지 않고 지워진다. `discard_draft_edits`(686-696)도 같은 모양이다 | U1 고침 |
| D4 | **엔진 이중 생성** | `SqlOpsRepo.engine`은 `functools.cached_property`다. Python 3.12의 `cached_property`는 잠금이 없어, 처음 접근이 겹치면 엔진이 둘 생기고 `create_all`이 두 번 돈다. 하나는 닫히지 않는다(Windows 파일 잠금). API는 `fail_stale`이 먼저 만들어 지금은 드러나지 않는다 | U1 고침 |
| D5 | **롤백 저널 모드의 잠금 승격** | 운영 DB가 DELETE 저널이다. D1·D3을 고치려고 트랜잭션을 BEGIN(지연)부터 열면, 읽은 뒤 쓰는 트랜잭션은 잠금 승격에서 busy 처리기 없이 바로 `SQLITE_BUSY`가 날 수 있다(교착 회피). WAL에서는 `SQLITE_BUSY_SNAPSHOT`이다. 그래서 고칠 때는 **WAL + `BEGIN IMMEDIATE`를 함께** 넣어야 한다 | U1 고침 |
| D6 | **재시작 때 대기열 유실** | 대기열이 메모리라 재시작하면 review_task `processing`, api_action `queued`·`running`이 영원히 남는다(시작 정리는 제안만 한다). A-02는 uploaded·failed만 받는다(requests.py:33). 재개 작업이 재개 값을 소비하기 전에 실패하면, 같은 라운드의 다시 승인이 실패한 기존 작업을 200으로 돌려준다(requests.py:176-178) | **고치지 않음**(9.3 F1). 영속 작업 큐(9.2 M3)가 구조로 푼다 |
| D7 | **업로드 화면 일괄 중단** | 첫 오류에서 멈추고 이미 올린 파일이 목록에 남아, 다시 누르면 같은 파일이 또 올라간다(`duplicate_of` 경고). A-02가 429면 문서는 uploaded로 남는데 문서 현황은 failed에만 버튼이 있다(StatusPage.tsx:219) | U4 고침 |
| D8 | **그래프 열기 실패가 조용함** | `_loop`가 작업 스레드 안에서 `open_graph()`를 연다. 실패하면 스레드만 죽고 API는 계속 작업을 받아 `processing`이 쌓인다 | U2 고침 |
| D9 | **데모 제품 저장소의 경합** | `InMemoryProductRepo`의 예약·등록은 잠금 없는 읽고-고치고-쓰기다. 작업 스레드가 둘이면 같은 번호 예약, 등록 결과 덮어쓰기가 생긴다(Neo4j는 잠금이 막는다) | U1 고침 |
| D10 | **처리 상태의 프로세스 간 경합** | CLI `registry resume`·`retry`는 상태를 보지 않고 그래프를 돌리고(`retry_run`은 무조건 processing, service.py:234), 웹 재개의 `submit`도 무조건 processing이다. 서버와 CLI가 같은 검토 건을 동시에 돌릴 수 있다. 실행기는 실패 때 상태를 무조건 failed로 쓰므로(runner.py:200-206) 다른 쪽이 끝낸 `in_review`를 덮을 수 있다 | U2·U3 고침(P18·P19) |

### 1.5 BUG-004: 표시 번호 중복(기존 결함, U1에서 고친다)

**증상**: 업로드가 겹치면 서로 다른 문서·검토 건이 같은 `doc-NNNN`·`rv-NNNN`을 받는다. `review_no`·`doc_no`에는 고유 제약이 없어 아무 오류 없이 저장된다. `resolve_review_id("rv-0007")`(ops_repo.py:463-467)은 같은 번호의 건 중 아무거나 고르므로, CLI `registry resume rv-0007`이 다른 검토 건을 재개할 수 있다. 키(review_id·doc_id)는 ULID라 저장소 간 정합은 깨지지 않는다(원칙 13).

**언제 생기나**: 지금도 생긴다. 작업 스레드 수와 상관없다. FastAPI `def` 라우트는 스레드 풀에서 돌기 때문에 A-01 두 개(두 탭·두 사용자)가 겹치면 생긴다. `register_document`는 `doc`·`rv`를 따로 두 번 발급한다(service.py:178-179). CLI `registry run`과 서버처럼 프로세스가 달라도 같다. 화면이 파일을 차례로 올려서 한 사용자 안에서는 가려져 있다. [db] 검토가 확인한 개발 DB `data/ops.sqlite`(45행)에는 지금 중복이 없다.

**원인**: `next_display_no`(ops_repo.py:418-426)는 `s.get(IdSequenceRow, name, with_for_update=True)`로 읽은 뒤 UPDATE한다. 그런데
1. SQLite 방언은 `FOR UPDATE`를 내지 않는다
2. SQLAlchemy 2.1.6의 pysqlite는 레거시 트랜잭션이라 BEGIN을 첫 DML(UPDATE) 직전에야 낸다(`pysqlite.py:702-709`). 그래서 SELECT가 트랜잭션 밖에서 돌고, 두 연결이 같은 `next_value`를 읽은 뒤 둘 다 같은 값을 쓴다

**재현**(저장소 밖 scratch, 3회 반복):

```python
repo = SqlOpsRepo(f"sqlite:///{tmp}/ops.sqlite"); repo.next_display_no("rv")
bar = threading.Barrier(8)
def run():
    bar.wait()
    for _ in range(60):
        out.append(repo.next_display_no("rv"))
# 스레드 8개 → 480회 호출, 오류 0, 고유 번호 85·77·77개
```

**수정**(U1):
1. 쓰기 트랜잭션은 `write_session()`이 `BEGIN IMMEDIATE`로 시작한다(P6·P7). 읽기와 증가가 한 쓰기 잠금 안에 들어간다. 같은 scratch에서 480회 모두 고유였다
2. `with_for_update`를 그대로 둬 PostgreSQL에서는 행 잠금이 된다. 첫 행 INSERT가 `IntegrityError`면 한 번 다시 한다
3. 방어: 고유 인덱스 `uq_review_task_review_no`·`uq_source_doc_doc_no`. 기존 DB에 중복이 있으면 만들지 않고 경고 로그를 남기고 reconcile 검사 10이 보고한다(P20). 이미 생긴 중복을 고치는 일은 사람이 한다(표시 번호라 데이터 키에는 영향이 없다)

**테스트**(U1, 7절):
- 부하(보조, 순서와 무관한 단언): 스레드 8 × 60 → 480개 고유. 고치기 전 코드는 이 테스트에서 실패한다
- 결정적: `write_session()`을 잡은 동안 다른 연결(`timeout=0`)의 `BEGIN IMMEDIATE`가 `database is locked`. `next_display_no`의 첫 문장이 `BEGIN IMMEDIATE`이고 순번 SELECT가 그 뒤
- 첫 행 `IntegrityError` 재시도. 고유 인덱스: 새 DB에 생기고, 중복을 넣은 DB에서는 만들지 않고 경고, reconcile 검사 10이 그 번호들을 보고

---

## 2. 목표와 비목표

**목표**
- 한 프로세스 안에서 여러 문서를 동시에 처리할 수 있게 한다. 작업 스레드 수는 `api.runner_workers`이고, 이번 값은 1(지금과 같다)이다
- 2 이상을 켜기 위한 전제(아래 불변식 I1~I6)를 코드와 테스트로 만족시킨다(D1~D5, D8~D10 수정)
- BUG-004(D1)를 고치고 고유 인덱스로 막는다
- 대기열을 Protocol(`JobQueue`)로 떼어 PostgreSQL 작업 큐가 들어올 자리를 만든다
- 업로드 화면이 파일별로 성공·실패를 처리한다(D7)
- PostgreSQL 도입의 범위·순서·조건을 정한다(**계획만**, 9.2절)

**비목표**
- PostgreSQL, psycopg, langgraph-checkpoint-postgres, Alembic 추가 — **승인 필요(의존성)**
- 다중 프로세스(uvicorn workers > 1, 별도 작업 프로세스), 영속 작업 큐, 재시작 회복(D6)
- 화면의 병렬 업로드, 새 API, 계약 변경
- 한 문서 안의 노드 병렬화, LLM 호출 수·프롬프트 변경
- 등록 직렬화(`:OntologyVersion` 잠금) 완화(CR-003 S1)
- 실제 모델로 하는 측정(S2: 이번에는 하지 않는다)

---

## 3. 결정 목록

### 3.1 판단 기준: 안전성 불변식

작업 스레드를 2개 이상 켜도 되는지는 아래 여섯 가지로 판단한다. **U1~U3이 머지되기 전에는 I1·I2·I5·I6이 깨져 있어 2 이상은 안전하지 않다.** 그 뒤에는 한 프로세스 안에서 안전하다. SQLite에서 **여러 프로세스**는 여전히 지원하지 않는다(P14).

| 번호 | 불변식 | 지키는 곳 |
|---|---|---|
| I1 | 같은 review_id의 작업은 동시에 돌지 않는다. 그래서 한 thread_id에 그래프가 둘 돌지 않고, 실행기가 한 검토 건의 운영 DB 행을 동시에 쓰지 않는다 | `MemoryJobQueue`(P3) |
| I2 | 운영 DB의 모든 쓰기 트랜잭션은 시작(`BEGIN IMMEDIATE`)에서 쓰기 잠금을 잡는다. 잃어버린 갱신이 없고, 잠금 승격이 없어 즉시 BUSY가 나지 않는다. 기다림은 busy_timeout(5초) 안이고 쓰기 트랜잭션은 밀리초 단위다 | `SqlOpsRepo`(P6·P7) |
| I3 | 체크포인터는 연결 하나를 저장기 잠금으로 직렬화해 쓴다. thread_id끼리는 I1로 나뉜다 | `SqliteSaver`(P5) |
| I4 | Neo4j 쓰기의 잠금 순서가 고정이라 기다림 그래프에 순환이 없다. 관계를 만들면 양 끝 노드가 배타 잠금이므로, **공유 노드(`:OntologyVersion`·`:Class`·`:Concept`·`:Supplier`)에 관계를 만들거나 속성을 쓰는 운영 중 트랜잭션은 `:OntologyVersion` 잠금을 먼저 잡는다.** 예약·폐기는 공유 노드에 관계를 만들지 않는다. 그래도 교착이 감지되면 드라이버가 트랜잭션 함수를 다시 돌리고, 그 함수는 다시 돌려도 같다 | 6.3절 |
| I5 | 프로세스 안에서 같이 쓰는 객체는 불변이거나 잠금이 있다 | 6.5절, P8·D9 |
| I6 | 검토 건 하나를 '처리 중'으로 바꾸는 쪽은 언제나 하나다. 웹(A-02·재개)과 CLI(`resume`·`retry`)가 모두 같은 운영 DB 조건부 전이로 들어가므로 프로세스 사이에서도 그렇다. 실행기는 자기가 쥔 `processing`만 failed로 바꾼다 | P10·P18·P19 |

### 3.2 결정 표

| 번호 | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| P1 | 병렬의 단위는 **문서(검토 건)**이고, 한 프로세스 안의 **작업 스레드 N개**로 한다 | 1.3절: 시간의 97% 이상이 LLM I/O 대기라 스레드로 충분하다. 그래프·service·노드 코드가 그대로다 | 노드 병렬(map_class → extract 의존), asyncio 전환(`astream`·비동기 체크포인터, 모든 저장소를 async로), 다중 프로세스(SQLite·메모리 대기열·`fail_stale` 전제와 충돌) |
| P2 | `api.runner_workers`. 허용 범위 1~4(`config.py`의 스키마 경계 `MAX_RUNNER_WORKERS = 4`). 1이면 지금과 똑같이 돈다. U2에서 1로 넣고, U5의 load 확인이 통과하면 2로 올린다(P23) | 상한 4의 근거: ① SQLAlchemy QueuePool 기본 15연결(5 + 넘침 10)을 API 요청 스레드와 나눠 쓴다 ② 운영 DB 쓰기 잠금이 하나다 ③ LLM 동시 호출이 공급자 rate limit에 닿으면 노드 재시도(1초·2초, 3회)를 다 쓰고 실패할 수 있다 ④ 8건 묶음에서 4면 두 바퀴(약 18초)라 체감 이득을 거의 다 얻는다. 상한은 PartNoSettings와 같이 '스키마 검증 경계이고 운영 임계값이 아니다' | 측정 전에 기본값 2 이상, 상한 없음, CPU 수 기준 |
| P3 | **검토 건별 직렬.** 같은 review_id의 작업은 종류와 상관없이(propose 포함) 동시에 돌지 않는다. 꺼낼 때는 '돌고 있지 않은 review_id의 작업 중 가장 먼저 넣은 것'을 고른다. 같은 review_id끼리는 넣은 순서다 | 한 thread_id에 그래프가 둘 돌면 체크포인트가 갈라진다. 스레드 하나일 때의 순서 의미(제안과 재개가 차례로)를 그대로 지킨다. 굶주림이 없다(돌던 작업은 끝난다) | 종류별 허용(propose ‖ 재개: 이득이 작고 불변식이 복잡해진다), 검토 건마다 대기열 |
| P4 | 대기열 접점 **`JobQueue` Protocol**과 구현 `MemoryJobQueue`(`api/job_queue.py`). `slot`·`take`·`done`·`close`·`pending`. `Runner`는 이 Protocol만 쓰고, 실행기의 운영 DB 쓰기(processing 등)는 `Runner`에 남긴다. `Job`·`QueueFull`은 이 모듈로 옮기고 `runner.py`가 다시 내보낸다(import 경로 유지) | P3 규칙을 순수 객체로 떼어 테스트가 순서를 정해 확인한다. PostgreSQL 작업 큐(9.2 M3)가 같은 자리에 들어온다. **한계**: 영속 큐는 대기열 넣기와 운영 DB 쓰기를 한 트랜잭션에 묶어야 해서 그때 Protocol을 고친다. 지금 미리 일반화하지 않는다 | `Runner` 안에 그대로, 지금 SQLite에 작업 표(스키마 변경. 다중 프로세스 없이 얻는 것은 재시작 회복뿐이라 M3에서 한 번에) |
| P5 | 그래프·체크포인터는 실행기가 **`start()`에서 한 번 열고 모든 작업 스레드가 같이 쓴다.** `close()`가 모든 스레드를 기다린 뒤 닫는다. 열기에 실패하면 앱 시작이 실패한다(D8). 동기 모드는 지금처럼 첫 파이프라인 작업 때 연다 | `SqliteSaver`의 안내문(`__init__.py:53-55`)은 '가벼운 동기용이고 **여러 스레드로 확장되지 않는다(does not scale to multiple threads)**'고 한다. 이것은 성능 안내이고 정확성 문제는 아니다. 연결은 `check_same_thread=False`로 열리고, 모든 접근이 `cursor()`의 `self.lock` 안에서 `setup()`부터 커밋까지 한다(`__init__.py:100, 188-208`). 그래서 여러 스레드가 같이 쓰면 **잠금으로 직렬화된다**. 체크포인트 쓰기는 작아서 LLM 대기(문서당 약 9초)에 비하면 직렬화 비용은 무시할 만하다고 판단한다. 이 판단은 라이브러리 내부 구조에 기대므로, langgraph-checkpoint-sqlite를 올릴 때마다 '`cursor()`가 잠금 안에서 돈다'를 확인하는 회귀 테스트(7절 U2)를 두고 DECISIONS에 업그레이드 확인 항목으로 적는다. 컴파일된 그래프는 실행마다 상태를 따로 갖는다. `PostgresSaver`도 풀 하나를 여러 스레드가 같이 쓰는 모양이라 이전 때 구조가 같다 | 스레드마다 연결(동시 `setup()`·`ALTER TABLE` 경합, 같은 파일에 쓰는 연결 N개, 얻는 것 없음), `AsyncSqliteSaver`(aiosqlite에 직접 의존해야 하고 실행기 전체가 async가 된다) |
| P6 | 운영 DB가 **SQLite 파일**이면 연결마다 `PRAGMA journal_mode=WAL`, pysqlite의 암묵 BEGIN을 끄고(`isolation_level=None`), SQLAlchemy `begin` 이벤트가 **쓰기 세션은 `BEGIN IMMEDIATE`, 읽기 세션은 `BEGIN`**을 낸다. busy_timeout은 pysqlite 기본 5초를 그대로 쓴다(새 설정 없음). 메모리 SQLite(`sqlite://`, StaticPool, 단위 테스트)에는 넣지 않는다. WAL 전환에는 배타 잠금이 필요하다. 다른 연결이 잡고 있어 `PRAGMA journal_mode=WAL`이 실패하거나 `wal`이 아닌 값을 돌려주면, 경고 로그를 남기고 그 연결은 그대로 쓰고, 다음 새 연결에서 다시 시도한다. 정확성은 `BEGIN IMMEDIATE`가 지키고 WAL은 읽기 동시성만 바꾸기 때문이다 | D1·D3·D5. scratch 확인(이 설정 + 같은 `next_display_no` 본문): 480회 모두 고유, 오류 0. 쓰기 트랜잭션을 잡은 동안 다른 연결은 `BEGIN IMMEDIATE`에서 막히고(`timeout=0`이면 즉시 `database is locked`) 읽기는 된다. 잠금을 트랜잭션 시작에서 잡으므로 승격이 없다. WAL은 CLI와 서버가 같은 파일을 쓸 때도 지금(DELETE)보다 낫다 | BEGIN(지연)만(D5의 즉시 BUSY), 모든 트랜잭션 IMMEDIATE(읽기도 쓰기 잠금. 화면 폴링과 다툰다), 파이썬 전역 잠금(CLI 프로세스에는 소용없다), busy_timeout 설정 키(쓰기 트랜잭션이 밀리초 단위라 기본값으로 충분. 필요해지면 그때) |
| P7 | 세션은 도우미 둘만 만든다: `read_session()`·`write_session()`(Protocol 밖, SQL 구현의 도구). `SqlProposalStore`도 이것을 쓴다. 정적 테스트로 운영 DB 코드(`stores/ops_repo.py`, `stores/proposal_store.py`, 8.4절 규칙 1이 정하는 파일)에서 `Session(`·`.begin(`·`.connect(`·`exec_driver_sql`이 정해진 곳(두 도우미, 엔진 생성, `_tune_sqlite_file`, 스키마 갱신)에만 있음을 고정한다. 엔진에 직접 쓰는 곳(`_add_missing_columns`의 `engine.begin()`, `fail_stale`, 이전 명령)도 쓰기 엔진으로 옮긴다. **읽기 세션은 쓰지 못한다**: `autoflush=False`인 읽기 전용 Session 하위 클래스가 `flush()`·`commit()`에서 `RuntimeError`를 낸다. **읽고 쓰는 쓰기 메서드는 PostgreSQL 대비로 부모 행을 잠근다**: 저장분 세 메서드는 처음에 `s.get(ReviewTaskRow, review_id, with_for_update=True)`, `next_display_no`는 지금처럼 `with_for_update`에 첫 행 INSERT의 `IntegrityError`면 한 번 다시 | SQLite에서는 `BEGIN IMMEDIATE`가 이미 직렬화하므로 무해하다. PostgreSQL(read committed)에서는 행 잠금이 같은 역할을 한다. SQLite 전용 해결에만 기대지 않는다(이식성) | SQLite만 고침 |
| P8 | `SqlOpsRepo.engine`은 지연 생성을 유지하되 잠금으로 한 번만 만든다(이중 확인) | D4 | 생성자에서 바로 생성(`build_context`가 파일을 만들지 않게 한 기존 결정과 충돌) |
| P9 | **조립 검사**: `runner_workers > 1`인데 운영 DB가 메모리 SQLite면 `build_backend`가 `ValueError`로 시작을 거부한다. `SqlOpsRepo.shares_one_connection`(읽기 전용 속성, Protocol 밖)으로 판단한다 | 메모리 DB는 연결 하나를 모든 스레드가 같이 써서 트랜잭션이 섞인다. 잘못된 조합을 시작 때 막는다. 조립 지점(`context.py`)의 검사이고 노드·라우트 분기가 아니다 | 문서로만 안내 |
| P10 | **A-02는 조건부 전이로 한 번만** 넣는다. `OpsRepo.transition_review_task(review_id, from_=…, to="processing", failed_reason=None) -> bool`(UPDATE … WHERE status IN …, `rowcount == 1`). 대기열 자리를 먼저 잡고(429면 상태 그대로), 전이에 지면 409 `INVALID_STATE`(`details.status`는 다시 읽은 값) | D2·I6. `SqlProposalStore._requeue`와 같은 기법이라 SQLite·PostgreSQL에서 같이 돈다. 같은 웹 안의 이중 재개는 `action_id` 기본키가 막는다. CLI와의 배제는 P18이 맡는다 | 실행기에서 `RunAlreadyStarted`를 무시(실패 기록만 막고 동시 실행·LLM 중복은 못 막는다), API 잠금(프로세스 안만) |
| P11 | **화면 업로드는 차례대로 유지**하고 실패를 파일별로 처리한다. 성공한 파일은 목록에서 빼고, 실패한 파일은 행에 이유를 남긴 채 다음 파일로 간다. A-02가 429면 '올렸지만 처리 대기열이 가득 참'을 알리고 문서 현황에서 이어 가게 한다. 문서 현황은 `uploaded` 문서에 '처리 시작'(A-02) 버튼을 둔다 | 1.3절(요청은 1초 미만, 병목은 실행기). D7. 서버 설정을 화면에 내리는 새 API·계약이 필요 없다. 버튼을 상태로 보이는 것은 지금 `failed`의 '다시 처리'와 같은 방식이고, 판단은 서버(409)가 한다 | 서버 설정(동시 업로드 수)을 내려 병렬 업로드(새 API·계약 필드. SQLite 쓰기만 겹치고 이득은 1초 미만), 화면의 고정 동시 수(매직 넘버) |
| P12 | 실행기가 작업마다 시작·끝 로그를 남긴다: 작업 종류, review_id, 작업 스레드 이름, 대기 시간, 실행 시간, 결과 상태. `Job.enqueued_at`(단조 시계)을 더한다. 문서 내용은 남기지 않는다 | 운영 관찰과 이후 측정(F6)의 근거. 표준 logging | LangSmith만 봄(대기 시간이 없다) |
| P13 | 데모 백엔드의 체크포인터를 `InMemorySaver`에서 **임시 폴더의 `SqliteSaver`**로 바꾼다. `context.open_graph_at(path)` 하나로 운영·데모·CLI가 같이 연다(CLI `_pipeline`의 중복 코드 제거) | `InMemorySaver`는 잠금이 없고 공식적으로 디버그·테스트용이다. 데모가 운영과 같은 체크포인터를 쓰면 U5 부하 확인이 실제 구현을 지난다. 체크포인터 여는 곳이 하나면 9.2 M2의 교체 지점도 하나다 | 데모는 그대로(작업 스레드 2 이상에서 근거가 약하다) |
| P14 | **다중 프로세스는 SQLite에서 지원하지 않는다.** `app.py` 머리말의 'uvicorn workers 1' 전제와 `fail_stale` 의미를 그대로 둔다. 다중 프로세스는 9.2 M3·M4 이후다 | 메모리 대기열·검토 건별 직렬(I1)·시작 정리는 프로세스 하나 안의 성질이다 | SQLite 파일 잠금으로 프로세스 사이 직렬화 |
| P15 | PostgreSQL은 이번 묶음에서 넣지 않는다. 도입 순서는 M1 운영 DB → M2 체크포인터 → M3 영속 작업 큐 → M4 다중 프로세스(9.2절). **Neo4j는 부품·온톨로지 정본으로 남는다.** PostgreSQL은 운영 DB(+체크포인터, 작업 큐)만 맡는다 | CLAUDE.md '하지 말 것'(뼈대 단계 PostgreSQL 금지)과 의존성 승인. PRD:2238의 순서를 구체화한다 | 지금 PostgreSQL |
| P16 | PostgreSQL 단계의 스키마 이전은 **Alembic을 권고**한다(**승인 필요(의존성)**). 승인되지 않으면 의존성 없는 대안(버전 표 + 고정 DDL 목록)으로 간다. 지금은 `_ADD_COLUMNS` 방식을 그대로 둔다 | ERP·MES 연동과 여러 환경(dev·운영)에서 스키마 이력이 필요하다. SQLAlchemy 모델과 같은 곳에서 나온다 | 지금 Alembic(의존성), 계속 `create_all` + 고정 DDL만 |
| P17 | **계약 변경 없음.** A-02·A-06·A-07·A-12·A-13의 응답 목록은 그대로이고(409 `INVALID_STATE`는 이미 있다) 문장만 보강한다 | 묶음의 계약 변경을 줄인다(C0에 이 CR 몫 없음) | 대기 순번·실행 스레드 수를 `DocumentView`에 |
| P18 | **'처리 중' 진입은 모두 조건부 전이다.** ① 웹 재개(A-06·A-07·A-12·A-13): 지금의 검사(같은 요청 200 → STALE_ROUND → ACTION_EXISTS → INVALID_STATE → PENDING_EDITS) 뒤, 자리 안에서 `transition_review_task(from_={"in_review"}, to="processing")`. 지면 `action_id`를 다시 읽어 같은 종류면 200, 아니면 409 `INVALID_STATE`. 이기면 작업 행을 만든다. 반영(A-12)이 `NoDraftEdits`이거나 행이 이미 있으면(방어) `processing → in_review`로 되돌린다 ② CLI `registry resume`은 `from_={"in_review"}`, `registry retry`는 `from_={"failed"}`. 지면 지금 상태를 보이고 종료 코드 1. 재시작으로 processing에 남은 건(D6)은 `registry retry --from-processing`(`from_={"failed","processing"}`, '서버가 이 건을 돌리고 있지 않을 때만' 경고)으로 이어 간다. 전이는 새 `service.claim_review(ctx, review_id, from_=…)` 하나가 하고(실패면 `ReviewBusy`), CLI와 `requests.py`가 부른다 | [db] R3·D10. I1(검토 건별 직렬)은 프로세스 안의 성질이라 CLI와 서버 사이는 운영 DB가 막아야 한다. 같은 조건부 UPDATE라 SQLite(프로세스 사이 `BEGIN IMMEDIATE`)·PostgreSQL에서 같다 | 문서로 '서버가 돌 때 CLI 금지'만, 파일 잠금 |
| P19 | **실행기는 자기가 쥔 상태만 실패로 바꾼다.** 작업 예외 때 `transition_review_task(from_={"processing"}, to="failed", failed_reason=…)`(runner.py:200-206의 무조건 쓰기 대신). `RunAlreadyStarted`(이미 시작된 thread)도 같은 조건부 전이라, 다른 쪽이 끝낸 상태는 덮지 않는다(4.3절). 작업 행(api_action)이 있으면 그 행은 failed | [db] R3, D2. 다른 쪽이 이미 끝낸 `in_review`·`registered`를 덮지 않는다 | 지금처럼 무조건 failed |
| P20 | **고유 인덱스(BUG-004 방어).** 엔진을 만들 때 `create_all` 뒤 고정 DDL 표 `_UNIQUE_INDEXES`를 돈다. 표마다 `GROUP BY … HAVING count(*) > 1`로 중복을 먼저 센다. **없으면** `CREATE UNIQUE INDEX IF NOT EXISTS uq_review_task_review_no ON review_task (review_no)`(`source_doc (doc_no)`도 같다). **있으면** 인덱스를 만들지 않고 경고 로그(표·중복 번호 수)를 남기며 시작은 계속한다. reconcile **검사 10(가번호)**이 `OpsRepo.duplicate_display_numbers()`로 중복 번호와 그 review_id·doc_id를 보고한다(보고만, `--apply`로 고치지 않는다) | [db] 사소 + 슈퍼바이저. 지금 개발 DB의 중복은 0이다. 기존 DB가 시작에서 깨지지 않게 한다. `IF NOT EXISTS`·고정 문자열이라 SQLite·PostgreSQL 공통이다 | 모델 `Index`(기존 표에는 `create_all`이 만들지 않는다), 중복이면 시작 거부, 인덱스 없음 |
| P21 | **긴 CLI 쓰기**: `SqlOpsRepo.replace_payloads`(`migrate review-payloads --apply`)는 행마다 쓰기 트랜잭션 하나로 커밋한다. 조건('저장된 값이 before와 같을 때만')은 그대로라 중간에 멈춰도 다시 돌리면 남은 행만 바뀐다. reconcile `--apply`는 이미 건 단위다. PRD #runtime '운영 순서'에 '이전·reconcile `--apply`·`proposal apply`처럼 오래 걸릴 수 있는 쓰기 명령은 서버를 끄고 실행한다'를 적는다 | [db] R2. 한 트랜잭션이 쓰기 잠금을 오래 쥐면 API·실행기 쓰기가 busy_timeout(5초)을 넘겨 실패한다 | 한 트랜잭션 유지, busy_timeout 늘리기 |
| P22 | **부하 확인은 기본 실행에서 뺀다.** `tests/load/test_runner_concurrency.py`, 마커 `load`. `pyproject.toml`의 `testpaths`를 `["tests/unit", "tests/gold", "tests/integration"]`로 좁히고 `markers`에 `load`를 등록한다. 실행은 `uv run pytest -q -m load tests/load`. 건너뛰기(skip)를 쓰지 않는다 | [25] R4. 실제 스레드 경합은 CLAUDE.md의 경합 테스트 규칙(순서는 테스트가 정한다)과 성격이 다르고, 기본 묶음이 busy_timeout에 기대게 하지 않는다. 순서 단언은 7절의 Event·Barrier·동기 실행기 테스트가 맡는다. `-m "not neo4j"`가 addopts의 `-m`을 덮으므로 마커만으로는 뺄 수 없어 경로로 뺀다 | addopts `-m "not load"`(CLAUDE.md의 `-m "not neo4j"`에 덮인다), 조건부 skip |
| P23 | **기본값**: U5의 load 확인(`-m load`)이 통과하면 settings.yaml `api.runner_workers`를 **2**로 올린다. 통과하지 못하면 **1**로 두고 실패 내용을 보고한다(완료 기준). 4는 실제 모델 측정 전에는 쓰지 않는다 | 슈퍼바이저 S1. 실제 모델 측정(S2)은 이번에 하지 않으므로, 공급자 rate limit 위험이 작은 2에서 멈춘다 | 측정 없이 4 |

### 3.3 지금 하는 것과 PostgreSQL 뒤로 미루는 것

| 항목 | 지금(이번 묶음, 의존성 없음) | PostgreSQL 뒤(**승인 필요(의존성)**, 이번 묶음 구현 아님) |
|---|---|---|
| 동시 처리 | 한 프로세스, 작업 스레드 `runner_workers`(load 확인 통과 시 2, 최대 4). '처리 중' 진입은 웹·CLI 모두 조건부 전이 | 작업 프로세스 여러 개(M4) |
| 대기열 | 메모리 `MemoryJobQueue`, 검토 건별 직렬 | 운영 DB `job` 표, `FOR UPDATE SKIP LOCKED`, 부분 고유 인덱스, 임대(M3) |
| 재시작 | 대기열 유실(D6 그대로, 9.3 F1) | 임대 만료 회수로 이어 감(M3) |
| 운영 DB | SQLite 파일, WAL, 쓰기 `BEGIN IMMEDIATE`, 부모 행 잠금 | PostgreSQL(M1), Alembic(P16) |
| 체크포인터 | `SqliteSaver` 연결 하나를 같이 씀 | `PostgresSaver` + 연결 풀(M2) |
| 화면 | 파일별 실패 처리, `uploaded` 처리 시작 | 그대로(계약이 같다) |
| ERP·MES | 키 규칙(ULID·품번)만 | outbox 표·발행 작업(M5) |

---

## 4. 계약·API·운영 DB·Neo4j 변경

### 4.1 계약(contracts.py)

**없음.** C0 계약 단위에 이 CR이 더할 모델·필드는 없다. 저장되는 `ReviewPayload`도 그대로라 `migrate review-payloads` 규칙이 필요 없다.

### 4.2 API

새 API는 없다. **A-02 동작 보강**(PRD #web-api 표의 A-02 행 문장, 응답 목록은 그대로):

> uploaded면 그래프 시작, failed면 `registry retry`와 같은 재실행(실패한 노드부터). 대기열 자리를 먼저 잡고(가득 차면 429, 상태는 그대로), 상태를 **조건부로** processing으로 바꾼다. 동시에 온 요청 중 하나만 202이고 나머지는 409 `INVALID_STATE`다. 그 밖의 상태는 409

**재개(A-06·A-07·A-12·A-13) 보강**(P18, 응답 목록 그대로):

> 기존 검사 뒤, 대기열 자리 안에서 상태를 in_review → processing으로 조건부로 바꾼다. 다른 요청이나 CLI가 먼저 바꿨으면, 같은 `action_id`·같은 종류의 작업이 있으면 그것을 200으로, 없으면 409 `INVALID_STATE`. A-12에서 반영할 저장분이 없으면(409 `NO_PENDING_EDITS`) 상태를 in_review로 되돌린다

### 4.3 Protocol

```python
# src/registry/stores/ops_repo.py — OpsRepo에 선언 하나 (U1)
from collections.abc import Collection

class OpsRepo(Protocol):
    ...
    def transition_review_task(self, review_id: str, *, from_: Collection[TaskStatus], to: TaskStatus,
                               **fields: Any) -> bool:
        """조건부 상태 전이(CR-008 P10). 지금 상태가 from_ 중 하나일 때만 status=to와 fields를 쓰고 True.
        아니면(없는 검토 건 포함) 아무것도 쓰지 않고 False. UPDATE … WHERE review_id = ? AND status IN (…) 한 문장이라
        동시 요청 중 하나만 이긴다(SQLite·PostgreSQL 공통). fields는 review_task 컬럼만(아니면 KeyError)."""
        ...

    def duplicate_display_numbers(self) -> dict[str, list[dict[str, str]]]:
        """reconcile 검사 10(가번호, CR-008 P20). 같은 표시 번호를 가진 행.
        {"review_no": [{"no": "rv-0007", "review_id": …}, …], "doc_no": [{"no": "doc-0007", "doc_id": …}, …]}. 없으면 빈 목록."""
        ...
```

```python
# src/registry/service.py (U3)
class ReviewBusy(RuntimeError):
    """다른 요청·프로세스가 이 검토 건을 처리 중이거나 상태가 맞지 않는다(CR-008 P18). status는 다시 읽은 값."""

    def __init__(self, review_id: str, status: str | None) -> None: ...


def claim_review(ctx: RegistryContext, review_id: str, *, from_: Collection[TaskStatus]) -> None:
    """'처리 중' 진입(P18). transition_review_task(from_, to="processing", failed_reason=None)에 지면 ReviewBusy.
    웹 재개(requests.resume)와 CLI resume·retry가 부른다. A-02는 requests.process가 같은 전이를 직접 쓴다."""
```

```python
# 새 파일 src/registry/api/job_queue.py (U2)
"""실행기 작업 대기열(CR-008 P3·P4). 같은 review_id의 작업은 동시에 꺼내지 않는다(검토 건별 직렬).
구현은 MemoryJobQueue(프로세스 안) 하나다. PostgreSQL 작업 표 구현은 9.2절 M3에서 이 Protocol을 고쳐 단다."""

JobKind = Literal["start", "retry", "apply", "approve", "reject", "class", "propose"]


@dataclass(frozen=True)
class Job:
    review_id: str
    kind: JobKind
    action_id: str | None = None
    decision: dict[str, Any] = field(default_factory=dict)
    proposal_id: str | None = None
    enqueued_at: float = field(default_factory=time.monotonic, compare=False)  # P12 대기 시간 로그


class QueueFull(RuntimeError):
    """대기열이 가득 찼다(settings.api.max_queue). 라우트는 429 QUEUE_FULL."""


class QueueClosed(RuntimeError):
    """닫힌 대기열에 자리를 청했다(앱 종료 중)."""


class JobQueue(Protocol):
    @property
    def pending(self) -> int:
        """기다리는 작업 수. 꺼내 간(도는) 작업은 빼고, 자리만 잡은 작업은 넣는다. max_queue와 비교하는 값."""
        ...

    def slot(self) -> AbstractContextManager[Callable[[Job], None]]:
        """자리를 먼저 잡는다(가득 차면 QueueFull, 닫혔으면 QueueClosed). 안에서 submit(job)으로 넣는다.
        넣지 않고 나가면(예외 포함) 자리를 돌려준다. 자리 하나에 작업 하나."""
        ...

    def take(self, *, block: bool) -> Job | None:
        """돌고 있지 않은 review_id의 작업 중 가장 먼저 넣은 것을 꺼낸다. 꺼낸 review_id는 done까지 '도는 중'이다.
        block=True: 꺼낼 것이 생길 때까지 기다린다. 닫혔고 기다리는 작업이 없으면 None.
        block=False: 지금 꺼낼 것이 없으면 None(동기 모드)."""
        ...

    def done(self, job: Job) -> None:
        """take로 꺼낸 작업이 끝났다(성공·실패 모두). 그 review_id의 다음 작업을 꺼낼 수 있게 깨운다.
        꺼내지 않은 작업이면 RuntimeError."""
        ...

    def close(self) -> None:
        """새 자리를 받지 않는다. 남은 작업은 계속 꺼낼 수 있다(실행기가 마저 돌린다). 기다리는 take를 깨운다."""
        ...
```

`MemoryJobQueue(max_queue)`는 `threading.Condition` 하나로 `deque[Job]`, `_reserved`, `_running: set[str]`(review_id)을 지킨다. `take`는 deque를 앞에서부터 훑어 `_running`에 없는 첫 작업을 뺀다(길이 ≤ `max_queue`).

```python
# src/registry/api/runner.py (U2) — 바뀌는 시그니처와 루프
from registry.api.job_queue import Job, JobKind, JobQueue, MemoryJobQueue, QueueFull  # 다시 내보냄(requests.py import 유지)

class Runner:
    def __init__(self, ctx: RegistryContext, open_graph: Callable[[], AbstractContextManager[Graph]], *,
                 max_queue: int, proposals: ProposalDeps, workers: int = 1, sync: bool = False,
                 on_stage: Callable[[str, str], None] | None = None) -> None:
        if workers < 1:
            raise ValueError("작업 스레드는 하나 이상이다")
        self._queue: JobQueue = MemoryJobQueue(max_queue)
        ...

    def start(self) -> None:
        """그래프(체크포인터)를 한 번 열고 작업 스레드 workers개를 띄운다(P5). 열기 실패는 그대로 올린다(앱 시작 실패)."""

    def _loop(self) -> None:
        while (job := self._queue.take(block=True)) is not None:
            try:
                self.execute(self._graph, job)  # 예외를 밖으로 내지 않는다(지금과 같다)
            finally:
                self._queue.done(job)  # 실패해도 그 검토 건이 막히지 않게
```

`slot()`은 `self._queue.slot()`을 감싸 지금처럼 파이프라인 작업의 `processing` 쓰기를 한다(E21 그대로. 앞에서 조건부 전이를 이긴 뒤라 같은 값을 다시 쓰는 것이다). `run_pending()`(동기 모드)은 `take(block=False)` → `execute` → `done`을 비어 있을 때까지 돈다.

`_execute`의 실패 처리(P19):

```python
        except Exception as exc:  # RunAlreadyStarted 포함
            reason = f"{type(exc).__name__}: {exc}"
            # 자기가 쥔 processing일 때만 failed. 다른 쪽이 이미 in_review·registered로 끝냈으면 덮지 않는다
            if not ops.transition_review_task(job.review_id, from_={"processing"}, to="failed", failed_reason=reason):
                log.warning("작업 실패를 상태에 쓰지 않음(이미 다른 상태): %s %s", job.kind, job.review_id)
            if job.action_id:
                ops.update_action(job.action_id, status="failed", error=reason)
            return
```

`RunAlreadyStarted`이면서 상태가 아직 processing이면, I1(프로세스 안)과 P18(프로세스 사이)로 '다른 실행이 지금 도는 중'은 아니다. 그래서 체크포인트만 남은 낡은 상태이고, failed로 두어 다시 처리(retry)로 이어 가게 하는 것이 맞다.

### 4.4 settings

```yaml
# settings.yaml (U2)
api:
  max_queue: 20
  # 실행기 작업 스레드 수(CR-008). 같은 검토 건의 작업은 동시에 돌지 않는다. 1이면 차례대로(이전과 같다).
  # 2 이상은 운영 DB가 SQLite 파일이거나 SQLite가 아닐 때만 된다(메모리 DB면 시작 거부). 범위 1~4.
  # U2는 1로 넣고, U5의 load 확인(uv run pytest -q -m load tests/load)이 통과하면 2로 올린다(CR-008 P23)
  runner_workers: 1
```

```python
# src/registry/config.py (U2)
MAX_RUNNER_WORKERS = 4  # 스키마 검증 경계(CR-008 P2). 운영 값은 settings.yaml api.runner_workers


class ApiSettings(_Section):
    max_queue: int
    runner_workers: int = Field(ge=1, le=MAX_RUNNER_WORKERS, strict=True)
```

`app.py`는 `Runner(..., workers=settings.api.runner_workers)`로 넘긴다. 머리말의 'uvicorn workers 1' 문단은 그대로 두고 '작업 스레드 수는 `api.runner_workers`, 같은 검토 건은 직렬'을 더한다.

### 4.5 운영 DB

표·열은 그대로다. **고유 인덱스 둘**(P20)을 더하고, 연결과 트랜잭션 설정을 바꾼다.

| 인덱스 | 표(열) | 만드는 조건 | DDL(고정 문자열, `_UNIQUE_INDEXES`) |
|---|---|---|---|
| `uq_review_task_review_no` | `review_task(review_no)` | 중복 0 | `CREATE UNIQUE INDEX IF NOT EXISTS uq_review_task_review_no ON review_task (review_no)` |
| `uq_source_doc_doc_no` | `source_doc(doc_no)` | 중복 0 | `CREATE UNIQUE INDEX IF NOT EXISTS uq_source_doc_doc_no ON source_doc (doc_no)` |

- 새 DB: `create_all` 바로 뒤에 만든다. 기존 DB: 엔진을 처음 만들 때 같은 검사로 만든다(이전 명령 없음). 중복이 있으면 만들지 않고 `log.warning("… 중복 n건이라 고유 인덱스를 만들지 않았다. registry reconcile 검사 10 참고")`, 시작은 계속한다. 다음 시작에서 다시 검사한다(사람이 중복을 정리하면 그때 생긴다)
- 인덱스가 생긴 뒤 같은 번호를 넣으려는 쓰기는 `IntegrityError`로 실패한다(BUG-004가 다시 생겨도 조용히 저장되지 않는다)
- 모델 `__table_args__`에는 넣지 않는다. 고유 인덱스의 출처를 이 표 하나로 둔다(PostgreSQL 단계에서 Alembic 기준 개정이 이 표를 흡수한다)

```python
# src/registry/stores/ops_repo.py (U1)
WRITE_OPTION = "registry_write"  # 쓰기 세션 표시(엔진 실행 옵션). begin 이벤트가 이 값으로 BEGIN을 고른다
BEGIN_WRITE = "BEGIN IMMEDIATE"  # 쓰기 잠금을 트랜잭션 시작에서 잡는다(잠금 승격 없음, P6)
BEGIN_READ = "BEGIN"


def _tune_sqlite_file(engine: Engine) -> None:
    """SQLite 파일 DB의 동시성 설정(CR-008 P6). 메모리 DB(StaticPool, 연결 하나)에는 넣지 않는다.
    busy_timeout은 pysqlite 기본(timeout 5초)을 그대로 쓴다."""

    @event.listens_for(engine, "connect")
    def _connect(dbapi_conn: Any, _record: Any) -> None:
        dbapi_conn.isolation_level = None  # pysqlite의 암묵 BEGIN(첫 DML 직전)을 끈다. BEGIN은 아래 begin 이벤트가 낸다
        cursor = dbapi_conn.cursor()
        try:
            mode = cursor.execute("PRAGMA journal_mode=WAL").fetchone()  # 파일에 영구 기록된다. 이미 WAL이면 그대로
            if not mode or str(mode[0]).lower() != "wal":
                log.warning("운영 DB를 WAL로 바꾸지 못했다(%s). 이 연결은 그대로 쓰고 다음 연결에서 다시 시도한다", mode)
        except sqlite3.OperationalError as exc:  # 전환에는 배타 잠금이 필요하다(다른 연결이 쥐고 있음)
            log.warning("운영 DB WAL 전환 실패(%s). 이 연결은 그대로 쓰고 다음 연결에서 다시 시도한다", exc)
        finally:
            cursor.close()

    @event.listens_for(engine, "begin")
    def _begin(conn: Connection) -> None:
        conn.exec_driver_sql(BEGIN_WRITE if conn.get_execution_options().get(WRITE_OPTION) else BEGIN_READ)


class SqlOpsRepo:
    def __init__(self, url: str) -> None:
        self.url = url
        self._engine: Engine | None = None
        self._writer: Engine | None = None  # engine.execution_options(registry_write=True)
        self._engine_lock = threading.Lock()  # 처음 접근이 겹쳐도 엔진은 하나(P8, D4)

    @property
    def shares_one_connection(self) -> bool:
        """메모리 SQLite(StaticPool)면 True. 작업 스레드 2개 이상과 함께 쓰지 못한다(P9)."""

    @contextmanager
    def read_session(self) -> Iterator[Session]: ...   # _ReadOnlySession(engine, autoflush=False). 읽기는 BEGIN(스냅샷 하나)

    @contextmanager
    def write_session(self) -> Iterator[Session]: ...  # Session(writer) + s.begin(). 커밋·롤백까지 한 번에


class _ReadOnlySession(Session):
    """읽기 세션(CR-008 P7). 쓰면 쓰기 잠금 없이 쓰게 되므로(잠금 승격·BUSY_SNAPSHOT) flush·commit을 막는다."""

    def flush(self, objects: Any = None) -> None:
        raise RuntimeError("읽기 세션에서 쓰기를 시도했다. write_session()을 쓴다")

    def commit(self) -> None:
        raise RuntimeError("읽기 세션은 커밋하지 않는다. write_session()을 쓴다")
```

- 엔진을 만들 때 `create_all`과 `_add_missing_columns`도 `writer`로 돈다(DDL도 쓰기 잠금부터)
- 모든 쓰기 메서드(지금 `with self._session() as s, s.begin()`)는 `write_session()`, 읽기는 `read_session()`으로 바꾼다. `SqlProposalStore._session`도 같다
- `next_display_no`: `write_session()` 안에서 `s.get(IdSequenceRow, name, with_for_update=True)`. 행이 없어 INSERT한 트랜잭션이 `IntegrityError`면(PostgreSQL에서 첫 행이 동시에 들어온 경우) 한 번 다시 한다
- `save_draft_edits`·`take_draft_edits_into_action`·`discard_draft_edits`: `write_session()` 첫 문장으로 `s.get(ReviewTaskRow, review_id, with_for_update=True)`(SQLite는 이미 직렬, PostgreSQL은 검토 건 행 잠금)
- `transition_review_task`: `update(ReviewTaskRow).where(review_id == …, status.in_(sorted(from_))).values(status=to, updated_at=_now(), **fields)`, `rowcount == 1`
- `duplicate_display_numbers`: `select(col, func.count()).group_by(col).having(func.count() > 1)` 뒤 그 번호의 행(읽기 세션)
- `replace_payloads`(P21): 행마다 `write_session()` 하나. 조건(저장된 값이 before와 같을 때만)과 돌려주는 값(실제로 바꾼 키)은 그대로
- `fail_stale`·`_add_missing_columns`·고유 인덱스 생성도 쓰기 엔진(`BEGIN IMMEDIATE`)으로 돈다
- **기존 파일 이전**: 서버·CLI가 처음 열 때 `data/ops.sqlite`가 WAL로 바뀐다(파일 헤더에 영구 기록). `ops.sqlite-wal`·`ops.sqlite-shm`이 생기고 `.gitignore`의 `data/*.sqlite*`가 덮는다. 되돌리려면 서버·CLI를 모두 끈 뒤 `PRAGMA journal_mode=DELETE`(사람이 실행). 데이터는 바뀌지 않는다
- WAL은 같은 PC의 로컬 디스크에서만 쓴다(네트워크 공유 폴더 불가). `data/`는 로컬 디스크라는 전제를 PRD #ops-db에 적는다

### 4.6 Neo4j

**변경 없음.** 잠금 순서 분석은 6.3절. 등록 직렬화(`:OntologyVersion`)는 CR-003 그대로다.

### 4.7 체크포인터

파일(`data/checkpoints.sqlite`)·모양 그대로. 실행기가 연결 하나를 열어 작업 스레드가 같이 쓴다(P5). 데모 백엔드는 임시 폴더의 `checkpoints.sqlite`(P13). 여는 곳은 `context.open_graph_at(path)` 하나다.

```python
# src/registry/context.py (U2)
@contextmanager
def open_graph_at(path: Path) -> Iterator[Graph]:
    """체크포인터(SqliteSaver, 연결 하나 + 저장기 잠금)를 열고 그것으로 compile한 그래프.
    웹 실행기는 start()에서 한 번 열어 작업 스레드가 같이 쓴다(CR-008 P5). API 요청 스레드는 쓰지 않는다."""
```

`open_graph(settings)`는 `open_graph_at(CHECKPOINTS_PATH)`를 부르고, CLI `_pipeline`도 이것을 쓴다(cli.py의 `SqliteSaver` import 제거).

---

## 5. 화면 변경

디자인은 `web/docs/DESIGN.md`와 이미 쓰는 tailwind 토큰·컴포넌트(`Button`, `ErrorBanner`, `Icon`, `status-err-soft`·`text-status-err`·`status-ok-soft`)만 쓴다. 새 라이브러리는 없다.

### 5.1 업로드(S-01, `UploadPage.tsx`, U4)

- `Row`에 `failure: string | null`(서버가 준 오류 문장)을 더한다. 화면은 서버 오류의 `message`만 보이고 스스로 판단하지 않는다
- `start()`:
  1. `okFiles`를 차례로 돈다(병렬 아님, P11). 파일마다 `try`
  2. A-01 성공 → 그 행을 목록에서 뺀다(다시 눌러도 다시 올라가지 않는다). `duplicate_of`는 지금처럼 모아 경고
  3. A-02 성공 → 다음 파일. A-02가 `QUEUE_FULL`(429)이면 '올렸지만 처리 대기열이 가득 차 시작하지 못했습니다. 문서 현황에서 처리 시작을 누르세요'를 모아 둔다(문서는 uploaded로 있다). 그 밖의 A-02 오류도 같은 문서 현황 안내와 서버 문장을 모은다
  4. A-01 실패(415·413·422 등) → 그 행에 `failure`를 남기고 다음 파일
  5. 끝나면: 실패·안내가 없으면 지금처럼 토스트 + `/documents`로 이동. 있으면 이동하지 않고, 실패한 행은 목록에 오류와 함께 남고, A-02 안내는 `ErrorBanner` 위의 요약 한 줄(경고 토스트)로 보인다. `busy`는 끝나면 풀린다
- 실패 행의 상태 칸은 기존 '크기 초과'·'지원하지 않는 형식' 칩 자리에 '올리기 실패' 칩 + `failure` 문장(텍스트 노드)

### 5.2 문서 현황(S-02, `StatusPage.tsx`, U4)

- `status === 'uploaded'` 행에 **'처리 시작'** 버튼(아이콘 `play_arrow`, 기존 '다시 처리'와 같은 버튼 모양의 primary 톤). 누르면 `processDocument`(A-02) → 목록 다시 읽기. 409·429는 지금처럼 `ErrorBanner`
- 작업 스레드가 여럿이면 여러 행이 동시에 '처리 중'으로 보인다. `DocumentView.stages`(서버 값)를 그대로 그리므로 화면 코드는 바뀌지 않는다

---

## 6. 오류·경합·멱등·보안 검토

### 6.1 운영 DB(SQLite 파일)

동시에 쓰는 쪽: API 요청 스레드(FastAPI `def` 라우트의 스레드 풀), 실행기 작업 스레드 N개, 다른 프로세스의 CLI(`registry resume`·`proposal apply` 등).

| 쓰기 | 지금의 위험 | U1 뒤 |
|---|---|---|
| `next_display_no`(A-01, CLI run) | D1 잃어버린 갱신 | 트랜잭션 시작에서 쓰기 잠금 → 읽기·증가가 원자적 |
| 저장분 세 메서드(A-05·A-12, 실행기의 reject·class) | D3 저장분 유실 | 쓰기 잠금 뒤에 읽는다. 부모 행 잠금(PostgreSQL 대비) |
| `create_action`·`take_draft_edits_into_action`·제안 `_insert` | 기본키·고유 제약 + `IntegrityError` 처리(이미 안전) | 그대로 |
| `update_review_task`(실행기 단계·상태, A-02 submit) | 열 단위 덮어쓰기. 실행기 쓰기는 I1로 검토 건마다 하나 | 그대로 |
| `upsert_evidence`·`add_evidence_events`·`record_review_action`·`record_registration` | 읽고 없으면 추가. 같은 검토 건 동시 쓰기면 `IntegrityError` | I1 + 쓰기 잠금으로 겹치지 않는다 |
| 제안 전이(`transition`, `_requeue`, `fail_stale`) | 조건부 UPDATE(이미 안전) | 그대로 |
| `transition_review_task`(새, A-02·재개·CLI·실행기 실패) | D2·D10 | 조건부 UPDATE, 한 요청·한 프로세스만 이긴다 |
| `replace_payloads`(`migrate review-payloads`) | 한 트랜잭션이 모든 행을 쥔다 | 행마다 커밋(P21) |
| 고유 인덱스 생성(엔진 생성 때) | — | 쓰기 엔진, `IF NOT EXISTS`, 중복이면 만들지 않음 |

- **잠금 승격이 없다**: 쓰기 트랜잭션은 `BEGIN IMMEDIATE`로 시작해 처음부터 쓰기 잠금을 갖는다. 읽기 트랜잭션은 쓰지 않는다(정적 테스트로 쓰기 메서드가 `write_session()`만 쓰는지 고정). 그래서 D5의 즉시 BUSY·BUSY_SNAPSHOT 경로가 없다
- **기다림의 한계**: 다른 쓰기가 잡고 있으면 busy_timeout(5초)까지 기다린다. 쓰기 트랜잭션에는 네트워크 호출이 없다(LLM·Neo4j 호출은 트랜잭션 밖). 5초를 넘으면 `OperationalError`가 그 요청·작업의 오류로 올라간다(작업이면 failed → A-02로 다시 처리)
- **WAL**: 읽기는 쓰기를 막지 않고 쓰기는 읽기를 막지 않는다. 화면 폴링(A-11 1초 간격)이 실행기 쓰기와 다투지 않는다
- **연결 수**: QueuePool 기본 5 + 넘침 10. 세션은 메서드 안에서만 열고 닫는다. 작업 스레드 최대 4 + 동시 API 요청이 15를 넘으면 30초까지 기다린다(지금도 같다. 9.1 R2)
- **메모리 DB**: 설정을 넣지 않고(지금 동작), 작업 스레드 2 이상과 함께면 시작 거부(P9)

### 6.2 체크포인터

- `SqliteSaver` 안내문은 여러 스레드로 '확장되지 않는다'고 한다(성능). 정확성은 아래 잠금이 지키고, 직렬화 비용은 받아들인다(P5). `put`마다 `setup()` 여부를 확인하는 것은 잠금 안의 불 값 검사라 무해하다
- 연결 하나를 `SqliteSaver.lock`으로 직렬화한다. 실행기 안의 모든 스레드(작업 스레드 N개, LangGraph가 내부에서 쓰는 스레드)가 이 잠금을 지난다. `get_tuple`·`put`·`put_writes`는 호출 하나가 잠금 안에서 끝나고 커밋한다
- `list()`는 잠금을 쥔 채 결과를 내보낸다. 그 순회 안에서 같은 저장기를 다시 부르면 교착이다. service·reconcile은 `get_state`(= `get_tuple`)만 쓴다. `get_state_history`를 쓰지 않는다는 것을 6.2의 주의로 PRD #runtime에 적는다
- CLI 프로세스와 서버는 같은 파일을 다른 연결로 쓴다(지금과 같다). 파일은 이미 WAL(측정)이고, `SqliteSaver`의 쓰기는 레거시 모드의 단문 INSERT라 승격 문제가 없다
- I1로 같은 thread_id에 동시에 쓰는 실행이 없다. 다른 thread_id끼리는 행이 겹치지 않는다

### 6.3 Neo4j 잠금 순서와 교착

| 트랜잭션 | 잠금을 잡는 순서 |
|---|---|
| `reserve_part_no`(`reserve_in`) | `:Sequence{name:'part'}` → 새 `:PartReservation`(part_no 고유) → `:Sequence.next` |
| `void_active_reservation` | 자기 review_id의 `:PartReservation`만 |
| `register_part` 신규 | `:OntologyVersion`(현재) → `:DedupeLock{key}` → `:Part` MERGE(part_no 고유) + `INSTANCE_OF`→**`:Class`** → `HAS_VALUE`→**`:Concept`** → **`:Supplier`** MERGE + `:SupplierPart` MERGE(고유 키) + `OF_SUPPLIER` → `:SourceDoc` MERGE + `DESCRIBES` → 자기 `:PartReservation`(used) |
| `register_part` 연결 | `:OntologyVersion` → 대상 `:Part`(관계 추가) → `:Supplier`·`:SupplierPart` → `:SourceDoc` → 자기 예약(void) |
| `ontology sync`(CLI) | `:OntologyVersion` → 새 버전·`:Class`·`:Concept`(CR-003 E8) |
| `seed load`(CLI, **운영 중 실행하지 않음**) | `:Sequence` → `:Part` + `:Class`·`:Concept` 관계 … |

- Neo4j에서 관계를 만들거나 지우면 **양 끝 노드에 배타 잠금**이 걸린다. 그래서 `:Class`·`:Concept`·`:Supplier`는 여러 검토 건이 함께 잠그는 **공유 노드**다(`UPSERT_PART`·`RELINK_CONCEPT_VALUES`·`LINK_SUPPLIER_PART`, product_queries.py)
- **불변식(I4)**: 운영 중에 공유 노드(`:OntologyVersion`·`:Class`·`:Concept`·`:Supplier`)에 관계를 만들거나 속성을 쓰는 트랜잭션은 `:OntologyVersion` 잠금을 **먼저** 잡는다. 지금 그런 트랜잭션은 등록과 sync뿐이고 둘 다 지킨다. 예약(`LOCK_PART_SEQUENCE`·`GET_REVIEW_RESERVATION`·`FIRST_FREE_PART_NO`·`SET_PART_SEQUENCE`·`CREATE_RESERVATION`)과 폐기(`VOID_ACTIVE_RESERVATION`)는 관계를 만들지 않고 `:PartReservation`·`:Sequence`만 쓴다. seed load는 예외이고 운영 중 실행하지 않는다(PRD #runtime에 적는다)
- 서로 다른 검토 건이 함께 잠글 수 있는 것은 `:Sequence`, `:OntologyVersion`, `:DedupeLock`, 공유 노드, 연결 대상 `:Part`, `:SupplierPart`뿐이다. 등록과 sync는 모두 `:OntologyVersion`을 **처음** 잡으므로, 다른 공유 잠금을 쥔 채 `:OntologyVersion`을 기다리는 트랜잭션이 없다. 예약은 `:Sequence`만 공유하고 `:OntologyVersion`·공유 노드를 잡지 않으며, 등록은 `:Sequence`를 잡지 않는다. **기다림 그래프에 순환이 없다**
- 테스트(7절 U5): ① 정적: 예약·폐기 쿼리 문자열에 관계 생성·삭제(`CREATE`/`MERGE`/`DELETE`와 함께 쓰인 `-[`)가 없다 ② Neo4j 통합(`@pytest.mark.neo4j`): 세션 A가 등록 트랜잭션을 `:OntologyVersion` 잠금과 `:Class` 관계 생성까지 진행해 열어 둔 채, 세션 B의 `reserve_part_no`·`void_active_reservation`이 짧은 트랜잭션 시간 제한 안에 커밋된다(기다리면 시간 제한으로 실패한다). 테스트가 순서를 정하고 sleep을 쓰지 않는다
- 같은 검토 건의 예약·폐기·등록은 I1로 동시에 돌지 않는다
- 읽기(dedupe 후보, `get_part`, 예약의 `FIRST_FREE_PART_NO`)는 read committed라 잠금을 잡지 않는다
- 그래도 교착이 감지되면(`TransientError`) `execute_write`가 트랜잭션 함수를 다시 돌린다. 함수는 MERGE와 결정적 키뿐이라 다시 돌려도 같고, 업무상 롤백(`Rollback`)은 일시 오류가 아니라 다시 돌지 않는다
- 대가: 등록은 `:OntologyVersion` 하나로 직렬이다. 등록 트랜잭션은 밀리초 단위이고 사람 승인 속도에서는 병목이 아니다(CR-003 S1)

### 6.4 같은 부품 문서의 동시 처리(dedupe)

- 설계상 **검토 대기 건끼리는 비교하지 않는다**(PRD:2053). 같은 부품의 문서 두 건을 동시에 처리해도 차례로 처리했을 때와 결과가 같다(둘 다 기존 마스터와만 비교한다). 그래서 병렬화가 새 경합을 만들지 않는다
- 등록 순간: 먼저 승인된 건이 신규 등록되면, 다른 건의 신규 승인은 `:DedupeLock` 아래 다시 판정에서 confirmed를 보고 `stale`로 되돌아온다(PRD #done 1283행 그대로)
- 협력사 품번: `LINK_SUPPLIER_PART`의 '이미 다른 품번에 있음' 검사가 `:OntologyVersion` 잠금 아래라 직렬이다
- 품번 예약: `:Sequence` 잠금이 직렬화한다. 데모의 `InMemoryProductRepo`는 U1이 같은 의미의 잠금을 넣는다(D9)
- 같은 파일의 동시 업로드: `duplicate_of`(A-01)는 안내용이다. 두 요청이 서로의 커밋 전에 읽으면 둘 다 경고 없이 올라갈 수 있다(지금 두 탭과 같다). 등록은 위 규칙으로 막힌다

### 6.5 프로세스 안에서 같이 쓰는 객체

| 객체 | 판단 |
|---|---|
| `CallBudget` | 잠금 있음, run_id마다 센다(실행 하나는 스레드 하나). 최근 1024개 기억이라 스레드 4개로 넘치지 않는다 |
| `SettingsChatModel` | 호출마다 채팅 모델을 새로 만든다. 거부 설정 기억(`_REJECTED`)은 잠금 있음 |
| `GoldLibrary`(데모·테스트 LLM) | 잠금 있음 |
| `Neo4jOntologySource._cache`·`Neo4jOntologyHistory._cache` | 잠금 없음. 겹치면 같은 버전을 두 번 컴파일해 같은 값을 넣는다(무해). `CompiledOntology`는 읽기만 한다 |
| `load_prompt`(`functools.cache`) | 겹치면 두 번 읽을 수 있고 결과는 같다 |
| Neo4j `Driver` | 스레드 안전. 세션은 호출마다 새로 연다 |
| `SqlOpsRepo.engine` | U1의 잠금(P8) |
| `InMemoryProductRepo` | U1의 `threading.RLock` 하나. `register_part`는 **메서드 전체**(깊은 복사 → `_register`(안의 `_create` 다시 판정) → `master` 교체 → 예약 전환 `transitions`)를 감싼다. 교체만 감싸면 두 등록이 같은 옛 `master`를 복사해 하나가 사라진다. `reserve_part_no`·`void_active_reservation`과 예약을 읽는 메서드도 같은 잠금. Neo4j의 `:OntologyVersion`·`:Sequence` 직렬화와 같은 의미다 |
| 컴파일된 그래프 | 실행마다 상태를 따로 갖는다. Runtime context는 실행마다 넘긴다 |
| LangSmith 추적 | contextvars라 스레드마다 따로 |
| 파서(openpyxl) | 호출마다 새 워크북. 업로드 파일은 `{doc_id}.{ext}`로 겹치지 않는다 |

### 6.6 종료와 재시작

- `close()`: 대기열을 닫고 모든 작업 스레드가 남은 작업을 마칠 때까지 기다린 뒤 그래프를 닫는다(지금과 같은 '남은 작업을 마저'). 스레드가 여럿이라 더 빨리 끝난다
- 강제 종료·재시작: 대기열은 사라진다(D6, 지금과 같다). 제안은 `fail_stale`이 정리하고, 파이프라인 작업은 정리하지 않는다(9.3 F1). 그동안 processing에 남은 건은 서버가 그 건을 돌리지 않는 것을 확인한 뒤 `registry retry --from-processing`으로 이어 간다(P18)
- 시작 정리는 프로세스 하나 전제 그대로다(P14). 작업 스레드 수와는 상관없다

### 6.7 멱등

- 결정적 키(`event_key`, `action_id`, 예약 품번, `proposal_key`)와 MERGE는 그대로다
- '처리 중' 진입(A-02·재개·CLI)은 조건부 전이로 한 번만이다(I6). 같은 라운드의 같은 재개는 `action_id`로 200. 제안은 `proposal_key`와 조건부 재요청
- `migrate review-payloads`는 행마다 커밋하지만 조건부 교체라 다시 돌려도 같다(P21)
- 실패 뒤 다시 처리(A-02 retry)의 의미는 같다. I1로 '실패한 실행'과 '다시 처리'가 겹치지 않는다

### 6.8 보안(신뢰할 수 없는 입력)

- 새 입력은 없다. 업로드 상한(`settings.upload`)·형식 검사·프롬프트 규칙(원칙 16)은 그대로다
- 작업 스레드 N개면 신뢰할 수 없는 파일 N개를 동시에 파싱한다. 메모리 상한은 N × (`max_bytes`, `max_sheets`·`max_rows_per_sheet`·`max_blocks`로 묶인 파싱 결과)다. N ≤ 4로 묶는다(P2)
- 실행기 로그(P12)에는 id·종류·시간·상태만 남긴다. 문서 텍스트·파일 이름·예외 원문을 새로 남기지 않는다(예외 원문은 지금처럼 `log.exception`)
- 화면은 서버 오류 문장을 텍스트 노드로만 그린다(기존 `ErrorBanner`·행 문장)

---

## 7. 테스트 계획

규칙: 경합의 **순서**는 동기 실행기나 테스트가 정한 순서로 확인한다. 스레드를 쓰는 테스트는 `threading.Event`·`Barrier`로 순서를 맞추고 `sleep`에 기대지 않는다. 부하 확인(보조)은 순서와 무관한 결과(고유성, 최종 상태)만 단언한다.

### U1 운영 DB·저장소 동시성 (`tests/unit/test_ops_concurrency.py` 새로, 파일 SQLite는 `tmp_path`)

- WAL·busy_timeout: 파일 DB는 `PRAGMA journal_mode` = `wal`, `busy_timeout` = 5000. 메모리 DB는 지금 그대로(`memory`)이고 `shares_one_connection`이 True
- 쓰기 잠금이 시작에서: `write_session()` 안에서 다른 `sqlite3` 연결(`timeout=0`)의 `BEGIN IMMEDIATE`가 `database is locked`, 같은 연결의 `SELECT`는 된다
- 읽기 세션은 쓰기 잠금을 잡지 않는다: `read_session()` 안에서 다른 연결의 `BEGIN IMMEDIATE`가 된다
- 문장 순서: `before_cursor_execute`로 모은 문장에서 `take_draft_edits_into_action`·`save_draft_edits`·`discard_draft_edits`·`next_display_no`의 첫 문장이 `BEGIN IMMEDIATE`이고 저장분·순번 SELECT가 그 뒤다
- `next_display_no` 부하(보조): 스레드 8 × 60 = 480회 → 480개 고유(고치기 전 코드는 77~85개)
- `next_display_no` 첫 행 경합: 첫 INSERT가 `IntegrityError`를 내게 한 가짜 세션 → 한 번 다시 해서 성공, 두 번째도 실패하면 예외
- `transition_review_task`: uploaded → processing True, 같은 호출 다시 False, failed → processing True, 없는 검토 건 False, 모르는 열 KeyError, `failed_reason`·`updated_at` 기록
- 엔진 하나: `create_engine`을 Event로 붙잡은 상태에서 두 번째 스레드가 `engine`에 접근 → 놓은 뒤 `create_engine` 호출 1회, 두 스레드가 같은 객체
- 정적(AST): 운영 DB 코드 파일(8.4절 규칙 1의 목록)에서 `Session(`·`.begin(`·`.connect(`·`exec_driver_sql` 호출은 정해진 함수(두 도우미, 엔진 생성, `_tune_sqlite_file`, `_add_missing_columns`, 고유 인덱스 생성) 안에만 있다. 새 파일이 목록에 없으면 실패하도록 `stores/` 아래에서 `sqlalchemy`를 import하는 파일을 모두 목록과 비교한다
- 읽기 세션 쓰기 금지: `read_session()` 안에서 행을 `add` 뒤 `flush()` → `RuntimeError`, `commit()` → `RuntimeError`, 다른 연결에서 본 행 수 그대로. 쿼리만 하면 autoflush가 돌지 않는다
- WAL 전환 실패: 다른 연결이 배타 잠금을 쥔 동안 새 연결 → 경고 로그, 연결은 쓸 수 있음(쓰기는 `BEGIN IMMEDIATE`로 기다림). 잠금을 놓은 뒤 새 연결에서 `wal`
- 고유 인덱스(BUG-004): 새 DB에 둘 다 생긴다(`PRAGMA index_list`). 같은 `review_no`를 넣는 쓰기는 `IntegrityError`. 인덱스 없이 중복 두 행을 넣어 둔 DB 파일로 엔진을 만들면 인덱스를 만들지 않고 경고, 시작은 된다. 그 DB의 `duplicate_display_numbers()`가 두 행을 돌려준다. 중복을 지운 뒤 다시 만들면 인덱스가 생긴다
- reconcile 검사 10(`tests/unit/test_reconcile.py`): 중복이 있으면 보고 수에 들어가고 출력에 '검사 10'과 번호가 보인다. `--apply`는 고치지 않는다. 중복이 없으면 0
- `replace_payloads` 행마다 커밋: 둘째 행에서 예외를 내게 하면 첫째 행은 바뀌어 남고, 다시 돌리면 남은 행만 바뀐다(`test_payload_migration.py`)
- `InMemoryProductRepo`: 두 검토 건의 `reserve_part_no`를 Barrier로 맞춰 동시에 → 번호가 다르다. 두 건의 `register_part`(서로 다른 품번)를 동시에 → 둘 다 마스터에 있다(보조). 정적(AST): `register_part`·`reserve_part_no`·`void_active_reservation`의 **본문 전체가 `with self._lock:` 문장 하나**다(깊은 복사와 예약 전환이 잠금 밖에 있지 않다)
- 기존: `test_ops_schema.py`(create_all 두 번, 열 추가), `test_ops_web.py`, `test_proposal_store.py`가 그대로 통과

### U2 실행기·대기열 (`tests/unit/test_job_queue.py` 새로, `tests/unit/test_runner.py`, `test_config.py`, `test_context.py`)

- `MemoryJobQueue`(순수, 스레드 없이): FIFO / 같은 review_id 건너뛰기(A1·A2·B1 → take A1 → take B1 → take(block=False) None → done(A1) → take A2) / `pending`(돌고 있는 작업 제외, 자리 포함) / 가득 차면 `QueueFull` / 자리 반환(예외로 나감) / 자리 하나에 작업 둘이면 오류 / 닫힌 뒤 `slot`은 `QueueClosed` / 닫혀도 남은 작업은 꺼낸다 / 닫히고 비면 `take(block=True)`가 None / 꺼내지 않은 작업의 `done`은 오류
- `take(block=True)`가 기다렸다 깨는 것: 다른 스레드에서 `done`·`submit`·`close`를 부른 뒤 `take` 스레드가 끝나는지(Event로 순서, join 시간 제한은 실패 판정용)
- 실행기 병렬(GoldLLM 그래프, 파일 운영 DB, `workers=2`): `on_stage`로 A를 `extract`에서 Event로 붙잡는다 → B가 `in_review`까지 간다(B의 `review` 단계 Event를 기다림). 병렬이 아니면 B가 오지 않아 실패한다. A를 놓으면 A도 `in_review`
- 실행기 직렬(같은 검토 건): A의 첫 작업을 붙잡은 동안 A의 두 번째 작업(propose)을 넣고, 대기열 상태(`pending == 1`, A가 '도는 중')를 확인 → 놓은 뒤 두 작업이 넣은 순서로 끝난다
- 그래프는 한 번: `workers=3`에서 `open_graph` 호출 1회, `close()` 뒤 닫힘. 열기 실패면 `start()`가 예외(D8)
- 작업 예외 뒤 `done`: 실행 중 예외를 낸 작업 뒤에 같은 검토 건의 작업이 돈다
- 실패의 조건부 기록(P19, 동기 모드): processing인 건의 작업이 예외 → failed. 작업을 넣은 뒤 테스트가 상태를 `in_review`로 바꿔 두고(다른 쪽이 끝낸 상황) 예외 → `in_review` 그대로, 경고 로그. 이미 체크포인트가 있는 건의 start 작업(`RunAlreadyStarted`) → 상태가 `in_review`면 그대로
- 체크포인터 잠금 회귀([25] R1): `SqliteSaver`의 `lock`을 호출 수를 세는 잠금으로 바꿔 끼운 뒤 `put`·`put_writes`·`get_tuple`을 부르면 매번 잠금을 지난다. langgraph-checkpoint-sqlite를 올렸을 때 이 테스트가 깨지면 P5를 다시 판단한다(DECISIONS '업그레이드 확인' 항목)
- `close()`가 남은 작업을 모두 돌린 뒤 끝난다(`workers=2`)
- 기존 `test_runner.py`의 동기 모드 테스트(자리·가득 참·재개·실패·propose)가 그대로 통과(`workers` 기본 1)
- 설정: `runner_workers` 0·5·`"2"`(문자열) 거부, 1~4 통과
- 조립: `DATABASE_URL=sqlite://` + `runner_workers=2` → `build_backend`가 `ValueError`. 파일 URL은 통과. 데모 백엔드의 `open_graph`가 임시 폴더에 `checkpoints.sqlite`를 만들고, 닫은 뒤 폴더가 지워진다
- 수명 주기: `_lifespan`이 `Runner`에 `workers=settings.api.runner_workers`를 넘긴다(`test_lifespan_*`와 같은 방식으로 `build_backend`·`get_settings`를 바꿔 끼우고 만들어진 실행기의 스레드 수를 확인)
- 로그(P12): 작업 끝 로그에 kind·review_id·스레드 이름·대기·실행 시간이 있다(caplog)

### U3 '처리 중' 진입의 조건부 전이 (`tests/unit/test_api.py`, `tests/unit/test_api_flow.py`, `tests/unit/test_cli_run.py`)

- A-02 차례로 두 번: 202 → 409 `INVALID_STATE`(지금 동작 유지)
- A-02 진 쪽(동시 요청 흉내): 상태를 읽는 순간에는 `uploaded`를 돌려주고 전이는 지는 가짜 운영 DB(`SqlOpsRepo`를 감싼 테스트 구현) → 409 `INVALID_STATE`, `details.status`는 다시 읽은 값, `runner.pending` 그대로(자리 반환), 작업 없음
- A-02 429: 대기열이 가득 차면 상태는 `uploaded` 그대로(전이 전에 자리). failed → 다시 처리: 전이 성공, 작업 종류 `retry`
- 재개 이중 승인(같은 라운드·같은 종류): 두 번째는 같은 `ActionView` 200(기존 테스트 통과)
- 재개 진 쪽: 검사 때는 `in_review`, 전이 직전에 CLI가 먼저 바꾼 상황(테스트가 `transition_review_task`로 먼저 processing) → 같은 action이 없으므로 409 `INVALID_STATE`, `api_action` 행 없음, 자리 반환
- 반영(A-12) 저장분 없음: 409 `NO_PENDING_EDITS`이고 상태는 `in_review`로 돌아와 있다
- CLI `resume`: in_review가 아니면(processing) 종료 코드 1과 상태 안내, 운영 DB·체크포인트 변화 없음. in_review면 지금처럼 끝까지
- CLI `retry`: failed가 아니면 종료 코드 1. `--from-processing`이면 processing에서도 이어 간다(경고 문장)
- CLI와 웹 순서(동기 실행기): CLI `resume`이 전이를 이긴 뒤 웹 승인 → 409. 웹 승인이 전이를 이긴 뒤(작업은 대기열에) CLI `resume` → 종료 코드 1
- CLI `_pipeline`이 `context.open_graph_at`을 쓴다(`test_cli_run.py` 통과, cli.py에 `SqliteSaver` import 없음)

### U4 화면 (`web/src/test/upload.test.tsx`, 새 `web/src/test/status.test.tsx`)

- 세 파일 중 두 번째 A-01이 415 → 첫째·셋째는 올라가 목록에서 빠지고, 둘째 행에 서버 문장, 이동하지 않음
- A-02 429 → 그 파일 행은 빠지고(문서는 있다) 안내가 보이며 이동하지 않음
- 모두 성공 → 토스트 + `/documents`로 한 번 이동
- 부분 실패 뒤 다시 누름 → 실패한 행만 다시 보낸다(fetchStub의 A-01 호출 수)
- 문서 현황: `uploaded` 행에 '처리 시작', 누르면 A-02 한 번 + 목록 다시 읽기. `failed`는 '다시 처리' 그대로. 그 밖의 상태에는 두 버튼이 없다
- `pnpm --dir web typecheck`·`lint`·`test`·`build`

### U5 부하 확인(`tests/load/test_runner_concurrency.py` 새로, 마커 `load`, 기본 실행 제외) · Neo4j 잠금 · 문서

- 실행: `uv run pytest -q -m load tests/load`. `testpaths`에 `tests/load`가 없어 `uv run pytest -q`·`-m "not neo4j"`에는 들어가지 않는다(P22). 순서 단언은 하지 않는다(그것은 U1~U3의 결정적 테스트가 맡는다)
- 데모 백엔드 조립(`REGISTRY_BACKEND=gold`, GoldLLM·`InMemoryProductRepo`·임시 SQLite 운영 DB·임시 `SqliteSaver`) + `workers=4`, 실행기 스레드 모드
- `data/specs`의 사양서 8건 × 3 = 24건을 A-01·A-02로 넣고 `runner.close()`(남은 작업을 다 돌리고 끝난다 → 기다림에 시간을 쓰지 않는다)
- 단언(순서와 무관): failed 0, 모든 건의 첫 검토 payload가 같은 사양서의 gold 첫 검토와 같다(gold test와 같은 비교), `review_no`·`doc_no` 고유, 검토 건마다 체크포인트 있음
- 이어서 `approve_blockers`가 없는 건을 모두 승인으로 넣고 다시 `close()`(새 실행기) → failed 0. 신규 등록 사양서는 사본 셋 중 **정확히 하나**만 registered(새 품번)이고 나머지 둘은 `stale`(duplicate_appeared)로 되돌아와 새 품번이 없다. 연결 사양서는 셋 모두 같은 품번에 연결. 신규 품번은 모두 다르다. 어느 사본이 이기는지는 단언하지 않는다
- LLM·Docker·네트워크 없음. 통과하면 settings.yaml `runner_workers`를 2로 올리고 기본 묶음 전체를 다시 돌린다(P23)
- Neo4j 잠금(6.3절): 새 `tests/unit/test_lock_queries.py`(정적: 예약·폐기 쿼리에 관계 생성·삭제 없음), 새 `tests/integration/test_lock_order_neo4j.py`(`@pytest.mark.neo4j`: 등록 트랜잭션을 열어 둔 채 예약·폐기가 시간 제한 안에 커밋)

---

## 8. 구현 단위와 파일 소유

### 8.1 단위

```
U1 운영 DB·저장소 동시성·BUG-004 ─▶ U2 실행기 N·JobQueue·그래프 한 번 ─▶ U3 '처리 중' 진입(웹 재개·CLI) ─┬─▶ U5 load·Neo4j 잠금·문서·기본값
U4 화면(처음부터 병렬) ──────────────────────────────────────────────────────────────────────────────┘
(U1은 2차 묶음 전체의 맨 앞. U2→U3는 cli.py·runner.py 소유 때문에 차례)
```

| 단위 | 범위 | 소유 파일 | 선행·병렬 | 완료 기준 명령 |
|---|---|---|---|---|
| U1 운영 DB·저장소 동시성·BUG-004 | P6·P7·P8·P20·P21, D1(BUG-004)·D3·D4·D5·D9, `transition_review_task`·`duplicate_display_numbers`(Protocol 선언 + 구현), `shares_one_connection`, `read_session`·`write_session`·`_ReadOnlySession`, 고유 인덱스, reconcile 검사 10, `replace_payloads` 행마다 커밋 | `src/registry/stores/ops_repo.py`, `src/registry/stores/proposal_store.py`(세션 도우미로 교체만), `src/registry/stores/memory_product_repo.py`(잠금), `src/registry/service.py`(`reconcile`·`ReconcileReport`의 검사 10만), `src/registry/ops_commands.py`(검사 10 출력 줄만), 새 `tests/unit/test_ops_concurrency.py`, `tests/unit/test_ops_schema.py`, `tests/unit/test_reconcile.py`, `tests/unit/test_payload_migration.py` | 없음. **2차 묶음의 맨 앞에 머지**. U4와 병렬 | `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`, `uv run pytest -q tests/unit/test_ops_concurrency.py` |
| U2 실행기·대기열 | P2~P5·P9·P12·P13·P19, D8. `JobQueue`·`MemoryJobQueue`, `Runner(workers)`, 그래프 한 번 열기, 실패의 조건부 기록, 설정 키(값 1), 조립 검사, 데모 `SqliteSaver`, `open_graph_at` | 새 `src/registry/api/job_queue.py`, `src/registry/api/runner.py`, `src/registry/api/app.py`, `src/registry/config.py`, `settings.yaml`(api 절), `src/registry/context.py`, 새 `tests/unit/test_job_queue.py`, `tests/unit/test_runner.py`, `tests/unit/test_config.py`, `tests/unit/test_context.py` | U1 | `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`, `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1 --port 8010`으로 `/api/health` 확인 후 정상 종료(임시 폴더 지워짐) |
| U3 '처리 중' 진입 | P10·P18, D2·D10. A-02 조건부 전이, 웹 재개의 전이·되돌리기, `service.claim_review`·`ReviewBusy`, CLI `resume`·`retry`(`--from-processing`), CLI `_pipeline` → `open_graph_at` | `src/registry/api/requests.py`(`process`·`resume`·`_create`), `src/registry/service.py`(`claim_review`·`ReviewBusy`만), `src/registry/cli.py`(`resume`·`retry` 명령, `_pipeline`, import), `tests/unit/test_api.py`, `tests/unit/test_api_flow.py`, `tests/unit/test_cli_run.py` | U1, U2 | `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold` |
| U4 화면 | P11, D7 | `web/src/pages/UploadPage.tsx`, `web/src/pages/StatusPage.tsx`, `web/src/test/upload.test.tsx`, 새 `web/src/test/status.test.tsx` | 없음(서버 변경 불필요). 처음부터 병렬 | `pnpm --dir web typecheck`, `pnpm --dir web lint`, `pnpm --dir web test`, `pnpm --dir web build` |
| U5 load·Neo4j 잠금·문서·기본값 | P22·P23, 7절 U5 테스트, Neo4j 잠금 테스트, PRD·DECISIONS 반영(아래), `runner_workers` 기본값 결정 | `pyproject.toml`(`testpaths`·`markers`), 새 `tests/load/__init__.py`·`tests/load/test_runner_concurrency.py`, 새 `tests/unit/test_lock_queries.py`, 새 `tests/integration/test_lock_order_neo4j.py`, `settings.yaml`(`runner_workers` 값 한 줄), `docs/PRD.md`, `docs/DECISIONS.md`, `README.md`(load 명령 한 줄, 있으면) | U1~U4 | `uv run pytest -q -m load tests/load`(**통과해야 `runner_workers: 2`**, 실패면 1로 두고 원인 보고), 그 뒤 `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`, `uv run pytest -q`(Docker), 웹 4명령 |

U5의 문서 반영:
- PRD 1절 표: 파이프라인 행 '병렬 처리' → '한 프로세스 안의 문서 병렬(작업 스레드 `api.runner_workers`)은 뼈대에, 다중 프로세스는 이후'. 운영 DB·API 행은 그대로(PostgreSQL·다중 프로세스 작업 큐는 이후)
- #web-api: A-02 행(4.2절 문장), A-06·A-07·A-12·A-13 행의 조건부 전이 문장, '실행기' 문단(작업 스레드 N, 검토 건별 직렬, 그래프 한 번 열기, `JobQueue`, 실패의 조건부 기록)
- #ops-db 1043행: SQLite 파일은 WAL·쓰기 `BEGIN IMMEDIATE`·읽기 세션 쓰기 금지·로컬 디스크 전제, 메모리 DB는 단일 작업 스레드, 고유 인덱스 둘과 만드는 조건
- #runtime '동시성': I1~I6 요약, 6.3절 잠금 순서와 공유 노드 불변식, 체크포인터 `list()` 주의, '처리 중' 진입 규칙(웹·CLI), seed load는 운영 중 실행하지 않음
- #runtime: `migrate review-payloads`는 행마다 커밋. '운영 순서'에 '오래 걸릴 수 있는 쓰기 명령(이전, reconcile `--apply`, `proposal apply`)은 서버를 끄고 실행'. reconcile에 검사 10(가번호). `registry retry --from-processing`
- 마지막 절(2238행): 'PostgreSQL 순서는 CR-008 9.2절(M1~M5)'
- DECISIONS: P1~P23 요약, load 확인 결과와 `runner_workers` 값, '업그레이드 확인'에 'langgraph-checkpoint-sqlite를 올리면 `SqliteSaver.cursor()`가 잠금 안에서 도는지(체크포인터 잠금 회귀 테스트) 확인', '남은 일'에 F1~F6, BUG-004 기록
- CLAUDE.md '명령어'에 load 명령 한 줄이 필요하다(사용자 영역이라 DECISIONS '남은 일'에 '사용자가 반영'으로 적는다)

### 8.2 브랜치와 머지 순서

- test/temp(`4418d2e` 이후)에서 통합 브랜치 `cr-008`을 딴다. 단위마다 worktree 브랜치(`cr-008-u1-opsdb` 등)에서 일하고 `cr-008`로 머지한다
- **CR-008 U1은 2차 묶음에서 가장 먼저 test/temp에 머지한다**(S6). U1은 계약·화면과 무관하고 단독으로 의미가 있다(BUG-004 수정). 다른 CR은 U1이 머지된 test/temp 위에서 8.4절 규칙을 따른다. U2~U5는 `cr-008`에서 마친 뒤 완료 기준을 통과하면 머지한다
- 묶음의 C0 계약 단위와는 겹치지 않는다(계약 변경 없음)

### 8.3 다른 CR과 겹칠 수 있는 파일

| 파일 | 이 CR이 고치는 곳 | 겹칠 가능성 |
|---|---|---|
| `settings.yaml`, `src/registry/config.py` | `api` 절에 `runner_workers`, `ApiSettings` 한 필드, 상수 `MAX_RUNNER_WORKERS` | 다른 CR이 새 절·키를 더하면 같은 파일. 절이 다르면 충돌 없음 |
| `src/registry/stores/ops_repo.py` | 엔진 생성, 세션 도우미, 모든 메서드의 세션 줄, `next_display_no`, 저장분 세 메서드, `replace_payloads`, 고유 인덱스, 새 메서드 둘 | **높음**([25] R3: CR-004·CR-006이 새 쓰기 메서드를 `_session()` 방식으로 설계). U1을 먼저 머지하고 다른 CR은 8.4절 규칙 1·2로 맞춘다 |
| `src/registry/stores/proposal_store.py` | `_session` → 도우미 | 제안 관련 CR |
| `src/registry/service.py` | U1: reconcile 검사 10. U3: `claim_review`·`ReviewBusy` | reconcile 검사를 더하는 CR(검사 번호 10은 가번호, 머지 순서로 확정) |
| `src/registry/ops_commands.py` | 검사 10 출력 줄 | reconcile 출력을 바꾸는 CR |
| `src/registry/api/requests.py` | `process`·`resume`·`_create` | 업로드·문서·재개 API를 바꾸는 CR |
| `src/registry/api/runner.py`, `api/app.py` | 대기열·스레드·수명 주기·실패 기록 | 실행기 작업 종류를 더하는 CR(8.4절 규칙 5) |
| `src/registry/context.py`, `src/registry/cli.py` | `open_graph_at`, 데모 체크포인터, 조립 검사 / `resume`·`retry`·`_pipeline` | 조립·CLI를 바꾸는 CR |
| `pyproject.toml` | `testpaths`·`markers` | 테스트 설정을 바꾸는 CR(의존성 줄은 건드리지 않는다) |
| `web/src/pages/UploadPage.tsx`, `StatusPage.tsx` | `start()`, 행 상태, '처리 시작' 버튼 | 업로드·문서 현황 화면 CR |
| `docs/PRD.md`, `docs/DECISIONS.md` | 8.1의 문단들 | 묶음 전체(슈퍼바이저가 순서를 정한다) |
| `contracts.py`, `views.py`, `web/src/api/client.ts` | **고치지 않음** | — |

### 8.4 다른 CR이 따를 규칙

CR-008 U1이 머지된 뒤 2차 묶음의 모든 CR(과 이후 변경)이 따른다. U1의 정적 테스트가 1·3을 기계적으로 확인한다.

1. **운영 DB 세션**: 운영 DB에 쓰는 메서드는 `with self.write_session() as s:`(커밋까지 한 번에), 읽기만 하는 메서드는 `with self.read_session() as s:`를 쓴다. `Session(`·`.begin(`·`.connect(`·`exec_driver_sql`을 직접 부르지 않는다. 운영 DB 표를 다루는 새 파일은 `stores/` 아래에 두고 정적 테스트 목록에 더한다(목록에 없는 `stores/`의 SQLAlchemy 파일이 있으면 테스트가 실패한다)
2. **읽고 쓰는 메서드**: 같은 트랜잭션에서 읽은 값으로 쓰면 처음에 부모 행을 `with_for_update=True`로 읽는다(SQLite는 이미 직렬, PostgreSQL 대비). 같은 키가 동시에 들어올 수 있으면 고유 제약 + `IntegrityError` 처리. **같은 트랜잭션의 다른 쓰기를 지켜야 하는 멱등 INSERT는 저장점(`s.begin_nested()`) + `IntegrityError`가 표준이다**: `ops_repo.insert_or_ignore(s: Session, row: object) -> bool`(저장점 안에서 add·flush, `IntegrityError`면 저장점만 되돌리고 False, 새로 넣으면 True. `write_session()` 안에서만 부른다. 메모리 DB(단위 테스트, pysqlite 레거시 트랜잭션)에서는 트랜잭션의 첫 쓰기면 바깥 롤백에 묶이지 않는다. **그래서 `insert_or_ignore`를 부르는 메서드의 롤백 테스트는 파일 DB 픽스처(`tmp_path`의 SQLite 파일)로 한다**. 저장점 전에 `s.get(type(row), 기본 키)`로 세션이 든 객체·이미 있는 행을 먼저 보고, 있으면 flush 없이 False(U1b)). 방언별 `ON CONFLICT`·`INSERT OR IGNORE`는 쓰지 않는다(PostgreSQL 이전 때 이식성)
3. **읽기 세션에서 쓰지 않는다**: `read_session()`에서 `add`·`flush`·`commit`하면 `RuntimeError`다(U1b: `merge`, `text("UPDATE …")`·`exec_driver_sql("DELETE …")`처럼 ORM 밖의 쓰기 문장도 읽기 연결의 문장 검사가 막는다)
4. **스키마**: 새 열·인덱스는 모델과 고정 DDL 표(`_ADD_COLUMNS`, `_UNIQUE_INDEXES`)로만 더한다. 기존 DB에서 실패할 수 있는 제약(고유 등)은 P20처럼 '검사 → 없을 때만 → 아니면 경고 + reconcile 보고'. SQLite 전용 문법(`INSERT OR IGNORE`·`ON CONFLICT`·`PRAGMA`)은 쓰지 않는다(`_tune_sqlite_file` 제외). 멱등 INSERT는 규칙 2의 `insert_or_ignore`(저장점)로 한다. 정적 검사의 금지 이름은 `.begin(`과 정확히 같은 이름이라 `.begin_nested(`는 걸리지 않는다
5. **실행기 작업 종류**: 새 종류는 `api/job_queue.py`의 `JobKind`에 더하고 `Job.review_id`로 검토 건별 직렬(I1)을 받는다. 파이프라인 작업이면 `PIPELINE_KINDS`에도 넣는다
6. **'처리 중' 진입**: review_task를 processing으로 바꾸는 새 경로는 `transition_review_task`(또는 `service.claim_review`)로만 한다. 상태를 무조건 덮는 쓰기를 새로 만들지 않는다
7. **쓰기 트랜잭션 안에서 기다리지 않는다**: `write_session()` 안에서 LLM·Neo4j·네트워크·파일 대기를 하지 않는다(쓰기 잠금이 busy_timeout 5초를 넘기면 다른 요청이 실패한다)
8. **긴 CLI 쓰기**: 행이 많은 쓰기 명령은 건 단위로 커밋하고, 그래도 오래 걸리면 PRD #runtime '운영 순서'에 '서버를 끄고 실행'을 적는다
9. **Neo4j 공유 노드**: `:OntologyVersion`·`:Class`·`:Concept`·`:Supplier`에 관계를 만들거나 속성을 쓰는 운영 중 트랜잭션은 `:OntologyVersion` 잠금(`LOCK_CURRENT_VERSION`)을 먼저 잡는다(I4)
10. **머지 순서**: CR-008 U1이 2차 묶음의 맨 앞이다. 그 전에 머지되는 CR이 생기면 슈퍼바이저가 U1을 그 위에 다시 맞춘다

---

## 9. 남은 위험·후속

### 9.1 위험

| 번호 | 위험 | 대응 |
|---|---|---|
| R1 | 작업 스레드 2 이상에서 LLM 공급자 rate limit(429). 노드 재시도는 1초·2초로 3회라 몰리면 다 쓰고 실패할 수 있다 | 실패는 failed → A-02로 다시 처리. 실제 모델 측정은 이번에 하지 않으므로(S2) 기본값은 2에서 멈춘다(P23). 4는 실제 측정 뒤에. `Retry-After`를 따르는 재시도는 후속(F3) |
| R2 | 연결 풀(15)과 API 스레드 풀(40). 몰리면 풀에서 최대 30초 기다린다(지금도 같다) | 작업 스레드 상한 4. 풀 크기 설정은 PostgreSQL 단계(M1)에서 |
| R3 | WAL은 네트워크 공유 폴더에서 안전하지 않다 | PRD #ops-db에 '로컬 디스크' 전제. 운영 배포는 PostgreSQL(M1) |
| R4 | CLI와 서버가 같은 검토 건을 동시에 돌리는 경합(D10) | P18로 막는다(운영 DB 조건부 전이). 남는 틈: `--from-processing`은 사람이 '서버가 이 건을 돌리지 않음'을 확인해야 한다(경고 문장). 구조적 해결은 M3 임대. U2 머지 시점(`claim_review` 전)에는 CLI 재개와 웹 작업의 동시 실행이 `runner_workers`와 무관하게 남아 있었다(U2 검토 M3) → U3에서 해소(아래 '구현 중 달라진 점(U3)') |
| R9 | 긴 쓰기 명령이 운영 DB 쓰기 잠금을 오래 쥐어 API·실행기 쓰기가 5초를 넘긴다 | P21(행마다 커밋), PRD '서버를 끄고 실행', 8.4절 규칙 7·8 |
| R10 | `SqliteSaver` 내부 잠금 구조가 라이브러리 업그레이드로 바뀔 수 있다 | 체크포인터 잠금 회귀 테스트, DECISIONS '업그레이드 확인'(P5) |
| R5 | 재시작 때 대기열 유실(D6) | F1 |
| R6 | 등록 직렬화(`:OntologyVersion`) | 사람 승인 속도에서는 병목 아님. 늘면 CR-003 S1 |
| R7 | Windows에서 WAL 파일(`-wal`·`-shm`)과 임시 폴더 정리. 연결이 남으면 지우지 못한다 | 닫는 순서(실행기 → 그래프 → 운영 DB → 폴더)를 U2 테스트로 고정 |
| R8 | 다시 처리·재개 작업이 대기 중일 때 `current_stage`가 이전 실행의 값이라 '처리 중' 단계가 실제와 다르게 보인다(지금도 같다) | 후속(F4). 계약이 아니라 `views.stages` 규칙 |

### 9.2 PostgreSQL 이전 계획 — **승인 필요(의존성). 이번 묶음에서 구현하지 않는다**

#### M0 승인받을 것

| 항목 | 내용 | 이유 | 대안 |
|---|---|---|---|
| `psycopg[binary]` | psycopg 3 계열(승인 시점의 최신 3.x 패치를 `uv.lock`으로 고정). SQLAlchemy 드라이버 `postgresql+psycopg` | SQLAlchemy 2.x의 표준 PostgreSQL 드라이버, 동기·비동기 둘 다 | psycopg2-binary(유지 보수 모드), asyncpg(비동기 전용이라 지금 코드와 맞지 않음) |
| `langgraph-checkpoint-postgres` | 설치된 `langgraph-checkpoint 4.3.1`과 의존성이 맞는 최신 릴리스. 승인 요청 때 `uv add --dry-run` 해소 결과(함께 들어오는 `psycopg-pool` 포함)를 제시한다 | `PostgresSaver` + 연결 풀. LangGraph 공식 구현 | 체크포인터만 SQLite에 남김(다중 프로세스·다중 호스트 불가) |
| `alembic`(P16, 권고) | 1.x 최신 | 스키마 이력, 여러 환경 | 의존성 없는 버전 표 `schema_migration(version, applied_at)` + 고정 DDL 목록(지금 `_ADD_COLUMNS`의 확장) |
| Docker Compose `postgres` 서비스 | 이미지 태그 고정(예: `postgres:17.x`, 승인 때 정확한 태그), 볼륨 `data/postgres/`, `.env`의 비밀번호 | 로컬·평가 환경 | — |
| `testcontainers[postgres]` | 기존 testcontainers의 추가 기능 | PostgreSQL 통합 테스트(`@pytest.mark.postgres` 새 표지) | 수동 compose |

#### M1 운영 DB를 PostgreSQL로(프로세스 하나 유지)

- `DATABASE_URL=postgresql+psycopg://…`. 개발·단위 테스트의 기본값은 SQLite 그대로
- 표 대응(모두 1:1, 이름 그대로):

| 표 | PostgreSQL에서 |
|---|---|
| `id_sequence` | 그대로(`FOR UPDATE`가 실제로 잠근다). PostgreSQL `SEQUENCE`로 바꾸지 않는다(SQLite와 같은 코드) |
| `source_doc` | `doc_no` 고유 인덱스는 U1(P20)에서 이미 있다(이전 도구가 그대로 옮긴다). `sha256`·`uploaded_at` 인덱스 |
| `review_task` | `review_no` 고유 인덱스는 U1에서 이미 있다. `doc_id` 고유(문서 하나에 검토 건 하나: `task_of_doc`의 전제, 추가 전 중복 검사), `status` 인덱스 |
| `review_payload`, `evidence`, `evidence_event`, `review_action`, `api_action`, `draft_edit`, `ontology_proposal` | JSON 열은 `JSON().with_variant(JSONB, "postgresql")`. 키·인덱스 그대로 |
| 시각 열(`*_at`) | M1은 ISO 문자열(TEXT) 그대로(정렬이 같다. 모두 UTC, 같은 형식). `timestamptz`는 다음 Alembic 개정 |

- 이전 도구(새 CLI, M1에서 만든다): `registry migrate ops-db --to <URL>`. 원본 SQLite를 읽기 전용으로 열고 외래 키 순서로 SQLAlchemy Core 복사, 표마다 행 수와 정렬한 행의 해시를 비교, 기본 dry run. 서버·CLI를 멈춘 뒤 실행
- 연결 풀 크기는 settings 새 키(그때 이름·기본값·근거)
- 이번 U1이 둔 SQLite 전용 설정은 `dialect == sqlite`일 때만 걸리므로 그대로 남는다(개발·테스트)

SQLite 전용 코드 목록(grep 결과)과 처리:

| 위치 | 내용 | M1 처리 |
|---|---|---|
| `stores/ops_repo.py:398-399` | 메모리 SQLite: `StaticPool`, `check_same_thread=False` | 테스트용으로 유지 |
| `stores/ops_repo.py:401-402` | SQLite 파일 폴더 만들기 | 유지 |
| U1의 `_tune_sqlite_file`(WAL, `isolation_level=None`, `BEGIN IMMEDIATE`) | SQLite 파일 전용 | 유지(SQLite일 때만) |
| `stores/ops_repo.py:356-359, 719-725` | `_ADD_COLUMNS` 고정 DDL(`ALTER TABLE source_doc ADD COLUMN …`)과 `_add_missing_columns` | Alembic 기준 개정에 흡수. SQLite 개발 DB도 Alembic으로 올리면 지운다 |
| `config.py:160` | `DATABASE_URL` 기본 SQLite | 개발 기본값 유지, 운영 환경 변수로 PostgreSQL |
| `context.py:42, open_graph_at` | `CHECKPOINTS_PATH`, `SqliteSaver` | M2의 체크포인터 공장 |
| `cli.py:16, 69-77` | CLI의 `SqliteSaver` 직접 사용 | **U2에서 이미 제거**(`open_graph_at`) |
| `cli.py:394-402` `_ops_db` | SQLite 경로 표시 | 유지(SQLite가 아니면 비밀번호를 가린 URL) |
| `context.py:149` | 데모 운영 DB(임시 SQLite) | 유지 |
| `eval/target.py` | target마다 임시 SQLite | 유지(평가 격리) |
| `stores/proposal_store.py` | SQLite 문법 없음(`INSERT OR IGNORE`·`ON CONFLICT`·`PRAGMA` 금지가 이미 지켜짐), `rowcount` 조건부 UPDATE | 그대로 |
| `with_for_update`(`next_display_no`, U1의 저장분 세 메서드) | SQLite에서는 무시 | PostgreSQL에서 실제로 잠근다(P7의 의도) |
| `IntegrityError` 처리(`create_action` 등) | 공통 | 그대로 |
| `tests/conftest.py:59` `sqlite://` | 단위 테스트 | 유지. PostgreSQL 표지 통합 테스트를 더한다 |

#### M2 체크포인터를 PostgresSaver로

- 체크포인터 URL 설정(예: `CHECKPOINTER_URL`, 비면 지금 SQLite 파일). 같은 PostgreSQL에 따로 스키마(`langgraph`)를 권고
- `PostgresSaver(ConnectionPool)` 하나를 실행기 스레드가 같이 쓴다(P5와 같은 모양). `setup()`은 앱 시작이 아니라 배포 명령(`registry checkpoints setup`)에서
- 이전: ① 기본은 **비우고 옮기기**: processing인 건이 없게 하고, in_review 건은 체크포인트가 있어야 재개되므로 ② 복사 도구 `registry migrate checkpoints`(thread마다 `SqliteSaver.list()`를 오래된 것부터 `PostgresSaver.put`·`put_writes`로, 끝나면 thread마다 `get_state`의 values·next·interrupts가 같은지 비교, 기본 dry run). ③ 도구가 맞지 않는 건은 10/31 방식으로 반려 후 다시 올림

#### M3 영속 작업 큐(먼저 프로세스 하나에서)

- 새 표 `job`: `job_id`(ULID), `kind`, `review_id`, `action_id`, `proposal_id`, `decision`(JSONB), `status`(queued·running·done·failed), `attempts`, `claimed_by`, `claimed_at`, `heartbeat_at`, `error`, `created_at`, `updated_at`
- 검토 건별 직렬(I1)을 DB가 지킨다: 부분 고유 인덱스 `CREATE UNIQUE INDEX uq_job_running_review ON job (review_id) WHERE status = 'running'`(Alembic 개정의 고정 DDL)
- 꺼내기(한 트랜잭션):

```sql
UPDATE job SET status = 'running', claimed_by = :worker, claimed_at = now(), heartbeat_at = now(), attempts = attempts + 1
WHERE job_id = (
  SELECT j.job_id FROM job j
  WHERE j.status = 'queued'
    AND NOT EXISTS (SELECT 1 FROM job r WHERE r.review_id = j.review_id AND r.status = 'running')
  ORDER BY j.created_at, j.job_id
  FOR UPDATE SKIP LOCKED
  LIMIT 1)
RETURNING job_id, kind, review_id, action_id, proposal_id, decision
```

  두 작업자가 같은 검토 건의 서로 다른 작업을 동시에 고르면 부분 고유 인덱스가 하나를 막는다(그 트랜잭션은 롤백하고 다시 꺼낸다). **테스트**: 두 연결이 같은 검토 건의 두 작업을 차례를 맞춰 꺼내게 해, 둘째가 고유 위반 → 롤백 → 다른 검토 건의 작업을 꺼내거나 None, 첫째의 `running`은 그대로(`@pytest.mark.postgres`)
- **위치**: 이때 `JobQueue`와 `Job`을 `api/`에서 중립 위치 `registry/jobs.py`로 옮긴다(작업 프로세스 `registry worker`가 API 패키지를 import하지 않게)
- 넣기는 **운영 DB 쓰기와 한 트랜잭션**: A-02의 조건부 전이 + `job` INSERT, A-06의 `api_action` + `job`, A-17의 제안 행 + `job`. 그래서 `JobQueue` Protocol을 `enqueue(session, job)` 모양으로 고친다(P4의 한계). `max_queue`는 `queued` 행 수로 센다(429 의미 유지)
- 재시작 회복(`fail_stale` 대체): 임대(`heartbeat_at`이 `job.lease_seconds`보다 오래됨)가 끝난 `running`을 회수한다. 회수한 작업의 의미:
  - start·retry → retry(체크포인트에서 이어 감. 쓰기 노드가 멱등이라 안전)
  - 재개(apply·approve·reject·class) → 체크포인트의 다음 작업이 아직 그 라운드의 review interrupt이면 저장된 재개 값으로 다시 재개, 이미 소비했으면 retry
  - propose → 제안 행을 `queued`로 되돌려 다시(전이 표에 `running → queued(lease_expired)`를 더하는 변경. 그때 CR-003 전이 표 개정)
  - `attempts`가 상한(새 settings)을 넘으면 failed
- **임대 펜싱**([db] B1): 회수된 작업을 옛 작업자가 계속 쓰지 못하게 한다
  - 하트비트·결과 쓰기는 모두 `UPDATE job SET … WHERE job_id = :id AND claimed_by = :me AND attempts = :n`이고 `rowcount == 1`일 때만 성공이다. 0이면 '임대를 잃음'
  - 하트비트는 작업 스레드와 **별도의 하트비트 스레드**가 `lease_seconds`보다 짧은 주기로 보낸다(LLM 호출 중에도 간다). 하트비트가 임대를 잃으면 그 작업에 표시를 남기고, 실행기의 노드 시작 콜백(`on_node`)이 표시를 보고 다음 노드 전에 예외로 멈춘다(그래프 쓰기는 노드 단위로 멱등이라 노드 중간까지 간 쓰기는 다시 돌아도 같다)
  - 작업 결과(review_task·api_action·제안 행)도 같은 펜스 조건 아래 한 트랜잭션에서 쓴다. 임대를 잃은 작업은 결과를 쓰지 않는다
  - **설정 검증**: `job.lease_seconds`는 노드 하나의 최대 시간보다 커야 한다. 최대 시간 = `llm.request_timeout × retry.max_attempts` + 재시도 대기 합(`retry.initial_interval × (backoff^0 + … + backoff^(max_attempts-2))`) + 여유. 설정 모델의 검증기가 이보다 작으면 시작을 거부한다(지금 값으로 60×3 + 1+2 = 183초 → `lease_seconds`는 그보다 크게)
- D6 해결: 재시작해도 작업이 남고, 작업 표가 '처리 중'의 정본이 된다
- **워터마크는 커밋 순서 값으로**(B2-FIX, [25] S2): CR-004 재확인 힌트의 `new_part_watermark`(= `max(new_part_event.id)`)는 SQLite에서는 쓰기가 직렬(BEGIN IMMEDIATE)이라 id 순서가 커밋 순서와 같다. PostgreSQL의 시퀀스(IDENTITY·SERIAL)는 **발급 순서이지 커밋 순서가 아니다**: id 10이 먼저 커밋되고 id 9가 늦게 커밋되면, 그 사이에 읽은 워터마크 10이 9를 영영 건너뛴다(힌트 누락). 이전 때 워터마크를 커밋 순서를 지키는 값으로 바꾼다. 후보: 사건 INSERT 트랜잭션이 `new_part_event`용 카운터 행을 `FOR UPDATE`로 올려 그 값을 쓰기(사건 쓰기끼리 직렬, 커밋 순서 = 값 순서), 또는 읽을 때 `pg_snapshot_xmin(pg_current_snapshot())`보다 오래된 트랜잭션의 사건만 워터마크로 인정. M1 이전 테스트에 '늦게 커밋된 작은 id' 경합을 넣는다

#### M4 다중 프로세스

- API 프로세스(uvicorn workers > 1 허용, 상태 없음)와 작업 프로세스(`registry worker --threads N`)를 나눈다. API는 넣기만 하고 작업 프로세스가 꺼낸다
- 깨우기: PostgreSQL `LISTEN/NOTIFY`(psycopg) 또는 폴링 간격 설정. 둘 다 정확성은 꺼내기 쿼리가 지킨다
- 정상 종료: 꺼내기 멈춤 → 도는 작업 마침 → 임대 놓기
- 업로드 파일: 한 호스트면 `data/uploads` 그대로, 여러 호스트면 공유 저장소(범위 밖)
- 공급자 rate limit은 프로세스를 넘어 센다(작업 프로세스 × 스레드 상한, 또는 DB 토큰 버킷)
- `CallBudget`은 실행(run_id) 하나가 한 프로세스 안이라 그대로
- `fail_stale`의 '다른 실행기가 없다' 전제를 버리고 임대로만 판단한다. `app.py` 머리말의 workers 1 문단을 그때 지운다

#### M5 ERP·MES 연동 관점

- **정본은 그대로**: 부품·온톨로지는 Neo4j, 검토·작업·감사 기록은 운영 DB(PostgreSQL). ERP·MES는 노드가 직접 쓰지 않는다(원칙 9)
- **나가는 쪽(outbox)**: 운영 DB에 `integration_event`(event_id ULID, type `part.registered`·`part.linked`, part_no, review_id, payload JSONB, created_at, published_at, attempts)를 둔다. 등록 순서 7(`record_registration`)과 **같은 운영 DB 트랜잭션**에서 쓴다. **멱등 키**([db] B2): `(review_id, type)` 고유 제약이다. 등록 순서 7은 재실행·reconcile `--apply`로 여러 번 돌 수 있으므로 INSERT는 `ON CONFLICT (review_id, type) DO NOTHING`(PostgreSQL. SQLite 개발 DB에서는 같은 의미로 `IntegrityError`를 잡는다)이고, `event_id`는 처음 만든 값이 남는다. 발행은 작업 큐의 새 종류(`publish`)가 한다. 받는 쪽은 `event_id`로 멱등
- **들어오는 쪽**: ERP·MES가 문서를 묶음으로 보내는 경로는 A-01·A-02(인증 T7 뒤). 작업 큐가 역압(429·대기 행)을 맡는다
- **키**: 저장소·시스템을 넘는 키는 review_id·doc_id(ULID)와 품번뿐이다. 표시 번호(rv-·doc-)를 넘기지 않는다(원칙 13). U1의 `review_no`·`doc_no` 고유 인덱스는 화면·CLI용이다
- **조회**: 보고·대시보드는 PostgreSQL 읽기 전용 역할·뷰로. Neo4j 부품 마스터 조회는 기존 API(A-09 등)로

### 9.3 후속

| 번호 | 내용 | 시점 |
|---|---|---|
| F1 | 재시작 회복(D6) 단기안: 시작 때 `processing`인 review_task → `failed(server_restarted)`, `queued`·`running` api_action → failed. 실패한 재개 작업을 같은 라운드에 다시 넣을 수 있게(`failed → queued` 조건부 전이, 제안의 `_requeue`와 같은 방식). A-06 등의 동작 변경이라 별도 BUG·CR. 그때까지는 `registry retry --from-processing`(P18) | 후속(S3 결정) |
| F2 | M1~M5(9.2절) | 의존성 승인 뒤 |
| F3 | LLM 429의 `Retry-After` 존중(노드 재시도 정책) | 작업 스레드 2 이상을 켠 뒤 |
| F4 | 대기 중인 다시 처리·재개의 `stages` 표시(R8) | 화면 개선 때 |
| F5 | 체크포인터 `list()` 사용 금지를 정적 테스트로 | 다음 실행기 변경 때 |
| F6 | 실제 모델로 작업 스레드 2·4 측정(공급자 429, 호출 지연). 통과하면 `runner_workers` 4 검토 | 비용·비밀 값 문제를 정한 뒤(S2) |
| F7 | CLAUDE.md '명령어'에 load 확인 명령 한 줄 | 사용자가 반영 |

### 9.4 정할 것과 슈퍼바이저 결정(v2)

| 번호 | 정할 것 | 결정 |
|---|---|---|
| S1 | `api.runner_workers` 기본값 | U5 load 확인이 통과하면 **2**로 올리고, 통과하지 못하면 **1**로 둔다(U5 완료 기준, P23) |
| S2 | 실제 모델 측정 | **이번에는 하지 않는다**(비용·비밀 값). F6 |
| S3 | F1(재시작 회복)을 이번 묶음에 넣을지 | **후속**. 그동안은 `registry retry --from-processing` |
| S4 | 9.2 M0 의존성 승인 | **사용자 몫**(최종 보고에 싣는다) |
| S5 | 새 Protocol(`JobQueue`, `OpsRepo`의 새 선언) | **승인** |
| S6 | `ops_repo.py`를 고치는 다른 CR과의 순서 | **CR-008 U1이 2차 묶음 맨 앞.** 다른 CR은 8.4절 규칙을 따른다 |

---

## 구현 중 달라진 점(U1)

- reconcile 검사 번호: 본문의 가번호 '검사 10'은 묶음 번호 확정(슈퍼바이저)에 따라 **검사 11**이다(CR-006 원본 보관 = 10). 코드·출력·경고 문장은 11을 쓴다
- 검사 11 출력 줄은 `ops_commands.py`가 아니라 `cli.py`의 `_reconcile_lines`(→ `_display_number_lines`)와 `reconcile` 명령의 JSON(`display_numbers`)에 있다. `ops_commands.py`에는 출력 줄이 없어 고치지 않았다
- `ReconcileReport.display_numbers`(= `duplicate_display_numbers()` 그대로)와 `duplicate_numbers`(중복된 번호 수, review_no·doc_no 합)를 더했다. `problems`는 중복된 **번호** 수를 센다(행 수가 아니다)
- `_ReadOnlySession`은 `flush`·`commit`에 더해 `add`·`add_all`·`delete`와 DML 문장의 `execute`도 막는다(8.4절 규칙 3 '`add`·`flush`·`commit`하면 `RuntimeError`'를 따름)
- 8.4절 규칙 2·4에 저장점 도우미 `insert_or_ignore`를 표준으로 적었다(슈퍼바이저 db v2 결정)
- `_add_missing_columns(engine, writer)`: 열마다 쓰기 트랜잭션 하나, `OperationalError`(duplicate column·database is locked)면 다시 살펴보고 열이 없을 때만 원래 오류를 다시 던진다
- `test_proposal_store.py`의 '존재 확인과 INSERT 사이에 다른 연결이 커밋' 테스트는 BEGIN IMMEDIATE 아래에서 생길 수 없는 순서라, '다른 연결이 먼저 커밋했는데 존재 확인이 그 행을 놓침'(PostgreSQL read committed 경합)으로 바꿔 같은 `IntegrityError` 경로를 확인한다

### U1b(U1 교차 검토 반영, db 검토)

- `insert_or_ignore`: 저장점 전에 `s.get(type(row), 기본 키)`(SQLAlchemy 매퍼에서 키를 얻는다)로 세션이 든 객체(identity map, SQL 없음)·같은 세션에서 add한 객체(autoflush)·이미 커밋된 행(SELECT)을 먼저 보고 있으면 flush 없이 False. 이 경우를 저장점에 맡기면 SAWarning(conflicts with persistent instance)과 헛된 INSERT가 난다(SQLAlchemy 2.1.6 확인, 판에 따라 FlushError). 확인이 놓친 동시 INSERT는 그대로 저장점 + `IntegrityError`. 8.4절 규칙 2에 '호출하는 쪽의 롤백 테스트는 파일 DB 픽스처'를 더했다
- 읽기 세션: 읽기 엔진을 `engine.execution_options(registry_read_only=True)`로 따로 두고, 바탕 엔진의 `before_cursor_execute` 이벤트(`_refuse_writes_on_read`)가 그 표시가 있는 연결의 읽기 아닌 문장을 `RuntimeError`로 막는다. 실행 옵션은 `Connection`(체크아웃 하나)에 붙으므로 같은 풀·같은 DBAPI 연결(메모리 DB의 StaticPool 포함)을 받는 쓰기 세션·바탕 엔진으로 새지 않는다(DBAPI 연결의 `info`에 표시하고 반납 때 지우는 방식은 반납 누락 때 새므로 쓰지 않았다). 허용: `SELECT`, 쓰기 낱말(INSERT·UPDATE·DELETE·MERGE·REPLACE·UPSERT)이 없는 `WITH`, 인자·`=` 없는 `PRAGMA` 조회와 스키마 살피기 PRAGMA(`table_info` 등 6개), 트랜잭션 제어(`BEGIN`(IMMEDIATE·EXCLUSIVE 제외)·`COMMIT`·`END`·`ROLLBACK`·`SAVEPOINT`·`RELEASE`). 그 밖(DDL·EXPLAIN·VACUUM 포함)과 문장 여럿(끝 아닌 곳의 `;`)은 거절. 한계: SELECT가 부르는 함수의 부수 효과(PostgreSQL `nextval` 등)와 DBAPI 연결 직접 사용은 막지 않는다(M1에서 `SET TRANSACTION READ ONLY` 검토). `_ReadOnlySession`은 `merge`도 막는다
- 메모리 제품 저장소: `reservations_snapshot()`(RLock 안에서 예약·시드 예약·품목의 사본, `RepoSnapshot`)을 더하고 `InMemoryRegistryAudit`은 이것만 읽는다(다른 스레드의 예약과 겹쳐도 'dictionary changed size during iteration'이 나지 않는다). Protocol 밖의 메모리 구현 메서드다
- `_add_missing_columns`는 `ProgrammingError`(PostgreSQL DuplicateColumn)도 '다시 살펴보기'로 본다. `_ensure_unique_indexes`는 인덱스마다 트랜잭션 하나로 나누고, `CREATE UNIQUE INDEX`가 `IntegrityError`·`OperationalError`로 실패하면 경고만 남기고 다음 인덱스로 간다(다음 시작에서 다시, 중복 경로와 같다)

---

## 구현 중 달라진 점(U2)

- `service._drive`의 실패 기록(후속 지시 'db v2 확인'): 지시는 `from_={"processing"}`였지만 그대로면 기존 테스트(`test_reservation_flow.py::test_reject_rerun_after_writes_changes_nothing`, 반려 쓰기 뒤 노드가 죽으면 failed)가 깨진다. 그래프 안의 노드가 상태를 쓰기 때문이다(stage_review → in_review, review → rejected·needs_review). 그래서 `_drive`는 운영 DB를 감싼 `_OwnStatuses`로 **이 실행의 노드가 쓴 상태**를 기억하고 `from_={"processing", *이 실행이 쓴 상태}`로만 failed를 쓴다. 다른 쪽(실행 밖)이 쓴 상태는 덮지 않는다(P19의 뜻 그대로). 이 단위 표에 `_drive`의 담당이 없어(U3는 `claim_review`·`ReviewBusy`만) U2가 했다
- `resume_run`은 시작에서 `transition_review_task(from_={"in_review", "needs_review"}, to="processing")`를 한다(`RESUMABLE_STATUSES`). 지더라도 거부하지 않고 지금처럼 그래프를 돌린다. 재개 실행의 실패를 위 조건부 전이로 남기기 위한 것이다(CLI `resume`과 테스트는 processing을 거치지 않았다). 거부(진입 배제)는 U3의 `claim_review`가 맡고, 그때 이 전이는 진다(웹 실행기도 이미 processing이라 진다)
- 실행기의 실패 기록(`_record_failure`): 전이에 지고 지금 상태가 이미 failed면(그래프 실행 중 예외라 `_drive`가 먼저 썼다) 경고를 남기지 않는다. 그 밖의 상태면 경고
- CLI `_pipeline` → `open_graph_at`은 하지 않았다. 8.1 단위 표가 `cli.py`(`_pipeline`)를 U3 소유로 두기 때문이다(9.2 M1 표의 'U2에서 이미 제거'는 U3가 한 뒤에 맞다)
- `MemoryJobQueue.running`(도는 review_id, Protocol 밖)과 `Runner.workers`·`Runner.worker_names`(살아 있는 작업 스레드 이름 `registry-runner-1`…)를 더했다. 테스트·관찰용이다
- `take(block=True)`는 닫힌 뒤에도 **자리만 잡은 작업**이 남아 있으면 기다린다(닫기 전에 잡은 자리의 작업이 버려지지 않게). 자리가 돌아오면 깨운다
- `app.py`: `runner.start()`가 실패하면(그래프 열기, D8) 조립을 닫고 예외를 그대로 올린다(앱 시작 실패)
- P12 로그의 결과: 파이프라인은 검토 건 상태(실패면 failed), 제안은 결과 상태·failed·skipped(시작하지 않음)·lost(결과를 쓰지 못함), 기록 단계 예외는 error

## 구현 중 달라진 점(U3)

- **U2 시점에 남았던 틈의 해소**(U2 검토 M3): `claim_review` 전에는 CLI `resume`·`retry`가 상태를 보지 않고 그래프를 돌려, 웹 작업과 같은 thread가 `runner_workers`와 무관하게 동시에 돌 수 있었다. 이제 웹(A-02·재개)과 CLI가 모두 운영 DB 조건부 전이로 들어가 한쪽만 이긴다(I6)
- **웹 재개는 `claim_review`를 부르지 않는다**(후속 지시 'CR-008 v2 db 확인'): 전이와 작업 행(`create_action`, A-12는 `take_draft_edits_into_action`)을 **운영 DB 트랜잭션 하나**에서 한다. 그래서 작업 없는 processing이 없고 P18 ①의 '되돌리기'(`processing → in_review`) 경로가 없다(`NoDraftEdits`면 전이도 롤백). 이를 위해 두 Protocol 메서드에 키워드 인자 `claim: Collection[TaskStatus] | None = None`을 더했다(기본값이 있어 기존 호출은 그대로. 지시가 한 트랜잭션을 요구해 라우트가 세션을 열 수 없으므로 고른 가장 작은 변경. **슈퍼바이저 승인**). `claim`이 있으면 검토 건 행을 먼저 잠그고(PostgreSQL 대비) → 같은 action_id가 있으면 전이 없이 그 작업 → 전이(`_claim`) → 행. 지면 `ReviewBusy`(다시 읽은 상태)
- `ReviewBusy`는 운영 DB 구현도 던지므로 `stores/ops_repo.py`에 두고 `service.ReviewBusy`로 다시 내보낸다. `transition_review_task`의 문장 조립은 세션 안 도우미 `_transition`으로 나눠 `_claim`과 같이 쓴다
- 웹 재개에서 진 쪽: `action_id`를 다시 읽어 같은 종류면 200, 아니면 409 `INVALID_STATE`. 검사 뒤에 다른 요청이 같은 라운드의 **다른 종류**를 먼저 만들었으면 지금까지는 그 작업을 200으로 돌려줬는데, 차례로 보낸 경우와 같게 409 `ACTION_EXISTS`로 바꿨다
- A-02는 설계의 '직접 전이' 대신 `service.claim_review(from_={읽은 상태})`를 부른다(같은 전이, 진 쪽 상태를 다시 읽는 코드가 하나)
- **실행 함수의 진입(U2가 남긴 것)**: `start_document`·`retry_run`의 무조건 processing 쓰기와 `resume_run`의 전이를 `service._enter(from_)` 하나로 바꿨다(uploaded·failed·in_review/needs_review → processing 조건부, 지면 그대로 진행). claim한 쪽(웹 실행기, CLI)은 이미 processing이라 지고, 진입 없이 바로 부르는 쪽(평가·테스트)은 여기서 processing에 들어간다. 거부는 `claim_review`만 한다. 실행기 `slot()`의 processing 쓰기는 4.3절대로 남겼다(이긴 뒤 같은 값을 다시 쓴다. 대기열에 넣는 순간 processing이라는 기존 테스트 기대값)
- CLI `resume`은 재개 값 형식 검사(`ReviewDecisionIn`)를 진입 **전**에 한다(잘못된 입력이 processing을 남기지 않게). 없는 검토 건은 traceback 대신 안내와 종료 코드 1
- **U2 검토 반영**: R1 `_OwnStatuses`는 마지막으로 쓴 상태 하나만 기억한다(`held = {processing, last}`). 노드가 상태를 쓰는 메서드가 `update_review_task`뿐이고 노드가 `transition_review_task`·`claim_review`를 부르지 않음을 AST 정적 검사로 고정했다. 그래서 `claim_review`는 `_OwnStatuses`가 다루지 않는다. Protocol 메서드를 하나씩 옮겨 적는 명시 구현은 하지 않았다: 다른 CR이 `OpsRepo`에 메서드를 더하면 노드가 `AttributeError`로 죽기 때문이다. 대신 모든 Protocol 메서드가 안쪽 구현으로 넘어가는지 테스트한다. R2 `_drive`는 실행 준비(`get_state`·규칙 버전)부터 결과 기록까지를 `except BaseException`으로 감싸 failed를 쓰고 다시 올린다. 기록이 실패하면 로그만 남기고 원래 예외를 올린다(README·PRD #runtime에 `--from-processing` 복구 한 줄). M1 runner 머리말에 `SqliteSaver.lock` 재진입 불가·`list()` 잠금 쥔 채 yield 주의. M2 `shares_one_connection`이 URI 메모리 형식(`file::memory:`·`mode=memory`, `uri=true`)도 메모리로 본다
- 테스트 파일: 웹 진입·CLI와의 순서는 CR-004 U2와의 병합 충돌을 줄이려고 `test_api.py`·`test_api_flow.py` 대신 새 `tests/unit/test_api_claim.py`에, 저장소·service 수준은 새 `tests/unit/test_claim_review.py`에 두었다. CLI만의 경우는 `test_cli_run.py`
- **결과 쓰기도 조건부**(슈퍼바이저 지시로 U3에서 고침): `stage_review`가 in_review를 쓴 뒤 `_drive`가 결과를 쓰기 전 사이에 CLI resume·웹 재개가 진입을 이기면 무조건 결과 쓰기가 그 processing을 in_review로 되돌렸다. 이제 `_record_result`가 `transition_review_task(from_=own.held, to=결과 상태, 결과 값)`으로 쓰고, 지면 결과 값을 버리고 경고 로그만 남긴다(그래프 결과·payload는 그대로). 이를 위해 `held`는 '아직 상태를 쓰지 않았으면 processing, 썼으면 마지막 값 하나'로 좁혔다(상태를 쓴 뒤의 processing은 다른 쪽의 진입이다). 노드가 상태를 쓰는 메서드에 `record_registration`(registered)도 있어 `_OwnStatuses`가 함께 감싼다. 운영 DB 구현에서 `status`를 대입하는 메서드 목록을 정적 검사로 고정했다. 테스트는 Event로 review 노드 시작에서 실행 스레드를 붙잡고 `claim_review`를 이긴 뒤 놓는다

## 구현 중 달라진 점(U4)

- 업로드 중에는 행 삭제·파일 선택·끌어다 놓기를 막는다(올릴 목록은 누른 시점에 정해지므로, 진행 중 삭제한 파일이 올라가는 어긋남을 없앤다). 기존 busy 상태의 disabled·aria-disabled를 쓴다. 설계 5.1절에 없던 것을 더했다(U4 커밋 3)
- A-02 실패(429 등)는 행마다가 아니라 '문서 현황에서 처리 시작' 안내 하나로 모은다

## 구현 중 달라진 점(U5)

- **부하 확인이 찾은 결함(CR-006 영역)**: 동시 A-01에서 첫 업로드끼리 겹치면 500(`InvalidSourceKey: 보관소 루트 밖을 가리키는 키`)이었다. Windows의 `Path.resolve()`(`ntpath.realpath`, 비엄격)는 경로를 확인하는 사이 다른 스레드가 상위 폴더를 만들면 `\\?\` 접두어를 떼지 못한 값을 돌려준다(처음 오류 코드와 다시 확인할 때의 오류 코드가 달라져서). `LocalSourceStore._path`의 '루트 아래인지' 비교가 그래서 실패했다. 실행기 작업 스레드 수와 상관없는 기존 결함이다(FastAPI `def` 라우트는 스레드 풀에서 동시에 돈다). `put`이 키 형식을 확인한 뒤 키의 폴더를 먼저 만들고 경로를 확인하도록 고쳤다(`sources/local.py`, 한 곳). 결정적 테스트는 새 `tests/unit/test_source_store_race.py`(`_path`를 부르는 순간 키의 폴더가 있다, 잘못된 키는 폴더를 만들지 않는다). CR-006 파일이지만 고치지 않으면 P23 확인을 할 수 없어 가장 작은 변경으로 했다. 읽기(`open`·`local_path`)가 첫 쓰기와 겹치는 경우는 남았다(보관 폴더가 아직 없을 때만, 결과는 '없음' 대신 `InvalidSourceKey`)
- **부하 확인의 단언**: 7절은 '신규 등록 사양서는 사본 셋 중 정확히 하나만 registered'라고 했지만, spec_02(속성이 덜 채워진 변형)는 사본끼리 suspected라 셋 모두 새 품번으로 등록된다(동기로 차례로 돌려도, 승인 순서를 뒤집어도 같다). 그래서 사양서 이름으로 기대값을 적지 않고, 같은 흐름을 동기 실행기(작업 스레드 하나)로 돌린 기준 결과와 사양서별 결과 묶음(연결 품번·신규·stale 수)을 비교한다. 그 위에 '신규 품번은 서로 다르다', 'stale이 나온 사양서는 신규가 정확히 하나이고 나머지는 duplicate_appeared', '연결은 모두 첫 검토의 확정 중복 품번'을 단언한다. 기준 결과가 신규·stale·연결을 모두 담는지도 따로 확인한다(빈 비교 방지)
- **작업 스레드 수**: 7절은 `workers=4`만 적었지만 P23의 기준이 2라 2와 4(`MAX_RUNNER_WORKERS`)를 둘 다 돌린다. A-01·A-02와 승인 요청도 요청 스레드 N개로 동시에 보낸다(표시 번호 BUG-004 경로까지 지나게). 대기열 크기는 테스트가 작업 수(24)로 준다(`settings.api.max_queue` 20은 그대로)
- **결과**: 고친 뒤 연속 17회 통과(작업 스레드 2·4 모두, 1회 약 20초). 측정(12회 평균, 가짜 LLM): 첫 검토까지 24건 동기 3.67초, 2스레드 3.68초, 4스레드 3.61초. CPU만 쓰는 처리라 빨라지지 않는 것이 예상대로이고 실제 이득은 F6에서 잰다. P23대로 `api.runner_workers`를 2로 올렸다. `test_config.py`의 설정 치환 테스트는 기본값 줄을 상수 하나(`DEFAULT_WORKERS_LINE`)로 찾는다
- **Neo4j 잠금 테스트**: 정적 `tests/unit/test_lock_queries.py`는 쿼리 이름 목록만이 아니라 기록용 가짜 트랜잭션으로 `reserve_in`·`void_active_in`·`_register`(신규·연결)가 **실제로 낸 문장**을 모아 본다(본문에 새 문장이 생기면 답이 없어 실패한다). 예약·폐기는 관계 패턴·DELETE가 없고, 등록은 `LOCK_CURRENT_VERSION` 앞에 쓰기 절이 없으며 `:Sequence`를 잡지 않는다. 검사기가 등록 문장의 관계 쓰기를 잡는다는 대조도 둔다. 통합 `tests/integration/test_lock_order_neo4j.py`는 등록 트랜잭션을 끝까지(공유 노드 셋 모두에 관계) 진행해 쥔 채, 다른 검토 건의 예약·폐기가 시간 제한 5초 트랜잭션 안에 커밋되고, 대조로 다른 등록은 시간 제한으로 실패함을 본다
- **문서**: PRD는 CR-008 부분만 고쳤다(1절 파이프라인 행, A-02 행, '실행기', 새 문단 ''처리 중' 진입', #ops-db '동시성 규칙', #runtime의 '검토 payload 이전'·'운영 순서'·'동시성' 하위 항목 다섯·'표시 번호 정합'·'시작 정리'·제안 작업의 한 문장, 마지막 절). A-06·A-07·A-12·A-13 **행**은 고치지 않고 ''처리 중' 진입' 문단에 모았다(재개 검사 순서가 이미 문단에 있고, 다른 CR이 같은 행을 고쳐 충돌하지 않게). 맨 앞 'CR-008 변경' 머리말과 #layout 디렉터리 트리(새 파일 `api/job_queue.py`, `tests/load/` 등)는 문서 마무리 단위 몫으로 남겼다(슈퍼바이저 후속 목록)

## 구현 중 달라진 점 정리(U1~U5)

| 항목 | 설계서 본문 | 구현 | 단위 |
| --- | --- | --- | --- |
| reconcile 검사 번호 | 검사 10(가번호) | **검사 11**(CR-006 원본 보관이 10). 출력은 `cli.py`의 `display_numbers` | U1 |
| 읽기 세션 | `flush`·`commit` 금지 | `add`·`add_all`·`delete`·`merge`와 DML 문장도 금지(읽기 엔진 실행 옵션 + `before_cursor_execute`) | U1·U1b |
| 멱등 INSERT | 고유 제약 + `IntegrityError` | 저장점 도우미 `insert_or_ignore`(먼저 `s.get`) 표준 | U1·U1b |
| 고유 인덱스 생성 | 엔진 생성 때 | 인덱스마다 트랜잭션 하나, 만들기 실패도 경고만 | U1b |
| `_drive` 실패 기록 | (담당 없음) | `_OwnStatuses`로 이 실행이 쓴 상태까지만 조건부, 결과 쓰기도 조건부, `BaseException` | U2·U3 |
| CLI `_pipeline` → `open_graph_at` | U2 | U3(파일 소유) | U3 |
| 웹 재개의 전이 | `claim_review` + 되돌리기 | `create_action`·`take_draft_edits_into_action`의 `claim` 인자로 한 트랜잭션(되돌리기 없음, 슈퍼바이저 승인) | U3 |
| 진 쪽이 다른 종류를 만남 | 200 | 409 `ACTION_EXISTS` | U3 |
| A-02 | 직접 전이 | `service.claim_review` | U3 |
| 업로드 중 입력 | — | 막는다 | U4 |
| 부하 확인 단언 | 신규 사양서는 하나만 registered | 동기 기준 결과와 비교(spec_02는 셋 모두 신규) | U5 |
| 부하 확인 작업 스레드 | 4 | 2와 4 | U5 |
| 원본 보관 동시 첫 쓰기 | — | `put`이 키 폴더를 먼저 만든다(CR-006 결함) | U5 |
| `runner_workers` 기본값 | 통과하면 2 | **2** | U5 |

**가번호 → 확정 번호**: 본문의 'reconcile 검사 10'(P20·4.5절·6.1절·7절 U1·8.1절 U1·9.2 M1 표 등)은 모두 **검사 11**로 읽는다. 새 API·이슈 코드는 없다.

## 구현 중 달라진 점(B2-FIX-A, 마무리 교차 검토 반영: 실행·재개·진입 정리)

- **CLI resume의 진입에 '그래프가 멈춤'을 더했다**([25] R1): `stage_review`는 interrupt 체크포인트 전에 in_review를 쓰므로, 상태만 보는 진입은 그래프가 아직 도는 중에 이길 수 있었다. `service.claim_resume`은 `claim_review(RESUME_FROM)` 앞뒤로 `paused_round`(최신 payload 라운드 R에 결정 `review_action` R이 아직 없음)를 본다. payload는 그래프가 멈춘 뒤에만 기록되고, 라운드 R의 결정은 다음 라운드의 in_review보다 먼저 쓰이므로 다음 라운드를 처리하는 동안에도 막힌다(`review_task.review_round`는 노드가 쓰지 않아 이 판단에 쓸 수 없다). 확인 → 진입 사이에 다른 쪽이 그 라운드를 재개했으면 진입을 processing → in_review로 되돌리고 `ReviewNotPaused`(`ReviewBusy`의 하위). 노드는 바꾸지 않았다. 남는 틈: 되돌리기 전에 그 다른 실행의 결과 쓰기(`_record_result`)가 지면 결과 값(review_round 등)이 빠진 채 in_review가 되고, 그 실행이 그 틈에 죽으면 failed 대신 in_review가 남는다(둘 다 위 경합의 경합이라 보고만). `_record_result` docstring을 '진입이 이기는 틈은 payload 기록과 결과 쓰기 사이뿐'으로 고쳤다
- **실행기 `slot()`의 무조건 processing 쓰기를 지웠다**([25] R2, [db] 위험, 8.4절 규칙 6): 모든 파이프라인 진입(A-02 `claim_review`, 재개 `create_action(claim=…)`·`take_draft_edits_into_action(claim=…)`)이 자리 안에서 먼저 조건부 전이를 이긴다. U3에서 '같은 값을 다시 쓰는 것'이라 남겼던 쓰기다. 진입을 커밋한 뒤 넣기가 실패하면 `requests._submit_claimed`가 processing일 때만 진입 전 상태와 실패 사유로 되돌리고, 재개 작업이면 작업 행을 failed로 쓴 뒤 원래 예외를 올린다(500). 반영(A-12)은 저장분이 그 작업 행의 `request.edits`에 남고 같은 라운드에서 다시 반영하면 실패한 작업을 200으로 받는다(D6과 같은 한계, 9.3 F1). 테스트에서 진입 없이 바로 넣던 준비(`test_runner.py` 셋)는 실제 진입처럼 `claim_review`·`create_action(claim=…)`을 먼저 부르게 고쳤다(기대값은 그대로)
- **승인·재확인의 저장분 확인을 작업 행과 한 트랜잭션에**([db] 위험): `create_action`에 키워드 인자 `refuse_drafts: bool = False`를 더했다(`claim=`과 같은 모양의 가장 작은 변경, 기본값이 있어 기존 호출은 그대로. 슈퍼바이저 지시). 참이면 검토 건 행을 잠그고 → 같은 action_id면 그 작업 → 전이 → 저장분이 있으면 `PendingDraftEdits`(전이도 롤백) → 작업 행. 라우트의 바깥 검사(`list_draft_edits`)는 자리를 잡기 전의 빠른 거절로 남겼다(검사 순서 409 PENDING_EDITS → 429를 바꾸지 않게). 정본은 트랜잭션 안이다
- **재개 진입 상태를 한 곳에**([25] S1): `lifecycle.RESUME_FROM = {"in_review"}`. `service`(`resume_run`의 `_enter`, 옛 `RESUMABLE_STATUSES`는 지움)·`cli`·`requests`가 같은 객체를 쓴다. needs_review(auto 보류)는 빠졌다: `resume_run`은 needs_review에서 processing으로 들어가지 않는다
- **결정 이력(A-20)을 한 읽기 트랜잭션에서**([db] 낮음): `OpsRepo.review_history_rows(review_id, payload_rounds)`(새 Protocol 선언. 읽을 라운드 규칙은 `review_history.decision_rounds`를 넘긴다)
- **서버 시작 때 processing을 일괄 failed로 정리하지 않는다**(슈퍼바이저 결정): CLI가 쥔 processing과 구별할 수 없다(소유자 열은 스키마 변경 → M3 임대). 대신 reconcile **검사 12**(다음 빈 번호, 10=CR-006, 11=U1)가 'processing인데 진행 중인 웹 재개 작업(api_action queued·running)이 없는 검토 건'을 보고만 한다(대기열은 서버 메모리라 CLI에서 보이지 않으므로 지금 도는 처리 시작·다시 처리도 나온다. 마지막 갱신 시각을 함께 보인다). 복구는 사람이 서버·CLI가 그 건을 돌리지 않음을 확인한 뒤 `registry retry --from-processing`. CLI는 진입을 이긴 뒤 `_drive`의 try 밖(검토 건 해석·진입 직후)에서 예외가 나면 processing이 남을 수 있고([25] S6), 같은 방법으로 잇는다(PRD #runtime, README)
- M3 계획에 '워터마크는 커밋 순서 값으로'를 더했다([25] S2)

## 사용자 반영 대기(CLAUDE.md, F7)

코딩 에이전트는 CLAUDE.md를 고치지 않는다. 사용자가 '명령어' 절의 'gold test' 줄 아래에 한 줄을 더한다:

```
- 부하 확인(실행기 작업 스레드 2·4, 데모 백엔드, LLM·Docker 없이. 기본 실행에서 빠진다): uv run pytest -q -m load tests/load
```

함께 볼 문장(선택): '코드 규칙'의 "경합 테스트는 실행기 동기 모드로 작업 순서를 테스트가 정한다. 스레드 타이밍(sleep)에 기대지 않는다" 뒤에 "실제 스레드 경합(부하 확인)은 tests/load에 두고 순서와 무관한 결과만 단언한다".

## 변경 이력

- v1(2026-11-01): 초안. 측정 기록(DECISIONS:771·783) 분석, scratch 재현(D1: 480회 중 고유 77~85, U1 설정으로 480 고유), 결함 D1~D9, 결정 P1~P17, 단위 U1~U5, PostgreSQL 계획 M0~M5
- v2(2026-11-01): 교차 검토 [25](R1~R4, 사소 2)·[db](B1·B2, R1~R4, 사소 4)와 슈퍼바이저 결정 반영. 머리말 'v2 변경 요약' 13항. 새 절 1.5(BUG-004)·8.4(다른 CR이 따를 규칙). 결함 D10, 결정 P18~P23, U3 범위 확대(웹 재개·CLI), U2→U3 차례, U5 load 마커
- 구현(2026-11-01): U1·U1b·U2·U3·U4·U5를 batch2에 차례로 구현. 본문은 승인본 그대로 두고 단위마다 '구현 중 달라진 점'을 덧붙였다. U5 부하 확인 통과로 `api.runner_workers` 기본값 2
