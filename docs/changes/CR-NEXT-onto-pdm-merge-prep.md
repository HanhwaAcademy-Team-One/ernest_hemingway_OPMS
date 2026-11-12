# CR-NEXT Onto_PDM 합치기 준비: auto-ontology 로봇 팔 LPG와 OPMS 온톨로지 대응

- 상태: **초안(승인 전)**. 이 문서와 `docs/changes/onto-pdm-merge/*.csv`만 만들었다. `ontology/`·코드·다른 저장소는 바꾸지 않았다.
- 작성: 2026-11-11, 브랜치 `PDM`(`origin/main` `3b63617` 기준), OPMS 온톨로지 0.14.0.
- 입력 세 곳(모두 읽기만 했다):
  - **OPMS**(이 저장소): `ontology/` YAML·CSV, PRD 10.2·10.4.
  - **auto-ontology 세션 산출물**: `orca/workspaces/auto-ontology/main/examples/hcr-2g-lpg/`(브랜치 `isaac/experiment`, 미추적). 작성 세션은 `main-aa`다. `main-f9`는 작성자가 아니라 질문을 `main-aa`로 넘겼다.
  - **Onto_PDM**: `orca/workspaces/Onto_PDM/연동`(브랜치 `Isaac0424/연동`, `docs/neo4j-lpg-design.md`·`integration-ontology-design.md`). 세션 `onto-pdm-05`.
- 같이 둔 표: `onto-pdm-merge/class_map.csv`(분류 대응 30행), `process_map.csv`(공정 어휘 대응), `label_collisions.csv`(라벨·관계 충돌).
- 앞선 설계: `CR-NEXT-robot-parts-ontology.md`(0.15.0), `CR-NEXT-robot-structure-ontology.md`(0.16.0~0.17.0 초안).

## 0. 한 줄 결론

세 저장소는 같은 로봇 데이터를 서로 다른 층에서 다룬다. **분류·어휘·속성의 주인은 OPMS, 품목·BOM·리비전의 주인은 Onto_PDM, 로봇 도메인 지식(공정 경로·관절·포트)은 LPG**다. 합치기 전에 풀 것은 세 가지다. ① LPG 라벨 `Term`·`ProductModel`이 OPMS·PDM 라벨과 같아 **같은 Neo4j에 올리면 라벨이 섞이고(삭제 위험은 낮지만 10장), 관계 이름도 겹친다**. ② LPG 분류 30개를 OPMS에 그대로 넣으면 **컴파일이 실패한다**(실행 확인: 새 리프 23개가 전부 L1). ③ Onto_PDM이 11/11에 바꾼 품번 규칙(OPMS 형식·OPMS 발급)이 LPG 매핑 문서에는 아직 반영되지 않았다.

## 1. 세 저장소가 가진 것

| | OPMS(이 저장소) | Onto_PDM | hcr-2g-lpg(auto-ontology 산출물) |
|---|---|---|---|
| 저장소 | Neo4j + PostgreSQL | PostgreSQL(원본) + OPMS와 **같은 Neo4j**로 승인본 발행 | Neo4j LPG(별도 DB 전제, 로드 파일 CSV) |
| 품번 | 발급·예약의 주인(`:Sequence`, `P-`+11자리) | OPMS 형식을 따른다(11/11 결정). 번호는 OPMS가 발급 | `Item.part_no`는 비어 있다(발급 전) |
| 분류 | `:Class` 트리(YAML 원본) | OPMS 것을 읽기만 한다 | `ItemClass` 30개 |
| 품목 | `:Part` | `:PdmItem -[:OF_PART]-> :Part` | `Item` 139개(부품·조립품) |
| BOM | (확장 예정, D8) | `ItemRevision -[:CONTAINS {quantity}]-> PdmItem` | `HAS_COMPONENT {qty}` 169건 |
| 재료 | `:Concept`(scheme `material`) | `MaterialProfile`(밀도) | `Material`·`MaterialFamily` |
| 공정 | **없음**(`CR-NEXT-robot-structure-ontology.md`가 제안) | **없음** | `ProcessType` 16, `ProcessStep` 128(품목별 경로) |
| 기타 | | 개정, 별칭(`PartIdentifier`), 3D 뷰어 | 관절 18, 포트·핀, 정기 점검 11 |

