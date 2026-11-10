# PDF 파서 비교 실험 (pdfplumber vs Docling) — 인수인계

## 이 실험의 규칙
- Claude와 Codex 둘 다 중간에 끊길 수 있다. 단계를 시작하기 전과 끝난 뒤에 이 문서의 '지금 하는 일'을 고치고 로컬에 커밋한다. push는 사용자에게 먼저 묻는다.
- 머지하지 않는 실험이다. `pyproject.toml`, `uv.lock`, 메인 폴더의 `.venv`는 건드리지 않는다. Docling은 이 worktree의 `.venv-docling`에만 설치한다.
- 이 비교가 KAN-116 PR(pdfplumber)을 막지 않는다. 결과는 "다음에 Docling으로 바꿀지" 판단하는 근거로만 쓴다. 실제로 도입하려면 의존성 승인이 따로 필요하다. CLAUDE.md에도 "뼈대 단계에서 Docling, 인증을 추가하지 않는다"는 규칙이 있다.
- LLM은 부르지 않는다. 파싱 비교만 한다. 비용이 없다.
- `data/gold/`, `ontology/`, `tests/`의 기대값은 바꾸지 않는다.

## 사용자 결정 (2026-11-10, 말 그대로)
- "네가 추천하는대로 할게." 추천 내용은 다음과 같다.
  - 별도 worktree와 브랜치에서 진행한다.
  - Docling은 이 폴더의 별도 가상 환경에만 설치한다.
  - 파싱 비교만 하고 LLM 비교는 하지 않는다.
  - KAN-116 PR과 분리한다.

## 위치
- worktree: `/Users/user/hanwha/opms-pdf-compare`
- 브랜치: `prototype/pdf-parser-compare-1110` (출발점 `KAN-116-pdf-support` 4ef61d1, 로컬만)
- 실험 코드: `prototype/pdf_compare/`

## 계획
1. 비교용 PDF 세트를 만든다. 원본은 `data/specs`, 정답은 `data/gold`의 parse `must_contain`과 plan `candidate_count`다. 같은 내용을 다음 모양으로 만든다.
   - 깨끗한 판
   - 선 없는 표
   - 2단 편집
   - 여러 쪽
   - 스캔본(이미지로 바꾼 판)
2. `DoclingParser`를 만든다. `PdfParser`와 같은 `DocLayout`(블록 `p{page}-b{n}`, `kv`, `table_row`, 표 정보)을 내도록 한다.
3. 지표를 잰다.
   - must_contain 적중 수
   - 블록 수
   - 표 수
   - 분할 후보 수 (`split.plan.plan_candidates`, 실제 `ontology/`)
   - 처리 시간 (첫 실행, 이후 실행)
   - 최대 메모리
   - 같은 파일을 두 번 돌렸을 때 결과가 같은지
   - 설치 크기
4. 결과를 `RESULTS.md`에 표와 결론으로 정리한다.

## 지금 하는 일
- 11/10: worktree를 만들고 이 문서를 썼다. 다음 단계는 `.venv-docling` 설치다.
- 주의: 디스크 여유 공간이 9.7GB(96%)뿐이다. 설치한 뒤 `du -sh .venv-docling ~/.cache/docling ~/.cache/huggingface`로 용량을 확인한다.
