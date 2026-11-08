# CR-NEXT 자유 양식 문서의 유동적 처리: 직접 나누기 · LLM 분할 보조 · 한도 예외

## 머리

- 상태: **초안 · 승인 전**(2026-11-06, 11/07 사용자 결정 반영, **2026-11-09 사용자 결정 D1·D2 반영**: 아래 '11/09 사용자 결정'). 이 문서는 설계서이고 코드·테스트·settings·contracts·web·기존 docs를 바꾸지 않았다
- CR 번호: 사용자가 부여한다(파일 이름의 `NEXT`는 그대로 둔다)
- 기준 커밋: `182b0ad`(CR-012 구현·리뷰 반영 문서까지). 문서의 `파일:줄`이 아니라 파일·함수 이름으로 적었다. 코드와 다르면 코드를 따른다. 11/07 개정은 `f9592a4`(KAN-84 브랜치 HEAD)에서 `decision.py`·`nodes/review.py`·`ops_repo.py`를 다시 읽어 반영했다
- 11/07 사용자 결정(이 개정이 반영한 것). 위치는 L14~L18, H9, 부록 1
  1. LLM이 제안·분할한 것에는 출처 태그(`llm_spans`·`llm_suggested`)가 끝까지 따라가고, 후보별 검토 화면에도 'LLM이 나눈 경계' 배지를 보인다(L14·L18). **11/09 유지, 단 조회·표시 전용으로 좁혔다**(승인을 막는 조건이 아니다. D1)
  2. ~~`REVIEW_MODE=auto`(`decision.auto_decide`)에서도 LLM이 나눈 후보는 자동 승인되지 않는다. 코드와 테스트로 못 박고 설정으로 풀 수 없다(L15)~~ **폐기(11/09 사용자 결정)**: LLM이 관여한 결과도 검증을 통과하면 자동 처리한다(D1)
  3. `split.llm.mode: auto`는 `signal`로 이름을 바꿨다(L3). 보류(B와 함께, 11/09)
  4. 사람이 LLM 안을 그대로 눌렀는지·고쳤는지·버렸는지 확인 기록으로 남겨 B-Q2 정확도 기준의 운영 중 실측과 자동 끄기 판단 자료로 쓴다(L16·L17). 보류(B와 함께, 11/09)
  5. ~~원칙 3 새 문구(부록 1)에 'LLM이 제안한 모든 값은 출처 태그를 달고 사람 확인을 거친다'를 명시한다~~ **폐기(11/09 사용자 결정)**: 사람 확인을 문구로 못 박으면 D1(검증을 통과한 LLM 관여 결과의 자동 처리)과 충돌한다. 분할 확인(M17)은 후보 수로 정해진다
- 같이 읽을 문서: `CR-NEXT-auto-register-and-visibility.md`(자동 등록 정책·가치 가시화·추적성·되돌리기). 그 문서의 자동 정책이 이 문서의 출처 태그(L14)를 **기록으로만** 읽는다(게이트 아님, 11/09 D1). 구현 순서는 그 문서가 먼저(G0 → V1 → V2a → 정책+shadow → R1 → 순차 처리자 → live)이고, 이 문서의 A·C가 그다음이며 B(LLM 분할 보조)는 맨 뒤다(6절)
- 원문: 사용자 결정(11/06) "자유 양식 문서를 유동적으로 처리한다". CR-012가 규칙 기반 분할과 사람 확인 단계를 만들었고, 다음 CR은 아래 셋을 함께 설계한다
  - **A. 직접 나누기**: 분할 확인 화면 2차(합치기·경계 옮기기·구간을 골라 새 부품·공통 블록을 후보로 올리기), `single` 문서의 직접 나누기, 확인 뒤 다시 나누기
  - **B. LLM 분할 보조(보류, 11/09 D2)**: 표·제목이 없는 줄글이나 규칙이 `ambiguous`로 남긴 문서에 LLM이 분할안을 채운다. 안은 후보가 2개 이상이므로 규칙 안과 같이 사람 분할 확인을 지난다(M17)
  - **C. 한도 예외**: 용량 한도를 문서별로 풀 수 있게 하되 방어 한도는 풀지 않는다. 후보 상한 초과를 실패 대신 확인 단계로 보낸다