LPG의 `ProcessStep` 128개 상태(작성자 답): 파생 36, 문서 확인 1, 추정 41, 후보 50. **문서로 확인된 것은 12A 캘리브레이션 1건뿐**이고 그것도 "매뉴얼이 일치 조건을 말한다"를 공정으로 해석한 것이다. 용접·볼트 체결이 없는 것은 근거 문서가 없어서이고 설계 의도가 아니다.

## 2. 누가 무엇을 소유하나(합칠 때의 규칙)

OPMS `registry ontology sync`는 YAML에 없는 온톨로지 노드·관계를 지운다(PRD 10.4 `diff`가 추가·변경·삭제를 보고한다. 삭제문은 `MATCH (n:Term) WHERE NOT n.norm IN $keys DETACH DELETE n`처럼 노드의 키로 비교한다, 10장). Onto_PDM도 이 이유로 소유를 라벨로 나눴다(`neo4j-lpg-design.md` 1장). LPG도 같은 방식으로 얹는 것을 제안한다.

| 소유 | 대상 | 규칙 |
|---|---|---|
| OPMS | `Class` `Property` `Scheme` `Concept` `Term` `Rule` `OntologyVersion`, `Part` `Sequence` … | LPG·PDM은 읽기만. 분류·개념·공정 **어휘**의 원본은 `ontology/`의 YAML·CSV 하나 |
| Onto_PDM | `PdmItem` `ItemRevision` `ProductModel` `PartIdentifier` `MaterialProfile` | PDM이 쓴다. 품목 단위 **공정 경로(인스턴스)**를 둘 자리로 가장 가깝다 |
| LPG 전용 | `CadFile` `Joint` `Port` `Pin` `MaintenanceTask` `FunctionalComponent` `PartRole` | OPMS 온톨로지에 넣지 않는다 |

## 3. 분류 대응(`class_map.csv`)

| 구분 | 개수 | 내용 |
|---|---|---|
| 이미 OPMS에 있음 | 3 | `MechanicalPart` `Fastener` `Bolt`. `Bolt`는 OPMS에서 비리프라 CAD 볼트(머리 모양 없음)는 리프를 못 정한다 |
| 초안(0.15~0.16)에 있음 | 7 | `ElectricalPart` `Connector` `Assembly` 및 이름이 다른 `JointAssembly`↔`JointModule`, `ToolIOAssembly`↔`ToolIOModule`, `RobotBodyAssembly`↔`RobotArm`, `ControllerAssembly`↔`RobotController` |
| 보류 | 17 | `StructuralPart` 계열 10, 밀봉 3, `RotationRing` `Handle` `FanGuard` `PowerSocket` 등 |
| 사용 안 함·대응 없음 | 3 | `ArmAssembly`(묶음용), `BaseAssembly`(12A에 없음), `Unclassified`(OPMS는 클래스가 아니라 검토 건으로 다룬다) |

**실행으로 확인한 것**: LPG `item_class.csv`의 새 분류 27개를 OPMS 0.14.0 복사본의 `classes.yaml`에 그대로 덧붙이면 **컴파일이 실패한다. 새 리프 23개 전부가 `L1`**(계열 루트가 없어 `family_root`가 비었다, 핵심 속성이 없다). 합치려면 분류마다 `key_properties`와 블로킹 속성(문자열·개념형)이 필요하다.

