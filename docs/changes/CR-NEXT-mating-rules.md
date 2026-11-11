# 부품 사이의 관계 정리: 짝(mates_with) · 분류의 기능·특성(class_trait) · 대체(substitutes) · 협력사 공급

- 작성: 11/11, 브랜치 `Isaac0424/온톨로지제안`. 결정은 `docs/DECISIONS.md` D36
- 근거 표기: `파일`, "구현됨"은 코드로 확인한 것, "설계만"은 PRD에만 있고 `src/`에 없는 것, "제안"은 이 문서의 안이다
- 이 문서의 Cypher는 Neo4j 없이 쓴 것이라 **실행해 보지 못했다**. 짝 규칙의 판정·컴파일·동기화 행 변환은 단위 테스트로 확인했다

## 1. 요약

| 항목 | 상태 |
| --- | --- |
| 볼트·너트·와셔 짝 규칙 3개(`bolt_nut`·`bolt_washer`·`nut_washer`) | **구현됨** (규칙 유형 `mates_with`, 4절) |
| 분류의 기능·체결 방식 8개(평와셔=하중 분산, 풀림방지와셔=풀림 방지, 나비볼트=공구 불필요 …) | **구현됨** (규칙 유형 `class_trait`, 5절) |
| 대체 규칙 6개(플랜지볼트·너트가 볼트·너트+평와셔를 대신, 나비↔육각 양방향) | **구현됨** (규칙 유형 `substitutes`, 6절). 온톨로지 0.13.0 |
| 판정을 부르는 API·화면, 협력사 가격·납기, 강도 등급 순서 | 하지 않음. 이유는 8절 |
| 지금 등록된 부품 11개는 모두 볼트다 | 너트·와셔 품번이 없어 **짝 규칙은 아직 맞는 쌍을 하나도 내지 못한다** |

## 2. 지금 있는 관계

### 2.1 부품 쪽 (Neo4j)

| 관계 | 상태 | 뜻 |
| --- | --- | --- |
| `(:Part)-[:INSTANCE_OF]->(:Class)` | 구현됨 | 품번의 클래스(리프) |
| `(:Part)-[:HAS_VALUE {prop}]->(:Concept)` | 구현됨 | 재질·표면처리·톱니 종류 같은 개념형 값. 노드 속성과 같이 갱신 |
| `(:SupplierPart)-[:OF_SUPPLIER]->(:Supplier)`, `(:SupplierPart)-[:REFERS_TO {source, review_id?}]->(:Part)` | 구현됨 | 협력사 품번이 우리 품번을 가리킨다(7절) |
| `(:SourceDoc)-[:DESCRIBES]->(:Part)` | 구현됨 | 사양서가 설명하는 품번 |
| `(:Part)-[:HAS_REVISION]->(:PartRevision)`, `(:Product)-[:HAS_BOM_LINE]->(:BomLine)-[:REFERS_TO]->(:Part)` | 설계만 | 속성 변경 이력, BOM |
| **품번 ↔ 품번** | **저장된 관계 없음** | 중복·유사는 저장하지 않고 등록 때 계산한다(2.3) |

### 2.2 클래스·속성 쪽 (온톨로지, 구현됨)

`SUBCLASS_OF`, `HAS_PROPERTY {required, min, max, 등급}`, `KEY_PROPERTY {blocking, weight, tolerance}`, `DISTINGUISHED_BY`, `(:Rule)-[:APPLIES_TO]->(:Class)`, 이번에 더한 `(:Rule)-[:WITH_CLASS]->(:Class)`.

```
MechanicalPart
└─ Fastener
   ├─ Bolt  ★계열 뿌리   ├─ HexBolt · HexFlangeBolt · HandTightBolt → WingBolt
   ├─ Nut   ★계열 뿌리   ├─ HexNut · HexFlangeNut · HandTightNut → WingNut
   └─ Washer ★계열 뿌리  ├─ FlatWasher · LockWasher → SpringWasher · ToothLockWasher(자기 계열 뿌리)
```

