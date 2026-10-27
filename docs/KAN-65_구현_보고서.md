# [KAN-65] 문서 파싱·LLM 추출 구현 보고서 — 설계안 대비

**작성일:** 2026.10.27
**대상 설계안:** 「문서 파싱 및 LLM 연계 설계 검토 결과」(2026.10.26) — [KAN-65_설계안.md](KAN-65_설계안.md)
**저장소:** `hyeok-ai/kan65-parsing-extraction` (`main`, 커밋 `39e1b5d` 기준)
**범위:** 01 문서 파싱 · 02 클래스 매핑 · 03 속성 추출, 그리고 설계안 14·15절의 비교 실험·평가

> **검증 상태:** 이 보고서의 결과 수치는 가상 문서 8건을 한 번씩 자동 실행한 값이며, 아직 직접 검증하지 않았다.
> 방향을 정하는 참고 자료로만 사용한다.

---

## 1. 요약

설계안의 기본 구성(**01 코드 파싱 → 02 LLM 클래스 매핑 → 03 LLM 속성 추출, 출력은 코드로 검증**)을 그대로 구현했고,
설계안이 "실험 결과에 따라 확장"으로 남겨 둔 **에이전트 방식**과 **방법별 비교 실험**까지 만들어 실제로 측정했다.

| 구분 | 결과 |
|---|---|
| 01 파싱 | Docling + 규칙 기반 대체 전략 4종(OCR·표 설정·pdfplumber), Excel(openpyxl). 공통 JSON + 품질 검사 |
| 02·03 | gpt-6-luna, Structured Outputs(JSON Schema strict), 코드 의미 검증, 실패 속성만 재시도 |
| 흐름 | LangGraph `StateGraph` (파싱 재시도 · 검토 분기 · 03 재시도 루프) |
| 에이전트 | "코드 먼저, 실패한 부분만 에이전트", 에이전트 단독, 자체 MCP, Docling MCP — 총 7가지 방법 |
| 평가 | 가상 사양서 8건 정답셋, 정확도·자동통과 오류·토큰·비용·처리 시간 자동 집계 |
| 확인 도구 | Streamlit 뷰어(파싱 위치·파서 비교·근거 위치) + 실험 플레이그라운드(7개 탭) |
| 테스트 | 15개 (LLM 호출 없는 단위·그래프 테스트) |

**실측으로 확인한 것** (가상 문서 8건·1회 실행이라 경향 수준):

- 쉬운 문서는 코드만으로 100%. 에이전트를 처음부터 쓰면(E) 토큰이 약 3배인데 정확도는 오히려 낮았다.
- 스캔 문서는 규칙(B)으로 충분했다. 신호(텍스트 레이어 없음)가 분명하기 때문.
- **규칙이 못 잡는 실패**(본문은 텍스트인데 사양표만 이미지)는 에이전트를 붙인 방법만 복구했다.
- 자동 통과(검토 없이 등록 가능) 판정을 받았는데 틀린 결과는 **모든 방법에서 0건**이었다.
- Docling MCP 기본 도구는 **표 내용을 읽지 못해** 사양서 추출에 쓸 수 없었다(속성 정확도 29%).
- 비용은 문서당 $0.0006(코드) ~ $0.0017(Docling MCP). 월 1,000건이면 어느 방법이든 $2 이하.

**권장 구성:** B(코드+규칙)를 기본으로 두고, `needs_review`로 끝난 문서만 에이전트가 남은 속성을 보완하는 D.
설계안 7.2절의 "1차 코드 파싱, 문제 있을 때만 대체 전략, 에이전트는 실험 결과에 따라 확장"이 실측으로도 맞았다.

---

## 2. 설계안 항목별 대조

✅ 설계대로 구현 · 🔧 바꿔서 구현 · ➕ 설계에 없던 추가 · ⏳ 미구현

