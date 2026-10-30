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
| Studio(.env.studio: 별도 운영 DB, 평가용 Neo4j, dry_run) | `uv run langgraph dev` |
| Neo4j Browser | http://localhost:7474 (평가용 http://localhost:7475) |
| 온톨로지 반영(원본 → 컴파일 → Neo4j). 커밋한 뒤 sync한다 | `uv run registry ontology diff` / `uv run registry ontology sync` |
| 계약 생성(contracts.py → JSON Schema·예시 → TS 타입) | `uv run registry contracts export && pnpm --dir web gen:types` |
| API | `uv run uvicorn registry.api.app:app --host 127.0.0.1 --reload` (http://127.0.0.1:8000/api/health, /docs) |
| 웹(가짜 API) | `pnpm --dir web install && pnpm --dir web dev` (자세한 내용은 [web/README.md](web/README.md)) |

### Studio

`uv run langgraph dev`는 `langgraph.json`의 `env`대로 `.env.studio`를 읽는다. 운영 저장소에 쓰지 않도록 별도 운영 DB(`data/ops.studio.sqlite`), 평가용 Neo4j(7688), `REGISTER_MODE=dry_run`을 쓴다.

**한국어 Windows**: langgraph-api가 자기 `openapi.json`과 `.env.studio`를 OS 기본 인코딩(cp949)으로 읽어 `UnicodeDecodeError`로 뜨지 않는다. UTF-8 모드로 띄운다.

```powershell
$env:PYTHONUTF8 = "1"; uv run langgraph dev     # 또는 사용자 환경 변수에 PYTHONUTF8=1을 한 번 등록
```

### 단건 실행(Step 1부터)

```bash
uv run registry run data/specs/<file>            # interrupt에서 멈추면 payload(JSON, review_no 포함)를 출력하고 운영 DB에 기록
uv run registry resume rv-0001 --action approve  # review_id나 review_no. edit는 --edits '{"length": "30"}'
uv run registry retry rv-0001                    # 실패한 건을 같은 thread에서 이어 실행
```

체크포인트는 `data/checkpoints.sqlite`, 운영 DB는 `DATABASE_URL`(기본 `data/ops.sqlite`)이다. Step 1의 노드는 review를 빼고 스텁이라 결과는 고정값이다.

### 온톨로지 원본 고치기

`ontology/`(YAML·CSV)를 고치고 `ontology.yaml`의 `version`을 올린 뒤 `uv run registry ontology diff`로 필요한 올림 수준(patch·minor·major)과 영향받는 품목을 확인한다. 커밋하고 `uv run registry ontology sync`로 반영한다. 커밋하지 않은 변경은 sync가 거부한다(git으로 재현할 수 있게. `APP_ENV=dev`에서만 `--allow-dirty`). 원본을 고치면 같은 커밋에서 `tests/fixtures/ontology/`도 같이 고친다.

진행 단계는 PRD의 '개발 순서 프롬프트'를 따른다. 현재 Step 0·0w·1·2a까지 완료.
