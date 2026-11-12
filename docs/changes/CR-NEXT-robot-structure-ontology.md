# CR-NEXT 로봇 팔 기준 부품 포함 체계·제작 단위·제조 단계 온톨로지

- 상태: **초안 v2(승인 전, 11/11 사용자 답변 반영은 8절)**. `ontology/`·코드·테스트·settings·contracts·web은 바꾸지 않았다. 이 문서만 있다(CLAUDE.md '멈추고 물어볼 것').
- 작성: 2026-11-11, 기준 브랜치 `KAN-130-챗봇-기능-개선` `7c19ff9`, 온톨로지 0.14.0. 앞선 초안 `CR-NEXT-robot-parts-ontology.md`(0.15.0: 부품·장비 클래스) 위에 쌓는다.
- 근거 자료: HCR-A(2G) 사용설명서 KR·EN V2.2, STEP 조립 구조 4개(HCR-3A·5A·12A 본체, 컨트롤러). **제조 단계에 대한 자료는 이 입력에 없다**(1.3절).
- 요청(사용자 11/11): 로봇 팔 기준으로 ① 부품 포함 체계 ② 제작 단위 체계에 따른 필요 부품 ③ 제조업 단계를 온톨로지로 표현.

## 0. 한 줄 결론

세 가지는 성격이 달라 **세 축**으로 나눈다. 축 1(제작 단위)과 축 3의 '어느 단계에서 만드는가'는 **지금 있는 `class_trait` 규칙과 개념 체계만으로 되고**, 초안을 `ontology/` 복사본에 적용해 **컴파일 성공·lint 오류 0·경고 0·추가만(minor, 0.14.0 → 0.16.0)**임을 실행으로 확인했다. 축 2(포함 관계와 필요 수량)와 단계 순서는 **지금 규칙 유형으로 표현할 수 없어** 규칙 유형 2개(`composed_of`, `process_flow`) 추가가 필요하다. 이건 코드 변경이라 승인이 필요하고, 이 문서는 명세와 예시만 쓴다(검증 안 함).

## 1. 사실 확인

### 1.1 지금 온톨로지가 표현할 수 있는 것

| 표현하려는 것 | 지금 도구 | 가능한가 |
|---|---|---|
| 분류 전체의 사실(제작 단위, 구매/제작, 만드는 단계) | `class_trait`(체계별 개념, 하위 분류가 상속) | **가능**(실행 확인, 3절) |
| A가 B를 포함한다(수량 포함) | `relations.yaml`의 `matesWith`류는 **같은 속성 값이 맞는 두 품목**을 잇는 계산형이고 `match`가 1개 이상 필요(`spec.py RelationPairSpec`) | **불가**. 분류 수준 포함과 수량이 없다 |
| 개체 단위 BOM | PRD 확장 '제품과 BOM'(D8): `:Product-[:HAS_BOM_LINE]->:BomLine-[:REFERS_TO]->:Part`. 구현 전 | 확장 예정(인스턴스 쪽) |
| 단계의 순서 | 개념에는 `broader`(상하)만 있고 순서가 없다 | **불가** |

### 1.2 STEP 조립 구조로 본 실제 포함 체계(`step_tree.py`로 추출, 상위 반복 횟수를 곱한 수량)

| 구성 | HCR-3A | HCR-5A | HCR-12A |
|---|---|---|---|
| 본체 아래 모듈 | 베이스, J1~J6 관절 6개, 툴 I/O | 베이스, J1~J4와 J5_J6 2개(=6), 툴 I/O | 1·2번 암, J1, J2, **J3_J4(두 관절)**, **J5_J6(두 관절)**, 툴 I/O (**베이스 모듈 없음**) |
| 관절 모듈 안 | 하우징 1, 하우징 커버 1, 회전 링 1, 러브 밴드 1, 커버 볼트 3 | 같은 구성, 커버 볼트 4 | 하우징, 커버 1~2, M3·M4 볼트 8~16. 회전 링·러브 밴드 없음 |
| 툴 I/O 모듈 | GPIO 커넥터 1 + EtherCAT 1 | GPIO **2** + EtherCAT 1 | GPIO **2** + EtherCAT 1 |
| 암 링크 | 엘보 암 1 | 엘보 암 + 어퍼 암 | 1번 암 + 2번 암 |