### 2.3 같은 계열 품번끼리: 중복·유사 (저장하지 않고 계산)

- 계열 뿌리(`family_root`) 아래 전체를 한 계열로 보고, **블로킹 속성(`threadSize`) 값이 같은 품번끼리만** 비교한다. 블로킹 키는 `"<family_root>|threadSize=M8"` 꼴로 `:Part.blocking_key`에 저장된다.
- 비교는 핵심 속성의 가중치·허용 오차로 점수를 내고 확정(confirmed)·의심(suspected)으로 나눈다. 값이 없는 쪽이 있으면 확정하지 않는다(D30).
- 계열이 다르면 비교하지 않는다. 그래서 **볼트와 너트는 중복 비교의 대상이 아니고, 둘을 잇는 관계는 이 장에 없었다.** 이번 짝 규칙이 그 자리다.

### 2.4 지금 등록된 부품 (`data/seed` 3개 + `data/demo_seed` 8개)

전부 `HexBolt` 10개와 `HexFlangeBolt` 1개다. 너트·와셔는 0개다.

> 주석(11/11, KAN-130 S6): 이 절은 작성 당시 기준이다. 이후 `data/demo_seed`에 너트·와셔 23개(P-00000000016~038)가 더해졌다(`data/samples/README.md`). `data/seed`와 데모 백엔드(gold)에는 들어가지 않는다.

| 호칭 | 품번 | 같은 호칭의 비교 쌍 |
| --- | --- | --- |
| M5 | 010 | 없음 |
| M6 | 004, 005 | 004(SUS304 아연도금 L20) ↔ 005(SUS316 무처리 L25) |
| M8 | 001, 003 | 001(HexBolt L30) ↔ 003(HexFlangeBolt L25, 플랜지 17) |
| M10 | 002, 006 | 002(SCM435 L40) ↔ 006(SUS304 L50) |
| M12 | 007, 008 | 007(10.9 L60) ↔ 008(12.9 L80) |
| M16 · M20 | 009 · 011 | 없음 |

(품번은 `P-000000000NN`의 NN이다. 호칭이 같아도 길이·재질·표면처리가 다르면 다른 품번이다.)

## 3. 속성 관계 (정리)

속성 15개가 클래스 계열마다 어떤 역할을 하는지다. **볼트·너트·와셔가 같은 속성 이름을 쓰는 것**이 짝 규칙의 전제다(D29·D32).

| 속성 | 자료형 | 볼트 | 너트 | 와셔 | 짝 규칙에서의 역할 |
| --- | --- | --- | --- | --- | --- |
| `threadSize` | 문자열 `M8` | 필수·핵심(블로킹) | 필수·핵심(블로킹) | 필수·핵심(블로킹, "M8용"의 뜻) | **세 규칙 모두의 필수 일치(blocking)** |
| `pitch` | 실수 mm | 필수·핵심 | 필수·핵심 | 없음 | **볼트 ↔ 너트의 비교(match)**. 보통·가는 나사를 가른다 |
| `material` | 개념 | 필수·핵심 | 필수·핵심 | 필수·핵심 | 중복 기준만. 짝과 무관 |
| `surfaceTreatment` | 개념 | 필수·핵심 | 필수·핵심 | 필수·핵심 | 중복 기준만 |
| `length` | 실수 mm | 필수·핵심(±0.2) | — | — | 볼트의 중복 기준 |
| `strengthGrade` | 문자열 | 육각계 필수, 나비볼트 선택 | 필수(나비너트는 선택) | — | 짝과 무관. 대체에서 `confirm`(6절) |
| `widthAcrossFlats` · `flangeDiameter` | 실수 mm | 육각계 선택 · 플랜지 필수·구분 | 육각계 선택 · 플랜지 필수·구분 | — | 구분 속성 |
| `nutHeight` · `wingSpan` · `freeHeight` | 실수 mm | `wingSpan` 선택 | `nutHeight`·`wingSpan` 선택 | `freeHeight` 선택(스프링) | 짝과 무관 |
| `innerDiameter` · `outerDiameter` · `thickness` | 실수 mm | — | — | 필수·핵심 | 와셔의 중복 기준. 구멍(8.4)이 호칭(M8)과 따로 있다 |
| `toothType` | 개념 | — | — | 톱니와셔만 필수·핵심 | 톱니와셔는 자기 계열 |

