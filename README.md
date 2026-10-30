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
| 계약 생성(contracts.py → JSON Schema·예시 → TS 타입) | `uv run registry contracts export && pnpm --dir web gen:types` |
| API | `uv run uvicorn registry.api.app:app --host 127.0.0.1 --reload` (http://127.0.0.1:8000/api/health, /docs) |
| 웹(가짜 API) | `pnpm --dir web install && pnpm --dir web dev` (자세한 내용은 [web/README.md](web/README.md)) |

진행 단계는 PRD의 '개발 순서 프롬프트'를 따른다. 현재 Step 0·0w까지 완료.
