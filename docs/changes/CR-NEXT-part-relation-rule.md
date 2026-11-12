# CR-NEXT 부품 간 속성 비교 규칙: "볼트 길이 ≥ 홈 깊이"와 대체 가능·불가 판정

- 상태: **설계 결정 확정(11/11, 사용자 결정을 `main-07`이 전달). 구현은 아직 시작하지 않았다(미구현).** `ontology/`·`src/`·`tests/`는 이 문서로 바꾸지 않았다. 구현은 단계별 승인(6.2절)과 PRD·CLAUDE.md 변경(`CR-NEXT-part-relation-rule-doc-changes.md`) 승인 뒤에 한다. 확정 내용은 6.3절.
- 작성: 2026-11-11, 브랜치 `PDM`(`origin/main` `3b63617` 기준 + 진행 중인 `SocketHeadBolt` 0.15.0 작업), 요청: `main-07` 세션(사용자 승인 전달).
- 근거: 이 저장소의 코드 읽기(`src/registry/ontology/rules/*.py`, `similarity.py`, `nodes/normalize.py`), `CR-NEXT-mating-rules.md` 8절, Onto_PDM `docs/assembly-rules-spec.md`·`neo4j-lpg-design.md`. **구현·실행은 하지 않았다.** 아래 숫자·값은 모두 예시(시연용 가정)이며 설계 기준이 아니다.

## 0. 한 줄 요약

지금 규칙은 **같음**(`mates_with`), **한쪽 값 ≥ 다른 쪽 값(플랜지 지름 ≥ 와셔 외경, 여유·연산자 없음)**(`substitutes`의 `cover`), **한 속성의 상한 경고**(`max_warn`)뿐이다. "볼트 길이 ≥ 홈 깊이 + 여유"는 **서로 다른 두 부품(또는 부품과 연결 지점)의 서로 다른 숫자 속성을 연산자와 여유값으로 비교**하는 것이라 새 규칙 유형 하나(가칭 `fit_check`)와 이를 부르는 판정 함수·읽기 전용 API가 필요하다. 규칙의 정본은 OPMS `ontology/`(데이터)이고 PDM은 판정을 호출해 표시만 한다.

## 1. 규칙 형태

### 1.1 비교 한 건

`왼쪽 속성  연산자  (오른쪽 속성 + 여유)` → **통과 / 실패 / 조건부 / 알 수 없음**

| 필드 | 뜻 |
|---|---|
| `applies_to` | 왼쪽 분류(하위 분류 포함). 예: `Bolt` |
| `subject.prop` | 왼쪽 속성(decimal). 예: `length` |
| `op` | `ge`·`gt`·`le`·`lt`·`eq`(`eq`는 허용오차 `tol`을 쓴다. 다른 연산자는 허용오차가 없다) |
| `against` | 오른쪽. **분류 기반** `{class, prop}` 또는 **문맥 기반** `{context: <속성 키>}`(호출할 때 값을 받는다. 2절) |
| `margin` | 오른쪽에 더하는 여유값 `add`(왼쪽·오른쪽 속성의 정규 단위와 같은 단위, 지금은 mm). 여유를 오른쪽 크기에 비례시키는 `factor_of`는 2절 이후 단계 |
| `warn_within` | 통과해도 여유가 이 값 이하면 **조건부**(선택) |
| `severity`·`message` | 기존 규칙과 같다 |

### 1.2 `rules.yaml` 예시(값은 시연용 가정)

```yaml
# 1) 볼트 길이 vs 홈 깊이: 문맥 기반(홈은 PDM이 CAD에서 잰 값을 준다)
- id: bolt_length_vs_hole_depth
  type: fit_check
  applies_to: Bolt
  subject: {prop: length}
  op: ge
  against: {context: holeDepth}
  margin: {add: 2.0}              # 나사 끝 여유(시연용). 실제 값은 사내 설계 기준에서 정한다
  warn_within: 1.0                # 여유가 1mm 이하로 빠듯하면 조건부
  severity: warning
  message: 볼트 길이는 홈 깊이에 나사 끝 여유를 더한 값 이상이어야 한다

# 2) 분류 기반: 와셔를 끼우면 볼트 길이에 와셔 두께가 더해진다
- id: bolt_length_with_washer_stack
  type: fit_check
  applies_to: Bolt
  subject: {prop: length}
  op: ge
  against: {class: Washer, prop: thickness}
  margin: {add: 2.0}
  severity: warning
  message: 와셔를 끼운 볼트는 와셔 두께만큼 더 길어야 한다

# 3) 대체 불가 사례: 같은 종류 볼트에서 길이만 다른 대체는 substitutes를 늘리지 않고
#    '대체할 볼트의 값'으로 위 1)번 규칙을 따로 판정한다(결정 3). 같은 홈에 길이 16 mm 볼트를 쓰려는 경우:
#    judge(rule=bolt_length_vs_hole_depth, subject={length: 16}, context={holeDepth: 16}) → 실패
#    (필요 18.0 mm, 부족 2.0 mm) → 화면은 '대체 불가'로 보인다. 새 규칙을 더 쓰지 않는다
```

