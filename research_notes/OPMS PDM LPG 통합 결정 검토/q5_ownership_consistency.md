# 결정 5 검토: 소유·작업 위치와 다섯 결정의 정합성 (OPMS PDM / Onto_PDM / LPG)

조사일 2026-11-11. 읽기 전용(git log·branch·worktree list·status, 파일 읽기, 디렉터리 목록, 파이썬 -I로 CSV 파싱만). 파일 수정·커밋·checkout 없음. 웹 출처는 쓰지 않았고 아래 "출처"는 전부 로컬 파일·git이다. 로컬 근거가 없는 것은 "추측" 또는 "확인 못 함"으로 표시했다.

경로 약어: `OPMS` = D:\ernest_hemingway_OPMS, `ORCA` = C:\Users\eodud.김대영.000\orca\workspaces

---

## 1. git 상태와 세 저장소의 실제 위치

### Takeaway
세 곳은 실제로 따로 있고(세 개의 git 저장소) 각각 다른 원격을 가진다. 다만 "소유 분리" 추천을 받치는 두 쪽(Onto_PDM 연동, auto-ontology LPG)의 산출물이 **커밋되지 않은 작업 사본**이라 문서가 가리키는 "정본"이 아직 버전 관리 밖에 있다. 현재 OPMS의 PDM 브랜치는 main 대비 커밋 0개이고 미추적 파일만 있다.