읽을 점 세 가지.
1. **관절 수는 3모델 모두 6이지만 관절 모듈 개수는 6·6·4다.** 12A는 한 모듈이 두 관절을 맡는다. 그래서 '관절 모듈 6개'로 적으면 틀리고 '맡은 관절 수의 합 = 자유도'로 적어야 맞다(`jointsCovered`, 4.2절 `balance`).
2. **툴 I/O의 GPIO 수(1·2·2)가 사양서의 툴 커넥터 디지털 입력 수(2·4·4)와 같은 규칙으로 맞는다**(포트당 2). 구조와 사양이 이어진다는 증거다.
3. **모델마다 있거나 없는 부품이 있다**(베이스 모듈, 회전 링, 러브 밴드). 필요 부품은 '반드시 1'이 아니라 **최소·최대 범위**여야 한다.

### 1.3 제조 단계는 자료에 없다

사용설명서는 설치·운영·유지보수를 다루고 STEP은 형상이다. **가공·표면처리·조립·검사 같은 제조 단계는 이 자료에서 읽을 수 없다.** 아래 단계 목록은 일반 제조 흐름의 **제안**이며 사용자(도메인 담당)가 확정해야 한다(Q2). 일부러 세부 공정(절삭·판금·주조)은 넣지 않았다. 공장마다 달라 근거 없이 정할 수 없다.

## 2. 세 축의 설계

### 축 1. 제작 단위 체계(어느 층위의 물건인가)

개념 체계 `assembly_level` 5단계(제안). 층위는 STEP의 실제 깊이와 맞춘다.

| 개념 | 뜻 | 근거(STEP) | 이 분류들 |
|---|---|---|---|
| `System` | 시스템 | 사용설명서 1.3 '시스템 기본 구성'(암+컨트롤러+펜던트+케이블) | (초안에 클래스 없음. 제품 확장) |
| `Unit` | 단위 장비 | 본체 `BODY_*_ASM`, 컨트롤러 | `Equipment` 아래(`RobotArm`·`RobotController`·`TeachPendant`) |
| `Module` | 모듈 | 본체 바로 아래 `*_ASSY` | `Assembly` 아래(`JointModule`·`ToolIOModule`) |
| `Component` | 단품 | `*_HOUSING`, `*_COVER`, `*_ARM` | **보류**(2.4절, W4) |
| `StandardPart` | 규격품 | 볼트·커넥터·케이블 | `Fastener`·`ElectricalPart` 아래 |

층위는 **분류의 특성**이다. 부품마다 값이 다른 속성이 아니라 분류 전체의 사실이므로 `class_trait`(`trait: assembly_level`)로 선언하고 하위 분류가 상속한다. 층위의 순서는 저장하지 않는다. 순서는 포함 관계(축 2)가 비순환이면 정해지기 때문이다.

### 축 2. 부품 포함 체계와 필요 부품(분류 수준 BOM 틀)

**분류 수준(온톨로지)**과 **개체 수준(BOM)** 을 나눈다.
- 온톨로지에는 '로봇 팔은 어떤 분류를 몇 개 필요로 하는가'(틀)만 둔다.
- 특정 HCR-3A 한 대의 실제 구성은 PRD 확장 '제품과 BOM'의 `:BomLine`이다. 틀은 그 BOM이 빠짐·초과 없이 구성됐는지 **검사하는 기준**이 된다(5단계).

새 규칙 유형 `composed_of`(선언형. 품목 한 개를 검증하지 않아 등록 검증에는 걸리지 않는다. `mates_with`와 같은 자리):

```yaml
- id: robot_arm_composition
  type: composed_of
  applies_to: RobotArm
  parts:
    - {class: JointModule,  balance: {sum: jointsCovered, equals: degreesOfFreedom}}   # 담당 관절 수의 합 = 자유도(12A의 4모듈=6관절)
    - {class: ToolIOModule, qty: {min: 1, max: 1}}
    - {class: BaseModule,   qty: {min: 0, max: 1}}      # 12A에는 없다
    - {class: ArmLink,      qty: {min: 1, max: 2}}      # 3A 1개, 5A·12A 2개
  severity: warning
  message: 로봇 팔은 관절 모듈(관절 수의 합이 자유도), 툴 I/O 모듈, 암 링크로 이루어진다
- id: joint_module_composition
  type: composed_of
  applies_to: JointModule
  parts:
    - {class: Housing,       qty: {min: 1, max: 1}}
    - {class: HousingCover,  qty: {min: 1, max: 2}}
    - {class: RotationRing,  qty: {min: 0, max: 1}}     # 12A에는 없다
    - {class: Fastener,      qty: {min: 1}}             # 상위 분류 Fastener는 하위(볼트·너트·와셔)를 모두 받는다
```