**보류의 공통 원인**(작성자 확인): `StructuralPart` 아래 리프 9개는 **이름 규칙(`class_rule.csv`)으로만** 나눴고 데이터에 구분 속성이 없다. OPMS lint는 같은 부모 리프끼리 구분 속성이 달라야 한다(W4, 제안 검사는 L5). 해소 방법은 둘이다. ① 실제로 다른 속성을 찾는다. ② `CR-NEXT-head-type-ontology`의 '클래스의 고정 값'(`fixed`)을 먼저 구현한다.

**위치 충돌**: LPG는 `HousingCover`·`ArmCover`·`PanelCover`를 `StructuralPart` 아래에 두고, 이 쪽 초안은 `Cover`(→ `BoltCover`·`HousingCover`) 아래에 둔다. 한 군데로 정해야 한다. `RobotArm`도 LPG는 `Assembly` 아래, 초안은 `Equipment`(단위 장비) 아래다.

**근거 없는 정의**(작성자 확인): `RubberBand`·`RotationRing`은 매뉴얼에 없고 CAD 이름과 재료에서 추정한 정의다. 이 쪽 초안도 정의하지 않았다(D7). 정의 없이 OPMS에 올리면 W2(정의 비어 있음) 경고가 난다.

## 4. 공정 어휘(`process_map.csv`)

- **틀과 인스턴스를 나눈다.** 분류가 '어느 단계에서 만들어지는가'는 OPMS의 분류 특성(`class_trait`, 이미 검증), 부품 한 개의 공정 경로(`ProcessStep`·`NEXT`·상태·신뢰도)는 PDM 쪽이 맞다. OPMS PRD는 설계 변경·발주·재고를 범위 밖으로 두므로 경로 실행 데이터는 OPMS에 넣지 않는다.
- **어휘는 OPMS CSV 하나로 모은다.** LPG `ProcessType` 16개를 단계(`process_stage`: 구매·가공·표면처리·서브 조립·최종 조립·검사)와 방법(`process_method`: 다이캐스팅·CNC 등)으로 나눠 옮긴다. LPG 코드(`DIE_CASTING`)는 밑줄이 있어 OPMS 개념 코드 규칙(영숫자)과 맞지 않으므로 `DieCasting`으로 바꾼다.
- **빈 곳 두 가지**: 포장(초안에만 있다), 용접·볼트 체결(초안에만 있다). 용접 조건표는 어디에도 없다.
- **추정 표시를 잃지 않는다.** LPG의 `status`(파생·문서·추정·후보)는 온톨로지가 아니라 경로 데이터의 속성이라 PDM 쪽에 남긴다. OPMS 어휘에는 확정된 것만 올린다.

## 5. 품목 유형과 분류 특성

Onto_PDM(`item_type`)과 LPG(`Item.item_type`)는 같은 값 집합 `assembly / part / standard / purchased`를 쓴다. OPMS 쪽 초안의 분류 특성은 `assembly_level`(시스템·단위 장비·모듈·단품·규격품)과 `sourcing`(구매·자체 제작)이다. 대응(제안):

| `item_type` | 분류 특성으로 보면 |
|---|---|
| `assembly` | `assembly_level` ∈ {System, Unit, Module} |
| `standard` | `assembly_level` = StandardPart |
| `purchased` | `sourcing` = Buy 이고 규격품이 아님 |
| `part` | `assembly_level` = Component 이고 `sourcing` = Make |

이 대응으로 PDM의 `item_type_valid` 검사를 '분류 특성과 일치한다'까지 넓힐 수 있다(PDM 쪽 변경, 미구현). `Component`층 분류가 보류라 `part`는 아직 분류에서 도출할 수 없다.

## 6. 충돌과 낡은 서술

