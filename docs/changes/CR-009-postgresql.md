# CR-009 PostgreSQL 도입: 운영 DB·체크포인터·영속 작업 큐(CR-008 9.2절 M1~M3 구체화)

- 상태: **v2.1(v2 재검토 [25 v2]·[db v2] 반영, 2026-11-02)**. 3차 묶음 공통 지침(`D:\opms_wt\batch3-brief.md`)을 따른다
- 구현: C9-U0·U1·U2를 test/temp에 머지했고(`c73850e`), C9-U5(`3ed48b5`)·U4(`75a2a83`)·U3(`b4f2dd6`)도 머지했다. 마무리 교차 검토(25·db) 반영은 B3-FIX-B다. 본문과 달라진 점은 끝의 '구현 중 달라진 점'이고, 본문은 승인본 그대로 둔다. 결정 요약은 `docs/DECISIONS.md`의 CR-009 절이다
- 검토: `D:\opms_wt\reviews\CR-009-review-25.md`(이하 25, 결함 D·권고 R·사소 S), `D:\opms_wt\reviews\CR-009-review-db.md`(이하 db). 슈퍼바이저가 모든 지적을 권고대로 반영하고 겹치는 것을 하나로 합치라고 결정했다. 지적 → 반영 위치는 끝의 '검토 반영(v2)' 표
- v2.1 변경 요약(재검토 `CR-009-review-25-v2.md`(이하 25 v2)·`CR-009-review-db-v2.md`(이하 db v2), 슈퍼바이저가 권고대로 반영하라고 결정):
  1. **넘겨받기 범위**: `retry --from-processing`은 queued와 **임대가 끝난** running만 넘겨받고, 신선한 running이 있으면 거부한다(v1 동작 복원). claim은 세션을 받는 `_transition(s, …)`, 함수는 `JobAudit` 밖 `job_store.supersede_for_cli`(25 v2 D1 = db v2 D2, 25 v2 S2, db v2 사소 1. G27 ③)
  2. **실패 기록 앞 펜스**: `_record_failed`·실행기 실패 기록 앞에서도 `fence()`, `LeaseLost`면 원래 예외는 로그로만 두고 포기(25 v2 D2. G42). 펜스는 DB에서 작업 행을 읽어 소유를 확인한다(db v2 D2(b). G24 ③ⓒ)
  3. **시계**: 자기 펜싱 경과 = max(단조, 벽시계)(25 v2 R1). 오래 걸리는 노드는 하트비트를 갱신하지 않는다(db v2 사소 2). 포기도 `next_state`로 상한 → `failed(lease_abandoned)`(db v2 R2). G24
  4. **회수된 실행의 진입** `{in_review, processing} → processing`(25 v2 S1. G25 ④)
  5. **`setup()` 연결**: `search_path=langgraph` 별도 연결, 시한 옵션 없이, 뒤에 `indisvalid` 확인(ping 포함), 표가 `langgraph`에 있는지 테스트(db v2 D1·R1. G9·G19·G29)
  6. **'살아 있는 작업' 판정 함수 하나**(db v2 사소 3. G26·G27 ①)
  7. **C9-U0 영향**: `dburl.py`가 연결 옵션 묶음 셋(운영·체크포인터 실행·setup)을 낸다(G9). 설정 키는 늘지 않는다(7.1절 U0 행)
- v2 변경 요약:
  1. **회수(M3)**: 꺼내기 사전 검사가 `queued` 또는 만료 running을 본다(25 D4 = db D1). 회수는 **다른 인스턴스**의 행만 하고, `claimed_by`에 프로세스 시작마다 바뀌는 인스턴스 id를 넣는다(25 D1). 결과 정리는 회수 트랜잭션 밖(25 R1)
  2. **펜싱**: `LeaseLost`는 실패가 아니라 포기다. 아무것도 쓰지 않고 작업 행만 펜스 조건으로 queued로 돌린다(25 D3). 펜스 지점을 `fence` 인자로 정했다(25 R2). 여유 `job.safety_seconds`, 단조 시계, 하트비트 예외는 그 회차 실패(25 R3·S1 = db R1)
  3. **넣기 틈**: 검사 12는 영속 큐에서 '살아 있는 작업 행 없음' 하나로 판정하고, 시작 정리는 살아 있는 작업이 없는 queued·running 제안·`api_action`만 실패로 바꾼다(25 D2)
  4. **`retry --from-processing`**: claim과 같은 쓰기 세션에서 그 건의 비종결 작업 행을 펜스 조건으로 `failed(superseded_by_cli)`(25 D5 = db D3)
  5. **스키마**: `CREATE SCHEMA langgraph`를 Alembic 밖 `schema.py`로(순서: Alembic 커밋 → 스키마 생성 → setup, 25 R5 = db D2). SQLite 개정은 batch 모드, 부분 인덱스 조건 확인(db R3), 실행 중 로캘 확인·NULL 정렬 규칙(db R4), 운영 DB 표지 표 `registry_ops_marker`(db R6), 긴 명령의 세션 시한(db R2)
  6. **연결**: `pool_timeout_seconds` 10(db R7), CLI 풀 `cli_pool_size`(db 사소 8), 운영 연결 `search_path=public`(db 사소 6), 쓰기 엔진이 READ COMMITTED여야 하는 이유(25 R4)
  7. **이전**: `migrate checkpoints`가 이미 있는 thread를 비교해 부분 이전을 드러낸다(db R5), 서버는 두 이전 명령을 마친 뒤 켠다(25 S4)
  8. **검사 번호 확정**: 13 = 작업 큐(CR-009), 14 = CR-010(25 R6). CLAUDE.md 금지 문안을 '직접 실행하는 DROP·TRUNCATE·DELETE 문'으로 좁혔다(25 R7)
