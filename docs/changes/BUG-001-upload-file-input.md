# BUG-001 업로드 화면 '파일 선택' 버튼으로 파일이 추가되지 않음

- 상태: **구현 완료(2026-10-31).** 슈퍼바이저 검토를 통과해 구현했다. 회귀 테스트는 수정 전 실패·수정 후 통과를 확인했다. 브라우저(Chrome·Edge) 재현 확인은 아직 하지 않았다(사람이 확인할 일)
- 작성: 2026-10-31, opms 세션
- 범위: 웹(`web/src/pages/UploadPage.tsx`)만. 계약, 서버, 의존성 변경은 없다. CR-001과 겹치는 파일이 없어 병렬로 구현할 수 있다

## 증상
업로드 화면(S-01)에서 '파일 선택' 버튼을 눌러 파일을 고르면 목록에 아무것도 추가되지 않는다. 같은 파일을 끌어다 놓으면 추가된다(사용자 보고).

## 재현
1. `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1`, `pnpm --dir web dev`
2. Chrome 또는 Edge에서 `/upload`를 연다
3. '파일 선택'을 누르고 `data/specs/`의 md 파일 하나(또는 여러 개)를 고른다
4. 기대: 파일 목록에 행이 생긴다. 실제: 행이 생기지 않는다
5. 비교: 같은 파일을 끌어다 놓으면 행이 생긴다

이 세션은 브라우저를 띄워 재현하지 않았다. 아래 원인은 코드를 읽고 판단한 것이다. 구현을 맡은 쪽이 먼저 3·4를 실제 브라우저에서 확인한다.

## 원인
`UploadPage.tsx`:

```tsx
const add = (list: ArrayLike<File> | null) => {                                   // 56행
  if (!list) return;
  setFiles((prev) => [...prev, ...Array.from(list).map((f) => checkFile(f))]);    // 58행
};
...
<input ... onChange={(e) => { add(e.target.files); e.target.value = ''; }} />     // 136행
```

1. `add`는 `FileList`를 `setFiles`의 **업데이트 함수 안에서** 읽는다(`Array.from(list)`). React 18은 이벤트 핸들러 안의 상태 갱신을 모아 두었다가, 핸들러가 끝난 뒤 다음 렌더에서 업데이트 함수를 실행한다.
2. 핸들러는 `add`를 부른 바로 다음에 `e.target.value = ''`로 input을 비운다(같은 파일을 다시 고를 수 있게 하려는 의도).
3. `input.files`가 돌려주는 `FileList`는 그 input에 묶인 객체라서, `value = ''`가 '선택한 파일 목록 비우기'를 하면 같은 객체가 비어 버린다(Chromium 계열). 업데이트 함수가 나중에 실행될 때는 `Array.from(list)`가 빈 배열이다.
4. 끌어다 놓기(109행 `add(e.dataTransfer.files)`)는 input을 비우지 않으므로 이 문제를 겪지 않는다. 그래서 증상이 버튼 경로에만 나타난다.

부수 문제: `checkFile`이 업데이트 함수 안에서 전역 `nextId`를 올린다. 개발 모드의 `StrictMode`는 업데이트 함수를 두 번 실행하므로 id가 건너뛴다. 동작에는 영향이 없지만, 업데이트 함수 안에 부수 효과가 있는 것이다. 아래 수정으로 함께 없어진다.

## 수정 방향
`add`가 받은 목록을 **즉시**(동기적으로) 복사하고 행으로 만든 뒤, 업데이트 함수에는 완성된 배열만 넘긴다.

```tsx
const add = (list: ArrayLike<File> | null) => {
  if (!list) return;
  const rows = Array.from(list, (f) => checkFile(f)); // input을 비우기 전에 복사한다(FileList는 input과 함께 비워진다)
  setFiles((prev) => [...prev, ...rows]);
};
```

- 136행 핸들러는 그대로 둔다(`add` → `value = ''`). 같은 파일을 다시 고를 수 있어야 하기 때문이다.
- 끌어다 놓기 경로도 같은 `add`를 쓰므로 함께 안전해진다. `DataTransfer`도 이벤트가 끝나면 접근이 막힐 수 있다.
- 바꾸지 않는 것: 확장자·크기 검사 규칙, 서버 상한, `multiple`, `accept`, 디자인 토큰.

## 테스트
새 파일 `web/src/test/upload.test.tsx`(vitest + @testing-library/react, 기존 `appStub`·`fetchStub` 사용):

1. **회귀 테스트(원인을 그대로 흉내 냄)**: jsdom이 Chromium처럼 `FileList`를 비우는지는 보장되지 않는다. 그래서 테스트가 그 동작을 직접 만든다.
   - `#file-input`의 `files`를 배열처럼 생긴 가변 객체로 정의한다.
   - `value` setter에 `''`를 넣으면 그 객체를 비우도록 정의한다.
   - `fireEvent.change`를 보낸다.
   - 기대: 파일 행이 1개 이상 보인다.
   - 수정 전 코드에서는 실패하고 수정 후에는 통과해야 한다. 구현할 때 수정 전 코드로 한 번 돌려 실패를 확인하고 그 결과를 보고에 적는다.
2. **사용자 흐름**: `userEvent.upload(input, [md, xlsx])` → 행 2개, 지원 형식 표시
3. **같은 파일 다시 고르기**: 같은 파일을 두 번 고르면 행이 2개가 된다(`value = ''`가 유지되는지)
4. **거부 표시**: `.pdf`나 5MB를 넘는 파일은 오류 행으로 보이고 '처리 시작' 대상에서 빠진다(기존 동작 유지)
5. **끌어다 놓기**: `fireEvent.drop`에 `dataTransfer.files`를 넣으면 행이 생긴다(기존 동작 유지)

## 완료 기준
- `pnpm --dir web typecheck`, `pnpm --dir web lint`, `pnpm --dir web test`, `pnpm --dir web build` 통과
- 데모 백엔드로 재현 절차 3을 Chrome·Edge에서 다시 해 보고, 행이 생기는지 확인(수정 전·후 모두 기록)

## 건드리는 파일
- `web/src/pages/UploadPage.tsx`(`add` 함수만)
- 새 `web/src/test/upload.test.tsx`
