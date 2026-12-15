# 결정 3: 구조 부품(하우징·커버·브라켓 등)을 OPMS 온톨로지에서 어떻게 구분할지

모든 근거는 로컬 저장소(D:\ernest_hemingway_OPMS, 브랜치 PDM, 온톨로지 0.14.0)를 읽은 것이다. 외부 웹 자료는 쓰지 않았다(질문이 로컬 근거 검증이라서). 아래 [경로:줄]은 모두 이 저장소 기준이다. 코드를 실행하지 않았고 읽기만 했다(실행해 확인한 것은 "작성자가 실행했다고 문서에 적은 것"으로만 인용한다). 이 노트는 어떤 파일도 바꾸지 않았다.

---

## 1. lint 규칙 W4는 정확히 무엇이고, 하우징/커버는 왜 걸리나

### Takeaway
W4는 "같은 부모 아래 리프(자식 없는 클래스) 둘 이상이 구분 속성(distinguishing_properties) 집합이 같다(빈 집합 포함)"는 조건의 **경고**이고 컴파일을 막지 않는다. 오류(L5)가 되는 건 온톨로지 **제안 검사(엄격 모드)에서 새로 만든 리프**뿐이다. 그리고 구조 부품 보류의 실제 장벽은 W4만이 아니라 **L1(오류: 계열 루트 `key_properties` 없음)이 먼저**다. 사용자가 받은 제안 요약("W4를 통과하지 못해 보류")은 이 점에서 불완전하다.

### Cited Findings
- 조건: 같은 부모의 리프를 `own_distinguishing` 집합으로 묶어 묶음에 둘 이상이면 각 리프를 W4로 낸다. 빈 집합 둘도 같은 묶음. 새 리프(엄격 모드 `new_classes`)면 L5로 바꿔 낸다 — [src/registry/ontology/lint.py:143-154] (함수 `_siblings`), 머리말 설명 [lint.py:8,13]
- 심각도: `ERROR_CODES`는 L1~L6, `WARNING_CODES`는 W1~W5 — [lint.py:32-33]. W4는 경고, `lint()`가 오류만 `CompileError`로 올리고 경고는 `CompiledOntology.warnings`(해시 밖)에 남김 — [lint.py:1-3, 66-75]
- PRD 표: L5 "오류(엄격 모드에서 `new_classes`의 리프만)", W4 "경고 / 같은 부모의 리프 중 `own_distinguishing`이 빈 리프가 둘 이상이거나, 형제끼리 `own_distinguishing` 집합이 같다" — [docs/PRD.md:1267, 1272]
- 경고로 둔 이유(결정 E17/K1): 오류로 두면 기존 테스트(SocketBolt, CarriageBolt 등)가 깨져 형제 규칙을 경고로 내리고 새 리프에만 오류를 낸다 — [docs/changes/CR-003-ontology-agent.md:70], [docs/DECISIONS.md:540]
- 시험으로 고정된 동작: 구분 속성 없는 형제 둘 → W4 2건이지만 `result.ok`; 엄격 모드에서 새 리프만 L5, 기존 리프는 W4 그대로 — [tests/unit/test_lint.py:167-171, 199-209]
- 구분 속성의 뜻은 "속성의 **존재**"다. 값의 차이를 적을 곳이 없다 — [docs/changes/CR-NEXT-head-type-ontology.md:43, 59]
- 하우징/커버가 걸리는 이유(문서 기술): `StructuralPart` 아래 리프 9개(Housing, HousingCover, ArmLink, ArmCover, BasePlate, MountBracket, PanelCover, EnclosureCase, Door)는 LPG가 이름 규칙(`class_rule.csv`)으로만 나눴고 데이터에 구분 속성이 없다. 작성 세션(main-aa)도 확인 — [docs/changes/CR-NEXT-onto-pdm-merge-prep.md:52], [docs/changes/onto-pdm-merge/class_map.csv 행 Housing~Door]
- 같은 행들의 lint_note는 전부 **"L1 + W4"**다. L1은 오류(리프에 family_root 없음, 즉 자신이나 조상에 key_properties 없음) — [class_map.csv], [lint.py:87-90]. 작성자는 LPG 새 분류 27개를 OPMS 복사본에 덧붙이면 컴파일이 실패하고 새 리프 23개가 전부 L1이라고 실행으로 확인했다고 적었다 — [CR-NEXT-onto-pdm-merge-prep.md:50]
- L6도 걸린다: 계열 루트는 blocking 속성 1개 이상(문자열·개념형만, [src/registry/ontology/compile.py:35]), 핵심 속성 2개 이상, blocking 속성은 루트에서 required — [lint.py:126-140]. 즉 구조 부품은 "구분 속성"보다 먼저 "중복 판정 키(핵심 속성)를 무엇으로 할지"가 정해져야 컴파일된다.
- robot-structure CR D6: 단품층(Housing, HousingCover, ArmLink, RotationRing)은 "문서에서 구분할 속성이 없다"며 보류 — [docs/changes/CR-NEXT-robot-structure-ontology.md:208]

