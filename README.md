# parts-registry

> 사양서를 올리면 온톨로지 규칙으로 분류·추출·정규화하고, 중복을 찾아 담당자 검토 뒤 Neo4j 부품 마스터에 등록합니다.

이름이 아니라 **정규화된 핵심 속성**으로 중복을 찾습니다.

## 어떻게 동작하나

```mermaid
flowchart LR
    A[사양서<br/>md · txt · xlsx · csv] --> B[parse]
    B --> C[map_class<br/>분류]
    C --> D[extract<br/>추출]
    D --> E[normalize<br/>정규화]
    E --> F[validate<br/>검증]
    F --> G[dedupe<br/>중복 판정]
    G --> H{{review<br/>담당자 검토}}
    H --> I[(Neo4j<br/>부품 마스터)]
```

| 원칙 | 내용 |
| --- | --- |
| 규칙은 데이터로 | 클래스·속성·어휘는 `ontology/` YAML·CSV, 임계값은 `settings.yaml` |
| LLM은 두 곳만 | `map_class`, `extract`. 변환·병합·점수·판정은 코드 |
| 근거 필수 | 모든 값에 Evidence. 모르면 null, 추측하지 않음 |
| 사람이 최종 승인 | 수정값은 `overrides`에만 둠 |

## 화면

데모 백엔드로 띄운 화면입니다(시험 사양서 9건).

**대시보드** — 처리 상태, 검토 에이전트 성능, 온톨로지 그래프

![대시보드](docs/images/dashboard.png)

**처리 현황** — 올린 문서의 진행 상태와 검토 대기열

![처리 현황](docs/images/documents.png)

**검토** — 원문과 추출 값을 나란히 보고 승인·반려

![검토](docs/images/review.png)

## 구성

| 폴더 | 내용 |
| --- | --- |
| `src/registry/` | LangGraph 파이프라인, API, CLI, 챗봇 |
| `ontology/` | 클래스·속성·제약·어휘 원본 |
| `web/` | 검토 화면 (React + TypeScript) |
| `data/` | 샘플 사양서, gold, 시드 |
| `eval/` | 평가 실험 |
| `docs/` | PRD, 결정 기록, 변경 기록 |

## 빠른 시작

필요한 것: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker Desktop, Node.js 24 + pnpm

```bash
uv sync
cp .env.example .env                 # 비밀번호 4개 채우기
docker compose up -d neo4j postgres
uv run registry migrate schema --apply
uv run registry ontology sync && uv run registry seed load
```

**서버와 화면**

```bash
uv run registry auth add-user 이름 --role admin     # 처음 한 번
uv run uvicorn registry.api.app:app --host 127.0.0.1
pnpm --dir web install && pnpm --dir web dev
```

Neo4j·LLM 없이 둘러보려면 데모 백엔드로 띄웁니다.

```bash
REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1
```

**사양서 한 건 실행**

```bash
uv run registry run data/specs/<file>
uv run registry resume rv-0001 --action approve
```

## 테스트

| 하는 일 | 명령 |
| --- | --- |
| 단위 테스트 (Docker·LLM 없이) | `uv run pytest -q -m "not neo4j"` |
| gold 테스트 | `uv run pytest -q tests/gold` |
| 전체 (Docker 필요) | `uv run pytest -q` |
| 웹 | `pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web test` |

**실행 결과** (2026-11-20, Docker·LLM 없이)

```text
$ uv run pytest -q -m "not neo4j"
8763 passed, 278 deselected in 973.90s (0:16:13)

$ uv run pytest -q tests/gold
184 passed in 21.41s

$ pnpm --dir web test
Test Files  39 passed (39)
     Tests  752 passed (752)
```

## 문서

- [docs/PRD.md](docs/PRD.md): 기준 문서
- [docs/DECISIONS.md](docs/DECISIONS.md): 결정 기록
- [docs/OPERATIONS.md](docs/OPERATIONS.md): 준비·이전·평가·온톨로지 반영·Studio 등 운영 절차 전체
- [web/README.md](web/README.md): 화면 개발
- [deploy/README.md](deploy/README.md): 배포
- [CLAUDE.md](CLAUDE.md): 코딩 에이전트 규칙