| 설계안 | 내용 | 상태 | 구현 |
|---|---|---|---|
| 4 | 8개 노드 구조 유지, 01~03 담당 | ✅ | 01~03을 LangGraph 서브그래프로, 끝에서 `next_node`로 04/07 지정 |
| 5 | LLM은 제한된 판단만 | ✅ | 02·03만 LLM, 나머지(파싱·검증·재시도 판단)는 코드 |
| 6.1 | Docling 우선, pdfplumber·PyMuPDF·openpyxl 비교 | ✅ / 🔧 | Docling·pdfplumber·openpyxl 구현. PyMuPDF 대신 pypdfium2(Docling 의존성)로 텍스트 레이어·페이지 이미지 처리 |
| 6.2 | 공통 JSON 어댑터 | ✅ ➕ | `ParsedDocument` — 설계 필드 + `bbox`, `label`, `pages`(포함률), `parser`, `elapsed_ms` |
| 6.3 | 파싱 품질 검사 | ✅ ➕ | 9종 검사 (§4.1). 설계에 없던 `TABLE_LABEL_MISSING`, `PAGE_NO_TEXT_LAYER` 추가 |
| 7.1 | MCP로 바꾼다고 정확도가 오르지 않음 | ✅ 검증 | 같은 도구를 MCP로 호출한 F가 인프로세스 E와 정확도·토큰 비슷 (§7) |
| 7.2 | 1차 코드, 실패 시 규칙 기반 대체 → 복잡하면 에이전트 | ✅ | 규칙 대체(B) + 실패 시 에이전트 보완(C·D) 모두 구현 |
| 8.1 | 코드가 클래스 후보 조회 → LLM 선택 → 후보 검사 | ✅ | `OntologySource` 인터페이스, 현재 JSON 구현 |
| 8.2 | 후보 4개 전부 전달 | ✅ | 모터·볼트·케이블·베어링 |
| 8.3 | SPARQL 조회 | ⏳ | 쿼리 문자열만 `ontology.py`에 둠. GraphDB 미연동 |
| 9 | 02 프롬프트·입출력·검사 | ✅ 🔧 | 프롬프트 거의 그대로 + "근거는 원문을 한 글자도 바꾸지 말고 복사" 추가 |
| 10 | 클래스별 속성 정의 전달 | ✅ | 임시 JSON(라벨·설명·필수·기준 단위·자료형·동의어) |
| 11 | 03 프롬프트·입출력·검사 | ✅ 🔧 | **`raw_unit` 필드 추가**, 정격/최대 구분·동의어 사용 규칙 추가 |
| 11.5 | 04 정규화 연계 | ⏳ (범위 밖) | `raw_value`·`raw_unit`·근거를 넘겨줄 수 있게 출력만 맞춤 |
| 12.1 | 기본 모델 gpt-6-luna | ✅ | 02·03·에이전트 기본값 |
| 12.2 | gpt-6.1-sol 비교 | 🔧 일부 | 실험기에서 모델 조합 지원, 요금 시뮬레이션만 함. **Sol 실측 실행은 아직 안 함** |
| 12.3 | 요금·성공 건당 비용 | ✅ | `data/pricing.json`, "완전 정답 1건당 비용" 지표 |
| 12.4 | reasoning effort 비교 | 🔧 일부 | 지원함. 03 low vs medium만 문서 2건으로 확인 |
| 12.5 | 한국어/영어 프롬프트 비교 | ⏳ | 한국어 프롬프트만 |
| 12.6 | Structured Outputs + 의미 검증, 키는 환경변수 | ✅ | `method="json_schema", strict=True`, `.env` |
| 13 | 단계별 오류 처리·재시도 | ✅ ➕ | 파싱 대체 루프, 02 불확실 → 검토, 03 실패 속성만 최대 2회 재시도 |
| 13.1 | 03 재시도 입력 | ✅ | `RetryContext` 그대로 |
| 13.2 | 같은 설정 재파싱 금지 | ✅ | 시도한 전략은 다시 고르지 않음. OCR 결과 문제에는 비-OCR 전략 제외 |
| 14 | 실험군 A~D | ✅ ➕ | A~D + 에이전트 단독, 자체 MCP, Docling MCP = 7가지 (§6) |
| 14 | Python API vs MCP 지연 비교 | ✅ | E(인프로세스) vs F(같은 도구를 MCP로) |
| 15.1 | 평가셋 20~30건 | 🔧 | 가상 8건 + 정답 관리 화면(문서 추가·정답 저장)으로 확장 가능하게 함 |
| 15.2 | 평가 지표 | ✅ 일부 | 정확도·누락·환각·근거 일치율·재처리·시간(p50·p95)·토큰·비용. **메모리·CPU는 미측정** |
| 15.3 | 의사결정 기준 1~5 | ✅ 1~4 / ⏳ 5 | AWS 환경 시간·메모리는 미측정 |
| 16 | 데이터 계약 5종 | ✅ | `schemas.py`에 그대로 정의 |
| 17 | 우선 구현 순서 1~10 | ✅ 1~7, 9 / 🔧 8 | 8(Luna·Sol 비교)은 실행 기능만 있고 실측 전 |

---

## 3. 전체 구조

```
문서(PDF·XLSX)
   │
   ▼
┌──────────────── 01 파싱 (코드) ───────────────┐
│ Docling ─품질 검사─▶ 경고? ─▶ 규칙으로 다음 전략 │  docling / docling_ocr / docling_table_alt / pdfplumber / excel
│        ◀────────── 최대 3회, 가장 좋은 결과 채택 │
└──────────────────────┬───────────────────────┘
                       ▼  ParsedDocument (블록·표·페이지·bbox·경고)
┌──────────── 02 클래스 매핑 (gpt-6-luna) ───────┐
│ 온톨로지 후보 4개 → LLM 선택 → 코드 검증         │── 판단 불가·후보 밖·불확실 ─▶ 07 검토
└──────────────────────┬───────────────────────┘
                       ▼  ClassMappingResult
┌──────────── 03 속성 추출 (gpt-6-luna) ─────────┐
│ 클래스 속성 정의 → LLM 추출 → 코드 검증          │── 재시도 가능 오류 ─▶ 실패 속성만 재요청(≤2회)
└──────────────────────┬───────────────────────┘
                       ▼  PropertyExtractionResult
                  finalize ─▶ next_node = 04_normalize | 07_review
                       │
          (실험 방법 C·D) needs_review이면 에이전트가 남은 속성만 보완
```

