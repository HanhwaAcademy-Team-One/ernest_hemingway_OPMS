# CR-007 온톨로지 스키마 버전 열람: 버전 목록·스키마 열람·임의 두 버전 비교

- 상태: **v2(교차 검토 반영, 슈퍼바이저 opms-56 결정 반영)**. 2차 묶음 공통 지침(`batch2-brief.md`)을 따른다
- 작성: 2026-11-01, 슈퍼바이저 opms-56 지시로 작성한 설계 세션. 사용자가 미결 결정을 슈퍼바이저에게 위임했다고 전달받았다
- 기준: test/temp `4418d2e`(CR-003 U7 머지 뒤), docs/PRD.md(앵커로 참조), docs/DECISIONS.md, CLAUDE.md, CR-002·CR-003 설계서
- 원문 이슈: **#13** "전체 스키마를 버전별로 보관하고 비교·열람할 수 있어야 한다"
- 검토: `reviews/CR-007-db.md`(이하 db, 결함 D·위험 R), `reviews/CR-007-25.md`(이하 25). 결정 근거 칸에 `db D1`처럼 적는다
- 결정 번호: `V1`~`V27`(3절)
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'. 슈퍼바이저 위임으로 확정하고 최종 보고에 싣는다):
  - **Protocol**: 새 읽기 전용 Protocol `OntologyCatalog`(V2). 기존 Protocol(`OntologySource`·`ProductRepo`·`OpsRepo`·`ProposalStore`·`OntologyHistory`)의 시그니처는 바꾸지 않는다
  - **settings.yaml**: 새 절 `ontology_versions`(키 아홉, 4.4절)
  - **계약(contracts.py)**: 새 응답 모델(4.1절). 묶음 전체의 `CONTRACT_VERSION` "3" → "4"는 C0에서 한 번만 올린다. **저장되는 `ReviewPayload` 모양은 바꾸지 않는다**
  - **웹 API**: 새 읽기 전용 경로 넷(A-19~A-22, 가번호. 4.2절), 새 오류 코드 셋(404·409·503)
- **바꾸지 않는 것**: State 필드, Issue 코드, interrupt payload·resume 형식, Neo4j 그래프 모델(새 라벨·속성·인덱스·제약 없음. 새 쿼리는 읽기뿐), 운영 DB 스키마(새 표·열·인덱스 없음), 의존성, `ontology/` 내용, gold 기대값, `registry ontology diff`·`sync`의 동작과 판정, `diff_compiled`의 판정, 노드 코드, `Neo4jOntologySource`

## v2 변경 요약

| 검토 | 무엇이 바뀌었나 | 결정·절 |
|---|---|---|
| db D1 | 경로 버전은 ASCII 정규식 `^(0\|[1-9][0-9]{0,8})(\.(0\|[1-9][0-9]{0,8})){2}$`(부분마다 9자리 이하라 int64 안). `VERSION_PREVIOUS`는 `VERSION_META`가 행을 줄 때만 부른다. `page`가 커도 오류 없이 빈 페이지(오프셋을 경계값으로 자르고, 전체 수를 넘으면 빈 조각) | V17, 4.2, 4.5 |
| db D2 | '한 읽기 트랜잭션이라 개수와 행이 맞다'는 틀린 주장을 지웠다. 목록은 **한 문장**(정렬 → `collect` → `size(rows) AS total`, `rows[$offset..$end]`)이라 개수와 행이 같은 시점이다 | V4, 4.5, 6절 |
| db D3 | 전역 적재 잠금을 없앴다. **키별 적재, 진행 중 `Future` 공유, 실패의 짧은 음성 캐시(TTL), 대기 시한을 넘으면 503 `ONTOLOGY_BUSY`**. 잠금 순서: 맵 잠금은 짧게만 잡고, 잡은 채 적재·대기·세마포어 획득을 하지 않는다 | V6, 4.3, 6절 |
| db R1 | 동시 비교 세마포어(대기 시한을 넘으면 503)와 `(base_hash, target_hash)` 비교 결과 LRU를 이번에 넣는다. 새 모듈 `ontology/compare.py` | V24, 4.3 |
| db R2 | 정렬 끝에 `v.version DESC`. semver가 아닌 버전 노드의 `previous_version` 차이를 문서화 | V4, 6절 |
| db R3 | 파이프라인 캐시를 빌려 쓰지 않는다(결합이 는다). 메모리는 캐시 크기 상한으로 관리하고 추정치를 9절에 적었다 | V25, 9절 |
| db R4 | A-20에서 메타데이터와 스냅샷 조회 사이에 버전이 사라지면 404로 바꾼다고 명시. 제안의 `applied_version`이 semver가 아니면 건너뛰고 경고 로그 | V13, 4.2 |
| db 사소 | 새 쿼리 상수에 쓰기 키워드가 없음을 정적 테스트 / 제안의 `review_no`는 기존 `OpsRepo.documents_by_ids` 한 번으로 일괄 / '큰 속성을 읽지 않는다' 근거를 '참조하지 않아 전송·역직렬화가 없다'로 낮춤 / A-21 유효 속성 펼침 크기를 9절에 / `applied_at`은 Python에서 UTC 초 단위 ISO로 바꿔 다른 API 시각 형식과 같게 하고 테스트로 고정 | V3, V13, V19, V26, 9절 |
| 25 D1 | `expand_nested`는 부모 `field`가 None이면(`severity_defaults`) 키만 쓴다 | V9 |
| 25 D2 | 리프→비리프·블로킹 집합 변경의 특수 행은 `field`를 `leaf_to_branch`·`blocking_set`으로 구별한다(일반 필드 행 `leaf`·`key_properties`와 다른 행). 판정은 그대로 | V8 |
| 25 D3 | `OntologyDiffView.content_equal`(해시 같음)과 '변경 0건인데 해시가 다름' 문구. `bump_sufficient(required, actual, *, same_hash)`가 `Report.problems`와 모든 조합에서 같다. `diff_compiled`는 그대로 두고 비교 서비스에서만 표기(`terms`) 절을 patch로 비교 | V12, V23 |
| 25 R1 | 제안 연결에 `introduced: bool \| None`. 이전 버전 스냅샷과 코드 집합을 비교해 그 버전(또는 구간)에서 새 코드가 처음 생겼는지 서버가 판정한다. 늦게 표시된 제안도 실제로 만든 버전에 붙는다 | V13 |
| 25 R2 | `Diff.add`의 `section`·`code`·`field`는 기본값 없는 키워드 인자. `Change`의 세 필드 기본값은 None | V8 |
| 25 R3 | 스키마 모델 구조화: `SchemaKeyPropertyView`, `SchemaEffectivePropertyView`(유효 제약), 클래스 `own_distinguishing`·`sibling_markers`·`terms`·`declared_json`, 속성 `assume_unit`·`value_patterns_json`·`terms`, 개념 `terms`, 규칙 `spec_json`, 표기 절, 등급 기본값 | V14, 4.1 |
| 25 사소 | `ChangeLevel` → `OntologyChangeLevel`. 시각 형식은 db 사소와 같이 고정 | 4.1, V26 |
| 슈퍼바이저 | A 번호는 가번호 그대로(묶음 전체 재번호는 슈퍼바이저). `Backend`·`ApiServices` 필드와 사이드바 '온톨로지' 구역은 겹침만 적고 C0·머지 순서로 맞춘다 | V16, V18, 8절 |

---

## 1. 배경과 현재 코드

이슈 #13은 스키마 전체를 버전별로 **보관**하고 **열람**하고 **비교**하자는 것이다. 보관은 이미 되어 있고, 열람·비교의 길이 없다.

| 무엇 | 지금 | 위치 |
|---|---|---|
| 버전 보관 | `registry ontology sync`가 컴파일 결과 JSON을 `:OntologyVersion {version, hash, snapshot, git_commit, git_dirty, compiler_version, applied_at, applied_by, current}`에 쓴다. 옛 버전을 지우지 않는다. `version`에 고유 제약이 있다 | PRD #neo4j '버전' 행, `src/registry/ontology/queries.py:141-147`, `src/registry/ontology/loader.py:218-221`, `src/registry/ontology/ddl.py:25` |
| 버전 단조성 | sync는 내용이 바뀌었는데 버전이 그대로이거나 낮아지면 거부한다. 그래서 기록된 버전의 semver 순서와 반영 순서가 같다 | `src/registry/ontology/loader.py:64-78`(`Report.problems`) |
| 비교 | `registry ontology diff`는 **원본 대 Neo4j 현재 버전**만 비교한다 | `src/registry/cli.py:331-341`, `src/registry/ontology/loader.py:123-141` |
| 비교 함수 | `diff_compiled(old, new) -> Diff`(순수 함수), `bump_of`, `codes_of`. `Change`는 `level·kind·target·before·after`이고 `target`은 문자열 하나다. 클래스는 전체 필드 비교(`leaf`·`key_properties` 포함)와 별도 특수 행(리프→비리프, 블로킹)이 함께 나온다. 최상위 `terms`(`TermEntry.text` 대표 표기)는 비교하지 않는다 | `src/registry/ontology/diff.py:33-103`(특수 행 `:85-90`), `:106-123`, `:245`, `src/registry/ontology/compiled.py:93-114` |
| 스냅샷 읽기 | `VERSION_SNAPSHOT`, `CURRENT_VERSION_ONLY`. `Neo4jOntologySource`는 버전 키로 **상한 없이** 캐시한다 | `src/registry/ontology/queries.py:149-150`, `src/registry/ontology/source.py:84-108` |
| 모든 스냅샷 읽기 | `ALL_VERSION_SNAPSHOTS`(sync 되살린 코드 경고, `Neo4jOntologyHistory`). 비용은 DECISIONS '남은 일'에 있다 | `src/registry/ontology/queries.py:164`, `src/registry/ontology/source.py:123-140` |
| 스냅샷 모델 | `CompiledOntology`는 `extra="forbid"` 불변 모델이다. 해시는 `content_hash(content())`, `COMPILER_VERSION = "1"` | `src/registry/ontology/compiled.py:23-25`, `:106-126`, `:297-299`, `src/registry/ontology/compile.py:29` |
| 버전 형식 | 원본의 version은 `SEMVER = r"^\d+\.\d+\.\d+$"`(앞자리 0 허용, 유니코드 숫자 허용) | `src/registry/ontology/spec.py:18` |
| 웹 API의 온톨로지 | A-15(`GET /classes`)만 있다 | `src/registry/api/routes_parts.py:21-23`, `:68-70` |
| 데모 백엔드 | `FileOntologySource` 하나(버전 하나) | `src/registry/context.py:139-178` |
| 제안 → 버전 | `ontology_proposal.applied_version`은 mark-synced(단독 명령·reconcile 검사 9 포함)가 **그때의 현재 버전**을 쓴다. 늦게 표시하면 뒤 버전이 기록된다 | `src/registry/stores/ops_repo.py:318-353`, `src/registry/proposals/synced.py:79-90` |
| 검토 번호 일괄 | `OpsRepo.documents_by_ids(doc_ids)`가 `{doc_id, review_id, review_no, …}`를 한 쿼리로 준다. 제안 행에는 `doc_id`가 있다 | `src/registry/stores/ops_repo.py:171-173`, `:709-716` |
| 시각 형식 | 운영 DB 시각은 `datetime.now(UTC).isoformat(timespec="seconds")`(`…T10:00:00+00:00`). 웹 `formatDate`는 `new Date(iso)` | `src/registry/stores/ops_repo.py:191-192`, `web/src/components/ui.tsx:183-187` |
| 의존성 묶음 | `ApiServices(ctx, runner, settings, upload_dir, proposals)`, `Backend(ctx, audit, upload_dir, open_graph, close, proposals)` | `src/registry/api/deps.py:26-34`, `src/registry/context.py:113-124` |
| 웹 메뉴 | 사이드바 `NAV` + '등록 부품 목록' 하위 트리 | `web/src/components/Layout.tsx:19-23`, `web/src/App.tsx` |

---

## 2. 목표와 비목표

**목표**
1. 웹에서 기록된 온톨로지 버전 목록을 본다(페이지, 메타데이터만)
2. 버전 하나의 요약(메타데이터·개수·그 버전에서 새 코드를 만든 제안)과 **스키마 전체**(클래스 트리와 유효 제약·핵심 속성·속성·개념·규칙·단위·표기·등급 기본값)를 읽기 전용으로 본다
3. **임의의 두 버전**을 비교한다. 절별 추가·삭제·변경, 필요한 올림·실제 올림·충분한지, 내용이 같은지를 서버가 계산한다
4. 비교 결과에 그 구간에서 새 코드를 만든 CR-003 제안을 잇는다
5. 데모 백엔드에서도 같은 화면이 동작한다(버전 하나)
6. 지금 모델로 읽을 수 없는 스냅샷을 **몰래 고치지 않고** 알린다
7. 큰 스냅샷·동시 요청에서도 웹 프로세스의 스레드·메모리가 상한 안에 있다

**비목표**
- 온톨로지 쓰기(sync·apply·되돌리기)를 웹에 두지 않는다
- 스냅샷의 외부 저장과 내보내기(후속 `registry ontology export`, CR-006 파일 저장 Protocol 위에)
- CLI 변경. 버전끼리 비교 CLI는 후속
- 기존 품목 재검증 보고(`revalidation_impacts`)를 비교 화면에 넣는 것
- 버전 되돌리기·삭제·태그·메모
- `ALL_VERSION_SNAPSHOTS` 비용 해결. 이 CR은 그 비용을 늘리지 않는 것만 보장한다
- `diff_compiled` 판정 변경(표기 비교는 비교 서비스에서만 덧붙인다)