컴파일 검사(제안): 분류가 있다, `min ≤ max`, 같은 분류가 두 번 나오지 않는다, **포함 관계에 순환이 없다**, `balance.sum`은 자식 분류의 decimal 속성이고 `equals`는 부모의 decimal 속성이다, 한 분류에 선언이 둘이 아니다. 하위 분류는 부모의 선언을 상속한다(`class_trait`와 같은 규칙).

### 축 3. 제조 단계

세 조각으로 나눈다.

| 조각 | 표현 | 도구 |
|---|---|---|
| 3a. 단계 목록 | 개념 체계 `process_stage`(구매 → 가공·제작 → 표면처리 → 모듈 조립 → 최종 조립 → 검사·시험 → 포장, **제안**) | 데이터만(개념) |
| 3b. 분류별 '어느 단계에서 만들어지는가', 구매/제작 | `class_trait`(`process_stage`, `sourcing`) | 데이터만(**검증함**) |
| 3c. 단계의 **순서**와 일관성 | 새 규칙 유형 `process_flow` | 코드 필요 |

```yaml
- id: robot_manufacturing_flow
  type: process_flow
  applies_to: Equipment          # 이 계열의 제작 순서
  stages: [Procurement, Fabrication, Finishing, SubAssembly, FinalAssembly, Inspection, Packaging]
  severity: warning
  message: 로봇 장비는 구매·가공 → 표면처리 → 모듈 조립 → 최종 조립 → 검사 → 포장 순으로 만든다
```

`process_flow`의 컴파일 검사가 이 설계의 핵심 이득이다. **구조(축 2)와 단계(축 3)가 모순되지 않는지 기계로 본다.** 부모 분류의 단계는 자식 분류의 단계보다 앞서면 안 된다(관절 모듈이 '모듈 조립'인데 그 안의 볼트가 '최종 조립' 이후에 들어오면 오류).

**제작 순서는 저장하지 않고 포함 관계에서 계산한다.** 자식이 모두 만들어져야 부모를 조립하므로, 로봇 팔의 제작 경로는 포함 그래프의 위상 순서(규격품 구매 → 관절·툴 I/O 모듈 조립 → 로봇 팔 최종 조립)로 나온다. 단계마다 '이 단계에서 소비하는 분류 → 만드는 분류'는 `composed_of`와 분류의 `process_stage` 특성의 조합이라 따로 쓰지 않는다. 중복을 피하려는 선택이다(D3).

## 3. 데이터만으로 되는 부분의 초안(검증 완료)

앞선 초안(0.15.0) 위에 덧붙인 내용이다. **실제 `ontology/`에는 적용하지 않았다.**

### 3.1 `classes.yaml`(추가분)

```yaml
  # ---- 구조·제작 단위(초안) ----
  Assembly:
    label: {ko: 조립품, en: Assembly}
    definition: 여러 부품을 조립해 한 덩어리로 만든 중간 단위
  JointModule:
    parent: Assembly
    label: {ko: 관절 모듈, en: Joint module}
    definition: 로봇 팔의 관절 한 곳(또는 두 곳)을 이루는 조립품
    distinguishing_properties: [jointsCovered]
    key_properties:
      - {prop: modelName, blocking: true, weight: 1}
      - {prop: jointsCovered, weight: 1, tolerance: 0, tolerance_type: absolute}
  ToolIOModule:
    parent: Assembly
    label: {ko: 툴 I/O 모듈, en: Tool I/O module}
    definition: 로봇 팔 끝에서 툴에 전원·신호를 잇는 커넥터 조립품
    distinguishing_properties: [gpioPorts]
    key_properties:
      - {prop: modelName, blocking: true, weight: 1}
      - {prop: gpioPorts, weight: 1, tolerance: 0, tolerance_type: absolute}
```

