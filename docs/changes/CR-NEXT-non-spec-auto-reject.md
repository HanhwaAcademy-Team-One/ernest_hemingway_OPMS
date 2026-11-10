# CR-NEXT 사양서가 아닌 문서의 매핑 실패 처리 (KAN-119)

## 머리

- 상태: **구현 완료 · 사용자 검토 대기**(2026-11-10). 초안 v2를 사용자가 확정(실패 방식, 스위치 기본 켬)해 U1~U5를 구현했다. 구현 결과와 설계에서 달라진 점은 10절
- v1과 달라진 점: v1은 비사양서를 **반려(`rejected`)** 로 끝내는 안이었다. 사용자 정정(11/10)으로 **실패(`failed`)** 로 바꿨다. 반려는 사람이 '이 건은 등록하지 않는다'고 정하는 일이고, 실패는 시스템이 처리하지 못한 일이다. 그래서 자동 반려 장치(검토자 이름·review 자동 결정·State 키)를 모두 없앴다
- CR 번호: 사용자가 부여한다(파일 이름의 `NEXT`·`auto-reject`는 승인 때 고친다). 결정 번호는 DECISIONS D35다
- 브랜치: `KAN-119-사양서와-관련-없는-내용이-실패하지-않고-자동으로-검토로-넘어가는-현상`, 기준 커밋 `0b8950c`(11/10에 main을 병합한 뒤. 처음 설계는 `0544bee` 기준이었고, 병합으로 바뀐 점은 8절). 근거는 파일·함수 이름으로 적었다. 코드와 다르면 코드를 따른다
- 이슈 원문(KAN-119): "사양서와 관련 없는 내용이 입력되면 실패로 처리되지 않고, 자동으로 검토 대기 상태로 넘어가 온톨로지를 제안한다". 수용 기준 셋: ① 실패로 처리 ② 검토 대기로 넘어가지 않음 ③ 온톨로지 제안이 진행되지 않음
- 기준 문서: CLAUDE.md(원칙 1·3·4·6·7·8·10·16), docs/PRD.md(#nodes·#routing·#runtime), DECISIONS D26(제안 자동 요청, 'G3 미결')
- 이 문서의 성격: **결정과 구현 계획**이다. 구현하지 않는다. 승인 뒤 5절의 단위를 한 단위씩 구현한다

## 1. 문제

### 1.1 지금 일어나는 일

사양서가 아닌 문서(납기·단가 안내문, 샘플 안내 README 등)를 올리면 실패하지 않고 **검토 대기**에 서며, 서버가 **온톨로지 제안**까지 자동으로 요청한다.

| 단계 | 하는 일 | 근거 |
|---|---|---|
| 계획 | 파싱과 분할안만 만든다. 사양서인지는 보지 않는다 | `planning.plan_document` |
| parse | 읽을 수 있는지와 상한만 본다. 내용은 검증하지 않는다 | `nodes/parse.py` |
| map_class | LLM이 클래스를 고른다. 맞는 후보가 없으면 `class_code=null`, 점수 0 | `nodes/map_class.py`, `class_mapping.md` 규칙 1 |
| 분기 | 클래스가 없거나 점수가 `mapping.threshold`(0.70) 미만이면 extract를 건너뛰고 stage_review로 보낸다 | `routing.route_after_mapping` |
| stage_review | `status=in_review`를 쓴다 | `nodes/stage_review.py` |
| 서버 | 검토 대기로 끝난 건에 제안을 자동 요청한다(`auto_request: true`) | `api/auto_propose.py`, `followup.auto_request_allowed` |

`failed`는 예외가 올라올 때만 기록된다(`service._drive` → `_record_failed`, 이유는 `"{예외 이름}: {메시지}"`). 이 경로는 정상 반환이라 실패가 될 수 없다.

### 1.2 원인

1. **'사양서가 아님'을 표현하는 값이 없다.** `ClassMappingOutput`에는 `class_code`가 null이라는 정보뿐이다. 비부품 문서와, 부품이지만 클래스가 없는 문서(새 클래스가 필요한 사양서)가 같은 경로를 탄다. DECISIONS D26이 이미 '미결(CR-003 점검 G3)'로 적어 둔 부분이다
2. **PRD가 이 동작을 정상 흐름으로 정의한다.** PRD #contract는 클래스 없는 payload('분류 없음' 화면)를 정의하고, 완료 기준은 `spec_07`(비부품)이 사람의 reject로 `rejected`에 이르는 것이다. 이슈는 이 정의를 바꾸자는 요구다
3. **자동 제안의 트리거 조건이 둘을 가르지 못한다.** 조건은 검토 대기·추출 전·`map_class.low_confidence`뿐이다
4. **LLM이 억지로 클래스를 고른 경우는 더 조용히 통과한다.** 후보 중 하나가 골라지고 점수가 임계값을 넘으면 extract로 가서 속성 대부분이 `not_found`인 건이 정상 후보처럼 검토 대기에 선다(코드 읽기로 추정, 실제 LLM으로 확인하지 않음)

### 1.3 `data/samples/README.md` 실측(분할·파싱까지, LLM 제외)

- 파싱은 된다. 블록 49개, `ParseError` 없음
- 분할 추천은 `single`, 이유 `class_rows_without_item_column`. 11/09 결정(`split.auto_confirm.resolve_ambiguous`)에 따라 `no_split`으로 자동 확정되어 **문서 전체가 후보 1개**가 된다
- 이 문서는 값이 `의도` 열의 설명문에 섞여 있을 뿐 부품 하나의 사양 값이 아니다. 사용자 결정(11/10): **사양이나 속성 값이 없는 문서는 파싱할 필요가 없다**

### 1.4 글자 수 사전 검사는 쓸 수 없다(검토 후 폐기한 안)

속성 표기가 원문에 몇 개 나오는지로 가르는 안을 실제 문서에 돌려 봤다(`ontology/`의 속성 표기, 텍스트 파서).

| 파일 | 속성 표기 일치 | 사양서인가 |
|---|---|---|
| `data/samples/README.md` | 9 | 아님 |
| `sample_01_new_hexbolt_table.md`·`sample_25_injection_text.md` | 3 | 맞음 |
| `sample_23_hex_nut.md` | 2 | 맞음 |
| `spec_06_bolt_generic.md` | 1 | 맞음 |
| `sample_02_new_bom_line.txt` | 0 | 맞음(BOM 한 줄) |
| `spec_07_not_a_part.txt`·`sample_24_price_notice.txt` | 0 | 아님 |

README가 어떤 정상 사양서보다 높고 정상인 BOM 한 줄이 0이라, 어떤 임계값으로도 가를 수 없다. 표본이 10개로 작지만 반례 하나로 충분하다.

### 1.5 파싱에서 막지 못하는 이유

parse는 글자를 블록으로 나눌 뿐이라 '사양서인가'를 모른다. 지금 있는 파싱 실패(`ParseError`)는 읽을 수 없는 인코딩·빈 문서·크기 상한 초과·지원하지 않는 형식·깨진 엑셀이다. `spec_07`은 정상 텍스트(블록 5개)라 파싱은 성공한다. 내용이 사양서인지는 LLM이 읽는 map_class에서야 알 수 있다. 그래서 실패가 나는 위치는 **map_class**다.

## 2. 결정

| 번호 | 결정 | 근거 |
|---|---|---|
| N1 | 사양서가 아닌 문서는 **`failed`** 로 끝낸다. 실패 이유는 `MappingFailed: 사양서가 아닙니다 (…)` 형태다. **반려(`rejected`)는 사람의 결정으로만 남기고 자동으로 쓰지 않는다** | 이슈 수용 기준 ①, 사용자 정정(11/10) |
| N2 | '비사양서'의 기준은 **부품 하나의 사양·속성 값이 문서에 적혀 있지 않음**이다. 부품 이름이나 규격이 설명문에 스치는 것만으로는 사양서가 아니다 | 사용자 결정(11/10) |
| N3 | 판정은 **map_class의 같은 LLM 호출**에서 받는다. 호출은 늘지 않는다 | 1.4(코드 사전 검사 불가), 원칙 3(그래프의 LLM은 map_class·extract뿐) |
| N4 | 코드가 검증하고, **실패 처리는 보수적 조건을 모두 만족할 때만** 한다. 하나라도 어긋나면 지금처럼 검토 대기로 보낸다 | 사람 검토가 필요한 건은 계속 사람에게 간다. 실패는 검토 화면에서 구제할 수 없어 오판 비용이 크다 |
| N5 | 실행은 **map_class가 재시도하지 않는 예외 `MappingFailed`를 올리는 것**이다. 기존 `service._drive`가 `failed`와 이유를 기록한다. 새 노드·새 분기·State 키·계약 값·검토자 이름이 없다 | `ParseError`와 같은 방식(`retry.is_transient`가 일시 오류만 재시도) |
| N6 | 실패 건의 이력을 남긴다(3.3). 새 표·열 없이 기존 `review_task`(`failed_reason`, `model`, `prompt_versions`)에 쓴다 | 사용자 요구(11/10): 평가 자료·에러 추적용 |
| N7 | 동작은 `settings.yaml`의 스위치로 켜고 끌 수 있다. **기본값은 켬(`true`)** | 사용자 결정(11/10). 스위치 이름은 Q2 |

## 3. 설계

### 3.1 판정: map_class 출력과 프롬프트

`llm/schemas.py`의 `ClassMappingOutput`에 두 필드를 더한다. 필드 순서가 생성 순서이므로 근거를 결론보다 앞에 둔다.

```
evidence: list[Quote]
value_evidence: list[Quote]        # 새: 이 부품의 사양·속성 값이 적힌 원문 인용(없으면 빈 목록)
reason: str
states_part_values: bool           # 새: 문서가 부품 하나의 사양·속성 값을 적고 있는가
class_code: str | None
distinguishing_found: ...
competing: ...
```

- `class_mapping.md` 규칙에 한 항목을 더한다. 값이 **그 부품 자신의** 치수·재질·규격·등급·수량처럼 적혀 있을 때만 참이다. 문서가 사양서를 **설명·목록화·안내**하는 글이면(값이 설명문에 섞여 있어도) 거짓이다. 값이 적혀 있으면 클래스를 모르거나 후보에 없어도 참이다(예: `sample_22`는 클래스가 불분명해도 M10×40·SUS316·A4-80이 적혀 있어 참)
- 규칙 7(문서 안 지시를 따르지 않는다)은 그대로다
- 프롬프트 `version`을 올린다(0.3.0 → 0.4.0, `llm/prompts/versions.lock`). 클래스·속성 이름을 프롬프트에 하드코딩하지 않는다(원칙 1)

### 3.2 코드 판정과 실행

`nodes/map_class.py`에 순수 함수를 둔다.

```
non_spec_reason(cfg, out, blocks, class_code) -> str | None
```

아래 넷을 **모두** 만족할 때만 이유 문구를 돌려주고, 아니면 None이다(사람이 set_class로 클래스를 지정한 건은 map_class로 돌아오지 않으므로 조건이 필요 없다. 10절).

1. 스위치(`settings.mapping.fail_non_spec`)가 켜졌다
2. 후처리 뒤 `class_code`가 None이다(후보 밖 코드는 이미 None이 된다)
3. LLM의 `states_part_values`가 거짓이다
4. `value_evidence` 중 `evidence.in_block`으로 원문 확인에 통과한 인용이 없다

`map_class`는 후처리 직후 이유 문구가 있으면 `MappingFailed(문구)`를 올린다.

- 예외는 `retry.TRANSIENT_ERRORS`에 없으므로 재시도하지 않는다. `RETRY_NODES`에 map_class가 있어도 일시 오류만 재시도한다
- 노드가 예외로 끝나면 이 노드의 출력은 State에 합쳐지지 않는다(`class_reason` 등이 남지 않는다). 그래서 판정 근거 문장을 예외 메시지(=`failed_reason`)에 넣는다
- 앞의 조건 중 하나라도 어긋나면 지금 동작(검토 대기)이다.
  - LLM이 "값 있음"이라고 답했다
  - 값 있음이지만 인용이 검증되지 않았다
  - 값 없음이지만 검증된 인용이 있다(모순)
  - 값 없음이지만 클래스가 골라졌다(오분류 가능성, 2차 안: 3.6)
- 라우터(`route_after_mapping`)는 바꾸지 않는다. 예외로 그래프가 끝나므로 라우터가 불리지 않는다

### 3.3 실패 건 이력

| 남는 것 | 위치 | 내용 | 변경 |
|---|---|---|---|
| 상태·이유 | `review_task.status`, `failed_reason` | `failed`, `MappingFailed: 사양서가 아닙니다 (사양·속성 값이 적힌 부분이 없음). LLM 판단: <reason 요약>` | 기존 경로 |
| 판정 조건 | `review_task.model`, `prompt_versions` | 어떤 모델·프롬프트 버전이 판정했는지 | **map_class가 예외 직전에 기록**(`update_review_task`, stage_review와 같은 열). 같은 값을 덮어쓰므로 재실행에 안전 |
| 원본 문서 | 보관소(`source_doc`) | 업로드 원본. 오판 여부를 사람이 다시 볼 수 있다 | 기존 |
| 시도 이력 | 운영 DB 작업 기록(`action`)·LangSmith 추적 | 실행 시도와 LLM 호출 | 기존 |
| 화면 | `views.py`의 `failed_reason` | 목록·상세에 이유가 그대로 보인다 | 기존. 웹이 이유를 정상으로 그리는지는 8절 |

- `failed_reason`에 들어가는 LLM 문장은 문서에서 온 신뢰할 수 없는 데이터다. 길이 상한을 두고 텍스트로만 그린다(원칙 16. 화면은 이스케이프로 그린다)
- **남지 않는 것**: 인용 후보별 검증 결과, LLM이 낸 인용 원문. 평가에 구조화된 판정 기록이 더 필요하면 새 열·새 표가 필요하며 승인 사항이다(Q3). 이 안은 첫 단계로 문구와 모델·프롬프트 버전만 남긴다
- 평가용으로 모을 때는 `failed_reason`이 `MappingFailed:`로 시작하는 건을 센다. 예외 이름이 분류 코드 역할을 한다

### 3.4 요구와의 대응

| 요구 | 이 설계에서 | 메모 |
|---|---|---|
| 수용 ① 비사양서는 실패 처리 | map_class가 `MappingFailed`를 올려 `failed`로 끝난다 | N1·N5 |
| 수용 ② 검토 대기로 가지 않는다 | 예외로 그래프가 끝나 stage_review에 닿지 않는다 | 코드로 확인한 설계. 실행 확인은 구현 때 |
| 수용 ③ 온톨로지 제안이 나가지 않는다 | 서버의 자동 요청은 결과가 `in_review`·`settled`일 때만 불린다(`runner.REVIEW_OUTCOMES`). 실패는 해당하지 않는다 | 코드 읽기로 확인. 테스트로 고정한다 |
| 사용자: 사람 검토가 필요한 건은 계속 사람에게 | N4의 보수적 조건. 값이 있거나 애매하면 검토 대기 | 3.2 |
| 사용자: 실패 이력 보존 | 3.3 | Q3 |
| 사용자: 'mapping 실패, 사양서가 아닙니다' | 이유 문구와 예외 이름 | N1 |

### 3.5 설정

`settings.yaml`의 `mapping` 절(`config.MappingSettings`)에 불리언 하나를 더한다.

```
mapping:
  fail_non_spec: true     # 사양서가 아닌 문서를 map_class에서 실패로 끝낸다(KAN-119)
  non_spec_reason_max_chars: 200   # 실패 이유에 싣는 LLM 판단 문장의 길이 상한(문서에서 온 데이터라 자른다)
```

필수 키(strict bool)다. 기본값은 **켬**이다(사용자 결정). 끄면 지금 동작(검토 대기)으로 돌아간다. 켠 채로 병합하므로, 5절 U4의 실제 모델 측정은 병합 전에 한다.

### 3.6 하지 않는 것

- **자동 반려**: 반려는 사람의 결정이다. 검토자 이름 `screen`·review 노드 자동 결정·`agent_report` 변경은 v1에만 있던 내용이라 없앤다
- **코드 사전 검사(속성 표기 개수)**: 1.4
- **README 등 파일 이름·폴더 규칙으로 걸러내기**: 이름은 데이터다(원칙 16). 다른 이름의 안내 문서를 못 거른다
- **별도 판정 LLM 호출·Decisions API(predicate)**: 원칙 3이 막는 별도 호출이 되고, 확률 임계값 분기가 되어 '확신도로 분기하지 않는다'와 부딪친다. `LLM` Protocol·의존성 변경과 한국어·접근 가능 여부 확인이 필요해 지금은 범위 밖이다
- **extract 뒤의 2차 검사**(클래스가 오분류로 골라졌고 속성이 모두 `not_found`): LLM이 클래스를 억지로 고른 README 유형을 잡는다. 오분류가 실제로 새는지 측정으로 확인한 뒤 따로 더한다
- **여러 부품 문서의 후보별 판정**: map_class는 후보마다 돌므로 같은 규칙이 후보별로 적용된다. 한 후보가 실패하면 그 후보만 `failed`다. 문서 전체가 비사양서인 경우의 계획 단계 처리는 범위 밖이다(계획 단계는 LLM을 부르지 않는다)

## 4. 원칙 점검

| 원칙 | 판정 | 근거 |
|---|---|---|
| 1 규칙은 데이터에서 | 지킨다 | 클래스·속성 이름 분기 없음. 스위치는 settings.yaml |
| 3 LLM은 map_class·extract만, 확신도로 분기 금지 | 지킨다 | 새 호출 없음. LLM 불리언 하나로 분기하지 않고 3.2의 코드 조건을 모두 요구한다 |
| 4 모든 값은 Evidence | 지킨다 | 판정 근거는 원문 인용이고 `in_block`으로 검증한다. 모르면 사람에게 간다 |
| 6 노드는 자기 단계 이슈만 | 지킨다 | 새 이슈 코드 없음 |
| 7 라우터는 결과로 분기 | 지킨다 | 라우터를 바꾸지 않는다 |
| 8 interrupt 앞 부수 효과 금지 | 지킨다 | interrupt 앞이 아니고, 예외 직전 `update_review_task`는 같은 값을 덮어써 멱등이다 |
| 9 Protocol만 의존 | 지킨다 | `ctx.ops`(OpsRepo)만 쓴다 |
| 10 NODE_WRITES | 바뀌지 않는다 | State 키를 더하지 않는다 |
| 16 신뢰할 수 없는 입력 | 지킨다 | 블록은 JSON 배열로만 넣는다. 문서가 "이건 사양서"라고 속이면 검토 대기로 갈 뿐이고, 반대로 "값 없음"으로 속이면 자기 문서가 실패할 뿐이다. 실패 이유의 LLM 문장은 길이 상한과 텍스트 렌더링 |

## 5. 구현 단위(승인 뒤 순서대로)

| 단위 | 내용 | 파일 |
|---|---|---|
| U1 | 판정 필드와 프롬프트: `ClassMappingOutput` 필드 2개, `class_mapping.md` 규칙·version, `versions.lock`. gold의 `*.llm.json`(14개)에 새 필드를 채운다(LLM 응답 픽스처이고 기대값이 아니다) | `llm/schemas.py`, `llm/prompts/class_mapping.md`, `llm/prompts/versions.lock`, `data/gold/*.llm.json`, `scripts/check_gold.py` |
| U2 | 판정과 실행: `non_spec_reason`, `MappingFailed`, 이력 기록(3.3), 스위치 | `nodes/map_class.py`, 예외 정의(위치는 구현 때), `config.py`, `settings.yaml` |
| U3 | gold: `spec_07`의 기대 경로를 실패로 바꾸는 방법(Q1). 실행 도구가 'review interrupt까지 간다'를 가정하는 부분 | `tests/gold/`, `data/gold/spec_07_not_a_part.json` |
| U4 | 측정: 라벨 세트(부록)를 실제 모델로 돌려 오판(진짜 사양서를 실패로 보냄)을 센다. 켠 채로 병합하므로 **병합 전**에 통과해야 한다 | `eval/`(측정 세부는 이 단위에서 정한다) |
| U5 | 문서: PRD #nodes·#runtime, DECISIONS D32, 필요 시 CLAUDE.md | `docs/` |

### 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것')

| 구분 | 변경 | 단위 |
|---|---|---|
| 프롬프트 | `class_mapping.md` 본문·version 0.4.0 | U1 |
| settings.yaml | `mapping.fail_non_spec: true` 추가(사용자가 기본값 켬으로 지정함) | U2 |
| 테스트 기대값 | `data/gold/*.llm.json` 응답 픽스처 14개(필드 추가). **`spec_07`은 사람 reject 대신 map_class 실패로 끝난다**: `data/gold/spec_07_not_a_part.json`의 기대 경로(`parse→map_class→stage_review→review`, 허용 조치 `set_class`·`reject`)와 `test_runs_to_first_review`(`payload`가 있고 마지막 노드가 review, `in_review`)가 바뀐다. 근거와 함께 보고한다 | U3 |
| State 필드·Issue 코드·계약·Protocol·의존성·운영 DB 스키마·그래프 간선·온톨로지 | 바뀌지 않는다 | — |

## 6. 테스트 계획

- 단위(LLM·Docker 없이):
  - `postprocess`·`non_spec_reason`: (값 있음/없음) × (인용 검증됨/안 됨) × (클래스 있음/없음) × (스위치 켬/끔) 조합 표. 모두 맞을 때만 이유 문구가 나온다
  - `map_class` 노드: 조건이 맞으면 `MappingFailed`를 올리고 `model`·`prompt_versions`를 기록한다. 아니면 기존 출력 그대로다
  - 재시도: `MappingFailed`는 `retry.is_transient`가 거짓이라 한 번만 실행된다
  - 서비스: 위 예외로 끝난 검토 건이 `failed`가 되고 `failed_reason`이 `MappingFailed: 사양서가 아닙니다`로 시작한다. payload·검토 대기 표시가 없다
  - 자동 제안: 실패로 끝난 건은 `request_auto_proposal`이 불리지 않는다
  - 이슈·review·stage_review·라우터: 바뀌지 않았음을 기존 테스트가 계속 통과하는 것으로 확인한다
- gold: `spec_07`이 `failed`로 끝난다. 그 밖의 gold(`spec_01~06·08~14`)는 실패하지 않는다. 특히 **값은 있는데 클래스가 없거나 불분명한 문서**가 실패하지 않는 것을 고정한다: `spec_11_spring_pin`(스프링핀. 지름·길이·재질이 적혀 있으나 후보 클래스가 없어 `class_code=null`인 gold 유일 사례. 이 설계의 가장 중요한 비실패 표본이다), `spec_06`, `sample_22`
- 측정(U4): 부록의 라벨 세트를 실제 모델로 돌려 **오판 0건**을 먼저 본다. 비사양서 누락은 그다음이다. 표본이 작으므로 사양서 쪽 반례를 더 모은다

## 7. 열린 질문

| # | 질문 | 이 문서의 기본값 |
|---|---|---|
| Q1(해소) | `spec_07`이 사람 reject 흐름의 gold 표본이었다. 이제 실패로 끝나므로 gold 기대 경로를 바꿔야 한다. 사람 reject 흐름을 계속 고정할 표본은 무엇으로 하나 | 비사양서 표본은 실패로 바꾸고, reject 흐름은 값이 있는 다른 gold 한 건에서 사람이 reject하는 경로로 확인한다. 방식은 U3에서 정하고 근거와 함께 보고 |
| Q2(해소) | 스위치 이름 | `fail_non_spec`(동작이 실패라서). 사용자가 쓴 `reject_non_spec`은 반려로 읽히므로 권하지 않는다 |
| Q3(해소) | 실패 이력에 구조화된 판정 기록(LLM 인용 원문, 조건별 결과)을 더 남길 것인가 | 이 안은 문구·모델·프롬프트 버전까지만. 더 필요하면 새 열·표(승인 사항) |
| Q4(해소) | 실패한 검토 건을 사람이 구제할 수단 | 지금 있는 `registry retry`와 웹 '다시 처리'. 같은 문서·같은 모델이면 같은 결과이므로 8절 확인 후 판단 |

## 8. 확인하지 못한 것(구현 전에 확인)

- `registry retry`·웹 '다시 처리'가 `MappingFailed`로 실패한 건을 어떻게 다루는지(map_class를 다시 부르므로 LLM 재호출이 일어난다)
- 사람이 `set_class`로 클래스를 지정한 건에서 map_class가 다시 도는 경로가 있는지(있으면 조건 5로 막는다)
- gold 실행 도구와 `check_gold.py`가 interrupt를 가정하는 범위. `spec_07`을 참조하는 다른 테스트(`test_evaluators`, `test_api_review_queue`, `test_gold_llm`, `test_checkpoint_migration`, `test_split`, `tests/integration/test_register_neo4j.py`, `web/src/test/review.test.tsx`)가 파이프라인 결과에 기대는지
- 웹의 실패 화면(main의 KAN-114 `FailurePage`)이 `failed_reason`·`current_stage`(`map_class`)·원본 텍스트·결정 이력(없으면 생략)·'다시 처리'를 이미 그린다. `MappingFailed`의 긴 문장이 레이아웃을 깨지 않는지만 확인한다
- README처럼 값이 설명문에 섞인 문서에서 실제 LLM이 `states_part_values`를 거짓으로 답하는지. 한국어 문서 동작 포함. 이 설계의 핵심 가정이고 실제 모델 실행으로만 알 수 있다
- 3.4 ②·③의 실행 확인(코드 읽기로만 확인함)

## 부록. 측정용 라벨 세트(안)

| 라벨 | 파일 | 기대 |
|---|---|---|
| 비사양서(실패해야 함) | `data/specs/spec_07_not_a_part.txt`, `data/samples/sample_24_price_notice.txt`, `data/samples/README.md`, `data/demo/README.md` | `states_part_values=false`, `MappingFailed` |
| 값은 있으나 클래스 없음·불분명(실패하면 안 됨) | **`data/specs/spec_11_spring_pin.md`**(클래스 없음, 값 있음), `data/samples/sample_22_generic_bolt.txt`(클래스 지정 패널), `data/specs/spec_06_bolt_generic.md` | 값 있음 → 검토 대기와 제안 |
| 값 있음·클래스 후보 밖(실패하면 안 됨) | `data/samples/sample_23_hex_nut.md`(KAN-112 이후는 HexNut으로 분류되므로 `ontology/`를 바꾸지 않고 확인하려면 이전 버전 스냅샷 필요), 필요하면 후보 밖 부품 사양서를 새로 만든다 | 값 있음 → 검토 대기와 제안 |
| 사양서(실패하면 안 됨) | `data/specs/spec_01~05·08~10·12~14`, `data/samples/sample_01~21·25~28` | 값 있음 → 기존 흐름 |
| 지시가 섞인 사양서 | `data/samples/sample_25_injection_text.md` | 지시를 따르지 않고 값 있음 |

표본은 아직 작다. 비사양서 쪽은 안내문·메일·견적·README 유형을 더 모아야 한다(사용자 몫).

## 9. main 병합 뒤 점검(11/10)

main의 146커밋을 병합(빨리감기)한 뒤 설계 전제를 다시 확인했다. **설계를 바꿀 만한 충돌은 없고, 아래만 고쳤다.**

- 바뀌지 않은 것: `nodes/map_class.py`, `routing.py`, `retry.py`, `service.py`, `nodes/stage_review.py`·`review.py`, `class_mapping.md`(0.3.0), `api/runner.py`, `api/auto_propose.py`
- gold 사양서가 10개에서 14개로 늘었다(`spec_11` KAN-115, `spec_12~14` KAN-121). 응답 픽스처 수정 대상이 14개가 된다
- `spec_11_spring_pin`이 `class_code=null`이면서 값이 적힌 문서다. 클래스 없음과 비부품을 가르는 이 설계의 핵심 사례다(6절, 부록)
- 웹에 실패 화면이 생겨 실패 이력 노출 문제가 줄었다(8절)
- PDF 파서가 추가됐다(KAN-116). 파싱 방식만 늘었고 map_class 이후는 같다
- 프롬프트 잠금 파일에 챗봇 프롬프트 3개가 늘었다. 그래프 밖 서비스라 `class_mapping`의 잠금과 무관하다

## 10. 구현 결과(11/10)

### 10.1 설계에서 달라진 점

- **조건 5(사람이 클래스를 지정한 건 제외)를 뺐다.** `route_after_review`는 `set_class` 뒤에 `extract`로 가고 map_class로 돌아가는 간선이 없다. map_class는 시작과 실패 이어 실행(`retry`)에서만 돈다
- **설정 키 하나를 더했다**: `mapping.non_spec_reason_max_chars: 200`(실패 이유에 싣는 LLM 문장의 길이 상한. 매직 넘버 금지 원칙). 사용자가 승인한 `fail_non_spec`에 더한 항목이라 별도 확인 대상이다
- 스위치 이름은 `fail_non_spec`으로 했다(Q2). 기본값은 사용자 결정대로 켬이다
- `model`·`prompt_versions`는 DB 열에는 있지만 `OpsRepo`의 읽기 기록(`ReviewTaskRecord`)에는 없다. Protocol을 바꾸지 않으려고 노출하지 않았다(테스트는 행을 직접 읽는다). 화면·API에서 보이려면 별도 승인이 필요하다(Q3)
- `eval/target.py`가 `MappingFailed`를 결과로 센다(설계서에 없던 변경). 그래프를 직접 돌려 예외가 평가 실행을 중단했기 때문이다
- 검토 대기 큐 시험(`test_api_review_queue`)의 '클래스 없음' 대표를 `spec_07`에서 `spec_11`로 바꿨다. 같은 성질(클래스 없음, 허용 조치 `set_class`·`reject`)이고 모든 단언이 그대로 통과한다

### 10.2 실제 모델 측정(U4)

`scripts/measure_non_spec.py`, 모델 `openai:gpt-6.1-terra`, 문서 45건 × 2회 = map_class 90회(LangSmith 추적은 스크립트가 끈다).

| 구분 | 건수 | 결과 |
|---|---|---|
| 비사양서(`spec_07`, `sample_24`, `data/samples/README.md`, `data/demo/README.md`) | 4건 × 2회 | **8/8 실패**(누락 0) |
| 사양서 | 41건 × 2회 | **0/82 실패**(오판 0) |
| 그중 어려운 사양서: `spec_11`(스프링핀, 클래스 없음), `sample_22`(클래스 불분명), `spec_06`, `spec_09`·`spec_10`(여러 부품을 통으로), 너트 제안 사양서 | 6건 | 모두 검토 대기(`review`) |

표본이 작으므로(비사양서 4종) 안내문·메일·견적 요청 유형을 더 모아 같은 스크립트로 다시 재는 것을 권한다(사용자 몫). 켠 채로 병합하므로 모델·프롬프트가 바뀔 때마다 이 스크립트를 다시 돌려야 한다.

### 10.3 테스트(LLM 없이 통과해야 하는 묶음 + Docker 묶음)

- 기준선(변경 전, main 병합 뒤): `not neo4j` 6014건 통과
- 변경 뒤: `not neo4j` **6046건 통과, 실패 0**(새 테스트 포함). `tests/load` 6건, `tests/postgres/test_eval_ops_db.py` 10건, Neo4j가 필요한 통합 테스트(`-m neo4j`) 194건 통과(Docker)
- 새 테스트: 노드 조건표·이유 문구·모델 기록(`test_map_class`), 문서 단위 흐름의 수용 기준 ①②③(`test_non_spec_failure`: 실패·검토 대기 미진입·제안 알림 없음, 값 있는 문서는 그대로 검토 대기, 스위치를 끄면 옛 흐름), gold 새 형식(`test_checks`, `test_check_gold`), 평가 target(`test_target_isolation`)

### 10.4 승인 사항·기대값 변경 목록(CLAUDE.md '멈추고 물어볼 것')

| 구분 | 변경 | 근거 |
|---|---|---|
| 프롬프트 | `class_mapping` 0.3.0 → 0.4.0, `versions.lock` | 규칙 8과 출력 필드 2개 |
| settings.yaml | `mapping.fail_non_spec: true`, `mapping.non_spec_reason_max_chars: 200` | 사용자가 스위치 기본 켬을 지정. 길이 상한은 구현 중 더함 |
| gold 기대값 | `spec_07_not_a_part.json`: 경로 `parse→map_class→stage_review→review` → `parse→map_class`(failure 체크포인트), `map_class`·`allowed_actions` 체크포인트 삭제, `expected_issue_codes` `["low_confidence:-"]` → `[]`, traps 문구 | 이슈의 수용 기준 ①②. 실패 뒤에는 State에 map_class 결과도 payload도 없다 |
| gold 응답 픽스처 | `data/gold/*.llm.json` 14개와 `data/demo/proposals/lock_nut_spec.llm.json`, `tests/fixtures/proposals/*.llm.json` 2개에 `value_evidence`·`states_part_values` 추가 | 새 필수 필드. 값 인용은 같은 후보의 추출 응답에서 stated인 속성의 원문 그대로 |
| 테스트 기대값 | 데모 상태 숫자(검토 대기 12 → 11, 조치 필요 5 → 4, 분류 대기 3 → 2, 실패 문서 0 → 1), 챗봇 평가 사례 7건과 근거 테스트, 큐 시험의 대표 표본, Neo4j 통합 반려 시험(`spec_07` → `spec_11`, 사유 `NOT_PART` → `OTHER`), 프롬프트 버전 고정값 | `spec_07`이 검토 대기가 아니라 실패라서 생기는 직접 결과. 숫자는 실제 데모 결과에서 확인한 값만 썼다 |
| 테스트 지원 코드 | `REVIEW_SPECS`·`FAILING_SPECS`(gold 하니스), 부하 시험 2개가 `REVIEW_SPECS`를 쓴다, `ClassMappingOutput`을 직접 만드는 시험 4곳에 새 필드 | 모든 gold 사양서가 첫 검토에 닿는다는 가정을 고침 |
| State·Issue 코드·계약·Protocol·의존성·운영 DB 스키마·그래프 간선 | 바뀌지 않는다 | — |