### Inferences
- W4 단독이라면 관리자가 직접 PR로 `ontology/`를 고치는 경로에서는 경고로 통과 가능하다(추측: 팀이 "현행 원본 경고 0"을 유지 정책으로 삼는지는 확인 못 했다. 경고 0을 강제하는 테스트는 찾지 못했다. 문서는 "현재 원본도 경고 0"이라고만 서술 [CR-NEXT-robot-parts-ontology.md:221]). 다만 온톨로지 제안(proposal) 경로로 넣으면 L5 오류다.
- 따라서 보류의 진짜 기술적 원인은 "W4 경고"보다 **L1/L6(구조 부품 계열의 키 속성 미정의)**이고, 이것은 설계 담당자에게 묻는 질문(A)이 W4 구분 속성뿐 아니라 "중복 판정 핵심 속성이 무엇인가"까지 포함해야 한다는 뜻이다.

### Gaps
- W4를 "경고라도 허용"하는 팀 정책이 있는지는 로컬 문서에서 확인하지 못했다.

---

## 2. 이름만 다른 클래스를 구분하는 현재 온톨로지의 기존 방식

### Takeaway
기존에 세 가지 방식이 이미 쓰인다. (a) 존재하는 구분 속성(`HexFlangeBolt.flangeDiameter`, `ToothLockWasher.toothType`), (b) **중간 클래스 밑에 리프를 혼자 두어 W4 자체를 피하는 방식**(`HandTightBolt→WingBolt`, `LockWasher→SpringWasher`, 초안의 `Cover→BoltCover`, `OperatingDevice→TeachPendant`), (c) **한 클래스 + 개념형 속성(블로킹)으로 종류를 값으로 두는 방식**(초안의 `Cable.cableFunction`). "이름만 다른 두 형제 리프를 값으로 구분하는 기능"은 아직 없다(`fixed`, 미구현).

### Cited Findings
- 현행 `ontology/classes.yaml`: `HexBolt`(구분 속성 없음)·`HexFlangeBolt`(`distinguishing_properties: [flangeDiameter]`)는 구분 속성 집합이 달라(빈 집합 vs 하나) 통과 — [ontology/classes.yaml:14-22]
- 묶음 아래 혼자 두는 방식: `HandTightBolt`·`HandTightNut`·`LockWasher`는 "육각볼트와 형제 리프가 아니어서 구분 속성 없이 품명으로 가른다" 주석 — [ontology/classes.yaml:23-30, 49-56, 72-79]. DECISIONS D34: "구분 속성 없이 품명으로 가르고(lint W4·L5 없음)", 날개 폭을 구분 속성으로 두면 구분 근거가 없는 문서가 map_class 신뢰도 0.6으로 깎여 **묶음 방식으로 바꿨다** — [docs/DECISIONS.md:57]. D32도 스프링와셔를 `LockWasher` 아래 둔 이유가 같다 — [docs/DECISIONS.md:55]
- 로봇 부품 초안 D4: 구분할 속성이 없는 `TeachPendant`와 `BoltCover`는 중간 클래스(`OperatingDevice`·`Cover`) 아래 혼자 둔다 — [CR-NEXT-robot-parts-ontology.md:44]
- 개념형 속성으로 용도를 값으로 두는 방식: `Cable`은 한 클래스에 `cableFunction`(concept, 체계 `cable_function`: Power·ToolIO·EtherCAT·RobotLink·PendantLink)을 **블로킹 필수 속성**으로 두고 용도별 클래스로 쪼개지 않았다. "용도가 늘면 개념 추가만으로 된다" — [CR-NEXT-robot-parts-ontology.md:81-89, 152, 203-206, 256]
- 구분 속성이 문서에 없을 때의 비용: map_class는 구분 속성 근거가 문서에 없거나 형제의 구분 속성이 문서에 보이면 신뢰도를 상한(`distinguishing_missing_cap`, 0.6)으로 깎는다 — [src/registry/nodes/map_class.py:41-48, 70-80], [docs/DECISIONS.md:57]
- 톱니와셔는 구분 속성(toothType)이 **핵심 속성**이기도 한 자기 계열로 만들어 중복 판정까지 분리했다 — [ontology/classes.yaml:80-93], [docs/DECISIONS.md:57]