---

## 3. 결정 목록

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| V1 | **스냅샷의 원본 저장소는 Neo4j `:OntologyVersion.snapshot` 그대로 둔다.** 외부 저장은 후속 `registry ontology export <version>`(CR-006 파일 저장 Protocol 위에) | PRD #neo4j가 옛 버전을 보관하고, 볼륨을 잃어도 `git_commit`+`compiler_version`으로 재현한다(DECISIONS A-5). 원본을 둘로 두면 정합 규칙이 하나 더 생긴다. CR-006 Protocol 전에 형식을 정하면 두 번 만든다 | 운영 DB 복제, 지금 파일 내보내기 |
| V2 | **새 읽기 전용 Protocol `OntologyCatalog`**(새 `ontology/catalog.py`)와 **비교 서비스 `VersionComparer`**(새 `ontology/compare.py`)를 묶은 `OntologyVersionDeps(catalog, comparer)`. 조립은 `context.py`(`Backend.ontology_versions`), 웹은 `ApiServices.ontology_versions`. `OntologySource`·`RegistryContext`는 그대로 | 원칙 2(노드는 고정 버전 스냅샷만 본다), CR-003 `OntologyHistory`·`ProposalDeps` 선례, 원칙 9(라우트가 드라이버를 쓰지 않음). 상태(캐시·세마포어)는 조립된 객체가 갖고 뷰 함수는 순수하게 둔다 | `OntologySource` 확장, 라우트에서 `ctx.neo4j`, 뷰 모듈 전역 캐시 |
| V3 | **목록·메타데이터는 `snapshot`을 참조하지 않는 고정 쿼리**(`VERSION_LIST`·`VERSION_META`·`VERSION_PREVIOUS`). 쿼리 문자열에 `snapshot`이 없음을 정적 테스트로 고정 | 참조하지 않는 속성은 결과로 전송·역직렬화되지 않는다(저장소 안에서 읽는지는 Neo4j 내부 구현이라 보장하지 않는다, db 사소). 목록이 `ALL_VERSION_SNAPSHOTS`의 비용을 갖지 않게 한다 | 목록에 개수를 넣으려고 스냅샷을 읽음, sync가 개수를 별도 속성으로 기록(모델 변경) |
| V4 | **목록은 한 문장**: semver 내림차순(`split`·`toInteger`, 동률은 끝에 `v.version DESC`) → `collect` → `size(rows) AS total`, `rows[$offset..$end]`. 행은 `limit + 1`개까지이고 마지막 행은 `previous_version` 계산에만 쓴다 | Neo4j는 read committed라 두 문장이면 sync 사이에 개수와 행이 어긋날 수 있다(db D2). 한 문장이면 같은 시점이다. 문자열 순은 "0.10.0" < "0.9.0"이고, sync가 낮은 버전을 거부해 semver 순 = 반영 순이다. `"1.2.3"`과 `"01.2.3"`처럼 키가 같거나 semver가 아닌 노드(키 null)에도 순서가 결정적이다(db R2). `:OntologyVersion` 수는 sync 횟수뿐이라 메타데이터 전체 `collect`는 작다 | `VERSION_COUNT` + `SKIP/LIMIT` 두 문장(불일치), `applied_at` 순(시계, 데모 null), Python 정렬 |
| V5 | **`previous_version`은 서버가 준다.** semver로 바로 아래에 기록된 버전이다. 목록은 다음 행으로, 상세는 `VERSION_PREVIOUS`(메타데이터가 있을 때만)로 | 화면에서 판단하지 않는다. 같은 정렬이라 값이 같다. 버전은 불변이고 새 버전은 늘 위에 붙는다 | 화면이 목록 순서로 추정 |
| V6 | **스냅샷 적재는 키별**(`(version, hash)`). `SnapshotCache`는 상한 있는 LRU(`snapshot_cache_size`)와 **진행 중 `Future` 표**와 **실패 음성 캐시**(`snapshot_failure_ttl_seconds` 동안 같은 키의 같은 실패를 바로 돌려준다. 크기는 LRU와 같은 상한)를 갖는다. 미스를 처음 낸 스레드가 잠금 없이 적재하고, 같은 키의 다른 스레드는 그 `Future`를 `snapshot_wait_seconds`까지 기다린다. 넘으면 `SnapshotBusy` → 503 `ONTOLOGY_BUSY`. **잠금 순서**: 맵 잠금 하나만 있고 짧게 잡는다(표 조회·등록·삭제). 맵 잠금을 잡은 채 적재·`Future` 대기·세마포어 획득을 하지 않는다 | 전역 적재 잠금은 큰 스냅샷 미스 하나가 다른 키의 미스까지 막고 스레드 풀을 고갈시킨다(db D3). 같은 키는 한 번만 역직렬화한다. 실패를 캐시하지 않으면 읽을 수 없는 스냅샷 요청마다 역직렬화를 다시 한다. TTL이 짧아 운영자가 고치면 곧 읽힌다. 대기 시한이 있어야 스레드가 무기한 묶이지 않는다. 해시가 키에 있어 DB 초기화 뒤 같은 번호의 다른 내용이 섞이지 않는다 | 전역 적재 잠금(v1), `functools.lru_cache`, 실패 영구 캐시 |
| V7 | **무결성 확인**: 적재할 때 스냅샷의 `version`·`hash`가 메타데이터와 같고 `content_hash(content())`가 `hash`와 같은지 본다. 실패는 `SnapshotUnreadable(reason)`(`parse_failed`·`hash_mismatch`). **A-20은 200** + `snapshot_problem`(개수 null), **A-21·A-22는 409 `SNAPSHOT_UNREADABLE`** | `extra="forbid"`라 컴파일 형식이 바뀌면 옛 스냅샷을 못 읽을 수 있다. 기본값으로 읽히더라도 해시가 달라지면 비교가 가짜 변경을 보인다. CR-002 `PAYLOAD_OUTDATED`처럼 운영자 조치로만 풀리므로 409이고, 메타데이터는 볼 수 있어야 하므로 상세는 200 | 500, 그 자리에서 재컴파일 |
| V8 | **비교는 `diff_compiled`를 그대로 쓰고 `Change`에 구조 필드를 더한다.** `Change.section`·`code`·`field`의 기본값은 None이고, `Diff.add`는 `section`·`code`·`field`를 **기본값 없는 키워드 인자**로 받는다(호출부가 빠뜨리면 TypeError). 특수 행은 `field`를 구별한다: 리프→비리프는 `leaf_to_branch`, 블로킹 집합 변경은 `blocking_set`(같은 클래스의 일반 필드 행 `leaf`·`key_properties`와 다른 행). `target` 문자열·`describe()`·수준 판정은 바꾸지 않는다 | `target` 파싱은 형태마다 규칙이 생긴다. 기본값 `"version"`은 빠뜨린 호출을 조용히 잘못 분류한다(25 R2). 같은 code·field 두 행(수준만 다름)은 화면에서 구별되지 않는다(25 D2). `Change`는 `Diff.add` 한 곳에서만 만들어진다. 제안 검사(`check.py:352-358`, `apply.py:560-565`)는 `target`·`kind`만 본다 | `target` 파싱 함수, 특수 행을 일반 행에 합침(판정 변경) |
| V9 | **중첩 dict 펼치기 `diff.expand_nested(changes)`**: `kind="changed"`이고 전후 값이 모두 dict면 잎 경로로 나눈다. 새 `field`는 부모 `field`가 있으면 `"{부모}.{키}"`, None이면(`severity_defaults`) 키만이다. `target`은 `"{부모 target}.{키}"`. 한쪽에만 있는 키는 `added`·`removed`이고, 수준은 부모 것을 물려받는다. 목록 값은 나누지 않는다. API만 쓴다 | `CompiledClass.properties`·`declared`는 dict라 제약 하나가 바뀌어도 dict 전체가 나온다. 표시 변환이고 판정은 그대로다. 부모 None을 그대로 이으면 `"None.x"`가 된다(25 D1) | 화면에서 JSON 비교, `diff_compiled`를 잎 단위로 바꿈(제안 검사의 판정 단위가 바뀐다) |
| V10 | **값은 정규 JSON 문자열**(`before_json`·`after_json`, `json.dumps(sort_keys=True, ensure_ascii=False, separators=(",", ":"))`). `None`은 '그쪽에 없음', `"null"`은 JSON null. 최상위 항목의 추가·삭제는 둘 다 `None`(내용은 A-21) | TS 타입이 `string`이라 화면이 형식을 추측하지 않는다. 기계가 다시 읽을 수 있다. 없음과 null을 구분한다(원칙 4) | `Any`, 표시 문자열만, 추가된 항목 전체 JSON |
| V11 | **응답 상한** `max_diff_changes`. 펼친 뒤 상한을 넘으면 앞에서부터 담고 `truncated`, `total_changes`는 전체 수. **절별 개수는 상한 전 전체에서 엔티티(코드) 단위** | 응답이 유한하고 요약은 잘리지 않는다 | 상한 없음, 비교 결과 페이지 |
| V12 | **판정은 서버가 한다**: `required_bump = Diff.level`(sync와 같은 뜻, 표기 절 제외), `actual_bump = bump_of`, `content_equal = (base.hash == target.hash)`, `bump_sufficient = diff.bump_sufficient(required, actual, same_hash=content_equal)`. `bump_sufficient`는 `same_hash`면 참, 아니면 `actual`이 `lower`·`none`이면 거짓, 그 밖에는 `RANK[actual] ≥ RANK[required]`. `Report.problems`(`loader.py:64-78`)의 버전 판정과 모든 조합에서 같음을 표 테스트로 고정 | 화면에서 판단하지 않는다. v1의 `("none","none") → 참`은 `Report.problems`(내용이 바뀌었는데 버전이 그대로면 거부)와 달랐다(25 D3). 해시가 같으면 sync는 아무것도 하지 않으므로 참이다 | 화면에서 RANK 비교 |
| V13 | **제안 연결**: `ProposalStore.list({"applied"})` 한 번. 각 행에 **`introduced: bool \| None`**을 둔다. 대상 스냅샷(버전 V, 또는 구간의 위 버전)의 코드 집합에 `new_codes`가 모두 있고 기준 스냅샷(V의 `previous_version`, 또는 구간의 아래 버전)의 코드 집합과 겹치지 않으면 참이다. 기준 버전이 없으면 '대상에 모두 있음'만 본다. 필요한 스냅샷을 읽을 수 없으면 None. 목록에 넣는 조건: A-20은 `applied_version == V`이거나 `introduced`가 참, A-22는 `applied_version`이 `(아래, 위]` 안이거나 `introduced`가 참. `applied_version`이 semver가 아니면 그 행은 건너뛰고 경고 로그. `review_no`는 `OpsRepo.documents_by_ids(제안들의 doc_id)` 한 번 | 단독 mark-synced·reconcile 검사 9는 그때의 현재 버전을 기록하므로, 늦게 표시된 제안이 뒤 버전에 붙는다(25 R1). 코드 집합이 '실제로 그 버전에서 처음 생겼는가'를 정한다. 기록값과 판정을 둘 다 보여 주면 어긋남이 드러난다. 비semver 기록에서 `version_key`가 ValueError로 500이 나지 않게 한다(db R4). 검토 건마다 조회하는 N+1을 없앤다(db 사소). 운영 DB 스키마·Protocol을 바꾸지 않는다 | `applied_version`만(늦은 표시가 틀린 버전에 붙음), `ProposalStore`에 버전별 조회 추가, `get_review_task` 반복 |
| V14 | **스키마 열람(A-21)은 구조화한 한 응답**이다: 클래스(유효 제약 `SchemaEffectivePropertyView`, 핵심 속성 `SchemaKeyPropertyView`, 구분 속성 두 종류, `sibling_markers`, 규칙, 표기, 원본 제약 `declared_json`), 속성(`assume_unit`, `value_patterns_json`, 표기), 개념(표기), 규칙(`spec_json`), 단위, 표기 절(`TermEntry`), 등급 기본값. 정렬은 서버가 정한다(클래스는 루트부터 깊이 우선과 `depth`). 페이지는 없다 | 비교(A-22)에 나오는 필드는 스키마에서도 볼 수 있어야 '무엇이 바뀌었는지' 읽을 수 있다(25 R3). 화면은 받은 순서대로 들여쓰기만 한다 | v1의 문자열 목록(blocking·weight·tolerance·제약이 빠짐), 절별 페이지(지금 규모에서 과함, 9절) |
| V15 | **데모 백엔드는 `MemoryOntologyCatalog`**(`FileOntologySource.compiled` 한 버전, `current=true`, git·applied 필드 null, `compiler_version = COMPILER_VERSION`). 여러 버전은 테스트에서 넣는다 | 데모는 원본 디렉터리 하나 = 버전 하나다. `InMemoryProductRepo`처럼 운영 코드의 메모리 구현이다(원칙 9) | 데모에서 메뉴 숨김, `data/`에 버전 사본 |
| V16 | **웹 메뉴**: 사이드바에 새 구역 '온톨로지'와 항목 '스키마 버전'(`history`, `/ontology/versions`). 배지 없음. 다른 CR이 같은 구역이나 사이드바 목록을 고치면 C0·머지 순서로 맞춘다(8절 겹침) | 기준 정보는 파이프라인 단계가 아니다. DESIGN.md '왼쪽 레일 = 전역 모듈'과 맞다. 배지는 3초 폴링을 늘린다 | `NAV` 끝에 추가, 부품 목록 하위 |
| V17 | **입력 검사**: 경로 버전은 `VERSION_PATH_PATTERN = r"^(0\|[1-9][0-9]{0,8})(\.(0\|[1-9][0-9]{0,8})){2}$"`(ASCII, 부분마다 9자리 이하, 앞자리 0 없음, 최대 29자)을 FastAPI `Path(pattern=…)`로 걸고 어긋나면 422 `INVALID_REQUEST`. `size`는 1~`max_page_size`(생략하면 `default_page_size`). `page ≥ 1`이고 위 상한은 없다. 오프셋은 `min((page-1)*size, SLICE_BOUND)`(`SLICE_BOUND = 2**62`, Neo4j 정수 안의 경계)로 자르므로 큰 `page`는 오류 없이 빈 페이지 | `\d+`는 자릿수 무제한·유니코드 숫자를 받아 int64를 넘으면 바인딩에서 500이 난다(db D1). 9자리 셋이면 `version_key`가 늘 int64 안이다. 앞자리 0 버전(`01.2.3`, 원본 SEMVER는 허용)은 경로로 열 수 없다(6절). 2**62는 운영 임계값이 아니라 저장소 정수 범위의 경계다 | `\d+` + max_length(v1), `page` 상한 설정값 |
| V18 | **API 번호 A-19~A-22는 가번호**이고 슈퍼바이저가 묶음 전체에서 다시 매긴다. 새 오류 코드: `ONTOLOGY_VERSION_NOT_FOUND`(404), `SNAPSHOT_UNREADABLE`(409), `ONTOLOGY_BUSY`(503) | PRD #web-api의 마지막 번호가 A-18이다 | |
| V19 | **쓰기가 없다**: `Neo4jOntologyCatalog`는 `Neo4jClient.read`만 부른다. 새 쿼리 상수에는 쓰기 키워드(`MERGE`·`CREATE`·`SET`·`DELETE`·`DETACH`·`REMOVE`·`CALL`·`LOAD CSV`·`FOREACH`)가 없다. 웹 API 파일은 `registry.ontology.loader`를 import하지 않는다. 셋 다 정적 테스트로 고정한다 | 원칙 2를 구조로 보장한다(db 사소) | 코드 검토만 |
| V20 | **새 파일로 나눈다**: `api/ontology_views.py`(변환), `api/routes_ontology.py`(라우트), `ontology/catalog.py`, `ontology/compare.py`. `views.py`·`routes_parts.py`는 고치지 않는다 | 다른 CR과의 `views.py` 충돌을 피한다. 라우트는 얇게 둔다 | `views.py`에 추가 |
| V21 | **체크포인터를 읽지 않는다.** 새 경로는 카탈로그·비교 서비스·운영 DB(`ProposalStore`·`documents_by_ids`)만 읽고 실행기를 부르지 않는다 | CLAUDE.md '하지 말 것'. 테스트는 쓰면 실패하는 `runner` 대역으로 고정한다 | |
| V22 | **CLI는 바꾸지 않는다** | 이슈는 웹 열람이다. 후속 CLI는 같은 카탈로그·비교 서비스를 부르면 된다 | 이번에 CLI 추가 |
| V23 | **표기 절은 비교 서비스에서만 만든다**: `compare.term_changes(base, target)`가 최상위 `terms`(`norm` 키, `TermEntry.text`·`targets`)의 추가·삭제·변경을 `section="term"`, 수준 `patch`로 만든다(`Diff.add`를 쓴다). `required_bump`에는 넣지 않는다(sync 기준과 같은 값). 변경 0건인데 `content_equal=false`면 화면이 '비교 항목에 나타나지 않는 차이가 있다(컴파일러 형식 차이일 수 있다)'를 보인다 | `TermEntry.text`만 바뀐 버전은 해시가 다른데 v1 비교가 '같다'는 거짓 결과를 냈다(25 D3). `diff_compiled`를 바꾸면 sync·제안 검사 판정이 바뀐다. 표기 변화는 PRD 10.2절 기준으로 patch다 | `diff_compiled`에 표기 비교 추가(판정 변경), 표기 절을 `required_bump`에 포함(sync와 다른 값) |
| V24 | **비교 서비스 `VersionComparer`**: `(base_hash, target_hash)` 키의 결과 LRU(`diff_cache_size`)와 동시 비교 세마포어(`max_concurrent_diffs`, `diff_wait_seconds`를 넘기면 503 `ONTOLOGY_BUSY`). 캐시하는 것은 스냅샷만으로 정해지는 부분(펼친 변경·절별 개수·`required_bump`·전체 수, 상한 적용 뒤)이고, 메타데이터·제안·`actual_bump` 등은 요청마다 붙인다. 순서: 메타데이터 → 스냅샷 둘(V6, 세마포어 밖) → 결과 캐시 확인 → 세마포어 → 계산 → 캐시 | `max_diff_changes`는 응답만 막고 계산은 매번 전체다(db R1). 같은 비교를 여럿이 열면 한 번만 계산한다. 세마포어가 CPU를 상한 안에 둔다. 스냅샷 대기를 세마포어 밖에 두어 세마포어가 I/O 대기로 묶이지 않는다. 같은 키의 동시 첫 계산은 세마포어 수 안에서 중복될 수 있다(허용, 6절) | 둘 중 하나만, 비교 결과 전체(메타데이터·제안 포함) 캐시(오래된 값이 남는다) |
| V25 | **파이프라인 캐시(`Neo4jOntologySource._cache`)를 빌려 쓰지 않는다.** 현재 버전이 두 캐시에 겹칠 수 있음을 받아들이고, 메모리는 상한(`snapshot_cache_size`·`diff_cache_size`)과 9절 추정치로 관리한다 | 빌려 쓰면 열람이 파이프라인 객체의 내부 표에 기대게 되고(결합), 상한 없는 캐시가 열람으로 커진다(db R3) | 파이프라인 캐시 공유 |
| V26 | **`applied_at`은 Python에서 바꾼다**: Neo4j `DateTime`을 UTC로 바꿔 `isoformat(timespec="seconds")`(`2026-11-01T10:00:00+00:00`). 쿼리는 `v.applied_at`을 그대로 돌려준다 | 운영 DB의 다른 시각 필드와 같은 형식이다. Cypher `toString(datetime)`은 나노초·`Z` 꼴이라 형식이 갈린다(db·25 사소). 형식을 테스트로 고정한다 | Cypher `toString` |
| V27 | **요청마다 읽는 스냅샷 수**: A-20은 V와 V의 `previous_version` 스냅샷(제안 `introduced`용)을, A-22는 두 스냅샷을 읽는다. 기본 `snapshot_cache_size` 4는 둘을 동시에 담고 앞뒤 비교를 오갈 여유를 둔 값이다 | V13이 이전 버전 스냅샷을 요구한다. 이전 버전을 읽을 수 없어도 A-20은 200이다(`introduced` null) | |

