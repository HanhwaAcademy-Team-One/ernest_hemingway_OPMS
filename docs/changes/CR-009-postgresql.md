# CR-009 PostgreSQL 도입: 운영 DB·체크포인터·영속 작업 큐(CR-008 9.2절 M1~M3 구체화)

- 상태: **v1(설계 초안, 교차 검토 전)**. 3차 묶음 공통 지침(`D:\opms_wt\batch3-brief.md`)을 따른다
- 작성: 2026-11-02, 3차 묶음 설계 세션(슈퍼바이저 opms-56 지시)
- v1 보강(같은 날, 슈퍼바이저 입력: CR-010 DB 검토 R1·R3, BUG-006): 읽기 스냅샷 가정의 목록(G8), MetaData 이름 규칙(G39), `server_default` 정리(G40), Alembic 개정 순서와 CR-010 표(G41), 외래 키와 삭제 순서(G13), 완료 기준 `alembic check`, `api/app.py` 미들웨어 부분 불변(7.3절). test/temp `5be3aa3`(CLAUDE.md 모델 문안, BUG-005, CR-011 머지)을 들여왔다. CR-011은 `llm.request_timeout`·`retry`를 바꾸지 않아 임대 계산(G24)은 그대로다
- 기준: test/temp `735874e`(CLAUDE.md B안 반영 뒤), 보강 때 `5be3aa3`, docs/PRD.md(앵커로 참조: #ops-db, #runtime, #layout), docs/DECISIONS.md, CLAUDE.md, CR-008 설계서(특히 3.2절 P14~P16, 9.1절 R2~R4, 1.4절 D6, 9.2절 M0~M5, '구현 중 달라진 점(B2-FIX-A)')
- 원문: 사용자 결정(11/02) "postgresql은 바로가자. neo4j 띄울 때 도커로 같이 띄우면 될 것 같은데". 지침 4번 "PostgreSQL 바로 도입. Neo4j와 함께 docker compose로 띄운다(M0 의존성 승인됨)"
- 결정 번호: `G1`~`G41`(3절). 단위: `C9-U0`~`C9-U5`(7절)
- 이 문서의 성격: CR-008 9.2절의 계획(M0~M5)을 **이번에 구현할 설계**로 바꾼다. M1(운영 DB)·M2(체크포인터)·M3(영속 작업 큐)을 넣고, M4(다중 프로세스)·M5(ERP·MES outbox)는 넣지 않되 이음매를 남긴다(G1)
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'. 사용자가 M0을 승인했고, 나머지는 슈퍼바이저 확정을 요청한다):
  - **의존성(사용자 승인 11/02, 정확한 판은 G4)**: `psycopg[binary]==3.3.6`, `psycopg-pool==3.3.3`, `langgraph-checkpoint-postgres==3.2.0`, `alembic==1.20.0`, 개발 `testcontainers[neo4j,postgres]==4.15.0`(이미 잠긴 판에 추가 기능만)
  - **Protocol**: `JobQueue`에 선언 둘(`durable` 속성, `assert_held(job)`), `Job`에 필드 둘(`job_id`, `attempt`, 기본값 있음). 새 읽기 전용 Protocol `JobAudit`(reconcile·CLI용). `OpsRepo`·`ProposalStore`·`ProductRepo`·`OntologySource`·`DocParser`·`LLM`의 시그니처는 바꾸지 않는다
  - **운영 DB 스키마**: 새 표 `job`(인덱스 넷, 4.3절). PostgreSQL에만 `alembic_version` 표와 스키마 `langgraph`(체크포인터 표). 기존 표·열·인덱스는 바꾸지 않는다(Alembic 기준 개정은 지금 스키마 그대로). `Base`에 MetaData 이름 규칙을 더해 새로 만드는 DB의 기본 키·외래 키에 이름이 생긴다(G39)
  - **settings.yaml**: 새 절 `postgres`(키 일곱)와 `job`(키 넷), 환경 필드 `EVAL_DATABASE_URL`(4.4절)
  - **Docker Compose**: 새 서비스 `postgres`·`postgres-eval`, 이름 있는 볼륨 둘(4.5절). `.env`에 `POSTGRES_PASSWORD`·`POSTGRES_EVAL_PASSWORD`가 필요해진다
  - **CLI**: 새 명령 `registry migrate schema`·`migrate ops-db`·`migrate checkpoints`, `registry eval prepare`의 PostgreSQL 평가 DB 초기화, `registry retry --from-processing`의 '살아 있는 작업' 거부, reconcile 가번호 **검사 13**(작업 큐)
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
| **I8(새)** | 작업 행이 processing 소유의 정본이다(웹 경로). 임대를 잃은 작업자는 다음 노드 전에 멈춘다 | (해당 없음, 메모리 큐) | 임대·하트비트·자기 펜싱(G24) |

### 3.2 결정 표

| 번호 | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| **범위** | | | |
| G1 | **이번 범위는 M1(운영 DB)·M2(체크포인터)·M3(영속 작업 큐)다. M4·M5는 넣지 않는다.** 이음매(G37)만 남긴다 | 사용자 결정은 'PostgreSQL 바로'이고 다중 프로세스·외부 연동 요구는 아직 없다. M3까지가 D6(재시작 유실)·R4(소유자 구별)를 구조로 푸는 최소 단위다. M4는 `fail_stale`·`slot` 자리 수·uvicorn workers 전제를 모두 다시 정해야 해 이 CR을 두 배로 키운다. M5는 받는 쪽(ERP·MES) 계약이 없다 | M1만(재시작 유실이 남는다), M1~M5 한꺼번에(검증 범위가 너무 넓다) |
| G2 | **SQLite는 1급 백엔드로 남는다.** `config.Settings.DATABASE_URL` 기본값은 SQLite 그대로이고(단위 테스트·환경 변수 없는 실행), 개발·운영의 `.env.example`이 PostgreSQL URL을 준다. 단위·gold 테스트(`sqlite://`, 임시 파일), 데모 백엔드(임시 폴더), 평가 target(임시 SQLite), Studio(`.env.studio`)는 SQLite다 | 하드 제약: `pytest -m "not neo4j"`와 gold가 Docker 없이 통과. 같은 SQLAlchemy 모델·같은 `SqlOpsRepo`가 두 방언을 다 돈다(ORM 재작성 없음) | SQLite 제거(테스트에 Docker 필요), 테스트용 가짜 OpsRepo(실제 SQL 경로를 지나지 않는다) |
| G3 | **PostgreSQL 드라이버는 `postgresql+psycopg`(psycopg 3)만.** `Settings`의 검증기가 `DATABASE_URL`·`EVAL_DATABASE_URL`의 방언이 `sqlite` 또는 `postgresql+psycopg`가 아니면 시작을 거부한다(`postgresql://`는 SQLAlchemy가 psycopg2로 해석한다) | psycopg 3은 SQLAlchemy 2.x 표준 드라이버이고 `langgraph-checkpoint-postgres`도 psycopg 3을 쓴다. 드라이버 하나로 두 쪽이 같은 libpq·같은 연결 옵션을 쓴다 | psycopg2(유지 보수 모드, 체크포인터와 드라이버가 둘), asyncpg(비동기 전용) |
| G4 | **의존성과 판**(2주 이상 지난 판 중 최신, 잠긴 판과 호환. 1.3절): 본 의존성 `psycopg[binary]==3.3.6`(2026-09-18), `psycopg-pool==3.3.3`(2026-09-22), `langgraph-checkpoint-postgres==3.2.0`(2026-10-14), `alembic==1.20.0`(2026-09-11). 개발 `testcontainers[neo4j,postgres]==4.15.0`(판 그대로). 함께 들어오는 것: `psycopg-binary 3.3.6`, `mako 1.4.3`(2026-09-22), `markupsafe 3.0.4`(2026-10-02). `langgraph-checkpoint-sqlite==3.1.2`는 남긴다(SQLite 경로) | 제외한 더 새 판: `alembic 1.20.1`(10-22), PostgreSQL `langgraph-checkpoint-postgres`는 3.2.0이 최신이고 19일 지났다. 3.2.0이 회귀 테스트(7절 U2)에서 문제가 있으면 같은 의존 범위의 3.1.3(10-12)으로 내린다. C9-U0이 `uv add` 뒤 `uv.lock` 차이가 위 패키지뿐인지 확인한다(다른 잠긴 판이 바뀌면 멈추고 보고) | 판을 범위로(`>=`) 두기(재현성), `psycopg[c]`(Windows 빌드 도구 필요) |
| G5 | **Compose**: 서비스 `postgres`(운영)·`postgres-eval`(평가), 이미지 **`postgres:18.4-bookworm`**(18.4는 2026-08 배포. 18.6은 10-26 배포라 2주가 안 돼 제외, F8), 포트는 `127.0.0.1:${POSTGRES_PORT:-5432}:5432`·`127.0.0.1:${POSTGRES_EVAL_PORT:-5433}:5432`, **이름 있는 볼륨** `registry-postgres`·`registry-postgres-eval`(`/var/lib/postgresql`), `POSTGRES_INITDB_ARGS="--encoding=UTF8 --locale-provider=builtin --locale=C.UTF-8"`, `pg_isready` 상태 확인, 비밀번호는 `${POSTGRES_PASSWORD:?…}`·`${POSTGRES_EVAL_PASSWORD:?…}`(4.5절) | Neo4j와 같은 방식(태그 고정, 루프백만, `.env` 비밀번호). Windows Docker Desktop에서 Windows 폴더 바인드 마운트는 PostgreSQL 데이터 폴더의 권한(0700·소유자) 검사에 걸린다. 그래서 Neo4j(`./data/neo4j`)와 달리 이름 있는 볼륨을 쓴다. PostgreSQL 18 이미지는 데이터 폴더가 `/var/lib/postgresql/18/docker`이고 볼륨 지점이 `/var/lib/postgresql`이다(구현 때 이미지 문서로 확인, C9-U0 완료 기준). 정렬 규칙은 G14 | 바인드 마운트 `./data/postgres`(Windows 권한 문제), 태그 `postgres:18`(고정 아님), 5432 고정(로컬 PostgreSQL과 충돌 시 바꿀 길이 없다) |
| G6 | **운영 DB와 체크포인터는 같은 데이터베이스, 다른 스키마.** 운영 표는 `public`, 체크포인터 표는 `langgraph`(체크포인터 연결의 `options=-c search_path=langgraph`) | 컨테이너·백업(`pg_dump` 한 번)·비밀번호가 하나다. 스키마를 나누면 Alembic 비교·이전 도구·평가 초기화가 운영 표만 다루기 쉽다. PostgresSaver의 표 이름에 스키마 한정자가 없어 `search_path`로 옮긴다 | 같은 스키마(Alembic 비교에 체크포인터 표가 섞인다), 다른 데이터베이스(URL·백업이 둘) |
| **M1 운영 DB** | | | |
| G7 | **PostgreSQL 쓰기 직렬화 = `BEGIN IMMEDIATE`의 대응.** `write_session()`이 트랜잭션을 연 직후 첫 문장으로 `SELECT pg_advisory_xact_lock(:key)`(키는 상수 `OPS_WRITE_LOCK_KEY`, 바인드 인자)를 낸다. 잠금은 커밋·롤백에서 풀린다. 쓰기 트랜잭션의 격리 수준은 READ COMMITTED(기본) | CR-008 U1~B2-FIX의 정확성 논증은 모두 '쓰기 트랜잭션은 하나씩'(I2) 위에 서 있다. 같은 잠금을 DB 수준에서 걸면 그 논증이 **고칠 것 없이** 그대로 성립한다: 저장분 세 메서드, `record_payload`의 `merge`(SELECT 뒤 INSERT), `upsert_evidence`의 읽고-추가, 표시 번호, `new_part_event.id` 발급 순서 = 커밋 순서(시퀀스는 발급 순서라 잠금이 없으면 '늦게 커밋된 작은 id'가 생긴다. CR-008 M3·PRD:1328 (c)). CLI 프로세스도 같은 DB 잠금을 지난다(프로세스 사이). 쓰기 트랜잭션은 밀리초 단위이고 지금 규모(작업 스레드 ≤ 4, 사람 승인 속도)에서는 병목이 아니다(SQLite에서 이미 그렇다). 기다림 한계는 `lock_timeout`(G9)으로 busy_timeout 5초와 같게 둔다 | 행 잠금만(READ COMMITTED + `FOR UPDATE`: 모든 읽고-쓰기 메서드를 다시 감사해야 하고 워터마크를 따로 고쳐야 한다. F1에서 완화), SERIALIZABLE(직렬화 실패 40001 재시도를 모든 쓰기에 넣어야 한다), `LOCK TABLE`(표마다 잠금 순서 문제) |
| G8 | **PostgreSQL 읽기 = REPEATABLE READ + READ ONLY.** 읽기 엔진 실행 옵션 `isolation_level="REPEATABLE READ"`, `postgresql_readonly=True`. CR-008 U1b의 문장 검사(`_refuse_writes_on_read`)는 그대로 두고 허용 낱말에 `SHOW`를 더한다 | SQLite WAL 읽기 트랜잭션은 스냅샷 하나다(I7). READ COMMITTED는 문장마다 스냅샷이라 '한 읽기 세션 = 한 스냅샷'에 기대는 곳이 어긋난다. 그 가정을 쓰는 곳: 목록의 '개수와 쪽'(`list_documents`·`list_review_queue`), CR-004 결정 이력(`review_history_rows`, B2-FIX가 '한 읽기 트랜잭션'으로 모은 것), CR-007 버전 열람의 운영 DB 쪽 읽기, **CR-010 목록의 page + last_decisions**(CR-010 DB 검토 R1). 이 목록을 PRD #ops-db '동시성 규칙'에 적어, 새 읽기 메서드가 같은 가정을 써도 PostgreSQL에서 성립함을 밝힌다. 읽기 전용 REPEATABLE READ는 직렬화 실패가 나지 않는다. READ ONLY는 U1b가 남긴 한계(`nextval` 같은 함수 부수 효과)를 DB가 막는다 | READ COMMITTED 그대로(스냅샷 의미가 바뀐다), 문장 검사만(함수 부수 효과를 못 막는다) |
| G9 | **연결 옵션**(설정 `postgres`, 4.4절): `lock_timeout`(5000ms, busy_timeout과 같은 뜻), `statement_timeout`(30000ms), `idle_in_transaction_session_timeout`(60000ms), `application_name`(`registry-api`·`registry-cli`·`registry-eval`). psycopg 연결 인자 `options`로 넘긴다 | 쓰기 잠금 대기는 SQLite와 같은 5초에서 실패해야 같은 오류 경로(요청 실패·작업 failed)를 탄다. 새 나간 트랜잭션(버그)이 잠금을 쥔 채 남지 않게 한다. 운영 관찰(`pg_stat_activity`)에서 누구의 연결인지 보인다 | 기본값(무한 대기, 교착 같은 증상), 코드 상수(매직 넘버) |
| G10 | **풀 크기**(설정 `postgres`): SQLAlchemy `pool_size` 5, `max_overflow` 10, `pool_timeout_seconds` 30, `pool_pre_ping` 참. 체크포인터 psycopg 풀 `checkpointer_pool_size` 2(min 1). PostgreSQL 쪽 `max_connections` 기본 100 | 지금 SQLite QueuePool 기본(5+10)과 같은 값이라 동작이 같다(CR-008 R2). 세션은 메서드 안에서만 열고 닫으며, 쓰기는 G7로 하나씩이라 15개면 충분하다. 서버 15 + 체크포인터 2 + CLI 몇 개 < 100. 체크포인터는 저장기 잠금으로 연결을 하나씩만 쓰므로(1.3절) 2는 끊긴 연결 교체 여유다. `SqlOpsRepo(url, pg=settings.postgres)`로 받고, CLI의 직접 생성(S29)은 `context.ops_repo(settings)` 하나로 모은다 | 작업 스레드 수 기준 계산(요청 스레드 풀 40과 겹친다), 무한 overflow |
| G11 | **스키마 관리: PostgreSQL은 Alembic만, SQLite는 지금 방식.** ① PostgreSQL: `src/registry/migrations/`(Alembic, 프로그램으로 `Config` 구성, `alembic.ini` 없음). 기준 개정 `0001_baseline`은 **지금 스키마 그대로**(표 12개, 모든 인덱스·고유 제약·외래 키, `_ADD_INDEXES`·`_UNIQUE_INDEXES`의 인덱스 포함)와 `CREATE SCHEMA IF NOT EXISTS langgraph`. `0002_job`이 작업 표(G20). `SqlOpsRepo`는 PostgreSQL에서 `create_all`·`_add_missing_columns`·`_ensure_unique_indexes`를 **하지 않고** `alembic_version`이 코드의 `migrations.HEAD`와 같은지 확인만 한다(다르면 `SchemaOutdated`: '`registry migrate schema --apply`를 먼저'). ② SQLite: `create_all` + 고정 DDL 표 그대로. ③ **어긋남 검사**: 단위 테스트가 임시 SQLite 파일에 Alembic `upgrade head`를 돌린 스키마와 `create_all` 스키마를 `alembic.autogenerate.compare_metadata`로 비교해 차이가 없음을 본다(Docker 없음). 같은 검사를 PostgreSQL에서도(`postgres` 마커). 차이 허용 목록은 `_UNIQUE_INDEXES` 두 인덱스뿐(모델 밖, CR-008 P20). ④ 개정의 `downgrade()`는 `NotImplementedError`(되돌리기는 백업 복원) | P16 권고(사용자 승인). 운영 DB는 이력이 필요하고 Alembic은 SQLAlchemy 모델과 같은 곳에서 나온다. SQLite 런타임까지 Alembic으로 바꾸면 기존 개발 파일(`alembic_version` 없음)의 stamp 경로와 메모리 DB 처리가 늘어 이번 위험을 키운다(F2). 어긋남 검사가 '모델만 고치고 개정을 빠뜨림'을 Docker 없이 잡는다. 시작 때 자동 업그레이드는 하지 않는다(여러 프로세스가 동시에 올리는 경합, 운영자가 모르는 스키마 변경) | 계속 `create_all` + 고정 DDL(P16 대안: 이력 없음), SQLite도 Alembic(F2), 앱 시작 때 자동 `upgrade` |
| G12 | **열 형 그대로**: JSON 열은 `JSON`(PostgreSQL `json`, JSONB 아님), 시각 열은 ISO 문자열(TEXT), 정수는 `Integer`, `new_part_event.id`는 `SERIAL`(시퀀스 CACHE 1, 기본값). 기준 개정이 이 형을 그대로 만든다 | SQL에서 JSON 연산자를 쓰지 않는다(PRD #ops-db). `json`은 원문 그대로 저장해 '담당자가 본 화면'(payload)의 감사 기록이 바이트 단위로 남고, JSONB와 달리 문자열의 `\u0000` 이스케이프를 거부하지 않는다(G15). 시각 열을 바꾸면 비교·정렬 코드 감사가 필요하다(F3). CACHE 1은 PRD:1259의 전제이고 테스트로 고정한다 | `JSON().with_variant(JSONB)`(CR-008 M1 표의 제안. 쓸 곳이 없고 NUL·키 순서가 달라진다), `timestamptz` 지금 전환 |
| G13 | **외래 키는 그대로 두고 차이를 드러낸다.** SQLite는 외래 키를 강제하지 않고(S6) PostgreSQL은 강제한다. `tests/postgres/test_ops_contract_pg.py`가 운영 DB 쓰기 경로를 PostgreSQL에서 돌려 부모 없는 쓰기를 찾는다. 이전 도구는 고아 행이 있으면 거부하고 보고한다(G30) **삭제 순서**: PostgreSQL만 외래 키를 강제하므로 부모 행을 지우는 쓰기는 자식부터 지운다(`review_payload`·`ontology_proposal`(CR-010의 새 표도 부모를 가리키면 같다) → `review_task` → `source_doc`). 외래 키에 `ON DELETE CASCADE`를 두지 않는다. 지금 코드에는 부모 행을 지우는 경로가 없다(`draft_edit` 삭제는 외래 키가 없다). 이전 도구는 `Base.metadata.sorted_tables` 순서로 부모부터 넣고, 평가·테스트 초기화는 `DROP SCHEMA … CASCADE`라 순서와 무관하다. 표를 비우는 새 코드(테스트 픽스처 포함)는 `reversed(sorted_tables)` 순서를 쓴다 | 운영 경로(업로드 → 검토 건 → payload)는 부모를 먼저 쓴다(`register_upload`). `record_payload`의 'review_task가 없는 실행(Studio)'(ops_repo.py:204)은 Studio가 SQLite에 남으므로(G33) 운영 경로가 아니다. 외래 키를 지우면 PostgreSQL이 주는 정합 검사를 버린다 | 외래 키 제거, SQLite에 `PRAGMA foreign_keys=ON`(기존 테스트가 부모 없이 쓰는 곳이 깨질 수 있어 이번 범위 밖, F4) |
| G14 | **정렬 규칙은 바이트(코드 포인트) 순서.** 데이터베이스를 builtin 공급자 `C.UTF-8`로 만든다(G5의 initdb 인자, 테스트 컨테이너도 같은 인자). 테스트가 `pg_database.datlocprovider = 'b'`와, 대소문자·한글·숫자·`-`·`:`가 섞인 문자열의 `ORDER BY`가 SQLite와 같음을 본다 | SQLite의 `ORDER BY`는 바이트 순서다. 목록 정렬(`uploaded_at`·ULID·`relative_path`)이 방언에 따라 달라지면 쪽 나눔과 동점 규칙(B2-FIX-B)이 어긋난다. glibc `en_US.UTF-8`은 문장 부호를 1단계에서 무시한다 | 기본 로캘(이미지마다 다르다), 열마다 `COLLATE "C"`(모델·개정이 지저분해진다) |
| G15 | **NUL과 길이**: PostgreSQL은 TEXT·VARCHAR에 NUL(0x00)을 받지 않고 `String(n)` 길이를 강제한다(SQLite는 둘 다 받는다). **조용히 바꾸지 않는다**(원칙 4: 근거 값을 고치지 않는다). 그런 값을 쓰는 운영 DB 쓰기는 `DataError`로 실패하고, 노드 오류면 일시 오류가 아니므로 재시도 없이 검토 건이 failed(사유는 예외 이름과 메시지)다. 이전 도구의 dry run은 열마다 최대 길이 초과·NUL 포함 행을 보고하고 `--apply`를 거부한다. 업로드 단계에서 NUL이 든 md·txt를 미리 거절할지는 후속(F9, 질문 Q6) | 조용한 손실·변형보다 이유가 남는 실패가 낫다. xlsx는 XML이라 NUL을 담을 수 없고, 파일 이름·CLI 인자에도 NUL이 없다. 남는 경로는 md·txt 본문과 웹 폼 문자열이다. 지금 정의된 길이(ULID 26, 품번 32, 상태 16 등)는 실제 값보다 여유가 있다 | ops_repo에서 NUL 제거·`U+FFFD` 치환(근거 변형), 모든 `String(n)`을 `Text`로(스키마 변경) |
| G16 | **표시 번호 발급은 그대로**: `id_sequence` 행 + `with_for_update` + 첫 행 `IntegrityError` 한 번 재시도 + 고유 인덱스 둘. 기준 개정은 `id_sequence` 행을 미리 넣지 않는다 | G7 아래에서 SQLite와 같은 코드가 같은 결과다. 표시 번호를 PostgreSQL `SEQUENCE`로 바꾸면 SQLite와 코드가 갈린다(CR-008 M1 표와 같은 판단) | `SEQUENCE`, 초기 행 시드 |
| G17 | **방언 분기는 조립 지점에만.** 방언을 보는 곳은 `registry/dburl.py`(판별·연결 문자열·가린 URL), `SqlOpsRepo._create_engines`(엔진 설정), `context.py`(체크포인터·작업 큐 선택), `registry/schema.py`(Alembic)뿐이다. 운영 DB 메서드는 방언을 보지 않는다(8.4절 규칙 1~4 그대로). 정적 테스트: `stores/`의 SQLAlchemy 파일 목록(S38)에 새 파일(`job_store.py`·`ops_db_migration.py`·`eval_ops_db.py`)을 더하고, `get_backend_name`·`dialect.name`이 위 파일 밖에 없음을 본다 | 원칙 1('이름으로 분기하지 않는다')의 저장소판. 메서드 안의 방언 분기는 한쪽 경로만 테스트되는 코드를 만든다 | 메서드별 `if dialect == "postgresql"` |
| **M2 체크포인터** | | | |
| G18 | **체크포인터를 여는 곳은 `context.open_graph_at(location)` 하나.** `location: Path | PgCheckpointLocation`이고 `Path`면 SqliteSaver(지금 그대로), `PgCheckpointLocation(conninfo, pool_size)`면 PostgresSaver. `open_graph(settings)`가 `checkpoint_location(settings)`(운영 DB가 PostgreSQL이면 같은 DB의 `langgraph` 스키마, 아니면 `CHECKPOINTS_PATH`)로 부른다. API 실행기(`build_backend().open_graph`), CLI `_pipeline`·`_backend`, 데모(임시 폴더 경로)가 모두 이 둘만 쓴다. 체크포인터 위치를 따로 정하는 환경 변수는 두지 않는다 | CR-008 P13이 만든 '교체 지점 하나'를 그대로 쓴다. 운영 DB와 체크포인터가 다른 DB를 가리키는 조합(한쪽만 이전 등)을 구조로 없앤다 | `CHECKPOINTER_URL` 환경 변수(CR-008 M2 제안. 조합이 늘고 eval·Studio 분리 규칙이 둘이 된다) |
| G19 | **PostgresSaver 수명**: `ConnectionPool(conninfo, min_size=1, max_size=checkpointer_pool_size, kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row, "options": "-c search_path=langgraph …"}, check=ConnectionPool.check_connection, open=True)`로 열고 `PostgresSaver(pool)` 하나를 실행기 작업 스레드가 같이 쓴다(P5와 같은 모양). **`setup()`은 앱 시작이 아니라 `registry migrate schema --apply`에서만** 부른다. `open_graph_at`은 `checkpoint_migrations`의 최대 `v`가 `len(PostgresSaver.MIGRATIONS) - 1`인지 확인하고 아니면 `SchemaOutdated`. 잠금 회귀 테스트(SqliteSaver용 CR-008 P5와 같은 모양): `_cursor()`가 `self.lock` 안에서 돈다. `list()`·`get_state_history` 금지 규칙은 그대로 | 1.3절: PostgresSaver도 저장기 잠금으로 직렬화되므로 P5의 판단(직렬화 비용은 LLM 대기에 비해 무시할 만함)이 같다. `setup()`의 `CREATE INDEX CONCURRENTLY`는 자동 커밋이 필요하고, 여러 프로세스가 동시에 시작하며 부르면 경합한다. 라이브러리를 올릴 때 MIGRATIONS 길이가 바뀌면 시작이 알려 준다 | 연결 하나(`from_conn_string`: 끊기면 되살리지 못한다), 파이프라인 모드(풀과 함께 못 쓴다), 앱 시작 때 `setup()` |
| **M3 영속 작업 큐** | | | |
| G20 | **`SqlJobQueue`가 기존 `JobQueue` Protocol을 구현한다.** 시그니처(`slot`·`take`·`done`·`close`·`pending`)는 그대로이고 선언 둘을 더한다: `durable: bool`(속성), `assert_held(job) -> None`(임대를 잃었으면 `LeaseLost`). `MemoryJobQueue`는 `durable=False`, `assert_held`는 아무것도 하지 않는다. `Job`에 `job_id: str | None = None`, `attempt: int = 0`을 더한다(꺼낸 쪽이 채운다). `Job`·`JobKind`·`JobQueue`·`QueueFull`·`QueueClosed`·`MemoryJobQueue`·`LeaseLost`를 중립 위치 **`registry/jobs.py`**로 옮기고 `api/job_queue.py`는 다시 내보내기만 한다(import 경로 유지). 구현 `SqlJobQueue`와 행 모델은 `stores/job_store.py`(행 모델 `JobRow`는 `ops_repo.Base`에 등록해야 하므로 `ops_repo.py` 모델 절에 두고 `job_store.py`가 쓴다) | CR-008 P4가 '그때 Protocol을 고쳐 단다'고 했지만, 넣기를 두 트랜잭션으로 두면(G22) 시그니처를 바꿀 필요가 없다. 늘어난 선언 둘은 실행기가 영속 큐의 의미(시작 정리 생략, 펜싱)를 알아야 해서다. `stores/`가 `api/`를 import하지 않게 위치를 옮긴다(CR-008 M3 '위치') | `enqueue(session, job)`로 Protocol 변경(G22 대안), `api/` 안에 둠(층 역전) |
| G21 | **대기열 선택은 조립 지점에서 방언으로**: 운영 DB가 PostgreSQL이면 `SqlJobQueue`, SQLite면 `MemoryJobQueue`(지금 그대로). `Backend.make_queue: Callable[[int], JobQueue]`(max_queue를 받는다)로 넘기고 `Runner(..., queue=…)`가 받는다(기본값 `MemoryJobQueue`, 테스트·데모 그대로). `SqlJobQueue` 자체는 방언 공통 SQL이라 **단위 테스트가 임시 SQLite 파일로 임대·회수·펜싱 논리를 Docker 없이 확인**하고, `SKIP LOCKED` 경합만 `postgres` 마커로 본다 | 단위·gold·부하 확인(`tests/load`)의 실행기 동작을 바꾸지 않는다. SQLite 운영에서 영속 큐를 켜면 폴링 쓰기가 SQLite 쓰기 잠금과 다투므로 지금은 켜지 않는다(F5) | settings 키 `api.job_queue`(설정 조합이 늘고 'SQLite + 영속'을 검증해야 한다) |
| G22 | **넣기는 두 트랜잭션: '처리 중' 진입(트랜잭션 1) → 작업 행 INSERT(트랜잭션 2).** 지금의 `requests.process`·`resume`·`proposals` 흐름(자리 → 조건부 전이 → `submit`)을 그대로 쓰고, 영속 큐의 `submit`이 작업 행을 쓴다. `submit`이 실패하면 B2-FIX의 `_submit_claimed`가 진입을 되돌린다(지금 그대로). 두 커밋 사이에서 프로세스가 죽은 경우(작업 없는 processing)는 검사 12가 보고한다(G27) | CR-008 M3은 '한 트랜잭션'을 계획했지만 그러려면 `OpsRepo.create_action`·`take_draft_edits_into_action`·`transition_review_task`(또는 `service.claim_review`)와 `ProposalStore`의 요청 메서드 넷에 '작업 행' 인자를 더해야 한다(Protocol 변경 넷). 남는 틈은 두 커밋 사이(밀리초)에 프로세스가 죽는 경우뿐이고, 같은 모양의 틈(넣기 실패 뒤 되돌리기 실패)을 B2-FIX가 이미 검사 12로 다룬다. 영속 큐에서는 검사 12가 작업 행을 보므로 그 틈이 정확히 보인다 | 한 트랜잭션(Protocol 넷 변경, 질문 Q2), 작업 행 먼저 넣고 진입(진입에 지면 작업 행을 지워야 한다) |
| G23 | **꺼내기 문장**(쓰기 세션 하나, G7 잠금 아래): ① 임대가 끝난 `running`을 회수(G25) ② `UPDATE job SET status='running', claimed_by=:me, claimed_at=:now, heartbeat_at=:now, attempts=attempts+1, updated_at=:now WHERE job_id = (SELECT j.job_id FROM job j WHERE j.status='queued' AND NOT EXISTS (SELECT 1 FROM job r WHERE r.review_id=j.review_id AND r.status='running') ORDER BY j.created_at, j.job_id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING …`. SQLAlchemy Core(`with_for_update(skip_locked=True)`, `update().returning()`)로 쓰고 문자열을 조립하지 않는다. SQLite에서는 `FOR UPDATE`가 생략되고 `RETURNING`(SQLite 3.35+)이 돈다. 부분 고유 인덱스 `uq_job_running_review ON job(review_id) WHERE status='running'`(모델 `Index(..., unique=True, postgresql_where=…, sqlite_where=…)`)과 `uq_job_action ON job(action_id) WHERE action_id IS NOT NULL`이 방어선이다. 꺼내기 전에 읽기 세션으로 `queued` 존재를 먼저 보고, 없으면 쓰기 잠금을 잡지 않는다 | P3(검토 건별 직렬, 넣은 순서)의 SQL판이고 `MemoryJobQueue._pop_ready`와 같은 결과다. G7 아래에서는 `SKIP LOCKED`·부분 고유 인덱스가 겹칠 일이 없지만 M4(G7 완화 뒤)를 위한 이음매로 남긴다. 빈 대기열 폴링이 쓰기 잠금을 다투지 않게 한다 | `SELECT` 뒤 Python에서 고르기(두 문장), 고유 인덱스 없이 |
| G24 | **임대·하트비트·자기 펜싱.** 작업자 표지 `claimed_by = "{호스트}:{pid}:{시작 ULID}"`(프로세스마다 새 값). 하트비트 스레드 하나(`registry-job-heartbeat`)가 `job.heartbeat_seconds`마다 이 프로세스가 쥔 작업마다 `UPDATE job SET heartbeat_at=:now WHERE job_id=:id AND claimed_by=:me AND attempts=:n AND status='running'`을 내고, `rowcount == 0`이면 그 작업을 '잃음'으로 표시한다. 마지막 성공 시각을 작업마다 기억한다. `assert_held(job)`는 ① '잃음'이거나 ② `now − 마지막 성공 ≥ lease_seconds − node_budget`이면 `LeaseLost`. 실행기는 노드 시작 콜백(`on_node`)과 결과 기록 직전에 `assert_held`를 부른다. `done(job)`은 같은 펜스 조건으로 `status='done'`을 쓰고, 지면 경고만(결과는 이미 운영 DB에 있다). `node_budget = llm.request_timeout × retry.max_attempts + Σ retry 대기`(지금 60×3 + 1 + 2 = 183초). 설정 검증기: `lease_seconds > node_budget + 2 × heartbeat_seconds`(지금 300 > 213). 시각은 주입 가능한 시계(기본 UTC 벽시계)의 ISO 문자열(마이크로초, 고정 폭)로 쓰고 비교한다 | CR-008 M3 '임대 펜싱'([db] B1)의 구체화. 노드 중간에서는 멈출 수 없으므로 '다음 노드를 끝낼 시간이 임대 안에 남지 않으면 시작하지 않는다'가 정확한 조건이다. 그러면 회수(마지막 하트비트 + `lease_seconds` 뒤)보다 옛 작업자가 먼저 멈춘다. 그래프 쓰기 노드는 멱등이라 노드 하나를 다시 돌려도 같다. 하나의 프로세스(M4 밖)라 시계는 하나다. 다중 호스트(M4)는 DB 시계로 바꾼다(F6) | 펜싱 없음(노트북 절전 뒤 같은 thread에 그래프 둘), 결과 쓰기 전체를 펜스 트랜잭션으로(모든 service 쓰기에 인자가 는다), DB `now()`(SQLite·PostgreSQL 형식이 달라 단위 테스트가 어렵다) |
| G25 | **회수와 다시 돌리기.** 꺼내기 ①에서 `status='running' AND heartbeat_at < :now − lease_seconds`인 행을: `attempts < job.max_attempts`면 `queued`로(`claimed_by` 비움, `attempts` 유지), 아니면 `failed`(`error='lease_expired'`)로 바꾸고 그 작업의 결과를 정리한다(파이프라인: `transition_review_task(from_={"processing"}, to="failed", failed_reason="job_attempts_exhausted")`, 재개 작업이면 `api_action` failed, propose면 제안 `running → failed(server_restarted)`). 다시 꺼낸 작업(`attempt > 1`)의 실행은 순수 함수 `job_recovery.plan(kind, facts)`가 정한다: `start` → 체크포인트에 thread가 있으면 `retry`, 없으면 `start` / 재개(apply·approve·reject·class·recheck) → 그래프가 아직 그 라운드의 review interrupt에서 멈춰 있으면 저장된 재개 값으로 다시 재개, 아니면 `retry`(이미 소비했다) / `retry` → `retry` / `propose` → 다시 돌리지 않고 제안을 `failed(server_restarted)`로(사용자가 다시 요청, 기존 `failed → queued` 전이) | CR-008 M3의 회수 의미를 그대로 따르되, propose는 CR-003 전이 표를 바꾸지 않는다(`running → failed(server_restarted)`는 이미 있는 전이이고 `fail_stale`과 같은 결과다). 옛 작업자가 늦게 결과를 쓰려 하면 제안 전이가 `running`이 아니라 지고(기존 'lost' 경로), 파이프라인은 G24 펜스가 막는다 | propose `running → queued(lease_expired)`(전이 표 변경), 회수 전용 스레드(꺼내기와 같은 트랜잭션이면 충분) |
| G26 | **닫기와 시작 정리.** `SqlJobQueue.close()`는 새 자리를 받지 않고, 기다리는 `take`를 깨워 `None`을 돌려준다(**남은 queued는 비우지 않고 다음 시작으로 넘긴다**). 도는 작업은 실행기가 끝까지 마친다(지금과 같다). `api/app.py`의 시작 정리는 `runner.durable`이 거짓일 때만 `fail_stale(server_restarted)`를 부른다. `JobQueue.close` docstring에 '영속 구현은 남은 작업을 다음 시작으로 넘긴다'를 더한다 | 영속 큐에서 `fail_stale`을 부르면 다음 시작에 이어질 queued 제안을 실패로 바꾼다. 남은 작업을 종료 때 다 돌리면 종료가 길어지고 그 사이 강제 종료되면 어차피 회수 경로를 탄다 | 종료 때 비우기(지금 메모리 큐 의미), 시작 정리 유지 |
| G27 | **정합 확인.** ① 검사 12(`service.audit_processing`): 영속 큐면 'processing인데 queued·running 작업 행도, queued·running `api_action`도 없는 검토 건'(G22의 틈, CLI가 쥔 processing). 메모리 큐면 지금 그대로. 판단 입력은 새 읽기 전용 Protocol `JobAudit.live_reviews(review_ids) -> set[str]`(메모리 큐 조립에서는 `None`을 주고 지금 동작) ② **가번호 검사 13(작업 큐)**: 임대가 끝난 `running`(서버가 꺼져 있어 회수되지 않음), `attempts` 초과로 `failed`된 작업(최근 것부터, 상한 `reconcile` 출력 규칙), queued 수. 모두 보고만, `--apply`로 고치지 않는다(서버가 켜지면 스스로 회수한다) ③ `registry retry --from-processing`은 그 검토 건에 살아 있는 작업(queued, 또는 임대가 끝나지 않은 running)이 있으면 거부하고 그 상태를 보인다 | B2-FIX-A가 미룬 '소유자 구별(M3 임대)'을 웹 경로에서 푼다. CLI 실행은 아직 작업 행을 만들지 않으므로(F7) 검사 12에 계속 나온다. 검사 번호 13은 지금 빈 다음 번호이고, 다른 CR이 먼저 쓰면 슈퍼바이저가 확정한다 | 서버 시작 때 processing 일괄 정리(B2-FIX-A가 버린 안), CLI도 작업 행(F7) |
| G28 | **작업 행은 지우지 않는다.** `done`·`failed`는 남긴다(감사·관찰). 정리 명령은 두지 않는다 | 행이 작다(문서당 몇 행). 보존 기한 정책은 원본 보관(CR-006)과 함께 정한다 | 끝난 행 자동 삭제 |
| **이전·운영 명령** | | | |
| G29 | **`registry migrate schema [--apply]`**: 기본 dry run은 현재 개정·적용할 개정·체크포인터 MIGRATIONS 차이를 보인다. `--apply`는 ① Alembic `upgrade head`(G7과 같은 advisory 잠금을 쥔 트랜잭션, PostgreSQL DDL은 트랜잭션 안) ② `PostgresSaver.setup()`(자동 커밋 연결). SQLite면 '할 일 없음(SQLite는 엔진 생성 때 갱신)'. 운영 순서(`ops_commands.MIGRATE_ORDER`)의 **맨 앞**에 둔다. `registry ping`에 운영 DB 점검(연결, 개정이 HEAD인지, 체크포인터 MIGRATIONS)을 더한다 | 스키마 변경은 서버를 끄고 사람이 한다(P21과 같은 원칙). 하나의 명령이 운영 표와 체크포인터 표를 함께 맞춘다 | `alembic` CLI 직접(설정 파일·경로가 운영자에게 드러난다), 시작 때 자동 |
| G30 | **`registry migrate ops-db --from <SQLite URL> [--apply]`**(대상은 지금 `DATABASE_URL`, PostgreSQL이어야 한다). 전제: 서버·CLI가 꺼져 있고 대상이 HEAD이며 운영 표가 **모두 비어 있다**(아니면 거부). 원본은 `create_all`·WAL 전환 없이 맨 엔진으로 읽기만 한다(`SqlOpsRepo`를 쓰지 않는다). dry run 보고: 표마다 행 수, 진행 중인 건(processing 검토 건, queued·running `api_action`·제안), 고아 행(외래 키), 표시 번호 중복(검사 11과 같은 판정), `String(n)` 초과·NUL 포함 열. 하나라도 있으면 `--apply`를 거부한다. `--apply`: `Base.metadata.sorted_tables` 순서로 표마다 묶음 읽기·쓰기(대상 트랜잭션 하나, G7 잠금), 끝나면 `setval(pg_get_serial_sequence('new_part_event','id'), max(id))`(함수 호출, 바인드 인자), 표마다 행 수와 '기본 키로 정렬한 행의 정규 JSON SHA-256'을 원본과 비교(다르면 롤백). 다시 돌리면 '대상이 비어 있지 않음'으로 거부(멱등 대신 일회성) | 개발 DB는 11/02 초기화됐고 다른 개발자·평가 환경용이다. 비어 있는 대상 + 한 트랜잭션이면 중간 실패가 남지 않는다. 진행 중인 건을 막는 이유: 메모리 큐 시절의 queued·running에는 작업 행이 없어 옮긴 뒤 영원히 돌지 않는다 | 행 단위 커밋(부분 이전 상태가 생긴다), `pgloader`(외부 도구, 형 변환 규칙이 다르다), 진행 중인 건도 옮기고 작업 행 만들기(재현이 어렵다) |
| G31 | **`registry migrate checkpoints --from <경로> [--apply]`**: SQLite 체크포인트 파일의 thread마다 `SqliteSaver.list()`를 **끝까지** 읽어(이 명령은 그 프로세스의 유일한 사용자) 오래된 것부터 `PostgresSaver.put`(체크포인트·메타데이터·`channel_versions`)·`put_writes`(대기 쓰기, task별)로 옮긴다. 대상에 같은 thread가 있으면 그 thread는 건너뛰고 보고한다. 끝나면 thread마다 `get_state`의 values·next·interrupts가 같은지 비교한다. 기본 dry run(thread·체크포인트 수). `migrate ops-db` 뒤에 돌린다 | in_review 건은 체크포인트가 있어야 재개된다(A-04는 운영 DB payload라 보이지만 승인이 실패한다). CR-008 M2 ②안. 맞지 않는 건은 10/31처럼 반려 후 다시 올린다(③안, 운영 문서에 적는다) | 옮기지 않고 비우기(in_review 건을 모두 다시 처리해야 한다) |
| **평가·Studio** | | | |
| G32 | **평가 PostgreSQL.** 새 환경 필드 `EVAL_DATABASE_URL`(비면 평가 PostgreSQL을 쓰지 않는다). `registry eval prepare`는 지금의 Neo4j 평가 DB 준비 뒤, `EVAL_DATABASE_URL`이 있으면 ① 방언이 PostgreSQL이고 ② (호스트, 포트, DB 이름)이 `DATABASE_URL`과 다르며 ③ 표지 표 `registry_eval_marker`가 있거나 `public`·`langgraph` 스키마에 표가 하나도 없을 때만 초기화한다(아니면 `EvalRefused`, 지금 Neo4j 규칙과 같다). 초기화 = advisory 잠금 아래 고정 DDL `DROP SCHEMA IF EXISTS langgraph CASCADE`·`DROP SCHEMA IF EXISTS public CASCADE`·`CREATE SCHEMA public` → `migrate schema --apply`와 같은 함수 → 표지 표 만들기. 평가 target(`eval/target.py`)은 **기본은 지금처럼 임시 SQLite + InMemorySaver**이고, `run_eval.py --ops-db eval`이면 `SqlOpsRepo(EVAL_DATABASE_URL)`를 쓴다(체크포인터는 InMemorySaver 그대로, 평가 thread는 버린다) | 사용자 지침: 평가 초기화는 `registry eval prepare`로만, 평가 컨테이너·DB 안에서만. 표지·빈 DB 규칙과 'DATABASE_URL과 다름'이 운영 DB를 실수로 가리킨 경우를 막는다. 평가 기본값을 SQLite로 두면 평가 재현성(target마다 격리)이 지금과 같고, `--ops-db eval`로 PostgreSQL 방언 경로를 평가 흐름에서도 지날 수 있다 | 평가가 늘 PostgreSQL(target끼리 행이 섞이고 Docker 필수), `TRUNCATE` 표 목록(표가 늘 때마다 고쳐야 한다), 평가 DB를 테스트 컨테이너로(평가는 사람이 띄운 환경을 쓴다) |
| G33 | **Studio는 바꾸지 않는다.** `.env.studio`의 `DATABASE_URL=sqlite:///data/ops.studio.sqlite` 그대로. 체크포인터는 `langgraph dev` 런타임 것이다(우리 체크포인터를 쓰지 않는다) | Studio는 dry_run 디버깅이고 운영 저장소와 분리만 되면 된다. Studio 실행은 검토 건 없이 노드가 운영 DB에 쓰는 경로(`record_payload`의 '검토 건 없음', ops_repo.py:204)가 있어 외래 키를 강제하는 PostgreSQL에서는 실패할 수 있다(G13). `.env.studio` 머리말에 '운영 DB는 SQLite로 둔다(CR-009 G33)'를 더한다 | Studio도 `postgres-eval`의 별도 DB(외래 키, 초기화 규칙이 하나 더 는다) |
| **테스트·계약·보안** | | | |
| G34 | **PostgreSQL 테스트는 `tests/postgres/`, 마커 `postgres`, 기본 `testpaths` 밖.** 실행은 `uv run pytest -q -m postgres tests/postgres`(Docker 필요). 픽스처는 testcontainers `PostgresContainer(image=compose의 postgres 이미지, driver="psycopg")`에 compose와 같은 `POSTGRES_INITDB_ARGS`(compose 파일에서 읽는다, `compose_neo4j_image`와 같은 방식). 테스트마다 `clean_postgres`가 **컨테이너 URL인지 확인한 뒤에만** 스키마를 지우고 `migrate schema` 함수를 돈다. CI에 `postgres` 작업 하나 | CR-008 P22 선례(경로로 뺀다). 그러면 CLAUDE.md의 단위 테스트 명령(`-m "not neo4j"`)이 그대로 Docker 없이 통과한다(`-m`은 addopts를 덮으므로 마커만으로는 뺄 수 없다). 이미지·로캘이 운영 compose와 같아야 정렬(G14)까지 같은 것을 시험한다 | `tests/integration`에 두고 CLAUDE.md 명령을 `-m "not neo4j and not postgres"`로(문서를 고치기 전 실행이 깨진다), 마커 `neo4j`를 같이 붙이기(뜻이 흐려진다) |
| G35 | **계약 변경 없음.** API 응답·오류 코드·`ReviewPayload` 그대로. 운영 DB 장애(연결 실패·`lock_timeout`)는 지금처럼 500이다(503 매핑은 F10). `CONTRACT_VERSION` "4" 그대로이고 다음 판 "5"는 CR-010이 쓴다. 이 CR의 단위가 계약을 바꿔야 하면 먼저 슈퍼바이저에게 알린다 | 묶음 규칙. 저장소 교체는 API 의미를 바꾸지 않는다 | 503 `OPS_DB_UNAVAILABLE`(계약 변경, CR-010과 판이 겹친다) |
| G36 | **비밀 값.** `.env.example`의 URL은 `postgresql+psycopg://registry:${POSTGRES_PASSWORD}@127.0.0.1:5432/registry` 꼴이다(python-dotenv의 `${…}` 보간. 비밀번호는 URL에 그대로 들어가므로 영숫자만 권한다). 로그·CLI 출력·예외 메시지에는 `render_as_string(hide_password=True)`만 쓴다(`dburl.shown`). psycopg 연결 문자열은 메모리에서만 만들고 로그에 남기지 않는다. 테스트: 틀린 비밀번호 표지값으로 연결을 실패시켜 로그·출력에 그 값이 없음을 본다 | CLAUDE.md '.env와 비밀 값을 출력하지 않는다'. 비밀번호를 두 곳(compose용 `POSTGRES_PASSWORD`와 URL)에 따로 적으면 어긋난다 | URL 구성 요소를 Settings 필드로 나누기(필드가 는다), 비밀번호 파일 |
| G37 | **M4·M5 이음매**: `registry/jobs.py`(API 밖), `claimed_by`·임대·펜싱·`SKIP LOCKED`·부분 고유 인덱스, 폴링 간격 설정(`job.poll_seconds`), 방언 공통 SQL, 키는 ULID. M4에서 바꿀 것: `slot()`의 자리 수를 DB 수준으로, 시각을 DB 시계로(F6), `app.py` workers 1 문단, G7 완화(F1), 깨우기 `LISTEN/NOTIFY`. M5는 Alembic 개정 하나(`integration_event`, `(review_id, type)` 고유)와 작업 종류 `publish`로 들어온다 | 지금 하지 않되 다음 단계가 이 CR의 구조를 다시 짜지 않게 한다 | — |
| G38 | **운영 DB 쓰기 규칙(CR-008 8.4절)에 둘을 더한다**: 11. 방언 분기는 G17의 파일에서만 12. 새 표·열·인덱스는 **모델 + Alembic 개정(SQLite에서도 돌아야 한다) + (기존 SQLite 파일용) `_ADD_COLUMNS`·`_ADD_INDEXES` 행** 셋을 함께 바꾸고, 어긋남 검사(G11 ③)가 통과해야 한다 | 두 스키마 경로(G11)가 갈라지지 않게 하는 규칙. 다른 CR(CR-010 등)이 운영 DB를 고칠 때 따른다 | — |
| **보강(슈퍼바이저 입력, CR-010 DB 검토 R3)** | | | |
| G39 | **기준 개정 전에 MetaData 이름 규칙을 정한다.** `Base`에 `metadata = MetaData(naming_convention=NAMING)`, `NAMING = {"ix": "ix_%(column_0_label)s", "uq": "uq_%(table_name)s_%(column_0_name)s", "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s", "pk": "pk_%(table_name)s"}`. 지금 외래 키 셋(S6)과 기본 키에는 이름이 없어 PostgreSQL이 `review_task_doc_id_fkey`·`review_task_pkey` 같은 이름을 정하고, Alembic 개정이 그 이름을 코드에 적을 수 없다. 이미 이름을 준 것(`uq_ontology_proposal_key`·`uq_new_part_event_review`·`ix_new_part_event_family`·`uq_source_doc_storage_key`·`uq_upload_batch_storage_key`)은 그대로이고, `index=True`의 자동 이름은 SQLAlchemy 기본 규칙과 같은 `ix_%(column_0_label)s`라 바뀌지 않는다. 기준 개정은 이 규칙을 적용한 모델에서 만든다. SQLite 기존 파일은 이름 없는 제약 그대로 두어도 런타임에 영향이 없다(SQLite는 제약 이름으로 아무것도 하지 않고, 기존 파일을 Alembic으로 옮기는 것은 F2). C9-U1이 맨 먼저 넣는다 | 이름 없는 제약은 다음 개정에서 지우거나 바꿀 수 없다(이름을 DB마다 다르게 추측해야 한다). 규칙은 Alembic 문서의 권장 형식이다. 방언마다 같은 이름이 나와 어긋남 검사(`alembic check`)가 두 방언에서 같은 기준으로 돈다 | 이름 없이 기준 개정(나중 개정이 `review_task_doc_id_fkey` 같은 PostgreSQL 이름에 기대게 된다), 제약마다 손으로 이름 |
| G40 | **`server_default` 정리.** 지금 모델의 기본값은 모두 Python 쪽(`default=`)이다: `_now`(시각 열 전부), `review_task.kind='register'`·`review_round=0`, `api_action.status='queued'`, `upload_batch.status='registering'`·`member_count=0`·`skipped=[]`, `ontology_proposal.request_count=1`·`new_codes=[]`. **기준 개정은 `server_default`를 두지 않는다**(모델과 같아야 `alembic check`가 비고, 모든 쓰기는 ORM이거나 열을 다 적는 Core INSERT(이전 도구)라 DB 기본값에 기대는 쓰기가 없다). 시각 열은 Python ISO 형식이라 DB 함수로 같은 값을 만들 수 없다. **규칙**(G38에 더함): 이미 행이 있는 표에 NOT NULL 열을 더하는 개정은 모델에 `server_default`를 함께 두고(기존 행 채우기), 그 밖에는 두지 않는다. 새 표 `job`도 `server_default` 없음 | 모델과 개정이 같은 사실에서 나와야 어긋남 검사가 뜻이 있다. DB 기본값과 Python 기본값이 둘이면 값이 갈린다 | 모든 기본값을 `server_default`로(시각 형식이 SQLite·PostgreSQL에서 달라진다) |
| G41 | **Alembic 개정 순서와 다른 CR.** 개정은 한 줄(head 하나)이다. 순서: CR-009 C9-U1의 `0001_baseline`이 먼저 들어가고, 그 뒤 새 표·열은 **개정 하나씩** 더한다. CR-010의 새 표 `ontology_proposal_decision`은 `0001_baseline` 다음의 자기 개정 하나로 들어간다(C9-U3의 `0002_job`과는 머지 순서대로 `down_revision`을 잇는다: 나중에 머지하는 쪽이 앞 개정을 `down_revision`으로 고친다). 개정 ID는 순번 접두어 + 짧은 이름이고, 머지 때 순번을 다시 매긴다. 단위 테스트가 ① head가 하나 ② `migrations.HEAD`가 그 head ③ 어긋남 검사를 본다. CR-010이 C9-U1보다 먼저 머지되면 CR-010은 모델(과 SQLite `create_all`)만 더하고, C9-U1의 기준 개정이 그 표까지 담는다(기준 개정은 머지 시점의 모델 전체) | CR-010 DB 검토 R3. 개정이 갈라지면(head 둘) `upgrade head`가 실패한다. 기준 개정이 먼저여야 그 뒤 모든 스키마 변경이 이력을 갖는다 | 브랜치 개정 + merge 개정(Alembic 기능이지만 이력이 읽기 어렵다), CR-010이 기준 개정에 끼어들기(단위 소유가 섞인다) |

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
    """이 작업의 임대를 잃었다(CR-009 G24). 실행기는 다음 노드를 시작하지 않고 결과를 쓰지 않는다."""


class JobQueue(Protocol):
    @property
    def durable(self) -> bool:
        """작업이 프로세스를 넘어 남는가. True면 앱 시작 정리(fail_stale)를 하지 않는다(G26)."""
        ...

    def assert_held(self, job: Job) -> None:
        """take로 꺼낸 job의 임대를 아직 쥐고 있는가. 아니면 LeaseLost(G24). 메모리 큐는 아무것도 하지 않는다."""
        ...

    # pending·slot·take·done·close는 그대로. close docstring에 '영속 구현은 남은 작업을 다음 시작으로 넘긴다'를 더한다
```

```python
# src/registry/stores/job_store.py (C9-U3)
class SqlJobQueue:
    """운영 DB job 표의 대기열(CR-009 G20~G26). 방언 공통 SQL이라 SQLite 파일에서도 돈다(단위 테스트).
    운영 조립은 PostgreSQL일 때만 이것을 고른다(G21)."""

    def __init__(self, ops: SqlOpsRepo, *, max_queue: int, settings: JobSettings, node_budget_seconds: float,
                 instance: str, clock: Callable[[], datetime] = _utc_now) -> None: ...


class JobAudit(Protocol):
    """reconcile 검사 12·13과 CLI retry --from-processing이 읽는 작업 큐 상태(읽기 전용, CR-009 G27)."""

    def live_reviews(self, review_ids: Sequence[str]) -> set[str]:
        """queued이거나 임대가 끝나지 않은 running 작업이 있는 review_id."""
        ...

    def findings(self) -> JobFindings:
        """검사 13: 임대가 끝난 running, attempts 초과 failed(최근 것부터), queued 수."""
        ...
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

`SqlOpsRepo.__init__(url, *, pg: PostgresSettings | None = None, application_name: str = "registry")`: 키워드 인자를 더한다(Protocol 밖, 구현 생성자). PostgreSQL URL인데 `pg`가 없으면 `ValueError`.

### 4.3 운영 DB 스키마

**기준 개정 `0001_baseline`**: 지금 `Base.metadata`(표 12: `id_sequence`, `source_doc`, `upload_batch`, `review_task`, `review_payload`, `evidence`, `evidence_event`, `review_action`, `api_action`, `draft_edit`, `ontology_proposal`, `new_part_event`)와 모델 밖 인덱스 둘(`uq_review_task_review_no`, `uq_source_doc_doc_no`), 그리고 `CREATE SCHEMA IF NOT EXISTS langgraph`. 이름(표·열·인덱스·제약)은 G39 이름 규칙을 넣은 모델의 `create_all`이 만든 것과 같다(기본 키 `pk_<표>`, 외래 키 `fk_review_task_doc_id_source_doc`·`fk_review_payload_review_id_review_task`·`fk_ontology_proposal_review_id_review_task`). `server_default`는 없다(G40). 작성은 autogenerate 초안 → 사람이 확인 → 고정 DDL은 `op.execute`에 상수 문자열(바인드 인자 없음, 조립 없음). 머지 시점에 CR-010 표가 모델에 이미 있으면 그 표도 담는다(G41). **완료 기준: `alembic check`(= autogenerate 비교) 차이 없음**을 SQLite 임시 파일(단위)과 PostgreSQL(`postgres` 마커) 둘에서 본다. 허용 차이는 모델 밖 인덱스 둘(`_UNIQUE_INDEXES`)과 PostgreSQL의 스키마 `langgraph`뿐이며 `include_object`로 거른다.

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
| `claimed_by` | `String(120)` null | `{호스트}:{pid}:{시작 ULID}` |
| `claimed_at`·`heartbeat_at` | TEXT null | ISO(마이크로초, UTC 고정 폭) |
| `error` | TEXT null | `lease_expired` 등 닫힌 값 + 예외 이름 |
| `created_at`·`updated_at` | TEXT | ISO |

인덱스: `ix_job_queued(status, created_at, job_id)`, `ix_job_review(review_id, status)`, 부분 고유 `uq_job_running_review(review_id) WHERE status = 'running'`, 부분 고유 `uq_job_action(action_id) WHERE action_id IS NOT NULL`. SQLite 기존 파일은 `create_all`이 새 표를 만든다(기존 표 변경 없음이라 `_ADD_COLUMNS` 행 없음).

**PostgreSQL 전용 객체**: `alembic_version`(Alembic), 스키마 `langgraph`와 그 안의 체크포인터 표 넷(`PostgresSaver.setup()`), 평가 DB의 `registry_eval_marker`(G32).

### 4.4 설정

```yaml
# settings.yaml (C9-U0). 처음 정한 값이고 운영하며 조정한다
postgres:                         # 운영 DB가 PostgreSQL일 때만 쓴다(CR-009 G9·G10)
  pool_size: 5                    # SQLAlchemy QueuePool. SQLite 때의 기본값과 같다(CR-008 R2)
  max_overflow: 10
  pool_timeout_seconds: 30
  checkpointer_pool_size: 2       # PostgresSaver는 저장기 잠금으로 연결 하나씩 쓴다. 2는 끊긴 연결 교체 여유
  lock_timeout_ms: 5000           # 쓰기 잠금 대기 한계. SQLite busy_timeout(5초)과 같은 뜻
  statement_timeout_ms: 30000
  idle_in_transaction_timeout_ms: 60000
job:                              # 영속 작업 큐(CR-009 G23~G25). 운영 DB가 PostgreSQL일 때만 쓴다
  lease_seconds: 300              # > 노드 최대 시간(llm.request_timeout × retry.max_attempts + 재시도 대기) + 하트비트 2회
  heartbeat_seconds: 15
  poll_seconds: 15                # 같은 프로세스의 넣기는 바로 깨운다. 폴링은 회수·다른 프로세스 몫
  max_attempts: 3                 # 회수 포함 꺼낸 횟수 상한. 넘으면 failed
```

`config.py`: `PostgresSettings`·`JobSettings`(모두 0보다 큰 정수, strict), `Settings.postgres`·`Settings.job`, 검증기 ① `lease_seconds > node_budget + 2 × heartbeat_seconds`(node_budget은 `retry`·`llm`에서 계산, 4.2절 함수 `node_budget_seconds(settings)` 하나) ② `DATABASE_URL`·`EVAL_DATABASE_URL` 방언(G3). 환경 필드 `EVAL_DATABASE_URL: str = ""`.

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
| `registry retry <id> --from-processing` | U3 | 살아 있는 작업이 있으면 거부(G27 ③) |
| `registry reconcile` | U3 | 검사 12 보강, 가번호 검사 13(JSON `jobs`, 줄 출력 `- 13 …`) |
| `registry ping` | U1 | 운영 DB 점검 |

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
| 작업 꺼내기·하트비트·회수 | (메모리) | 쓰기 세션 하나씩, G7 아래. 하트비트는 15초마다 한 번 |

- **기다림**: 쓰기 잠금 대기는 `lock_timeout` 5초에서 `LockNotAvailable`(SQLAlchemy `OperationalError`)이다. SQLite의 'database is locked'와 같은 경로(요청 500, 작업 failed → 다시 처리)를 탄다
- **같은 스레드의 중첩 쓰기**: 다른 연결로 두 번째 `write_session()`을 열면 SQLite처럼 5초 뒤 실패한다(advisory 잠금은 세션별이라 다른 연결은 기다린다). 지금 코드는 중첩하지 않는다(CR-008 8.4절 규칙 7). 테스트로 동작을 고정한다
- **읽기**: MVCC라 쓰기를 막지 않는다. REPEATABLE READ READ ONLY는 직렬화 실패가 없다
- **DDL**: Alembic은 같은 advisory 잠금을 쥐고 돈다. 서버를 끄고 실행하는 것이 원칙이고(P21), 켜 둔 서버가 있으면 쓰기는 마이그레이션이 끝날 때까지 기다리다 5초에서 실패한다
- **연결 수**: 서버 15 + 체크포인터 2, CLI 하나마다 최대 15. `max_connections` 100 안

### 5.2 체크포인터

- PostgresSaver 하나를 실행기 작업 스레드가 같이 쓰고, 저장기 잠금이 직렬화한다(1.3절, G19). `put`·`put_writes`·`get_tuple`은 호출 하나가 잠금 안에서 끝난다(자동 커밋)
- `list()`는 잠금을 쥔 채 yield한다. 끝까지 읽지 않으면 교착(SqliteSaver와 같다). service·reconcile은 `get_state`만 쓴다. `migrate checkpoints`는 이 저장기의 유일한 사용자로 끝까지 읽는다
- CLI와 서버는 다른 풀·다른 연결로 같은 표를 쓴다. thread_id끼리는 행이 겹치지 않고 같은 thread는 I6·I1이 막는다
- `setup()`은 `migrate schema --apply`에서만(동시 시작 경합 없음)

### 5.3 작업 큐

| 상황 | 결과 |
|---|---|
| 정상 | submit(작업 행 queued, 지역 깨우기) → take(running, 임대) → 실행(노드마다 `assert_held`) → `done`(done) |
| 서버 강제 종료 | queued는 남는다. running은 하트비트가 멈춰 `lease_seconds` 뒤 다음 시작의 꺼내기 ①이 회수한다(G25) |
| 정상 종료 | 새 자리 없음, queued는 다음 시작으로, 도는 작업은 마친다 |
| 노트북 절전 등으로 하트비트가 늦음 | 깨어난 작업자는 다음 노드 전 `assert_held`에서 멈춘다(마지막 성공 + 183초가 임대를 넘으면). 회수된 작업은 같은 thread에서 다시 돌고 쓰기 노드는 멱등이다 |
| 넣기 두 커밋 사이 프로세스 죽음 | processing만 남는다(작업 없음) → 검사 12가 보고, `retry --from-processing`(G22) |
| 같은 검토 건의 두 작업 | `NOT EXISTS running`이 막고, 그래도 겹치면 부분 고유 인덱스가 둘째 UPDATE를 거부한다(트랜잭션 롤백 → 다시 꺼냄) |
| 작업 실패(예외) | 지금과 같다(P19 조건부 failed). 작업 행은 done(실행은 끝났다) |
| 회수 횟수 초과 | 작업 failed + 검토 건 processing → failed(`job_attempts_exhausted`), 재개면 `api_action` failed, propose면 제안 failed(server_restarted) |

- 남는 틈(보고만): ① 마지막 노드 뒤 결과 기록 직전의 `assert_held`와 실제 쓰기 사이(밀리초) ② CLI 실행은 작업 행이 없어 임대 밖이다(P18 조건부 전이로 웹과는 배제된다, F7)

### 5.4 멱등·이전

- 작업 행 키는 ULID, 재개 작업은 `uq_job_action`으로 action 하나에 작업 하나
- `migrate ops-db`는 빈 대상에만, 한 트랜잭션(재실행은 거부). `migrate checkpoints`는 이미 있는 thread를 건너뛴다. `migrate schema`는 Alembic이 개정마다 한 번
- 평가 초기화는 표지·빈 DB·URL 비교 셋을 모두 통과할 때만(G32)

### 5.5 보안

- 신뢰할 수 없는 입력은 새로 늘지 않는다. NUL·길이는 실패로 드러난다(G15)
- 비밀번호는 출력·로그에 없다(G36). compose 포트는 루프백만
- 파괴 명령: 운영 볼륨 삭제(`docker compose down -v`, `docker volume rm`)·운영 DB `DROP`·`TRUNCATE`는 CLAUDE.md 금지 목록에 더한다(10절). 평가 DB 초기화는 `registry eval prepare`만, 테스트 컨테이너 초기화는 컨테이너 URL 확인 뒤에만

---

## 6. 테스트 계획

규칙: Docker 없는 단위 테스트가 논리를 맡고(임시 SQLite 파일, 주입한 시계, 동기 실행기), `tests/postgres/`(마커 `postgres`)는 방언 차이와 실제 경합을 맡는다. 순서는 `threading.Event`·`Barrier`와 DB 상태(예: `pg_locks`에 기다리는 행이 보일 때까지 확인)로 맞추고 `sleep`에 기대지 않는다.

### U0 기반
- `test_config.py`: `postgres`·`job` 절 검증(0 이하 거부, strict), 임대 검증기(경계값: `node_budget + 2 × heartbeat`와 같으면 거부, 1 크면 통과), `DATABASE_URL`·`EVAL_DATABASE_URL` 방언(`postgresql://` 거부, `sqlite`·`postgresql+psycopg` 통과)
- 새 `test_dburl.py`: 판별, psycopg 연결 문자열(드라이버 이름 제거, `options`에 `search_path`·시간 제한·`application_name`), 가린 URL에 비밀번호 없음
- 새 `test_compose.py`: `postgres`·`postgres-eval` 이미지가 같은 고정 태그(`latest`·주 번호만 금지), 포트가 `127.0.0.1:`로 시작, `POSTGRES_INITDB_ARGS`에 builtin 로캘, 비밀번호가 `:?` 필수 변수, 볼륨이 이름 있는 볼륨
- `tests/postgres/conftest.py`가 Docker 없이 import돼도 실패하지 않는다(기본 수집 경로 밖이라 수집되지 않음을 `pytest --collect-only -q`로 확인)

### U1 운영 DB(M1)
- 단위(Docker 없음): 어긋남 검사(G11 ③, 임시 SQLite 파일에 `upgrade head` ↔ `create_all`), `migrations.HEAD` = 스크립트 디렉터리의 head, 개정 파일에 문자열 조립(f-string·`%`·`format`이 든 `op.execute`)이 없음(AST), `downgrade`가 `NotImplementedError`, `_is_read_statement("SHOW lock_timeout")`가 참, 정적: 방언 분기 위치(G17), `stores/` SQLAlchemy 파일 목록 갱신, 노드가 `psycopg`·`alembic`·`registry.migrations`를 import하지 않음(`test_import_boundaries.py`)
- `tests/postgres/test_ops_pg.py`
  - 엔진: HEAD가 아니면 `SchemaOutdated`, 연결의 `SHOW lock_timeout`·`statement_timeout`·`application_name`이 설정값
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
- `tests/postgres/test_checkpointer_pg.py`: `migrate schema --apply` 뒤 `open_graph_at`이 열린다, 하기 전에는 `SchemaOutdated`. **잠금 회귀**: `PostgresSaver._cursor()`가 `self.lock`을 쥔 채 커서를 낸다(잠금을 다른 스레드가 쥔 동안 `get_tuple`이 기다림을 Event로 확인). 데모 구현(GoldLLM·InMemoryProductRepo) + PostgreSQL 운영 DB·체크포인터로 spec 하나를 interrupt까지 → 저장기·풀을 닫고 새로 연 뒤 승인 재개 → registered(재시작을 넘는 체크포인트)

### U3 작업 큐(M3)
- 단위 `tests/unit/test_job_store.py`(임시 SQLite 파일, 주입 시계)
  - 넣기·꺼내기 순서가 `MemoryJobQueue`와 같다(같은 표본을 두 구현에 넣어 꺼낸 순서 비교: 검토 건별 직렬, 넣은 순서, 도는 건 건너뛰기)
  - `pending`·`QueueFull`(queued 행 + 자리), `QueueClosed`, 닫은 뒤 `take` → None, queued 행은 남음
  - 하트비트: 펜스 조건(다른 `claimed_by`·다른 `attempts`면 rowcount 0 → 잃음)
  - `assert_held`: 시계를 `lease − node_budget` 직전·직후로 옮겨 통과·`LeaseLost`
  - 회수: 시계를 `lease_seconds` 넘게 옮기면 running → queued(`attempts` 유지), 다시 꺼내면 `attempt` = 2, `max_attempts` 넘으면 failed와 결과 정리(검토 건 failed, `api_action` failed, 제안 failed(server_restarted))
  - 새 인스턴스(다른 `claimed_by`)가 옛 인스턴스의 queued를 꺼낸다(재시작)
  - 부분 고유 인덱스: 같은 review_id의 running 두 행을 직접 만들면 `IntegrityError`, `uq_job_action`
- 단위 `tests/unit/test_job_recovery.py`: `job_recovery.plan`의 표(kind × 체크포인트 사실) 전부
- 단위 `tests/unit/test_runner.py` 추가: `Runner(queue=SqlJobQueue)` 동기 모드로 ① 재개 작업이 interrupt 소비 전에 회수 → 같은 재개 값으로 다시 재개 → 결과 같음 ② 소비 뒤 회수 → retry ③ start가 그래프 시작 뒤 회수 → retry ④ 노드 사이 `LeaseLost` → 다음 노드가 돌지 않고 결과를 쓰지 않음(InMemorySaver를 '재시작' 사이에 같이 쓴다) ⑤ `durable`이면 앱 시작이 `fail_stale`을 부르지 않음(`test_api.py`의 수명 주기 테스트)
- 단위 `tests/unit/test_reconcile.py`: 검사 12(작업 행이 있으면 보고하지 않음, `JobAudit` 없으면 지금 그대로), 검사 13 출력·JSON, `--apply`가 고치지 않음. `test_cli_run.py`: `--from-processing`이 살아 있는 작업이면 종료 코드 1과 상태 안내
- `tests/postgres/test_job_store_pg.py`: 두 연결의 꺼내기(서로 다른 검토 건 → 둘 다 꺼냄, 같은 검토 건 → 하나만), 회수와 펜스가 PostgreSQL에서도 단위와 같은 결과, 실행기 스레드 모드(작업 스레드 2)로 spec 셋 처리 중 실행기를 닫고 새 실행기를 열면 남은 작업이 끝까지 간다

### U4 이전 도구
- `tests/postgres/test_migrate_ops_db.py`: 데모 백엔드로 spec 몇 건을 registered·in_review·rejected까지 만든 SQLite 파일 → dry run(쓰기 없음, 보고) → `--apply` → 표마다 행 수·해시 같음, `new_part_event` 다음 id > 원본 최대, 대상이 비어 있지 않으면 거부, processing·queued 작업·고아 행·표시 번호 중복·NUL·길이 초과가 있으면 거부와 보고, 중간 예외를 넣으면 대상이 비어 있음(롤백)
- `tests/postgres/test_migrate_checkpoints.py`: 같은 SQLite의 체크포인트 → 복사 → thread마다 values·next·interrupts 같음 → PostgreSQL 쪽에서 in_review 건 승인 → registered. 대상에 같은 thread가 있으면 건너뛰고 보고
- 단위: 인자 검증(원본이 SQLite가 아니면, 대상이 PostgreSQL이 아니면 종료 코드 2), 출력에 비밀번호 없음

### U5 평가·Studio·문서
- `tests/postgres/test_eval_ops_db.py`: `EVAL_DATABASE_URL` = `DATABASE_URL`이면 거부, 표지 없고 표가 있으면 거부, 빈 DB면 초기화 + 표지, 표지가 있으면 모두 지우고 HEAD + 체크포인터 표 + 표지, `EVAL_DATABASE_URL`이 비면 PostgreSQL 단계를 건너뛰고 Neo4j만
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
| **C9-U0 기반** | G3·G4·G5·G36, 설정 4.4절, G34 골격 | `pyproject.toml`(의존성·마커 `postgres`), `uv.lock`, `docker-compose.yml`, `.env.example`, `settings.yaml`(`postgres`·`job` 절), `src/registry/config.py`, 새 `src/registry/dburl.py`, 새 `tests/postgres/__init__.py`·`tests/postgres/conftest.py`, `tests/conftest.py`(`compose_postgres_image`·initdb 인자 읽기만), `.github/workflows/ci.yml`(`postgres` 작업), `tests/unit/test_config.py`, 새 `tests/unit/test_dburl.py`·`tests/unit/test_compose.py` | 없음(**맨 앞, 단독 머지**) | `uv sync` 뒤 `uv.lock` 차이가 G4 목록뿐, `docker compose config`가 통과(비밀 값을 출력하지 않게 `--quiet`), `docker compose up -d postgres postgres-eval` 뒤 둘 다 healthy, 이미지의 볼륨 지점이 `/var/lib/postgresql`임을 확인해 보고 |
| **C9-U1 운영 DB** | G7~G17, G29의 Alembic 부분, G38~G41, `registry ping` | `src/registry/stores/ops_repo.py`(맨 먼저 `Base`의 이름 규칙(G39), 그다음 PostgreSQL 엔진·세션·HEAD 확인·`SHOW`), 새 `src/registry/migrations/`(`__init__.py`의 `HEAD`, `env.py`, `versions/0001_baseline.py`), 새 `src/registry/schema.py`(upgrade·current, 체크포인터 단계는 U2가 끼우는 자리만), `src/registry/context.py`(`ops_repo()` 조립 함수만), `src/registry/cli.py`(`migrate schema`·`ping`·S29의 세 명령을 `ops_repo()`로), `src/registry/ops_commands.py`(`MIGRATE_SCHEMA`·`MIGRATE_ORDER`), `tests/unit/test_ops_concurrency.py`(목록·정적 검사), `tests/unit/test_import_boundaries.py`, 새 `tests/unit/test_migrations.py`, 새 `tests/postgres/test_ops_pg.py`·`test_ops_contract_pg.py`·`test_schema_pg.py` | U0 | **`alembic check` 차이 없음**(SQLite 임시 파일·PostgreSQL 둘, G11·G39·G40), head 하나(G41), `uv run registry migrate schema --apply`를 로컬 `postgres`에 돌려 HEAD, `uv run registry ping` 통과, `DATABASE_URL`을 PostgreSQL로 둔 `REGISTRY_BACKEND=` 없는 API가 시작해 `/api/health`(체크포인터는 아직 SQLite여도 된다) |
| **C9-U2 체크포인터** | G6·G18·G19, G29의 체크포인터 부분 | `src/registry/context.py`(`open_graph_at`·`open_graph`·`checkpoint_location`·`PgCheckpointLocation`), `src/registry/schema.py`(체크포인터 단계), `src/registry/cli.py`(`_pipeline`·`_backend`만), `src/registry/api/runner.py`(머리말 문장만), `tests/unit/test_context.py`, 새 `tests/postgres/test_checkpointer_pg.py` | U1 | PostgreSQL로 `uv run registry run data/specs/spec_01…` → in_review, `registry resume … --action approve` → registered(실제 LLM은 쓰지 않아도 되며 쓰면 비용을 보고) 또는 데모 구현으로 같은 흐름 |
| **C9-U3 작업 큐** | G20~G28 | 새 `src/registry/jobs.py`, `src/registry/api/job_queue.py`(다시 내보내기), `src/registry/stores/ops_repo.py`(모델 절에 `JobRow`만), 새 `src/registry/stores/job_store.py`, 새 `src/registry/migrations/versions/0002_job.py`(+ `HEAD`. CR-010 개정이 먼저 머지됐으면 그 뒤로 잇는다, G41), 새 `src/registry/job_recovery.py`, `src/registry/api/runner.py`(주입·회수 실행·펜스), `src/registry/api/app.py`(`_lifespan`의 `fail_stale` 조건과 `Runner(queue=…)` 인자만. **미들웨어 부분은 건드리지 않는다**, 7.3절), `src/registry/context.py`(`Backend.make_queue`·`jobs`), `src/registry/service.py`(`audit_processing`·검사 13·`ReconcileReport`), `src/registry/cli.py`(`retry`의 `--from-processing` 거부, reconcile 출력 13), `tests/unit/test_job_queue.py`, 새 `tests/unit/test_job_store.py`·`test_job_recovery.py`, `tests/unit/test_runner.py`, `tests/unit/test_reconcile.py`, `tests/unit/test_cli_run.py`, `tests/unit/test_api.py`(수명 주기), 새 `tests/postgres/test_job_store_pg.py` | U2 | `uv run pytest -q -m load tests/load`(SQLite 경로 그대로), 로컬 PostgreSQL에서 서버를 띄워 문서 처리 중 강제 종료 → 다시 시작 → `lease_seconds` 뒤 이어서 in_review가 됨을 보고(시간을 줄인 설정으로 해도 된다. settings.yaml 값은 바꾸지 않고 환경별 덮어쓰기 없이 테스트 설정 파일로) |
| **C9-U4 이전 도구** | G30·G31 | 새 `src/registry/stores/ops_db_migration.py`, 새 `src/registry/checkpoint_migration.py`, `src/registry/cli.py`(`migrate ops-db`·`migrate checkpoints`만), `src/registry/ops_commands.py`(상수 둘), 새 `tests/postgres/test_migrate_ops_db.py`·`test_migrate_checkpoints.py`, 새 `tests/unit/test_migrate_args.py` | U2(U3와 병렬. `job` 표는 `Base.metadata`에서 저절로 따라온다) | 백업(`D:\opms_backup\20261102-dev-reset`)의 사본(복사본으로만)으로 dry run 결과를 보고 |
| **C9-U5 평가·Studio·문서** | G32·G33, 8.3절 문서 | `src/registry/eval_db.py`(PostgreSQL 단계 호출), 새 `src/registry/stores/eval_ops_db.py`, `src/registry/cli.py`(`eval prepare`만), `eval/target.py`·`eval/run_eval.py`(`--ops-db`), `.env.studio`(머리말 주석만), `README.md`, `docs/PRD.md`, `docs/DECISIONS.md`, 이 설계서의 '구현 중 달라진 점', 새 `tests/postgres/test_eval_ops_db.py`, `tests/unit/test_run_eval_args.py` | U2(U3·U4와 병렬. 문서의 U3·U4 몫은 그 단위가 머지된 뒤 마무리) | `uv run registry eval prepare`가 로컬 `postgres-eval`을 초기화하고 운영 `postgres`는 건드리지 않음(초기화 전후 운영 DB 행 수 비교)을 보고 |

### 7.2 브랜치와 머지 순서

- test/temp에서 단위마다 worktree 브랜치(`b3-c9-u0` 등). **C9-U0을 3차 묶음에서 먼저 머지**한다(의존성·lock은 충돌 비용이 크다. 다른 단위가 `pyproject.toml`·`uv.lock`을 고치지 않는다)
- U1 → U2 차례, 그다음 U3·U4·U5 병렬
- 계약 단위(CR-010의 C0)와 겹치지 않는다(계약 변경 없음)

### 7.3 다른 CR과 겹칠 수 있는 파일

| 파일 | 이 CR | 겹칠 가능성 |
|---|---|---|
| `pyproject.toml`·`uv.lock` | 의존성·마커 | CR-011(LLM 모델)은 설정만이면 없음. 의존성을 더하는 CR이 생기면 U0 뒤로 |
| `settings.yaml`·`config.py` | 새 절 `postgres`·`job`, 검증기 | CR-011이 `llm` 절을 고치면 같은 파일(절이 다르면 충돌 없음). **`llm.request_timeout`·`retry`를 바꾸면 임대 검증기(G24)가 다시 계산한다** |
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
| R6 | 임대 시간 판단(절전·GC 멈춤·DB 지연) | 자기 펜싱(G24)과 검증기. 남는 틈은 5.3절 |
| R7 | 라이브러리 내부 구조(PostgresSaver 잠금·`list()` yield·MIGRATIONS 길이)가 판 올림으로 바뀔 수 있다 | 잠금 회귀 테스트(U2), 시작 때 MIGRATIONS 확인(G19), DECISIONS '업그레이드 확인'에 항목 |
| R8 | 스키마 경로 둘(SQLite `create_all`, PostgreSQL Alembic)이 갈라진다 | 어긋남 검사가 단위 테스트에 있다(G11 ③), G38 규칙 |
| R9 | 넣기 두 트랜잭션(G22)의 틈 | 검사 12가 정확히 보고, 복구는 `retry --from-processing` |
| R10 | 이미지 18.4가 최신 소판(18.6)이 아니다 | F8(2주가 지나면 올리고 정렬·체크포인터 테스트를 다시 돈다) |
| R11 | 개발자가 `migrate schema --apply`를 잊고 서버를 켠다 | 시작이 `SchemaOutdated`로 실패하고 명령을 알려 준다(G11) |
| R12 | 평가 초기화가 잘못된 DB를 지운다 | 세 겹 가드(G32), 테스트 |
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
| F12 | M4(다중 프로세스)·M5(outbox) | G37의 이음매로 |

### 8.3 문서(C9-U5)

- PRD 머리말: 'CR-009 변경' 상자(바꾼 것: 의존성, compose 서비스, settings `postgres`·`job`, 새 표 `job`, Alembic, Protocol `JobQueue` 선언 둘·`JobAudit`, CLI 새 명령, reconcile 검사 13. 바꾸지 않은 것: 4절 맨 앞 목록)
- PRD 2절 표 '운영 DB' 행: "SQLAlchemy + PostgreSQL(Docker Compose `postgres`, 운영·개발) / SQLite(단위·gold·데모·평가 기본·Studio)" | 뼈대 이후: "다중 프로세스 동시 실행(M4)". 'API' 행 뼈대 이후의 '다중 프로세스 작업 큐' → '다중 프로세스 작업자(M4)'. 1절 앞 '이 문서의 쓰임'의 "Docling OCR과 PostgreSQL은 이 뼈대가 돈 다음에 붙인다" → "Docling OCR은 … PostgreSQL은 CR-009로 붙였다"
- PRD #ops-db: 첫 문단(PRD:1217)을 'PostgreSQL이면 Alembic(G11), SQLite면 create_all + 고정 DDL'로, '동시성 규칙'에 PostgreSQL 문단(G7·G8·G9), 'PostgreSQL 전제'(PRD:1259)를 '확인 테스트가 있다'로, 표 목록에 `job`, '체크포인터'(PRD:1313)를 G18·G19로
- PRD #runtime: '재실행'(작업 큐가 있으면 재시작해도 이어진다), '작업 없는 processing'(검사 12 보강), 새 '작업 큐 정합'(검사 13), '운영 순서'(맨 앞 `migrate schema`), '동시성'(I2·I3·I7·I8의 PostgreSQL 대응, 체크포인터 주의에 PostgresSaver), '시작 정리와 프로세스 하나 전제'(영속 큐면 `fail_stale` 생략), '재확인 기록' 논증 (b)·(c)에 'G7 아래 id 순서 = 커밋 순서'
- PRD #layout: 새 파일(`jobs.py`, `dburl.py`, `schema.py`, `job_recovery.py`, `checkpoint_migration.py`, `migrations/`, `stores/job_store.py`·`ops_db_migration.py`·`eval_ops_db.py`, `tests/postgres/`)
- PRD 마지막 절(개발 순서 끝): 'PostgreSQL 순서는 CR-008 9.2절' → 'M1~M3은 CR-009, M4·M5는 남음'
- DECISIONS: G1~G38 요약, 의존성 판과 2주 규칙, '업그레이드 확인'(PostgresSaver 잠금·MIGRATIONS, Alembic 개정 SQLite 실행), '남은 일' F1~F12, CR-008 F2를 'M1~M3 완료(CR-009)'로
- README: 처음 설치(`.env`의 두 비밀번호 → `docker compose up -d neo4j postgres` → `registry migrate schema --apply` → `ontology sync` → `seed load`), 다른 개발자의 SQLite 이전(`migrate ops-db` → `migrate checkpoints` → `reconcile`), 백업(`pg_dump`), 평가 준비

---

## 9. 정할 것(슈퍼바이저 질문)

| 번호 | 질문 | 이 설계의 권고 |
|---|---|---|
| Q1 | PostgreSQL 쓰기를 advisory 잠금 하나로 직렬화(G7)해도 되나 | **예.** SQLite의 정확성 논증을 그대로 옮기는 가장 작은 변경이다. 완화는 F1 |
| Q2 | 넣기를 두 트랜잭션(G22)으로 하고 Protocol 넷 변경을 피해도 되나 | **예.** 틈은 B2-FIX와 같은 모양이고 검사 12가 정확히 본다. 한 트랜잭션이 필요하면 `OpsRepo`·`ProposalStore` 네 메서드에 `enqueue` 인자를 더하는 안이 있다 |
| Q3 | 이미지 `postgres:18.4-bookworm`(2주 규칙) vs `18.6`(최신, 10-26) | **18.4**로 시작하고 F8 |
| Q4 | 체크포인터를 같은 DB의 `langgraph` 스키마에(G6) | **예** |
| Q5 | PostgreSQL 테스트를 기본 경로 밖 `tests/postgres/`로(G34) | **예**(CLAUDE.md 단위 테스트 명령을 바꾸지 않아도 된다) |
| Q6 | NUL이 든 md·txt를 업로드 단계에서 거절할지(F9) | 이번에는 하지 않고(API 동작 변경) 실패로 드러나게 둔다. 원하면 별도 BUG |
| Q7 | `job` 절 값(임대 300초·하트비트 15초·폴링 15초·횟수 3) | 권고값. CR-011이 `llm.request_timeout`을 바꾸면 검증기가 다시 본다 |
| Q8 | reconcile 가번호 검사 13 | 다른 3차 묶음 CR이 검사를 더하지 않으면 13으로 확정 |
| Q9 | 평가 target 기본은 SQLite로 두고 `--ops-db eval`을 선택으로(G32) | **예** |
| Q10 | 이름 규칙(G39)의 형식과, 기준 개정에 `server_default`를 두지 않는 것(G40) | **예**. 기존 SQLite 파일의 이름 없는 제약은 그대로 둔다(F2에서 정리) |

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
  `- SQLite 운영 DB를 PostgreSQL로 한 번 옮기기(DATABASE_URL이 PostgreSQL이고 비어 있을 때, 서버·CLI를 끄고): uv run registry migrate ops-db --from sqlite:///data/ops.sqlite [--apply] → uv run registry migrate checkpoints --from data/checkpoints.sqlite [--apply] → uv run registry reconcile`

**하지 말 것**
- 64~65행을 다음으로:
  `- 테스트 컨테이너 밖에서 파괴 명령을 실행하지 않는다: docker compose down -v, docker volume rm(registry-postgres·registry-postgres-eval), MATCH (n) DETACH DELETE n,`
  `  운영 PostgreSQL의 DROP·TRUNCATE·DELETE 문, data/ 삭제. 평가 DB(Neo4j·PostgreSQL) 초기화는 registry eval prepare로만 한다. Studio(langgraph dev)는 .env.studio로만 돌린다.`
- 68~69행의 PostgreSQL 문장 뒤에 덧붙인다:
  `운영 DB 코드에서 방언(sqlite·postgresql)으로 분기하는 곳은 dburl.py·SqlOpsRepo의 엔진 생성·context.py 조립·schema.py뿐이다. 새 표·열·인덱스는 모델·Alembic 개정·(기존 SQLite 파일용) 고정 DDL 표를 함께 바꾼다.`

**멈추고 물어볼 것**(선택): '운영 DB 스키마 변경' 뒤에 `(Alembic 개정 포함)`을 더한다.

---

## 변경 이력

- v1(2026-11-02): 초안. 사용자 결정(11/02)과 M0 승인에 따라 CR-008 9.2절 M1~M3을 구현 설계로 바꿨다. SQLite 전제 전수 목록(1.2절 S1~S43), 라이브러리 확인(1.3절, PyPI 휠을 scratch에서 읽음), 결정 G1~G38, 단위 C9-U0~U5, 질문 Q1~Q9
- v1 보강(2026-11-02): 슈퍼바이저 입력(CR-010 DB 검토 R1·R3, BUG-006) 반영. G8에 스냅샷 가정 목록(CR-004 이력·CR-007·CR-010 목록), G13에 삭제 순서, 새 결정 G39(MetaData 이름 규칙)·G40(`server_default` 정리)·G41(Alembic 개정 순서와 CR-010 표), 4.3절과 C9-U1 완료 기준에 `alembic check` 차이 없음, 7.3절에 `api/app.py`는 `_lifespan`만(미들웨어는 BUG-006 몫)·migrations 겹침, Q10. test/temp `5be3aa3`을 들여왔다