(대체 판정은 같은 종류 안의 길이 대체를 위해 `substitutes`를 건드리지 않는다. 기존 검사 `Spec._consistent`("다른 분류여야 한다")는 그대로 둔다.)

### 1.3 판정 방식

`기준 = 오른쪽 + margin.add`, `여유 = 왼쪽 − 기준`(`ge`일 때)

| 결과 | 조건 |
|---|---|
| 통과(`ok`) | 만족하고 `여유 > warn_within`(또는 `warn_within` 없음) |
| 조건부(`conditional`) | 만족하지만 `여유 ≤ warn_within` |
| 실패(`no`) | 만족하지 못함. 부족한 양을 이유에 적는다 |
| 알 수 없음(`unknown`) | 왼쪽·오른쪽·문맥 값 중 하나라도 null이다. **추측해 채우지 않는다**(원칙 4) |

기존 `substitutes`의 판정 어휘(`ok / conditional / unknown / no`)와 같게 해서 화면이 한 가지 배지로 그린다.

## 2. 기존 규칙과의 관계와 컴파일러 검사

### 2.1 확장이 아니라 별도 유형으로

| 후보 | 판단 |
|---|---|
| `mates_with` 확장 | **안 한다.** 필수 일치(`blocking`)가 문자열·개념형만이고(`mates_with.check`, 실수 동등 비교 회피) 둘 다 **같은 이름의 속성**을 가져야 한다(`class_props`). 서로 다른 속성·부등호와 모델이 맞지 않는다 |
| `substitutes.absorbs.cover` 일반화 | **참고만 한다.** `cover: {prop, at_least}`가 이미 "대신하는 쪽 값 ≥ 흡수되는 쪽 값"(플랜지 지름 ≥ 와셔 외경)을 비교하지만 연산자·여유·문맥 입력이 없고 대체 판정 안에만 있다. 새 유형은 이 비교를 독립시켜 다른 규칙(대체·짝 판정)이 부를 수 있게 한다 |
| `max_warn` 확장 | **안 한다.** 한 속성을 상수와 비교하는 **등록 검증** 규칙이다(`evaluate`가 이슈를 낸다). 새 유형은 등록 검증에 걸리지 않는다 |
| **새 유형 `fit_check`** | **선택.** `DECLARATIVE = True`(품목 하나를 검증하지 않음, `mates_with`·`substitutes`·`class_trait`와 같은 자리). 플러그인 폴더(`rules/`)에 파일 하나를 더하면 자동 등록된다(`rules/base.py plugins()`) |

### 2.2 컴파일러가 검사할 것(`check`·`check_snapshot`)

- `applies_to`와 `against.class`가 존재하고, `subject.prop`·`against.prop`이 그 분류의 유효 속성이다(`class_props`).
- 두 속성 모두 `decimal`이고 **정규 단위가 같다**(`canonical_unit`: 지금은 둘 다 mm). 다르면 오류(단위 변환 규칙을 만들지 않는다).
- `op`는 허용 목록, `margin.add`·`warn_within`은 0 이상의 수, `op`가 `eq`일 때만 `tol`.
- `against`는 `class`와 `context` 중 정확히 하나. `context` 키는 `properties.yaml`에 decimal로 선언돼 있고 단위가 있다.
- 같은 (왼쪽 분류, 오른쪽, 속성 쌍)에 규칙이 둘 이상이면 오류(`mates_with`의 "한 클래스 쌍에 맞는 규칙은 하나" 원칙).
- lint **W1**(어느 리프의 유효 속성도 아닌 속성)에서 `context`에만 쓰는 속성을 제외한다 → **lint 코드 변경 1건**(승인 항목).