---

## 4. 계약·API·저장소 변경

### 4.1 계약 변경(contracts.py, C0에서 반영) — C0 코드 조각

새 Literal과 응답 모델만 더한다. 기존 모델의 필드는 바꾸지 않는다. `RESPONSE_MODELS`에 `OntologyVersionPage`·`OntologyVersionView`·`OntologySchemaView`·`OntologyDiffView`를 더한다(요청 모델은 없다. 모두 GET).

```python
# ---------------------------------------------------------------- 온톨로지 버전 열람(CR-007, A-19~A-22 가번호)
# 올림 수준. diff.BumpLevel과 같다(get_args 비교 테스트)
OntologyBump = Literal["none", "patch", "minor", "major"]
OntologyBumpActual = Literal["none", "patch", "minor", "major", "lower"]  # diff.bump_of의 반환값
OntologyChangeLevel = Literal["patch", "minor", "major"]  # 변경 한 건의 수준(none은 없다)
OntologyChangeKind = Literal["added", "removed", "changed"]
# diff.DiffSection + 비교 서비스의 표기 절 "term"(get_args 비교 테스트: diff.DiffSection의 값 + ("term",))
OntologyDiffSection = Literal["class", "property", "concept", "unit", "rule", "severity_defaults", "version", "term"]
# catalog.UnreadableReason과 같다(get_args 비교 테스트)
SnapshotProblem = Literal["parse_failed", "hash_mismatch"]
TermTargetType = Literal["class", "concept", "property"]  # compiled.TermTarget.type과 같다(get_args 비교 테스트)


class OntologyVersionSummary(ContractModel):
    """A-19 목록 한 줄, A-20·A-22의 버전 머리. :OntologyVersion의 메타데이터만이다(스냅샷을 읽지 않는다)."""

    version: str
    hash: str                       # "sha256:…" 컴파일 결과의 정규 해시
    current: bool                   # 지금 파이프라인이 새 검토 건에 고정하는 버전
    applied_at: str | None          # sync 시각. UTC 초 단위 ISO 8601("2026-11-01T10:00:00+00:00"). 데모는 null
    applied_by: str | None          # sync한 사람(OS 사용자). 데모는 null
    git_commit: str | None          # sync할 때의 원본 커밋. 데모는 null
    git_dirty: bool | None          # --allow-dirty sync면 true(dev 전용). 데모는 null
    compiler_version: str | None    # 스냅샷을 만든 컴파일러 형식. 데모는 현재 COMPILER_VERSION
    previous_version: str | None    # semver로 바로 아래에 기록된 버전. 가장 낮은 버전이면 null


class OntologyVersionPage(Page[OntologyVersionSummary]):
    """A-19. semver 내림차순(동률은 버전 문자열 내림차순)."""


class OntologyCounts(ContractModel):
    classes: int
    leaf_classes: int
    properties: int
    concepts: int
    schemes: int    # diff.codes_of(snapshot).schemes
    units: int
    rules: int
    terms: int      # 정규화한 표기 수(CompiledOntology.terms)


class VersionProposalRef(ContractModel):
    """그 버전(또는 비교 구간)에 연결된 CR-003 제안(운영 DB ontology_proposal, status=applied). V13."""

    proposal_id: str
    review_id: str
    review_no: str | None           # 운영 DB에 문서·검토 건이 없으면 null
    target_class: str | None
    new_codes: list[str]            # "Class:HexNut" 형식(ProposalRecord.new_codes)
    decided_by: str | None
    applied_version: str            # 운영 DB 기록값(mark-synced가 표시할 때의 현재 버전)
    introduced: bool | None         # 이 버전(구간)에서 new_codes가 처음 생겼는가. 스냅샷을 읽을 수 없으면 null


class OntologyVersionView(ContractModel):
    """A-20. 버전 하나의 요약. 스냅샷을 읽을 수 없으면 counts=null이고 snapshot_problem에 이유가 있다(V7)."""

    summary: OntologyVersionSummary
    counts: OntologyCounts | None
    snapshot_problem: SnapshotProblem | None
    current_compiler_version: str   # 이 서버의 COMPILER_VERSION
    proposals: list[VersionProposalRef]   # V13 조건. proposal_id순


class SchemaEffectivePropertyView(ContractModel):
    """클래스의 유효 속성 하나(조상 경로를 따라 병합한 제약, CompiledClass.properties)."""

    prop_key: str
    required: bool
    min: float | None
    max: float | None
    severity: dict[str, Level]      # 이슈 코드 → 등급


class SchemaKeyPropertyView(ContractModel):
    """상속된 핵심 식별 속성(CompiledClass.key_properties, part_label 순서)."""

    prop: str
    blocking: bool
    weight: float
    tolerance: float | None
    tolerance_type: Literal["absolute", "relative"] | None


class SchemaClassView(ContractModel):
    code: str
    label: str                      # 라벨 ko, 없으면 코드(CompiledOntology.class_info와 같은 규칙)
    label_en: str | None
    parent: str | None
    depth: int                      # 루트 0. 화면은 이 값으로 들여쓴다
    leaf: bool
    family_root: str | None
    definition: str
    properties: list[SchemaEffectivePropertyView]  # 키순
    key_properties: list[SchemaKeyPropertyView]
    distinguishing: list[str]       # 조상 경로의 구분 속성 합
    own_distinguishing: list[str]   # 이 클래스에 적힌 구분 속성
    sibling_markers: list[str]
    rules: list[str]
    terms: list[str]                # 정규화한 표기
    declared_json: str              # 원본에 적힌 제약 그대로(CompiledClass.declared)의 정규 JSON


class SchemaPropertyView(ContractModel):
    key: str
    label: str                      # 라벨 ko, 없으면 키
    label_en: str | None
    datatype: Datatype
    canonical_unit: str | None
    assume_unit: bool
    scheme: str | None
    pattern: str | None
    value_patterns_json: str        # 값 형식 변환(CompiledProperty.value_patterns)의 정규 JSON
    terms: list[str]


class SchemaConceptView(ContractModel):
    code: str
    scheme: str
    pref_label: str
    broader: str | None
    selectable: bool
    is_none: bool
    terms: list[str]


class SchemaRuleView(ContractModel):
    rule_id: str
    type: str
    applies_to: str
    severity: Level
    message: str
    spec_json: str                  # 유형별 필드(CompiledRule.spec)의 정규 JSON


class SchemaUnitView(ContractModel):
    key: str                        # normalize_term(unit). 비교의 code와 같다
    unit: str                       # 원래 표기
    dimension: str
    canonical_unit: str
    factor: float


class SchemaTermTargetView(ContractModel):
    type: TermTargetType
    code: str


class SchemaTermView(ContractModel):
    norm: str                       # normalize_term(표기). 비교 표기 절의 code와 같다
    text: str                       # 대표 원문 표기
    targets: list[SchemaTermTargetView]


class OntologySchemaView(ContractModel):
    """A-21. 버전 하나의 스키마 전체(읽기 전용). 순서는 서버가 정한다(V14)."""

    version: str
    hash: str
    severity_defaults: dict[str, Level]
    classes: list[SchemaClassView]        # 루트부터 깊이 우선, 형제는 코드순
    properties: list[SchemaPropertyView]  # 키순
    concepts: list[SchemaConceptView]     # (scheme, code)순
    rules: list[SchemaRuleView]           # id순
    units: list[SchemaUnitView]           # 키순
    terms: list[SchemaTermView]           # norm순


class OntologyChangeView(ContractModel):
    """비교 결과 한 건. diff.diff_compiled + compare.term_changes + diff.expand_nested(V8·V9·V23)."""

    section: OntologyDiffSection
    code: str | None                # 클래스·속성·개념 코드, 단위 키, 규칙 id, 표기 norm. severity_defaults는 null
    field: str | None               # 바뀐 필드 경로("label", "properties.length.max", "leaf_to_branch",
                                    # "blocking_set"). 최상위 추가·삭제는 null
    kind: OntologyChangeKind
    level: OntologyChangeLevel
    target: str                     # diff.Change.target 원문. CLI 출력과 같은 꼴
    before_json: str | None         # 정규 JSON. None은 '그쪽에 없음', "null"은 JSON null(V10)
    after_json: str | None


class OntologyDiffSectionCount(ContractModel):
    """절별 개수. 상한 전 전체에서 엔티티(코드) 단위로 센다(V11)."""

    section: OntologyDiffSection
    added: int
    removed: int
    changed: int


class OntologyDiffView(ContractModel):
    """A-22. base → target 비교. 방향은 자유이고 같은 버전이면 변경이 없다(V12)."""

    base: OntologyVersionSummary
    target: OntologyVersionSummary
    content_equal: bool                 # 두 해시가 같다
    required_bump: OntologyBump         # Diff.level(sync 기준, 표기 절 제외)
    actual_bump: OntologyBumpActual     # diff.bump_of(base, target)
    bump_sufficient: bool               # diff.bump_sufficient(required, actual, same_hash=content_equal)
    compiler_mismatch: bool             # 두 스냅샷의 compiler_version이 다르다
    total_changes: int                  # 펼친 뒤 전체 변경 수(표기 절 포함)
    truncated: bool                     # total_changes > settings.ontology_versions.max_diff_changes
    sections: list[OntologyDiffSectionCount]  # 변경이 있는 절만, OntologyDiffSection 순서
    changes: list[OntologyChangeView]   # diff_compiled 순서 뒤 표기 절, 상한까지
    proposals: list[VersionProposalRef] # V13 조건(구간 (아래, 위]). proposal_id순
```