- **라벨 충돌**(`label_collisions.csv`): LPG `Term`↔OPMS `:Term`(키가 다르다. 삭제 위험은 낮다, 10장), LPG `ProductModel`↔PDM `ProductModel`(키 `model_code`↔`code`). `ItemClass`·`Item`·`Material`은 뜻이 같은 중복이다. `INSTANCE_OF`·`SUBCLASS_OF` 관계 이름은 OPMS와 같아 라벨 없이 쓴 질의가 LPG 노드를 함께 잡을 수 있다.
- **LPG 작성자의 입장**: 별도 Neo4j DB를 전제했고 OPMS sync의 삭제 동작은 몰랐다. 같은 DB에 올린다면 이름을 바꾸겠다고 했다(예: `GlossaryTerm`, `HcrProductModel`).
- **낡은 서술**: LPG `integration/opms-ontopdm-mapping.md`는 "품번의 주인은 OntoPDM(`issue_item_no()`, `P`+7자리)"이라고 쓴다. Onto_PDM `neo4j-lpg-design.md` 6장 결정 1번은 **OPMS 형식 `P-`+11자리, 발급은 OPMS `Sequence`**다(`충돌하면 OPMS를 따른다`). 작성자도 이 변경을 몰랐고 문서를 고치겠다고 했다.
- **LPG가 말한 OPMS 쪽 해야 할 일 중 이미 맞는 것**: Onto_PDM 문서도 "OPMS `classes.yaml`에 조립품·브래킷 클래스가 없다"를 OPMS에 부탁하고 있다. 이 쪽 구조 초안(`Assembly`·`JointModule` 등)이 그 요청에 대한 답이다. 다만 위 보류 분류가 막혀 있다.

## 7. 합치는 순서(제안)

1. **소유 합의**(2장)와 라벨 충돌 해소: LPG 라벨 변경 또는 별도 DB 유지(Q1).
2. **OPMS 온톨로지에 '초안 있음' 7개 먼저**: `CR-NEXT-robot-structure-ontology.md`의 S1(0.16.0~0.17.0, 복사본 검증 완료). 이름 통일(Q2) 후 적용. 적용·커밋은 온톨로지 관리자 몫이다.
3. **보류 분류 해소**(Q3): 구분 속성을 정하거나 `fixed` CR을 먼저 한다. 그 전에는 LPG의 `Item`이 `INSTANCE_OF`로 가리킬 OPMS 클래스가 없어 해당 부품은 `INSTANCE_OF` 없이 둔다(Onto_PDM 문서도 같은 처리를 한다).
4. **공정 어휘를 `ontology/vocab/concepts.csv`로 옮긴다**(CamelCase, `process_map.csv`). 확정된 것만. 경로는 PDM 몫.
5. **품목 연결**: LPG `Item` → `PdmItem`(`item_type` 같은 값) → `OF_PART` → `:Part`. 품번은 OPMS가 발급한 뒤에만 채운다.
6. **재료 대응**: LPG 재료 코드 중 OPMS에 없는 것(S45C, A6061P-T6, ADC12 …)은 OPMS 온톨로지 제안으로 올린다.

## 8. 확인한 것과 못한 것

- 확인: 세 저장소의 파일을 읽었다. LPG 분류 27개를 OPMS 복사본에 그대로 넣은 결과(컴파일 실패, 새 리프 23개 L1)를 실행했다. 작성자(`main-aa`)에게 라벨·공정 상태·분류 구분·정의 근거·문서 상태를 물어 답을 받았다.
- 못함: LPG를 실제 Neo4j에 올려 OPMS sync와 충돌하는지 실행하지 않았다(라벨 이름과 PRD 10.4 서술로 판단). Onto_PDM의 `verify.py`(49개)를 돌리지 않았다.
- 이 문서의 LPG 개수(30·139·128 등)는 작성 문서와 `sources/`·`data/lpg/`를 읽은 값이고, 작성 세션이 아직 작업 중이라 바뀔 수 있다.

## 9. 사용자 결정