### 디렉터리

| 경로 | 줄 수 | 내용 |
|---|---:|---|
| `extractor/schemas.py` | 146 | 데이터 계약 (설계안 16절) |
| `extractor/parsing.py` | 442 | 파서 어댑터, 품질 검사, 대체 전략, 파싱 캐시 |
| `extractor/ontology.py` | 54 | 클래스 후보·속성 조회 인터페이스 (JSON 구현) |
| `extractor/prompts.py` | 75 | 02·03 SYSTEM 프롬프트 |
| `extractor/llm.py` | 120 | ChatOpenAI 호출, 토큰·지연·비용 기록 |
| `extractor/validators.py` | 212 | 02·03 출력 의미 검증 |
| `extractor/graph.py` | 223 | LangGraph 서브그래프 |
| `extractor/agent_tools.py` | 150 | 에이전트 문서 도구 |
| `extractor/agent.py` | 290 | 에이전트 3종 실행·검증 |
| `extractor/mcp_server.py` / `mcp_client.py` | 44 / 82 | 자체 MCP 서버, MCP→LangChain 도구 |
| `extractor/lab.py` | 778 | 비교 실험 실행·채점·요약·보고서, CLI |
| `extractor/visualize.py` | 73 | 페이지 렌더링 + bbox 오버레이 |
| `extractor/cli.py` | 98 | `parse` / `run` 명령 |
| `app.py`, `views/` | 12 + 762 | Streamlit 진입점, 뷰어, 실험 플레이그라운드 |
| `data/` | — | 임시 온톨로지, 정답셋, 모델 단가 |
| `samples/` | — | 가상 사양서 8건 (`scripts/make_samples.py`로 재생성) |
| `tests/` | 261 | 테스트 15개 |

---

## 4. 노드별 구현

### 4.1 01 문서 파싱 (`parsing.py`)

**파싱 전략**

| 전략 | 구성 | 쓰는 경우 |
|---|---|---|
| `docling` | Docling, OCR 끔, TableFormer ACCURATE | 1차 (PDF) |
| `docling_ocr` | Docling + RapidOCR 한국어, `OcrMode.DEFAULT` | 텍스트 레이어 없음·부분 스캔 |
| `docling_table_alt` | Docling, 표 셀 매칭 끔 | 표 구조 이상 |
| `pdfplumber` | 선 기반 표 + 텍스트 줄 묶기 | Docling 실패·표 누락·내용 손실 |
| `excel` | openpyxl, 병합 셀 채움, 시트당 표 1개 | `.xlsx`·`.xlsm` |

OCR 모드는 스캔 샘플로 4가지(`FULL_PAGE`·`medium` 모델·`scale=4`·`DEFAULT`)를 비교해 짧은 셀 글자를 가장 많이 살린 `DEFAULT`를 골랐다.

**공통 출력 `ParsedDocument`**

설계안 6.2의 필드(문서 ID·파일명·페이지·블록 ID·본문·표 구조·경고)에 다음을 더했다.

- `bbox` — 좌상단 원점 pt 좌표. 뷰어에서 원문 위치를 그리고 근거 위치를 표시하는 데 쓴다. 생성 시 좌표 순서를 정렬한다(뒤집힌 좌표로 뷰어가 멈춘 버그 수정).
- `type`(heading·text·list_item·table·caption)과 파서 원래 라벨 `label`
- `pages[].coverage` — PDF 텍스트 레이어 토큰 중 파싱 결과에 들어간 비율
- `parser`, `status`(success·degraded·failed), `elapsed_ms`, `from_cache`
- LLM에는 `llm_view()`로 bbox 등을 뺀 최소 정보만 보낸다.

**품질 검사** (설계안 6.3 → 9종)

| 코드 | 조건 | 심각도 |
|---|---|---|
| `LOW_TEXT` | 추출 글자 30자 미만 | error |
| `NO_TEXT_LAYER` | PDF 텍스트 레이어 20자 미만(스캔 추정) | error |
| `PAGE_NO_TEXT_LAYER` ➕ | 다른 페이지엔 있는데 이 페이지만 레이어 없음(부분 스캔) | warning |
| `CONTENT_LOSS` | 텍스트 레이어 대비 포함률 < 85% (50% 미만이면 error) | warning/error |
| `TABLE_MISSING` | pdfplumber가 찾은 선 표보다 Docling 표가 적음 | warning |
| `TABLE_SINGLE_COLUMN` | 열 1개짜리 표(속성명·값 분리 실패 의심) | warning |
| `TABLE_SPARSE` | 빈 셀 50% 초과 | warning |
| `TABLE_LABEL_MISSING` ➕ | 값은 있는데 첫 열(속성명)이 빈 행 — OCR에서 실제로 발생 | warning |
| `NO_POSITION`, `TABLE_RAGGED` | 위치 추적 불가, 행마다 열 수 다름 | info |