**계약 예시**(`contract_examples.py`. 웹 테스트가 응답으로 쓴다)

| 이름 | 모델 | 내용 |
|---|---|---|
| `OntologyVersionPage.two_versions` | `OntologyVersionPage` | `0.4.0`(current, previous `0.3.0`) · `0.3.0`(previous null), total 2, page 1, size 20 |
| `OntologyVersionView.v0_4_0` | `OntologyVersionView` | 개수, 제안 1건(`HexNut`, `new_codes: ["Class:HexNut", "Class:Nut"]`, `applied_version: "0.4.0"`, `introduced: true`) |
| `OntologyVersionView.late_mark` | `OntologyVersionView` | `0.4.0` 상세에 `applied_version: "0.5.0"`, `introduced: true`인 제안(늦게 표시된 경우) |
| `OntologyVersionView.unreadable` | `OntologyVersionView` | `counts: null`, `snapshot_problem: "parse_failed"`, `compiler_version: "0"`, `current_compiler_version: "1"`, 제안의 `introduced: null` |
| `OntologySchemaView.small` | `OntologySchemaView` | 손으로 쓴 작은 트리(`MechanicalPart` → `Bolt` → `HexBolt`), 유효 제약·핵심 속성·규칙 하나·표기 둘 |
| `OntologyDiffView.v0_3_0_to_v0_4_0` | `OntologyDiffView` | `Class:Nut`·`Class:HexNut` added, `Class:HexBolt.sibling_markers` changed, 표기 절 added 하나, `required_bump: "minor"`, `actual_bump: "minor"`, `bump_sufficient: true`, `content_equal: false`, 제안 1건 |
| `OntologyDiffView.hidden_difference` | `OntologyDiffView` | 변경 0건, `content_equal: false`, `compiler_mismatch: true` |
| `OntologyDiffView.truncated` | `OntologyDiffView` | `total_changes: 3`, `changes` 2건, `truncated: true` |

### 4.2 웹 API(PRD #web-api 표에 더할 행. A 번호는 가번호이고 슈퍼바이저가 묶음 전체에서 다시 매긴다)

모두 GET이고 읽기만 한다. 체크포인터·실행기를 쓰지 않는다. 오류 본문은 기존 형식이다. `api/errors.py`의 `ERROR_RESPONSES`에 503을 더한다.

| ID | 메서드 · 경로 | 하는 일 | 쓰는 것 | 응답 |
|---|---|---|---|---|
| A-19 | `GET /ontology/versions?page=&size=` | 버전 목록(메타데이터만, semver 내림차순, `previous_version` 포함). 버전이 없거나 페이지가 전체를 넘으면 빈 `items` | `OntologyCatalog.page` | 200 `OntologyVersionPage`, 422 `INVALID_REQUEST`(`page < 1`, `size`가 1~`max_page_size` 밖) |
| A-20 | `GET /ontology/versions/{version}` | 버전 하나의 요약과 연결 제안(V13) | `OntologyCatalog.get`·`snapshot`(V와 이전 버전), `ProposalStore.list`, `OpsRepo.documents_by_ids` | 200 `OntologyVersionView`, 404 `ONTOLOGY_VERSION_NOT_FOUND`(조회 사이에 사라진 경우 포함), 422, 503 `ONTOLOGY_BUSY` |
| A-21 | `GET /ontology/versions/{version}/schema` | 스키마 전체 | `OntologyCatalog.get`·`snapshot` | 200 `OntologySchemaView`, 404, 409 `SNAPSHOT_UNREADABLE`, 422, 503 |
| A-22 | `GET /ontology/versions/{base}/diff/{target}` | 두 버전 비교. 같은 버전이면 변경 0건 | `OntologyCatalog`, `VersionComparer`, `ProposalStore.list`, `OpsRepo.documents_by_ids` | 200 `OntologyDiffView`, 404(`details.version`에 없는 쪽), 409(먼저 읽은 쪽 `base`), 422, 503 |

- **검사 순서(A-20~A-22)**: 경로 형식(422) → `catalog.get`(없으면 404. A-22는 `base` 다음 `target`) → 스냅샷(A-21·A-22는 읽을 수 없으면 409, A-20은 200에 `snapshot_problem`. 메타데이터와 스냅샷 조회 사이에 노드가 사라지면 `VersionNotFound` → 404. 대기 시한이면 503) → (A-22) 결과 캐시 → 세마포어(시한이면 503) → 계산
- **오류 `details`**:
  - `ONTOLOGY_VERSION_NOT_FOUND`: `{version}`
  - `SNAPSHOT_UNREADABLE`: `{version, reason, compiler_version, current_compiler_version, git_commit}`. message는 고정 문장 "온톨로지 버전 {version}의 스냅샷을 이 서버가 읽을 수 없습니다. 관리자가 git 커밋 {git_commit}의 원본으로 확인해야 합니다". 예외 원문은 로그에만 남긴다
  - `ONTOLOGY_BUSY`: `{retry_after_seconds}`(해당 대기 설정값). message는 "온톨로지 버전을 읽는 요청이 많습니다. 잠시 뒤 다시 시도하세요". 응답 머리 `Retry-After`도 같은 값
- **라우트(`routes_ontology.py`)**는 `size` 기본값·상한 검사(설정값) → `ontology_views` 함수 호출 → 예외(`VersionNotFound`·`SnapshotUnreadable`·`SnapshotBusy`·`ComparisonBusy`)를 `ApiException`으로 바꾸는 일만 한다
- `app.py`의 `include_router` 목록에 `routes_ontology`를 더한다

### 4.3 도메인 코드

**`ontology/diff.py` 변경**(기존 판정은 그대로)

```python
DiffSection = Literal["class", "property", "concept", "unit", "rule", "severity_defaults", "version"]
TERM_SECTION = "term"  # compare.term_changes만 쓴다(diff_compiled는 만들지 않는다, V23)


@dataclass(frozen=True)
class Change:
    level: BumpLevel
    kind: Literal["added", "removed", "changed"]
    target: str  # 그대로 둔다. 제안 검사가 이 문자열을 본다
    before: Any = None
    after: Any = None
    section: str | None = None       # DiffSection 또는 TERM_SECTION. Diff.add가 늘 채운다(V8)
    code: str | None = None
    field: str | None = None         # "label", "leaf_to_branch", "blocking_set", 펼친 뒤 "properties.length.max"
    before_present: bool = True      # 최상위 추가·삭제와 펼친 한쪽 키는 False(V10)
    after_present: bool = True


class Diff:
    def add(self, level: BumpLevel, kind: ..., target: str, before: Any = None, after: Any = None, *,
            section: str, code: str | None, field: str | None,
            before_present: bool = True, after_present: bool = True) -> None: ...
```

- 호출부 여섯 곳(`_diff_section` 추가·삭제, `_diff_fields`, 리프→비리프, 블로킹, `severity_defaults`, `OntologyVersion`)이 세 값을 넘긴다. 최상위 추가·삭제는 `before_present=False, after_present=False`. 리프→비리프는 `field="leaf_to_branch"`, 블로킹은 `field="blocking_set"`(`target`은 지금 그대로 `Class:X.leaf(리프→비리프)`·`Class:X.blocking`)
- `expand_nested(changes: Iterable[Change]) -> list[Change]`: V9. 순서는 입력 순서 안에서 키순
- `version_key(text: str) -> tuple[int, int, int]`: 지금의 `_version`을 공개 이름으로 바꾼다(`bump_of`가 같은 함수를 쓴다). semver가 아니면 ValueError
- `bump_sufficient(required: BumpLevel, actual: BumpLevel | Literal["lower"], *, same_hash: bool) -> bool`: V12

**새 `ontology/catalog.py`**

```python
"""온톨로지 버전 목록·메타데이터·스냅샷 읽기(CR-007 V2·V6·V7). 읽기만 한다(정적 테스트로 고정).

- OntologyCatalog: 웹 API가 주입받는 Protocol. 노드가 보는 OntologySource는 넓히지 않는다(원칙 2)
- Neo4jOntologyCatalog: 운영. 메타데이터는 snapshot을 참조하지 않는 한 문장, 스냅샷은 SnapshotCache
- MemoryOntologyCatalog: 데모(FileOntologySource 한 버전)와 테스트(여러 버전)
잠금 순서: SnapshotCache의 맵 잠금 하나뿐이고 짧게 잡는다. 잡은 채 적재·Future 대기를 하지 않는다.
"""

VERSION_PATH_PATTERN = r"^(0|[1-9][0-9]{0,8})(\.(0|[1-9][0-9]{0,8})){2}$"  # V17. ASCII, 부분마다 9자리 이하
SLICE_BOUND = 2**62  # 목록 조각 오프셋의 경계(Neo4j 정수 범위 안). 운영 임계값이 아니다
UnreadableReason = Literal["parse_failed", "hash_mismatch"]


@dataclass(frozen=True)
class VersionMeta:
    version: str
    hash: str
    current: bool
    applied_at: str | None      # UTC 초 단위 ISO(V26)
    applied_by: str | None
    git_commit: str | None
    git_dirty: bool | None
    compiler_version: str | None
    previous_version: str | None


class VersionNotFound(LookupError): ...           # version
class SnapshotUnreadable(Exception): ...          # meta, reason, detail(로그 전용)
class SnapshotBusy(Exception): ...                # 같은 키 적재를 기다리다 시한을 넘음. wait_seconds


class OntologyCatalog(Protocol):
    def page(self, offset: int, limit: int) -> tuple[list[VersionMeta], int]:
        """semver 내림차순 [offset, offset+limit)와 전체 수. 한 문장에서 읽어 같은 시점이다. previous_version을 채운다."""
        ...

    def get(self, version: str) -> VersionMeta | None: ...

    def snapshot(self, meta: VersionMeta) -> CompiledOntology:
        """(version, hash) 키. 실패는 SnapshotUnreadable, 대기 시한은 SnapshotBusy, 그사이 사라짐은 VersionNotFound."""
        ...


def verify(meta: VersionMeta, value: str | CompiledOntology) -> CompiledOntology:
    """역직렬화(문자열이면) → version·hash 일치 → content_hash(content()) == hash. 실패는 SnapshotUnreadable."""


class SnapshotCache:
    """키별 적재(V6). 표 셋(맵 잠금 하나로 보호): 적재 완료 LRU, 진행 중 Future, 실패 음성 캐시(만료 시각).
    get_or_load 흐름:
      1. 맵 잠금: 완료 LRU 적중이면 순서를 갱신하고 반환 / 음성 캐시가 유효하면 그 실패를 다시 던짐 /
         진행 중이면 그 Future를 집음 / 아니면 새 Future를 등록하고 '내가 적재자'
      2. 잠금 밖: 적재자는 load()를 실행하고 결과(또는 예외)를 Future에 넣는다. 나머지는 future.result(wait_seconds)
         → 시한이면 SnapshotBusy(적재는 계속되고 다음 요청이 그 결과를 받는다)
      3. 맵 잠금: 적재자가 진행 중 표에서 빼고, 성공이면 LRU에 넣고(넘치면 가장 오래된 것을 내보냄),
         SnapshotUnreadable이면 음성 캐시에 (reason, 지금 + ttl)을 넣는다(상한 같음). 그 밖의 예외(연결 오류)는 캐시하지 않는다
    clock은 주입한다(기본 time.monotonic). TTL 테스트가 시간을 정한다."""

    def __init__(self, *, size: int, failure_ttl_seconds: float, wait_seconds: float,
                 clock: Callable[[], float] = time.monotonic) -> None: ...
    def get_or_load(self, key: tuple[str, str], load: Callable[[], CompiledOntology]) -> CompiledOntology: ...


class Neo4jOntologyCatalog:
    def __init__(self, client: Neo4jClient, cache: SnapshotCache) -> None: ...
    # page: client.read 한 번에 VERSION_LIST(offset, end = offset + limit + 1, 둘 다 SLICE_BOUND로 자름)
    # get: client.read 한 번에 VERSION_META. 행이 있을 때만 VERSION_PREVIOUS(version_key로 major·minor·patch)
    #   메타데이터의 version이 semver가 아니면(정상 sync로는 생기지 않음) VERSION_PREVIOUS를 부르지 않고 previous_version=None
    # snapshot: cache.get_or_load((v, hash), lambda: verify(meta, VERSION_SNAPSHOT 결과)). 행이 없으면 VersionNotFound
    # applied_at: neo4j DateTime → to_native() → astimezone(UTC).isoformat(timespec="seconds")


class MemoryOntologyCatalog:
    """버전 목록을 메모리에 둔다. 생성 때 verify를 한 번 부른다. current·메타데이터 필드는 생성자가 정한다."""

    def __init__(self, snapshots: Sequence[CompiledOntology], *, current: str,
                 metas: Mapping[str, Mapping[str, Any]] | None = None) -> None: ...
```