### 3.2 `properties.yaml`·`constraints.yaml`(추가분)

```yaml
  # ---- 구조·제작 단위(초안) ----
  jointsCovered:    {label: {ko: 담당 관절 수, en: Joints covered}, datatype: decimal}
  gpioPorts:        {label: {ko: GPIO 포트 수, en: GPIO ports}, datatype: decimal}
  # ---- 구조·제작 단위(초안) ----
  JointModule:
    modelName:        {required: true}
    jointsCovered:    {required: true, min: 1}
  ToolIOModule:
    modelName:        {required: true}
    gpioPorts:        {required: true, min: 1}
```

### 3.3 `vocab/concepts.csv`(추가분)

```csv
assembly_level,System,시스템,,true,false
assembly_level,Unit,단위 장비,,true,false
assembly_level,Module,모듈,,true,false
assembly_level,Component,단품,,true,false
assembly_level,StandardPart,규격품,,true,false
sourcing,Make,자체 제작,,true,false
sourcing,Buy,구매,,true,false
process_stage,Procurement,구매,,true,false
process_stage,Fabrication,가공·제작,,true,false
process_stage,Finishing,표면처리,,true,false
process_stage,SubAssembly,모듈 조립,,true,false
process_stage,FinalAssembly,최종 조립,,true,false
process_stage,Inspection,검사·시험,,true,false
process_stage,Packaging,포장,,true,false
```

### 3.4 `rules.yaml`(추가분: 분류의 특성)

```yaml
  # ---- 구조·제작 단위(초안): 분류의 특성(class_trait). 데이터만으로 된다 ----
  - {id: fastener_level,      type: class_trait, applies_to: Fastener,       trait: assembly_level, values: [StandardPart], severity: warning, message: 체결 부품은 규격품이다}
  - {id: fastener_sourcing,   type: class_trait, applies_to: Fastener,       trait: sourcing,       values: [Buy],          severity: warning, message: 체결 부품은 구매한다}
  - {id: fastener_stage,      type: class_trait, applies_to: Fastener,       trait: process_stage,   values: [Procurement], severity: warning, message: 체결 부품은 구매 단계에서 들어온다}
  - {id: electrical_level,    type: class_trait, applies_to: ElectricalPart, trait: assembly_level, values: [StandardPart], severity: warning, message: 케이블·커넥터는 규격품이다}
  - {id: electrical_sourcing, type: class_trait, applies_to: ElectricalPart, trait: sourcing,       values: [Buy],          severity: warning, message: 케이블·커넥터는 구매한다}
  - {id: electrical_stage,    type: class_trait, applies_to: ElectricalPart, trait: process_stage,   values: [Procurement], severity: warning, message: 케이블·커넥터는 구매 단계에서 들어온다}
  - {id: equipment_level,     type: class_trait, applies_to: Equipment,      trait: assembly_level, values: [Unit],          severity: warning, message: 로봇 암·컨트롤러·펜던트는 단위 장비다}
  - {id: robot_arm_stage,     type: class_trait, applies_to: RobotArm,       trait: process_stage,   values: [FinalAssembly], severity: warning, message: 로봇 암은 최종 조립 단계에서 만들어진다}
  - {id: assembly_level,      type: class_trait, applies_to: Assembly,       trait: assembly_level, values: [Module],        severity: warning, message: 조립품은 모듈 단위다}
  - {id: assembly_stage,      type: class_trait, applies_to: Assembly,       trait: process_stage,   values: [SubAssembly],   severity: warning, message: 모듈은 모듈 조립 단계에서 만들어진다}
```

### 3.5 실행으로 확인한 것

| 검사 | 결과 |
|---|---|
| 컴파일(앞선 초안 + 이 초안) | 성공. 클래스 17 → 31 |
| lint | **오류 0, 경고 0** |
| diff(현재 0.14.0 → 0.16.0) | 클래스 +14, 속성 +20, 개념 +19, 규칙 +10, 단위 +3, **변경·삭제 0**, bump = minor |
| 특성 상속(`traits_of`) | `HexBolt`·`FlatWasher` = 규격품·구매·구매 단계, `RobotArm` = 단위 장비·최종 조립, `JointModule`·`ToolIOModule` = 모듈·모듈 조립, `LocatingPin` = 없음(근거가 없어 선언하지 않았다) |

