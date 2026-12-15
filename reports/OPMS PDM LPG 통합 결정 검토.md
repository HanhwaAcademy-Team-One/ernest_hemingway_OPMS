# 다섯 결정 모두 방향은 맞지만 넷은 고쳐야 한다

세 장부(OPMS, Onto_PDM, LPG)를 합치는 다섯 결정의 추천안은 **방향은 모두 로컬 저장소 근거와 맞는다. 다만 결정 1만 그대로 유지하고, 결정 2·3·4·5는 전제 서술을 고치거나 빠진 조건을 붙여야 한다.** 결정 1(별도 DB)은 유지하되 근거를 "같은 DB면 LPG의 Term이 지워진다"에서 "라벨이 섞이고 장래에 취약하다"로 바꿔야 한다. 코드를 읽어 보면 지워질 가능성이 낮기 때문이다. 결정 2(JointAssembly 계열 + 층 표시)는 이름과 층 표시 수단이 이미 있어 타당하지만, "이미 만들어진 쪽"은 `ontology/`가 아니라 LPG 데이터이고, 로봇 팔·컨트롤러의 위치가 빠져 있다. 결정 3(설계 담당자에게 질문)은 보류의 진짜 장벽이 W4 경고가 아니라 L1 오류(핵심 속성 미정)라서 질문 범위를 넓혀야 하고, 코드 변경 없이 되는 중간 선택지가 있다. 결정 4(공정 용어 원본 = `concepts.csv`)는 작동하지만 체계 간 상위 지정 불가·코드 전역 유일·W1 경고로 현재 테스트가 깨지는 등 제약 4개가 있고, PRD 범위 확장 승인이 먼저다. 결정 5(각자 자기 소유만)는 취지가 CLAUDE.md와 맞지만 연결 대상인 Onto_PDM `연동`과 LPG `examples/`가 커밋되지 않은 작업 사본이고, 품목·품번 연결표가 없다. 다섯 결정 사이에 서로를 깨는 직접 모순은 없고, **누락과 미정**이 있다.

경로 약어는 다음과 같다. `OPMS` = `D:\ernest_hemingway_OPMS`, `ORCA` = `C:\Users\eodud.김대영.000\orca\workspaces`, `LPG` = `ORCA\auto-ontology\main\examples\hcr-2g-lpg`(브랜치 `isaac/experiment`, 미추적), `PDM` = `ORCA\Onto_PDM\연동`. 근거는 모두 읽기 전용 조사이며, 표시는 "확인"(코드·파일로 확인), "추론"(읽은 것에서 유도), "미확인"(확인 못 함)으로 구분한다. 사용자가 받은 원 제안 요약의 원문은 조사자들이 보지 못했고, 아래 판정은 요약문에 적힌 추천안에 근거한다.

## 한 줄씩 보는 판정: 장부 세 권을 합치는 다섯 갈림길

장부 세 권을 한 서고에 합친다고 생각하면 쉽다. 결정 1은 LPG 장부를 같은 방에 둘지 옆 건물에 둘지, 결정 2와 4는 같은 물건을 부르는 이름과 용어 사전을 어느 쪽 표기로 통일할지, 결정 3은 "하우징"과 "커버"처럼 이름만 다른 부품을 무엇으로 구별할지, 결정 5는 각 장부의 주인이 자기 장부만 고치고 연결은 대응표로 하자는 약속이다.

| 결정 | 추천안 | 판정 | 한 줄 이유 |
|---|---|---|---|
| 1. LPG를 어디에 | 별도 DB(A), 나중에 라벨 변경 | **추천 유지(근거 정정)** | 결론은 타당하나 "Term이 지워진다"는 코드로 확인되지 않음. 실제 위험은 라벨 혼재, 그리고 "별도 DB"는 사실상 별도 인스턴스 |
| 2. 이름·층 | JointAssembly 계열 + 층은 표시 | **수정 후 유지** | 층 표시 수단은 이미 있고 임시 복사본에서 컴파일 성공. 단 RobotArm·Controller 위치, Equipment의 운명, 부모 기본값 위험을 정해야 함 |
| 3. 구조 부품 | 담당자에게 질문(A), 안 되면 B | **수정 후 유지** | 질문에 핵심 속성(L1/L6)을 넣어야 하고, B는 코드가 필요한 것과 필요 없는 것으로 쪼개짐 |
| 4. 공정 용어 | OPMS `concepts.csv` | **수정 후 유지** | 방향은 맞음. 제약 4개, 세 번째 어휘 축(PDM `Operation`), PRD 범위 확장 승인이 선행 |
| 5. 소유·작업 위치 | 각자 자기 소유만, 연결은 매핑 CSV·문서 | **수정 후 유지** | 한정어("승인된 CR 단위, 관리자 적용")와 품목 연결표·커밋 선행이 필요 |

"재검토"로 뒤집을 만한 결정은 없었다. 다만 결정 2의 이름 선택은 `ontology/`에 적용된 뒤에 바꾸면 비용이 커지므로(아래 참조) 적용 전에 끝내야 한다.

## 결정 1: 별도 DB는 맞는 결론이지만 근거와 비용을 고쳐 쓴다

### 같은 DB에 두면 LPG의 Term이 지워지는가

