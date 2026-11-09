# CR-012 한 문서 여러 부품(다중 후보) 처리 v1.4

Nov 5, 2026 · @김대영

v1.4는 v1.3에 **분할 확인 단계**를 더한 판이다. 규칙(나중에는 LLM)이 분할안을 만들고, 여러 부품일 수 있는 문서는 사람이 확인한 뒤에야 형제 검토 건을 만든다(사용자 결정 11/05). 설계 당시에는 승인 전 초안이었고 11/06에 구현을 마쳤다(머리 '상태', 부록 F).

## 머리

- 상태: **구현 완료(검토 대기)**(2026-11-06, 기준 커밋 `2bcf1eb`: C0·U1·U2a·U2b·U2c·U3 병합 상태, U4 문서는 이 갱신). 설계는 v1.4 초안(2026-11-05)이었다. 구현이 설계와 달라진 곳은 **부록 F**에 있다. 아래 본문은 설계 당시 그대로 두었다
- v1.4 변경 요약(부록 E에 위치):
  1. **분할 확인 단계(M17, 3.4절).** 계획 단계가 분할안을 만든다. 후보가 2개 이상이거나 `ambiguous`면 **항상** 멈춘다(사용자 결정 11/05; **11/09 사용자 결정으로 애매함 없는 분할은 자동 확정한다**(`split.can_auto_confirm`, 부록 F.1 8번, DECISIONS '분할 자동 확정'); **같은 날 사용자 결정으로 애매한 분할도 규칙의 추천대로 사람 대기 없이 넘긴다**(`split.auto_decision`, 부록 F.1 9번). 아래 '항상'은 설계 당시 그대로다). 형제 검토 건은 만들지 않고, 후보 1은 `uploaded`로 돌아가며, 자동 시작은 그 문서를 건너뛴다. 확실히 하나(`single`, 애매함 없음)인 문서는 지금처럼 바로 그래프로 간다
  2. **확인 동작 셋(1차).** 이대로 나누기 / 나누지 않기 / 후보 빼기(뺀 후보의 블록은 공통 블록). 확인하면 그때 v1.3의 계획 기록(`record_plan`)이 돌고 형제가 생긴다. 새 API 둘(A-36 분할안 조회, A-37 분할 확인), 새 화면 하나, CLI `registry split confirm`
  3. **이유가 구조에 있었다(1.3절).** 분할이 '처음 한 번, 사람이 보지 않고, 되돌릴 수 없는' 결정이라 규칙을 계속 덧대야 했다. 확인 단계가 생기면 v1.3 규칙은 분할안을 미리 채우는 기본값이 된다
  4. **Q5·Q6 결정.** '비고' 섹션·'합계' 행은 확인 화면에서 뺀다(settings 목록을 두지 않는다). 품명 칸 단어에 자재명·제품명·Item Name을 더한다
  5. **별도 CR로 미룸(9절).** LLM 분할 보조(원칙 3 변경), 확인 화면 2차(합치기·경계 옮기기), 확인 뒤 다시 나누기, 확인 생략 규칙
- v1.3 변경 요약(부록 D에 위치):
  1. **표 분할을 '품명 열'로 판정한다(3.3절 규칙 1).** 머리글에 품명 칸(settings `split.item_name_headers`)이 있으면 부품 목록형이다. 품명 칸에 값이 있는 행은 온톨로지에 있든 없든 모두 후보이고, 품명 칸이 빈 행은 공통 블록이다. 견적서 머리글 `품명|규격|수량|단가`는 속성 표기가 0~1개라 v1.2 규칙으로는 나뉘지 않았다. 온톨로지에 없는 부품은 저신뢰 검토 → 온톨로지 제안(A-17)으로 간다(사용자 결정 11/05: 온톨로지에 없다고 빠지면 안 된다)
  2. **머리글 = 품명 단어 칸이 있는 첫 행(CSV·엑셀 표 시트, 3.2.1절·4.4절).** 머리글 위 메타 줄(`견적번호,Q-1105,견적일,…`)이 머리글이 되어 이름표가 엉뚱하게 붙던 문제. 엑셀 표 시트의 머리글 규칙이 바뀐다(승인 필요)
  3. **제목 섹션 오분할 막기(3.3절 규칙 2).** 부품 하나짜리 사양서의 `## 볼트 치수`·`## 볼트 재질`이 후보 2개로 나뉘었다(조상 클래스 표기 '볼트'가 맞는다). 두 후보 섹션 이상에 함께 나오는 속성이 하나도 없으면 `single` + `ambiguous`
  4. **CSV 보관 키(4.4절).** `sources/store.py:20` `KEY_PATTERN`이 `md|txt|xlsx` 고정이라 csv 업로드가 `InvalidSourceKey`로 막힌다. 확장자 목록에 더했다
  5. **gold 테스트 형식(4.9절).** `tests/gold/test_gold.py`가 모든 사양서의 최상위 `checkpoints`를 읽어 다중 형식이면 수집 단계에서 깨진다. 사양서 수 단언(8)도 바뀐다(테스트 기대값 변경, 승인 필요)
  6. **'문서 = 검토 건' 전제가 남은 네 곳(4.6절·4.8절·5절).** A-09 연결 문서, A-33 제안 목록의 검토 번호, A-11 정렬, 검토 대기 목록 화면
  7. **'후보 1/1' 표시 없앰(4.7절).** `DocumentView.candidate`는 후보가 2개 이상일 때만 채운다. `CandidateInfo.split_method`는 `table_rows`·`sections`
  8. C0에 웹 테스트 스텁(`web/src/test/fetchStub.ts`) 갱신 포함. 같은 수준의 '비고' 제목 처리는 팀 결정(Q5, v1.4에서 확인 화면으로 결정)
- v1.2 변경 요약(부록 C에 위치):
  1. **등록 확인 경로의 예약 누수(M15).** 상품 저장소의 '이미 등록됨' 확인 키가 `(doc_id, part_no)`라, 같은 문서의 다른 후보를 그 품번에 연결하면 등록이 일찍 끝나 그 후보의 active 예약이 남는다. spec\_09 gold 시나리오가 바로 이 경우다. 연결이면 그 경로에서도 예약을 void(linked)로 바꾼다
  2. **CSV 규칙 다시 씀(M11, 3.2.1절).** 구분자는 '값 있는 칸이 2개 이상인 레코드 수'로 고른다(없는 구분자가 이기던 문제). 칸 수는 끝의 빈 칸을 뗀 길이로 센다(엑셀이 저장한 CSV의 빈 칸 채움). 머리글은 표의 칸 수(최빈값)와 같은 첫 레코드다. 키-값 판정은 엑셀 규칙(값 있는 열이 정확히 2개)을 그대로 쓴다. `block_id`는 레코드의 시작 줄 번호이고 A-25 줄 범위는 시작\~끝 줄이다(따옴표 안 줄바꿈)
  3. **숨은 제목이 있으면 섹션으로 나누지 않는다(3.3절 규칙 2).** 제목 줄이 text 블록 중간에 있거나 kv로 읽히면 `split_blocks`가 제목을 블록 첫 줄에 두지 않는다(직접 돌려 확인). 그런 문서는 `single` + `ambiguous`
  4. **다중 후보 gold `.json` 형식을 정했다(4.9절).** 평가 데이터셋 생성과 gold 검사는 `.json`을 읽는다
  5. **NULL 정렬을 명시한다(4.6절).** `candidate_no` 오름차순의 NULL 위치가 SQLite(앞)와 PostgreSQL(뒤)에서 다르다. `nulls_first()`
  6. 보완: 계획 기록 앞 fence, 후보 표시 이름의 보이지 않는 문자 제거, A-27 정렬에 후보 번호, csv 확장자 목록 누락 위치, 참고 치수표 오분할 신호(기록만), 잘못 나눈 문서의 처리 경로, M7 예외를 팀 결정(Q4)으로
- 작성: 2026-11-05, claude.ai 세션. 레포는 `main` 브랜치 zip(11/05 받음, `.git` 없음)을 읽었다. PRD는 v0.3.8 + CR-001\~CR-011 반영본. v1.3의 규칙 시험은 레포의 `split_blocks`·`term_in_text`와 `ontology/` 원본으로 문서 규칙을 옮긴 레포 밖 스크립트로 했다(실제 구현이 아니다)
- 원문 이슈: 사용자 요청(11/05) "csv나 md 파일 등에 여러 종류의 부품이 함께 들어올 때 부품마다 처리한다"
- 기준: docs/PRD.md(앵커로 참조), CLAUDE.md, docs/DECISIONS.md, CR-006(업로드·보관 형식)·CR-008/CR-009(실행기·작업 큐) 설계서
- 이 문서의 성격: **결정과 구현 계획이다.** PRD는 '문서 1개 = 후보 1개'(PRD:177)이고 '카탈로그형 표(후보 N개)'를 뼈대 이후로 두었다. 이 CR은 그것을 앞당긴다. LLM은 그래프에서 여전히 map\_class·extract에서만 부른다(원칙 3). 분할안은 코드가 만들고, 여러 부품일 수 있으면 사람이 확인한다.
- 구현 순서: 8절의 단위(C0 → U1 → U2a → U2b → U2c → U3 → U4)를 한 단위씩. 문서의 `파일:줄`은 11/05 `main` 기준이다. 코드와 다르면 코드를 따르고 보고에 적는다

### 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것')

- **State 필드**: 그래프 입력 셋 `candidate_no`, `candidate_block_ids`, `common_block_ids`(4.1절). 노드가 쓰는 키(`NODE_WRITES`)는 바꾸지 않는다
- **Protocol**: `OpsRepo`에 `doc_plan`·`record_plan`·`tasks_of_doc` 셋을 더하고 `task_of_doc`의 뜻을 '후보 번호가 가장 작은 검토 건'으로 정한다. 파서 레지스트리에 읽기 전용 `layout(path)`을 더한다(`DocParser.parse` 시그니처는 그대로)
- **운영 DB 스키마**: `source_doc` 5열 + 분할 확인 4열(v1.4: `plan_status`·`plan_proposal`·`plan_decided_by`·`plan_decided_at`), `review_task` 4열, 고유 인덱스 1개. Alembic `0003_doc_plan` + 기존 SQLite 파일용 `_ADD_COLUMNS`
- **Protocol(v1.4)**: `OpsRepo`에 `record_proposal`·`confirm_plan` 둘을 더하고, `oldest_uploaded`가 분할 확인 대기 문서를 건너뛴다(4.6절)
- **계약(v1.4)**: 새 요청 모델 `SplitDecisionIn`, 새 응답 모델 `SplitProposalView`, `DocumentView.plan_state`(기본값 null). 새 API A-36·A-37, A-02의 409 `SPLIT_CONFIRM_REQUIRED`, A-11 필터 `plan_state`(4.7절·4.8절)
- **settings.yaml 새 키**: `split.enabled`·`split.max_candidates`·`split.min_header_property_terms`·`split.label_max_chars`·`split.item_name_headers`(v1.3)·`split.confirm_stale_days`(v1.4)
- **파서 동작(v1.3)**: 엑셀 표 시트(값 있는 열이 2개가 아닌 시트)의 머리글을 '품명 단어 칸이 있는 첫 행, 없으면 지금처럼 값 있는 첫 행'으로 바꾼다(`parsing/excel.py` `_sheet_blocks`). 머리글 위 행은 kv·text 블록이 된다. gold xlsx 8건은 모두 두 열 kv 시트라 블록이 같고, 첫 행이 머리글인 표도 같다
- **Protocol(v1.3)**: `OpsRepo.documents_by_ids`에 선택 인자 `part_no`(그 품번으로 등록된 검토 건만)를 더한다(A-09)
- **테스트 기대값(v1.3)**: `tests/gold/test_gold.py`의 `len(SPECS) == 8`과 `tests/gold/test_check_gold.py`의 `len(stems) == 8`이 10이 된다. gold 파일의 기대값은 바꾸지 않는다
- **계약(`contracts.py`)**: `DocumentView`에 기본값 있는 필드 둘(`candidate`, `candidates`)과 새 모델 둘. `ReviewPayload`·resume 형식은 그대로
- **data/gold 새 파일 넷**(spec\_09·spec\_10의 `.json`·`.llm.json`)과 **gold `.json`의 다중 후보 형식**(v1.2, 4.9절). 기존 gold 파일은 한 글자도 바꾸지 않는다
- **노드 동작**: extract가 여러 부품 문서에서 `doc_supplier_part_no`를 None으로 둔다(M9. 쓰는 키는 이미 `NODE_WRITES`에 있다)
- **상품 저장소 등록 동작(v1.2)**: `ProductRepo.register_part`의 두 구현(`stores/product_repo.py` `_register`, `stores/memory_product_repo.py` `_register`)에서 '이미 등록됨' 경로가 연결(`link`)이면 그 검토 건의 active 예약을 void(linked)로 바꾼다(M15). Cypher 질의·그래프 모델은 그대로다

### 바꾸지 않는 것

이슈 코드, `ReviewPayload`(저장 payload 모양), resume 형식, 무효화 표, 프롬프트·`versions.lock`, `ontology/`, Neo4j 그래프 모델·인덱스·Cypher 질의, 의존성(CSV는 표준 라이브러리 `csv`), 작업 큐 `Job` 형식, 그래프의 노드·간선(노드 10개 그대로), 기존 gold 기대값, LLM 호출 수(후보 하나당)

## 1. 배경과 현재 코드

### 1.1 이슈

협력사 견적서·카탈로그·BOM 발췌는 한 파일에 여러 부품이 섞여 온다. 지금은 그런 파일도 부품 하나로 분류·추출하므로 첫 부품만 읽히거나, 여러 부품의 값이 한 검토 건에 섞인다. CSV는 업로드 자체가 415다.

### 1.2 현재 코드(읽은 그대로)

| 위치 | 지금 동작 |
| --- | --- |
| `uploads/policy.py:14`, `sources/store.py:17` | 허용 확장자 `md`·`txt`·`xlsx`(둘이 같다는 테스트가 있다) |
| `service.py:340-360` `register_document` | 업로드(A-01·A-26·CLI run)마다 `source_doc` 1행과 `review_task` 1행(`uploaded`)을 함께 만든다 |
| `service.py:400-407` `start_document` | 시작 가드 → `_document_input` → `uploaded`→`processing` → `_drive`. 작업 하나가 검토 건 하나를 첫 interrupt까지 돌린다 |
| `service.py:410-417` `_document_input` | 그래프 입력은 `review_id`·`doc_id`·`source_path`·`supplier`·`supplier_part_no`뿐 |
| `service.py:501-511` `retry_run` | thread가 없으면 `_document_input`으로 처음부터 |
| `service.py:227` `_drive_steps` | 입력·체크포인트에 `ontology_version`이 있으면 그것, 없으면 현재 버전으로 실행 설정을 만든다 |
| `nodes/parse.py:22-28` | 파일 전체를 블록으로 읽고 **현재 버전**을 고정한다 |
| `graph.py:62-63` | `START → parse → map_class` |
| `nodes/map_class.py:26-33, 61-62` | 후보 정렬·`direct_term`·형제 근거를 **모든 블록**에서 본다 |
| `parsing/text.py` | 빈 줄로 문단, `KEY: 값`은 kv, 마크다운 표 행은 `table_row`(머리글=값, **빈 칸은 뺀다**), 제목 줄은 text 블록에 그대로. 인코딩 `utf-8-sig`→`cp949` |
| `parsing/excel.py:208-219` | 시트에서 값 있는 **열이 정확히 둘**이면 행마다 두 값이 다 있으면 kv, 하나면 text. 아니면 값 있는 첫 행이 머리글이고 행마다 `table_row`(시트당 표 하나) |
| `stores/ops_repo.py:1106-1110` `task_of_doc` | `doc_id`로 검토 건 **하나**를 찾는다. A-02·A-03(`api/requests.py:119-142`)과 A-25(`api/sources.py:193-199`)가 쓴다 |
| `stores/ops_repo.py:1447-1455` `list_documents` | A-11 목록은 실제로 **검토 건 목록**이다(`review_task` JOIN `source_doc`) |
| `stores/ops_repo.py:1458-1464` `oldest_uploaded` | `uploaded` 검토 건을 (올린 시각, `review_id`) 순으로. `api/auto_start.py` `feed_once`가 자리가 있는 만큼 넣는다(`settings.api.auto_start.enabled: true`) |
| `stores/ops_repo.py:1575-1580` `tasks_of_batch` | A-27 묶음 결과. `source_doc.batch_id` 조인이라 같은 문서의 검토 건이 모두 나온다. 정렬은 (상대 경로, `review_id`) |
| `stores/product_repo.py:372-376`, `memory_product_repo.py:228-229` | **등록 확인**: `(:SourceDoc {doc_id})-[:DESCRIBES]->(:Part {part_no})`가 있으면 이미 커밋된 재실행으로 보고 바로 `committed`. 그 뒤의 연결 예약 void(`:400`)·예약 used 전환을 건너뛴다 |
| `parsing/excel.py:208-219` 머리글(v1.3) | 표 시트의 머리글은 `rows[0]`(값 있는 첫 행)이다. 그 위에 메타 줄이 있으면 그 줄이 머리글이 된다 |
| `sources/store.py:20` `KEY_PATTERN`(v1.3) | 보관 키 정규식이 `md\|txt\|xlsx`로 고정. `doc_key`·`check_key`·`keys()`(reconcile 10c)·`source_kind_of`가 쓴다 |
| `api/views.py:352-364` `part_view`(v1.3) | A-09 연결 문서는 `documents_by_ids(doc_ids)`. `source_doc` JOIN `review_task`라 문서의 검토 건이 모두 나온다 |
| `api/requests.py:463-464` `proposal_page`(v1.3) | A-33 검토 번호를 `{doc_id: review_no}` 사전으로 붙인다(`ontology_views.py:91`은 `review_id`로 붙인다) |
| `nodes/register.py:102-105`(v1.3) | `committed`면 `RegisterResult.data`(`linked_part_errors` 포함)를 쓰지 않는다 |
| `tests/gold/test_gold.py:155-170`(v1.3) | `bundle_params`가 모든 사양서의 최상위 `checkpoints`를 읽고, `len(SPECS) == 8`을 단언한다 |
| `llm/gold_llm.py` `GoldLibrary.for_review` | 데모 백엔드는 검토 건의 원본 SHA-256으로 `.llm.json`을 고른다. 같은 문서의 검토 건은 모두 같은 응답을 받는다 |
| `tests/gold/conftest.py:60-82` `run_gold` | 사양서마다 `start_run` 한 번, 첫 interrupt까지. ctx 하나에 `GoldLLM` 하나 |
| `contracts.py:20, 486-511` | `CONTRACT_VERSION = "5"`. `DocumentView`는 검토 건 하나의 뷰(`review_id`·`review_no` 필수) |

### 1.3 조사에서 확인한 사실

- **구조 문제(v1.4).** v1.3까지의 분할은 '처음 한 번, 사람이 보지 않고, 되돌릴 수 없는' 결정이었다. 잘못 나누면 후보를 모두 반려하고 다시 올려야 했고(6.2절), 나눠야 하는데 안 나누면 여러 부품 값이 한 검토 건에 섞였다(`ambiguous`는 기록만 되고 화면에 나오지 않았다). 그래서 실제 양식이 나올 때마다 규칙(품명 단어, 비고 제목, 속성 겹침, 숨은 제목)을 덧대야 했다. 확인 단계(M17)는 이 빈자리를 메운다. 후보 하나 = 검토 건 하나, 그래프 밖 계획, 형제 `uploaded` 같은 뼈대는 그대로 맞다
- **확인 단계를 붙일 자리(v1.4).** ① 실행기는 결과 상태가 `STAGE_AFTER`(`api/runner.py:89`)에 없으면 처리 단계를 쓰지 않고 작업을 끝낸다. 그래서 작업이 후보 1을 `uploaded`로 돌려놓고 끝나도 실행기를 바꿀 곳이 없다 ② 자동 시작은 `oldest_uploaded`(`ops_repo.py:1458`)만 본다. 거기서 확인 대기 문서를 빼면 다시 꺼내지 않는다 ③ CLI `registry run`(`cli.py:135-162`)은 `claim_review` → `start_document` → `_report`다 ④ 결정 기록자 이름은 웹의 `ReviewerNameField`·CLI `_check_reviewer`가 이미 있다 ⑤ 새 API 번호는 A-36부터다(지금 A-35까지)

- **분할 규칙이 기존 문서를 쪼개지 않는다.** 3.3절 규칙을 `parsing/text.py`·`ontology/terms.py` 원본 그대로 읽어 돌린 시험(레포 밖 스크립트)에서 `data/specs`의 md·txt 6건과 `data/samples`의 md·txt 19건이 모두 `single`이었다. xlsx 8건(`spec_02`·`spec_05`·샘플 6건)은 모두 두 열 표라 파서가 kv로 읽으므로 분할 대상이 아니다.
  - `spec_01`·`sample_01`: 부품 목록형 머리글이지만 데이터 행이 1개 → 나누지 않음
  - `spec_08`·`sample_06`: 머리글 '항목 | 값', 첫 열이 속성 이름 → 속성표로 보고 나누지 않음
  - 제목이 있는 md는 모두 같은 수준 제목이 1개뿐이거나(`spec_01`의 '비고'), 제목에 부품 이름이 없다