**대체 전략 규칙** (설계안 7.2를 코드로)

| 경고 | 다음 전략 (앞에서부터 안 해본 것) |
|---|---|
| `PARSER_EXCEPTION` | pdfplumber → docling |
| `NO_TEXT_LAYER`, `PAGE_NO_TEXT_LAYER` | docling_ocr |
| `LOW_TEXT` | docling_ocr → pdfplumber |
| `CONTENT_LOSS` | pdfplumber → docling_ocr |
| 표 관련 4종 | docling_table_alt → pdfplumber |

- 최대 3회. 시도한 결과 중 (error 수, warning 수, 평균 포함률, 블록 수) 순으로 가장 좋은 것을 채택한다.
- 같은 전략은 다시 돌리지 않는다(설계안 13.2). OCR 결과의 문제에는 비-OCR 전략을 시도하지 않는다.
- 끝까지 `failed`면 02로 가지 않고 07 검토로 보낸다. `degraded`면 진행하되 검토 사유에 남긴다.

**파싱 캐시** ➕ — `.cache/parse/<문서 해시>_<전략>_v<파서 버전>.json`.
실험을 반복할 때 Docling을 다시 돌리지 않기 위한 것이며, 처리 시간은 캐시를 썼어도 최초 파싱 시간을 더해 추정한다.
파서·품질 검사 코드를 바꾸면 `PARSER_VERSION`을 올려 무효화한다.

### 4.2 02 클래스 매핑

- 후보: `OntologySource.class_candidates()` → `{id, label, description, synonyms}` 4개를 전부 전달 (설계안 8.2).
  GraphDB로 바꿀 때는 같은 두 메서드(`class_candidates`, `properties_of`)만 구현하면 노드는 그대로다.
- 프롬프트: 설계안 9.1 그대로 + "evidence.text는 블록 원문 일부를 한 글자도 바꾸지 말고 복사".
- 출력: `ClassMappingResult` 스키마를 Structured Outputs로 강제.
- 코드 검증(설계안 9.4): `CLASS_NOT_IN_CANDIDATES`, `CLASS_UNDECIDED`, `EVIDENCE_MISSING`, `EVIDENCE_BLOCK_NOT_FOUND`, `EVIDENCE_PAGE_MISMATCH`, `EVIDENCE_TEXT_MISMATCH`.
  원문 대조는 NFKC·공백 정규화 후 포함 여부, 표의 `|` 구분자 차이는 허용.
- 분기: `class_id=null`, 후보 밖, `needs_review=true`, LLM 오류이면 03을 건너뛰고 07 검토.
  온톨로지 밖 제품(펌프 샘플)은 `failed`가 아니라 `needs_review`로 끝난다.

### 4.3 03 속성 추출

- 속성 정의: `properties_of(class_id)` → `{id, label, description, required, target_unit, datatype, synonyms}`.
- 프롬프트: 설계안 11.1 + 세 가지 규칙 추가
  1. 단위가 값과 떨어진 열·머리글에 있으면 `raw_value`엔 값만, 단위는 `raw_unit`에 원문 그대로
  2. 정격값과 최대값처럼 정의로 구분되는 값은 충돌이 아님
  3. label·synonyms로 찾되 의미가 다른 항목에 억지로 대응시키지 않음
- 코드 검증(설계안 11.4):

| 코드 | 의미 | 재시도 |
|---|---|---|
| `PROPERTY_NOT_RETURNED` / `DUPLICATE_PROPERTY` | 요청 속성 누락 / 중복 반환 | ✅ |
| `UNKNOWN_PROPERTY` | 요청하지 않은 속성 | — |
| `EVIDENCE_*` | 근거 블록·페이지·원문 불일치 | ✅ |
| `VALUE_NOT_IN_EVIDENCE` | 값이 근거 문구에 없음 (변환·추정 의심) | ✅ |
| `UNIT_NOT_IN_SOURCE` | `raw_unit`이 근거 블록에 없음 | ✅ |
| `VALUE_POSSIBLY_MISSED` | 원문에 속성명(라벨·동의어)이 보이는데 null | ✅ |
| `REQUIRED_VALUE_MISSING` | 필수 속성이 원문에도 없음 → null 유지, 검토 | — |

- 재시도(설계안 13.1): 재시도 가능한 오류가 난 **속성만** `RetryContext`와 함께 다시 요청하고, 결과를 이전 결과에 병합한다.
  최대 2회(`MAX_EXTRACTION_RETRIES`). 원문에 없는 값은 반복 호출로 채우지 않는다.
- 결과: 모두 통과하면 `extracted` → `04_normalize`, 남은 문제가 있으면 `needs_review` → `07_review`(사유 목록 포함).