원 제안의 전제는 "같은 DB에 올리면 OPMS의 `ontology sync`가 LPG의 `Term`을 지운다"였다. 코드를 읽으면 이 전제는 **확인되지 않는다.** sync가 지우는 대상은 `Class·Property·Scheme·Concept·Term·Rule` 6개 라벨뿐이고, Term 삭제문은 `MATCH (n:Term) WHERE NOT n.norm IN $keys DETACH DELETE n`이다 (`OPMS\src\registry\ontology\queries.py:52,60,63,70,73,80`, 호출 순서는 `loader.py:202-224`). OPMS `:Term`의 키는 `norm`이고(`OPMS\src\registry\ontology\ddl.py:19`), LPG `Term`은 `norm`이 없이 `term_id`를 쓴다(`LPG\cypher\load_terms.cypher`, `LPG\cypher\constraints.cypher`). Cypher에서 `NOT null IN [...]`은 null이고 WHERE에서 거짓이므로, OPMS 자신의 테스트와 PRD가 명시한 규칙대로(`OPMS\tests\unit\test_query_null_safety.py:1-6`) `norm`이 없는 LPG Term은 삭제 행에서 빠진다. 이것은 **추론**이고 실제 Neo4j에서 돌려 보지 않았다. 준비 문서(CR)도 "라벨 이름과 PRD 10.4 서술로 판단"했을 뿐 실행하지 않았다고 적었다(`OPMS\docs\changes\CR-NEXT-onto-pdm-merge-prep.md:97`).

여기에는 두 가지 단서가 붙는다. 첫째, `$keys`가 비면 `NOT null IN []`이 아니라 `NOT false`가 되어 삭제된다. 정상 sync에서 용어가 0건일 일은 없지만 가드는 없다. 둘째, 안전이 "LPG Term에 `norm`이 우연히 없다"는 사실에 기댄다. LPG에 `norm` 속성이 생기면 사정이 달라진다(미확인). 그래서 같은 DB의 실제 문제는 "삭제"가 아니라 **"혼재"**다. 의미가 다른 두 집단(OPMS 표기 사전과 LPG 용어집)이 같은 `:Term` 라벨 아래 섞여, 라벨만 보는 질의·화면·장래 코드를 오염시킨다. `INSTANCE_OF·SUBCLASS_OF·DESCRIBES·HAS_PROPERTY` 같은 관계 이름도 OPMS와 문자열이 같아 라벨 없는 질의가 LPG 간선을 함께 잡는다. 다만 `src/registry`에서 `:Term`을 라벨 없이 훑는 코드는 찾지 못했다.

한 가지 사실도 바로잡아 둔다. 노트 하나는 "Onto_PDM이 `ProductModel.code` 고유 제약을 이미 같은 Neo4j에 만들었다"고 적었으나(`PDM\neo4j\schema.cypher:24`), 같은 Onto_PDM 설계 문서가 "실제 OPMS DB와의 결합은 확인하지 못했다(opms-standin 모사)"고 밝혔다(`PDM\docs\neo4j-lpg-design.md:143`). 즉 PDM의 같은 Neo4j 전제는 현재 **설계와 모사 수준**이며, `ProductModel` 충돌은 OPMS sync 문제가 아니라 PDM-LPG 충돌이다.

### "별도 DB"는 사실상 별도 인스턴스다

