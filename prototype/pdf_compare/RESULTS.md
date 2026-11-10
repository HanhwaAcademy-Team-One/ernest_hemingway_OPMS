# PDF 파서 비교 결과: pdfplumber vs Docling (2026-11-10)

## 한눈 요약

**결론: 지금 프로젝트에는 pdfplumber가 맞다. Docling은 정확도에서 이기지 못하고, 메모리를 약 17~20배 쓴다.**

- **글자가 있는 PDF**(스캔본 제외 40건)
  - 필수 문구: pdfplumber **157/212**, Docling 135/212
  - LLM 근거 문장: pdfplumber 69/72, Docling 67/72
- **메모리와 속도**
  - 최대 메모리: pdfplumber **108MB**, Docling 1.9~2.2GB
  - 문서당 시간(중앙값): pdfplumber **0.02초**, Docling 약 1초
  - Docling의 첫 실행은 모델을 올리느라 수십 초가 걸린다.
- **스캔본**
  - pdfplumber는 10건 모두 읽지 못한다.
  - Docling 한국어 OCR도 LLM 근거 문장 9/18에 그치고, `SUS316`을 `505316`처럼 그럴듯한 오답으로 읽는다. 스캔본 지원을 내세울 수준이 아니다.
- **Docling이 분명히 나은 점은 하나다.** 제목을 알아봐서, 여러 부품이 섹션으로 나뉜 문서(spec_10)를 다섯 모양 모두에서 2개로 나눈다. pdfplumber는 한 번도 나누지 못한다.
- **KAN-116에도 해당하는 발견이 둘 있다**(아래 'KAN-116에 주는 시사점').

## 무엇을 어떻게 비교했나

- **문서**: `data/specs`의 사양서 10건을 Chrome으로 인쇄해 다섯 가지 모양을 만들었다(`make_pdfs.py`). 모두 50개다. 내용이 gold와 같으므로 정답이 이미 있다.
  - `clean`: 선 있는 표, 한 단 (KAN-116 fixture와 같은 모양)
  - `noborder`: 표의 선을 모두 없앤 판
  - `twocol`: 2단 편집
  - `multipage`: 제목·표·문단마다 쪽을 넘긴 여러 쪽 문서
  - `scan`: clean을 200dpi 그림으로 바꾼 판(글자 레이어 없음)
- **같은 조건**: Docling 결과도 KAN-116 `PdfParser`와 같은 규칙(`_table_item`, `split_blocks`, `p{쪽}-b{번호}`)으로 블록을 만들었다(`docling_parser.py`). 제품과 같은 상한 검사(`ParserRegistry`)를 거친다.
- **지표**(`compare.py`)
  - 필수 문구: gold parse `must_contain` 53개가 블록에 나오는지. 공백과 앞쪽 `#`은 무시한다.
  - LLM 근거 문장: LLM gold가 인용한 `quote` 18개가 블록에 나오는지
  - 후보 수: 실제 분할 규칙 `split.plan.plan_candidates`(실제 `ontology/`)가 낸 후보 수가 gold와 같은지
  - 시간, 최대 메모리, 같은 파일을 두 번 읽었을 때 결과가 같은지
- **Docling 설정**
  - `docling`: 기본 설정. OCR은 자동이고, 실제로는 RapidOCR 중국어·영어 모델이 쓰인다.
  - `docling-ko`: RapidOCR 한국어 모델(torch 백엔드)
  - `docling-ko-h`: 한국어 모델에 더해, Docling이 알아본 제목을 분할 규칙에 넘긴다.
- **버전**: docling 2.149.0, torch 2.15.0, rapidocr 3.10.0, pdfplumber 0.11.10
- **측정 환경**: Apple M2 8코어, 메모리 8GB, macOS. LLM은 부르지 않았다.

## 결과