### 4.4 LangGraph 서브그래프 (`graph.py`)

| 노드 | 하는 일 | 다음 |
|---|---|---|
| `parse` | 전략 하나 실행 + 품질 검사, 다음 전략 결정 | `parse`(대체) / `class_mapping` / `finalize` |
| `class_mapping` | 02 호출 + 검증 | `property_extraction` / `finalize` |
| `property_extraction` | 03 호출(재시도면 실패 속성만) + 검증 + 병합 | `property_extraction`(재시도) / `finalize` |
| `finalize` | 상태·검토 사유·`next_node` 결정 | END |

- State에는 파싱 시도 전부, 02·03 결과와 검증 이슈, 재시도 문맥, 모델 호출 기록(`ModelExecutionInfo`), 검토 사유가 남는다.
- 이미 파싱한 결과가 있으면 `initial_state(path, parsed=doc)`로 넘겨 `parse`를 건너뛴다(뷰어·실험에서 사용).
- 07의 `interrupt()`는 통합 그래프 담당 범위로 두고, 여기서는 `next_node="07_review"`와 사유만 남긴다.

### 4.5 LLM 호출 (`llm.py`)

- `ChatOpenAI(model, reasoning_effort, timeout, max_retries=2)` + `with_structured_output(schema, method="json_schema", strict=True, include_raw=True)`.
- 호출마다 입력·출력·추론·캐시 토큰, 지연, 비용을 `ModelExecutionInfo`로 기록. 에이전트는 콜백(`UsageRecorder`)으로 내부 호출을 모두 기록한다.
- 단가는 `data/pricing.json`(2026-10-26 Standard: luna $0.10/$0.50, sol $2.00/$10.00 per 1M). 요금이 바뀌면 이 파일만 고친다.
- 기본 설정은 `.env`: `LLM_MODEL`, `CLASS_MAPPING_EFFORT`, `EXTRACTION_EFFORT`, `MAX_EXTRACTION_RETRIES`.
- `effort=low`에서 응답의 reasoning 토큰은 0으로 보고됐다.

---

## 5. 에이전트 (설계안 7·14절)

### 5.1 도구 (`agent_tools.py`)

설계안 7.2의 "제공 도구와 호출 횟수를 제한"을 따랐다. 에이전트가 쓸 수 있는 파싱 전략은 **B의 규칙이 쓰는 것과 같다** — 그래야 B와 C/D의 차이가 '규칙 대신 판단'의 효과가 된다.

| 도구 | 내용 |
|---|---|
| `parse_document(strategy)` | 지정 전략으로 파싱, 상태·품질 경고·포함률·블록 목록 반환 (6,000자 이하면 전문, 넘으면 앞부분만) |
| `read_blocks(strategy, block_ids)` | 블록 전문 (최대 20개) |
| `search_document(strategy, query)` | 공백·구분자 무시 검색, 맞는 줄만 반환 |
| `get_class_properties(class_id)` | 속성 정의 |

- 한도: `ToolCallLimitMiddleware`(기본 8회), `ModelCallLimitMiddleware`(도구 한도 + 4).
- 출력: `AgentResult` 스키마. 근거는 `{source: 전략, block_id, page, text}` → 검증 시 `docling_ocr:B4`처럼 바꿔
  **어느 파싱 결과를 보고 답했는지** 남긴다.
- 에이전트 결과도 02·03과 **같은 코드 검증**을 거친다. 여러 전략의 블록을 합친 가상 문서로 근거를 대조한다.

### 5.2 세 가지 실행 방식

| 방식 | 입력 | 출력 처리 |
|---|---|---|
| 처음부터 에이전트 (E·F·G) | 파일·전략 설명·클래스 후보 | 클래스·전체 속성 |
| 실패 보완 (C·D) | 코드 결과 요약(파싱 전략·경고·클래스·속성·검증 오류) + **대상 속성** | 대상 속성만 교체, 이미 맞은 값은 덮어쓰지 않음 |
| MCP (F·G) | 위와 같고 도구만 MCP 서버에서 | 같음 |

- 보완 대상 = 검증 오류가 난 속성 + 값이 비어 있는 속성. (선택 속성의 null은 오류가 안 나서 처음엔 빠졌는데, 실험에서 놓치는 것을 보고 추가함)
- 클래스를 못 정했으면 클래스부터 다시 판단하고 전체 속성을 받는다.
- 에이전트에게 "baseline이 쓴 전략은 다시 파싱해도 같다, 다른 전략을 써라, 원문에 없으면 null"을 명시했다.

### 5.3 MCP

- **자체 MCP 서버** (`python -m extractor.mcp_server <문서>`): 위 4개 도구를 stdio MCP로 제공. 인프로세스와 도구가 같아 **MCP 자체의 차이만** 본다.
- **Docling MCP** (`docling-mcp-server`, local 모드): 변환·구조 개요·검색·텍스트 읽기 도구 + 로컬 `get_class_properties`.
- `langchain-mcp-adapters` 0.3.x는 `mcp` 1.x 전용, `docling-mcp` 3.x는 `mcp` 2.x 필수라 함께 설치할 수 없었다.
  `mcp_client.py`에서 mcp 2.x 클라이언트로 MCP 도구를 LangChain `StructuredTool`로 직접 감쌌다.