## 4. 설계 결정

| 번호 | 결정 | 근거 |
|---|---|---|
| D1 | 온톨로지는 **분류 수준의 틀**, 개체의 실제 구성은 BOM(`:BomLine`, D8)이다. 둘을 섞지 않는다 | 원칙 1(규칙은 데이터), PRD 확장 '제품과 BOM'. 모델마다 구성이 달라(1.2절) 틀에는 범위만 둔다 |
| D2 | 수량은 `min`·`max`와 `balance`(속성 합 = 속성)로 적는다. 고정 개수로 적지 않는다 | 1.2절 관찰 1·3 |
| D3 | 제작 순서와 '소비→생산'은 따로 저장하지 않고 포함 관계와 단계 특성에서 **계산한다** | 같은 사실을 두 곳에 쓰면 어긋난다 |
| D4 | 제작 단위·구매/제작·단계는 부품 값이 아니라 **분류의 특성**이다(`class_trait`) | 기존 `function`·`tool_requirement`와 같은 방식. 코드 변경 없음 |
| D5 | 근거 없는 선언은 하지 않는다. `LocatingPin`·`BoltCover`의 구매/제작, `RobotController`·`TeachPendant`의 단계, 단품층 전부 | 원칙 4. 문서에 없다 |
| D6 | 단품층(`Housing`·`HousingCover`·`ArmLink`·`RotationRing`)은 **보류**한다. 같은 부모의 리프 분류는 서로 구분 속성이 달라야 하는데(lint W4, 제안 검사에서는 L5 오류) 이 부품들은 문서에서 구분할 속성이 없다. 머리 모양 개념으로 구분하는 `CR-NEXT-head-type-ontology`의 '클래스의 고정 값(`fixed`)'이 먼저 필요하다 | `lint.py _siblings`, 해당 CR |
| D7 | `RotationRing`·`러브 밴드`의 정의는 문서에 없다. 이름(`RUB_BAND`)만으로 정의를 지어내지 않는다 | 원칙 4 |
| D8 | 구조 규칙은 **관리자가 `rules.yaml`을 직접 PR**로 바꾼다. 온톨로지 제안 적용 명령은 `rules.yaml`을 쓰지 않는다 | PRD 10.2절 '원본에 덧붙이기'(apply 대상은 classes·properties·constraints·concepts·terms), 원칙 2 |

## 5. 단계와 승인

| 단계 | 내용 | 승인 | 검증 |
|---|---|---|---|
| S1 | 3절 초안(제작 단위·구매/제작·단계 특성, 모듈 분류 2개, `units.csv`) | `ontology/` 내용 변경, `units.csv` 직접 수정 | **완료(복사본)** |
| S2 | `composed_of` 규칙 유형(`src/registry/ontology/rules/composed_of.py`, 컴파일 검사, diff 반영) + 구조 규칙 2개 | 규칙 유형 추가(코드) | 미검증 |
| S3 | `process_flow` 규칙 유형 + 구조·단계 일관성 검사 | 규칙 유형 추가(코드) | 미검증 |
| S4 | 읽기 전용 조회: 챗봇 스킬 `part_structure`(무엇이 필요한가·어디에 쓰이나), `process_route`(제작 경로). 선언형 규칙은 이미 `schema_view().rules[].spec_json`에 실리므로 **계약 변경 없음** | 챗봇 스킬 추가(계획 프롬프트 한도 여유 약 25자라 설명을 줄여야 한다) | 미검증 |
| S5 | 개체 BOM(D8)과 연결: BOM이 `composed_of` 틀에 맞는지(빠짐·초과·`balance`) 검사 | 제품·BOM 확장 승인 | 미검증 |
| 보류 | 단품층 분류(D6) | head-type CR 선행 | — |

## 6. 확인하지 못한 것

- S2·S3·S5는 코드가 없어 **전혀 실행하지 않았다.** 위 YAML 예시는 명세이며 컴파일되지 않는다.
- 단계 목록과 층위 5단계는 일반 제조 지식에 기댄 **제안**이다. 자사 공정과 다를 수 있다.
- STEP 구조는 CAD 조립 계층이지 제조 공정 순서가 아니다. 'CAD 조립 계층 = 제작 단위'라는 대응은 가정이다(Q1).
- 이전 CSV의 CAD 수량은 상위 조립품의 반복 횟수를 곱하지 않았다(5A `HCR_COVER_BOLT_2` 4개로 적었으나 실제 8개). **이번에 곱해서 CSV를 고쳤다.**