1. **LPG를 어디에 올릴까**: ① 별도 Neo4j 인스턴스(컨테이너) 유지(Community는 사용자 DB가 1개라 "별도 DB"가 아니라 컨테이너를 하나 더 두는 것이다. 연결은 파일·관계 매핑으로) ② 같은 Neo4j에 올리고 LPG 라벨을 바꾼다(`GlossaryTerm`, `HcrProductModel` 등. `main-aa`가 규칙에 맞춰 선언 파일을 고치고 다시 생성하겠다고 했다).
2. **이름 통일**: `JointAssembly`↔`JointModule`, `ToolIOAssembly`↔`ToolIOModule`('조립품'과 '모듈' 중 하나), `RobotArm`의 위치(`Equipment` 아래 단위 장비 / `Assembly` 아래).
3. **구조 부품 보류 해소 방식**: 구분 속성을 찾을지, `fixed` CR을 먼저 할지.
4. **공정 어휘의 주인**: OPMS `concepts.csv` 하나로 확정해도 되는가(LPG와 PDM은 읽는다).
5. 합치기 작업을 **어느 저장소·브랜치에서** 할지(이 `PDM` 브랜치는 OPMS 쪽 온톨로지 변경까지만 맡는 것을 제안).

## 10. 외부 점검 반영(11/11, 다섯 추천에 대한 검토)

다른 세션이 앞선 다섯 추천(결정 1~5)을 읽기 전용으로 점검했다. 결론은 "방향은 맞고 결정 1만 그대로, 2~5는 전제를 고치거나 조건을 붙인다"이다. 아래는 코드로 직접 확인한 것과 못 한 것을 나눠 적는다.

### 10.1 코드로 확인한 것

| 주장 | 확인 |
|---|---|
| 같은 DB에 올려도 LPG `Term`이 지워진다는 서술은 근거가 약하다 | **맞다.** 삭제문은 `MATCH (n:Term) WHERE NOT n.norm IN $keys DETACH DELETE n`(`queries.py:73`)이다. LPG `Term`은 키가 `term_id`라 `norm`이 없고, `NOT null IN …`은 null이라 삭제 대상에서 빠질 가능성이 높다(**실행은 안 했다**). 앞 절의 "지워질 수 있다"는 과장이었다. 실제 위험은 `:Term` 라벨 혼재와 관계 이름 중복이다 |
| Neo4j Community는 사용자 DB가 1개다 | 결정 1의 "별도 DB"는 틀린 표현이다. **별도 컨테이너(인스턴스)를 하나 더 두는 것**이다 |
| 개념 코드에 밑줄 불가 | `naming.py`: 개념은 `^[A-Za-z][A-Za-z0-9]{0,63}$` |
| 체계 간 상위 개념 지정 불가 | `compile.py:252`: 상위 개념의 체계가 다르면 오류. 그래서 `process_stage`와 `process_method`를 서로의 하위로 연결할 수 없다 |
| W1 경고가 시험을 깬다 | `tests/unit/test_compile.py:35`가 `compiled.warnings == []`를, 같은 시험이 `version == "0.14.0"`을 단언한다. 초안을 적용하면 사용처가 없는 체계(`process_method`)의 W1과 버전 단언이 깨진다. **기대값 변경이라 승인이 필요하다**(CLAUDE.md '하지 말 것') |
| W4는 경고이고 컴파일을 막는 것은 L1·L6 | 맞다. 앞 설명의 "OPMS 규칙이 통과시키지 않는다"는 과했다. W4는 경고이고, **제안 검사(strict)에서만 L5 오류**다. 컴파일을 막는 것은 핵심 속성이 없는 L1과 계열 루트 조건 L6이다 |

### 10.2 결정별 수정