분류 전체의 사실(기능·공구 필요 여부)은 속성이 아니라 `class_trait`로 둔다(5절).

**"내경이 같고 피치가 같으면 짝"의 해석.** 너트에는 내경 속성이 없다. 너트의 구멍은 호칭(`threadSize`)이 정하므로 호칭 일치가 곧 내경 일치다. 그래서 볼트·너트는 `threadSize`+`pitch`로 본다. 와셔는 `innerDiameter`가 있지만 그것은 맞는 나사보다 큰 구멍 지름(M8에 8.4)이라 호칭이 같은지로 짝을 본다.

## 4. 짝 규칙 (`mates_with`, 구현됨)

```yaml
- {id: bolt_nut,    type: mates_with, applies_to: Bolt, with: Nut,    blocking: threadSize, match: [pitch]}
- {id: bolt_washer, type: mates_with, applies_to: Bolt, with: Washer, blocking: threadSize}
- {id: nut_washer,  type: mates_with, applies_to: Nut,  with: Washer, blocking: threadSize}
```

**판정 넷.** 두 품번의 값(정규형)을 `judge`가 견준다. 순서는 결과에 영향이 없다.

| 판정 | 조건 | 예 |
| --- | --- | --- |
| 무관(`unrelated`) | 블로킹 값이 다르다 | M3 볼트와 M8 너트. 어긋남이 아니라 후보가 아니다 |
| 맞음(`fits`) | 블로킹과 비교 속성이 모두 양쪽에 있고 같다 | M8 피치 1.25 볼트 ↔ M8 피치 1.25 너트 |
| 어긋남(`mismatch`) | 블로킹은 같고 양쪽에 있는 비교 속성이 다르다. 다른 속성 목록이 이유 | M8 보통나사 볼트 ↔ M8 가는나사(1.0) 너트: `pitch` |
| 알 수 없음(`unknown`) | 값이 다른 속성은 없고, 한쪽이 비교 속성(또는 블로킹)을 모른다 | 피치 없는 너트. 맞는다고 하지 않는다 |

**적용 범위.** 규칙은 하위 분류에도 적용된다: `HexBolt`·`WingNut`·`ToothLockWasher` 모두 걸린다. 상위(`Fastener`)는 짝이 아니다. 숫자는 값으로 견준다(0.5 = 0.50).

**피치는 필수이고 관례로 채워진다**(D28·D30). 그래서 이 시스템에서 등록된 볼트·너트의 '알 수 없음'은 드물어야 한다. 값 표에 없는 규격이나 사람이 비운 값만 남는다.

**구현 위치.**

| 파일 | 내용 |
| --- | --- |
| `ontology/rules.yaml`, `ontology/ontology.yaml` | 규칙 3개, 버전 0.12.0 |
| `src/registry/ontology/rules/mates_with.py` | 명세, `judge`, `partners`, `judge_pair` |
| `rules/base.py`, `compile.py` | 두 번째 분류·속성 자료형 확인, 짝 규칙을 클래스 `rules`에서 제외 |
| `loader.py`, `queries.py` | Neo4j `WITH_CLASS` 관계 동기화 |
| `tests/unit/test_rule_mates_with.py` | 41개 |

**Neo4j에서 읽기** (실행해 보지 못함)

```cypher
// 짝 규칙의 분류 쌍
MATCH (r:Rule {type: 'mates_with'})-[:APPLIES_TO]->(a:Class), (r)-[:WITH_CLASS]->(b:Class)
RETURN r.id, a.code, b.code, r.spec_json

// 이 볼트와 호칭·피치가 같은 너트(후보 조회). 판정(맞음·어긋남)은 Python judge가 한다
MATCH (b:Part {part_no: $part_no})
MATCH (n:Part)-[:INSTANCE_OF]->(:Class)-[:SUBCLASS_OF*0..]->(:Class {code: 'Nut'})
WHERE n.threadSize = b.threadSize
RETURN n.part_no, n.pitch
```