### Inferences
- 하우징/커버 같은 부품에서 "실제 차이 속성"을 구분 속성으로 올리면(추천 A), 그 값이 문서에 없을 때마다 map_class 신뢰도가 0.6으로 깎인다는 선례(D34의 날개 폭 → 묶음 방식 전환)가 이미 있다. 즉 A는 "속성을 찾으면 끝"이 아니라 "그 속성이 사양서에 실제로 적혀 있는가"까지 맞아야 한다.
- 구조 부품도 선례 (b)나 (c) 중 하나로 **코드 변경 없이** 표현할 수 있어 보인다(아래 3절).

### Gaps
- 구조 부품 쪽 실제 사양서(PDM `PART_NAME`/`SPEC`/`SIZE`, 대부분 `-`)에 하우징과 커버를 가를 수치 속성이 있는지는 미확인(robot-structure 8.3절은 `SPEC`이 대부분 `-`라고 함 — [CR-NEXT-robot-structure-ontology.md:261-267]).

---

## 3. 선택지 B("부품 역할" 값)는 코드 변경 없이 되는가, 정말 새 기능인가

### Takeaway
"새 기능(코드 변경)이 필요하다"는 전제는 **절반만 맞다.** (i) 역할을 한 클래스의 **개념형 속성 + concepts.csv 값**으로 두는 방식은 기존 메커니즘(`Cable.cableFunction`과 동일)이라 **코드 변경이 필요 없다.** (ii) 하우징·커버를 **별도 리프 클래스로 두면서** 그 값(역할)으로 W4를 통과시키려면 코드가 필요하다 — 이것이 `CR-NEXT-head-type-ontology`의 클래스 "고정 값(`fixed`)"이며 현재 코드에는 **없고**(미구현), 계약·컴파일·lint·dedupe·정규화·제안·마이그레이션 등 U1~U10 단위의 큰 CR이다. 두 경우 모두 `ontology/` 내용 변경은 승인(관리자) 사항이지만 이는 A도 마찬가지다.

