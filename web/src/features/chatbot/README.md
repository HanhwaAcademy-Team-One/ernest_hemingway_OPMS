# 읽기 전용 OPMS 챗봇 시제품 (2026-11-07)

## 목적
팀원들의 기존 개발과 충돌하지 않도록 메인 화면·FastAPI·LangGraph·Neo4j·API 계약·PRD·DECISIONS를 수정하지 않는 **실험 전용** UI다. 생성형 LLM은 아직 연결하지 않았다. 새 데이터나 가짜 응답을 만들지 않는다.

## 실행
1. 해당 브랜치에서 기존 프로젝트 준비를 마친다.
2. 백엔드를 실행한다. 가볍게 확인할 때는 `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1` (Windows에서는 환경변수 설정 방식이 다름).
3. `pnpm --dir web dev` 실행.
4. 브라우저에서 **http://localhost:5173/chatbot-prototype.html** 을 연다. 기존 메인 OPMS는 `http://localhost:5173/` 에 그대로 있다.

API가 동작하지 않으면 오른쪽 상단 상태에 'API 서버 연결 필요'가 표시된다. 웹 서버만 띄운 상태에서는 조회 결과를 확인할 수 없다.

## 구현 범위
- 읽기 전용 `GET /api/v1/classes` → 계층 설명/클래스 인식
- `GET /api/v1/classes/{class_code}/search-properties` → 해당 클래스 검색 가능 속성/개념 선택지
- `POST /api/v1/parts/search` → 속성 조건 검색 (서버가 해석·정규화·판정)
- `GET /api/v1/parts` → 클래스별 등록 부품 목록
- `GET /api/v1/parts/{part_no}` → 품번 상세
- 웹사이트 안내는 화면 주소만 출력, 페이지 이동·등록·승인 자동 실행 없음

### 시험할 질문
- `육각볼트 찾아줘`
- `육각볼트 나사 규격 M8 길이 30 재질 SUS304 찾아줘`
- `육각플랜지볼트 클래스 계층 알려줘`
- `검토 대기는 어디서 확인해?`

## 알려진 한계
- LLM 챗봇이 아니라 **정해진 표현을 인식하는 대화형 조회 UI**다. 자연어 이해 범위는 좁고, 속성명을 명시한 질문에 적합하다.
- 데이터 개수·검색 결과는 사용 중인 백엔드의 실제 등록 상태에 따라 달라진다. 새로운 호환 관계·가격·기후·전쟁 데이터는 지원하지 않는다.
- 개발용 단독 HTML 진입점이다. 기본 `vite build`의 메인 앱 번들에 통합되지 않는다. 기존 `Layout.tsx`나 `App.tsx`를 변경하지 않기 위한 의도적인 제약이다.
- 향후 LLM 연결은 현재 `CLAUDE.md` 원칙 3과 충돌할 수 있으므로 팀과 먼저 범위를 합의해야 한다.

## 확인과 되돌리기
- 순수 함수 테스트: `pnpm --dir web test`
- 기본 웹 검사: `pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web build`
- 구현 파일: `web/chatbot-prototype.html`, `web/src/features/chatbot/`만 새로 추가했다. 이 브랜치를 머지하지 않으면 기존 프로젝트에 영향이 없다.
- 프로젝트 정식 기능으로 채택할 때 Jira 번호·요구 범위·문서(필요시 `DECISIONS.md`)를 확정한다. 현재 브랜치는 정식 PR이 아니다.