| 결정 | 수정 |
|---|---|
| 1. LPG를 둘 곳 | 그대로 유지(별도 인스턴스). 근거는 "삭제"가 아니라 라벨 혼재·관계 이름 중복·고유 제약 충돌이다 |
| 2. 이름·층 | **"이미 만들어진 쪽 이름"은 `ontology/`가 아니라 LPG 데이터의 이름**이다. 이름은 `ontology/`에 적용하기 **전에** 문서에서 확정한다(적용 뒤 바꾸면 삭제+추가로 읽힌다는 CR 서술이 있고 `diff.py`로 직접 확인하지는 못했다). 위치도 함께 정한다: `RobotArm`·`RobotController`·`Cover` 계열, 그리고 `Equipment`를 남길지 |
| 3. 구조 부품 | 설계 담당자 질문에 **핵심 속성이 무엇인가**와 **사양서에 그 값이 실제로 적히는가**를 넣는다(L1·L6이 막는 것은 핵심 속성 미정이다). B안은 두 갈래다: 한 클래스에 역할을 개념 속성으로 두는 방식(코드 없이 가능)과 `fixed` CR(코드 변경, 큼) |
| 4. 공정 어휘 | 위 10.1의 제약(밑줄·체계 간 상위·W1·시험 기대값)을 지킨다. PDM에 공정 어휘(`Operation`)가 따로 있다는 지적은 **내가 확인하지 못했다**. **PRD 범위 확장 승인이 먼저**다 |
| 5. 작업 위치 | "`PDM` 브랜치는 온톨로지 변경까지만"을 **"초안·검증 복사본까지만, 적용은 승인 후 온톨로지 관리자"**로 좁힌다. Onto_PDM 연동과 LPG `examples/`는 커밋되지 않은 작업 사본이다(확인: 각 저장소 `git status`에 미추적·수정 파일이 있다) |

### 10.3 이 문서의 숫자 정정

- LPG `ProcessType`은 **16개**다(앞서 17로 적음). 정기 점검은 **11건**이다(12로 적음). 관절 18, 분류 30, `ProcessStep` 128, `Item` 139는 스크립트로 다시 세어 맞았다.
- `process_map.csv`는 LPG 16행 + 초안에만 있는 3행(포장, 용접, 볼트 체결)이라 19행이다. 줄 수가 LPG와 달라 보이는 이유다.

### 10.4 확인하지 못한 것

- 임시 컨테이너에 LPG를 올려 sync를 돌리는 실험(삭제 여부)은 하지 않았다.
- 점검 보고서의 "품목·품번 연결표 없음"은 확인하지 못했다.
- 점검 세션의 산출물(`reports/OPMS PDM LPG 통합 결정 검토.md`, `research_notes/`)은 이 저장소 루트에 미추적으로 있다(확인). 커밋 여부는 사용자가 정한다.

### 10.5 이후 확인한 것(11/11)

| 항목 | 확인 |
|---|---|
| PDM의 공정 어휘 `Operation` | **맞다.** Onto_PDM `연동/docs/assembly-rules-spec.md` 4장에 `Operation` 분류 트리(`Joining` → `Fastening`·`Welding`·`PressFit`)와 `AssemblyRule`·`Condition`(속성 범위 예 `thickness`)·`Parameter`(토크·용접봉 지름)·`Caution`·`Tool`이 정의돼 있다. 가상 회사 '온토전자'의 **시연용 목업**이고 "용접 조건 같은 값을 실제 작업에 쓰지 않는다"고 적혀 있다 |
| 겹치는 것 | 이 쪽 `process_method`(`Joining` ⊃ `Welding`·`BoltFastening`)와 `process_condition` 규칙 제안(두께 구간 → 권장 값·주의)이 PDM의 `Operation`·`AssemblyRule`과 **같은 문제를 다른 방식으로** 푼다. 한쪽을 정하지 않으면 공정 어휘와 조건표가 둘이 된다 |
| 내 CSV 형식 결함 2건 | **맞다. 고쳤다.** `label_collisions.csv`의 `INSTANCE_OF / SUBCLASS_OF` 행이 따옴표 없는 쉼표로 6열이 됐고, `class_map.csv`의 `RubberBand` 행 끝에 남은 따옴표가 있었다. 세 CSV 모두 열 수가 일정함을 다시 확인했다(8·7·5열) |

