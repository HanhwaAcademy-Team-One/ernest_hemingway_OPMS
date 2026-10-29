# 제품 등록 React 목업

문서 업로드 → 처리 현황 → 검토 → 제품 목록·상세(S-01~S-04) 흐름을 React로 만든 목업이다.
디자인은 kplm-frontend 시안(K-PLM 디자인 시스템, `docs/DESIGN.md`)을 Tailwind로 옮겨 적용했다.
백엔드 없이도 돌도록 브라우저 안에 가짜 API(`src/api/mockServer.js`)를 넣었고,
요청 경로와 응답 형식은 "제품 등록 API 초안" 문서(A-01~A-11)를 그대로 따른다.

## 실행

```bash
npm install
npm run dev        # http://localhost:5173
```

필요한 것: Node.js 18 이상.

## 실제 FastAPI에 붙이기

1. `.env.example`을 `.env`로 복사하고 `VITE_USE_MOCK=false`로 바꾼다.
2. FastAPI를 `localhost:8000`에서 띄운다. 개발 서버가 `/api` 요청을 그쪽으로 넘긴다(`vite.config.js`).
3. 화면 코드는 고칠 필요가 없다. 응답 형식이 API 초안과 다르면 그 차이만 `src/api/client.js`에서 맞춘다.

## 디자인

- 디자인 토큰: `tailwind.config.js` (kplm-frontend의 `assets/js/tailwind.config.js`를 Vite 빌드용으로 옮김. 한글 대체 폰트만 추가)
- 사이드바·헤더 셸: `src/components/Layout.jsx` + `src/index.css` (kplm-frontend의 `shell.js`, `shell.css`)
  - 768px 이상: 사이드바 상단 버튼 또는 Ctrl/⌘+B로 아이콘 레일로 접기, 상태는 `localStorage('kplm.sidebar')`
  - 768px 미만: 헤더의 메뉴 버튼으로 드로어 열기
  - 메뉴 배지(처리 중, 검토 대기, 분류별 제품 수)는 API 값으로 채운다
- 폰트: Inter, JetBrains Mono, Material Symbols (Google Fonts, `index.html`)

## 구조

```
src/
  api/
    client.js       화면이 부르는 API 함수 (A-01~A-11). 가짜/실제 전환은 여기서만 한다
    mockServer.js   가짜 FastAPI: 경로 라우팅, 처리 단계 시뮬레이션, 검증, 중복 판단
    fixtures.js     예시 데이터 (HP-3000 펌프, MV-50 밸브, 등록 제품 6개)
  components/
    Layout.jsx      사이드바·헤더 셸, 메뉴 배지
    ui.jsx          아이콘, 버튼, 상태 칩, 단계 막대, 모달, 토스트, 주기 조회 훅
  index.css         Tailwind + 셸 스타일
  pages/
    UploadPage.jsx         S-01  A-01, A-02
    StatusPage.jsx         S-02  A-11(2초 주기), A-02(다시 처리)
    ReviewQueuePage.jsx    S-03  검토 대기 목록
    ReviewPage.jsx         S-03  A-04, A-05(수정 0.5초 뒤 자동 저장), A-06, A-07
    ProductsPage.jsx       S-04  A-08(목록, ?cat=PUMP 분류), A-09·A-10(오른쪽 상세)
```

## 가짜 API 동작

- 처리 단계는 1.5초마다 하나씩 넘어간다.
- 파일 이름에 `HP-3000`이 들어가면 펌프 결과(필수값 누락, 단위 오류, 중복 후보 포함), 그 밖에는 밸브 결과(단위 오류 1건)를 돌려준다.
- `GB-12_감속기.pdf`는 다시 처리해도 속성 추출 단계에서 실패한다.
- 헤더 오른쪽 "데이터 초기화"로 처음 상태로 돌아간다. 새로고침해도 초기화된다.

## 미리보기 파일

`npm run build:preview` 는 주소창 없이 도는 단일 HTML(`preview/react-mockup.html`)을 만든다.
