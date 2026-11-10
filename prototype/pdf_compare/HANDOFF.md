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
- 11/10 완료
  - `.venv-docling`을 설치했다(docling 2.149.0, torch 2.15.0, rapidocr 3.10.0, 1.2GB, 모델 캐시 `~/.cache/huggingface` 약 0.5GB).
  - `make_pdfs.py`로 PDF 50개를 만들었다(`out/pdfs/<모양>/`, git 제외).
  - `docling_parser.py`와 `compare.py`를 썼다.
- pdfplumber 결과: `out/results-pdfplumber.json`. KAN-116에도 해당하는 발견이 둘 있다.
  - PDF 파서가 `headings`를 비워서 내므로 spec_10(부품 2종)이 어떤 모양에서도 후보 1개다(gold는 2개).
  - 머리글(`항목 | 값`)이 있는 2열 표를 `kv`로 바꾸므로 spec_08의 gold 필수 문구가 1/9만 맞는다(LLM 근거 문장은 2/2).
- 진행 중: docling, docling-ko(RapidOCR 한국어), docling-ko-h(제목 넘김)를 차례로 실행한다. 로그는 `out/run-<이름>.log`.
- 다시 돌리는 명령: `compare.py` 위쪽 설명을 본다. PDF는 `make_pdfs.py`로 다시 만든다(Chrome 필요).
