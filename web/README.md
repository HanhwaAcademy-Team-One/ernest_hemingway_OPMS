# web · 부품 등록 화면 (K-PLM)

팀 목업(KAN-61, 화면 S-01~S-04)을 옮겨 TypeScript(strict) + pnpm으로 바꾸고, 화면과 데이터를 PRD 9절·9.2절 계약(볼트 부품 도메인)에 맞췄다.
화면 구성과 디자인은 목업(`docs/DESIGN.md`, `tailwind.config.ts`)을 따르고, 데이터 모양과 판단 규칙은 계약을 따른다.

## 실행

필요한 것: Node.js 24(`.nvmrc`), pnpm 10(`packageManager`로 고정, `npm i -g pnpm@10.34.7` 또는 corepack).

```bash
pnpm install
pnpm dev            # http://localhost:5173. /api는 FastAPI(기본 127.0.0.1:8000)로 넘긴다
pnpm typecheck && pnpm lint && pnpm test && pnpm build
```

| 스크립트 | 하는 일 |
| --- | --- |
| `gen:types` | `../contracts/registry_api.schema.json` → `src/contract.gen.ts`(생성물, 직접 고치지 않음). 계약이 바뀌면 `uv run registry contracts export` 다음에 돌린다 |
| `test` | 계약 예시의 스키마 검사, 검토 화면 동작(계약 예시를 응답으로 주는 fetch 대역 `src/test/fetchStub.ts`), 제품 화면 플래그, 운영 번들에 가짜 API·예시 데이터·제품 목업이 없는지 |

## 백엔드(데모 백엔드와 실제 API)

가짜 API(mockServer)는 Step 10에서 지웠다. 화면은 FastAPI만 부른다. 개발 서버가 `/api`를 `127.0.0.1:8000`으로 넘긴다(다른 포트면 `REGISTRY_API_URL=http://127.0.0.1:<포트> pnpm dev`).

- 데모 백엔드(Neo4j·LLM 없이 실제 규칙): `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1`. `data/specs`의 사양서를 그대로 올리면 그 파일의 SHA-256으로 gold LLM 출력(`data/gold/*.llm.json`)을 고른다. 다른 파일은 failed가 된다. 운영 DB·업로드는 임시 폴더라 서버를 끄면 사라진다.
- 실제 API(운영 Neo4j·LLM·운영 DB): `uv run uvicorn registry.api.app:app --host 127.0.0.1`. 먼저 `docker compose up -d neo4j`, `registry ontology sync`, `registry seed load`.
- `preview/react-mockup.html`: 마지막 목업 미리보기(가짜 API로 만든 단일 HTML). 더 갱신하지 않는다. 만드는 스크립트(`build:preview`)는 가짜 API와 함께 지웠다.
- 확장 기능(제품·BOM)은 서버 API가 아직 없다. `VITE_FEATURE_PRODUCTS=true pnpm dev`면 제품 화면이 팀 목업 데이터(`src/api/productMock.ts`)를 동적 import로 쓴다. 플래그가 false인 운영 빌드에는 들어가지 않는다(PRD 2절, D8).

## 화면

| 경로 | 화면 | API |
| --- | --- | --- |
| `/upload` | S-01 업로드(md·txt·xlsx, 5MB, 파일마다 협력사·협력사 품번. zip·폴더 묶음 업로드(CR-006), 파일별 실패 안내(CR-008)) | A-01, A-02, A-14, A-26 |
| `/documents` | S-02 처리 현황(8단계, 상태 7개, uploaded '처리 시작'·실패 다시 처리, 원본 내려받기, 묶음 창) | A-11, A-02, A-24, A-27, A-28 |
| `/review` | S-03 검토 대기(탭·묶음·클래스·협력사 필터·정렬·쪽 이동, 검토 사유·재확인 배지, CR-004) | A-21, A-14, A-15 |
| `/review/:reviewId` | S-03 검토(저장 → 서버에 반영 → 승인, 연결 / 신규 / 반려, 클래스 지정, 중복 다시 확인·결정 이력(CR-004), 온톨로지 제안(CR-003)과 관계 그래프 링크·마지막 웹 판단(CR-010), 원문 보기·원본 내려받기(CR-006). 모든 요청의 검토자 이름은 머리의 공용 이름 칸 값(CR-010, 본인 확인 안 됨)) | A-04~A-07, A-12, A-13, A-15, A-16, A-17·A-18, A-19, A-20, A-24, A-25 |
| `/parts`, `/parts/:partNo` | S-04 부품 목록·상세(분류 빠른 버튼·트리 패널 필터, 속성으로 찾기(CR-005), 협력사 품번, 연결 문서·원본 내려받기, 표준 JSON) | A-08~A-10, A-15, A-22·A-23, A-24 |
| `/ontology/versions`, `/ontology/versions/:version`, `/ontology/versions/:base/diff/:target` | 온톨로지 스키마 버전 목록·상세(스키마 열람)·두 버전 비교(읽기 전용, CR-007) | A-29~A-32 |
| `/ontology/proposals`, `/ontology/proposals/:proposalId` | 온톨로지 제안 목록(상태 칩, '전체'는 서버 기본 상태)·관계 그래프(힘 기반 SVG, 키보드, 표 보기. 검토 화면 제안 카드에도 표시)·변경 목록·검사 결과·웹 등록 판단(등록 승인·반려, 판단 이력. 반영은 관리자 CLI, CR-010) | A-33~A-35 |
| `/products` | 확장 기능(제품·BOM). `VITE_FEATURE_PRODUCTS=true`일 때만, 데이터는 `productMock.ts` | 확장(서버 없음) |

화면은 판단하지 않는다. 승인 가능 여부와 버튼은 서버의 `allowed_actions`, `approve_blockers`, `pending_edits`, `issues`만 보고, 재개 결과는 `GET /actions/{action_id}`로만 판정한다.