| 파서 | 모양 | 필수 문구 | LLM 근거 문장 | 후보 수 맞음 | 읽기 실패 |
|---|---|---|---|---|---|
| pdfplumber | clean | **45**/53 | 18/18 | 9/10 | 0 |
| pdfplumber | noborder | 24/53 | 17/18 | 8/10 | 0 |
| pdfplumber | twocol | **43**/53 | **16**/18 | 9/10 | 0 |
| pdfplumber | multipage | **45**/53 | 18/18 | 9/10 | 0 |
| pdfplumber | scan | 0/53 | 0/18 | 0/10 | **10** |
| docling | clean | 38/53 | 18/18 | 8/10 | 0 |
| docling | noborder | 25/53 | 17/18 | 8/10 | 0 |
| docling | twocol | 28/53 | 14/18 | 7/10 | 2 |
| docling | multipage | 44/53 | 18/18 | 9/10 | 0 |
| docling | scan | 12/53 | 3/18 | (8/10)* | 0 |
| docling-ko | scan | 11/53 | 9/18 | (8/10)* | 0 |
| docling-ko-h | clean | 38/53 | 18/18 | 9/10 | 0 |
| docling-ko-h | noborder | 25/53 | 17/18 | 9/10 | 0 |
| docling-ko-h | twocol | 28/53 | 14/18 | 8/10 | 2 |
| docling-ko-h | multipage | 44/53 | 18/18 | **10/10** | 0 |
| docling-ko-h | scan | 11/53 | 9/18 | (9/10)* | 0 |

\* 스캔본의 후보 수는 대부분 글자가 깨져 나뉘지 않은 결과가 우연히 정답 1개와 맞은 것이다.
`docling-ko`는 스캔본이 아닌 PDF에서 `docling`과 결과가 같아 표에서 뺐다. 전체 표는 `out/report.md`에 있다.

| 파서 | 문서당 중앙값 | 문서당 최대 | 최대 메모리 | 두 번 읽어 같음 |
|---|---|---|---|---|
| pdfplumber | **0.02초** | 0.07초 | **108MB** | 40/40 |
| docling | 1.04초 | 27.0초(첫 문서, 모델 적재) | 1,891MB | 48/48 |
| docling-ko | 1.01초 | 10.3초 | 2,201MB | 48/48 |
| docling-ko-h | 1.35초 | 13.8초 | 2,041MB | 48/48 |

메모리는 프로세스 하나가 50개를 모두 처리하는 동안의 최대 RSS(`ru_maxrss`)다.

## 모양별 해석

- **clean·multipage**: pdfplumber가 더 낫거나 같다. Docling은 spec_09에서 위쪽 메타 표(견적번호·견적일)와 아래 품목 표를 **한 표로 합친다.** 그래서 메타 줄이 품목 표의 머리글이 되고, 후보 5개가 1개로 줄어든다.
- **noborder**(선 없는 표): 둘 다 약하다(24 대 25). Docling이 선 없는 표에 강할 거라는 예상은 이 샘플에서 맞지 않았다. 둘 다 spec_09 후보 5개를 1개로 읽는다.
- **twocol**: pdfplumber가 낫다(43 대 28). Docling은 2열 표만 있는 문서 두 건(spec_02·05)의 표를 **그림으로 판단**해 블록을 0개 낸다. 표 글자 13개는 그림에 딸린 조각으로만 남는데, 이 어댑터는 그림 안 글자를 꺼내지 않는다. 꺼내더라도 `Size`와 `8mm`가 따로 떨어진 조각이라 `kv` 짝은 복원되지 않는다.
- **scan**: pdfplumber는 읽지 못한다. Docling 기본 OCR은 한국어를 깨뜨린다(예: `제품 사양서`가 `Yy`가 된다). 한국어 모델로 바꿔도 아래처럼 **그럴듯한 오답**이 나오고 띄어쓰기가 사라진다.
  - 재질 `SUS316` → `505316`, `SUS304` → `5u5304`, `SCM435` → `$CM435`
  - 표면처리 `아연도금` → `문풀러0`
  - 강도 `A4-80` → `A480`, `10.9` → `109`

  원칙 4("모르면 null, 추측으로 채우지 않는다")에 비추면, 이런 값이 LLM 추출로 넘어가는 것이 가장 위험하다.
- **제목(spec_10)**: `docling-ko-h`만 다섯 모양 모두에서 2개로 나눈다. 스캔본도 포함이다.

## KAN-116에 주는 시사점 (엔진과 상관없이 지금 PR에 해당)