결정 4(공정 어휘)에 질문이 하나 더해진다: **공정 어휘와 조건표를 OPMS(`concepts.csv`·새 규칙 유형)에 둘지, PDM의 `Operation`·`AssemblyRule`(YAML → 컴파일 → Neo4j, OPMS 방식)에 둘지**. PDM 쪽 설계가 이미 OPMS 방식으로 쓰도록 되어 있어 두 번 만들 필요가 없을 수 있다.

## 11. 사용자 결정(11/11, 점검 보고서에 대한 답)

| 번호 | 결정 | 상태 |
|---|---|---|
| 1 | LPG(= 로봇 도메인 데이터를 Neo4j LPG 표기법으로 만든 묶음, `examples/hcr-2g-lpg/`)는 필요하면 **Neo4j 컨테이너를 하나 더** 띄운다. 컨테이너를 둘 compose 파일은 나중에 정한다 | **확정** |
| 2 | 조립품은 '조립해야 하는 단위', 모듈은 '구매 또는 조립 둘 다'다. 클래스 이름은 기능 단위 `JointModule`로 두고 **자체 조립/구매는 부품 값(`sourcing`)**으로 둔다(초안 반영, 아래) | **유력**. 관절 유닛 중 구매품이 있는지는 설계 담당자 확인 필요(`design-owner-questions.md` 질문 1) |
| 3 | **`Cover` 클래스 하나**만 둔다. 하우징 커버 등은 부품 데이터에 이름·설명으로 적는다. 그래서 '하우징과 커버의 차이 속성' 질문은 필요 없다 | **확정**. 단 `Cover`의 중복 판정 핵심 속성은 필요하다(질문 2) |
| 4 | PRD 범위 확장(제조 공정 지식)은 PDM 연결이 목적이라 **허용**한다. 단 OPMS 품목관리(등록·중복 판정)에는 영향이 없어야 한다. 밑줄은 이름 규칙일 뿐(`DieCasting`) | **확정**(조건 있음) |

### 11.1 초안에 반영하고 복사본에서 확인한 것

결정 2·3을 초안(0.15.0~0.17.0)에 덧대어 `ontology/` 복사본에서 다시 컴파일했다.

| 변경 | 내용 |
|---|---|
| `BoltCover` 삭제 | `Cover` 하나만 리프. 핵심 속성: 재질(블로킹), 두께, 길이. 필수: 재질·두께 |
| 조달 방식 | 속성 `sourcing`(개념, 체계 `sourcing` = 자체 제작·구매)을 `Assembly` 계열의 선택 속성으로 추가. 분류 특성의 `sourcing`은 규격품(체결·전기)에만 선언한 채 그대로 |
| 결합 방법 | `joining_method` 특성은 `Cover`에만 남긴다(용접·볼트 체결). `BoltCover` 전용 규칙은 삭제 |

| 검사 | 결과 |
|---|---|
| 컴파일 | 성공, 클래스 30개(이전 31에서 `BoltCover` 제외) |
| lint | **오류 0**, 경고 1건(W1: `process_method` 체계를 쓰는 규칙이 아직 없다. 공정 조건 규칙이 생기면 사라진다) |
| diff | 추가만(클래스 +13, 속성 +21, 개념 +24, 규칙 +11, 단위 +3), 변경·삭제 0, bump = minor |

**W1 때문에 이 초안을 지금 그대로 적용할 수 없다.** `tests/unit/test_compile.py:35`가 실제 온톨로지의 경고가 0건이라고 단언한다. 적용하려면 (a) `process_method`를 쓰는 규칙을 함께 넣거나 (b) 그 체계를 빼야 한다. 시험 기대값(경고 0건, 버전 `0.14.0`)을 바꾸는 것은 승인이 필요하다.

### 11.2 OPMS 품목관리에 영향이 없다는 조건을 지키는 방법