## 7. 질문(사용자 결정)

1. **'제작 단위 체계'를 이 5층(시스템·단위 장비·모듈·단품·규격품)으로 이해하면 되는가?** 자사 표준 층위(예: 유닛·서브어셈블리·파트)가 있으면 그대로 쓴다.
2. **자사의 실제 제조 단계(공정 목록과 순서)를 알려 달라.** 지금 7단계는 제안이다. 가공 세부 공정(절삭·판금 등)을 온톨로지에 넣을지도 정해야 한다.
3. 모듈·단품은 **자체 제작인가 구매인가**(`sourcing`). 지금은 규격품만 구매로 선언했다.
4. 온톨로지에 분류 수준 틀(`composed_of`)이 꼭 필요한가, 개체 BOM만으로 충분한가? 틀이 있으면 빠짐 검사·필요 부품 질의가 되지만 규칙 유형 코드가 늘어난다.
5. S1을 먼저 적용해 볼까, 아니면 구조 규칙(S2·S3)까지 같이 설계를 확정하고 한 번에 적용할까?

---

## 8. 사용자 답변(11/11)과 반영(v2)

### 8.1 용어(제조 배경이 없는 독자용)

| 용어 | 뜻 | 이 자료의 예 |
|---|---|---|
| 하우징(housing) | 부품을 안에 넣고 감싸는 **몸체·껍데기**. 모터·감속기·회로가 들어가는 금속 케이스 | `HCR3A_J1_HOUSING_R1` = 1번 관절의 몸통 |
| 어셈블리(assembly, `ASM`·`ASSY`) = 서브어셈블리 | 최종 제품을 만들기 전에 **따로 조립해 두는 중간 덩어리**. 이 문서의 '모듈'(③층)과 같은 층이다 | `HCR3A_J1_ASSY_R1_ASM` = 하우징 + 커버 + 링 + 볼트를 조립한 1번 관절 |

CAD·PDM에서는 이름 끝의 `_ASM`·`ASSY`가 '조립품'이라는 표시다.

### 8.2 OPMS의 자리와 범위

- 제품 수명 흐름은 연구개발 → 구매 → 제조 → 물류이고, **OPMS는 구매 전에 품번을 등록하고 일괄 관리하는 시스템**이다(사용자 설명).
- 이번 요청은 OPMS 온톨로지에 **제조 단계와 만드는 방법의 지식**을 넣고 OPMS와 PDM을 연결하는 것이다. 사용자 결정: **모듈·단품은 직접 제조한다**(Q3).
- **PRD 대조(CLAUDE.md: PRD와 충돌하면 멈추고 묻는다).** PRD 2절은 설계 변경·발주·재고를 범위 밖으로 두고 제조 공정 지식은 다루지 않는다. 즉 **범위 확장**이다. 사용자가 확장을 결정했으므로 이 문서는 그대로 설계하되, PRD·DECISIONS 반영은 사용자 승인 뒤에 한다(이 문서는 둘을 바꾸지 않았다). PRD에 넣을 문장 초안: "온톨로지는 부품 분류 외에 제작 단위 층위, 포함 관계(필요 부품), 제조 단계, 결합 방법과 공정 조건을 읽기 전용 지식으로 가진다. 공정 라우팅 실행·작업 지시·설비 연동은 범위 밖이다."

### 8.3 PDM 쪽 증거(STEP 메타데이터에서 읽음)

STEP의 부품마다 PDM 속성이 붙어 있다. 사람 이름 같은 값은 보지 않았다.

