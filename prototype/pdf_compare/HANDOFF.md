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
  - `.venv-docling`을 설치했다(docling 2.149.0, torch 2.15.0, rapidocr 3.10.0, 1.2GB). `~/.cache/huggingface`(0.5GB)는 10/19부터 있던 것이고 다른 모델(sentence-transformers)도 들어 있어 지우지 않는다.
  - `make_pdfs.py`로 PDF 50개를 만들었다(`out/pdfs/<모양>/`, git 제외).
  - `docling_parser.py`와 `compare.py`를 썼다.
- pdfplumber 결과: `out/results-pdfplumber.json`. KAN-116에도 해당하는 발견이 둘 있다.
  - PDF 파서가 `headings`를 비워서 내므로 spec_10(부품 2종)이 어떤 모양에서도 후보 1개다(gold는 2개).
  - 머리글(`항목 | 값`)이 있는 2열 표를 `kv`로 바꾸므로 spec_08의 gold 필수 문구가 1/9만 맞는다(LLM 근거 문장은 2/2).
- docling(기본) 완료: 최대 메모리 1,891MB(pdfplumber 108MB), 문서당 중앙값 1.04초(pdfplumber 0.02초).
  - 기본 OCR은 중국어·영어 모델이라 한국어 스캔본이 깨진다.
  - spec_09에서 메타 표와 품목 표를 한 표로 합친다.
  - twocol의 spec_02·05(2열 표만 있는 문서)는 블록 0개다. 어댑터 문제인지 아직 확인하지 않았다.
- 첫 docling-ko 실행은 내 설정 실수였다. `RapidOcrOptions` 기본 백엔드가 onnxruntime인데 설치돼 있지 않아 OCR 단계가 실패했고, 그 결과는 버렸다. `backend="torch"`로 고쳤다(torch 백엔드는 korean PP-OCRv4를 지원한다).
- 한국어 OCR 표본(scan spec_01): SUS316→505316, 아연도금→문풀러0, A4-80→A480처럼 그럴듯한 오답이 나오고 띄어쓰기가 사라진다.
- 11/10 완료: 네 설정을 모두 실행했고(`out/results-*.json`, `out/report.md`), 결론을 `RESULTS.md`에 정리했다.
  - 결론: pdfplumber가 맞다. Docling은 정확도에서 이기지 못하고 메모리를 1.9~2.2GB 쓴다.
  - Docling이 나은 점은 하나다. 제목을 넘기면 spec_10을 다섯 모양 모두에서 2개로 나눈다.
  - twocol 실패 2건은 Docling이 2열 표를 그림으로 판단한 것이다(어댑터 버그가 아니다).
- 다음 할 일(사용자 결정 대기)
  - KAN-116 댓글 초안에 '섹션 문서 분할 안 됨'과 '2열 머리글 표'를 더할지
  - 11/10 사용자 승인으로 이 브랜치를 origin에 push했다(PR 없음).
  - 11/10 사용자 승인으로 `.venv-docling`(1.2GB)을 지웠다. 다시 만드는 법은 RESULTS.md의 마지막 절에 있다.
- 사용자 우려(11/10): AWS EC2에 배포하는데 Docling 때문에 인스턴스를 키워야 할 수 있는지. 아직 받지 못한 정보는 인스턴스 타입과, Neo4j·PostgreSQL을 같은 인스턴스에 올리는지다.
- 다시 돌리는 명령: `compare.py` 위쪽 설명을 본다. PDF는 `make_pdfs.py`로 다시 만든다(Chrome 필요).
- 11/10 후속(사용자 "그렇게 하자"): pdfplumber에 글씨 크기 제목 인식을 넣었다.
  - 위치: worktree `/Users/user/hanwha/opms-pdf-headings`, 로컬 브랜치 `KAN-116-pdf-headings`, 커밋 bddbf52. 11/10 사용자 승인으로 push했다(PR 없음).
  - KAN-116 댓글 3번에서 팀이 (가)를 고르면 KAN-116-pdf-support에 합친다.
  - 결과는 RESULTS.md 5절에 있다(분할 후보 수 일치 35/40에서 38/40, twocol은 한계).
  - 재측정 결과 파일: `out/results-pdfplumber-headings.json`. 측정 스크립트는 compare.py에서 ROOT를 headings worktree로 바꾼 사본이다(세션 임시 폴더라 남지 않으므로, 다시 잴 때는 같은 방식으로 sed로 만든다).
- 11/10 사용자 지시("구색맞추기용이니 md·txt 수준을 고려해 범위를 정하라"): 세로 병합 칸 채우기만 더하고 멈췄다(KAN-116-pdf-headings 63a4248, push함). 범위 판단은 RESULTS.md 5.2절에 있다. 더 하지 않을 것: 2단 편집, OCR, 선 없는 표, 2열 표 모양 통일. 페이지 상한은 팀 결정 사항이다.
- 11/10 E2E(실제 LLM, Luna), 사용자 승인. 코드는 KAN-116-pdf-headings(63a4248)다.
  - 환경: 일회용 Neo4j 컨테이너 `opms-e2e-neo4j`(127.0.0.1:7690, --rm, 비밀번호는 세션 임시 폴더 e2e/neo4j.pw), SQLite 운영 DB와 원본 보관 폴더는 세션 임시 폴더, REGISTER_MODE=dry_run.
  - 평가용 Neo4j(7688)는 포트 7475가 챗봇 Neo4j와 겹쳐 켜지 못했다. 그때 `ernest_hemingway_opms-neo4j-eval-1`이 created 상태로 남았다.
  - 결과: spec_01(후보 1), spec_09(후보 5, 표 분할), spec_10(후보 2, 제목 분할)의 후보 8개 모두에서 클래스·속성·이슈·중복 판정이 gold와 같다.
  - rv-0001 승인(dry_run): 승인 기록 1건, 품목 수 3 그대로, new_part_event 0, 상태 in_review(PRD 규칙대로).
  - spec_01·spec_09의 블록은 KAN-116-pdf-support와 같으므로, 이 결과는 KAN-116 그대로에도 해당한다. spec_10은 보완안이 있어야 나뉜다.