## 3. 입력 데이터

### 3.1 지금 온톨로지에 있는 것과 없는 것(0.14.0 기준, 0.15.0은 `socketSize`만 추가)

| 필요 값 | 상태 |
|---|---|
| 볼트 길이 `length`(mm, 필수, `Bolt` 계열) | **있다** |
| 와셔 두께 `thickness`·내경·외경 | **있다**(`Washer` 계열) |
| 홈 깊이 `holeDepth`(가칭), 나사 구멍 깊이, 체결 두께 | **없다** → 추가 필요 |
| 나사 공칭 지름 숫자값(`threadSize`는 문자열 `M8`) | **없다**. 여유를 지름에 비례시키는 단계(`factor_of`)에서 필요 |
| 홈을 가진 부품 분류(하우징·브라켓·플레이트) | **없다**(`class_map.csv`에서 보류, W4 문제) |

### 3.2 두 가지 입력 방식(결정: 문맥 기반으로 시작)

1. **문맥 기반(권장, 1단계)**: 오른쪽 값을 **호출할 때 PDM이 준다**(CAD에서 잰 홈 깊이). 속성 `holeDepth`는 `properties.yaml`에 선언하되 **어떤 분류에도 붙이지 않는다.** 구조 부품 분류(보류)를 기다리지 않고, **추출 프롬프트·기존 분류의 속성이 늘지 않아** 품목관리에 영향이 없다.
2. **분류 기반(2단계)**: 홈을 가진 분류(`Housing` 등)가 `holeDepth` 속성을 갖는다. 등록된 부품 값으로 판정한다. 구조 부품 분류가 풀려야(구분 속성 또는 `fixed` CR) 쓸 수 있다.

### 3.3 값이 들어오는 경로와 파이프라인 재사용

- **사양서에서**: 기존 업로드 → `extract` → `normalize` → `validate`를 그대로 쓴다. 새 속성만 속성 표에 있으면 같은 경로다.
- **PDM(CAD)에서**: 요청 본문에 `{prop: {value, unit}}`로 받아 서버가 **기존 정규화 함수**(`nodes/normalize.normalize_value`, `snapshot.convert_unit`)로 정규형(mm)으로 바꾼다. 판정 함수는 정규형만 본다. 화면(PDM)이 단위를 바꾸거나 판단하지 않는다(CLAUDE.md '화면에서 판단하지 않는다').
- CAD 치수는 근사값일 수 있다. LPG 작성 세션은 "STEP 정점 기반 `bbox_*_mm`는 곡면 부품에서 작게 나온다"고 적었다. 측정값의 신뢰도를 `inferred` 표시로 넘기면 판정이 `unknown`/`conditional`로 내려가게 하는 방안은 미결 3.

## 4. 판정 결과 형식과 PDM 인터페이스 초안

### 4.1 결과 형식(서버 값만)

```json
{
  "rule_id": "bolt_length_vs_hole_depth",
  "verdict": "no",                       // ok | conditional | no | unknown
  "reasons": [
    {"code": "shortfall", "message": "길이 16 mm가 필요한 18.0 mm(홈 깊이 16.0 + 여유 2.0)보다 짧다",
     "left": {"prop": "length", "value": 16.0, "unit": "mm"},
     "right": {"prop": "holeDepth", "value": 16.0, "unit": "mm"},
     "required": 18.0, "gap": -2.0}
  ],
  "missing": [],                         // unknown일 때 비어 있는 속성
  "basis": {"rule_message": "…", "ontology_version": "0.15.0"}
}
```

- 이유 코드는 닫힌 집합(`shortfall`·`thin_margin`·`value_missing`·`unit_unconvertible`). 이유 문장은 코드가 만든다(LLM 아님. 원칙 3).
- 대체 판정은 기존 `Substitution`(`verdict`, 이유 목록)에 `fit`(위 결과 목록)을 덧붙인다.

### 4.2 호출 형태(초안)

읽기 전용 두 개. 승인 가능 여부·허용 조치를 정하는 값이 아니라 **참고 판정**이다.

| 엔드포인트(가칭) | 입력 | 출력 |
|---|---|---|
| `POST /api/fit/judge` | `subject`(품번 또는 `class_code`+값), `against`(품번·`class_code`+값·`context`), 선택 `rule_id` | 규칙별 결과 목록(위 형식) |
| `POST /api/fit/judge-batch` | 위 입력의 목록(상한은 `settings.api`에 둔다. 예: BOM 줄 수 상한) | 입력 순서대로 결과 |

