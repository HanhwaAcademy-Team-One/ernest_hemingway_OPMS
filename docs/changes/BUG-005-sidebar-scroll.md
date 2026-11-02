# BUG-005 사이드바를 내려 볼 수 없음(사이드바 자체 스크롤)

- 상태: **구현 완료(2026-11-02).** 브랜치 b3-side. 헤드리스 Chrome에서 수정 전·후를 측정했다. 실제 Chrome·Edge·Firefox 확인은 사람이 할 일(아래 '브라우저에서 확인할 항목')
- 작성: 2026-11-02, b3-side 세션(사용자 요청 11/02 "사이드 바는 내리면서 볼 수 있게 해줘(스크롤?)")
- 범위: 웹(`web/src/components/Layout.tsx`, `web/src/index.css`)만. 계약, 서버, 의존성, 디자인 토큰 변경은 없다

## 증상
메뉴 항목이 늘어(검토 대기, 등록 부품 목록과 분류 트리 '모든 분류…', 온톨로지 → 스키마 버전 등) 창이 낮으면 사이드바 아래쪽 항목과 상태 줄이 화면 밖으로 잘린다. 스크롤 막대가 없어 내릴 수 있다는 표시가 없고, 사용자는 아래 항목에 갈 수 없다고 느낀다.

## 원인
1. `web/src/index.css:13` `::-webkit-scrollbar { display: none; }`이 앱 전체(Chrome·Edge)의 스크롤 막대를 지운다. 사이드바도 막대가 0px이라 넘치는 내용이 있다는 표시도, 끌 막대도 없다.
2. `web/src/components/Layout.tsx:141`(수정 전) 사이드바 `<aside>`가 통째로 `overflow-y-auto`인 한 상자였다. 넘치면 브랜드 줄(접기 단추)·메뉴·상태 줄이 함께 밀려 올라가고, 휠이 사이드바 끝에 닿으면 본문 스크롤로 이어진다(overscroll 미지정).

측정(헤드리스 Chrome, 데모 백엔드, 1280×480, `/parts`, 수정 전): `aside.scrollHeight 534 > clientHeight 480`, 스크롤 막대 폭 0, 상태 줄 아래 끝 522px(화면 480px 밖). 휠로는 내려가지만(scrollTop 54) 화면에 그 사실을 알리는 것이 없다. 높이 640px에서 이미 꼭 맞으므로(scrollHeight 640) 메뉴가 한 줄만 늘어도 일반 노트북 창에서 잘린다.

## 수정
- `Layout.tsx`: `<aside>`는 `fixed top-0 h-full flex flex-col overflow-hidden`(화면 높이 고정, 바깥은 스크롤하지 않음). 브랜드 줄을 담은 위쪽 상자에 `flex-1 min-h-0`, 메뉴 영역(`#app-sidebar-menu`, 기존 `sb-pad`)에 `sb-scroll flex-1 min-h-0 overflow-y-auto overflow-x-hidden overscroll-contain`. 브랜드 줄과 아래 상태 줄은 `shrink-0` 그대로 스크롤 영역 밖에 남는다. 들여쓰기를 바꾸지 않게 기존 상자 구조를 유지했다(diff 3줄)
- `index.css`: 전역 막대 숨김은 그대로 두고, `.sb-scroll`에만 얇은 막대를 보인다. 표준 `scrollbar-width: thin; scrollbar-color`(Chrome·Edge 121+, Firefox는 표준 속성이 있으면 `::-webkit-scrollbar`를 무시한다) + 그 밖의 WebKit용 `.sb-scroll::-webkit-scrollbar { display: block; width: 6px }`. 색·모서리는 `theme('colors.slate-line')`, `theme('borderRadius.lg')` 토큰
- 본문(`main`, `.shell-body`)은 손대지 않았다. 본문은 계속 문서 스크롤이라 페이지 안 `sticky`(예: 업로드 화면 아래 고정 막대)는 그대로다

## 확인 방법
- `pnpm --dir web test`: `web/src/test/layout.test.tsx`(5건). jsdom에는 레이아웃이 없어 구조·클래스를 본다: aside 고정·`overflow-hidden`, 메뉴 영역의 스크롤 클래스와 조상 `flex-1 min-h-0`, 분류 트리를 펼친 뒤에도 '검토 대기'·'등록 부품 목록'·'모든 분류…'·'스키마 버전'이 스크롤 영역 안, 브랜드·상태 줄은 밖·`shrink-0`, `main`에 overflow·높이 클래스 없음, `.sb-scroll` CSS 규칙
- 헤드리스 Chrome 측정(수정 후, 1280 폭): 높이 360·480에서 메뉴 영역만 넘치고(예: 480px에서 scrollHeight 376 > clientHeight 322) 막대 폭 10px, 휠 한 번에 끝까지 내려가 마지막 항목 '스키마 버전'이 보이고, 끝에서 한 번 더 휠해도 본문이 움직이지 않으며(overscroll-contain), 본문 위 휠은 본문만 스크롤한다. 브랜드 줄은 top 0, 상태 줄은 화면 안(480px에서 432~468). 메뉴를 맨 위로 되돌린 뒤 마지막 항목에 포커스하면 메뉴가 스스로 내려가 항목이 보인다. 높이 900에서는 넘치지 않아 막대가 없다(폭 0)

## 브라우저에서 확인할 항목
1. Chrome·Edge·Firefox에서 창 높이를 400~500px로 줄이고 `/parts`(분류 트리 펼침)에서 사이드바 메뉴에 얇은 막대가 보이고, 휠·끌기로 '스키마 버전'까지 내려가는지
2. 메뉴 끝까지 내린 뒤 계속 휠해도 본문이 따라 내려가지 않는지, 본문을 내려도 사이드바는 그대로인지
3. Tab으로 메뉴를 차례로 이동할 때 아래 항목이 자동으로 보이는지
4. 사이드바 접기(Ctrl/⌘+B) 상태와 모바일 드로어(폭 767px 이하)에서도 같은지. 접힌 레일(64px)에서 막대가 생기면 아이콘이 몇 px 왼쪽으로 치우치는 것은 받아들인다(낮은 창에서만)
5. 업로드 화면 아래 고정 막대 등 본문 안 `sticky`가 그대로인지