- 기준 문서: CLAUDE.md(원칙 1·3·4·8·9·16), docs/PRD.md(#nodes·#web-api·#ops-db), `CR-012-multi-candidate.md`(부록 F 포함), `CR-003-ontology-agent.md`(제안 흐름)
- 이 문서의 성격: **결정과 구현 계획**이다. 구현하지 않는다. 승인 뒤 6절의 단위를 한 단위씩 구현한다(순서: 자동 등록 CR 뒤, B는 맨 뒤)

### 11/09 사용자 결정(이 개정이 반영한 것)

2026-11-09 사용자가 확정한 결정이다. 기존 서술과 충돌하면 결정이 이긴다. 폐기된 결정·질문·문구는 지우지 않고 **'폐기(11/09 사용자 결정)'**, 미룬 것은 **'보류(11/09)'** 로 표시하고 이유를 한 줄 적었다. 기존 번호(H·L·X·Z)는 그대로다.

| 결정 | 내용 | 반영한 곳 |
| --- | --- | --- |
| D1 | LLM이 관여한 결과도 검증을 통과하면 자동 처리한다. **LLM 관여는 게이트가 아니라 '기록'** 이다. 따라서 'LLM이 나눈 후보는 `REVIEW_MODE=auto`에서도 자동 승인되지 않는다'(`AUTO_BLOCKED_ORIGINS`, L15)는 **폐기**, 'LLM 안은 항상 사람 확인'(L8)은 '분할 확인은 후보 수가 정한다(M17)'로 바뀌고, 후보별 검토 화면의 차단형 서술(L18·8절)은 '출처 태그를 끝까지 남기고 조회·표시만 한다'로 바뀐다. 유지: 후보가 2개 이상이거나 `ambiguous`인 문서는 LLM 여부와 무관하게 항상 사람이 분할을 확인한다(11/05 M17) | L8·L14·L15·L17·L18, 승인표, 8절 |
| D2 | 원칙 변경은 '(나) 자동 승인'만 먼저 한다. '(가) LLM 분할 보조'(= B, 원칙 3 변경)는 **보류**: B와 L1~L18 중 LLM 분할 관련 결정, 원칙 3 새 문구(부록 1)는 설계로 남기고 구현 순서에서 맨 뒤로 뺀다. 새 원칙은 자동 등록 CR의 한 문장 하나뿐이다. A(직접 나누기)·C(한도 예외)는 유지하되 순서는 자동 등록 뒤다 | 3.2절, 6절, 부록 1, 10절 |

**폐기**: L15(`AUTO_BLOCKED_ORIGINS`·`auto_decide(state, *, split_origin)`·`nodes/review.py`의 계획 읽기), 11/07 결정 2·5, 승인표의 `decision.auto_decide`·PRD 8절 행, 옛 Q12·Q13, 8절의 'LLM 유래 후보의 등록' 서술. **보류**: B 전체(L1~L13·L16·L17, B1·B2, `llm_assisted`·`llm_outcome`·프롬프트·gold spec_11~14, 원칙 3 새 문구, 질문 B-Q1~B-Q6). **유지**: A·C 전체, M17 분할 확인, L14·L18의 '기록·표시' 부분(`split_origin` 해석은 A1에서, LLM 배지는 B와 함께).

### 열린 질문 요약(11/09 재정리)

해결·폐기된 질문은 삭제했고, B의 질문은 'B-Q'로 보류 표시했다. 상세는 10절.

| # | 질문 | 이 문서의 기본값 |
| --- | --- | --- |
| Q1 | `single` 문서 직접 나누기 진입 | 다시 나누기(A2)로만 |
| Q2 | 다시 나누기가 기존 검토 건을 끝내는 방법 | 기존 반려 경로, 불가하면 멈추고 다시 묻는다 |
| Q3 | 한도 예외의 부여 주체(천장 값은 측정 뒤: DA1) | 부여는 CLI(운영자)만, 웹은 SSO 뒤 |
| Q4 | 계약 버전 | 호환 검사 통과 시 "5" 유지 |
| Q5 | 실패 문구 개선(C1)을 먼저 따로 반영할지 | C1과 함께 |

**보류(B 재개 때)**: B-Q1 원칙 3 새 문구 승인, B-Q2 켜는 정확도 기준, B-Q3 호출 모드 목표, B-Q4 `signal` 호출 실패 문서, B-Q5 전용 모델 설정, B-Q6 운영 중 실측 신뢰 확보. **데이터·측정 후 결정**: DA1 한도 예외 천장 값, B-Q2의 숫자

### 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것')

| 구분 | 변경 | 단위 |
| --- | --- | --- |
| **원칙 3 문구**(CLAUDE.md) — **보류(11/09 D2)**, B와 함께 | '그래프 밖에서는 온톨로지 제안 서비스만' → 분할 보조(계획 단계)를 더한다. 문구는 부록 1. 원칙 16·'하지 말 것'에도 한 문장씩(부록 1) | B1 |
| 계약(`contracts.py`, 11/07 추가분) — **B 보류(11/09)**: B가 재개될 때 N0에 넣는다 | `CandidateInfo.llm_assisted: bool`(기본 false; 이 후보의 경계가 LLM 안에서 왔는가, 사람이 고쳤어도 true; 배지의 서버 값, L18). `SplitDecisionRecord.llm_outcome`(선택, `accepted`·`edited`·`discarded`, L16). `CandidateSplitMethod`에 `llm_spans`가 들어가므로 배지는 이 값으로도 그린다 | N0 |
| ~~`decision.auto_decide`·PRD 8절 `review_mode` 표(11/07)~~ | **폐기(11/09 사용자 결정, D1)**: LLM이 관여한 결과도 검증을 통과하면 자동 처리한다. `auto_decide`·`nodes/review.py`·PRD 8절 표는 이 CR로 바뀌지 않는다. (11/07 안: `auto_decide(state, *, split_origin)`에 키워드 인자를 더하고 LLM 유래 후보는 `auto_hold`) | ~~B1~~ |
| 계약(`contracts.py`) | `SplitDecisionIn`: `action`에 `"manual"`, 선택 필드 `candidates`·`base`. `SplitDecisionRecord`에 같은 선택 필드. 새 모델 `SplitManualCandidate`·`SplitPreviewIn`·`SplitPreviewView`. `CandidateSplitMethod`에 `manual`(`llm_spans`는 B 보류라 B와 함께). `SplitReasonCode`에 `manual_requested`·`too_many_candidates`(`llm_suggested`는 B와 함께). `SplitAllowed`에 `manual`·`replan`. 새 API A-38(미리보기)·A-39(다시 나누기), 새 오류 코드 `SPLIT_TOO_MANY`. 호환 검사가 통과하면 `contract_version` "5" 유지(Q4) | N0 |
| State | **없음**(그래프 입력·`NODE_WRITES` 그대로. 분할 보조는 그래프 앞 계획 단계다) | — |
| Protocol | 분할 패키지 안의 새 `SplitAdvisor`(전략, **B 보류**). `OpsRepo`: A2에 `reset_plan`, C2에 `grant_limit_exception`·`limits_of_doc`. 기존 `LLM`·`DocParser.parse` 시그니처는 바꾸지 않는다 | B1·A2·C2 |
| 운영 DB 스키마(Alembic) | A2: `source_doc.plan_hold`(bool, NOT NULL 기본 false). C2: 새 표 `doc_limit_exception`. 개정 두 개는 병합 순서대로 번호를 받는다. `plan_method`는 `String(16)`이라 `manual`·`llm_spans`가 들어간다(스키마 변경 없음) | A2·C2 |
| settings.yaml | `split.llm` 절(B, 보류), `upload.exception_ceiling`·`split.max_candidates_ceiling`(C). 값은 부록 2의 후보이고 승인 전에는 확정이 아니다 | B1·C2 |
| 프롬프트 | **보류(B)**: 새 `split_assist.md`(version 1.0.0)와 `versions.lock` 항목 | B1 |
| 테스트 기대값 | `check_gold.py`의 `.llm.json` 키 검사에 선택 키 `split_assist` 허용(**B 보류**). gold 사양서 수 단언(10 → 늘어남, B 보류). 한도 초과 문구를 단언하는 테스트의 기대 문장(C1) | B1·C1 |
| data/gold 새 파일 | **보류(B)**: 줄글 다중 부품 사양서 등(기존 gold는 한 글자도 바꾸지 않는다) | B1 |
| 의존성 | **없음** | — |

### 바꾸지 않는 것

그래프의 노드·간선(노드 10개)·State·이슈 코드·`ReviewPayload`·resume 형식·무효화 표, Neo4j 모델·Cypher, `ontology/`, 기존 gold 기대값, 작업 큐 `Job` 형식·`JobKind`, `DocParser.parse` 시그니처, 업로드 시점 한도(`max_bytes`·`max_name_chars`·`batch.*`)와 `body_limit`.

## 1. 배경과 현재 코드

### 1.1 이슈

CR-012로 표·제목이 있는 문서는 규칙이 나누고 사람이 확인한다. 남은 구멍은 셋이다.

1. 확인 화면 1차는 후보를 '빼기'만 한다. 규칙이 경계를 틀리게 잡으면(두 행이 한 부품, 경계가 한 줄 어긋남) 고칠 수 없어 `나누지 않기` 뒤 반려·재업로드뿐이다. 확인 없이 진행한 `single` 문서는 나중에 여러 부품임을 알아도 방법이 없다
2. 표·제목이 없는 줄글, 규칙이 `hidden_headings`·`multiple_part_tables`로 물러난 문서는 분할안이 아예 없다(`alternative`도 None)
3. 용량 한도(블록·시트·행·후보 수)를 넘은 문서는 `failed`로 끝난다. 정상적으로 큰 문서도 방어 한도와 같은 취급을 받는다. 후보가 51개 이상이면 분할안조차 보지 못한다

### 1.2 현재 코드(읽은 그대로)

| 위치 | 지금 동작 |
| --- | --- |
| `split/model.py` | `SplitDecision(action: split\|no_split, use: proposal\|alternative, exclude)`. `SplitProposal`은 `recommended`(규칙의 판단)·`split`·`alternative`·`reasons`·`blocks`·`signals`. 저장 형식 `FORMAT_VERSION=1`, 모르는 키는 무시. `unowned_block_ids`가 '공통 블록 = 어느 후보도 갖지 않은 블록'의 유일한 계산 |
| `split/decision.py` `decide` | 순수 함수. `no_split`은 `single_candidate`, `split`은 고른 안에서 `exclude`를 빼고 남은 후보를 1..N 다시 매기며 공통 블록을 다시 계산. 남은 후보 2개 미만이면 `SplitTooFew`, 없는 번호·안이면 `InvalidSplitDecision` |
| `split/plan.py` | `evaluate`(규칙 목록에서 처음 맞는 하나), `propose`, `plan_candidates`, `needs_confirmation`(`recommended != single` 또는 `reasons`). `propose`는 순수하고 LLM을 모른다 |
| `split/rules.py` | `SplitRule` Protocol(`(RuleContext) -> RuleOutcome \| None`)과 `DEFAULT_RULES = (table_rows_rule, sections_rule)`. `primary_option`이 후보 수 > `split.max_candidates`면 `ParseError`(문서 전체가 `failed`) |
| `planning.py` `plan_document` | 그래프 앞, `_drive` 안에서 부른다(워커 스레드, 작업 임대 아래). 파싱 → `propose` → 확인 필요면 `record_proposal`, 아니면 `record_plan(single)`. 기록 직전 `fence()`. `confirm_split`은 운영 DB만 읽고 쓴다. 저장하는 결정은 `{action, use, exclude, reviewer}` |
| `api/split_views.py` | A-36 응답은 `plan_proposal`에서 만든다(파일·체크포인터를 읽지 않음). `allowed`는 서버가 정한다(`split_proposal`·`split_alternative`·`no_split`) |
| `web/src/pages/SplitPage.tsx` | 탭(권장 분할·나눠 보기·나누지 않은 문서)과 후보 체크박스. 체크를 푼 후보 번호를 `exclude`로 보낸다. 판단은 서버 값만 본다 |
| `contracts.py` | `SPLIT_EXCLUDE_MAX = 50`(= `split.max_candidates`, 테스트가 비교). `SplitDecisionIn.exclude`의 `max_length`가 이 값 |
| `stores/doc_plan.py` | `PLAN_METHODS = (table_rows, sections, single)`. `source_doc.plan_method`는 `String(16)`. 고유 인덱스 `uq_review_task_doc_candidate (doc_id, candidate_no)`는 `candidate_no`가 NULL인 행을 여러 개 허용 |
| `llm/client.py` | `LLM` Protocol(`with_structured_output`), `invoke_structured`(호출 상한 `CallBudget` 검사, LangSmith metadata에 프롬프트 이름·version), `structured`는 `method="json_schema", strict=True`. `AGENT_PROMPT_NAMES = ("ontology_proposal",)`는 그래프 밖 서비스의 프롬프트(`prompt_versions()`에 넣지 않음)이고 `versions.lock`이 둘 다 잠근다 |
| `llm/render.py` `blocks_json` | 블록을 `[{"block_id","text"}]` JSON 배열로, `<`·`>`·`&`를 `\u` 이스케이프해 직렬화 |
| `proposals/service.py` | 온톨로지 제안: 그래프 밖, 구조화 출력, `CallBudget(max_calls)`, 후처리·검사(`check.py`)를 통과한 것만 draft, `@traceable`, 실패는 닫힌 오류 코드. 결과는 사람이 승인하기 전에는 어디에도 반영하지 않는다. `auto_request: false`(D26: 실측에서 검사 탈락이 있어 품질을 고친 뒤 켠다) |
| `service.py` | `graph.stream(..., context=ctx)`. 실행마다 context를 주입하므로 검토 건별 파생 context를 줄 수 있다 |
| `settings.yaml` | `llm.request_timeout: 60`, `retry.max_attempts: 3`, `queue.lease_seconds: 300`(주석: > 노드 예산 + 여유 + 하트비트 2회), `upload.max_*`, `split.max_candidates: 50` |
| `tests/gold/conftest.py` | 분할 확인 대기로 끝나면 `confirm_split(SplitDecision(action="split"))`로 확인하고 형제를 돌린다. `.llm.json` 키는 `class_mapping`·`extract`만 허용(`scripts/check_gold.py`) |

### 1.3 용량 한도와 방어 한도(코드로 확인한 `ParseError` 지점)

`ParseError`는 한 종류로 모든 거부를 낸다. 호출 지점(`parsing/base.py`·`csv.py`·`excel.py`·`text.py`, `split/rules.py`)을 읽어 둘로 나눴다. **용량 한도**는 정상 문서가 클 때 넘을 수 있는 한도이고, **방어 한도**는 악의적·손상된 파일을 막는 한도다.

| 지점 | 조건 | 분류 | 예외 대상 | 비고 |
| --- | --- | --- | --- | --- |
| `base.py` `_checked` | 블록 수 > `upload.max_blocks` | **용량** | 예 | 하류 영향(LLM 프롬프트 크기) 있음 |
| `excel.py` `_sheet_parts` | 시트의 행 수 > `max_rows_per_sheet` | **용량** | 예 | |
| `csv.py` `read_records` | 레코드 수 > `max_rows_per_sheet` | **용량** | 예 | 읽는 중에 끊어 시간·메모리를 막기도 한다. 예외 값도 천장 안 |
| `excel.py` 시트 수 검사 | 시트 수 > `max_sheets` | **용량** | 예 | |
| `rules.py` `primary_option` | 후보 수 > `split.max_candidates` | **용량** | 예(C1은 확인 단계로, C2는 문서별 천장) | |
| `base.py` `_parser_for` | 파일 크기 > `max_bytes` | 용량이지만 | **아니오** | 업로드 문(A-01 413, `body_limit`)이 먼저 막는다. 파싱 단계에서는 설정이 바뀐 뒤에만 닿는다 |
| `excel.py` `_check_archive` | 압축을 푼 크기 > `max_bytes` | **방어**(압축 폭탄) | 아니오 | 임계값을 `max_bytes`와 공유 |
| `excel.py` `_check_archive`·`check_entries` | ZIP 항목 수·중앙 디렉터리 > `max_zip_entries` | **방어** | 아니오 | 묶음 업로드와 공유 |
| `excel.py` `_check_merged_ranges` | 병합 범위가 덮는 행 > `max_rows_per_sheet`, 칸 > `max_merged_cells` | **방어**(병합 셀 폭탄) | 아니오 | 행 임계값을 용량 한도 `max_rows_per_sheet`와 공유 |
| `excel.py` `NOT_ZIP`·`BAD_MERGE`·열기 실패 | 확장자 위장·손상 | **방어/형식** | 아니오 | |
| `csv.py` `read_csv` | NUL 바이트, `csv.Error`(칸 크기 131072자 초과 포함) | **방어/형식** | 아니오 | |
| `text.py` | 인코딩을 읽지 못함 | 형식 | 아니오 | |
| `base.py` | 지원하지 않는 형식·파일 없음·읽을 내용 없음 | 형식/내부 | 아니오 | |
| `nodes/parse.py` | `PLAN_MISMATCH` | 내부 불일치 | 아니오 | |

두 가지가 구현에서 걸린다. ① **방어 검사가 용량 설정 값을 재사용한다**(병합 행 상한 = `max_rows_per_sheet`, 해제 크기 상한 = `max_bytes`). 예외가 용량 값을 올릴 때 방어 검사가 함께 느슨해지면 안 되므로, 파서가 방어에는 기본 설정(`self.upload`)을, 용량에는 문서별 유효 값(`self.capacity`)을 따로 읽게 고친다(값은 그대로, 동작 보존). ② 지금은 어느 `ParseError`가 용량인지 **코드로 구별할 수 없다**(문구뿐). 용량 지점만 `ParseLimitExceeded(ParseError)`(`limit_key`·`actual`·`limit` 필드)를 내게 한다. 분류표 자체가 이 하위 클래스로 코드에 남는다.

## 2. 목표와 비목표

### 목표

- 규칙이 틀린 분할을 사람이 확인 화면에서 직접 고친다(합치기·경계 옮기기·구간 선택·공통 블록 올리기). 판단·검증은 서버가 하고 화면은 그리기만 한다
- **(보류, 11/09 D2)** 분할안이 없는 줄글·`ambiguous` 문서에 LLM이 분할안을 채운다. LLM 출력은 블록 id 범위뿐이고 코드가 검사하며, 실패하면 규칙의 결과로 돌아간다. 분할이 2개 이상이면 LLM 안이든 규칙 안이든 **항상 사람이 분할을 확인한다**(M17, 자동 확정 없음)
- 확정한 분할을 틀렸다고 알았을 때, 그리고 `single`로 진행한 문서를 여러 부품으로 바꾸고 싶을 때 안전한 조건에서 다시 나눈다
- 정상적으로 큰 문서를 관리자가 문서별로 읽게 하되, 방어 한도는 어떤 경우에도 풀지 않는다. 후보 51개 이상은 실패 대신 확인 단계로 간다
- 모든 직접 수정·LLM 분할안·예외 부여를 기록한다(후속 학습·평가·감사 자료)

### 비목표

- 확인 생략(규칙·LLM 분할안의 자동 확정). 원칙상 만들지 않는다(후보 2개 이상은 M17로 항상 확인)
- 확인 기록으로 규칙·모델을 자동 학습하는 기능(기록과 분석 스크립트는 후속)
- 드래프트 서버 저장(직접 나누기 도중의 편집 상태는 브라우저 메모리에만 둔다)
- 업로드 시점 한도·묶음 한도·방어 한도의 예외
- 인증·SSO 구현(C3의 선행 조건으로만 다룬다)
- 업로드 전 문서의 분할 선택(자동 시작이 켜져 있어 업로드 직후에는 끼어들 수 없다. H5)

## 3. 결정 목록

### 3.1 A. 직접 나누기

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| H1 | **직접 나누기의 결정 형식은 '최종 후보 목록'이다.** `SplitDecisionIn.action`에 `"manual"`을 더하고 `candidates: list[{block_ids, label?}]`와 `base`(`proposal`\|`alternative`\|`single`, 편집을 시작한 안)를 선택 필드로 둔다. 합치기·경계 옮기기·구간 선택·공통 블록 올리기는 모두 '블록이 어느 후보에 속하는가'의 결과로 환원된다 | 연산(합치기, 옮기기) 목록을 보내면 서버가 연산 순서·충돌 의미를 정의해야 하고 재시도 멱등이 어렵다. 최종 분할 하나는 멱등이고(같은 요청 = 같은 결과), 규칙·LLM·사람이 만든 분할이 같은 모양(`CandidatePlan` 목록)이 된다 | 연산 목록; 새 엔드포인트와 새 요청 모델(`SplitDecisionIn` 확장이 기본값 있는 필드 추가라 호환) |
| H2 | **검증과 정규화는 `split/manual.py`의 순수 함수 `normalize_manual(proposal, candidates, cfg)`가 한다.** 규칙: 블록 id는 분할안 `blocks`에 있어야 한다, 한 블록은 한 후보에만(겹침 금지), 후보마다 블록 1개 이상, 후보 2개 이상(미만이면 `SplitTooFew`), 후보 수 ≤ 유효 `max_candidates`(초과 시 `SplitTooMany`). 후보 순서는 각 후보의 첫 블록의 원문 위치로 정하고 1..N을 매기며, 후보 안 블록은 원문 순서로 정렬한다. 어느 후보에도 없는 블록은 공통 블록(`unowned_block_ids`). 연속하지 않는 블록 집합도 허용한다 | 규칙·확인·화면이 같은 '공통 블록' 계산을 쓴다(CR-012 `unowned_block_ids`). 연속성을 강제하면 '끝의 비고를 이 부품에도' 같은 정상 편집을 막는다. 정규화를 서버가 하므로 화면 순서에 결과가 달라지지 않는다 | 연속 구간만 허용(표시 이름 첫 블록 규칙은 그대로 쓸 수 있으나 유연성이 낮다); 블록이 여러 후보에 속하는 '중복 소유'(공통 블록 개념과 충돌) |
| H3 | **`decide(proposal, decision)`을 확장한다.** `SplitDecision`에 `candidates`·`base`를 더하고 `action == "manual"`이면 `normalize_manual` 결과를 `DocPlan(method="manual", …)`으로 돌려준다. 기존 두 동작은 그대로다. 표시 이름은 사람이 준 `label`(범주 C 문자 제거, `label_max_chars` 절단)이 있으면 그것, 없으면 첫 블록 텍스트로 만든다(`candidate_label`) | 원칙 11: 판단은 `decision.py`의 순수 함수. `planning.confirm_split`은 저장·순서만 하고 바뀌지 않는다(`confirm_plan`의 `decision` 인자가 이미 임의 JSON) | 노드·서비스에 판단 |
| H4 | **미리보기 API A-38 `POST /documents/{doc_id}/split/preview`.** 본문 `{candidates, base}`(결정자 없음, 쓰기 없음). 응답 `SplitPreviewView{candidates[번호·표시 이름·block_ids], common_block_ids, problems[{code, message, candidate_no?}], decidable}`. 확인 대기가 아니면 409 `SPLIT_NOT_PENDING` | CLAUDE.md '화면에서 판단하지 않는다'. 화면이 공통 블록과 유효성을 TS로 다시 계산하면 규칙이 두 군데가 된다. 화면은 사용자가 고른 block id 배열만 만들고, 결과·문제·제출 가능 여부는 서버 값만 그린다. 운영 DB의 `plan_proposal` 한 행만 읽는다(파일·체크포인터 없음). POST이지만 상태를 바꾸지 않는다(Host·CSRF 가드는 같은 라우터라 그대로 적용) | 제출해 보고 422로 알기(공통 블록 표시를 못 한다); 화면이 계산 |
| H5 | **`single` 문서의 직접 나누기는 '다시 나누기'(A2)로 연다.** 확인 없이 진행한 `single` 문서는 이미 계획이 확정돼 분할안(블록 사본)이 없다. 업로드 때 '분할 확인 요구' 표시를 두는 대안은 버린다 | 자동 시작이 켜져 있어(`auto_start.enabled: true`) 업로드 직후 문서가 곧 처리돼 끼어들 수 없다. 폼 항목·묶음 규칙·A-01 계약이 늘어난다. 다시 나누기는 '확인 뒤 잘못 나눈 문서'와 같은 경로를 쓴다(H6) | 업로드 옵션(Q1에서 다시 묻는다); 모든 문서에 블록 사본 저장 |
| H6 | **다시 나누기 `registry replan <doc>` / A-39 `POST /documents/{doc_id}/replan`(A2).** 한 트랜잭션에서 ① 문서의 계획 열을 비우고 `plan_hold = true`로 둔다 ② 아직 등록 전인 기존 검토 건을 끝내고 `candidate_no`를 NULL로 풀어 번호를 비운다 ③ 새 후보 1 검토 건(`uploaded`, 새 ULID)을 만든다. 자동 시작이 새 후보 1을 처리하면 계획 단계가 `plan_hold`를 보고 **내용과 상관없이 분할 확인을 받는다**(`reasons`에 `manual_requested`). 확인되면 `plan_hold`가 꺼진다. 허용 조건은 서버가 정해 `allowed`에 `replan`과 이유를 싣는다: 등록된 후보가 없다, 처리 중(`processing`)인 후보가 없다, 품번 예약이 active인 후보가 없다(Neo4j를 읽는 판단이라 서비스가 한다). 작업 중이던 사람 수정(`pending_edits`)이 버려진다는 사실을 화면이 서버 값으로 알린다 | 확인 단계가 있어 형제를 만들기 전에 막으므로 이 경로는 '확정한 뒤 틀림'과 '`single`로 진행한 뒤 여러 부품임을 앎'만 맡는다. `plan_hold`가 있으면 (a) replan, (b) 나중에 `registry split request <doc>` 같은 선확인 요구가 같은 계획 단계를 쓴다. 후보 번호를 NULL로 풀면 고유 인덱스 `(doc_id, candidate_no)`와 부딪치지 않는다(NULL은 여러 개 허용, 0003) | 기존 검토 건을 그대로 두고 새 형제만 추가(번호·공통 블록이 틀린 채 남는다); 문서를 지우고 다시 업로드(출처·`doc_no`·감사 기록이 끊긴다) |
| H7 | **기존 검토 건을 끝내는 방법은 구현 때 확인할 것이 있다.** 설계는 기존 반려 경로(사유 `replanned`)를 쓴다고 가정한다. 반려 경로가 `uploaded`·`failed`처럼 그래프가 멈춘 적 없는 상태에서 쓸 수 없으면 새 종료 상태가 필요하고, 그러면 `DocStatus` 계약·Alembic이 바뀌므로 구현을 멈추고 묻는다(Q2) | 이 저장소의 상태 기계를 읽지 않은 채 정하지 않는다 | 새 상태를 미리 추가 |
| H8 | **확인 기록은 입력을 그대로 남긴다.** `plan_proposal.decision`에 `{action, use, exclude, reviewer, base, candidates:[{block_ids, label}]}`를 저장하고 `SplitDecisionRecord`로 보인다(시각은 `plan_decided_at`). 규칙 안과 최종 안의 차이(합친 수·옮긴 블록 수)는 저장하지 않고 분석 스크립트가 두 JSON으로 계산한다. 계획 방법은 `plan_method = "manual"`. **예외 하나(11/07, L16, B 보류)**: LLM 안을 본 확인에는 닫힌 분류 `llm_outcome`(`accepted`·`edited`·`discarded`) 한 값을 `decision`에 함께 저장한다. 운영 중 지표와 자동 끄기 판단이 매번 두 JSON을 다시 비교하지 않게 하려는 것이고, 값의 뜻이 코드 버전으로 바뀌지 않는 세 갈래라 저장해도 과거 기록을 다시 읽는 데 문제가 없다 | 입력만 남기면 계산 방식이 바뀌어도 과거 기록을 다시 읽을 수 있다. 사람이 고친 분할은 gold·평가 사례의 원료다(B2). 문서 텍스트를 밖으로 내보내는 export는 이 CR이 만들지 않는다(원칙 16) | 파생 요약 저장 |
| H9 | **화면(`SplitPage`)에 '직접 나누기' 모드를 더한다.** 블록 목록에서 줄/체크로 선택 → '선택한 블록으로 새 부품', '선택한 후보 합치기', '선택한 블록을 이웃 후보로', '공통 블록으로 내리기/후보로 올리기'. 이 동작들은 화면 상태의 block id 배열만 바꾼다. 검사(A-38)는 편집이 멈춘 뒤(debounce)와 제출 직전에 부르고, 제출 버튼은 서버 `decidable`·`allowed`만 본다. 편집 상태는 브라우저 메모리에만 둔다(새로 고침하면 사라진다). **화면 요구(11/07, 확인 피로 줄이기, B 보류: LLM 안이 생길 때 같이 구현)**: 분할안이 LLM에서 왔으면 원문 블록 목록 위에 LLM이 나눈 경계를 색으로 칠한다(후보마다 배경색 띠와 후보 번호 표시, 공통 블록은 흐리게, 색만으로 구분하지 않고 번호·텍스트 라벨을 함께 쓴다). 사람이 경계를 옮기면 옮긴 블록에 '고침' 표시를 더해 LLM 안과 달라진 곳만 눈에 띄게 한다. 칠하는 것은 서버가 준 `candidates[].block_ids`·`llm_assisted`뿐이고 화면이 경계를 판단하지 않는다 | 새 UI 라이브러리 없음(디자인 토큰만). 블록 텍스트·표시 이름은 텍스트 노드로만(원칙 16) | 서버 드래프트 저장(경합·정리 규칙이 늘어난다) |

### 3.2 B. LLM 분할 보조 (보류, 11/09 D2)

> **전체 보류(11/09 사용자 결정 D2).** 이 절(L1~L18)은 설계로 남기되 구현 순서에서 맨 뒤로 뺀다. 원칙 3 변경이 필요한 '(가) LLM 분할 보조'는 보류하고 자동 승인 '(나)'만 먼저 한다. 행 앞의 표시: 보류는 **[보류 11/09]**, 폐기는 **[폐기 11/09]**, 서술이 바뀐 것은 **[변경 11/09]**. 11/09 D1에 따라 LLM 관여는 막는 조건이 아니라 기록이다: L8·L14·L18은 '조회·표시만'으로 바뀌었고 L15는 폐기됐다.

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| L1 | **[보류 11/09]** **원칙 3을 바꾼다**(부록 1의 문구). 한 줄로: '그래프 밖에서 LLM을 부르는 곳'에 분할 보조(계획 단계)를 더한다. 분할 보조의 출력은 **블록 id 범위뿐인 제안 데이터**이고, 코드가 검사한 뒤 분할안(`SplitProposal`)에만 쓰며, 사람이 분할 확인에서 확정하기 전에는 검토 건·형제·품번 예약 등 어디에도 반영하지 않는다. 구조는 온톨로지 제안(CR-003)과 같다: 그래프 밖 1회 호출, 구조화 출력, 코드 검사, 사람 승인 전에는 제안 데이터, 판정은 코드. 그래프 안에서 LLM을 부르는 곳은 여전히 `map_class`·`extract`뿐이다 | 승인 없이 구현할 수 없다(CLAUDE.md). 호출 위치가 그래프 앞 `plan_document`(워커 스레드, `_drive` 안)이므로 노드가 아니고 State·`NODE_WRITES`도 바뀌지 않는다. 사람 확인이 반영의 유일한 문(M17)이라 CR-003의 '관리자 적용'과 같은 안전 구조다 | 그래프에 분할 노드를 추가(노드·State·무효화 표가 바뀌고 '후보 하나 = thread' 전제가 깨진다, CR-012 3.1 ⓒ); 자동 확정(원칙 위반) |
| L2 | **[보류 11/09]** **연결 방식은 `SplitAdvisor` 훅이다.** `propose(layout, snapshot, cfg, version, *, rules, advisor=None)`에서 규칙 평가가 끝난 뒤 `advisor.advise(ctx, evaluation) -> SplitOption \| None`을 부른다. 훅이 낸 안은 `alternative`가 비어 있을 때만 `alternative`로 들어간다. `recommended`(규칙의 판단)는 **절대 바꾸지 않는다**. 안의 `method`는 `llm_spans`이고 `reasons`에 `llm_suggested`를 더한다(그래서 `needs_confirmation`이 참이다). LLM 구현은 `split` 패키지 밖(`llm/split_assist.py`)에 있고 `planning._propose`가 `ctx.llm`(기존 `LLM` Protocol)으로 만들어 넘긴다. `split` 패키지는 계속 LLM·네트워크를 모르는 순수 패키지다 | `SplitRule`은 '처음 맞는 규칙 하나가 정한다'(`evaluate`)라서 규칙이 `ambiguous`로 물러난 문서(`hidden_headings`·`multiple_part_tables`)는 뒤 규칙에 닿지 않는다. LLM 규칙을 `DEFAULT_RULES` 끝에 끼우면 정작 도움이 필요한 이 문서들에서 실행되지 않는다. 훅은 평가 결과를 입력으로 받으므로 두 경우(줄글, `ambiguous`)를 모두 다룬다. 새 문서 구조 규칙(PLM 파트 구조표 등)은 계속 `DEFAULT_RULES`에 끼우고, LLM은 그 뒤의 보조 단계다 | `DEFAULT_RULES` 끝에 LLM 규칙(위 이유로 불완전); `evaluate`가 `ambiguous`여도 뒤 규칙을 계속 부르게 바꿈(기존 규칙 의미 변경, 회귀 위험) |
| L3 | **[보류 11/09]** **호출 조건.** 훅은 `recommended == single`이고 `alternative`가 비었을 때만 부른다. 규칙이 나눈 문서와 규칙이 안을 이미 낸 문서에는 부르지 않는다(비용·결정성). `split.llm.mode`: `off`(지금 동작, 초기값) · `ambiguous`(`reasons`가 있는 문서만) · `signal`(`ambiguous` + 줄글 신호; 11/07에 `auto`에서 이름을 바꿨다. 'LLM을 자동으로 부른다'는 뜻이지 '자동 확정'이 아니라 혼동을 막는다. L8·L15). 줄글 신호 = 스냅샷 클래스 표기가 든 서로 다른 블록 수 ≥ `split.llm.min_class_term_blocks` | 모든 `single` 사양서에 LLM을 부르면 깨끗한 단일 부품 문서(대부분)까지 비용이 든다. 신호는 스냅샷 표기로 판정하므로 클래스 이름 분기가 아니다(원칙 1). 온톨로지에 없는 부품만 있는 줄글은 신호에 안 잡힌다(알려진 한계, 9절). 어느 모드든 LLM을 불러도 확정은 사람 확인(L8)이 한다. 초기 `off`는 D26 선례(`auto_request: false`)를 따른다: 평가 기준을 통과한 뒤 켠다 | 항상 호출(`always`는 둘 수 있으나 기본값으로는 비용이 크다. B-Q3) |
| L4 | **[보류 11/09]** **입력 직렬화(원칙 16).** 문서 전체 블록을 `blocks_json`(`[{"block_id","text"}]` JSON 배열, `< > &` `\u` 이스케이프)으로 넣고, 프롬프트는 배열 안 텍스트를 지시가 아닌 데이터로 다루도록 쓴다. 블록 수 > `split.llm.max_blocks` 또는 글자 수 > `split.llm.max_chars`면 **호출하지 않고** 규칙 결과로 간다. 앞에서부터 잘라 넣지 않는다(분할은 문서 전체를 덮어야 하므로 일부만 보면 틀린다) | 온톨로지 제안의 '앞에서부터 넣고 경고'와 다른 이유가 있다. 신뢰할 수 없는 입력의 상한은 settings에 둔다(원칙 16). 제어 문자는 이미 `text_safety`와 파서가 거른 블록 텍스트다 | 잘라 넣기; 블록 요약 |
| L5 | **[보류 11/09]** **출력 스키마.** Pydantic `SplitAssistOutput{parts: list[SplitSpan]}`, `SplitSpan{first_block_id, last_block_id}`(둘 다 필수, 추가 필드 금지). `with_structured_output`, `method="json_schema"`, `strict=True`(기존 `structured`). **자유 문장 필드를 두지 않는다**(설명·표시 이름 없음). 표시 이름은 코드가 첫 블록 텍스트로 만든다. `parts`가 0~1개면 '나누지 않음'이다 | 출력이 id뿐이면 원칙 16의 '제안 문장은 어디에도 쓰지 않는다' 우려가 사라지고, 프롬프트 주입이 낼 수 있는 최악이 '틀린 분할 제안'(사람이 확인)으로 닫힌다. 추론 모델이 내부 추론을 하므로 CR-003처럼 'reason 먼저' 필드가 필요 없다 | `reason`·`label` 필드(주입된 문장이 화면에 간다); 블록 id 목록 전체(토큰 낭비) |
| L6 | **[보류 11/09]** **코드 검증 `validate_spans`(순수, `split/` 안).** 모든 id가 문서에 있다, 범위가 `first ≤ last`(원문 순서), 범위끼리 오름차순이고 겹치지 않는다, 범위가 2개 이상이고 ≤ 유효 `max_candidates`. 범위에서 빠진 블록은 공통 블록이다(`unowned_block_ids`; 머리의 협력사·견적 정보가 전형). 하나라도 어기면 **그 제안 전체를 버리고** 규칙의 결과로 폴백한다(고쳐 쓰지 않는다). 공통 블록이 문서의 대부분이어도 막지 않는다(커버리지 기준 숫자는 근거 없이 정하지 않는다. 평가 뒤 필요하면 승인받아 추가) | 원칙 3: 변환·병합·판정은 코드, LLM이 낸 값을 그대로 쓰지 않는다. 빠짐을 '공통'으로 보는 것은 CR-012의 소유 모델과 같다 | 빠짐을 오류로 처리(정상 머리 정보까지 실패); 피드백을 주고 재호출 |
| L7 | **[보류 11/09]** **LLM의 confidence를 쓰지 않는다.** 스키마에 확신 필드가 없고, 분기는 `validate_spans`의 통과 여부와 호출 조건뿐이다 | 원칙 3 | 확신이 높으면 자동 확정(원칙 위반) |
| L8 | **[보류 11/09 · 변경 11/09: 분할 확인은 후보 수가 정함]** **분할 확인은 후보 수가 정한다(LLM 여부와 무관, 11/09 D1 개정. 11/05 M17 유지).** LLM 안은 후보가 2개 이상이어야 하므로(L6) 규칙 안과 같이 `needs_confirmation`이 참이다. 자동 확정·확인 생략 설정은 없다. 화면은 `llm_suggested` 이유 문구('AI가 나눌 곳을 제안했습니다. 반드시 확인해 주세요')와 '나눠 보기'로 보이고, 고칠 때는 A의 직접 나누기를 쓴다. LLM이 나누지 않음(0~1개)을 내면 아무것도 바뀌지 않는다(확인 없는 `single` 문서는 그대로 진행) | M17. LLM 안이 맞아도 틀려도 같은 문을 지난다. 'LLM이 한 개라고 했다'는 사람이 볼 이유가 없다 | LLM 안이 규칙과 일치할 때 확인 생략 |
| L9 | **[보류 11/09]** **호출 상한과 시간 초과.** `CallBudget(split.llm.max_calls)` 문서 1건당(기본 2: 응답 형식 오류의 재호출 1회; 일시 오류 재시도는 세지 않는다. `invoke_structured`와 같은 규칙). 타임아웃은 `llm.request_timeout`, 일시 오류 재시도는 `retry` 설정. 이 호출은 노드가 아니므로 `plan_document` 안에서 직접 재시도 정책을 쓴다. 최악 시간이 노드 예산(`request_timeout × retry.max_attempts + 대기`)과 같아 임대 부등식(`queue.lease_seconds`)이 그대로 성립한다. 호출은 쓰기가 아니므로 `fence()` 앞에 둔다 | 계획 단계는 `_drive` 안, 작업 임대 아래다. 요청 스레드 영향 없음. 읽기만 하고 기록 직전에 fence를 확인한다(원칙 8) | 별도 작업 큐 종류(`JobKind` 변경) |
| L10 | **[보류 11/09]** **장애 시 동작.** 호출 실패(타임아웃·5xx·호출 상한·가짜 모델 응답 없음)와 검증 실패는 **조용히 규칙의 결과로 폴백**하고, `plan_signals["llm_split"] = {status: "ok"\|"none"\|"invalid"\|"error"\|"skipped", reason_code, prompt_version, model, trace_id, spans, calls}`에 기록한다(M14처럼 분기에는 쓰지 않는다). `ambiguous`로 이미 확인 대상인 문서는 확인 화면에서 사람이 고치면 된다. 문제는 **신호로만 트리거돼 단일로 진행하는 문서**인데, 장애가 곧 '확인 없는 `single`'이 되는 점이다. 기본 정책은 그대로 진행하되 reconcile이 '호출 실패한 `signal` 문서' 수를 정보 줄로 알린다(B-Q4) | 장애가 사람 일(확인 대기)을 폭증시키면 안 된다. 폴백은 지금 동작이다. 실패 원문은 로그에만, 화면에는 닫힌 코드만(CR-003 E42) | 실패 시 확인으로 보냄(장애 때 `auto` 문서 전부가 확인 대기가 된다); 작업 실패로 처리(문서가 막힌다) |
| L11 | **[보류 11/09]** **프롬프트·추적.** 프롬프트 파일 `llm/prompts/split_assist.md`(front matter version 1.0.0). `AGENT_PROMPT_NAMES`에 더하고(그래프 밖 서비스, `prompt_versions()`에는 넣지 않음) `versions.lock`에 해시를 기록한다. 본문을 바꾸면 version을 올린다(잠금 테스트가 잡는다). 호출은 `invoke_structured`(metadata: 프롬프트 이름·version)와 `@traceable(name="split_assist")`를 쓴다. thread는 후보 1의 `review_id`로 묶는다(LangSmith 한 검토 건 화면에서 보임). `trace_id`를 `llm_split`에 남긴다. 문서 텍스트가 LangSmith에 실리는 것은 CLAUDE.md가 허용한 곳이다 | 기존 장치 재사용. 프롬프트 변경 이력이 잠금으로 보호된다 | 프롬프트를 코드 문자열로 |
| L12 | **[보류 11/09]** **모델은 기존 `.env`의 `LLM_MODEL`을 쓴다**(CR-011 설정, 추론 강도 `llm.reasoning_effort`). 분할 전용 모델·강도 설정은 두지 않는다. 비교 기준선(Sol)과의 비교는 평가 단계(B2)에서 환경 변수만 바꿔 한다 | 설정이 늘면 운영 변수가 늘고, 분할이 map_class보다 쉬운지 어려운지는 측정 전에 모른다 | `split.llm.model`(B-Q5) |
| L13 | **[보류 11/09]** **평가와 gold.** (1) gold(LLM 없이, 가짜 모델): 줄글 다중 부품 사양서 `spec_11`(유효 범위), 규칙이 `hidden_headings`로 물러난 문서 `spec_12`(유효 범위), 줄글 단일 부품 `spec_13`(LLM이 1개를 냄 → 확인 없음), 잘못된 응답 `spec_14`(겹침 → 폴백, `plan_signals.llm_split.status = invalid`). 기존 gold 10건은 `mode: off`라 그대로다. 가짜 모델은 `.llm.json`의 선택 키 `split_assist`. (2) 실측 평가(실제 모델, 사람 몫): `registry eval prepare` 뒤 `eval/run_eval.py --split split_assist`. 데이터: 줄글 다중 부품 문서 ≥ 15건(B2에서 만들고 H8의 사람이 고친 분할을 환류), 단일 부품 문서(기존 spec 10 + sample 25) 전부. 지표: **오분할률**(단일 부품 문서에서 LLM이 2개 이상을 낸 비율), **정확 일치율**(다중 부품 문서에서 최종 분할이 정답과 같음), 경계 F1(블록 경계 단위), 무효율(`validate_spans` 탈락), 호출당 지연·토큰. 켜는 기준(제안): 단일 부품 문서 오분할 0건, 정확 일치 ≥ 80%, 무효율 ≤ 10%. 이 숫자는 B-Q2에서 정한다 | gold는 코드 경로(검증·폴백·확인 단계)를 고정하고, 정확도는 실제 모델로만 알 수 있다. CR-003의 D26(6회 중 1회 탈락) 교훈: 켜기 전에 측정한다 | gold에 정확도 기대값을 둠(가짜 모델이라 의미 없다) |
| L14 | **[변경 11/09: 기록·표시 전용, 구현은 A1]** **출처 태그가 끝까지 따라간다(11/07).** **11/09 D1: 이 태그는 기록과 조회·표시용이며 승인을 막는 조건이 아니다. `split_origin` 해석은 B와 무관하게 자동 등록 정책과 이력 화면이 읽으므로 A1에서 구현한다(`llm`·`manual_from_llm` 값은 B가 켜질 때만 생긴다).** 한 값의 출처를 가리키는 표식은 새로 만들지 않고, 이미 있는 저장 위치를 이어 읽는다. 순수 함수 `split/provenance.py`의 `split_origin(plan_method, decision, signals) -> "none" \| "rule" \| "llm" \| "manual_from_llm" \| "manual" \| "unknown"`이 유일한 해석이다. 규칙: `plan_method == llm_spans` → `llm`; `manual`이고 `decision.base == "alternative"`(그 안이 LLM 것일 때) → `manual_from_llm`; 그 밖의 `manual` → `manual`; `table_rows`·`sections` → `rule`; `single`·후보 없음 → `none`; 읽을 수 없으면 `unknown`. 사슬은 아래 표다 | 태그를 여러 곳에 따로 복사하면 어긋난다. 해석 한 곳이면 화면·자동 등록 정책의 기록·지표가 같은 답을 낸다. `base == "alternative"`가 LLM 것임은 L2가 보장한다(LLM 안은 규칙이 안을 내지 않은 문서에서만 `alternative`로 들어간다) | 후보 열에 출처 열 추가(스키마 변경); 화면이 `plan_method` 문자열로 판단 |
| L15 | **[폐기 11/09, D1]** ~~LLM이 나눈 후보는 `REVIEW_MODE=auto`에서도 자동 승인되지 않는다(11/07, 설정으로 풀 수 없음)~~ **LLM이 관여한 후보도 검증을 통과하면 자동 처리한다. LLM 관여는 게이트가 아니라 기록이다.** `AUTO_BLOCKED_ORIGINS`, `auto_decide(state, *, split_origin)` 변경, `nodes/review.py`의 계획 읽기, 이 규칙을 못 박는 네 테스트는 만들지 않는다. 출처(`split_origin`)는 L14 사슬로 끝까지 남기고 자동 등록 CR의 판정 스냅샷과 이력 화면에 **조회·표시만** 한다. 자동 정책 쪽 변화: 그 CR의 C6는 출처로 막지 않고 기록하며, 분할 신호가 있었는데 폴백한 문서만 제외하고, settings `hold_split_origins`로 사람이 다시 조일 수 있다 | 사용자 결정 11/09 D1: 온톨로지와 에이전트를 쓰는 목적은 자동화다. LLM 관여를 게이트로 두면 그 목적이 약해진다. 대신 추적성(모델·프롬프트·trace·원문 근거)을 강화하고 위험은 자동 등록 CR 9절에 적었다 | (폐기된 11/07 안) 설정 `auto_register.allow_llm_split`; 사람이 확인했으면 통과 |
| L16 | **[보류 11/09]** **사람이 LLM 안을 어떻게 다뤘는지 확인 기록으로 남긴다(11/07).** 순수 함수 `llm_outcome(proposal, decision) -> "accepted" \| "edited" \| "discarded" \| None`(`split/provenance.py`). 분할안에 LLM 안(`alternative.method == llm_spans`)이 없으면 `None`. `accepted` = `action == split`·`use == alternative`·`exclude` 비어 있음(그대로 눌렀다). `edited` = `split`·`alternative`에 `exclude`가 있거나 `action == manual`·`base == alternative`(고쳤다). `discarded` = `no_split`이거나 `use == proposal`(규칙 안), `manual`이지만 `base != alternative`(LLM 안을 보지 않고 버렸다). `planning.confirm_split`이 `saved`에 `llm_outcome`을 더해 `plan_proposal.decision`에 저장한다(H8의 예외). 열·표·Alembic 변경 없음(JSON 키). 계약 `SplitDecisionRecord.llm_outcome`(선택)으로 읽기에 보인다. **확인 소요 시간**은 이미 있는 두 시각의 차다(확인 대기 시작 = 후보 1의 `updated_at`, 끝 = `plan_decided_at`) | B-Q2의 정확도 기준은 정답이 있는 평가 문서로 쟀다. 운영에는 정답이 없고 사람이 확인한 결과가 가장 가까운 대리 지표다. 그대로 누름 비율이 높으면 정확하다는 뜻일 수도 있고 확인 피로(훑어보고 누름)일 수도 있어 소요 시간과 표본 재검토를 함께 본다(B-Q6) | 비교를 매번 JSON 두 개로 다시 계산(운영 지표가 느리고 정의가 흔들림); 새 표 |
| L17 | **[보류 11/09]** **운영 중 실측과 자동 끄기 판단 자료.** 읽기 전용 보고 `registry split report --llm [--since DATE]`와 reconcile 정보 줄이 `source_doc`(`plan_signals.llm_split`·`plan_proposal.decision`)에서 센다: 호출 수·`ok`/`none`/`invalid`/`error`/`skipped`, 확인된 LLM 안의 `accepted`/`edited`/`discarded` 비율, **단일 부품 문서 오분할 수**(LLM이 2개 이상을 냈는데 사람이 `no_split`으로 확인한 문서), 확인 소요 시간 분포. 숫자는 B-Q2 기준(오분할 0건, 무효율 ≤ 10%)과 같은 정의로 나오게 한다. 보고는 **판단 자료일 뿐 설정을 바꾸지 않는다**: 끄는 것은 사람이 `split.llm.mode`를 `off`로 고치는 일이다(자동으로 설정 파일을 쓰는 경로는 만들지 않는다). 기준을 넘으면 reconcile이 경고 줄을 낸다. 같은 수치는 함수 `llm_split_stats(docs, since)`로 둔다(읽기만. 자동 등록 CR의 보고·지표가 읽을 수 있고, 차단기 입력은 아니다: 11/09 D1로 LLM 관여는 게이트가 아니다) | 평가 기준이 운영에서도 지켜지는지를 같은 정의로 본다. 자동 끄기는 설정을 코드가 쓰는 일이라 하지 않는다(원칙 2의 정신: 규칙·설정은 사람이 바꾼다) | 임계를 넘으면 자동으로 `off`(숨은 상태 변경, 설정 파일 쓰기) |
| L18 | **[변경 11/09: 표시 전용, LLM 배지는 B와 함께]** **후보별 검토 화면의 'LLM이 나눈 경계' 배지(11/07).** 서버 값만 그린다: `CandidateInfo.split_method == "llm_spans"`이면 배지 'LLM이 나눈 경계', `llm_assisted`가 true인데 `split_method == "manual"`이면 'LLM 안을 고침'. 분할 방식은 이미 `source_doc.plan_method`에 있으므로 DB 스키마 변경은 없고, 화면 노출용 계약 선택 필드 `llm_assisted` 하나가 N0에 더해진다(`split_origin`이 `llm`·`manual_from_llm`일 때 참). 배지 위치: 후보 패널(S-04 검토 화면), 분할 확인 화면, A-03의 후보 줄. 배지 문구와 색은 서버가 주지 않고 화면 토큰으로 그린다(판단 아님). 모델·프롬프트 버전·trace는 배지가 아니라 자동 등록 CR의 '판단 근거' 패널에 둔다 | 사람이 'LLM이 나눈 결과를 보고 있다'는 사실을 후보마다 알아야 확인 강도를 달리한다. 사슬의 끝이 화면이다 | 화면이 `plan_method` 문자열을 읽어 판단 |

**L14의 사슬(출처 태그가 따라가는 곳)**

| 단계 | 태그가 놓이는 곳 | 새로 필요한 것 |
| --- | --- | --- |
| 제안 | 분할안 `alternative.method = llm_spans`, `reasons`의 `llm_suggested`, `source_doc.plan_signals.llm_split`(상태·`prompt_version`·`model`·`trace_id`·호출 수) | 없음(L10) |
| 확인 | `plan_proposal.decision`(`use`·`base`·`exclude`·`candidates`) + `llm_outcome`(L16) | JSON 키 하나 |
| 확정 | `source_doc.plan_method`(`llm_spans`·`manual`)와 `decision.base` | 없음 |
| 다시 나누기 | `reset_plan`이 계획 열을 비우기 **전에** 이전 `plan_method`·`decision`·`plan_signals.llm_split`의 요약을 `plan_signals.history[]`(JSON, 추가만)에 남긴다. 이것이 없으면 다시 나눈 문서에서 LLM 관여 이력이 사라진다 | A2의 쓰기에 한 줄(스키마 변경 없음) |
| 후보·화면 | `DocumentView.candidate.split_method`·`llm_assisted`, 배지(L18) | 계약 선택 필드 1개 |
| 등록 판단 | 자동 등록 정책의 판정 스냅샷(`split_origin` **기록**, 11/09 D1: 막는 조건 아님)과 이력 화면 | 별도 CR |

### 3.3 C. 한도 예외

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| X1 | **분류는 코드에 남긴다.** 1.3절의 용량 지점만 `ParseLimitExceeded(ParseError)`(`limit_key`·`actual`·`limit`)를 낸다. 방어·형식 지점은 `ParseError` 그대로다. 분류를 확인하는 테스트: 한도별로 만든 작은 파일/픽스처 하나씩이 기대한 예외 종류를 낸다 | 문구를 파싱해서는 용량인지 알 수 없다. 예외 부여·안내 문구·화면이 같은 표를 쓴다 | 문구 매칭 |
| X2 | **방어 검사는 기본 설정을 읽는다.** 파서에 문서별 유효 한도 `capacity`를 따로 주고, 병합 행·압축 해제 크기 같은 방어 검사는 `upload` 기본 값을 읽는다(1.3절 ①). 값은 그대로, 동작 보존 리팩터다 | 용량 값을 올릴 때 방어가 같이 느슨해지면 예외가 방어 우회가 된다 | 예외에 방어 키를 포함 |
| X3 | **예외 대상은 용량 4개뿐이다**: `max_blocks`, `max_sheets`, `max_rows_per_sheet`, `split.max_candidates`. 방어 한도·`max_bytes`·이름·묶음 한도는 대상이 아니다 | 1.3절. `max_bytes`는 업로드 문과 `body_limit`을 함께 올려야 해서 문서별 예외로는 안 된다 | 모든 `upload.*` |
| X4 | **천장은 settings에 둔다**: `upload.exception_ceiling.{max_blocks, max_sheets, max_rows_per_sheet}`, `split.max_candidates_ceiling`. 예외 값은 항상 `base ≤ 값 ≤ 천장`이고, 천장을 넘는 요청은 서버가 거부한다(CLI·API 모두). 천장은 하류 한계로 정한다: 한 검토 건의 블록이 `map_class`·`extract` 프롬프트에 모두 들어가므로 모델 입력 한계·비용, `review_payload`·분할안의 블록 사본 크기, 검토 화면 렌더링. 후보 값은 부록 2 | 예외가 무제한이면 방어 한도처럼 작동한다. 값은 측정 없이 정하지 않는다(부록 2는 시작 후보일 뿐) | 천장 없음; 코드 상수 |
| X5 | **부여 방식은 관리자 CLI 먼저(C2), 웹은 SSO 뒤(C3).** `registry upload-limit check <doc>`(어느 한도에 걸렸고 얼마가 필요한지 보고; 천장 안에서 다시 읽어 본다. CLI는 파일을 읽어도 된다), `grant <doc> --max-blocks N … --reason TEXT --reviewer NAME`, `revoke`, `show`. 부여 뒤 `registry retry`로 다시 읽는다. 웹 버튼은 `upload.exception.web_grant: false`가 기본이고(CR-010 `proposal_review.web_decisions` 선례) 켜는 조건이 SSO 권한 구분이다 | 검토자 권한은 지금 이름 입력뿐이다(메모: SSO는 FastAPI 이후 결정). 누구나 한도를 올릴 수 있는 웹 경로는 SSO 전에 열지 않는다. CLI는 서버 운영자만 쓰고, 온톨로지 제안 적용(`registry ontology proposal apply`) 선례와 같은 신뢰 수준이다. 이름은 감사용 기록이고 본인 확인은 하지 않는다(다른 결정과 같다) | 처음부터 웹(권한 없이 열림); 설정 파일로 문서 ID 목록 |
| X6 | **저장은 새 표 `doc_limit_exception`(추가만 한다).** 열: `exception_id`(ULID), `doc_id`, `limits`(JSON: 4개 키 중 일부), `reason`(사람이 쓴 문장, ≤500자, 화면·CLI에 텍스트로만), `granted_by`(`Reviewer` 길이), `granted_at`, `revoked_at`. 유효 예외 = 문서의 마지막 비철회 행. 키는 ULID(원칙 13) | 감사 이력이 남는다(누가 언제 왜 올렸나). 열 하나(`source_doc.limit_override`)는 재부여 때 이력을 잃는다 | `source_doc` 열 |
| X7 | **유효 한도 주입은 서비스에서 한다.** `_drive`가 문서의 유효 예외를 읽어 `uploads/limits.py`의 `effective_limits(base, exception, ceiling)`(천장으로 자른다)로 만든 값으로 파생 context(`dataclasses.replace(ctx, parsers=…, settings=…)`)를 만들어 `graph.stream(context=…)`에 준다. 노드는 바뀌지 않고, 노드는 한도를 모른다(원칙 9) | `graph.stream`이 실행마다 context를 받는다(1.2절). 계획 단계와 parse 노드가 같은 유효 한도를 본다 | 노드가 예외 표를 읽음; State에 한도 |
| X8 | **후보 상한 초과는 실패가 아니라 확인이다(C1).** `primary_option`이 더는 `ParseError`를 내지 않는다. 후보 수가 유효 상한을 넘으면 안은 만들되(블록 id만이라 가볍다) `reasons`에 `too_many_candidates`를 더하고 `allowed`에서 이 안으로 나누기(`split_*`)를 뺀다. 사람이 고를 수 있는 것은 나누지 않기, 직접 나누기(A1; 후보 ≤ 유효 상한), 그리고 예외를 받은 뒤(X3의 `max_candidates`)의 이대로 나누기다. 예외를 부여해도 다시 파싱할 필요가 없다(`allowed`와 `decide`가 유효 상한을 읽기만 한다). `SPLIT_EXCLUDE_MAX`는 천장과 같게 올린다 | 지금은 분할안을 볼 수조차 없다. 사람이 보고 '파일을 나눠 올려야 한다'를 판단할 수 있다. 경계를 사람이 정하는 직접 나누기가 같은 상한을 쓰므로 A1이 선행한다 | 계속 실패시킴; 상한 없이 나눔(방어 목적의 상한이 사라진다) |
| X9 | **실패 문구 개선.** (지금 가능, 문구만) 용량 지점의 문구에 현재 값·실제 값·해결 방법을 같이 쓴다('블록 301개가 상한 300개를 넘습니다. 파일을 나눠 올리거나 관리자에게 문서별 예외를 요청하세요'). 방어 지점은 구체 수치를 더 드러내지 않는다(예: 병합 셀 폭탄의 임계값). `failed_reason`의 `ParseError:` 접두는 그대로 둔다. 문구를 단언하는 기존 테스트의 기대 문장은 함께 바뀐다(승인 필요) | 지금 `블록 …개가 상한 …`에는 해결 방법이 없다(후보 상한 문구에만 있다). 안내가 관리자 경로(C2)보다 먼저 가능하다 | 방어 한도까지 상세 안내(정보 노출) |

### 3.4 공통

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| Z1 | **새 계획 방법 값 `manual`(A)·`llm_spans`(B, 보류: B와 함께).** `PLAN_METHODS`와 `split.SplitMethod`·`OptionMethod`·계약 `CandidateSplitMethod`에 더한다(같은 값임을 비교하는 기존 테스트가 있다). `DocumentView.candidate.split_method`와 후보 패널은 이 값으로 '직접 나눔'·'AI 제안'을 표시한다 | 어디서 나온 분할인지가 기록·화면·분석의 기준이다. 열 길이 16자 안에 들어간다 | `sections`로 합침(출처를 잃는다) |
| Z2 | **새 이유 코드**: `manual_requested`(다시 나누기·선확인 요구로 확인을 받음), `llm_suggested`(B, 보류), `too_many_candidates`(C1). 문구는 `reasons.REASON_MESSAGES` 한 곳 | 계약 `SplitReasonCode`와 `get_args` 비교 테스트가 있다 | 문구를 화면에 |
| Z3 | **`single` 확정 문서에도 확인 기록 열람은 지금처럼 없다**(A-36은 분할안이 없으면 404). 다시 나누기는 확정 문서의 `allowed`를 A-03/문서 뷰에서 읽는다 | 모든 문서의 블록 사본 저장은 비용이 크다(H5) | 모든 문서에 분할안 저장 |

## 4. 단위별 설계 요약

### 4.1 A1 직접 나누기 결정

`split/manual.py`(`ManualCandidate`, `normalize_manual`, 문제 코드 `unknown_block`·`overlap`·`empty_candidate`·`too_few`·`too_many`)와 `decide`의 `manual` 분기. `SplitTooMany`(`SplitError` 하위)를 더하고 A-37은 422 `SPLIT_TOO_MANY`로 바꾼다. `planning.confirm_split`은 `saved`에 `base`·`candidates`를 더할 뿐이다. 허용 동작 `allowed`는 확인 대기이면 항상 `manual`을 포함한다(분할안이 없는 `single`+`ambiguous`·LLM 실패 문서도). CLI: `registry split confirm <doc> --manual FILE.json`(후보 JSON), `registry split preview <doc> --manual FILE.json`. 스키마·Protocol 변경이 없다(`confirm_plan(decision=…)`이 임의 JSON).

### 4.2 B1 LLM 분할 보조 (보류, 11/09 D2)

흐름(모두 `plan_document` 안, 그래프 앞):

1. `propose`가 규칙을 평가한다. `advisor`가 있고 L3 조건(`recommended == single`, `alternative` 없음, 모드·신호)이면 `advisor.advise(ctx, evaluation)`
2. `LlmSplitAdvisor.advise`: 상한 검사(L4) → `blocks_json` → `invoke_structured(SplitAssistOutput)` → `validate_spans` → `SplitOption(method="llm_spans", candidates=…)`. 어느 단계든 실패하면 `None`과 `plan_signals["llm_split"]` 기록
3. 안이 있으면 `alternative`에 넣고 `reasons += ["llm_suggested"]`. 이후는 CR-012와 같다: `fence()` → `record_proposal`

설정 후보는 부록 2. 코드 위치: `split/advisor.py`(Protocol, `validate_spans`: 순수), `llm/split_assist.py`(프롬프트 렌더·호출·추적), `llm/schemas.py`(`SplitAssistOutput`), `planning.py`(훅 조립). 클래스·속성 이름 분기 없음(신호는 스냅샷 표기).

### 4.3 C1·C2·C3

- C1: `ParseLimitExceeded`, 파서의 용량/방어 임계값 분리(X2), 문구(X9), `too_many_candidates`(X8)
- C2: 새 표·Alembic, `OpsRepo.grant_limit_exception`·`limits_of_doc`, `effective_limits`, `_drive`의 파생 context, CLI `upload-limit`, reconcile 정보 줄('활성 예외 n건')
- C3: 웹 관리자 화면(실패한 문서 줄에서 '한도 예외 요청/부여'), `web_grant` 설정, SSO 권한 구분

### 4.4 A2 다시 나누기

`source_doc.plan_hold` 열(Alembic 개정 + 기존 SQLite용 고정 DDL 표), `OpsRepo.reset_plan(doc_id, …)`(H6의 한 트랜잭션), `planning.plan_document`가 `plan_hold`면 `needs_confirmation`과 무관하게 분할안을 기록하고 `manual_requested`를 더한다, CLI `registry replan <doc> [--reviewer]`, A-39, 화면 버튼(서버 `allowed`의 `replan`만 본다).

## 5. 전략 목록과 ERP·PLM 확장

이 CR의 모든 새 동작은 Protocol과 전략 경계 안에 있다. 분할 규칙은 계속 `SplitRule` 전략의 순서 있는 목록(`DEFAULT_RULES`)이고, ERP·PLM 문서(구조표 BOM, 변경 통지서)용 구조 규칙은 이 목록에 끼운다. LLM 분할(보류)은 규칙이 아니라 평가 뒤에 도는 `SplitAdvisor` 훅이라 규칙을 더해도 서로 간섭하지 않으며, 규칙이 확실히 나눈 문서에는 호출하지 않는다(규칙 먼저, LLM 보조는 나머지). 노드는 `neo4j`·SQLAlchemy를 모르고 `LLM` Protocol만 쓰며(분할 보조는 `ctx.llm`), 한도 예외는 서비스가 만든 파생 context로 노드에 닿는다. 직접 나누기·다시 나누기의 의미(후보 = 검토 건, 소유/공통 블록)는 문서 종류와 무관하다. 한도와 후보 수는 settings 값이라 새 문서 종류가 새 한도를 요구하면 키를 더하면 된다. 협력사 품번 보류(M9), 구매처 후속 CR과도 충돌하지 않는다(분할의 결과만 바뀐다).

## 6. 구현 단위

| 단위 | 내용 | 선행 | 병렬 | 크기 |
| --- | --- | --- | --- | --- |
| **N0 계약·설정 선반영** | 3절의 계약 변경 중 **A·C분**(모델·예시·`contract_examples`, 이유 코드 `manual_requested`·`too_many_candidates`, 방법 값 `manual`), `contracts export`·`gen:types`, 호환 검사 보고, 천장 키 정의(값은 승인 후). B분(`llm_assisted`·`llm_outcome`·`llm_spans`·`llm_suggested`·`SplitSettings.llm`)은 B가 재개될 때 같은 방식으로 더한다 | 계약 승인(A·C분) | — | S |
| **A1 직접 나누기 결정** | 4.1절 + 화면 직접 나누기 모드(H9. LLM 경계 색칠은 B와 함께) + A-38 + CLI + **`split/provenance.py`의 `split_origin`(L14)**: 자동 등록 정책과 이력 화면이 읽는 출처 해석(11/09 D1: 기록·표시 전용) | N0 | — | L |
| **B1 LLM 분할 보조(보류, 맨 뒤 11/09 D2)** | 4.2절 + 프롬프트·잠금 + gold spec_11~14 + 가짜 모델 `split_assist` + `check_gold.py` 키 허용. `mode: off` 기본. **11/07 추가(11/09 개정)**: `confirm_split`의 `llm_outcome` 저장(L16), `registry split report --llm`(L17). ~~`AUTO_BLOCKED_ORIGINS`·`auto_decide(split_origin)`·`nodes/review.py`의 계획 읽기(L15)~~는 **폐기(11/09 D1)**, `split_origin`(L14)은 A1이 맡는다. 배지 화면은 A1 화면 작업과 같은 파일이지만 LLM 배지는 B가 재개될 때 더한다(L18) | A1, **원칙 3 변경 승인(B-Q1)** | — | L |
| **B2 평가·켜기 판단(보류)** | 평가 데이터 구성, `eval --split split_assist`, 기준 판정 후 `mode` 변경 제안. 실제 키·실측은 사람 몫 | B1 | — | M |
| **C1 분류·문구·후보 초과** | `ParseLimitExceeded`, 파서 임계값 분리, 문구, `too_many_candidates`·`SPLIT_TOO_MANY` | N0, **A1** | — | M |
| **A2 다시 나누기** | 4.4절 | A1 | C2와(Alembic 번호는 병합 순서) | M |
| **C2 한도 예외(CLI)** | 4.3절 | C1 | A2와 | M |
| **C3 웹 예외** | 관리자 화면 | C2, **SSO 권한 구분 결정** | — | S~M |

**권장 순서(11/09 개정)**: 자동 등록 CR의 단위(G0 → V1 → V2a → 정책 순수 함수+shadow → R1 되돌리기 → 순차 처리자 → live)가 **먼저**다. 이 문서의 단위는 그 뒤에 **N0(A·C분) → A1 → C1 → (A2 ‖ C2) → C3** 순으로 하고, **B(B1 → B2)는 맨 뒤**다(자동 등록 CR 11절의 단계 2와 함께). 이유: 자동화가 목적이므로(11/09 D4) 사람이 고치는 길(A·C)보다 자동 처리의 안전 장치가 먼저이고, LLM 분할 보조는 원칙 3 변경이 필요해 보류했다. C1의 후보 상한 처리가 A1의 상한 처리를 쓰는 선후(A1 → C1), A2‖C2의 병렬, B1·C1이 `planning.py`·`split/rules.py`를 같이 건드려 병합 순서를 정해야 한다는 점은 그대로다. B가 재개되면 A1 뒤에 둔다(사람이 고치는 길이 있어야 LLM 안이 틀렸을 때 고칠 수 있다). B2와 C3은 외부 조건(실측·SSO)이 있어 코드 단위와 분리한다.

## 7. 테스트 계획

- **A1**: `normalize_manual` 행마다(없는 id, 겹침, 빈 후보, 후보 1개, 상한 초과, 공통 블록 계산, 정렬 결정성, 같은 입력 = 같은 결과), `decide` 세 동작 회귀(기존 테스트 그대로), A-37 manual의 422 매핑, A-38(쓰기 없음: 호출 전후 운영 DB 같음), 확인 경쟁(동기 모드로 작업 순서를 정함), 형제 생성·번호·`plan_method=manual`, 기록 JSON 왕복, CLI. 웹(vitest): 선택/합치기/옮기기가 block id 배열만 바꾸는지, 제출 가능 여부는 서버 값만 보는지, 블록 텍스트가 텍스트 노드인지
- **A1 출처 해석(11/09)**: `split_origin` 표(`plan_method` 5값 × `decision.base` × 신호 → 6값, 읽을 수 없는 입력 → `unknown`)와 같은 입력 = 같은 결과. 자동 등록 정책과 이력 화면이 읽는 값이 이 한 함수에서만 나옴
- **B1(보류, 11/09 D2)**: `validate_spans` 행마다, 훅 호출 조건 표(모드 × 규칙 결과 × 신호), 폴백 4경로(호출 오류·상한·무효·0/1개), `recommended`가 안 바뀜, `needs_confirmation`, 가짜 `LLM`으로 단위 테스트(네트워크 없음), 프롬프트 잠금(`versions.lock`), 직렬화 이스케이프(문서 안 `</document>`), 호출 상한. gold: spec_11~14. 기존 gold 10건과 `-m "not neo4j"` 회귀 0. **11/07 추가(11/09 개정)**: `llm_outcome` 표(accepted·edited·discarded·None 각 경로), `registry split report --llm` 집계(가짜 `source_doc` 행), 다시 나누기 뒤 `plan_signals.history`에 LLM 관여가 남는지, 배지 서버 값(`llm_assisted`)이 `llm`·`manual_from_llm`에서만 참인지. 웹(vitest): 배지가 서버 값만 보고 그려지는지, 경계 색 칠하기가 `block_ids`만 쓰는지, 색 외에 번호·텍스트 라벨이 함께 나오는지
- **C1**: 분류 테스트(한도별 픽스처가 기대한 예외 종류를 낸다. 방어 지점은 `ParseLimitExceeded`가 아님), 방어 임계값이 용량 값에 영향받지 않는지(`capacity`만 올려도 병합 폭탄은 계속 거부), 후보 51개 문서의 확인 대기 진입, 문구
- **A2**: 허용 조건 표 행마다, 번호 해제·고유 인덱스, `plan_hold` 경유 확인, 등록된 후보가 있으면 거부, 멱등(같은 요청 두 번), PostgreSQL 마이그레이션(`-m postgres`)
- **C2**: 천장 초과 거부, 유효 한도가 계획·parse 모두에 적용, 철회, 감사 행, 같은 문서만 영향(다른 문서는 기본 한도), reconcile 정보 줄
- 라우터 분기·무효화 표는 바뀌지 않는다. 경합 테스트는 동기 모드로 순서를 정한다(sleep 금지)

## 8. 오류·경합·멱등·보안 검토

B(LLM 분할 보조)에 관한 항목(원칙 16의 분할 보조 입력, LLM 비용 폭주, 프롬프트 주입, 확인 피로)은 B가 보류라 B가 재개될 때 적용된다(11/09 D2).

- **원칙 16**: 분할 보조의 입력(블록 텍스트)과 직접 나누기의 `label`은 데이터다. LLM 출력은 id뿐이라 문장이 어디에도 저장되지 않는다. 사람이 준 `label`은 범주 C 문자를 제거해 길이를 자르고 텍스트로만 그린다. `reason`(예외 사유)도 운영 DB와 화면·CLI에 텍스트로만. 블록 id는 서버가 만든 파서 id다(요청의 id는 분할안 `blocks`와 대조한다)
- **원칙 8**: 분할 보조 호출은 읽기이고 쓰기(`record_proposal`) 직전에만 `fence()`다. `confirm_plan`은 조건부 갱신(확인 대기이고 후보 1이 `uploaded`)이라 manual이 두 번 와도 하나만 이긴다(409 `SPLIT_NOT_PENDING`). 형제의 `review_id`는 기록 전에 발급한 ULID(원칙 13). `replan`은 한 트랜잭션이고 `plan_hold`·번호 해제 조건이 지금 상태와 맞을 때만 쓴다(조건부). 두 번 호출해도 두 번째는 `allowed`가 아니라 409
- **API 요청 스레드**: A-38은 `plan_proposal` 한 행만 읽는다. 체크포인터·파일을 읽지 않는다. A-39(replan)는 Neo4j 예약 상태를 읽어야 하므로 요청 안에서 읽을 수 있는 범위(서비스의 기존 읽기)로 제한하고, 아니면 실행기 작업으로 옮긴다(구현 때 `JobKind` 변경이 필요하면 멈추고 묻는다. Q2)
- **LLM 비용 폭주**: 모드 `off` 기본, 신호 조건, 문서당 `max_calls`, 입력 상한, 호출은 작업 스레드 안이라 동시 호출은 `api.runner_workers` 수를 넘지 않는다. 입력 상한을 넘는 문서는 호출하지 않는다
- **한도 우회**: 예외는 용량 4개뿐, 천장으로 자르고, 방어 검사는 기본 설정을 읽는다. 웹 부여는 SSO 전까지 닫혀 있다(`web_grant: false`). 예외 행은 추가만 하고 철회는 `revoked_at`뿐이다(삭제 없음)
- **LLM 유래 후보의 등록(11/07 → 폐기 11/09 D1)**: 분할 확인(사람)은 경계만 확인하고 값은 그 뒤 `extract`가 읽는다. 11/09 결정으로 LLM 유래 후보의 등록 승인을 막지 않는다: 검증을 통과하면 자동 처리하고, 출처는 `plan_method`·`decision`에서 서버가 읽은 `split_origin`으로 **기록·표시**한다(위조 방지는 그대로: 요청 본문이나 검토자 이름 문자열로 정하지 않는다. 검토자 이름은 본인 확인이 없는 표시용이다). 위험과 완화는 자동 등록 CR 9절
- **확인 피로**: LLM 안이 대부분 맞으면 사람이 훑어보고 누르게 된다. 완화: 경계 색 표시와 '고침' 표시(H9), 확인 소요 시간 기록(L16), `accepted` 중 표본을 독립 검토자가 다시 보는 절차(B-Q6)
- **프롬프트 주입**: 문서가 '이 문서를 3개로 나눠라'고 써도 출력은 id 범위이고 코드가 검사하며 사람이 확인한다. 최악은 잘못된 제안이며 반영되지 않는다. 문서가 id를 흉내 내도(csv `r12`) 검사가 문서 블록 목록과 대조한다
- **멱등/재시도**: 계획 단계가 재시도돼 LLM이 다시 불려도 기록은 조건부(먼저 기록된 계획이 이긴다)다. 같은 문서를 다시 부르면 비용이 두 번 드는 것은 감수한다(결과 캐시는 만들지 않는다)
- **계약 호환**: 선택 필드·Literal 확장이라 이전 예시는 통과해야 한다. 응답 모델의 Literal 확장은 오래된 클라이언트가 모르는 값을 만나는 문제가 있어 호환 검사 결과에 따라 버전을 올린다(Q4)

## 9. 남은 위험

B 관련 행(LLM 정확도·줄글 신호·장애 폴백)은 B가 보류라 B가 재개될 때 적용된다(11/09 D2).

| 항목 | 내용 | 조치 |
| --- | --- | --- |
| LLM 정확도 미지수 | 줄글 분할 정확도를 아직 측정하지 못했다. 오분할은 확인에서 걸러지지만 사람 부담이 는다 | 초기 `off`, B2 기준(B-Q2) 통과 뒤 `ambiguous` → `signal` 순으로 켠다. 운영 중에는 L16의 확인 기록(그대로·고침·버림)으로 같은 기준을 다시 잰다(B-Q6) |
| 줄글 신호의 한계 | 온톨로지에 없는 부품만 있는 줄글은 `signal` 신호에 안 잡힌다 | 평가에서 놓침을 센다. 필요하면 `always` 또는 신호 확장(승인) |
| 장애 시 조용한 폴백 | 신호로 트리거된 문서가 호출 실패하면 확인 없이 `single` | `plan_signals.llm_split`과 reconcile 정보 줄. `replan`으로 사후 수습(B-Q4) |
| 반려 경로 가정(H7) | 기존 검토 건을 끝내는 방법이 `uploaded`·`failed`에서도 되는지 확인 전 | A2 시작 때 확인. 안 되면 새 상태가 필요해 멈추고 묻는다 |
| 병합 셀 방어 | 문서가 정상적으로 500행 넘는 병합을 쓰면(그룹 헤더) 예외로도 못 읽는다 | 사례가 나오면 병합 방어 값을 따로 설정화(승인) |
| 천장 값 | 블록 한도를 올리면 `map_class`·`extract` 입력이 커진다. 모델 한계·비용 측정 전 | 천장은 측정 뒤 확정(DA1). 처음 값은 보수적으로 |
| Alembic 순서 | A2와 C2가 병렬이라 개정 번호가 병합 순서를 따른다 | 먼저 병합되는 쪽이 `0004`를 가진다. 두 번째는 번호를 맞춘다 |
| 편집 상태 유실 | 직접 나누기 중 새로 고침하면 사라진다(서버 드래프트 없음) | 사용 후 필요하면 sessionStorage 보관을 후속으로 |
| LLM 관여 자동 처리(11/09 D1) | 이 CR은 분할 보조(B)를 보류했으므로 지금은 LLM 분할 폴백 위험이 없다. B가 재개되면 신호가 있는데 폴백한 줄글이 `single`로 진행해 자동 등록 대상이 될 수 있다 | 자동 등록 CR 9절의 완화책(분할 신호가 있었는데 폴백한 문서 제외, `hold_split_origins`). B 재개의 선행 조건: `plan_signals.llm_split`에 '신호가 있었는지'를 남긴다 |

## 10. 정할 것(11/09 재정리)

번호는 이 개정에서 다시 매겼다. 해결·폐기된 질문은 삭제했고, B(LLM 분할 보조)의 질문은 보류(B-Q), 측정이 필요한 숫자는 '데이터·측정 후 결정'으로 옮겼다.

### 10.1 열린 질문

| # | 질문 | 이 문서의 기본값 | 바뀌면 |
| --- | --- | --- | --- |
| Q1 | `single` 문서 직접 나누기 진입 | 다시 나누기(A2)로만 | 업로드 옵션 '분할 확인 요구'(A-01·묶음 규칙 변경) |
| Q2 | 다시 나누기가 기존 검토 건을 끝내는 방법 | 기존 반려 경로. 불가하면 멈추고 다시 묻는다 | 새 종료 상태(`DocStatus`·Alembic) 또는 `replan` 작업 종류(`JobKind`) |
| Q3 | 한도 예외의 부여 주체와 관리자 구분 | 부여는 CLI(운영자)만. 웹 부여는 SSO 권한 구분을 정한 뒤(C3). 천장 값은 DA1 | 웹을 먼저 열면 권한 없이 누구나 한도를 올릴 수 있다 |
| Q4 | 계약 버전 | 호환 검사가 통과하면 "5" 유지 | 실패하면 "6" |
| Q5 | 실패 문구 개선(C1)을 먼저 따로 반영할지 | C1과 함께(기대 문장 테스트 수정은 승인 필요) | 문구만 별도 변경으로 즉시 |

### 10.2 보류: B(LLM 분할 보조)를 재개할 때(11/09 D2)

| # | 질문 | 이 문서의 기본값 | 바뀌면 | 옛 번호 |
| --- | --- | --- | --- | --- |
| B-Q1 | **원칙 3의 새 문구**(부록 1)를 승인하는가. 승인 전에는 B를 구현하지 않는다 | 부록 1의 문구(사람 확인 문장은 제외) | B 전체가 보류. A·C는 진행 가능 | Q1 |
| B-Q2 | LLM 분할 보조를 켜는 정확도 기준 | 단일 부품 문서 오분할 0건, 다중 부품 정확 일치 ≥ 80%, 무효율 ≤ 10%, 평가 문서 ≥ 15건. **숫자는 평가 데이터를 본 뒤 확정** | 기준·건수가 바뀐다(B2) | Q2 |
| B-Q3 | 호출 모드의 목표 상태 | `ambiguous`부터 켜고 평가 뒤 `signal`. `always`는 두지 않는다 | `always`를 두면 모든 `single`에 호출 | Q3 |
| B-Q4 | 신호(`signal`)로 트리거됐는데 호출이 실패한 문서 | 확인 없이 `single` 진행 + 신호 기록 + reconcile 정보. 자동 등록 CR의 C6가 이런 문서를 자동 대상에서 제외한다 | 실패 시 확인 대기로 보내면 장애 때 대기가 폭증 | Q4 |
| B-Q5 | 분할 보조 전용 모델·추론 강도 설정 | 두지 않는다(`LLM_MODEL` 하나) | `split.llm.model` 추가(설정 키 1개) | Q5 |
| B-Q6 | 운영 중 LLM 안 실측의 신뢰 확보: `accepted` 비율은 확인 피로 때문에 정확도를 과대평가할 수 있다. 표본 재검토와 소요 시간 경고를 둘지 | `accepted` 문서의 10%(최소 5건)를 다른 검토자가 다시 확인, 확인 소요 시간이 낮은 하위 분위는 보고에 따로 센다. 수치는 운영하며 정한다 | 표본 없이 `accepted`를 정답으로 간주하거나, 모든 `accepted`를 재검토 | Q11 |

### 10.3 데이터·측정 후 결정

| # | 정할 것 | 정할 때 볼 자료 | 옛 번호 |
| --- | --- | --- | --- |
| DA1 | 한도 예외의 천장 값(블록·시트·행·후보 수). 부록 2의 값은 시작 후보일 뿐 | `map_class`·`extract` 프롬프트 크기·모델 입력 한계·비용 측정, `review_payload` 크기, 검토 화면 렌더링 | Q8 |

### 10.4 정리 기록(삭제·폐기한 질문)

- **폐기(11/09 사용자 결정)**: 옛 Q12('`manual`과 LLM 유래 분할의 `REVIEW_MODE=auto` 처리'). L15가 폐기돼 `auto_decide`를 바꾸지 않는다(D1)
- **폐기(11/09 사용자 결정)**: 옛 Q13('부록 1의 사람 확인 문장과 자동 등록 CR의 충돌'). D1이 사람 확인 문장을 없애고 D2가 새 원칙을 자동 등록 CR의 한 문장으로 모아 충돌이 사라졌다
- **번호 변경**: 옛 Q6→Q1, Q7→Q2, Q8→Q3(+DA1), Q9→Q4, Q10→Q5, Q1~Q5→B-Q1~B-Q5, Q11→B-Q6

## 부록 1. CLAUDE.md 문구 제안(보류, 이 CR은 CLAUDE.md를 바꾸지 않는다)

**보류(11/09 D2)**: 이 부록은 LLM 분할 보조(B)가 재개될 때 쓴다. 11/09 결정으로 원칙 변경은 자동 승인만 먼저 하고, 그 새 원칙은 한 문장이다: "승인 주체는 사람 또는 승인된 코드 정책(순수 함수)이며, LLM은 승인하지 않는다(지금 단계)"(`CR-NEXT-auto-register-and-visibility.md` 부록 B). **원칙 3 본문은 이번에 바꾸지 않는다.**

**원칙 3 (현행)**: 파이프라인 그래프에서 LLM은 map_class와 extract에서만 부른다. 그래프 밖에서는 온톨로지 제안 서비스(CR-003)만 부르고, 그 출력은 온톨로지 관리자가 적용 명령으로 옮기기 전에는 어디에도 반영하지 않는 제안 데이터다(웹의 등록 판단은 제안 상태와 판단 기록만 바꾼다). 출력은 Pydantic 스키마 + with_structured_output. 변환·병합·점수·판정은 코드가 한다. LLM이 낸 confidence로 분기하지 않는다.

**원칙 3 (제안, 보류)**: 파이프라인 그래프에서 LLM은 map_class와 extract에서만 부른다. 그래프 밖에서는 두 곳만 부른다. ⓐ 온톨로지 제안 서비스(CR-003): 출력은 온톨로지 관리자가 적용 명령으로 옮기기 전에는 어디에도 반영하지 않는 제안 데이터다(웹의 등록 판단은 제안 상태와 판단 기록만 바꾼다). ⓑ 분할 보조(CR-NEXT, 그래프 앞 계획 단계): 한 문서를 부품으로 나누는 분할안에만 부르고, 출력은 블록 id 범위뿐이며 코드가 검사한 뒤 분할안 제안 데이터로만 쓴다. 사람이 분할 확인에서 확정하기 전에는 검토 건·형제·품번 예약 어디에도 반영하지 않으며 자동 확정 경로는 없다. 출력은 Pydantic 스키마 + with_structured_output. 변환·병합·점수·판정은 코드가 한다. LLM이 낸 confidence로 분기하지 않는다. LLM이 제안한 값에는 출처 태그(methods·`llm_spans`·`llm_suggested`·trace id)가 따라가고 이력에서 조회할 수 있다(11/09 D1: 태그는 기록·표시용이며 승인을 막는 조건이 아니다).

**폐기(11/09 사용자 결정)**: 이전 제안에 있던 두 문장, 'LLM이 제안한 모든 값은 … 사람 확인을 거친다'와 '어떤 설정으로도 LLM이 나눈 후보의 자동 승인을 허용하지 않는다', 그리고 그 둘이 자동 등록 CR과 부딪힌다는 주의(옛 Q13). 이유: D1이 LLM 관여를 게이트가 아니라 기록으로 정했고, D2가 새 원칙을 자동 등록 CR의 한 문장으로 모았다.

**원칙 16 추가 문장(보류)**: 분할 보조의 입력 문서도 신뢰할 수 없는 데이터이고, 프롬프트에는 블록을 JSON 배열로만 넣으며, 출력은 블록 id뿐이라 문장을 어디에도 저장하지 않는다.

**'하지 말 것' 추가(보류)**: LLM 분할안을 사람 확인 없이 확정하는 경로(자동 확정, 설정으로 확인 건너뛰기)를 만들지 않는다.

## 부록 2. 설정 키와 시작 후보 값(승인 전, 측정한 값이 아니다)

`split.llm` 절은 B가 보류라 B가 재개될 때 쓴다(11/09 D2). `upload.exception*`·`split.max_candidates_ceiling`은 C의 시작 후보이고 천장 값은 측정 뒤 확정한다(DA1).

```yaml
split:
  llm:
    mode: off                  # off | ambiguous | signal. B2 통과 전에는 off. signal = '신호가 있으면 LLM을 부른다'(분할 확정은 후보 수가 정한다, M17)
    max_calls: 2               # 문서 1건. 응답 형식 오류의 재호출 1회 포함(일시 오류 재시도는 세지 않음)
    max_blocks: 300            # upload.max_blocks와 같다. 넘으면 호출하지 않는다
    max_chars: 40000           # 넘으면 호출하지 않는다(온톨로지 제안 20000의 2배, 문서 전체를 덮어야 하므로)
    min_class_term_blocks: 2   # signal: 클래스 표기가 든 서로 다른 블록 수
  max_candidates_ceiling: 100  # 현재 상한 50의 2배

upload:
  exception_ceiling:           # 문서별 예외의 최댓값(용량 한도만). 현재 값의 2배 안팎의 시작 후보
    max_blocks: 600
    max_sheets: 10
    max_rows_per_sheet: 1000
  exception:
    web_grant: false           # SSO 권한 구분 전에는 false
```

값은 모두 사용자가 정한다. 블록 한도의 천장은 `map_class`·`extract` 프롬프트 크기 측정 뒤에 확정한다(DA1).
