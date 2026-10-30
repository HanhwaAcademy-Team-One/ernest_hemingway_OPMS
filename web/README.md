# web · 부품 등록 화면 (K-PLM)

팀 목업(KAN-61, 화면 S-01~S-04)을 옮겨 TypeScript(strict) + pnpm으로 바꾸고, 화면과 데이터를 PRD 9절·9.2절 계약(볼트 부품 도메인)에 맞췄다.
화면 구성과 디자인은 목업(`docs/DESIGN.md`, `tailwind.config.ts`)을 따르고, 데이터 모양과 판단 규칙은 계약을 따른다.

## 실행

필요한 것: Node.js 24(`.nvmrc`), pnpm 10(`packageManager`로 고정, `npm i -g pnpm@10.34.7` 또는 corepack).

```bash
pnpm install
pnpm dev            # http://localhost:5173, 브라우저 안 가짜 API
pnpm typecheck && pnpm lint && pnpm test && pnpm build
```

| 스크립트 | 하는 일 |
| --- | --- |
| `gen:types` | `../contracts/registry_api.schema.json` → `src/contract.gen.ts`(생성물, 직접 고치지 않음). 계약이 바뀌면 `uv run registry contracts export` 다음에 돌린다 |
| `test` | 계약 예시·가짜 API 응답의 스키마 검사, 검토 화면 동작, 운영 번들에 가짜 API가 없는지 |
| `build:preview` | 가짜 API를 넣은 단일 HTML `preview/react-mockup.html` |

## 가짜 API와 실제 API

- 가짜 API(`src/api/mockServer.ts`)는 개발 서버·테스트에서만 켜진다. 운영 빌드에서는 `__MOCK_ENABLED__=false`라 동적 import까지 빠진다.
- 예시 데이터는 계약 예시(`../contracts/examples`)를 그대로 읽는다. 파일 이름에 `spec_05`·`spec_06`·`spec_07`이 들어가면 전용 예시, 그 밖에는 spec_03 예시. `link-fail`이 들어가면 연결 승인이 한 번 되돌아오고, `fail`이 들어가면 추출 단계에서 한 번 실패한다.
- 실제 FastAPI에 붙이려면 `VITE_USE_MOCK=false pnpm dev`. 개발 서버가 `/api`를 `127.0.0.1:8000`으로 넘긴다. Step 10에서 가짜 API를 지우고 데모 백엔드(`REGISTRY_BACKEND=gold`)로 옮긴다.

## 화면

| 경로 | 화면 | API |
| --- | --- | --- |
| `/upload` | S-01 업로드(md·txt·xlsx, 5MB, 파일마다 협력사·협력사 품번) | A-01, A-02, A-14 |
| `/documents` | S-02 처리 현황(8단계, 상태 7개, 실패 다시 처리) | A-11, A-02 |
| `/review`, `/review/:reviewId` | S-03 검토 대기·검토(저장 → 서버에 반영 → 승인, 연결 / 신규 / 반려, 클래스 지정) | A-04~A-07, A-12, A-13, A-15, A-16 |
| `/parts`, `/parts/:partNo` | S-04 부품 목록·상세(클래스 트리 필터, 협력사 품번, 연결 문서, 표준 JSON) | A-08~A-10, A-15 |
| `/products` | 확장 기능(제품·BOM). `VITE_FEATURE_PRODUCTS=true`일 때만 | 확장 |

화면은 판단하지 않는다. 승인 가능 여부와 버튼은 서버의 `allowed_actions`, `approve_blockers`, `pending_edits`, `issues`만 보고, 재개 결과는 `GET /actions/{action_id}`로만 판정한다.
