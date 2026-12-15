# 결정 2(이름 통일)와 결정 4(공정 용어 원본 위치) 검증 노트

- 작성 2026-11-11. 읽기 전용 조사. 저장소 파일은 하나도 고치지 않았다. 컴파일 실험은 임시 폴더(scratchpad)에 `ontology/`를 복사해서만 했고 실험 스크립트는 `C:\Users\EODUD~1.000\AppData\Local\Temp\claude\D--ernest-hemingway-OPMS\c571d907-da5e-482d-8e11-5d28ca4db27b\scratchpad\exp\exp.py`에 있다.
- 인용은 `경로:줄`이다. 외부 웹 출처는 없고 전부 로컬 파일이다. 형제 저장소는 `C:\Users\eodud.김대영.000\orca\workspaces\` 아래에서 읽었다(약칭: LPG = `auto-ontology\main\examples\hcr-2g-lpg`, PDM = `Onto_PDM\연동`).
- 확인하지 못한 것과 추측은 해당 칸에 "추측" 또는 Gaps로 표시했다.

## 요약 판정 (먼저 읽을 것)

1. 결정 2(JointAssembly 계열 채택, 로봇 팔은 조립품 아래, 크기는 층 표시)는 **타당하다. 다만 전제 서술 둘이 사실과 다르다.** (a) "이미 만들어진 쪽"은 `ontology/`가 아니라 LPG 데이터다. 지금 `ontology/`에는 `JointAssembly`도 `JointModule`도 없다. (b) "모듈"은 LPG 초안의 층 이름이 아니라 **OPMS 쪽 초안**(CR-NEXT-robot-structure-ontology)의 `assembly_level` 개념 `Module`이다. 층 표시 수단(`class_trait`)은 이미 있고 원칙 1과 충돌하지 않는다. 로봇 팔을 `Assembly` 아래 두고 층을 `Unit`으로 덮어쓰는 구성은 **임시 복사본에서 컴파일·lint 경고 0으로 확인**했다.
2. 결정 4(공정 용어 원본은 OPMS `concepts.csv`)는 **방향은 타당하나 "넣기만 하면 되는" 일이 아니다.** 실험으로 확인한 제약 4개: 코드에 밑줄 불가, 개념 상위(broader)가 체계를 넘을 수 없음, 개념 코드는 체계를 가리지 않고 전체에서 유일, 공정 체계를 쓰는 속성·규칙이 없으면 W1 경고가 나서 현재 시험(`compiled.warnings == []`)이 깨진다. 게다가 세 번째 공정 어휘(PDM의 `Operation`)가 `process_map.csv`에 빠져 있다.

## 1. ontology/ 아래 현재 이름과 CSV/YAML 구조, 이름 규칙 충돌 여부

### Takeaway
`ontology/`(0.14.0)는 볼트·너트·와셔 17개 클래스뿐이고 조립품·로봇·공정 개념이 전혀 없다. 제안된 이름들(`JointAssembly`, `Assembly`, `RobotArm`, `DieCasting` 등)은 이름 규칙에 맞는다. 규칙을 어기는 것은 LPG의 원래 공정 코드(`DIE_CASTING` 등 밑줄)와 개념의 체계 간 상위 지정이다.

### Cited Findings
- `ontology/` 구성은 `classes.yaml`·`constraints.yaml`·`ontology.yaml`·`properties.yaml`·`relations.yaml`·`rules.yaml`·`units.csv`·`vocab/concepts.csv`·`vocab/terms.csv`다. 버전은 `D:\ernest_hemingway_OPMS\ontology\ontology.yaml:1`의 `0.14.0`이다.
- `ontology/` 전체에서 `Joint|Assembly|Module|Process|Robot`를 검색하면 결과가 없다(Grep 실행 확인). 즉 `JointAssembly`와 `JointModule`은 둘 다 아직 적용되지 않았다.
- 클래스는 `MechanicalPart > Fastener > {Bolt, Nut, Washer}`와 그 리프 17개다(`ontology/classes.yaml:1-93`). 테스트도 17개 집합을 하드코딩한다(`tests/unit/test_ontology_diff.py:224-227`).
- `concepts.csv`는 21행(머리글 포함)이고 열은 `scheme,code,pref_label,broader,selectable,is_none`이다. 체계는 `material`, `surface_treatment`, `thread_series`, `tooth_type`, `function`, `tool_requirement`, `thread_direction`이다(`ontology/vocab/concepts.csv:1-21`). 한국어 라벨은 `pref_label` 한 칸뿐이고, 영문 표기는 `terms.csv`의 `concept,<코드>,<텍스트>,en` 행으로 둔다(`ontology/vocab/terms.csv:1-20`).
- 이름 규칙: 클래스 `^[A-Z][A-Za-z0-9]{1,63}$`, 속성 `^[a-z][A-Za-z0-9]{1,63}$`, 개념 `^[A-Za-z][A-Za-z0-9]{0,63}$`, 체계·규칙 id `^[a-z][a-z0-9_]{1,63}$`다(`src/registry/ontology/naming.py:18-24`). 체계 이름에는 밑줄이 허용된다(`process_stage` 같은 snake_case는 규칙에 맞는다).
- 임시 복사본 실험 결과(실제 컴파일러 `compile_ontology` 실행): `Assembly`, `JointAssembly`, `ToolIOAssembly`, `RobotArm`(부모 `Assembly`)과 속성 4개, 체계 `assembly_level`·`process_stage` 개념, `class_trait` 규칙 4개를 추가하면 **컴파일 성공, 클래스 21, 경고 0**이었다(실험 A).
- 같은 실험에서 개념 코드 `DIE_CASTING`은 `[L2] 개념 이름 ... 규칙 ^[A-Za-z][A-Za-z0-9]{0,63}$에 맞지 않는다`로 거부됐다(실험 D). 그래서 `process_map.csv`가 `DieCasting`으로 바꾼 것이 맞다(`docs/changes/onto-pdm-merge/process_map.csv:4`).

### Inferences
- `JointAssembly`·`ToolIOAssembly`·`RobotArm` 같은 이름은 규칙 위반이 없다. `JointModule`도 마찬가지로 규칙상 문제는 없다. 즉 이름 선택은 규칙이 아니라 의미·합의의 문제다.
- `ontology/`가 아직 비어 있으므로 OPMS 쪽에서 이름을 바꾸는 비용은 `ontology/` 변경이 아니라 초안 문서(`CR-NEXT-robot-structure-ontology.md`) 수정뿐이다. 반면 LPG는 이미 데이터에 이름이 들어 있다(2절).

### Gaps
- 전체 시험(gold·unit)을 돌리지 않았다. 컴파일 결과만 확인했다.

## 2. onto-pdm-merge/*.csv가 보여주는 이름 충돌·매핑

### Takeaway
이름 충돌은 "분류 이름 불일치 4건 + 위치 불일치 3건"이고 전부 `Assembly` 계열이다. 라벨 충돌 10행 중 공정과 직접 관련된 것은 `ProcessType`/`ProcessStep` 2행이며 둘 다 "없음(새 개념)"이다. 이미 쓰이는 쪽은 `JointAssembly`가 LPG이고 `JointModule`은 OPMS 초안 문서뿐이다.

### Cited Findings
- `class_map.csv`는 30행(머리글 제외 30, 파일 31줄)이다. `JointAssembly`↔`JointModule`(`class_map.csv:25`), `ToolIOAssembly`↔`ToolIOModule`(`:28`)은 이름 다름, `RobotBodyAssembly`↔`RobotArm`(`:29`), `ControllerAssembly`↔`RobotController`(`:30`)는 이름도 위치도 다름(OPMS 초안은 `Equipment` 아래, LPG는 `Assembly` 아래)이다. `ArmAssembly`(`:26`)는 사용 안 함, `BaseAssembly`↔`BaseModule`(`:27`)은 클래스 미작성이다. 구분 열 `opms_draft`에 `0.16.0`이 적힌 것은 `Assembly`·`JointAssembly`·`ToolIOAssembly` 행(`:24-28`)이고, 초안 번호이지 적용 버전이 아니다.
- `JointAssembly`는 LPG 데이터에 이미 박혀 있다: `data/lpg/rels_INSTANCE_OF.csv`에서 `JointAssembly` 15건, `ToolIOAssembly` 3건, `RobotBodyAssembly` 3건(grep -c 실행 확인). 분류 목록은 `sources/item_class.csv:25`, CAD 이름 규칙은 `sources/class_rule.csv:4`(`_J\d(_J\d)?_ASSY_R1_ASM$` → `JointAssembly`), `TOOL_IO_ASSY` → `ToolIOAssembly`(`:5`)다.
- Onto_PDM 저장소(`연동` 브랜치)에서 `JointAssembly|JointModule`을 `.md .ts .py .csv .yaml .json`에서 검색하면 결과가 없다. 즉 PDM은 이 이름에 아무 약속이 없다.
- `label_collisions.csv`는 헤더 포함 11줄, 데이터 행 10개다. 같은 라벨 2건(`Term`, `ProductModel`), 뜻이 같은 중복 4건(`ItemClass`, `Item`, `Material`, `MaterialFamily`), 새 개념 2건(`ProcessType`, `ProcessStep`), 관계 이름 겹침 1건, 충돌 없음 1건이다(`label_collisions.csv:2-11`). 공정 관련 `ProcessType`은 "OPMS에도 PDM에도 공정 어휘가 없다"고 적혀 있다(`label_collisions.csv:7`).
- **그 서술은 틀렸다.** PDM에는 이미 공정 어휘 초안이 있다: `Operation` 분류 트리 `Joining → Fastening / Welding / PressFit`, 규칙 `SP-FAS-01`·`SP-WLD-01` 등(`C:\Users\eodud.김대영.000\orca\workspaces\Onto_PDM\연동\docs\assembly-rules-spec.md:36-63`). 공정 코드 `Fastening`은 `process_map.csv`의 OPMS 후보 `BoltFastening`과 이름이 다르다(`process_map.csv:20`).
- `process_map.csv`는 19줄(머리글 포함, LPG 17행 중 루트 1행은 개념 제외 + LPG에 없는 3행: 포장·용접·볼트 체결, `:18-20`)이다. 모순 두 가지: ① 같은 `FORMING`에 대해 열 `opms_draft_concept`는 `Fabrication(단계)`인데 `opms_code_candidate`는 `Forming`이다(`:3`). `MACHINING`·`SHEET_METAL_WORKING`도 같다(`:7`, `:9`). 즉 초안의 단계 7개(`Procurement, Fabrication, Finishing, SubAssembly, FinalAssembly, Inspection, Packaging`, `CR-NEXT-robot-structure-ontology.md:94`)와 매핑표의 `process_stage` 후보가 다르다. ② LPG `PROCUREMENT`와 `PURCHASE`가 둘 다 `Procurement` 하나로 합쳐진다(`:11-12`). 상위·하위 구분 정보가 사라진다.

### Inferences
- "이미 만들어진 쪽 JointAssembly"는 맞지만 그 "만들어짐"은 LPG 데이터(15개 품목)와 CAD 이름 규칙 수준이다. OPMS 온톨로지에서는 이름이 아직 선점되지 않았다. 그래서 이름 비용 비교에서 OPMS 쪽은 0, LPG 쪽 변경은 `item_class.csv`·`class_rule.csv`·생성 데이터 재생성이다.
- `RobotBodyAssembly`↔`RobotArm`, `ControllerAssembly`↔`RobotController`는 단순 접미사 문제가 아니다. 결정 2가 "JointAssembly 계열"이라고 하면 이 둘도 `…Assembly`로 가는지(`RobotBodyAssembly`) 아니면 `RobotArm`을 유지하는지가 추천에 적혀 있지 않다. `RobotArm`은 `modelName`·`payload` 등 제품 사양 속성을 가진 품목 분류(HCR-3A·5A·12A가 같은 클래스의 다른 품번, `CR-NEXT-robot-parts-ontology.md:42` D2)이고 `RobotBodyAssembly`는 CAD 최상위 조립품 이름 규칙(`BODY_*_ASM`, `class_rule.csv:2`)이다. 둘이 같은 물건인지는 **추측**이다(확인 필요).

### Gaps
- 두 분류가 같은 물건이라는 근거는 `class_map.csv`의 대응(작성자 판단)뿐이고, 품목 단위 데이터로 대조하지 않았다.

## 3. 세 CR 문서가 이미 정한 것과 이번 추천의 일치·불일치

### Takeaway
세 문서(모두 미추적 초안)는 **"모듈" 층과 `…Module` 이름**을 이미 제안했고(OPMS 초안), 로봇 팔은 `Equipment` 아래 `Unit`으로 뒀다. 이번 추천은 이름은 `…Assembly` 쪽, 로봇 팔은 `Assembly` 아래로 가자는 것이라 **초안과 두 군데에서 반대 방향**이다. 층 표시(`class_trait`+`assembly_level`)와 "공정 어휘는 `concepts.csv`, 경로는 PDM" 부분은 초안과 일치한다.

### Cited Findings
- 층 표시: 제작 단위 5층(`System, Unit, Module, Component, StandardPart`)을 `class_trait`로 선언하고 하위 분류가 상속한다고 이미 설계됐다(`CR-NEXT-robot-structure-ontology.md:45-55`, `:174-188`). 개념 코드는 `assembly_level` 체계에 `Module,모듈`(`:157-161`).
- 이름: 초안의 클래스는 `Assembly`(조립품) 아래 `JointModule`(관절 모듈)·`ToolIOModule`(툴 I/O 모듈)이다(`:117-138`). 그리고 8.1절은 `ASM`·`ASSY`를 "조립품"이라 하고 "이 문서의 '모듈'(③층)과 같은 층"이라 썼다(`:247-249`). 즉 CAD 접미사 → "조립품", 층 이름 → "모듈"이라는 구분이 초안 안에 이미 있고, 사용자가 받은 추천의 근거(`_ASSY`=조립품, 모듈=층 이름)와 정합한다. 다만 클래스 이름까지 `…Module`로 쓴 것은 초안이다.
- 로봇 팔 위치: `RobotArm`은 `Equipment`(장비) 아래, `assembly_level = Unit`이다(`CR-NEXT-robot-parts-ontology.md:98-110`, `CR-NEXT-robot-structure-ontology.md:50`, `:184`). 추천은 `Assembly` 아래이므로 초안과 반대다. `onto-pdm-merge-prep.md`도 이를 사용자 결정 2의 하위 질문으로 남겼다(`CR-NEXT-onto-pdm-merge-prep.md:103`). 같은 문서 `:54`는 "LPG는 `Assembly` 아래, 초안은 `Equipment`(단위 장비) 아래"라고 적었다.
- 공정 어휘: "어휘는 OPMS CSV 하나로 모은다", "LPG 코드 `DIE_CASTING`은 밑줄이 있어 `DieCasting`으로", "LPG `status`(파생·문서·추정·후보)는 PDM 쪽에 남긴다, OPMS에는 확정된 것만"(`CR-NEXT-onto-pdm-merge-prep.md:60-63`). 이번 결정 4의 추천과 일치한다.
- 초안은 공정을 세부 방법(절삭·판금·주조)까지 넣지 않았다. "공장마다 달라 근거 없이 정할 수 없다"(`CR-NEXT-robot-structure-ontology.md:39`)였는데, `process_map.csv`는 방법 후보 `DieCasting`·`CncMachining` 등을 `process_method`로 올린다. **초안과 매핑표가 서로 불일치**하다.
- 초안 단계 목록 7개는 "일반 제조 흐름의 제안이며 사용자(도메인 담당)가 확정해야 한다"(`:39`, `:233`). LPG `ProcessStep`은 확인 1건 외에 추정 41·후보 50이다(`CR-NEXT-onto-pdm-merge-prep.md:29`). 즉 **"확정된 용어만"의 확정 근거 문서가 아직 없다**.
- 범위: 제조 단계·결합 방법·공정 조건은 PRD 2절 범위 밖에서의 확장이고 PRD·DECISIONS 반영은 사용자 승인 후라고 적혀 있다(`CR-NEXT-robot-structure-ontology.md:255`, `:331`). CLAUDE.md는 PRD와 충돌하면 멈추고 물어보라고 한다. PRD에서 `공정`이 나오는 곳은 범위 밖 서술(`docs/PRD.md:204`) 외에는 확인하지 못했다.

### Inferences
- 결정 2는 사실상 초안 두 결정을 뒤집는 것이다: (i) `JointModule`→`JointAssembly`, (ii) `RobotArm`의 부모 `Equipment`→`Assembly`. 뒤집을 때 `CR-NEXT-robot-structure-ontology.md:184`의 `equipment_level` 규칙과 `Equipment` 클래스(`robot-parts:98`)의 역할(`TeachPendant` 등만 남는 상위)을 다시 정해야 한다. 이는 문서 수정 범위다(추측: `Equipment`를 아예 없애는 쪽은 `OperatingDevice` 아래만 남아 의미가 약해진다).
- 이름 접미사 불일치(Assembly/Module)가 원인이 된 불편은 사실 층 이름과 클래스 이름을 섞어 쓴 데서 온다. "클래스 이름은 CAD·PDM 용어(`…Assembly`), 층 표시는 개념 `Module`"로 나누면 두 초안이 양립한다. 이 점이 추천의 가장 강한 근거다.

### Gaps
- 사용자가 받은 "제안 요약"의 원문은 보지 못했다. 위 판정은 요약문에 근거한다.

## 4. "층 표시"를 OPMS 온톨로지에서 표현할 수단과 원칙 1·lint와의 충돌 여부

### Takeaway
수단은 이미 있다: `rules.yaml`의 `class_trait` 규칙(체계 개념 선언, 하위 상속, 가장 가까운 선언이 이김). 원칙 1(클래스 이름으로 분기하는 코드 금지)과 충돌하지 않는다. 단, **`rules.yaml`은 제안 적용 명령이 쓰지 않으므로 관리자가 직접 PR로 바꿔야 한다.**

### Cited Findings
- `class_trait`는 "분류 전체의 사실"을 개념 체계로 선언한다. 하위 분류가 상속하고 같은 체계를 다시 선언하면 가까운 선언이 이긴다. 한 분류에 같은 체계 두 번 선언은 오류다(`src/registry/ontology/rules/class_trait.py:1-9`, `:48-60`). 상속은 코드가 아니라 `traits_of`가 `cls.path`와 규칙 데이터로 계산한다(`class_trait.py:63-72`). 등록 검증(evaluate)에는 영향이 없다(`:44-46`).
- 현재 원본에 이미 쓰인다: `function`, `tool_requirement`(`ontology/rules.yaml:36-95`). `HandTightBolt`가 `Bolt`의 `ToolRequired`를 `ToolFree`로 덮어쓴다(`rules.yaml:70-76` 근처). 즉 "상위가 모듈, 로봇 팔만 단위 장비로 덮어쓰기"와 같은 패턴이 이미 운영 중이다.
- 실험 A: `Assembly`에 `assembly_level=[Module]`, `process_stage=[SubAssembly]`를 선언하고 `RobotArm`(부모 `Assembly`)이 `Unit`·`FinalAssembly`로 덮어쓰면 `traits_of`가 `RobotArm → {assembly_level: (Unit,), process_stage: (FinalAssembly,)}`, `JointAssembly → {Module, SubAssembly}`를 돌려준다. 컴파일 성공·경고 0.
- 같은 부모 리프의 구분 속성 규칙(W4, 제안 검사는 L5)은 `Assembly` 아래 `JointAssembly(jointsCovered)`·`ToolIOAssembly(gpioPorts)`·`RobotArm(payload)`가 서로 다른 필수 속성을 가져 통과한다(`lint.py:144-154`; 실험 A 경고 0).
- 제안 적용 명령의 대상 파일은 `classes.yaml·properties.yaml·constraints.yaml·vocab/concepts.csv·vocab/terms.csv`이고 `units.csv`·`rules.yaml`은 쓰지 않는다(`docs/PRD.md:1278`). 초안도 같은 이유로 "구조 규칙은 관리자가 `rules.yaml`을 직접 PR"(D8, `CR-NEXT-robot-structure-ontology.md:210`)이라 적었다.
- 대안 평가: "층"을 부품 속성으로 두는 것은 초안이 이미 버렸다("부품마다 값이 다른 속성이 아니라 분류 전체의 사실", `:55`, D4 `:206`). 클래스 계층으로 층을 표현하는 것은 `Equipment`/`Assembly`처럼 부모를 층으로 쓰는 방식이라 "크기를 이름이 아닌 층 표시로" 하자는 결정 2의 취지와 어긋난다.

### Inferences
- 원칙 1 위반 가능성은 **소비자 코드**에서 생긴다. 층을 읽는 코드가 `traits_of(...)['assembly_level']`를 읽으면 안전하고 `class_code == "RobotArm"` 식으로 분기하면 위반이다. 지금은 `traits_of`를 쓰는 곳이 `substitutes.py:203` 하나뿐이다(grep 확인). 층을 쓰는 새 소비처는 아직 없다.
- 상속 방향이 한쪽으로 치우친다: `Assembly`의 기본값이 `Module`이므로 로봇 팔·컨트롤러처럼 모듈이 아닌 하위 분류가 덮어쓰기를 **잊으면 조용히 `Module`이 된다**. 규칙 severity가 warning이고 컴파일은 통과한다(실험 A에서 덮어쓰기를 빼는 변형은 돌리지 않았다, 추측). `Assembly`에 층 기본값을 두지 않고 하위마다 선언하는 쪽이 더 안전하다는 의견은 가능하나 초안은 부모에 선언했다(`:186`).
- 현재 `class_trait` 규칙은 한 분류당 체계별 값 목록(`values`)을 주므로 "층"이 여러 개인 품목은 표현되지만 단일 값 강제는 없다. 값이 정확히 하나여야 한다는 검사는 `class_trait`에 없다(`class_trait.py:48-60`에서 `values` 길이만 최소 1). 층을 유일값으로 쓰려면 규약이 필요하다(추측: 현재는 관리자 PR 리뷰로 보장).

### Gaps
- Neo4j 반영 후 챗봇·화면에서 `class_trait` 값이 어떻게 보이는지는 확인하지 않았다(계약 변경 여부는 초안이 "없음"이라 주장, `CR-NEXT-robot-structure-ontology.md:322`).

## 5. concepts.csv가 공정 용어 원본으로 적합한가

### Takeaway
**적합하지만 조건이 붙는다.** 개념 코드 규칙·한글 라벨·변경 절차(제안 적용 명령으로 개념 행 추가 가능)는 맞다. 부적합한 점은 체계를 넘는 상위 지정 불가, 개념 코드의 전역 유일성, 쓰는 곳이 없으면 W1 경고(현재 시험 실패), 영문 라벨 이중 관리, 그리고 이 개념을 소비하는 코드가 아직 없다는 것이다. 별도 어휘 파일은 컴파일러·로더·diff·스냅샷 해시·제안 적용 전부에 코드 변경이 필요해서 지금은 더 나쁘다.

### Cited Findings
- 개념 코드 영숫자 규칙이라 `DieCasting`은 통과하고 `DIE_CASTING`은 L2로 막힌다(실험 D, `naming.py:22`).
- **체계 간 상위 지정 불가**: `process_method,DieCasting,…,Forming`(`Forming`은 `process_stage`)은 `concepts.csv: DieCasting의 상위 개념 Forming이(가) 다른 체계다`로 컴파일 오류다(실험 B, 규칙 위치 `src/registry/ontology/compile.py:252-253`). `process_map.csv`는 `FORMING`을 `process_stage`, 그 하위 `DIE_CASTING`을 `process_method`로 쪼갰으므로(`process_map.csv:3-4`) **LPG의 `SUBPROCESS_OF` 계층이 이 구성으로는 표현되지 않는다**. 한 체계 안에서 `broader`로 두는 것은 가능하다(`material`의 `Stainless ⊃ SUS304`와 같은 방식, `concepts.csv:2-4`).
- **개념 코드는 체계 상관없이 전체에서 유일**: `by_code`가 코드 하나로 키를 잡는다(`compile.py:239-246`). 실험 E: `assembly_level`의 `Module`과 같은 코드를 `process_method`에 넣으면 `개념 코드 Module이(가) 두 번 있다`. 같은 구조상 한국어 표기가 같은 `구매`(`Procurement`·`Buy`) 같은 라벨 중복은 서로 다른 체계에서는 허용된다(라벨 일치 검사는 체계 단위, `compile.py:338-346`).
- **W1 경고**: 어느 속성도 쓰지 않고 `class_trait` 규칙도 참조하지 않는 개념 체계는 W1이다(`src/registry/ontology/lint.py:10`, `:166-168`). 실험 C: 방법 체계만 추가하고 규칙이 없으면 `[W1] Scheme:process_method: 어느 속성도 이 체계를 쓰지 않는다`가 `compiled.warnings`에 실린다. 그런데 `tests/unit/test_compile.py:35`는 실제 원본의 `compiled.warnings == []`를 단언하므로 **이 상태로 적용하면 현재 시험이 실패**한다. 초안도 같은 사실을 적었다("W1 ... `process_method`를 쓰는 속성·규칙이 아직 없음", `CR-NEXT-robot-structure-ontology.md:287`).
- **시험·픽스처 연동**: 실제 원본과 `tests/fixtures/ontology`는 해시가 같아야 한다(`tests/unit/test_compile.py:38-40`). 버전 `0.14.0`이 하드코딩돼 있다(`test_compile.py:33`). 클래스·개념 집합도 하드코딩이다(`tests/unit/test_ontology_diff.py:222-232`, `BASE`는 픽스처, `tests/ontology_util.py:46`). 따라서 개념·클래스 추가는 픽스처·기대값 변경을 동반한다. CLAUDE.md는 테스트의 기대값 변경을 "기대값이 틀렸다고 판단되면 근거와 함께 보고"로 제한한다.
- **변경 절차**: `ontology/` 내용 변경은 멈추고 물어볼 항목이고(CLAUDE.md "멈추고 물어볼 것"), 제안 적용 명령은 `concepts.csv`에 끝에 덧붙이기만 한다(`docs/PRD.md:1278`). 제안이 만들 개념은 기존 속성의 체계에 속해야 새 개념 체계 신설과 `class_trait` 규칙은 관리자 직접 PR이 필요하다(규칙 파일을 안 쓰므로). 이 부분은 PRD 제안 절을 읽어 추론했고 제안 검사 코드의 실제 거부 여부는 돌려보지 않았다(추측).
- **영문 라벨**: `concepts.csv`에는 `pref_label` 한 칸뿐이다(`concepts.csv:1`). LPG `process_type.csv`는 `label_ko`·`label_en`·`definition_ko`를 가진다(`LPG\data\lpg\nodes_ProcessType.csv:1`). 영문 라벨과 정의는 `terms.csv` 행으로 옮겨야 하고 정의 칸은 `concepts.csv`에 없어 **소실된다**(추측이 아니라 열 구조 비교 사실).
- 이 개념을 쓰는 곳이 없다: 속성이 개념형 값으로 쓰는 `process_*` 체계가 없고, 추출·정규화·검증 노드는 `class_trait`를 읽지 않는다(등록 검증 영향 없음, `class_trait.py:44-46`). 지금 소비자는 `substitutes`(기능·공구)뿐이다. 즉 공정 개념은 **읽기 전용 어휘**로만 존재하고, 순서(`process_flow`)·조건(`process_condition`)·조회 스킬은 전부 미구현이다(`CR-NEXT-robot-structure-ontology.md:313-320`).
- 개념 표기는 컴파일러의 용어 색인에도 올라간다(`compile.py:532-550`). 클래스·속성·개념이 같은 정규화 문자열을 가지면 한 항목에 여러 종류 대상이 걸린다(예: 클래스 `Assembly`와 공정 개념 `Assembly`가 있을 때, 추측: 클래스 표기 일치 판정은 `class` 종류만 보는지 확인하지 않았다). `process_map.csv`는 LPG의 `ASSEMBLY`를 코드 후보 빈칸으로 둬서 이 충돌을 피했다(`process_map.csv:13`).
- 변경 규모가 작지 않은 이유: 개념 추가는 diff상 minor(추가만)이다(`CR-NEXT-robot-structure-ontology.md:196`에서 개념 +19 등이 minor). 그러나 Neo4j에는 `ontology sync`로 반영되고, 스냅샷 해시가 바뀌므로 진행 중인 검토 건이 옛 버전에 고정된 채 남는다(원칙 2, CR-007의 버전 고정). 이 영향의 실제 범위는 읽지 않았다.
- **PDM의 `Operation`(체결·용접·압입·장착·삽입·커버 조립)이 제3의 공정 어휘**다(`assembly-rules-spec.md:36-63`). 이것은 LPG `ProcessType`과 **축이 다르다**: LPG는 제조 공정(성형·가공·조립…), PDM은 조립 작업 종류(결합류). 초안 `joining_method` 체계(결합 ⊃ 용접·볼트 체결)가 PDM `Operation`에 가깝다(`CR-NEXT-robot-structure-ontology.md:281-287`). 결정 4의 "정답지 한 곳"이 세 곳 모두를 포괄하려면 세 어휘의 축(단계/방법/결합)을 구분해 `concepts.csv`의 체계를 나눠야 한다.

### Inferences
- 대안 "별도 어휘 파일"은 `OntologySource`·`compile.py`·`loader.py`·`diff.py`·스냅샷 해시·제안 적용이 모두 `concepts.csv` 기준이라(`PRD.md:1278`, `compile.py`) 코드 변경과 계약 영향이 생긴다. 지금 `concepts.csv`+`class_trait`로 되는 범위를 쓰는 것이 승인 비용이 가장 적다. 다만 규모가 커지면(방법 수십 개, 영문·정의·동의어·상태) 별도 파일이 나은 시점이 올 수 있다(추측).
- "확정된 용어만" 기준은 LPG `ProcessStep.status`와는 별개로 **용어(`ProcessType`) 자체의 확정**이어야 한다. 용어 17개 중 사용자가 확정한 것이 없다(`CR-NEXT-robot-structure-ontology.md:39`, `:233`). 따라서 "PR 승인으로 확정"이라는 절차가 사실상 용어 확정 절차가 된다.
- 한 체계로 묶을지 두 체계(단계·방법)로 나눌지가 계층 보존과 직결된다. 한 체계(`process`)에 `broader`로 `Forming ⊃ DieCasting`을 두면 LPG `SUBPROCESS_OF`를 그대로 옮길 수 있지만, 초안의 `class_trait`가 "이 분류는 단계 X에서 만들어진다"(`process_stage`)와 "방법 Y를 쓴다"를 따로 선언하는 구조와는 어긋난다. 어느 쪽이든 추천에는 이 선택이 빠져 있다.

### Gaps
- 제안 적용(`proposal apply`)이 새 `scheme`을 만드는 개념 행을 실제로 받아주는지, 그때 W1이 `check_proposal`에서 오류로 오는지 경고로 오는지는 돌려보지 않았다.
- 개념 추가가 chatbot 스킬 시험(`test_chat_skills_ontology_*`)과 Neo4j 통합 시험 기대값에 미치는 영향은 전수 확인하지 못했다(일부는 자체 소형 픽스처를 쓴다).

## 6. 추천에서 빠진 위험

### Takeaway
(1) 이중화 위험은 두 곳이다: 한글 라벨 vs 영문 코드, PDM `_ASSY` 접미 vs OPMS 클래스 코드. (2) 이름 통일이 `class_rule.csv`의 `class_code` 열과 PDM 쪽 매핑까지 번지는지 정해야 한다. (3) 세 어휘 축 혼재와 "확정" 기준 공백이 가장 큰 미결이다.

### Cited Findings
- **`_ASSY` 접미 ↔ 클래스 코드**: CAD 이름 → 클래스 매핑은 이미 데이터로 있다(`LPG\sources\class_rule.csv:4-9`). 이름을 바꿔도 코드 분기는 없고 `class_code` 열 값만 바뀌므로 원칙 1 문제는 아니다. 그러나 접미사가 있어도 `ARM_ASSY`처럼 `ArmAssembly`(사용 안 함 판정, `class_map.csv:26`)가 되는 경우와 `BASE_ASSY`(`BaseAssembly`↔`BaseModule` 미작성, `:27`)가 있어 **모든 `_ASSY`가 같은 층이 아니다**. "CAD/PDM은 `_ASSY` = 조립품"이라는 서술은 사실이지만 `_ASSY` → `Module` 층의 1:1 대응은 아니다(8.1절은 본체 바로 아래 `*_ASSY`만 모듈이라 한정, `CR-NEXT-robot-structure-ontology.md:51`). `HCR3A_ARM_ASSY_R1_ASM`(`LPG\docs\model-correspondence.md:90`)은 `ArmAssembly`다.
- **PDM 쪽 이름**: PDM의 `item_type`은 `assembly/part/standard/purchased`(`CR-NEXT-onto-pdm-merge-prep.md:67`)이고 분류 코드를 갖지 않는다(조립품 `:Part`는 `INSTANCE_OF` 없이 둔다, `Onto_PDM\연동\docs\neo4j-lpg-design.md:119`). 즉 PDM의 "조립품"은 `item_type='assembly'` 열거값이고 OPMS 클래스 `…Assembly`와 별개 축이다. `item_type=assembly` ↔ `assembly_level∈{System,Unit,Module}` 대응표가 이미 제안돼 있다(`CR-NEXT-onto-pdm-merge-prep.md:69-76`). 클래스 이름 `Assembly`와 `item_type` 값 `assembly`가 같은 철자라 **혼동 위험**이 있다(추측: 코드·질의에서 대소문자만으로 구분).
- **한글/영문 이중화**: 개념 코드는 영숫자, 한글은 `pref_label`(단일). LPG는 `label_ko`·`label_en`이 있어 영문을 어디에 둘지 정해야 한다(5절). 공정 용어의 한글 표기가 LPG(`다이캐스팅`)·초안(`가공·제작`)·PDM(`체결`)에서 서로 다르다. `terms.csv`의 표기 일치 규칙은 정규화 문자열이 겹치면 경고(W5)나 오류(L4)가 되므로(`lint.py:7`, `:14`) 동의어를 넣을 때 충돌 점검이 필요하다.
- **라벨 충돌과 같은 DB 문제는 이 두 결정의 전제다**: LPG `Term`·`ProductModel` 라벨이 OPMS `:Term`과 겹쳐 `ontology sync`가 LPG 노드를 지울 수 있다(`label_collisions.csv:2`, `CR-NEXT-onto-pdm-merge-prep.md:80-81`). 결정 1이 어떻게 되든 이름 통일(결정 2)은 "OPMS 소유 라벨 `Class`·`Concept` 등은 읽기만"이라는 소유 규칙(`:35-39`)을 전제로 한다.
- **개념·클래스 코드 수정 불가 성질**: 개념·클래스 코드를 나중에 바꾸면 diff가 삭제+추가(major)로 읽힌다(`src/registry/ontology/diff.py` 주석, 버전 올림 규칙 major = 삭제, `CR-NEXT-head-type-ontology.md` 1절 표 '버전 올림'). 이름 통일은 **적용 전에** 끝내야 한다. 이미 적용된 뒤 이름을 바꾸면 major 비용이 든다(근거는 해당 CR의 서술이며 `diff.py`를 직접 다시 읽지는 않았다).
- 모든 신규 클래스 리프의 `L1`: LPG 분류 27개를 그대로 올리면 컴파일이 실패한다(새 리프 23개 전부 `L1`, `CR-NEXT-onto-pdm-merge-prep.md:50`). 이름 통일 이후에도 `StructuralPart` 계열 10개는 구분 속성이 없어 보류다. 결정 2는 이 보류와 별개다.

### Inferences
- 추천이 말하는 "층 표시"는 이미 `assembly_level` 개념이므로 새 설계가 아니라 **초안 3.3·3.4절을 채택**하는 일이다. 결정 2의 실제 변경점은 클래스 이름 두 개, 로봇 팔의 부모, 그리고 `Equipment`의 운명이다.
- 한 가지 대안: LPG 이름을 `…Module`로 맞추는 쪽의 비용은 LPG 데이터 재생성이고(LPG 작성자가 선언 파일 수정·재생성을 이미 제안, `CR-NEXT-onto-pdm-merge-prep.md:102`), OPMS 쪽은 무료다. 반대로 `…Assembly`로 맞추면 OPMS 초안 문서 수정만 든다. 두 쪽 모두 `ontology/` 비용은 0이다. 따라서 이름 선택의 실제 기준은 비용이 아니라 용어 정합(CAD/PDM 용어와의 일치)이고, 이 기준에서는 `…Assembly`가 더 낫다(PDM 문서 `item_type=assembly`, CAD `_ASSY/_ASM`, `class_rule.csv`).

### Gaps
- PDM(Windchill 계열로 "보임", 확인 안 됨, `CR-NEXT-robot-structure-ontology.md:263`) 쪽이 `_ASSY` 접미를 실제 품명 규칙으로 갖는지는 CAD 메타데이터 한 사례(`HCR3A_J1_ASSY_R1_ASM`)만 봤다.
- `RobotArm` vs `RobotBodyAssembly` 동일성은 확인하지 못했다.

## 부록: 확인한 검사 실행 요약

| 실험 | 변경 내용(임시 복사본) | 결과 |
|---|---|---|
| A | `Assembly`+`JointAssembly`+`ToolIOAssembly`+`RobotArm`(부모 `Assembly`), `assembly_level`·`process_stage` 체계와 `class_trait` 4개(`RobotArm`은 `Unit`·`FinalAssembly`로 덮어씀), `kg` 단위 | 컴파일 성공, 경고 0, `traits_of` 기대대로 |
| B | 방법 개념의 `broader`를 단계 개념으로 | 오류 `상위 개념 ... 다른 체계다` |
| C | `process_method` 체계 개념만 추가(규칙 없음) | 성공이나 경고 1건 `[W1] Scheme:process_method` |
| D | 개념 코드 `DIE_CASTING` | `[L2]` 이름 규칙 오류 |
| E | 방법 개념 코드를 `Module`(다른 체계 개념과 동일)로 | 오류 `개념 코드 Module이(가) 두 번 있다` |
| F | `JointModule`을 같이 추가 | 제약 누락 오류만 났고 이름 중복 자체는 시험되지 않은 불완전 실험이라 결론에 쓰지 않았다 |

`git status`로 확인한 결과 이 조사가 만든 변경은 `research_notes/` 아래 이 노트뿐이다(기존 미추적 파일 외).