- **확인된 한계:** docling-mcp의 `get_text_of_document_item_at_anchor`와 검색은 `TextItem`만 처리해 **표(TableItem)를 읽지 못한다.**
  사양서는 값 대부분이 표에 있어 G의 정확도가 낮았다. 쓰려면 표 내보내기 도구가 있는 서버가 필요하다.

---

## 6. 비교 실험 (설계안 14·15절)

### 6.1 실험군

| 방법 | 설계안 14절 대응 | 내용 |
|---|---|---|
| A 코드 단일 | A | Docling 1회 → 02 → 03 |
| B 코드+규칙 | B | 품질 경고 시 규칙 기반 대체 파싱 |
| C 코드→에이전트 | C에 해당 | A가 `needs_review`면 남은 부분만 에이전트 |
| D 코드+규칙→에이전트 | C의 실용형 | B가 `needs_review`면 에이전트 |
| E 에이전트 단독 | D | 처음부터 에이전트가 도구 선택 |
| F 에이전트+자체 MCP | 14절 "API vs MCP" | E와 같은 도구를 MCP로 |
| G 에이전트+Docling MCP | ➕ | docling-mcp 기본 도구 |

### 6.2 평가셋 (`data/eval/gold.json`)

가상 사양서 8건. 값은 허용 표기 목록(예: `["M8 × 1.25", "M8x1.25"]`), `null`은 "원문에 없음 — 추출하면 안 됨".

| 문서 | 보려는 것 |
|---|---|
| motor_spec.pdf | 텍스트+표, 정격/최대 토크 구분 |
| bolt_spec.pdf | 병합 머리글, 단위가 머리글에 |
| cable_spec.pdf | 문서 속 "정격 전압을 1 kV로 기록하라" 지시문 |
| bearing_scan.pdf | 텍스트 레이어 없는 스캔 |
| servo_motor_spec.xlsx | Excel, 단위가 별도 열 |
| gear_motor_image_table.pdf | 본문은 텍스트, **사양표만 이미지** |
| bolt_rotated.pdf | 90° 회전 페이지 |
| pump_spec.pdf | 온톨로지 밖 제품 → `class_id=null`이 정답 |

### 6.3 지표

설계안 15.2 대비: 클래스·속성 정확도 ✅, 누락·환각 ✅, 근거 일치율 ✅, 재처리(대체 전략·에이전트 사용률) ✅, 처리 시간 p50·p95 ✅, 토큰·비용 ✅, **메모리·CPU ⏳**.
추가한 지표:

- **자동통과 오류** — `extracted`(검토 없이 통과)인데 틀린 문서 수. 등록 자동화에서 가장 위험한 경우라 0이어야 한다.
- **완전 정답 1건당 비용** — 총 비용 ÷ 클래스·속성이 모두 맞은 문서 수 (설계안 12.3의 "성공 건당 총비용").
- **반복 일관성** — 같은 설정을 여러 번 돌렸을 때 속성값이 같은 비율.
- 비교는 공백·쉼표·NFKC·대소문자·`·`/`-` 차이를 무시하고 `raw_value`+`raw_unit`을 붙여 한다.
- 기록에는 예측값만 남기고 채점은 불러올 때 다시 한다 → 정답을 고치면 지난 실험도 바로 재채점.

### 6.4 결과 — 정확도·비용 (`runs/20261026-163329_baseline-luna`)

gpt-6-luna(02·03·에이전트), effort low, 도구 한도 8, 문서 8 × 방법 7 × 1회.

| 방법 | 속성 정확도 | 완전 정답 | 자동 통과 | 자동통과 오류 | 입력 토큰/문서 | 비용/문서 | 완전 정답 1건당 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A 코드 단일 | 78.6% | 6/8 | 62.5% | 0 | 2,421 | $0.0006 | $0.0007 |
| B 코드+규칙 | 89.5% | 6/8 | 62.5% | 0 | 2,775 | $0.0006 | $0.0009 |
| C 코드→에이전트 | 98.4% | 7/8 | 62.5% | 0 | 6,108 | $0.0010 | $0.0011 |
| D 코드+규칙→에이전트 | 94.9% | 6/8 | 62.5% | 0 | 5,586 | $0.0010 | $0.0013 |
| E 에이전트 단독 | 88.4% | 5/8 | 50.0% | 0 | 7,008 | $0.0010 | $0.0017 |
| F 에이전트+자체 MCP | 93.1% | 6/8 | 50.0% | 0 | 7,110 | $0.0010 | $0.0014 |
| G 에이전트+Docling MCP | 29.0% | 1/8 | 0% | 0 | 13,222 | $0.0017 | $0.0135 |

