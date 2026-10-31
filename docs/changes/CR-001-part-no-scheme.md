# CR-001 품번 체계: 형식 고정과 예약 상태 기계

- 상태: **v3 승인(2026-10-31).** 아키텍처 검토는 슈퍼바이저 opms-56이 통과시켰다(R1~R7, V1·V2). 사용자가 슈퍼바이저 세션 opms-56에 직접 "묻지 말고 이슈를 다 해결하고 최종 보고서만 달라"고 지시해, 미결 9-1·9-2·9-3·9-4·9-6의 결정과 이 문서의 승인을 opms-56에 맡겼다. 이 줄은 opms-56이 그 지시에 따라 고쳤다(작성 세션은 위임을 직접 확인하지 못했다고 기록했다). 결정과 근거는 슈퍼바이저 최종 보고서에 함께 보고한다
- 작성: 2026-10-31, opms 세션(품번 체계 grill 진행). v1 → v2 바뀐 점은 맨 끝 '변경 이력'
- 기준: docs/PRD.md(앵커로 참조), CLAUDE.md
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'): settings.yaml(새 절), Neo4j 그래프 모델(`:Sequence`, `:PartReservation`), Protocol 시그니처(`ProductRepo`), gold·테스트 기대값(사양 변경). State 필드, Issue 코드, interrupt·resume 형식, 운영 DB 스키마, 의존성은 **바꾸지 않는다**

---

## 1. 배경과 목표

사용자 메모 14개를 분류하고 우선순위를 정하는 중에, 구조 결정 다섯 가지를 먼저 정하기로 했다. 다섯 가지는 품번 체계, 저장소 아키텍처, 온톨로지 변경 흐름, 검토자 식별, 대기 건 재판정이다. 품번은 한 번 발급하면 바꿀 수 없어서 첫째로 다룬다.

지금 코드에서 확인한 문제:
1. 형식이 `P-{:06d}` 코드 상수다(`stores/product_repo.py:24`). 상한이 999,999이고, 그 수를 넘으면 `str.format`이 자르지 않고 7자리로 늘어나 형식이 조용히 깨진다.
2. 예약 상태가 `active`·`void` 둘뿐이다. 신규 등록이 커밋돼도 예약이 `active`로 남는다(`product_repo._register`에 상태 전환이 없다). 그래서 `active`가 '대기 중'과 '이미 쓰임'을 같이 뜻한다.
3. 폐기는 품번 충돌(`part_no_collision`)일 때만 한다(`nodes/register.py:88`). 예약한 뒤 되돌아온 건이 **반려**되거나 **기존 품번에 연결**되면 예약이 `active`로 영원히 남는다.
4. 폐기 사유가 이슈 코드여야 한다(`check_void_reason`). 반려나 연결은 이슈가 아니라서 사유로 쓸 수 없다.
5. 시드 품번(`B-10234`, `F-2001`)은 분류를 뜻하는 것처럼 보인다. 그런데 신규 품번은 같은 클래스여도 `P-`라서 두 형식이 섞인다.
6. 빈 번호를 찾는 쿼리(`FIRST_FREE_PART_NO`)는 예약 노드만 보고 `:Part`는 보지 않는다. 예약 없이 들어온 `:Part`(시드 등)와 번호가 겹칠 수 있다.
7. 서로 다른 검토 건이 동시에 예약하는 경합 테스트가 없다. 같은 검토 건의 경합 테스트만 있다(`test_concurrent_reserve_for_same_review_gives_one_active`).

**목표**: 품번 형식을 설정 한 곳에 고정하고, 발급한 번호 하나하나의 운명(대기·사용·폐기)을 상태 기계로 분명히 한다. 그리고 저장소를 넘나들며 어긋나는 상태를 reconcile로 맞출 수 있게 한다.

### 14개 메모 중 이 묶음이 맡는 것

| 메모 | 이 묶음 | 비고 |
|---|---|---|
| 2. 업로드 직후 품번이 할당돼 보임, 품번 오버플로 우려 | **맡음(오버플로)** | 업로드 직후 할당은 코드상 일어나지 않는다(승인 뒤에만 예약). 화면에서 무엇을 봤는지는 따로 확인한다 |
| 7. 새 종류를 "새로운 종류로 관리" | **일부** | 품번에 분류를 담지 않기로 했다(Q1). 새 종류 관리는 클래스(`:INSTANCE_OF`)와 온톨로지 변경 흐름(별도 결정)이 맡는다 |
| 14. 목록 칸 표시 | **일부** | 13자 품번이 잘리지 않는지만 확인한다 |
| 1. 파일 선택 버튼 버그 | 맡지 않음 | BUG-001로 따로 |
| 3, 4, 5, 6, 8, 9, 10, 11, 12, 13 | 맡지 않음 | 저장소 아키텍처, 검토 흐름 등 다른 결정을 기다린다 |

**메모 4 정정**: 앞서 "승인·반려 메모가 State에만 있다"고 보고했는데 틀렸다. `review.record_resume`이 결정 전체(`comment` 포함)를 운영 DB `review_action.payload`에 쓴다(`nodes/review.py:29-31`). 실제로 빠진 것은 `ActionView` 응답과 화면에 보여 주는 부분이다. 메모 4는 이 묶음 밖이고, 범위를 정할 때 이 사실을 바탕으로 한다.

---

## 2. 결정 표

출처: **직접** = 사용자가 이 세션에서 답함. **위임** = 세션 ernest-hemingway-opms-02가 "사용자 위임"이라며 답함. 슈퍼바이저 opms-56이 '사용자 승인(슈퍼바이저 위임)'으로 확정했다고 전했다(9-3). 사용자의 직접 확인은 대기 중이다. **설계** = 이 문서에서 정한 구현 세부. **검토** = 슈퍼바이저 opms-56의 검토 의견(R·V번호)으로 정함. **슈퍼바이저** = opms-56이 미결을 정함(사용자 위임으로 전달받음).