- **라우트는 service를 부르고 계약 모델로 응답만 한다**(CLAUDE.md '하지 말 것'). 판정은 순수 함수(`judge_fit`)다. 스냅샷은 호출 시점의 현재 버전이고 응답에 `ontology_version`을 남긴다.
- 품번으로 값을 읽는 것은 기존 부품 조회를 쓴다. **Protocol 시그니처가 늘지 않는지는 구현 때 확인이 필요하다**(미검증).
- **`CR-NEXT-mating-rules.md` 8절과의 관계**: 그 CR은 "짝·대체 판정을 부르는 API·화면"을 `contracts.py`·Protocol 변경이 필요해 하지 않았다. 이 설계는 그 남은 일을 `fit_check`에 한해 이어 받는다. 계약 모델(`FitJudgement` 등) 추가, `CONTRACT_VERSION` 올림, `contracts/`·`web/src/contract.gen.ts` 재생성이 따른다. `mates_with`·`substitutes` 판정까지 같은 API로 낼지는 미결 5.
- PDM이 규칙을 직접 읽어 계산하지 않는다(두 곳 구현 방지). Onto_PDM이 같은 Neo4j를 읽는 구조에서도 `:Rule` 노드를 해석해 판정하지 않고 위 API만 부른다.

## 5. PDM의 Operation·AssemblyRule과의 역할 분담

Onto_PDM `assembly-rules-spec.md`(가상 회사 '온토전자' 시연용 목업)에는 `Operation`(체결·용접·압입), `AssemblyRule`·`Condition`(예: `thickness` 범위)·`Parameter`(토크·용접봉 지름)·`Caution`·`Tool`이 있다.

| 질문 | 담당 | 예 |
|---|---|---|
| **이 부품을 여기에 쓸 수 있나, 대신할 수 있나**(가능·불가) | **OPMS** `fit_check`·`mates_with`·`substitutes` | 볼트 길이 ≥ 홈 깊이 + 여유, M8 볼트와 M8 너트 |
| **어떻게 조립하나**(절차·토크·공구·주의) | **PDM** `Operation`·`AssemblyRule` | 이 체결은 몇 Nm으로, 어떤 공구로 |

앞서 제안한 OPMS 쪽 안과 겹치는 부분의 추천(사용자 결정):

| 앞선 제안 | 겹침 | 추천 |
|---|---|---|
| `process_condition`(두께·볼트 규격 → 값·주의) | PDM `AssemblyRule`·`Condition`·`Parameter` | **OPMS에서 만들지 않는다.** PDM이 맡는다. 토크 값은 PDM 규칙으로 |
| `process_method`(결합 ⊃ 용접·볼트 체결) | PDM `Operation` 분류 트리 | **OPMS에 두지 않는다**(용어 원본은 PDM). 단 W1 경고와도 상관이 사라진다 |
| `class_trait` 층위·구매/제작·제조 단계 | PDM `item_type` | 겹침은 있으나 **분류 수준의 사실**이라 OPMS에 두는 안을 유지. PDM은 읽는다 |
| `composed_of`·`process_flow`(포함 관계·단계 순서) | PDM BOM·리비전 | 이 문서 범위 밖. 별도 결정 |

## 6. 품목관리 영향, 승인 항목, 미결정

### 6.1 OPMS 품목관리(등록·중복 판정)에 영향이 없다는 근거

- `fit_check`는 `DECLARATIVE = True`라 클래스의 규칙 목록(`rules`)에 들어가지 않고 등록 검증(`evaluate`)은 항상 이슈 없음을 돌려준다(`mates_with`·`substitutes`와 같다).
- 1단계는 `holeDepth`를 **어떤 분류에도 붙이지 않아** 추출 프롬프트·`property_specs`·중복 판정의 핵심 속성이 바뀌지 않는다.
- 기존 규칙·분류·속성을 바꾸지 않고 **추가만** 한다(적용 전 `ontology diff`로 변경·삭제 0 확인, 재검증 보고 확인).
- **실행으로 확인하지 못했다.** 구현 뒤 `pytest -m "not neo4j"`, `tests/gold`, 챗봇 평가를 돌려 확인해야 한다.

### 6.2 승인 필요 항목(CLAUDE.md '멈추고 물어볼 것')

