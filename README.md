# parts-registry · 온톨로지 기반 부품 등록 자동화

협력사·설계팀의 부품 사양서를 온톨로지 규칙으로 분류·추출·정규화·검증하고, 기존 품번과의 중복을 찾은 뒤
담당자 검토를 거쳐 Neo4j 부품 마스터에 등록하는 LangGraph 파이프라인.

- 기준 문서: [docs/PRD.md](docs/PRD.md) (v0.3.8 + CR-001~CR-008), 결정 기록: [docs/DECISIONS.md](docs/DECISIONS.md)
- 코딩 에이전트 규칙: [CLAUDE.md](CLAUDE.md)

## 준비

필요한 것: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker Desktop.

```bash
uv sync
cp .env.example .env      # NEO4J_PASSWORD, NEO4J_EVAL_PASSWORD(8자 이상) 채우기
docker compose up -d neo4j neo4j-eval
uv run registry ping      # 두 Neo4j ping + 그래프 1회 실행(LANGSMITH_TRACING=true면 trace 1건)
```

`LANGSMITH_API_KEY`·`OPENAI_API_KEY`는 `.env`나 사용자 환경 변수 중 한 곳에 둔다(환경 변수가 우선).

## 자주 쓰는 명령

| 하는 일 | 명령 |
| --- | --- |
| 단위 테스트(Docker·LLM·네트워크 없이) | `uv run pytest -q -m "not neo4j"` |
| 전체 테스트(testcontainers, Docker 필요) | `uv run pytest -q` |
| gold test(LLM·Docker·네트워크 없이. 맡은 Step 전의 묶음은 xfail) | `uv run pytest -q tests/gold` |
| 실행기 부하 확인(데모 백엔드·작업 스레드 2·4로 24건 동시, LLM·Docker 없이. 기본 실행에서 빠진다, CR-008) | `uv run pytest -q -m load tests/load` |
| gold 파일 검사(사양서·gold·llm 짝, 온톨로지 코드, 인용 원문 대조) | `uv run python scripts/check_gold.py` |
| 실제 모델로 8건 반복 확인(API 비용, gold LLM 출력과 나란히) | `uv run python scripts/try_llm.py --rounds 3` |
| 실제 모델로 첫 검토까지 돌려 이슈 코드를 gold와 비교(API 비용) | `uv run python scripts/try_issues.py` |
| 프롬프트 version·해시 고정(본문을 바꾸면 version을 올린 뒤) | `uv run registry prompts lock` |
| Studio(.env.studio: 별도 운영 DB, 평가용 Neo4j, dry_run. 가상 환경 .venv-studio) | `UV_PROJECT_ENVIRONMENT=.venv-studio uv run langgraph dev` (PowerShell은 아래 Studio 절) |
| Neo4j Browser | http://localhost:7474 (평가용 http://localhost:7475) |
| 온톨로지 반영(원본 → 컴파일 → Neo4j). 커밋한 뒤 sync한다 | `uv run registry ontology diff` / `uv run registry ontology sync` |
| 시드 제품 적재(현재 온톨로지 버전으로 검사, 멱등) | `uv run registry seed load` |
| 온톨로지 제안 확인·반영(관리자, 서버와 같은 `DATABASE_URL`. 아래 '온톨로지 제안' 절) | `uv run registry ontology proposal list` / `show <id>` / `apply <id> [--edited PATH]` |
| 평가(평가 DB 준비 → 데이터셋 → 실험, 아래 평가 절) | `uv run registry eval prepare && uv run python eval/run_eval.py --split smoke` |
| 예약 노드 이전(D20, 기본 dry run. `--apply`면 스키마를 맞춘 뒤 이전, 다시 돌리면 변화 0) | `uv run registry migrate reservations [--apply]` |
| 이전 전체 순서(각 명령을 `--apply` 없이 먼저 돌려 본다. 오래 걸리는 쓰기라 서버를 끄고 실행, CR-008 P21) | `registry migrate reservations` → `migrate parts` → `migrate review-payloads` → `migrate review-queue` → `migrate sources` → `reconcile`(각 `--apply`. 순서는 `ops_commands.MIGRATE_ORDER`) |
| 검토 대기 묶음 이전(이미 대기 중인 건의 `queue_group` 채우기, CR-004. 기본 dry run, `--apply`면 건마다 쓰고 다시 돌리면 0건. 묶음 규칙을 바꾼 배포 때 필수) | `uv run registry migrate review-queue [--apply]` |
| 원본 보관 이전(기존 문서에 보관 키 채우기, CR-006. 기본 dry run, `--apply`면 행마다 쓰고 다시 돌리면 0건. 순서는 `review-queue` 다음, `reconcile` 앞) | `uv run registry migrate sources [--apply]` |
| 계약 생성(contracts.py → JSON Schema·예시 → TS 타입) | `uv run registry contracts export && pnpm --dir web gen:types` |
| API | `uv run uvicorn registry.api.app:app --host 127.0.0.1 --reload` (http://127.0.0.1:8000/api/health, /docs) |
| 데모 백엔드(Neo4j·LLM 없이, data/specs의 사양서만) | `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1` |
| 웹(데모 백엔드 또는 실제 API에 붙음) | `pnpm --dir web install && pnpm --dir web dev` (자세한 내용은 [web/README.md](web/README.md)) |

### Studio

`langgraph dev`는 `langgraph.json`의 `env`대로 `.env.studio`를 읽는다. 운영 저장소에 쓰지 않도록 별도 운영 DB(`data/ops.studio.sqlite`), 평가용 Neo4j(7688), `REGISTER_MODE=dry_run`을 쓴다.
`.env.studio`의 `SOURCE_STORE_DIR=data/studio/uploads`(원본 보관 위치, CR-006)는 Studio 그래프 실행에서는 쓰이지 않는다(노드는 보관소를 읽지 않는다). `.env.studio` 값을 환경에 올리고 `registry run`을 돌릴 때만 의미가 있고, 그때 원본이 운영 보관 폴더(`data/uploads`)에 섞이지 않게 한다.

가상 환경도 `.venv-studio`로 따로 둔다. Studio를 `.venv`로 띄워 두면 그 프로세스가 `.venv`의 파일을 잡아, `uv sync`가 `.venv`를 다시 만들다 반쯤 지운 채 멈춘다(10/30 실제로 일어남).

**한국어 Windows**: langgraph-api가 자기 `openapi.json`과 `.env.studio`를 OS 기본 인코딩(cp949)으로 읽어 `UnicodeDecodeError`로 뜨지 않는다. UTF-8 모드로 띄운다.

```powershell
$env:UV_PROJECT_ENVIRONMENT = ".venv-studio"; $env:PYTHONUTF8 = "1"; uv run langgraph dev
```

```bash
UV_PROJECT_ENVIRONMENT=.venv-studio PYTHONUTF8=1 uv run langgraph dev
```

PYTHONUTF8는 사용자 환경 변수에 한 번 등록해 두어도 된다.

그래프는 규칙 스냅샷을 Neo4j(`OntologyVersion`)에서 읽으므로, Studio가 쓰는 평가용 Neo4j에도 온톨로지가 있어야 한다. `uv run registry eval prepare`로 준비한다(아래 평가 절).

### 단건 실행(Step 1부터)

```bash
uv run registry run data/specs/<file>            # interrupt에서 멈추면 payload(JSON, review_no 포함)를 출력하고 운영 DB에 기록
uv run registry resume rv-0001 --action approve  # review_id나 review_no. edit는 --edits '{"length": "30"}'
uv run registry retry rv-0001                    # 실패한 건을 같은 thread에서 이어 실행
uv run registry retry rv-0001 --from-processing  # processing으로 남은 건(Ctrl-C·서버 재시작 등)을 이어 실행. 서버가 그 건을 돌리지 않을 때만
uv run registry reconcile [--apply] [--verify-sources]  # 저장소 정합 확인(--apply면 등록 기록을 다시 쓴다. 원본 보관 검사 10·표시 번호 중복 검사 11·작업 없는 processing 검사 12는 보고만, --verify-sources면 보관 원본 전체의 SHA-256까지)
```

`run`은 웹 업로드와 같은 정책(확장자 md·txt·xlsx, `settings.upload`의 `max_bytes`·`max_name_chars`)으로 원본을 보관소(`SOURCE_STORE_DIR`, 기본 `data/uploads`)에 복사한 뒤 처리한다(CR-006). 원본 파일을 고치거나 옮겨도 `retry`는 보관본을 읽는다. 원본은 기한 없이 보관하고 지우는 명령은 없다. 운영 DB와 보관 폴더는 함께 백업한다.

`resume`은 in_review이고 그래프가 이번 라운드의 검토 화면을 기록한 뒤에만(기록 중이면 잠시 뒤 다시), `retry`는 failed일 때만 시작한다(서버와 같은 운영 DB 조건부 전이라 한쪽만 이긴다, CR-008 P18). 지면 지금 상태를 보이고 종료 코드 1이다. 검토 건이 processing으로 남았으면(서버 재시작, CLI가 진입한 직후의 예외 등. `registry reconcile` 검사 12가 보고한다) 서버가 그 건을 돌리지 않는 것을 확인하고 `registry retry <review_id|review_no> --from-processing`으로 복구한다.

체크포인트는 `data/checkpoints.sqlite`, 운영 DB는 `DATABASE_URL`(기본 `data/ops.sqlite`)이다. 규칙 스냅샷은 운영 Neo4j에서 읽으므로 먼저 `registry ontology sync`가 돼 있어야 한다. 아직 review를 뺀 노드는 스텁이라 결과는 고정값이다.

### 평가(Step 9)

평가는 평가 전용 Neo4j(`neo4j-eval`, `NEO4J_EVAL_URI`)에서 돈다. 운영 Neo4j에는 쓰지 않는다.

```bash
uv run registry eval prepare                          # 평가 DB를 비우고 sync + seed load((:EvalMarker)가 있거나 빈 DB만)
uv run python eval/build_dataset.py                   # data/gold → LangSmith 데이터셋 spec-extraction-v0(중복 예제 없음)
uv run python eval/run_eval.py --split smoke          # 실험 1건(--repetitions 기본 1, 발표용 수치만 3)
```

`run_eval`은 시작할 때 평가 DB의 온톨로지 해시와 시드 지문이 원본과 같은지 보고, 다르면 `registry eval prepare`부터 하라고 끝낸다. target은 `review_mode=auto`, `register_mode=dry_run`이고 호출마다 새 임시 운영 DB를 쓴다. 실험 전후 운영·평가 Neo4j의 `:Part` 수가 다르면 실패로 끝난다. 실행 전에 LLM 호출 최대 수(예제 수 × 반복 × 3)를 출력한다.

실험을 비교할 때 spec_06의 class_match 0점은 의도된 결과다. 원문에 머리 형상이 없어 모델이 클래스를 null로 답하고 사람이 set_class로 정한다(`docs/DECISIONS.md` D21). 이 감점을 없애려고 프롬프트를 고치지 않는다.

**비교 절차**

- 프롬프트: `src/registry/llm/prompts/*.md` 본문 수정 + front matter의 `version` 올리기 → `uv run registry prompts lock`(versions.lock 갱신) → `uv run pytest -q tests/gold` → `uv run python eval/run_eval.py` → LangSmith에서 두 실험 비교(실험 이름에 프롬프트 version이 들어간다)
- 규칙: `ontology/` 수정 → `uv run registry ontology diff`(제안 올림 수준 확인) → `ontology.yaml`의 `version` 올리기 → `uv run pytest -q tests/gold`(gold가 깨지면 규칙 변경의 영향) → 커밋 → `uv run registry ontology sync` → `uv run registry eval prepare` → `uv run python eval/run_eval.py` → 비교(실험 metadata의 `ontology_version`)

### 온톨로지 원본 고치기

`ontology/`(YAML·CSV)를 고치고 `ontology.yaml`의 `version`을 올린 뒤 `uv run registry ontology diff`로 필요한 올림 수준(patch·minor·major)과 영향받는 품목을 확인한다. 커밋하고 `uv run registry ontology sync`로 반영한다. 커밋하지 않은 변경은 sync가 거부한다(git으로 재현할 수 있게. `APP_ENV=dev`에서만 `--allow-dirty`). 원본을 고치면 같은 커밋에서 `tests/fixtures/ontology/`도 같이 고친다.

**클래스 추가 절차(코드·settings.yaml 수정 없음)**
1. `ontology/classes.yaml`에 클래스(parent, label, definition, 필요하면 distinguishing_properties)를 넣는다
2. `ontology/constraints.yaml`에 그 클래스의 제약(필수·범위)을, 새 속성이 있으면 `properties.yaml`에 정의를 넣는다
3. `ontology/vocab/terms.csv`에 표기(동의어)를, 새 개념이 있으면 `vocab/concepts.csv`에 넣는다
4. `ontology.yaml`의 version을 올리고(클래스 추가는 minor) `tests/fixtures/ontology/`에 같은 변경을 복사한 뒤 `uv run pytest -q`
5. 커밋 → `uv run registry ontology diff` → `uv run registry ontology sync`

### 온톨로지 제안(CR-003)

저신뢰 매핑으로 멈춘 검토 화면에서 검토자가 '온톨로지 제안'을 누르면, 서버가 그래프 밖에서 새 클래스·속성·개념의 제안을 만들어 운영 DB에 둔다. 제안은 자동 반영되지 않는다. 온톨로지 관리자가 아래 명령으로 확인·반영한다. 모든 명령은 서버와 **같은 `DATABASE_URL`**(절대 경로 권장)로 실행한다. 다르면 빈 운영 DB를 새로 만들어 쓴다.

```bash
uv run registry ontology proposal list                   # 제안 목록(운영 DB 경로도 보인다)
uv run registry ontology proposal show <id>              # 한 건 전체(JSON)
uv run registry ontology proposal apply <id> [--edited PATH] [--decided-by 이름]  # ontology/에 덧붙이고 minor 버전을 올린다. 커밋하지 않는다
uv run registry ontology proposal revert <id>            # 커밋 전 취소(= apply <id> --revert). 대상 파일이 모두 커밋 전이고 그 밖에 변경이 없을 때만
uv run registry ontology proposal reject <id> --reason 사유  # 반려(사유 필수)
uv run registry ontology proposal reset <id>             # 진행 중으로 멈춘 작업을 failed로
uv run registry ontology proposal mark-synced            # 반영 표시(보통 sync가 대신 한다)
```

apply는 `ontology/`가 커밋된 상태이고 Neo4j 현재 버전과 같을 때만 한다(잠금 파일은 작업 폴더 하나 안의 동시 실행만 막는다). 이미 커밋한 반영은 revert가 거부하므로 `git revert`로 되돌린다.

apply 뒤 순서: 브랜치에 커밋(apply가 커밋 메시지를 출력한다) → `uv run pytest -q tests/gold` → `uv run registry eval prepare` → `uv run python eval/run_eval.py --split smoke` → PR·머지 → `uv run registry ontology sync`. sync가 성공하면 제안이 `applied`로 표시되고(`--allow-dirty`면 표시하지 않는다. 새 코드가 서로 겹치는 approved가 둘 이상이면 표시하지 않고 `uv run registry reconcile`의 검사 9가 충돌로 보고한다), 그 검토 건의 화면에 '제안된 클래스로 진행'이 보인다. 자세한 절차는 `docs/DECISIONS.md`의 'CR-003 온톨로지 제안 Agent'.

진행 단계는 PRD의 '개발 순서 프롬프트'를 따른다. 현재 Step 0·0w·1·2a·2b까지 완료.