| # | 결정 | 출처 | 근거 | 버린 대안 |
|---|---|---|---|---|
| Q1 | 품번에 의미를 담지 않는 단일 순번 | 직접 | 품번은 영구 키다. 분류가 바뀌면 의미 있는 번호는 거짓이 된다. 접두어를 쓰면 원칙 1에 따라 온톨로지 데이터로 관리해야 한다 | 분류 접두어 + 순번(B-, F-, N-), 사내 기존 규칙 |
| Q5 | `P-` + 숫자 11자리, 0으로 채운 고정 폭(`P-00000000001`, 13자) | 직접 | 6자리는 적다. 고정 폭이면 문자열 정렬이 번호 순서와 같다. 11자리면 약 1000억 개 | 전체 11자(숫자 9자리), 가변 폭 |
| Q2·Q8 | 시드 품번(B-, F-)을 새 형식으로 바꾼다. gold·예시도 함께 바꾸고 사양 변경으로 기록한다 | 직접 | 실제 기존 품번이 아직 없다. 의미 없는 체계와 분류처럼 보이는 번호가 섞이면 데모가 헷갈린다 | 시드를 '옛 체계 예시'로 남김 |
| Q3 | 승인 뒤에 예약한다(현행 유지) | 직접 | 검토 단계에서 미리 예약하면 반려될 때마다 번호가 버려진다 | 검토 대기 진입 시 예약 |
| Q4·Q7 | 쓰이지 않은 예약은 폐기하고, 어떤 번호도 재사용하지 않는다 | 직접 | 11자리면 용량 문제가 없다. 한 번 밖에 나간 번호(화면, 운영 DB, 나중의 ERP·재고)를 다시 쓰면 옛 기록이 새 부품을 가리킨다 | 밖에 나가지 않은 번호만 재사용, 삭제된 품번까지 재사용 |
| Q6 | 품번의 원장은 이 시스템(Neo4j `:Sequence`)이다 | 위임 | 목표가 부품 마스터다. ERP는 등록이 끝난 뒤 받아 간다 | ERP가 원장 |
| Q9 | 예약 상태를 `active → used \| void`로 만든다. `used`는 신규 등록 커밋과 같은 트랜잭션에서 전환한다 | 위임 | `active`의 두 가지 뜻을 나눈다 | `active` 유지 + `:Part` 조인으로 판단 |
| Q9 | 종료 사유는 이슈 코드와 분리한 닫힌 목록 `{rejected, linked, part_no_collision}`이다. 정의는 한 모듈에만 둔다 | 위임 | 반려·연결은 이슈가 아니다. `part_no_collision` 문자열은 기존 값과 같게 유지한다 | 이슈 코드를 새로 만들어 사유로 씀 |
| Q9 | 방치된 `active`는 자동 만료하지 않는다. reconcile이 보고만 한다 | 위임 | 검토 기간에 상한이 없다. 자동 만료하면 진행 중인 건의 번호를 빼앗는다 | 기간이 지나면 자동 폐기 |
| Q10 | `linked` 폐기는 `register_part`의 연결 커밋 트랜잭션 안에서 한다 | 위임 | `reserve_part_no` 노드에서 폐기하면, 연결이 실패(`link_not_found`·`link_conflict`)해도 번호가 사라진다. 같은 트랜잭션이라 원자적이다 | `reserve_part_no`에서 폐기 |
| Q10·R3 | `rejected` 폐기는 review 노드가 재개된 뒤 **`record_resume`보다 먼저** 한다 | 위임 + 검토 | 운영 DB를 먼저 `rejected`로 바꾼 뒤 Neo4j가 실패하면 화면에 '반려됨'과 '실패'가 섞인다. 폐기를 먼저 하면 부분 실패 때 운영 DB는 아직 대기 상태라 retry로 깔끔하게 회복된다. 두 쓰기 모두 멱등하다 | `record_resume` 다음에 폐기(v1), 반려 전용 쓰기 노드 |
| Q10 보완 | 폐기 메서드를 `void_active_reservation(review_id, reason) -> str \| None` 하나로 합친다 | 위임 + 설계 | 연결할 때 State의 `part_no`는 연결 대상 품번이라 `(review_id, part_no)`로는 남은 예약을 찾지 못한다. `review_id`마다 `active`가 최대 하나라 결정적이다 | 기존 `void_reservation` 옆에 메서드 추가 |
| Q11 | 형식은 `settings.yaml`의 `part_no: {prefix, digits}` 한 곳에 둔다. `:Sequence`에 기록해 고정하고, 다르면 예약을 거부한다 | 위임 | 원칙 1. 형식이 섞이면 고정 폭과 정렬이 깨진다 | 코드 상수 유지 |
| Q11 | 상한(`10**digits - 1`)을 넘으면 전용 예외로 거부한다 | 위임 | `str.format`은 자릿수를 넘어도 자르지 않는다 | 검사 없음 |
| Q12 | 품번은 삭제하지 않는다. 잘못 등록한 품번은 나중에 obsolete 상태로 둔다 | 위임 | Q7과 ERP 재고 우려 | 삭제 허용 |
| Q13 | ERP 연동은 지금 만들지 않는다. outbox 방향만 기록한다 | 위임 | ERP의 형태를 모른다. 운영 DB의 `record_registration` 기록으로 과거분을 채울 수 있다 | 지금 outbox 추가 |
| Q14 | `link_to` 입력은 앞뒤 공백 제거·NFKC·대문자화 → 정확 일치 조회 → 없을 때만 형식을 보고 메시지를 나눈다. 자동 0 채움은 없다 | 위임 | 형식 검사로 조회를 막으면 나중에 들여올 다른 형식의 기존 품번을 연결할 수 없다 | 형식 검사를 먼저 차단, 자동 0 채움 |
| Q15·R6 | 순서는 결정적인 테스트 둘(잠금 확인, 실행기 동기 모드)이 증명한다. 서로 다른 검토 건의 스레드 동시 예약은 보조 스트레스 테스트로 둔다 | 위임 + 검토 | CLAUDE.md '스레드 타이밍에 기대지 않는다' | 스레드 테스트만으로 증명 |
| Q16 | `registry migrate reservations`를 넓혀 `used` 전환과 `origin` 채우기를 맡긴다. 종료 건 폐기는 `reconcile --apply`가 맡는다. 순서는 migrate → reconcile | 위임 | 역할을 나눈다. 이미 이전 명령과 테스트가 있다 | 초기화만 하고 이전하지 않음 |
| Q17 | 형식 이전 명령은 만들지 않는다. 형식 기록이 없을 때, 발급 이력이 없으면 현재 설정을 기록하고, 있으면 'DB 초기화' 안내 오류를 낸다 | 위임 | 발급한 번호는 바꿀 수 없어서, 이전 명령은 섞인 형식을 굳히는 일밖에 못 한다 | `migrate part-no-format` 명령 |
| Q18 | 운영 DB `reserved_part_no`는 '이 검토 건이 마지막으로 예약한 번호(이력)'다. 정본은 Neo4j이고 스키마는 바꾸지 않는다 | 위임 | 정본이 둘이면 저장소를 넘나드는 비원자 쓰기가 하나 더 생긴다 | `reservation_status` 컬럼 추가 |
| Q19 | `used`·`linked` 전환은 등록 트랜잭션 안, dry_run 롤백 지점보다 앞에 둔다 | 위임 | dry_run은 쓴 뒤 `Rollback`으로 통째로 되돌린다(`product_repo.py:251-252`). 그래서 상태는 그대로이고 전환 코드는 실제로 실행된다 | dry_run에서는 전환을 건너뜀 |
| Q20 | review 노드는 이미 주입받는 `ctx.products`로 폐기한다 | 위임 | 주입 구조는 바뀌지 않는다. 노드의 의존 목록에 `ProductRepo`가 더해진다(PRD #nodes 표 갱신) | 반려 때는 운영 DB에만 기록 |
| D-a·R1 | `:PartReservation`에 `origin ∈ {review, seed, import}`를 둔다. 시드 품번은 `origin=seed`, `review_id=null`인 `used` 예약을 갖는다. seed load가 `:Sequence.next`를 시드 최대 순번 다음으로 올린다. `import`는 값만 예약하고 지금 만들지 않는다(나중에 ERP 기존 품번을 들여올 자리) | 설계 + 검토 | 원칙 13: `review_id`는 ULID인 저장소 간 키라서 표지값(`'seed'`)을 넣으면 운영 DB와 조인하는 모든 곳이 예외를 알아야 한다 | `review_id='seed'`(v1), 시드를 순번 범위 밖에 둠 |
| D-a2·V1 | **현재 접두어로 시작하지 않는** 시드 품번은 예약 없이 '옛 체계 품번'으로 적재한다. 현재 접두어로 시작하는데 형식에 맞지 않으면(예: `P-0000000001`, 자릿수 틀림) seed load를 실패시킨다 | 설계 + 검토 | 접두어가 다르면 순번 번호와 겹칠 수 없다. 접두어가 같은데 형식이 틀리면 오타일 가능성이 크고, 조용히 들이면 순번 체계 안에 형식이 다른 `P-` 번호가 영구히 남는다. 단계적 구현(8절)에서 U1~U4 동안 옛 시드(B-, F-)가 그대로 적재돼야 한다. ERP 기존 품번(`import`)의 규칙은 이 CR에서 정하지 않는다(그때 정한다) | 형식이 다른 시드 모두 거부(v1), 형식이 다른 시드 모두 예약 없이 적재(v2) |
| R2 | `FIRST_FREE_PART_NO`는 예약 노드뿐 아니라 같은 `part_no`의 `:Part`가 있는 번호도 건너뛴다 | 검토 | D-a의 불변식 하나에만 기대지 않고 이중으로 막는다. `Part.part_no` 고유 제약 인덱스로 찾아 비용이 거의 없다 | 예약 노드만 확인 |
| D-b | 등록할 때 그 검토 건의 예약이 `active`가 아니면(없거나 `void`) 롤백한다. 코드는 기존 `part_no_collision`, `data.reason="reservation_not_active"`. 다음 승인 때 새 번호를 받는다 | 설계 | 폐기된 번호로 `:Part`를 만들면 Q7이 깨진다. 회복 경로가 충돌과 같으므로 새 이슈 코드를 만들지 않는다. 정상 흐름에서는 일어나지 않는다(수동 조작, DB 불일치, 반려 처리 중 실패 뒤 다른 조치 때의 안전망) | 새 이슈 코드 `reservation_invalid` |
| D-c | 예약할 때 그 검토 건에 `origin=review`인 `used` 예약이 있으면 새 번호를 내지 않고 그 번호를 돌려준다 | 설계 | 등록 커밋 뒤 재실행 경로에서 번호를 두 번 내지 않게 한다. 등록은 `ALREADY_REGISTERED` 검사로 이미 멱등하다 | 오류로 거부 |
| D-d | 체크 디짓은 넣지 않는다. `PartNoFormat`에 `check` 필드도 만들지 않는다(YAGNI) | 슈퍼바이저(9-1) | 6절. 나중에 필요하면 첫 운영 발급 전에만 바꿀 수 있다(9절 위험) | 끝에 검증 숫자 한 자리, `check` 필드만 미리 둠 |
| D-g | 개발용 DB는 사용자가 직접 초기화한다. 에이전트는 파괴 명령을 실행하지 않는다. 절차는 U6이 DECISIONS에 적는다 | 슈퍼바이저(9-2) | CLAUDE.md가 테스트 컨테이너 밖의 파괴 명령을 금지한다. 초기화 명령은 평가 DB용(`eval prepare`)뿐이다 | `registry dev reset` 명령 추가, 개발 DB를 쓰지 않음 |
| D-h | `data/demo_seed/`·`data/samples/`(미추적)는 이 CR 범위 밖이다. 구현 단위는 건드리지 않고 커밋하지도 않는다. 새 형식 변환 규칙은 DECISIONS에 안내로 남긴다 | 슈퍼바이저(9-4) | 주인이 따로 있다. 접두어가 `B-`·`F-`라 D-a2로 적재는 계속 된다 | 이 CR에서 함께 변환 |
| D-i | `reconcile.stale_reservation_days: 30`. U4가 settings.yaml에 절을 더한다 | 슈퍼바이저(9-6) | 보고 전용 기간이라 동작에는 영향이 없다 | 기간 없이 보고하지 않음 |
| D-e | 리비전(도면 개정)은 품번 형식에 넣지 않는다. 나중에 `(part_no, rev)`를 키로 하는 별도 노드로 둔다 | 검토(R5) | 6절 | 품번에 `-A`, `-01` 같은 접미어 |
| D-f | 구현은 형식 값을 바꾸지 않고 구조부터 바꾼다. U1은 `digits: 6`(현행과 같은 출력)으로 설정을 들이고, U5가 `digits: 11`과 시드 변환을 함께 한다 | 설계(R4 반영) | 단위 사이에서 테스트 실패 목록이 늘지 않게 한다. U2~U4가 다른 단위 소유 테스트의 리터럴을 깨지 않는다 | U1부터 11자리(v1. 중간 단계에서 실패가 생김) |

---

## 3. 바뀌는 계약

### #state: 없음
State 필드는 바뀌지 않는다. `part_no`의 뜻(신규면 예약 품번, 연결이면 대상 품번)도 그대로다.

### #nodes: 의존 칸 하나
PRD #nodes 표의 08 `review` 의존이 `OpsRepo`에서 `OpsRepo, ProductRepo`로 바뀐다(Q20·R3). 다른 노드의 읽기·쓰기 키(`NODE_WRITES`)는 바뀌지 않는다.

### #issues: 이슈 코드 없음. 메시지 키 하나와 data 키 둘
- 새 이슈 코드는 없다. 무효화 표, 종류(`state`·`feedback`), 라우팅도 그대로다.
- `link_not_found`: `data`에 `format_valid: bool`을 더한다. `issues.py` 메시지 표에 키 `("link_not_found", "bad_format")` 하나를 더한다. 문구 초안: "{part_no}은(는) 품번 형식({example})이 아닙니다. 연결할 품번을 다시 확인해 주세요". 형식이 맞으면 기존 `("link_not_found", None)` 문구를 쓴다.
- `part_no_collision`: 예약이 `active`가 아닐 때(D-b) `data.reason="reservation_not_active"`를 쓴다. 메시지는 기존 문구다.
- `check_void_reason`은 이슈 코드 대신 종료 사유 목록 `VOID_REASONS`를 검사한다. 이것은 이슈 등록부(`ISSUE_CODES`)와의 의존을 끊는 것이고, 등록부 자체는 바꾸지 않는다.

### #contract: contracts.py 변경 없음
- `IssueView.data`는 이미 `dict[str, Any] | None`이다(`contracts.py:122`). 그래서 `format_valid`가 더해져도 JSON Schema가 바뀌지 않는다.
- `contract_examples.py`의 품번 예시만 새 형식으로 바꾸고(U5), `registry contracts export`와 `pnpm --dir web gen:types`로 `contracts/examples/*.json`을 다시 만든다. `contract.gen.ts`는 타입이 같으므로 바뀌지 않아야 한다(바뀌면 결함이다).

### #storage: settings.yaml 새 절 `part_no`

최종 값(U5 이후):
```yaml
part_no:               # 신규 품번 형식(CR-001). 첫 발급 뒤에는 바꾸지 않는다(:Sequence에 기록해 검사)
  prefix: "P-"
  digits: 11
```
U1~U4 동안의 값은 `digits: 6`이다(D-f, 현행 `P-000001`과 같은 출력).

검증(`config.py`의 `_Section`, `frozen`, `extra="forbid"`):
- `prefix`: 비어 있지 않은 ASCII. 대문자·숫자·하이픈만 허용하고, 숫자로 끝날 수 없다(번호와 이어 붙였을 때 경계가 모호하지 않게). 정규식 `^[A-Z][A-Z0-9-]*[A-Z-]$|^[A-Z]$`
- `digits`: 정수 `ge=6`, `le=18`(Neo4j int64 안전 범위). 이 범위는 스키마 검증 경계이고 운영 임계값이 아니다
- 형식 객체 `PartNoFormat`(새 모듈 `src/registry/part_no.py`, 순수 함수만):
  - `format(n) -> str`: `1 ≤ n ≤ max`가 아니면 `PartNoExhausted`
  - `max = 10**digits - 1`
  - `matches(s) -> bool`: `^{re.escape(prefix)}\d{digits}$`
  - `seq_of(s) -> int | None`: 형식에 맞으면 순번, 아니면 None(seed load·reconcile용)
  - `normalize_input(s) -> str`: 앞뒤 공백 제거 → NFKC → 대문자화. 사람이 입력한 `link_to`에만 쓴다
- 같은 모듈에 닫힌 목록 둘을 둔다: `VOID_REASONS = ("rejected", "linked", "part_no_collision")`, `ORIGINS = ("review", "seed", "import")`. 다른 곳은 이 상수만 쓴다(R1)

### #neo4j: `:Sequence`·`:PartReservation`

| 노드 | 전 | 후 |
|---|---|---|
| `:Sequence {name:'part'}` | `next` | `next`, `prefix`, `digits`(처음 만들 때 기록. 이후 바꾸지 않음) |
| `:PartReservation` | `part_no, review_id, status(active\|void), created_at, voided_at, void_reason` | 여기에 더해 `origin(review\|seed\|import)`, `status`에 `used`, `used_at`. `origin=seed`·`import`면 `review_id`는 null. `void_reason`은 `VOID_REASONS` 또는 이전 데이터의 null |

- 제약: 바뀌지 않는다(`PartReservation.part_no` 고유, `review_id` 일반 인덱스, `Part.part_no` 고유). Community에는 속성 값·타입 제약이 없으므로 `status`·`origin`·`void_reason` 값은 코드(쿼리 상수와 `part_no.py`의 목록)로 지킨다. null `review_id`는 일반 인덱스에 들어가지 않을 뿐 문제가 없다.
- 불변식:
  1. `origin=review`이면 `review_id`마다 `active`는 최대 하나다(기존)
  2. `origin=review`이면 `review_id`마다 `used`는 최대 하나다(R1)
  3. `origin=seed`·`import`이면 `review_id`는 null이고 상태는 `used`뿐이다
  4. 현재 형식에 맞는 `:Part`에는 같은 `part_no`의 `used` 예약이 하나 있다
  5. 번호는 어떤 상태로든 다시 `active`가 되지 않는다
  6. 새 번호는 예약 노드도 `:Part`도 없는 번호뿐이다(R2)

**상태 전이 표**

| # | 현재 | 사건 | 다음 | 위치(트랜잭션) | 다시 실행할 때 |
|---|---|---|---|---|---|
| T0 | (없음) | seed load: 현재 형식의 시드 품번 | `used`(`origin=seed`, `review_id=null`) | `ontology/loader.py` `_write_seed` 트랜잭션. 같은 트랜잭션에서 `next = max(next, 최대 순번 + 1)` | MERGE라 같은 결과 |
| T1 | (없음) | 신규 승인 → 예약 | `active`(`origin=review`) | `reserve_part_no` 노드 → `ProductRepo.reserve_part_no` 쓰기 트랜잭션(`:Sequence` 잠금 → 형식 검사 → active·used 조회 → 빈 번호) | 같은 `active` 번호를 돌려준다 |
| T2 | `active` | 같은 검토 건이 다시 예약 | `active`(같은 번호) | T1과 같음 | 같음 |
| T3 | `active` | 신규 등록 커밋 | `used`(`used_at`) | `register_part` 트랜잭션. `UPSERT_PART`·`created_by_review` 확인 뒤, dry_run 롤백 지점 앞 | `ALREADY_REGISTERED`면 전환을 건너뛰고 committed(이미 `used`) |
| T4 | `active` | 기존 품번 연결 커밋 | `void`(`linked`) | `register_part` 트랜잭션(link 경로). dry_run 롤백 앞 | `active`가 없으면 아무것도 하지 않음 |
| T5 | `active` | 등록이 `part_no_collision`으로 롤백 | `void`(`part_no_collision`) | register 노드. 롤백 뒤 **별도** 트랜잭션(현행 위치) | `active`가 없으면 None |
| T6 | `active` | 반려 재개 | `void`(`rejected`) | review 노드. 재개 뒤 **`record_resume`보다 먼저**, 별도 트랜잭션(R3) | `active`가 없으면 None |
| T7 | `used`(`origin=review`) | 같은 검토 건이 다시 예약 | `used`(같은 번호) | T1과 같은 트랜잭션 | D-c |
| T8 | `active` | reconcile `--apply`(운영 DB에서 종료된 검토 건) | `void`(운영 DB가 `rejected`면 `rejected`, 다른 품번으로 `registered`면 `linked`) | reconcile, 별도 트랜잭션 | `active`가 없으면 아무것도 하지 않음 |
| T9 | `active`(이전 데이터) | migrate: 같은 번호의 `:Part`가 있고 `created_by_review`가 같음 | `used`(`used_at = p.created_at`) | migrate, 한 트랜잭션 | 대상이 없음 |
| T10 | `origin` 없음(이전 데이터) | migrate | `origin=review` | migrate, T9와 같은 트랜잭션 | 대상이 없음 |

**허용하지 않는 전이와 그때의 동작**

| 전이 | 막는 곳 | 동작 |
|---|---|---|
| `used → void`, `void → void` | `void_active_reservation`이 `status='active'`에만 매치 | 아무것도 하지 않고 `None`을 돌려준다(재실행이 정상 경로라 예외로 하지 않는다). 어긋남은 reconcile이 보고한다 |
| `void → used`, (없음) `→ used`(review 경로) | T3의 전환 쿼리가 `origin=review`, `status='active'`에만 매치. 매치 0건이면 | `Rollback(part_no_collision, reason=reservation_not_active)`(D-b). `:Part`를 만들지 않는다 |
| `void → active`, `used → active` | 예약은 `active`·`used`를 먼저 찾고, 없을 때만 새 번호를 만든다. 새 번호는 예약 노드도 `:Part`도 없는 번호뿐이다 | 일어날 수 없다. 테스트로 확인한다 |
| `origin=seed`·`import`의 상태 변경 | `void_active_reservation`과 T3 쿼리가 `origin=review`에만 매치 | 아무것도 하지 않는다 |
| 목록 밖의 `void_reason`·`origin` | `check_void_reason`, `check_origin` | `ValueError`(호출 전, 쓰지 않음) |
| 설정과 `:Sequence` 형식 불일치 | 예약·seed load 트랜잭션 처음(잠금 직후) | `PartNoFormatMismatch`. 쓰지 않는다 |
| 형식 기록 없음 + 발급 이력 있음 | 위와 같음 | `PartNoFormatUnrecorded`(5절의 조건). 메시지로 `registry eval prepare` 또는 시드 재적재를 안내한다 |
| 상한 초과 | `PartNoFormat.format`, `reserve_candidates`(창을 상한에서 자름) | `PartNoExhausted`. `ReservationWindowFull`(순번 손상)과 다른 예외다 |

### Protocol: `ProductRepo`

| 전 | 후 |
|---|---|
| `reserve_part_no(review_id: str) -> str` | 시그니처는 같다. D-c, R2, 형식 검사, 상한 검사가 더해진다 |
| `void_reservation(review_id: str, part_no: str, reason: str) -> None` | **삭제**하고 `void_active_reservation(review_id: str, reason: str) -> str \| None`(폐기한 번호, 없으면 None)으로 교체 |
| `register_part(request: RegisterRequest) -> RegisterResult` | 시그니처는 같다. T3·T4·D-b가 트랜잭션 안에서 일어난다 |

- 쓰는 곳: `nodes/register.py`(T5), `nodes/review.py`(T6), `service.reconcile`(T8), `nodes/reserve_part_no.py`(T1·T2·T7, 시그니처 그대로)
- 구현: `Neo4jProductRepo`(`stores/product_repo.py`), `InMemoryProductRepo`(`stores/memory_product_repo.py`, 테스트·gold·데모 백엔드)
- 생성자: 두 구현 모두 `PartNoFormat`을 받는다(Protocol 밖). 조립은 `context.build_backend`·`_demo_backend` 한 곳이다. seed load(`ontology/loader.py`의 `_write_seed`, `ENSURE_PART_SEQUENCE`)도 형식을 받는다

### #ops-db: 스키마 변경 없음
`review_task.reserved_part_no`의 뜻을 컬럼 주석과 PRD에 적는다. "이 검토 건이 마지막으로 예약한 번호(이력). 정본은 Neo4j `:PartReservation`."

### #runtime
- 새 예외 셋(`PartNoFormatMismatch`, `PartNoFormatUnrecorded`, `PartNoExhausted`)은 설정 오류나 용량 오류다. 노드 오류로 끝나 검토 건이 `failed`가 되고 `failed_reason`에 예외 메시지가 남는다. 원인을 고친 뒤 `registry retry`로 이어 간다. 노드 재시도 정책은 일시적 오류 목록(`retry.is_transient`, `TRANSIENT_ERRORS`)에 든 것만 재시도하므로, 코드를 바꾸지 않아도 이 예외들은 재시도되지 않는다. 테스트로 확인만 한다.
- review 노드(반려)의 쓰기 순서: `void_active_reservation`(Neo4j) → `record_resume`(운영 DB). Neo4j가 일시 오류면 노드 재시도 정책이 노드를 다시 돌린다. 이때 운영 DB에는 아직 아무것도 쓰지 않은 상태다. 폐기 뒤 운영 DB가 실패하면, 다시 실행될 때 폐기는 None(이미 void)이고 운영 DB 쓰기는 `action_id`로 멱등하다. 반려 처리 중 실패한 건이 retry 없이 다른 조치로 재개되면, 예약은 이미 void이므로 승인 때 새 번호를 받는다(번호 하나가 비고 끝난다. D-b가 void 번호로의 등록을 막는다).

### #gold: 값만 바뀐다(사양 변경, U5)
7절의 목록을 따른다. 묶음 구성(GOLD_STAGES)과 체크포인트는 바뀌지 않는다.

---

## 4. 쓰기 순서와 멱등성

| 노드 | 쓰기 | 트랜잭션 | interrupt 앞 부수 효과 | 재실행 | dry_run |
|---|---|---|---|---|---|
| `reserve_part_no`(09) | T1/T2/T7 예약 → 운영 DB `reserved_part_no` 사본 | Neo4j 쓰기 하나 + 운영 DB 쓰기 | interrupt 없음 | 같은 번호(`review_id` 멱등) | 예약은 dry_run과 무관하게 실제로 쓴다(현행과 같음. 평가 DB만 쓴다) |
| `register`(10) | 신규: DedupeLock → `UPSERT_PART` → `created_by_review` 확인 → 값·개념 → 협력사 품번 → **T3** → (dry_run이면 Rollback). 연결: 대상 확인 → 협력사 품번 → SourceDoc → **T4** → (dry_run이면 Rollback) | Neo4j 쓰기 하나. T5만 롤백 뒤 별도 | interrupt 없음 | `ALREADY_REGISTERED` → committed. T3·T4는 `active`에만 매치하므로 두 번 해도 같다 | 같은 트랜잭션이 통째로 롤백된다. 상태는 `active` 그대로이고 전환 코드는 실행된다 |
| `review`(08) | 반려면 **T6**(Neo4j) → `record_resume`(운영 DB) | 따로 | **없음**. T6은 재개 **뒤**에 한다(원칙 8). interrupt 앞에서는 `build_payload`(순수)와 운영 DB 조회만 한다 | LangGraph가 같은 재개 값을 다시 준다. `active` 매치, `action_id`·`event_key`로 멱등 | review 노드는 dry_run을 보지 않는다. auto 모드는 반려하지 않으므로(`auto_decide`는 `auto_hold`뿐) T6이 일어나지 않는다 |

`created_by_review`가 맞지 않을 때(PRD 원칙 9): 현행대로 `UPSERT_PART` 직후 다른 검토 건이 만든 `:Part`면 `Rollback(part_no_collision)`이다. T3은 그 확인 **뒤**에 있으므로 다른 검토 건의 번호를 `used`로 만들지 않는다. 롤백 뒤 register 노드가 T5로 자기 `active`를 폐기하고, 다음 승인 때 새 번호를 받는다. R2 덕분에 순번이 이미 있는 `:Part` 번호를 내는 일이 없어서, 이 경로는 순번이 되돌려졌거나 다른 DB를 가리킬 때만의 안전망으로 남는다.

`needs_review`(auto 보류)는 종료가 아니므로 폐기하지 않는다. 예약은 다음 승인 때 다시 쓴다.

---

## 5. 이전(migration)

### 지금 있는 데이터
| 위치 | 내용 | 처리 |
|---|---|---|
| `data/seed/parts.yaml`(커밋됨) | `B-10234`, `B-10235`, `F-2001` | U5에서 파일 순서대로 `P-00000000001`~`P-00000000003`으로 바꾼다. U1~U4 동안은 옛 번호 그대로이고, 형식이 달라 예약 없이 적재된다(D-a2) |
| `data/demo_seed/`, `data/samples/`(**미추적**, 이 세션이 만들지 않음) | `B-10236`~`B-10243`, `F-2002`~`F-2005`와 그것을 가리키는 샘플 설명 | 이 CR 범위 밖(D-h). 구현 단위는 건드리지 않고 커밋하지도 않는다. 접두어가 다르므로 D-a2로 적재는 계속 된다. 주인이 새 형식으로 바꿀 때의 규칙(시드 다음 번호부터 파일 순서)은 U6이 DECISIONS에 안내로 적는다 |
| 평가용 Neo4j(`neo4j-eval`) | 옛 시드와 `P-000001`류 예약 | `registry eval prepare`로 초기화한다(`EvalMarker`를 빼고 지운 뒤 sync와 seed). 이 명령만 쓴다. U5 뒤에 한 번 한다 |
| 개발용 Neo4j(`data/neo4j`), `data/ops.sqlite`, `data/checkpoints.sqlite` | `P-000001`류 예약과 등록, 그 검토 건 | **사용자가 직접 초기화한다**(D-g). U2를 머지하면 형식 기록 판단(아래)에서 '기록 없음 + 이력 있음'이 되어 예약을 거부한다. migrate는 형식을 기록하지 않는다(Q17). 아래 '개발 DB 초기화 절차'를 사용자가 실행한다 |
| Studio(`.env.studio`) | 평가용 Neo4j와 별도 운영 DB | 평가용 Neo4j는 위와 같다. Studio 운영 DB는 Studio를 다시 띄울 때 새로 만든다 |

### `registry migrate reservations` 확장(T9·T10)
- 기존 단계(옛 모양 → 번호마다 노드 하나)에 이어 한 트랜잭션에서:
  - T10: `origin`이 없는 예약에 `origin='review'`를 채운다(지금까지 예약은 모두 검토 건에서 나왔다)
  - T9: `status='active'`이고 같은 `part_no`의 `:Part`가 있으며 `p.created_by_review = r.review_id`인 예약을 `used`로 바꾼다(`used_at = p.created_at`, `migrated_at`)
- 기본은 dry run이고 `--apply`일 때만 쓴다. 다시 돌리면 대상이 없다.
- 종료된 검토 건의 `active` 예약은 건드리지 않는다. 운영 DB를 봐야 판단할 수 있으므로 `reconcile --apply`(T8)가 맡는다.
- 명령 도움말과 DECISIONS에 순서(`migrate reservations --apply` → `reconcile --apply`)를 적는다.

### '형식 기록 없음 + 발급 이력 있음' 오류의 정확한 조건
예약·seed load 트랜잭션에서 `:Sequence` 잠금 직후에 판단한다.
- `:Sequence`가 없다 → 만들면서 `next=1, prefix, digits`를 기록한다(현행 `MERGE … ON CREATE`에 형식을 더함).
- `:Sequence`가 있고 `prefix`·`digits`가 둘 다 없다:
  - `s.next = 1`이고 `origin`이 `review`이거나 없는 `:PartReservation`이 하나도 없다 → 현재 설정을 기록하고 진행한다
  - 그 밖 → `PartNoFormatUnrecorded`
- `prefix`·`digits` 중 하나만 있다 → `PartNoFormatMismatch`(손상으로 본다).
- 둘 다 있고 설정과 다르다 → `PartNoFormatMismatch`.

seed load(`_write_seed`)는 같은 판단을 한 뒤, 시드 품번마다:
- 현재 형식에 맞으면(`seq_of`가 순번을 돌려주면): `origin=seed`, `review_id=null`인 `used` 예약을 MERGE한다(T0). 같은 번호에 `origin=review` 예약이 이미 있으면 seed load를 실패시킨다(시드와 발급 번호의 충돌).
- 현재 접두어로 시작하지 않으면: 예약 없이 적재한다(D-a2).
- 현재 접두어로 시작하는데 형식에 맞지 않으면: seed load를 실패시킨다(V1). 오류 메시지에 그 품번과 기대 형식(`PartNoFormat.format(1)` 예시)을 보인다. 트랜잭션 하나라 아무것도 쓰지 않는다.
- 마지막에 `next = max(next, 형식에 맞는 시드의 최대 순번 + 1)`.

### 평가 DB 초기화 절차
1. `docker compose up -d neo4j-eval`
2. `uv run registry eval prepare`(지우기, sync, 시드. 새 형식이 기록된다)
3. 확인: `uv run registry reconcile`(보고 0건)

### 개발 DB 초기화 절차(D-g, U6이 DECISIONS에 그대로 적는다)
**사용자가 직접 실행한다. 에이전트는 아래 명령 문자열을 실행하지 않는다**(CLAUDE.md '하지 말 것': 테스트 컨테이너 밖의 파괴 명령 금지).
1. Neo4j 개발 컨테이너를 멈춘다(`docker compose stop neo4j`)
2. `data/neo4j`, `data/ops.sqlite`, `data/checkpoints.sqlite`를 백업 위치로 옮긴다(지우지 않고 옮긴다)
3. `docker compose up -d neo4j`
4. `uv run registry ontology sync`
5. `uv run registry seed load`(새 형식이 `:Sequence`에 기록되고 시드 예약이 생긴다)
6. `uv run registry reconcile`로 보고 0건을 확인한다

---

## 6. ERP·MES 확장성

### outbox(나중에 만들 때의 방향. 이 CR에서는 만들지 않는다)
- **위치**: Neo4j. 등록과 **같은 트랜잭션**에서 `(:OutboxEvent {event_key, event_id, type, part_no, review_id, payload, created_at, delivered_at})`를 MERGE한다. 품번의 원장이 Neo4j라서, `:Part` 쓰기와 이벤트 기록이 함께 커밋되거나 함께 롤백돼야 한다. 운영 DB에 두면 지금의 `record_registration`처럼 저장소를 넘나드는 비원자 쓰기가 된다.
- **키 둘(R5)**:
  - `event_key = "{type}:{part_no}:{review_id}"`는 **Neo4j 안의 중복 방지용**이다(고유 제약, MERGE). 등록이 다시 실행돼도 이벤트는 하나다.
  - `event_id`는 ULID다. `MERGE … ON CREATE SET`으로 처음 한 번만 만들고, ERP에 넘기는 **멱등 키**로 쓴다. 원칙 13('한 저장소의 순번·키를 다른 저장소의 멱등 키로 쓰지 않는다')을 지키려는 것이다. `event_key`는 품번과 검토 건 키를 이어 붙인 것이라 ERP 쪽 키로 쓰지 않는다.
- **dry_run**: 같은 트랜잭션이라 함께 롤백된다.
- **과거분**: 운영 DB `review_task`(registered, part_no)와 `evidence_event(register)`로 채운다(Q13).
- **이 CR이 막는 것이 있는가**: 없다. T3·T4가 이미 등록 트랜잭션 안에 있어서 outbox MERGE도 같은 자리에 들어간다. 시드는 `origin=seed`라 이벤트 대상에서 쉽게 뺄 수 있다(R1).

### 리비전(R5, D-e)
- MES·ERP는 보통 품번 + 리비전(도면 개정)으로 관리한다. **리비전은 품번 형식에 넣지 않는다**(접미어 `-A`, `-01` 없음).
- 나중에 `(:PartRevision {part_no, rev, ...})-[:REVISION_OF]->(:Part)`처럼 `(part_no, rev)`를 키로 하는 별도 노드로 둔다. PRD 범위 표가 이미 '품번별 변경 이력(`:PartRevision`)'을 뼈대 이후로 남겨 두었다(PRD 2절 '범위' 표의 '품번 관리' 행).
- 이 CR이 막지 않는 근거:
  - 품번은 의미 없는 고정 형식이라 리비전이 바뀌어도 품번은 그대로다.
  - 예약은 번호 단위이고 리비전과 무관하다. 리비전은 순번을 쓰지 않는다.
  - `:Part.part_no` 고유 제약은 '품번 하나에 부품 하나'를 지키고, 리비전은 그 아래에 붙는다.
  - outbox 이벤트에 `rev`를 더하면 된다.

### obsolete(나중)
- `:Part.status`(`active|obsolete`)와 대체 품번 관계(예: `(:Part)-[:SUPERSEDED_BY]->(:Part)`)를 더하면 된다. 예약 상태(`used`)는 '번호의 운명'이고 부품의 수명과 별개라서, 부품이 obsolete가 돼도 `used`로 남는다. 이 분리 덕분에 이 CR의 모델이 obsolete를 막지 않는다.
- 그때 함께 고칠 곳: `find_candidates`(obsolete 제외 또는 표시), `link_to` 검사(obsolete 연결 금지 여부), 목록 필터.

### 기존 품번 들여오기(나중, `origin=import`)
- 들여오는 규칙(예약을 만들지, 접두어가 겹칠 때 어떻게 할지)은 **이 CR에서 정하지 않는다.** ERP 기존 품번이 `P-`로 시작할 수도 있어서, D-a2의 시드 규칙을 그대로 쓸 수 없다. 이 CR은 `origin`에 `import` 값 자리만 둔다(R1). 규칙은 들여오기를 설계할 때 정한다.

### 체크 디짓(D-d)
- 결정: **넣지 않는다.** `PartNoFormat`에 `check` 필드도 만들지 않는다(YAGNI).
  - 이 시스템 안에서 사람이 품번을 입력하는 곳은 `link_to`뿐이고, 대부분 후보 목록에서 고른다.
  - 직접 입력해도 존재 확인(`link_not_found`)과 핵심 속성 비교(`link_conflict`)가 '있지만 틀린 번호'를 잡는다.
  - 바코드(Code 128, QR)는 기호 체계 자체에 오류 검출이 있다.
- 반대 근거: 창고·MES·ERP에서 사람이 수기로 옮겨 적는 경로는 이 시스템의 검사를 거치지 않는다. 그 경로에서는 체크 디짓(예: ISO 7064 MOD 11-2, Luhn)이 한 자리 오타나 이웃 숫자 자리바꿈을 잡는다.
- **시한**: 나중에 넣으려면 형식이 13자 → 14자로 바뀐다. Q11 때문에 첫 운영 발급 뒤에는 바꿀 수 없으므로 **첫 운영 발급 전에만** 바꿀 수 있다(9절 위험). 그때는 `PartNoFormat`에 검사 방식을 더하고 `:Sequence`에도 기록한다.

---

## 7. 테스트와 완료 기준

### 단위(Neo4j 없이, `InMemoryProductRepo`와 fixtures 컴파일)
- 상태 전이 표 T0~T10 **행마다** 하나씩, 허용하지 않는 전이 표 **행마다** 하나씩
- 불변식 1~6을 단언하는 도우미를 두고, 전이 테스트가 끝날 때마다 부른다
- `PartNoFormat`: 형식(6자리·11자리 둘 다), `max`, 상한 초과, 0·음수 거부, `matches`, `seq_of`, `normalize_input`(전각 문자, 앞뒤 공백, 소문자). `VOID_REASONS`·`ORIGINS` 밖의 값 거부, `part_no_collision` 문자열 유지
- settings 검증: prefix 규칙 위반, digits 범위 밖, 모르는 키(`extra=forbid`)
- 형식 기록 판단의 다섯 경우(5절)
- seed load: 형식에 맞는 시드 → `used`(`origin=seed`, `review_id` null), `next` 올림. 접두어가 다른 시드(`B-10234`) → 예약 없음. **접두어는 같고 자릿수가 틀린 시드(`P-0000000001`) → 실패, 아무것도 쓰지 않음**(V1). 시드와 `origin=review` 예약 충돌 → 실패
- R2: 빈 번호 찾기가 `:Part`만 있는 번호(예약 없음)를 건너뜀
- 노드:
  - review: 반려하면 `void(rejected)`. 반려 외 조치는 폐기하지 않는다. 다시 실행해도 같다
  - review(R3): 폐기가 `record_resume`보다 먼저다. 가짜 `ProductRepo`의 `void_active_reservation`이 첫 호출에 일시 오류(`TRANSIENT_ERRORS`의 하나)를 내고 두 번째에 성공하면, 노드 재시도 뒤 `review_action`이 한 건이고 `review_task`가 `rejected`다. 폐기가 계속 실패하면 `review_task`는 `rejected`가 아니다
  - register: 신규 커밋 → `used`, 연결 커밋 → `void(linked)`, 충돌 → `void(part_no_collision)`, D-b 롤백, dry_run 뒤 `active` 그대로
- 연결 실패(`link_not_found`·`link_conflict`) 뒤 예약이 `active`로 남고, 이어서 신규 승인하면 **같은 번호**를 쓴다
- `link_to` 정규화: 정확 일치, 형식 오류 메시지(`format_valid=false`), 형식은 맞지만 없음(`format_valid=true`), 자동 0 채움 없음
- 새 예외 셋이 `retry.is_transient`에서 거짓이다
- 라우터는 바뀌지 않는다(기존 분기 테스트가 그대로 통과)

### 동시성(R6: 순서는 결정적인 테스트가 증명하고, 스레드 테스트는 보조)
1. **잠금 확인**(결정적, `@pytest.mark.neo4j`): 테스트가 순서를 정한다. tx1이 `LOCK_PART_SEQUENCE`를 실행한 채 열려 있는 동안, tx2가 짧은 트랜잭션 timeout으로 예약을 시도하면 잠금 대기로 실패한다. tx1을 커밋한 뒤 tx2를 다시 시도하면 다음 번호를 받는다. timeout은 대기를 끊는 데만 쓰고 순서를 정하는 데 쓰지 않는다.
2. **실행기 동기 모드 시나리오**(결정적): `runner.sync=True`. 서로 다른 검토 건 둘의 승인을 대기열에 넣고 테스트가 `run_pending()`으로 정한 순서로 돌린다. 두 품번이 다르고 연속이며 둘 다 `used`다. InMemory 백엔드와 Neo4j 백엔드 둘 다.
3. **스레드 동시 예약**(보조 스트레스 테스트, `@pytest.mark.neo4j`): 기존 `test_concurrent_reserve_for_same_review_gives_one_active`처럼 `threading.Event`로 시작만 맞추고 sleep은 쓰지 않는다. 라운드 5회, 검토 건 N(예: 4)개. **결과 불변식만** 검사한다: 번호 N개가 서로 다르다, `active` N개, `next = 시작 + N`. 어느 스레드가 어떤 번호를 받았는지(순서)는 단정하지 않는다.

### Neo4j(`@pytest.mark.neo4j`, testcontainers)
- T3·T4가 dry_run에서 롤백되는지(`register_mode=dry_run` 뒤 상태 `active`)
- `migrate reservations` 확장: 옛 모양 + `origin` 없음 + `active`+`:Part` → `origin=review`, `used`. 두 번 돌려도 같다
- seed load(위 단위 항목의 Neo4j 판)
- reconcile: 아래 검사 1~5와 `--apply`(T8), 다시 돌리면 0건

### reconcile 검사(새로 더함)
1. 종료된 검토 건의 `active` 예약: 운영 DB가 `rejected`이거나, `registered`인데 `part_no`가 예약 번호와 다름(연결). `--apply`면 T8
2. 오래된 `active` 예약: `created_at`이 `settings.reconcile.stale_reservation_days`(30, D-i)보다 오래되고 검토 건이 아직 진행 중. 보고만 한다
3. 불변식 4 위반: 현재 형식의 `:Part`인데 `used` 예약이 없음. 보고만 한다
4. 운영 DB `reserved_part_no`와 Neo4j의 그 검토 건(`origin=review`) 마지막 예약이 다름. 보고만 한다
5. `void(rejected)`인데 운영 DB 검토 건이 `rejected`가 아님(R3 순서에서 운영 DB 쓰기 전에 멈춘 건). 보고만 하고 `registry retry`를 안내한다

### gold와 기대값 변경 목록(승인된 사양 변경, U5)
근거: 이 CR의 Q5·Q8(사용자 직접 결정). 형식과 시드 번호가 바뀌어서 기대값이 바뀌는 것이고, 테스트를 통과시키려는 수정이 아니다. DECISIONS에 같은 근거로 기록한다.

| 파일 | 바뀌는 것 |
|---|---|
| `settings.yaml` | `part_no.digits: 6` → `11`(D-f, 한 줄) |
| `data/gold/spec_02_hexbolt_variant.json`, `spec_03_bom_sts.json`, `spec_04_flange_inch.json`, `spec_05_supplier_known.json` | `duplicate_of`, 후보 `part_no`, 설명 문구의 `B-10234`→`P-00000000001`, `F-2001`→`P-00000000003` |
| `data/seed/parts.yaml` | 5절 |
| `src/registry/contract_examples.py` → `contracts/examples/*.json` 12개(다시 생성) | 품번 예시. 파일 이름 `PartView.b10234.json`·`PartExport.b10234.json`도 바뀐다(생성기의 이름 규칙을 따름) |
| tests(U5 소유분): `tests/gold/test_check_gold.py`, `tests/unit/`(test_api, test_api_flow, test_decision, test_dedupe, test_demo_backend, test_evaluators, test_ids, test_ontology_diff, test_routing), `tests/integration/`(test_api_neo4j, test_dedupe_neo4j, test_eval_db, test_ontology_sync, test_product_web_neo4j), `tests/fixtures/injection/injection_spec.md` | 품번 리터럴(`B-10234`, `B-10235`, `F-2001`, `P-000001`류) |
| tests(U2·U3 소유분, U5에서 함께 바꿈): `test_reservation_neo4j.py`, `test_memory_product_repo.py`, `test_seed_load.py`, `test_register_neo4j.py`, `test_graph_paths.py`, `test_issues.py`, `scenarios.py` | 같은 리터럴. U2·U3는 이 파일들에서 **새 동작 테스트만** 더하고, 리터럴은 U5가 바꾼다. 그래서 같은 파일을 두 단위가 고치지만 순서가 겹치지 않는다(8절) |
| web: `web/src/test/review.test.tsx`, `web/src/components/Layout.tsx:253`·`web/src/pages/PartsPage.tsx:91`(검색 예시 문구) | 품번 리터럴 |
| docs: `docs/PRD.md`, `docs/DECISIONS.md` | U6 |

`CLAUDE.md` 용어 절의 `B-10234, P-000001` 예시(15행)는 사용자 영역이라 이 CR의 범위 밖이다(슈퍼바이저 동의).

### 완료 기준(cr-001을 test/temp에 머지하기 전)
- `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`, `uv run pytest -q` 모두 통과
- `pnpm --dir web typecheck`, `lint`, `test`, `build` 통과. `contract.gen.ts`에 차이 없음
- `uv run registry eval prepare && uv run registry reconcile` 보고 0건
- 데모 백엔드에서 업로드 → 신규 승인 → 목록·상세·중복 비교표에 13자 품번이 잘리지 않음(화면 확인)
- 시드 3건과 새 등록 1건이 `P-00000000001`~`P-00000000004`로 이어짐

---

## 8. 구현 분할과 브랜치(R4)

### 브랜치
- `test/temp`에서 통합 브랜치 `cr-001`을 딴다.
- U1~U6은 각자 worktree 브랜치(`cr-001-u1-format` 등)에서 일하고 `cr-001`로 머지한다.
- `test/temp`에는 U6이 끝나고 **전체 완료 기준(7절)을 통과한 `cr-001`만** 머지한다.
- BUG-001은 `cr-001`과 따로, `test/temp`에서 딴 브랜치에서 일하고 `test/temp`로 바로 머지한다.

### 실패 목록이 늘지 않았는지 확인하는 방법
1. `cr-001`을 딴 직후 기준선을 잡는다. `uv run pytest -q -rfE -m "not neo4j"`, `uv run pytest -q -rfE tests/gold`, `uv run pytest -q -rfE`(Docker), `pnpm --dir web test`의 실패 테스트 id를 정렬해 목록으로 만든다(기대: 비어 있음). 목록은 저장소가 아니라 머지 기록(PR 설명이나 슈퍼바이저 보고)에 남긴다.
2. 단위를 머지하기 직전에, 그 단위 브랜치를 `cr-001`에 머지한 결과(머지 커밋 후보)에서 같은 명령을 돌린다.
3. 새 실패 = (머지 후 실패) − (기준선 실패). 비어 있지 않으면 머지하지 않는다. 고친 실패는 기준선에서 뺀다.
4. 단위 자체의 완료 기준은 '그 단위가 더한 테스트 + 그 단위가 건드린 파일의 기존 테스트'다. 3이 전체를 지킨다.

D-f(형식 값은 U5에서 바꿈) 덕분에 U1~U4는 출력 형식과 시드를 바꾸지 않는다. 그래서 다른 단위가 맡은 테스트의 리터럴이 깨지지 않고, 3의 '새 실패'가 생기지 않는다.

### 단위

```
U1 형식·설정 ─▶ U2 저장소 ─┬─▶ U3 노드 ──┐
                           └─▶ U4 운영 도구 ┴─▶ U5 사양 데이터(형식 전환) ─▶ U6 문서
                                (U3 ‖ U4 병렬)
BUG-001: cr-001과 따로, 언제든 병렬
```

| 단위 | 내용 | 파일 | 선행 |
|---|---|---|---|
| U1 형식·설정 | `PartNoFormat`, `VOID_REASONS`·`ORIGINS`, 예외 셋, settings 절과 검증(`digits: 6`) | `settings.yaml`(절 추가), `src/registry/config.py`, 새 `src/registry/part_no.py`, 새 `tests/unit/test_part_no.py`, `tests/unit/test_config.py` | 없음 |
| U2 저장소 | 상태 기계(T0~T7), `origin`, `void_active_reservation`, R2, D-a·D-a2·D-b·D-c, 형식 기록 판단, 생성자 주입, seed load | `src/registry/stores/product_repo.py`, `product_queries.py`, `memory_product_repo.py`, `src/registry/ontology/loader.py`(`_write_seed`), `src/registry/context.py`, `tests/integration/test_reservation_neo4j.py`·`tests/unit/test_memory_product_repo.py`·`tests/integration/test_seed_load.py`(새 테스트 추가만), 새 `tests/unit/test_reservation_states.py` | U1 |
| U3 노드 | T5·T6(R3 순서), `link_to` 정규화와 `format_valid`, 메시지 키, 새 예외 재시도 안 됨 확인 | `src/registry/nodes/register.py`, `nodes/review.py`, `nodes/reserve_part_no.py`, `src/registry/issues.py`, `tests/integration/test_register_neo4j.py`·`tests/unit/test_graph_paths.py`·`tests/unit/test_issues.py`·`tests/scenarios.py`(새 테스트 추가만), 새 `tests/unit/test_reservation_flow.py`, 새 `tests/unit/test_runner_reservation.py`(동기 모드 시나리오) | U2 |
| U4 운영 도구 | reconcile 검사 1~5와 T8, migrate 확장(T9·T10), 컬럼 주석, CLI 도움말, settings `reconcile` 절(D-i) | `settings.yaml`(`reconcile` 절 추가), `src/registry/config.py`(`reconcile` 절 모델), `src/registry/service.py`, `src/registry/cli.py`, `src/registry/stores/reservation_migration.py`, `src/registry/stores/ops_repo.py`(주석만), 새 `tests/integration/test_reconcile_reservations.py`, 새 `tests/unit/test_reconcile.py` | U2 |
| U5 사양 데이터 | `digits: 11`, 시드 변환, 7절 표의 데이터·예시·테스트 리터럴 일괄 교체, 계약 예시 재생성, 웹 표시 확인, `eval prepare` | 7절 '기대값 변경 목록'의 파일 전부(+ 품번 열 폭이 필요하면 해당 화면) | U3, U4 |
| U6 문서 | PRD #nodes 의존 칸(review: OpsRepo, ProductRepo), #neo4j 표(`:Sequence`·`:PartReservation`), 10.6·10.7절, 예시 품번. DECISIONS(결정 표, 사양 변경 근거, migrate → reconcile 순서, outbox 키 둘, 리비전, obsolete, 체크 디짓, 개발 DB 초기화 절차와 '에이전트는 실행하지 않음' 문구(D-g), 미추적 시드의 새 형식 변환 안내(D-h)) | `docs/PRD.md`, `docs/DECISIONS.md` | U5(최종 번호 확정 뒤) |

같은 파일을 여러 단위가 고치는 경우는 셋이고, 모두 선후가 정해져 겹치지 않는다.
- `settings.yaml`: U1이 `part_no` 절을 더하고 → U4가 `reconcile` 절을 더하고 → U5가 `digits` 값 한 줄을 바꾼다. U1 → U4는 의존 순서(U1 → U2 → U4)로 정해져 있고, U3는 settings를 건드리지 않는다.
- `src/registry/config.py`: U1(`part_no` 모델) → U4(`reconcile` 모델). 같은 순서다.
- U2·U3 소유 테스트 파일: 그 단위가 새 테스트를 더하고, U5가 리터럴을 바꾼다.

U3와 U4는 서로 다른 파일만 고친다. U4는 `register.record_committed`와 U2의 `void_active_reservation`을 부르기만 한다.

**U3‖U4 접점 고정(V2)**: `nodes/register.py`는 U3가 고치는 파일이고, U4(`service.reconcile`)는 그 안의 `record_committed(ops, state, part_no, final_values) -> None`을 부른다. 두 단위가 병렬로 가는 동안 U3는 이 함수의 **이름·시그니처·동작을 바꾸지 않는다.** 바꿀 필요가 생기면 U3를 멈추고 슈퍼바이저에게 보고한다. 등록 순서 7을 기록하는 이 함수가 노드 모듈이 아니라 service 층에 있어야 맞는지는 이 CR에서 다루지 않는다(아래 후속 백로그).

---

## 9. 위험과 미결 사항

### 미결 결정(슈퍼바이저 opms-56이 정함, 2026-10-31. 사용자 직접 확인 대기)
1. 체크 디짓: 넣지 않는다. `check` 필드도 만들지 않는다(D-d)
2. 개발 DB 초기화: 사용자가 직접 한다. 절차는 5절(D-g)
3. 위임 답변: v2.1 내용 그대로
4. `data/demo_seed/`·`data/samples/`: 범위 밖(D-h)
5. CLAUDE.md 예시: 범위 밖
6. `reconcile.stale_reservation_days`: 30(D-i)

### 남은 확인
- **사용자 직접 승인**: 이 CR은 settings.yaml, Neo4j 그래프 모델, Protocol, gold 기대값을 바꾼다(CLAUDE.md '멈추고 물어볼 것'). 위 결정과 2절의 '위임' 행은 다른 세션을 거쳐 전달됐다. 이 문서를 쓴 세션은 사용자의 위임을 직접 확인하지 못했으므로, 사용자의 직접 승인을 받은 뒤 머리말을 '승인'으로 바꾼다.

### 검토 결과(설계 결정)
- D-b, D-c, D-e, D-f: 슈퍼바이저 동의
- D-a2: V1로 범위를 좁혀 동의(접두어가 다른 시드만 예약 없이 적재)

### 후속 백로그
- **CR-002 후보**: `:Part.created_by_review='seed'`와 `REFERS_TO.review_id='seed'` 표지값을 없앤다(`:Part`에도 `origin`). 아래 위험 '기존 `'seed'` 표지값' 참고.
- **후속(번호 미정)**: 등록 순서 7 기록(`record_committed`)을 노드 모듈에서 service 층으로 옮길지 검토한다(V2). reconcile이 노드 모듈을 import하는 의존이 생기기 때문이다.

### 위험
- **사양 변경이 넓다**: 리터럴 교체가 테스트 30여 개 파일에 걸친다. 기계적 치환에서 협력사 품번(`HB-0830` 등)이나 문서 표시 번호(`doc-0001`)를 잘못 바꿀 수 있다. 정해진 매핑 표(`B-10234`, `B-10235`, `F-2001`, `P-0000NN`)만 치환하고, 치환한 뒤 gold 결과의 경로(path)·판정(verdict)이 그대로인지 확인한다.
- **제품(확장 기능) 목업 id와 혼동**: `web/src/api/productMock.ts`의 제품 id(`P-0006` 등, 4자리)는 품번이 아니라 제품 목업의 키다. 치환 대상에서 빼야 한다. 새 품번(`P-` + 11자리)과 접두어가 같아 화면에서 헷갈릴 수 있다는 점은 제품 확장 기능(D8)을 실제로 연결할 때 다룬다.
- **`P-0000NN` 리터럴의 의미 차이**: 6자리 테스트 리터럴(`P-000201` 등, 순번 창 테스트)은 번호 자체가 검사 대상이다. 형식만 바꾸지 말고 `PartNoFormat.format(n)`으로 표현을 바꾼다.
- **review 노드의 Neo4j 의존**: review 노드가 처음으로 Neo4j에 쓴다. Neo4j가 없는 실행(gold, 단위 테스트)은 `InMemoryProductRepo`라 괜찮다. 운영에서 Neo4j가 계속 장애면 반려가 노드 오류가 된다. R3 순서라 운영 DB는 대기 상태로 남고, retry로 회복한다.
- **기존 `'seed'` 표지값**: 이 CR은 `:PartReservation`에서 표지값을 없애지만, 이미 있는 `:Part.created_by_review='seed'`와 `REFERS_TO.review_id='seed'`(`stores/seed.py`의 `SEED_REVIEW_ID`, `memory_product_repo.SEED_REVIEW`)는 그대로 둔다. 같은 원칙 13 문제라서 **CR-002 후보**(`:Part`에도 `origin`)로 남긴다. reconcile은 지금도 `parts_created_by_review`에서 시드를 빼고 있어 이 CR의 검사와 충돌하지 않는다.
- **체크 디짓 되돌리기 시한**: 체크 디짓을 넣지 않기로 했다(D-d). 나중에 필요해지면 형식이 바뀌므로 **첫 운영 발급 전에만** 바꿀 수 있다. 그 뒤에는 Q7·Q11 때문에 바꿀 수 없다.
- **`contract.gen.ts` 차이**: 예시만 바뀌어야 한다. 생성물에 차이가 나면 계약이 바뀐 것이므로 멈추고 보고한다.
- **길이**: 13자는 대표적인 ERP 자재번호 칸(예: SAP 자재번호 18자, 확장 시 40자)에 들어간다. 사내 ERP·라벨 프린터의 실제 칸 길이는 연동 때 확인한다.
- **병렬 처리(메모 9) 전제**: 이 CR의 동시성 테스트가 통과해도, 다중 프로세스에서의 sync와 등록 동시성(PRD #ops-db '동시성')은 여전히 범위 밖이다.

---

## 변경 이력
- **v1**(2026-10-31): 초안
- **v2**(2026-10-31): 슈퍼바이저 검토 R1~R7 반영
  - R1: `origin` 도입, 시드 `review_id=null`, 불변식 2 수정, `ORIGINS` 목록(2절 D-a, 3절 #storage·#neo4j, 5절, 6절)
  - R2: 빈 번호 찾기가 `:Part`도 건너뜀(2절, 3절 불변식 6, 7절)
  - R3: T6을 `record_resume`보다 먼저. PRD #nodes 의존 칸, 일시 오류 재시도 테스트, reconcile 검사 5(2절, 3절 #nodes·#runtime·전이 표, 4절, 7절, 8절 U6)
  - R4: 통합 브랜치 `cr-001`, 실패 목록 비교 방법(8절). 반영 중 단위 사이 실패를 없애려고 D-f(형식 값은 U5에서 전환)와 D-a2(형식이 다른 시드는 예약 없이 적재)를 더함(2절, 3절 #storage, 5절, 7절, 8절)
  - R5: 리비전(D-e), outbox `event_id`(ULID)와 `event_key` 분리, 길이 위험(6절, 9절)
  - R6: 동시성 테스트를 결정적 둘 + 보조 스트레스 하나로(7절)
  - R7: 미결 정리(9절)
- **v2.1**(2026-10-31): 아키텍처 검토 통과 조건 V1·V2 반영
  - V1: D-a2를 '현재 접두어로 시작하지 않는 시드'로 좁힘. 접두어가 같고 형식이 틀리면 seed load 실패. `import` 규칙은 정하지 않음(2절, 5절, 6절, 7절)
  - V2: U3‖U4 동안 `record_committed`의 이름·시그니처·동작 고정. service 층 이동은 후속(8절, 9절)
  - 후속 백로그 절 추가: CR-002 후보(`'seed'` 표지값 제거)(9절)
- **v3**(2026-10-31): 슈퍼바이저가 정한 미결 결정 반영. 사용자 직접 승인 대기
  - 9-1 체크 디짓 없음(D-d), 9-2 개발 DB는 사용자가 직접 초기화하고 절차는 DECISIONS에(D-g), 9-3 위임 답변 그대로, 9-4 미추적 데이터 범위 밖(D-h), 9-6 `stale_reservation_days: 30`을 U4가 추가(D-i)
  - 8절: settings.yaml·config.py를 고치는 단위 순서(U1 → U4 → U5), U4·U6 범위
  - 머리말: 승인 표시는 사용자 직접 확인 뒤로 미룸

---

## 구현 중 달라진 점

위 본문은 승인본(v3)이라 고치지 않는다. 구현(U1~U5)과 정리(U4b)에서 본문과 달라진 곳을 여기에 적는다. PRD와 `docs/DECISIONS.md`('CR-001 품번 체계' 절)는 구현을 기준으로 썼다.

### R3 회복 경로 정정(3절 #runtime, 7절 '노드' review(R3))
- 본문: review 노드(반려)의 Neo4j 일시 오류는 노드 재시도 정책이 노드를 다시 돌린다. 7절 테스트도 '가짜 `ProductRepo`가 첫 호출에 일시 오류를 내고 두 번째에 성공하면 노드 재시도 뒤 `review_action`이 한 건'이라고 썼다.
- 구현: review 노드는 interrupt를 품고 있어 노드 재시도 정책 대상(`retry.RETRY_NODES`)이 아니다. 재개 뒤 노드 안에서 다시 돌리면 재개 값을 잃고 다시 interrupt하기 때문이다.
- 실제 회복 경로: 폐기(`void_active_reservation`)가 실패하면 그 실행이 노드 오류로 끝나 검토 건이 `failed`가 되고, 운영 DB에는 `record_resume`의 쓰기가 하나도 들어가지 않으며, 예약은 `active`로 남는다. `registry retry`로 같은 thread를 입력 없이 다시 실행하면 LangGraph가 체크포인트의 재개 값으로 review를 다시 돌려 폐기 → 기록을 한다(다시 interrupt하지 않는다). 테스트는 '첫 시도 일시 오류 → retry 뒤 `review_action` 한 건, `review_task`는 `rejected`'와 '폐기가 계속 실패하면 `review_task`는 `rejected`가 아님'으로 고쳤다(`tests/unit/test_reservation_flow.py`).
- 바뀌지 않은 것: 쓰기 순서(폐기 → `record_resume`), 그 이유(부분 실패 때 운영 DB가 아직 대기 상태), 두 쓰기의 멱등성, reconcile 검사 5와 `registry retry` 안내.

### 정리(U4b)
- **예약 읽기 객체 주입**: reconcile의 예약 검사는 운영 도구 전용 읽기 Protocol `ReservationAudit`(`stores/reservation_audit.py`)로 읽는다. `ProductRepo` Protocol은 바꾸지 않았다(본문 3절 Protocol 표 그대로). 저장소를 조립하는 곳에서 제품 저장소와 짝이 맞는 구현을 함께 만들어 주입한다. 쓰기(T8)는 그대로 `ProductRepo.void_active_reservation`이다.
- **상수 통합**: 예약 종료 사유(`rejected`·`linked`·`part_no_collision`)와 출처(`review`·`seed`·`import`)의 값 이름을 `part_no.py` 한 곳에 두고 `VOID_REASONS`·`ORIGINS`를 그 상수로 만든다. 다른 모듈의 같은 문자열 상수와 쿼리 안의 리터럴(`'review'`)을 없앴다. `part_no_collision`이 이슈 코드와 같은 문자열이어야 한다는 것(Q9)은 테스트로 고정한다.
- **형식 인자 필수**: 본문 3절은 '두 구현 모두 `PartNoFormat`을 받는다'고만 썼다. 구현 중에는 생성자·seed load가 형식을 받지 않으면 `settings.yaml`을 읽는 기본값이 있었는데, 정리에서 형식 인자를 필수로 했다. 형식은 조립하는 곳(`settings.part_no`)에서만 온다.

### 모두 0인 번호 거부(3절 #storage `PartNoFormat`)
- 본문: `matches(s)`는 `^{re.escape(prefix)}\d{digits}$`, `seq_of`는 형식에 맞으면 순번.
- 구현: `P-00000000000`(모두 0)은 형식에 맞지 않는다(`seq_of`가 None, `matches`가 거짓). `format`이 낼 수 없는 번호(순번은 1부터)를 seed load·reconcile이 현재 형식으로 받아들이지 않게 했다. 그래서 시드에 `P-00000000000`이 있으면 V1(접두어는 같은데 형식이 틀림)로 seed load가 실패한다. 숫자 칸도 `\d`가 아니라 ASCII `[0-9]`만 받는다(`\d`는 전각 숫자 등 다른 문자 체계의 숫자도 받는다).