| 항목 | 확인한 사실 |
|---|---|
| 속성 이름 | `PART_NO`, `PART_NAME`, `SPEC`, `SIZE`, `REMARK`, `REV_NO`, `RELEASED_DATE`, `PTC_WM_*`(위치·수명주기·버전 등). `PTC_WM_` 접두는 PTC Windchill 계열로 보이고, 수명주기 값 `TechWin_EPM_LC`가 6건 있다. **어느 PDM인지는 확인이 필요하다** |
| `PART_NO` 값 | 본체 STEP 3개는 전부 `[PLM]`(34·36·30건), 컨트롤러는 41건 중 38건이 `[PLM]`이고 **실제 번호는 3건**(`FC28-…`·`FC29-…`). `[PLM]`은 입력 전 **자리표시자로 보인다**(추정) |
| `SPEC` 값 | 구매 부품 규격이 들어 있다(`M4X15`, `1424230` 등). 대부분은 `-` |

해석: **CAD에는 부품이 있지만 PDM 품번이 비어 있는 경우가 대부분**이다. OPMS가 품번을 발급·등록하는 자리와 정확히 맞는다.

연결 설계(1차 제안):
1. **키는 분류 코드와 OPMS 품번**이다. PDM의 `PART_NO`에 OPMS 품번(`P-` + 11자리)을 채운다.
2. **방향은 OPMS → PDM이 기본**이다. OPMS가 품번·분류·'이 분류의 표준 제조 정보'(필요 부품, 제조 단계, 결합 방법, 공정 조건)를 읽기 전용으로 내보낸다. PDM의 도면·라우팅 실행은 PDM이 맡는다.
3. **PDM → OPMS**는 CAD 속성(`PART_NAME`·`SPEC`·`SIZE`)을 표로 뽑아 사양서로 올리는 방식을 쓴다. 지금 입력 경로(csv·xlsx)를 그대로 쓸 수 있고, 이 문서의 CSV 추출이 그 모양이다.
4. 연동 방식(API·파일)은 PDM 확인 전에는 정하지 않는다. 내보내기는 `PartExport` 계약 변경이라 별도 CR이다.

### 8.4 클래스 구조와 결합 방법(용접·볼트 체결)

사용자 제안: "커버를 상위 클래스로 두고 아래에 ~~커버를 적고, 커버를 고정하려고 용접하는지 볼트·너트를 쓰는지 정리한다". **가능하다.**

| 단계 | 내용 | 방식 | 검증 |
|---|---|---|---|
| 상위 분류 | `Cover`(커버)가 허용하는 결합 방법 `joining_method` = 용접·볼트 체결 | `class_trait` | **컴파일·lint·상속 확인**(복사본) |
| 하위 분류 | `BoltCover`는 볼트 체결만(`Bolted`). 하위가 상위 선언을 좁힌다 | `class_trait`(가까운 선언이 이긴다) | **확인** |
| 두께 | 커버 두께는 기존 속성 `thickness`를 쓴다(새 속성 없음) | 제약 추가 | **확인** |
| 결합 ↔ 필요 부품 | '볼트 체결이면 구성에 볼트가 있어야 한다' | `composed_of` 항목의 `joined_by` | 명세만 |
| 하위 분류 나누기 | `용접 커버`·`볼트 체결 커버`를 별도 클래스로 나누려면 같은 부모의 리프끼리 서로 다른 필수 속성이 있어야 한다(lint W4, 제안 검사에서는 L5) | 예: 볼트 체결 커버의 볼트 구멍 수, 용접 커버의 용접 길이 | **어떤 속성이 실제로 다른지 설계 담당 확인 필요**(8.7절 4번) |

`joining_method`와 공정 방법 체계 `process_method`(결합 ⊃ 용접·볼트 체결) 초안의 실행 결과: **컴파일 성공, lint 오류 0, 변경·삭제 0**(0.16.0 위에 0.17.0). 경고 1건(W1: `process_method`를 쓰는 속성·규칙이 아직 없음)은 8.5절의 규칙 유형이 생기면 사라진다.

### 8.5 공정 조건(용접 두께별 전압 등)

사용자 질문: "커버 두께에 따라 용접할 때 몇 V를 써야 하는지 주의사항을 온톨로지로 표현할 수 있는가". **표현할 수 있다. 다만 새 규칙 유형 `process_condition`(코드 추가)이 필요하다.** 지금 규칙은 값의 허용 여부(`conditional_in`)나 상한 경고(`max_warn`)만 하고, '두께 구간 → 권장 값과 주의사항' 표는 없다.