### Cited Findings
- 현재 코드에 `fixed`는 없다: `src/registry/ontology/*.py`에서 `fixed` 검색 결과 없음. 스키마가 `extra="forbid"`라 YAML에 적으면 읽기 오류 — [head-type CR:129, 415]
- 개념형 속성 + 개념 값은 데이터만으로 추가된다. 추가만이면 minor이고 같은 파이프라인이 코드 수정 없이 처리한다(원칙 1, PRD #storage) — [CR-NEXT-robot-parts-ontology.md:9]. 실제 `Cable` 초안이 컴파일 성공·lint 오류 0·경고 0·추가만으로 확인됨 — [같은 문서:216-223, 작성자가 실행했다고 적음]
- 역할을 클래스가 아니라 값으로 둘 때 W4는 애초에 발생하지 않는다: W4는 같은 부모의 **리프 둘 이상**일 때만이고 한 클래스 하나면 `_siblings`가 낼 게 없다 — [lint.py:143-154]
- 같은 속성이라도 **구분 속성 집합**(존재)이 같으면 값이 달라도 W4다: 개념형 `structuralRole`을 모든 구조 리프에 똑같이 두면 집합이 같아 그대로 W4. 값으로 구분하려면 `fixed`(코드)가 필요하다 — [lint.py:148], [head-type CR:59, 88-94, 160-181]
- `fixed` CR이 요구하는 승인 항목: 계약(`contracts.py`) 필드 3곳 + `CONTRACT_VERSION` 5→6, 온톨로지 YAML 스키마, 컴파일 결과 형식, lint·diff 판정, Neo4j 모델(`:HAS_PROPERTY.fixed`), 프롬프트 2종 판 올림, gold 기대값, `registry migrate fixed-values` 명령 — [head-type CR:10-31]. 구현 단위 U1~U10 — [head-type CR:332-357]
- 이 CR은 초안(승인 전)이며 구현된 흔적이 없다. `docs/DECISIONS.md`와 `PRD.md`에 `head-type`·`headType` 검색 결과 없음(grep 확인). robot-structure·merge-prep 문서도 "head-type CR을 먼저 구현" 상태로 서술 — [CR-NEXT-onto-pdm-merge-prep.md:52, 89]
- CLAUDE.md "멈추고 물어볼 것" 목록: State·Issue 코드·interrupt 형식, Protocol, Neo4j 모델·운영 DB 스키마, 의존성, settings 임계값, **`ontology/` 내용 변경**. 개념형 속성·concepts.csv 추가는 마지막 항목(내용 변경)에만 해당하고 코드·계약 항목은 건드리지 않는다. 원칙 1(클래스·속성·개념 이름으로 분기하는 코드 금지)은 `fixed`도 "동등 비교 하나, 이름 분기 없음"으로 설계되어 위반하지 않는다 — [head-type CR:204], CLAUDE.md 원칙 1

### Inferences
- 사용자가 받은 제안의 B 설명("새 기능을 만든다 — '부품 역할' 같은 값을 부품에 적어 구분, 코드 변경과 승인 필요")은 **방식 (ii)를 가정한 것**으로 보인다. 같은 B라도 (i)는 코드 변경이 아니다. 두 변형을 구분해 물어야 한다.
- 방식 (i)이 가능하면 구조 부품에 대해 "클래스를 9개로 쪼갤지, `StructuralPart`(또는 소수 클래스) 하나 + 역할 개념으로 둘지"가 실제 결정 사항이다. 후자는 `Cable` 선례와 일치한다.

### Gaps
- 방식 (i)을 구조 부품 초안으로 컴파일해 보지 않았다(읽기 전용 조사). `Cable` 선례에서 유추한 것이다.

---

## 4. 중복 판정의 핵심 속성에 "역할"을 넣으면 의미가 있나, "이름 아닌 속성" 원칙은?

### Takeaway
중복 판정(dedupe)은 지금도 **클래스를 점수에 넣지 않는다**: 후보는 `family_root` 아래 모든 클래스이고 점수는 핵심 속성 가중 일치율뿐이다. 다만 형제 클래스 후보는 `class_capped`로 **최대 suspected**로 제한된다(KAN-115). "역할" 값이 블로킹 속성이면 후보 풀을 역할별로 나누는 효과가 있고, 이는 코드 변경 없이 된다. 역할 값이 "이름의 재진술"이라는 우려는 일부 맞지만, 이 저장소는 **분류(map_class)는 표기 이름을 근거로 쓰고, 중복 판정만 정규화 속성으로 한다**는 구조라 원칙 위반은 아니다. 가장 안전한 쪽은 역할을 클래스와 **중복 저장하지 않는 것**(한 클래스+값, 또는 클래스만)이다.

### Cited Findings
- dedupe 후보 범위: `dedupe_scope`가 `family_root`와 `blocking_key`(`<root>|<prop>=<값>`)를 주고 후보 클래스는 `descendants(family_root)` 전체. 클래스가 달라도 분리되지 않는다 — [src/registry/similarity.py:96-114], [head-type CR:46, 187-190]
- 점수: 핵심 속성 가중 일치율, 클래스는 입력이 아니다. 후보 클래스가 문서 클래스와 다르면 `class_capped`로 점수와 무관하게 최대 suspected — [similarity.py:8-9, 71-101], [docs/DECISIONS.md:55 D32]
- 블로킹 키: 블로킹 속성 값 중 하나라도 없으면 `None`(조회 안 함이 아니라 계열 전체 조회, `service.py:190`에서 범위 기록). 블로킹 속성은 문자열·개념형만 — [src/registry/ontology/compiled.py:214-220], [compile.py:35], [similarity.py:109-114]
- head-type CR이 "머리 모양을 핵심 속성(가중치)으로 넣는 안"을 **명시적으로 기각**한 이유: 가중치 1이면 불일치 점수 0.8로 suspected가 뜨고, 임계값에 묶이며, 옛 `:Part`에 값이 없으면 비교에서 빠져 오탐이 새고, 계약·화면 고정 예시가 모두 바뀐다. 대신 "후보 범위 분할(고정 값이 같은 클래스끼리만 후보)"을 채택 — [head-type CR:95-96 (H8·H9), 183-204]. 단 이 기각 근거는 **핵심 속성(가중치) 편입**에 대한 것이고 **블로킹 속성**으로 두는 경우는 직접 다루지 않았다(블로킹 값이 다르면 아예 같은 키가 아니라서 가중치 문제는 없다. 추론).
- PRD 원칙 문장: "이름이 아니라 정규화된 핵심 속성으로 중복을 찾는다" — CLAUDE.md 머리말. map_class는 표기(terms)·구분 속성 근거로 분류를 정하고 점수는 코드가 계산 — [map_class.py:26-80], CLAUDE.md 원칙 3
- 개념형 값은 "선택 가능한 개념 코드 또는 None"(원칙 14), 문서에서 읽은 표기는 `terms.csv`로 개념으로 해소 — CLAUDE.md 원칙 14, [head-type CR:97, 454]

### Inferences
- 형제 클래스 간 오탐 방어는 이미 `class_capped`로 있어서, 하우징 문서와 값이 같은 커버 품번이 **확정 중복(confirmed)**으로 오판되는 일은 현재 코드로도 일어나지 않는다. 남는 위험은 suspected 노이즈뿐이다(핵심 속성이 수치로 완전히 같은 하우징·커버가 실제로 존재할 때만).
- "역할 값이 결국 이름"이라는 비판: 역할이 클래스(Housing/Cover)와 **동시에** 있으면 같은 사실을 두 곳에 쓰는 것이라 서로 어긋날 수 있다(head-type CR이 `fixed`를 클래스에서 코드가 채우게 한 이유, H11). 역할을 속성 하나로만 두고 클래스를 쪼개지 않으면 중복이 없다(`Cable` 방식).
- 구조 부품이 서로 다른 키로 구분되는 것이 사실이라면 실제 중복 판정에서 하우징-커버 구분은 "역할"이 아니라 치수·재질·모델명 같은 핵심 속성이 하는 것이며, 역할은 후보 풀을 줄이는 보조 장치다(추측: 실제 구조 부품 값 분포를 확인하지 못했다).

### Gaps
- 구조 부품 계열의 핵심 속성 후보(치수·재질·`modelName`·PDM `SIZE`/`SPEC`)와 가중치는 어느 문서에도 정해져 있지 않다. 설계 담당·도메인 입력 필요.
- 블로킹 속성으로서의 역할 개념값을 LLM이 CAD 이름(`*_HOUSING`, `*_COVER`)에서 안정적으로 추출하는지(`terms.csv` 정비 필요)는 검증하지 않았다.

---

## 5. "구조 부품만 보류" 시 다른 클래스 병합에 미치는 영향, 보류 상태 표현

### Takeaway
보류는 **문서에만 있고 코드·`ontology/`에는 표시가 없다**(보류 = 단지 추가하지 않은 것). 다른 클래스 병합에는 직접 충돌이 없지만, 구조 설계 초안이 보류 클래스를 **전제**로 쓰는 곳이 있어 연쇄 영향이 있다.

### Cited Findings
- 보류 표시 위치: class_map.csv `opms_status` 열의 "보류" 17건(StructuralPart 계열 10, 밀봉 3, RotationRing·Handle·FanGuard·PowerSocket 등) — [docs/changes/onto-pdm-merge/class_map.csv]; merge-prep 3절 — [CR-NEXT-onto-pdm-merge-prep.md:43-56]; robot-structure D6·5절 "보류" 행 — [CR-NEXT-robot-structure-ontology.md:52, 208, 221]. `ontology/classes.yaml`(17 클래스: 볼트·너트·와셔 계열)에는 구조 부품이 아예 없다 — [ontology/classes.yaml]
- 먼저 합칠 수 있는 것: "초안 있음" 7개(`ElectricalPart`·`Connector`·`Assembly`·`JointModule`·`ToolIOModule`·`RobotArm`·`RobotController`)는 복사본에서 컴파일 성공·lint 오류 0·경고 0·변경 삭제 0(minor)이라고 작성자가 실행 확인 — [merge-prep:46, 88]; [robot-structure:190-197]
- 보류에 걸린 의존:
  - 필요 부품 틀(`composed_of`) 예시가 `Housing`, `HousingCover`, `RotationRing`을 구성 부품 클래스로 참조한다. 컴파일 검사가 "분류가 있다"를 요구하므로 이 클래스가 없으면 `joint_module_composition` 규칙을 둘 수 없다 — [robot-structure:76-84, 86]. 단 `composed_of`(S2)는 아직 구현되지 않았다 — [robot-structure:215-220]
  - 제작 단위 층위 `Component`(단품)에 해당하는 클래스가 없어 PDM `item_type=part`를 분류 특성에서 도출할 수 없다 — [merge-prep:76]
  - LPG `Item`의 `INSTANCE_OF` 대상이 없는 부품은 `INSTANCE_OF` 없이 둔다(Onto_PDM 문서도 같은 처리) — [merge-prep:89]
  - 위치 충돌: LPG는 `HousingCover`·`ArmCover`·`PanelCover`를 `StructuralPart` 아래에, OPMS 초안은 `Cover` 아래에 둔다. 한 군데로 정해야 한다 — [merge-prep:54]
  - `Cover` 아래에 `HousingCover` 등을 추가하면 이미 혼자 있는 `BoltCover`와 **형제 리프가 되어 W4가 생긴다**(D4의 "혼자 둔다" 요령이 깨진다) — [robot-parts D4:44], [merge-prep:54]
  - 커버 하위 분류(용접 커버/볼트 체결 커버)도 같은 W4 문제로 "서로 다른 필수 속성"이 필요하다고 이미 질문 중 — [robot-structure:285, 329]
- 이미 열려 있는 질문: merge-prep 9절 3번 "구조 부품 보류 해소 방식: 구분 속성을 찾을지, `fixed` CR을 먼저 할지" — [merge-prep:104]; robot-structure 8.7절 4번 — [robot-structure:329]

### Inferences
- 구조 부품 보류가 "초안 있음" 7개의 병합을 막지는 않는다. 단 `JointModule` 구성 규칙(S2), PDM 품목 유형 도출, LPG 연결 일부는 구조 부품이 들어올 때까지 비게 되며 이는 이미 문서에 명시된 대가다.
- 커버 계열(`BoltCover`+`HousingCover`+`ArmCover`+`PanelCover`)은 따로 풀어야 한다. 이름이 아니라 "무엇을 덮는가"가 실제 차이일 수 있고(추측), 그것이 곧 "역할/대상" 개념 속성이다.

### Gaps
- 17개 보류 클래스 중 정확히 어느 것이 W4 때문이고 어느 것이 정의 근거 부족(W2/정의 불명)이어서인지는 class_map.csv의 `lint_note`를 요약한 것이고 직접 재실행하지 않았다.

---

## 6. 추천 A → B 순서의 위험과 더 나은 순서

### Takeaway
"A(실제 차이 속성을 담당자에게 묻기) → 안 되면 B"의 큰 방향(구조 부품만 보류, 나머지 먼저 병합)은 로컬 근거와 일치한다. 그러나 (1) B를 "코드 변경이 필요한 새 기능" 하나로 보는 것은 부정확하고, (2) A의 질문 범위를 "구분 속성"으로만 좁히면 L1/L6(핵심 속성) 장벽을 놓치며, (3) 코드 없이 되는 중간 선택지가 있어 순서를 3단으로 쪼개는 편이 안전하다.

### Cited Findings (근거는 위 절 참조)
- A를 위한 질문은 이미 두 문서에서 사용자 확인 대기 상태다: robot-structure 8.7절 4번, merge-prep 9절 3번.
- `fixed` CR은 규모가 크고 미승인: 계약 버전 변경, Neo4j 모델 변경, 프롬프트 판 올림, gold 기대값 변경, 데이터 이전 명령 포함 — [head-type CR:10-31, 332-357]. 구현 순서상 코드가 먼저 병합된 뒤 관리자가 `ontology/`를 바꿔야 한다 — [head-type CR:315-328]. `fixed` 없이 `ontology/`에 `fixed`를 쓰면 `extra="forbid"` 때문에 읽기 오류 — [head-type CR:415]
- 한 번 반영된 코드는 바꾸거나 지울 수 없다(ERP·MES 참조 때문). 클래스 9개를 먼저 만들고 나중에 한 클래스+역할 값으로 바꾸면 클래스 코드 삭제(major·제품 보호 대상)가 된다 — [docs/PRD.md:1274 근처 '코드 이력' 항목, CR-003 E-코드 이력], [diff.py `retired_codes`/`revived_codes` 설명]. (위 항목은 PRD 설명을 읽은 것이고 diff 코드를 직접 따라가 확인하지 않았다.)
- 새 리프 클래스는 제안 경로에서는 L5가 된다는 점은 DECISIONS D32/D34의 사례들이 "구분 속성 없이 묶음 아래에 혼자 둔다"를 반복해서 택한 이유와 같다.

### Inferences (제안하는 순서)
1. **먼저 되돌릴 수 없는 결정인지 따진다.** 클래스로 만든 뒤 철회는 코드 이력 규칙 때문에 어렵다. 반대로 속성/개념 값은 추가만이라 안전하다. 그러므로 확신이 없을 때는 "클래스를 적게, 값(개념)을 많이" 쪽이 유리하다.
2. **A를 넓혀서 묻는다.** "무엇이 다른가"가 아니라 (a) 각 구조 부품 계열의 중복 판정 핵심 속성(L1/L6 해소용 블로킹 1개+핵심 2개), (b) 사양서에 실제로 적히는 값인지(적히지 않으면 구분 속성으로 올리면 map_class 0.6 상한), (c) 하우징·커버를 서로 다른 클래스로 갈라야 할 업무 이유(다른 필수 속성·다른 BOM 용도)가 있는지를 함께 묻는다.
3. **코드 없는 중간 선택지를 B 앞에 둔다.** (b) 묶음 아래 혼자 두기(D34 방식, 구분 속성 없이 품명으로 분류), (c) 한 클래스 + 역할 개념 블로킹 속성(`Cable` 방식). 둘 다 `ontology/` 내용 변경 승인만 필요하다.
4. **그래도 "다른 클래스 + 같은 속성 집합 + 값으로 구분"이 필요하면** 그때 `fixed` CR(B-ii)을 별도 CR로 승인받는다. 머리 모양(볼트)이라는 선행 사용처가 있어 구조 부품만을 위해 만들 CR이 아니다(head-type CR 자체가 볼트를 위한 것).
5. 그동안 구조 부품만 보류하고 "초안 있음" 7개를 먼저 합치는 것은 근거와 일치한다. 단 보류 목록에 `L1`(핵심 속성 미정)을 사유로 함께 적어 두지 않으면 A의 답이 와도 컴파일이 안 되는 상태가 남는다.

### Gaps
- `fixed` CR을 실제로 구현하는 데 드는 시간·인력, 사용자(관리자)가 이를 승인할 의사는 로컬 문서에 없다.
- 구조 부품을 PDM·LPG 쪽에서 실제로 어떤 단위(클래스 9개 vs 소수)로 질의·보고하는지는 LPG·Onto_PDM 저장소 쪽 사정이라 이번 조사 범위 밖(merge-prep 문서에 간접 인용만 있음).
- 외부(웹) 근거는 조사하지 않았다.