**새 `ontology/compare.py`**

```python
"""두 스냅샷 비교(CR-007 V12·V23·V24). 계산은 순수 함수, 상태(결과 LRU·세마포어)는 VersionComparer가 갖는다."""


@dataclass(frozen=True)
class ComparisonResult:
    """스냅샷 둘만으로 정해지는 부분. 캐시된다(메타데이터·제안·actual_bump는 요청마다 붙인다)."""

    required_bump: BumpLevel
    total_changes: int
    changes: tuple[Change, ...]                       # 펼친 뒤, max_changes까지
    sections: tuple[tuple[str, int, int, int], ...]   # (section, added, removed, changed), 엔티티 단위


class ComparisonBusy(Exception): ...  # 세마포어 대기 시한. wait_seconds


def term_changes(base: CompiledOntology, target: CompiledOntology) -> list[Change]:
    """최상위 terms의 추가·삭제·변경(text·targets). section="term", code=norm, 수준 patch. Diff.add로 만든다(V23)."""


def compare(base: CompiledOntology, target: CompiledOntology, *, max_changes: int) -> ComparisonResult:
    """diff_compiled → 절별 엔티티 개수(term 절 포함) → term_changes를 뒤에 붙임 → expand_nested → 상한."""


def introduced(new_codes: Iterable[str], target: CompiledOntology, base: CompiledOntology | None) -> bool:
    """new_codes ⊆ codes(target) 이고 (base가 없거나) new_codes ∩ codes(base) = ∅(V13). 코드는 CodeHistory.targets() 꼴."""


@dataclass(frozen=True)
class OntologyVersionDeps:
    """웹 API가 받는 묶음(V2). RegistryContext에는 넣지 않는다(노드가 쓰지 않는다)."""

    catalog: OntologyCatalog
    comparer: VersionComparer


class VersionComparer:
    def __init__(self, *, cache_size: int, max_concurrent: int, wait_seconds: float, max_changes: int) -> None: ...
    def compare(self, base: CompiledOntology, target: CompiledOntology) -> ComparisonResult:
        """(base.hash, target.hash) 결과 LRU(맵 잠금은 짧게) → threading.BoundedSemaphore.acquire(timeout=wait_seconds)
        실패면 ComparisonBusy → 계산 → LRU에 넣고 세마포어 해제(finally)."""
```

### 4.4 settings.yaml·config.py

```yaml
ontology_versions:              # 온톨로지 버전 열람(CR-007). 읽기 전용 웹 API의 상한. 처음 정한 값이고 운영하며 조정한다
  snapshot_cache_size: 4        # 역직렬화한 스냅샷을 웹 프로세스에 두는 개수(LRU). A-20은 V와 이전 버전, A-22는 둘
  snapshot_failure_ttl_seconds: 30  # 읽을 수 없는 스냅샷의 실패를 다시 역직렬화하지 않고 돌려주는 시간
  snapshot_wait_seconds: 10     # 같은 스냅샷을 다른 요청이 적재 중일 때 기다리는 시한. 넘으면 503
  default_page_size: 20         # A-19 size를 생략했을 때(A-08·A-11 기본값과 같음)
  max_page_size: 100            # A-19 size 상한
  max_diff_changes: 2000        # A-22 응답에 담는 변경 수 상한(펼친 뒤). 넘으면 truncated
  diff_cache_size: 8            # (base_hash, target_hash) 비교 결과 LRU
  max_concurrent_diffs: 2       # 동시에 계산하는 비교 수
  diff_wait_seconds: 10         # 비교 차례를 기다리는 시한. 넘으면 503
```

```python
class OntologyVersionsSettings(_Section):
    """온톨로지 버전 열람(CR-007 V6·V11·V17·V24). 범위는 스키마 검증 경계다."""

    snapshot_cache_size: int = Field(gt=0, strict=True)
    snapshot_failure_ttl_seconds: float = Field(gt=0)
    snapshot_wait_seconds: float = Field(gt=0)
    default_page_size: int = Field(gt=0, strict=True)
    max_page_size: int = Field(gt=0, strict=True)
    max_diff_changes: int = Field(gt=0, strict=True)
    diff_cache_size: int = Field(gt=0, strict=True)
    max_concurrent_diffs: int = Field(gt=0, strict=True)
    diff_wait_seconds: float = Field(gt=0)

    @model_validator(mode="after")
    def _page_range(self) -> OntologyVersionsSettings:
        if self.default_page_size > self.max_page_size:
            raise ValueError("ontology_versions.default_page_size가 max_page_size보다 크다")
        return self


class Settings(_Section):
    ...
    ontology_versions: OntologyVersionsSettings   # ontology_proposal 다음
```