Neo4j Community 에디션은 시스템 DB 외에 사용자 DB를 하나만 지원하고, 다중 DB는 Enterprise 기능이다 ([Neo4j migration guide](https://neo4j.com/docs/migration-guide/current/migration/drivers/multiple-db/)). 포럼의 우회책은 별도 Community 인스턴스를 포트를 달리해 띄우는 것이다 ([Neo4j Community forum](https://community.neo4j.com/t/managing-multiple-databases-in-neo4j-community-version/48581)). OPMS 자신의 결정 기록도 "Community(DB 1개, 고유 제약만). 평가는 별도 컨테이너. 대안: Enterprise면 DB 분리로 격리 단순화"라고 같은 제약을 적었다(`OPMS\docs\DECISIONS.md:116`). 5.26 Community의 최신 에디션 비교표는 직접 열람하지 못했으나 세 출처가 일치한다. 한 노트(q5)는 이 제약을 "배경 지식이라 미확인"으로 적었는데, 다른 노트(q1)가 위 근거를 제시했으므로 **확인된 것으로 정리**한다.

그러므로 "별도 DB(A)"는 현재 compose에 `neo4j`(7474/7687)와 `neo4j-eval`(7475/7688) 두 개뿐인 곳(`OPMS\docker-compose.yml:4-9, 35-55`)에 세 번째 컨테이너를 얹는 일이다. OPMS 설정에는 데이터베이스 이름 필드가 없고(`OPMS\src\registry\config.py:410, 450-455`) OPMS 코드는 새 인스턴스를 알 필요가 없다(LPG는 `LOAD CSV`로 자체 로드). `neo4j-eval`에 LPG를 올리면 안 된다. `eval prepare`가 해당 인스턴스를 통째로 비우기 때문이다(`OPMS\src\registry\eval_db.py:37,125`). OPMS compose를 고치면 서비스 하나만 띄워도 파일 전체의 변수를 해석하므로 비밀번호 변수가 하나 더 `.env`에 필요해지고 모든 개발자가 영향을 받는다(`docker-compose.yml:3`). 그래서 LPG를 auto-ontology 쪽 compose에 두는 편이 승인 대상이 적다(추론, 그리고 사실상 LPG의 현재 전제이기도 하다. `LPG\README.md:61`).

### 추천 A에서 빠진 숨은 비용

별도 인스턴스끼리는 Cypher 간선을 이을 수 없다. LPG가 설계한 연결(`SAME_AS`, `REGISTERED_AS`)은 모두 같은 DB 전제이고(`LPG\integration\opms-ontopdm-mapping.md:67-72, 86-98`), 별도 DB로 가면 키 매핑(CSV·앱 조인)으로 바꿔야 한다. "이 공정 경로의 부품이 OPMS에서 어떤 클래스·중복 후보인가"를 한 번에 날릴 수 없게 된다. 또 Onto_PDM은 이미 OPMS와 같은 Neo4j를 전제하므로(`PDM\docs\neo4j-lpg-design.md:5`) PDM↔LPG 연결이 인스턴스 경계에 걸린다. 다만 지금은 연결할 키 자체가 비어 있다. `Item.part_no`는 비었고 139개 부품 중 132개가 `PART_NO = [PLM]` 자리표시자다(`LPG\integration\opms-ontopdm-mapping.md:45, 97`). 그래서 "지금은 충돌 회피, 연결 시점에 B"라는 단계적 제안은 합리적이다. 나중에 라벨을 바꿔 같은 DB로 옮기는 비용은 LPG 로드 스크립트(MERGE 멱등)와 연결 Cypher를 다시 돌리는 정도라 작다(추론). 단 그때 `ProductModel` 통합 결정이 먼저 필요하다.

## 결정 2·4: 이름과 층은 이미 길이 있고, 공정 용어는 넣기 전에 걸림돌이 넷 있다

### 결정 2는 "이미 만들어진 쪽" 전제부터 바로잡는다

현재 `ontology/`(버전 0.14.0, `OPMS\ontology\ontology.yaml:1`)는 볼트·너트·와셔 17개 클래스뿐이고, `Joint|Assembly|Module|Process|Robot`를 검색하면 결과가 없다. `JointAssembly`가 "이미 만들어졌다"는 말은 LPG 데이터(`rels_INSTANCE_OF.csv`에 15건, `ToolIOAssembly` 3건, `RobotBodyAssembly` 3건, 분류 목록 `LPG\sources\item_class.csv:25`, CAD 이름 규칙 `LPG\sources\class_rule.csv:4`) 수준에서만 맞다. 또 "모듈"은 LPG의 층 이름이 아니라 **OPMS 쪽 초안**(`OPMS\docs\changes\CR-NEXT-robot-structure-ontology.md:117-138`)이 `JointModule`·`ToolIOModule`로 쓴 이름이며, 같은 초안이 `ASM`·`ASSY`를 "조립품"이고 층 이름 "모듈"과 같은 층이라고 이미 구분했다(같은 문서 247-249행). Onto_PDM에는 `JointAssembly|JointModule` 약속이 전혀 없다. 따라서 이름 변경 비용은 OPMS 쪽이 초안 문서 수정(0원), LPG 쪽이 `item_class.csv`·`class_rule.csv`와 생성 데이터 재생성이며, `ontology/` 변경 비용은 어느 쪽도 0이다. 기준은 비용이 아니라 용어 정합이고, CAD·PDM 용어(`_ASSY`, `item_type=assembly`)와 맞는 `…Assembly`가 낫다.

층 표시 수단은 새 설계가 아니다. `rules.yaml`의 `class_trait` 규칙이 개념 체계를 분류 전체의 사실로 선언하고 하위 분류가 상속하며 가장 가까운 선언이 이긴다(`OPMS\src\registry\ontology\rules\class_trait.py:1-9, 48-60`). 이미 `HandTightBolt`가 `Bolt`의 `ToolRequired`를 덮어쓰는 같은 패턴이 운영 중이다(`OPMS\ontology\rules.yaml:36-95`). 노트 하나는 "덮어쓰기가 컴파일되는지 검증하지 않았다"고 적었으나, 다른 노트가 **임시 복사본에서 실제 컴파일러를 돌려 확인**했다. `Assembly`·`JointAssembly`·`ToolIOAssembly`·`RobotArm`(부모 `Assembly`)에 `assembly_level`·`process_stage` 체계와 `class_trait` 4개를 더하고 `RobotArm`이 `Unit`·`FinalAssembly`로 덮어쓰면 컴파일 성공, 클래스 21개, 경고 0이고 `traits_of`가 기대대로 값을 돌려줬다(실험 A). 같은 부모 아래 리프의 구분 속성 집합이 서로 달라 W4도 안 난다. 원칙 1 위반 가능성은 **소비자 코드**에서만 생긴다. 층을 `traits_of(...)['assembly_level']`로 읽으면 안전하고 `class_code == "RobotArm"`으로 분기하면 위반이다. 지금 `traits_of`를 쓰는 곳은 `substitutes.py:203` 하나뿐이다.

고쳐야 할 점은 네 가지다. 첫째, 추천은 `RobotArm`과 `RobotController`의 위치를 말하지 않는다. 초안은 `Equipment` 아래 `Unit`인데 LPG는 `Assembly` 아래이고(`CR-NEXT-onto-pdm-merge-prep.md:54, 103`), `RobotArm`↔`RobotBodyAssembly`가 같은 물건인지도 **미확인**이다. `RobotArm`은 `modelName`·`payload` 같은 제품 사양 속성을 가진 품목 분류이고(`CR-NEXT-robot-parts-ontology.md:42`) `RobotBodyAssembly`는 CAD 최상위 조립품 이름 규칙이다. 둘째, 결정 2는 사실상 초안 두 군데를 뒤집는다. `JointModule`→`JointAssembly`와 `RobotArm`의 부모 `Equipment`→`Assembly`이며, 뒤집으면 `Equipment`(`TeachPendant` 등만 남는 상위)의 역할을 다시 정해야 한다. 셋째, `Assembly`에 층 기본값을 `Module`로 두면 하위 분류가 덮어쓰기를 잊을 때 조용히 `Module`이 된다. 규칙이 경고 등급이라 컴파일은 통과한다(덮어쓰기 누락 변형은 돌리지 않았으므로 추론). `class_trait`에는 값이 정확히 하나여야 한다는 검사도 없다(`class_trait.py:48-60`). 하위마다 선언하거나 리뷰 규약이 필요하다. 넷째, 모든 `_ASSY`가 같은 층은 아니다. `ArmAssembly`는 "사용 안 함"이고(`class_map.csv:26`) 층 모듈은 본체 바로 아래 `*_ASSY`로 한정된다(`CR-NEXT-robot-structure-ontology.md:51`). 또 클래스 `Assembly`와 PDM `item_type='assembly'`가 철자만 같고 축이 다른 별개라 혼동 위험이 있다(`CR-NEXT-onto-pdm-merge-prep.md:67-76`). 층 이름 자체("모듈"을 자사 용어로 바꿀지)도 미확정이다(구조 문서 8.7 질문 1). 이름은 적용 전에 끝내야 한다. 적용 뒤 코드를 바꾸면 diff가 삭제+추가(major)로 읽힌다는 것이 CR 서술이다(`diff.py`를 직접 따라가 확인하지는 않았다).

### 결정 4는 방향이 맞고 제약이 네 가지다

`concepts.csv`는 21행에 `scheme,code,pref_label,broader,selectable,is_none` 열을 가지며(`OPMS\ontology\vocab\concepts.csv:1-21`), 한글 라벨은 `pref_label`, 영문은 `terms.csv`에 둔다(`terms.csv:1-20`). 별도 어휘 파일은 `OntologySource`·`compile.py`·`loader.py`·`diff.py`·스냅샷 해시·제안 적용 전부에 코드 변경이 필요하므로 지금은 더 나쁜 선택이다(추론). 그러나 임시 복사본 실험에서 걸림돌 네 가지가 확인됐다.

첫째, 개념 코드에 밑줄이 안 된다. `DIE_CASTING`은 L2 오류, `DieCasting`은 통과한다(`OPMS\src\registry\ontology\naming.py:22`). `process_map.csv`가 이미 `DieCasting`으로 바꾼 것이 맞다. 둘째, **개념의 상위(`broader`)가 다른 체계를 가리킬 수 없다**(`compile.py:252-253`). `process_map.csv`가 `FORMING`을 `process_stage`, 하위 `DIE_CASTING`을 `process_method`로 쪼갠 구성에서는 LPG의 `SUBPROCESS_OF` 계층이 표현되지 않는다. 한 체계 안의 `broader`는 가능하다. 셋째, 개념 코드는 체계와 무관하게 전체에서 유일하다(`compile.py:239-246`, 실험 E: `assembly_level`의 `Module`과 같은 코드를 다른 체계에 넣으면 오류). 넷째, 쓰는 속성이나 `class_trait` 규칙이 없는 개념 체계는 W1 경고이고(`lint.py:166-168`), `tests/unit/test_compile.py:35`가 원본의 `compiled.warnings == []`를 단언하므로 **그대로 적용하면 현재 테스트가 깨진다**(실험 C). 버전 `0.14.0` 하드코딩(`test_compile.py:33`)과 픽스처 해시 일치(`:38-40`)도 함께 바뀐다. 테스트 기대값 변경은 CLAUDE.md상 "근거와 함께 보고"가 필요하다.

데이터 면에서도 손실이 있다. LPG `process_type.csv`는 `label_ko`·`label_en`·`definition_ko`를 갖지만(`LPG\data\lpg\nodes_ProcessType.csv:1`) `concepts.csv`에는 정의 칸이 없어 정의가 소실되고, 영문은 `terms.csv` 행으로 옮겨야 한다. 이 개념을 쓰는 소비자 코드가 없어서 공정 개념은 읽기 전용 어휘로만 존재하며, 순서(`process_flow`)·조건·조회 스킬은 미구현이다(`CR-NEXT-robot-structure-ontology.md:313-320`).

추천에 빠진 것이 둘 더 있다. 하나는 **세 번째 공정 어휘**다. PDM에는 이미 `Operation` 분류 트리(`Joining → Fastening / Welding / PressFit`, `PDM\docs\assembly-rules-spec.md:36-63`)가 있다. 그런데 `label_collisions.csv:7`은 "OPMS에도 PDM에도 공정 어휘가 없다"고 적어 사실과 다르며, `Fastening`은 `process_map.csv:20`의 `BoltFastening`과 이름도 다르다. LPG는 제조 공정(성형·가공·조립), PDM은 조립 작업 종류(결합류)로 축이 다르므로 "정답지 한 곳"은 단계·방법·결합 체계를 나눠야 성립한다. 다른 하나는 **"확정된 용어만" 기준의 확정 근거 부재**다. LPG `ProcessStep` 128개 중 문서 확인은 1건이고 추정 41·후보 50이다(`CR-NEXT-onto-pdm-merge-prep.md:29`). 초안의 7단계도 "사용자가 확정해야 한다"고 적었다(`CR-NEXT-robot-structure-ontology.md:39, 233`). 또 `process_map.csv`는 같은 `FORMING`에 열 `opms_draft_concept`는 `Fabrication`, `opms_code_candidate`는 `Forming`으로 모순되고(`:3`), `PURCHASE`와 `PROCUREMENT`가 `Procurement` 하나로 합쳐져 구분이 사라지며(`:11-12`), 초안은 방법 수준을 일부러 넣지 않았는데 매핑표는 `process_method`를 올린다(초안 `:39`). 마지막으로 이 변경은 PRD 범위 확장이므로 승인 전에는 `ontology/`에 넣을 수 없다. PRD 2절은 제조 공정 지식을 범위 밖으로 둔다(`CR-NEXT-robot-structure-ontology.md:255`, `OPMS\docs\PRD.md:204`).

## 결정 3: 질문은 맞지만 장벽이 W4가 아니라 L1이고, 코드 없는 길이 있다

원 제안은 하우징·커버 같은 구조 부품이 "W4를 통과하지 못해 보류"라고 했다. 노트들을 맞춰 보면 **W4는 경고이고 오류는 L1이다.** W4는 같은 부모의 리프 둘 이상이 구분 속성 집합이 같을 때(빈 집합 포함) 나는 경고이며 컴파일을 막지 않는다(`OPMS\src\registry\ontology\lint.py:143-154`, 오류 L1~L6와 경고 W1~W5의 구분은 `lint.py:32-33`). 오류가 되는 경우는 온톨로지 제안 검사(엄격 모드)에서 새로 만든 리프가 L5로 올라올 때뿐이다(`OPMS\docs\PRD.md:1267, 1272`, `OPMS\tests\unit\test_lint.py:167-171, 199-209`). 한편 `StructuralPart` 아래 리프 9개의 `lint_note`는 전부 "L1 + W4"이고, L1은 계열 루트에 `key_properties`가 없다는 오류다(`class_map.csv`, `lint.py:87-90`). LPG 새 분류 27개를 복사본에 덧붙이면 컴파일이 실패하고 새 리프 23개가 전부 L1이라는 것을 작성자가 실행으로 확인했다고 적었다(`CR-NEXT-onto-pdm-merge-prep.md:50`). L6도 걸린다. 계열 루트에는 blocking 속성 1개 이상과 핵심 속성 2개 이상이 필요하다(`lint.py:126-140`). 즉 구조 부품은 "무엇이 다른가"보다 먼저 **"중복 판정 키(핵심 속성)를 무엇으로 할지"**가 정해져야 컴파일된다. W4 단독이라면 관리자가 직접 PR로 넣을 때는 경고로 통과 가능하지만, 팀이 경고 0을 정책으로 삼는지는 미확인이다(강제하는 테스트는 찾지 못했다).

따라서 설계 담당자에게 묻는 질문 A는 범위를 넓혀야 한다. 구분 속성만 묻지 말고 세 가지를 함께 묻는다. 계열별 중복 판정 핵심 속성(blocking 1개+핵심 2개), 그 값이 사양서에 실제로 적히는가, 하우징·커버를 다른 클래스로 갈라야 할 업무 이유다. 두 번째는 중요한 이력이 있다. 날개 폭을 구분 속성으로 두자 문서에 근거가 없을 때마다 map_class 신뢰도가 상한 0.6으로 깎여 묶음 방식으로 바꾼 선례(D34)가 있다(`OPMS\docs\DECISIONS.md:57`, `OPMS\src\registry\nodes\map_class.py:41-48, 70-80`). 구조 부품 사양서(PDM `PART_NAME`/`SPEC`/`SIZE`)는 `SPEC`이 대부분 `-`라서(`CR-NEXT-robot-structure-ontology.md:261-267`) 이 위험이 크다. 실제 값 분포는 미확인이다.

B안("부품 역할 값")도 둘로 쪼개서 봐야 한다. 원 제안은 B를 "새 기능, 코드 변경과 승인 필요"로 설명했는데, 이것은 클래스를 별도 리프로 두면서 값으로 W4를 통과시키는 방식, 즉 head-type CR의 클래스 고정 값(`fixed`)을 가정한 것으로 보인다. `fixed`는 현재 코드에 없고, 계약 버전 5→6, Neo4j 모델, 프롬프트 판 올림, gold 기대값, 이전 명령 등 U1~U10 단위의 큰 미승인 CR이다(`OPMS\docs\changes\CR-NEXT-head-type-ontology.md:10-31, 332-357, 415`). 반면 역할을 **한 클래스의 개념형 블로킹 속성 + `concepts.csv` 값**으로 두는 방식은 코드 변경이 필요 없다. `Cable.cableFunction` 초안이 같은 방식이고 컴파일 성공·lint 오류 0·경고 0으로 작성자가 확인했다(`CR-NEXT-robot-parts-ontology.md:81-89, 216-223`). 한 클래스면 W4는 애초에 나지 않는다. 또 이미 쓰는 두 번째 길이 있다. 중간 클래스 아래에 리프를 혼자 두는 방식이다(`HandTightBolt`, `LockWasher→SpringWasher`, 초안의 `Cover→BoltCover`, 선례 `ontology/classes.yaml:23-30, 49-56, 72-79`, `DECISIONS.md:55, 57`). 둘 다 `ontology/` 변경 승인만 필요하다(방식 (i)을 구조 부품으로 실제 컴파일해 보지는 않았고 `Cable`에서 유추한 것이다). 그래서 순서는 A(넓힌 질문) → 코드 없는 중간안 → `fixed` CR 순이 안전하다.

중복 판정 관점에서도 역할 값은 위험하지 않다. dedupe는 지금도 클래스를 점수에 넣지 않고 `family_root` 아래 전체 후보를 핵심 속성 가중 일치율로 비교하며, 형제 클래스 후보는 `class_capped`로 최대 suspected로 제한된다(`OPMS\src\registry\similarity.py:8-9, 71-114`, D32). 하우징 문서와 같은 값의 커버 품번이 확정 중복으로 오판되는 일은 현재도 없다(추론). 역할을 클래스와 동시에 두면 같은 사실을 두 곳에 쓰다 어긋날 수 있으니 한쪽만 두어야 한다. 되돌리기도 비대칭이다. 클래스는 한 번 반영하면 코드 이력 규칙 때문에 지우기 어렵고(PRD 코드 이력 항목, `diff.py`는 직접 확인하지 않음), 개념 값은 추가만이라 안전하다. 확신이 없을 때는 "클래스는 적게, 값은 많이"가 유리하다.

보류가 다른 병합을 막는 정도는 제한적이다. "초안 있음" 7개(`ElectricalPart`·`Connector`·`Assembly`·`JointModule`·`ToolIOModule`·`RobotArm`·`RobotController`)는 복사본에서 컴파일 성공, 경고 0, 삭제 0(minor)으로 작성자가 확인했다(`CR-NEXT-onto-pdm-merge-prep.md:46, 88`). 그러나 구조 부품 보류는 `JointModule` 구성 규칙의 `Housing`·`HousingCover`·`RotationRing` 참조를 비게 하고(`CR-NEXT-robot-structure-ontology.md:76-86`), PDM `item_type=part` 도출용 단품층 분류가 없게 한다(`CR-NEXT-onto-pdm-merge-prep.md:76`). 커버 계열은 위치 충돌이 따로 있다. LPG는 `HousingCover`·`ArmCover`·`PanelCover`를 `StructuralPart` 아래에, 초안은 `Cover` 아래에 두는데, `Cover` 아래에 추가하면 이미 혼자 있는 `BoltCover`와 형제가 되어 W4가 생긴다(`CR-NEXT-robot-parts-ontology.md:44`, `CR-NEXT-onto-pdm-merge-prep.md:54`). 이 위치 충돌은 결정 2·3 어느 쪽에도 안 들어 있다. 보류 목록에는 사유로 L1(핵심 속성 미정)을 함께 적지 않으면 A의 답이 와도 컴파일이 안 되는 상태가 남는다.

## 결정 5: 소유 분리는 맞지만 연결 대상이 아직 커밋되지 않았다

### 세 곳은 실재하나 둘이 작업 사본이다

세 곳은 실제로 따로 있고 각각 다른 git 저장소다. 그러나 정본으로 가리킬 두 곳이 아직 버전 관리 밖이다. OPMS `PDM` 브랜치는 `origin/main`(3b63617)에서 만들어졌고 main 대비 커밋이 0개이며 문서와 csv가 미추적이다(`git log origin/main..PDM` 0건). Onto_PDM `연동`은 브랜치 `Isaac0424/연동`이고 원격에 없으며(원격은 `origin/main`뿐), 수정 파일 30여 개와 미추적 파일이 쌓여 있다. 품번을 OPMS 형식·OPMS 발급으로 정한 설계 문서도 미추적이다(`PDM\docs\neo4j-lpg-design.md:112`). LPG는 독립 저장소가 아니라 auto-ontology 포크의 `examples/` 미추적 폴더다. `main-aa` 같은 세션 이름은 git 근거가 없다(미확인). 이 상태에서 "연결 지점"을 정하면 대상이 바뀔 수 있으므로 각 소유자가 먼저 커밋해야 한다.

### "PDM 브랜치는 온톨로지 변경까지만"에는 한정어가 필요하다

OPMS CLAUDE.md는 `ontology/` 내용 변경을 멈추고 물어볼 항목으로 두고, 테스트 기대값 변경은 근거 보고를 요구하며, 에이전트는 push와 PR까지만 하고 머지는 사람이 한다. 온톨로지 제안 기능 산출물은 코딩 에이전트가 대신 적용·커밋하지 않는다(해석: LPG 대응 클래스는 사람이 정한 CR이라 직접 대상은 아니지만 원칙 2와 "멈추고 물어볼 것"이 걸린다). 또 `rules.yaml`·`units.csv`는 제안 적용 명령이 쓰지 않아 관리자가 직접 PR로 바꿔야 한다(`OPMS\docs\PRD.md:1278`, `CR-NEXT-robot-structure-ontology.md:210`). `ontology/` 한 번 변경은 5파일+`units.csv`+`test_compile.py:33` 버전 기대값+gold 점검+`registry ontology diff`가 한 묶음이다(`tests/gold/conftest.py:44,124`는 실제 `ontology/`를 읽는다). 그러므로 규칙은 이렇게 쓰는 편이 정확하다. 에이전트는 초안 문서·검증용 복사본·diff 결과까지 맡고, `ontology/` 적용·커밋·PR은 사용자 승인 뒤 관리자가 한다. 현재 문서가 "복사본 검증 완료"에서 멈춘 것이 정확히 그 선이다. PDM이 사람이 지정한 브랜치인지는 확인하지 못했다. 사용자가 병합 대상을 말하기 전에는 `PDM`→main 병합을 하지 않는다는 메모리 규칙도 적용된다.

### 매핑 CSV는 클래스 수준뿐이고 결함 2건이 있다

CSV 3종은 `OPMS\docs\changes\onto-pdm-merge\`에 있고(`class_map.csv` 30행, `label_collisions.csv` 10행, `process_map.csv`, 모두 미추적) 품번·협력사 품번·review_id 열이 없어 CLAUDE.md의 키 원칙과 충돌은 없지만, 반대로 **연결해야 할 키(LPG `item_key`, PDM `pdm_item_id`, OPMS `part_no`)를 담는 표가 없다.** 결정 1이 별도 DB로 가면 `LPG Item → PdmItem → OF_PART → :Part` 그래프 경로(`CR-NEXT-onto-pdm-merge-prep.md:91`)는 쓸 수 없어 CSV가 필수가 되는데, 현재 CSV로는 분류만 연결된다. 최소한 품목 대응표(예: `lpg_item_key, item_type, pdm_item_id, part_no(발급 후), class_code`)와 재료 대응표가 필요하다(추론). 정본은 `PdmItem`·`OF_PART`를 가진 PDM 쪽이 맞고, `part_no`·`class_code`는 OPMS에서 읽은 값을 복사만 하며 원래 표기를 유지하고 비교용 키는 `normalize_part_no` 결과를 별도 열로 두어야 한다. 현재 CAD의 실제 번호 3건(`FC28-…` 등)이 자사 품번인지 협력사 품번인지는 미확인이며, 협력사 품번이면 `confirm_doc_supplier_part_no` 전에는 저장할 수 없다(CLAUDE.md 원칙 16).

CSV 형식 결함도 둘 있다. `label_collisions.csv`의 `INSTANCE_OF / SUBCLASS_OF` 행(데이터 9번째)은 따옴표 없는 쉼표 때문에 6열로 읽히고, `class_map.csv`의 `RubberBand` 행 마지막 칸에 짝 없는 닫는 따옴표가 남아 있다. 정본으로 쓰기 전에 고쳐야 한다(이번 조사는 읽기 전용이라 고치지 않았다).

### 소유자가 없는 조정 사항

소유 표는 라벨 단위로 깔끔하지만(`CR-NEXT-onto-pdm-merge-prep.md` 2장) 라벨이 아닌 조정 사항이 소유자 없이 남는다. 먼저 Onto_PDM이 OPMS에 부탁한 선택 사항(`PDM\docs\neo4j-lpg-design.md:117-121`)이다. 첫째 `record_origin`에 `pdm` 추가는 `origin.py:13`과 `contracts.py:40`의 계약 변경이라 CLAUDE.md상 멈추고 물어볼 항목이고 "온톨로지 변경까지만"의 범위 밖이다. 둘째 `SupplierPart` 합치기와 `REFERS_TO.source` 어휘, 셋째 조립품 분류도 같다. 다음으로 "PDM이 새 품번을 승인하면 백엔드가 OPMS 등록 경로로 `:Part`를 만든다"는 Onto_PDM 결정(`neo4j-lpg-design.md:114`)이 있다. OPMS 등록 경로는 검토 건(review_id ULID)과 `:DedupeLock`·예약 품번을 전제로 하고 MERGE가 다른 검토 건에 매치되면 롤백하므로(CLAUDE.md 원칙 8·13·15), 외부에서 `:Part`를 만들면 불변식을 깰 수 있다. 어느 진입점을 쓸지 정해지지 않았다. LPG 쪽 `integration/opms-ontopdm-mapping.md`가 아직 "품번 주인 OntoPDM, `P`+7자리"라고 쓰는 낡은 서술(`LPG\...\opms-ontopdm-mapping.md:6, 21`)은 LPG 소유라 OPMS에서 고치지 않는다.

## 노트 사이 어긋남은 이렇게 정리했다

네 노트가 서로 다르게 쓴 곳을 다음 기준으로 하나로 맞췄다. 같은 사실에 대해 코드·실행 확인이 있는 노트를 앞에 두고, 근거 없이 쓴 노트는 "미확인"으로 내렸다.

| 쟁점 | 노트들의 서술 | 이 보고서의 정리 |
|---|---|---|
| "별도 DB" | q1은 Community 1 DB 제약과 외부 근거 2건 제시, q5는 "배경 지식이라 미확인", 준비 문서는 "DB"와 "Neo4j"를 혼용 | **사실상 별도 인스턴스(컨테이너)**. 세 출처(`DECISIONS.md:116` 포함) 일치. 5.26 비교표는 직접 확인하지 못함 |
| W4 vs L1 | q2는 "W4(제안 검사는 L5)", q5는 "W4에 걸려 보류", q3는 W4=경고·L1=오류 | **W4는 경고, L5는 제안 검사에서 새 리프만, 컴파일 실패는 L1(과 L6)**. 보류 사유에 L1을 함께 적는다 |
| LPG Term 삭제 | CR·q2·q5는 "지울 수 있다", q1은 코드로 읽으면 가능성 낮음 | **삭제는 코드상 낮은 가능성(추론, 실행 미확인)**. 문제는 혼재. `$keys` 공집합 가드 없음이 단서 |
| `ProductModel` | q1은 "Onto_PDM이 이미 같은 Neo4j에 제약을 만듦", PDM 문서는 모사 수준이라 명시 | **설계·모사 수준**. OPMS sync가 아니라 PDM-LPG 충돌 |
| RobotArm 덮어쓰기 컴파일 | q5는 미검증, q2는 임시 복사본에서 컴파일·경고 0 확인 | **확인됨(실험 A)**. 덮어쓰기 누락 변형은 미실행 |
| 공정 용어 개수 | q2는 `process_map.csv` 19줄(머리글 포함), q5는 19행 | **불일치 미해결**. 머리글 포함 여부로 보이나 줄 수를 다시 세지 않았다 |

LPG `ProcessType` 개수도 q1·q5는 줄 수(`wc -l` 16)와 "17개"를 섞어 썼다. 머리글 포함 여부로 보이나 확정하지 못했다.

## 결정들은 서로 모순되지 않지만 실행 순서가 있다

직접 모순은 없다. 결정 4와 결정 5는 "지금은 문서만, `ontology/`는 안 바뀐다"와 "나중에 옮길 때 원본은 여기"라는 시점 차이이며(`OPMS\ontology\`는 `git diff --stat HEAD -- ontology`가 빈 출력), 약속과 반영 시점을 분리해 적으면 된다. 이 중 결정 1과 5는 서로 의존한다. 별도 DB를 고르면 연결 수단이 "CSV와 문서"로 필수가 되고, 같은 DB를 고르면 라벨 개명이 LPG 소유자의 작업이 된다. 별도 DB가 남의 저장소를 안 고쳐도 되어 소유 분리와 더 잘 맞는다. 결정 3은 외부 사람 응답에 막히므로 다른 결정의 선행 조건으로 두면 안 된다.

실행 순서는 이렇게 맞춘다. 먼저 소유 합의를 문서로 적고 각 저장소를 커밋한다(Onto_PDM `연동`의 설계 문서, LPG `examples/`, OPMS 미추적 문서). 둘째 결정 1을 확정한다(별도 인스턴스 위치와 포트, 비밀번호 변수 위치). 셋째 CSV를 정비한다(결함 2건 수정, 품목·재료 대응표 신설 여부, 표 위에 정본 한 줄). 넷째 결정 2를 문서에 반영한다. 이름 통일을 구조·부품 초안과 `class_map.csv`에 고치고 `RobotArm`·`RobotController`·`Cover` 위치도 같이 정한다. 다섯째 결정 3의 답을 기다리는 동안 보류 17개는 `ontology/`에 넣지 않고 "초안 있음" 7개를 먼저 진행한다. 여섯째 사용자가 PRD 범위 확장을 승인하면(구조 문서 8.7 질문 6, PRD·DECISIONS 반영이 먼저) 구조 S1을 적용한다. 이때만 결정 4의 공정 어휘가 `concepts.csv`로 실제로 들어가고 `test_compile.py` 기대값을 근거와 함께 갱신해 관리자 PR로 간다. 일곱째 규칙 유형 `composed_of`·`process_flow` 코드(S2·S3)는 별도 승인이다. 마지막으로 OPMS 코드·계약 변경이 필요한 Onto_PDM 요청(`record_origin='pdm'` 등)은 별도 CR로 올린다. 이름은 적용 전에 끝내야 하므로 네 번째가 여섯 번째보다 먼저여야 한다는 점이 이 순서의 핵심이다.

## 사용자가 답해야 할 질문

| # | 질문 | 관련 결정 | 이 질문이 막는 것 |
|---|---|---|---|
| 1 | 별도 인스턴스를 OPMS compose에 둘지, auto-ontology compose에 둘지. 운영 Neo4j에 외부 도메인 데이터를 넣는 일의 승인자는 누구인가? | 1 | compose·`.env` 변경 범위(CLAUDE.md는 타 도메인 라벨 추가가 "그래프 모델 변경"에 드는지 명시하지 않음) |
| 2 | 별도 DB로 가면 LPG→OPMS 연결은 누가 어떤 주기로 가져오나(ETL 소유자)? 연결 키 `Item.part_no` 발급은 누가 언제 하나? | 1·5 | 연결 시점, 품목 대응표 |
| 3 | `RobotArm`·`RobotController`는 `Assembly` 아래인가 `Equipment` 아래인가? `RobotArm`과 `RobotBodyAssembly`는 같은 물건인가? `Equipment`는 남기는가? | 2 | 이름 통일의 실제 범위 |
| 4 | 층 이름 "모듈"을 자사 용어로 바꿀지(8.7 질문 1), 층 기본값을 부모에 둘지 하위마다 선언할지 | 2 | `class_trait` 설계 |
| 5 | 구조 부품 계열의 중복 판정 핵심 속성(blocking 1+핵심 2)과 그 값이 사양서에 실제로 적히는지, 하우징·커버를 별개 클래스로 갈라야 할 업무 이유는? 안 되면 코드 없는 중간안(한 클래스+역할 개념 값 또는 혼자 두기)부터 시도해도 되는가? | 3 | 보류 17개 해소, B안 선택 |
| 6 | 커버 계열(`HousingCover` 등)은 `StructuralPart` 아래인가 `Cover` 아래인가? 용접/볼트 체결 커버 분할을 나눌 속성은? | 2·3 | `BoltCover`와의 W4 |
| 7 | 공정 용어를 한 체계로 둘지 단계·방법·결합 체계로 나눌지, PDM `Operation`까지 `concepts.csv`에 넣을지? 어휘 17개 중 확정 근거가 있는 것은? | 4 | `process_map.csv` 정합, 계층 `SUBPROCESS_OF` 보존 |
| 8 | PRD 범위 확장(제조 공정 지식)을 승인하는가? 승인 전에는 결정 4가 문서 약속에 머문다 | 4 | `ontology/` 반영 시점 |
| 9 | `PDM` 브랜치는 사람이 지정한 브랜치인가, 온톨로지 관리자는 누구이며 병합 대상은 어디인가? | 5 | 커밋 단위, 병합 |
| 10 | Onto_PDM이 부탁한 `record_origin='pdm'` 등 OPMS 코드·계약 변경과 PDM의 `:Part` 생성 진입점은 누가 받는가? | 5 | 별도 CR 필요 여부 |
| 11 | 한 번 실행으로 확인이 필요한 항목(임시 컨테이너에서 LPG를 올리고 `ontology sync` 실행)을 승인하는가? | 1 | "Term이 지워지는가"의 확정 |

## 결론

이번 검토로 바뀐 이해는 두 가지다. 첫째, 다섯 결정의 병목이 서로 다른 곳에 있다는 점이다. 결정 1의 병목은 Neo4j 에디션 제약(DB 1개)이 만드는 인스턴스 증가이고, 결정 3은 W4 경고가 아니라 L1·L6 오류가 지배하며, 결정 4는 컴파일러의 체계·코드 규칙과 PRD 범위 승인이고, 결정 5는 정본이 아직 커밋되지 않았다는 점이다. 둘째, 추천안의 "새 기능이 필요하다"는 부분 전제(결정 3의 B, 결정 4의 별도 파일)가 대부분 기존 메커니즘으로 대체된다. 개념형 속성, 혼자 두기, `class_trait`, `concepts.csv`로 코드 변경 없이 갈 수 있는 길이 이미 있고, 코드가 필요한 `fixed` CR은 구조 부품만을 위한 것이 아니라 볼트 머리 모양이라는 선행 사용처가 있는 별도 CR이다.

앞으로의 위험은 기술이 아니라 순서다. `ontology/` 적용은 되돌리기 어려운 반면(코드 이력 규칙) 문서 수정은 공짜이므로, 이름과 위치(RobotArm·Cover·층 이름)의 미결을 모두 문서 단계에서 닫고 적용하는 편이 맞다. 그리고 "확정된 용어만 올린다"는 기준은 지금 확정 주체가 없다. 사용자가 PRD 범위 확장을 승인하고 17개 공정 용어의 확정 책임자를 정해야 결정 4가 약속에서 실행으로 넘어간다.