- 작성: 2026-11-02, 3차 묶음 설계 세션(슈퍼바이저 opms-56 지시)
- v1 보강(같은 날, 슈퍼바이저 입력: CR-010 DB 검토 R1·R3, BUG-006): 읽기 스냅샷 가정의 목록(G8), MetaData 이름 규칙(G39), `server_default` 정리(G40), Alembic 개정 순서와 CR-010 표(G41), 외래 키와 삭제 순서(G13), 완료 기준 `alembic check`, `api/app.py` 미들웨어 부분 불변(7.3절). test/temp `5be3aa3`(CLAUDE.md 모델 문안, BUG-005, CR-011 머지)을 들여왔다. CR-011은 `llm.request_timeout`·`retry`를 바꾸지 않아 임대 계산(G24)은 그대로다
- 기준: test/temp `735874e`(CLAUDE.md B안 반영 뒤), 보강 때 `5be3aa3`, docs/PRD.md(앵커로 참조: #ops-db, #runtime, #layout), docs/DECISIONS.md, CLAUDE.md, CR-008 설계서(특히 3.2절 P14~P16, 9.1절 R2~R4, 1.4절 D6, 9.2절 M0~M5, '구현 중 달라진 점(B2-FIX-A)')
- 원문: 사용자 결정(11/02) "postgresql은 바로가자. neo4j 띄울 때 도커로 같이 띄우면 될 것 같은데". 지침 4번 "PostgreSQL 바로 도입. Neo4j와 함께 docker compose로 띄운다(M0 의존성 승인됨)"
- 결정 번호: `G1`~`G43`(3절). 단위: `C9-U0`~`C9-U5`(7절)
- 이 문서의 성격: CR-008 9.2절의 계획(M0~M5)을 **이번에 구현할 설계**로 바꾼다. M1(운영 DB)·M2(체크포인터)·M3(영속 작업 큐)을 넣고, M4(다중 프로세스)·M5(ERP·MES outbox)는 넣지 않되 이음매를 남긴다(G1)
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'. 사용자가 M0을 승인했고, 나머지는 슈퍼바이저 확정을 요청한다):
  - **의존성(사용자 승인 11/02, 정확한 판은 G4)**: `psycopg[binary]==3.3.6`, `psycopg-pool==3.3.3`, `langgraph-checkpoint-postgres==3.2.0`, `alembic==1.20.0`, 개발 `testcontainers[neo4j,postgres]==4.15.0`(이미 잠긴 판에 추가 기능만)
  - **Protocol**: `JobQueue`에 선언 둘(`durable` 속성, `assert_held(job)`)과 `done`의 키워드 인자 `abandoned: bool = False`(v2, 25 D1·D3), `Job`에 필드 둘(`job_id`, `attempt`, 기본값 있음). 새 읽기 전용 Protocol `JobAudit`(reconcile·시작 정리용, `live_reviews`·`orphans`·`findings`). CLI 넘겨받기는 Protocol이 아닌 저장소 함수 `job_store.supersede_for_cli`(v2.1). service 실행 함수(`start_document`·`retry_run`·`resume_run`)에 키워드 인자 `fence`(v2, 25 R2). `OpsRepo`·`ProposalStore`·`ProductRepo`·`OntologySource`·`DocParser`·`LLM`의 시그니처는 바꾸지 않는다
  - **운영 DB 스키마**: 새 표 `job`(인덱스 넷, 4.3절). PostgreSQL에만 `alembic_version` 표, 스키마 `langgraph`(체크포인터 표, `schema.py`가 만든다), 표지 표 `registry_ops_marker`(운영)·`registry_eval_marker`(평가). 기존 표·열·인덱스는 바꾸지 않는다(Alembic 기준 개정은 지금 스키마 그대로). `Base`에 MetaData 이름 규칙을 더해 새로 만드는 DB의 기본 키·외래 키에 이름이 생긴다(G39)
  - **settings.yaml**: 새 절 `postgres`(키 여덟)와 `job`(키 다섯), 환경 필드 `EVAL_DATABASE_URL`(4.4절)
  - **Docker Compose**: 새 서비스 `postgres`·`postgres-eval`, 이름 있는 볼륨 둘(4.5절). `.env`에 `POSTGRES_PASSWORD`·`POSTGRES_EVAL_PASSWORD`가 필요해진다
  - **CLI**: 새 명령 `registry migrate schema`·`migrate ops-db`·`migrate checkpoints`, `registry eval prepare`의 PostgreSQL 평가 DB 초기화, `registry retry --from-processing`이 그 건의 비종결 작업 행을 `failed(superseded_by_cli)`로 넘겨받음, reconcile **검사 13**(작업 큐, 확정. CR-010은 14)
  - **테스트 설정**: 새 마커 `postgres`, 기본 경로 밖의 `tests/postgres/`(G34), CI 작업 하나
  - **CLAUDE.md 문장**: 10절(사용자가 반영)
- **바꾸지 않는 것**: State 필드, Issue 코드, interrupt payload(`ReviewPayload`)·resume 형식, `contracts.py`(**계약 변경 없음. `CONTRACT_VERSION`은 "4" 그대로이고 "5"는 CR-010 몫으로 남긴다**), Neo4j 그래프 모델(부품·온톨로지의 정본은 Neo4j 그대로), 키 규칙(ULID), 노드 코드, `ontology/`, gold 기대값, 프롬프트, 웹 화면, 단위·gold 테스트가 LLM·Docker·네트워크 없이 도는 것

---

## 1. 배경과 현재 코드

### 1.1 왜 지금인가

- CR-008은 PostgreSQL을 계획만 했다(P15·P16, 9.2절 M0~M5). 의존성 승인(M0)이 사용자 몫이었고, 11/02 사용자가 승인했다
- 지금 남아 있는 구조적 한계 셋이 모두 PostgreSQL 단계에 걸려 있다
  1. **재시작 때 대기열 유실(CR-008 D6)**: 실행기 대기열이 메모리라 서버를 다시 켜면 processing·queued가 남는다. 지금은 reconcile 검사 12가 보고하고 사람이 `retry --from-processing`으로 잇는다(B2-FIX-A)
  2. **CLI와 서버의 소유자 구별 불가(CR-008 R4)**: processing이 누구 것인지 운영 DB에 없다(B2-FIX-A '소유자 열은 스키마 변경 → M3 임대')
  3. **SQLite 파일의 전제**: 로컬 디스크·단일 호스트·쓰기 잠금 하나(CR-008 R3, P14)
- 개발 DB는 11/02 초기화됐다(지침 1번, 백업 `D:\opms_backup\20261102-dev-reset`). 그래서 이전 도구(`migrate ops-db`·`migrate checkpoints`)는 주로 다른 개발자·평가 환경 몫이다

### 1.2 SQLite 전제가 있는 곳(전수, `735874e` 기준)

grep 대상: `src/registry/**`, `eval/`, `tests/conftest.py`·`tests/gold/conftest.py`, 설정 파일. 낱말: `sqlite`, `SqliteSaver`, `InMemorySaver`, `StaticPool`, `PRAGMA`, `BEGIN IMMEDIATE`, `AUTOINCREMENT`, `CHECKPOINTS_PATH`, `DATABASE_URL`, `create_all`, `_ADD_*`, `MemoryJobQueue`, `fail_stale`.

| # | 위치 | 지금 동작(SQLite 전제) | CR-009 처리 |
|---|---|---|---|
| S1 | `config.py:260` | `DATABASE_URL` 기본값 `sqlite:///data/ops.sqlite` | 기본값 그대로(단위 테스트·환경 변수 없는 실행). `.env.example`이 PostgreSQL을 준다(G2). 방언 검증 추가(G3) |
| S2 | `stores/ops_repo.py:24` | `import sqlite3`(WAL 전환 오류 타입) | 그대로(SQLite 경로 전용) |
| S3 | `stores/ops_repo.py:39, 850-851` | 메모리 SQLite는 `StaticPool` + `check_same_thread=False` | 그대로(단위 테스트) |
| S4 | `stores/ops_repo.py:376-377` | `type_annotation_map = {dict[str, Any]: JSON}`. PostgreSQL에서는 `json` 형 | 그대로(JSONB로 바꾸지 않는다, G12) |
| S5 | `stores/ops_repo.py:392, 558, 581` | 고유·복합 인덱스를 모델에 둔다(`uq_source_doc_storage_key` 등) | Alembic 기준 개정이 같은 이름으로 만든다(G11) |
| S6 | `stores/ops_repo.py:412, 435, 525` | 외래 키(`review_task.doc_id`, `review_payload.review_id`, `ontology_proposal.review_id`). **SQLite는 `PRAGMA foreign_keys`가 꺼져 있어 강제하지 않는다**(코드에 그 PRAGMA가 없다) | PostgreSQL은 강제한다. 차이를 테스트로 드러낸다(G13) |
| S7 | `stores/ops_repo.py:394, 409, 462, 481` 등 `String(n)` | SQLite는 길이를 무시한다 | PostgreSQL은 `VARCHAR(n)`을 강제한다(G15) |
| S8 | `stores/ops_repo.py:582-585` | `new_part_event`: `sqlite_autoincrement`(지운 id를 다시 쓰지 않음). 워터마크 논증 (b)의 전제 | PostgreSQL은 `SERIAL`(시퀀스, CACHE 1). 커밋 순서는 G7이 지킨다 |
| S9 | `stores/ops_repo.py:597-622` | 기존 파일 갱신용 고정 DDL `_ADD_COLUMNS`·`_ADD_INDEXES`·`_UNIQUE_INDEXES` | SQLite 경로 전용으로 남는다. PostgreSQL은 Alembic(G11) |
| S10 | `stores/ops_repo.py:624-629, 799-810` | 쓰기 세션 `BEGIN IMMEDIATE`, 읽기 `BEGIN`(begin 이벤트, `isolation_level=None`) | PostgreSQL은 쓰기 = 트랜잭션 advisory 잠금(G7), 읽기 = REPEATABLE READ READ ONLY(G8) |
| S11 | `stores/ops_repo.py:704-743` | 읽기 연결 문장 검사(`PRAGMA` 허용 목록) | 그대로 쓰고 `SHOW`를 읽기로 더한다(G8) |
| S12 | `stores/ops_repo.py:752-772` | `insert_or_ignore`(저장점). 메모리 SQLite의 한계(761-762) | 그대로(PostgreSQL에서 저장점은 바깥 트랜잭션에 묶인다) |
| S13 | `stores/ops_repo.py:785-796` | `_enable_wal`(`PRAGMA journal_mode=WAL`) | SQLite 파일 전용으로 그대로 |
| S14 | `stores/ops_repo.py:824-831` | `shares_one_connection`(메모리 SQLite 판별) | 그대로. PostgreSQL은 False |
| S15 | `stores/ops_repo.py:848-864` | 엔진 생성 때 `create_all` → `_add_missing_columns` → `_ensure_unique_indexes` | PostgreSQL은 이 셋을 하지 않고 `alembic_version`이 HEAD인지 확인만 한다(G11) |
| S16 | `stores/ops_repo.py:888-904` | `next_display_no`: `with_for_update`(SQLite는 무시) + 첫 행 `IntegrityError` 재시도 | 그대로. PostgreSQL에서 `FOR UPDATE`가 실제로 잠근다 |
| S17 | `stores/ops_repo.py:1198-1200` | `_lock_task`: 부모 행 `with_for_update`('PostgreSQL 대비') | 그대로 |
| S18 | `stores/ops_repo.py:1393` | `new_part_watermark` = `max(new_part_event.id)`. SQLite는 쓰기 직렬이라 id 순서 = 커밋 순서 | G7(쓰기 직렬)로 PostgreSQL에서도 같다(CR-008 M3 '워터마크는 커밋 순서 값으로'를 푼다) |
| S19 | `stores/ops_repo.py:1567-1602` | `_add_missing_columns`·`_ensure_unique_indexes`가 `OperationalError`(SQLite)·`ProgrammingError`(PostgreSQL)를 함께 본다 | SQLite 경로 전용. PostgreSQL에서는 부르지 않는다 |
| S20 | `stores/proposal_store.py:3-7, 208-215` | 같은 엔진을 쓰고 SQLite 문법이 없다. `fail_stale`이 queued·running을 모두 failed로(프로세스 하나 전제) | 코드 그대로. 영속 큐에서는 앱 시작이 `fail_stale`을 부르지 않는다(G26) |
| S21 | `context.py:52` | `CHECKPOINTS_PATH = data/checkpoints.sqlite` | SQLite 체크포인터 위치로 남는다(G18) |
| S22 | `context.py:92-97, 112-116` | 원본 보관 위치 검사가 SQLite 파일 폴더·체크포인트 폴더와 겹침을 막는다 | 그대로(PostgreSQL이면 `_sqlite_dir`가 None. 체크포인트 폴더 검사는 SQLite 체크포인터일 때만 뜻이 있지만 남겨도 무해) |
| S23 | `context.py:127` | `SqlOpsRepo(settings.DATABASE_URL)` | 그대로(PostgreSQL 설정은 `SqlOpsRepo`가 `settings.postgres`를 받는다, G9·G10) |
| S24 | `context.py:154-172` | `open_graph`·`open_graph_at(path)`: `SqliteSaver.from_conn_string` | `open_graph_at(location)`이 경로면 SqliteSaver, PostgreSQL 위치면 PostgresSaver(G18) |
| S25 | `context.py:190-218` | `build_backend`, 조립 검사 P9(메모리 SQLite + 작업 스레드 2 이상 거부) | 작업 큐 선택(G21)과 `JobAudit` 조립을 더한다 |
| S26 | `context.py:226-228, 257` | 데모: 임시 폴더의 SQLite 운영 DB·체크포인터 | 그대로(G2) |
| S27 | `cli.py:76-86` | `_pipeline`이 `open_graph_at(CHECKPOINTS_PATH)` | `open_graph(settings)`(G18) |
| S28 | `cli.py:549-559` | `_ops_db`: SQLite가 아니면 비밀번호를 가린 URL | 그대로 |
| S29 | `cli.py:893-895, 918-920, 945-950` | `migrate review-payloads`·`review-queue`·`sources`가 `SqlOpsRepo(DATABASE_URL)`를 직접 | 그대로(PostgreSQL에서도 같은 클래스). 단 PostgreSQL 설정 인자를 넘기도록 조립 함수 하나로 모은다(G10) |
| S30 | `api/app.py:1-14, 50, 53` | 머리말 'uvicorn workers 1', 시작 정리 `fail_stale`, `Runner(...)` | workers 1 전제 그대로(M4 밖). 영속 큐면 `fail_stale`을 부르지 않는다(G26) |
| S31 | `api/runner.py:1-24, 102, 140-145` | 머리말의 SqliteSaver 잠금 논증, `MemoryJobQueue(max_queue)` 직접 생성, `start()`에서 그래프 한 번 열기 | 대기열을 주입받는다(G21). PostgresSaver 잠금 논증을 더한다(G19) |
| S32 | `api/job_queue.py:1-4, 70-149` | `MemoryJobQueue`만. '9.2 M3에서 이 Protocol을 고쳐 단다' | `registry/jobs.py`로 옮기고 `SqlJobQueue`를 더한다(G20) |
| S33 | `api/requests.py:118-147` | 자리 → `claim_review`(트랜잭션 1) → `submit`(메모리) → 실패면 `_submit_claimed`가 되돌림 | 그대로. 영속 큐의 `submit`은 작업 행 INSERT(트랜잭션 2)다(G22) |
| S34 | `service.py:472-489` | 검사 12: processing인데 queued·running `api_action`이 없는 건('대기열은 서버 메모리라 보이지 않는다') | 영속 큐면 작업 행도 본다(G27) |
| S35 | `eval_db.py:1-4, 78-85` | 평가 Neo4j만 초기화(마커 `(:EvalMarker)` 또는 빈 DB일 때만) | 같은 규칙으로 평가 PostgreSQL도(G32) |
| S36 | `eval/target.py:15, 69-77` | 평가 target마다 임시 SQLite + `InMemorySaver` | 기본 그대로. 선택 `--ops-db eval`(G32) |
| S37 | `tests/conftest.py:62`, `tests/gold/conftest.py:69`, `scripts/try_issues.py:47` | 단위·gold는 메모리·임시 SQLite | 그대로(G2) |
| S38 | `tests/unit/test_ops_concurrency.py:581-585` | 운영 DB 코드 파일 목록(`stores/`에서 SQLAlchemy를 import하는 파일) | 새 파일을 목록에 더한다(G17) |
| S39 | `docker-compose.yml` | `neo4j`·`neo4j-eval`만 | `postgres`·`postgres-eval`(G5) |
| S40 | `.env.studio:3` | `DATABASE_URL=sqlite:///data/ops.studio.sqlite` | 그대로(G33) |
| S41 | `pyproject.toml:13, 41-48` | `langgraph-checkpoint-sqlite`, `testpaths`, 마커 `neo4j`·`load` | 의존성·마커 추가(G4·G34) |
| S42 | `.github/workflows/ci.yml:20, 28-37` | 단위(`-m "not neo4j"`)와 neo4j 작업 | `postgres` 작업 추가(G34) |
| S43 | PRD:166(2절 표 '운영 DB' 행), PRD:1217(#ops-db 첫 문단), PRD:1259('PostgreSQL 전제' CACHE 1), PRD:1313('체크포인터'), PRD:1351('시작 정리와 프로세스 하나 전제') | 'PostgreSQL은 이후' 문장들 | C9-U5가 고친다(8.3절) |

### 1.3 라이브러리에서 확인한 것(설치하지 않고 PyPI 휠을 scratch에서 읽음)

- **`langgraph-checkpoint-postgres` 3.2.0** `langgraph/checkpoint/postgres/__init__.py`
  - `PostgresSaver.__init__(conn: Connection | ConnectionPool, pipe=None, serde=None)`, `self.lock = threading.Lock()`(64행). 풀과 파이프라인을 함께 쓰면 `ValueError`(57-61행)
  - `_cursor()`는 **풀을 쓰더라도** `with self.lock, get_connection(self.conn)` 안에서 커서를 낸다(485행). 그래서 저장기 하나를 여러 스레드가 같이 쓰면 SqliteSaver(CR-008 P5)와 같이 **잠금으로 직렬화된다**. 풀은 동시성이 아니라 끊긴 연결의 교체에만 쓰인다
  - `list()`는 `fetchall` 뒤 **잠금을 쥔 채** `yield`한다(164-195행). SqliteSaver와 같은 주의(끝까지 읽지 않으면 교착)가 그대로다
  - `from_conn_string`은 `autocommit=True, prepare_threshold=0, row_factory=dict_row`로 연다(82행). 풀을 직접 만들 때 같은 연결 인자를 줘야 한다
  - `setup()`(90-115행)이 `base.py`의 `MIGRATIONS`(46-97행)를 돈다. 그 안에 `CREATE INDEX CONCURRENTLY`가 있어 **자동 커밋 연결에서만** 돈다. 표는 `checkpoints`·`checkpoint_blobs`·`checkpoint_writes`·`checkpoint_migrations`(스키마 한정자 없음)
  - 의존: `langgraph-checkpoint>=4.3.0,<5`(잠긴 4.3.1 맞음), `orjson>=3.11.5`(잠긴 3.13.0 맞음), `psycopg>=3.2.0`, `psycopg-pool>=3.2.0`
- **`testcontainers` 4.15.0** `testcontainers/postgres.py`: `PostgresContainer(image, username, password, dbname, driver="psycopg2")`(48-55행. 기본 드라이버가 psycopg2라 `driver="psycopg"`를 준다), 준비 확인은 컨테이너 안 `psql` 실행. 추가 기능 `postgres`는 의존이 없다
- **`psycopg-binary` 3.3.6**: `cp312-win_amd64` 휠이 있다. `psycopg`는 Windows에서 `tzdata`를 끌어온다(이미 잠김 2026.6)
- **`alembic` 1.20.0**: `SQLAlchemy>=2.0`(잠긴 2.1.6 맞음), `Mako`(새로 들어옴, 1.4.3), `typing-extensions>=4.12`(잠긴 4.16.0)

---

## 2. 목표와 비목표

**목표**
- 운영 DB를 PostgreSQL로 돌린다(`DATABASE_URL=postgresql+psycopg://…`). SQLite에서 쓰던 정확성 논증(쓰기 직렬, 읽기 스냅샷, 조건부 전이, 멱등 INSERT, 표시 번호, 워터마크)이 **같은 의미로** 성립하게 한다
- 체크포인터를 같은 PostgreSQL의 `PostgresSaver`로 돌린다. 여는 곳은 `context.open_graph_at` 하나다
- 실행기 대기열을 운영 DB의 `job` 표로 영속화하고(임대·하트비트·펜싱), 서버를 다시 켜면 작업이 이어지게 한다(CR-008 D6 해소)
- Neo4j와 함께 `docker compose`로 띄운다(운영 `postgres`, 평가 `postgres-eval`)
- SQLite 운영 DB·체크포인트를 옮기는 명령을 둔다
- **SQLite는 단위·gold 테스트, 데모 백엔드, 평가 target의 백엔드로 계속 지원한다.** 단위·gold 테스트는 Docker 없이 통과한다

**비목표(이번에 하지 않음)**
- M4 다중 프로세스(uvicorn workers > 1, 별도 `registry worker`), M5 ERP·MES outbox(G37)
- PostgreSQL에서의 쓰기 동시성(쓰기는 SQLite처럼 직렬로 둔다, G7. 완화는 후속 F1)
- 시각 열의 `timestamptz` 전환, JSONB 전환, 표시 번호의 PostgreSQL `SEQUENCE` 전환
- CR-008 F1의 나머지(실패한 재개 작업을 같은 라운드에 다시 넣기, `failed → queued`). 재시작 회복만 이번에 구조로 푼다
- 계약·화면·노드·Neo4j 변경

---

## 3. 결정 목록

### 3.1 판단 기준: CR-008 불변식의 PostgreSQL 대응

| 번호 | CR-008 불변식 | SQLite에서 지키는 것 | PostgreSQL에서 지키는 것(이 CR) |
|---|---|---|---|
| I1 | 같은 review_id의 작업은 동시에 돌지 않는다 | `MemoryJobQueue` | `SqlJobQueue`: 꺼내기의 `NOT EXISTS running` + 부분 고유 인덱스 `uq_job_running_review`(G23) |
| I2 | 쓰기 트랜잭션은 시작에서 쓰기 잠금 | `BEGIN IMMEDIATE` | `write_session()`의 첫 문장 `pg_advisory_xact_lock(:key)`(G7) |
| I3 | 체크포인터는 연결 하나를 저장기 잠금으로 직렬화 | `SqliteSaver.lock` | `PostgresSaver.lock`(1.3절, G19) |
| I4 | Neo4j 잠금 순서 고정 | — | 바뀌지 않음 |
| I5 | 같이 쓰는 객체는 불변이거나 잠금 | 6.5절 표 | `SqlJobQueue`의 지역 상태는 `threading.Condition` 하나(G24) |
| I6 | processing으로 바꾸는 쪽은 하나 | 조건부 전이 | 그대로(조건부 UPDATE는 방언 공통) |
| **I7(새)** | 읽기 트랜잭션 하나는 스냅샷 하나 | WAL 읽기 트랜잭션 | REPEATABLE READ READ ONLY(G8) |
| **I8(새)** | 작업 행이 processing 소유의 정본이다(웹 경로). 회수는 다른 인스턴스의 행만 하고, 임대를 잃은 작업자는 다음 펜스 지점에서 아무것도 쓰지 않고 포기한다 | (해당 없음, 메모리 큐) | 인스턴스 표지·임대·하트비트·자기 펜싱·포기(G24·G25·G42), CLI 넘겨받기(G27 ③) |

### 3.2 결정 표

| 번호 | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| **범위** | | | |
| G1 | **이번 범위는 M1(운영 DB)·M2(체크포인터)·M3(영속 작업 큐)다. M4·M5는 넣지 않는다.** 이음매(G37)만 남긴다 | 사용자 결정은 'PostgreSQL 바로'이고 다중 프로세스·외부 연동 요구는 아직 없다. M3까지가 D6(재시작 유실)·R4(소유자 구별)를 구조로 푸는 최소 단위다. M4는 `fail_stale`·`slot` 자리 수·uvicorn workers 전제를 모두 다시 정해야 해 이 CR을 두 배로 키운다. M5는 받는 쪽(ERP·MES) 계약이 없다 | M1만(재시작 유실이 남는다), M1~M5 한꺼번에(검증 범위가 너무 넓다) |
| G2 | **SQLite는 1급 백엔드로 남는다.** `config.Settings.DATABASE_URL` 기본값은 SQLite 그대로이고(단위 테스트·환경 변수 없는 실행), 개발·운영의 `.env.example`이 PostgreSQL URL을 준다. 단위·gold 테스트(`sqlite://`, 임시 파일), 데모 백엔드(임시 폴더), 평가 target(임시 SQLite), Studio(`.env.studio`)는 SQLite다 | 하드 제약: `pytest -m "not neo4j"`와 gold가 Docker 없이 통과. 같은 SQLAlchemy 모델·같은 `SqlOpsRepo`가 두 방언을 다 돈다(ORM 재작성 없음) | SQLite 제거(테스트에 Docker 필요), 테스트용 가짜 OpsRepo(실제 SQL 경로를 지나지 않는다) |
| G3 | **PostgreSQL 드라이버는 `postgresql+psycopg`(psycopg 3)만.** `Settings`의 검증기가 `DATABASE_URL`·`EVAL_DATABASE_URL`의 방언이 `sqlite` 또는 `postgresql+psycopg`가 아니면 시작을 거부한다(`postgresql://`는 SQLAlchemy가 psycopg2로 해석한다) | psycopg 3은 SQLAlchemy 2.x 표준 드라이버이고 `langgraph-checkpoint-postgres`도 psycopg 3을 쓴다. 드라이버 하나로 두 쪽이 같은 libpq·같은 연결 옵션을 쓴다 | psycopg2(유지 보수 모드, 체크포인터와 드라이버가 둘), asyncpg(비동기 전용) |
| G4 | **의존성과 판**(2주 이상 지난 판 중 최신, 잠긴 판과 호환. 1.3절): 본 의존성 `psycopg[binary]==3.3.6`(2026-09-18), `psycopg-pool==3.3.3`(2026-09-22), `langgraph-checkpoint-postgres==3.2.0`(2026-10-14), `alembic==1.20.0`(2026-09-11). 개발 `testcontainers[neo4j,postgres]==4.15.0`(판 그대로). 함께 들어오는 것: `psycopg-binary 3.3.6`, `mako 1.4.3`(2026-09-22), `markupsafe 3.0.4`(2026-10-02). `langgraph-checkpoint-sqlite==3.1.2`는 남긴다(SQLite 경로) | 제외한 더 새 판: `alembic 1.20.1`(10-22), PostgreSQL `langgraph-checkpoint-postgres`는 3.2.0이 최신이고 19일 지났다. 3.2.0이 회귀 테스트(7절 U2)에서 문제가 있으면 같은 의존 범위의 3.1.3(10-12)으로 내린다. C9-U0이 `uv add` 뒤 `uv.lock` 차이가 위 패키지뿐인지 확인한다(다른 잠긴 판이 바뀌면 멈추고 보고) | 판을 범위로(`>=`) 두기(재현성), `psycopg[c]`(Windows 빌드 도구 필요) |
| G5 | **Compose**: 서비스 `postgres`(운영)·`postgres-eval`(평가), 이미지 **`postgres:18.4-bookworm`**(18.4는 2026-08 배포. 18.6은 10-26 배포라 2주가 안 돼 제외, F8), 포트는 `127.0.0.1:${POSTGRES_PORT:-5432}:5432`·`127.0.0.1:${POSTGRES_EVAL_PORT:-5433}:5432`, **이름 있는 볼륨** `registry-postgres`·`registry-postgres-eval`(`/var/lib/postgresql`), `POSTGRES_INITDB_ARGS="--encoding=UTF8 --locale-provider=builtin --locale=C.UTF-8"`, `pg_isready` 상태 확인, 비밀번호는 `${POSTGRES_PASSWORD:?…}`·`${POSTGRES_EVAL_PASSWORD:?…}`(4.5절) | Neo4j와 같은 방식(태그 고정, 루프백만, `.env` 비밀번호). Windows Docker Desktop에서 Windows 폴더 바인드 마운트는 PostgreSQL 데이터 폴더의 권한(0700·소유자) 검사에 걸린다. 그래서 Neo4j(`./data/neo4j`)와 달리 이름 있는 볼륨을 쓴다. PostgreSQL 18 이미지는 데이터 폴더가 `/var/lib/postgresql/18/docker`이고 볼륨 지점이 `/var/lib/postgresql`이다(구현 때 이미지 문서로 확인, C9-U0 완료 기준). 정렬 규칙은 G14 | 바인드 마운트 `./data/postgres`(Windows 권한 문제), 태그 `postgres:18`(고정 아님), 5432 고정(로컬 PostgreSQL과 충돌 시 바꿀 길이 없다) |
| G6 | **운영 DB와 체크포인터는 같은 데이터베이스, 다른 스키마.** 운영 표는 `public`(운영 연결의 `options=-c search_path=public`도 명시, db 사소 6), 체크포인터 표는 `langgraph`(체크포인터 연결의 `options=-c search_path=langgraph`). 스키마 `langgraph`는 Alembic 개정이 아니라 `schema.py`의 PostgreSQL 단계가 만든다(v2, G29) | 기본 `search_path`(`"$user", public`)는 사용자 `registry`와 같은 이름의 스키마가 생기면 표 해석이 바뀐다. 컨테이너·백업(`pg_dump` 한 번)·비밀번호가 하나다. 스키마를 나누면 Alembic 비교·이전 도구·평가 초기화가 운영 표만 다루기 쉽다. PostgresSaver의 표 이름에 스키마 한정자가 없어 `search_path`로 옮긴다 | 같은 스키마(Alembic 비교에 체크포인터 표가 섞인다), 다른 데이터베이스(URL·백업이 둘) |
| **M1 운영 DB** | | | |
| G7 | **PostgreSQL 쓰기 직렬화 = `BEGIN IMMEDIATE`의 대응.** `write_session()`이 트랜잭션을 연 직후 첫 문장으로 `SELECT pg_advisory_xact_lock(:key)`(키는 상수 `OPS_WRITE_LOCK_KEY`, 바인드 인자)를 낸다. 잠금은 커밋·롤백에서 풀린다. 쓰기 트랜잭션의 격리 수준은 **READ COMMITTED여야 한다**(v2, 25 R4): REPEATABLE READ면 스냅샷이 잠금 문장 시작(잠금 대기 전)에 잡혀, 잠금을 얻은 뒤에도 앞 쓰기 트랜잭션의 커밋을 보지 못해 '하나씩 쓰기'가 '옛 값으로 하나씩 쓰기'가 된다. READ COMMITTED는 잠금 뒤 문장마다 새 스냅샷이다. 저장점(`insert_or_ignore`)은 begin 이벤트를 다시 부르지 않아 잠금은 트랜잭션마다 한 번이다. 테스트: 쓰기 세션의 `SHOW transaction_isolation`이 `read committed`, 읽기 세션이 `repeatable read`(읽기 엔진 옵션이 같은 풀의 쓰기 연결로 새지 않음) | CR-008 U1~B2-FIX의 정확성 논증은 모두 '쓰기 트랜잭션은 하나씩'(I2) 위에 서 있다. 같은 잠금을 DB 수준에서 걸면 그 논증이 **고칠 것 없이** 그대로 성립한다: 저장분 세 메서드, `record_payload`의 `merge`(SELECT 뒤 INSERT), `upsert_evidence`의 읽고-추가, 표시 번호, `new_part_event.id` 발급 순서 = 커밋 순서(시퀀스는 발급 순서라 잠금이 없으면 '늦게 커밋된 작은 id'가 생긴다. CR-008 M3·PRD:1328 (c)). CLI 프로세스도 같은 DB 잠금을 지난다(프로세스 사이). 쓰기 트랜잭션은 밀리초 단위이고 지금 규모(작업 스레드 ≤ 4, 사람 승인 속도)에서는 병목이 아니다(SQLite에서 이미 그렇다). 기다림 한계는 `lock_timeout`(G9)으로 busy_timeout 5초와 같게 둔다 | 행 잠금만(READ COMMITTED + `FOR UPDATE`: 모든 읽고-쓰기 메서드를 다시 감사해야 하고 워터마크를 따로 고쳐야 한다. F1에서 완화), SERIALIZABLE(직렬화 실패 40001 재시도를 모든 쓰기에 넣어야 한다), `LOCK TABLE`(표마다 잠금 순서 문제) |
| G8 | **PostgreSQL 읽기 = REPEATABLE READ + READ ONLY.** 읽기 엔진 실행 옵션 `isolation_level="REPEATABLE READ"`, `postgresql_readonly=True`. CR-008 U1b의 문장 검사(`_refuse_writes_on_read`)는 그대로 두고 허용 낱말에 `SHOW`를 더한다 | SQLite WAL 읽기 트랜잭션은 스냅샷 하나다(I7). READ COMMITTED는 문장마다 스냅샷이라 '한 읽기 세션 = 한 스냅샷'에 기대는 곳이 어긋난다. 그 가정을 쓰는 곳: 목록의 '개수와 쪽'(`list_documents`·`list_review_queue`), CR-004 결정 이력(`review_history_rows`, B2-FIX가 '한 읽기 트랜잭션'으로 모은 것), CR-007 버전 열람의 운영 DB 쪽 읽기, **CR-010 목록의 page + last_decisions**(CR-010 DB 검토 R1). 이 목록을 PRD #ops-db '동시성 규칙'에 적어, 새 읽기 메서드가 같은 가정을 써도 PostgreSQL에서 성립함을 밝힌다. 읽기 전용 REPEATABLE READ는 직렬화 실패가 나지 않는다. READ ONLY는 U1b가 남긴 한계(`nextval` 같은 함수 부수 효과)를 DB가 막는다 | READ COMMITTED 그대로(스냅샷 의미가 바뀐다), 문장 검사만(함수 부수 효과를 못 막는다) |
| G9 | **연결 옵션**(설정 `postgres`, 4.4절): `lock_timeout`(5000ms, busy_timeout과 같은 뜻), `statement_timeout`(30000ms), `idle_in_transaction_session_timeout`(60000ms), `application_name`(`registry-api`·`registry-cli`·`registry-eval`·`registry-migrate`), `search_path=public`. psycopg 연결 인자 `options`로 넘긴다. **긴 명령의 예외**(v2, db R2): `migrate schema`·`migrate ops-db`·`migrate checkpoints`·`eval prepare`의 PostgreSQL 단계는 `application_name=registry-migrate`로 따로 연 연결에서, 트랜잭션 첫머리에 고정 문장 `SET LOCAL statement_timeout = 0`·`SET LOCAL idle_in_transaction_session_timeout = 0`을 낸다(`lock_timeout`은 유지). 그래서 원본 읽기·해시 계산 동안의 idle in transaction, 큰 인덱스 생성이 시한에 끊기지 않는다. **`SET LOCAL`은 트랜잭션 블록 안에서만 먹는다**(자동 커밋 연결에서는 경고만 내고 무시된다, db v2 R1). 그래서 체크포인터 `setup()`을 부르는 자동 커밋 연결은 **시한 옵션(`statement_timeout`·`idle_in_transaction_session_timeout`)을 넣지 않고 연다**(`lock_timeout`·`application_name=registry-migrate`·`search_path=langgraph`만). **연결 옵션 묶음은 셋**이고 `dburl.py` 한 곳이 만든다(C9-U0 범위): ⓐ 운영(`search_path=public` + 시한 셋) ⓑ 체크포인터 실행(G19, `search_path=langgraph` + 시한 셋) ⓒ setup(`search_path=langgraph`, 시한 없음) | 쓰기 잠금 대기는 SQLite와 같은 5초에서 실패해야 같은 오류 경로(요청 실패·작업 failed)를 탄다. 새 나간 트랜잭션(버그)이 잠금을 쥔 채 남지 않게 한다. 운영 관찰(`pg_stat_activity`)에서 누구의 연결인지 보인다 | 기본값(무한 대기, 교착 같은 증상), 코드 상수(매직 넘버) |
| G10 | **풀 크기**(설정 `postgres`): SQLAlchemy `pool_size` 5, `max_overflow` 10, **`pool_timeout_seconds` 10**(v2, db R7: `lock_timeout` 5초보다 조금 크게), `pool_pre_ping` 참. CLI 조립은 `cli_pool_size` 2(`max_overflow` 0, v2, db 사소 8: CLI는 스레드 하나). 체크포인터 psycopg 풀 `checkpointer_pool_size` 2(min 1). PostgreSQL 쪽 `max_connections` 기본 100 | 지금 SQLite QueuePool 기본(5+10)과 같은 값이라 동작이 같다(CR-008 R2). 세션은 메서드 안에서만 열고 닫으며, 쓰기는 G7로 하나씩이라 15개면 충분하다. 쓰기 세션은 연결을 쥔 채 advisory 잠금을 최대 5초 기다리므로, 쓰기가 몰리면 풀 15개가 모두 대기 연결이 되어 **읽기까지** 풀을 기다린다(db R7). 그 기다림이 30초가 아니라 10초에서 끝나게 해 요청 하나의 최악 지연을 줄인다. FastAPI 요청 스레드 풀(40)이 풀(15)보다 크다는 점(25 S2)과 함께 운영 문서에 `pg_stat_activity`의 `wait_event = 'advisory'`와 풀 대기 로그를 관찰 항목으로 적는다. 서버 15 + 체크포인터 2 + CLI 몇 개(각 2) < 100. 체크포인터는 저장기 잠금으로 연결을 하나씩만 쓰므로(1.3절) 2는 끊긴 연결 교체 여유다. `SqlOpsRepo(url, pg=settings.postgres)`로 받고, CLI의 직접 생성(S29)은 `context.ops_repo(settings)` 하나로 모은다 | 작업 스레드 수 기준 계산(요청 스레드 풀 40과 겹친다), 무한 overflow |
| G11 | **스키마 관리: PostgreSQL은 Alembic만, SQLite는 지금 방식.** ① PostgreSQL: `src/registry/migrations/`(Alembic, 프로그램으로 `Config` 구성, `alembic.ini` 없음). 기준 개정 `0001_baseline`은 **지금 스키마 그대로**(표 12개, 모든 인덱스·고유 제약·외래 키, `_ADD_INDEXES`·`_UNIQUE_INDEXES`의 인덱스 포함)다. **개정에는 방언 분기가 없다**(v2, 25 R5 = db D2: SQLite가 모르는 `CREATE SCHEMA`는 개정에서 빼고 `schema.py`로 옮겼다). `0002_job`이 작업 표(G20). `env.py`는 SQLite일 때 `render_as_batch=True`이고, 개정 작성 규칙은 '표 변경은 `op.batch_alter_table`'이다(v2, db R3: SQLite는 `ALTER TABLE`로 제약 추가·열 변경을 못 한다). `SqlOpsRepo`는 PostgreSQL에서 `create_all`·`_add_missing_columns`·`_ensure_unique_indexes`를 **하지 않고** `alembic_version`이 코드의 `migrations.HEAD`와 같은지, 그리고 DB 로캘이 `pg_database.datlocprovider = 'b'`·`datlocale = 'C.UTF-8'`인지 확인만 한다(다르면 `SchemaOutdated`: '`registry migrate schema --apply`를 먼저' 또는 '볼륨을 G5 initdb 인자로 다시 만든다'. v2, db R4: `POSTGRES_INITDB_ARGS`는 볼륨을 처음 만들 때만 먹어서 기존 볼륨은 조용히 기본 로캘일 수 있다. `registry ping`도 같은 확인을 한다). ② SQLite: `create_all` + 고정 DDL 표 그대로. ③ **어긋남 검사**: 단위 테스트가 임시 SQLite 파일에 Alembic `upgrade head`를 돌린 스키마와 `create_all` 스키마를 `alembic.autogenerate.compare_metadata`로 비교해 차이가 없음을 본다(Docker 없음). 같은 검사를 PostgreSQL에서도(`postgres` 마커). 차이 허용 목록은 `_UNIQUE_INDEXES` 두 인덱스(모델 밖, CR-008 P20)와 표지 표 `registry_ops_marker`·`registry_eval_marker`(Alembic 밖, G32)뿐이다. `compare_metadata`는 부분 인덱스의 `WHERE`를 비교하지 않으므로 별도 테스트가 `pg_indexes.indexdef`(PostgreSQL)·`sqlite_master.sql`(SQLite)에 `uq_job_running_review`·`uq_job_action`의 조건이 들어 있음을 본다(v2, db R3). ④ 개정의 `downgrade()`는 `NotImplementedError`(되돌리기는 백업 복원) | P16 권고(사용자 승인). 운영 DB는 이력이 필요하고 Alembic은 SQLAlchemy 모델과 같은 곳에서 나온다. SQLite 런타임까지 Alembic으로 바꾸면 기존 개발 파일(`alembic_version` 없음)의 stamp 경로와 메모리 DB 처리가 늘어 이번 위험을 키운다(F2). 어긋남 검사가 '모델만 고치고 개정을 빠뜨림'을 Docker 없이 잡는다. 시작 때 자동 업그레이드는 하지 않는다(여러 프로세스가 동시에 올리는 경합, 운영자가 모르는 스키마 변경) | 계속 `create_all` + 고정 DDL(P16 대안: 이력 없음), SQLite도 Alembic(F2), 앱 시작 때 자동 `upgrade` |
| G12 | **열 형 그대로**: JSON 열은 `JSON`(PostgreSQL `json`, JSONB 아님), 시각 열은 ISO 문자열(TEXT), 정수는 `Integer`, `new_part_event.id`는 `SERIAL`(시퀀스 CACHE 1, 기본값). 기준 개정이 이 형을 그대로 만든다 | SQL에서 JSON 연산자를 쓰지 않는다(PRD #ops-db). `json`은 원문 그대로 저장해 '담당자가 본 화면'(payload)의 감사 기록이 바이트 단위로 남고, JSONB와 달리 문자열의 `\u0000` 이스케이프를 거부하지 않는다(G15). 시각 열을 바꾸면 비교·정렬 코드 감사가 필요하다(F3). CACHE 1은 PRD:1259의 전제이고 테스트로 고정한다 | `JSON().with_variant(JSONB)`(CR-008 M1 표의 제안. 쓸 곳이 없고 NUL·키 순서가 달라진다), `timestamptz` 지금 전환 |
| G13 | **외래 키는 그대로 두고 차이를 드러낸다.** SQLite는 외래 키를 강제하지 않고(S6) PostgreSQL은 강제한다. `tests/postgres/test_ops_contract_pg.py`가 운영 DB 쓰기 경로를 PostgreSQL에서 돌려 부모 없는 쓰기를 찾는다. 이전 도구는 고아 행이 있으면 거부하고 보고한다(G30) **삭제 순서**: PostgreSQL만 외래 키를 강제하므로 부모 행을 지우는 쓰기는 자식부터 지운다(`review_payload`·`ontology_proposal`(CR-010의 새 표도 부모를 가리키면 같다) → `review_task` → `source_doc`). 외래 키에 `ON DELETE CASCADE`를 두지 않는다. 지금 코드에는 부모 행을 지우는 경로가 없다(`draft_edit` 삭제는 외래 키가 없다). 이전 도구는 `Base.metadata.sorted_tables` 순서로 부모부터 넣고, 평가·테스트 초기화는 `DROP SCHEMA … CASCADE`라 순서와 무관하다. 표를 비우는 새 코드(테스트 픽스처 포함)는 `reversed(sorted_tables)` 순서를 쓴다 | 운영 경로(업로드 → 검토 건 → payload)는 부모를 먼저 쓴다(`register_upload`). `record_payload`의 'review_task가 없는 실행(Studio)'(ops_repo.py:204)은 Studio가 SQLite에 남으므로(G33) 운영 경로가 아니다. 외래 키를 지우면 PostgreSQL이 주는 정합 검사를 버린다 | 외래 키 제거, SQLite에 `PRAGMA foreign_keys=ON`(기존 테스트가 부모 없이 쓰는 곳이 깨질 수 있어 이번 범위 밖, F4) |
| G14 | **정렬 규칙은 바이트(코드 포인트) 순서.** 데이터베이스를 builtin 공급자 `C.UTF-8`로 만든다(G5의 initdb 인자, 테스트 컨테이너도 같은 인자). 테스트가 `pg_database.datlocprovider = 'b'`와, 대소문자·한글·숫자·`-`·`:`가 섞인 문자열의 `ORDER BY`가 SQLite와 같음을 본다. 실행 중 확인은 G11 ①(v2, db R4). **NULL 정렬도 방언 차이다**(SQLite는 ASC에서 NULL이 처음, PostgreSQL은 마지막): 지금 `ORDER BY` 열은 모두 NULL이 없다(`stores/ops_repo.py:922-1559`의 order_by 전수, db 확인). 규칙(G38에 더함): 새 쿼리의 정렬 키는 NOT NULL 열이거나 `nulls_first()`·`nulls_last()`를 명시한다 | SQLite의 `ORDER BY`는 바이트 순서다. 목록 정렬(`uploaded_at`·ULID·`relative_path`)이 방언에 따라 달라지면 쪽 나눔과 동점 규칙(B2-FIX-B)이 어긋난다. glibc `en_US.UTF-8`은 문장 부호를 1단계에서 무시한다 | 기본 로캘(이미지마다 다르다), 열마다 `COLLATE "C"`(모델·개정이 지저분해진다) |
| G15 | **NUL과 길이**: PostgreSQL은 TEXT·VARCHAR에 NUL(0x00)을 받지 않고 `String(n)` 길이를 강제한다(SQLite는 둘 다 받는다). **조용히 바꾸지 않는다**(원칙 4: 근거 값을 고치지 않는다). 그런 값을 쓰는 운영 DB 쓰기는 `DataError`로 실패하고, 노드 오류면 일시 오류가 아니므로 재시도 없이 검토 건이 failed(사유는 예외 이름과 메시지)다. 이전 도구의 dry run은 열마다 최대 길이 초과·NUL 포함 행을 보고하고 `--apply`를 거부한다. 업로드 단계에서 NUL이 든 md·txt를 미리 거절할지는 후속(F9, 질문 Q6) | 조용한 손실·변형보다 이유가 남는 실패가 낫다. xlsx는 XML이라 NUL을 담을 수 없고, 파일 이름·CLI 인자에도 NUL이 없다. 남는 경로는 md·txt 본문과 웹 폼 문자열이다. 지금 정의된 길이(ULID 26, 품번 32, 상태 16 등)는 실제 값보다 여유가 있다 | ops_repo에서 NUL 제거·`U+FFFD` 치환(근거 변형), 모든 `String(n)`을 `Text`로(스키마 변경) |
| G16 | **표시 번호 발급은 그대로**: `id_sequence` 행 + `with_for_update` + 첫 행 `IntegrityError` 한 번 재시도 + 고유 인덱스 둘. 기준 개정은 `id_sequence` 행을 미리 넣지 않는다 | G7 아래에서 SQLite와 같은 코드가 같은 결과다. 표시 번호를 PostgreSQL `SEQUENCE`로 바꾸면 SQLite와 코드가 갈린다(CR-008 M1 표와 같은 판단) | `SEQUENCE`, 초기 행 시드 |
| G17 | **방언 분기는 조립 지점에만.** 방언을 보는 곳은 `registry/dburl.py`(판별·연결 문자열·가린 URL), `SqlOpsRepo._create_engines`(엔진 설정), `context.py`(체크포인터·작업 큐 선택), `registry/schema.py`(Alembic, 스키마 `langgraph`, 체크포인터 `setup()`, 표지 표)뿐이다. Alembic 개정 파일(`migrations/versions/`)은 방언을 보지 않는다(v2). 운영 DB 메서드는 방언을 보지 않는다(8.4절 규칙 1~4 그대로). 정적 테스트: `stores/`의 SQLAlchemy 파일 목록(S38)에 새 파일(`job_store.py`·`ops_db_migration.py`·`eval_ops_db.py`)을 더하고, `get_backend_name`·`dialect.name`이 위 파일 밖에 없음을 본다 | 원칙 1('이름으로 분기하지 않는다')의 저장소판. 메서드 안의 방언 분기는 한쪽 경로만 테스트되는 코드를 만든다 | 메서드별 `if dialect == "postgresql"` |
| **M2 체크포인터** | | | |
| G18 | **체크포인터를 여는 곳은 `context.open_graph_at(location)` 하나.** `location: Path \| PgCheckpointLocation`이고 `Path`면 SqliteSaver(지금 그대로), `PgCheckpointLocation(conninfo, pool_size)`면 PostgresSaver. `open_graph(settings)`가 `checkpoint_location(settings)`(운영 DB가 PostgreSQL이면 같은 DB의 `langgraph` 스키마, 아니면 `CHECKPOINTS_PATH`)로 부른다. API 실행기(`build_backend().open_graph`), CLI `_pipeline`·`_backend`, 데모(임시 폴더 경로)가 모두 이 둘만 쓴다. 체크포인터 위치를 따로 정하는 환경 변수는 두지 않는다 | CR-008 P13이 만든 '교체 지점 하나'를 그대로 쓴다. 운영 DB와 체크포인터가 다른 DB를 가리키는 조합(한쪽만 이전 등)을 구조로 없앤다 | `CHECKPOINTER_URL` 환경 변수(CR-008 M2 제안. 조합이 늘고 eval·Studio 분리 규칙이 둘이 된다) |
| G19 | **PostgresSaver 수명**: `ConnectionPool(conninfo, min_size=1, max_size=checkpointer_pool_size, kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row, "options": "-c search_path=langgraph …"}, check=ConnectionPool.check_connection, open=True)`로 열고 `PostgresSaver(pool)` 하나를 실행기 작업 스레드가 같이 쓴다(P5와 같은 모양). **`setup()`은 앱 시작이 아니라 `registry migrate schema --apply`에서만** 부른다. 순서는 'Alembic 트랜잭션 커밋 → 연결 반환 → 자동 커밋 연결로 `CREATE SCHEMA IF NOT EXISTS langgraph` → **체크포인터 연결 인자(`search_path=langgraph`, `autocommit`, `prepare_threshold=0`, `dict_row`, 시한 없음, G9 ⓒ)로 연 별도 연결**에서 `setup()` → `langgraph` 인덱스의 `pg_index.indisvalid` 확인'이다(v2.1, db v2 D1·R1: 표 이름에 스키마 한정자가 없어 `search_path=public` 연결로 부르면 체크포인터 표가 `public`에 생긴다. 시한에 끊긴 `CREATE INDEX CONCURRENTLY`는 INVALID 인덱스를 남기고 `IF NOT EXISTS`가 다음 실행에서 건너뛴다)(v2, 25 R5 = db D2·R2: `setup()`의 `CREATE INDEX CONCURRENTLY`는 같은 DB의 다른 열린 트랜잭션이 끝나기를 기다리므로, 같은 프로세스가 Alembic 트랜잭션이나 읽기 세션을 연 채 부르면 멈춘다. 순서 테스트로 고정). `open_graph_at`은 `checkpoint_migrations`의 최대 `v`가 `len(PostgresSaver.MIGRATIONS) - 1`인지 확인하고 아니면 `SchemaOutdated`. 잠금 회귀 테스트(SqliteSaver용 CR-008 P5와 같은 모양): `_cursor()`가 `self.lock` 안에서 돈다. `list()`·`get_state_history` 금지 규칙은 그대로 | 1.3절: PostgresSaver도 저장기 잠금으로 직렬화되므로 P5의 판단(직렬화 비용은 LLM 대기에 비해 무시할 만함)이 같다. `setup()`의 `CREATE INDEX CONCURRENTLY`는 자동 커밋이 필요하고, 여러 프로세스가 동시에 시작하며 부르면 경합한다. 라이브러리를 올릴 때 MIGRATIONS 길이가 바뀌면 시작이 알려 준다 | 연결 하나(`from_conn_string`: 끊기면 되살리지 못한다), 파이프라인 모드(풀과 함께 못 쓴다), 앱 시작 때 `setup()` |
| **M3 영속 작업 큐** | | | |
| G20 | **`SqlJobQueue`가 기존 `JobQueue` Protocol을 구현한다.** 시그니처(`slot`·`take`·`close`·`pending`)는 그대로이고 선언 둘을 더한다: `durable: bool`(속성), `assert_held(job) -> None`(임대를 잃었으면 `LeaseLost`). `done(job)`에 키워드 인자 `abandoned: bool = False`를 더한다(v2, 25 D1·D3: 포기한 작업을 펜스 조건으로 queued로 돌린다, G24). `MemoryJobQueue`는 `durable=False`, `assert_held`는 아무것도 하지 않고 `abandoned`는 보통 `done`과 같다. `Job`에 `job_id: str \| None = None`, `attempt: int = 0`을 더한다(꺼낸 쪽이 채운다). `Job`·`JobKind`·`JobQueue`·`QueueFull`·`QueueClosed`·`MemoryJobQueue`·`LeaseLost`를 중립 위치 **`registry/jobs.py`**로 옮기고 `api/job_queue.py`는 다시 내보내기만 한다(import 경로 유지). 구현 `SqlJobQueue`와 `JobAudit` 구현은 `stores/job_store.py`(행 모델 `JobRow`는 `ops_repo.Base`에 등록해야 하므로 `ops_repo.py` 모델 절에 두고 `job_store.py`가 쓴다) | CR-008 P4가 '그때 Protocol을 고쳐 단다'고 했지만, 넣기를 두 트랜잭션으로 두면(G22) 넣기 시그니처를 바꿀 필요가 없다. 늘어난 선언은 실행기가 영속 큐의 의미(시작 정리, 펜싱, 포기)를 알아야 해서다. `stores/`가 `api/`를 import하지 않게 위치를 옮긴다(CR-008 M3 '위치') | `enqueue(session, job)`로 Protocol 변경(G22 대안), `api/` 안에 둠(층 역전), 포기를 별도 메서드 `abandon`으로(선언이 하나 더 는다) |
| G21 | **대기열 선택은 조립 지점에서 방언으로**: 운영 DB가 PostgreSQL이면 `SqlJobQueue`, SQLite면 `MemoryJobQueue`(지금 그대로). `Backend.make_queue: Callable[[int], JobQueue]`(max_queue를 받는다)로 넘기고 `Runner(..., queue=…)`가 받는다(기본값 `MemoryJobQueue`, 테스트·데모 그대로). `SqlJobQueue` 자체는 방언 공통 SQL이라 **단위 테스트가 임시 SQLite 파일로 임대·회수·펜싱 논리를 Docker 없이 확인**하고, `SKIP LOCKED` 경합만 `postgres` 마커로 본다 | 단위·gold·부하 확인(`tests/load`)의 실행기 동작을 바꾸지 않는다. SQLite 운영에서 영속 큐를 켜면 폴링 쓰기가 SQLite 쓰기 잠금과 다투므로 지금은 켜지 않는다(F5) | settings 키 `api.job_queue`(설정 조합이 늘고 'SQLite + 영속'을 검증해야 한다) |
| G22 | **넣기는 두 트랜잭션: '처리 중' 진입(트랜잭션 1) → 작업 행 INSERT(트랜잭션 2).** 지금의 `requests.process`·`resume`·`proposals` 흐름(자리 → 조건부 전이 → `submit`)을 그대로 쓰고, 영속 큐의 `submit`이 작업 행을 쓴다. `submit`이 실패하면 B2-FIX의 `_submit_claimed`가 진입을 되돌린다(지금 그대로). **두 커밋 사이에서 프로세스가 죽은 틈**(v2, 25 D2)은 셋으로 남을 수 있다: 작업 행 없는 processing 검토 건, 작업 행 없는 queued `api_action`(재개), 작업 행 없는 queued 제안(A-17). 처리: ① 검사 12는 영속 큐에서 '살아 있는 작업 행이 없는 processing' **하나로** 판정한다(`api_action`이 queued여도 살아 있다는 증거가 아니다, G27) ② 시작 정리(G26)가 '살아 있는 작업 행이 없는 queued·running 제안'을 `failed(server_restarted)`로, '살아 있는 작업 행이 없는 queued·running `api_action`'을 failed로 바꾼다. 테스트: 두 커밋 사이에서 넣기를 실패시키는 가짜로 검사 12 출력과 재시작 뒤 제안·작업 failed를 본다 | CR-008 M3은 '한 트랜잭션'을 계획했지만 그러려면 `OpsRepo.create_action`·`take_draft_edits_into_action`·`transition_review_task`(또는 `service.claim_review`)와 `ProposalStore`의 요청 메서드 넷에 '작업 행' 인자를 더해야 한다(Protocol 변경 넷). 남는 틈은 두 커밋 사이(밀리초)에 프로세스가 죽는 경우뿐이고, ①②로 보이고 정리된다(슈퍼바이저 Q2 동의 조건) | 한 트랜잭션(Protocol 넷 변경), 작업 행 먼저 넣고 진입(진입에 지면 작업 행을 지워야 한다) |
| G23 | **꺼내기 문장**(쓰기 세션 하나, G7 잠금 아래): ① 회수(G25) ② `UPDATE job SET status='running', claimed_by=:me, claimed_at=:now, heartbeat_at=:now, attempts=attempts+1, updated_at=:now WHERE job_id = (SELECT j.job_id FROM job j WHERE j.status='queued' AND NOT EXISTS (SELECT 1 FROM job r WHERE r.review_id=j.review_id AND r.status='running') ORDER BY j.created_at, j.job_id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING …`. SQLAlchemy Core(`with_for_update(skip_locked=True)`, `update().returning()`)로 쓰고 문자열을 조립하지 않는다. SQLite에서는 `FOR UPDATE`가 생략되고 `RETURNING`(SQLite 3.35+, 지금 3.49.1)이 돈다. 부분 고유 인덱스 `uq_job_running_review ON job(review_id) WHERE status='running'`(모델 `Index(..., unique=True, postgresql_where=…, sqlite_where=…)`)과 `uq_job_action ON job(action_id) WHERE action_id IS NOT NULL`이 방어선이다. **사전 검사**(v2, 25 D4 = db D1): 쓰기 잠금을 잡기 전에 읽기 세션으로 `EXISTS(status='queued') OR EXISTS(status='running' AND claimed_by <> :me AND heartbeat_at < :now − lease)`를 본다. 둘 다 거짓이면 쓰기 잠금을 잡지 않는다 | P3(검토 건별 직렬, 넣은 순서)의 SQL판이고 `MemoryJobQueue._pop_ready`와 같은 결과다. G7 아래에서는 `SKIP LOCKED`·부분 고유 인덱스가 겹칠 일이 없지만 M4(G7 완화 뒤)를 위한 이음매로 남긴다. 사전 검사가 queued만 보면 재시작 직후의 흔한 모양(남은 작업이 모두 running, queued 0)에서 회수가 영원히 돌지 않는다. 사전 검사의 비용은 `ix_job_queued`와 running 행 몇 개다 | `SELECT` 뒤 Python에서 고르기(두 문장), 고유 인덱스 없이, 사전 검사 없이 매번 쓰기 잠금(빈 폴링이 쓰기와 다툰다) |
| G24 | **임대·하트비트·자기 펜싱.** ① **인스턴스**: `claimed_by = "{호스트 앞 63자}:{pid}:{인스턴스 ULID}"`. 인스턴스 ULID는 `SqlJobQueue`를 만들 때(프로세스 시작마다) 새로 만든다. 그래서 같은 호스트에서 다시 시작한 서버도 **다른 인스턴스**다(v2, 25 D1). `claimed_by`는 `String(120)`이고 호스트를 63자로 자르면 넘지 않는다(db 사소 1). ② **하트비트**: 스레드 하나(`registry-job-heartbeat`)가 `job.heartbeat_seconds`마다 이 인스턴스가 쥔 작업마다 `UPDATE job SET heartbeat_at=:now WHERE job_id=:id AND claimed_by=:me AND attempts=:n AND status='running'`을 낸다. `rowcount == 0`이면 그 작업을 '잃음'으로 표시한다. 예외(`lock_timeout`·연결 끊김)는 **그 회차의 실패로만** 세고 스레드를 죽이지 않는다(v2, db R1). 성공 시각은 작업마다 **단조 시계와 벽시계 둘 다** 기억한다. DB의 `heartbeat_at`은 벽시계 ISO 문자열(`isoformat(timespec="microseconds")`, 고정 폭, 기존 `_now()`의 초 단위 값과 섞어 비교하지 않는다, db 사소 3)이다. 주입 시계는 둘(단조·벽)이다. **오래 걸리는 노드는 갱신하지 않는다**(v2.1, db 사소 2): 작업자가 `fence` 때마다 '현재 노드 시작 시각'을 알리고, 하트비트는 현재 노드가 시작한 지 `node_budget + safety_seconds`를 넘긴 작업의 `heartbeat_at`을 갱신하지 않는다(경고 로그). 그러면 시한 없는 호출에 걸린 자기 작업도 임대가 끝나 검사 13이 보고하고 다음 재시작이 회수한다. ③ **자기 펜싱**: `assert_held(job)`는 ⓐ '잃음'이거나 ⓑ **경과 = max(단조 경과, 벽시계 경과)**(v2.1, 25 R1: Linux `CLOCK_MONOTONIC`은 절전 시간을 세지 않고, 벽시계는 NTP로 뒤로 갈 수 있어 둘 중 큰 값이 둘 다를 덮는다) `≥ lease_seconds − node_budget − safety_seconds`이거나 ⓒ **DB에서 작업 행을 한 번 읽어** 소유가 아니면(v2.1, db D2(b)·슈퍼바이저 결정: `SELECT 1 FROM job WHERE job_id=:id AND claimed_by=:me AND attempts=:n AND status='running'`, 읽기 세션 하나. 프로세스 안 상태만 믿지 않는다) `LeaseLost`. 노드 경계마다 읽기 한 번이라 비용이 작다. ⓒ 덕에 넘겨받기·회수 뒤의 틈이 '진행 중인 노드 하나'로 줄어든다. ④ `node_budget = llm.request_timeout × retry.max_attempts + Σ retry 대기`(지금 60×3 + 1 + 2 = 183초). 이 식은 '노드 실행 한 번 = LLM 호출 최대 한 번'을 가정한다(v2, 25 S1). 가정은 테스트로 고정한다(가짜 LLM이 노드 실행마다 호출 수를 세어 1 이하). 노드 실행 시간이 `node_budget`을 넘으면 경고 로그를 남겨 값 조정의 근거로 삼는다(db R1). ⑤ **여유** `job.safety_seconds`(60): Neo4j 읽기·쓰기, 운영 DB `lock_timeout`, 파서처럼 LLM 밖의 노드 시간이다. 설정 검증기: `lease_seconds > node_budget + safety_seconds + 2 × heartbeat_seconds`(지금 300 > 183 + 60 + 30 = 273). ⑥ `done(job)`은 같은 펜스 조건으로 `status='done'`을 쓰고, 지면 경고만(결과는 이미 운영 DB에 있다). `done(job, abandoned=True)`는 같은 펜스 조건 아래에서 **회수와 같은 순수 함수** `job_recovery.next_state(attempts, max_attempts)`로 다음 상태를 정한다(v2.1, db R2): 상한 안이면 `running → queued`(`claimed_by` 비움, `attempts` 유지), 상한이면 `failed(error='lease_abandoned')`이고 그 뒤 결과 정리를 G25 ③과 같은 순서로 부른다. 펜스에 지면(다른 인스턴스가 이미 가져갔거나 CLI가 넘겨받음) 아무것도 하지 않는다 | CR-008 M3 '임대 펜싱'([db] B1)의 구체화. 노드 중간에서는 멈출 수 없으므로 '다음 노드를 끝낼 시간이 임대 안에 남지 않으면 시작하지 않는다'가 시간 조건이고, LLM 밖의 시간을 `safety_seconds`가 덮는다. 시간 조건만으로는 넘겨받기(임대가 살아 있던 작업)나 시계가 덜 센 경우를 못 막으므로 DB 소유 확인을 함께 둔다. 포기가 상한을 보지 않으면 하트비트가 계속 실패하는 환경에서 포기 → 다시 꺼냄이 끝없이 돈다(db R2). 그래프 쓰기 노드는 멱등이라 노드 하나를 다시 돌려도 같다. 하나의 프로세스(M4 밖)라 벽시계는 하나다. 다중 호스트(M4)는 DB 시계로 바꾼다(F6) | 펜싱 없음(절전 뒤 같은 thread에 그래프 둘), 결과 쓰기 전체를 펜스 트랜잭션으로(모든 service 쓰기에 인자가 는다), DB `now()`(SQLite·PostgreSQL 형식이 달라 단위 테스트가 어렵다), 단조 시계만(v2: Linux 절전 누락), 프로세스 안 상태만(v2: 넘겨받기 뒤 최대 하트비트 한 주기의 틈) |
| G25 | **회수와 다시 돌리기.** ① **회수 대상은 다른 인스턴스의 행뿐이다**(v2, 25 D1): `status='running' AND claimed_by <> :me AND heartbeat_at < :now − lease_seconds`. 프로세스 하나(G1)에서 자기 인스턴스의 running은 회수하지 않는다. 프로세스가 절전·정지 뒤 깨어날 때 하트비트·작업 스레드·꺼내기 루프의 재개 순서가 정해져 있지 않아, 자기 작업을 회수하면 옛 작업 스레드가 진행 중이던 노드를 마치고 쓰는 동안 같은 thread가 다시 시작될 수 있기 때문이다. 자기 작업이 임대를 넘었으면 하트비트가 '잃음'으로만 표시하고, 작업 스레드가 다음 펜스 지점에서 `LeaseLost` → `done(abandoned=True)`로 queued로 돌린 뒤에야 다시 꺼낼 수 있다. 자기 작업이 정말 멈춘 채 남았다면(G24 ② 오래 걸리는 노드는 갱신하지 않음) 다음 재시작(새 인스턴스)이 회수하고, 그 전까지 검사 13이 보고한다. ② 회수 행의 다음 상태는 순수 함수 `job_recovery.next_state(attempts, max_attempts)`(포기와 같은 함수, G24 ⑥): 상한 안이면 `queued`(`claimed_by` 비움, `attempts` 유지), 상한이면 `failed`(`error='lease_expired'`). ③ **결과 정리는 회수 트랜잭션 밖에서 한다**(v2, 25 R1): 회수는 꺼내기의 쓰기 세션(G7 잠금 보유) 안이라, 그 안에서 `transition_review_task`·`update_action`·제안 `transition`(각자 `write_session`)을 부르면 같은 advisory 잠금을 기다리다 5초에 실패한다(5.1절 '중첩 쓰기'). 순서: 회수 커밋 → failed가 된 작업마다 정리(파이프라인: `transition_review_task(from_={"processing"}, to="failed", failed_reason="job_attempts_exhausted")`, 재개 작업이면 `api_action` failed, propose면 제안 `running → failed(server_restarted)`. 모두 조건부·멱등) → 정리 실패는 로그와 검사 13(작업 failed인데 검토 건이 아직 processing)이 보고. ④ 다시 꺼낸 작업(`attempt > 1`)의 실행은 순수 함수 `job_recovery.plan(kind, facts)`가 정한다: `start` → 체크포인트에 thread가 있으면 `retry`, 없으면 `start` / 재개(apply·approve·reject·class·recheck) → 그래프가 아직 그 라운드의 review interrupt에서 멈춰 있으면 저장된 재개 값으로 다시 재개, 아니면 `retry`(이미 소비했다) / `retry` → `retry` / `propose` → 다시 돌리지 않고 제안을 `failed(server_restarted)`로(사용자가 다시 요청, 기존 `failed → queued` 전이). **회수된 파이프라인 작업의 진입**(v2.1, 25 S1): 실행 첫머리에 `transition_review_task(from_={"in_review", "processing"}, to="processing")` 조건부 진입을 한다(첫 시도의 stage_review가 interrupt 전에 in_review를 쓴 뒤 죽은 경우). 그러면 `_drive`의 `held`가 `{processing}`으로 맞아 결과 쓰기(`_record_result`의 review_round 등)가 지지 않는다. 진입에 지면(그사이 웹 재개·CLI가 이김) 그 작업은 시작하지 않고 `done`이다. 표본 테스트에 '결과 필드가 갱신된다'를 기대값으로 적는다 | CR-008 M3의 회수 의미를 그대로 따르되, propose는 CR-003 전이 표를 바꾸지 않는다(`running → failed(server_restarted)`는 이미 있는 전이이고 `fail_stale`과 같은 결과다). 옛 작업자가 늦게 결과를 쓰려 하면 제안 전이가 `running`이 아니라 지고(기존 'lost' 경로), 파이프라인은 G24 펜스와 G42가 막는다 | 자기 인스턴스도 회수(절전 시나리오에서 같은 thread에 그래프 둘), propose `running → queued(lease_expired)`(전이 표 변경), 회수 전용 스레드(꺼내기와 같은 트랜잭션이면 충분), 회수 트랜잭션 안에서 정리(중첩 쓰기), 회수 실행에서 진입 없이(결과 쓰기가 진다) |
| G26 | **닫기와 시작 정리.** `SqlJobQueue.close()`는 새 자리를 받지 않고, 기다리는 `take`를 깨워 `None`을 돌려준다(**남은 queued는 비우지 않고 다음 시작으로 넘긴다**). 도는 작업은 실행기가 끝까지 마친다(지금과 같다). `api/app.py` `_lifespan`의 시작 정리(v2, 25 D2): 메모리 큐면 지금처럼 `fail_stale(server_restarted)`. 영속 큐면 `JobAudit.orphans`로 **살아 있는 작업 행이 없는**(판정은 G27 ①의 `is_live` 하나) queued·running 제안만 `failed(server_restarted)`로, 살아 있는 작업 행이 없는 queued·running `api_action`만 failed로 바꾼다(작업 행이 있는 것은 다음 꺼내기가 이어 간다). `JobQueue.close` docstring에 '영속 구현은 남은 작업을 다음 시작으로 넘긴다'를 더한다 | 영속 큐에서 `fail_stale`을 그대로 부르면 다음 시작에 이어질 queued 제안을 실패로 바꾸고, 아예 부르지 않으면 넣기 틈(G22)에 빠진 제안이 영원히 queued에 남는다(같은 키 재요청은 기존 행을 돌려준다, `proposal_store.py:127`). '살아 있는 작업 행'이 그 둘을 가른다. 남은 작업을 종료 때 다 돌리면 종료가 길어지고 그 사이 강제 종료되면 어차피 회수 경로를 탄다 | 종료 때 비우기(지금 메모리 큐 의미), 시작 정리 생략(v1, 25 D2) |
| G27 | **정합 확인.** ① **검사 12**(`service.audit_processing`): 영속 큐면 'processing인데 살아 있는 작업 행이 없는 검토 건' **하나로** 판정한다(v2, 25 D2. `api_action`은 보지 않는다). '살아 있는 작업 행'은 **한 함수** `job_store.is_live(row)` = queued, 또는 running(임대 만료와 무관)이고, 검사 12·시작 정리(G26)·`JobAudit.orphans`가 모두 이 함수(SQL에서는 같은 조건 상수 `LIVE_STATUSES`)를 쓴다(v2.1, db 사소 3: 시작 직후 옛 인스턴스의 running은 아직 만료 전일 수 있지만 곧 회수돼 이어지므로 살아 있다고 본다). 나오는 것: 넣기 틈(G22), CLI가 쥔 processing(F7). 메모리 큐면 지금 그대로. 판단 입력은 새 읽기 전용 Protocol `JobAudit.live_reviews(review_ids) -> set[str]`(메모리 큐 조립에서는 `Backend.jobs=None`이고 지금 동작) ② **검사 13(작업 큐, 확정)**(v2, 25 R6: 13 = CR-009, CR-010은 14): 임대가 끝난 running(서버가 꺼져 있었거나 자기 인스턴스가 멈춤), `attempts` 초과로 failed된 작업(`lease_expired`·`lease_abandoned`)과 그 정리 실패(검토 건이 아직 processing), 작업 행 없는 queued·running `api_action`·제안(서버가 꺼진 동안), queued 수. 모두 보고만, `--apply`로 고치지 않는다(서버가 켜지면 회수·시작 정리가 한다). JSON `jobs`, 줄 출력 `- 13 …` ③ **`registry retry --from-processing`**(v2, 25 D5 = db D3. v2.1, 25 D1 = db D2): 영속 큐면 `stores/job_store.py`의 함수 `supersede_for_cli(ops: SqlOpsRepo, review_id, *, from_, settings, wall)`가 **쓰기 세션 하나**(G7 잠금)에서 ⓐ 그 검토 건의 비종결 작업 행(queued·running)을 읽는다 ⓑ **임대가 살아 있는 running**(`heartbeat_at ≥ now − lease_seconds`)이 하나라도 있으면 아무것도 쓰지 않고 거부한다(`ServerBusy`: CLI는 '서버가 이 건을 처리 중(마지막 하트비트 n초 전)'과 종료 코드 1. v1의 거부를 되살렸다. `--from-processing`은 멈춘 processing을 구하는 명령이라 살아 있는 작업을 빼앗지 않는다) ⓒ 아니면 세션을 받는 내부 도우미 `ops_repo._transition(s, review_id, from_=…, to="processing")`로 claim한다(공개 `transition_review_task`는 자기 `write_session`을 열어 같은 잠금을 5초 기다리다 실패하므로 쓰지 않는다, db v2 사소 1. 조건부 전이 규칙은 `_transition` 한 곳이다) ⓓ 읽은 queued와 **임대가 끝난** running만 `UPDATE job SET status='failed', error='superseded_by_cli' WHERE job_id=:id AND attempts=:seen AND status IN ('queued','running')`. 넷이 한 트랜잭션이다. 출력에 '서버 작업 n건을 넘겨받았다'를 보인다. 임대가 끝난 running의 옛 작업자는 이미 시간 조건(G24 ③ⓑ)으로 새 노드를 시작하지 않고, 깨어나도 DB 소유 확인(ⓒ)에서 포기한다. 이 함수는 Protocol이 아니라 조립 지점(`cli.py`)이 영속 큐일 때 부르는 저장소 함수다(`JobAudit`은 읽기 전용으로 남긴다, 25 v2 S2). `job_store.py`가 `ops_repo`의 내부 세션 도우미(`write_session`·`_transition`)를 쓰는 것은 같은 운영 DB 코드 파일 묶음(G17·정적 목록) 안의 경계로 허용한다. 메모리 큐(SQLite)면 지금 그대로(`claim_review`) | B2-FIX-A가 미룬 '소유자 구별(M3 임대)'을 웹 경로에서 푼다. v1의 '살아 있는 작업이면 거부'는 임대가 끝난 running을 통과시켜 서버 재시작 뒤 회수와 CLI가 같은 thread를 동시에 돌렸고(25 D5·db D3), v2의 '전부 넘겨받기'는 임대가 살아 있는 running까지 빼앗아 하트비트 한 주기 동안 둘이 돌았다(25 v2 D1·db v2 D2). 'queued와 만료 running만 넘겨받고, 신선한 running이면 거부'가 둘 다를 막는다. 넘겨받기는 서버를 끈 채 잇는 경우도 정리한다. CLI 실행은 아직 작업 행을 만들지 않으므로(F7) 검사 12에 계속 나온다 | 서버 시작 때 processing 일괄 정리(B2-FIX-A가 버린 안), 비종결 작업 행이 있으면 무조건 거부(서버가 꺼진 채 잇는 경우를 못 다룬다), 전부 넘겨받기(v2), `JobAudit`에 쓰기 메서드(v2: 읽기 전용이라는 이름과 어긋난다), CLI도 작업 행(F7) |
| G28 | **작업 행은 지우지 않는다.** `done`·`failed`는 남긴다(감사·관찰). 정리 명령은 두지 않는다 | 행이 작다(문서당 몇 행). 보존 기한 정책은 원본 보관(CR-006)과 함께 정한다 | 끝난 행 자동 삭제 |
| **이전·운영 명령** | | | |
| G29 | **`registry migrate schema [--apply]`**: 출력 첫 줄은 '서버·CLI를 끄고 실행한다(켜 둔 쓰기는 잠금 대기 5초에서 실패한다)'다(v2, db 사소 7). 기본 dry run은 현재 개정·적용할 개정·체크포인터 MIGRATIONS 차이·표지 표 유무를 보인다. `--apply`의 순서(`schema.py`, v2, 25 R5 = db D2·R2): ① Alembic `upgrade head`(`registry-migrate` 연결, G7 advisory 잠금을 쥔 트랜잭션, 세션 시한 해제 G9) → **커밋하고 연결을 돌려준다** ② 자동 커밋 연결로 `CREATE SCHEMA IF NOT EXISTS langgraph`(스키마 한정 고정 문장이라 어느 연결이든 된다) ③ **별도 setup 연결**(G9 ⓒ: `search_path=langgraph`, 시한 없음)로 `PostgresSaver.setup()` → `SELECT … FROM pg_index JOIN pg_class … JOIN pg_namespace … WHERE nspname = 'langgraph' AND NOT indisvalid`가 한 행이라도 있으면 실패로 보고(종료 코드 1, 인덱스 이름과 '관리자가 지우고 다시 실행' 안내. v2.1, db v2 D1·R1) ④ 운영 DB 표지 표 `registry_ops_marker`(G43)가 없으면 만든다(평가 초기화에서 부를 때는 ④ 대신 `registry_eval_marker`, G32). SQLite면 '할 일 없음(SQLite는 엔진 생성 때 갱신)'. 운영 순서(`ops_commands.MIGRATE_ORDER`)의 **맨 앞**에 둔다. `registry ping`에 운영 DB 점검(연결, 개정이 HEAD인지, 로캘(G11 ①), 체크포인터 MIGRATIONS, `langgraph` 인덱스 `indisvalid`, 표지 표)을 더한다 | 스키마 변경은 서버를 끄고 사람이 한다(P21과 같은 원칙). 하나의 명령이 운영 표와 체크포인터 표를 함께 맞춘다. `setup()`의 `CREATE INDEX CONCURRENTLY`는 같은 DB의 다른 열린 트랜잭션을 기다리므로 Alembic 트랜잭션을 닫은 뒤에만 부른다(순서 테스트) | `alembic` CLI 직접(설정 파일·경로가 운영자에게 드러난다), 시작 때 자동, `CREATE SCHEMA`를 개정 안에(SQLite 어긋남 검사가 깨진다) |
| G30 | **`registry migrate ops-db --from <SQLite URL> [--apply]`**(대상은 지금 `DATABASE_URL`, PostgreSQL이어야 한다). 전제: 서버·CLI가 꺼져 있고 대상이 HEAD이며 운영 표가 **모두 비어 있다**(아니면 거부). 원본은 `create_all`·WAL 전환 없이 맨 엔진으로 읽기만 한다(`SqlOpsRepo`를 쓰지 않는다). dry run 보고: 표마다 행 수, 진행 중인 건(processing 검토 건, queued·running `api_action`·제안), 고아 행(외래 키), 표시 번호 중복(검사 11과 같은 판정), `String(n)` 초과·NUL 포함 열, 빈 `new_part_event`면 '빈 표: 시퀀스 그대로'(db 사소 4). 문제가 하나라도 있으면 `--apply`를 거부한다. `--apply`: `registry-migrate` 연결(세션 시한 해제, G9)에서 `Base.metadata.sorted_tables` 순서로 표마다 묶음 읽기·쓰기(대상 트랜잭션 하나, G7 잠금), 끝나면 `setval(pg_get_serial_sequence('new_part_event','id'), max(id))`(함수 호출, 바인드 인자. 빈 표면 `max`가 NULL이라 아무 일도 하지 않는다), 표마다 행 수와 '기본 키로 정렬한 행의 정규 JSON SHA-256'을 원본과 비교(다르면 롤백). 다시 돌리면 '대상이 비어 있지 않음'으로 거부(멱등 대신 일회성) | 개발 DB는 11/02 초기화됐고 다른 개발자·평가 환경용이다. 비어 있는 대상 + 한 트랜잭션이면 중간 실패가 남지 않는다. 진행 중인 건을 막는 이유: 메모리 큐 시절의 queued·running에는 작업 행이 없어 옮긴 뒤 영원히 돌지 않는다. 원본을 읽고 해시를 계산하는 동안 대상 연결은 idle in transaction이라 기본 시한(60초)이면 끊긴다(db R2) | 행 단위 커밋(부분 이전 상태가 생긴다), `pgloader`(외부 도구, 형 변환 규칙이 다르다), 진행 중인 건도 옮기고 작업 행 만들기(재현이 어렵다) |
| G31 | **`registry migrate checkpoints --from <경로> [--apply]`**: SQLite 체크포인트 파일의 thread마다 `SqliteSaver.list()`를 **끝까지** 읽어(이 명령은 그 프로세스의 유일한 사용자) 오래된 것부터 `PostgresSaver.put`·`put_writes`로 옮긴다. `put` 인자(v2, db R5): `config.configurable`에 원본의 `thread_id`·`checkpoint_ns`·부모 `checkpoint_id`를 그대로, `new_versions`에 그 체크포인트의 `channel_versions` 전체, `put_writes`에는 task별 쓰기와 `task_path`까지. 이 인자 모양은 회귀 테스트(U4)가 라이브러리 판 올림 때 잡는다. **대상에 같은 thread가 이미 있으면**(v2, db R5: PostgresSaver는 `put`마다 커밋되므로 중단된 이전은 thread 일부만 남는다) 건너뛰지 않고 `get_state`의 values·next·interrupts를 원본과 비교해, 같으면 '완료', 다르면 '부분 이전'으로 보고하고 `--apply`를 거부한다(지우는 방법은 운영 문서의 관리자 SQL로만, 명령으로 두지 않는다). 끝나면 thread마다 같은 비교를 한다. 기본 dry run(thread·체크포인트 수, 완료·부분 이전 목록). 순서: `migrate ops-db` → `migrate checkpoints` → `reconcile`, **서버는 두 이전 명령을 마친 뒤 켠다**(v2, 25 S4: 사이에 켜면 in_review 건의 승인이 체크포인트가 없어 실패한다. README 순서에도 적는다) | in_review 건은 체크포인트가 있어야 재개된다(A-04는 운영 DB payload라 보이지만 승인이 실패한다). CR-008 M2 ②안. 맞지 않는 건은 10/31처럼 반려 후 다시 올린다(③안, 운영 문서에 적는다) | 옮기지 않고 비우기(in_review 건을 모두 다시 처리해야 한다), 이미 있는 thread 건너뛰기(v1: 부분 이전을 영원히 숨긴다) |
| **평가·Studio** | | | |
| G32 | **평가 PostgreSQL.** 새 환경 필드 `EVAL_DATABASE_URL`(비면 평가 PostgreSQL을 쓰지 않는다). `registry eval prepare`는 지금의 Neo4j 평가 DB 준비 뒤, `EVAL_DATABASE_URL`이 있으면 ① 방언이 PostgreSQL이고 ② **대상에 운영 표지 표 `registry_ops_marker`(G43)가 없으며**(v2, db R6: 서버 쪽 사실이라 `127.0.0.1`·`localhost`·`::1`처럼 같은 서버의 다른 표기에도 막힌다) ③ 표지 표 `registry_eval_marker`가 있거나 `public`·`langgraph` 스키마에 표가 하나도 없을 때만 초기화한다(아니면 `EvalRefused`, 지금 Neo4j 규칙과 같다). (호스트, 포트, DB 이름)이 `DATABASE_URL`과 다른지의 문자열 비교는 보조 검사로 남긴다. 초기화 = `registry-migrate` 연결, advisory 잠금 아래 고정 DDL `DROP SCHEMA IF EXISTS langgraph CASCADE`·`DROP SCHEMA IF EXISTS public CASCADE`·`CREATE SCHEMA public` → 커밋 → `migrate schema --apply`와 같은 함수(G29 ①~③, ④는 운영 표지 대신 `registry_eval_marker`). 평가 target(`eval/target.py`)은 **기본은 지금처럼 임시 SQLite + InMemorySaver**이고, `run_eval.py --ops-db eval`이면 `SqlOpsRepo(EVAL_DATABASE_URL)`를 쓴다(체크포인터는 InMemorySaver 그대로, 평가 thread는 버린다) | 사용자 지침: 평가 초기화는 `registry eval prepare`로만, 평가 컨테이너·DB 안에서만. 표지·빈 DB 규칙과 'DATABASE_URL과 다름'이 운영 DB를 실수로 가리킨 경우를 막는다. 평가 기본값을 SQLite로 두면 평가 재현성(target마다 격리)이 지금과 같고, `--ops-db eval`로 PostgreSQL 방언 경로를 평가 흐름에서도 지날 수 있다 | 평가가 늘 PostgreSQL(target끼리 행이 섞이고 Docker 필수), `TRUNCATE` 표 목록(표가 늘 때마다 고쳐야 한다), 평가 DB를 테스트 컨테이너로(평가는 사람이 띄운 환경을 쓴다) |
| G33 | **Studio는 바꾸지 않는다.** `.env.studio`의 `DATABASE_URL=sqlite:///data/ops.studio.sqlite` 그대로. 체크포인터는 `langgraph dev` 런타임 것이다(우리 체크포인터를 쓰지 않는다) | Studio는 dry_run 디버깅이고 운영 저장소와 분리만 되면 된다. Studio 실행은 검토 건 없이 노드가 운영 DB에 쓰는 경로(`record_payload`의 '검토 건 없음', ops_repo.py:204)가 있어 외래 키를 강제하는 PostgreSQL에서는 실패할 수 있다(G13). `.env.studio` 머리말에 '운영 DB는 SQLite로 둔다(CR-009 G33)'를 더한다 | Studio도 `postgres-eval`의 별도 DB(외래 키, 초기화 규칙이 하나 더 는다) |
| **테스트·계약·보안** | | | |
| G34 | **PostgreSQL 테스트는 `tests/postgres/`, 마커 `postgres`, 기본 `testpaths` 밖.** 실행은 `uv run pytest -q -m postgres tests/postgres`(Docker 필요). 픽스처는 testcontainers `PostgresContainer(image=compose의 postgres 이미지, driver="psycopg")`에 compose와 같은 `POSTGRES_INITDB_ARGS`(compose 파일에서 읽는다, `compose_neo4j_image`와 같은 방식). 테스트마다 `clean_postgres`가 **컨테이너 URL인지 확인한 뒤에만** 스키마를 지우고 `migrate schema` 함수를 돈다. CI에 `postgres` 작업 하나 | CR-008 P22 선례(경로로 뺀다). 그러면 CLAUDE.md의 단위 테스트 명령(`-m "not neo4j"`)이 그대로 Docker 없이 통과한다(`-m`은 addopts를 덮으므로 마커만으로는 뺄 수 없다). 이미지·로캘이 운영 compose와 같아야 정렬(G14)까지 같은 것을 시험한다 | `tests/integration`에 두고 CLAUDE.md 명령을 `-m "not neo4j and not postgres"`로(문서를 고치기 전 실행이 깨진다), 마커 `neo4j`를 같이 붙이기(뜻이 흐려진다) |
| G35 | **계약 변경 없음.** API 응답·오류 코드·`ReviewPayload` 그대로. 운영 DB 장애(연결 실패·`lock_timeout`)는 지금처럼 500이다(503 매핑은 F10). `CONTRACT_VERSION` "4" 그대로이고 다음 판 "5"는 CR-010이 쓴다. 이 CR의 단위가 계약을 바꿔야 하면 먼저 슈퍼바이저에게 알린다 | 묶음 규칙. 저장소 교체는 API 의미를 바꾸지 않는다 | 503 `OPS_DB_UNAVAILABLE`(계약 변경, CR-010과 판이 겹친다) |
| G36 | **비밀 값.** `.env.example`의 URL은 `postgresql+psycopg://registry:${POSTGRES_PASSWORD}@127.0.0.1:5432/registry` 꼴이다(python-dotenv의 `${…}` 보간. 비밀번호는 URL에 그대로 들어가므로 영숫자만 권한다). 로그·CLI 출력·예외 메시지에는 `render_as_string(hide_password=True)`만 쓴다(`dburl.shown`). psycopg 연결 문자열은 메모리에서만 만들고 로그에 남기지 않는다. 테스트: 틀린 비밀번호 표지값으로 연결을 실패시켜 로그·출력에 그 값이 없음을 본다 | CLAUDE.md '.env와 비밀 값을 출력하지 않는다'. 비밀번호를 두 곳(compose용 `POSTGRES_PASSWORD`와 URL)에 따로 적으면 어긋난다 | URL 구성 요소를 Settings 필드로 나누기(필드가 는다), 비밀번호 파일 |
| G37 | **M4·M5 이음매**: `registry/jobs.py`(API 밖), `claimed_by`·임대·펜싱·`SKIP LOCKED`·부분 고유 인덱스, 폴링 간격 설정(`job.poll_seconds`), 방언 공통 SQL, 키는 ULID. M4에서 바꿀 것: `slot()`의 자리 수를 DB 수준으로, 시각을 DB 시계로(F6), `app.py` workers 1 문단, G7 완화(F1), 깨우기 `LISTEN/NOTIFY`. M5는 Alembic 개정 하나(`integration_event`, `(review_id, type)` 고유)와 작업 종류 `publish`로 들어온다 | 지금 하지 않되 다음 단계가 이 CR의 구조를 다시 짜지 않게 한다 | — |
| G38 | **운영 DB 쓰기 규칙(CR-008 8.4절)에 더한다**: 11. 방언 분기는 G17의 파일에서만 12. 새 표·열·인덱스는 **모델 + Alembic 개정(SQLite에서도 돌아야 한다, 표 변경은 `op.batch_alter_table`) + (기존 SQLite 파일용) `_ADD_COLUMNS`·`_ADD_INDEXES` 행** 셋을 함께 바꾸고, 어긋남 검사(G11 ③)가 통과해야 한다 13. 행이 있는 표에 NOT NULL 열을 더할 때만 `server_default`(G40) 14. 새 쿼리의 정렬 키는 NOT NULL 열이거나 `nulls_first()`·`nulls_last()`를 명시한다(G14, v2 db R4) 15. JSON 열(PostgreSQL `json` 형)은 `=`·`DISTINCT`·`GROUP BY`·`UNION`에 쓰지 않는다(`json`에는 등호 연산자가 없어 PostgreSQL에서만 실패한다. 지금 코드에는 없다, v2 db 사소 5) 16. 이름 규칙(G39)이 만드는 이름은 63바이트 이하(PostgreSQL 식별자 한계. 넘으면 SQLAlchemy가 PostgreSQL에서만 해시를 붙여 줄여 방언마다 이름이 달라진다). 단위 테스트가 모든 표의 규칙 이름 길이를 본다(v2, db 사소 2) | 두 스키마 경로(G11)가 갈라지지 않게 하는 규칙. 다른 CR(CR-010 등)이 운영 DB를 고칠 때 따른다 | — |
| **보강(슈퍼바이저 입력, CR-010 DB 검토 R3)** | | | |
| G39 | **기준 개정 전에 MetaData 이름 규칙을 정한다.** `Base`에 `metadata = MetaData(naming_convention=NAMING)`, `NAMING = {"ix": "ix_%(column_0_label)s", "uq": "uq_%(table_name)s_%(column_0_N_name)s", "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s", "pk": "pk_%(table_name)s"}`. 지금 외래 키 셋(S6)과 기본 키에는 이름이 없어 PostgreSQL이 `review_task_doc_id_fkey`·`review_task_pkey` 같은 이름을 정하고, Alembic 개정이 그 이름을 코드에 적을 수 없다. 이미 이름을 준 것(`uq_ontology_proposal_key`·`uq_new_part_event_review`·`ix_new_part_event_family`·`uq_source_doc_storage_key`·`uq_upload_batch_storage_key`)은 그대로이고, `index=True`의 자동 이름은 SQLAlchemy 기본 규칙과 같은 `ix_%(column_0_label)s`라 바뀌지 않는다. **고유 제약은 `%(column_0_N_name)s`**(v2, 슈퍼바이저 추가 입력, CR-010 db 재검토): 두 열 이상의 이름 없는 고유 제약도 모든 열 이름을 `_`로 이어 담아, 첫 열이 같은 두 고유 제약의 이름이 겹치지 않는다(`column_0_name`이면 `(a, b)`와 `(a, c)`가 모두 `uq_t_a`). 인덱스(`ix`)는 SQLAlchemy 기본값 `%(column_0_label)s`를 그대로 둔다(바꾸면 지금 `index=True` 인덱스 이름이 바뀌어 기존 SQLite 파일·`_ADD_INDEXES`와 어긋난다). 여러 열 이름을 잇는 만큼 길어지므로 **모든 규칙 이름은 63바이트 이하**(G38 규칙 16, 단위 테스트가 모든 표의 제약·인덱스 이름 길이를 본다). 넘을 것 같으면 그 제약에 짧은 이름을 손으로 준다(지금 이름 없는 고유 제약은 없다). 기준 개정은 이 규칙을 적용한 모델에서 만든다. SQLite 기존 파일은 이름 없는 제약 그대로 두어도 런타임에 영향이 없다(SQLite는 제약 이름으로 아무것도 하지 않고, 기존 파일을 Alembic으로 옮기는 것은 F2). C9-U1이 맨 먼저 넣는다 | 이름 없는 제약은 다음 개정에서 지우거나 바꿀 수 없다(이름을 DB마다 다르게 추측해야 한다). 규칙은 Alembic 문서의 권장 형식이다. 방언마다 같은 이름이 나와 어긋남 검사(`alembic check`)가 두 방언에서 같은 기준으로 돈다 | 이름 없이 기준 개정(나중 개정이 `review_task_doc_id_fkey` 같은 PostgreSQL 이름에 기대게 된다), 제약마다 손으로 이름 |
| G40 | **`server_default` 정리.** 지금 모델의 기본값은 모두 Python 쪽(`default=`)이다: `_now`(시각 열 전부), `review_task.kind='register'`·`review_round=0`, `api_action.status='queued'`, `upload_batch.status='registering'`·`member_count=0`·`skipped=[]`, `ontology_proposal.request_count=1`·`new_codes=[]`. **기준 개정은 `server_default`를 두지 않는다**(모델과 같아야 `alembic check`가 비고, 모든 쓰기는 ORM이거나 열을 다 적는 Core INSERT(이전 도구)라 DB 기본값에 기대는 쓰기가 없다). 시각 열은 Python ISO 형식이라 DB 함수로 같은 값을 만들 수 없다. **규칙**(G38에 더함): 이미 행이 있는 표에 NOT NULL 열을 더하는 개정은 모델에 `server_default`를 함께 두고(기존 행 채우기), 그 밖에는 두지 않는다. 새 표 `job`도 `server_default` 없음. CR-010의 새 표 `ontology_proposal_decision`도 이 규칙을 따라 `server_default`를 두지 않는다(슈퍼바이저 확인) | 모델과 개정이 같은 사실에서 나와야 어긋남 검사가 뜻이 있다. DB 기본값과 Python 기본값이 둘이면 값이 갈린다 | 모든 기본값을 `server_default`로(시각 형식이 SQLite·PostgreSQL에서 달라진다) |
| G41 | **Alembic 개정 순서와 다른 CR.** 개정은 한 줄(head 하나)이다. 순서: CR-009 C9-U1의 `0001_baseline`이 먼저 들어가고, 그 뒤 새 표·열은 **개정 하나씩** 더한다. CR-010의 새 표 `ontology_proposal_decision`은 `0001_baseline` 다음의 자기 개정 하나로 들어간다(C9-U3의 `0002_job`과는 머지 순서대로 `down_revision`을 잇는다: 나중에 머지하는 쪽이 앞 개정을 `down_revision`으로 고친다). 개정 ID는 순번 접두어 + 짧은 이름이고, 머지 때 순번을 다시 매긴다. 단위 테스트가 ① head가 하나 ② `migrations.HEAD`가 그 head ③ 어긋남 검사를 본다. CR-010이 C9-U1보다 먼저 머지되면 CR-010은 모델(과 SQLite `create_all`)만 더하고, C9-U1의 기준 개정이 그 표까지 담는다(기준 개정은 머지 시점의 모델 전체) | CR-010 DB 검토 R3. 개정이 갈라지면(head 둘) `upgrade head`가 실패한다. 기준 개정이 먼저여야 그 뒤 모든 스키마 변경이 이력을 갖는다 | 브랜치 개정 + merge 개정(Alembic 기능이지만 이력이 읽기 어렵다), CR-010이 기준 개정에 끼어들기(단위 소유가 섞인다) |
| **v2(교차 검토 반영)** | | | |
| G42 | **`LeaseLost`는 실패가 아니라 포기다**(25 D3), **펜스 지점은 시그니처로 정한다**(25 R2). ① service 실행 함수 `start_document`·`retry_run`·`resume_run`(과 안의 `_drive`)에 키워드 인자 `fence: Callable[[], None] \| None = None`을 더한다. `_drive`는 `on_node` 시작마다, `record_payload`·`_record_result` 바로 앞에서, 그리고 **실패 기록(`_record_failed`) 바로 앞에서도**(v2.1, 25 v2 D2) `fence()`를 부른다. 실행기는 `fence=lambda: queue.assert_held(job)`을 넘기고, 자기 쓰기(`update_action`, 저장분 `discard_draft_edits`) 앞과 **실패 기록(`_record_failure`·`update_action(failed)`) 앞**에서도 같은 것을 부른다. `assert_held`는 시간 조건과 DB 소유 확인을 함께 본다(G24 ③) ② `LeaseLost`가 나면 **아무것도 쓰지 않는다**: `_drive`의 `except BaseException`(`_record_failed`)과 실행기 `_execute`의 except(`_record_failure`·`update_action(failed)`)가 `LeaseLost`를 **먼저** 걸러 그대로 올린다. **다른 예외로 끝났더라도** 실패를 쓰기 전의 `fence()`가 `LeaseLost`를 내면 원래 예외는 로그에만 남기고 같은 포기 경로로 간다(임대를 잃은 작업자의 연결 오류 등이 새 소유자의 processing을 failed로 덮지 않는다). 실행기는 포기 때 `queue.done(job, abandoned=True)`만 부른다(G24 ⑥). P12 로그의 결과는 `abandoned` ③ 체크포인터 쓰기 자체(`put`·`put_writes`)는 펜스하지 않는다. 자기 인스턴스를 회수하지 않으므로(G25 ①) 같은 thread에 그래프 둘이 도는 경우는 '다른 인스턴스가 회수한 뒤 옛 프로세스가 깨어남'뿐이고, 그때 옛 작업자는 진행 중이던 노드 하나를 마친 뒤 다음 `fence`의 DB 소유 확인에서 멈춘다. 그 노드의 쓰기는 멱등이고, 노드 하나 뒤의 체크포인트가 갈라질 수 있는 틈은 `lease − node_budget − safety` 시간 규칙으로 회수보다 먼저 멈추게 해 닫는다(G24 ③) | v1에서는 `LeaseLost`가 `_drive`의 실패 기록으로 들어가 processing을 failed로 바꿨다. 회수 뒤 새 작업자도 같은 processing 아래에서 돌기 때문에 그 조건부 전이가 **이겨서**, 새 작업자의 결과 쓰기가 지고 그래프는 in_review인데 운영 DB는 failed가 됐다. v2는 `LeaseLost`만 걸러 '다른 예외'가 같은 결과를 냈다(25 v2 D2). 실패 기록 앞의 펜스가 예외 종류와 상관없이 막는다. 펜스 지점을 인자로 정하면 테스트가 지점마다 `LeaseLost`를 넣어 확인할 수 있다 | `LeaseLost`를 실패로 기록(v1), `LeaseLost`만 거르기(v2), 저장기를 감싸 체크포인터 쓰기마다 펜스(G25 ①로 불필요해졌고, 저장기 잠금 안에서 DB를 다시 읽게 된다) |
| G43 | **운영 DB 표지 표 `registry_ops_marker`**(db R6). `migrate schema --apply`(G29 ④)가 운영 DB에 만든다: 한 행(`instance_id` ULID, `created_at`). Alembic 밖의 고정 DDL(`schema.py`)이고 어긋남 검사의 허용 목록에 있다. `eval prepare`는 대상에 이 표가 있으면 무조건 거부한다. 평가 DB에는 `registry_eval_marker`만 있다. `migrate ops-db`는 대상에 이 표가 있어야 한다(운영 DB로 준비된 곳에만 옮긴다) | URL 문자열 비교는 같은 서버의 다른 표기(`127.0.0.1`·`localhost`·`::1`·`host.docker.internal`)를 다르다고 판정해 실제 보호가 ③(표지 또는 빈 DB)에만 기대고 있었다. 서버 쪽 사실로 막으면 운영 DB를 평가 URL로 잘못 적어도 막힌다 | 문자열 비교만(v1), 데이터베이스 이름 규칙(이름은 바꿀 수 있다) |


### 3.3 이번에 하는 것과 남기는 것

| 항목 | SQLite(단위·gold·데모·평가 기본·Studio) | PostgreSQL(개발·운영, 이 CR) | 남김 |
|---|---|---|---|
| 쓰기 직렬 | `BEGIN IMMEDIATE` | advisory xact 잠금(G7) | 행 잠금으로 완화(F1) |
| 읽기 | WAL 스냅샷 | REPEATABLE READ READ ONLY(G8) | — |
| 스키마 | `create_all` + 고정 DDL | Alembic(G11) | SQLite도 Alembic(F2) |
| 체크포인터 | `SqliteSaver`(파일) | `PostgresSaver` + 풀(G19) | — |
| 대기열 | `MemoryJobQueue` | `SqlJobQueue`(G20~G26) | SQLite 영속 큐(F5) |
| 재시작 | 검사 12 + `retry --from-processing` | 임대 회수로 이어 감 | CLI 작업 행(F7) |
| 프로세스 | 하나 | 하나(uvicorn workers 1) | M4 |

---

## 4. 계약·Protocol·스키마·설정·Compose·CLI

### 4.1 계약(contracts.py)

**없음**(G35).

### 4.2 Protocol과 공개 함수

```python
# src/registry/jobs.py (C9-U3. api/job_queue.py의 내용을 옮기고 아래를 더한다. api/job_queue.py는 다시 내보내기만)
@dataclass(frozen=True)
class Job:
    review_id: str
    kind: JobKind
    action_id: str | None = None
    decision: dict[str, Any] = field(default_factory=dict)
    proposal_id: str | None = None
    enqueued_at: float = field(default_factory=time.monotonic, compare=False)
    job_id: str | None = None  # 영속 큐의 작업 행 키(ULID). 꺼낸 쪽(take)이 채운다. 메모리 큐는 None
    attempt: int = 0           # 몇 번째 꺼냄인가(take가 채운다, 1부터). 2 이상이면 회수된 작업(G25)


class LeaseLost(RuntimeError):
    """이 작업의 임대를 잃었다(CR-009 G24). 실패가 아니라 포기다(G42): 실행기·service는 아무것도 쓰지 않고
    (검토 건 failed, api_action failed, 제안 전이 모두 하지 않음) queue.done(job, abandoned=True)만 부른다."""


class JobQueue(Protocol):
    @property
    def durable(self) -> bool:
        """작업이 프로세스를 넘어 남는가. True면 앱 시작 정리(fail_stale)를 하지 않는다(G26)."""
        ...

    def assert_held(self, job: Job) -> None:
        """take로 꺼낸 job의 임대를 아직 쥐고 있는가. 아니면 LeaseLost(G24). 메모리 큐는 아무것도 하지 않는다."""
        ...

    def done(self, job: Job, *, abandoned: bool = False) -> None:
        """take로 꺼낸 작업이 끝났다. abandoned=True면 LeaseLost로 포기했다(G42): 영속 큐는 펜스 조건으로
        running → queued(attempts 유지)로 돌리고, 다른 인스턴스가 이미 가져갔으면 아무것도 하지 않는다.
        메모리 큐는 abandoned와 상관없이 지금 done과 같다."""
        ...

    # pending·slot·take·close는 그대로. close docstring에 '영속 구현은 남은 작업을 다음 시작으로 넘긴다'를 더한다
```

```python
# src/registry/stores/job_store.py (C9-U3)
class SqlJobQueue:
    """운영 DB job 표의 대기열(CR-009 G20~G26). 방언 공통 SQL이라 SQLite 파일에서도 돈다(단위 테스트).
    운영 조립은 PostgreSQL일 때만 이것을 고른다(G21)."""

    def __init__(self, ops: SqlOpsRepo, *, max_queue: int, settings: JobSettings, node_budget_seconds: float,
                 wall: Callable[[], datetime] = _utc_now, monotonic: Callable[[], float] = time.monotonic) -> None:
        """인스턴스 표지 claimed_by = '{호스트 앞 63자}:{pid}:{새 ULID}'는 여기서 만든다(프로세스 시작마다 새 값, G24 ①).
        wall은 DB에 쓰는 heartbeat_at·회수 비교, monotonic은 자기 펜싱 판정(G24 ③)."""


LIVE_STATUSES = ("queued", "running")  # '살아 있는 작업 행'(G27 ①). is_live(row)와 SQL 조건이 이 상수 하나를 쓴다


def is_live(row: JobRecord) -> bool: ...


class JobAudit(Protocol):
    """작업 큐 상태(읽기 전용, CR-009 G26·G27). reconcile 검사 12·13과 앱 시작 정리가 쓴다."""

    def live_reviews(self, review_ids: Sequence[str]) -> set[str]:
        """살아 있는 작업 행(queued, 또는 running)이 있는 review_id(검사 12)."""
        ...

    def orphans(self) -> Orphans:
        """살아 있는 작업 행이 없는 queued·running 제안 id와 api_action id(시작 정리·검사 13, G26)."""
        ...

    def findings(self) -> JobFindings:
        """검사 13: 임대가 끝난 running, attempts 초과 failed와 그 정리 실패, 고아 제안·작업, queued 수."""
        ...



def supersede_for_cli(ops: SqlOpsRepo, review_id: str, *, from_: Collection[TaskStatus], settings: JobSettings,
                      wall: Callable[[], datetime] = _utc_now) -> int:
    """retry --from-processing(G27 ③, v2.1). Protocol이 아니라 저장소 함수다(조립 지점 cli.py가 영속 큐일 때 부른다).
    ops.write_session() 하나에서: 비종결 작업 행 읽기 → 임대가 살아 있는 running이 있으면 ServerBusy(아무것도 쓰지 않음)
    → ops_repo._transition(s, …)로 claim(지면 ReviewBusy) → queued와 만료 running만 attempts 펜스로
    failed(superseded_by_cli). 넘겨받은 작업 수를 돌려준다."""


class ServerBusy(RuntimeError):
    """그 검토 건의 작업을 서버가 지금 돌리고 있다(임대가 살아 있는 running). last_heartbeat_seconds_ago를 든다."""
```

```python
# src/registry/context.py (C9-U2·U3)
@dataclass(frozen=True)
class PgCheckpointLocation:
    conninfo: str  # psycopg 연결 문자열(비밀번호 포함, 로그 금지)
    pool_size: int


def checkpoint_location(settings: Settings) -> Path | PgCheckpointLocation: ...


@contextmanager
def open_graph_at(location: Path | PgCheckpointLocation) -> Iterator[Graph]:
    """체크포인터를 여는 곳은 여기 하나다(CR-008 P13, CR-009 G18). Path면 SqliteSaver, 아니면 PostgresSaver(풀)."""


def ops_repo(settings: Settings, *, application_name: str) -> SqlOpsRepo:
    """운영 DB 저장소 조립(G10). CLI의 직접 생성(S29)도 이것을 쓴다."""


@dataclass(frozen=True)
class Backend:
    ...
    make_queue: Callable[[int], JobQueue]  # G21. max_queue를 받는다
    jobs: JobAudit | None                 # G27. 메모리 큐면 None
```

```python
# src/registry/service.py (C9-U3, G42). 키워드 인자 fence만 더한다(기본값 None이라 기존 호출은 그대로)
def start_document(graph, ctx, review_id, *, on_node=None, fence: Callable[[], None] | None = None) -> RunResult: ...
def retry_run(graph, ctx, review_id, *, on_node=None, fence: Callable[[], None] | None = None) -> RunResult: ...
def resume_run(graph, ctx, review_id, decision, *, on_node=None, fence: Callable[[], None] | None = None) -> RunResult: ...
# _drive: on_node 시작마다, record_payload·_record_result 바로 앞에서 fence(). LeaseLost는 except BaseException의
# 실패 기록(_record_failed)보다 먼저 걸러 아무것도 쓰지 않고 다시 올린다
```

**`LeaseLost` 처리 규칙(G42)**: ① `service._drive`의 예외 처리는 `except LeaseLost: raise`를 `except BaseException`(실패 기록) **앞에** 둔다 ② `except BaseException` 안에서도 `_record_failed`를 부르기 **전에** `fence()`를 부르고, 거기서 `LeaseLost`가 나면 원래 예외는 로그로만 남기고 `LeaseLost`를 올린다(v2.1) ③ 실행기 `_execute`도 `LeaseLost`를 먼저 잡고, 다른 예외면 `_record_failure`·`update_action(failed)` 전에 `queue.assert_held(job)`를 불러 `LeaseLost`면 같은 포기 경로로 간다. 포기는 `queue.done(job, abandoned=True)`만 부른다 ④ 테스트(6절 U3 ④)는 옛 작업자가 `LeaseLost`로 멈춘 뒤 **검토 건 status·`api_action`·작업 행이 새 작업자의 값 그대로**임을 단언한다.

`SqlOpsRepo.__init__(url, *, pg: PostgresSettings | None = None, application_name: str = "registry", pool_size: int | None = None)`: 키워드 인자를 더한다(Protocol 밖, 구현 생성자. `pool_size`는 CLI 조립이 `cli_pool_size`를 넘긴다). PostgreSQL URL인데 `pg`가 없으면 `ValueError`.

### 4.3 운영 DB 스키마

**기준 개정 `0001_baseline`**: 지금 `Base.metadata`(표 12: `id_sequence`, `source_doc`, `upload_batch`, `review_task`, `review_payload`, `evidence`, `evidence_event`, `review_action`, `api_action`, `draft_edit`, `ontology_proposal`, `new_part_event`)와 모델 밖 인덱스 둘(`uq_review_task_review_no`, `uq_source_doc_doc_no`). 방언 분기가 없어 SQLite에서도 돈다(`CREATE SCHEMA langgraph`는 `schema.py`, G29). 이름(표·열·인덱스·제약)은 G39 이름 규칙을 넣은 모델의 `create_all`이 만든 것과 같다(기본 키 `pk_<표>`, 외래 키 `fk_review_task_doc_id_source_doc`·`fk_review_payload_review_id_review_task`·`fk_ontology_proposal_review_id_review_task`). `server_default`는 없다(G40). 작성은 autogenerate 초안 → 사람이 확인 → 고정 DDL은 `op.execute`에 상수 문자열(바인드 인자 없음, 조립 없음). 머지 시점에 CR-010 표가 모델에 이미 있으면 그 표도 담는다(G41). **완료 기준: `alembic check`(= autogenerate 비교) 차이 없음**을 SQLite 임시 파일(단위)과 PostgreSQL(`postgres` 마커) 둘에서 본다. 허용 차이는 모델 밖 인덱스 둘(`_UNIQUE_INDEXES`)과 표지 표 둘(G43)뿐이며 `include_object`로 거른다(스키마 `langgraph`의 표는 `public`만 비교하므로 보이지 않는다). 부분 인덱스 조건은 별도 테스트(G11 ③).

**`0002_job`**(C9-U3): 새 표 `job`.

| 열 | 형 | 설명 |
|---|---|---|
| `job_id` | `String(26)` PK | ULID |
| `kind` | `String(16)` | `JobKind` |
| `review_id` | `String(26)` | 검토 건(외래 키 없음: propose의 로그용 review_id와 같은 규칙) |
| `action_id` | `String(40)` null | 재개 작업의 `api_action` 키 |
| `proposal_id` | `String(26)` null | propose 작업 |
| `decision` | `JSON` | 재개 값 |
| `status` | `String(16)` | queued·running·done·failed |
| `attempts` | `Integer` | 꺼낸 횟수(펜스 토큰) |
| `claimed_by` | `String(120)` null | `{호스트 앞 63자}:{pid}:{인스턴스 ULID}`(G24 ①) |
| `claimed_at`·`heartbeat_at` | TEXT null | 벽시계 ISO, `isoformat(timespec="microseconds")`(UTC 고정 폭) |
| `error` | TEXT null | 닫힌 값 `lease_expired`·`superseded_by_cli` |
| `created_at`·`updated_at` | TEXT | ISO |

인덱스: `ix_job_queued(status, created_at, job_id)`, `ix_job_review(review_id, status)`, 부분 고유 `uq_job_running_review(review_id) WHERE status = 'running'`, 부분 고유 `uq_job_action(action_id) WHERE action_id IS NOT NULL`. SQLite 기존 파일은 `create_all`이 새 표를 만든다(기존 표 변경 없음이라 `_ADD_COLUMNS` 행 없음).

**PostgreSQL 전용 객체**(`alembic_version` 말고는 모두 `schema.py`가 만든다, Alembic 밖): `alembic_version`(Alembic), 스키마 `langgraph`와 그 안의 체크포인터 표 넷(`PostgresSaver.setup()`), 운영 DB의 `registry_ops_marker`(G43), 평가 DB의 `registry_eval_marker`(G32). 표지 표 둘은 `instance_id`(ULID)·`created_at` 한 행이다.

### 4.4 설정

```yaml
# settings.yaml (C9-U0). 처음 정한 값이고 운영하며 조정한다
postgres:                         # 운영 DB가 PostgreSQL일 때만 쓴다(CR-009 G9·G10)
  pool_size: 5                    # SQLAlchemy QueuePool. SQLite 때의 기본값과 같다(CR-008 R2)
  max_overflow: 10
  pool_timeout_seconds: 10        # lock_timeout(5초)보다 조금 크게. 쓰기 몰림에 읽기가 오래 묶이지 않게(db R7)
  cli_pool_size: 2                # CLI 조립(스레드 하나, max_overflow 0). CLI를 여럿 띄워도 max_connections에 닿지 않게
  checkpointer_pool_size: 2       # PostgresSaver는 저장기 잠금으로 연결 하나씩 쓴다. 2는 끊긴 연결 교체 여유
  lock_timeout_ms: 5000           # 쓰기 잠금 대기 한계. SQLite busy_timeout(5초)과 같은 뜻
  statement_timeout_ms: 30000
  idle_in_transaction_timeout_ms: 60000
job:                              # 영속 작업 큐(CR-009 G23~G25). 운영 DB가 PostgreSQL일 때만 쓴다
  lease_seconds: 300              # > node_budget(llm.request_timeout × retry.max_attempts + 재시도 대기) + safety + 하트비트 2회
  safety_seconds: 60              # 노드의 LLM 밖 시간(Neo4j, 운영 DB lock_timeout, 파서) 여유(G24 ⑤)
  heartbeat_seconds: 15
  poll_seconds: 15                # 같은 프로세스의 넣기는 바로 깨운다. 폴링은 회수·다른 프로세스 몫
  max_attempts: 3                 # 회수 포함 꺼낸 횟수 상한. 넘으면 failed
```

`config.py`: `PostgresSettings`·`JobSettings`(모두 0보다 큰 정수, strict), `Settings.postgres`·`Settings.job`, 검증기 ① `lease_seconds > node_budget + safety_seconds + 2 × heartbeat_seconds`(지금 300 > 273)(node_budget은 `retry`·`llm`에서 계산, 4.2절 함수 `node_budget_seconds(settings)` 하나) ② `DATABASE_URL`·`EVAL_DATABASE_URL` 방언(G3). 환경 필드 `EVAL_DATABASE_URL: str = ""`.

`.env.example`(C9-U0, 값은 예시):

```
POSTGRES_PASSWORD=          # 영숫자 16자 이상 권장. docker compose와 DATABASE_URL이 함께 쓴다
POSTGRES_EVAL_PASSWORD=
DATABASE_URL=postgresql+psycopg://registry:${POSTGRES_PASSWORD}@127.0.0.1:5432/registry
EVAL_DATABASE_URL=postgresql+psycopg://registry:${POSTGRES_EVAL_PASSWORD}@127.0.0.1:5433/registry_eval
```

### 4.5 Docker Compose(C9-U0)

```yaml
# docker-compose.yml에 더한다. 포트는 127.0.0.1에만 연다. 비밀번호는 .env의 POSTGRES_PASSWORD·POSTGRES_EVAL_PASSWORD
x-postgres: &postgres
  image: postgres:18.4-bookworm
  restart: unless-stopped
  environment: &postgres-env
    POSTGRES_USER: registry
    POSTGRES_INITDB_ARGS: "--encoding=UTF8 --locale-provider=builtin --locale=C.UTF-8"  # 바이트 순서 정렬(G14)
  healthcheck:
    test: ["CMD-SHELL", "pg_isready -U \"$$POSTGRES_USER\" -d \"$$POSTGRES_DB\""]
    interval: 5s
    timeout: 5s
    retries: 12
    start_period: 10s

services:
  postgres:
    <<: *postgres
    environment:
      <<: *postgres-env
      POSTGRES_DB: registry
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?POSTGRES_PASSWORD를 .env에 설정하세요}
    ports:
      - "127.0.0.1:${POSTGRES_PORT:-5432}:5432"
    volumes:
      - registry-postgres:/var/lib/postgresql   # 이름 있는 볼륨(Windows 바인드 마운트 권한 문제, G5)

  postgres-eval:
    <<: *postgres
    environment:
      <<: *postgres-env
      POSTGRES_DB: registry_eval
      POSTGRES_PASSWORD: ${POSTGRES_EVAL_PASSWORD:?POSTGRES_EVAL_PASSWORD를 .env에 설정하세요}
    ports:
      - "127.0.0.1:${POSTGRES_EVAL_PORT:-5433}:5432"
    volumes:
      - registry-postgres-eval:/var/lib/postgresql

volumes:
  registry-postgres:
  registry-postgres-eval:
```

- Compose는 파일 전체의 변수를 해석하므로, 이 변경 뒤에는 `docker compose up -d neo4j`만 하더라도 `.env`에 `POSTGRES_PASSWORD`·`POSTGRES_EVAL_PASSWORD`가 있어야 한다(지금 `neo4j`만 띄울 때 `NEO4J_EVAL_PASSWORD`가 필요한 것과 같다). README·`.env.example`에 적는다
- 백업: `docker compose exec postgres pg_dump -U registry -Fc registry > <백업 파일>`(README). 이름 있는 볼륨은 `data/` 밖이라 `data/` 백업에 들어가지 않는다

### 4.6 CLI(요약)

| 명령 | 단위 | 내용 |
|---|---|---|
| `registry migrate schema [--apply]` | U1(Alembic)·U2(체크포인터 setup) | G29 |
| `registry migrate ops-db --from <URL> [--apply]` | U4 | G30 |
| `registry migrate checkpoints --from <경로> [--apply]` | U4 | G31 |
| `registry eval prepare` | U5 | G32(평가 PostgreSQL 초기화 추가) |
| `registry retry <id> --from-processing` | U3 | 영속 큐면 임대가 살아 있는 running이 있으면 거부(종료 코드 1), 아니면 queued·만료 running을 `failed(superseded_by_cli)`로 넘겨받고 claim(한 트랜잭션, G27 ③) |
| `registry reconcile` | U3 | 검사 12('살아 있는 작업 행 없음'), 검사 13(작업 큐, 확정. JSON `jobs`, 줄 출력 `- 13 …`) |
| `registry ping` | U1 | 운영 DB 점검(연결·HEAD·로캘·체크포인터 MIGRATIONS·표지 표) |

`ops_commands.py`: `MIGRATE_SCHEMA = "registry migrate schema --apply"`를 `MIGRATE_ORDER` 맨 앞에(U1), `MIGRATE_OPS_DB`·`MIGRATE_CHECKPOINTS`(U4, 운영 순서와 별개인 '한 번만 하는 이전' 안내).

---

## 5. 오류·경합·멱등·보안 검토

### 5.1 운영 DB(PostgreSQL)

| 쓰기 | SQLite에서의 논증 | PostgreSQL에서 |
|---|---|---|
| 모든 `write_session()` | `BEGIN IMMEDIATE`로 시작에서 쓰기 잠금 | 첫 문장 advisory xact 잠금(G7). 같은 결론 |
| `next_display_no` | 쓰기 잠금 안에서 읽고 올림 | 같다 + `FOR UPDATE`. 첫 행 동시 INSERT는 G7로 생기지 않지만 `IntegrityError` 재시도는 남긴다 |
| 저장분 세 메서드, `create_action(claim, refuse_drafts)` | 쓰기 잠금 + 부모 행 잠금 | 같다 |
| `record_payload`(`merge`) | 쓰기 잠금 안의 SELECT → INSERT·UPDATE | 같다(G7 없으면 동시 INSERT `IntegrityError` 가능 → F1 감사 목록) |
| `insert_or_ignore` | 저장점 | 같다. PostgreSQL에서 저장점 안의 오류는 저장점 롤백으로 트랜잭션이 살아난다 |
| 조건부 전이(`transition_review_task`, 제안 `transition`·`_requeue`·`fail_stale`) | `rowcount` | 같다(psycopg `rowcount`는 UPDATE 행 수) |
| `new_part_event` 사건 id | AUTOINCREMENT, 직렬 쓰기 | `SERIAL` + G7 → id 순서 = 커밋 순서. 롤백된 트랜잭션은 id를 태워 빈 번호가 생기지만 워터마크는 줄지 않는다(논증 (b) 유지) |
| 작업 꺼내기·하트비트·회수 | (메모리) | 쓰기 세션 하나씩, G7 아래. 하트비트는 15초마다 한 번. 회수 뒤 결과 정리는 회수 커밋 **뒤**의 별도 쓰기 세션들(G25 ③, 중첩 쓰기 없음) |
| `retry --from-processing`(영속 큐) | (해당 없음) | 작업 행 읽기·claim·`superseded_by_cli`가 쓰기 세션 하나(G27 ③) |

- **기다림**: 쓰기 잠금 대기는 `lock_timeout` 5초에서 `LockNotAvailable`(SQLAlchemy `OperationalError`)이다. SQLite의 'database is locked'와 같은 경로(요청 500, 작업 failed → 다시 처리)를 탄다
- **같은 스레드의 중첩 쓰기**: 다른 연결로 두 번째 `write_session()`을 열면 SQLite처럼 5초 뒤 실패한다(advisory 잠금은 세션별이라 다른 연결은 기다린다). 지금 코드는 중첩하지 않는다(CR-008 8.4절 규칙 7). 테스트로 동작을 고정한다
- **읽기**: MVCC라 쓰기를 막지 않는다. REPEATABLE READ READ ONLY는 직렬화 실패가 없다
- **DDL**: Alembic은 같은 advisory 잠금을 쥐고 돈다. 서버를 끄고 실행하는 것이 원칙이고(P21), 켜 둔 서버가 있으면 쓰기는 마이그레이션이 끝날 때까지 기다리다 5초에서 실패한다
- **연결 수**: 서버 15 + 체크포인터 2, CLI 하나마다 `cli_pool_size` 2. `max_connections` 100 안. 쓰기 몰림에 읽기가 풀을 기다리는 한계는 `pool_timeout_seconds` 10초(G10)
- **긴 명령**: `registry-migrate` 연결은 `statement_timeout`·`idle_in_transaction_session_timeout`을 트랜잭션 안에서만 0으로 둔다(G9). `lock_timeout`은 유지하므로 켜 둔 서버와 겹치면 서버 쪽이 5초에서 실패한다(G29 첫 줄 안내)

### 5.2 체크포인터

- PostgresSaver 하나를 실행기 작업 스레드가 같이 쓰고, 저장기 잠금이 직렬화한다(1.3절, G19). `put`·`put_writes`·`get_tuple`은 호출 하나가 잠금 안에서 끝난다(자동 커밋)
- `list()`는 잠금을 쥔 채 yield한다. 끝까지 읽지 않으면 교착(SqliteSaver와 같다). service·reconcile은 `get_state`만 쓴다. `migrate checkpoints`는 이 저장기의 유일한 사용자로 끝까지 읽는다
- CLI와 서버는 다른 풀·다른 연결로 같은 표를 쓴다. thread_id끼리는 행이 겹치지 않고 같은 thread는 I6·I1이 막는다
- `setup()`은 `migrate schema --apply`에서만(동시 시작 경합 없음). Alembic 트랜잭션을 커밋하고 연결을 돌려준 뒤 자동 커밋 연결에서 스키마 생성 → `setup()`(G29). `CREATE INDEX CONCURRENTLY`가 같은 프로세스의 열린 트랜잭션을 기다리는 교착을 순서로 막는다
- 체크포인터 쓰기는 펜스하지 않는다(G42 ③)

### 5.3 작업 큐

| 상황 | 결과 |
|---|---|
| 정상 | submit(작업 행 queued, 지역 깨우기) → take(running, 임대) → 실행(`fence` 지점마다 `assert_held`) → `done`(done) |
| 서버 강제 종료 | queued는 남는다. running은 하트비트가 멈춘다. 다시 켠 서버는 **새 인스턴스**라, 그 running이 `lease_seconds`를 넘으면 사전 검사(만료 running 있음) → 꺼내기 ①이 회수한다(G23·G25). queued가 0이어도 폴링만으로 회수된다 |
| 정상 종료 | 새 자리 없음, queued는 다음 시작으로, 도는 작업은 마친다 |
| 절전·정지(같은 프로세스가 깨어남) | 자기 인스턴스의 작업은 회수하지 않는다(G25 ①). 하트비트가 늦었으면 깨어난 작업 스레드가 다음 `fence`에서 `LeaseLost` → 아무것도 쓰지 않고 `done(abandoned=True)`로 queued → 다시 꺼내 `job_recovery.plan`대로 잇는다. 같은 thread에 그래프 둘이 동시에 돌지 않는다 |
| 옛 프로세스가 정지한 사이 새 서버가 회수 | 새 인스턴스가 다시 돌린다. 옛 프로세스가 깨어나면 하트비트 rowcount 0 → '잃음' → 다음 `fence`에서 포기. 옛 작업자는 진행 중이던 노드 하나만 마치고 그 쓰기는 멱등이다. `lease − node_budget − safety` 규칙이 회수보다 먼저 멈추게 해 그 노드도 겹치지 않게 한다(G24 ③) |
| 넣기 두 커밋 사이 프로세스 죽음 | 작업 행 없는 processing → 검사 12가 보고, `retry --from-processing`. 작업 행 없는 queued `api_action`·제안 → 다음 시작 정리가 failed로(G22·G26) |
| CLI `retry --from-processing`과 서버 작업 | 서버가 그 건을 돌리는 중(임대가 살아 있는 running)이면 거부. 아니면 같은 트랜잭션에서 queued·만료 running을 `failed(superseded_by_cli)`로 넘겨받아 회수 대상에서 뺀다. 옛 작업자가 깨어나면 다음 펜스의 DB 소유 확인에서 포기한다(G27 ③, G24 ③ⓒ) |
| 임대를 잃은 작업자의 노드가 일반 예외로 끝남 | 실패 기록 앞의 `fence()`가 `LeaseLost` → 포기. 새 소유자의 processing·`api_action`을 덮지 않는다(G42 ②) |
| 같은 검토 건의 두 작업 | `NOT EXISTS running`이 막고, 그래도 겹치면 부분 고유 인덱스가 둘째 UPDATE를 거부한다(트랜잭션 롤백 → 다시 꺼냄) |
| 작업 실패(예외) | 지금과 같다(P19 조건부 failed). 작업 행은 done(실행은 끝났다) |
| 회수 횟수 초과 | 작업 failed + 검토 건 processing → failed(`job_attempts_exhausted`), 재개면 `api_action` failed, propose면 제안 failed(server_restarted) |

- 남는 틈(보고만): ① 결과 기록 직전의 `fence`와 실제 쓰기 사이(밀리초) ② CLI 실행은 작업 행이 없어 임대 밖이다(P18 조건부 전이로 웹과는 배제되고, 서버 작업은 G27 ③로 넘겨받는다, F7)

### 5.4 멱등·이전

- 작업 행 키는 ULID, 재개 작업은 `uq_job_action`으로 action 하나에 작업 하나
- `migrate ops-db`는 빈 대상에만, 한 트랜잭션(재실행은 거부). `migrate checkpoints`는 이미 있는 thread를 원본과 비교해 완료·부분 이전을 보고하고, 부분 이전이 있으면 `--apply`를 거부한다(G31). `migrate schema`는 Alembic이 개정마다 한 번
- 평가 초기화는 운영 표지 없음·평가 표지 또는 빈 DB를 통과할 때만(URL 비교는 보조, G32·G43)

### 5.5 보안

- 신뢰할 수 없는 입력은 새로 늘지 않는다. NUL·길이는 실패로 드러난다(G15)
- 비밀번호는 출력·로그에 없다(G36). compose 포트는 루프백만
- 파괴 명령: 운영 볼륨 삭제(`docker compose down -v`, `docker volume rm`)와 사람·에이전트가 psql·스크립트로 운영 PostgreSQL에 직접 실행하는 `DROP`·`TRUNCATE`·`DELETE`는 CLAUDE.md 금지 목록에 더한다(10절, 앱 코드의 정당한 DELETE는 해당하지 않는다). 평가 DB 초기화는 `registry eval prepare`만, 테스트 컨테이너 초기화는 컨테이너 URL 확인 뒤에만

---

## 6. 테스트 계획

규칙: Docker 없는 단위 테스트가 논리를 맡고(임시 SQLite 파일, 주입한 시계, 동기 실행기), `tests/postgres/`(마커 `postgres`)는 방언 차이와 실제 경합을 맡는다. 순서는 `threading.Event`·`Barrier`와 DB 상태(예: `pg_locks`에 기다리는 행이 보일 때까지 확인)로 맞추고 `sleep`에 기대지 않는다.

### U0 기반
- `test_config.py`: `postgres`·`job` 절 검증(0 이하 거부, strict), 임대 검증기(경계값: `node_budget + safety + 2 × heartbeat`와 같으면 거부, 1 크면 통과), `pool_timeout_seconds`·`cli_pool_size`, `DATABASE_URL`·`EVAL_DATABASE_URL` 방언(`postgresql://` 거부, `sqlite`·`postgresql+psycopg` 통과)
- 새 `test_dburl.py`: 판별, psycopg 연결 문자열(드라이버 이름 제거, `options`에 `search_path=public`·시간 제한·`application_name`), 가린 URL에 비밀번호 없음
- 새 `test_compose.py`: `postgres`·`postgres-eval` 이미지가 같은 고정 태그(`latest`·주 번호만 금지), 포트가 `127.0.0.1:`로 시작, `POSTGRES_INITDB_ARGS`에 builtin 로캘, 비밀번호가 `:?` 필수 변수, 볼륨이 이름 있는 볼륨
- `tests/postgres/conftest.py`가 Docker 없이 import돼도 실패하지 않는다(기본 수집 경로 밖이라 수집되지 않음을 `pytest --collect-only -q`로 확인)

### U1 운영 DB(M1)
- 단위(Docker 없음): 어긋남 검사(G11 ③, 임시 SQLite 파일에 `upgrade head` ↔ `create_all`), `migrations.HEAD` = 스크립트 디렉터리의 head, 개정 파일에 문자열 조립(f-string·`%`·`format`이 든 `op.execute`)이 없음(AST), `downgrade`가 `NotImplementedError`, `_is_read_statement("SHOW lock_timeout")`가 참, 개정 파일에 방언 분기(`dialect`·`get_backend_name`)와 `CREATE SCHEMA`가 없음(G17), SQLite 개정 실행이 batch 모드, 이름 규칙(G39)이 만드는 모든 이름이 63바이트 이하(db 사소 2), 정적: 방언 분기 위치(G17), `stores/` SQLAlchemy 파일 목록 갱신, 노드가 `psycopg`·`alembic`·`registry.migrations`를 import하지 않음(`test_import_boundaries.py`)
- `tests/postgres/test_ops_pg.py`
  - 엔진: HEAD가 아니면 `SchemaOutdated`, 로캘이 builtin `C.UTF-8`이 아닌 DB(기본 로캘로 만든 데이터베이스)면 `SchemaOutdated`(db R4), 연결의 `SHOW lock_timeout`·`statement_timeout`·`application_name`·`search_path`가 설정값
  - 격리(25 R4): 쓰기 세션의 `SHOW transaction_isolation` = `read committed`, 읽기 세션 = `repeatable read`이고 같은 풀에서 번갈아 빌려도 섞이지 않는다
  - 부분 인덱스(db R3): `pg_indexes.indexdef`에 `WHERE (status = 'running')`·`WHERE (action_id IS NOT NULL)`(U3 뒤. SQLite는 `sqlite_master.sql`로 같은 확인을 단위 테스트에서)
  - 긴 명령(db R2): `registry-migrate` 연결의 트랜잭션 안 `SHOW statement_timeout` = 0, 트랜잭션 밖에서는 설정값
  - 쓰기 직렬(I2): A가 `write_session()`을 쥔 동안 B의 `write_session()`이 `pg_locks`에서 advisory 잠금을 기다리는 것을 확인 → A 커밋 → B 진행. `lock_timeout`을 짧게 준 저장소로는 B가 `OperationalError`(LockNotAvailable). A가 쥔 동안 `read_session()`은 막히지 않는다
  - 첫 문장: `before_cursor_execute`로 모은 문장에서 모든 쓰기 메서드의 첫 문장이 advisory 잠금(대표 메서드 표: `next_display_no`, 저장분 셋, `create_action(claim)`, `record_payload`, `record_registration`, `transition_review_task`)
  - 읽기(I7): 읽기 세션에서 첫 SELECT 뒤 다른 연결이 커밋해도 같은 세션의 두 번째 SELECT는 옛 값. 읽기 세션의 `text("SELECT nextval(…)")`·`text("UPDATE …")`가 실패(READ ONLY + 문장 검사)
  - BUG-004: 스레드 8 × 60 → 480개 고유(순서와 무관한 단언)
  - 조건부 전이: Barrier로 맞춘 두 연결의 `transition_review_task` 중 하나만 True
  - 워터마크(S18): A가 사건을 넣고(id n) 커밋 전 멈춤 → B의 쓰기는 잠금을 기다림(`pg_locks`) → A 커밋 → B의 사건 id > n이고 B 커밋이 뒤. '늦게 커밋된 작은 id'가 생기지 않는다
  - 시퀀스: `pg_sequences.cache_size = 1`(PRD:1259)
  - 외래 키(G13): 검토 건 없는 `record_payload`는 `IntegrityError`(SQLite에서는 통과함을 단위 테스트가 함께 고정해 차이를 문서화)
  - 정렬(G14): 대소문자·한글·숫자·문장 부호가 섞인 값의 `ORDER BY` 결과가 같은 값의 SQLite 결과와 같다. `datlocprovider = 'b'`
  - NUL·길이(G15): NUL이 든 `raw_text` 쓰기가 `DataError`, 길이 초과가 `DataError`. 어느 쪽도 조용히 저장되지 않는다
  - 비밀 값(G36): 틀린 비밀번호 표지값으로 연결 실패 → `caplog`·CLI 출력에 표지값 없음
- `tests/postgres/test_ops_contract_pg.py`: 기존 운영 DB 단위 테스트 중 대표(`test_ops_web.py`·`test_ops_review_queue.py`·`test_proposal_store.py`·`test_claim_review.py`의 저장소 수준)를 PostgreSQL 픽스처로 다시 돈다(같은 테스트 함수를 매개변수화하거나 공용 시나리오 모듈. 기대값은 바꾸지 않는다)

### U2 체크포인터(M2)
- 단위: `checkpoint_location`(SQLite면 `CHECKPOINTS_PATH`, PostgreSQL이면 같은 DB의 `PgCheckpointLocation`), `open_graph_at(Path)`는 지금과 같다(기존 `test_context.py`), CLI `_pipeline`이 `open_graph(settings)`를 쓴다(체크포인터를 여는 곳이 `open_graph_at` 하나뿐임을 AST로: `SqliteSaver`·`PostgresSaver`·`ConnectionPool` 생성은 `context.py`·`checkpoint_migration.py` 밖에 없다)
- `tests/postgres/test_checkpointer_pg.py`: `migrate schema --apply` 뒤 `open_graph_at`이 열린다, 하기 전에는 `SchemaOutdated`. 위치(db v2 D1): `migrate schema --apply` 뒤 `information_schema.tables`에서 `checkpoints`·`checkpoint_blobs`·`checkpoint_writes`·`checkpoint_migrations`의 `table_schema`가 `langgraph`이고 `public`에는 없다. INVALID 인덱스(db v2 R1): 테스트가 `langgraph`에 INVALID 인덱스를 만든 DB에서 `migrate schema --apply`와 `registry ping`이 실패로 보고한다. setup 연결의 `SHOW statement_timeout`이 0. 순서(db R2): `migrate schema --apply`가 Alembic 연결을 돌려준 뒤에만 `setup()`을 부른다(같은 프로세스의 읽기 세션·Alembic 트랜잭션이 열린 채 `setup()`을 부르지 않음을 가짜 연결 기록으로 확인). **잠금 회귀**: `PostgresSaver._cursor()`가 `self.lock`을 쥔 채 커서를 낸다(잠금을 다른 스레드가 쥔 동안 `get_tuple`이 기다림을 Event로 확인). 데모 구현(GoldLLM·InMemoryProductRepo) + PostgreSQL 운영 DB·체크포인터로 spec 하나를 interrupt까지 → 저장기·풀을 닫고 새로 연 뒤 승인 재개 → registered(재시작을 넘는 체크포인트)

### U3 작업 큐(M3)
- 단위 `tests/unit/test_job_store.py`(임시 SQLite 파일, 주입 시계)
  - 넣기·꺼내기 순서가 `MemoryJobQueue`와 같다(같은 표본을 두 구현에 넣어 꺼낸 순서 비교: 검토 건별 직렬, 넣은 순서, 도는 건 건너뛰기)
  - `pending`·`QueueFull`(queued 행 + 자리), `QueueClosed`, 닫은 뒤 `take` → None, queued 행은 남음
  - 하트비트: 펜스 조건(다른 `claimed_by`·다른 `attempts`면 rowcount 0 → 잃음). 하트비트 UPDATE가 예외를 내면 그 회차만 실패로 세고 스레드는 산다(다음 회차가 성공하면 마지막 성공이 갱신)
  - `assert_held` 시간 조건: 경과 = max(단조, 벽)를 `lease − node_budget − safety` 직전·직후로 옮겨 통과·`LeaseLost`. 벽시계를 뒤로 돌려도(단조가 덮음), 단조가 절전을 세지 않아도(벽이 덮음) 판정이 늦어지지 않는다(25 R3, 25 v2 R1)
  - `assert_held` DB 소유 확인(db v2 D2(b)): 시간·'잃음' 표시가 모두 통과여도 DB의 작업 행이 다른 `claimed_by`·`attempts`·상태면 `LeaseLost`. 펜스 한 번에 읽기 세션 하나(문장 기록)
  - 포기 상한(db v2 R2): `attempts = max_attempts`인 작업의 `done(abandoned=True)` → `failed(lease_abandoned)`와 결과 정리. 회수·포기가 같은 `next_state` 표를 쓴다
  - 오래 걸리는 노드(db v2 사소 2): 현재 노드가 `node_budget + safety`를 넘기면 하트비트가 그 작업만 갱신하지 않고, 다른 인스턴스의 회수 대상이 된다
  - 회수: 다른 인스턴스로 꺼낸 행에 대해 벽시계를 `lease_seconds` 넘게 옮기면 running → queued(`attempts` 유지), 다시 꺼내면 `attempt` = 2, `max_attempts` 넘으면 failed. **결과 정리는 회수 커밋 뒤**(문장 기록으로 회수 트랜잭션 안에 다른 쓰기 세션이 없음을 확인)이고 검토 건 failed, `api_action` failed, 제안 failed(server_restarted). 정리 하나를 실패시키면 검사 13이 보고(25 R1)
  - **자기 인스턴스는 회수하지 않는다**(25 D1): 같은 인스턴스가 꺼낸 행은 벽시계를 아무리 옮겨도 그 인스턴스의 `take`가 회수하지 않고, 하트비트가 '잃음'으로만 표시한다. `done(abandoned=True)` 뒤에야 다시 꺼낸다
  - **queued 0 + 만료 running**(25 D4 = db D1): 다른 인스턴스의 running 하나만 남은 표에서 새 인스턴스가 시계를 넘기면 `take` 한 번(폴링)에 회수되고 꺼내진다. running 둘만 남은 표도 같다. 사전 검사가 거짓이면 쓰기 세션을 열지 않는다(문장 기록)
  - 새 인스턴스(다른 `claimed_by`)가 옛 인스턴스의 queued를 꺼낸다(재시작). 같은 호스트·같은 pid여도 인스턴스 ULID가 달라 다른 인스턴스다
  - `claimed_by` 길이: 호스트 이름이 255자여도 120자를 넘지 않는다(db 사소 1)
  - '살아 있는 작업' 판정(db v2 사소 3): 검사 12·`orphans`·시작 정리가 같은 `is_live`/`LIVE_STATUSES`를 쓴다(정적 확인 + 표본)
  - 부분 고유 인덱스: 같은 review_id의 running 두 행을 직접 만들면 `IntegrityError`, `uq_job_action`
- 단위 `tests/unit/test_job_recovery.py`: `job_recovery.plan`의 표(kind × 체크포인트 사실) 전부. 표본에 '첫 시도의 stage_review가 interrupt 전에 in_review를 쓴 뒤 죽은 start'(검토 건 in_review, 작업은 회수돼 queued)를 넣고, 그사이 웹 재개가 끼어드는 순서를 동기 실행기로 확인한다(25 S3)
- 단위 `tests/unit/test_node_llm_calls.py`(25 S1): gold 사양서 전부를 가짜 LLM으로 돌려 노드 실행 한 번의 LLM 호출 수가 1 이하(재추출은 노드 방문이 따로라 각자 1)임을 고정한다. `node_budget` 식의 전제다
- 단위 `tests/unit/test_runner.py` 추가: `Runner(queue=SqlJobQueue)` 동기 모드로 ① 재개 작업이 interrupt 소비 전에 회수 → 같은 재개 값으로 다시 재개 → 결과 같음 ② 소비 뒤 회수 → retry ③ start가 그래프 시작 뒤 회수 → retry ④ **`LeaseLost`는 포기**(25 D3): 옛 작업자를 노드 사이·결과 기록 직전(`fence` 지점마다)에서 `LeaseLost`로 멈추게 하고, 그 사이 새 인스턴스가 회수해 끝까지 돌린다 → 옛 작업자는 다음 노드를 돌지 않고, **검토 건 status·`api_action`·작업 행이 새 작업자의 값 그대로**이며 `_record_failed`·`_record_failure`·`update_action(failed)`가 불리지 않았다(InMemorySaver를 '재시작' 사이에 같이 쓴다) ⑤ 시작 정리(25 D2): 영속 큐면 `fail_stale` 대신 '살아 있는 작업 행 없는' 제안·`api_action`만 failed가 되고, 작업 행이 있는 queued 제안은 그대로 다음 꺼내기에서 돈다(`test_api.py`의 수명 주기 테스트) ⑥ **임대를 잃은 작업자의 일반 예외**(25 v2 D2): 회수된 뒤 옛 작업자의 노드가 `ConnectionError`로 끝나도 검토 건·`api_action`·작업 행이 새 소유자의 값 그대로이고 원래 예외는 로그에만 있다 ⑦ **회수된 start의 진입**(25 v2 S1): 첫 시도가 in_review를 쓴 뒤 죽은 start를 회수해 돌리면 `{in_review, processing} → processing` 진입 뒤 결과 필드(review_round 등)가 갱신된다. 진입에 지면 시작하지 않는다 ⑧ 넣기 틈(25 D2): 두 커밋 사이에서 넣기를 실패시키는 가짜(재개·제안·처리 시작 각각) → 검사 12가 처리 시작·재개의 processing을 보고(`api_action`이 queued여도), 재시작 뒤 제안·`api_action` failed
- 단위 `tests/unit/test_reconcile.py`: 검사 12(살아 있는 작업 행이 있으면 보고하지 않음, `api_action` queued만 있으면 보고, `JobAudit` 없으면 지금 그대로), 검사 13 출력·JSON, `--apply`가 고치지 않음
- 단위 `tests/unit/test_cli_run.py`(25 D5 = db D3, 동기 실행기 + 주입 시계): 서버가 작업을 running으로 쥔 채 죽음 → 임대 만료 → `retry --from-processing` → 그 작업 행이 `failed(superseded_by_cli)`이고 출력에 '서버 작업 1건을 넘겨받았다' → 서버를 다시 켜도 꺼내기가 그 건을 꺼내지 않는다. **임대가 살아 있는 running(서버가 돌리는 중)이면 종료 코드 1과 '서버가 이 건을 처리 중(마지막 하트비트 n초 전)'이고 작업 행·검토 건이 그대로다**(25 v2 D1 = db v2 D2). claim은 `_transition(s, …)`로 같은 세션이다(공개 메서드를 부르지 않음을 문장 기록으로 확인, db v2 사소 1). 펜스 `attempts`가 다르면(그사이 다시 꺼내짐) 넘겨받지 않고 claim도 롤백
- `tests/postgres/test_job_store_pg.py`: 두 연결의 꺼내기(서로 다른 검토 건 → 둘 다 꺼냄, 같은 검토 건 → 하나만), 회수와 펜스가 PostgreSQL에서도 단위와 같은 결과, 실행기 스레드 모드(작업 스레드 2)로 spec 셋 처리 중 실행기를 닫고 새 실행기를 열면 남은 작업이 끝까지 간다

### U4 이전 도구
- `tests/postgres/test_migrate_ops_db.py`: 데모 백엔드로 spec 몇 건을 registered·in_review·rejected까지 만든 SQLite 파일 → dry run(쓰기 없음, 보고) → `--apply` → 표마다 행 수·해시 같음, `new_part_event` 다음 id > 원본 최대, 빈 `new_part_event`면 dry run에 '빈 표: 시퀀스 그대로'(db 사소 4), 대상에 `registry_ops_marker`가 없으면 거부(G43), 원본이 큰 표에서 대상 연결이 시한에 끊기지 않음(db R2), 대상이 비어 있지 않으면 거부, processing·queued 작업·고아 행·표시 번호 중복·NUL·길이 초과가 있으면 거부와 보고, 중간 예외를 넣으면 대상이 비어 있음(롤백)
- `tests/postgres/test_migrate_checkpoints.py`: 같은 SQLite의 체크포인트 → 복사 → thread마다 values·next·interrupts 같음 → PostgreSQL 쪽에서 in_review 건 승인 → registered. 대상에 같은 thread가 있고 같으면 '완료', 중간에 멈추게 해 일부만 들어간 thread는 '부분 이전'으로 보고하고 `--apply` 거부(db R5). `put` 인자(부모 `checkpoint_id`·`checkpoint_ns`·`channel_versions`·`task_path`) 모양 회귀
- 단위: 인자 검증(원본이 SQLite가 아니면, 대상이 PostgreSQL이 아니면 종료 코드 2), 출력에 비밀번호 없음

### U5 평가·Studio·문서
- `tests/postgres/test_eval_ops_db.py`: 대상에 `registry_ops_marker`가 있으면 URL 표기와 상관없이 거부(`localhost`·`127.0.0.1` 바꿔 적기, db R6), `EVAL_DATABASE_URL` = `DATABASE_URL`이면 거부, 초기화 뒤 평가 DB에 `registry_ops_marker`가 없고 `registry_eval_marker`만 있음, 표지 없고 표가 있으면 거부, 빈 DB면 초기화 + 표지, 표지가 있으면 모두 지우고 HEAD + 체크포인터 표 + 표지, `EVAL_DATABASE_URL`이 비면 PostgreSQL 단계를 건너뛰고 Neo4j만
- 단위: `run_eval.py --ops-db eval`이 `EVAL_DATABASE_URL` 없으면 시작 거부, 기본은 임시 SQLite(지금 그대로)
- 문서 단위 완료 기준: 8.3절 목록의 문장이 모두 반영됐는지 슈퍼바이저 확인

### 모든 단위 공통 완료 기준
`uv run pytest -q -m "not neo4j"`(Docker 없이), `uv run pytest -q tests/gold`, 자기 단위의 `uv run pytest -q -m postgres tests/postgres/<파일>`, U3 뒤 `uv run pytest -q -m load tests/load`(SQLite 경로가 그대로인지), 마지막 단위 뒤 `uv run pytest -q`(Docker)와 `uv run pytest -q -m postgres tests/postgres`. 워크트리에서는 지침대로 본 폴더 `.venv`의 파이썬 + `PYTHONPATH=<worktree>\src` + `PYTHONUTF8=1`로 돌린다(새 의존성은 C9-U0 머지 뒤 본 폴더에서 `uv sync`가 먼저다. `.venv`를 다시 만들려 하면 멈추고 묻는다).

---

## 7. 구현 단위와 파일 소유

### 7.1 단위

```
C9-U0 기반(의존성·compose·설정·테스트 골격) ─▶ C9-U1 운영 DB(M1) ─▶ C9-U2 체크포인터(M2) ─┬─▶ C9-U3 작업 큐(M3)
                                                                                     ├─▶ C9-U4 이전 도구
                                                                                     └─▶ C9-U5 평가·Studio·문서
(U3·U4·U5는 병렬. cli.py는 단위마다 자기 명령 함수만 고치고 import는 함수 안에서 한다)
```

| 단위 | 범위(결정) | 소유 파일 | 선행 | 완료 기준(공통 외) |
|---|---|---|---|---|
| **C9-U0 기반** | G3·G4·G5·G36, 설정 4.4절, G34 골격, **G9의 연결 옵션 묶음 셋(v2.1: `dburl.py`가 운영·체크포인터 실행·setup 셋을 내고, setup 묶음에는 `statement_timeout`·`idle_in_transaction_session_timeout`이 없다)** | `pyproject.toml`(의존성·마커 `postgres`), `uv.lock`, `docker-compose.yml`, `.env.example`, `settings.yaml`(`postgres`·`job` 절), `src/registry/config.py`, 새 `src/registry/dburl.py`, 새 `tests/postgres/__init__.py`·`tests/postgres/conftest.py`, `tests/conftest.py`(`compose_postgres_image`·initdb 인자 읽기만), `.github/workflows/ci.yml`(`postgres` 작업), `tests/unit/test_config.py`, 새 `tests/unit/test_dburl.py`·`tests/unit/test_compose.py` | 없음(**맨 앞, 단독 머지**) | `uv sync` 뒤 `uv.lock` 차이가 G4 목록뿐, `docker compose config`가 통과(비밀 값을 출력하지 않게 `--quiet`), `docker compose up -d postgres postgres-eval` 뒤 둘 다 healthy, 이미지의 볼륨 지점이 `/var/lib/postgresql`임을 확인해 보고 |
| **C9-U1 운영 DB** | G7~G17, G29의 Alembic·표지 부분, G38~G41, G43(표지 생성), `registry ping` | `src/registry/stores/ops_repo.py`(맨 먼저 `Base`의 이름 규칙(G39), 그다음 PostgreSQL 엔진·세션·HEAD 확인·`SHOW`), 새 `src/registry/migrations/`(`__init__.py`의 `HEAD`, `env.py`, `versions/0001_baseline.py`), 새 `src/registry/schema.py`(upgrade·current, 체크포인터 단계는 U2가 끼우는 자리만), `src/registry/context.py`(`ops_repo()` 조립 함수만), `src/registry/cli.py`(`migrate schema`·`ping`·S29의 세 명령을 `ops_repo()`로), `src/registry/ops_commands.py`(`MIGRATE_SCHEMA`·`MIGRATE_ORDER`), `tests/unit/test_ops_concurrency.py`(목록·정적 검사), `tests/unit/test_import_boundaries.py`, 새 `tests/unit/test_migrations.py`, 새 `tests/postgres/test_ops_pg.py`·`test_ops_contract_pg.py`·`test_schema_pg.py` | U0 | **`alembic check` 차이 없음**(SQLite 임시 파일·PostgreSQL 둘, G11·G39·G40), head 하나(G41), `uv run registry migrate schema --apply`를 로컬 `postgres`에 돌려 HEAD, `uv run registry ping` 통과, `DATABASE_URL`을 PostgreSQL로 둔 `REGISTRY_BACKEND=` 없는 API가 시작해 `/api/health`(체크포인터는 아직 SQLite여도 된다) |
| **C9-U2 체크포인터** | G6·G18·G19, G29의 스키마 `langgraph`·체크포인터 부분 | `src/registry/context.py`(`open_graph_at`·`open_graph`·`checkpoint_location`·`PgCheckpointLocation`), `src/registry/schema.py`(체크포인터 단계), `src/registry/cli.py`(`_pipeline`·`_backend`만), `src/registry/api/runner.py`(머리말 문장만), `tests/unit/test_context.py`, 새 `tests/postgres/test_checkpointer_pg.py` | U1 | PostgreSQL로 `uv run registry run data/specs/spec_01…` → in_review, `registry resume … --action approve` → registered(실제 LLM은 쓰지 않아도 되며 쓰면 비용을 보고) 또는 데모 구현으로 같은 흐름 |
| **C9-U3 작업 큐** | G20~G28, G42(실패 기록 앞 펜스 포함) | 새 `src/registry/jobs.py`, `src/registry/api/job_queue.py`(다시 내보내기), `src/registry/stores/ops_repo.py`(모델 절에 `JobRow`만), 새 `src/registry/stores/job_store.py`, 새 `src/registry/migrations/versions/0002_job.py`(+ `HEAD`. CR-010 개정이 먼저 머지됐으면 그 뒤로 잇는다, G41), 새 `src/registry/job_recovery.py`, `src/registry/api/runner.py`(주입·회수 실행·펜스), `src/registry/api/app.py`(`_lifespan`의 `fail_stale` 조건과 `Runner(queue=…)` 인자만. **미들웨어 부분은 건드리지 않는다**, 7.3절), `src/registry/context.py`(`Backend.make_queue`·`jobs`), `src/registry/service.py`(`audit_processing`·검사 13·`ReconcileReport`, 실행 함수의 `fence` 인자와 `_drive`의 `LeaseLost` 거르기), `src/registry/cli.py`(`retry --from-processing`의 넘겨받기, reconcile 출력 13), `tests/unit/test_job_queue.py`, 새 `tests/unit/test_job_store.py`·`test_job_recovery.py`·`test_node_llm_calls.py`, `tests/unit/test_runner.py`, `tests/unit/test_reconcile.py`, `tests/unit/test_cli_run.py`, `tests/unit/test_api.py`(수명 주기), 새 `tests/postgres/test_job_store_pg.py` | U2 | `uv run pytest -q -m load tests/load`(SQLite 경로 그대로), 로컬 PostgreSQL에서 서버를 띄워 문서 처리 중 강제 종료 → 다시 시작 → `lease_seconds` 뒤 이어서 in_review가 됨을 보고(시간을 줄인 설정으로 해도 된다. settings.yaml 값은 바꾸지 않고 환경별 덮어쓰기 없이 테스트 설정 파일로) |
| **C9-U4 이전 도구** | G30·G31, G43(대상 확인) | 새 `src/registry/stores/ops_db_migration.py`, 새 `src/registry/checkpoint_migration.py`, `src/registry/cli.py`(`migrate ops-db`·`migrate checkpoints`만), `src/registry/ops_commands.py`(상수 둘), 새 `tests/postgres/test_migrate_ops_db.py`·`test_migrate_checkpoints.py`, 새 `tests/unit/test_migrate_args.py` | U2(U3와 병렬. `job` 표는 `Base.metadata`에서 저절로 따라온다) | 백업(`D:\opms_backup\20261102-dev-reset`)의 사본(복사본으로만)으로 dry run 결과를 보고 |
| **C9-U5 평가·Studio·문서** | G32·G33, G43(평가 거부), 8.3절 문서 | `src/registry/eval_db.py`(PostgreSQL 단계 호출), 새 `src/registry/stores/eval_ops_db.py`, `src/registry/cli.py`(`eval prepare`만), `eval/target.py`·`eval/run_eval.py`(`--ops-db`), `.env.studio`(머리말 주석만), `README.md`, `docs/PRD.md`, `docs/DECISIONS.md`, 이 설계서의 '구현 중 달라진 점', 새 `tests/postgres/test_eval_ops_db.py`, `tests/unit/test_run_eval_args.py` | U2(U3·U4와 병렬. 문서의 U3·U4 몫은 그 단위가 머지된 뒤 마무리) | `uv run registry eval prepare`가 로컬 `postgres-eval`을 초기화하고 운영 `postgres`는 건드리지 않음(초기화 전후 운영 DB 행 수 비교)을 보고 |

### 7.2 브랜치와 머지 순서

- test/temp에서 단위마다 worktree 브랜치(`b3-c9-u0` 등). **C9-U0을 3차 묶음에서 먼저 머지**한다(의존성·lock은 충돌 비용이 크다. 다른 단위가 `pyproject.toml`·`uv.lock`을 고치지 않는다)
- U1 → U2 차례, 그다음 U3·U4·U5 병렬
- U0 머지 직후 슈퍼바이저 체크리스트(25 S5): 본 폴더 `.venv/pyvenv.cfg`의 version이 `.python-version`과 같은지 본 뒤 `uv sync`. `.venv`를 다시 만들려 하면 멈추고 사용자에게 묻는다(CLAUDE.md)
- 검사 번호(25 R6): 13 = CR-009 작업 큐(확정), CR-010은 14. CR-010 v2 설계서의 '검사 13'을 14로 고치도록 슈퍼바이저가 그 단위에 알린다
- 계약 단위(CR-010의 C0)와 겹치지 않는다(계약 변경 없음)

### 7.3 다른 CR과 겹칠 수 있는 파일

| 파일 | 이 CR | 겹칠 가능성 |
|---|---|---|
| `pyproject.toml`·`uv.lock` | 의존성·마커 | CR-011(LLM 모델)은 설정만이면 없음. 의존성을 더하는 CR이 생기면 U0 뒤로 |
| `settings.yaml`·`config.py` | 새 절 `postgres`·`job`, 검증기 | CR-011은 머지됐고 `llm.request_timeout`·`retry`를 바꾸지 않았다. 앞으로 그 값을 바꾸는 CR은 임대 검증기(G24)가 다시 계산하므로 `job.lease_seconds`를 함께 본다 |
| `stores/ops_repo.py` | `Base` 이름 규칙·엔진·세션(U1), 모델 `JobRow`(U3) | 운영 DB를 고치는 CR은 G38·G40 규칙(Alembic 개정 포함). **CR-010의 새 표 `ontology_proposal_decision`**은 G41 순서(기준 개정 뒤 개정 하나). CR-010의 읽기 메서드가 '한 읽기 세션 = 한 스냅샷'을 가정해도 된다(G8) |
| `src/registry/migrations/` | 기준 개정(U1), `0002_job`(U3) | CR-010 개정. head 하나 테스트가 갈라짐을 잡고, 나중에 머지하는 쪽이 `down_revision`을 고친다(G41) |
| `context.py`·`cli.py` | 조립·명령 | CR-010이 API 조립을 바꾸면 `Backend` 필드 |
| `api/runner.py` | 대기열 주입·회수·펜스 | 실행기 작업 종류를 더하는 CR(CR-008 8.4절 규칙 5 그대로, 회수 의미를 `job_recovery.plan`에 더한다) |
| `api/app.py` | `_lifespan`만(G26의 `fail_stale` 조건, `Runner`에 대기열 넘기기) | **BUG-006**(TrustedHostMiddleware·비JSON 415)이 `create_app`의 미들웨어 줄을 더한다. CR-009는 `create_app`과 미들웨어 줄을 고치지 않는다. 함수가 달라 충돌이 없다 |
| `docs/PRD.md`·`DECISIONS.md` | U5 | 묶음 전체(슈퍼바이저 순서) |
| `contracts.py` | 고치지 않음 | — |

---

## 8. 위험·후속·문서

### 8.1 위험

| 번호 | 위험 | 대응 |
|---|---|---|
| R1 | 이름 있는 볼륨은 `docker compose down -v`로 사라진다(바인드 마운트보다 쉽게 지운다) | CLAUDE.md 금지 목록(10절), README 백업 명령(`pg_dump`). `data/` 백업에 들어가지 않음을 README에 적는다 |
| R2 | 로컬에 설치된 PostgreSQL과 5432 충돌 | `POSTGRES_PORT` 덮어쓰기(G5), `DATABASE_URL`도 같이 |
| R3 | compose가 모든 서비스의 비밀번호 변수를 요구해 `neo4j`만 띄우던 사람이 막힌다 | `.env.example`·README, 오류 문장이 변수 이름을 알려 준다 |
| R4 | 외래 키·길이·NUL이 PostgreSQL에서 처음 강제돼 숨은 결함이 드러난다 | 계약 테스트(G13), 이전 도구 사전 검사(G30), 실패는 이유가 남는 failed(G15). 드러난 결함은 BUG로 |
| R5 | 쓰기 전역 직렬(G7)의 처리량 | 지금 규모에서는 SQLite와 같다. `pg_stat_activity`의 advisory 대기로 관찰, F1 |
| R6 | 임대 시간 판단(절전·GC 멈춤·DB 지연·시계 변경) | 자기 인스턴스 회수 안 함(G25 ①), 단조 시계 자기 펜싱 + `safety_seconds`(G24), `LeaseLost`는 포기(G42), 노드 시간이 `node_budget`을 넘으면 경고 로그. 남는 틈은 5.3절 |
| R7 | 라이브러리 내부 구조(PostgresSaver 잠금·`list()` yield·MIGRATIONS 길이)가 판 올림으로 바뀔 수 있다 | 잠금 회귀 테스트(U2), 시작 때 MIGRATIONS 확인(G19), DECISIONS '업그레이드 확인'에 항목 |
| R8 | 스키마 경로 둘(SQLite `create_all`, PostgreSQL Alembic)이 갈라진다 | 어긋남 검사가 단위 테스트에 있다(G11 ③), G38 규칙 |
| R9 | 넣기 두 트랜잭션(G22)의 틈 | 검사 12('살아 있는 작업 행 없음')가 보고, 복구는 `retry --from-processing`. 고아 `api_action`·제안은 시작 정리가 failed로(G26) |
| R10 | 이미지 18.4가 최신 소판(18.6)이 아니다 | F8(2주가 지나면 올리고 정렬·체크포인터 테스트를 다시 돈다) |
| R11 | 개발자가 `migrate schema --apply`를 잊고 서버를 켠다 | 시작이 `SchemaOutdated`로 실패하고 명령을 알려 준다(G11) |
| R12 | 평가 초기화가 잘못된 DB를 지운다 | 운영 표지 표(G43, 서버 쪽 사실) + 평가 표지·빈 DB + URL 보조 비교(G32), 테스트 |
| R15 | 기존 볼륨이 기본 로캘로 만들어져 정렬이 SQLite와 다르다(`POSTGRES_INITDB_ARGS`는 첫 생성 때만) | 엔진 생성·`registry ping`의 로캘 확인이 시작을 거부하고 볼륨 재생성을 안내(G11 ①) |
| R16 | 쓰기가 몰리면 풀 연결이 advisory 잠금 대기로 묶여 읽기도 기다린다 | `pool_timeout_seconds` 10(G10), `pg_stat_activity`의 `wait_event = 'advisory'` 관찰 |
| R13 | Windows에서 psycopg·풀 스레드·uvicorn `--reload` 자식 프로세스의 연결 정리 | 수명 주기 닫는 순서(실행기 → 그래프(풀) → 운영 DB), U2·U3 테스트에서 닫은 뒤 `pg_stat_activity`에 이 `application_name` 연결이 없음을 확인 |
| R14 | U0 머지 뒤 본 폴더 `.venv`가 새 의존성을 갖기 전에는 다른 워크트리의 테스트가 import 실패 | U0 머지 직후 슈퍼바이저가 본 폴더에서 `uv sync`(.venv 재생성 요구가 있으면 멈추고 사용자에게) |

### 8.2 후속

| 번호 | 내용 | 시점 |
|---|---|---|
| F1 | PostgreSQL 쓰기 직렬(G7) 완화: 읽고-쓰기 메서드 감사(행 잠금·조건부 쓰기), 워터마크를 커밋 순서 값으로(CR-008 M3 후보 둘) | M4 전 |
| F2 | SQLite 파일 DB도 Alembic으로(기존 파일 stamp, `_ADD_*` 표 제거) | 다음 스키마 변경 때 |
| F3 | 시각 열 `timestamptz` 전환 | Alembic 개정 하나, 비교 코드 감사 뒤 |
| F4 | SQLite `PRAGMA foreign_keys=ON`(테스트의 부모 없는 쓰기 정리) | U1이 드러낸 목록으로 |
| F5 | SQLite 운영에서도 영속 큐(선택) | 요구가 생기면 |
| F6 | 임대 시각을 DB 시계로(다중 호스트) | M4 |
| F7 | CLI `resume`·`retry`도 작업 행(임대)으로: 검사 12의 CLI 몫 제거, `--from-processing` 불필요 | M4 또는 다음 실행기 변경 |
| F8 | 이미지 `postgres:18.6-bookworm`(2026-11-09 이후) | 다음 묶음 |
| F9 | NUL이 든 md·txt 업로드 거절(업로드 정책, API 동작 변경이라 별도 BUG·CR) | 슈퍼바이저 결정(Q6) |
| F10 | 운영 DB 장애의 503 매핑(계약) | 계약 판을 올리는 CR과 함께 |
| F11 | CR-008 F1 나머지(실패한 재개 작업의 같은 라운드 다시 넣기) | 별도 BUG·CR |
| F12 | M4(다중 프로세스)·M5(outbox) | G37의 이음매로. M4에서는 자기 인스턴스 회수 금지(G25 ①)를 다시 보고, 펜스 토큰을 쓰기마다 확인한다(25 D1) |

### 8.3 문서(C9-U5)

- PRD 머리말: 'CR-009 변경' 상자(바꾼 것: 의존성, compose 서비스, settings `postgres`·`job`, 새 표 `job`, Alembic, 표지 표 둘, Protocol `JobQueue` 선언 둘·`done(abandoned)`·`JobAudit`, service 실행 함수의 `fence`, CLI 새 명령, reconcile 검사 13. 바꾸지 않은 것: 4절 맨 앞 목록)
- PRD 2절 표 '운영 DB' 행: "SQLAlchemy + PostgreSQL(Docker Compose `postgres`, 운영·개발) / SQLite(단위·gold·데모·평가 기본·Studio)" | 뼈대 이후: "다중 프로세스 동시 실행(M4)". 'API' 행 뼈대 이후의 '다중 프로세스 작업 큐' → '다중 프로세스 작업자(M4)'. 1절 앞 '이 문서의 쓰임'의 "Docling OCR과 PostgreSQL은 이 뼈대가 돈 다음에 붙인다" → "Docling OCR은 … PostgreSQL은 CR-009로 붙였다"
- PRD #ops-db: 첫 문단(PRD:1217)을 'PostgreSQL이면 Alembic(G11), SQLite면 create_all + 고정 DDL'로, '동시성 규칙'에 PostgreSQL 문단(G7·G8·G9), 'PostgreSQL 전제'(PRD:1259)를 '확인 테스트가 있다'로, 표 목록에 `job`, '체크포인터'(PRD:1313)를 G18·G19로
- PRD #runtime: '재실행'(작업 큐가 있으면 재시작해도 이어진다), '작업 없는 processing'(검사 12 보강), 새 '작업 큐 정합'(검사 13), '운영 순서'(맨 앞 `migrate schema`), '동시성'(I2·I3·I7·I8의 PostgreSQL 대응, 체크포인터 주의에 PostgresSaver), '시작 정리와 프로세스 하나 전제'(영속 큐면 `fail_stale` 생략), '재확인 기록' 논증 (b)·(c)에 'G7 아래 id 순서 = 커밋 순서'
- PRD #layout: 새 파일(`jobs.py`, `dburl.py`, `schema.py`, `job_recovery.py`, `checkpoint_migration.py`, `migrations/`, `stores/job_store.py`·`ops_db_migration.py`·`eval_ops_db.py`, `tests/postgres/`)
- PRD 마지막 절(개발 순서 끝): 'PostgreSQL 순서는 CR-008 9.2절' → 'M1~M3은 CR-009, M4·M5는 남음'
- DECISIONS: G1~G43 요약, 의존성 판과 2주 규칙, '업그레이드 확인'(PostgresSaver 잠금·MIGRATIONS, Alembic 개정 SQLite 실행), '남은 일' F1~F12, CR-008 F2를 'M1~M3 완료(CR-009)'로
- README: 처음 설치(`.env`의 두 비밀번호 → `docker compose up -d neo4j postgres` → `registry migrate schema --apply` → `ontology sync` → `seed load`), 다른 개발자의 SQLite 이전(서버를 끈 채 `migrate ops-db` → `migrate checkpoints` → `reconcile`, 서버는 두 이전 명령을 마친 뒤 켠다(25 S4)), 백업(`pg_dump`), 평가 준비

---

## 9. 정할 것(슈퍼바이저 질문). v2: 모두 권고대로 확정(25 '슈퍼바이저 잠정 결정 의견', 슈퍼바이저 결정)

| 번호 | 질문 | 이 설계의 권고 |
|---|---|---|
| Q1 | PostgreSQL 쓰기를 advisory 잠금 하나로 직렬화(G7)해도 되나 | **예(슈퍼바이저 확정).** SQLite의 정확성 논증을 그대로 옮기는 가장 작은 변경이다. 완화는 F1 |
| Q2 | 넣기를 두 트랜잭션(G22)으로 하고 Protocol 넷 변경을 피해도 되나 | **예(슈퍼바이저 확정, 25 D2를 함께 고친다).** 틈은 B2-FIX와 같은 모양이고 검사 12가 정확히 본다. 한 트랜잭션이 필요하면 `OpsRepo`·`ProposalStore` 네 메서드에 `enqueue` 인자를 더하는 안이 있다 |
| Q3 | 이미지 `postgres:18.4-bookworm`(2주 규칙) vs `18.6`(최신, 10-26) | **18.4**로 시작하고 F8 |
| Q4 | 체크포인터를 같은 DB의 `langgraph` 스키마에(G6) | **예** |
| Q5 | PostgreSQL 테스트를 기본 경로 밖 `tests/postgres/`로(G34) | **예**(CLAUDE.md 단위 테스트 명령을 바꾸지 않아도 된다) |
| Q6 | NUL이 든 md·txt를 업로드 단계에서 거절할지(F9) | 이번에는 하지 않고(API 동작 변경) 실패로 드러나게 둔다. 원하면 별도 BUG |
| Q7 | `job` 절 값(임대 300초·여유 60초·하트비트 15초·폴링 15초·횟수 3) | 권고값(슈퍼바이저 확정, v2에서 `safety_seconds` 추가) |
| Q8 | reconcile 검사 13 | **확정**: 13 = CR-009 작업 큐, CR-010 = 14 |
| Q9 | 평가 target 기본은 SQLite로 두고 `--ops-db eval`을 선택으로(G32) | **예** |
| Q10 | 이름 규칙(G39)의 형식과, 기준 개정에 `server_default`를 두지 않는 것(G40) | **예**. 고유 제약은 `%(column_0_N_name)s`(v2). 기존 SQLite 파일의 이름 없는 제약은 그대로 둔다(F2에서 정리) |

---

## 10. CLAUDE.md 문장(사용자가 반영)

코딩 에이전트는 CLAUDE.md를 고치지 않는다. C9-U0~U5가 모두 머지된 뒤(또는 U0 머지 때 '명령어'의 compose 줄만 먼저) 사용자가 아래로 바꾼다.

**기술 스택**
- 82행의 `langgraph-checkpoint-sqlite, neo4j(공식 드라이버), sqlalchemy 2.0,`을 다음으로:
  `langgraph-checkpoint-sqlite, langgraph-checkpoint-postgres, neo4j(공식 드라이버), sqlalchemy 2.0, alembic, psycopg[binary] 3, psycopg-pool,`
- 84행의 `testcontainers[neo4j]`를 `testcontainers[neo4j,postgres]`로
- 87행 앞에 한 줄을 더한다:
  `- PostgreSQL(Docker Compose postgres·postgres-eval, 이미지 태그 고정, 127.0.0.1에만 연다)이 운영 DB·체크포인터·작업 큐를 맡는다(CR-009). 드라이버는 postgresql+psycopg뿐이다. 단위·gold 테스트, 데모 백엔드, 평가 target 기본, Studio는 SQLite로 돈다. 운영 DB 스키마는 PostgreSQL에서 Alembic(src/registry/migrations)만으로 바꾼다.`

**명령어**
- 94행을 다음으로:
  `- Neo4j·PostgreSQL: docker compose up -d neo4j postgres (Browser http://localhost:7474) / 평가용: docker compose up -d neo4j-eval postgres-eval (.env에 NEO4J_PASSWORD·NEO4J_EVAL_PASSWORD·POSTGRES_PASSWORD·POSTGRES_EVAL_PASSWORD가 모두 있어야 한다)`
- 94행 아래에 한 줄:
  `- 운영 DB·체크포인터 스키마 반영(서버·CLI를 끄고, --apply 없이 먼저 확인): uv run registry migrate schema / uv run registry migrate schema --apply`
- 100행(전체 테스트) 아래에 한 줄:
  `- PostgreSQL 통합 테스트(Docker 필요, 기본 실행에서 빠진다): uv run pytest -q -m postgres tests/postgres`
- 110~111행(데이터 이전 순서)을 다음으로:
  `- 데이터 이전 순서(서버·CLI를 끄고 백업한 뒤, 각 명령을 --apply 없이 먼저 확인): migrate schema → migrate reservations → migrate parts →`
  `  migrate review-payloads → migrate review-queue → migrate sources → reconcile`
- 그 아래에 한 줄:
  `- SQLite 운영 DB를 PostgreSQL로 한 번 옮기기(DATABASE_URL이 PostgreSQL이고 비어 있을 때, 서버·CLI를 끄고. 서버는 아래 셋을 마친 뒤 켠다): uv run registry migrate ops-db --from sqlite:///data/ops.sqlite [--apply] → uv run registry migrate checkpoints --from data/checkpoints.sqlite [--apply] → uv run registry reconcile`

**하지 말 것**
- 64~65행을 다음으로:
  `- 테스트 컨테이너 밖에서 파괴 명령을 실행하지 않는다: docker compose down -v, docker volume rm(registry-postgres·registry-postgres-eval), MATCH (n) DETACH DELETE n,`
  `  사람·에이전트가 psql·스크립트로 운영 PostgreSQL에 직접 실행하는 DROP·TRUNCATE·DELETE 문, data/ 삭제. 평가 DB(Neo4j·PostgreSQL) 초기화는 registry eval prepare로만 한다.`
  `  Studio(langgraph dev)는 .env.studio로만 돌린다.`
  (v2, 25 R7: 앱 코드의 정당한 DELETE(저장분 `draft_edit` 삭제 등)는 금지 대상이 아니다)
- 68~69행의 PostgreSQL 문장 뒤에 덧붙인다:
  `운영 DB 코드에서 방언(sqlite·postgresql)으로 분기하는 곳은 dburl.py·SqlOpsRepo의 엔진 생성·context.py 조립·schema.py뿐이다. 새 표·열·인덱스는 모델·Alembic 개정·(기존 SQLite 파일용) 고정 DDL 표를 함께 바꾼다.`

**멈추고 물어볼 것**(선택): '운영 DB 스키마 변경' 뒤에 `(Alembic 개정 포함)`을 더한다.

---

## 검토 반영(v2)

슈퍼바이저 결정: 모든 결함·권고·사소를 권고대로 반영하고 겹치는 지적은 하나로 합쳤다. 슈퍼바이저 추가 입력(CR-010 db 재검토)도 함께 적는다.

| 지적 | 내용 | 반영 위치 |
|---|---|---|
| 25 D1 | 같은 프로세스가 자기 작업을 회수 → 절전 뒤 같은 thread에 그래프 둘 | G25 ①(다른 인스턴스 행만 회수), G24 ①(`claimed_by`에 프로세스 시작마다 새 인스턴스 ULID), G20·4.2절 `done(abandoned=True)`, 5.3절, 6절 U3 '자기 인스턴스는 회수하지 않는다', I8, F12 |
| 25 D2 | 넣기 틈이 검사 12에 안 보임, 제안이 queued로 남음 | G22(틈 셋과 처리), G26(시작 정리: 살아 있는 작업 행 없는 제안·`api_action`만), G27 ①(검사 12 = '살아 있는 작업 행 없음' 하나), 4.2절 `JobAudit.orphans`, 6절 U3 ⑤⑥, R9 |
| 25 D3 | `LeaseLost`가 실패로 기록돼 새 소유자의 processing을 덮음 | **G42**(포기, `_drive`·`_execute`에서 먼저 거름), 4.2절 `LeaseLost` 처리 규칙, 6절 U3 ④ |
| 25 D4 = db D1 | 사전 검사가 queued만 봄 → queued 0이면 회수 안 됨 | G23 사전 검사 `EXISTS queued OR EXISTS 만료 running(다른 인스턴스)`, 5.3절, 6절 U3 'queued 0 + 만료 running' |
| 25 D5 = db D3 | `retry --from-processing`과 회수가 같은 thread를 동시에 | G27 ③(claim과 같은 쓰기 세션에서 `attempts` 펜스로 `failed(superseded_by_cli)`), 4.2절 `supersede_for_cli`(v2.1에서 `JobAudit` 밖 저장소 함수로 옮기고 범위를 queued·만료 running으로 좁힘), 4.6절, 5.1·5.3절, 6절 U3 `test_cli_run.py` |
| 25 R1 | 결과 정리를 회수 트랜잭션 안에서 하면 중첩 쓰기 | G25 ③(회수 커밋 → 정리 → 실패는 검사 13), 5.1절, 6절 U3 '회수' |
| 25 R2 | 펜스 지점을 시그니처로 | G42 ①(`fence` 인자, `on_node`·`record_payload`·`_record_result`·`update_action`·`discard_draft_edits` 앞), 4.2절 service 시그니처, G42 ③(체크포인터 쓰기는 펜스하지 않는 판단) |
| 25 R3 = db R1 | 단조 시계, 펜싱 여유, 하트비트 예외 | G24 ②③⑤(`time.monotonic()`, `job.safety_seconds` 60, 검증기 `lease > node_budget + safety + 2 × heartbeat`, 하트비트 예외는 그 회차 실패로만, 노드 시간 초과 경고 로그), 4.4절, 6절 U0·U3 |
| 25 R4 | 쓰기 엔진이 READ COMMITTED여야 하는 이유와 테스트 | G7, 6절 U1 '격리' |
| 25 R5 = db D2 | 기준 개정의 `CREATE SCHEMA`가 SQLite에서 안 돈다 | G11 ①(개정에 방언 분기 없음), G29 순서 'Alembic 커밋 → 스키마 생성 → setup', G6, G17, G19, 4.3절, 6절 U1 |
| 25 R6 | 검사 번호 확정 | 머리말, G27 ②, 4.6절, 7.2절, Q8(13 = CR-009, CR-010 = 14) |
| 25 R7 | CLAUDE.md 금지 문안을 좁힌다 | 10절 '하지 말 것', 5.5절 |
| 25 S1 | `node_budget`의 '노드 하나 = LLM 호출 하나' 가정 | G24 ④, 6절 U3 `test_node_llm_calls.py` |
| 25 S2 | 풀(15) < 요청 스레드 풀(40) | G10, R16 |
| 25 S3 | `job_recovery.plan`의 start 표본(in_review를 쓴 뒤 죽음) | G25 ④, 6절 U3 `test_job_recovery.py` |
| 25 S4 | 서버는 두 이전 명령을 마친 뒤 켠다 | G31, 8.3절 README, 10절 이전 명령 줄 |
| 25 S5 | U0 뒤 `uv sync` 전 `pyvenv.cfg` 확인 | 7.2절 체크리스트 |
| db R2 | 긴 명령과 세션 시한, `setup()` 순서 | G9(`registry-migrate` 연결, `SET LOCAL … = 0`), G29·G19 순서, G30, 5.1·5.2절, 6절 U1·U2 |
| db R3 | SQLite 개정 batch 모드, 부분 인덱스 조건 비교 | G11 ①③, G38 규칙 12, 6절 U1 |
| db R4 | 실행 중 로캘 확인, NULL 정렬 | G11 ①(`datlocprovider`·`datlocale` 확인 → `SchemaOutdated`), G14, G38 규칙 14, R15, 6절 U1 |
| db R5 | `migrate checkpoints`가 부분 이전을 숨김, `put` 인자 | G31, 5.4절, 6절 U4 |
| db R6 | 평가 가드의 URL 비교가 약함 | **G43**(`registry_ops_marker`), G32 ②, G29 ④, 4.3절, 5.4절, R12, 6절 U4·U5 |
| db R7 | 쓰기 대기가 풀을 묶음 | G10(`pool_timeout_seconds` 10), 4.4절, R16 |
| db 사소 1 | `claimed_by` 길이 | G24 ①(호스트 63자), 4.3절, 6절 U3 |
| db 사소 2 | 이름 규칙 63바이트 | G38 규칙 16, G39, 6절 U1 |
| db 사소 3 | 시각 문자열 고정 폭 | G24 ②, 4.3절 |
| db 사소 4 | 빈 표의 `setval` | G30, 6절 U4 |
| db 사소 5 | `json` 형 등호 없음 | G38 규칙 15 |
| db 사소 6 | 운영 연결 `search_path` | G6, G9, 6절 U0·U1 |
| db 사소 7 | `migrate schema` 첫 줄 안내 | G29 |
| db 사소 8 | CLI 풀 크기 | G10(`cli_pool_size` 2), 4.4절, 5.1절 |
| 슈퍼바이저 추가 | 고유 제약 이름 규칙 `%(column_0_N_name)s`, 63바이트 | G39, Q10 |
| 슈퍼바이저 추가 | CR-010 새 표도 `server_default` 없음 | G40 |

### v2.1(재검토 반영)

| 지적 | 내용 | 반영 위치 |
|---|---|---|
| 25 v2 D1 = db v2 D2 | `supersede_for_cli`가 임대가 살아 있는 running까지 넘겨받음 | G27 ③(queued·만료 running만, 신선한 running이면 `ServerBusy` 거부), 4.2절, 4.6절, 5.3절, 6절 U3 `test_cli_run.py` |
| db v2 D2(b) | 펜스가 프로세스 안 상태만 봄 | G24 ③ⓒ(펜스 지점마다 DB에서 작업 행 소유 확인), 6절 U3 |
| 25 v2 D2 | 임대를 잃은 작업자의 다른 예외가 실패로 기록됨 | G42 ①②(실패 기록 두 경로 앞에서도 `fence()`, `LeaseLost`면 포기), 4.2절 처리 규칙 ②③, 5.3절, 6절 U3 ⑥ |
| 25 v2 R1 | 단조 시계가 절전을 세지 않음 | G24 ③ⓑ(경과 = max(단조, 벽)), 6절 U3 |
| 25 v2 S1 | 회수된 start의 결과 쓰기가 짐 | G25 ④(`{in_review, processing} → processing` 진입), 6절 U3 ⑦ |
| 25 v2 S2 = db v2 사소 1 | `JobAudit`의 쓰기 메서드, 같은 세션의 claim | G27 ③(`job_store.supersede_for_cli` 함수, `ops_repo._transition(s, …)`, 경계 문장), 4.2절, 머리말 Protocol |
| db v2 D1 | `setup()` 연결의 `search_path` | G19·G29 ③(체크포인터 인자로 연 별도 연결), G9 ⓒ, 6절 U2 '위치' |
| db v2 R1 | 자동 커밋 연결에서 `SET LOCAL` 무효, INVALID 인덱스 | G9(setup 연결은 시한 옵션 없이), G19·G29 ③(`indisvalid` 확인), `registry ping`, 6절 U2 |
| db v2 R2 | 포기에 상한 없음 | G24 ⑥·G25 ②(같은 `next_state`, `failed(lease_abandoned)`), G27 ②, 6절 U3 |
| db v2 사소 2 | 자기 인스턴스의 멈춘 작업이 영원히 임대 유지 | G24 ②(노드가 `node_budget + safety`를 넘기면 하트비트 갱신 중단), G25 ①, 6절 U3 |
| db v2 사소 3 | '살아 있는 작업' 정의가 여럿 | G27 ①(`is_live`·`LIVE_STATUSES` 하나), G26, 4.2절, 6절 U3 |

**C9-U0 영향(이미 구현 중인 단위)**: `dburl.py`가 연결 옵션 묶음 **셋**을 내야 한다(G9: ⓐ 운영 `search_path=public` + `lock_timeout`·`statement_timeout`·`idle_in_transaction_session_timeout`·`application_name` ⓑ 체크포인터 실행 `search_path=langgraph` + 같은 시한 ⓒ setup `search_path=langgraph` + `lock_timeout`·`application_name=registry-migrate`만). `test_dburl.py`가 셋을 확인한다. 설정 키(`postgres`·`job` 절), 의존성, compose, `tests/postgres` 골격은 v2와 같다.

---

## 변경 이력

- v1(2026-11-02): 초안. 사용자 결정(11/02)과 M0 승인에 따라 CR-008 9.2절 M1~M3을 구현 설계로 바꿨다. SQLite 전제 전수 목록(1.2절 S1~S43), 라이브러리 확인(1.3절, PyPI 휠을 scratch에서 읽음), 결정 G1~G38, 단위 C9-U0~U5, 질문 Q1~Q9
- v1 보강(2026-11-02): 슈퍼바이저 입력(CR-010 DB 검토 R1·R3, BUG-006) 반영. G8에 스냅샷 가정 목록(CR-004 이력·CR-007·CR-010 목록), G13에 삭제 순서, 새 결정 G39(MetaData 이름 규칙)·G40(`server_default` 정리)·G41(Alembic 개정 순서와 CR-010 표), 4.3절과 C9-U1 완료 기준에 `alembic check` 차이 없음, 7.3절에 `api/app.py`는 `_lifespan`만(미들웨어는 BUG-006 몫)·migrations 겹침, Q10. test/temp `5be3aa3`을 들여왔다
- v2(2026-11-02): 교차 검토 [25](결함 5·권고 7·사소 5)와 [db](결함 3·권고 7·사소 8), 슈퍼바이저 결정·추가 입력 반영. 머리말 'v2 변경 요약', 새 결정 G42(`LeaseLost`는 포기, `fence` 인자)·G43(운영 DB 표지 표), M3 결정 G20~G27 고쳐 씀, G6·G7·G9·G10·G11·G14·G17·G19·G29~G32·G38~G40 보강, 설정 키 `postgres.cli_pool_size`·`job.safety_seconds`, `pool_timeout_seconds` 10, 테스트 계획·위험(R15·R16)·CLAUDE.md 문안 갱신, 끝에 '검토 반영(v2)' 표. test/temp는 `5be3aa3` 그대로(새로 들일 것 없음)
- v2.1(2026-11-02): v2 재검토 [25 v2](결함 2·권고 1·사소 2)·[db v2](결함 2·권고 2·사소 3) 반영. G24·G25·G27·G42 고쳐 씀(넘겨받기 범위, DB 소유 펜스, 실패 기록 앞 펜스, max 시계, 포기 상한, 오래 걸리는 노드의 하트비트 중단, 회수 실행의 진입), G9·G19·G29(setup 연결·`indisvalid`), G26·G27 ①('살아 있는 작업' 함수 하나), `JobAudit`은 읽기 전용으로 되돌리고 `supersede_for_cli`는 저장소 함수로. 끝 '검토 반영' 표에 v2.1 절, C9-U0 영향 문단

---

## 구현 중 달라진 점

C9-U0·U1·U2(test/temp `c73850e`)와 C9-U5 구현에서 본문과 달라진 것을 모았다. 본문은 승인본 그대로 두고 여기에만 적는다. 결정 요약은 `docs/DECISIONS.md`의 CR-009 절, 구현 기준 문안은 PRD #ops-db·#runtime·#layout·12절 '평가 격리'다. C9-U3(작업 큐)의 행은 C9-U3이 채웠다. C9-U4(이전 도구)의 행과 마무리 교차 검토(25·db) 반영 행(B3-FIX-B)은 B3-FIX-B가 채웠다.

| 단위 | 내용 | 이유 |
|---|---|---|
| C9-U0 | **G3 서술 정정**: 잠긴 SQLAlchemy 2.1.6은 드라이버를 적지 않은 `postgresql://`를 psycopg2가 아니라 psycopg(3)으로 매핑한다. 결정('`sqlite`·`postgresql+psycopg`만 받는다')은 그대로다 | 기본 드라이버가 SQLAlchemy 판에 따라 바뀌는 것이 거부의 근거이고, 그 사실은 같다 |
| C9-U0 | 받는 드라이버 이름은 **정확히** `sqlite`·`postgresql+psycopg` 둘이다(`sqlite+pysqlite`·`postgresql+psycopg2` 등은 거부, `dburl._DRIVERS`) | 방언 판별을 한 표로 고정한다(G17) |
| C9-U0 | psycopg 연결 문자열은 `dburl.psycopg_conninfo(url, connect_args)` 하나가 만든다. URL 질의의 다른 인자(`sslmode` 등)는 옮기고, `options`·`application_name`이 있거나 같은 키가 여러 번 나오면 거부한다 | 연결 옵션은 `settings.postgres`와 역할 이름이 정한다(G9). URL로 덮으면 시한·`search_path`가 조용히 바뀐다 |
| C9-U0 | `Settings`(모든 설정 모델)가 `hide_input_in_errors=True`다 | 검증 오류 메시지에 DB URL·Neo4j 비밀번호가 그대로 실리지 않게(G36) |
| C9-U0 | `node_budget_seconds`는 LangGraph `RetryPolicy`의 지터(대기마다 0~1초)와 `max_interval` 상한을 넣지 않는다 | 지터는 LLM 밖 시간과 함께 `job.safety_seconds`(60초)가 덮는다. 넣으면 임대 검증기가 설정값과 무관한 난수 상한을 가정해야 한다 |
| C9-U1 | 테스트 픽스처를 `empty_postgres`(컨테이너 DB인지 확인한 뒤 스키마만 비움)와 `clean_postgres`(비운 뒤 `schema.apply`)로 나눴다. G34의 `clean_postgres`는 '지우고 migrate 함수' 하나였다 | 빈 DB에서 시작해야 하는 plan·apply·표지·로캘 테스트가 따로 필요하다 |
| C9-U1 | `SqlOpsRepo`는 PostgreSQL URL에 `pg`(settings.postgres)가 없으면 생성자가 아니라 엔진을 처음 만들 때 `ValueError`로 거부한다 | 조립만으로는 접속·검사하지 않는 기존 규칙(`build_context`가 파일을 만들지 않게)과 같은 시점 |
| C9-U1 | `migrate schema --apply`도 로캘이 builtin `C.UTF-8`이 아니면 개정을 적용하지 않고 거부한다(G11 ①은 엔진·ping의 실행 중 확인만 적었다) | 정렬이 SQLite와 다른 DB에 표를 만들면 나중에 볼륨을 다시 만들 때 데이터를 옮겨야 한다 |
| C9-U1 | 표지 표 둘은 서로 배타다. `apply`의 첫 트랜잭션이 로캘과 함께 다른 표지 표를 보고, 있으면 개정도 체크포인터 setup도 하지 않는다(③에서도 다시 본다) | C9-U1 db 검토 R2: 평가 준비가 운영 DB URL로 `apply(marker=평가)`를 부르면 표지 충돌 보고 전에 운영 DB 스키마가 이미 올라갔다 |
| C9-U1 | 개정 템플릿 `migrations/script.py.mako`를 더했다(머리 주석에 작성 규칙: 방언 분기 없음, `op.batch_alter_table`, 고정 DDL은 상수, `server_default` 규칙, `downgrade`는 `NotImplementedError`, `HEAD` 함께 고치기) | 7.1절 파일 목록에 없었지만 Alembic이 새 개정 파일을 만들 때 쓴다 |
| C9-U1 | 운영 DB 계약 재실행(`test_ops_contract_pg.py`)에서 '검토 건 없이 payload만 쓰는' 테스트 하나를 사유와 함께 뺐다 | Studio 전용 경로이고 PostgreSQL은 외래 키로 거부하는 것이 맞다(G13·G33) |
| C9-U1 | 엔진 생성이 `SchemaOutdated`로 실패해도 그 실패를 기억하지 않아 다음 접근이 다시 확인한다(U1 검토 사소 1, U2도 그대로 둠) | 서버는 시작에서 멈추므로 영향은 CLI·테스트뿐이고, `migrate schema --apply` 뒤 같은 프로세스가 바로 쓸 수 있다 |
| C9-U2 | `PgCheckpointLocation`에 `timeout_seconds`(= `pool_timeout_seconds`, 풀 대기·처음 열기 시한)와 `shown`(가린 URL)을 더했다. `conninfo`는 `repr=False` | 처음 열 때 기다려 접속 실패를 시작 실패로 드러내고(CR-008 D8), 메시지에는 비밀번호 없는 URL만 쓴다(G36) |
| C9-U2 | 저장기 생성 위치 정적 검사(`SAVER_PLACES`)가 `context.py` 외에 `schema.py`(setup 연결의 `PostgresSaver`만)와 U4의 `checkpoint_migration.py`를 허용한다 | G18의 '여는 곳 하나'는 실행 그래프 기준이다. setup·이전 도구는 그래프를 열지 않는다 |
| C9-U2 | 잠금 회귀 테스트는 `ConnectionPool`을 상속한 기록 풀로 '연결을 빌릴 때 저장기 잠금을 쥐고 있었는가'를 본다(라이브러리 소스를 읽지 않는다) | 판 올림 때 내부 구조가 바뀌면 동작으로 드러난다(R7) |
| C9-U5 | **체크포인터 setup 직렬화**(C9-U2 db 검토 R1): setup 연결이 세션 advisory 잠금을 `pg_try_advisory_lock`으로 **시도만** 하고, 쥐었을 때만 `CREATE SCHEMA IF NOT EXISTS langgraph` → `setup()` → 상태 확인을 한다. 못 쥐면 setup을 건너뛰고 문제('다른 apply가 setup 중')로 보고한다(종료 코드 1). 키는 운영 쓰기 잠금과 **다른** `schema.CHECKPOINTER_SETUP_LOCK_KEY`다. `CREATE SCHEMA`는 G29 ②의 SQLAlchemy 자동 커밋 연결에서 setup 연결의 잠금 안으로 옮겼다 | 같은 키(검토 권고)면 setup을 쥔 쪽의 CREATE INDEX CONCURRENTLY가 그 키를 기다리는 다른 apply의 열린 트랜잭션(①)을 기다려 교착이 된다. 기다리는 `pg_advisory_lock` 문장도 열린 트랜잭션이라 같은 이유로 시도만 한다. 동시에 돈 `CREATE SCHEMA IF NOT EXISTS`도 `pg_namespace` 고유 키 충돌을 낼 수 있다. 테스트: 잠금을 쥔 채 apply하면 건너뜀(pg_locks로 확인), setup 중 그 연결이 잠금을 쥠, 두 apply 동시 실행에서 예외·PK 충돌·INVALID 없음 |
| C9-U5 | `migrate schema` 출력 **둘째 줄**에 'setup 연결의 `lock_timeout`이 CREATE INDEX CONCURRENTLY 대기에도 걸려, 서버·CLI를 켠 채면 체크포인터 인덱스가 INVALID로 남을 수 있다'를 안내한다(`MIGRATE_SCHEMA_INVALID_NOTE`) | C9-U2 db 검토 사소 1. 첫 줄(G29)은 테스트가 고정한 문장이라 그대로 두고 줄을 더했다 |
| C9-U5 | `open_graph_at`(PostgreSQL)이 열 때 `langgraph`의 INVALID 인덱스를 경고 로그 한 줄로 알린다(시작은 거부하지 않는다) | C9-U2 db 검토 사소 2. INVALID 인덱스는 쓰기를 막지 않고 읽기만 느리게 한다 |
| C9-U5 | CLI `_pipeline`이 `open_graph`가 실패해도(`SchemaOutdated` 등) 끝에서 `close_context(ctx)`로 운영 DB 엔진·Neo4j 드라이버를 닫는다 | C9-U2 db 검토 사소 3. `_backend`와 같은 모양 |
| C9-U5 | 평가 PostgreSQL 코드는 `stores/eval_ops_db.py`(`preflight`·`prepare`·`check`, 거부 판단 순수 함수 `url_problems`·`guard_problem`), `eval_db.py`는 감싸는 함수 둘(`preflight_ops_db`·`prepare_ops_db`, `EvalRefused`로 바꿈)이다 | 7.1절 파일 소유대로. 거부 판단을 순수 함수로 두어 Docker 없이 가짜 URL·가짜 조회 결과로 시험한다 |
| C9-U5 | `eval prepare`는 평가 PostgreSQL의 거부 판단(①②③)을 Neo4j 평가 DB를 비우기 **전에** 읽기만으로 먼저 하고, 비우는 트랜잭션 안(쓰기 잠금 아래)에서 ②③을 다시 본다. G32는 'Neo4j 준비 뒤'였다 | 거부될 준비를 위해 Neo4j 평가 DB를 먼저 지우지 않는다. 안쪽 재확인이 미리 보기 뒤에 생긴 표지도 막는다 |
| C9-U5 | 운영 표지는 `public`뿐 아니라 **어느 스키마에 있어도** 거부한다(`pg_class` 전체). 평가 표지는 `public`에 있을 때만 인정한다 | 운영 DB를 지우지 않는 쪽으로 넓게, 지워도 되는 쪽으로 좁게 |
| C9-U5 | 평가 표지 표를 비우기(`DROP SCHEMA … CASCADE` → `CREATE SCHEMA public`)와 **같은 트랜잭션**에서 다시 만든 뒤 `schema.apply(marker=평가)`를 부른다 | 뒤의 apply가 중간에 실패해도(체크포인터 setup 등) 다음 prepare가 '평가 표지 없음 + 표 있음'으로 막히지 않는다 |
| C9-U5 | 거부 문장의 연결 실패·잠금 대기 실패(`OperationalError`)도 `EvalRefused`(종료 코드 1, 비밀번호 없는 메시지)로 보인다 | 운영자에게 원인과 대상 URL(가린 것)을 한 줄로 |
| C9-U5 | `run_eval.py --ops-db`는 `temp`(기본, 호출마다 임시 SQLite)·`eval` 두 값이다. `eval`이면 `EVAL_DATABASE_URL`이 없거나 PostgreSQL이 아니면 접속 전에, 평가 표지 없음·운영 표지 있음·개정이 HEAD가 아니면 Neo4j 확인 뒤에 종료 코드 2로 끝낸다. 저장소는 `SqlOpsRepo(…, application_name="registry-eval", pool="server")` 하나를 target들이 같이 쓰고 실험 metadata에 `ops_db`를 남긴다. `TargetDeps.shared_ops`(기본 None)로 넘긴다 | target이 `max_concurrency` 스레드에서 돈다. 같이 쓰는 저장소는 target이 닫지 않고 run_eval이 닫는다 |
| C9-U3 | 시작 정리는 `context.clean_up_at_start(backend, queue)` 하나이고, 영속 큐면 `JobAudit.orphans`를 읽고 쓰는 대신 쓰기 함수 `job_store.fail_orphans(ops)`가 쓰기 세션 하나에서 같은 판정(`_orphans`, `LIVE_STATUSES`)으로 다시 읽고 바꾼다. 고아 `api_action`의 error는 `server_restarted`. `_lifespan`은 대기열을 만들고(`Backend.make_queue`) 정리한 뒤 `Runner(queue=…)`로 넘기며, 이 둘이 실패해도 조립을 닫는다 | `JobAudit`은 읽기 전용으로 남기고(25 v2 S2), 읽기와 쓰기 사이의 틈 없이 같은 판정을 쓰려고 |
| C9-U3 | 검사 12의 `live_reviews`와 넘겨받기는 **파이프라인** 작업 행만 본다(같은 검토 건의 propose 작업 행은 처리 중이라는 증거가 아니고, CLI가 넘겨받지도 않는다) | propose는 review_task를 processing으로 바꾸지 않는다(E21) |
| C9-U3 | 검사 13(`JobFindings`): 어긋남 = 임대가 끝난 running + 상한 실패(`lease_expired`·`lease_abandoned`) 중 정리가 빠진 것(검토 건 processing이고 살아 있는 작업 없음, `api_action`·제안이 아직 진행 중) + 작업 행 없는 진행 중 제안·`api_action`. 정보 = queued 수, 상한 실패 누계. PRD 초안의 '종결된 검토 건의 살아 있는 작업'은 넣지 않았다 | 작업 행은 지우지 않으므로(G28) 상한 실패를 모두 어긋남으로 세면 reconcile이 영영 깨끗해지지 않는다. 종결된 검토 건의 살아 있는 작업은 꺼내면 진입에 져서 `skipped`로 끝난다 |
| C9-U3 | 하트비트: 자기 작업의 마지막 성공 뒤 경과가 `lease_seconds` 이상이면 갱신하지 않고 '잃음'으로만 표시한다. 하트비트 스레드는 처음 `take(block=True)`에서 띄우고(동기 모드는 `beat()`를 부르는 쪽이), 닫힌 뒤 쥔 작업이 없으면 멈춘다. 펜스에서 직전 노드가 `node_budget`을 넘었으면 경고 로그(db R1) | G25 ① '하트비트가 잃음으로만 표시'의 구체화. 테스트는 시계를 주입하고 실제 시간을 기다리지 않는다 |
| C9-U3 | `created_at`은 인스턴스 안에서 단조 증가(벽시계가 같거나 뒤로 가면 마이크로초를 민다) | Windows의 벽시계 해상도(약 15ms)에서 같은 시각의 두 행이 job_id(ULID 무작위 부분) 순으로 뒤바뀌어 '넣은 순서'(P3)가 깨진다 |
| C9-U3 | `done()`은 DB 오류를 로그로만 남기고 작업 스레드를 죽이지 않는다. **B3-FIX-B로 바뀜**: 지역 상태를 버리지 않고 그 행을 '끝내는 중'으로 쥔 채 두고, 하트비트 회차마다 같은 done(포기면 포기) 쓰기를 다시 한다. 써지거나 펜스에 지면(다른 쪽이 가져감) 놓는다. 그동안 그 행은 하트비트를 갱신하지 않고, DB 행이 running이라 같은 검토 건의 다음 작업은 꺼내지 않는다. DB가 계속 실패해 프로세스가 끝나면 임대가 끝난 뒤 다른 인스턴스가 회수한다(회수된 작업의 settle·진입 규칙이 다른 쪽의 processing을 지킨다) | 자기 인스턴스는 회수하지 않는다(G25 ①). C9-U3판은 실패 한 번으로 재시작까지 행이 running에 남아 마무리 검토 25 D1의 전제가 됐다(25 D1 ②) |
| C9-U3 | 실행기는 첫 쓰기(`api_action` running) 앞과 결과 뒤 자기 쓰기(처리 단계·저장분·`api_action` done) 앞에도 펜스를 부른다. `Runner.execute`는 결과 문자열을 돌려주고 `ABANDONED`면 `done(job, abandoned=True)`. 회수된 propose는 `job_recovery.plan`(`fail_proposal`)대로 queued·running → `failed(server_restarted)` | G42 ①의 '자기 쓰기 앞'을 지점으로 고정 |
| C9-U3 | `PIPELINE_KINDS`(와 새 `RESUME_KINDS`)를 `registry/jobs.py`로 옮기고 `api/runner.py`가 다시 내보낸다. 넘겨받기의 claim은 `ops_repo._claim`(→ `_transition`, 지면 `ReviewBusy`), 펜스 `attempts`가 어긋나면 `ServerBusy(None)`로 claim까지 롤백 | `stores/job_store.py`가 `api/`를 import하지 않게(G20). `_claim`은 `_transition`에 '지면 다시 읽은 상태로 ReviewBusy'를 더한 같은 규칙 |
| C9-U3 | CLI는 영속 큐 여부를 `context.uses_durable_queue(settings)`(서버 조립과 같은 판정)로 정하고, 영속 큐의 `--from-processing` 경고 문장은 '서버가 돌리는 중이면 거부, 대기·만료 작업은 넘겨받음'으로 바꿨다 | 같은 thread 둘을 경고하던 문장은 영속 큐에서는 거부로 대신한다 |
| C9-U3 | `job` 표의 시각·error 열은 길이 없는 `String()`(PostgreSQL `VARCHAR`)이다(4.3절 표는 TEXT) | 다른 표의 시각 열과 같은 형(G12). 길이 제한 없음은 같다 |
| C9-U3 | 실행기 + 영속 큐 테스트는 `tests/unit/test_runner.py`·`test_api.py`가 아니라 새 `tests/unit/test_runner_durable.py`에 모았고(수명 주기 시작 정리 포함), 공용 도구는 `tests/job_util.py`(주입 시계·문장 기록) | 기존 파일은 메모리 큐 동작을 그대로 지키는 회귀로 남긴다 |
| C9-U3 | 완료 기준의 '로컬 PostgreSQL에서 서버를 띄워 강제 종료 → 재시작' 확인은 testcontainers 종단 테스트(`test_job_store_pg.py`의 재시작 회수·실행기 닫기 뒤 새 실행기)로 대신했다 | 이 단위는 사용자 로컬 서비스와 `.env`를 쓰지 않는다(슈퍼바이저 지시) |
| C9-U4 | **낡은 원본**: 이 코드의 `SqlOpsRepo`가 아직 열지 않은 SQLite 파일에 없는 표는 0행, 없는 널 허용 열은 NULL로 옮긴다(그 파일을 열 때 `create_all`·`_ADD_COLUMNS`가 만드는 것과 같다). 없는 NOT NULL 열, 모델에 없는 열, 행이 있는 모델 밖 표는 거부한다 | 설계는 '원본 = 현행 스키마'를 가정했다. dev-reset 백업(10/31)처럼 CR-004·CR-006 열이 없는 파일을 옮길 수 있어야 한다. 값을 지어내지 않고 잃지 않는 범위만 받는다 |
| C9-U4 | `migrate checkpoints`도 대상에 운영 표지 표(`registry_ops_marker`)를 요구한다 | G43은 `migrate ops-db`만 적었다. 체크포인트도 운영 DB로 준비된 곳에만 옮긴다 |
| C9-U4 | 원본 SQLite는 두 명령 모두 읽기 전용 URI(`mode=ro`)로 연다(ops-db는 NullPool + BEGIN 하나로 검사·복사가 같은 스냅숏) | 원본을 만들거나 고치지 않는다(WAL 전환·`create_all` 없음) |
| C9-U4 | 종료 코드: DB 오류는 1, 인자 오류(원본 없음·SQLite 아님·대상이 PostgreSQL 아님)는 2 | 운영자가 '다시 시도'와 '명령을 고침'을 구별한다 |
| C9-U4 | 완료 기준: 백업(`D:\opms_backup\20261102-dev-reset`)의 **사본**(복사본으로만)으로 확인했다. ops-db 13표 검증, checkpoints 45 thread·351 체크포인트(U4 보고) | 백업 원본은 읽지도 고치지도 않는다 |
| B3-FIX-B | **회수된 작업이 다른 쪽의 processing을 가져가지 않는다**(마무리 검토 db D1·25 D1): ① `job_recovery.plan`의 `settle`(그래프가 이미 review interrupt에서 멈춘 start·retry는 다시 돌리지 않고 진입하지 않으며(**b3-fc로 바뀜**: 아래 b3-fc 행처럼 ②의 진입 뒤 자기 processing을 in_review로 되돌린다), `service.settle_paused`가 빠진 그 라운드 payload를 체크포인트의 interrupt 값으로 기록하고 결과 필드를 in_review → in_review로 맞춘다) ② 그 밖의 회수된 파이프라인 작업의 진입은 `JobQueue.enter_recovered`(새 선언): 쓰기 세션 하나에서 펜스 → 같은 검토 건에 나중에 넣은 살아 있는 작업이 있으면 진입하지 않음 → `{in_review, processing} → processing` ③ CLI의 모든 파이프라인 진입(resume·retry·retry --from-processing)이 `supersede_for_cli` 규칙(신선한 running 거부, queued·만료 running 넘겨받기) | G25 ④의 `{in_review, processing}` 진입은 processing의 소유자를 구별하지 못해, done 전에 죽은 첫 시도의 행이 재시작 뒤 웹 승인(I6)이나 CLI resume(I1)이 잡은 processing에 들어갔다. 웹 쪽은 ②가, CLI 쪽은 ③이 실제 방어선이다(CLI는 작업 행이 없어 ②로는 보이지 않는다). 25 보완(방법 A·B): A를 택했다(G42 행 근거) |
| B3-FIX-B | 상한 실패의 결과 정리는 회수·포기와 **같은 쓰기 세션**이고, 검토 건 processing → failed는 다른 살아 있는 파이프라인 작업 행이 없을 때만이다. 정리 쓰기가 실패하면 회수도 롤백되고 다음 꺼내기가 다시 한다. **b3-fc로 바뀜**: 정리는 저장점 안이고 실패하면 정리만 롤백한다(아래 b3-fc 행) | 25 S1. 커밋 뒤 정리는 그 틈에 `retry --from-processing`이 잡은 processing을 덮을 수 있었다. 세션 도우미(`_transition`·`_fail_action`·`_fail_proposal`)만 쓰므로 중첩 쓰기는 없다(G25 ③의 이유는 그대로 지킨다) |
| B3-FIX-B | `done()` 쓰기 실패는 '끝내는 중'으로 쥐고 하트비트 회차마다 다시 쓴다(위 C9-U3 행) | 25 D1 ② |
| B3-FIX-B | 펜스의 DB 소유 읽기가 DB 오류면 시간 조건만으로 판정한다(LeaseLost 아님) | db R1: 실패 기록 앞 펜스가 같은 오류를 내 `_record_failed`를 건너뛰고 검토 건이 processing에 남았다. 시간 조건을 통과했으면 다른 쪽이 아직 가져갈 수 없다 |
| B3-FIX-B | `ServerBusy` 사유 셋(`running`·`retaken`·`alive`). `alive`: 만료 running을 쥔 서버 프로세스가 다른 작업의 하트비트를 임대 안에 썼으면 넘겨받지 않는다. 그 프로세스가 그 작업 하나만 쥐었으면 구별하지 못해 남은 위험(DECISIONS 위험 R15)으로 두고 `--from-processing` 안내에 '서버를 끈 뒤'를 넣었다 | 25 R2·S2. 같은 `claimed_by`의 다른 running 행 하트비트는 그 프로세스가 살아 있다는 확실한 증거다(인스턴스 ULID는 시작마다 새 값). 반대로 증거가 없는 경우까지 막으면 서버가 죽은 뒤의 정상 복구가 막힌다 |
| B3-FIX-B | propose도 제안 행 쓰기 앞마다 펜스(25 R1). 꺼내기 사전 검사가 꺼낼 수 있는 queued만 본다(db 사소 1). 작업 스레드 모드의 꺼내기 DB 오류는 스레드를 죽이지 않는다 | 정리를 같은 세션으로 옮기며 꺼내기가 정리 오류도 올리게 됐다. 그 전에도 일시 DB 오류가 작업 스레드를 끝냈다 |
| B3-FIX-B | 이전 도구: checkpoints 원본 저장기의 `setup()`을 건너뛴다(`is_setup`·`_has_task_path`, db R2), ops-db dry run이 JSON `NaN`·`Infinity`를 거부 사유로(db R3)·JSON 안 NUL을 참고로(db 사소 2) 보인다, checkpoints의 '대상이 앞섬' 상태(db 사소 3) | 읽기 전용 연결에서 WAL이 아닌 파일·옛 스키마가 실패했다. dry run이 깨끗한데 `--apply`가 중간에 실패하면 안 된다 |
| B3-FIX-B | 평가: `eval_ops_db.check`도 URL 비교(db R5), Neo4j를 비운 뒤 PostgreSQL이 거부되면 '평가 DB 둘이 맞지 않는다' + 종료 코드 1(db R4), 삭제 표 수에서 평가 표지 표 제외(db 사소 6), `CREATE SCHEMA public` 소유자 docstring(db 사소 5) | 순서를 바꾸지 않은 근거는 DECISIONS G32 행 |
| B3-FIX-B | 운영 사실 둘을 문서에: 넘겨받기의 신선/만료는 같은 호스트 시계 전제, 노드가 멈춘 작업은 재시작까지 running이고 검사 13이 보고(db R6). `ops_db_migration._IN_FLIGHT` 머리 주석의 지난 계획 문장을 지움(25 S3) | PRD #runtime '재실행', README, `job_store` 머리 docstring |
| B3-FIX-B(b3-fc) | 상한 실패의 결과 정리(`_clean_up`)는 회수·포기와 같은 쓰기 세션의 **저장점**(`begin_nested`) 안이다(`_clean_up_isolated`). 정리 문장이 실패하면 정리만 롤백하고 경고 로그(예외 포함)를 남기며, 작업 행 failed(lease_expired·lease_abandoned)와 같은 세션의 꺼내기는 커밋된다. 빠진 정리는 검사 13의 `uncleaned`가 보고한다(검토 건 processing·살아 있는 작업 없음, 또는 api_action·제안 진행 중). '다른 살아 있는 파이프라인 작업 행이 없을 때만 processing → failed' 조건은 그대로다 | db 검토(B3-FIX-B 뒤): 세션째 롤백이면 정리가 매번 실패할 때 다음 폴링이 같은 행을 먼저 회수하다 또 실패해 큐 전체가 멈췄다(`take_failures`만 늘었다). B3-FIX-B 전에는 정리 실패가 격리됐다. PostgreSQL은 실패한 문장이 트랜잭션을 중단 상태로 만들어 저장점 없이 예외만 잡으면 이후 문장이 모두 실패한다(`tests/postgres`가 저장점 없이 실패함을 확인). 포기(`_abandon`)도 같은 도우미를 쓴다(정리 실패로 '끝내는 중'에 머물지 않는다) |
| B3-FIX-B(b3-fc) | **settle도 진입 판정을 거친다**: 회수된 파이프라인 작업은 settle을 포함해 모두 먼저 `enter_recovered`(쓰기 세션 하나: 펜스 → 나중에 넣은 살아 있는 파이프라인 행이면 진입 안 함 → **이 작업 것이 아닌 진행 중 api_action이면 진입 안 함**(새 조건) → `{in_review, processing} → processing`). 진입에 지면 settle은 아무것도 쓰지 않는다(결과 `settled`). 들어가면 `settle_paused`가 그 라운드 payload가 없을 때 기록하고 결과 필드와 함께 `processing → in_review`로 되돌린다(멈춘 State가 in_review가 아니거나 쓰기가 실패하면 실패로 기록). 진입하지 않은 재개 작업의 api_action이 아직 진행 중이면 바로 failed(error `recovery_skipped`, `runner.RECOVERY_SKIPPED`) | 25 B3-FIX-B 확인 D1: 다시 처리(retry)는 넣을 때 failed → processing을 잡는데 settle은 `{in_review} → in_review`만 해 자기 processing이 남았다(검사 12, `--from-processing` 필요. B3-FIX-B 전에는 진입 → 재생 → in_review). 진입 뒤의 processing은 이 작업의 것이다: CLI는 작업 행을 넘겨받아야 들어오고(신선한 running이면 ServerBusy), 웹 재개는 in_review에서만, 다시 처리는 failed에서만 들어온다. 새 조건은 웹 재개의 넣기 틈(G22: api_action과 진입은 커밋, 작업 행은 아직)에 settle이 그 processing을 in_review로 되돌리지 않게 한다. 25 사소 S1: 오류 문자열은 닫힌 값 중 맞는 것이 없어 새로 두었다(`superseded_by_cli`는 CLI 넘겨받기 뜻이라 쓰지 않음). 다시 요청하면 된다 |
| b3-fd | CLI 넘겨받기(`supersede_for_cli`)가 넘겨받은 재개 작업 행의 `api_action`도 같은 쓰기 세션에서 failed(`superseded_by_cli`)로 바꾼다(queued·running만, `_fail_action`) | opms-16 유지보수 검토(재현 D): 작업 행만 바꾸면 그 api_action이 queued로 남아 GET /actions가 끝나지 않고(검사 13 고아), 같은 인스턴스가 다음 라운드 작업을 포기·재꺼냄하면 `enter_recovered`의 '이 작업 것이 아닌 진행 중 api_action' 조건에 걸려 진입하지 않아 검토 건이 작업 없는 processing에 남았다. 테스트 `tests/unit/test_cli_supersede_action.py`, `test_job_store_pg.py::test_supersede_fails_the_action_of_a_taken_over_resume_on_postgres` |
| maint-1 | **G25 ④ `retry` → `retry`의 실행**: `service.retry_run`은 체크포인터에 thread가 없으면 입력 없이 잇지 않고, 처리 시작과 같은 문서 입력(`_document_input`, source_doc)으로 처음부터 돈다. 회수 판정(`job_recovery.plan`)은 그대로다. 실행기는 첫 쓰기(`api_action` running)와 결과 뒤 쓰기(처리 단계·저장분·`api_action` done)의 실패도 작업 실패로 기록하고, 실패 기록마저 쓰지 못한 작업(`runner.UNRECORDED`)은 `done(job, abandoned=True)`로 돌려놓는다(`max_attempts`로 끝난다) | opms-16 유지보수 검토(재현 C·B·F): 그래프 첫 체크포인트 전에 실패한 검토 건은 다시 처리·`retry --from-processing`·회수 모두 빈 thread를 입력 없이 돌려 `EmptyInputError`로 영영 failed였다. try 밖 쓰기가 일시 오류로 실패하면 검토 건이 processing, `api_action`이 queued·running에 남고 영속 작업 행은 done이 됐다. 테스트 `test_api_claim.py`·`test_cli_run.py`·`test_runner.py`·`test_runner_durable.py` |
| C9-U5 | Studio(G33): 코드 변경 없음. `.env.studio` 머리말 주석과, `.env`가 PostgreSQL이어도 `.env.studio`의 SQLite가 이기고 체크포인트 위치가 SQLite 파일 쪽임을 보는 단위 테스트(`test_context.py`)를 더했다 | 설계대로 |

**문서(C9-U5)**: PRD 머리말 'CR-009 변경' 상자, '이 문서의 쓰임', 2절 표(Compose·운영 DB·인터페이스·API·테스트 행), #ops-db(백엔드·스키마 관리·PostgreSQL 전용 객체·동시성 규칙·`job` 표 행·PostgreSQL 전제·백업·체크포인터), #runtime(재실행·검사 12·검사 13·운영 순서·한 번뿐인 이전·동시성 I2·I3·I7·I8·체크포인터 주의·시작 정리·재확인 논증), 12절 '평가 격리', #layout, #done, 개발 순서 끝 문단. DECISIONS 'CR-009' 절(결정 요약 G1~G43, 운영 순서와 처음 설치, 업그레이드 확인, 남은 위험·후속 F1~F12. F2에 기존 SQLite 파일의 이름 없는 제약 목록), CR-008 계획·후속 표의 'M1~M3 완료' 갱신. README(처음 설치, PostgreSQL 절, 명령 표, 평가 절). 3차 묶음 요약 절과 CLAUDE.md(설계서 10절 문안)는 슈퍼바이저 몫으로 두었다. U3·U4 내용은 설계 기준으로 적고 '(U3·U4 구현 반영 예정)'을 붙였다. U3 부분은 C9-U3이 구현 기준으로 채웠다(PRD `job` 행·재실행·검사 12·13·I8·시작 정리, DECISIONS G20~G28·G41·G42)