## 5. 분류의 기능·체결 방식 (`class_trait`, 구현됨)

부품마다 값이 다른 **속성**(3절)과 달리, 분류 전체가 가진 **사실**이다. 품번은 이 값을 따로 적지 않는다. 개념 체계로 선언하고 하위 분류가 물려받으며, 하위가 같은 체계를 다시 선언하면 가장 가까운 선언이 이긴다.

| 분류 | 기능(`function`) | 체결 방식(`tool_requirement`) |
| --- | --- | --- |
| `Bolt`, `Nut` (하위 포함) | — | 공구 필요 |
| `HandTightBolt`·`HandTightNut` (나비볼트·나비너트) | — | **공구 불필요** (조상의 '공구 필요'를 덮어쓴다) |
| `FlatWasher` | 하중 분산 | — |
| `HexFlangeBolt`, `HexFlangeNut` | **하중 분산** (플랜지가 평와셔 역할) | 공구 필요 |
| `LockWasher` (스프링·톱니와셔) | **풀림 방지** | — |

개념은 `concepts.csv`에 체계 `function`(`LoadDistribution` 하중 분산, `AntiLoosening` 풀림 방지)과 `tool_requirement`(`ToolRequired`, `ToolFree`)로 더했다.

## 6. 대체 (`substitutes`, 구현됨)

대체는 **방향이 있다**("A가 B를 대신한다"가 "B가 A를 대신한다"가 아니다). `applies_to`가 대신하는 쪽, `replaces`가 대신 받는 쪽이다.

| 규칙 | 대신하는 쪽 → 받는 쪽 | 함께 없애는 부품 |
| --- | --- | --- |
| `flange_bolt_for_bolt_washer` | 플랜지볼트 → 육각볼트 | **평와셔** |
| `flange_nut_for_nut_washer` | 플랜지너트 → 육각너트 | **평와셔** |
| `wing_bolt_for_hex_bolt` · `hex_bolt_for_wing_bolt` | 나비볼트 ↔ 육각볼트 (양방향) | — |
| `wing_nut_for_hex_nut` · `hex_nut_for_wing_nut` | 나비너트 ↔ 육각너트 (양방향) | — |

**"플랜지볼트는 볼트와 와셔를 대신하지만 특수 와셔는 못 대신한다"를 데이터로 어떻게 표현했나.** 와셔 이름을 목록에 적지 않았다. 와셔가 하는 **일**을 기준으로 삼았다.

- 흡수(`absorbs`)하려면 그 부품의 기능을 대신하는 쪽도 가져야 한다. 평와셔는 하중 분산, 플랜지볼트도 하중 분산이라 되고, 스프링·톱니와셔는 풀림 방지인데 플랜지볼트는 그 기능이 없어 **못 한다**.
- 컴파일러가 확인한다: 풀림방지·톱니와셔를 흡수하는 규칙을 적으면 `LockWasher의 기능(풀림 방지)을 HexFlangeBolt가 하지 않는다`는 **컴파일 오류**다. 기능이 선언돼 있지 않은 분류를 흡수해도 오류다(대신해도 되는지 알 수 없다).
- 데이터를 바꾸면 결과가 바뀐다: 플랜지에 풀림 방지 기능을 선언하면(예: 톱니 플랜지) 풀림방지와셔를 흡수하는 규칙을 쓸 수 있다. 새 특수 와셔(고무·밀봉)는 기능이 선언되기 전에는 흡수할 수 없다.
- 크기도 본다(`cover`): 플랜지 지름이 와셔 외경 이상이어야 한다. M8 플랜지 17 mm는 평와셔 16 mm를 덮고, 큰 와셔(24 mm)는 덮지 못해 **불가**다.