1. **PDF에서 섹션으로 나뉜 여러 부품 문서가 나뉘지 않는다.** `PdfParser`가 `headings=[]`를 내기 때문이다. spec_10이 모든 모양에서 후보 1개(gold 2개)다. md에서는 `## 육각볼트`로 나뉜다. 글자 크기로 제목을 추정하는 방법이 있지만, 이 실험에서는 구현하지 않았다.
2. **머리글(`항목 | 값`)이 있는 2열 표를 `kv`로 바꾼다.** 그래서 md와 블록 모양이 달라진다. spec_08의 필수 문구가 1/9만 맞는다. LLM 근거 문장은 2/2로 모두 찾으므로 추출에는 큰 영향이 없을 수 있다.
3. **선 없는 표는 표로 읽지 못한다.** noborder spec_09에서 후보 5개가 1개가 된다. Docling도 같다.

## 배포 영향 (AWS EC2)

- pdfplumber: 메모리 약 100MB, 문서당 0.1초 미만. 인스턴스 크기에 영향이 거의 없다. 남는 위험은 페이지 수 상한이 없다는 것뿐이다(KAN-116 댓글 초안 3번).
- Docling: 서버 프로세스에 모델이 올라가 **약 2GB를 더 쓴다.** 그 밖의 부담도 있다.
  - 문서마다 CPU를 1초 이상 꽉 쓴다. t 계열 인스턴스라면 CPU 크레딧을 소모한다.
  - 리눅스에서는 CPU 전용 torch를 따로 지정하지 않으면 CUDA 라이브러리까지 설치돼 이미지가 몇 GB 커진다.
  - 서버를 다시 켤 때마다 첫 문서가 수십 초 걸린다.
  - Neo4j·PostgreSQL과 같은 인스턴스(2~4GB)에 올리면 메모리가 빠듯할 가능성이 크다.
- 맥(M2)에서 잰 값이다. EC2 x86 vCPU에서는 Docling 시간이 더 길 가능성이 크다. 리눅스에서는 메모리 수치도 다르게 나올 수 있다.

## 한계 (결과를 읽을 때 감안할 것)

- 샘플은 사양서 10건을 Chrome으로 인쇄한 **합성 PDF**다. 실제 협력사 PDF(스캔 품질, 기울어짐, 복잡한 양식)는 아니다. 프로젝트에는 실제 협력사 파일이 없다.
- 필수 문구는 md·xlsx·csv 파서 기준으로 만든 gold라서 형식에 민감하다. 두 파서가 같은 블록화 규칙을 쓰므로 비교에는 공정하지만, 절대 수치로 읽으면 안 된다.
- 어댑터에서 선택한 것들이 결과에 영향을 준다.
  - 그림 안 글자를 꺼내지 않는다.
  - 병합 셀은 첫 칸에만 글을 둔다.
  - 제목 단계는 title을 1단계, section_header를 level+1로 본다.

  Docling 설정은 기본 표 모드(ACCURATE)이고, OCR은 RapidOCR mobile 모델이다. 서버 모델이나 다른 OCR 엔진(EasyOCR, Tesseract)은 시험하지 않았다.
- LLM 추출 정확도는 재지 않았다(비용 없이 파싱 단계만 비교했다).

## 다시 돌리는 법

worktree `/Users/user/hanwha/opms-pdf-compare`의 루트에서 실행한다.

```bash
PY=prototype/pdf_compare/.venv-docling/bin/python
$PY -I prototype/pdf_compare/make_pdfs.py                # PDF 50개 (Chrome 필요)
$PY -I prototype/pdf_compare/compare.py pdfplumber
$PY -I prototype/pdf_compare/compare.py docling           # docling-ko, docling-ko-h도 같은 방식
$PY -I prototype/pdf_compare/report.py                   # 요약 표
```

`.venv-docling` 설치는 다음과 같다. 메인 폴더 `.venv`와 `pyproject.toml`은 건드리지 않는다.

```bash
uv venv --python 3.12 prototype/pdf_compare/.venv-docling
VIRTUAL_ENV=prototype/pdf_compare/.venv-docling uv pip install -e . docling
```