### Cited Findings
- 현재 브랜치 `PDM`은 `origin/main`(3b63617)에서 만들어졌고(`git reflog PDM`: "branch: Created from origin/main") `git log origin/main..PDM`은 0건이다. 즉 PDM에는 아직 커밋이 없다. — git 출력. 로컬 `main`(04b28d3)은 origin/main(3b63617)보다 뒤처져 있다.
- 미추적 파일: `data/samples/bulk.zip`, `docs/changes/CR-NEXT-onto-pdm-merge-prep.md`, `CR-NEXT-robot-parts-ontology.md`, `CR-NEXT-robot-structure-ontology.md`, `docs/changes/onto-pdm-merge/`(csv 3개). `ontology/` 변경은 없다(`git diff --stat HEAD -- ontology` 빈 출력). 결정 5의 "ontology/는 지금도 바뀌지 않는다"와 맞다.
- `git worktree list`에 OPMS 저장소의 worktree가 20개 가까이 있다(`D:/opms_wt/*` 12개, `.claude/worktrees/agent-*` 5개, Orca `온톨로지제안`, 스크래치 `combined-wt`). 그러나 **PDM 브랜치는 기본 폴더(D:\ernest_hemingway_OPMS)에 체크아웃**되어 있고 PDM용 별도 worktree는 없다. CLAUDE.md "같은 폴더에서 다른 에이전트 세션이 작업 중이면 git worktree로 폴더를 나눈다"(CLAUDE.md '일하는 방식' git 항목)를 이 폴더에는 적용할 필요가 지금은 없어 보이지만(다른 세션이 이 폴더에서 PDM을 쓰는 증거 없음, 추측), 온톨로지 변경을 시작하면 worktree가 필요한지 확인해야 한다.
- **Onto_PDM**은 두 곳에 있다. (a) `D:\Onto_PDM`(브랜치 main, 1b1a9aa 2026-10-25, 작업 트리 깨끗), (b) Orca worktree `ORCA\Onto_PDM\연동`(브랜치 `Isaac0424/연동`, HEAD도 1b1a9aa) 및 `ORCA\Onto_PDM\createonto`(`Isaac0424/ontology-agent-langgraph`). 원격은 `https://github.com/Isaac0424/Onto_PDM.git`이고 원격 브랜치는 `origin/main`뿐이다(`git branch -a`) — `연동` 브랜치는 원격에 없다.
- **`연동` worktree는 수정 파일 30여 개 + 미추적 파일 다수가 커밋 없이 쌓여 있다**(`git status --short`). 준비 문서가 인용한 `docs/neo4j-lpg-design.md`(품번을 OPMS 형식·OPMS 발급으로 결정한 6장 결정 1번, 112줄)는 **미추적 파일**이다. 즉 "Onto_PDM이 11/11에 바꾼 품번 규칙"은 아직 Onto_PDM의 어떤 커밋에도 없다. — `ORCA\Onto_PDM\연동\docs\neo4j-lpg-design.md:112`, git status의 `?? docs/neo4j-lpg-design.md`
- **LPG(auto-ontology)**: `D:\auto-ontology`(main, 2a24f5d3 2026-11-04, NVIDIA 상류 커밋)와 `ORCA\auto-ontology\main`(브랜치 `isaac/experiment`, 같은 커밋). 원격은 `https://github.com/Isaac0424/auto-ontology.git`(Isaac0424의 포크). hcr-2g-lpg 산출물은 `ORCA\auto-ontology\main\examples\`가 **미추적**(`?? examples/`)이다. 세션 이름 `main-aa`는 git 쪽 근거가 없고 준비 문서 7줄의 서술에서만 나온다(확인 못 함).
- `D:\` 최상위에는 `Onto_PDM`, `auto-ontology`, `ontology`, `ontology-product-system`, `neosemantics`, `opms_wt`, `opms_backup` 등이 있다. 이름이 `LPG`나 `main-aa`인 폴더는 없다(`ls /d | grep -i -E "lpg|main-aa"` 빈 결과). LPG는 독립 저장소가 아니라 auto-ontology 안의 `examples/hcr-2g-lpg/` 폴더다.
- `D:\ontology`, `D:\ontology-product-system`, `D:\pre-*`는 열어 보지 않았다(이번 질문 범위 밖, 관련성 확인 못 함).

### Inferences
- "세 저장소/브랜치"는 정확히는 (1) OPMS `PDM` 브랜치, (2) Onto_PDM의 `연동` 브랜치 작업 사본, (3) auto-ontology의 `examples/hcr-2g-lpg/` 미추적 폴더다. (2)(3)은 푸시되지 않았고 분실·덮어쓰기 위험이 있다. "각자 자기 소유만 고친다"를 지키려면 먼저 각 소유자가 커밋해야 연결 지점(문서·CSV)이 서로 참조할 수 있는 고정 대상이 된다.
- PDM 브랜치가 비어 있으므로 "OPMS의 PDM 브랜치는 온톨로지 변경까지만 맡는다"는 아직 계획일 뿐 이미 한 일이 아니다.

### Gaps
- `main-aa`, `onto-pdm-05`, `main-f9`가 지금 살아 있는 세션인지(로컬에서 확인할 방법 없음). 준비 문서는 "작성 세션이 아직 작업 중"이라고 쓴다(준비 문서 98줄).
- Onto_PDM `연동`이 PR·푸시 계획이 있는지.

---

## 2. CLAUDE.md 운영 규칙과 "PDM 브랜치는 온톨로지 변경까지만" 추천

### Takeaway
추천은 CLAUDE.md와 **방향은 맞지만 절차가 빠져 있다.** 에이전트는 `ontology/` 내용을 사용자 승인 없이 바꿀 수 없고, 변경하면 `tests/unit/test_compile.py`·gold가 깨져 기대값 수정 금지 규칙과 부딪히므로 "온톨로지 변경까지만 맡는다"는 말은 "승인된 CR 단위로, 관리자가 적용·병합한다"로 바꿔 적어야 한다.

### Cited Findings
- "멈추고 물어볼 것": "settings.yaml 임계값·가중치 변경, **ontology/ 내용 변경**"은 사용자 승인 대상이다. "온톨로지 제안 기능으로 만든 변경도 코딩 에이전트가 대신 적용·커밋하지 않는다. 적용과 머지는 온톨로지 관리자가 한다." — OPMS CLAUDE.md '멈추고 물어볼 것'. 이 문장은 제안 기능 산출물에 대한 것이고, LPG 대응 클래스는 제안 기능이 아니라 사람이 정한 CR이므로 직접 대상은 아니다(해석). 그래도 원칙 2("YAML·CSV는 … 적용 명령, 테스트 픽스처만 읽는다", "Neo4j의 온톨로지를 직접 수정하지 않는다")와 '멈추고 물어볼 것'이 모두 걸린다.
- 구조 초안 문서는 스스로 이를 인정한다: "`ontology/`·코드·테스트·settings·contracts·web은 바꾸지 않았다. 이 문서만 있다(CLAUDE.md '멈추고 물어볼 것')". — `OPMS\docs\changes\CR-NEXT-robot-structure-ontology.md:3`. 준비 문서도 "적용·커밋은 온톨로지 관리자 몫이다" — `CR-NEXT-onto-pdm-merge-prep.md:88`.
- 규칙 파일 변경 경로: 구조 문서 D8 "구조 규칙은 **관리자가 `rules.yaml`을 직접 PR**로 바꾼다. 적용 명령은 `rules.yaml`을 쓰지 않는다" — `CR-NEXT-robot-structure-ontology.md:210`, PRD 원본에 덧붙이기 절(PRD 1278줄 부근: 대상은 classes·properties·constraints·concepts·terms이고 `units.csv`·`rules.yaml`은 쓰지 않는다). 따라서 LPG 대응에 필요한 `class_trait`·`units.csv`·`rules.yaml` 변경은 어떤 경우에도 제안 apply 경로로 못 한다.
- **테스트와 충돌**: `tests/unit/test_compile.py:33`이 실제 `ontology/`를 컴파일해 `compiled.version == "0.14.0"`을 단언하고, `tests/gold/conftest.py:44,124`는 실제 `ontology/`를 `FileOntologySource`로 읽는다. 0.15/0.16/0.17로 올리면 이 기대값 수정이 필요하다. CLAUDE.md '하지 말 것'은 "data/gold/, ontology/, 테스트의 기대값을 바꿔서 테스트를 통과시키지 않는다. 기대값이 틀렸다고 판단되면 근거와 함께 보고한다"이다. 버전 기대값 갱신은 정당하지만 "보고 후 사용자 승인" 절차를 거쳐야 한다(해석).
- PRD 범위: 구조 초안 8.2는 "PRD 2절은 설계 변경·발주·재고를 범위 밖으로 두고 제조 공정 지식은 다루지 않는다. 즉 **범위 확장**이다 … PRD·DECISIONS 반영은 사용자 승인 뒤에 한다" — `CR-NEXT-robot-structure-ontology.md:255`. CLAUDE.md 서두는 "PRD와 충돌하면 구현을 멈추고 물어본다"이다. 공정 어휘를 `ontology/`에 넣는 결정 4는 이 범위 확장 승인(8.7 질문 6번)에 의존한다.
- git 규칙: "브랜치는 사람이 지정하면 그 브랜치를 쓰고, 그 안에서 여러 Step을 진행할 수 있다(이때 Step마다 커밋을 나눈다)", "에이전트는 push와 PR 생성까지만 한다. 머지는 사람이 한다", push·PR 전 `git fetch`와 `gh pr view` 확인 — OPMS CLAUDE.md '일하는 방식'. PDM이 사람이 지정한 브랜치인지는 확인 못 함(생성 reflog는 origin/main에서 만들었다는 것만). 사람이 지정했다면 그 안에서 Step별 커밋이 규칙이다.
- 기존 메모리(사용자 메모)에는 "병합 대상은 사용자가 말해야(시작 브랜치에 임의 병합 금지)"가 있다 — MEMORY.md의 `no-merge-to-start-branch-without-instruction.md` 항목. PDM이 이 규칙의 대상이 되므로 PDM → main/test 병합은 사용자 지시 전에는 하지 않는다.
- 다른 두 저장소는 OPMS CLAUDE.md의 적용 범위 밖이다. `auto-ontology`에는 자체 `CLAUDE.md`·`AGENTS.md`가 있다(`D:\auto-ontology\CLAUDE.md`, 내용은 읽지 않음). Onto_PDM에는 CLAUDE.md가 없는 것으로 보인다(파일 목록에 없음, `D:\Onto_PDM` 최상위). 즉 OPMS 에이전트가 남의 저장소를 고치면 그 저장소의 규칙도 모르는 채가 되고, 추천의 "남의 저장소는 안 고친다"는 CLAUDE.md의 다른 항목(예: "같은 폴더에서 다른 에이전트 세션이 작업 중이면 worktree로")과도 같은 취지다.

### Inferences
- "PDM 브랜치는 온톨로지 변경까지만"을 규칙으로 쓰려면 한정어가 필요하다: (a) 에이전트는 초안 문서·검증용 복사본·diff 결과까지, (b) `ontology/` 실제 적용·커밋·PR은 사용자가 승인한 뒤(또는 관리자가), (c) 버전 기대값 테스트는 같은 변경에 포함하되 근거를 보고한다. 현재 문서(구조 8.6의 S1)가 "복사본 검증 완료"로 멈춘 것이 정확히 이 선이다.
- 온톨로지 변경 하나를 PDM 브랜치에서 하려면 최소한 `ontology/` 5파일 + `units.csv` + `tests/unit/test_compile.py`·gold 점검 + `registry ontology diff`가 한 묶음이다(구조 문서 3.5·8.6 근거). "온톨로지 변경만"이라고 해도 테스트·버전 파일은 따라온다.

### Gaps
- 사용자가 PDM 브랜치를 직접 지정했는지, 온톨로지 관리자가 누구인지(문서에는 역할만 있고 사람 이름 없음).
- 실제로 이 변경을 돌려 보지 않았다(읽기 전용). 컴파일·lint 결과는 구조 문서의 "복사본 검증" 서술을 그대로 인용한 것이다.

---

## 3. 매핑 CSV 3종: 이미 있는 연결 지점은 충분한가

### Takeaway
CSV 3개는 이미 있고 소유는 사실상 OPMS(PDM 브랜치, 미추적)다. 그러나 **분류·공정·라벨 충돌 대응표일 뿐 품목·품번 수준의 연결 지점은 없다.** 그리고 형식 결함이 둘 있다(label_collisions.csv 9번째 행 열 수 어긋남, class_map.csv 한 칸의 짝 없는 따옴표). 키 원칙(normalize_part_no, review_id ULID)과 직접 충돌하는 내용은 없으나 그 원칙을 적용할 열이 아예 없다.

### Cited Findings
- 파일과 규모(파이썬 `csv`로 파싱, UTF-8, BOM 없음, LF): `OPMS\docs\changes\onto-pdm-merge\class_map.csv` 열 8개·데이터 30행, `label_collisions.csv` 열 5개·10행, `process_map.csv` 열 7개·19행. 모두 미추적이며 다른 저장소에는 복사본이 없다(Onto_PDM `연동`·LPG 폴더의 파일 목록에 같은 csv 없음, 이름 기준 확인).
- class_map 컬럼: `lpg_class, lpg_parent, lpg_label_ko, opms_status, opms_target, opms_draft, lint_note, decision_needed`. 상태 분포(문서 3절 표와 대조): 있음 3(+비리프 1은 `있음(비리프)`), 초안 있음 계열 7, 보류 17, 사용 안 함·대응 없음 3 — 준비 문서 3절의 개수와 일치하는 것으로 보인다(상태 문자열이 한글이라 콘솔 인코딩 문제로 개수까지만 확인, 정확한 분포 문자열 대조는 안 함).
- **형식 결함 1**: `label_collisions.csv`의 INSTANCE_OF / SUBCLASS_OF 행(데이터 9번째 행)은 따옴표 없이 쉼표가 들어 있어 파서가 6열로 읽는다(열 5개여야 함; 확인한 결과 `bad width [(9, 6)]`). `collides_with` 칸의 `OPMS (:Part)-[:INSTANCE_OF]->(:Class), (:Class)-[:SUBCLASS_OF]->(:Class)`에 쉼표가 있다.
- **형식 결함 2**: `class_map.csv`의 RubberBand 행 마지막 칸이 `정의 근거 확정"`처럼 닫는 따옴표만 남아 있다(파싱은 통과하지만 값에 `"`가 붙는다).
- process_map: 17개 LPG ProcessType 중 `PURCHASE`와 `PROCUREMENT`가 둘 다 OPMS `Procurement`로 매핑(다대일, LPG 구분이 사라짐), `ASSEMBLY`는 `opms_code_candidate`가 비어 있고 `MANUFACTURING_PROCESS`(루트)는 개념에서 제외 — `process_map.csv`의 note 칸.
- **공정 단계 체계가 구조 초안과 어긋난다.** 구조 초안 3.3절은 `process_stage`를 `Procurement, Fabrication, Finishing, SubAssembly, FinalAssembly, Inspection, Packaging` 7개로 두고 "세부 공정(절삭·판금·주조)은 일부러 넣지 않았다"(구조 문서 39행)고 한다. 반면 process_map.csv는 `FORMING→Forming`, `MACHINING→Machining`, `SHEET_METAL_WORKING→SheetMetalWorking`을 `process_stage`로, 다이캐스팅·사출 등 방법을 `process_method`로 둔다. 즉 초안의 `Fabrication` 한 단계를 LPG식 세 단계(성형·기계 가공·판금)로 쪼개는 것이어서 두 문서의 단계 목록이 다르다. 구조 문서 8.7 질문 3("제조 단계의 실제 순서와 담당자. 지금 7단계는 임시다")도 미해결이다.
- 키 원칙 점검: `OPMS\CLAUDE.md` 용어·원칙 13은 "표시 번호(review_no, doc_no)를 키·경로·멱등 검사에 쓰지 않는다"이고, PRD 1337줄은 "협력사 품번 비교 키 `normalize_part_no(text)`는 NFKC, 대문자, 공백·하이픈·점·슬래시 제거"이다. 기존 품번은 원래 표기(B-10234), 신규는 `P-`+11자리다(CLAUDE.md 용어). CSV 3종에는 품번·협력사 품번·review_id 열이 하나도 없어 충돌은 없다. 그러나 반대로 **연결해야 할 키(LPG `item_key`, PDM `pdm_item_id`, OPMS `part_no`)를 담는 표가 없다**.
- 품목 키 현황: LPG `Item.part_no`는 비어 있다(준비 문서 21줄), CAD의 PART_NO는 대부분 `[PLM]` 자리표시자이고 실제 번호는 컨트롤러에서 3건(`FC28-…`, `FC29-…`)뿐이다(구조 문서 8.3, 264줄). 이 실제 번호가 협력사 품번인지 자사 품번인지는 미확인이며, 협력사 품번으로 판명되면 `:SupplierPart` + `normalize_part_no` 키 + 문서에서 읽은 값은 `confirm_doc_supplier_part_no` 전에는 저장 금지(CLAUDE.md 원칙 16)가 적용된다. 부품 로봇 초안 D1도 같은 취지(`CR-NEXT-robot-parts-ontology.md:41`).
- Onto_PDM 설계는 `PdmItem -[:OF_PART]-> :Part`로 두 그래프가 **같은 Neo4j**라는 전제다(`neo4j-lpg-design.md:5, 26`). 준비 문서 7장 5단계 "LPG `Item` → `PdmItem` → `OF_PART` → `:Part`"도 같은 전제의 그래프 경로다.

### Inferences
- 결정 1(별도 DB)이 서면 LPG↔PDM↔OPMS의 그래프 간선 경로(5단계)는 못 쓴다. 그러면 "연결 지점은 CSV와 문서"가 되는데 현재 CSV로는 클래스 수준만 연결된다. 최소한 `item_map.csv`(예: `lpg_item_key, item_type, pdm_item_id, part_no(발급 후), class_code`)와 `material_map.csv`가 필요하다(준비 문서 7장 6단계의 재료 대응이 표로 없다). 이 표의 **정본은 PDM 쪽**(Onto_PDM이 `PdmItem`·`OF_PART`를 소유)이고 `part_no`·`class_code`는 OPMS에서 읽은 값을 복사만 해야 한다(원본 표기 유지, 비교용 키는 normalize 결과를 별도 열로).
- 형식 결함 2건은 시험용 도구(예: pandas·엑셀)로 읽을 때 오류 또는 열 밀림이 나므로 정본으로 쓰기 전에 고쳐야 한다. 이번 조사는 읽기 전용이라 고치지 않았다.
- CSV 소유: 현재 위치가 OPMS의 `docs/changes/`이므로 사실상 OPMS(PDM 브랜치)가 소유한다. 다른 두 소유자가 이를 읽기만 하는 구조라면 "연결 지점은 한쪽이 정본, 나머지는 읽기"로 문서에 적어야 한다(지금은 준비 문서 9절에 "공정 어휘의 주인" 질문만 있고 CSV 자체의 주인은 말하지 않는다).

### Gaps
- LPG 쪽의 `data/lpg/nodes_ItemClass.csv`(분류 30개)와 class_map.csv의 일치 여부는 개수(행 수 30)만 보았고 이름별 대조는 하지 않았다(`nodes_Item.csv` 139행, `nodes_ProcessStep.csv` 128행, `nodes_ProcessType.csv` 16행은 `wc -l`로 헤더 포함 줄 수만 확인).

---

## 4. 다섯 결정 사이의 모순·누락

### Takeaway
다섯 결정이 서로를 깨는 곳이 네 군데 있다. (a) 결정 1(별도 DB)과 Onto_PDM 연동 설계(같은 Neo4j 전제)와 결정 5의 "매핑 CSV 연결"은 연결 수단이 바뀌는데 CSV가 아직 그 역할을 못 한다. (b) 결정 4(공정 원본=OPMS concepts.csv)는 `ontology/` 변경이라 "문서만" 원칙(결정 5)과 시점이 다르다. (c) 결정 2(JointAssembly+층 표시)는 이미 쓴 두 초안·class_map의 이름을 전부 바꾸고, RobotArm 위치 문제는 이름만으로는 안 풀린다. (d) 결정 3(설계 담당자에게 질문)은 외부 사람 응답에 막히는 선행 의존이다.

### Cited Findings

**(a) 결정 1 ↔ 결정 5 ↔ Onto_PDM**
- 준비 문서 20줄 표: LPG는 "Neo4j LPG(별도 DB 전제, 로드 파일 CSV)", Onto_PDM은 "OPMS와 **같은 Neo4j**로 승인본 발행". 결정 1(A, 별도 DB)을 택하면 PDM↔OPMS는 같은 Neo4j, LPG만 다른 곳이다. 그러면 LPG와 PDM 사이 연결은 파일·키 매핑뿐이다.
- "별도 DB"의 구체 형태: OPMS `docker-compose.yml`은 `neo4j:5.26.32-community` 이미지를 쓰고(5행), 이미 `neo4j`(7687)와 `neo4j-eval`(7688) 두 **서비스(서버 프로세스)**로 나뉜다(35~55행). `config.py`에는 `database=` 같은 데이터베이스 이름 선택이 없다(`NEO4J_URI`만, `config.py:410,452-455`). Neo4j Community가 사용자 데이터베이스를 하나만 지원한다는 것은 이 로컬 저장소에 근거가 없고 제 배경 지식이다(확인 못 함, 공식 문서 미확인). 이게 맞다면 "별도 DB"는 같은 서버 안의 두 번째 데이터베이스가 아니라 **세 번째 Neo4j 인스턴스(새 포트·새 볼륨)**여야 한다. 문서가 "DB"와 "Neo4j"를 섞어 쓴다(준비 문서 87행 "별도 Neo4j DB 유지").
- LPG 작성자의 입장: "별도 Neo4j DB를 전제했고 OPMS sync의 삭제 동작은 몰랐다. 같은 DB에 올린다면 이름을 바꾸겠다" — 준비 문서 81줄. 별도 DB로 가면 라벨 충돌(`Term`, `ProductModel`)과 관계 이름 충돌(`INSTANCE_OF`·`SUBCLASS_OF`)이 모두 사라지는 이득이 있다(`label_collisions.csv`).
- OPMS 쪽: `registry ontology sync`는 YAML에 없는 온톨로지 노드·관계를 지운다(PRD 10.4, 준비 문서 33줄 인용). 이 때문에 PDM도 소유를 라벨로 나눴다(`neo4j-lpg-design.md:18-24`).

**(b) 결정 4 ↔ 결정 5의 "문서만"**
- 결정 4는 공정 어휘 원본을 `ontology/vocab/concepts.csv`로 두는 것인데, 이는 `ontology/` 내용 변경이므로 CLAUDE.md '멈추고 물어볼 것'과 PRD 범위 확장 승인(구조 문서 8.7 질문 6번)이 필요하다. 준비 문서 7장 4단계("공정 어휘를 `ontology/vocab/concepts.csv`로 옮긴다")가 같은 내용이다. 결정 5가 "지금은 문서만, ontology/는 안 바뀐다"인 것과는 **시점이 다른 것이지 모순은 아니다**: 결정 4는 "나중에 옮길 때 원본은 여기"라는 약속이다.
- 그러나 약속 시점에 맞지 않는 것: process_map의 코드(`DieCasting`, `Forming`…)가 `ontology/vocab/concepts.csv`에 들어가려면 OPMS 개념 코드 규칙(영숫자 CamelCase, `naming.py`)을 따라야 한다(process_map 5행 note). 이는 문서에 적혔다. 한편 현재 `ontology/vocab/concepts.csv`(21줄)에는 `process_stage`·`process_method`·`assembly_level`·`sourcing` 체계가 전혀 없다(`grep` 결과 없음). 즉 결정 4가 "원본은 여기"라고 말하는 곳에 아직 아무것도 없다.
- PRD 쪽: 공정 경로 실행 데이터(`ProcessStep`)는 OPMS가 아니라 PDM이 소유한다고 이미 정해 두었다(준비 문서 60·63줄, `label_collisions.csv`의 ProcessStep 행). 결정 4와 일치한다. 또한 LPG `ProcessStep` 128개 중 "문서 확인 1, 파생 36, 추정 41, 후보 50"(준비 문서 29줄)이라서 OPMS 어휘에는 "확정된 것만" 올린다는 규칙(준비 문서 63줄)과 어휘(ProcessType 17개 — 이것은 단계 상태가 아니라 용어 목록) 사이의 구분이 필요하다. 어휘 17개 중 확정 근거가 있는 것이 몇 개인지는 문서에 없다(확인 못 함).

**(c) 결정 2 ↔ 이미 쓴 문서**
- 이미 쓴 문서는 `JointModule`·`ToolIOModule`·`BaseModule`을 쓴다: `CR-NEXT-robot-structure-ontology.md:122-137`(classes.yaml 초안), `:70-82`(composed_of 예시), class_map `BaseAssembly→BaseModule`. 결정 2(JointAssembly 계열)를 따르면 이 이름들과 구조 문서 3.1·3.4·4.2 예시를 모두 고쳐야 한다. 구조 문서는 어셈블리 = 모듈 층이라고 설명한다(8.1, 247줄: "이 문서의 '모듈'(③층)과 같은 층이다"). 즉 클래스 이름은 Assembly 계열이고 층 표시(`assembly_level=Module`)가 그 층을 나타내는 방식이 구조 문서에 이미 있다(`class_trait`, 186줄 `assembly_level ... values: [Module]`). "이름은 JointAssembly 계열 + 층 표시"는 이 구조와 **잘 맞는다**(이름에서 층을 빼고 trait로 두므로). 다만 `Assembly`라는 클래스 이름에 `Module` 층을 붙이는 것이 한국어 독자에게는 혼란스러울 수 있다(추측).
- 결정 2는 "JointAssembly 계열"만 정한 것으로 읽히는데, 준비 문서 103줄의 질문 2는 세 부분이었다: ① `JointAssembly`↔`JointModule`, ② `ToolIOAssembly`↔`ToolIOModule`, ③ **`RobotArm`의 위치**(Equipment 아래 단위 장비 / Assembly 아래). ③(그리고 `RobotController`, class_map의 "위치 다름" 두 행)은 결정에 포함되었는지 불명확하다. 이름 통일은 `class_trait`의 "가장 가까운 선언이 이긴다"(`ontology/rules.yaml:36` 주석)로 `Assembly` 아래에 두되 `RobotArm`에서 `assembly_level=Unit`으로 덮어쓰는 방법이 가능해 보이지만, 실제 컴파일 검증은 하지 않았다(추측).
- 결정 2의 "층 표시"가 가리키는 것이 `assembly_level` 개념 체계(5단계)라면 구조 문서 8.7 질문 1("층위 이름을 자사 용어로 바꿀지")이 아직 열려 있어 층 이름 자체도 미확정이다.
- `Cover` 위치 충돌(LPG는 `StructuralPart` 아래, 초안은 `Cover` 아래: class_map 'HousingCover' 행)은 결정 2·3 어느 쪽에도 안 들어가 있다. 누락이다.

**(d) 결정 3 ↔ 나머지**
- 보류 17개 중 `StructuralPart` 아래 리프 9개는 구분 속성이 없어 lint W4(제안 검사 L5)에 걸린다. 해법은 두 가지였다: ① 실제로 다른 속성을 찾는다, ② `CR-NEXT-head-type-ontology`의 `fixed`를 먼저 구현(준비 문서 52줄). 결정 3(A)은 ①, 즉 설계 담당자에게 차이 속성을 묻는 쪽이다. 이 답이 오기 전에는 Housing·ArmLink 등 단품층 분류를 `ontology/`에 넣을 수 없고, 따라서 Onto_PDM의 `PdmItem`이 가리킬 클래스가 없어 해당 부품은 `INSTANCE_OF` 없이 둔다(준비 문서 89줄, Onto_PDM 문서 119줄과 같은 처리).
- 구조 문서 8.4의 "용접 커버/볼트 체결 커버" 분할도 같은 질문(8.7 질문 4)이라, 결정 3의 질문 하나로 둘을 묶을 수 있다(해석).
- 결정 3은 사람 응답 의존이라 일정이 불확실하다. 한편 `fixed` CR(head-type)은 코드 변경이 필요한 별도 CR이므로, (A)를 택하면 이 CR이 이번 통합의 선행에서는 빠진다. 단 답이 "구분할 속성이 없다"로 오면 (B)로 되돌아간다.

**(e) 소유 분리 자체(결정 5)의 구멍**
- 소유 표(준비 문서 2장)는 라벨 단위(OPMS: Class/Property/Scheme/Concept/Term/Rule…, Onto_PDM: PdmItem/ItemRevision/ProductModel/PartIdentifier/MaterialProfile, LPG: CadFile/Joint/Port/Pin/…)로 깔끔하다. 그러나 라벨이 아닌 **조정이 필요한 변경**이 소유자 없이 남는다:
  1. Onto_PDM이 OPMS에 부탁한 선택 사항 3건(`neo4j-lpg-design.md:117-121`): `record_origin`에 `pdm` 추가(OPMS `origin.py:13`의 `ORIGINS`는 review·seed·import 셋이고 `contracts.py:40`의 `PartOrigin`과 같음을 테스트가 고정 — 바꾸면 계약 변경이라 CLAUDE.md '멈추고 물어볼 것'에 걸림), `SupplierPart` 합치기와 `REFERS_TO.source` 어휘, 조립품 분류. 첫째·둘째는 OPMS **코드·계약** 변경이라 "PDM 브랜치는 온톨로지 변경까지만"의 범위 밖이다. 이 요청을 누가 받는지 정해지지 않았다.
  2. Onto_PDM 결정 3: "PDM이 새 품번을 승인하면 백엔드가 OPMS 등록 경로로 `:Part`를 만든다"(`neo4j-lpg-design.md:114`). OPMS 등록 경로는 검토 건(review_id ULID = thread_id)과 `:DedupeLock`·예약 품번을 전제로 하고(CLAUDE.md 원칙 8·13·15, `created_by_review` 불일치 시 롤백), PDM이 외부에서 `:Part`를 만들면 이 불변식을 깰 수 있다. 어떤 진입점을 쓰는지 정해지지 않았다("아직 정하지 않은 것" 절, 123줄은 다른 항목만 적음).
  3. 소유가 겹치는 `ProductModel` 라벨은 별도 DB로 가면 사라지지만, `ProductModel`(Onto_PDM `code`)과 LPG `model_code`를 같은 것으로 합치는 문제(label_collisions 2행 proposal "한쪽으로 합친다")는 값 매핑으로 남는다.
- 문서 수준 불일치: LPG 매핑 문서 `integration/opms-ontopdm-mapping.md`는 아직 "품번의 주인은 OntoPDM(`issue_item_no()`, `P`+7자리)"라고 쓰고 있어 6줄 주의문이 이를 낡았다고 적었다(`ORCA\auto-ontology\main\examples\hcr-2g-lpg\integration\opms-ontopdm-mapping.md:6, 21`). 즉 LPG 쪽이 고쳐야 할 문서가 명시되어 있다. 반대로 Onto_PDM의 `docs/integration-ontology-design.md`(수정됨, 미커밋)가 같은 품번 규칙을 따라갔는지는 확인 못 함.

### Inferences
- **실행 순서와 선행 의존(제안)**
  1. 소유 합의 문서화 + 각 저장소 커밋(Onto_PDM `연동`의 미커밋 문서, LPG `examples/`) — 결정 5의 전제.
  2. 결정 1 확정(별도 Neo4j 인스턴스 여부, 포트·볼륨) — 라벨 충돌·관계 이름 충돌이 이 선택으로 사라지거나 남는다.
  3. CSV 정비: 결함 2건 수정, `item_map`·`material_map` 신설 여부 결정, 소유(정본)를 표 위 한 줄로 명시.
  4. 결정 2 반영: 이름 통일을 구조·부품 초안 두 문서와 class_map에 반영(문서 수정만, `ontology/` 불변). RobotArm·Controller 위치와 Cover 위치도 같이 정한다.
  5. 결정 3: 설계 담당자 답 대기(외부). 오기 전까지 보류 17개는 `ontology/`에 넣지 않는다.
  6. 사용자 승인: PRD 범위 확장(구조 문서 8.7 질문 6) + 구조 S1 적용(`ontology/` 변경, 0.15→0.17, `test_compile.py:33` 버전 기대값 갱신, 관리자 PR). 이 시점에서만 결정 4의 공정 어휘가 `concepts.csv`로 실제로 들어간다.
  7. S2·S3(규칙 유형 `composed_of`·`process_flow` 코드)는 별도 승인(구조 문서 5절 표).
  8. OPMS 코드·계약 변경이 필요한 Onto_PDM 요청(`record_origin='pdm'` 등)은 별도 CR로 분리해 사용자에게 올린다.
- 결정 4는 결정 5와 모순이 아니라 "문서 단계에서 원본을 지정하고 반영은 6단계에서 한다"로 정리하면 된다. 다만 결정 문서에 "개념 코드 CamelCase 변환(`DIE_CASTING→DieCasting`)과 단계 체계가 구조 초안 7단계와 다르다"는 사실을 함께 적어 두어야 한다. 안 그러면 6단계에서 process_map 쪽을 따를지 초안 쪽을 따를지 다시 묻게 된다.
- 결정 1과 결정 5는 서로 의존한다: 별도 DB를 택하면 결정 5의 "연결 지점은 CSV와 문서"가 **필수**가 되고(그래프로 못 잇는다), 같은 DB를 택하면 라벨 개명이 LPG 소유자(main-aa)의 작업이 된다. 전자가 소유 분리 원칙과 더 잘 맞는다(남의 저장소 수정이 필요 없다).

### Gaps
- 별도 DB의 구체 형태(인스턴스 vs 같은 서버의 데이터베이스)와 Community 에디션의 단일 데이터베이스 제약은 공식 문서로 확인하지 못했다.
- LPG와 PDM 사이 데이터 이동의 방향·시점(파일 임포트 주기)은 어느 문서에도 없다.

---

## 5. 문서가 정한 것과 이 추천의 일치, 고쳐야 할 문서 목록

### Takeaway
준비 문서(`CR-NEXT-onto-pdm-merge-prep.md`)의 9절은 "사용자 결정" 다섯 개를 질문으로 열어 둔 것이고, 이번 추천은 그 질문들의 답에 해당한다. 문서가 이미 정해 둔 것(소유 표, 틀/인스턴스 분리, 공정 경로는 PDM, 정의 없는 클래스 금지)과는 모두 일치한다. 일치하지 않는 것은 아래 "불일치"에 정리했다.

### Cited Findings
- 준비 문서 9절의 질문 5개와 추천의 대응: (1) LPG를 어디에? → 결정 1(별도 DB, A안). (2) 이름 통일 → 결정 2. (3) 구조 부품 보류 해소 → 결정 3(A, 질문). (4) 공정 어휘의 주인 → 결정 4(OPMS concepts.csv; 준비 문서 4장과 같은 방향). (5) 어느 저장소·브랜치 → 결정 5. 질문 5의 서술 "이 `PDM` 브랜치는 OPMS 쪽 온톨로지 변경까지만 맡는 것을 제안"(준비 문서 106줄)이 추천의 출처다.
- 이미 일치: 소유 표(준비 문서 2장)와 "각자 자기 소유만"(결정 5); "틀과 인스턴스를 나눈다 … 경로 실행 데이터는 OPMS에 넣지 않는다"(60줄)와 결정 4; 결정 1(별도 DB)은 준비 문서 102줄 ①안 그대로.
- 문서 간 불일치/미반영:
  1. 구조·부품 초안(`CR-NEXT-robot-structure-ontology.md`, `CR-NEXT-robot-parts-ontology.md`)의 `JointModule`/`ToolIOModule`/`BaseModule` 이름이 결정 2와 다르다(구조 122-137줄, 70-82줄 등).
  2. 구조 초안 3.3의 `process_stage` 7개와 process_map.csv의 단계 체계가 다르다.
  3. 구조 문서 8.7 질문 중 닫힌 것과 열린 것: 질문 4(용접 커버/볼트 커버를 나눌 속성)는 결정 3과 겹치고 질문 6(PRD 범위 확장 반영)은 결정 4의 선행인데 미해결이다.
  4. 준비 문서 7장 5단계("LPG Item → PdmItem → OF_PART → :Part")는 같은 그래프를 전제한 서술이다. 결정 1(A)을 택하면 파일 매핑으로 바꿔야 한다.
  5. 준비 문서 상태가 "초안(승인 전)"이다(3줄). 결정 후 "결정 반영"으로 올리거나 결정 기록 절을 추가한다.
  6. LPG의 `integration/opms-ontopdm-mapping.md`(품번 `P`+7자리, OntoPDM 발급)는 낡았고 LPG 작성자가 고치겠다고 했다(준비 문서 82줄). 이 파일은 LPG 쪽 소유라 OPMS에서 고치지 않는다.
  7. PRD·DECISIONS: 범위 확장(구조 문서 8.2의 PRD 문장 초안)은 사용자 승인 전이라 반영하지 않았다(`CR-NEXT-robot-structure-ontology.md:255`). PRD 2절의 범위 문구는 아직 "제조 공정 지식은 다루지 않는다"다(PRD 204줄 부근 "설계 변경… 범위 밖"). 결정 4를 `ontology/`에 반영하기 전에 PRD·DECISIONS가 먼저 바뀌어야 한다.
  8. CSV 결함 2건(위 3절).

### 고쳐야 할 문서 목록(소유별)
| 소유 | 파일 | 무엇을 |
|---|---|---|
| OPMS(PDM 브랜치, 미추적) | `docs/changes/CR-NEXT-onto-pdm-merge-prep.md` | 9절에 결정 1~5를 기록, 7장 5단계 수정, 상태 문구, 결정 2의 RobotArm·Cover 위치 미결 표시 |
| OPMS | `docs/changes/CR-NEXT-robot-structure-ontology.md` | 클래스 이름(JointAssembly 계열)·`composed_of` 예시·`BaseModule`, 단계 목록(process_map과 정합), 8.7 질문 상태 |
| OPMS | `docs/changes/CR-NEXT-robot-parts-ontology.md` | 같은 이름 변경이 걸리는 곳(이 문서는 0.15.0 부품 클래스라 직접 영향은 적음; 읽지 않은 8절까지 확인 필요) |
| OPMS | `docs/changes/onto-pdm-merge/class_map.csv` | 이름 열 갱신, 따옴표 결함 수정 |
| OPMS | `docs/changes/onto-pdm-merge/label_collisions.csv` | 9번째 행 열 수 수정, 별도 DB 선택 시 충돌 행의 위험·제안 열 갱신 |
| OPMS | `docs/changes/onto-pdm-merge/process_map.csv` | 단계 체계 정합, PURCHASE/PROCUREMENT 다대일 표시, ASSEMBLY 빈 칸 |
| OPMS(승인 후만) | `docs/PRD.md`, `docs/DECISIONS.md` | 범위 확장 문장과 결정 번호(구조 문서 8.2의 초안). 사용자 승인 전에는 건드리지 않는다 |
| Onto_PDM(그쪽 세션) | `docs/neo4j-lpg-design.md`, `docs/integration-ontology-design.md` | 커밋, LPG 별도 DB 결정이 `ProductModel` 합치기에 주는 영향 반영(읽기만 했고 이쪽에서 고치지 않는다) |
| LPG(`main-aa`) | `examples/hcr-2g-lpg/integration/opms-ontopdm-mapping.md` 외 | 품번 규칙 갱신, 별도 DB 전제 명시, 커밋 |

### Inferences
- 문서 수정은 전부 OPMS 소유 파일(미추적, 아직 커밋 전)이라 PDM 브랜치에서 처리하는 것이 소유 분리와 맞다. 다른 두 저장소 파일은 "이 쪽이 요청 사항을 문서로 전달"하는 선까지만 하는 것이 일관적이다.

### Gaps
- `CR-NEXT-robot-parts-ontology.md` 8절(질문 부분)은 읽지 않았다. 이름 변경이 거기에 걸리는지 확인 필요.
- `docs/DECISIONS.md`의 최근 결정 번호(D36·D37 이후)와 이번 결정의 번호 부여 방식은 확인하지 않았다(온톨로지제안 worktree의 최근 커밋 50447ff 메시지가 "D36·D37"을 언급, 이 브랜치와 별개).

---

## 6. 한눈에 보는 결론 (보고서 작성자용)

1. 추천(각자 자기 소유)은 CLAUDE.md의 취지(소유·worktree 분리, ontology/ 변경은 승인 후 관리자 몫, 머지는 사람)와 맞는다. 단 "PDM 브랜치는 온톨로지 변경까지만"은 문서·검증 복사본까지만이 현재 상태이고 실제 `ontology/` 변경은 승인·테스트 기대값 갱신·관리자 PR이 붙는다.
2. 세 곳은 실재하나 둘이 미커밋이다(Onto_PDM `연동`의 설계 문서, LPG `examples/`). 이 상태로 "연결 지점"을 정하면 대상이 바뀐다.
3. CSV 3종은 이미 있으나 클래스·공정·라벨 수준뿐이다. 품목·품번·재료 연결표가 없고 형식 결함 2건이 있다.
4. 다섯 결정의 실질 모순은 없고 **누락·미정**이 있다: RobotArm·Controller·Cover 위치, 공정 단계 체계 불일치, 별도 DB의 구체 형태, Onto_PDM이 OPMS에 부탁한 코드·계약 변경(`record_origin='pdm'` 등)의 담당, PDM의 `:Part` 생성 진입점.
5. 실행 순서는 4절 Inferences의 8단계를 참고.