**판정 넷과 이유.** 부품의 값(정규형)을 넣으면 판정과 이유 목록을 돌려준다.

| 판정 | 조건 | 예 |
| --- | --- | --- |
| 가능(`ok`) | `same`이 같고, `confirm`이 같거나 원품에 값이 없고, 특성이 같고, 흡수가 성립 | M8 플랜지볼트(지름 17)가 M8 육각볼트 + 평와셔(외경 16) |
| 조건부(`conditional`) | `confirm` 속성이 다르거나 대신하는 쪽에 값이 없다, 또는 두 분류의 특성이 다르다 | **나비볼트가 육각볼트**: 이유 `공구 필요 → 공구 불필요`, `strengthGrade` 값 없음 |
| 알 수 없음(`unknown`) | `same`이나 `cover`에 필요한 값을 한쪽이 모른다 | 와셔 외경이 등록되지 않음 |
| 불가(`no`) | `same`이 다르다, 흡수할 수 없는 부품(기능 부족·규칙에 없는 분류), 덮지 못함, 규칙의 분류 쌍이 아님 | 플랜지볼트가 볼트 + **스프링와셔**: `기능(풀림 방지)을 HexFlangeBolt가 하지 않는다` |

`same`은 호칭·피치·길이, `confirm`은 재질·표면처리·강도 등급이다. 나쁜 판정이 이긴다(불가 > 알 수 없음 > 조건부 > 가능).

**구현 위치.**

| 파일 | 내용 |
| --- | --- |
| `ontology/rules.yaml`, `ontology/vocab/concepts.csv`, `ontology/ontology.yaml` | 특성 8 + 대체 6 규칙, 개념 4개, 버전 0.13.0 |
| `rules/class_trait.py` | `traits_of`(상속), `functions_of`, 체계·값·중복 선언 검사 |
| `rules/substitutes.py` | 명세, `judge_substitution`, `replacements_for`, `replaceable_by`, 기능 일관성 검사 |
| `rules/base.py`, `compile.py`, `lint.py` | 분류별 필요 속성, 펼친 뒤 검사, 규칙이 쓰는 체계를 W1에서 제외 |
| `tests/unit/test_rule_class_trait.py`, `test_rule_substitutes.py` | 새 테스트 |

## 7. 협력사가 부품을 파는 관계

**모델 (구현됨).** 협력사는 **자기 품번으로** 우리 부품을 판다.

```
(:Supplier {code, name}) ←[:OF_SUPPLIER]— (:SupplierPart {key, supplier_part_no}) —[:REFERS_TO {source, review_id?}]→ (:Part)
```

| 규칙 | 내용 |
| --- | --- |
| 협력사 코드 | 온톨로지가 아니라 제품 데이터다. `suppliers.yaml`(`data/seed`, `data/demo_seed`, `registry seed load`)에 있는 코드만 받는다 |
| 키 | `key = "<협력사>\|<정규화한 협력사 품번>"`. 한 협력사 품번은 **품번 하나만** 가리킨다(`supplier_part_taken`) |
| 다대다 | 한 품번을 **여러 협력사·여러 협력사 품번**이 가리킬 수 있다 |
| 출처 | `REFERS_TO.source`는 `input`·`document`·`seed`. 처음 연결한 쪽의 값이고 바뀌지 않는다. 문서에서 읽은 협력사 품번은 사람이 확인해야 저장된다 |
| 파생 | `협력사 –판다→ 품번`은 저장하지 않고 위 두 관계를 이은 경로다 |

**지금 데이터** (시드 + 데모 시드): 협력사 4곳(A~D), 협력사 품번 8개, 공급이 있는 품번 4개 / 11개.

| 품번 | 호칭·종류 | 공급 협력사(협력사 품번) |
| --- | --- | --- |
| 001 | M8 HexBolt | B(HB-0830) |
| 004 | M6 HexBolt | A(GF-0620), C(SR-0620), D(DH-0620) |
| 007 | M12 HexBolt | C(SR-1260) |
| 009 | M16 HexBolt | D(DH-16100), A(GF-16100), B(HB-16100) |

