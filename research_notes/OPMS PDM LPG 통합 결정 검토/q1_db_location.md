# 결정 1: LPG를 OPMS와 별도 Neo4j에 둘지, 같은 DB에 올릴지(라벨 변경 포함)

경로 약어: `OPMS` = `D:\ernest_hemingway_OPMS`, `LPG` = `C:\Users\eodud.김대영.000\orca\workspaces\auto-ontology\main\examples\hcr-2g-lpg`(브랜치 `isaac/experiment`, 미추적), `PDM` = `C:\Users\eodud.김대영.000\orca\workspaces\Onto_PDM\연동`. 모두 읽기만 했다. Docker·Neo4j는 실행하지 않았다.

## (a) ontology sync가 실제로 무엇을 지우나, 같은 DB에 두면 LPG의 Term이 지워지나

### Takeaway
sync가 지우는 대상은 `Class·Property·Scheme·Concept·Term·Rule` 6개 라벨과 라벨이 양끝에 붙은 10개 관계 유형뿐이다. 문제의 `:Term`은 키가 `norm`인데 LPG `Term`은 `norm`이 없고 `term_id`를 쓴다. 코드와 Cypher 3값 논리로 보면 **LPG Term 20개는 현재 선언 그대로면 지워지지 않을 가능성이 높다**. "같은 DB에 두면 지워진다"는 제안 서술은 코드로 확인되지 않고, CR 문서도 실행해 보지 않았다고 적었다. 다만 안전이 `norm`이 null이라는 우연에 기댄다.