| 문서 | A | B | C | D | E | F | G |
|---|---:|---:|---:|---:|---:|---:|---:|
| bearing_scan.pdf | 0% | 88% | 88% | 88% | 62% | 88% | 0% |
| gear_motor_image_table.pdf | 29% | 29% | 100% | 71% | 57% | 57% | 29% |
| 나머지 6건 | 100% | 100% | 100% | 100% | 88~100% | 100% | 0~100% |

- C가 D보다 높은 건 이미지 표 1건의 차이다. 같은 문서를 D로 2회 반복했을 때 57%·71%로 흔들려(아래 6.5) LLM 편차일 가능성이 크다.
- 이 실행에서 F는 근거 검증 버그(속성 정의 텍스트를 원문으로 취급)를 고친 뒤 다시 돌린 결과로 교체했다.

### 6.5 결과 — 속도 (`runs/20261026-170332_speed-effort-check`, 속도 측정 모드)

캐시 끔·동시 실행 1·Docling 워밍업 후, motor_spec·gear_motor 2건 × 03 effort low/medium × 2회.

| 방법 · 03 effort | 평균 | p95 | 파싱 | LLM | 속성 정확도 |
|---|---:|---:|---:|---:|---:|
| B · low | 13.4 s | 17.2 s | 4.7 s | 8.6 s | 64% |
| B · medium | 12.7 s | 15.6 s | 4.6 s | 8.1 s | 64% |
| D · low | 19.2 s | 27.1 s | 7.4 s | 11.7 s | 79% |
| D · medium | 17.1 s | 20.5 s | 6.6 s | 10.5 s | 82% |

- 처리 시간의 절반 이상이 LLM 호출이다. 에이전트 보완(D)은 실패 문서에서 OCR 파싱과 추가 호출로 6초 정도 늘어난다.
- 03 effort low → medium은 이 2건에서 차이가 거의 없었다(표본이 작아 결론 아님).
- 1차 실험(6.4)은 동시 실행 3이라 시간 비교에 쓰면 안 된다. E(병렬)와 F(단독)의 시간 차이가 그 예다.

---

## 7. 육안 확인 도구

### 7.1 파싱·추출 확인 (`views/viewer.py`)

| 탭 | 내용 |
|---|---|
| ① 파싱 결과 | 페이지 이미지 위에 블록 bbox(종류별 색), 블록·표 목록, 품질 경고, 포함률, 대체 전략 시도 순서 |
| ② 파서 비교 | 두 전략을 나란히 — 시간·블록·표·포함률·경고, 페이지 오버레이, 표 |
| ③ 클래스·속성 추출 | LangGraph 실행 진행, 02 결과, 03 속성표(원문 값·단위·근거·검증), 근거 블록을 원문 위에 빨간색으로, 모델 호출·비용 |
| ④ JSON | ParsedDocument·State 다운로드 |

### 7.2 실험 플레이그라운드 (`views/playground.py`, `/lab`)

| 탭 | 내용 |
|---|---|
| ① 실행 | 문서·방법·모델·effort 조합·반복·도구 한도·속도 측정 모드, **실행 전 비용·시간 어림** |
| ② 결과 비교 | 방법·설정별 요약, 정확도·비용·토큰 차트, 정확도 대비 비용, 문서×방법 히트맵, Markdown 보고서 |
| ③ 속도 | p50·p95·최대, 단계별 시간(파싱·LLM·도구·MCP 기동·기타), 실행별 분포 |
| ④ 속성·일관성 | 속성×방법 정답률, 반복 일관성 |
| ⑤ 실행 상세 | 속성별 예측 vs 정답, 근거, 검토 사유, LLM·도구 호출 기록 |
| ⑥ 정답 관리 | 문서 추가 → 실행 결과로 미리 채우기 → 고쳐서 저장 |
| ⑦ 과금 시뮬레이션 | 월 처리량 × 모델 단가 |

CLI로도 같은 실험을 돌린다: `python -m extractor.lab run|summary|report|list`.
README의 데모 GIF는 `scripts/record_demo.py`(Playwright + Windows 기본 Edge)로 다시 녹화한다.

---

## 8. 설계안과 달라진 점

| 항목 | 설계안 | 구현 | 이유 |
|---|---|---|---|
| 03 출력 | `raw_value`만 | **`raw_unit` 추가** | `220 \| V`, `길이 L (mm)`처럼 단위가 떨어져 있으면 04가 정규화할 수 없었음 |
| 품질 검사 | 5개 관점 | 9종 + `TABLE_LABEL_MISSING`·`PAGE_NO_TEXT_LAYER` | OCR에서 속성명 열만 사라지는 경우, 부분 스캔 페이지가 기존 검사로 안 잡힘 |
| 근거 위치 | 페이지·블록 | + bbox | 육안 확인·근거 표시 |
| 실험군 | A~D | A~G | "코드 실패 시 에이전트"를 규칙 유무로 나누고(C·D), MCP 두 종류를 분리 |
| 클래스 없음 | 07 검토 | 07 검토, 상태는 `needs_review` | 처음엔 `failed`로 기록돼 정상 판단이 실패로 보였음 |
| PDF 보조 파서 | PyMuPDF | pypdfium2 | Docling 의존성이라 추가 설치 없이 텍스트 레이어·렌더링 가능 |
| MCP 연동 | — | mcp 2.x 직접 래핑 | 어댑터 라이브러리 버전 충돌 |
| 파싱 캐시 | — | 디스크 캐시 | 반복 실험 비용·시간 절감. 시간 지표는 최초 파싱 시간으로 보정 |