```yaml
- id: arc_welding_by_thickness
  type: process_condition
  applies_to: Cover                 # 이 분류(하위 포함)를 용접할 때
  process: Welding                  # 공정 방법 체계 process_method의 개념
  by: thickness                     # 구간을 가르는 속성(기존 thickness)
  table:
    - {range: {min: 0, max: 0},  weldVoltage: 0, weldCurrent: 0, note: "사내 용접 절차서에서 채운다"}   # ← 값은 비워 둔 자리 표시
  severity: warning
  message: 용접 조건은 판 두께 구간에 따라 정한다
```

중요한 점 두 가지.
1. **숫자는 제가 적지 않는다.** 용접 전압·전류는 안전과 품질에 직결되고 재질·용접 방식·사내 기준에 따라 다르다. 위 표의 값은 자리 표시일 뿐이고 **사내 용접 절차서(WPS)나 표준에서 담당자가 채워야 한다.**
2. 출력은 **참고 안내**(두께 구간에 맞는 권장 값과 주의 문장)다. 등록 검증을 막지 않는다. 표에 없는 두께는 '표에 없음' 경고만 낸다. 승인 가능 여부는 LLM이 아니라 서버 값만 쓴다는 원칙은 그대로다.
3. 속성 `weldVoltage`(V)·`weldCurrent`(A)와 단위 `V`·`A`(`units.csv`, 관리자 직접)가 더해진다.

### 8.6 B안 확정 계획(구조 규칙까지 한 번에)

| 단계 | 내용 | 바뀌는 곳 | 승인 | 상태 |
|---|---|---|---|---|
| S1 | 층위·구매/제작·단계·결합 방법 특성, 모듈 분류, 단위 | `ontology/` 5파일 + `units.csv` | `ontology/` 변경, `units.csv` | **복사본 검증 완료**(0.17.0) |
| S2 | `composed_of`(범위·`balance`·`joined_by`) | `rules/composed_of.py` 새 파일(플러그인은 폴더를 훑어 자동 등록), 컴파일 검사, 시험 `test_rule_composed_of.py` | 규칙 유형 추가(코드) | 미구현 |
| S3 | `process_flow`(순서·구조-단계 일관성) | `rules/process_flow.py`, 컴파일 검사, 시험 | 같음 | 미구현 |
| S3b | `process_condition`(공정 조건 표) | `rules/process_condition.py`, 시험 | 같음 | 미구현 |
| S4 | 읽기 전용 조회: `part_structure`·`process_route`·`process_condition` 스킬 | `chat/skills/`, 프롬프트(한도 여유 약 25자라 설명을 줄인다) | 챗봇 스킬 추가 | 미구현 |
| S5 | 개체 BOM(D8)이 틀에 맞는지 검사 | 제품·BOM 확장 | 확장 승인 | 미구현 |
| S6 | OPMS → PDM 내보내기 | `PartExport` 계약 | 계약 변경 CR, PDM 확인 | 미구현 |

바뀌지 않는 것: State·Issue 코드·interrupt 형식·Protocol·Neo4j 그래프 모델·운영 DB·settings. 선언형 규칙은 `schema_view().rules[].spec_json`으로 이미 나가므로 S1~S4는 **계약 변경이 없다**(S6만 계약 변경).

### 8.7 남은 질문

1. 어셈블리·하우징 설명(8.1)이 이해됐는가. 층위(Q1) 이름을 자사 용어로 바꿀지.
2. **PDM은 무엇인가**(Windchill로 보이나 확인 필요). 담당자는 누구이고, 연동은 API인가 파일인가.
3. **제조 단계의 실제 순서와 담당자.** 지금 7단계는 임시다.
4. 커버를 **용접 커버·볼트 체결 커버로 나눌 때 서로 다른 속성**이 무엇인가(8.4).
5. 용접 조건표 값의 **출처 문서**(사내 WPS 등)와 담당자. 값은 그 담당이 채운다.
6. PRD 범위 확장(8.2) 문장을 PRD·DECISIONS에 넣어도 되는가.

> v3(11/11 사용자 결정 반영): `BoltCover`는 삭제하고 `Cover` 하나만 리프로 두며, 자체 조립/구매는 클래스 이름이 아니라 부품 값 `sourcing`으로 둔다. 근거와 복사본 검증은 `CR-NEXT-onto-pdm-merge-prep.md` 11장을 본다. 이 문서의 `BoltCover` 서술은 그 전 초안이다.