값의 근거:
- 캐시 4: V27
- 실패 TTL 30초: 운영자가 고친 뒤 기다릴 만한 시간이면서 역직렬화 실패를 반복하지 않는 값
- 대기 10초: 큰 스냅샷의 역직렬화(9절 추정 수 초)보다 길고, 브라우저가 멈춘 것처럼 보이지 않는 한도
- 페이지 20·100: 기존 목록 API 관례와 한 화면에서 훑는 양
- 변경 2000건: 응답이 1MB 안팎
- 비교 결과 캐시 8: 결과 하나가 변경 2000건 이하라 여러 쌍을 두어도 메모리가 작다
- 동시 비교 2: uvicorn workers 1(PRD #runtime) 프로세스에서 다른 API 요청을 굶기지 않는 수

### 4.5 Neo4j 쿼리(`ontology/queries.py`에 더함. 그래프 모델 변경 없음)

모두 고정 문자열이고 값은 바인딩한다(원칙 12). `snapshot`과 쓰기 키워드가 없다(V3·V19, 정적 테스트).

```python
# ---- 버전 열람(CR-007 V3·V4·V5). 메타데이터만. snapshot을 참조하지 않는다. 쓰기 키워드가 없다(정적 테스트)
# 정렬은 semver(split·toInteger)이고, 동률·비semver(키 null)는 끝의 v.version으로 결정적이다
# 한 문장이라 total과 rows가 같은 시점이다(read committed에서 두 문장은 어긋날 수 있다)
VERSION_LIST = """
MATCH (v:OntologyVersion)
WITH v, [part IN split(v.version, '.') | toInteger(part)] AS key
ORDER BY key[0] DESC, key[1] DESC, key[2] DESC, v.version DESC
WITH collect({version: v.version, hash: v.hash, current: coalesce(v.current, false), applied_at: v.applied_at,
              applied_by: v.applied_by, git_commit: v.git_commit, git_dirty: v.git_dirty,
              compiler_version: v.compiler_version}) AS rows
RETURN size(rows) AS total, rows[$offset..$end] AS rows
"""
VERSION_META = """
MATCH (v:OntologyVersion {version: $version})
RETURN v.version AS version, v.hash AS hash, coalesce(v.current, false) AS current, v.applied_at AS applied_at,
       v.applied_by AS applied_by, v.git_commit AS git_commit, v.git_dirty AS git_dirty,
       v.compiler_version AS compiler_version
"""
VERSION_PREVIOUS = """
MATCH (v:OntologyVersion)
WITH v, [part IN split(v.version, '.') | toInteger(part)] AS key
WHERE key[0] < $major OR (key[0] = $major AND (key[1] < $minor OR (key[1] = $minor AND key[2] < $patch)))
RETURN v.version AS version
ORDER BY key[0] DESC, key[1] DESC, key[2] DESC, v.version DESC
LIMIT 1
"""
```

- 목록 조각의 범위를 벗어난 `$offset`은 빈 목록을 준다(Cypher 목록 조각은 범위 밖이어도 오류가 아니다)
- `VERSION_SNAPSHOT`(`queries.py:150`)은 그대로 쓴다
- 인덱스는 더하지 않는다. `:OntologyVersion`은 sync 횟수만큼만 있다. `version` 고유 제약이 `VERSION_META`를 받친다
- DECISIONS의 'sync가 모든 스냅샷을 읽는 비용'은 그대로 남는다. 이 CR의 경로는 `ALL_VERSION_SNAPSHOTS`를 부르지 않는다

### 4.6 운영 DB: 변경 없음

새 표·열·인덱스가 없다. `ontology_proposal`(`status` 인덱스)은 `ProposalStore.list`로, 검토 번호는 기존 `OpsRepo.documents_by_ids`로 읽는다.

### 4.7 조립(`context.py`·`api/deps.py`·`api/app.py`)

- `Backend.ontology_versions: OntologyVersionDeps`(필수)
  - 운영: `Neo4jOntologyCatalog(neo4j, SnapshotCache(...settings))`(같은 드라이버), `VersionComparer(...settings)`
  - 데모: `MemoryOntologyCatalog([ontology.compiled], current=ontology.compiled.version, metas={v: {"compiler_version": COMPILER_VERSION}})`, 같은 `VersionComparer`
- `ApiServices.ontology_versions: OntologyVersionDeps`(필수, 기본값 있는 `proposal_prompt_version`보다 앞). 수명 주기가 `backend.ontology_versions`를 넘긴다
- `RegistryContext`는 바꾸지 않는다
- `Backend`·`ApiServices`를 직접 만드는 테스트 대역은 인자를 넘긴다: `tests/api_util.py`, `tests/unit/test_demo_backend.py`, `tests/unit/test_cli_part_no_ops.py`, `tests/unit/test_mark_synced.py`, `tests/unit/test_proposal_cli.py`, `tests/integration/test_proposal_flow_neo4j.py`. 기대값은 바꾸지 않는다
- 다른 CR이 `Backend`·`ApiServices`에 필드를 더하면 같은 줄 근처라 C0·머지 순서로 맞춘다(8절)

### 4.8 화면 모델 변환(새 `api/ontology_views.py`)

순수 함수로 둔다(카탈로그·비교 서비스·저장소는 인자로 받는다). 판정은 `diff.py`·`compare.py`가 한다.

| 함수 | 하는 일 |
|---|---|
| `version_summary(meta)` | 필드를 그대로 옮긴다 |
| `version_page(catalog, page, size)` | `catalog.page(min((page-1)*size, SLICE_BOUND), size)` |
| `version_view(deps, meta, proposals, ops)` | V 스냅샷을 읽어 본다(실패면 `counts=None`·`snapshot_problem`) → 이전 버전 메타데이터·스냅샷을 읽어 본다(실패면 `introduced=None`) → `proposal_refs` |
| `schema_view(snapshot)` | V14 순서와 구조. JSON 필드는 `canonical_json` |
| `diff_view(deps, base_meta, target_meta, proposals, ops)` | 스냅샷 둘 → `comparer.compare` → 올림 셋·`content_equal`·`compiler_mismatch` → `change_view` → `proposal_refs`(구간의 아래·위는 `version_key`로 정한다) |
| `change_view(change)` | `before_json = canonical_json(change.before) if change.before_present else None`(after도 같다) |
| `proposal_refs(records, ops, *, in_range, target, base)` | `applied` 행 중 V13 조건에 맞는 것. `applied_version`이 semver가 아니면 경고 로그를 남기고 건너뛴다. `introduced`는 `compare.introduced`(스냅샷이 없으면 None). `review_no`는 `ops.documents_by_ids([r.doc_id …])` 한 번으로 `review_id → review_no`를 만든다. `proposal_id`순 |
| `canonical_json(value)` | `json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))` |

---

## 5. 화면 변경

디자인은 `web/docs/DESIGN.md`·tailwind 토큰·기존 `components/ui.tsx`만 쓴다. 새 UI 라이브러리는 없다. 화면은 서버 값만 그리고, 문자열(라벨·정의·메시지·JSON)은 텍스트 노드로만 그린다(`dangerouslySetInnerHTML` 금지. 제안에서 온 라벨은 LLM이 문서를 읽고 만든 문자열이다).

### 5.1 메뉴와 경로

- `Layout.tsx`: '파이프라인 모듈' 아래에 새 구역 '온톨로지'와 항목 `{ to: '/ontology/versions', icon: 'history', label: '스키마 버전', meta: 'READ' }`를 둔다. 머리말 경로 표시(`pageLabel`)가 이 항목도 찾게 한다. 다른 CR이 같은 구역을 쓰면 C0·머지 순서로 맞춘다
- `App.tsx`: `/ontology/versions`, `/ontology/versions/:version`, `/ontology/versions/:base/diff/:target`
- `client.ts`: `listOntologyVersions`(A-19), `getOntologyVersion`(A-20), `getOntologySchema`(A-21), `diffOntologyVersions`(A-22). 경로 조각은 `encodeURIComponent`로 감싼다. 503이면 기존 `ApiError`로 받아 서버 message를 보인다(자동 재시도는 없다)

### 5.2 목록(`pages/ontology/VersionsPage.tsx`)

- `PageHeader`(tag `ONTOLOGY`, 제목 '스키마 버전', 부제 'sync로 기록된 온톨로지 버전. 읽기 전용')
- 표 열:
  - 버전(mono). `current`면 ok 배지 '현재'
  - 반영 시각(`formatDate`, null이면 '-')
  - 반영자
  - git 커밋(앞 7자만 보이고 `title`에 전체)
  - 컴파일러
  - `git_dirty`면 review 배지 'dirty'
  - `previous_version`이 있으면 '이전과 비교' 링크
- 행의 버전을 누르면 상세로 간다
- 비교 막대: 기준·대상 선택 상자(이 페이지의 버전) + '비교'(둘 다 골라야 활성)
- 페이지 이동은 `total`·`page`·`size`로 한다
- 빈 목록 문구: "기록된 온톨로지 버전이 없습니다. 관리자가 `registry ontology sync`를 실행하면 생깁니다"

### 5.3 상세(`pages/ontology/VersionPage.tsx`)

- 머리: 버전, 해시(mono), 메타데이터 표, '이전 버전과 비교'(`previous_version`이 있을 때)
- `snapshot_problem`이 있으면 코드별 고정 문구와 컴파일러 두 값·git 커밋을 보이고, 개수·스키마 탭은 그리지 않는다
  - `parse_failed`: '이 서버의 컴파일러 형식으로 읽을 수 없는 스냅샷입니다'
  - `hash_mismatch`: '스냅샷 내용이 기록된 해시와 다릅니다'
- 개수 카드 여덟
- '이 버전에서 새 코드를 만든 제안':
  - 항목마다 제안 id, 목표 클래스, 새 코드 칩, 결정자, 검토 건 링크(`review_no`가 있을 때 `/review/{review_id}`), 기록 버전(`applied_version`)
  - 문구는 값별 표로 고른다: `introduced=false`면 review 배지 '기록 버전과 실제 도입 버전이 다름', `introduced=null`이면 '도입 버전 확인 불가', `applied_version`이 이 버전과 다르고 `introduced=true`면 '늦게 표시됨(기록 {applied_version})'
  - 비면 '연결된 제안 없음'
- 스키마 탭(처음 열 때 A-21을 부른다). 하위 탭은 클래스·속성·개념·규칙·단위·표기·등급 기본값
  - 클래스: 서버 순서대로 `depth`만큼 들여쓴다(BOM 트리 점선). 행을 펼치면 유효 제약 표(필수·최소·최대·등급), 핵심 속성 표(blocking·weight·tolerance), 구분 속성·`sibling_markers`·규칙·표기 칩, 원본 제약 `<pre>`
  - 속성·규칙: JSON 필드는 `<pre>` 텍스트
  - 각 탭에 글자 거르기 입력(표시 거르기)

### 5.4 비교(`pages/ontology/DiffPage.tsx`)

- 머리: `base → target`, 두 값을 맞바꾸는 버튼
- 판정 문구는 값별 표로 고른다:
  - `content_equal`: '두 버전의 내용이 같습니다'
  - 변경 0건이고 `content_equal=false`: '비교 항목에 나타나지 않는 차이가 있습니다(컴파일러 형식 차이일 수 있습니다)'
  - `bump_sufficient=false`: err 문구 '실제 올림이 필요한 수준보다 낮습니다'
  - `actual_bump="lower"`: '위 버전에서 아래 버전으로 보는 비교입니다'
  - `compiler_mismatch`: review 문구
- 올림 배지: 필요·실제
- 절 요약 칩(예: 클래스 +2 −0 ~5. 표기 절 포함). 칩·종류로 표시를 거른다
- 변경 표: 종류 배지(added ok, removed err, changed review), 수준 배지, 코드, 필드 경로, 전 → 후(`<pre>`, null이면 '-'). 행 `title`에 `target`
- `truncated`면: '변경 {total_changes}건 중 {changes.length}건만 보입니다'
- 구간의 제안: 상세와 같은 목록
- 404·409·503은 `ErrorBanner`(서버 message)

### 5.5 데모 백엔드

버전이 하나라 목록은 1행이고 비교 링크가 없다. 같은 버전 둘을 고르면 `content_equal` 문구가 나온다. 화면 분기는 없다.

---

## 6. 오류·경합·멱등·보안 검토

**오류**
- 버전 없음: 목록은 200 빈 목록, 상세·스키마·비교는 404. 메타데이터와 스냅샷 조회 사이에 노드가 사라져도 404다(A-20 포함)
- 스냅샷 읽기 실패: 상세는 200 + `snapshot_problem`, 스키마·비교는 409. 몰래 고치지 않는다. 실패는 `snapshot_failure_ttl_seconds` 동안만 음성 캐시되고, 연결 오류 같은 다른 예외는 캐시하지 않는다
- 적재·비교 대기 시한: 503 `ONTOLOGY_BUSY` + `Retry-After`. 시한이 지나도 적재·계산은 끝까지 가고 결과는 캐시된다(다음 요청이 받는다)
- Neo4j 연결 실패: 기존 경로와 같이 처리하지 않은 예외(500)다. 공통 503 고정 오류는 후속
- semver가 아닌 버전 노드(정상 sync로는 생기지 않는다):
  - 정렬 키가 null이라 내림차순 앞쪽에 오고, 순서는 끝의 `v.version`이 정한다
  - 목록에서는 이웃 행이 `previous_version`이 되지만, 상세는 `VERSION_PREVIOUS`를 부르지 않아 null이다. **두 값이 다를 수 있다**
  - 경로 정규식에 맞지 않으면 상세를 열 수 없다(422)
- 앞자리 0 버전(`01.2.3`, 원본 SEMVER가 허용): 정렬 키가 `1.2.3`과 같고 동률은 문자열이 정한다. ~~경로 정규식이 앞자리 0을 받지 않아 상세를 열 수 없다~~ → U2에서 경로 정규식을 `^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}$`(ASCII, 앞자리 0 허용)로 넓혀 열 수 있다(슈퍼바이저 결정, 문자열 그대로 `VERSION_META`에 바인딩)
- **부분이 10자리 이상인 버전**(원본 SEMVER는 허용): 경로 정규식이 받지 않아(422) 상세·스키마·비교를 열 수 없다. 목록(A-29)에는 나온다. 부분 9자리 이하라 `version_key`가 늘 int64 안이다. 원본 SEMVER를 좁히는 것은 `ontology/`·컴파일 규칙 변경이라 이 CR 밖이다(9절)
- 제안의 `applied_version`이 semver가 아님: 그 행을 건너뛰고 경고 로그를 남긴다(500이 나지 않는다)
- `current: true`가 둘 이상: 받은 대로 그린다

**경합**
- sync와 목록: 한 문장이라 `total`과 `rows`가 같은 시점이다. 새 버전은 맨 위에 붙고 기존 버전의 `previous_version`은 바뀌지 않는다
- sync와 상세·비교: 메타데이터는 매번 읽고, 스냅샷은 `(version, hash)` 키라 같은 번호의 다른 내용이 섞이지 않는다
- 스레드(FastAPI `def` 라우트는 스레드 풀에서 돈다):
  - 잠금은 `SnapshotCache`의 맵 잠금 하나, `VersionComparer`의 맵 잠금 하나와 세마포어다
  - 잠금을 잡은 채 다른 잠금·대기·I/O를 하지 않으므로 교착이 없다
  - 같은 키의 적재는 한 번이다(진행 중 `Future` 공유). 같은 비교 쌍의 첫 계산은 세마포어 수 안에서 중복될 수 있다(결과가 같아 무해)
- 운영 DB 제안 행과 mark-synced: 읽기 전용이라 어느 시점이 보여도 일관되고 다음 조회에서 맞는다

**멱등**
- 모두 GET이고 쓰기가 없다. 정렬은 서버가 고정한다(semver + 문자열, 코드순, `proposal_id`순, `diff_compiled` 순서 뒤 표기 절)

**보안(원칙 16)**
- 경로 버전: ASCII 정규식(부분마다 9자리 이하)을 통과한 값만 바인딩한다. `page`는 하한만 두고, 오프셋을 경계로 잘라 바인딩 오류가 나지 않는다. `size`는 설정 범위 안이다
- 응답 문자열은 텍스트 노드로만 그린다. 서버는 HTML로 바꾸지 않는다
- 오류 message·details에 예외 원문을 싣지 않는다
- 자원 소모: 같은 키의 역직렬화는 한 번이고, 대기에는 시한이 있다. 비교는 세마포어·결과 캐시·응답 상한이 막는다. API는 `127.0.0.1`에만 띄우고 인증은 아직 없다(기존 전제)
- 쓰기 없음(V19), 체크포인터 없음(V21)

---

## 7. 테스트 계획

`uv run pytest -q -m "not neo4j"`는 LLM·Docker·네트워크 없이 통과해야 한다. 여러 버전은 `tests/fixtures/ontology`를 임시 폴더에 복사해 고친 뒤 다시 컴파일해 만든다(픽스처 원본은 바꾸지 않는다). 동시성 테스트는 `threading.Event`와 주입한 `clock`으로 순서를 테스트가 정한다(sleep에 기대지 않는다).

### 7.1 단위: `tests/unit/test_ontology_diff.py`(추가)

- `Change` 구조 필드: 생성 위치마다 한 건(클래스·속성·개념·단위·규칙의 추가·삭제·필드 변경, `leaf_to_branch`, `blocking_set`, `severity_defaults`, 첫 반영). 기존 `target` 문자열과 수준이 그대로다
- 리프→비리프 한 번에 두 행(`field="leaf"` minor, `field="leaf_to_branch"` major)이 나오고, 절별 개수는 그 클래스를 '변경 1'로 센다. 블로킹도 같다(`key_properties`·`blocking_set`)
- `Diff.add`에 `section`·`code`·`field`를 빠뜨리면 TypeError
- `expand_nested`:
  - 잎 변경, 한쪽에만 있는 키(present 플래그), 같은 값은 버림
  - 목록 값은 나누지 않음, dict가 아닌 변경은 그대로
  - 2단 중첩, 부모 `field` None(`severity_defaults.missing_required`, `field="missing_required"`)
  - 수준 상속, 순서
- `version_key`: `"0.10.0" > "0.9.0"`, semver가 아니면 ValueError
- `bump_sufficient`: `required` 4 × `actual` 5 × `same_hash` 2의 모든 조합이 `Report(current_version=…, unchanged=same_hash, required, actual).problems`의 버전 판정과 같다(문제가 없음 ⇔ 참. 표 테스트, 보호 위반은 빈 목록)
- 기존 diff·제안 검사 테스트가 그대로 통과한다(판정 불변)

### 7.2 단위: 새 `tests/unit/test_ontology_catalog.py`

- `MemoryOntologyCatalog.page`:
  - semver 내림차순(`0.10.0`·`0.9.0`·`0.3.0`), 동률은 문자열 순
  - offset·limit, 전체 수, 페이지 경계의 `previous_version`, 마지막 버전은 null
  - 빈 카탈로그, 전체를 넘는 offset은 빈 `items`와 올바른 `total`
- `get`: 있음·없음, `previous_version`
- `verify`: 정상 / JSON이 아님·모르는 필드(`parse_failed`) / 버전·해시 불일치·내용 변조(`hash_mismatch`)
- `SnapshotCache`:
  - 적중, LRU 내보냄 순서, 적중이 순서를 갱신함, 키의 해시
  - **다른 키의 미스가 서로 막지 않음**: 키 A 적재를 Event로 붙잡은 동안 키 B 적재가 끝난다
  - 같은 키 미스 둘 → `load` 한 번, 둘 다 같은 객체
  - 기다리는 쪽이 시한을 넘으면 `SnapshotBusy`, 적재자가 끝나면 다음 호출은 적중
  - `SnapshotUnreadable`은 TTL 동안 `load` 없이 같은 실패. `clock`을 TTL 뒤로 옮기면 다시 `load`
  - 연결 오류는 캐시하지 않음, 음성 캐시 상한
- 정적:
  - 새 쿼리 상수에 `snapshot`이 없고, 쓰기 키워드가 없다(단어 경계, 대소문자 무시)
  - `catalog.py`·`compare.py`에 `.write(`·`.schema(`·`ALL_VERSION_SNAPSHOTS`가 없다
  - 경로 정규식이 `１.2.3`(전각)·10자리·앞자리 0·네 부분·빈 부분을 거부하고 `0.0.0`·`999999999.0.1`을 받는다
- `applied_at` 변환: 나노초가 있는 Neo4j `DateTime`(가짜 값) → `"…T10:00:00+00:00"`. 운영 DB `_now()`와 같은 꼴(정규식으로 고정)

### 7.3 단위: 새 `tests/unit/test_ontology_compare.py`

- `term_changes`: 표기 추가·삭제·`text` 변경·`targets` 변경, 수준 patch, `section="term"`
- `compare`: `TermEntry.text`만 다른 두 스냅샷이면 해시가 다르고 `diff_compiled` 변경은 0, `compare`는 표기 절 1건, `required_bump`는 none(sync와 같음)
- 절별 개수는 엔티티 단위이고 상한 전에서 센다 / 상한 적용과 `total_changes`
- `introduced`: 대상에 모두 있고 기준과 겹치지 않으면 참 / 기준에 이미 있으면 거짓 / 대상에 일부 없으면 거짓 / 기준 없음
- `VersionComparer`:
  - 같은 해시 쌍의 두 번째 호출은 계산하지 않는다(호출 수), LRU 상한
  - 세마포어가 가득 차면(Event로 붙잡음) 시한 뒤 `ComparisonBusy`
  - 예외가 나도 세마포어가 풀린다

### 7.4 단위: 새 `tests/unit/test_api_ontology.py`(`ApiFactory`에 여러 버전의 `MemoryOntologyCatalog`)

- A-19: 기본 size, size 초과 422, page 0 422, 아주 큰 page는 200 빈 `items`, 페이지 경계의 `previous_version`, 빈 목록
- A-20 제안 조건:
  - `applied_version == V`이고 `introduced`가 참
  - 늦게 표시된 제안(`applied_version`이 뒤 버전)이 V에 `introduced` 참으로 나온다
  - 기록은 V인데 코드가 이전 버전에 이미 있으면 `introduced` 거짓으로 나온다
  - `approved`·무관한 버전은 빠진다, 비semver `applied_version`은 건너뛰고 경고 로그
  - `review_no`는 일괄 조회(검토 건이 없으면 null, `documents_by_ids` 호출 1회), `proposal_id`순
- A-20 오류와 상태:
  - 개수
  - 스냅샷 읽기 실패면 200 + `snapshot_problem`, 이전 버전 스냅샷만 실패면 `introduced` null
  - 메타데이터 뒤 사라짐 404, 없는 버전 404, 경로 형식 422
  - 적재 대기 시한 503(`Retry-After`)
- A-21: 클래스 깊이 우선과 `depth`, 유효 제약·핵심 속성 필드, JSON 필드의 정규형, 정렬, 라벨 ko가 없으면 코드 / 409(`details.reason`, 원문 없음)
- A-22:
  - 아래→위, 위→아래, 같은 버전(`content_equal` 참, `bump_sufficient` 참)
  - 올림 부족
  - 표기만 다름(변경은 표기 절뿐, `required_bump` none, `content_equal` 거짓)
  - 절별 개수, `truncated`, `before_json`의 없음·`"null"` 구분
  - 구간 `(아래, 위]` 경계와 `introduced`, `compiler_mismatch`
  - 404 둘, 409, 세마포어 시한 503
  - 같은 쌍의 두 번째 요청은 계산하지 않는다
- 체크포인터·실행기 미사용(쓰면 실패하는 `runner` 대역), 쓰기 없음(요청 전후 운영 DB 행 수가 같다)

### 7.5 단위: 기존 파일

- `tests/unit/test_config.py`: `ontology_versions` 설계값, 0·음수·문자열 거부, `default_page_size > max_page_size` 거부
- `tests/unit/test_contracts.py`:
  - Literal 비교: `OntologyBump`=`diff.BumpLevel`, `OntologyDiffSection`=`DiffSection`+`"term"`, `SnapshotProblem`=`UnreadableReason`, `TermTargetType`=`TermTarget.type`, `OntologyBumpActual`=`bump_of`의 반환
  - 새 예시가 스키마를 통과한다
- `tests/unit/test_demo_backend.py`: A-19 1행(git 필드 null), A-22 같은 버전, A-21 개수
- `tests/unit/test_import_boundaries.py`: 웹 API 파일이 `registry.ontology.loader`를 import하지 않는다
- `tests/unit/test_context.py`: 운영 조립은 `Neo4jOntologyCatalog`(같은 드라이버)와 설정값으로 만든 캐시·비교 서비스, 데모는 `MemoryOntologyCatalog`

### 7.6 Neo4j: 새 `tests/integration/test_ontology_versions_neo4j.py`(`@pytest.mark.neo4j`)

- 픽스처 원본을 sync하고, 고친 사본(`0.9.0`, `0.10.0`처럼 문자열 순과 semver 순이 다른 번호)으로 다시 sync한 뒤 목록 순서·`previous_version`·`total`·`applied_at` 형식·`current`를 본다
- 범위 밖 offset은 빈 rows와 올바른 total
- 스냅샷 적재와 캐시 적중(가짜 client 래퍼로 호출 수를 센다)
- 테스트 컨테이너 안에서 스냅샷을 고쳐 `hash_mismatch`, 모르는 필드를 넣어 `parse_failed`를 만든다(컨테이너 밖에서는 하지 않는다)
- 웹 API 종단(A-19~A-22), 늦게 표시한 제안(운영 DB에 `applied_version`을 뒤 버전으로 둔 행)의 `introduced`
- 읽기 전용: 요청 전후 노드 수와 현재 버전이 같다

### 7.7 웹: 새 `web/src/test/ontology.test.tsx`(fetchStub + 계약 예시)

- 메뉴 항목과 이동
- 목록: 두 줄, '현재' 배지, 비교 링크 조건, 비교 막대 이동(경로 인코딩), 빈 목록
- 상세: 개수, 제안 목록과 `introduced` 값별 문구(`late_mark`·`unreadable` 예시), `unreadable` 경고와 탭 없음
- 스키마: A-21을 처음 열 때만 부름, `depth` 들여쓰기, 펼친 유효 제약·핵심 속성 표, 표기·등급 기본값 탭, 거르기
- 비교: `hidden_difference` 문구, `bump_sufficient=false`·`lower`·`compiler_mismatch` 문구, 절 칩(표기 절 포함), 종류 거르기, `truncated`, 404·409·503 `ErrorBanner`
- 텍스트로만 그림(`<b>x</b>` 라벨이 글자로 보인다)
- `pnpm --dir web typecheck`·`lint`·`test`·`build`

### 7.8 gold

변경 없음. `uv run pytest -q tests/gold`가 그대로 통과해야 한다.

---

## 8. 구현 단위

```
U1 도메인·저장소 ─────────────┐
C0 계약(슈퍼바이저, 묶음 공통) ─┼─▶ U2 웹 API·조립 ─┐
                               └─▶ U3 웹 화면 ─────┴─▶ U4 문서
         (U1 ‖ C0 병렬, U2 ‖ U3 병렬)
```

| 단위 | 범위 | 소유 파일 | 선후·병렬 | 완료 기준 명령 |
|---|---|---|---|---|
| U1 도메인·저장소 | `Change` 구조 필드·`Diff.add` 키워드 인자·특수 행 field, `expand_nested`, `version_key`, `bump_sufficient`, 새 쿼리 셋, `catalog.py`(Protocol·예외·`verify`·`SnapshotCache`·두 구현·정규식), `compare.py`(`term_changes`·`compare`·`introduced`·`VersionComparer`·`OntologyVersionDeps`), settings 절과 모델 | `src/registry/ontology/diff.py`, `src/registry/ontology/queries.py`, 새 `src/registry/ontology/catalog.py`, 새 `src/registry/ontology/compare.py`, `src/registry/config.py`, `settings.yaml`, `tests/unit/test_ontology_diff.py`, 새 `tests/unit/test_ontology_catalog.py`, 새 `tests/unit/test_ontology_compare.py`, `tests/unit/test_config.py`, 새 `tests/integration/test_ontology_versions_neo4j.py`(카탈로그 부분) | 선행 없음. C0와 병렬 | `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/integration/test_ontology_versions_neo4j.py`, `uv run pytest -q tests/gold` |
| C0 계약(슈퍼바이저) | 4.1절 모델·Literal·`RESPONSE_MODELS`·예시, 묶음 공통 `CONTRACT_VERSION` "4" | `src/registry/contracts.py`, `src/registry/contract_examples.py`, `contracts/`(생성), `web/src/contract.gen.ts`(생성), `tests/unit/test_contracts.py`(Literal 비교는 U1 산출물이 있어야 하므로 U1 뒤에 넣거나 U2가 넣는다) | 묶음 공통 | `uv run registry contracts export && pnpm --dir web gen:types` 뒤 생성물 외 차이 없음, `uv run pytest -q tests/unit/test_contracts.py`, `pnpm --dir web test` |
| U2 웹 API·조립 | `Backend`·`ApiServices.ontology_versions` 조립(운영·데모), `ontology_views.py`, `routes_ontology.py`, 라우터 등록, `ERROR_RESPONSES`에 503, 테스트 대역 인자, import 경계 | `src/registry/context.py`, `src/registry/api/deps.py`, `src/registry/api/app.py`, `src/registry/api/errors.py`(503 한 줄), 새 `src/registry/api/ontology_views.py`, 새 `src/registry/api/routes_ontology.py`, 새 `tests/unit/test_api_ontology.py`, `tests/api_util.py`, `tests/unit/test_demo_backend.py`, `tests/unit/test_context.py`, `tests/unit/test_import_boundaries.py`, `tests/unit/test_cli_part_no_ops.py`·`test_mark_synced.py`·`test_proposal_cli.py`(`Backend` 인자만), `tests/integration/test_proposal_flow_neo4j.py`(`ApiServices` 인자만), `tests/integration/test_ontology_versions_neo4j.py`(API 종단 부분 덧붙이기) | U1·C0 뒤. U3와 병렬 | `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/integration/test_ontology_versions_neo4j.py tests/integration/test_proposal_flow_neo4j.py`, `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1`로 `/api/v1/ontology/versions`가 200 |
| U3 웹 화면 | 메뉴·경로·클라이언트 함수·화면 셋·웹 테스트 | `web/src/components/Layout.tsx`, `web/src/App.tsx`, `web/src/api/client.ts`, 새 `web/src/pages/ontology/VersionsPage.tsx`·`VersionPage.tsx`·`DiffPage.tsx`, 새 `web/src/test/ontology.test.tsx` | C0 뒤. U2와 병렬(fetchStub과 계약 예시) | `pnpm --dir web typecheck`, `lint`, `test`, `build`. U2 머지 뒤 데모 백엔드로 `pnpm --dir web dev`에서 수동 확인 |
| U4 문서 | PRD #web-api(A-19~A-22 행·문단), #neo4j(버전 열람 쿼리), #storage(settings 절), DECISIONS(CR-007 요약, 스냅샷 비용 항목에 '열람 경로는 메타데이터만'), 설계서 끝 '구현 중 달라진 점' | `docs/PRD.md`, `docs/DECISIONS.md`, `docs/changes/CR-007-ontology-versions.md`(덧붙이기만), `README.md`(웹 화면 목록이 있으면 한 줄) | U2·U3 뒤 | `uv run pytest -q`(Docker), 웹 명령 전부, 문서의 A 번호·설정 키가 코드와 같은지 grep으로 대조 |

**이 CR 안의 겹침**: `tests/integration/test_ontology_versions_neo4j.py`는 U1이 만들고 U2가 덧붙인다.

**다른 CR과 겹칠 수 있는 파일**(슈퍼바이저가 C0·머지 순서로 맞춘다)

| 파일 | 이 CR이 하는 일 | 충돌 성격 |
|---|---|---|
| `src/registry/contracts.py`, `contract_examples.py`, `contracts/`, `web/src/contract.gen.ts` | 새 모델·예시만(C0) | 추가만. 버전 값은 C0가 한 번 올린다 |
| `settings.yaml`, `src/registry/config.py`, `tests/unit/test_config.py` | 새 절 `ontology_versions` | 추가만. `Settings` 필드 순서 |
| `src/registry/context.py` | `Backend.ontology_versions`와 두 조립 | 다른 CR(CR-006 등)이 더하는 `Backend` 필드와 같은 줄 근처 |
| `src/registry/api/deps.py`, `app.py`, `errors.py` | `ApiServices` 필드, 수명 주기 인자, `include_router`, 503 | 다른 CR의 라우터·의존성·오류 상태와 같은 줄 |
| `tests/api_util.py`, `tests/unit/test_demo_backend.py`, `Backend`·`ApiServices`를 만드는 테스트 | 인자 하나 | 다른 CR이 필드를 더하면 같은 호출 |
| `web/src/components/Layout.tsx`, `web/src/App.tsx`, `web/src/api/client.ts` | 사이드바 '온톨로지' 구역·경로·함수 | 다른 CR의 새 화면·메뉴 |
| `src/registry/ontology/diff.py`, `queries.py` | `Change` 필드·`Diff.add` 키워드 인자·새 함수·상수 | 온톨로지를 고치는 다른 CR. `Diff.add` 시그니처가 바뀌므로 그 CR이 `Diff.add`를 부르면 선후가 필요하다 |
| `docs/PRD.md`, `docs/DECISIONS.md` | U4 | 모든 CR |

`api/views.py`, `routes_parts.py`, `ontology/source.py`, `loader.py`, `stores/ops_repo.py`, `proposals/*`는 고치지 않는다.

---

## 9. 남은 위험·후속

**메모리 추정(db R3, V25)**

스냅샷 JSON 크기를 S라 한다.
- 미스 한 번의 정점: 원문 문자열(S) + 파싱 중간 dict(약 2~3S) + Pydantic 모델(약 3~5S)이 동시에 있어 약 6~9S다. 적재가 끝나면 모델(3~5S)만 남는다
- 지금 원본은 100줄 미만이라 S가 수십 KB이고 무시할 만하다
- ERP 규모로 S = 5MB(클래스 수백·개념 수천)이면:
  - 캐시 4개 ≈ 60~100MB
  - 키가 다른 동시 적재 둘의 정점 ≈ 60~90MB
  - 현재 버전의 파이프라인 캐시 사본 ≈ 15~25MB
- A-21 응답은 클래스별 유효 속성을 펼치므로 클래스 수 × 유효 속성 수 행이다(리프 300 × 속성 30 ≈ 9000행, 수 MB). S보다 클 수 있다. 응답 객체는 캐시하지 않는다
- 비교 결과 캐시는 항목마다 변경 2000건 이하라 8개여도 수 MB다
- 넘치면 `snapshot_cache_size`를 줄이고, 그래도 모자라면 A-21 페이지(후속)를 넣는다

**위험**
- **옛 스냅샷이 읽히지 않을 수 있다.** `COMPILER_VERSION`을 올리는 CR은 형식별 변환기를 함께 설계해야 한다. 이 CR은 몰래 읽지 않는 것까지만 보장한다
- **파이프라인 캐시는 상한이 없다**(`source.py:89`). 열람은 그 캐시를 키우지 않지만, 버전이 아주 많아지면 그 캐시도 상한이 필요하다(이 CR 밖)
- **A-21에 페이지가 없다.** 위 추정을 넘는 규모가 되면 절별 페이지·검색 API를 더한다
- **`introduced`는 코드 집합만 본다.** 제안 코드가 지워졌다 다시 생긴 경우(되살린 코드는 sync가 경고만 한다)에는 다시 생긴 버전을 '도입'으로 본다. 기록값(`applied_version`)과 함께 보여 주므로 사람이 판단한다
- **`applied_version`은 mark-synced에 기댄다.** 표시가 빠진 제안(`approved` 그대로)은 연결에 나오지 않는다. reconcile 검사 9가 맞춘다
- **원본 SEMVER가 자릿수를 제한하지 않는다.** 부분이 10자리 이상인 버전은 경로로 열 수 없다(6절, U2에서 앞자리 0은 열 수 있게 넓힘). `spec.py`의 패턴을 좁히는 것은 컴파일 규칙 변경이라 후속 CR에서 정한다
- **같은 비교 쌍의 첫 계산이 중복될 수 있다.** 진행 중 공유를 두지 않아 세마포어 수까지 중복 계산될 수 있다. 결과가 같고 상한이 2라 받아들인다
- **semver 순 = 반영 순은 sync의 거부 규칙에 기댄다.** 원칙 2(직접 수정 금지)가 막는다

**후속**
- `registry ontology export <version> [--out]`(CR-006 파일 저장 Protocol, 같은 `catalog.snapshot`·`verify`)
- CLI `registry ontology versions`, `registry ontology diff --base A --target B`(같은 비교 서비스)
- `registry ontology diff`(원본 대 현재) 출력에 `expand_nested`·표기 절 적용
- 웹 API 공통: Neo4j 연결 실패를 503 고정 오류로
- ERP·MES: A-19가 '지금 어느 스키마 버전인가'를 묻는 창구가 된다. `hash`를 스키마 식별자로 쓰고, 새 버전 알림은 sync CLI 뒤(mark-synced와 같은 자리)에 둔다
- `ALL_VERSION_SNAPSHOTS` 비용: DECISIONS '남은 일' 그대로

**슈퍼바이저가 정할 것**
1. A-19~A-22 가번호의 묶음 전체 재번호
2. 계약 예시·Literal 비교 테스트를 C0가 넣을지 U2가 넣을지(Literal 비교는 U1 산출물이 필요하다)
3. `Backend`·`ApiServices` 필드, `errors.py`의 503, 사이드바 '온톨로지' 구역을 다른 CR과 어떤 순서로 머지할지
4. `Diff.add` 시그니처 변경이 다른 CR의 온톨로지 코드와 겹치는지

---

## 구현 중 달라진 점

U1~U4 구현에서 설계 본문과 달라진 것을 모았다. 본문(가번호 포함)은 그대로 두고 여기에만 적는다. 결정 요약은 `docs/DECISIONS.md`의 CR-007 절, 구현 기준 문안은 PRD #web-api('온톨로지 버전 열람')·#neo4j('버전 열람')·#storage(10.5절)다.

### API 번호: 가번호 → 확정 번호(슈퍼바이저, 9절 '정할 것' 1)

| 본문 가번호 | 확정 번호 | 경로 | 코드 |
|---|---|---|---|
| A-19 | A-29 | `GET /ontology/versions?page=&size=` | `routes_ontology.list_versions` |
| A-20 | A-30 | `GET /ontology/versions/{version}` | `routes_ontology.get_version` |
| A-21 | A-31 | `GET /ontology/versions/{version}/schema` | `routes_ontology.get_schema` |
| A-22 | A-32 | `GET /ontology/versions/{base}/diff/{target}` | `routes_ontology.diff_versions` |

코드·계약·웹·PRD·DECISIONS는 확정 번호만 쓴다(라우트 `summary`, `contracts.py` docstring, `web/src/api/client.ts`). 본문 3~8절의 A-19~A-22는 위 표로 읽는다. 묶음의 다른 번호는 CR-004 A-19~A-21, CR-005 A-22·A-23, CR-006 A-24~A-28이다.

### 달라진 점

| 단위 | 자리 | 설계 | 구현 | 이유 |
|---|---|---|---|---|
| U1 | 목록 조각 경계(V17, 4.3·4.8절) | `SLICE_BOUND = 2**62` | `SLICE_BOUND = 2**31 - 1`(`ontology/catalog.py`). `$offset`·`$end`를 둘 다 이 값으로 자른다 | Cypher 목록 조각 `rows[$offset..$end]`의 인덱스는 32비트 정수만 받는다. 2**62는 'Expected an integer between -2147483648 and 2147483647' 오류(테스트 컨테이너에서 확인). 운영 임계값이 아니라 저장소 경계라 settings에 두지 않는다 |
| U1 | `introduced`(V13) | 대상에 모두 있고 기준과 겹치지 않으면 참 | 그 조건에 더해 **`new_codes`가 비면 거짓** | 빈 집합은 어느 버전에서나 '모두 있고 겹치지 않음'이라 모든 버전에 붙는다. apply의 '반영됨' 판정 `bool(new_codes)`와 같게 했다 |
| U1 | 상세의 이전 버전(4.3절 `get`) | `VERSION_META`에 행이 있으면 `VERSION_PREVIOUS` | 같은 읽기 트랜잭션에서 부르고, 버전이 semver이고 부분이 모두 int64 안일 때만 바인딩한다(`_bindable_key`). 아니면 `previous_version=None` | 정상 sync로는 생기지 않는 버전 노드에서도 바인딩 오류(500)가 나지 않게 |
| U1·C0 | 실제 올림 Literal(7.5절) | `OntologyBumpActual` = `bump_of`의 반환 | `diff.BumpActual` 이름을 두고 `bump_of`·`bump_sufficient`가 쓴다. 계약 Literal 비교는 이 이름과 한다 | 반환 타입을 이름으로 고정해야 `get_args` 비교가 된다 |
| U2 | 경로 버전 정규식(V17, 6절) | `^(0\|[1-9][0-9]{0,8})(\.(0\|[1-9][0-9]{0,8})){2}$`(앞자리 0 거부) | `^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}$`(ASCII, 앞자리 0 허용). 문자열 그대로 `VERSION_META`에 바인딩한다. 부분이 10자리 이상인 버전은 목록(A-29)에는 나오지만 상세·스키마·비교를 열 수 없다(422) | 슈퍼바이저 결정(25 v2 확인). 원본 SEMVER(`spec.py:18`)가 앞자리 0을 받으므로 sync된 버전을 열 수 있어야 한다. 부분 9자리 이하라 `version_key`가 int64 안이다. 본문 6절에 취소선으로 표시했다 |
| U2 | 오류 응답 머리(4.2절, `errors.py` "503 한 줄") | `ERROR_RESPONSES`에 503만 | 503에 더해 `ApiException(..., headers=None)` 인자와 `JSONResponse(headers=…)` | `Retry-After` 머리를 실을 길이 없었다. 기본값 None이라 기존 호출은 그대로다. 값은 대기 설정값을 초 단위로 올림한 정수 |
| U2 | Literal 비교 테스트(9절 '정할 것' 2) | C0 또는 U2 | `OntologyBumpActual` = `diff.BumpActual`은 U1·C0 통합 커밋, `OntologyDiffSection` = `DiffSection` + `"term"`과 `SnapshotProblem` = `UnreadableReason`은 U2가 `tests/unit/test_contracts.py`에 넣었다 | U1 산출물이 있어야 비교할 수 있다(슈퍼바이저 결정) |
| U3 | 비교 화면의 제안 목록(5.4절) | '구간의 제안: 상세와 같은 목록' | 같은 목록이되 **'늦게 표시됨(기록 {applied_version})' 배지가 없다**. `introduced=false`('기록 버전과 실제 도입 버전이 다름')·`null`('도입 버전 확인 불가') 배지는 같다 | 늦게 표시됨은 '이 버전'과 기록 버전을 비교하는 문구인데 구간에는 기준이 되는 버전 하나가 없다. 구간 조건(`(아래, 위]` 또는 `introduced`)은 서버가 이미 적용했다 |
| U3 | 화면 파일(8절 U3 소유 파일) | `VersionsPage.tsx`·`VersionPage.tsx`·`DiffPage.tsx` | 더해 `web/src/pages/ontology/common.tsx`(배지·요약 표·제안 목록·경로 도우미·JSON `<pre>`), `SchemaView.tsx`(상세의 스키마 탭) | 세 화면이 같은 조각을 쓰고, 스키마 탭이 커서 상세 파일에서 나눴다. 새 UI 라이브러리는 없다 |
| U4 | README(8절 U4) | `README.md`에 웹 화면 목록이 있으면 한 줄 | 루트 `README.md`에는 화면 목록이 없어 `web/README.md`의 '화면' 표에 한 줄 | 화면 표가 있는 곳 |
| U4 | DECISIONS 결정 번호 | (정하지 않음) | CR-007 절의 결정 요약 표는 새 번호를 만들지 않고 이 설계서의 V 번호를 그대로 쓴다 | 다른 CR이 같은 문서에 동시에 덧붙이므로 접두어 충돌을 피한다 |
| B2-FIX-B | `page` 상한(V17)·Neo4j 장애(25 S5) | `page ≥ 1`이고 상한 없음(큰 `page`는 빈 쪽). `_meta`·목록의 Neo4j 오류는 처리하지 않음(500) | `page`는 1~`PAGE_MAX`(10만, `contracts.py`, 넘으면 422. 상한 안에서는 그대로 `SLICE_BOUND`로 잘라 빈 쪽). `ServiceUnavailable`·`SessionExpired`·`TransientError`는 목록·메타데이터·스냅샷·비교 어느 단계든 503 `ONTOLOGY_BUSY`(`retry_after_seconds` = `snapshot_wait_seconds`, `Retry-After`) | 목록 API 공통 상한으로 맞췄다(슈퍼바이저 B2-FIX 결정, `test_list_huge_page_is_empty_not_error`의 10**6·10**30은 422 테스트로 옮김). 일시 장애를 500으로 내면 화면이 서버 오류로 보인다. 새 오류 코드 없이 기존 503 관례를 쓴다 |

### 9절 '슈퍼바이저가 정할 것'의 결과

1. 재번호: 위 대응표(A-29~A-32)
2. 계약 예시는 C0, Literal 비교 테스트는 U2(실제 올림 하나는 U1·C0 통합 커밋)
3. 머지 순서: U1 → C0(두 단위를 잇는 통합 커밋에서 `OntologyBumpActual` 비교를 `diff.BumpActual`로) → U3 → U2. U2 머지에서 `api/app.py`·`context.py`·`tests/unit/test_context.py`의 겹침(다른 CR의 `Backend`·`ApiServices` 필드와 라우터 등록)을 맞췄다
4. `Diff.add` 시그니처: 묶음 안에서 `Diff.add`를 부르는 곳은 `diff.py`와 `compare.py`(`term_changes`)뿐이라 겹침이 없었다