나머지 7개 품번은 공급처가 없다.

**없는 것.** 가격, 납기, 최소 주문 수량, 단종은 모델에 없다(챗봇 문서도 "협력사 가격은 온톨로지 구현 뒤 스킬로 추가"로 미뤘다).

**세 관계를 이으면** 나오는 질문 (실행해 보지 못함)

```cypher
// 이 품번의 공급처
MATCH (p:Part {part_no: $part_no})<-[:REFERS_TO]-(sp:SupplierPart)-[:OF_SUPPLIER]->(s:Supplier)
RETURN s.code, sp.supplier_part_no

// 이 볼트의 맞는 너트(호칭 같음 후보)와 그 너트를 파는 협력사. 피치 판정은 Python judge가 한다
MATCH (b:Part {part_no: $part_no})
MATCH (n:Part)-[:INSTANCE_OF]->(:Class)-[:SUBCLASS_OF*0..]->(:Class {code: 'Nut'})
WHERE n.threadSize = b.threadSize
OPTIONAL MATCH (n)<-[:REFERS_TO]-(sp:SupplierPart)-[:OF_SUPPLIER]->(s:Supplier)
RETURN n.part_no, n.pitch, collect({supplier: s.code, supplier_part_no: sp.supplier_part_no}) AS suppliers
```

## 8. 하지 않은 것과 남은 일

| 항목 | 이유 |
| --- | --- |
| 짝·대체 판정을 부르는 API·화면 | 저장소 Protocol 시그니처와 `contracts.py` 변경이 필요하다(CLAUDE.md '멈추고 물어볼 것'). `partners`·`replacements_for`가 분류 쌍을, `judge_pair`·`judge_substitution`이 판정을 주므로 A-22 속성 검색으로 후보를 읽고 판정만 더하면 된다 |
| **강도 등급의 순서** | 문자열이고 순서가 정의돼 있지 않다(8.8 < 10.9 < 12.9, A2-70 < A4-80, 두 체계는 서로 비교 불가). 지금은 `confirm`으로 '다르면 확인'만 한다. 순서를 정하면 `confirm`을 '같거나 더 높음'으로 넓힐 수 있다 |
| 볼트-너트 강도 등급 짝 | 같음이 아니라 순서 관계라 `mates_with`로 못 쓴다. 위와 같은 이유로 보류 |
| 계약 `OntologyDiffSection`·웹 생성 타입 | 새 구간 없이 기존 `rule` 구간으로 흘렸다. 스키마 화면에는 규칙 유형과 `spec_json`이 보이고, 분류의 기능·특성은 `spec_json` 안에만 있다 |
| 챗봇 관계 추출기 | 스키마 뷰(계약)에 `with`·`replaces`·`trait`가 없다. 챗봇 문서 2~3절 절차가 먼저다 |
| Neo4j 통합 테스트 | 이 환경에 Neo4j가 없어 `test_ontology_versions_neo4j`와 위 Cypher를 돌리지 못했다. 행 변환(`graph_rows`)과 쿼리 문자열은 단위 테스트로 본다 |
| 협력사 단위 대체 | "이 협력사 품번 대신 저 협력사 품번"은 위 대체 판정과 7절의 공급 관계를 이으면 되지만 만들지 않았다 |

**도메인 확인이 필요한 값** (제가 정한 것이라 틀릴 수 있다)

1. 플랜지 지름이 와셔 외경 이상이면 덮는다는 기준.
2. 풀림방지와셔의 기능을 '풀림 방지' 하나로만 선언한 것(스프링와셔의 하중 분산 효과는 선언하지 않았다).
3. 나비↔육각 대체를 '조건부'로 둔 것과 `confirm`에 넣은 속성(재질·표면처리·강도 등급).
4. 톱니 플랜지처럼 풀림 방지를 겸하는 플랜지 분류는 아직 없다.