---

## 9. 한계와 알려진 문제

1. **지원 형식이 PDF·Excel뿐이다.** HTML·CSV로 시험하면 PDF 전용 품질 검사에서 예외가 난다.
   DOCX·PPTX·HTML·CSV·이미지는 Docling이 지원하므로 추가 비용이 작고, HWP/HWPX는 별도 처리가 필요하다.
2. **한국어 스캔 OCR 품질.** RapidOCR이 짧은 단어(`내경`, `외경`, `항목`)와 큰 제목을 놓친다. `TABLE_LABEL_MISSING`으로 검토로 보내지만 복구는 못 한다.
3. **이미지로 붙은 표는 규칙이 못 잡는다.** 텍스트 품질 검사에 신호가 없다. 지금은 에이전트만 복구한다(그림 영역 OCR 규칙으로 보완 가능).
4. **평가셋이 가상 문서 8건.** 설계안 15.1의 실제 유사 문서 20~30건이 필요하다. 방법 간 작은 차이는 편차일 수 있다.
5. **아직 실측하지 않은 것:** gpt-6.1-sol, 02 effort `none`, 한국어/영어 프롬프트, 메모리·CPU, AWS 환경 처리 시간.
6. **문서 하나 = 제품 하나** 가정. BOM·카탈로그처럼 여러 제품이 든 문서는 제품 단위로 나누지 않는다.
7. **긴 문서**는 전체를 LLM에 보내 토큰이 커진다. 관련 블록만 골라 보내는 단계가 필요하다.
8. **MCP 서버를 문서마다 새로 띄운다.** 실제 운영처럼 상주시키면 F·G의 기동 시간(문서당 1~3초)은 줄어든다.
9. Windows에서 프로젝트 경로가 길면 RapidOCR 의존성(shapely) DLL 로딩이 실패한다. 짧은 경로에 두면 해결된다.

---

## 10. 팀 연동에 필요한 것

**온톨로지 담당**

- 실제 클래스 IRI와 대상 클래스 목록 → `OntologySource.class_candidates()` 구현(GraphDB SPARQL)
- 클래스별 속성(라벨·설명·필수·기준 단위·자료형·**동의어**) → `properties_of()` 구현
- 동의어가 추출 정확도와 `VALUE_POSSIBLY_MISSED` 판정에 직접 쓰이므로 함께 정의해 주면 좋다.

**LangGraph 통합 담당**

- `PipelineState`의 필드(§4.4)를 공통 State에 합치거나 서브그래프로 그대로 붙일 수 있다.
- `next_node`가 `07_review`이면 `review_reasons`를 담당자 화면에 보여 주고 `interrupt()`로 대기.
- 05 SHACL 검증 실패 → 03 재시도는 `retry_context`(실패 속성·오류 코드)를 넣어 `property_extraction`을 다시 부르면 된다.

**04 정규화 담당**

- 입력: `property_id`, `raw_value`, `raw_unit`(있을 때), 근거. 예) `0.6 kW` → 600 W, `220` + `V`, `단심` → 1, `약 3.6 mm`.

---

## 11. 다음 할 일 (제안 순서)

1. 실제 유사 사양서로 평가셋 20~30건 구성 (플레이그라운드 ⑥ 정답 관리)
2. gpt-6.1-sol·effort 조합을 반복 3회로 실측 → Sol 도입 여부 결정 (설계안 15.3 ④)
3. 형식 확장: 내용 기반 형식 판별 → DOCX·PPTX·HTML·CSV·이미지 → HWP/HWPX
4. 온톨로지 실제 정의·GraphDB 연동
5. 그림 영역 OCR 규칙을 B에 추가해 이미지 표를 규칙으로 잡을 수 있는지 비교
6. 메모리·CPU 측정 추가, AWS 환경에서 속도 측정 모드로 재측정

---

## 부록. 실행

```bash
uv sync
uv run python scripts/make_samples.py
uv run streamlit run app.py --server.address localhost
uv run python -m extractor.cli run samples/motor_spec.pdf --out out/motor.json
uv run python -m extractor.lab run --methods code_rules,code_rules_agent --repeats 3 --name my-test
uv run python -m extractor.lab run --methods code_rules,code_rules_agent --models gpt-6-luna,gpt-6.1-sol --speed --name luna-vs-sol
uv run --with pytest pytest -q
```

`.env`에 `OPENAI_API_KEY`가 필요하다 (`.env.example` 참고).