### Cited Findings
- 노드 삭제는 라벨별 6문장이다. `DELETE_STALE_CLASSES/PROPERTIES/SCHEMES/CONCEPTS/TERMS/RULES`는 모두 `MATCH (n:<라벨>) WHERE NOT n.<키> IN $keys DETACH DELETE n` 꼴이다. Term은 `MATCH (n:Term) WHERE NOT n.norm IN $keys DETACH DELETE n` — `OPMS\src\registry\ontology\queries.py:52,60,63,70,73,80`
- 호출 순서: 관계 10종 삭제 → 노드마다 UPSERT 후 stale 삭제 → 관계 재생성. 쓰기는 한 트랜잭션 — `OPMS\src\registry\ontology\loader.py:202-224`(특히 212-216), 노드 표 `loader.py:179-186`
- 관계 삭제 10문장은 양끝(또는 시작 노드)에 라벨이 붙어 있다. 예: `MATCH (:Class)-[r:SUBCLASS_OF]->(:Class) DELETE r`, `MATCH (:Term)-[r:DENOTES]->() DELETE r` — `queries.py:32-43`. 라벨 없이 관계 이름만으로 지우는 문장은 없다
- LPG의 Term은 `MERGE (t:Term {term_id: row.term_id}) SET t.name, t.description, t.synonyms, t.source`로 만들고, 관계는 `DEFINES`다(`DENOTES` 아님) — `LPG\cypher\load_terms.cypher`. 헤더는 `term_id,name,description,synonyms,source`, 20행 — `LPG\data\lpg\nodes_Term.csv`. LPG 제약은 `term_term_id`(Term.term_id 고유) — `LPG\cypher\constraints.cypher`
- OPMS 제약은 `term_norm`(Term.norm 고유) — `OPMS\src\registry\ontology\ddl.py:19`. 같은 라벨에 서로 다른 속성의 고유 제약 두 개는 공존할 수 있다(Neo4j 일반 동작, 이 저장소에서 실행 확인은 안 함)
- OPMS 자신의 문서가 Cypher의 null 비교 규칙을 명시한다: "`NOT null IN [...]`는 null이고 WHERE에서 거짓" — `OPMS\tests\unit\test_query_null_safety.py:1-6`, PRD 10.3 'null 안전 비교'(`OPMS\docs\PRD.md` 약 1327행 부근, #neo4j). 같은 논리를 `DELETE_STALE_TERMS`에 적용하면 `norm`이 없는 LPG Term은 `NOT null IN $keys` = null이라 삭제 행에서 빠진다
- sync가 `:Part·:SupplierPart·:Supplier·:SourceDoc·:Sequence·:PartReservation·:DedupeLock`을 건드리지 않는다는 보장은 PRD에 명시(10.4절 6번, `OPMS\docs\PRD.md` #neo4j 아래). LPG 라벨 `ItemClass, Item, Material, ProcessStep, Joint, Port …`는 sync 쿼리의 어떤 라벨과도 겹치지 않는다(위 queries.py와 LPG constraints 대조)
- 이미 같은 DB를 쓰기로 한 Onto_PDM은 소유를 라벨로 나눴고 "OPMS sync는 YAML에 없는 온톨로지 노드·관계를 지운다"는 PRD 서술을 근거로 삼았다 — `PDM\docs\neo4j-lpg-design.md:5, 18-26`. 그 문서도 "실제 OPMS DB와의 결합은 확인하지 못했다(opms-standin 모사)"고 적었다 — 같은 문서 143행
- CR 문서의 "Term 20개가 지워질 수 있다"는 "라벨 이름과 PRD 10.4 서술로 판단"한 것이고 "LPG를 실제 Neo4j에 올려 sync와 충돌하는지 실행하지 않았다" — `OPMS\docs\changes\CR-NEXT-onto-pdm-merge-prep.md:97`; 같은 취지의 표 행 — `OPMS\docs\changes\onto-pdm-merge\label_collisions.csv` 2행
- `eval prepare`는 평가 Neo4j 전체를 `MATCH (n) WHERE NOT n:EvalMarker DETACH DELETE n`으로 비운 뒤 sync·시드를 다시 한다 — `OPMS\src\registry\eval_db.py:37,125`. 이 경로는 라벨 겹침과 무관하게 해당 인스턴스의 모든 노드를 지운다

### Inferences
- (추측, 코드 읽기 기반) 현재 선언된 LPG 그대로 같은 DB에 올려도 sync가 LPG Term을 지우지 않을 가능성이 높다. 근거는 `n.norm`이 null이면 stale 삭제의 WHERE가 거짓이 되는 Cypher 3값 논리다. 단, `$keys`가 비어 있으면 `NOT null IN []`는 `NOT false`=true가 되어 지워진다. 정상 sync에서 terms가 0건일 일은 없지만 가드는 없다. 실제 Neo4j로 확인하지 않았다
- 남는 실제 충돌은 "삭제"가 아니라 "혼재"다. 같은 `:Term` 라벨 아래 의미가 다른 두 집단(OPMS 표기 사전 vs LPG의 auto-ontology 용어집)이 섞여 라벨만 보는 질의·화면·나중에 추가될 코드가 오염된다. OPMS `:Term`을 라벨 없이 `norm` 없이 훑는 코드는 `src/registry`에서 찾지 못했다(Grep `:Term` 결과는 ddl·queries뿐)
- 같은 라벨 충돌 중 가장 구체적인 것은 `ProductModel`이다. Onto_PDM은 `ProductModel.code` 고유 제약을 이미 같은 Neo4j에 만들었고(`PDM\neo4j\schema.cypher:24`), LPG는 `model_code` 키·6행(헤더 포함)이다. 이는 OPMS sync 문제가 아니라 PDM-LPG 충돌이다. 또 관계 이름 `INSTANCE_OF·SUBCLASS_OF·DESCRIBES·HAS_PROPERTY`가 OPMS와 같은 문자열이어서, 라벨 없는 질의가 있으면 LPG 간선을 함께 잡는다(sync의 삭제문은 라벨이 있어 영향 없음)
- 따라서 제안의 전제("같은 DB면 Term이 지워진다")는 과장이지만 결론(라벨 이름을 바꾸거나 분리해야 안전하다)은 방향상 타당하다. 근거를 "삭제됨"이 아니라 "혼재·장래 취약"으로 고쳐야 정확하다

### Gaps
- 실제 Neo4j에서 LPG를 올린 뒤 `registry ontology sync`를 돌린 결과는 확인하지 못했다(읽기 전용·Docker 쓰기 금지). 위 3값 논리 결론은 코드 읽기에 근거한다
- LPG `Term`에 향후 `norm` 속성이 생기는지는 알 수 없다(현재 선언에는 없음)

## (b) CLAUDE.md 원칙과의 충돌

### Takeaway
어느 쪽도 원칙을 직접 어기지는 않는다. 같은 DB 선택은 "Neo4j 그래프 모델 변경" 항목(멈추고 물어볼 것)과 원칙 2·15에 닿는 설계 질문을 만들고, 별도 DB는 docker-compose 변경(스택 변경)을 낳는다. 어느 쪽이든 승인 대상이다.

### Cited Findings
- 멈추고 물어볼 것: "Protocol 시그니처, Neo4j 그래프 모델, 운영 DB 스키마 변경" — `OPMS\CLAUDE.md`(멈추고 물어볼 것 절). 같은 DB에 LPG·PDM 라벨을 더하면 Neo4j 그래프 모델의 범위가 넓어지는 것으로 해석될 수 있다(해석, 문구상 OPMS 소유 라벨을 바꾸는 것은 아님)
- 원칙 2: "Neo4j의 온톨로지를 직접 수정하지 않는다", YAML·CSV는 sync·compile·적용 명령만 읽고 쓴다 — `OPMS\CLAUDE.md` 원칙 2. LPG 공정 어휘를 OPMS `concepts.csv`로 옮기는 것(CR 7장 4번)은 이 경로(제안→적용→sync)를 따라야 한다
- 원칙 2·세 번째 금지 항목: 온톨로지 제안을 자동 반영하는 경로(Neo4j 직접 쓰기)를 만들지 않는다 — `OPMS\CLAUDE.md` '하지 말 것'. LPG가 OPMS 소유 라벨(`Class`, `Concept`)에 쓰거나 `SAME_AS`를 OPMS 노드에 거는 방식은 소유 구분 규칙(CR 2장)을 지켜야 한다
- 원칙 15·`:Part`: `:Part`에 쓰는 값은 `CompiledOntology.project()`를 거친다. PDM 설계는 `:Part`에 라벨·속성을 달지 않는 "모델 B"를 택했다 — `PDM\docs\neo4j-lpg-design.md:113`. LPG 문서도 `REGISTERED_AS`만 걸고 `:Part`를 대신 만들지 않는다고 적었다 — `LPG\integration\opms-ontopdm-mapping.md:98`
- 기술 스택: "Neo4j는 부품·온톨로지의 정본으로 남는다"(CR-009), "Neo4j Community(고유 제약만, 플러그인 없음)" — `OPMS\CLAUDE.md` '하지 말 것'·'기술 스택'. LPG 쪽 제약·인덱스도 Community로 충분하다고 선언 — `LPG\cypher\constraints.cypher` 2행
- LPG 작성자 입장: 별도 Neo4j 전제였고 sync의 삭제 동작은 몰랐다. 같은 DB면 이름을 바꾸겠다(`GlossaryTerm`, `HcrProductModel` 예시) — `OPMS\docs\changes\CR-NEXT-onto-pdm-merge-prep.md:81`; LPG README도 "OPMS가 쓰는 Neo4j에 바로 올리지 마세요" — `LPG\README.md:61`

### Inferences
- LPG를 OPMS와 같은 인스턴스에 올리는 것 자체는 CLAUDE.md의 금지 목록에 없다. 다만 운영 Neo4j(`neo4j` 서비스)에 외부 도메인 데이터를 넣는 일은 사람(온톨로지 관리자·팀장) 결정 사항이다
- 라벨 이름 변경은 LPG 쪽 선언 파일(`schema/lpg-declaration.yaml`, 생성기 `tools/export_lpg.py`)을 고치고 다시 생성하는 작업이며 `main-aa`가 하겠다고 했다(CR 문서 81행). OPMS 코드·`ontology/`는 변경 없음

### Gaps
- "그래프 모델 변경" 승인 대상에 타 도메인 라벨 추가가 포함되는지 CLAUDE.md는 명시하지 않는다. 사용자 판단이 필요하다

## (c) 별도 DB 선택 시 Community·Docker Compose·설정 제약

### Takeaway
Neo4j Community는 사용자 DB를 1개(`neo4j`)만 허용한다. 따라서 "별도 DB(A)"는 실제로는 **별도 인스턴스(컨테이너) 하나를 docker-compose에 추가**한다는 뜻이다. 현재 compose에는 `neo4j`(7474/7687)와 `neo4j-eval`(7475/7688) 두 개뿐이고 LPG용 세 번째는 없다.

### Cited Findings
- 현재 compose: 이미지 `neo4j:5.26.32-community`, 서비스 `neo4j`(포트 127.0.0.1:7474·7687, 볼륨 `./data/neo4j`)와 `neo4j-eval`(7475·7688, `./data/neo4j-eval`) — `OPMS\docker-compose.yml:4-9, 35-55`. 서비스 하나만 띄워도 변수를 파일 전체에서 해석하므로 비밀번호 4개가 모두 `.env`에 있어야 한다 — 같은 파일 3행
- OPMS 결정 기록: "Neo4j 에디션: Community(DB 1개, 고유 제약만). 평가는 별도 컨테이너. 대안: Enterprise면 DB 분리로 격리 단순화" — `OPMS\docs\DECISIONS.md:116`. 평가 격리도 같은 이유로 컨테이너를 따로 뒀다
- 외부 근거: "Community Edition은 시스템 DB 외에 사용자 DB 1개만 지원, 다중 DB는 Enterprise" — [Neo4j migration guide](https://neo4j.com/docs/migration-guide/current/migration/drivers/multiple-db/), 포럼의 우회책은 "별도 Community 인스턴스를 포트를 달리해 띄우기" — [Neo4j Community forum: Managing Multiple Databases in Neo4j Community Version](https://community.neo4j.com/t/managing-multiple-databases-in-neo4j-community-version/48581). 5.26 최신 에디션 비교 페이지는 직접 확인하지 못했다
- 접속 설정은 `NEO4J_URI`·`NEO4J_USER`·`NEO4J_PASSWORD`와 평가용 `NEO4J_EVAL_URI`·`NEO4J_EVAL_PASSWORD`만 있고 데이터베이스 이름 필드는 없다 — `OPMS\src\registry\config.py:410, 450-455`, `OPMS\.env.example:21-26`. 세션도 DB 이름 인자를 쓰지 않는다(Grep `database=` 결과 없음). OPMS 코드는 새 인스턴스를 모르며, LPG는 OPMS 코드가 접속할 필요가 없다(LPG는 CSV `LOAD CSV` 로드)
- 이 저장소에서 LPG 로드 자체는 LPG 쪽 도구가 한다: `load.cypher`·`load_terms.cypher`는 `file:///nodes_*.csv`를 읽는다 — `LPG\cypher\load_terms.cypher`, `LPG\README.md:50-60`
- 또한 `eval prepare`는 평가 인스턴스 전체를 비우므로 LPG를 `neo4j-eval`에 올리면 안 된다 — `OPMS\src\registry\eval_db.py:37,125`

### Inferences
- 세 번째 컨테이너(예: `neo4j-lpg`, 포트 7476/7689 등 비충돌 포트, 비밀번호 환경변수 추가)가 필요하다. 이 경우 compose 해석 규칙 때문에 `.env`에 비밀번호 변수가 하나 더 필요해지고, `docker-compose.yml`을 쓰는 모든 개발자가 영향받는다. 대안으로 LPG를 auto-ontology 저장소 쪽 compose에 두고 OPMS compose는 안 건드릴 수 있다(그게 사실상 현재 LPG의 전제)
- 데이터 크기: Item 139, ProcessStep 128 등(노드 CSV 합계 수백 행 규모, `LPG\data\lpg\nodes_*.csv`)이라 인스턴스 하나의 메모리 비용(OPMS compose 힙 1G 설정 기준)이 얹힌다는 점이 단점이다. 숫자는 CR 문서 인용(`CR-NEXT-onto-pdm-merge-prep.md:23-26`)과 CSV 줄 수 확인값(`nodes_Item.csv` 140줄, `nodes_ProductModel.csv` 6줄)에 근거한다

### Gaps
- Neo4j 5.26 Community가 DB 1개 제한이라는 점의 최신 공식 에디션 비교표는 이번 조사에서 직접 열람하지 못했다. 위 두 출처와 OPMS DECISIONS D(116행)가 일치한다

## (d) 연결 방식(품번 매핑 CSV 등)의 현실성

### Takeaway
별도 인스턴스에서는 Cypher 간선으로 `LPG Item → PdmItem → :Part`를 이을 수 없다(인스턴스 간 관계 불가). LPG가 설계해 둔 연결 Cypher(`SAME_AS`, `REGISTERED_AS`)는 모두 **같은 DB 전제**다. 별도 DB로 가면 키 매핑(CSV·앱 조인)으로 바꿔야 하고, 지금은 연결할 키 자체가 거의 비어 있다.

### Cited Findings
- LPG의 연결 설계는 같은 Neo4j 안 Cypher다: `MATCH (a:ItemClass),(b:Class) WHERE a.class_code=b.code MERGE (a)-[:SAME_AS]->(b)`, `MATCH (i:Item) WHERE i.part_no IS NOT NULL MATCH (p:Part {part_no:i.part_no}) MERGE (i)-[:REGISTERED_AS]->(p)` — `LPG\integration\opms-ontopdm-mapping.md:67-72, 86-98`
- `Item.part_no`는 지금 비어 있고 로드 스크립트에 포함되지 않았다. 부품 139개 중 132개가 `PART_NO = [PLM]` 자리표시자 — `LPG\integration\opms-ontopdm-mapping.md:45, 97`
- 키 대응 후보: `ProductModel.model_code ↔ product.code`, `Item.item_type`은 PDM과 같은 값 집합, `cad_part_no`는 `item_identifier(scheme='legacy')` 후보 — 같은 문서 28-31행
- 품번 규칙이 바뀌었는데 LPG 매핑 문서는 낡았다: LPG 문서는 "품번의 주인은 OntoPDM, `P`+7자리"(21행)이고 Onto_PDM 최신은 "OPMS 형식 `P-`+11자리, 발급은 OPMS `Sequence`"(`PDM\docs\neo4j-lpg-design.md:112`). LPG 문서 상단 주의문도 "아직 저장소에서 확인하지 못했다"고 적었다(6행). CR 문서가 이를 "낡은 서술"로 분류 — `CR-NEXT-onto-pdm-merge-prep.md:82`
- 합치기 최종 구조는 `LPG Item → PdmItem(item_type 같은 값) → OF_PART → :Part`이며 품번은 OPMS 발급 후에만 채운다 — `CR-NEXT-onto-pdm-merge-prep.md:91`. Onto_PDM은 OPMS와 같은 Neo4j에 승인본을 발행한다(`:PdmItem -[:OF_PART]-> :Part`) — 같은 문서 20행, `PDM\docs\neo4j-lpg-design.md:5`
- 클래스는 대응 CSV `class_map.csv`(30행)로 정리돼 있고 3개만 OPMS에 이미 있다 — `OPMS\docs\changes\onto-pdm-merge\class_map.csv`, `CR-NEXT-onto-pdm-merge-prep.md:43-48`. 새 분류 27개를 그대로 OPMS에 넣으면 컴파일 실패(리프 23개 전부 L1)라 분류 연결은 어차피 지연된다 — 같은 문서 50행
- 공정 `ProcessStep`은 PDM 쪽 인스턴스로 두고 어휘만 OPMS `concepts.csv`로 옮기는 제안 — `CR-NEXT-onto-pdm-merge-prep.md:58-63`, `OPMS\docs\changes\onto-pdm-merge\process_map.csv`. LPG `ProcessStep` 128개 중 문서 확인은 1개뿐 — 같은 문서 29행

### Inferences
- 별도 인스턴스 + CSV 매핑은 현실적으로 가능하지만 연결은 읽기 전용 "대응표"에 머문다. 그래프 질의("이 공정 경로의 부품이 OPMS에서 어떤 클래스·중복 후보인가")를 한 번에 날릴 수 없고 앱이나 ETL로 두 인스턴스를 조인해야 한다. 이것이 추천 A의 큰 숨은 비용이다
- 현재 연결할 키(품번, `Item.part_no`)가 비어 있고 분류 대응도 보류가 많아, 지금 단계에서 연결 방식 차이는 실제로 크게 드러나지 않는다. A가 "지금은 충돌 회피, 연결 시점에 B"라는 단계적 제안인 점은 합리적이다
- 연결 시점에 라벨을 바꿔 B로 넘어간다면 LPG 로드 스크립트(MERGE 멱등)와 연결 Cypher만 다시 돌리면 되므로 이행 비용은 작다. 다만 이행 시 소유 라벨 표(CR 2장)와 `ProductModel` 통합 결정이 먼저 필요하다

### Gaps
- LPG→OPMS `Item.part_no` 발급 절차(누가 언제 채우나)와 `cad_part_no` 정규화는 확정 문서가 없다
- 별도 인스턴스 간 ETL을 누가 소유하는지는 문서에 없다

## (e) 관련 문서가 이 결정에 대해 말하는 것

### Takeaway
CR 준비 문서는 결정 1을 사용자 결정으로 올려 두었고 두 선택지(① 별도 Neo4j 유지 ② 같은 Neo4j에서 라벨 변경)를 중립적으로 나열했다. 추천(A)은 문서 자체에는 없고 사용자가 받은 제안의 내용이다. 부속 CSV는 라벨 충돌 근거만 담고 있다.

### Cited Findings
- 결정 1 문구: "LPG를 어디에 올릴까: ① 별도 Neo4j DB 유지(충돌 없음, 연결은 파일·관계 매핑으로) ② 같은 Neo4j에 올리고 LPG 라벨을 바꾼다(`GlossaryTerm`, `HcrProductModel` 등. `main-aa`가 규칙에 맞춰 선언 파일을 고치고 다시 생성하겠다고 했다)" — `OPMS\docs\changes\CR-NEXT-onto-pdm-merge-prep.md:102`
- 0장 결론: LPG 라벨 `Term`·`ProductModel`이 OPMS·PDM 라벨과 같아 "같은 Neo4j에 올리면 OPMS sync가 지울 수 있다" — 같은 문서 14행. 6장: 라벨 충돌 정리와 LPG 작성자 입장 — 80-81행. 7장 1번: "LPG 라벨 변경 또는 별도 DB 유지(Q1)" — 87행
- 상태는 초안(승인 전)이고 ontology/·코드·다른 저장소는 바꾸지 않았다 — 같은 문서 3행. 합치기 작업을 어느 저장소·브랜치에서 할지는 결정 5로 별도 — 106행
- `label_collisions.csv`(10행): `Term`, `ProductModel`은 "같은 라벨", `ItemClass·Item·Material·MaterialFamily`는 "뜻이 같음", `ProcessType·ProcessStep`은 새 개념, `INSTANCE_OF·SUBCLASS_OF`는 관계 이름 중복. `Term` 제안은 "LPG 쪽 라벨을 바꾼다(예: AoTerm)", `ProductModel`은 "한쪽으로 합친다"; 관계 중복은 "접두사를 두거나 질의에 라벨을 항상 적는다" — `OPMS\docs\changes\onto-pdm-merge\label_collisions.csv`
- 소유 표(2장)는 OPMS·Onto_PDM·LPG 전용 라벨을 나눈다. LPG 전용: `CadFile Joint Port Pin MaintenanceTask FunctionalComponent PartRole` — 같은 문서 35-39행
- 이 문서에 쓰인 `Term` 충돌 설명과 달리, 구현 근거(sync Cypher)는 문서에 인용돼 있지 않다. "Term이 지워진다"는 PRD 서술에서 온 추론으로 적혀 있다 — 97행

### Inferences
- 문서의 위험 서술("지울 수 있다")은 보수적 표현이고 확정된 사실이 아니다. 본 조사의 (a)가 이를 코드 수준으로 정밀화했다(삭제는 가능성 낮음, 혼재가 실제 문제)
- 문서가 정한 3장 소유 규칙(OPMS는 분류·어휘·`:Part`, PDM은 `PdmItem` 등, LPG 전용 라벨은 OPMS 온톨로지에 넣지 않음)은 A·B 어느 쪽이든 유효하다

### Gaps
- 해당 CR 문서와 CSV는 사용자 승인 전 초안이라 결정 결과가 반영돼 있지 않다

## 종합 판단(추천 A 검증)

- **타당한 부분**: 별도 인스턴스는 OPMS sync·eval wipe·소유 구분 부담을 구조적으로 제거한다. 현재 LPG는 Item.part_no 미발급, 분류 대응 보류가 많아 지금 당장 연결을 만들 이유도 약하다. 같은 DB로 가려면 어차피 `ProductModel` 통합 결정이 필요하다.
- **정정이 필요한 부분**: 근거가 "Term이 지워진다"라면 코드상 확정이 아니다. `DELETE_STALE_TERMS`는 `n.norm`이 null인 LPG Term을 건드리지 않을 가능성이 높다(`queries.py:73`, null 안전 논리). 실제 위험은 라벨 혼재와 관계 이름 중복, `ProductModel` 충돌(대상은 Onto_PDM)이다. 실제 Neo4j 실행 확인이 필요하면 임시 컨테이너에서 한 번 돌려 볼 가치가 있다(이 조사에서는 하지 않음).
- **추천 A에서 빠진 단점**: (1) 인스턴스 하나 추가(compose·.env·포트·백업·메모리, Community는 DB 분리 불가); (2) 인스턴스 사이 Cypher 간선 불가라 LPG가 설계한 `SAME_AS`·`REGISTERED_AS`·`Item→PdmItem` 연결을 쓸 수 없고 ETL·앱 조인으로 바꿔야 함; (3) Onto_PDM은 이미 OPMS와 같은 Neo4j에 있으니 LPG만 따로면 PDM↔LPG 연결이 인스턴스 경계에 걸림; (4) 두 번 이전(A→B)하게 되면 연결 시점에 라벨 변경과 데이터 재로드가 필요(MERGE 멱등이라 비용은 작음).
- **대안(코드·문서에서 확인한 것과 추측 구분)**:
  - 라벨 접두사 네임스페이스(예: `Lpg`·`Hcr`, `GlossaryTerm`): LPG 작성자가 제안했고 `label_collisions.csv`가 `AoTerm` 예시를 든다. 이름 변경만으로 라벨 겹침은 제거된다. 관계 이름 중복은 관계에도 접두사를 주거나 질의에 라벨을 적는 규칙이 별도로 필요(문서 제안)
  - sync에 관리 라벨 허용 목록을 두는 방안은 현재 코드에 이미 사실상 있다: stale 삭제가 6개 라벨로 고정돼 있어 다른 라벨은 안 건드린다(`queries.py:52-80`). 추가 코드 변경 없이도 라벨 분리 원칙만 지키면 된다. 새 가드(예: `Term`에 `norm IS NOT NULL` 조건 명시)는 OPMS 코드 변경이라 승인이 필요하고, 문서의 "OPMS 코드를 고쳐야만 풀리는 설계는 피한다" 원칙(`PDM\docs\neo4j-lpg-design.md:5`)과 충돌한다(추측: 가드 추가는 작은 변경이지만 이 원칙상 비선호)
  - 같은 인스턴스 내 라벨 분리(B)와 LPG 노드에 출처 속성(`source='auto-ontology'` 이미 있음) 표시를 병행하면 혼재 위험이 줄어든다
