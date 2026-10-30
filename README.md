# parts-registry · 온톨로지 기반 부품 등록 자동화

협력사·설계팀의 부품 사양서를 온톨로지 규칙으로 분류·추출·정규화·검증하고, 기존 품번과의 중복을 찾은 뒤
담당자 검토를 거쳐 Neo4j 부품 마스터에 등록하는 LangGraph 파이프라인.

- 기준 문서: [docs/PRD.md](docs/PRD.md) (v0.3.4), 결정 기록: [docs/DECISIONS.md](docs/DECISIONS.md)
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
| gold 파일 검사(사양서·gold·llm 짝, 온톨로지 코드, 인용 원문 대조) | `uv run python scripts/check_gold.py` |
| 실제 모델로 8건 반복 확인(API 비용, gold LLM 출력과 나란히) | `uv run python scripts/try_llm.py --rounds 3` |
| 실제 모델로 첫 검토까지 돌려 이슈 코드를 gold와 비교(API 비용) | `uv run python scripts/try_issues.py` |
| 프롬프트 version·해시 고정(본문을 바꾸면 version을 올린 뒤) | `uv run registry prompts lock` |
| 가짜 API 예시 데이터 생성(data/gold·seed → web/src/api/fixtures.ts, Step 9까지) | `pnpm --dir web build:fixtures` |
| Studio(.env.studio: 별도 운영 DB, 평가용 Neo4j, dry_run. 가상 환경 .venv-studio) | `UV_PROJECT_ENVIRONMENT=.venv-studio uv run langgraph dev` (PowerShell은 아래 Studio 절) |
| Neo4j Browser | http://localhost:7474 (평가용 http://localhost:7475) |
| 온톨로지 반영(원본 → 컴파일 → Neo4j). 커밋한 뒤 sync한다 | `uv run registry ontology diff` / `uv run registry ontology sync` |
| 시드 제품 적재(현재 온톨로지 버전으로 검사, 멱등) | `uv run registry seed load` |
| 예약 노드 이전(D20, 기본 dry run. `--apply`면 스키마를 맞춘 뒤 이전, 다시 돌리면 변화 0) | `uv run registry migrate reservations [--apply]` |
| 계약 생성(contracts.py → JSON Schema·예시 → TS 타입) | `uv run registry contracts export && pnpm --dir web gen:types` |
| API | `uv run uvicorn registry.api.app:app --host 127.0.0.1 --reload` (http://127.0.0.1:8000/api/health, /docs) |
| 웹(가짜 API) | `pnpm --dir web install && pnpm --dir web dev` (자세한 내용은 [web/README.md](web/README.md)) |

### Studio

`langgraph dev`는 `langgraph.json`의 `env`대로 `.env.studio`를 읽는다. 운영 저장소에 쓰지 않도록 별도 운영 DB(`data/ops.studio.sqlite`), 평가용 Neo4j(7688), `REGISTER_MODE=dry_run`을 쓴다.

가상 환경도 `.venv-studio`로 따로 둔다. Studio를 `.venv`로 띄워 두면 그 프로세스가 `.venv`의 파일을 잡아, `uv sync`가 `.venv`를 다시 만들다 반쯤 지운 채 멈춘다(10/30 실제로 일어남).

**한국어 Windows**: langgraph-api가 자기 `openapi.json`과 `.env.studio`를 OS 기본 인코딩(cp949)으로 읽어 `UnicodeDecodeError`로 뜨지 않는다. UTF-8 모드로 띄운다.

```powershell
$env:UV_PROJECT_ENVIRONMENT = ".venv-studio"; $env:PYTHONUTF8 = "1"; uv run langgraph dev
```

```bash
UV_PROJECT_ENVIRONMENT=.venv-studio PYTHONUTF8=1 uv run langgraph dev
```

PYTHONUTF8는 사용자 환경 변수에 한 번 등록해 두어도 된다.

그래프는 규칙 스냅샷을 Neo4j(`OntologyVersion`)에서 읽으므로, Studio가 쓰는 평가용 Neo4j에도 온톨로지가 있어야 한다. Step 9의 `registry eval prepare`가 생기기 전까지는 평가용 Neo4j에 한 번 sync해 둔다.

```powershell
$env:NEO4J_URI = "bolt://localhost:7688"; uv run registry ontology sync   # 평가용 Neo4j(비밀번호는 NEO4J_EVAL_PASSWORD)
```

### 단건 실행(Step 1부터)

```bash
uv run registry run data/specs/<file>            # interrupt에서 멈추면 payload(JSON, review_no 포함)를 출력하고 운영 DB에 기록
uv run registry resume rv-0001 --action approve  # review_id나 review_no. edit는 --edits '{"length": "30"}'
uv run registry retry rv-0001                    # 실패한 건을 같은 thread에서 이어 실행
uv run registry reconcile [--apply]              # Neo4j 등록과 운영 DB 기록이 어긋난 건 확인(--apply면 다시 기록)
```

체크포인트는 `data/checkpoints.sqlite`, 운영 DB는 `DATABASE_URL`(기본 `data/ops.sqlite`)이다. 규칙 스냅샷은 운영 Neo4j에서 읽으므로 먼저 `registry ontology sync`가 돼 있어야 한다. 아직 review를 뺀 노드는 스텁이라 결과는 고정값이다.

### 온톨로지 원본 고치기

`ontology/`(YAML·CSV)를 고치고 `ontology.yaml`의 `version`을 올린 뒤 `uv run registry ontology diff`로 필요한 올림 수준(patch·minor·major)과 영향받는 품목을 확인한다. 커밋하고 `uv run registry ontology sync`로 반영한다. 커밋하지 않은 변경은 sync가 거부한다(git으로 재현할 수 있게. `APP_ENV=dev`에서만 `--allow-dirty`). 원본을 고치면 같은 커밋에서 `tests/fixtures/ontology/`도 같이 고친다.

**클래스 추가 절차(코드·settings.yaml 수정 없음)**
1. `ontology/classes.yaml`에 클래스(parent, label, definition, 필요하면 distinguishing_properties)를 넣는다
2. `ontology/constraints.yaml`에 그 클래스의 제약(필수·범위)을, 새 속성이 있으면 `properties.yaml`에 정의를 넣는다
3. `ontology/vocab/terms.csv`에 표기(동의어)를, 새 개념이 있으면 `vocab/concepts.csv`에 넣는다
4. `ontology.yaml`의 version을 올리고(클래스 추가는 minor) `tests/fixtures/ontology/`에 같은 변경을 복사한 뒤 `uv run pytest -q`
5. 커밋 → `uv run registry ontology diff` → `uv run registry ontology sync`

진행 단계는 PRD의 '개발 순서 프롬프트'를 따른다. 현재 Step 0·0w·1·2a·2b까지 완료.