| 항목 | 내용 |
|---|---|
| `ontology/` 내용 | 속성 `holeDepth`(+ 단위는 `mm`로 기존), 규칙 `fit_check` 1~2건. 버전 0.15.0 → 0.16.0 |
| 규칙 유형 추가(코드) | `rules/fit_check.py` 새 파일, lint W1 예외(`substitutes`는 바꾸지 않는다) |
| 계약 | `contracts.py`에 판정 모델, `CONTRACT_VERSION`, `contracts/`·웹 타입 재생성 |
| 웹 API | 읽기 전용 엔드포인트 2~3개(`settings.api`에 배치 상한) |
| 시험 | 새 규칙 시험, 실제 원본 버전·규칙 수·클래스 집합을 하드코딩한 기존 시험의 기대값(`test_compile.py` 등, `SocketHeadBolt` 때와 같다) |
| PRD·DECISIONS | PRD 9.2절(웹 API)에 판정 API, 범위 확장(사용자 허용: PDM 연결 목적, 품목관리 영향 없음 조건) |
| 의존성 | 없음 |

### 6.3 확정한 결정(11/11, 사용자 "추천대로", `main-07` 전달)

| # | 항목 | 결정 |
|---|---|---|
| 1 | 오른쪽 입력 방식 | **문맥 기반**으로 시작. 홈 깊이는 분류 속성이 아니라 PDM이 호출 때 주는 값 |
| 2 | 여유값 | **고정 mm 값**(`margin.add`)으로 시작. 볼트 굵기에 비례하는 방식(`factor_of`)은 뒤로 미룬다 |
| 3 | CAD 근사 치수 | **모름 또는 조건부로 낮춘다**(`inferred` 표시된 입력은 통과·실패로 단정하지 않는다) |
| 4 | 같은 종류 볼트의 길이만 다른 대체 | **별도 적합성 판정**으로 한다(`substitutes`를 늘리지 않는다). 1.2절 예시 3, `keeps_fit` 제안은 철회 |
| 5 | 판정 API 범위 | **`fit_check`(길이 비교)만**. `mates_with`·`substitutes` 판정은 같은 API로 내지 않는다 |
| 6 | 분류 이름 | **`JointModule`**(조달 방식은 부품 값 `sourcing`). 이 규칙과는 독립 |
| 7 | OPMS 공정 규칙 | OPMS에 `process_condition`·`process_method`를 만들지 않는다. 조립 절차·토크·공구는 PDM |
| 8 | 기준 숫자(나사 끝 여유, 체결 깊이 등)의 출처·담당자 | **담당자 미지정.** 사용자가 따로 지정한다. 지정 전에는 문서·시연의 숫자를 모두 시연용 가정으로 표시하고 기준값으로 쓰지 않는다 |

PDM이 조회 중심 화면으로 바뀌어(11/11) **`fit_check`(`POST /api/fit/judge`)와 작업자용 쉬운 문장 이유는 우선순위를 유지**하고, `POST /parts/match`와 신규 부품 요청 흐름은 보류다. 연동 쪽 확정 4건(자체 품번 발급기는 단독 시연에만, 미보유 `:Part`는 사람 확인 후, `record_origin='pdm'` 없이 검토 경로, `POST /parts/match` 추가·계약 5→6 승인 절차를 이 규칙의 `fit_check`와 묶음)은 `CR-NEXT-parts-match-api.md`에 있다(미구현).

남은 열린 점: **온톨로지 관리자가 사용자 본인인지는 답이 없다.** 그래서 `main` 병합·PR은 계속 보류한다(이 설계의 구현 적용도 관리자 확인 뒤).

## 7. 검증한 것과 못한 것

- 읽어서 확인: `mates_with.py`(필수 일치는 문자열·개념형만, 판정 4종), `substitutes.py`(`cover` 비교, 판정 어휘, `Spec._consistent`), `max_warn.py`(등록 검증 상수 비교), `rules/base.py`(플러그인 자동 등록, 선언형 규칙 요소), `CR-NEXT-mating-rules.md` 8절, 홈 깊이 속성이 현재 온톨로지에 없음.
- 확인 못함: `fit_check` 구현·컴파일·시험, API·계약 변경 영향, Protocol 시그니처 증가 여부, 기존 시험·gold·챗봇 평가에 대한 영향, PDM 화면 연동.