- 기존 클래스·속성·제약을 바꾸지 않고 **추가만** 한다(복사본 diff에서 변경·삭제 0).
- 적용 전에 확인한다: `pytest -m "not neo4j"`, `tests/gold`, 챗봇 평가 사례. 클래스·속성이 늘면 `map_class` 후보 목록과 챗봇 프롬프트 크기(여유 약 25자)가 달라질 수 있어 이 둘을 먼저 본다. **아직 실행하지 않았다.**
- 새 클래스의 필수 속성 때문에 기존 문서가 새 클래스로 분류되는 일이 없는지 `registry ontology diff`의 재검증 보고로 본다.
- `ontology/`를 실제로 바꾸는 일은 사용자 지시 전에는 하지 않는다.

## 12. 로봇 자료에서 본 결합·공정 근거(11/11)

`Desktop\robot`의 사용설명서 KR·EN, STEP 4개를 용접·결합 관점으로 다시 훑었다.

| 항목 | 확인 |
|---|---|
| 용접 | **이 로봇의 구성에는 근거가 없다.** 매뉴얼에서 '용접'은 "용접 공정처럼 전자기 방출이 높은 곳에서는 쓰지 말라"는 사용 환경 주의뿐이다(KR 579줄, EN 605줄). STEP에도 용접 관련 이름이 없다 |
| 결합 방법 | 볼트 체결(설치·툴 고정·커버 볼트), 커넥터 연결, 핀. 용접·납땜·접착·리벳·압입을 말하는 곳이 없다 |
| 재료 | CAD 재료명은 S45C, ADC12(다이캐스팅), A6061P-T6, AL5052-H32, STS304_CS, SCM435, EGI·GI·SPCC(도금·냉연 강판), NBR(고무), POM. 값이 없는 부품이 많다(`UNASSIGNED`) |
| **볼트 머리 모양** | 12A STEP에 표준 부품 설명이 남아 있다: `SCREW-SOCKET HEAD CAP SCREW M4X10;0.7,10`, `…M4X15;0.7,15`(피치 0.7·길이 15). 컨트롤러에는 `FLAT HEAD CAP SCREW M3*6`. 즉 **12A의 일부 볼트는 육각구멍붙이(소켓 헤드 캡) 볼트**이고, 지금 OPMS에는 이 클래스가 없다(`HexBolt`·`HexFlangeBolt`·`WingBolt`뿐) |
| 체결 토크 | 매뉴얼 3.3에 로봇 고정 볼트별 토크가 있다: M6 30Nm, M8 45Nm, M12 140Nm. **근거 있는 '공정 조건'은 용접 전압이 아니라 이것**이다 |

### 12.1 의미

- 용접 조건표(두께 → 전압)와 `Welded` 결합 방법은 **이 로봇 자료로는 시연할 근거가 없다.** 시연용 가상 데이터가 필요하다. PDM이 이미 용접·압입 규칙을 가상 회사 '온토전자'의 목업으로 갖고 있다(`assembly-rules-spec.md`). 같은 것을 OPMS에 또 만들 필요는 낮다.
- 공정 조건 시연은 **체결 토크(볼트 규격 → 토크)** 로 대신할 수 있다. 자료의 값은 3건(M6·M8·M12)뿐이고 일반 표준값은 자료에 없으므로 만들지 않는다.
- 소켓 헤드 캡 볼트는 **'분류 없는 부품 → 온톨로지 제안' 시연에 쓸 실제 사례**다.

### 12.2 영향받는 초안

- `joining_method`의 `Welded`는 근거가 없으므로 시연용 표시를 달거나 뺀다. 지금 초안은 `Welded`·`Bolted` 둘을 둔다.
- `process_method`(결합 ⊃ 용접·볼트 체결)와 공정 조건 규칙 `process_condition`의 용접 예시는 보류한다. `process_method`를 쓰는 규칙이 없으면 W1이 남으므로 이 체계는 규칙이 생길 때 같이 넣는다(11.1절과 같은 이유).