- 시험용으로 만든 섞인 문서는 의도대로 나누었다: 부품 목록 표 4행 → `table_rows` 4개, `##` 부품 제목 2개 → `sections` 2개, '1. 개요/2. 치수/3. 재질' 섹션형 단일 사양서 → `single`, '항목 | 값 | 단위' 속성표 → `single`. 처음 생각한 '가장 얕은 제목 수준'은 문서 제목(`#`) 하나에 걸려 섹션 문서를 나누지 못했다. 그래서 '같은 수준 제목이 2개 이상인 가장 얕은 수준'으로 정했다(3.3절).
- **제목 줄이 블록 첫 줄에 오지 않는 경우가 있다(v1.2, `split_blocks`를 직접 돌려 확인).** 제목 앞에 빈 줄이 없으면 앞 문장과 한 text 블록이 된다(`'재질 SUS304 사용 ...\n## 육각플랜지볼트'`). 제목에 콜론이 있으면 `KV_LINE`에 맞아 kv 블록이 된다(`'## 육각너트: M10'`). 텍스트 블록은 바꿀 수 없으므로(md·txt gold가 고정) 이런 제목은 후보 경계가 될 수 없다.
- 표기는 스냅샷에 이미 있다. `CompiledOntology.classes[*].terms`(라벨이 컴파일 때 표기로 등록됨)와 `properties[*].terms`로 분할에 필요한 표기를 만들 수 있어 **스냅샷 형식·해시가 바뀌지 않는다**. 짧은 표기는 `property_seen`과 같은 `MIN_TERM_LENGTH`(2)로 거른다.
- '규격'만 쓴 머리글은 속성 표기가 아니다(속성 라벨은 '나사 규격'). 부품 목록형 판정은 머리글 속성 표기 2개 이상이므로 '길이·재질·표면처리' 같은 머리글이면 충분하다.
- 같은 문서 안 중복은 **이미 기존 장치가 잡는다.** 한 후보가 먼저 신규 등록되면 다른 후보의 신규 등록은 등록 순간 재판정(`stale`, PRD #ops-db)으로 dedupe부터 다시 돌고, 검토 대기 중이면 CR-004 재확인 힌트(`DocumentView.recheck`)가 뜬다. 단, 그 뒤 연결 등록에서 예약이 남는 문제가 있다(다음 항목).
- **등록 확인 키가 '문서 1개 = 검토 건 1개'를 전제한다(v1.2).** spec\_09로 따라가면: ① 후보 3을 신규로 승인해 P2를 예약 ② 후보 1이 P1로 먼저 등록돼 후보 3은 `stale` ③ 후보 3을 P1에 연결 ④ 등록 확인이 `(doc_id, P1)`을 찾아 바로 `committed` ⑤ `void_active_in`이 빠져 **P2 예약이 active로 남는다**. reconcile 예약 검사 1(종료된 검토 건의 active 예약)이 나중에 잡지만, gold 시나리오를 돌릴 때마다 어긋남이 생긴다.
- **협력사 품번은 두 길로 들어온다(v1.1).** 업로드 입력값(`supplier_part_no`)과, 입력이 없을 때 extract가 문서에서 읽은 값(`doc_supplier_part_no`, `nodes/extract.py:110, 146-154`, PRD 결정 T6)이다. dedupe는 이 값이 협력사의 `:SupplierPart`에 연결돼 있으면 속성을 보지 않고 점수 1.0 confirmed를 낸다(`nodes/dedupe.py` `supplier_part`·`by_supplier_part`). 그래서 공통 블록의 협력사 품번을 모든 후보가 읽으면 서로 다른 부품이 같은 기존 품번과 확정 중복이 되고, D5에 따라 신규 등록이 막힌다.
- **견적서 머리글은 속성 표기가 적다(v1.3).** `품명|규격|재질|수량|단가`는 속성 표기 칸이 1개('재질'), `No|품명|규격|수량|단가|비고`는 0개다. v1.2의 부품 목록형 기준(2개)으로는 가장 흔한 견적서가 나뉘지 않는다. '품명'은 온톨로지 표기가 아니다(문서 양식의 단어)
- **조상 클래스 표기가 제목 섹션을 잘못 나눈다(v1.3).** `class_terms`에 '볼트'·'Bolt'·'체결 부품'이 들어간다. `# 육각볼트 M10 사양서` 아래 `## 볼트 치수`·`## 볼트 재질 및 표면처리`(부품 하나)가 `sections` 후보 2개가 됐다. `## 육각볼트 치수`처럼 리프 이름을 반복해도 같다. '1. 치수/2. 재질'은 `single`이다. 부품 하나짜리 사양서의 섹션은 서로 다른 속성을 다루고(치수: 나사 규격·길이 / 재질: 재질·표면처리), 여러 부품 문서의 섹션은 같은 속성이 반복된다
- **같은 수준의 '비고' 제목도 후보가 된다(v1.3).** `## 육각볼트 M10`·`## 육각플랜지볼트 M8`·`## 비고(※ 강도 구분 A4-80, 전 품목)`이면 후보 3개이고, 두 부품은 비고 내용을 공통 블록으로 받지 못한다(Q5)
- **메타 줄이 머리글이 된다(v1.3).** CSV·엑셀 모두 `견적번호,Q-1105,견적일,2026-11-05`가 표와 칸 수가 같으면 머리글이 되어 블록이 `견적번호=육각볼트 | Q-1105=M10x50 | …`가 된다
- **온톨로지에 없는 부품의 길(v1.3).** 후보가 클래스를 정하지 못하면 map\_class 저신뢰로 추출 전에 검토 대기가 되고, 이것이 A-17 제안 조건('추출 전·map\_class 저신뢰')이다. 제안 입력은 그 검토 건 payload 블록(자기 블록 + 공통 블록)이다. `ontology_proposal.auto_request`는 `false`라 제안은 검토 화면 버튼으로 요청한다
- **CSV 모듈 동작(v1.2).** 엑셀에서 '다른 이름으로 저장 → CSV'는 모든 행 뒤에 빈 칸을 붙여 칸 수를 맞춘다(`협력사,한빛정밀,,`). 따옴표 안에 줄바꿈이 있으면 레코드 하나가 여러 줄이다(`csv.reader`의 `line_num`이 읽은 물리 줄 수다). 파일에 없는 구분자로 읽으면 모든 행이 1칸이다.
- **NULL 정렬(v1.2).** 오름차순에서 SQLite는 NULL을 앞에, PostgreSQL은 뒤에 둔다. SQLAlchemy `nulls_first()`는 둘 다 `NULLS FIRST`로 쓴다(SQLite 3.30 이상).
- 바뀌지 않는 것을 확인한 곳: 온톨로지 제안(CR-003)은 문서 전체가 아니라 그 검토 건의 payload 블록을 쓴다(`proposals/service.py:120`). LLM 호출 상한(`CallBudget`)은 실행(run\_id) 단위라 후보마다 따로 센다. 다음 reconcile 검사 번호는 15다. 계약 호환 검사는 기준 커밋의 예시가 현재 모델을 통과하는지만 본다(`scripts/check_contract_compat.py`).
- 바뀌어야 하는 곳: 평가 데이터셋은 `data/gold/*.json` 전부를 예시로 올린다(`eval/build_dataset.py:28`, `.json`만 읽는다). gold 검사는 `.json`의 `class_code`·`props`·`duplicate_of`를 문서 하나 기준으로 보고(`scripts/check_gold.py:115-200`) `.llm.json`의 키가 정확히 `class_mapping`·`extract`이어야 한다(`:233`). 문서 현황 화면은 줄 키와 '시작 중' 표시를 `doc_id`로 한다(`web/src/pages/StatusPage.tsx:119-131, 257`). ULID 발급(`ids.py`, `str(ULID())`)은 같은 밀리초 안에서 순서를 보장하지 않는다.

## 2. 목표와 비목표

### 목표

- md·txt·xlsx·**csv** 한 파일에 여러 부품이 있으면 부품마다 검토 건 하나가 생기고, 각자 분류·추출·검토·등록된다
- 나누는 규칙은 결정적 코드이고, 확신이 없으면 나누지 않는다(지금 동작)
- 후보가 하나인 문서는 State·payload·gold가 지금과 **완전히 같다**
- 작업 큐·자동 시작·검토 대기 목록·재개·재처리는 지금 길을 그대로 쓴다
- 같은 문서의 후보를 연결 등록해도 품번 예약이 남지 않는다(v1.2, M15)
- 온톨로지에 없는 부품도 품명이 있으면 자기 검토 건이 되어 온톨로지 제안까지 갈 수 있다(v1.3, 사용자 결정 11/05)
- 여러 부품일 수 있는 문서는 형제 검토 건을 만들기 전에 사람이 분할안을 확인한다(v1.4, M17). 규칙이 틀려도 확인에서 고친다

### 비목표

- LLM 분할 보조(줄글 문서의 경계 찾기). 원칙 3을 바꿔야 한다(9절 후속)
- 같은 문서 후보끼리의 사전 중복 경고(9절 후속. 마스터 보호는 1.3절의 기존 장치)
- 검토 화면에서 후보 경계 고치기(합치기·나누기). v1.4 확인 화면 1차는 '후보 빼기'까지다(9절 확인 화면 2차)
- 확인 생략(확실한 분할을 사람 확인 없이 진행). 확인 기록이 쌓인 뒤 별도 CR(9절)
- 잘못 나눈 문서의 계획을 지우는 운영 명령(v1.2, 9절 후속. v1.4에서는 확인 단계가 형제를 만들기 전에 막는다. 확인한 뒤 틀린 것을 알면 반려 후 다시 업로드, 6.2절)
- 평가 데이터셋에 다중 후보 사양서 넣기(gold test에만 넣는다. 데이터셋 생성이 건너뛰게 한다, 4.9절)
- 여러 부품 문서의 협력사 품번 활용(행마다 품번 열이 있는 카탈로그 포함). 협력사·구매처 연결은 후속 CR(9절)
- 협력사 기능 제거(사용자 11/05: 지우지 않는다. 품번 아래 구매처를 잇는 바탕이 이미 있다. `PartView.supplier_parts`, `PartsPage.tsx:292-295`)
- PDF·Docling

## 3. 결정 목록

### 3.1 단위와 흐름

| # | 결정 | 근거 | 대안(버린 것) |
| --- | --- | --- | --- |
| M1 | **후보 하나 = 검토 건 하나.** 문서는 `source_doc` 하나이고, 업로드 때 만든 검토 건이 후보 1이 된다. 나머지 후보는 계획 때 같은 `doc_id`로 새 검토 건(`uploaded`)을 만든다 | 검토·재개·대기 목록·작업 큐가 모두 `review_id` 단위다. A-01이 지금처럼 `review_id`를 돌려준다 | 업로드 때는 문서만 만들고 검토 건은 분할 뒤에(→ A-01 응답·자동 시작·`oldest_uploaded`가 모두 바뀐다) |
| M2 | **분할(계획)은 그래프 밖 `service.plan_document`가 한다.** 후보 번호가 없는 검토 건을 처음 시작할 때, `_drive`의 실패 기록 범위 안에서 한 번 | 형제 검토 건을 만드는 것은 쓰기다. 노드에 두면 interrupt 앞 부수 효과다(원칙 8) | parse 노드 안에서 분할·생성 |
| M3 | 형제 검토 건은 **`uploaded`로 만든다.** 자동 시작(KAN-96)·A-02·CLI가 기존 `start_document` 길로 처리한다 | 작업 큐·`Job`·임대(CR-009)를 바꾸지 않는다. ULID는 같은 밀리초 안에서 순서가 없으므로 `oldest_uploaded`의 정렬을 (올린 시각, `candidate_no` NULL 먼저, `review_id`)로 바꾼다. NULL 위치는 `nulls_first()`로 명시한다(v1.2, 4.6절). 결과는 순서에 기대지 않는다(6.3절). 순서는 화면에서 보기 좋게 하려는 것이다 | 계획한 작업이 형제 작업을 직접 넣기(작업 안에서 큐에 넣는 새 경로) |
| M5 | **계획 버전 고정.** 계획에 쓴 버전을 `source_doc.plan_version`에 남기고 여러 부품 문서의 모든 후보 그래프 입력의 `ontology_version`으로 준다. parse는 입력에 버전이 있으면 그것을 고정한다(로드로 존재 확인) | 분할이 스냅샷 표기를 쓰므로, 후보마다 다른 버전이면 '후보 k'의 뜻이 달라질 수 있다. 승인 시점 재고정(PRD #nodes review ⑤)은 그대로 동작한다 | 후보마다 현재 버전 |
| M6 | **parse는 자기 블록만 남긴다.** 입력에 `candidate_block_ids`가 있으면 파일 전체를 파싱한 뒤 `candidate_block_ids ∪ common_block_ids`만 원문 순서로 남긴다. 하나라도 없으면 `ParseError("문서 분할 기록과 원본이 맞지 않습니다")`(재시도 없음, `failed`) | 블록 id가 원문 위치라 근거·A-25 줄 범위가 그대로 맞는다. 보관 원본은 바뀌지 않으므로 정상 경로에서는 일어나지 않는다 | 계획이 블록 목록 자체를 저장(운영 DB에 원문 사본) |
| M7 | **map\_class의 표기 신호는 후보 자기 블록에서.** 후보 정렬(`rank_candidates`)·`direct_term`·형제 근거(`sibling_evidence`)는 `common_block_ids`를 뺀 블록으로, 인용 검증·구분 근거는 모든 블록으로 본다. 프롬프트에는 지금처럼 모든 블록을 넣는다. 공통 블록에만 클래스 표기가 있는 카탈로그의 예외는 팀 결정(10절 Q4) | '육각볼트·플랜지볼트 견적서' 같은 공통 문구가 모든 후보에 두 클래스 표기를 주고, 다른 행의 플랜지 지름이 형제 근거 게이트를 건다. 공통 블록의 근거('전 품목 플랜지형')는 이 후보의 근거일 수 있다 | 공통 블록을 LLM에도 주지 않기(공통 재질 같은 값을 잃는다) |
| M8 | **후보가 하나면 아무것도 바꾸지 않는다.** `single`이면 `candidate_no=1`만 기록하고 `candidate_block_ids`·`common_block_ids`는 null이다. 그래프 입력에 넣지 않으므로 State·payload·gold가 지금과 같다 | 기존 gold 8건과 운영 문서의 회귀 0 | single도 블록 id를 채우기 |
| M9 | **후보가 2개 이상인 문서는 협력사 품번을 쓰지 않는다(입력값·문서값 모두, v1.1·사용자 결정 11/05).** ① 서비스가 그래프 입력의 `supplier_part_no`를 None으로 둔다 ② extract가 `candidate_block_ids`가 있으면 `doc_supplier_part_no`를 None으로 둔다(LLM이 읽은 원래 값은 그 호출의 LangSmith 추적에만 남는다) ③ `source_doc.supplier_part_no_withheld=true`로 남기고 `DocumentView.candidate`로 보인다. 그 결과 dedupe·reserve·register의 협력사 품번 경로(조회, `supplier_part_mismatch`·`supplier_unknown`, 저장)가 여러 부품 문서에서는 돌지 않는다. 협력사 코드(`supplier`)는 표시용으로 모든 후보에 넘긴다 | 어느 부품의 품번인지 알 수 없다. 특히 공통 블록의 품번은 모든 후보가 읽어 서로 다른 부품을 같은 기존 품번에 확정 중복으로 묶는다(1.3절). 한 곳(extract 반환값)에서 끊으면 뒤 단계가 모두 None을 본다 | ⓐ 입력값만 막기(v1, 문서값 구멍) ⓑ 근거 블록이 자기 블록일 때만 문서값 채택(구매처 후속 CR에서 다시 본다) ⓒ 협력사 기능 전부 제거(사용자 검토 후 버림) |
| M10 | `split.enabled: false`면 새로 계획하는 모든 문서가 `single`이다. 이미 기록된 계획은 바뀌지 않는다(v1.2 명시, 6.2절) | 문제가 생기면 설정 하나로 지금 동작으로 되돌린다 | 없음 |
| M15 | **등록 확인 경로에서도 연결이면 예약을 푼다(v1.2).** `ProductRepo.register_part`의 두 구현에서 `(doc_id, part_no)` 확인이 맞아 바로 `committed`를 돌려줄 때, `r.link`이고 dry\_run이 아니면 같은 트랜잭션에서 `void_active_in(tx, r.review_id, VOID_LINKED)`를 부른다(메모리 구현은 같은 예약 전환을 `transitions`에 넣는다). 확인 질의·그래프 모델은 그대로다 | 같은 문서의 다른 후보가 먼저 그 품번을 `DESCRIBES`로 잇으면 이 후보의 연결이 '재실행'으로 보여 예약이 active로 남는다(1.3절). active 예약이 없으면 아무것도 하지 않는 함수라 진짜 재실행에도 안전하다. 변경이 작고 등록 순서를 바꾸지 않는다. 빠른 경로에는 `linked_part_errors`가 없지만, register 노드가 `committed`의 `data`를 쓰지 않으므로(`nodes/register.py:102-105`) 일반 연결 경로와 화면 결과가 같다(v1.3 확인) | ⓐ 확인 키를 `review_id`로(`DESCRIBES`에 `review_id` 속성 추가. 기존 관계에는 값이 없어 이전이 필요하고 그래프 모델이 바뀐다) ⓑ 그대로 두고 reconcile 검사 1의 `--apply`에 맡기기(어긋남이 정상 흐름에서 생긴다) |
| M16 | **품명 칸이 있는 표는 그 칸으로 후보를 정한다(v1.3).** 품명 칸에 값이 있는 데이터 행은 클래스 표기가 없어도 후보다. 품명 칸이 빈 행은 공통 블록이다 | 온톨로지에 없는 부품을 빠뜨리지 않는다. 클래스를 못 정한 후보는 저신뢰 검토 → 온톨로지 제안(A-17)으로 이어진다(1.3절). '합계'·'소계'처럼 품명 칸에 글자가 있는 행도 분할안의 후보가 되고, 담당자가 확인 화면에서 뺀다(v1.4, M17). 진짜 부품을 잃는 것보다 안전하다 | ⓐ 클래스 표기가 든 행만 후보(온톨로지에 없는 부품이 공통 블록에 섞여 모든 후보에 들어간다) ⓑ '클래스 표기가 든 행 2개 이상'을 분할 조건으로(온톨로지에 없는 부품만 있는 견적서가 나뉘지 않는다) ⓒ '합계' 같은 단어 목록으로 거르기(관리할 목록이 늘어난다. 확인 화면에서 빼면 된다) |
| M17 | **분할 확인 단계(v1.4, 3.4절).** 계획 단계가 분할안을 만들고, 후보가 2개 이상이거나 `ambiguous`면 **항상** 멈춘다. 형제는 확인한 뒤에 만든다. 확실히 하나인 문서는 확인 없이 진행한다 | 분할은 되돌리기 어려운 쓰기(형제 생성)다. 사람이 확인하면 규칙이 틀려도 고칠 수 있고, `ambiguous`가 숨지 않는다. LLM 분할 보조(후속)도 같은 확인을 지나므로 온톨로지 제안(CR-003)처럼 'LLM은 제안 데이터만 만든다'가 된다. 확실히 하나인 사양서까지 확인하면 모든 문서에 클릭이 하나씩 는다 | ⓐ v1.3 자동 분할(규칙이 계속 는다) ⓑ 자동 분할 + 다시 나누기 명령(사후 수습만, 섞인 문서는 못 잡는다) ⓒ 문서 그래프 재구성(v0.4 초안, 작업 큐·임대·재처리가 모두 '검토 건 = thread' 전제) ⓓ 업로드 요청 안에서 계획(묶음 업로드 수백 건의 파싱이 요청 스레드에 묶인다) |

### 3.2 형식과 파서

| # | 결정 | 근거 | 대안 |
| --- | --- | --- | --- |
| M11 | **CSV 파서**(`parsing/csv.py`, 표준 라이브러리 `csv`). 규칙은 3.2.1절(v1.2에서 다시 씀) | 의존성 없음. `csv.Sniffer`는 짧은 파일에서 판정이 흔들려 결정성을 해친다 | pandas `read_csv`(이미 있지만 형식 추정이 넓다) |
| M12 | **업로드·보관·열람에 csv 추가.** `ALLOWED_EXTENSIONS`·`DOC_EXTENSIONS`에 `csv`, `sources/media.py`에 `csv: Media("text", "text/csv")`. A-25는 csv면 csv 줄 범위 함수(3.2.1절)로 블록 줄 범위를 낸다. 확장자가 적힌 다른 곳은 4.4절 목록 | 원본 보관·열람(CR-006)이 형식 목록을 공유한다 |  |
| M13 | **문서 구조는 파서 레지스트리의 새 읽기 메서드 `layout(path) -> DocLayout`**(블록 + 표 묶음 + 제목 + 숨은 제목 수). text는 `split_blocks`와 같은 규칙의 별도 함수 `split_layout`(A-25의 `split_spans`처럼 기존 함수는 그대로 두고, 블록이 같다는 투영 테스트), excel은 시트마다 표 하나, csv는 표 하나 | `Block`에 필드를 더하면 State·`BlockView`(payload)·gold가 모두 바뀐다. 구조 정보는 분할에만 필요하다 | `Block.table`·`Block.section` 추가 |
| M14 | **품질 신호는 기록만.** 계획 때 `plan_signals`(블록 수·kind별 수·가장 긴 블록·대체 문자 비율·표별 칸 수 불일치 비율·머리글 반복 행·csv 인코딩·구분자·후보 크기 편차·`ambiguous`·**숨은 제목 수·공통 블록의 속성 kv 수**(v1.2))를 계산해 `source_doc.plan_signals`에 남긴다. 분기·이슈에 쓰지 않는다(숨은 제목의 sections 포기는 3.3절 규칙이지 신호 분기가 아니다) | 기준값을 실제 문서로 보정하기 전에 쓰면 정상 문서를 막는다. LLM 분할 보조(후속)와 치수표 오분할 분석(9절)의 입력이 된다 | 기준을 넘으면 경고 이슈 |

### 3.2.1 CSV 규칙(M11, v1.2)

1. **읽기**: 바이트를 `text.ENCODINGS` 순서로 디코딩한다. NUL 바이트가 있으면 `ParseError`. 줄 끝을 바꾸지 않고 `csv.reader(io.StringIO(text, newline=""))`로 읽는다(따옴표 안 줄바꿈을 지킨다). `csv.Error`(칸 크기 상한 `field_size_limit` 131072자 초과 포함)는 `ParseError`로 바꾼다.
2. **칸 수 세기**: 레코드의 칸 수는 끝의 빈 칸(공백만 있는 칸 포함)을 뗀 길이다. 엑셀이 저장한 CSV의 `협력사,한빛정밀,,`은 2칸이다. 값이 하나도 없는 레코드는 빈 레코드다.
3. **구분자**: 고정 후보 `,` · 탭 · `;` · `|` 각각으로 빈 레코드를 뺀 처음 20개 레코드를 읽는다. ① 값 있는 칸이 2개 이상인 레코드 수가 가장 많은 것 ② 같으면 그 레코드들에서 칸 수 최빈값의 비율이 높은 것 ③ 같으면 목록 순서. 모든 후보에서 ①이 0이면 한 칸 파일이다(레코드마다 text). v1.1의 '칸 수가 가장 일정한 것'은 파일에 없는 구분자(모든 행 1칸)가 이긴다.
4. **키-값 파일**(엑셀 규칙 그대로): 파일 전체에서 값이 있는 열(위치)이 정확히 2개면 표가 아니다. 레코드마다 두 값이 다 있으면 `kv`("키: 값"), 하나만 있으면 `text`(그 값). 머리글을 따로 두지 않는다(`excel.py:208-214`와 같다).
5. **표**: 표의 칸 수 W = 값 있는 칸이 2개 이상인 레코드들의 칸 수 최빈값(같으면 큰 값). 머리글 = 품명 단어(`split.item_name_headers`, `term_in_text`로 칸 하나에 맞는가)가 든 칸이 있는 첫 레코드, 없으면 칸 수가 W인 첫 레코드(v1.3. 엑셀 표 시트와 같은 규칙, 4.4절). 머리글 앞 레코드는 값이 정확히 2개면 `kv`("첫 값: 둘째 값"), 아니면 `text`(값을 " | "로 잇는다). 머리글 뒤 레코드는 `table_row`(text는 md 표와 같은 `table_row_text`, 빈 칸 뺀). 빈 레코드와 머리글과 값이 같은 레코드(머리글 반복)는 블록을 만들지 않는다. W와 칸 수가 다른 데이터 레코드는 `column_mismatch`에 센다.
6. **block\_id와 줄 범위**: `block_id`는 `r{레코드의 시작 물리 줄 번호}`(1부터). 끝 줄은 그 레코드를 읽은 뒤의 `reader.line_num`이다. A-25는 같은 규칙의 별도 함수 `csv_spans(text) -> list[(kind, text, line_start, line_end)]`로 줄 범위를 내고, `split_spans`처럼 `(kind, text)` 투영이 `CsvParser` 블록과 같을 때만 준다. 같은 파일이면 같은 id가 나온다.

### 3.3 분할 규칙

| # | 결정 |
| --- | --- |
| M4 | 규칙은 위에서부터 처음 맞는 하나만 쓴다. 표기 판정은 `term_in_text`, 표기는 계획 버전 스냅샷의 `class_terms()`(모든 클래스, 조상 포함)·`property_terms()`(모든 속성, `MIN_TERM_LENGTH` 미만 제외)와 settings `split.item_name_headers`(품명 칸 단어, v1.3)다. 클래스·속성 이름을 코드에 쓰지 않는다(원칙 1). 품명 칸 단어는 온톨로지 어휘가 아니라 문서 양식의 단어라 settings에 둔다 |

1. **표 행(`table_rows`)**: 다음을 모두 만족하는 표가 **정확히 하나**면 그 표의 데이터 행으로 후보를 만든다.
   - 데이터 행이 2개 이상
   - **부품 목록형**(v1.3): 아래 ⓐ 또는 ⓑ이고, 첫 열 값이 `property_terms`에 맞는 행이 절반 미만(속성표 '항목 | 값'을 거른다)
     - ⓐ **품명 칸**: 머리글 칸 하나가 `split.item_name_headers`의 단어에 맞는다(`term_in_text`). 맞는 칸이 여럿이면 왼쪽 첫 칸
     - ⓑ 머리글 칸 중 `property_terms`에 맞는 칸이 `split.min_header_property_terms`(2)개 이상(v1.2 규칙)
   - **후보가 되는 행**(M16): 품명 칸이 있으면 그 칸에 값이 있는 데이터 행이 각각 후보이고, 품명 칸이 빈 행은 공통 블록이다. 품명 칸이 없으면(ⓑ만 맞음) 데이터 행이 모두 후보다. 후보 행이 2개 미만이면 `single`
   - 그 표 밖의 모든 블록(표 앞 문단, 머리글 위 메타 줄, kv, 다른 시트의 두 열 표, 부품 목록형이 아닌 다른 표)은 모든 후보의 공통 블록이다
   - **신호만 남기는 경우**(v1.3): 부품 목록형이 아닌 표에 `class_terms`가 든 데이터 행이 2개 이상이면 `single` + `ambiguous`(품명 칸 단어 목록 보정의 입력)
2. **제목 섹션(`sections`)**: md·txt에서만.
   - **제목 줄**: 양쪽 공백을 뗀 줄이 `#{1,6}` + 공백 + 글자로 시작하는 줄. `#` 개수가 수준이다. **제목 블록**은 첫 줄이 제목 줄인 text 블록이다.
   - **숨은 제목(v1.2)**: 제목 줄이 text 블록의 둘째 줄 이후에 있거나, kv 블록 자체가 제목 줄이면(`## 육각너트: M10`) `split_layout`은 그것을 제목에 넣지 않고 `hidden_headings`에 센다. 숨은 제목이 하나라도 있으면 이 규칙을 쓰지 않는다(규칙 3으로, `ambiguous`). 블록은 바꿀 수 없으므로 숨은 제목은 경계가 될 수 없고, 모르고 나누면 그 제목의 부품이 앞 후보에 섞인다. 코드 블록(\`\`\`) 안의 `#` 주석도 블록 중간에 오므로 같은 결과(나누지 않음)다.
   - **수준 고르기**: 같은 수준 제목 블록이 2개 이상인 가장 얕은 수준. 그 수준 제목 중 `class_terms`에 맞는 제목이 2개 이상이면 그 수준 제목마다 후보다(클래스 표기가 없는 같은 수준 제목도 후보다. 온톨로지에 없는 부품일 수 있다. '비고' 같은 제목의 처리는 Q5). 그 수준의 첫 제목 앞 블록은 공통 블록이다.
   - **속성 겹침(v1.3)**: 후보 섹션마다 자기 블록에서 `property_terms`로 찾은 속성(prop\_key) 집합을 만든다. 어떤 속성도 후보 섹션 2개 이상에 함께 나오지 않으면 나누지 않는다(`single` + `ambiguous`). 부품 하나짜리 사양서의 섹션('볼트 치수'·'볼트 재질')은 서로 다른 속성을 다루고, 여러 부품 문서의 섹션은 같은 속성(나사 규격·재질)이 반복되기 때문이다. 속성은 스냅샷에서 읽으므로 원칙 1을 지킨다
   - **후보 하나의 블록 범위**(v1.1): 그 제목 블록부터 다음 같은 수준(또는 더 얕은 수준) 제목 블록 바로 앞까지. 그 안의 더 깊은 제목(`###` 등)과 표·kv는 그 후보에 속한다. 마지막 후보는 문서 끝까지다. 첫 후보 제목 뒤에 고른 수준보다 얕은 제목(예: 문서 제목 `#`)이 다시 나오면 구조가 예상 밖이므로 **나누지 않는다**(`single` + `ambiguous`)
3. **하나(`single`)**: 그 밖에는 문서 전체가 후보 1개(M8). 부품 목록형 표가 2개 이상이거나, 1·2의 조건이 함께 보이거나, 숨은 제목이 sections를 막았거나, 속성 겹침이 sections를 막았거나, 규칙 1의 '신호만 남기는 경우'면 `plan_signals.ambiguous=true`

- 규칙 3이 `ambiguous`일 때 규칙 1·2가 내지 않고 물러난 분할(부품 목록형이 아닌 표의 클래스 표기 행들, 속성 겹침이 막은 섹션들)은 분할안의 `alternative`로 남긴다(3.4절). 숨은 제목이 막은 섹션은 경계를 만들 수 없으므로 `alternative`가 없다
- 후보 수가 `split.max_candidates`(50)를 넘으면 `ParseError("후보 {n}개가 상한 {m}개를 넘습니다. 파일을 나눠 올려 주세요")`. 일부만 처리하지 않는다
- 후보의 표시 이름(`candidate_label`)은 자기 블록 첫 텍스트에서 유니코드 범주 C(제어·서식·양방향 문자) 문자를 지우고(`policy.display_name`과 같은 기준, v1.2) 줄바꿈을 공백으로 바꾼 뒤 `split.label_max_chars`(40)자로 자른 것이다(화면 표시용. 키·판단에 쓰지 않는다)

### 3.4 분할 확인(M17, v1.4)

**흐름**

1. 업로드 → 후보 1 검토 건(`uploaded`). 자동 시작·A-02·CLI가 지금처럼 작업을 시작한다.
2. 작업의 계획 단계(`plan_document`)가 분할안(`SplitProposal`)을 만든다. 규칙은 3.3절 그대로다.
3. **확실히 하나**(`recommended == "single"`이고 `ambiguous`가 아님): 확인 없이 `single` 계획을 기록하고 그래프를 돌린다(v1.3과 같다).
4. **그 밖**(후보 2개 이상, 또는 `ambiguous`): 분할안을 `source_doc.plan_proposal`에 기록하고(`plan_status = "proposed"`), 후보 1을 `processing` → `uploaded`로 돌려놓고, 그래프를 돌리지 않고 작업을 끝낸다. 형제는 만들지 않는다. 두 쓰기는 한 트랜잭션이다(`record_proposal`).
5. 확인 대기 문서는 자동 시작이 건너뛰고(`oldest_uploaded`), A-02는 409 `SPLIT_CONFIRM_REQUIRED`다. 문서 현황에 '분할 확인 필요'가 보인다.
6. 담당자가 A-36으로 분할안을 보고 A-37(또는 CLI `registry split confirm`)로 결정한다.
7. 확인하면 한 트랜잭션에서 계획을 확정하고(`plan_status = "confirmed"`, v1.3의 `plan_method` 등), 후보 1에 후보 열을 쓰고, 형제 검토 건(`uploaded`)을 만든다(`confirm_plan`). 그 뒤 실행기를 깨운다(`runner.notify()`). 자동 시작이 후보 1부터 처리하고, 후보 1의 계획 단계는 확정된 계획을 읽어 바로 그래프를 돌린다.

**확인 동작(1차)**

| 동작 | 결과 | 조건 |
| --- | --- | --- |
| `split` 이대로 나누기 | 분할안의 후보(또는 `alternative`)대로 나눈다. `exclude`의 후보는 후보가 아니고 그 블록이 모든 후보의 공통 블록이 된다. 남은 후보를 원래 순서로 1..N 다시 번호 매긴다 | 분할안에 나눌 안이 있다(`split` 또는 `alternative`). 남은 후보가 2개 이상(아니면 422 `SPLIT_TOO_FEW`: '나누지 않기'를 고른다) |
| `no_split` 나누지 않기 | `single` 계획을 확정한다. 문서 전체가 후보 1이고 지금 동작과 같다(M8) | 언제나 |

- `use`: `split`일 때 분할안의 어느 안을 쓸지(`"proposal"` | `"alternative"`). 분할안이 권한 안이 `single`이면 `"alternative"`만 가능하다
- 결정자 이름(`reviewer`)과 결정 내용(동작·안·뺀 후보)을 `source_doc.plan_decided_by`·`plan_decided_at`·`plan_proposal.decision`에 남긴다. 이름은 A-06 등과 같은 타입(`contracts.Reviewer`)이고, 본인 확인은 하지 않는다(다른 결정과 같다)
- 허용 동작은 서버가 정한다(`SplitProposalView.allowed`). 화면은 그리기만 한다(CLAUDE.md '화면에서 판단하지 않는다')

**분할안(`plan_proposal` JSON, 운영 DB)**

```python
@dataclass(frozen=True)
class SplitOption:
    method: Literal["table_rows", "sections"]
    candidates: list[CandidatePlan]          # 4.2절 CandidatePlan(번호, 자기 블록, 공통 블록, 표시 이름)

@dataclass(frozen=True)
class SplitProposal:
    version: str                             # 계획에 쓴 온톨로지 버전(M5)
    recommended: SplitMethod                 # 규칙의 판단(single 포함)
    split: SplitOption | None                # recommended가 single이 아니면 그 안
    alternative: SplitOption | None          # recommended가 single + ambiguous일 때 규칙이 물러난 안(있으면)
    reasons: list[SplitReason]               # 확인을 받는 이유 코드. 화면 문구는 서버가 만든다
    blocks: list[BlockRef]                   # 확인 화면이 그릴 블록(block_id·kind·text·sheet·cell)
    signals: dict[str, Any]                  # M14
```

- `SplitReason`: `multiple_candidates` · `multiple_part_tables` · `table_and_sections` · `hidden_headings` · `no_shared_property` · `class_rows_without_item_column`(3.3절 규칙 1·2·3의 `ambiguous` 경우와 1:1)
- `blocks`는 파싱 결과 사본이다. 검토 payload가 이미 블록을 운영 DB에 두는 것과 같은 수준이고(M6가 피한 것은 '계획이 parse를 대신하는 것'이다), 확인 화면이 API 요청 스레드에서 원본을 다시 파싱하지 않게 한다. 크기는 `upload.max_blocks`(300)가 막는다
- 확인 뒤에도 지우지 않는다(무엇을 보고 결정했는지의 기록)

## 4. 계약, 저장소, 코드 변경

### 4.1 State(`state.py`, 승인 필요)

```python
class PipelineState(TypedDict, total=False):
    # … 기존 필드 그대로 …
    candidate_no: int | None           # 그래프 입력. 계획이 없거나 single이면 넣지 않는다(M8)
    candidate_block_ids: list[str]     # 그래프 입력. 이 후보 자신의 블록(원문 순서). parse가 거른다(M6)
    common_block_ids: list[str]        # 그래프 입력. 함께 보여 줄 공통 블록. map_class가 표기 신호에서 뺀다(M7)
```

노드는 세 키를 쓰지 않는다(`NODE_WRITES` 그대로). `parse`의 반환 키도 `blocks`·`ontology_version` 그대로다.

### 4.2 분할(`src/registry/split.py`, 순수 함수) — U2a

```python
SplitMethod = Literal["table_rows", "sections", "single"]

@dataclass(frozen=True)
class CandidatePlan:
    candidate_no: int
    block_ids: list[str]          # 자기 블록
    common_block_ids: list[str]
    label: str                    # 3.3절 규칙으로 정리한 표시 이름

@dataclass(frozen=True)
class DocPlan:
    method: SplitMethod
    version: str                  # 계획에 쓴 온톨로지 버전(M5)
    candidates: list[CandidatePlan]
    signals: dict[str, Any]       # M14

def plan_candidates(layout: DocLayout, snapshot: CompiledOntology, cfg: SplitSettings, version: str) -> DocPlan: ...

# v1.4: 분할안과 확인 결정(3.4절). 둘 다 순수 함수다
def propose(layout: DocLayout, snapshot: CompiledOntology, cfg: SplitSettings, version: str) -> SplitProposal: ...
def needs_confirmation(proposal: SplitProposal) -> bool:
    """recommended가 single이 아니거나 reasons가 있으면 True(M17 '항상')."""
def decide(proposal: SplitProposal, decision: SplitDecision) -> DocPlan:
    """확인 결정 → 확정 계획. no_split → single. split → 고른 안에서 exclude 후보의 블록을 공통 블록으로 옮기고 1..N 다시 번호.
    남은 후보가 2개 미만이면 SplitTooFew. 없는 후보 번호·고를 수 없는 안이면 InvalidSplitDecision."""

@dataclass(frozen=True)
class SplitDecision:
    action: Literal["split", "no_split"]
    use: Literal["proposal", "alternative"] = "proposal"
    exclude: tuple[int, ...] = ()            # 분할안의 후보 번호
```

`plan_candidates`는 `propose` 안에서 쓰고(규칙 판단), 확인이 필요 없는 문서는 `propose`의 결과를 그대로 `single` 계획으로 바꾼다.

`CompiledOntology`에 읽기 함수 둘을 더한다(기존 필드에서 계산, 스냅샷 형식·해시 불변): `class_terms() -> list[str]`, `property_terms() -> list[str]`.

### 4.3 계획 실행(`service.py`) — U2a

```python
def plan_document(ctx: RegistryContext, task: ReviewTaskRecord, fence: Fence | None = None) -> DocPlan | PlanPending:
    """v1.4. 후보 번호가 없는 검토 건의 문서를 계획한다.
    - 확정 계획이 있으면(plan_status == "confirmed") 그것을 돌려준다(확인 뒤 후보 1의 시작, 회수된 작업)
    - 확인 대기면(plan_status == "proposed") PlanPending(아무것도 쓰지 않는다. A-02가 먼저 막으므로 정상 경로에서는 오지 않는다)
    - 계획이 없으면 파싱 → layout → propose. needs_confirmation이면 fence() → ops.record_proposal(한 트랜잭션: 분할안 기록,
      이 검토 건 processing → uploaded) → PlanPending. 아니면 fence() → ops.record_plan(single, 확정) → DocPlan."""

def confirm_split(ctx: RegistryContext, doc_id: str, decision: SplitDecision, *, decided_by: str) -> DocPlan:
    """v1.4. A-37·CLI `registry split confirm`·gold가 부른다(그래프·체크포인터를 읽지 않는다. API 요청 스레드에서 돌아도 된다).
    분할안 읽기 → split.decide → 형제 review_id·review_no·langsmith_thread 발급 → ops.confirm_plan(한 트랜잭션: plan_status
    proposed → confirmed 조건부, 후보 1 uploaded 확인, 계획 열, 후보 1의 후보 열, 형제 review_task(uploaded), 결정 기록).
    졌으면(이미 확인됨·후보 1이 uploaded가 아님) SplitNotPending."""
```

- **`_drive`가 `PlanPending`을 받으면(v1.4)** 그래프를 돌리지 않고 `RunResult(status="uploaded", payload=None, state={}, plan_pending=True)`를 돌려준다. 상태 전이는 `record_proposal`이 이미 했으므로 `_record_result`를 부르지 않는다(`_OwnStatuses`를 거치지 않는 쓰기라 실패 기록 경로가 `processing`으로 착각하지 않도록 `own.last = "uploaded"`로 맞춘다). 실행기는 결과 상태가 `STAGE_AFTER`에 없으니 처리 단계를 쓰지 않고 작업을 끝낸다(1.3절). `RunResult.plan_pending`은 내부 값이다(계약 아님).
- **확정 계획의 그래프 입력**: 후보 1을 확인 뒤 시작하면 `plan_document`가 확정 계획을 돌려주고 `_document_input`이 v1.3처럼 후보 열로 입력을 만든다. 형제는 처음부터 후보 열이 있어 계획 단계를 지나지 않는다.

- `start_document`·`retry_run`(thread가 없을 때)·`start_run`(gold·테스트)이 그래프 입력을 만들 때 부른다. `_drive`에 `prepare` 인자를 더해 계획을 **실패 기록 범위 안에서** 한다(파싱 실패면 지금처럼 그 검토 건이 `failed`, 형제는 생기지 않는다). `prepare`는 그래프 입력을 돌려주는 함수다. `_drive` 안의 `_OwnStatuses`는 이 검토 건의 상태 전이만 기억하므로 `record_plan`은 감싸지 않은 `ops`로 부른다.
- **계획 기록 앞 fence(v1.2)**: 작업 임대를 잃은 작업자는 쓰지 않는다는 규칙(CR-009 G42)을 계획 기록에도 적용한다. `_drive`가 받은 `fence`를 `plan_document`에 넘겨 `record_plan` 바로 앞에서 부른다.
- **평가 target(v1.2)**: `eval/target.py:91`은 `prepare_run`이 돌려준 입력으로 그래프를 직접 돌린다. `prepare_run`은 계획을 부르지 않는다(평가에는 다중 후보 문서가 없다, 4.9절). `start_run`만 `_drive(prepare)` 길로 계획한다.
- `_document_input`은 검토 건 행의 후보 열과 `source_doc.plan_version`·`supplier_part_no_withheld`로 입력을 만든다:

```python
def _graph_input(...) -> dict[str, Any]:
    base = {...기존...}
    if plan and plan.method != "single":
        base |= {"ontology_version": plan.version, "candidate_no": task["candidate_no"],
                 "candidate_block_ids": task["candidate_block_ids"], "common_block_ids": task["common_block_ids"]}
        if doc["supplier_part_no_withheld"]:
            base["supplier_part_no"] = None
    return base
```

- 경합: 계획은 그 문서의 첫 검토 건 작업 안에서만 일어나고(형제는 처음부터 후보 번호가 있다), `record_plan`·`record_proposal`은 `source_doc.plan_status`가 비었을 때만 쓰고, `confirm_plan`은 `plan_status == "proposed"`이고 후보 1이 `uploaded`일 때만 쓴다(조건부 갱신, 진 쪽은 기록된 계획을 읽거나 409). 고유 인덱스 `(doc_id, candidate_no)`가 마지막 방어선이다.
- 여러 부품 문서의 협력사 품번(M9): `_graph_input`이 `supplier_part_no`를 None으로 두고, `nodes/extract.py`는 반환 직전에 `if state.get("candidate_block_ids"): doc_spn = None` 한 줄을 둔다(재추출·set\_class 뒤 추출도 같은 줄을 지난다).
- 임대를 잃은 작업(CR-009 G42)이 계획 중이었다면 트랜잭션이 커밋되지 않았거나 다 커밋됐다. 회수된 작업(`job_recovery.plan`의 start·retry)은 기록된 계획을 읽는다.
- **CLI(v1.4)**
  - `registry run <파일>`: 확인이 필요 없으면 지금과 같다. 확인 대기가 되면 분할안 표(후보 번호·표시 이름·자기 블록 수·이유)와 다음 명령을 출력하고 끝난다(종료 코드 0).
  - `registry split show <문서>`: 분할안을 출력한다(A-36과 같은 내용). `<문서>`는 `doc_no` 또는 `doc_id`(새 `ops.resolve_doc_id`, 표시 번호는 찾기에만 쓴다. 원칙 13).
  - `registry split confirm <문서> --reviewer 이름 [--no-split] [--use alternative] [--exclude 3,5] [--run]`: `confirm_split`을 부른다. `--run`이면 확정 뒤 같은 문서의 `uploaded` 검토 건을 후보 번호 순으로 `claim_review` → `start_document`하고 후보 표(번호·`review_no`·표시 이름·상태·클래스)를 출력한다. 서버가 먼저 잡은 검토 건은 건너뛰고 알린다.

### 4.4 파서(`parsing/`) — U1

```python
# parsing/base.py
@dataclass(frozen=True)
class TableLayout:
    header: list[str]
    block_ids: list[str]          # 데이터 행 블록(원문 순서)
    first_cells: list[str]        # 행마다 첫 열 값(부품 목록형 판정)
    item_col: int | None          # v1.3. 품명 칸 위치(split.item_name_headers에 맞는 왼쪽 첫 머리글 칸). 없으면 None
    item_cells: list[str]         # v1.3. 행마다 품명 칸 값(빈 칸은 ""). item_col이 None이면 빈 목록
    column_mismatch: int          # 머리글과 칸 수가 다른 행 수(신호)

@dataclass(frozen=True)
class HeadingLayout:
    level: int
    text: str
    block_id: str

@dataclass(frozen=True)
class DocLayout:
    blocks: list[Block]           # parse(path)와 같은 블록
    tables: list[TableLayout]
    headings: list[HeadingLayout] # 제목 블록만(블록 첫 줄이 제목 줄인 text 블록)
    hidden_headings: int          # v1.2. 블록 중간·kv 블록에서 찾은 제목 줄 수(3.3절 규칙 2)
    extra_signals: dict[str, Any] # csv 인코딩·구분자·머리글 반복 행

class DocLayoutSource(Protocol):
    def layout(self, path: Path) -> DocLayout: ...
```

- `ParserRegistry.layout(path)`은 `parse`와 같은 상한 검사 뒤 확장자별 `layout`을 부른다. 파이프라인 노드는 `layout`을 부르지 않는다(서비스의 계획만).
- `parsing/text.py`: 기존 `ENCODINGS`·`read_text`·`split_blocks`·`TextParser.parse`는 한 글자도 바꾸지 않는다. `split_layout(text)`를 새로 두고 `[(b.kind, b.text) for b in layout.blocks] == split_blocks(text)`를 테스트로 고정한다. 제목 줄은 줄 단위로 보고 블록 첫 줄이면 `headings`, 아니면 `hidden_headings`에 넣는다.
- `parsing/excel.py`: 두 열 kv 시트는 표가 아니다. 그 밖의 시트는 표 하나. **머리글(v1.3, 승인 필요)** = 품명 단어(`split.item_name_headers`)가 든 칸이 있는 첫 행, 없으면 지금처럼 값 있는 첫 행. 머리글 위 행은 값이 정확히 2개면 `kv`("첫 값: 둘째 값"), 아니면 `text`(값을 " | "로 잇는다)로 CSV 규칙 5와 같다. 블록 id는 지금처럼 그 행 첫 열의 셀(`Sheet1!A3`)이다. `ExcelParser`가 `split.item_name_headers`를 받으므로 `build_parsers`가 settings에서 넘긴다. `parse`와 `layout`이 같은 머리글을 쓴다(투영 테스트).
- md·txt 표는 바뀌지 않는다(첫 `|` 줄이 머리글). 품명 칸 판정만 `layout`에서 한다.
- `parsing/csv.py`: 3.2.1절. `CsvParser.parse`·`layout`과 A-25용 `csv_spans`. `build_parsers`에 `".csv"` 등록.
- **csv 확장자를 더할 곳(v1.3 전체 목록)**: `uploads/policy.py`(`ALLOWED_EXTENSIONS`, `_message`의 안내 문구 둘), `sources/store.py`(`DOC_EXTENSIONS`와 설명, **`KEY_PATTERN`(`:20`, v1.3)**: 빠지면 `doc_key(doc_id, "csv")`가 `InvalidSourceKey`라 모든 csv 업로드가 보관 단계에서 실패한다. `keys()`(reconcile 10c)·`source_kind_of`도 같은 패턴을 쓴다), `api/batches.py:247`(묶음 '등록할 문서가 없습니다' 문구, v1.3), `api/sources.py`(A-25 415 문구 '텍스트(md·txt)', v1.3), `api/requests.py:98`(A-01 설명, v1.3), `sources/media.py`, `parsing/base.py`(`build_parsers`), `stores/source_migration.py`(설명·보고 문구), `api/routes_documents.py:23`(A-01 설명), `cli.py:142`(run 설명), `web/src/pages/UploadPage.tsx:7`(`ALLOWED` 상수)·`:9`(`TYPE_ERROR` 문구, v1.3)·`:227`(`accept`). `uploads/batch.py`의 `check_content`는 csv에 더할 검사가 없다(NUL은 파서가 막는다).

### 4.5 노드 — U2b

- `nodes/parse.py`: M5·M6. 입력에 `ontology_version`이 있으면 그 버전을 `load`로 확인하고 그대로 반환, 없으면 지금처럼 현재 버전. `candidate_block_ids`가 있으면 거른다.
- `nodes/map_class.py`: `own = [b for b in blocks if b["block_id"] not in set(state.get("common_block_ids") or [])]`. `rank_candidates(snapshot, own, …)`, `postprocess`의 `direct`·`sibling_evidence`는 `own`, `by_id`(인용 검증)는 `blocks`. 공통 블록이 없으면 `own == blocks`라 지금과 같다.
- `nodes/extract.py`: M9의 한 줄.
- normalize·validate·dedupe·review 이하는 바꾸지 않는다. 재추출 대상의 `property_seen`은 모든 블록(공통 포함)을 본다(공통 블록의 '재질'도 원문 흔적이다).

### 4.6 운영 DB(PRD #ops-db) — U2a

| 표 | 추가 | 뜻 |
| --- | --- | --- |
| `source_doc` | `plan_method` String(16) null | `table_rows`·`sections`·`single`. null이면 아직 계획하지 않음(이 CR 전 문서 포함) |
|  | `plan_version` String(32) null | M5 |
|  | `candidate_count` Integer null |  |
|  | `plan_signals` JSON null | M14 |
|  | `supplier_part_no_withheld` Boolean not null, **DB 기본값(server\_default) false** | M9. DB 기본값이 없으면 기존 행에 열을 더할 때와 `migrate ops-db`(`stores/ops_db_migration.py`가 '없는 NOT NULL 열'을 문제로 본다)에서 막힌다 |
|  | `plan_status` String(16) null(v1.4) | `proposed`(확인 대기)·`confirmed`. null이면 계획 전(이 CR 전 문서 포함). `plan_method`는 `confirmed`일 때만 채운다 |
|  | `plan_proposal` JSON null(v1.4) | 분할안(3.4절 `SplitProposal`)과 확인 뒤의 `decision`. 확인이 필요 없던 문서는 null |
|  | `plan_decided_by` String(64) null(v1.4) | 확인한 사람 이름(표시용, 키 아님) |
|  | `plan_decided_at` String null(v1.4) | 확인 시각(ISO, 다른 시각 열과 같은 형식) |
| `review_task` | `candidate_no` Integer null | 1부터. null이면 계획 전 |
|  | `candidate_block_ids` JSON null | single이면 null(M8) |
|  | `common_block_ids` JSON null |  |
|  | `candidate_label` String(200) null | 화면 표시용 |
| 인덱스 | `uq_review_task_doc_candidate` (`doc_id`, `candidate_no`) unique | null은 여러 개 허용(SQLite·PostgreSQL 공통) |

- Alembic `0003_doc_plan`(PostgreSQL), 기존 SQLite 파일용 `_ADD_COLUMNS`와 인덱스 DDL 표(CLAUDE.md '새 표·열·인덱스는 모델·Alembic·고정 DDL을 함께'). 기존 행은 모두 null·false라 이전 명령이 필요 없다.
- **확인 대기 건너뛰기(v1.4)**: `oldest_uploaded`에 `where(or_(SourceDocRow.plan_status.is_(None), SourceDocRow.plan_status != "proposed"))`를 더한다(NULL은 `!=`에 맞지 않으므로 `is_(None)`을 함께 쓴다). `list_documents`에 선택 필터 `plan_state`(A-11)를 더한다.
- **정렬(v1.2)**: `oldest_uploaded`는 `order_by(SourceDocRow.uploaded_at, ReviewTaskRow.candidate_no.asc().nulls_first(), ReviewTaskRow.review_id)`, `tasks_of_doc`는 `order_by(ReviewTaskRow.candidate_no.asc().nulls_first(), ReviewTaskRow.review_id)`. 기본 NULL 위치가 SQLite(앞)와 PostgreSQL(뒤)에서 다르다(1.3절). `tasks_of_batch`는 (상대 경로, `candidate_no` NULL 먼저, `review_id`)로 바꾼다(Python 정렬이라 NULL을 0으로 본다). **`list_documents`(A-11, v1.3)** 는 `order_by(SourceDocRow.uploaded_at.desc(), ReviewTaskRow.candidate_no.asc().nulls_first(), ReviewTaskRow.review_id.desc())`로 바꾼다. 지금은 `review_id` 내림차순이라 같은 문서 안에서 후보 1이 맨 뒤로 가고 형제 순서가 섞인다.
- `OpsRepo` Protocol:

```python
def doc_plan(self, doc_id: str) -> DocPlanRecord | None: ...
def record_plan(self, doc_id: str, first_review_id: str, plan: DocPlanRecord,
                siblings: Sequence[SiblingTask]) -> bool:
    """확인이 필요 없는 계획(v1.4에서는 single만). plan_status가 비었을 때만 한 트랜잭션으로 쓴다(plan_status=confirmed).
    썼으면 True, 이미 계획·분할안이 있으면 아무것도 쓰지 않고 False."""
def record_proposal(self, doc_id: str, first_review_id: str, proposal: dict[str, Any]) -> bool:
    """v1.4. plan_status가 비었고 후보 1이 processing일 때만, 한 트랜잭션에서 plan_status=proposed·plan_proposal을 쓰고
    후보 1을 processing → uploaded(current_stage null)로 바꾼다. 졌으면 아무것도 쓰지 않고 False."""
def confirm_plan(self, doc_id: str, first_review_id: str, plan: DocPlanRecord, siblings: Sequence[SiblingTask], *,
                 decided_by: str, decision: dict[str, Any]) -> bool:
    """v1.4. plan_status == proposed이고 후보 1이 uploaded일 때만, 한 트랜잭션에서 plan_status=confirmed·계획 열·
    plan_proposal.decision·plan_decided_by/at, 후보 1의 후보 열, 형제 review_task(uploaded)·langsmith_thread를 쓴다.
    졌으면 아무것도 쓰지 않고 False."""
def resolve_doc_id(self, doc_id_or_no: str) -> str | None:
    """v1.4. CLI용(resolve_review_id와 같은 방식)."""
def tasks_of_doc(self, doc_id: str) -> list[ReviewTaskRecord]:
    """후보 번호 순(NULL 먼저, nulls_first 명시), 같으면 review_id 순."""
def task_of_doc(self, doc_id: str) -> ReviewTaskRecord | None:
    """tasks_of_doc의 첫 행(뜻 정리. 계획 전 문서는 지금과 같은 결과)."""
def documents_by_ids(self, doc_ids: list[str], *, part_no: str | None = None) -> list[dict[str, Any]]:
    """v1.3. part_no를 주면 review_task.part_no == part_no인 검토 건(그 품번으로 등록·연결된 건)만 낸다(A-09).
    주지 않으면 지금과 같다(A-33·ontology_views)."""
```

- **A-09 연결 문서(v1.3)**: `views.part_view`가 `documents_by_ids(detail["doc_ids"], part_no=detail["part_no"])`를 부른다. 지금은 후보 5개 문서에서 등록된 부품 하나의 상세에 '검토 rv-…' 줄이 5개 나온다. 이 CR 전 문서는 검토 건이 하나이고 등록·연결되면 `part_no`가 그 품번이라(`service.result_fields`) 결과가 같다.
- **A-33 검토 번호(v1.3)**: `requests.proposal_page`가 `{d["review_id"]: d["review_no"]}`로 붙이고 `r.review_id`로 찾는다(`ontology_views.py:91`과 같다). 지금은 `{doc_id: review_no}`라 같은 문서의 아무 후보 번호가 붙는다.

- `ReviewTaskRecord`·`SourceDocRecord`에 새 열을 더한다.
- **reconcile 검사 15(문서 계획)**: 계획이 있는 문서의 검토 건 수가 `candidate_count`와 다르거나, 후보 번호가 1..N이 아니거나, `plan_method != "single"`인데 `candidate_block_ids`가 빈 검토 건이 있으면 보고한다(`--apply`로 고치지 않는다. 사람이 판단). v1.4: 확인 대기(`proposed`) 문서의 검토 건이 1개가 아니거나 후보 1이 `uploaded`가 아닌 경우, 확인 대기가 `split.confirm_stale_days`(7)일을 넘은 문서(확인을 잊은 문서 목록)도 보고한다.

### 4.6.1 상품 저장소(M15, v1.2) — U2a

- `stores/product_repo.py` `_register`: `ALREADY_REGISTERED`가 맞으면, `r.link`이면 `void_active_in(tx, r.review_id, VOID_LINKED)`를 부른 뒤 `committed`를 돌려준다. dry\_run이면 지금 경로처럼 `Rollback(dry_run)`으로 되돌린다. 신규 등록(`not r.link`)의 재실행은 이미 used라 바꾸지 않는다.
- `stores/memory_product_repo.py` `_register`: 같은 조건에서 예약 void 전환을 `transitions`에 더한다(커밋할 때만 반영되는 기존 방식).
- `ProductRepo.register_part` 설명에 '같은 문서의 다른 검토 건이 먼저 잇은 품번에 연결하는 경우'를 적는다. Cypher(`ALREADY_REGISTERED`·`LINK_SOURCE_DOC`)는 그대로다.

### 4.7 계약(`contracts.py`) — C0

```python
CandidateSplitMethod = Literal["table_rows", "sections"]   # v1.3. 계약에는 single이 나오지 않는다

class CandidateInfo(ContractModel):
    candidate_no: int
    candidate_count: int                 # 2 이상(v1.3)
    label: str | None
    split_method: CandidateSplitMethod
    common_block_ids: list[str]          # 검토 화면이 공통 블록을 흐리게 그린다(판단 아님)
    supplier_part_no_withheld: bool      # 여러 부품 문서라 협력사 품번(입력값·문서값)을 쓰지 않았다(M9)

class CandidateSummary(ContractModel):
    review_id: str
    review_no: str
    candidate_no: int
    label: str | None
    status: DocStatus
    current_stage: PipelineStage | None
    class_code: str | None
    part_no: str | None

class DocumentView(ContractModel):
    # … 기존 필드 그대로 …
    candidate: CandidateInfo | None = None             # 후보가 2개 이상인 문서만(v1.3). 계획 전·이전 문서·single은 null
    candidates: list[CandidateSummary] = Field(default_factory=list)  # A-03에서만, 후보가 2개 이상일 때만 채운다(목록 A-11은 빈 목록)
    plan_state: Literal["proposed", "confirmed"] | None = None        # v1.4. 문서 계획 상태. proposed면 화면이 '분할 확인 필요'

# v1.4 분할 확인(3.4절)
SplitReasonCode = Literal["multiple_candidates", "multiple_part_tables", "table_and_sections", "hidden_headings",
                          "no_shared_property", "class_rows_without_item_column"]

class SplitReason(ContractModel):
    code: SplitReasonCode
    message: str                         # 서버가 만든 문구(화면은 그리기만)

class SplitCandidateView(ContractModel):
    candidate_no: int
    label: str | None                    # 문서 텍스트다. 화면은 텍스트로만 그린다
    block_ids: list[str]

class SplitOptionView(ContractModel):
    method: CandidateSplitMethod
    candidates: list[SplitCandidateView]
    common_block_ids: list[str]

class SplitProposalView(ContractModel):  # A-36
    doc_id: str
    doc_no: str
    filename: str
    plan_state: Literal["proposed", "confirmed"]
    recommended: Literal["table_rows", "sections", "single"]
    proposal: SplitOptionView | None
    alternative: SplitOptionView | None
    reasons: list[SplitReason]
    blocks: list[BlockView]              # 기존 BlockView 재사용(payload 모양은 그대로)
    allowed: list[Literal["split_proposal", "split_alternative", "no_split"]]   # 서버가 정한 허용 동작
    decision: SplitDecisionRecord | None  # 확인됐으면 무엇을 골랐는지·누가·언제

class SplitDecisionIn(ContractModel):    # A-37 요청
    action: Literal["split", "no_split"]
    use: Literal["proposal", "alternative"] = "proposal"
    exclude: list[int] = Field(default_factory=list, max_length=50)   # 분할안 후보 번호(split.max_candidates와 같은 상한)
    reviewer: Reviewer                   # A-06 등과 같은 타입·검사(contracts.Reviewer)
```

- `SplitDecisionRecord`는 `action`·`use`·`exclude`·`reviewer`·`decided_at`.
- `SplitProposalView`·`SplitDecisionIn`은 `contract_examples.py`에 예시를 더한다(분할안 표 행·섹션·ambiguous single+alternative, 결정 셋).

- `ReviewPayload`·`BlockView`·`ReviewDecisionIn`은 바꾸지 않는다. 저장 payload 모양이 그대로다.
- 버전: 기본값이 있는 필드 추가라 `scripts/check_contract_compat.py`(같은 버전이면 기준 커밋의 예시가 현재 모델을 통과해야 한다)를 통과할 것으로 본다. **통과하면 "5" 유지, 실패하면 "6"으로 올리고 `migrate review-payloads`로 버전 값만 올린다**(CR-003 때와 같은 방식). C0에서 확인해 보고한다.
- `contracts/`·`web/src/contract.gen.ts`는 다시 생성한다.
- **웹 테스트 스텁(v1.3)**: 응답 모델은 serialization 스키마(`json_schema_serialization_defaults_required=True`)라 기본값이 있는 새 필드도 생성된 TS 타입에서 필수다. C0만 머지해도 `pnpm typecheck`가 통과하도록 C0에서 `web/src/test/fetchStub.ts`의 `DocumentView` 스텁에 `candidate: null`·`candidates: []`를 더한다(CR-004 D24와 같은 방식).

### 4.8 웹 API(PRD #web-api) — U3

| ID | 바뀌는 점 |
| --- | --- |
| A-01 | 허용 확장자에 csv(M12). 응답은 지금과 같다(후보 1의 `review_id`, `candidate` null) |
| A-02 | `doc_id`의 검토 건 중 `PROCESSABLE`(`uploaded`·`failed`)인 것을 후보 번호 순으로 **자리가 있는 만큼** `submit_start`한다. 하나도 못 넣었으면 지금처럼 409·429. 응답은 `task_of_doc`의 뷰. **문서 단위 동작이라 화면 버튼 문구를 '이 문서 처리'로 바꾼다. 검토 건 단위 시작 API를 따로 둘지는 팀 결정(10절 Q1)** |
| A-02(v1.4) | 문서가 확인 대기(`plan_state == "proposed"`)면 409 `SPLIT_CONFIRM_REQUIRED`(`details.doc_id`). 작업을 넣지 않는다 |
| A-03 | `task_of_doc`의 뷰 + `candidates`(`tasks_of_doc` 전부) + `plan_state` |
| A-36(v1.4) | `GET /documents/{doc_id}/split` → `SplitProposalView`. 분할안이 없는 문서(확인 없이 진행했거나 계획 전)는 404 `SPLIT_NOT_FOUND`. 운영 DB만 읽는다 |
| A-37(v1.4) | `POST /documents/{doc_id}/split` `SplitDecisionIn` → 200 `DocumentView`(후보 1). `service.confirm_split`을 부르고 `runner.notify()`. 확인 대기가 아니면 409 `SPLIT_NOT_PENDING`, 남은 후보가 2개 미만이면 422 `SPLIT_TOO_FEW`, 없는 후보 번호·고를 수 없는 안이면 422 `INVALID_REQUEST`. 요청 본문 상한은 `api.body_limit`의 기본값 |
| A-04 | `DraftView.document.candidate`가 채워진다(검토 화면 머리 '후보 2/4', 공통 블록 표시) |
| A-09 | 연결 문서는 그 품번으로 등록·연결된 검토 건만(`documents_by_ids(part_no=…)`, v1.3, 4.6절) |
| A-11 | 지금처럼 검토 건마다 한 줄. `candidate`·`plan_state`를 채운다(쪽 단위로 한 번에 읽는다. B2-FIX-B 방식). 정렬에 후보 번호(v1.3, 4.6절). 선택 필터 `plan_state=proposed`(확인 대기 문서만, v1.4) |
| A-21 | 검토 대기 목록도 `requests.documents`를 쓰므로 `candidate`가 채워진다(v1.3. 화면은 5절) |
| A-33 | 검토 번호를 `review_id`로 붙인다(v1.3, 4.6절) |
| A-25 | 블록 줄 범위의 대상 블록을 `task_of_doc` 하나의 payload가 아니라 `tasks_of_doc` 전체 payload 블록의 합집합으로. csv는 `csv_spans`로 줄 범위(3.2.1절 6) |
| A-26 | 묶음 업로드의 항목 허용 형식에 csv(같은 `policy`) |
| A-27 | 형제는 문서 조인으로 자동으로 나온다. 정렬에 후보 번호를 넣는다(4.6절, v1.2). `member_count`는 파일 수라 문서 줄 수와 다를 수 있다(화면 문구는 '파일 N개') |

자동 시작은 확인 대기 문서를 건너뛰는 것 말고는 바꾸지 않는다. 형제는 확인(A-37) 때 `uploaded`로 생기고, A-37이 `runner.notify()`를 불러 바로 들어간다(v1.4. v1.3의 `on_planned` 콜백은 필요 없다. 계획 단계는 형제를 만들지 않는다).

### 4.9 데모·gold — U2b·U3

**다중 후보 gold `.json` 형식(v1.2).** 후보가 하나인 사양서의 `.json`은 지금 형식 그대로다. 다중 후보 사양서는 최상위에 문서 단위 값만 두고, 후보별 기대값을 `candidates`에 둔다.

```json
{
  "source": "spec_09_mixed_table.csv",
  "inputs": {"supplier": "SupplierA", "supplier_part_no": null},
  "plan": {
    "method": "table_rows", "candidate_count": 5,
    "recommended": "table_rows", "reasons": ["multiple_candidates"], "needs_confirmation": true,
    "candidates": [{"candidate_no": 1, "block_ids": ["r3"], "common_block_ids": ["r1"], "label": "…"}]
  },
  "candidates": [
    {"candidate_no": 1, "class_code": "HexBolt", "props": {}, "expected_issue_codes": [],
     "duplicate_of": null, "duplicate_verdict": null, "traps": [], "checkpoints": {}}
  ]
}
```

- 단일 형식의 최상위 키(`class_code`·`props`·`expected_issue_codes`·`duplicate_of`·`duplicate_verdict`·`traps`·`checkpoints`)는 다중 형식에서는 후보 항목 안에만 있다. 두 형식을 섞으면 `check_gold` 오류다.
- `checkpoints.parse.must_contain`의 `block_id`는 그 후보의 parse 결과(자기 + 공통 블록)에 있어야 한다.
- `.llm.json` 형식: 다중 후보 사양서는 `{"candidates": [{"class_mapping": …, "extract": [...]}, …]}`(후보 번호 순). 항목 수는 `.json`의 `candidates` 수와 같아야 한다. 기존 형식(최상위 `class_mapping`·`extract`)은 그대로 읽는다.
- `GoldLLM.from_file(path, candidate_no=None)`: `candidates`가 있으면 그 항목을 쓴다(없는 번호면 `GoldLLMExhausted`).
- `GoldLibrary`: `sha_of_review` 대신 `source_of_review(review_id) -> tuple[str | None, int | None]`(SHA-256, 후보 번호). `context.py`의 `_demo_backend` 한 곳만 바뀜다.
- `tests/gold/conftest.py`: `run_gold`는 `start_run`(후보 1)이 확인 대기(`plan_pending`)로 끝나면 분할안을 gold `plan` 값과 비교한 뒤 `service.confirm_split(ctx, doc_id, SplitDecision("split"), decided_by="gold")`(이대로 나누기, v1.4)를 부르고, 같은 문서의 검토 건(후보 1 포함)을 후보 번호 순으로 `start_document`로 돌리고, 후보별 `GoldRun`을 만든다. **후보마다 `dataclasses.replace(ctx, llm=GoldLLM.from_file(path, candidate_no))`로 LLM을 바꾼다**(v1.2. 지금은 ctx 하나에 `GoldLLM` 하나라 후보들이 응답을 나눠 먹는다). `CallBudget`은 run\_id 단위라 공유해도 된다. 후보가 하나인 사양서는 지금과 같은 경로다.
- **`scripts/check_gold.py`**: `.json`이 단일 형식이면 지금 검사 그대로. 다중 형식이면 ① `plan`의 후보 수·번호(1..N)·블록 id가 겹치지 않는지 ② 후보마다 지금의 `.json` 검사(115\~200행: 클래스가 리프인가, 이슈 코드, 중복 기대값 등)와 `.llm.json` 검사(인용이 원문에 있는가 등)를 돈다. `.llm.json` 키 검사(`:233`)는 '최상위 두 키 또는 `candidates` 하나'로 넓힌다. `tests/gold/test_check_gold.py`에 다중 형식의 통과·실패(두 형식 섞임, 후보 수 불일치) 경우를 더한다.
- **gold 테스트 모듈(v1.3)**: 지금 `tests/gold/test_gold.py:166` `bundle_params`가 모든 사양서의 최상위 `checkpoints`를 읽어, 다중 형식 `.json`이 하나만 있어도 수집 단계에서 KeyError로 gold 테스트 전체가 깨진다. 바꿀 곳:
  - `tests/gold/conftest.py`: `SPECS`(단일 형식)와 `MULTI_SPECS`(다중 형식)를 나눈다. `load_gold`는 그대로, 후보 기대값을 꺼내는 `gold_candidates(stem)`를 더한다
  - `tests/gold/test_gold.py`: `bundle_params`·`test_bundles_and_checkpoints_are_known`·`test_runs_to_first_review`가 다중 형식이면 후보마다 같은 검사를 한다(id `spec_09-c3-dedupe`). `test_gold_files_exist`의 `len(SPECS) == 8`은 '단일 8 + 다중 2'로 바꾼다(**테스트 기대값 변경, 승인 필요**)
  - `tests/gold/test_check_gold.py:32`의 `len(stems) == 8` → 10(같은 승인)
  - `tests/gold/test_checks.py` `gold_shaped_run`: 다중 형식이면 후보 항목으로 꾸민다
  - `scripts/check_gold.py`: `GOLD_KEYS`(정확한 키 목록 비교)에 다중 형식의 키 목록 `GOLD_MULTI_KEYS = ["source", "inputs", "plan", "candidates"]`를 더한다. `source_text`는 csv를 텍스트로 읽으므로 그대로다
  - `scripts/try_llm.py`·`scripts/try_issues.py`(수동 도구): 다중 형식은 건너뛰고 이름을 출력한다
- **`eval/build_dataset.py`**: `gold_examples`가 최상위에 `candidates`가 있는 `.json`을 건너뛴다(평가 target은 문서 하나 = 결과 하나다). 건너뛴 파일 이름을 로그에 남기고, 단위 테스트로 spec\_09·10이 데이터셋에 없음을 고정한다.
- 새 gold 묶음 `plan`(위 `plan` 값과 실제 계획 비교). 기존 묶음(parse·llm·normalize·dedupe)은 다중 후보 사양서에서 후보마다 검사한다.

### 4.10 settings.yaml·config — U2a

```yaml
split:                     # CR-012. 처음 정한 값이고 운영하며 조정한다
  enabled: true            # false면 새로 계획하는 문서를 single로 처리한다(M10)
  max_candidates: 50       # 넘으면 그 문서는 failed(일부만 처리하지 않는다)
  min_header_property_terms: 2   # 부품 목록형 표: 머리글 칸 중 속성 표기에 맞는 칸 수
  label_max_chars: 40      # 후보 표시 이름 길이
  item_name_headers: [품명, 품목, 품목명, 부품명, 자재명, 제품명, Item, Item Name, Description, Part name]  # 품명 칸 머리글 단어(규칙 1 ⓐ·M16, 머리글 찾기). v1.4: 자재명·제품명·Item Name 추가(Q6)
  confirm_stale_days: 7    # v1.4. 확인 대기가 이 날수를 넘으면 reconcile 검사 15가 목록으로 보고한다(동작은 바꾸지 않는다)
```

`config.py`에 `SplitSettings`(`item_name_headers`는 빈 목록 금지, 각 단어는 `normalize_term` 뒤 `MIN_TERM_LENGTH` 이상). 엑셀 파서가 머리글 찾기에 이 목록을 쓰므로 `split.enabled: false`여도 머리글 규칙은 그대로다(블록이 설정에 따라 바뀌지 않게). 다른 키는 바꾸지 않는다(`upload.max_blocks` 300이 csv 행 수 상한 역할도 한다).

## 5. 화면 변경 — U3

- **업로드(`UploadPage`)**: `ALLOWED` 상수(`:7`)와 파일 선택 `accept`(`:227`)에 csv, 안내 문구 'md, txt, xlsx, csv'.
- **문서 현황(`StatusPage`)**: 행에 `candidate`가 있으면 파일 이름 옆에 '후보 2/4 · 육각볼트 M10'. 같은 `doc_id`의 행은 이어서 보인다(정렬은 서버 그대로). **줄 키(`:257`)와 '시작 중' 집합(`:119-131`, `startingIds`)을 `doc_id`에서 `review_id`로 바꾼다**(v1.1). 같은 문서의 후보가 여러 줄이면 React 키가 겹치고, 한 줄의 시작이 형제 줄까지 '시작 중'으로 보이기 때문이다. 처리 버튼은 A-02(문서 단위)를 부르므로 문구는 '이 문서 처리'다.
- **문서 상세(A-03을 쓰는 곳)**: `candidates`가 2개 이상이면 후보 표(번호·표시 이름·상태·클래스·품번)와 각 행의 검토 화면 이동.
- **분할 확인(새 화면 `SplitPage`, `/documents/:docId/split`, v1.4)**: A-36을 그린다.
  - 위: 파일 이름, 확인을 받는 이유(`reasons[].message`), 규칙이 권한 것('부품 5개로 나누기를 권합니다' / '나누지 않기를 권합니다').
  - 가운데: 원문 블록(`blocks`)을 후보별로 묶어 보여 준다. 후보마다 체크박스(기본 체크)와 표시 이름, 공통 블록은 흐린 배경과 '공통' 표시. `alternative`가 있으면 '나눠 보기' 탭으로 그 안을 보여 준다.
  - 아래: `allowed`에 있는 버튼만(이대로 나누기 / 나누지 않기), 결정자 이름(`ReviewerNameField` 재사용). 체크를 푼 후보 번호가 `exclude`다. 남은 후보가 2개 미만이면 버튼을 막지 않고 서버의 422 문구를 그대로 보인다(판단은 서버).
  - 확인 뒤에는 결정 내용(`decision`)을 읽기 전용으로 보이고 문서 현황으로 돌아간다. 블록 텍스트·표시 이름은 텍스트로만 그린다.
- **문서 현황(`StatusPage`) 추가(v1.4)**: `plan_state == "proposed"`인 줄에 '분할 확인 필요' 배지와 '분할 확인' 버튼(→ `SplitPage`). '이 문서 처리' 버튼은 그 줄에 그리지 않는다(A-02가 409). 목록 위에 확인 대기 문서 수(A-11 `plan_state=proposed`의 `total`).
- **검토(`ReviewPage`)**: 머리에 '후보 n/N', 원문 패널에서 `candidate.common_block_ids`의 블록은 흐린 배경과 '공통' 표시. `supplier_part_no_withheld`면 '여러 부품이 든 문서라 협력사 품번(업로드 입력값·문서 표기)으로 중복을 찾지 않았습니다. 속성으로만 비교했습니다'. 모두 서버 값을 그리기만 한다. 후보 표시 이름은 텍스트로만 그린다.
- **검토 대기 목록(`ReviewQueuePage`·`queue/QueueRow.tsx`, v1.3)**: `candidate`가 있으면 파일 이름 옆에 '후보 n/N · 표시 이름'. 담당자가 가장 많이 보는 화면인데 지금은 같은 파일 이름·문서 번호 줄이 여러 개 나와 구분할 수 없다.
- **부품 상세(`PartsPage`)**: 연결 문서 수('N건')와 목록이 그 품번으로 등록된 검토 건만 센다(서버 값, 4.6절). 화면 변경은 없다.
- 모든 화면은 `candidate`가 null이면 후보 표시를 그리지 않는다. 서버가 후보 2개 이상일 때만 채우므로(4.7절) '후보 1/1'은 나오지 않는다(v1.3).
- **묶음 결과(`BatchModal`)**: 형제 줄에 '후보 n/N'. 묶음 개수 문구는 파일 수 기준임을 밝힌다(v1.2).
- 새 UI 라이브러리 없음(web/docs/DESIGN.md 토큰).

## 6. 오류·경합·멱등·보안 검토

### 6.1 신뢰할 수 없는 입력(원칙 16)

- CSV는 크기(`upload.max_bytes`)를 업로드에서, 블록 수(`max_blocks`)를 파서에서 막는다. 칸 수가 아주 많은 행은 `table_row_text`가 칸마다 문자열을 만들 뿐이고 정규식을 쓰지 않는다. `csv.Error`(칸 크기 상한 포함)는 `ParseError`다.
- 구분자 판정은 처음 20개 레코드만 읽는다(후보 4개 × 20레코드).
- 후보 표시 이름은 문서 텍스트다. 저장 전에 제어·서식·양방향 문자를 지우고(v1.2), 화면은 텍스트로만 그리며, 키·경로·판단에 쓰지 않는다.
- 분할안의 `blocks`(v1.4)도 문서 텍스트다. 검토 payload의 블록과 같이 다루고(운영 DB 저장, 화면은 텍스트로만), 확인 화면·CLI 출력 밖에 쓰지 않는다. 결정자 이름은 다른 결정과 같은 `Reviewer` 검사를 거친다.
- A-37은 상태를 바꾸는 POST라 기존 쓰기 요청과 같은 Host·CSRF 가드(BUG-006)와 본문 상한을 지난다.
- 분할은 문서의 지시를 따르지 않는다(텍스트를 표기 일치로만 본다). 프롬프트 직렬화(블록 JSON 배열)는 그대로다.
- A-24로 내려받는 csv는 사용자가 올린 원본 그대로이고 항상 attachment다(새 위험 없음).

### 6.2 실패 정책

| 상황 | 결과 |
| --- | --- |
| 계획 중 파싱 실패·후보 상한 초과 | 그 검토 건 `failed`, 형제 없음. A-02(retry)로 다시 처리하면 다시 계획한다. 상한 초과 문구는 '파일을 나눠 올려 주세요' |
| 분할 확인 대기(v1.4) | 후보 1 `uploaded`, 형제 없음. 자동 시작이 건너뛰고 A-02는 409. 확인하기 전에는 아무것도 처리하지 않는다. 오래되면 reconcile 검사 15가 알린다 |
| 확인 뒤 틀린 것을 앎(v1.4) | 후보를 반려하고 다시 올린다(형제를 만든 뒤의 계획은 바꾸지 않는다). 다시 나누기는 후속 CR(9절) |
| 확인 요청 경쟁(v1.4) | 두 사람이 동시에 확인하면 `confirm_plan` 조건부 갱신에서 하나만 이긴다. 진 쪽은 409 `SPLIT_NOT_PENDING`이고, 화면은 다시 읽은 결정을 보인다 |
| 형제 처리 중 parse가 블록을 못 찾음(M6) | 그 형제만 `failed`(`plan_mismatch` 문구). 다른 후보는 영향 없음 |
| 계획 버전의 스냅샷이 없음 | 지금 parse의 `OntologyVersionNotFound`와 같은 실패 |
| 후보 하나의 반려·클래스 지정 | 그 검토 건에만. 문서·형제는 그대로 |
| 잘못 나눈 문서(v1.2) | 기록된 계획은 바꾸지 않는다(`split.enabled: false`는 새 문서에만). 담당자가 후보를 모두 반려하고 다시 올린다(표를 나누거나 `split.enabled`를 끈 뒤). 계획을 지우는 운영 명령은 후속(9절) |
| 등록 확인 경로의 연결(M15) | `committed` + 이 검토 건의 active 예약 void(linked). 예약이 없으면 아무것도 하지 않는다 |

### 6.3 경합·멱등

멱등은 같은 요청을 여러 번 해도 결과가 한 번 한 것과 같다는 뜻이다.

- 계획은 조건부 갱신 + 고유 인덱스로 한 번만 기록된다(4.3절). 형제의 `review_id`는 ULID라 재계획 시도가 남의 행에 매치되지 않는다(원칙 13). 임대를 잃은 작업자는 `record_plan`·`record_proposal` 앞 fence에서 멈춘다(v1.2·v1.4). `confirm_plan`은 작업이 아니라 요청이 부르므로 fence가 없고, 대신 '후보 1이 `uploaded`'를 같은 트랜잭션에서 확인한다(작업이 쥔 `processing` 중에는 확인되지 않는다).
- 형제 처리는 기존 `claim_review`(조건부 전이)로 들어가므로 자동 시작·A-02·CLI가 겹쳐도 한 번만 시작한다.
- 확인 대기를 기록한 작업이 그 뒤에 죽어 회수되면(v1.4), 후보 1은 이미 `uploaded`라 `enter_recovered` 진입에 지고 작업은 건너뛴다(지금 회수 규칙 그대로). `record_proposal` 전에 죽었으면 후보 1은 `processing`이고 회수된 start 작업이 계획 단계를 다시 지나 분할안을 기록한다(조건부라 한 번만).
- 병렬 작업 스레드(`runner_workers`)에서 후보 처리 순서는 정해지지 않는다. 결과가 순서에 의존하는 규칙을 두지 않는다(그래서 같은 문서 후보끼리 사전 중복 경고를 이번에 넣지 않는다).
- 같은 문서의 같은 부품 두 행은 둘 다 신규로 승인해도 두 번째가 등록 순간 재판정(`:DedupeLock` + `stale`)에서 막힌다. 그 뒤 첫 행 품번에 연결하면 등록 확인 경로로 들어가고, M15가 두 번째의 예약을 푼다(v1.2).
- 형제의 표시 번호(`review_no`)는 계획 트랜잭션 전에 `next_display_no`로 받는다. 조건부 기록에서 진 쪽이 받은 번호는 쓰이지 않아 표시 번호에 빈칸이 생긴다. 표시 번호는 키가 아니므로(원칙 13) 동작에는 영향이 없고, 고유 인덱스(BUG-004)와도 충돌하지 않는다.

### 6.4 비용

- LLM 호출은 후보 하나당 지금 문서 하나와 같다(매핑 1 + 추출 1\~2). 상한 50 후보면 문서 하나에 최대 약 150회. `llm.max_calls_per_invocation`은 실행(run\_id) 단위라 그대로다.
- 파싱은 계획 1회 + 후보마다 parse 1회다. 후보가 하나인 문서도 계획 때 한 번 더 파싱한다(큰 xlsx에서 눈에 띄면 계획 결과의 블록을 재사용하는 것을 후속으로 본다).

## 7. 테스트 계획

### 7.1 단위(`-m "not neo4j"`)

- **CSV 기본**: `utf-8-sig`·`cp949`·세미콜론·탭이 같은 블록을 낸다, 빈 칸이 text에 없다, 칸 수가 섞인 행이 `column_mismatch`에 잡힌다, 머리글 반복 행은 블록이 아니다, NUL 바이트는 `ParseError`, `field_size_limit` 초과는 `ParseError`, 같은 파일 두 번 → 같은 `block_id`
- **CSV 구분자(v1.2)**: '협력사,한빛정밀' 한 줄 뒤 4칸 표 → `,`를 고른다(탭이 이기지 않는다). 구분자가 없는 한 줄 문장 파일 → 레코드마다 text
- **CSV 머리글(v1.2)**: 머리글 앞 키-값 줄 3개(협력사·견적일·담당) → 3개 모두 kv이고 진짜 머리글이 머리글이다. 엑셀이 저장한 CSV(모든 행 뒤 빈 칸 채움)도 같은 블록을 낸다
- **CSV 줄 범위(v1.2)**: 따옴표 안에 줄바꿈이 있는 레코드의 `block_id`는 시작 줄이고 `csv_spans`의 범위는 시작\~끝 줄이다. 뒤 레코드의 id가 밀리지 않는다. `csv_spans`의 투영이 `CsvParser` 블록과 같다
- **CSV 키-값(v1.2)**: 값 있는 열이 2개인 CSV(Item, Specification)가 같은 내용의 엑셀 두 열 시트와 같은 kv·text 블록 텍스트를 낸다(값이 하나인 행은 text)
- **layout 투영**: data/specs·data/samples 전부에서 `layout(path).blocks == parse(path)`
- **숨은 제목(v1.2)**: ① 빈 줄 없이 문장 뒤에 온 `##` 제목 ② 콜론이 있는 `##` 제목(kv) ③ 코드 블록 안 `#` 주석이 각각 `hidden_headings`에 잡히고, 부품 제목이 3개인데 1개가 숨은 문서는 `single` + `ambiguous`다
- **분할**: 섞인 표 → `table_rows`, 섞인 섹션 → `sections`(공통 = 첫 같은 수준 제목 앞), '항목|값|단위' 속성표 → `single`, '개요/치수/재질' 섹션 → `single`, 부품 목록형 표 2개 → `single` + `ambiguous`, 후보 51개 → `ParseError`, `split.enabled: false` → `single`
- **품명 칸(v1.3)**: ① 머리글 `품명|규격|수량|단가` + 데이터 행 3개 → `table_rows` 후보 3개 ② 그중 온톨로지에 없는 부품('스프링와셔') 행도 후보이고 클래스 null(저신뢰) ③ 품명 칸이 빈 행은 공통 블록 ④ '합계' 행은 후보 ⑤ 품명 칸이 없고 클래스 표기 행이 2개 이상인 표 → `single` + `ambiguous` ⑥ '항목|값' 속성표(행 안에 '품명'이 있음) → `single` ⑦ `split.item_name_headers`의 단어를 바꾸면 결과가 바뀐다(코드에 단어가 없다)
- **머리글 찾기(v1.3)**: 메타 줄(`견적번호,Q-1105,견적일,2026-11-05`) + 견적서 머리글 → CSV·엑셀 모두 진짜 머리글을 고르고 메타 줄은 text 블록이다. 엑셀은 블록 id가 셀 위치 그대로다. 품명 칸이 없는 표는 지금 규칙과 같은 블록을 낸다. data/specs·data/samples의 xlsx 전부에서 `parse` 결과가 이 CR 전과 같다(회귀)
- **속성 겹침(v1.3)**: ① `## 볼트 치수`(나사 규격·길이)·`## 볼트 재질 및 표면처리`(재질·표면처리) → `single` + `ambiguous` ② `## 육각볼트 치수`·`## 육각볼트 재질`도 같다 ③ spec\_10(두 섹션 모두 나사 규격) → `sections`
- **제목 범위**: 더 깊은 제목이 그 후보에 속한다, 마지막 후보는 문서 끝까지, 후보 제목 뒤 얕은 제목이 다시 나오면 `single` + `ambiguous`
- **표시 이름(v1.2)**: 양방향 제어 문자·영폭 문자가 든 첫 텍스트 → 지워진 이름, 40자로 자름
- **회귀(분할)**: data/specs·data/samples의 모든 문서가 `single`이다(1.3절의 시험을 테스트로 고정)
- **계획**: `record_plan` 조건부(두 번 불러도 행 수 같음), 형제는 `uploaded`, `oldest_uploaded`가 같은 문서 안에서 후보 번호 순(계획 전 행이 먼저), 계획 실패 시 형제 없음·후보 1 `failed`, 후보 2개 이상이면 그래프 입력의 `supplier_part_no`가 None이고 `supplier_part_no_withheld`, fence가 `LeaseLost`를 내면 계획을 쓰지 않는다(v1.2)
- **협력사 품번(M9)**: 여러 부품 문서에서 ① 공통 블록에 'Supplier P/N'이 있고 그 품번이 시드 협력사 품번과 같아도 어느 후보에도 `via=supplier_part_no` 후보가 없다 ② 행마다 품번 열이 있어도 `doc_supplier_part_no`가 None ③ `supplier_part_mismatch`·`supplier_unknown`이 나지 않는다 ④ 승인해도 `:SupplierPart`를 쓰지 않는다. 후보가 하나인 문서는 spec\_05 gold가 지금 동작을 그대로 지킨다
- **등록 확인 경로(M15, v1.2)**: `InMemoryProductRepo`에서 ① 검토 건 A가 `(doc, P1)`을 잇는다 ② 같은 문서의 검토 건 B가 P2를 예약한 뒤 P1에 연결 등록한다 ③ 결과는 `committed`이고 P2 예약은 void(linked)다. 같은 검사를 `tests/integration`(Neo4j)에도 둔다. 진짜 재실행(같은 검토 건 두 번)은 지금과 같은 결과다. dry\_run이면 예약이 바뀌지 않는다
- **parse**: 입력 버전이 있으면 그 버전을 고정, `candidate_block_ids`로 거르고 원문 순서 유지, 없는 id면 `ParseError`
- **map\_class**: 공통 블록에만 두 클래스 표기가 있을 때 `direct_term`·정렬은 자기 블록 기준, 인용은 공통 블록의 것도 유효, 공통 블록이 없으면 지금과 같은 값(파라미터 표)
- **CSV 보관(v1.3)**: `doc_key(ulid, "csv")`가 통과하고, csv 원본이 reconcile 10c의 `keys()`에 나온다. `source_kind_of`가 csv를 `text`로 본다
- **문서 = 검토 건 전제(v1.3)**: A-09 연결 문서가 그 품번의 검토 건만 낸다(후보 3개 문서, 하나만 등록), A-33 검토 번호가 후보 자기 번호다, A-11이 같은 문서 안에서 후보 번호 순이다, 후보가 하나인 문서는 `candidate`가 null이다
- **API**(TestClient, 동기 실행기): A-01 csv 201, A-02가 처리 가능한 형제를 자리만큼 넣음, A-03 `candidates`, A-11 `candidate`, A-25 합집합·csv 줄 범위, A-27 후보 번호 순
- **reconcile 검사 15**: 형제 행이 빠진 문서, 후보 번호 빈틈
- **자동 시작**: 확인이 만든 형제가 `feed_once`로 후보 번호 순으로 들어간다. 확인 대기 문서의 후보 1은 `feed_once`가 꺼내지 않는다(v1.4)
- **분할 확인(v1.4)**: ① 후보 2개 이상 → 작업이 `plan_pending`으로 끝나고 후보 1 `uploaded`·`plan_status=proposed`·형제 없음 ② `single` + `ambiguous`도 확인 대기, 애매함 없는 `single`은 확인 없이 그래프로 ③ `split` 확정 → 형제 `uploaded`, 후보 1의 후보 열, 결정 기록 ④ `exclude`한 후보의 블록이 모든 후보의 `common_block_ids`에 들어가고 번호가 1..N으로 다시 매겨진다 ⑤ 남은 후보 1개 → `SplitTooFew` ⑥ `no_split` → `single`, 후보 1의 그래프 입력이 지금과 같다 ⑦ `use="alternative"`로 규칙이 물러난 안을 고를 수 있다 ⑧ 두 번 확인 → 두 번째는 False(행 수 같음) ⑨ 후보 1이 `processing`이면 확인되지 않는다 ⑩ fence가 `LeaseLost`면 분할안을 쓰지 않는다 ⑪ 확인 뒤 후보 1의 작업은 계획 단계를 그대로 지나 그래프를 돈다 ⑫ `split.py`의 `decide`는 순수 함수 표 테스트(행 빼기·섹션 빼기·안 고르기)
- **CLI(v1.4)**: `registry run`이 확인 대기면 분할안을 출력하고 0으로 끝난다, `registry split show`·`split confirm --exclude 3 --run`이 후보를 차례로 처리한다, `doc_no`로 찾는다
- **gold 도구(v1.2)**: `check_gold`가 다중 형식을 통과시키고, 두 형식이 섞인 `.json`·후보 수가 다른 `.llm.json`을 거부한다. `build_dataset`이 spec\_09·10을 건너뛴다

### 7.2 gold

- 새 사양서 둘(D1: 온톨로지를 만들지 않은 팀원이 쓴다). gold `.json`은 4.9절의 다중 형식이다
  - `spec_09_mixed_table.csv`: 머리글 앞 협력사 줄과 견적번호 메타 줄(머리글과 칸 수가 같다, v1.3), 머리글은 `품명`을 포함하고 속성 표기는 1개 이하(v1.3: 품명 칸 판정을 검사), 부품 행 5개(서로 다른 육각볼트 2, 1행과 같은 값의 육각볼트 1, 육각플랜지볼트 1, 온톨로지에 없는 부품 1), 품명 칸이 빈 비고 행 1개. 기대: `table_rows` 후보 5개, 메타 줄·비고 행은 공통 블록, 마지막 후보는 클래스 null → 저신뢰 매핑 경로(A-17 제안 가능). 1행을 신규 등록한 뒤 반복 행을 신규로 승인하면 `stale` → dedupe → confirmed → 1행 품번에 연결 승인으로 `registered`(Step 8 테스트 방식). **그 뒤 반복 행 검토 건의 active 예약이 없다(M15, v1.2)**
  - `spec_10_mixed_sections.md`: 첫 제목 앞 공통 문단(협력사, '전 품목 재질 SUS304', 두 클래스 표기를 모두 포함), `##` 제목 2개(육각볼트, 육각플랜지볼트). 제목 앞에는 빈 줄을 둔다(숨은 제목 없음). 기대: 분할안 `sections` 후보 2개(확인 대기, v1.4), 이대로 나누기 뒤 각 후보의 `class_signals.competing`이 비고 재질은 공통 블록 근거로 SUS304
- 기존 8건의 gold 파일은 바꾸지 않는다. `uv run pytest -q tests/gold`가 그대로 통과해야 한다(사양서 수 단언만 4.9절대로 바뀐다)

### 7.3 웹(vitest)

- 후보가 있는 행의 표시(문서 현황·검토 대기 목록, v1.3), `candidate`가 null이면 후보 표시 없음, 같은 문서 여러 줄의 키·'시작 중'이 줄마다 따로임, 문서 상세의 후보 표, 검토 화면의 '후보 n/N'·공통 블록·협력사 품번 안내, csv 업로드 선택

### 7.4 완료 기준

- `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`, `uv run pytest -q -m postgres tests/postgres`(Alembic 0003, **`nulls_first` 정렬**), `pnpm --dir web typecheck lint test build`
- 데모 백엔드에서 spec\_09·spec\_10을 올리면 '분할 확인 필요'가 뜨고, 확인 화면에서 이대로 나누기를 누르면 후보마다 검토 화면이 gold와 같다(v1.4). spec\_01\~08은 확인 없이 처리되고 웹 흐름(Step 10 완료 기준)이 그대로다
- spec\_09 등록 시나리오를 끝낸 뒤 `registry reconcile`의 예약 검사 1\~5 어긋남이 0건이다(v1.2)

## 8. 구현 단위

| 단위 | 내용 | 먼저 끝낼 것 |
| --- | --- | --- |
| C0 계약 | `CandidateInfo`·`CandidateSummary`·`DocumentView` 두 필드, 계약 내보내기·웹 타입 생성, **웹 테스트 스텁 `fetchStub.ts`(v1.3)**, 호환 스크립트 결과 보고(4.7절) | 없음 |
| U1 파서·업로드 | `parsing/csv.py`(3.2.1절, `csv_spans`·품명 머리글 포함), `layout`·`DocLayout`(`hidden_headings`·`item_col` 포함)·`split_layout`, **엑셀 표 시트 머리글 규칙(v1.3)**, csv 확장자 전체 목록(4.4절, **`KEY_PATTERN`** 포함), A-25 csv 줄 범위 | 없음(C0와 병렬). 품명 단어는 settings라 U2a의 `SplitSettings`를 먼저 둔다 |
| U2a 계획·저장소 | `split.py`(숨은 제목 규칙·**품명 칸·속성 겹침(v1.3)**·표시 이름 정리 포함), **`documents_by_ids(part_no)`·`list_documents` 정렬(v1.3)**, 스냅샷 읽기 함수 둘, settings `split`, 운영 DB 열·인덱스(모델·Alembic 0003·`_ADD_COLUMNS`), `OpsRepo` 셋(`nulls_first`), `tasks_of_batch` 정렬, `service.plan_document`(fence)와 `_drive(prepare)`(v1.4: 확인 필요 판단 전까지. 확인 대기 길은 U2c), reconcile 검사 15, **상품 저장소 M15(두 구현)** | U1 |
| U2b 노드·gold | State 입력 셋, parse·map\_class 변경, extract의 협력사 품번 한 줄(M9), `GoldLLM`·`GoldLibrary` 후보, gold 실행 환경(후보마다 LLM 교체), **gold `.json` 다중 형식**, `check_gold.py`, **gold 테스트 모듈 다중 형식(v1.3, 4.9절)**, `eval/build_dataset.py` 건너뛰기, spec\_09·10과 gold 파일, `plan` 묶음 | U2a |
| U2c 분할 확인(v1.4) | `split.propose`·`needs_confirmation`·`decide`, `service.confirm_split`과 `plan_document`의 확인 대기 길(`PlanPending`, `_drive`의 처리), `OpsRepo.record_proposal`·`confirm_plan`·`resolve_doc_id`, `oldest_uploaded` 건너뛰기, reconcile 검사 15 확장, CLI `registry split show`·`split confirm`과 `run`의 출력, gold 실행 환경의 확인 단계 | U2a(U2b와 병렬. gold 확인 단계는 U2b와 맞춘다) |
| U3 웹 API·화면 | A-01·A-02(409)·A-03·A-04·A-09·A-11(필터)·A-21·A-25·A-26·A-27·A-33·**A-36·A-37(v1.4)**, `views.py`의 `candidate`(후보 2개 이상만)·`candidates`·`plan_state`, 화면 7곳(문서 현황 줄 키 `review_id`·확인 배지, **분할 확인 화면**, 검토 대기 목록, 묶음 결과 포함), 데모 백엔드 | C0, U2c |
| U4 문서 | PRD(맨 앞 'CR-012 변경', 1절 범위 표 '입력', #state, #nodes parse·map\_class, #web-api A-01·A-02·A-03·A-11·A-25·A-27, #ops-db, #runtime 검사 15, #gold 다중 형식, 등록 순서 2의 연결 예약 처리, 엑셀 표 머리글 규칙·품명 칸(v1.3), **분할 확인 단계·A-36·A-37·CLI split(v1.4)**), DECISIONS 'CR-012' 절, CLAUDE.md '명령어'의 확장자 문구 | 나머지 전부 |

같은 파일을 여러 단위가 고치는 곳: `service.py`(U2a 계획·입력, U2c 확인 대기 길·`confirm_split`. U3는 손대지 않음), `contracts.py`(C0만. A-36·A-37 모델도 C0), `api/requests.py`·`api/views.py`(U3만), `parsing/base.py`(U1만), `stores/ops_repo.py`(U2a, U2c는 확인 메서드만), `cli.py`(U2a는 손대지 않음, U2c).

## 9. 남은 위험·후속

| 항목 | 내용 | 다음 조치 |
| --- | --- | --- |
| 줄글 다중 부품 문서 | 표·제목이 없으면 `single`로 남는다 | `plan_signals.ambiguous`·후보 크기 편차가 쌓이면 LLM 분할 보조(블록 id 범위만 제안, 코드가 원문으로 묶고 빠짐·겹침 검사, 실패 시 single)를 별도 CR로. 원칙 3 변경이 먼저다 |
| 같은 문서 후보끼리 사전 경고 | 등록 전에는 서로를 모른다 | 기존 `stale`·재확인 힌트로 마스터는 안전(연결 뒤 예약은 M15). 경고가 필요하면 `OpsRepo`에 형제 정규화 값 조회를 더하는 후속 CR('검토 대기 화면을 열 때 계산' 권장) |
| 분할 오판 | 부품 목록형 판정이 실제 협력사 문서에서 틀릴 수 있다 | `split.enabled`로 새 문서는 즉시 끄기, `plan_signals`로 오판 사례 수집, 실제 양식이 모이면 `min_header_property_terms`·`item_name_headers` 보정(승인 필요) |
| '합계'·'소계'·'비고' 후보(v1.3, v1.4 갱신) | 분할안에 후보로 나온다 | 확인 화면에서 뺀다(M17). 매번 빼는 단어가 보이면 확인 기록으로 '기본 체크 해제' 목록을 후속으로 검토한다 |
| 품명 칸이 없는 견적서(v1.3) | 머리글에 품명 단어도 속성 표기 2개도 없으면 나뉘지 않는다 | 클래스 표기 행이 2개 이상이면 `ambiguous`로 남으므로(규칙 1) 그 사례로 `item_name_headers`를 보정한다 |
| 속성 겹침 오판(v1.3) | 부품 하나짜리 사양서인데 두 섹션이 같은 속성을 함께 말하면(예: 재질 섹션과 표면처리 섹션 모두 '재질') 나뉜다 | `plan_signals`에 섹션별 속성 집합을 남겨 사례를 모은다. 필요하면 '겹치는 속성 비율' 기준을 승인 받아 넣는다 |
| 엑셀 머리글 규칙 변경(v1.3) | 이 CR 전에 올린 xlsx 중 메타 줄이 있는 표는, thread 없이 다시 처리하면 블록 텍스트가 바뀐다(블록 id는 같다) | 그런 문서는 지금도 이름표가 틀려 있었다. 진행 중인 thread는 다시 파싱하지 않으므로 영향이 없다 |
| 참고 치수표 오분할(v1.2) | 부품 하나짜리 사양서에 '호칭 \| 이면폭 \| 머리 높이 / M8·M10·M12' 같은 참고표가 있으면 부품 목록형으로 보고 나눈다 | `plan_signals`의 '공통 블록의 속성 kv 수'를 모은다(M14). 사례가 모이면 '공통 블록에 속성 kv가 N개 이상이면 `ambiguous` → single' 규칙을 승인 받아 넣는다 |
| 잘못 나눈 문서 되돌리기(v1.2, v1.4 갱신) | 확인 단계가 형제를 만들기 전에 막는다. 확인을 잘못 누른 경우만 남는다 | 운영 명령 `registry replan <doc>`(모든 후보가 등록 전·처리 중 아님일 때만, 형제 행·thread·예약 정리 포함)을 후속 CR로. 사례가 생기면 |
| **후속 CR: LLM 분할 보조(v1.4)** | 표·제목이 없는 줄글 문서, 규칙이 `ambiguous`로 남긴 문서 | LLM이 분할안(`SplitProposal`)을 채우고 같은 확인 단계를 지난다. 코드가 빠짐·겹침·없는 블록 id를 검사하고 실패하면 규칙의 분할안을 쓴다. 원칙 3 변경(계획 단계에서 LLM 호출) 승인이 먼저다. 근거 자료는 확인 기록(`plan_proposal.decision`: 규칙 안을 고친 사례) |
| **후속 CR: 확인 화면 2차(v1.4)** | 1차는 '빼기'뿐이다 | 후보 합치기, 경계 옮기기, 공통 블록을 후보로 올리기. 1차의 확인 기록에서 '빼기로 부족했던' 사례가 나오면 |
| **후속 CR: 확인 생략(v1.4)** | 여러 부품 문서는 항상 확인한다 | 확인 기록에서 '늘 그대로 눌렀다'는 패턴(예: 품명 칸이 분명한 표)이 보이면 그 경우만 자동 확정하는 settings를 승인 받아 넣는다 |
| 평가 | LangSmith 데이터셋은 문서 = 예시 1건 전제다. 이번에는 다중 후보 gold를 건너뛴다(4.9절) | 후보별 예시로 넓히는 것은 평가 후속 |
| 여러 부품 문서의 협력사 품번 | M9로 행마다 품번 열이 있는 카탈로그의 품번도 버린다. 그 문서의 부품은 속성으로만 중복을 찾고, 등록해도 협력사 품번이 마스터에 연결되지 않는다 | **구매처 후속 CR**: ① 근거 블록이 자기 행일 때만 문서 품번을 쓰는 규칙(M9 대안 ⓑ) ② 부품 상세에서 구매처 직접 추가 ③ 구매 정보 칸(단가·납기 등)을 함께 설계 |
| 공통 블록의 구분 근거 | '전 품목 플랜지형' 같은 공통 문구는 모든 후보에서 플랜지볼트의 구분 근거로 인정된다(M7). 공통 문구가 틀리면 모든 후보가 같이 틀린다 | 형제 근거 게이트는 자기 블록만 보므로 다른 행의 플랜지 지름은 영향이 없다. 오판 사례가 나오면 구분 근거도 자기 블록만 보게 바꾼다 |
| 여러 시트에 나뉜 카탈로그 | 부품 목록형 표가 2개 이상이면 `single`이다(시트마다 품목군이 다른 xlsx) | 머리글이 같은 부품 목록형 표 여러 개를 하나로 보는 규칙을 사례가 모이면 검토 |
| xlsx 구조 신호 | 2단 머리글·값 없는 수식 셀은 이번 신호에 없다 | 파서 내부 정보가 필요하다. 오판 사례가 나오면 추가 |
| 일정 | 발표(PRD '가정' 일정) 전에 넣을지는 이 문서가 정하지 않는다 | 축소안: C0·U1·U2a·U2b·U2c만 넣고 CLI(`registry split confirm`)로 확인 단계까지 시연, U3(웹: A-36·A-37·확인 화면 포함)는 뒤로. M15는 축소안에도 넣는다(spec\_09가 걸린다) |

## 10. 정할 것

| # | 질문 | 이 문서의 기본값 | 바뀌면 |
| --- | --- | --- | --- |
| Q1 | A-02(처리 시작)를 문서 단위로 둘까, 검토 건 단위 시작 API를 따로 둘까 | 문서 단위: 그 문서의 처리 가능한 후보를 자리만큼 모두 넣는다. 화면 버튼은 '이 문서 처리'. 자동 시작이 켜져 있어 충분하다고 본다 | 검토 건 단위면 새 API(`POST /drafts/{review_id}/start` 등, 계약·웹 API 표 추가)와 화면의 줄별 버튼 |
| Q2 | 발표 전에 넣을까 | 정하지 않는다(9절 '일정'의 축소안) |  |
| Q3 | 계약 버전 | 호환 검사가 통과하면 "5" 유지(4.7절). 기본값이 있는 필드만 더하므로 통과할 것으로 본다(C0에서 확인) | 실패하면 "6" + `migrate review-payloads` |
| Q4(v1.2) | 클래스 표기가 공통 블록(제목)에만 있는 카탈로그('육각볼트 규격별 단가표')는 모든 행이 `direct_term=false`가 돼 전부 저신뢰 검토로 간다. M7에 예외를 둘까 | M7 그대로(자기 블록만). 저신뢰는 사람이 보는 안전한 쪽이다 | 예외 채택: 자기 블록에 클래스 표기가 하나도 없고 공통 블록에 리프 클래스 표기가 정확히 하나면, 그 표기로 정렬·`direct_term`을 계산한다. map\_class 테스트와 spec\_09 기대값이 바뀐다 |
| Q5(v1.3) | 같은 수준의 '비고'·'공통 사항' 같은 제목은 후보로 둘까, 공통 블록으로 볼까 | **결정(v1.4, 11/05)**: 분할안에는 후보로 두고, 확인 화면에서 빼면 그 블록이 모든 후보의 공통 블록이 된다. settings 목록(`split.common_section_headings`)은 두지 않는다 | — |
| Q6(v1.3) | `split.item_name_headers`에 더 넣을 단어가 있는가 | **결정(v1.4, 11/05)**: 자재명·제품명·Item Name을 더한다. '규격'·'품번'·'Part No.'·'Material'은 넣지 않는다(치수·번호·재질 칸인 경우가 많다) | 목록만 바뀐다(코드 변경 없음) |

## 부록 A. 11/05 PRD 수정안 초안(v0.4, 코드 보기 전)과 달라진 점

레포 코드를 읽기 전에 PRD v0.3.7만 보고 쓴 초안(`parts-registry-PRD-v0.4-multi-candidate-proposal.md`)과의 차이다. 이 CR이 그 초안을 대신한다.

| 초안 | 이 CR | 바꾼 이유 |
| --- | --- | --- |
| 문서 그래프(parse → split\_candidates)를 새로 두고, 후보 그래프는 map\_class부터 | 그래프는 그대로(노드 10개). 분할은 서비스의 계획 함수, 후보마다 같은 그래프가 parse부터 돈다 | 레포는 작업 큐·임대·재처리·자동 시작이 모두 '검토 건 = 그래프 thread' 전제다 |
| 업로드 때 검토 건을 만들지 않는다 | 업로드 때 만든 검토 건이 후보 1이 된다 | A-01 응답·자동 시작(`oldest_uploaded`)·묶음 업로드가 업로드 때의 검토 건에 기대고 있다 |
| 이슈 코드 3개(`supplier_part_no_ignored`·`duplicate_in_document`·`parse_suspect`) | 이슈 코드 없음. 협력사 품번 보류는 `DocumentView` 서버 값, 품질 신호는 기록만, 문서 안 중복은 후속 | 이슈 등록부·`issue_levels`·gold·무효화 표 영향을 피한다 |
| `Block`에 `section`·`table` 필드 추가 | `Block` 불변, 파서 레지스트리의 `layout` | `Block`은 `BlockView`(저장 payload)와 gold에 그대로 나간다 |
| 제목 규칙 '블록이 있는 가장 얕은 수준' | '같은 수준 제목이 2개 이상인 가장 얕은 수준' + 숨은 제목이면 나누지 않음 | 시험에서 문서 제목(`#`) 하나에 걸려 섹션 문서를 못 나눴다. 숨은 제목은 v1.2 |
| CSV 인코딩 `utf-8-sig`·`utf-8`·`cp949`를 settings로 | `text.ENCODINGS` 재사용(코드 상수) | 텍스트 파서와 같은 규칙. `utf-8-sig`가 BOM 없는 UTF-8도 읽는다 |
| 계약은 선택 필드 `BlockView.scope` 추가 | `ReviewPayload` 불변, 공통 블록은 `DocumentView.candidate.common_block_ids` | 레포의 계약은 `contract_version` "5"이고 payload를 바꾸면 저장 payload 이전이 필요하다 |
| Step 11a\~c | 단위 C0·U1·U2a·U2b·U3·U4 | 레포의 CR 구현 방식(계약 단위 먼저, 병렬 단위, 문서 마지막) |

## 부록 B. v1 → v1.1 반영 위치(자체 검토, 2026-11-05)

| # | 검토에서 나온 것 | 반영 | 위치 |
| --- | --- | --- | --- |
| 1 | 공통 블록의 협력사 품번을 모든 후보가 읽어 서로 다른 부품이 같은 기존 품번과 확정 중복이 된다 | 여러 부품 문서는 협력사 품번을 입력값·문서값 모두 쓰지 않는다(사용자 결정 11/05) | 머리, 1.3, 2, M9, 4.3, 4.6, 4.7, 5, 7.1, 9 |
| 2 | 평가 데이터셋이 `data/gold` 전부를 올려 다중 후보 gold로 깨진다 | `build_dataset`이 다중 후보 gold를 건너뛴다 | 1.3, 2, 4.9, 8, 9 |
| 3 | `check_gold.py`가 후보별 `.llm.json` 형식을 거부한다 | 키 검사를 넓히고 후보마다 같은 검사 | 4.9, 8 |
| 4 | 문서 현황 화면의 줄 키·'시작 중'이 `doc_id` 기준 | `review_id` 기준, 버튼 문구 '이 문서 처리' | 5, 8 |
| 5 | 'ULID 발급 순 = 후보 순'이 틀림 | `oldest_uploaded` 정렬에 `candidate_no` | M3, 7.1 |
| 6 | 제목 섹션 후보의 블록 범위 미정 | 다음 같은(또는 얕은) 수준 제목 앞까지, 예상 밖 구조면 single | 3.3, 7.1 |
| 7 | 두 칸 CSV가 엑셀 두 열 시트와 다르게 읽힌다 | 키-값 판정(v1.2에서 엑셀 규칙 그대로로 다시 고침) | M11, 7.1 |
| 8 | A-02가 문서 단위인데 화면은 줄(후보)마다 버튼 | 기본값 유지 + 팀 결정 | 4.8, 10 Q1 |
| 9 | NOT NULL 새 열 | DB 기본값 false | 4.6 |
| 10 | 계획 경쟁에서 진 쪽의 표시 번호 | 빈칸 허용을 명시 | 6.3 |
| 11 | 공통 블록의 구분 근거 | 위험으로 적음 | 9 |

## 부록 C. v1.1 → v1.2 반영 위치(코드 대조 검토, 2026-11-05)

| # | 검토에서 나온 것 | 반영 | 위치 |
| --- | --- | --- | --- |
| 1 | 등록 확인 키 `(doc_id, part_no)` 때문에 같은 문서 다른 후보의 연결 등록이 일찍 끝나 예약이 active로 남는다(`product_repo.py:374`, `memory_product_repo.py:228`). spec\_09가 걸린다 | 연결이면 그 경로에서도 예약 void(linked). 바꾸지 않는 것 목록을 'Cypher·그래프 모델 그대로'로 좁힘 | 머리, 1.2, 1.3, 2, M15, 4.6.1, 6.2, 6.3, 7.1, 7.2, 7.4, 8, 9 |
| 2 | CSV: 없는 구분자가 '가장 일정'해 이긴다. 머리글 앞 키-값 줄 2개 이상·엑셀의 빈 칸 채움에서 첫 줄이 머리글이 된다. 따옴표 안 줄바꿈에서 `r{n}` ≠ n번째 줄. 키-값 기준이 엑셀(열 2개)과 다르다 | 3.2.1절으로 다시 씀: 값 있는 칸 2개 이상 레코드 수로 구분자, 끝 빈 칸을 뗀 칸 수, 최빈 칸 수 첫 레코드가 머리글, 엑셀 키-값 규칙, `r{시작 줄}` + `csv_spans` | 1.3, M11, 3.2.1, M12, 4.4, 4.8 A-25, 7.1 |
| 3 | 제목 줄이 text 블록 중간이나 kv 블록에 숨으면 섹션을 잘못 나눈다(`split_blocks` 직접 실행으로 확인) | 숨은 제목이 있으면 sections 규칙을 쓰지 않는다(`single` + `ambiguous`). `DocLayout.hidden_headings`, 신호 기록 | 1.3, 3.3 규칙 2·3, M13, M14, 4.4, 7.1, 7.2 |
| 4 | gold `.json`의 다중 후보 형식이 없다. `build_dataset`·`check_gold`는 `.json`을 읽는다. `run_gold`의 GoldLLM 하나를 후보들이 나눠 쓴다 | `.json` 다중 형식(`plan` + `candidates`), 후보마다 `replace(ctx, llm=…)`, 검사 범위 확장 | 1.2, 1.3, 머리 '승인', 4.9, 7.1, 7.2, 8 |
| 5 | `candidate_no` NULL 정렬이 SQLite와 PostgreSQL에서 반대 | `nulls_first()` 명시, postgres 테스트 | 1.3, M3, 4.6, 7.4 |
| 6 | 계획 기록 앞 fence가 없다 | `plan_document(fence)`, `record_plan` 직전 호출 | 4.3, 6.3, 7.1 |
| 7 | 평가 target이 `prepare_run` 입력으로 직접 돈다 | `prepare_run`은 계획하지 않고 `start_run`만 `_drive(prepare)` | 4.3 |
| 8 | 후보 표시 이름에 제어·양방향 문자가 들 수 있다 | `display_name`과 같은 기준으로 제거 | 3.3, 6.1, 7.1 |
| 9 | csv 확장자가 적힌 곳 목록에 빠진 곳(`policy._message`, `routes_documents.py:23`, `UploadPage.tsx:7`, `cli.py`, `source_migration.py`) | 전체 목록 | 4.4, 5 |
| 10 | A-27 정렬이 `review_id` 순이라 후보 순서가 섞인다 | 정렬에 `candidate_no` | 4.6, 4.8, 5, 7.1 |
| 11 | 참고 치수표 오분할, 잘못 나눈 문서의 처리 경로, 공통 블록에만 클래스 표기가 있는 카탈로그 | 신호 기록 + 위험, '반려 후 다시 업로드' 명시 + `replan` 후속, 팀 결정 Q4 | M10, M14, 6.2, 9, 10 |

## 부록 D. v1.2 → v1.3 반영 위치(2차 코드 대조 검토·설계 결정, 2026-11-05)

| # | 검토에서 나온 것 | 반영 | 위치 |
| --- | --- | --- | --- |
| 1 | `sources/store.py:20` `KEY_PATTERN`이 `md\|txt\|xlsx` 고정이라 csv 업로드가 보관 단계에서 `InvalidSourceKey`. 안내 문구 넷도 목록에 없다 | csv 확장자 목록에 `KEY_PATTERN`과 문구 넷 추가 | 1.2, 4.4, 7.1, 8 |
| 2 | 부품 하나짜리 사양서의 `## 볼트 치수`·`## 볼트 재질`이 `sections` 후보 2개(조상 클래스 표기가 맞는다) | 속성 겹침 조건: 어떤 속성도 후보 섹션 2개 이상에 함께 나오지 않으면 `single` + `ambiguous` | 1.3, 3.3 규칙 2·3, 7.1, 9 |
| 3 | 같은 수준의 '비고' 제목이 후보가 되고 '전 품목' 내용이 공통 블록이 아니다 | 기본값은 후보로 둔다(빠뜨리지 않는 쪽). 공통 처리는 팀 결정 | 1.3, 3.3 규칙 2, 10 Q5 |
| 4 | 다중 형식 gold가 `test_gold.py` 수집을 깨고, 사양서 수 단언(8)이 바뀐다 | gold 테스트 모듈 변경 목록, 단언 8→10을 승인 목록에 | 머리 '승인', 1.2, 4.9, 7.2, 8 |
| 5 | '문서 = 검토 건' 전제: A-09 연결 문서, A-33 검토 번호, A-11 정렬, 검토 대기 목록 화면 | `documents_by_ids(part_no)`, `review_id`로 번호, `list_documents` 정렬, `QueueRow` 후보 표시 | 머리 '승인', 1.2, 4.6, 4.8, 5, 7.1, 7.3, 8 |
| 6 | 견적서 머리글(`품명\|규격\|수량\|단가`)은 속성 표기가 0~1개라 나뉘지 않는다. 온톨로지에 없는 부품만 있는 표도 나뉘어야 한다(사용자 결정 11/05) | 품명 칸 판정(settings `split.item_name_headers`), 품명 칸에 값이 있는 행은 모두 후보, 빈 행은 공통 블록(M16) | 머리, 1.3, 2, M16, 3.3 규칙 1, 4.4, 4.10, 7.1, 7.2, 9, 10 Q6 |
| 7 | 메타 줄이 머리글이 되어 이름표가 틀린다(CSV·엑셀) | 머리글 = 품명 단어 칸이 있는 첫 행, 없으면 지금 규칙. 엑셀 표 시트도 같은 규칙(승인 필요) | 머리 '승인', 1.2, 1.3, 3.2.1, 4.4, 7.1, 9 |
| 8 | 모든 새 문서에 '후보 1/1'이 보인다 | `candidate`·`candidates`는 후보 2개 이상일 때만. `split_method`에서 `single`을 뺀 타입 | 4.7, 5 |
| 9 | C0만 머지하면 웹 typecheck가 깨진다 | C0에 `fetchStub.ts` 갱신 | 4.7, 8 |
| 10 | M15 빠른 경로의 `linked_part_errors` 누락 | 문제 아님: register 노드가 `committed`의 `data`를 쓰지 않는다. 근거만 적음 | 1.2, M15 |

## 부록 E. v1.3 → v1.4 반영 위치(분할 확인 단계, 2026-11-05)

| # | 결정 | 반영 | 위치 |
| --- | --- | --- | --- |
| 1 | 분할이 '처음 한 번, 사람이 보지 않고, 되돌릴 수 없는' 결정이라 규칙이 계속 는다(구조 문제). 뼈대(후보 = 검토 건, 그래프 밖 계획)는 그대로 둔다 | 분할 확인 단계 M17. 규칙은 분할안을 채운다 | 머리, 1.3, 2, M17, 3.4 |
| 2 | 여러 부품일 수 있는 문서(후보 2개 이상 또는 `ambiguous`)는 **항상** 확인한다. 확실히 하나인 문서는 확인 없이 진행(사용자 결정 11/05) | `needs_confirmation`, `record_proposal`, `PlanPending`, `oldest_uploaded` 건너뛰기, A-02 409 | 3.4, 4.2, 4.3, 4.6, 4.8, 6.2 |
| 3 | 확인 동작 1차: 이대로 나누기 / 나누지 않기 / 후보 빼기(공통 블록으로). 규칙이 물러난 안(`alternative`)도 고를 수 있다 | `split.decide`, `confirm_split`, `confirm_plan`, A-36·A-37, CLI `split show`·`split confirm`, 분할 확인 화면 | 3.3, 3.4, 4.2, 4.3, 4.6, 4.7, 4.8, 5, 7.1, 8 |
| 4 | Q5: '비고' 섹션·'합계' 행은 확인 화면에서 뺀다. settings 목록을 두지 않는다 | Q5 결정, M16 근거 갱신, 위험 표 | M16, 9, 10 |
| 5 | Q6: 품명 칸 단어에 자재명·제품명·Item Name 추가 | settings 예시 | 4.10, 10 |
| 6 | 별도 CR: LLM 분할 보조(원칙 3 변경), 확인 화면 2차, 확인 뒤 다시 나누기, 확인 생략 | 비목표·후속 표 | 2, 9 |
| 7 | 확인 대기 문서를 잊지 않게 | reconcile 검사 15 확장, settings `split.confirm_stale_days`, 문서 현황 배지·개수 | 4.6, 4.10, 5 |
| 8 | 일정 축소안에도 확인 단계(서버·CLI)를 넣는다 | U2c 단위, 축소안 갱신 | 8, 9 |

## 부록 F. 구현 결과와 설계서와의 차이

기준은 모든 구현 단위가 병합된 커밋 `2bcf1eb`(2026-11-06)이고, 아래는 코드를 읽어 확인한 사실만 적었다. 본문(1~10절)은 설계 당시 그대로이므로 둘이 다르면 **코드와 이 부록**이 맞다. 설계서의 `파일:줄`은 11/05 `main` 기준이다. 이 부록에서 확인한 범위에서는 승인된 변경 범위(머리) 밖의 State·Protocol·스키마·의존성 변경이 없다. 계약은 `contract_version` "5"를 유지했다(Q3의 호환 검사 통과).

### F.1 분할 규칙(`src/registry/split/`)

| # | 설계서 | 구현 | 비고 |
| --- | --- | --- | --- |
| 1 | 3.3절 규칙 2: 숨은 제목이 하나라도 있으면 `sections`를 쓰지 않는다. 수준은 '같은 수준 제목 2개 이상인 가장 얕은 수준' | **클래스 표기가 든 같은 수준 제목이 보이는 것으로 2개 이상일 때만** 숨은 제목이 `sections`를 막는다(`hidden_headings`). 그 조건에 닿지 않는 문서(예: 보이는 제목이 1개뿐이고 다른 곳에 숨은 제목이 있는 문서)는 규칙 2가 해당 없음이라 `single`이며 `ambiguous`가 아니다. **수준은 얕은 쪽부터 내려가며 '같은 수준 제목 2개 이상 + 클래스 표기 제목 2개 이상'인 첫 수준**을 고른다(설계서대로면 `# 1. 개요 / # 2. 품목 / ## 육각볼트 / ## 육각플랜지볼트`가 이유 없이 확인 없는 `single`이 된다. 코드 리뷰 지적). 얕은 수준에 클래스 표기 제목이 1개뿐이고 더 깊은 수준에 2개 이상이면 `no_shared_property` + `alternative`로 확인을 받는다 | `split/rules.py` `sections_rule`·`_candidate_headings`. 후보가 될 수 없는 문서까지 확인을 받게 하지 않으려는 구현 판단 |
| 2 | 3.3절 규칙 2: 첫 후보 제목 뒤에 더 얕은 제목이 다시 나오면 나누지 않고 `ambiguous` | 맞는 이유 코드가 없어 **`hidden_headings` 코드와 그 문구로 낸다**. 문구는 '문단 중간에 있는 제목 줄, 또는 더 높은 수준의 제목이 다시 나옴'을 함께 말한다 | 7번째 이유 코드를 더하면 계약 변경이라 하지 않았다(`SplitReasonCode` 여섯 그대로. 11/06 이후 사용자 승인으로 `unclassified_table_rows`가 일곱째로 더해졌다, 아래 7번) |
| 3 | 3.3절 끝: `alternative`는 규칙 3이 `ambiguous`일 때 규칙 1·2가 물러난 분할(부품 목록형이 아닌 표의 클래스 표기 행들, 속성 겹침이 막은 섹션들) | 같은 규칙에 더해 **`table_and_sections`(표와 제목이 모두 나누려 함)일 때 앞 규칙인 표 행 안을 `alternative`로 남긴다**. 확인 화면의 '나눠 보기'가 그 안을 고를 수 있다 | `split/plan.py` `evaluate` |
| 4 | 3.3절: 후보의 표시 이름은 자기 블록 첫 텍스트 | **제목 섹션 후보의 표시 이름은 제목 글자**(`## ` 표시 제외)이고, 표 행 후보는 자기 블록의 첫 텍스트다. 두 경우 모두 제어·서식·양방향 문자를 지우고 `split.label_max_chars`(40)자로 자른다 | gold `spec_10`의 `plan` label도 이에 맞췄다('육각볼트'·'육각플랜지볼트') |
| 5 | 4.2절: `plan_candidates`와 `propose`의 내부 구조는 열려 있음 | 단일 파일 `split.py`가 아니라 **패키지**다: `plan.py`(`propose`·`plan_candidates`·`needs_confirmation`), `rules.py`(`SplitRule` 전략과 `DEFAULT_RULES`), `decision.py`(`decide`), `model.py`(타입과 저장 형식 `to_dict`/`from_dict`, `FORMAT_VERSION`), `reasons.py`(이유 문구 한 곳), `signals.py`(M14). 규칙은 순서 있는 전략 목록이라 후속 규칙(LLM 분할 보조 등)을 같은 모양으로 끼울 수 있다. 공개 이름은 4.2절 그대로다 | 확장성(PLM·ERP 확장 전제) |
| 6 | 3.4절 확인 동작: `no_split`은 '언제나' 가능 | `no_split`에 `exclude`를 주면 `InvalidSplitDecision`(A-37은 422 `INVALID_REQUEST`)이다. 뺄 후보가 없는 동작에 후보를 주는 것은 요청 오류로 본다 | `split/decision.py` |
| 7 | 3.3절 규칙 1·3: 이름 칸을 못 찾은 표는 클래스 표기 행이 2개 이상일 때만 `ambiguous`, 아니면 조용히 `single`. 이유 코드는 여섯 | **규칙 3 `unclassified_table_rule`(11/06, 사용자 결정 '모르면 사람에게 묻는다')**: 품명 칸이 없고(`item_col` 없음), 부품 목록형도 속성표('항목\|값')도 아니며, 데이터 행이 2개(`MIN_TABLE_ROWS`) 이상인 표가 있으면 `single` + `ambiguous` + 새 이유 코드 **`unclassified_table_rows`**(일곱째)이고, 데이터 행마다 후보인 안(`table_rows`)을 `alternative`로 남긴다. `DEFAULT_RULES` 순서는 표 행 → 제목 섹션 → 이 규칙이라 `class_rows_without_item_column`(클래스 표기 행 2개 이상)과 제목 섹션의 판단이 먼저이고, 이 규칙은 그 나머지다. 표가 둘 이상 걸리면 어느 표인지 몰라 `alternative`를 남기지 않고, 후보 수가 `split.max_candidates`를 넘으면 안만 버린다(나누지 않는 안이라 `ParseError`가 아니다). csv·엑셀·md 표는 모두 `layout.tables`로 들어오므로 같은 규칙이다. **측정**(기존 문서 33건 = `data/specs` 8 + `data/samples` 25, 다중 후보 사양서 spec_09·10 제외, 그리고 `tests/fixtures` 문서 4건): 새로 확인 대기가 되는 문서 **0건**(표가 있는 문서는 데이터 행 1개짜리 8건(+ fixtures 1건)과 첫 열이 속성 이름인 속성표 3건뿐이다). 그래서 새 settings 키(임계값)는 두지 않았다. `split.item_name_headers`도 '품명 및 규격'·'품명/규격'·'품목 및 규격'·'자재 품명'·'자재명 및 규격'·'부품명 및 규격'·'Product Name'·'Material Name'·'Part Description'·'Description of goods' 열 개를 더했다(칸 전체 일치 판정이라 목록이 필요하다) | `split/rules.py`, `split/reasons.py`, `contracts.SplitReasonCode`(계약 버전 "5" 유지, 호환 검사 통과), `contract_examples.SplitProposalView.unclassified_table`. 줄글 문서(표·제목 없음)는 규칙으로 알 수 없어 그대로 `single`이다(LLM 분할 보조는 후속) |
| 8 | 3.4절·M17: 후보가 2개 이상이거나 `ambiguous`면 **항상** 사람이 확인한다(사용자 결정 11/05) | **사용자 결정 11/09: 애매함 없이 나뉜 문서는 자동 확정한다**(사람이 일일이 누르는 것이 병목이었다. M17을 바꾸는 승인된 변경이고 승인된 범위는 settings `split.auto_confirm`과 분할 확인 규칙뿐이다). 순수 함수 `split.can_auto_confirm(proposal, cfg)`가 가린다. **조건(코드 상수 `AUTO_CONFIRM_METHODS`·`AUTO_CONFIRM_REASONS`, 설정으로 넓힐 수 없다)**: 권고가 `table_rows`·`sections`이고 분할안(`split`)이 있고 후보가 2개 이상이며, 이유가 **정확히 `multiple_candidates`뿐**이고(`unclassified_table_rows`·`multiple_part_tables`·`table_and_sections`·`hidden_headings`·`no_shared_property`·`class_rows_without_item_column`이 하나라도 섞이면 사람이 본다), `alternative`가 없고(규칙이 물러난 안이 있으면 사람), `signals.ambiguous`가 거짓이고, 후보 수가 `split.auto_confirm.max_candidates`(50) 이하다. **설정(`settings.yaml split.auto_confirm`)은 조이기만 한다**: `enabled`(기본 true, false면 항상 사람이 확인하는 M17 그대로)와 `max_candidates`(1 이상, `split.max_candidates` 이하). **동작**: `planning.plan_document`가 분할안 기록(`record_proposal`) 뒤에 이어서 사람이 누르는 것과 같은 `confirm_split(SplitDecision("split"), decided_by="auto-split v1")`(`planning.AUTO_SPLIT_REVIEWER`)를 부른다. 그래서 조건부 기록(진 쪽은 아무것도 쓰지 않는다)·결정 기록 `{action: split, use: proposal, exclude: [], reviewer: "auto-split v1"}`·`plan_status=confirmed`·형제 `uploaded` 생성이 수동 확인과 같다. 두 쓰기 사이에서 죽거나 임대를 잃으면 문서는 `proposed`로 남아 사람이 확인한다(fail-safe). 사이에 사람이 먼저 확인하면 그 결정을 그대로 둔다. 이 작업은 그래프를 돌리지 않고 끝난다(`PlanPending.auto_confirmed`, `RunResult.plan_auto_confirmed`): 후보 1과 형제는 `uploaded`이고 자동 시작이 후보 번호 순으로 이어 처리한다(작업이 끝날 때 `Runner._loop`이 이미 `notify()`로 자동 시작을 깨운다). 자동 시작이 꺼진 환경은 A-02(후보 번호 순 넣기)나 새 CLI `registry split run <문서>`로 잇는다. 웹 API·계약 변경은 없다: A-36의 `decision.reviewer`가 `auto-split v1`로 나오고 `allowed`는 비며 A-37은 409다 | `split/plan.py` `can_auto_confirm`, `planning.py` `_auto_confirm`, `config.SplitAutoConfirmSettings`, `cli.py` `split run`·`_finish`, `split_report.auto_confirmed_lines`. 판단 위험: `합계`·`비고`처럼 품명 칸에 글자가 있는 행(제목 섹션은 `## 비고` 같은 같은 수준 제목)도 후보라 자동 확정으로 형제가 생긴다. 이후 단계(클래스 미정 → 낮은 신뢰 검토 대기)에서 사람이 반려해야 한다(M16). 자동 확정은 후보 상한(50) 안에서만 일어난다 |
| 9 | 8번의 확장(**사용자 결정 11/09, 같은 날 A9 이후**): 애매한 분할('분할 확인 필요'가 남던 경우)도 사람 대기 없이 넘긴다. 사람이 분할 확인을 일일이 누르는 병목을 없애는 것이 목적이고, 이상한 값·누락·중복 의심은 이후 후보별 검토에서 사람이 본다. 11/05 결정 M17을 더 넓게 바꾸는 것이며 사용자가 직접 승인했다. 승인된 범위는 settings `split.auto_confirm.resolve_ambiguous`(새 키)와 분할 확인 규칙뿐이다 | **규칙의 추천(`proposal.recommended`)을 그대로 따른다.** 순수 함수 `split.auto_decision(proposal, cfg) -> AutoDecision | None`이 `can_auto_confirm`을 포함해 가린다: ① 애매함 없는 분할은 8번 그대로 나눈다 ② 추천이 `table_rows`·`sections`이고 `proposal.split`이 있고 후보가 2개 이상 `auto_confirm.max_candidates` 이하면, 이유가 `multiple_candidates` 하나뿐이 아니고 다른 이유·`alternative`·`ambiguous`가 섞여 있어도 나눈다(`SplitDecision("split", use="proposal")`) ③ 추천이 `single`(규칙이 애매해서 나누지 않음: `unclassified_table_rows`·`multiple_part_tables`·`table_and_sections`·`hidden_headings`·`no_shared_property`·`class_rows_without_item_column`)이면 `SplitDecision("no_split")`, 곧 문서 전체를 후보 1개 `single` 계획으로 진행한다 ④ 나눔 추천인데 후보 수가 `auto_confirm.max_candidates`를 넘으면 `None`(사람이 확인. `split.max_candidates`를 넘으면 기존 그대로 ParseError). **`alternative`는 자동으로 고르지 않는다**(대안을 고르면 참고용 표가 부품 N개로 쪼개질 수 있고, 추천을 따르는 것이 가장 예측 가능하다). `AutoDecision.resolved_ambiguity`가 '애매했는데 넘겼다'를 알린다. **설정**: `resolve_ambiguous`(기본 true, 필수 키)가 false면 애매한 분할은 이전 단계(8번)처럼 사람이 확인하고, `enabled: false`면 모두 사람이 확인한다. **기록**: 결정자는 별도 상수 `planning.AUTO_SPLIT_AMBIGUOUS_REVIEWER`("auto-split v1 (애매함 자동 해소)")이고 결정 기록은 기존 형식 그대로다(`{action, use, exclude, reviewer}`, 계약 변경 없음). `reasons`·`ambiguous` 신호는 `plan_proposal`과 `plan_signals`에 그대로 남아(`decide`가 분할안의 `signals`를 계획에 옮긴다) A-36·CLI `split show`와 이후 자동 등록 정책(CR-NEXT '분할 신호 점검')·감사가 쓴다. `planning._auto_confirm`은 8번과 같은 길(`record_proposal` → `confirm_split` → fence·조건부 쓰기·중단 시 `proposed`)이고 `no_split`이면 `single` 계획이라 후보 열이 비고(M8) 후보 1이 곧바로 이어 처리된다(형제 없음, 자동 시작·`split run`이 8번과 같게 잇는다). `registry run`·`retry`는 '애매했지만(이유: …) …넘겼습니다'를 출력하고 종료 코드 0이다 | `split/plan.py` `auto_decision`·`AutoDecision`, `planning.py` `_auto_confirm`·`AUTO_SPLIT_AMBIGUOUS_REVIEWER`, `config.SplitAutoConfirmSettings.resolve_ambiguous`, `split_report._auto_headline`. 위험: ① 애매한 문서가 `no_split`으로 후보 1개 처리되면 여러 부품이 섞인 값으로 추출될 수 있다(예: 여러 표가 있는 BOM 통합 문서). 이후 검증 이슈·후보별 검토에서 사람이 본다 ② '모든 후보 행에 온톨로지 클래스·속성 표기가 하나 이상 있어야 자동 확정' 같은 오후보 줄이기 조건은 사용자 결정 대기라 넣지 않았다 ③ 11/05 결정 M17을 더 넓게 바꾸는 것이다 |

### F.2 파서와 업로드(`src/registry/parsing/` 등)

| # | 설계서 | 구현 | 비고 |
| --- | --- | --- | --- |
| 1 | 3.2.1절 규칙 5: 머리글 = 품명 단어가 든 칸이 있는 첫 레코드 | **값이 2개 이상이고 칸 수가 표의 칸 수 W 이상인 줄만, 앞쪽 50줄(`HEADER_SEARCH_ROWS`) 안에서 머리글 후보**다(메타 줄 '품목 견적서,Q-1105'·'협력사,Item Supply Co'와 데이터 칸 'Item replaced'가 머리글이 되는 것을 막는다). **품명 단어 일치는 '칸 전체 일치'**다: 정규화한 칸(끝 괄호 보충 `()[]` 제외, 100자 이하)이 `split.item_name_headers` 단어와 같아야 한다. 그래서 '품명 및 규격'·'자재 품명' 같은 칸은 품명 칸이 아니다(그런 양식이 나오면 칸 전체를 `item_name_headers`에 더한다). 엑셀 표 시트·md 표도 같은 판정이다. 판정은 `parsing/header.py` 한 곳(csv·엑셀·md·txt 공용) | `first_item_header`·`ItemMatcher`. 설계서의 '문장 속 포함' 일치는 메타 줄 오인식을 부른다는 리뷰 재현을 받아 좁혔다 |
| 2 | 3.2.1절 규칙 5: W와 칸 수가 다른 데이터 레코드는 `column_mismatch` | **`column_mismatch`는 머리글 칸 수 기준**이다(끝의 빈 칸을 뗀 머리글 칸 수와 다른 데이터 행 수) | `parsing/csv.py` `_table_doc` |
| 2a | 3.2.1절 규칙 5: 품명 단어가 없으면 칸 수가 W인 첫 레코드 | **값이 2개 이상이고 칸 수가 W 이상인 첫 레코드**. 칸 수를 끝 빈 칸을 뗀 길이로 세므로 마지막 열(비고)이 거의 비면 W가 머리글보다 작아져, 설계서대로면 첫 데이터 행이 머리글이 된다(엑셀로 올린 같은 표와 결과가 달라짐) | `parsing/csv.py` `_header_index` |
| 3 | 3.2.1절 규칙 4: 키-값 판정은 엑셀 규칙 그대로(값 있는 열이 정확히 2개) | 그대로 구현했고, 그 귀결을 확인했다: **값 있는 열이 정확히 2개인 csv는 키-값 파일이라 2열 부품 목록 csv는 나뉘지 않는다** | 부품 목록 csv는 값 있는 열이 3개 이상이어야 표로 읽힌다 |
| 4 | 6.1절·4.4절: csv 블록 수는 `max_blocks`가 막는다 | 그에 더해 **csv 레코드 수 상한으로 `upload.max_rows_per_sheet`를 읽는 중에 적용**한다(신뢰할 수 없는 입력, 원칙 16. 새 설정 키 없음). 넘으면 `ParseError` | `read_records` |
| 5 | 3.2.1절 규칙 6·4.8절 A-25: `split_spans`처럼 `(kind, text)` 투영이 `CsvParser` 블록과 같을 때만 줄 범위를 준다 | **payload 블록의 kind·text가 span과 같은 블록에만 줄 범위를 준다**(블록 단위 비교). 읽지 못하면(`ParseError`) 범위를 비운다 | `api/sources.py` `csv_block_locations` |
| 5a | 3.2.1절 규칙 3: 구분자 후보로 읽는다 | 선택되지 않을 후보 구분자로 읽다 난 `csv.Error`(닫히지 않은 따옴표 등)는 그 후보의 점수만 0으로 두고, **고른 구분자로 읽을 때 난 오류만** `ParseError`다. 표 행 텍스트는 행의 칸만 돌고(머리글은 인덱스), 머리글 탐색은 단어·칸 정규화를 한 번씩만 해 입력 크기에 선형이다(원칙 16) | `csv.py` `_score`, `text.py` `table_row_text` |
| 6 | 4.4절: `DocLayout`, `layout(path)` | 레지스트리의 `layout`은 `DocLayoutSource`(`runtime_checkable` Protocol)를 파서가 만족할 때만 부른다. 지원하지 않는 형식은 `ParseError`다. `build_parsers(upload, split)`가 품명 단어를 텍스트·엑셀·csv 파서에 넘긴다 | `parsing/base.py` |

### F.3 계획·저장·정합·API

| # | 설계서 | 구현 | 비고 |
| --- | --- | --- | --- |
| 1 | 4.3절: `plan_document`·`confirm_split`은 `service.py`에 둔다 | **`src/registry/planning.py`**에 있고 `service.py`가 같은 이름으로 다시 내보낸다(`service.plan_document` 등). 호출하는 쪽(API·CLI·gold)은 `service.*`로 부른다. CLI 분할안 출력은 `split_report.py` | `service.py`가 더 커지는 것을 막으려는 분리. `Fence` 타입도 `planning.py`에 있다 |
| 2 | 4.6절: `record_plan(doc_id, first_review_id, plan, siblings)`의 `DocPlanRecord`에 후보 1의 후보 열 자리가 없다 | **`DocPlanRecord`에 후보 1의 후보 열 `first`를 쓰는 필드**를 두었다(`single`이면 없다. 그러면 `candidate_no=1`만 쓴다, M8). **`SiblingTask`는 후보 2..N 전용**이다 | `stores/doc_plan.py` |
| 3 | 3.4절·4.6절: 결정 기록 `plan_proposal.decision`·`plan_decided_by`·`plan_decided_at` | 저장하는 결정은 **`{action, use, exclude, reviewer}`**이고 시각은 **`source_doc.plan_decided_at`**이다(`SplitDecisionRecord.decided_at`은 이 열에서 채운다) | `planning.confirm_split` |
| 4 | 4.6절 reconcile 검사 15 | 15a(검토 건 수 ≠ `candidate_count`)·15b(후보 번호가 1..N이 아님)·15c(`single`이 아닌데 `candidate_block_ids`가 빈 검토 건)·15d(확인 대기 문서의 모양)·15e(확인 대기가 `confirm_stale_days`를 넘음)로 나눈다. **15e는 알림이라 `problems` 수에 넣지 않고** '정보:' 줄로만 보인다. 계획이 있는 문서마다 `tasks_of_doc`을 부르는 N+1이다(Protocol을 더하지 않았다. 문서가 많아지면 집합 질의로 바꾸는 것이 후속) | `stores/plan_audit.py`, `service.reconcile`, CLI `reconcile`의 JSON `doc_plans` |
| 5 | 4.7절: `DocumentView.plan_state` | `source_doc.plan_status`를 그대로 내보낸다. 그래서 **확인 없이 진행한 문서(확실히 하나)도 계획 뒤에는 `"confirmed"`**다(계획 전은 null) | `api/views.py` |
| 6 | 4.8절 A-11: `plan_state=proposed` 필터 | `plan_state` 쿼리는 **`proposed`와 `confirmed` 둘 다** 받는다 | `api/routes_documents.py` |
| 7 | 4.8절 A-02: 자리가 있는 만큼 넣고 하나도 못 넣었으면 409·429 | 구체화: 후보 번호 순으로 `submit_start`하고, 진입에 진 후보(`ReviewBusy`)는 건너뛰어 다음 후보를 보며, 자리가 없으면(`QueueFull`) 뒤 후보도 넣지 않고 멈춘다. **일부라도 넣었으면 202**이고 응답은 후보 번호가 가장 작은 검토 건의 뷰다 | `api/requests.py` `process` |
| 8 | 4.6절: 낡은 파일에 NOT NULL 열 | `migrate ops-db`는 낡은 원본에 없는 NOT NULL 열 중 **DB 기본값(`server_default`)이 있는 것을 그 기본값으로 옮기고** 사전 검사가 막지 않는다(`supplier_part_no_withheld`) | `stores/ops_db_migration.py` |
| 8a | 4.6절: `source_doc.plan_proposal`(전체 블록 사본) | 모든 `SourceDocRecord` 조회(목록·reconcile)에 실리지 않도록 **`SourceDocRecord`에서 키를 빼고 SQLAlchemy 열을 `deferred`로 두었다**. 분할안이 필요한 A-36·`confirm_split`·CLI `split show`는 `OpsRepo.doc_plan(doc_id)`로 읽는다. `plan_decided_by`는 `String(64)`가 아니라 **`String(200)`**(= `REVIEWER_MAX_LEN`)이다(65~200자 이름이 PostgreSQL에서 `value too long`으로 실패하던 문제. `0003_doc_plan`을 직접 고쳤으므로 이미 `0003`을 적용한 개발 DB는 열이 64자로 남는다) | `stores/ops_repo.py`, `0003_doc_plan.py` |
| 9 | 4.6.1절 M15 | Neo4j·메모리 두 구현에서 연결이면 예약을 푼다. `dry_run`이면 예약 전환을 되돌리고 `dry_run` 결과를 낸다 | `product_repo.py`·`memory_product_repo.py` |

### F.4 기존 테스트 기대값의 변경(이유 포함)

기존 gold 파일, `ontology/`, 이슈 코드·계약 예시의 기대값은 바꾸지 않았다. 아래는 이 CR의 결과로 값이 바뀐 기존 테스트의 기대값이다.

| 테스트 | 바뀐 것 | 이유 |
| --- | --- | --- |
| `tests/gold/test_gold.py` | 사양서 수 단언 8 → 단일 8 + 다중 2 | 새 사양서 spec_09·spec_10(머리 '승인'에 포함) |
| `tests/gold/test_check_gold.py` | `len(stems)` 8 → 10 | 같은 이유 |
| `tests/unit/test_parse.py` | `len(SPECS)` 8 → 9 | `spec_10_mixed_sections.md`가 `data/specs`의 md·txt·xlsx 목록에 들어온다(spec_09는 csv라 밖). 새 `test_parse_layout.py`는 처음부터 같은 이유로 9(+ `data/samples` 25)를 기대한다 |
| `tests/unit/test_parse.py::test_graph_records_failed_with_reason` | `graph.get_state(..).next == ("parse",)` → `()` | 계획이 `_drive`의 실패 기록 범위 안에서 **그래프 시작 전에** 파싱 오류를 내므로 체크포인트가 생기지 않는다(검토 건은 여전히 `failed`와 이유를 기록한다) |
| `tests/unit/test_migrations.py`의 G40 규칙 테스트 둘 | `server_default`는 `supplier_part_no_withheld` 하나만 허용 | 행이 있는 표에 NOT NULL 열을 더하는 G40의 유일한 예외(4.6절) |
| `tests/unit/test_upload_batch.py` | 허용 확장자 집합에 `csv` | 업로드 형식 추가(M12) |
| `tests/api_util.py` | 파서 조립에 `settings.split` | `build_parsers(upload, split)`로 넓어졌다 |

### F.5 웹

| # | 설계서 | 구현 |
| --- | --- | --- |
| 1 | 5절 '문서 상세(A-03을 쓰는 곳)': 후보 표 | 그런 화면이 코드에 없어 **검토 화면의 `CandidatePanel`이 A-03을 읽는다**(후보가 있는 문서에서만. 각 행에서 그 후보의 검토 화면으로 간다) |
| 2 | 5절 묶음 결과: 형제 줄에 '후보 n/N', 파일 수 문구 | `BatchModal`에 **묶음 문서 줄 목록을 새로 두었다**(줄마다 상대 경로와 후보 표시). '문서 N건(파일 수 기준)'이고 검토 건 수가 다르면 따로 보인다 |
| 3 | 5절 문서 현황: 확인 대기 문서 수(A-11 `plan_state=proposed`의 `total`) | `StatusPage`가 **첫 로드·새로고침·처리 시작 뒤에 A-11(`plan_state=proposed&size=1`)을 한 번 더 부른다**(2초 갱신 틱에서는 부르지 않는다). 확인 대기 줄은 자동 갱신 대상에서 제외한다(후보 1이 `uploaded`로 남아 있어도 계속 읽지 않는다) |
| 4 | 5절 분할 확인 화면 | `SplitPage`(`/documents/:docId/split`). 판단은 서버 값(`allowed`·`plan_state`·`reasons`·`decision`)만 본다 |

### F.6 바뀌지 않은 것과 후속

- 설계서 9절의 후속 CR 목록은 그대로다: LLM 분할 보조(원칙 3 변경이 먼저), 확인 화면 2차(합치기·경계 옮기기), 확인 뒤 다시 나누기 명령, 구매처(여러 부품 문서의 협력사 품번).
- 이 CR이 새로 만든 후속: reconcile 15의 N+1을 집합 질의로(Protocol 변경이라 승인 필요), 2열 부품 목록 csv를 나눌지는 사례가 나오면 판단.
- 사람이 할 일: 데모 백엔드로 spec_09·spec_10을 올려 분할 확인 화면과 후보별 검토 화면을 눈으로 확인하고, PostgreSQL 운영 DB는 서버를 끈 뒤 `registry migrate schema --apply`로 `0003_doc_plan`을 올린다. push·PR·병합은 사람이 한다.
