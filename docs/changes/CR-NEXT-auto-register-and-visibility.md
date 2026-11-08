# CR-NEXT 이상 없는 후보의 자동 등록과 온톨로지·에이전트 가치 가시화

## 머리

- 상태: **초안 · 승인 전**(2026-11-07 작성, **2026-11-09 사용자 결정 D1~D6 반영**: 아래 '11/09 사용자 결정'). 이 문서는 설계서이고 코드·테스트·settings·contracts·web·기존 docs를 바꾸지 않았다
- CR 번호: 사용자가 부여한다(파일 이름의 `NEXT`는 그대로 둔다)
- 기준 커밋: `f9592a4`(KAN-84 브랜치 HEAD). 파일·함수 이름으로 적었고 코드와 다르면 코드를 따른다. 근거는 `decision.py`, `nodes/review.py`, `nodes/dedupe.py`, `similarity.py`, `lifecycle.py`, `issues.py`, `review_history.py`, `stores/ops_repo.py`, `api/auto_propose.py`, `data/gold`, `data/specs`, `data/samples`, `ontology/`를 직접 읽은 것이다
- 원문: 사용자가 받은 피드백 "온톨로지를 왜 쓰는지, 에이전트가 왜 들어가는지, 어디에 쓰이는지 모르겠다"(11/07). 방향은 **이상 없는 후보는 사람 검토 없이 자동 등록하고, 값이 없거나 이상하거나 중복 가능성이 있는 후보만 사람이 본다.** 동시에 온톨로지와 에이전트의 쓰임을 눈에 보이게 한다. 같은 날 추가 요구: **자동 승인된 건은 사유와 히스토리를 추적할 수 있어야 한다**(5절). **방향(11/09)**: 온톨로지와 에이전트를 쓰는 목적은 자동화다. 검증을 통과한 건은 LLM이 관여했어도 자동으로 처리하고, LLM 관여는 막는 조건이 아니라 나중에 이력에서 확인하는 기록으로 남긴다
- 같이 읽을 문서: `CR-NEXT-free-form-split.md`(LLM 분할 보조). 그 문서의 출처 태그(L14)·`split_origin`은 이 문서의 자동 정책이 **기록으로만** 읽는다(게이트 아님, 11/09 D1). 그 문서의 LLM 분할 보조(B)와 `llm_outcome`(L16)은 보류(11/09 D2)다. 두 문서의 구현 순서는 6절 끝에 합쳐 적었다. `CR-004-review-workflow.md`(결정 이력), `docs/DECISIONS.md` T3(자동 승인 범위)
- 기준 문서: CLAUDE.md(원칙 1·3·4·8·9·11·16), docs/PRD.md(#nodes 8절 review, #ops-db, #web-api)
- 이 문서의 성격: **결정과 구현 계획**이다. 구현하지 않는다. 승인 뒤 6절의 단위를 한 단위씩 구현한다. **켜는 것은 단계마다 사용자가 정한다**(초기 `off`). 몇 건에서 켜는가 같은 숫자 기준은 지금 정하지 않고 운영 지표(V2a)와 그림자 데이터를 본 뒤 정한다(11/09 D4)

### 11/09 사용자 결정(이 개정이 반영한 것)

2026-11-09 사용자가 확정한 결정이다. 기존 서술과 충돌하면 결정이 이긴다. 폐기된 결정·질문·문구는 지우지 않고 **'폐기(11/09 사용자 결정)'** 로 표시하고 이유를 한 줄 적었다. 기존 결정 번호(P·S·V·T·E)는 그대로 두고 새 결정은 P11·P12·S5·R1로 이어 붙였다. 질문 번호(Q)는 10절에서 다시 매겼다.

| 결정 | 내용 | 반영한 곳 |
| --- | --- | --- |
| D1 | LLM이 관여한 결과도 검증(C1~C9)을 통과하면 자동 처리한다. **LLM 관여는 게이트가 아니라 '기록'** 이다: 출처 태그를 끝까지 남기고 이력·검토 이력 화면에서 조회·표시만 한다. 유지되는 것: 후보가 2개 이상이거나 `ambiguous`인 문서는 LLM 여부와 무관하게 항상 사람이 분할을 확인한다(11/05 결정 M17) | C6, P2, 비목표, 5.1, 7·9절, 부록 A·B |
| D2 | 원칙 변경은 '(나) 자동 승인'만 먼저 한다. '(가) LLM 분할 보조'(원칙 3 변경)는 **보류**. 새 원칙은 한 문장: '승인 주체는 사람 또는 승인된 코드 정책(순수 함수)이며, LLM은 승인하지 않는다(지금 단계)'. 원칙 3 본문은 이번에 바꾸지 않는다 | 승인표, 6절, Q9, 부록 B |
| D3 | 자동 처리는 1건씩 순차로 한다. 단일 처리자가 승인 직전에 현재 마스터를 다시 조회해 confirmed든 suspected든 하나라도 있으면 사람에게 넘긴다. 동시 도착·같은 sha256의 진행 중 문서도 hold | P11, P12, C3, 1.2·4.2절, 6절 SQ, 7·8·9절 |
| D4 | 켜기는 settings 스위치 `off → shadow → live`. 안전 조건은 코드 고정이고 설정은 조이기만 한다. **숫자 기준은 지금 정하지 않고 데이터 후 결정**. 기본 `off`, `shadow`는 사람 검토를 그대로 두므로 먼저 켠다 | P7, S4, S5, 10절, 부록 A |
| D5 | **되돌리기(R1)는 live의 필수 선행 조건**: 잘못 등록된 품번을 삭제하지 않고 '무효' 표시하고 대체 품번에 잇는다. `:Part`에 상태 필드가 없어 Neo4j 모델 변경(승인 필요) | R1, 승인표, 6절 |
| D6 | 다음 단계 '온톨로지를 반영해 LLM이 승인하고 수정하는 시스템'의 방향(구현 아님) | 11절 |

**폐기·변경된 11/07 안 요약**: (1) 'LLM이 나눈 후보는 `REVIEW_MODE=auto`에서도 자동 승인되지 않는다'(`AUTO_BLOCKED_ORIGINS`)와 비목표의 'LLM·직접 나눈 후보의 자동 승인 영구 제외'는 폐기(D1: 자동화가 목적이라 LLM 관여를 게이트로 두지 않는다). (2) C6 '분할 출처' 차단은 '기록'으로 바뀌었다(D1). (3) 부록 B의 합친 문장·옛 Q13 연동은 폐기(D2: 새 원칙은 한 문장). (4) S4의 ≥100건·0건 켜는 기준과 옛 Q2·Q3·Q4(숫자)·Q6의 숫자는 폐기가 아니라 '데이터 후 결정'으로 이동(D4). (5) 옛 Q14(LLM 유래 후보만 막는다)는 삭제(D1로 `auto_decide`를 바꾸지 않음).

### 열린 질문 요약(11/09 재정리)

해결된 질문은 삭제했고, 숫자 기준은 '데이터 후 결정'(DA)으로 옮겼다. 상세와 이유는 10절.

| # | 질문 | 이 문서의 기본값 |
| --- | --- | --- |
| Q1 | 자동 조건의 '이상' 범위(경고 이슈·`suspected` 후보를 이상으로 볼지) | 이상으로 본다 |
| Q2 | 자동 연결(기존 품번에 자동으로 붙이기) | 하지 않는다 |
| Q3 | 보존 기간과 자동 승인 사유 노출 범위 | 삭제하지 않음, 기존 검토 화면과 같은 범위 |
| Q4 | 불변성을 DB 수준(트리거)으로도 막을지 | 앱 수준만 |
| Q5 | `map_class` trace id·정규화 규칙 식별자를 저장할지 | 저장하지 않음(D1로 감사 비중이 커져 shadow 중 재확인) |
| Q6 | 이해관계자 설명 자료 형식 | 1.1절을 `docs/`에 |
| Q7 | 운영 지표 화면 우선순위 | 사유 분포·중복 방지 먼저 |
| Q8 | 정책 이름·`ConsumerProfile` 도입 시점 | `auto-policy v1`, 프로필은 후속 |
| Q9 | **새 원칙 한 문장**(부록 B) 승인 | 한 문장, 원칙 3 본문 불변 |
| Q10 | 계약 버전 | 호환 검사 통과 시 "5" 유지 |
| Q11 | 정정 기록 입력 경로 | CLI 먼저, 웹은 SSO 뒤 |
| Q12 | **되돌리기(R1) 모델 상세**(대체 품번 필수 여부, 협력사 품번 연결 처리) | 대체 품번 선택, 협력사 품번은 대체 품번으로 따라간다 |
| Q13 | **순차 처리자의 보장 범위**(단일 서버 프로세스 가정) | 단일 프로세스, 둘 이상이면 live 금지를 운영 문서에 |

**데이터 후 결정**(지금 숫자를 정하지 않는다): DA1 `shadow → live` 켜는 기준(건수·기간·오판 허용), DA2 표본 검토 비율, DA3 일부 자동의 일일 상한, DA4 차단기 숫자, DA5 `min_class_score`, DA6 순차 처리자 대기 시간 한도

### 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것')

| 구분 | 변경 | 단위 |
| --- | --- | --- |
| **검토 관문의 정의**(PRD 8절, DECISIONS T3) | 지금 'T3 = 전건 검토, auto 모드는 평가 전용'이다. 이 CR은 **사람 검토 대신 코드 정책이 승인하는 경로**를 더한다. PRD 8절에 정책 관문 한 문단, DECISIONS T3 갱신. 켜기 전(`off`·`shadow`)에는 동작이 지금과 같다 | P1 |
| **CLAUDE.md 문구**(11/09 D2로 축소) | '무엇을 만드나'의 "담당자 검토를 거쳐" → "담당자 검토(또는 승인된 자동 정책의 판정과 감사 기록)를 거쳐". **새 원칙 한 문장**(승인은 사람 또는 승인된 코드 정책이 하고 LLM은 하지 않는다. 부록 B. **원칙 3 본문은 이번에 바꾸지 않는다**, 11/09 D2). 원칙 11에 새 순수 함수 `auto_policy.evaluate`를 더한다. `CR-NEXT-free-form-split`의 LLM 분할 보조용 원칙 3 문구는 보류(11/09 D2)라 같이 승인받지 않는다(Q9) | P1 |
| 운영 DB 스키마(Alembic) | 새 표 **`policy_decision`**(자동 정책 판정, 추가만)과 **`policy_correction`**(나중에 발견한 정정, 추가만). 기존 표·열은 바꾸지 않는다. 새 표 둘이 Alembic 개정 하나와 기존 SQLite 파일용 고정 DDL을 함께 바꾼다(CLAUDE.md 운영 DB 규칙) | N0 |
| 계약(`contracts.py`) | 선택 필드·새 모델만: `ReviewHistoryEntry.decided_by_kind`·`auto_policy`(A-20), 새 응답 `ReviewBasisView`(판단 근거, A-40), `MetricsOverview`(운영 지표, A-41), 정정 기록 요청·응답(A-42). 호환 검사가 통과하면 `contract_version` "5" 유지, 아니면 "6"(Q10) | N0 |
| Protocol | `OpsRepo`에 `record_policy_decision`·`policy_decisions_of`·`policy_stats`·`record_correction`·`corrections_of`·`inflight_same_source`(같은 sha256의 진행 중 문서, P12)를 더한다. 기존 시그니처는 바꾸지 않는다. **`ProductRepo`에 `void_part`(R1, 되돌리기)** 를 더한다 | N0·P2·R1 |
| settings.yaml | 새 `auto_register` 절(부록 A)과 `metrics` 절. **초기 `auto_register.mode: off`**. 조이기만 하는 값 `hold_split_origins`. 숫자는 모두 자리 표시이고 데이터 후 결정(D4) | N0 |
| State · 그래프 · `NODE_WRITES` · 이슈 코드 · resume 형식 · 무효화 표 | **없음.** 정책은 그래프 밖(실행기 훅)에서 돈다 | — |
| **Neo4j 그래프 모델**(R1, 11/09 D5) | 지금 `:Part`에는 상태 필드가 없다(`stores/product_queries.py`: 생성 때 `created_at`·`created_by_review`·`record_origin`·`blocking_key`와 값만 쓰고, `status`는 `:PartReservation`에만 있다). `:Part`에 `status`(`active`·`void`, 없으면 active로 읽는다)·`voided_at`·`void_reason`·`voided_by`와 간선 `(:Part)-[:SUPERSEDED_BY]->(:Part)`(대체 품번)를 더한다. 중복 후보 조회(`find_candidates`)·검색·목록은 무효 품번을 기본 제외한다. 삭제는 없고 기존 노드는 바뀌지 않는다(상태 없음 = active) | R1 |
| 의존성 · `ontology/` · 프롬프트 · `versions.lock` | **없음**(정책 잠금 파일 `auto_policy.lock`은 새 파일이고 프롬프트 잠금과 별개) | — |
| 테스트 기대값 | 기존 기대값은 바꾸지 않는다. `auto_decide`의 기존 테스트(suspected → 신규 승인 등)는 평가 전용 모드의 현재 동작이라 그대로 둔다 | — |

### 바꾸지 않는 것

그래프(노드 10개, 간선), State, `ReviewPayload`·resume 형식, 이슈 코드 등록부, 무효화 표, 승인 후 `reserve_part_no`·`register`의 동작(`:DedupeLock` 재판정 포함), 온톨로지, 프롬프트, 평가 전용 `REVIEW_MODE=auto`와 `auto_decide`(11/09 D1: LLM 유래 후보를 막던 `CR-NEXT-free-form-split` L15는 **폐기**라 `auto_decide`도 바뀌지 않는다). Neo4j는 R1의 `:Part` 상태·`SUPERSEDED_BY`만 바뀐다.

## 1. 배경과 현재 코드

### 1.1 왜 온톨로지와 에이전트인가(이해관계자용)

**한 줄 요약.** 같은 볼트를 협력사마다 다르게 적어 보냅니다. 온톨로지는 "이 표기는 이 뜻이다"를 적어 둔 **사내 사전과 규칙**이고, 에이전트(LLM)는 그 사전의 칸을 **문서에서 채워 오는 읽기 담당**입니다. 같은 부품인지 판단하고 번호를 주는 일은 사람이 쓴 규칙대로 **코드가** 합니다. 그래서 같은 부품에 번호가 두 개 생기는 것을 막습니다.

#### 같은 부품, 다섯 가지 모습

레포의 실제 파일입니다. 사내 마스터에는 `P-00000000001`이 이미 있습니다(`data/seed/parts.yaml`: 육각볼트, 나사 M8, 길이 30, 재질 SUS304, 표면 아연도금, 강도 A2-70).

| 어디서 온 문서 | 문서에 적힌 모습 | 사람 눈에는 | 이름만 비교하면 |
| --- | --- | --- | --- |
| 마스터 `P-00000000001` | 육각볼트 M8, 30, SUS304, 아연도금, A2-70 | 기준 | — |
| `spec_05_supplier_known.xlsx` | `Hex bolt` / `M8` / `30 mm` / `STS304` / `Zn` / `A2-70` | 같은 부품 | 영어 품명, `STS304`, `Zn`이 마스터 글자와 하나도 안 겹침 |
| `spec_02_hexbolt_variant.xlsx` | `Hex bolt` / `8mm` / `L=30mm` / `Stainless 304` / `Zn plating` / `A2-70` | 같은 부품 | `8mm`(나사 규격을 지름처럼 씀), `L=30mm`, `Stainless 304`, `Zn plating` |
| `spec_03_bom_sts.txt` | 한 줄: `BOLT, HEX M8-30 STS Zn` | 거의 같은 부품(재질은 `STS`라 304인지 316인지 모름) | 규격과 길이가 `M8-30`으로 붙어 있고 재질이 약어 |
| `sample_06_dup_p00000000004_synonyms.md` | `6각볼트` / `M6×20` / `STS304` / `Zn` / `A2-70` | 마스터 `P-00000000004`(M6, 20, SUS304, 아연도금, A2-70)와 같은 부품 | `6각볼트`≠`육각볼트`, `STS304`≠`SUS304`, `Zn`≠`아연도금` |

#### 온톨로지가 하는 일(정규화)

온톨로지 파일(`ontology/vocab/terms.csv`)에는 이런 사전이 있습니다. 예: `STS304`·`Stainless 304`·`스텐304`는 모두 개념 `SUS304`, `Zn`·`Zn plating`은 `ZincPlated`, `Hex bolt`·`BOLT HEX`·`6각볼트`는 클래스 `HexBolt`입니다. 단위(mm, inch)와 값의 규칙(M8의 피치는 1.25 또는 1.0 등)도 온톨로지에 있습니다. 파이프라인은 문서를 **같은 칸, 같은 값**으로 바꿉니다.

| 칸(핵심 속성) | spec_05 | spec_02 | spec_03 |
| --- | --- | --- | --- |
| 나사 규격 | `M8` | `8mm` → **M8**(추정, 경고 표시) | `M8-30`에서 **M8** |
| 길이 | `30 mm` → **30 mm** | `L=30mm` → **30 mm** | `M8-30`에서 **30 mm** |
| 재질 | `STS304` → **SUS304** | `Stainless 304` → **SUS304** | `STS` → 304/316 **모호**(비워 두고 후보 둘을 보임) |
| 표면처리 | `Zn` → **ZincPlated** | `Zn plating` → **ZincPlated** | `Zn` → **ZincPlated** |

핵심 속성(나사 규격·길이·재질·표면처리, `ontology/classes.yaml`)이 같아지면 **같은 차단 키**(나사 규격 `M8`)로 마스터에서 후보를 좁히고 값끼리 비교합니다(`dedupe`, 코드). 실제 gold 기대값(`data/gold`)은 이렇습니다.

| 문서 | 결과 | 이유 |
| --- | --- | --- |
| spec_05 | `P-00000000001`과 **확정 중복**(점수 1.0) | 문서의 협력사 품번 `HB-0830`이 마스터에 등록된 것과 같고 핵심 값도 같음 |
| spec_02 | `P-00000000001`과 **중복 의심**(점수 1.0) | 값은 모두 같지만 `8mm`를 M8로 **추정**했으므로 확정하지 않고 사람에게 묻도록 제한함 |
| spec_03 | `P-00000000001`과 **중복 의심**(점수 1.0) | 재질이 모호하므로 마찬가지로 확정하지 않음 |
| sample_06 | `P-00000000004`와 같은 부품으로 연결 승인이 의도된 사례(`data/samples/README.md`의 의도) | 동의어 표기를 사전이 같은 값으로 바꿈 |

#### 온톨로지가 없으면

- 이름이 비슷한지로 비교하면 위 표의 `Hex bolt`/`육각볼트`, `STS304`/`SUS304`, `Zn`/`아연도금`을 같다고 보지 못해 **새 품번이 하나 더 생깁니다.** 반대로 `M8×30 SUS304`와 `M8×30 SUS316`처럼 글자는 거의 같은데 다른 부품을 같다고 볼 위험도 있습니다
- 협력사 5곳이 5가지 표기를 쓰면 표기마다 규칙을 코드에 넣어야 하고, 부품 종류가 늘 때마다 코드를 고쳐야 합니다. 온톨로지는 이 지식을 **코드 밖 파일(관리자가 검토해 반영)**에 둡니다

#### 에이전트(LLM)가 하는 일과 하지 않는 일

| 하는 일(제안·읽기) | 하지 않는 일(코드가 한다) |
| --- | --- |
| 자유 양식 문서에서 온톨로지의 칸을 채우고 **원문 인용**을 붙임(`extract`) | 단위 변환, 표기 → 개념 코드 변환, 범위·형식 검사(`normalize`·`validate`) |
| 클래스 후보 중 하나를 고름(`map_class`) | 클래스 점수 계산(코드가 정한 공식. LLM이 낸 확신 수치는 쓰지 않음) |
| 줄글 문서에서 부품 경계를 제안(분할 보조, 별도 CR, **보류** 11/09) | 인용이 원문에 실제 있는지 확인, 중복 판정, 품번 발급, 등록 |
| 온톨로지에 없는 부품이면 **규칙 추가안**을 제안(별도 서비스) | 규칙 적용(관리자가 검토한 뒤 명령으로 반영. 자동 반영 경로 없음) |

LLM이 틀려도(인용이 원문에 없으면 값을 버리고 경고) 그 값이 등록으로 곧장 가지 못하게 **뒤의 코드 단계가 막습니다.** 에이전트는 "자유 양식의 문서"와 "엄격한 칸" 사이를 잇는 부분에만 쓰이고, 숫자를 계산하고 승인하고 번호를 주는 부분에는 쓰이지 않습니다.

#### 어디서 LLM을 부르나(파이프라인 그림)

```
문서(md·txt·xlsx·csv)
  │
  ├─ [그래프 앞] 분할 계획 ── 규칙(코드)이 부품 경계를 제안
  │                          └─ 규칙이 못 나눈 줄글: ★LLM 분할 보조(별도 CR, 보류 11/09). 후보가 2개 이상이면 규칙·LLM 모두 사람이 분할 확인(M17)
  ▼
 parse (코드) → map_class ★LLM이 클래스를 고름 · 코드가 점수 계산
              → extract   ★LLM이 칸을 채움 · 코드가 원문 인용을 검증
              → normalize (코드, 온톨로지 사전·단위)
              → validate  (코드, 온톨로지 규칙)
              → dedupe    (코드, 핵심 속성 비교)  ── 기존 품번과 같은가
              → stage_review
              → review    ◇ 사람이 승인 ─ 또는 ─ ◇ [이 CR] 자동 정책(코드)이 승인 ← LLM이 아님. 1건씩 순차, 승인 직전에 마스터 재조회
              → reserve_part_no (코드, 품번 예약)
              → register  (코드, :DedupeLock을 잡고 중복을 다시 판정한 뒤 등록)

[그래프 밖] 온톨로지 제안 ★LLM이 규칙 추가안을 씀 → 관리자가 검토·반영(자동 반영 없음)
```

★ = LLM을 부르는 곳(그림의 네 곳 중 분할 보조는 보류라 지금은 세 곳). ◇ = 승인하는 곳.

### 1.2 현재 코드(읽은 그대로)

| 위치 | 지금 동작 |
| --- | --- |
| `decision.auto_decide(state)` | 순수 함수. `REVIEW_MODE=auto`(`config.REVIEW_MODE`, 기본 `interrupt`)일 때 `nodes/review.py`가 interrupt 대신 부른다. **막는 것**: 직전 예약·등록에서 되돌아온 오류(`lifecycle.returned_issues`), `allowed_actions`에 approve 없음, `approve_blockers`(= 오류 등급의 state 이슈, `lifecycle.approve_blockers`) → `auto_hold`. **그 밖은 승인한다**: ① 경고 이슈가 있어도 통과 ② `verdict == "suspected"` 후보가 있어도 `link_to=None`으로 **신규 승인** ③ `confirmed` 후보가 있으면 1순위 품번으로 **자동 연결**(문서에서 읽은 협력사 품번으로만 confirmed면 보류). 결정자는 `AUTO_REVIEWER = "auto"` 한 문자열. 원문 근거 확인·분할 출처 확인·클래스 점수 기준은 없다 |
| `config.issue_levels`(settings) | 지금 `duplicate_confirmed`·`ambiguous`·`inferred`·`unit_assumed`·`supplier_part_mismatch`·`low_confidence`·`evidence_mismatch` 등은 **warning**이다. warning은 `approve_blockers`에 들지 않는다. 그래서 `auto_decide`가 "이상 있음"을 걸러 내지 못한다 |
| `DupCandidate.verdict` | `similarity.score_candidates`가 **`"confirmed"` 또는 `"suspected"`** 두 값만 만든다(`state.py`). 점수 ≥ `dedupe.confirmed`(0.95)이고 핵심 속성이 모두 값이 있고 추정이 아니면 confirmed, `dedupe.suspected`(0.70) 이상이면 suspected, 그 미만은 후보에서 버린다(상위 `top_k`=5). 요청 문구의 'probable'이라는 값은 코드에 없다. `State.duplicates`가 빈 리스트인 것이 '후보 0건'이다. 협력사 품번 일치는 `via="supplier_part_no"`, 점수 1.0 confirmed |
| 중복 조회가 일어났는가 | `dedupe`는 클래스가 없거나 `family_root`가 없으면(`similarity.dedupe_scope`가 None) **조회하지 않고 빈 리스트**를 낸다. 즉 `duplicates == []`만으로는 '검사해서 없었다'를 보장하지 못한다(4.1절 C3) |
| `review` 노드 | 판단은 `decision.py`, 노드는 interrupt와 재개 후 쓰기만 한다. 결정은 `ops.record_review_action(action_id="{review_id}-r{round}", reviewer, action, payload=dict(decision))`로 `review_action`에 남는다(멱등, 있으면 쓰지 않음). 재개 때 노드는 처음부터 다시 실행된다 |
| 서버 훅 선례 | `api/auto_start.py`(KAN-96), `api/auto_propose.py`(KAN-88). `Runner.subscribe_review(listener)`가 파이프라인 작업이 검토 대기로 끝난 뒤 그 작업 스레드에서(임대·펜스 밖) 부른다. 듣는 쪽은 상태를 다시 읽는다. 승인 요청은 `api/requests.resume(svc, review_id, "approve", body)`가 받는다(`action_id`·`review_round` 검사·작업 큐). CLI `registry run`에는 실행기가 없어 훅이 없다 |
| 결정 이력(A-20) | `review_history.history_view`가 `review_action`(결정)과 `review_payload`(다음 라운드의 이슈)로 `ReviewHistoryEntry`를 만든다. 사람과 자동을 **구분하는 필드가 없고** `reviewer` 문자열뿐이다. `reviewer`는 본인 확인이 없는 표시용 이름이다(누구든 "auto"를 입력할 수 있다) |
| 저장된 근거 | `review_payload`(라운드별 payload, `record_payload`가 `merge`라 같은 라운드를 다시 쓰면 덮어쓴다), `evidence`(속성별 **최신값**, 덮어씀), `evidence_event`(추가만, `event_key`로 멱등: `methods`·`confidence`·`trace_id`·`ontology_version`·`actor`·`raw_value`. **`raw_text`·`block_id`는 없다**), `review_task.model`·`prompt_versions`(검토 건을 만들 때의 `LLM_MODEL`과 프롬프트 version), `new_part_event`(신규 등록 사건), `job`(작업 시각), `source_doc`(보관 원본 키·SHA-256) |
| 추적 id | `extract`가 `Evidence.trace_id`(LangSmith trace id)를 값마다 남긴다. **`map_class`는 State에 trace id를 남기지 않는다**(`class_reason`·`class_signals`만). 분할 보조의 trace는 `plan_signals.llm_split`(별도 CR) |
| 사람 수정 | `overrides`의 값은 `methods=["human"]`이고 `evidence_event(stage="review", actor=reviewer)`가 남는다 |
| 등록 후 정정 | 등록된 품번의 속성값 정정은 PRD상 **확장 기능**이다(PRD 범위 절의 '확장 기능: 등록 후 속성 변경과 이력'). 지금 코드에는 정정 경로가 없다. 품번을 무효로 두는 최소 기능은 R1이 더한다(3.6절) |
| `register`의 중복 재판정(`stores/product_repo.py _create`, 11/09 코드 확인) | 신규 등록 때 `:DedupeLock`을 잡고 `find_candidates`로 같은 blocking key 후보를 다시 읽어 `rescore`(= `similarity.score_candidates`)한다. 그런데 **롤백하는 것은 `verdict == "confirmed"`뿐이다**(`duplicate_appeared`). `suspected`는 통과해 신규로 등록된다. 사람은 suspected 후보를 보고도 신규 승인할 수 있으므로 의도된 동작이다. 자동 경로는 사람이 볼 기회가 없으므로 P12가 승인 직전에 suspected까지 막는다 |
| `:Part`의 상태(11/09 코드 확인) | `:Part`에는 상태 필드가 없다. `status`는 `:PartReservation`(active·used·void)에만 있다. 등록된 품번을 '무효'로 두거나 대체 품번에 잇는 방법이 지금 없다(R1) |
| gold(`data/gold`) | 단일 부품 문서 8건 중 **이슈 0건·중복 후보 0건은 spec_01 하나뿐**이다. 나머지는 경고(02 `inferred`)·모호/필수값(03)·확정 중복(04, 05)·저신뢰(06, 07)·규칙 위반(08)이다. 이 8건은 함정을 일부러 넣은 시험 자료라 운영의 자동 비율을 예측하지 않는다 |

## 2. 목표와 비목표

### 목표

- 이상 없는 후보는 사람 검토 없이 등록하고, 값이 없거나 이상하거나 중복 가능성이 있는 후보는 **지금처럼 사람이 본다.** 오등록 0을 이기는 편향은 두지 않는다(보수적)
- 승인 주체는 LLM이 아니라 **코드의 순수 함수**다. LLM은 값을 읽고 제안했을 뿐이고 그 관여는 막는 조건이 아니라 **기록**이고 모두 추적된다(11/09 D1)
- 켜기 전에 **그림자 모드**로 정책이 했을 결정을 사람 결정과 비교해 근거를 모은다. 켠 뒤에도 표본 검토·차단기로 멈출 수 있다
- 자동 승인한 건은 **누가·무엇이·왜**를 나중에 서버 값으로 답할 수 있다(5절)
- 온톨로지와 에이전트의 쓰임을 보인다: 검토 화면의 '판단 근거' 패널, 운영 지표, 이해관계자 설명 자료
- 품번을 소비하는 시스템(ERP·PLM)이 늘어도 소비처별 조건을 더할 수 있게 정책을 전략으로 둔다
- 자동 처리는 **1건씩 순차**이고 승인 직전에 현재 마스터를 다시 조회한다(P11·P12, 11/09 D3)
- 잘못 등록된 품번을 **삭제하지 않고 무효 표시 + 대체 품번 연결**로 되돌릴 수 있다. 이것이 live의 필수 선행 조건이다(R1, 11/09 D5)
- 온톨로지와 에이전트를 쓰는 목적은 자동화다(11/09 D4). 켜기는 설정 스위치(`off → shadow → live`)로 하고 숫자 기준은 데이터를 본 뒤 정한다

### 비목표

- 자동 연결(기존 품번에 자동으로 붙이기). v1 정책은 중복 후보가 하나라도 있으면 사람이 본다(P5)
- LLM이 낸 confidence 수치·LLM의 '이상 없음' 판단으로 승인
- 반려·클래스 지정·수정의 자동화. 정책은 `approve`(신규 등록)만 낸다
- ~~LLM이 나눈 후보·사람이 직접 나눈 후보의 자동 승인(영구 제외, `split_origin`)~~ **폐기(11/09 사용자 결정)**: LLM 관여는 게이트가 아니라 기록이라 검증을 통과하면 자동 처리한다(D1). 분할이 2개 이상인 문서의 사람 분할 확인은 그대로다(M17)
- LLM이 승인하거나 값을 고치는 일. 지금 단계에서는 하지 않는다(단계 2, 11절)
- 등록 후 속성 정정 기능(PRD 확장). 이 CR은 정정을 **기록**하는 최소 경로와 품번 무효·대체 연결(R1)만 둔다
- 인증·SSO(검토자 구분은 지금처럼 이름 입력). 권한이 필요한 항목은 Q로 남긴다
- 온톨로지 제안의 자동 반영(원칙 2·'하지 말 것'은 그대로)

## 3. 결정 목록

### 3.1 P. 자동 등록 정책

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| P1 | **승인 주체는 순수 함수 `auto_policy.evaluate(inputs, cfg) -> PolicyVerdict`다.** 입력은 State 스냅샷과 스냅샷(CompiledOntology), 분할 출처, 서버가 읽은 건강 지표(차단기·일일 상한) 값이고 부수 효과·LLM·네트워크가 없다. 결과는 `eligible`, 조건별 `{code, passed, observed}`, `policy_version`이다. LLM이 낸 확신 수치는 입력에 없다 | 원칙 3(판정은 코드)·11(판단은 `decision.py` 패턴의 순수 함수). 같은 입력이면 같은 결과라 그림자 결과와 실제 결과가 같고 테스트로 못 박을 수 있다 | `auto_decide` 확장(평가 전용 함수에 운영 판단을 섞는다) |
| P2 | **자동 조건은 아래 아홉 가지를 전부 만족해야 한다**(4.1절 표). 하나라도 실패하면 `hold`(사람 검토)이고 실패한 조건 코드가 사유로 남는다. 핵심은 ① 이슈 0건(경고 포함) ② 중복 후보 0건(승인 직전 현재 마스터 재조회 포함)과 조회가 실제로 일어남 ③ 핵심·필수 속성의 원문 근거를 코드가 다시 검증 ④ 클래스 선택이 코드 점수와 신호를 통과 ⑤ 분할 신호가 있었는데 확인 없이 `single`로 진행한 문서는 제외(분할 출처는 판정에 **기록**, 11/09 D1) ⑥ 문서에서 읽은 협력사 품번 없음 ⑦ 첫 라운드·사람 손 안 탐 | 사용자 결정 11/07(⑤는 11/09 D1로 변경). `auto_decide`의 한계(1.2절)를 모두 닫는다. 경고도 '이상'으로 본다(Q1) | 오류만 막기(지금 `auto_decide`), 경고 중 일부만 허용 |
| P3 | **설정은 조이기만 한다.** 안전 조건은 코드에 있고 settings로 끄지 못한다. settings는 임계값(`min_class_score` 등)과 상한·단계 스위치만 가지고, 조건을 더 조이는 값(`hold_split_origins`)은 있어도 **느슨하게 하는 값은 없다**(11/09 D4). 조건이나 기본 임계가 바뀌면 `POLICY_VERSION`을 올리고, 조건 목록·임계의 지문을 `auto_policy.lock`에 두어 version을 그대로 두고 바꾸면 테스트가 깨진다(`versions.lock`과 같은 방식) | 원칙 1(매직 넘버 금지: 임계는 settings)과 '조건은 코드 고정, 설정은 조이기만'(11/09 D4)을 함께 지킨다. 정책이 조용히 바뀌면 판정 근거가 뒤섞인다 | 조건 on/off 설정; version 수동 관리 |
| P4 | **정책은 그래프 밖 실행기 훅으로 돈다.** `Runner.subscribe_review`로 구독하는 `api/auto_register.py`(auto_propose와 같은 모양)가 검토 대기가 된 건을 다시 읽고 `evaluate`를 부른다(`live`에서는 대기열 하나·처리자 하나의 순차 처리자가 이 일을 한 건씩 한다: P11). `live`이고 `eligible`이면 **사람이 누르는 것과 같은 승인 경로**(`requests.resume(..., "approve", body)`)로 제출한다. `review` 노드·`auto_decide`·`REVIEW_MODE`는 건드리지 않는다 | 그래프 안에서 하면 `review` 노드가 재개 때 처음부터 다시 실행되므로, 시간에 따라 달라지는 입력(차단기·상한)으로 판정이 바뀌면 사람이 준 재개 값이 자동 판정으로 덮일 수 있다. 훅은 이 경합이 없고 State·노드·무효화 표를 바꾸지 않는다. 기존 승인 경로를 쓰므로 `action_id`·STALE_ROUND·작업 직렬·`apply_decision`·`record_resume`·`review_history`가 그대로 적용된다 | 그래프에 자동 승인 노드(State·간선 변경); `review` 노드 안에서 판정(재개 경합) |
| P5 | **v1 정책은 자동 연결을 하지 않는다.** 중복 후보가 `confirmed`든 `suspected`든 하나라도 있으면 사람이 본다. 정책의 출력 행동은 `approve`(신규 등록) 하나다 | 오등록(같은 부품에 새 번호)과 오연결(다른 부품에 붙임)은 ERP·PLM이 품번을 쓰기 시작하면 비용이 크게 다르다. 오연결은 눈에 띄지 않고 번진다. 연결의 자동화는 별도 질문이다(Q2) | `confirmed`이고 점수 1.0이며 협력사 품번이 입력값인 건만 자동 연결(후속 후보) |
| P6 | **결정자는 `auto-policy v{N}`로 남는다**(`review_action.reviewer`, 이력 화면 표시). 단 **종류(사람/자동)는 이 문자열이 아니라 서버가 쓴 `policy_decision` 행의 존재로 판단한다.** `Reviewer`는 본인 확인이 없는 이름이라 사람이 같은 글자를 입력해도 자동으로 보이지 않는다 | 이름 사칭을 막는다(`auto`를 입력하는 것도 지금은 가능). 종류는 서버 값 | 문자열 접두사로 판별(위조 가능); 사람 이름 입력 거부(계약 변경) |
| P7 | **켜기는 3단 스위치다**: `off`(기본) → `shadow` → `live`. `shadow`는 사람 검토를 그대로 두고 정책이 했을 결정만 기록한다. `live`만 승인을 제출한다. **`live`는 R1(되돌리기)과 순차 처리자(P11)가 구현된 뒤에만 켠다**(11/09 D3·D5). 설정을 읽기만 하는 훅이라 재시작 없이 바꾸는 값이 아니고, 바꾸는 것은 사람이다 | 단계적 도입(S절). 켜기 판단은 사람이 하고 숫자 기준은 **데이터를 본 뒤 정한다**(S4, 11/09 D4) | 자동 승격(기준을 넘으면 코드가 `live`로) |
| P8 | **안전망은 그대로 둔다.** 승인 후 `reserve_part_no`(예약)와 `register`는 `:DedupeLock`을 잡고 중복을 다시 판정한다(원칙 15). 그 사이 같은 부품이 등록돼 `confirmed`가 되면 `duplicate_appeared`가 나서 payload 라운드 2가 열리고, 정책은 C1(첫 라운드만) 때문에 `hold`라 **사람이 본다**. 단 **이 재판정은 `confirmed`만 막는다**(`stores/product_repo.py _create`: `rescore` 결과 중 `verdict == "confirmed"`만 롤백하고 `suspected`는 통과해 신규로 등록된다. 사람이 suspected를 보고 신규 승인하는 것을 허용하는 동작이다). 그래서 자동 경로는 이 안전망에만 기대지 않고 승인 직전에 P12가 suspected까지 막는다 | 훅이 보는 것은 승인 순간의 스냅샷이고 등록 순간의 상태는 register가 다시 본다. 정책이 틀려도 마지막 관문이 한 번 더 있다(confirmed에 한함) | 정책이 등록 직전 상태도 판단(Neo4j를 읽는 정책 = 순수성 상실) |
| P9 | **상한과 차단기는 외부 값이라 순수 함수 밖에서 읽어 입력으로 넣는다.** 일일 자동 승인 상한(`max_per_day`)과 차단기 상태는 `policy_stats`(운영 DB 읽기)가 계산한 값을 `PolicyInputs.health`로 넘긴다. 차단기가 열렸거나 상한을 넘으면 조건 C9가 실패해 사람이 본다 | 순수성과 경합 방지(P4). 값은 판정 스냅샷에 남는다 | 판정 안에서 DB 조회 |
| P10 | **정책은 전략의 순서 있는 목록이다.** 조건 하나가 `ApprovalCondition` 함수이고 `CORE_CONDITIONS`(코드 상수, 끌 수 없음)에 소비처별 조건(`ConsumerProfile`)이 **더해지기만** 한다(7절 E1). v1은 코어 조건 아홉 가지뿐이다 | `split/rules.py`의 `SplitRule` 목록과 같은 패턴. ERP·PLM 확장(E절)을 코드 수정 없이 더한다 | 조건을 한 함수에 하드코딩 |
| P11 | **자동 처리는 1건씩 순차로 한다(11/09 D3).** 자동 승인 전용 **단일 처리자**(대기열 하나, 처리자 하나, `api/auto_register.py` 안)가 `live`에서 검토 대기 건을 한 건씩 꺼내 ① 건을 다시 읽고 ② 직전 재조회(P12)를 하고 ③ `evaluate` → 기록 → 제출하고 ④ **그 승인이 등록 또는 반환으로 끝날 때까지 기다린 뒤** 다음 건으로 간다. 훅(`subscribe_review` 리스너)은 `(review_id, review_round, State 스냅샷)`을 대기열에 넣기만 한다. 사람이 먼저 쥔 건·이미 처리된 건은 건너뛴다. 기다림에는 settings의 시간 한도가 있고(숫자는 데이터 후, DA6) 넘으면 그 건을 `submit_outcome = worker_timeout`으로 기록하고 **자동 처리를 멈춘다**(fail-closed. 남은 건은 사람 검토로 간다. 재개는 사람이 한다) | State의 `duplicates`는 그 건이 `dedupe`를 지난 시점의 스냅샷이라, 그 뒤 다른 건이 등록돼도 갱신되지 않는다. 같은 부품의 두 건이 거의 동시에 도착해 둘 다 '중복 없음'으로 통과하면 병렬 처리는 둘 다 신규 등록한다. 앞 건의 등록이 끝난 뒤에 다음 건이 현재 마스터를 읽으면 앞 건이 방금 만든 품번이 보인다. 처리 시간은 shadow 기간에 잰다(V2a의 처리 시간 지표) | 건별 병렬 + 등록 순간의 `:DedupeLock` 재판정만(suspected를 못 막는다, 1.2절); DB 잠금 키로 건 사이를 직렬화(스키마·Protocol이 늘고 처리자 하나보다 복잡하다) |
| P12 | **승인 직전에 현재 마스터를 다시 조회한다(11/09 D3).** 처리자는 제출 직전에 `dedupe` 노드와 **같은 조회·점수 함수**(`ProductRepo.find_by_supplier_part`·`find_candidates`, `similarity.dedupe_scope`·`score_candidates`)로 현재 마스터를 다시 읽는다(읽기 전용. 구현 때 `nodes/dedupe.py`의 조회 부분을 공유 함수로 뽑고 노드 동작은 바꾸지 않는다). 결과를 `PolicyInputs.fresh`로 넘겨 C3가 본다. **confirmed든 suspected든 하나라도 있으면 hold**(`duplicate_fresh`). 같은 sha256의 다른 문서가 아직 등록·반려로 끝나지 않았어도 hold(`inflight_same_source`, `OpsRepo.inflight_same_source`). 재조회 결과(후보 품번·verdict·점수)는 판정 스냅샷에 남는다. `shadow`도 같은 입력을 쓴다(읽기뿐이라 처리자 없이 된다) | `_create`는 confirmed만 막는다(1.2절). 자동 경로가 suspected까지 막지 않으면 사람이 봤다면 연결했을 건이 새 품번이 된다. 재조회는 읽기이고 정책은 그 결과를 값으로 받으므로 순수성이 유지된다(P9와 같은 방식). 남는 한계: 앞 건이 사람 검토 대기(hold)로 남아 아직 마스터에 없으면 서로 다른 파일의 같은 부품은 못 본다(같은 sha256만 막는다. 9절) | `register` 안에서 suspected까지 막기(사람 경로의 동작 변경, 회귀 위험); State의 `duplicates`만 믿기(스냅샷이 낡았다) |

### 3.2 S. 단계

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| S1 | **그림자 모드**: 모든 검토 대기 건에서 `evaluate`를 돌리고 `policy_decision(mode=shadow)`을 남긴다. 사람은 그대로 검토한다. 사람이 첫 라운드 결정을 내리면 (정책 결정, 사람 결정) 쌍을 비교해 일치/불일치와 **오판 유형**을 센다(4.3절). 사람 결정이 남기 전에는 쌍이 아니다 | 정책이 틀릴 때의 모양을 켜기 전에 본다. 실제 등록에는 영향이 없다 | 바로 `live`; 과거 건에 소급 적용(그때 payload가 덮어써졌을 수 있다) |
| S2 | **일부 자동**: `live`이되 좁은 조건에서만. 처음 단계(11/09 D1 완화책): **규칙 분할 문서와 단일 문서만**(`hold_split_origins`에 `llm`·`manual_from_llm`·`manual`을 넣어 시작, C6), 일일 상한 `max_per_day`, 표본 검토 비율은 높게 시작한다(숫자는 데이터 후 결정: DA2·DA3). 클래스·협력사로 좁히는 기준은 두지 않는다(원칙 1. 필요하면 온톨로지 속성으로, ontology 변경 승인) | 오판의 영향을 작게 시작한다 | 처음부터 전체 |
| S3 | **확장**: 상한과 표본 비율을 낮추고 조건 범위(규칙으로 나눈 다중 후보 등)를 넓힌다. 넓힐 때마다 그림자로 먼저 쓴 근거를 모은다 | 같은 사다리를 반복 | — |
| S4 | **켜는 기준의 숫자는 지금 정하지 않는다(11/09 D4).** `shadow → live`를 언제·몇 건에서 켜는가, 표본 비율, 차단기 숫자는 운영 지표(V2a)와 그림자 데이터를 본 뒤 사용자가 정한다(10.2절 '데이터 후 결정'). 이 문서가 정하는 것은 **무엇을 보고 정하는가**뿐이다: 4.3절의 일치·오판 유형별 건수(출처별로도), 보수적 보류율, 보류 사유 분포, 처리 시간. **폐기(11/09 사용자 결정)**: 이전 제안 '`eligible` ≥ 100건 + 사람 plain 승인이 아닌 건 0건'. 이유: 모집단을 보기 전에 숫자를 못 박지 않는다. 숫자를 정할 때 '0건 오판이 n건 연속이면 오판률 95% 상한은 약 3/n'이라는 계산은 참고할 수 있다 | '일치율 99%' 같은 말은 모집단이 얼마나 쉬운지에 따라 의미가 달라진다. 숫자는 데이터를 본 뒤 모집단과 함께 정한다 | 일치율만; 지금 숫자 확정 |
| S5 | **켜는 순서(11/09 D4).** 기본 `off`. `shadow`는 사람 검토를 그대로 두므로 정책 순수 함수와 기록(P1·P2)이 구현되면 **먼저 켠다**. `live`는 R1(되돌리기)과 순차 처리자가 구현되고 S4의 판단이 끝난 뒤에만 사용자가 켠다. 스위치는 settings 한 줄이고 `off`로 돌리면 즉시 사람 검토로 돌아간다 | shadow는 위험이 없고 근거를 모은다. live는 되돌릴 수단(R1)과 경합 방지(P11)가 있어야 한다 | 바로 live |

### 3.3 V. 가치 가시화

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| V1 | **검토 화면에 '판단 근거' 패널**(4.4절). 이미 있는 Evidence·`methods`·`class_signals`·`duplicates`를 재사용하고, 새로 필요한 것(적용된 온톨로지 규칙, 단계별 담당, 모델·프롬프트 버전)은 새 읽기 API A-40이 서버에서 만든다. 화면은 그리기만 한다 | 사용자 피드백의 핵심. 값마다 '어디서 읽었나(LLM) → 어떤 규칙으로 바꿨나(온톨로지) → 누가 판정했나(코드)'를 보인다 | `ReviewPayload` 확장(저장된 payload가 바뀐다) |
| V2 | **운영 지표 화면과 API A-41**(4.5절). 1단계는 **기존 표만으로** 계산 가능한 것(사람 검토 사유 분포, 중복 방지, 처리 시간, 제안 건수)이고 2단계는 정책 표가 쌓인 뒤의 것(자동 등록 비율 등)이다 | 정책 없이도 가치를 먼저 보인다. 새 열 없이 가능한 범위를 코드로 확인했다(표) | 한 번에 전부 |
| V3 | **이해관계자 설명 자료**는 이 문서 1.1절을 재사용한다(Q6: 형식) | 같은 사실을 두 곳에 쓰면 어긋난다 | 별도 슬라이드를 먼저 |

### 3.4 T. 추적성(5절의 결정은 5절에 모았다)

T1~T8은 5.2절 표에 있다.

### 3.5 E. ERP·PLM 확장

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| E1 | **정책을 소비처별로 조이는 `ConsumerProfile`.** 프로필은 코어 조건 위에 조건을 **더하기만** 하고 코어 조건을 빼지 못한다. 소비처가 늘면 프로필이 늘고 승인은 '모든 활성 프로필의 조건 통과'다. v1은 프로필 없음(기본 하나) | 품번을 쓰는 시스템이 늘수록 오등록의 비용이 커진다. 한 곳의 조건이 다른 곳 기준을 낮추지 못한다 | 시스템별 정책 복제 |
| E2 | 자동 조건이 **보수적이어야 하는 이유**를 문서로 남긴다(4.7절): 품번은 BOM·발주·재고·도면에 퍼진다. 잘못 등록된 품번은 '지우기'가 아니라 '되돌려 합치기'가 필요하다. R1이 최소 형태(무효 표시 + 대체 연결)를 더하고 속성 정정은 PRD상 아직 없다 | 정책은 적게 자동화하고 확신 있는 건만 자동화한다 | 높은 자동화율 목표 |

### 3.6 R. 되돌리기(11/09 D5)

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| R1 | **잘못 등록된 품번을 삭제하지 않고 '무효'로 표시하고 대체 품번에 잇는다. 이 기능은 live의 필수 선행 조건이다.** 최소 기능: `:Part.status`(`active`·`void`, 없으면 `active`), `voided_at`·`void_reason`(≤500자, 텍스트로만)·`voided_by`(이름 입력, 본인 확인 없음), 간선 `(:Part)-[:SUPERSEDED_BY]->(:Part)`(대체 품번, 선택. 자기 자신이나 무효 품번을 대체로 지정하면 거부). 쓰기는 `ProductRepo.void_part(part_no, replaced_by, reason, by)`(Protocol 추가) 한 트랜잭션, 멱등(같은 대체로 이미 무효면 그대로). 무효 품번은 ① `find_candidates`(중복 후보)·검색·목록·`count_by_class`의 기본 결과에서 빠진다(`include_void`로만 보인다) ② 상세에는 상태·사유·대체 품번을 보인다 ③ 협력사 품번(`REFERS_TO`)이 무효 품번을 가리키면 `SUPERSEDED_BY`를 따라 active 대체 품번으로 확정 후보를 낸다(없으면 후보 없음, Q12). 입구는 CLI `registry part void <part_no> [--replace-with P] --reason … --by 이름`(웹은 SSO 뒤, Q11과 같은 이유). 사건의 정본은 `:Part` 속성이고 `policy_correction`(T7)의 정정 기록이 그 사유를 이어서 차단기 근거가 된다 | 품번이 BOM·발주·재고·도면에 퍼지므로 지우면 참조가 끊긴다. '무효 + 대체 연결'은 '합치기'의 최소 형태다. 되돌릴 수단 없이 자동 등록을 켜면 오등록 한 건이 영구 오염이 된다. 속성 정정(PRD 확장)과 다른 범위다: 값은 고치지 않는다. 코드로 확인: `:Part`에 상태 필드가 없다(`stores/product_queries.py`) | 삭제(참조 끊김); 속성 정정 기능(범위가 크다); `:VoidPart` 같은 별도 라벨(라벨 이동이 제약·인덱스·모든 질의에 영향) |

## 4. 단위별 설계

### 4.1 정책 함수 `auto_policy.py`

위치는 `src/registry/auto_policy.py`(순수, State·스냅샷만). `neo4j`·SQLAlchemy·LLM을 import하지 않는다. 입력 `PolicyInputs`는 frozen dataclass로 `state`(Mapping), `snapshot`(CompiledOntology), `split_origin`(`CR-NEXT-free-form-split`의 `split_origin`), `health`(`PolicyHealth`: 차단기 열림 여부, 오늘 자동 승인 수), `fresh`(`PolicyFresh`: 처리자가 승인 직전에 읽은 현재 마스터의 중복 후보와 같은 sha256의 진행 중 문서 여부. 이 값도 서버가 읽어 값으로 넘긴다: P12), `cfg`(`AutoRegisterSettings`)다.

| 조건 | 실패 코드 | 통과 조건(코드로 검증) | 읽는 값 |
| --- | --- | --- | --- |
| C1 첫 라운드·무손길 | `not_first_round` | `decision.current_round(state) == 1`이고 `state.overrides`가 비었고 `lifecycle.returned_issues`가 비었다 | `review_round`, `overrides` |
| C2 이슈 0건 | `has_issues` | `lifecycle.active_issues(state) == []`(경고 포함), `lifecycle.approve_blockers`가 비었고 `"approve" in allowed_actions` | `issues_by_stage` |
| C3 중복 없음·조회됨 | `duplicate_candidate`, `dedupe_not_run`, `duplicate_fresh`, `inflight_same_source` | `state.duplicates == []`(verdict 값 무관) **그리고** `similarity.dedupe_scope(snapshot, class_code, normalized)`가 None이 아니다(조회 범위가 있었다) **그리고**(11/09 D3) `fresh.duplicates == []`(승인 직전 현재 마스터 재조회에서 confirmed·suspected 모두 0건) **그리고** `fresh.inflight_same_source == False`(같은 sha256의 다른 문서가 등록·반려로 끝나지 않은 채 남아 있지 않다) | `duplicates`, `class_code`, `fresh` |
| C4 원문 근거 | `evidence_unverified:{prop}` | 핵심 속성(`snapshot.key_properties`)과 필수 속성(`property_specs.required`) 각각: `normalized[k].value`가 None이 아니고 `presence == "stated"`, `evidence.block_id`·`raw_text`가 있고 **`evidence.in_block(blocks, block_id, raw_text)`이 참**(코드가 원문 블록에서 다시 확인), `methods`에 `"llm"` 또는 `"human"`이 하나라도 있고 `"code"`가 있다. 이슈 유무와 별개로 본다(방어를 겹쳐 둔다) | `normalized`, `blocks`, `property_specs` |
| C5 클래스 | `class_not_trusted` | `class_code`가 리프이고 `class_confidence >= cfg.min_class_score`(코드가 계산한 점수. LLM이 낸 수치 아님), `class_signals`의 `direct_term`·`distinguishing_ok`가 참이고 `competing`이 비었다 | `class_confidence`, `class_signals` |
| C6 분할 신호 점검(출처는 기록) | `split_signal_unresolved`, `split_unreadable`, `split_origin_held` | **11/09 D1로 분할 출처가 `llm`이어도 이 조건은 실패하지 않는다. 출처(`split_origin`)는 `observed`와 판정 스냅샷에 기록만 한다.** 실패하는 경우는 셋뿐이다. ① 분할 신호가 있었는데(규칙의 `reasons`, 줄글 신호) 사람의 분할 확인 없이 `single`로 진행한 문서(`split_signal_unresolved`). LLM 분할 보조(보류)가 켜진 뒤에는 신호가 있어 호출했는데 `none`·`invalid`·`error`·`skipped`로 폴백한 문서가 여기에 든다. ② 후보 번호가 있는데 계획을 읽을 수 없어 출처를 기록할 수 없다(`split_unreadable`, fail-closed: 기록 없이 자동 승인하면 추적성 요건을 어긴다). ③ settings `auto_register.hold_split_origins`(코드 기본은 빈 목록 = 출처로는 막지 않음, 시작값은 부록 A. **조이기만 하는 값**)에 든 출처(`split_origin_held`). 첫 단계는 `llm`·`manual_from_llm`·`manual`을 넣어 규칙 분할+단일 문서만 자동 대상으로 한다(S2). 다중 후보(`candidate_no`가 있음)는 분할 확인이 끝난 문서뿐이다(후보 2개 이상·`ambiguous`는 LLM 여부와 무관하게 항상 사람이 분할을 확인: 11/05 M17) | `split_origin`, `plan_signals` |
| C7 협력사 품번 | `doc_supplier_part_no` | `doc_supplier_part_no.value`가 None이다. 값이 있으면 사람 확인(`confirm_doc_supplier_part_no`)이 필요한데 첫 라운드에는 있을 수 없으므로 사람이 본다 | `doc_supplier_part_no` |
| C8 온톨로지 최신 | `ontology_stale` | `state.ontology_version`이 현재 버전이다(`ontology_changed` 재고정이 필요한 건은 사람이 본다) | `ontology_version` |
| C9 건강 | `breaker_open`, `daily_cap` | `health.breaker_open == False`이고 `health.auto_today < cfg.max_per_day` | `health` |

판정은 `eligible = all(passed)`이다. 실패해도 **끝까지 모든 조건을 평가**해 사유를 모두 남긴다(첫 실패에서 멈추지 않는다. 사람 검토 사유 분포와 그림자 비교에 모두 필요하다). `mode == off`이면 훅이 `evaluate`를 부르지 않는다(조건이 아니라 훅의 스위치다).

참고(11/09 코드 확인): 핵심 속성은 `ontology/classes.yaml`의 `threadSize`·`length`·`material`·`surfaceTreatment`이고, `pitch`는 `ontology/constraints.yaml`에서 `required: false`이며 핵심 속성이 아니다. 피치가 비어 있어도 C4(핵심·필수 속성)에는 걸리지 않는다.

**관찰값(`observed`)** 은 숫자·불리언·코드·속성 키만 담는다: 이슈 코드 목록, 후보 수와 verdict별 개수, 속성별 `{prop_key, block_id, raw_text_sha256 앞 16자, verified}`, 클래스 점수와 신호, `split_origin`(기록), 직전 재조회의 후보 품번·verdict·점수. 문서 본문 구절은 담지 않는다(원문 구절은 같은 라운드의 `review_payload`와 보관 원본에 있다. 원칙 16).

### 4.2 연결: 기록과 제출

`api/auto_register.py`가 `subscribe_review` 리스너다. `shadow`는 아래 1~4를 리스너 안에서 바로 하고(제출 없음), `live`에서는 **리스너가 `(review_id, review_round, State 스냅샷)`을 대기열에 넣기만 하고 단일 처리자(P11)가 한 건씩** 1~5를 한다. 순서:

1. `ops.get_review_task`·`current_payload`로 상태를 **다시 읽는다**. 상태가 `in_review`이고 payload가 이 훅이 아직 처리하지 않은 라운드일 때만 계속한다
2. **정책 입력은 그래프 State 값이다.** 저장된 `review_payload`만으로는 모자란다: C7의 `doc_supplier_part_no`는 State에만 있고 운영 DB·payload에 없으며(`grep`으로 확인), C1의 `overrides`와 C4의 `presence`·`methods`도 State가 정본이다. 그래서 훅은 실행기가 돌린 결과의 State(`service.RunResult.state`: `_drive`가 이미 `graph.get_state`로 읽어 둔 값)를 받아야 한다. 지금 `subscribe_review` 콜백은 `review_id`만 받으므로 **실행기 내부에서 State를 함께 넘기도록 콜백 인자를 늘리는 변경**이 필요하다(Protocol·계약 변경은 아니다. 구현 때 `runner.py`를 읽고 정하며, 안 되면 실행기 스레드에서 `graph.get_state`를 한 번 읽는다). API 요청 스레드는 체크포인터를 읽지 않는다(원칙은 그대로). 이 훅은 실행기 작업 스레드에서 돈다
3. `split_origin`을 `ops.doc_plan(doc_id)`로 읽고 `health`를 `ops.policy_stats(policy_version, since)`로 읽는다. **`fresh`(P12)**: 현재 마스터를 `dedupe`와 같은 조회·점수 함수로 다시 읽고, 같은 sha256의 진행 중 문서를 `ops.inflight_same_source`로 읽는다
4. `evaluate` → `ops.record_policy_decision(...)`(멱등 키 `{review_id}-r{round}-v{version}-{mode}`, 있으면 쓰지 않음)
5. `mode == live`이고 `eligible`이면 `requests.resume(svc, review_id, "approve", {reviewer: "auto-policy v{N}", review_round, link_to: null, action_id: ...})`. 이미 사람이 열어 `processing`이면 제출이 거절되고 정책은 포기한다(사람이 이긴다). 거절 사유는 로그와 `policy_decision.submit_outcome`(`submitted`·`lost_to_human`·`queue_full`·`worker_timeout`)에 남긴다. 제출 뒤 처리자는 그 건이 등록(`registered`) 또는 반환(라운드 2·실패)으로 바뀔 때까지 `ops.get_review_task`를 다시 읽어 기다리고, 끝나면 다음 건으로 간다(P11). 시간 한도를 넘으면 `worker_timeout`을 기록하고 자동 처리를 멈춘다

`policy_decision` 행은 제출 **전에** 쓴다(제출이 실패해도 판정은 남는다). 제출이 두 번 가도 `action_id`가 같아 한 번만 처리된다. 서버가 그 사이 죽어 판정만 남고 제출이 없는 경우는 reconcile이 정보 줄로 알린다(5.7절).

`shadow`에서는 5번을 하지 않는다. 사람 결정이 나면(`review_action`) 다음 조회 때 쌍을 맞춘다(저장하지 않고 질의로 계산).

### 4.3 그림자 비교와 오판 유형

(정책 결정, 사람 첫 라운드 결정) 쌍을 **질의로** 만든다: `policy_decision(shadow, round 1)` ⋈ `review_action(review_id, round 1)`.

| 정책 | 사람 | 분류 | 뜻 |
| --- | --- | --- | --- |
| eligible | `approve`, `link_to` 없음, 수정 없음 | **일치(plain)** | 자동했어도 같은 결과 |
| eligible | `approve`지만 그 전에 `edit`(`draft_edit`·`evidence_event(stage=review)`)이 있었음 | **오판: 값 수정** | 정책이 놓친 값 오류 |
| eligible | `approve` + `link_to` | **오판: 중복 놓침** | C3가 놓친 중복 |
| eligible | `set_class` | **오판: 클래스** | C5가 놓침 |
| eligible | `reject` | **오판: 반려** | 문서/부품 자체가 아님 |
| hold | plain 승인 | **보수적 보류**(자동화 가능했던 건) | 자동화 여지(적중 못 한 비율) |
| hold | 그 밖 | 일치(사람이 필요했음) | — |

보류의 사유 분포(`conditions`의 실패 코드)가 "사람이 왜 봐야 하나"의 데이터다. 이 표의 건수(분할 출처별로도 센다)가 S4에서 사람이 켜는 근거를 보는 자료다. 숫자 기준은 데이터 후 결정이다(D4). 사람의 plain 승인이 훑어보기일 수 있다는 한계는 9절에 있다.

### 4.4 판단 근거 패널(V1, A-40 `GET /reviews/{review_id}/basis`)

검토 화면 오른쪽에 접이식 패널을 둔다. 서버가 `ReviewBasisView`로 준다. 화면은 이 값을 그린다.

| 보이는 것 | 재사용(기존 서버 값) | 새로 필요한 서버 값 |
| --- | --- | --- |
| 속성마다 **어디서 읽었나** | `PropertyView.raw_text`·`block_id`(원문 인용·블록), `methods`(`["llm","code"]`면 'LLM이 읽고 코드가 정규화', `["human"]`이면 '사람') | 없음 |
| **정규화 전 → 후** | `raw_value` → `value`·`unit`, `note`(복합 표기 분해 등) | 없음 |
| **어떤 온톨로지 규칙이 값을 바꿨나**(예: `STS304` → `SUS304`: 별칭 규칙 / `inch` → `mm`: 단위 변환 / `8mm` → `M8`: 값 패턴) | 없음. 지금은 `note`에 일부 문구(`'8mm'을(를) M8(으)로 추정`, `기준 단위로 간주`)가 있을 뿐 **적용된 규칙의 식별자는 어디에도 저장되지 않는다**(`normalizing.py`) | `PropertyBasis.rule: {kind: concept_alias \| unit_conversion \| value_pattern \| none, ref, from, to}`. 저장하지 않고 **읽을 때 순수 함수 `explain_normalization(snapshot, spec, raw_value, raw_unit)`로 같은 스냅샷에 대해 다시 계산한다**(정규화가 결정적이라 같은 결과). 고정 버전의 스냅샷을 쓰므로 State·DB 변경이 없다. 온톨로지 라벨은 신뢰할 수 있는 문장, 문서 구절은 텍스트로만 |
| **분류 근거** | `class_info.signals`(직접 표기·구분 근거·경쟁 후보), `confidence`(코드 점수), `class_info.reason`(LLM이 쓴 문장 → **텍스트로만**, 판정에 쓰지 않는 참고라고 표시) | 없음 |
| **중복 판단 근거** | `duplicates[].matched`·`conflicts`·`via`·`score`·`capped`·`verdict` | 없음 |
| **단계별 누가 했나**(LLM / 코드 / 사람) | 없음 | `stages: [{stage, actor, detail}]`. 고정 표(코드가 가진 단계 이름 → 담당)와 `methods`로 만든다. 예: map_class = LLM이 고름 + 코드가 점수, extract = LLM이 읽음 + 코드가 인용 검증, normalize/validate/dedupe = 코드, 분할 = 규칙/LLM/사람(`split_origin`), 승인 = 사람 또는 `auto-policy vN`(`policy_decision`) |
| **모델·프롬프트·추적** | `Evidence.trace_id`(속성별), `review_task.model`·`prompt_versions` | 응답에 `model`, `prompt_versions`, 속성별 `trace_id`, 분할 보조의 `plan_signals.llm_split.{model, prompt_version, trace_id}`를 모아 싣는다. **`map_class`의 trace id는 저장돼 있지 않다**: 검토 건의 LangSmith thread(`tracing.thread_location`)로 찾는다고 표시한다. 저장하려면 State 변경이 필요해 하지 않는다(Q5) |
| **자동 승인 사유** | — | 있으면 `policy_decision`의 조건별 통과/실패(5.5절과 같은 값) |

API는 운영 DB(`review_payload`·`review_task`·`source_doc`·`policy_decision`)와 온톨로지 스냅샷 캐시만 읽는다(체크포인터·파일을 읽지 않는다). 옛 계약 버전 payload면 409 `PAYLOAD_OUTDATED`로 A-17과 같게 처리한다.

### 4.5 운영 지표(V2, A-41 `GET /metrics/overview?since&until`)와 화면

기간(`metrics.max_window_days`, 기본 90일 상한)을 받아 서버가 계산해 준다. 데이터 출처를 코드로 확인했다.

| 지표 | 원천 | 지금 가능 | 새로 필요 |
| --- | --- | --- | --- |
| **자동 등록 비율** | `policy_decision(mode=live, eligible, submit_outcome=submitted)` ⋈ `review_task(status=registered)` ÷ 등록 건수 | 아니오(정책 전). `REVIEW_MODE=auto`의 `reviewer == "auto"`는 평가 전용이라 쓰지 않는다 | `policy_decision`(N0) |
| **사람 검토 사유 분포** | 1단계: `review_task.queue_group`(`class_pending`·`blocked`·`pending_edits`·`link_required`·`approvable`)과 첫 라운드 `review_payload.issues[].code`·`duplicates` 개수(Python 집계, 상한 `metrics.max_rows`) / 2단계: `policy_decision.conditions` 실패 코드 | **예**(1단계). 단 `queue_group`은 지금 payload의 묶음이라 시점이 다를 수 있어 첫 라운드 payload를 쓴다 | 2단계는 N0 |
| **중복 방지 건수** | 사람이 연결: `review_action(action=approve)`의 `payload.link_to` 비어 있지 않음. 중복 후보가 떠서 사람이 본 건: 첫 라운드 payload의 `duplicates` 비어 있지 않음. 등록 순간 막힘: `duplicate_appeared`·`duplicate_unresolved` 이슈가 나온 payload | **예** | 없음 |
| **자동 연결 건** | v1 정책은 0(P5). 평가 모드 `auto`의 연결은 평가 전용이라 집계에서 제외 | 해당 없음 | — |
| **LLM 관여 자동 등록**(11/09 D1) | 분할 출처별·LLM 관여 단계별 자동 등록 수와 그중 정정·표본 오판 수: `policy_decision.conditions.observed`(`split_origin`)·`llm_involvement` ⋈ `policy_correction` | 아니오(정책 뒤) | `policy_decision`(N0), 집계는 V2b |
| **온톨로지가 값을 바꾼 횟수** | `evidence_event(stage=normalize, actor=code)` 중 `raw_value != value` 또는 단위 변환(`unit`이 달라진 행) 수. 정규화 **규칙별 횟수**는 규칙 식별자가 저장되지 않아 불가 | 부분(바뀐 값 수) | 규칙별은 읽을 때 재계산 비용이 크다: 표본으로만(A-40 단건) 또는 후속(Q5) |
| **온톨로지 제안 건수** | `ontology_proposal`(상태별), `ontology_proposal_decision` | **예** | 없음 |
| **처리 시간** | 대기 포함 전체: `source_doc.uploaded_at` → 등록 시각(`new_part_event.created_at` 또는 `review_task.updated_at`가 등록 때). 파이프라인 실행: `job`(`kind in start,retry,approve`)의 `claimed_at`~`updated_at`. 사람 대기: 첫 `review_payload.created_at` → `review_action.created_at` | **예**(근사) | — |
| **LLM 호출 수** | `evidence_event(actor=llm)`의 서로 다른 `(review_id, retry_count)` 수 + 분할 보조 `plan_signals.llm_split.calls`. 토큰·비용은 저장되지 않음(LangSmith) | 부분 | 토큰은 LangSmith 쪽 |

화면(`MetricsPage`)은 카드 몇 개와 표다(새 UI 라이브러리 없음). 판단은 서버 값이다. 사람/자동은 `policy_decision`으로 가르고 **집계 수치에는 모수·기간·'표본 아님'을 같이 표시**한다. 자동 비율이 높아 보이게 하는 지표(건수만)를 단독으로 두지 않고, 같은 화면에 정정 건수와 표본 오판 수를 나란히 둔다.

### 4.6 켜는 절차(요약)

(1) `shadow`로 켠다(사람 검토를 그대로 두므로 R1·순차 처리자 없이도 된다). (2) S4가 말하는 자료(`registry policy report`: 4.3절 표, 사유 분포, 보수적 보류율)를 사람이 읽는다. (3) R1(되돌리기)과 순차 처리자가 구현된 뒤 사람이 `live`로 바꾼다(좁은 조건: S2. 숫자는 데이터 후). (4) 표본 검토·차단기가 운영한다. 어느 단계든 `off`로 돌리면 즉시 사람 검토로 돌아간다(이미 자동 승인된 건은 그대로 두고 정정 절차나 R1로 간다).

### 4.7 ERP·PLM 확장과 보수성

품번은 등록 뒤 BOM·발주·재고·도면·변경 통지로 퍼진다. 잘못 등록된 품번(같은 부품의 두 번째 번호)은 '지우기'가 아니라 이미 쓰는 쪽을 모두 찾아 **합치기**가 필요하다. R1이 최소 형태(무효 표시 + 대체 품번 연결)를 더하지만 이미 쓰는 쪽을 찾아 바꾸는 일은 이 시스템 밖이다. 그래서 자동 조건은 보수적이다: 경고 하나만 있어도 사람이 보고, 중복 후보가 하나라도 있으면(승인 직전 재조회 포함) 사람이 보며, 분할이 2개 이상이면 사람이 분할을 확인한다. LLM이 관여한 값·경계는 막는 조건이 아니라 기록이다(D1). 소비처가 늘면 E1의 프로필로 조건을 **더한다**(예: ERP는 단위 환산 계수가 있어야 하고, PLM은 도면 번호가 있어야 한다: 이 조건은 온톨로지의 필수 속성으로 표현되므로 코드가 아니라 온톨로지 데이터를 바꾼다). 정책은 소비처를 이름으로 분기하지 않고 프로필 목록을 순회한다(원칙 1).

## 5. 추적성 (사용자 요구 11/07: 자동 승인된 건은 사유와 히스토리를 추적할 수 있어야 한다)

### 5.1 먼저 구분: 누가 승인하고 LLM은 무엇을 했나

**자동 승인은 LLM이 하지 않는다.** 승인은 코드의 순수 함수(`auto_policy.evaluate`)가 정해진 조건을 검사해서 한다(원칙 3: 변환·병합·점수·판정은 코드). LLM은 그 전에 문서에서 값을 읽고(`extract`), 클래스를 고르고(`map_class`), 경우에 따라 부품 경계를 제안했을 뿐이다(분할 보조). 그러므로 추적해야 하는 것은 두 가지로 나뉜다. ① **판정의 추적**: 어떤 정책 버전이 어떤 조건을 어떤 값으로 검사해 통과시켰나(코드 판정). ② **관여의 추적**: 그 후보의 어떤 값·분할이 어떤 LLM 단계에서, 어떤 모델·프롬프트 버전·trace로 나왔나. 두 기록은 `(review_id, review_round)`로 이어진다. 'LLM이 승인했다'는 기록은 만들지 않고, 화면에도 그렇게 쓰지 않는다. **LLM 관여는 막는 조건이 아니라 기록이다(11/09 D1).** 값·분할·클래스에 LLM이 관여했어도 검증(C1~C9)을 통과하면 자동 처리하고, 그 사실(어느 단계가 어느 모델·프롬프트 버전·trace로 무엇을 냈나, 원문 근거)을 이력과 검토 이력 화면에서 확인할 수 있게 남긴다. 아래 T·5.4·5.5는 게이트가 아니라 **감사 자료**로서 유지·강화한다.

### 5.2 결정 목록(T)

| # | 결정 | 근거 | 버린 대안 |
| --- | --- | --- | --- |
| T1 | **자동 승인의 결정 자체는 기존 `review_action`에 남긴다**(재사용, 변경 없음): `action_id = "{review_id}-r{round}"`, `action = "approve"`, `reviewer = "auto-policy v{N}"`, `payload = 결정`, `created_at`. 사람이 승인한 건과 **같은 표·같은 이력 경로**에 있어 `review_history`·`outcome` 계산이 그대로 동작한다 | 승인 사건의 정본을 하나로 둔다. 새 표를 만들어도 `review_action`을 대체하지 않는다 | 자동 승인만 다른 표 |
| T2 | **판정 근거는 새 표 `policy_decision`(추가만)에 남긴다**: `decision_key`(PK, `{review_id}-r{round}-v{policy_version}-{mode}`), `review_id`, `review_round`, `policy_name`, `policy_version`, `policy_fingerprint`(조건·임계 지문), `mode`(`shadow`·`live`), `eligible`, `action`(`approve`·`hold`), `conditions`(JSON: 조건별 `{code, passed, observed}`), `inputs_digest`(판정에 쓴 값 스냅샷의 해시), `ontology_version`, `split_origin`, `model`·`prompt_versions`(판정 시점의 값), `thresholds`(적용된 임계값 사본), `submit_outcome`, `created_at`. 열은 **조건 스냅샷을 포함**해 정책이 나중에 바뀌어도 당시 근거가 그대로 읽힌다 | 기존 열로는 못 한다: `review_action.payload`는 결정 dict(State 타입 `ReviewDecision`)이라 조건 스냅샷을 담으면 State 타입이 바뀌고, `review_payload`는 같은 라운드를 덮어쓸 수 있어 불변 근거가 아니다(`record_payload`가 `merge`). 그림자 모드는 사람 결정과 **다른 행**이 필요해 `review_action`에 못 넣는다(한 라운드에 행 하나) | `review_action.payload`에 조건 스냅샷(State 타입 변경, 그림자 불가); `review_payload` 확장 |
| T3 | **LLM 관여 이력은 새 저장 없이 이어 읽는다**(5.4절 표). 빠진 것 둘만 보완한다: ① `map_class`의 trace id가 저장되지 않음 → v1은 검토 건의 LangSmith thread(`review_id`)로 대신하고 State 변경은 하지 않는다(Q5). ② `evidence_event`에 `raw_text`·`block_id`가 없음 → 같은 라운드의 `review_payload`와 `policy_decision.conditions`의 속성별 `{block_id, raw_text_sha256, verified}`로 이어 본다 | State·`evidence_event` 스키마를 건드리지 않고 '무엇이 어디서 나왔나'를 답할 수 있다 | `evidence_event`에 열 추가(스키마 변경) |
| T4 | **조회**: A-20 `GET /reviews/{id}/history`를 확장한다. `ReviewHistoryEntry`에 선택 필드 `decided_by_kind`(`human`·`auto_policy`·`auto_eval`)와 `auto_policy: AutoPolicyView \| None`(정책 이름·버전·모드·조건별 통과/실패·관찰값 요약·`llm_involvement`: 단계별 LLM 관여 여부·모델·프롬프트 버전·trace id·값 개수·분할 출처)를 더한다. `decided_by_kind`는 **서버가 `policy_decision` 행과 `review_action`을 조인해** 정한다(이름 문자열 아님, P6). 화면은 사람이 아닌 결정을 배지('자동 정책 v1')로 구분해 그리고 '왜 사람 검토 없이 승인됐나' 접기 영역에 조건 목록과 판단 근거 패널(4.4절) 링크를 둔다 | 기존 화면·API 확장(새 화면을 따로 만들지 않는다) | 새 화면 |
| T5 | **질의**는 읽기 전용 CLI와 API로 연다(5.6절): 정책 버전별·기간별 자동 승인 목록, 정정된 건 연결, 그림자 비교 | 감사·차단기·보고의 공통 근거 | 임시 SQL |
| T6 | **불변성**: `policy_decision`·`policy_correction`에는 **갱신·삭제 메서드를 만들지 않는다**(`OpsRepo`에 insert-if-absent만). 기본 키가 결정적이라 같은 판정을 다시 써도 한 행이다. 테스트가 이 표를 건드리는 `UPDATE`·`DELETE`가 코드에 없음을 확인한다. PostgreSQL에서는 개정에 `UPDATE`·`DELETE`를 막는 트리거를 더할지 Q4에서 정한다(기본: 두지 않고 앱 수준 + 운영 DB 권한 분리 권고). `review_action`은 이미 insert-if-absent다 | 불변은 규칙 + 테스트 + (선택) DB 수준. 정책이 바뀌어도 행은 그대로 | 갱신 허용 + 이력 표 |
| T7 | **정정 연결**: `policy_correction`(추가만): `correction_id`(ULID), `review_id`(자동 승인 건), `part_no`, `kind`(`duplicate_found`·`value_wrong`·`class_wrong`·`other`), `found_by`, `note`(텍스트로만, ≤500자), `related_review_id`(선택), `created_at`. 쓰는 방법: ① 사람이 CLI/A-42로 기록 ② reconcile이 **후보를 찾아** 알린다(자동 승인으로 등록된 품번에 나중에 다른 검토 건이 `link_to`로 연결했다 = 중복이 새어 나갔을 가능성). 후보는 보고만 하고 기록은 사람이 확인한다 | 등록 후 정정 기능이 아직 없어(PRD 확장) 정정은 **기록**만 가능하다. 차단기의 근거를 사람이 판단해 남기게 한다 | 정정 자동 감지(오탐 위험); 정정을 위한 품번 수정 기능(범위 밖) |
| T8 | **보존**: 두 표는 삭제하지 않는다(용량 추정: 판정 한 건 약 2~4KB, 하루 1,000건이면 연 1GB 안팎). 개인 정보는 `reviewer` 이름뿐이다. 문서 본문 구절은 담지 않는다(해시·블록 id만). 기간 제한이 필요하면 정책으로 정하고 지우는 것도 승인 대상이다(Q3) | 감사 근거는 오래 남아야 가치가 있다 | 기간 후 자동 삭제 |

### 5.3 자동 승인 결정 기록 (요구 ①): 기존 재사용 vs 새로 필요

| 필요한 정보 | 재사용(기존) | 새로 필요 |
| --- | --- | --- |
| 결정자 `auto-policy v{N}`·시각·라운드·행동 | `review_action`(`reviewer`, `created_at`, `review_round`, `action`) | 없음 |
| 정책 버전·조건별 통과/실패·**판정에 쓴 값 스냅샷** | 없음. `review_payload`는 덮어쓸 수 있고 판정 조건 결과가 없다 | `policy_decision`(승인 필요: 새 표) |
| 이슈 0건·중복 후보 수·클래스 점수·분할 출처 | `review_payload` 같은 라운드(이슈·중복·`class`)에 값은 있으나 **판정과 묶여 있지 않고 불변이 아니다** | `policy_decision.conditions.observed` |
| 핵심 속성 근거 확인 결과 | `review_payload.properties[].raw_text`·`block_id` | 속성별 `{block_id, raw_text_sha256, verified}` |
| 적용된 임계값·정책 지문 | 없음 | `thresholds`, `policy_fingerprint` |

### 5.4 LLM 관여 이력 (요구 ②)

| 어떤 값/분할 | 단계 | 모델 | 프롬프트 버전 | trace id | 저장 위치 |
| --- | --- | --- | --- | --- | --- |
| 속성 값(원문 인용 포함) | `extract` | `review_task.model`(검토 건 생성 시 `LLM_MODEL`) 재사용 | `review_task.prompt_versions` 재사용 | `Evidence.trace_id` → `evidence`·`evidence_event(actor=llm)` 재사용 | 있음 |
| 정규화·검증·중복 | `normalize`·`validate`·`dedupe` | 해당 없음(코드). `methods`에 `code`가 누적 | — | — | 있음(`methods`) |
| 클래스 선택 | `map_class` | 위와 같음 | 위와 같음 | **저장 안 됨**(빠진 것 1) | thread로 대체(`tracing.thread_location`) |
| 분할 경계 | 분할 보조(별도 CR, 보류 11/09) | `plan_signals.llm_split.model` | `…prompt_version` | `…trace_id` | 별도 CR(L10) |
| 사람이 LLM 안을 어떻게 했나 | 분할 확인 | — | — | — | `plan_proposal.decision.llm_outcome`(별도 CR L16, 보류) |
| 사람 수정 | `review`(edit) | — | — | — | `methods=["human"]`·`evidence_event` 재사용 |

빠진 것: ① `map_class`의 trace id(대체: thread). ② `review_task.model`·`prompt_versions`는 검토 건을 **만들 때**의 값이다. 재개·재시도 사이에 `LLM_MODEL`을 바꿨다면 실제 호출 모델과 다를 수 있다. 호출마다의 정확한 모델은 LangSmith trace에 있고, 정책 판정 시점의 값은 `policy_decision.model`에 따로 남긴다. ③ LangSmith 보존 기간이 끝나면 trace 본문은 볼 수 없다. 운영 DB에는 인용(`raw_text`)·`block_id`·`raw_value`·`methods`·`confidence`가 남아 '근거'는 유지된다(trace는 부가 증거).

### 5.5 조회: 'AI/자동 승인 사유 보기' (요구 ③)

- 검토 이력 화면(`ReviewPage`의 이력)에서 자동 승인 항목은 사람 항목과 **배지로 구분**한다('자동 정책 v1'). 펼치면 ① 아홉 가지 조건의 통과/실패와 값 요약 ② 'LLM이 읽은 값 N개, 코드가 정규화한 값 N개' ③ 분할 출처 ④ 모델·프롬프트 버전·trace id(링크는 만들지 않는다: 기존 규칙) ⑤ 판단 근거 패널로 가는 링크가 서버 값으로 나온다
- 사람이 아닌 결정을 사람처럼 쓰지 않는다: `reviewer`가 사람 이름처럼 보여도 `decided_by_kind`가 `auto_policy`면 이름 칸은 '자동 정책'으로 그린다
- **LLM 관여 보기(11/09 D1)**: 이력 화면에서 LLM이 관여한 자동 승인 건을 거를 수 있다(서버 값 `llm_involvement`). 관여 사실은 배지와 내역으로 보이되 승인 가능 여부를 바꾸지 않는다
- 그림자 판정은 이력에 **'정책이 했을 결정(참고)'** 로 따로 보인다. 실제 승인으로 읽히지 않게 구분한다
- 노출 범위(Q3): 조건·값 요약은 기존 검토 화면과 같은 범위, 원문 인용은 기존 검토 화면 권한과 같다(권한 구분은 지금 없음)

### 5.6 질의 (요구 ④)

| 질문 | 방법 | 비고 |
| --- | --- | --- |
| 정책 버전별·기간별 자동 승인 목록 | `registry policy list --version N --since D --until D` / A-41 하위 | `policy_decision(mode=live, eligible, submit_outcome=submitted)` |
| 나중에 정정된 건 | `policy_decision` ⋈ `policy_correction`(review_id) | 차단기의 근거. 기록은 T7 |
| 그림자: 정책 결정 vs 사람 결정 | 4.3절 질의 | 일치·오판 유형별 건수, 사유 분포 |
| 자동 승인된 품번에 나중에 연결된 건(정정 후보) | `review_action(link_to = part)` ⋈ `policy_decision(live)`의 `review_task.part_no` | reconcile 정보 줄, 사람이 확인 |
| 어떤 정책 지문으로 승인됐나 | `policy_fingerprint` | 정책이 바뀐 시점 파악 |

### 5.7 불변성과 정합 (요구 ⑤)

- 두 표는 추가만(T6). `decision_key`·`correction_id`가 결정적이라 재시도로 중복되지 않는다
- 정책이 바뀌어도 이전 행은 그대로다. 행이 `policy_version`·`policy_fingerprint`·`thresholds`·`conditions`를 가져 당시 근거를 읽는다
- `review_payload`가 덮어써져도 `policy_decision.inputs_digest`와 조건 `observed`가 당시 값을 보존한다
- reconcile 새 검사(보고만): ① `live` 판정(`submit_outcome=submitted`)인데 대응하는 `review_action`이 없다 ② `review_action.reviewer`가 `auto-policy`로 시작하는데 대응하는 `policy_decision`이 없다(사칭 또는 손상) ③ 자동 승인 품번에 나중에 연결된 건(T7 후보)

### 5.8 감사 질문 3개로 설계를 시험한다 (요구 ⑥)

**질문 1. "품번 P-00000000123은 누가, 무엇이, 왜 승인했나?"**

| 단계 | 어디서 | 답 |
| --- | --- | --- |
| 품번 → 검토 건 | `review_task.part_no`(또는 `:Part.created_by_review`) → `review_id` | 검토 건 |
| 승인 사건 | `review_action(review_id)`: 마지막 `approve` | 결정자 `auto-policy v2`, 시각, 라운드 |
| 자동인지 확인 | `policy_decision(review_id, round)`가 있고 `mode=live` | 사람이 아니라 코드 정책(P6) |
| 왜 | `policy_decision.conditions` | 아홉 가지 조건 모두 통과와 각 `observed`(이슈 0, 후보 0, 속성 근거 확인, 클래스 점수·신호, 분할 출처) |
| 무엇이 | `policy_version`·`policy_fingerprint`·`thresholds`·`ontology_version` | 정책 지문과 당시 임계값 |

결과: **충족.** 사람 승인 건은 같은 경로에서 `policy_decision`이 없어 '사람이 승인'으로 읽힌다.

**질문 2. "LLM이 읽은 값 중 이 값(`length = 30`)의 원문 근거는?"**

| 단계 | 어디서 | 답 |
| --- | --- | --- |
| 값 | `evidence`(최신), `evidence_event(stage=extract, actor=llm)`(시도별) | 원값 `raw_value`, `methods`, `confidence`, `trace_id` |
| 원문 인용·블록 | 같은 라운드 `review_payload.properties[length].raw_text`·`block_id`와 `policy_decision.conditions`의 `{block_id, raw_text_sha256, verified}` | 인용문, 블록, 코드가 원문에서 다시 확인했는지 |
| 원문 | `source_doc.storage_key`·`sha256`(CR-006), A-25 줄 범위 | 보관 원본의 해당 줄 |
| LLM 호출 | `trace_id` → LangSmith / `review_task.model`·`prompt_versions` | 호출 증적(보존 기간 한계: 5.4절 ③) |
| 코드 변환 | `methods`에 `code`, `raw_value → value`, A-40의 규칙 설명 | 어떤 규칙으로 정규화했나 |

결과: **충족**(보완 둘: `evidence_event`에 `raw_text`가 없어 payload·정책 스냅샷으로 이어 읽음, `map_class` trace는 thread로). 시간이 지나 `review_payload` 같은 라운드가 덮어써졌더라도 정책 스냅샷의 해시와 보관 원본으로 인용이 원문에 있는지 다시 확인할 수 있다.

**질문 3. "정책 v2로 자동 승인된 건 중 나중에 정정된 건은?"**

| 단계 | 어디서 | 답 |
| --- | --- | --- |
| 대상 | `policy_decision(policy_version=2, mode=live, eligible, submitted)` | 자동 승인 건 목록 |
| 정정 | `policy_correction(review_id)` | 종류·발견자·시각 |
| 정정 후보(미기록) | reconcile 정보 줄: 해당 품번에 나중에 `link_to`로 연결한 검토 건 | 사람이 확인 후 T7로 기록 |

결과: **조건부 충족.** 정정은 지금 코드에 경로가 없어 **사람이 기록한 정정만** 센다(등록 후 속성 정정 기능이 PRD 확장이라서. 품번 무효 처리는 R1이 더하며 `:Part.status`로 읽는다). 정정을 못 찾으면 '정정 0건'이 아니라 '기록된 정정 0건'으로 표시해야 한다(지표 화면의 문구 규칙, 9절 위험).

## 6. 구현 단위·순서

| 단위 | 내용 | 선행 | 승인 필요 | 크기 |
| --- | --- | --- | --- | --- |
| **G0 설명 자료** | 1.1절을 `docs/`의 설명 문서나 발표 자료로 옮긴다(형식은 Q6). 코드 없음 | — | 없음 | S |
| **V1 판단 근거** | `explain_normalization`(순수), `ReviewBasisView`, A-40, 검토 화면 패널. 정책과 무관하게 가치를 먼저 보인다 | 계약 승인 | 계약(새 모델·API) | M |
| **V2a 운영 지표 1단계** | A-41 + 화면: 기존 표만 쓰는 지표(사유 분포·중복 방지·처리 시간·제안 건수) | 계약 승인 | 계약, `metrics` 설정 | M |
| **N0 선반영** | 새 표 둘 Alembic·고정 DDL, `OpsRepo` 메서드(`inflight_same_source` 포함), `AutoRegisterSettings`(`hold_split_origins` 포함), 계약 필드(`decided_by_kind`·`auto_policy`), 정책 지문 `auto_policy.lock` | 위 승인 | 스키마·Protocol·settings | M |
| **P1 정책 함수** | `auto_policy.py` 조건 아홉 가지(C3의 `fresh` 입력, C6의 신호 점검)·`evaluate`·`POLICY_VERSION`·`ConsumerProfile` 골격 + 단위 테스트 | N0, **새 원칙 한 문장·PRD·CLAUDE.md 문구 승인(Q9)** | 위 | M |
| **P2 기록·shadow** | `api/auto_register.py` 훅(shadow 기록, 직전 재조회 입력 포함), `policy_stats`, 비교 질의, A-20 확장, `registry policy report/list`, reconcile 검사 | P1 | — | L |
| **R1 되돌리기** | `:Part` 상태·`SUPERSEDED_BY`, `ProductRepo.void_part`(Neo4j·메모리 구현), 검색·목록·중복 후보에서 무효 제외, 상세 표시, CLI `registry part void`. **live의 필수 선행** | 승인(Neo4j 모델·Protocol) | Neo4j 모델, Protocol | M |
| **SQ 순차 처리자** | 대기열 하나·처리자 하나, 제출 뒤 종료 대기, 시간 한도와 중지, `inflight_same_source`, 경합 테스트(실행기 동기 모드). **live의 필수 선행** | P2 | — | M |
| **P3 live·상한·차단기·표본** | live 제출(처리자 경유), 일일 상한, 차단기 계산, 표본 검토 표시(`sample_review`), 정정 기록(A-42·CLI) | SQ, **R1** | — | M |
| **V2b 지표 2단계** | 자동 등록 비율·보류 사유·정정·LLM 관여 건 | P2 | — | S |
| **K 켜기** | `shadow` 운영 → 데이터를 본 뒤 `live` 판단·전환(숫자 기준 DA1~DA4)은 **사람 몫** | shadow: P2 / live: R1·SQ·P3 | 사용자 | — |
| **E1 소비처 프로필** | 후속(ERP·PLM 연동 시점) | P3 | 별도 | — |
| (다른 문서) **A·C** | `CR-NEXT-free-form-split`의 직접 나누기·한도 예외. 자동 등록 뒤 | 위 live까지 | 그 문서 | — |
| (다른 문서) **B** | 같은 문서의 LLM 분할 보조. **보류**(11/09 D2), 맨 뒤 | A1 | 원칙 3 변경 | — |
| (11절) **단계 2** | AI 검토자. 방향만 적었고 별도 CR | 단계 1의 데이터 | 원칙 변경 | — |

**권장 순서(11/09 개정)**: **G0 → V1 → V2a → (N0 → P1 → P2: 정책 순수 함수 + shadow) → K(shadow 운영) → R1 되돌리기 → SQ 순차 처리자 → P3 → V2b → K(live 판단·전환, 사람 몫)**. 그 뒤에 `CR-NEXT-free-form-split`의 A·C(N0 → A1 → C1 → A2·C2 → C3)이고, **맨 뒤가 그 문서의 B(LLM 분할 보조)와 이 문서 11절의 단계 2(AI 검토자)** 다. "
"이유: 피드백(쓰임이 안 보임)은 정책 없이도 V1·G0·V2a로 먼저 풀리고, 정책은 shadow로 근거를 쌓는 동안 R1·SQ를 마련한 뒤 live로 간다. R1은 `stores/`·Neo4j, SQ는 `api/auto_register.py`라 병렬 가능하지만 둘 다 live 전에 끝나야 한다. V1·V2a는 N0와 파일이 거의 겹치지 않아 병렬이다(`api/`·`web/` vs `stores/`·`auto_policy.py`). "
"P2는 `CR-NEXT-free-form-split`의 `split_origin`(L14)을 읽는다. 그 함수는 A1에서 구현되므로 그 전에는 `split_origin`을 `none`·`rule`(`plan_method`가 `single`·`table_rows`·`sections`)·`unknown`만 구분하는 임시 함수로 구현하고 A1이 `manual`을 더할 때 교체한다. "
"줄글 신호 함수(스냅샷 표기가 든 블록 수)를 `split/`의 순수 함수로 두면 B 없이도 C6가 쓸 수 있다(P1 구현 때 정한다).

## 7. 테스트 계획

- **P1 정책(순수)**: 조건마다 통과/실패 표(아홉 가지 × 경계값). 실패해도 모든 조건이 평가돼 사유가 모두 남는지. 같은 입력 = 같은 결과(결정성). 경고 하나(`inferred`)만 있어도 `has_issues`. `suspected` 후보 하나도 `duplicate_candidate`. `dedupe_scope`가 None이면 후보 0건이어도 `dedupe_not_run`. 직전 재조회(`fresh`)에 `suspected` 하나만 있어도 `duplicate_fresh`, 같은 sha256의 진행 중 문서가 있으면 `inflight_same_source`. 원문에 없는 `raw_text`는 이슈가 없어도 `evidence_unverified`(예: 블록이 바뀐 State). `class_confidence`가 임계 아래거나 `competing`이 있으면 `class_not_trusted`. `split_origin`이 `llm`·`manual_from_llm`·`manual`이어도 기본(`hold_split_origins` 비어 있음)에서는 통과하고 `observed`에 기록된다(11/09 D1). `hold_split_origins`에 넣은 출처만 `split_origin_held`로 hold되고 이 설정이 조이기만 함을 단언(목록이 비면 출처로 막지 않음). 분할 신호가 있는데 확인 없이 `single`이면 `split_signal_unresolved`, 후보 번호가 있는데 계획을 읽을 수 없으면 `split_unreadable`. LLM 응답이 낸 숫자가 입력에 없음을 타입으로 단언. gold spec_01 → eligible, spec_02·03·04·05·06·07·08 → hold(사유 코드 기대값 포함, 기존 gold 기대값은 읽기만)
- **정책 잠금**: 조건·임계를 바꾸고 `POLICY_VERSION`을 그대로 두면 `auto_policy.lock` 테스트가 깨진다
- **P2 훅**: 가짜 `OpsRepo`·가짜 실행기로. `shadow`는 판정만 쓰고 제출하지 않음, `live`는 제출, `off`는 아무것도 안 함. 멱등(같은 라운드 두 번 호출 = 행 하나, 제출 하나). 사람이 먼저 열어 `processing`이면 정책이 제출을 포기하고 `lost_to_human`. 경합은 실행기 동기 모드로 순서를 정한다(sleep 금지). 등록 순간 `duplicate_appeared` → 라운드 2 → 정책 `not_first_round`
- **SQ 순차 처리자**(경합은 실행기 동기 모드로 작업 순서를 정한다. sleep 금지): (1) 같은 부품의 두 건 A·B가 모두 State상 '중복 없음'으로 검토 대기가 된 뒤 처리자가 A를 승인·등록하면 B의 직전 재조회에서 `confirmed`가 나와 hold. (2) B가 `suspected`로만 보이는 경우도 hold(가짜 `ProductRepo`로 `register`의 `_create`는 통과시키는 경우를 재현하고 정책 쪽이 막음을 확인). (3) 같은 sha256 문서 둘 중 하나가 진행 중이면 hold. (4) 처리자는 한 번에 한 건만 제출한다: 앞 건이 `processing`이면 다음 건 제출이 일어나지 않음(가짜 `OpsRepo`의 호출 순서로 단언). (5) 시간 한도 초과 → `worker_timeout` 기록 후 자동 처리 중지, 남은 건은 `in_review`로 남아 사람이 본다. (6) 사람이 먼저 열어 둔 건은 건너뜀(`lost_to_human`). (7) `shadow`는 대기열 없이 판정만, `off`는 아무것도 하지 않음
- **R1 되돌리기**: `void_part` 멱등(같은 대체로 두 번 = 한 번), 무효 품번이 `find_candidates`·검색·목록·`count_by_class`에서 빠지고 `include_void`로만 보임, 자기 자신·무효 품번을 대체로 지정하면 거부, 협력사 품번이 무효 품번을 가리키면 active 대체 품번으로 확정 후보를 내고 대체가 없으면 후보 없음(Q12 기본값), 상태 없는 기존 노드는 active로 읽힘, 삭제 메서드가 없음. 메모리 구현과 Neo4j(`-m neo4j`) 양쪽
- **추적성**: `review_action`과 `policy_decision`이 `(review_id, round)`로 이어지는지, `decided_by_kind`가 이름 문자열이 아니라 `policy_decision`으로 정해지는지(사람이 `auto-policy v1`을 입력해도 `human`), `OpsRepo`에 두 표를 갱신·삭제하는 메서드가 없고 코드에 해당 `UPDATE`·`DELETE`가 없는지, 정책 버전이 바뀐 뒤에도 옛 행이 그대로 읽히는지, A-20 응답이 옛 항목(자동 정보 없음)에서도 계약 검사를 통과하는지(호환), 감사 질문 3개를 가짜 DB로 끝까지 따라가는 테스트
- **그림자 비교**: 분류 표 일곱 행 각각, 사람 결정이 아직 없는 건은 쌍에서 제외
- **V1**: `explain_normalization` 표(별칭·단위·값 패턴·규칙 없음·모호), 같은 스냅샷이면 결정적, 문서 구절은 이스케이프된 텍스트로만. A-40이 체크포인터를 읽지 않음, 옛 payload → 409
- **V2**: 지표 질의를 가짜 DB 행으로(기간 경계, 상한 `max_rows` 초과 시 `truncated`), 모수·기간 표시, 정정 0건과 '기록된 정정 0건' 문구
- **계약**: `contracts export` 후 예시 스키마 검사, 호환 검사(옛 예시 통과), 웹 `gen:types`
- **웹(vitest)**: 이력의 자동 배지, 사유 접기 영역이 서버 값만 쓰는지, 판단 근거 패널이 서버 값만 그리는지, 문서 구절이 텍스트 노드인지, 지표 화면에 모수가 함께 나오는지
- **회귀**: 기존 `auto_decide` 테스트, gold 전체, `-m "not neo4j"`는 기대값을 바꾸지 않고 통과해야 한다. PostgreSQL 마이그레이션(`-m postgres`): 새 표 두 개

## 8. 오류·경합·멱등·보안 검토

- **원칙 8·9**: 정책은 읽기 + 멱등 쓰기(키 결정적) + 기존 승인 경로 재사용이다. interrupt 앞에 쓰는 것이 없다(그래프 밖). 훅은 `ops`·실행기 Protocol 뒤에서 돌고 neo4j 드라이버·SQLAlchemy를 직접 쓰지 않는다
- **사람과 정책의 경합**: 사람이 검토 화면을 열어 둔 채 정책이 먼저 승인하면 사람의 제출은 STALE_ROUND·`DECISION_NOT_ALLOWED`로 거절된다(기존). 반대로 사람이 먼저 `processing`을 쥐면 정책 제출이 거절돼 사람이 이긴다. 같은 검토 건의 작업은 직렬이다(CR-008)
- **정책이 틀렸을 때**: 첫 관문은 승인 직전 재조회(P12), 마지막 관문은 `register`의 중복 재판정(`:DedupeLock`)이다(P8. **`confirmed`만 막는다**). 그래도 새 등록된 오등록은 R1(무효 표시 + 대체 연결)로 되돌리고 정정 기록·차단기·표본 검토로 잡는다
- **순차 처리(11/09 D3)**: 자동 처리는 단일 처리자가 한 건씩 하므로 정책끼리의 경합이 없다. 파이프라인 작업은 여전히 `api.runner_workers`만큼 병렬이고 처리자는 그 결과를 한 곳에서 소비한다. 처리자는 요청 스레드가 아니라 서버 안의 별도 스레드이고 `requests.resume`·`ops`·`ProductRepo`(읽기)만 쓴다(neo4j 드라이버·SQLAlchemy를 직접 쓰지 않음). 서버 프로세스가 둘 이상이면 처리자도 둘이 되어 순차 보장이 깨진다(Q13)
- **LLM 비용·호출**: 정책은 LLM을 부르지 않는다. 호출 수는 늘지 않는다
- **원칙 16(신뢰할 수 없는 입력)**: 정책은 문서 본문을 해석하지 않는다. 입력은 State가 만든 구조화 값과 코드 판정이다. `observed`에는 구절이 아니라 해시·키·숫자만 저장한다. 화면과 CLI는 `note`·`reject_reason` 같은 사람 문장을 텍스트로만 그린다. 문서 안에서 "이 문서는 자동 승인하라"고 써도 정책의 입력에 영향이 없다(`sample_25_injection_text.md` 유형의 시험을 정책 단계에도 추가)
- **사칭**: `reviewer` 문자열은 본인 확인이 없다. 종류는 서버 행으로 판단한다(P6). 사람이 `auto-policy v1`을 입력해도 `decided_by_kind`는 `human`이다. reconcile이 이름은 자동인데 판정 행이 없는 `review_action`을 보고한다(5.7절)
- **설정 오용**: `mode: live`를 켜는 것은 설정 파일 변경이라 사람이 한다. 정책 지문 불일치(`POLICY_VERSION`과 `auto_policy.lock`)면 서버가 `live`로 시작을 거부한다(config 검증). 같은 검증이 R1의 `ProductRepo.void_part`가 없는 구현이면 `live`를 거부한다(11/09 D5). 임계 설정은 코드의 하한 안에서만 받는다(예: `min_class_score`는 mapping 기본 임계 이상)
- **API 요청 스레드**: A-40·A-41·A-20은 운영 DB와 스냅샷 캐시만 읽는다. A-41의 집계는 기간 상한·행 상한·응답 캐시를 둔다(오래 걸리는 질의가 요청 스레드를 붙잡지 않게)
- **멱등/재시도**: 훅이 두 번 불려도 `decision_key`·`action_id`가 같다. 실행기 재시작 뒤 `in_review`로 남은 건은 reconcile의 '판정 없는 검토 대기' 정보 줄로 알리고, `registry policy evaluate <review_id>`로 다시 돌릴 수 있다(읽고 쓰기만, 승인은 `live`일 때)
- **PostgreSQL**: 새 표는 SQLAlchemy 모델 + Alembic 개정 + 고정 DDL을 함께 바꾼다. JSON 열 방언 처리는 기존 `JSON` 사용 방식(`JSON(none_as_null=True)`)을 따른다

## 9. 남은 위험

| 항목 | 내용 | 조치 |
| --- | --- | --- |
| 모집단이 쉬운지 모른다 | gold 8건 중 자동 가능은 1건(spec_01)이지만 함정을 일부러 넣은 시험 자료라 운영 비율을 예측하지 못한다. 실제 협력사 문서에서 자동 비율이 낮을 수 있다 | `shadow`에서 실측. 자동화율은 목표가 아니라 결과로 보고 |
| 사람의 plain 승인이 훑어보기일 수 있다 | 그림자 기준 '오판 0건'은 사람이 실제로 검토했다는 가정이다. 피로로 눌렀다면 정책의 오판이 숨는다 | 소요 시간 기록, 일부 건의 독립 재검토(표본), 함정 문서(gold 유형)를 섞은 시험 |
| 정책이 놓치는 오류 | C4는 인용이 원문에 있는지만 본다. 인용은 있지만 다른 부품의 값인 경우(표에서 옆 행)는 못 잡는다 | 다중 후보는 규칙 분할 + 확인된 건만, 핵심 속성 일치를 중복 검사에서 한 번 더, 표본 검토 |
| 속성 정정 경로가 없다 | 오등록을 지우는 대신 R1이 무효 표시 + 대체 품번 연결을 더하지만 속성 정정(값 고치기)은 PRD 확장이다. 정정 지표는 '기록된 정정'만 센다 | 지표 화면 문구, reconcile의 정정 후보, 확장 기능 일정과 함께 판단 |
| 판단 근거의 규칙 설명은 재계산이다 | 규칙 식별자가 저장되지 않아 읽을 때 같은 스냅샷으로 다시 계산한다. 정규화 코드가 바뀐 뒤 옛 건을 열면 달라질 수 있다 | 고정 버전 스냅샷과 같은 코드 경로를 쓰므로 현재 코드와 일치하는지 확인하는 테스트. 필요하면 저장(Q5) |
| `map_class` trace id 부재 | 클래스 선택의 LLM 호출 증적은 thread로만 찾는다 | State 변경이 필요해 Q5로 남김 |
| LangSmith 보존 | trace 본문은 보존 기간 뒤 사라진다 | 근거(인용·블록·원본)는 운영 DB에 남는다. 보존 기간은 LangSmith 설정 |
| 모델 변경 | 검토 건의 `model`은 생성 시 값이다 | `policy_decision.model`에 판정 시점 값 기록 |
| 훅 누락 | 서버가 꺼져 있는 동안 in_review로 끝난 건은 훅이 못 본다 | 서버 시작 시 `in_review`이고 판정이 없는 건을 한 번 훑는다(auto_start 시작 회차와 같은 방식) + reconcile 정보 줄 |
| ~~요구 문구 충돌~~ | **폐기(11/09 사용자 결정)**: D1이 `CR-NEXT-free-form-split`의 '모든 LLM 값은 사람 확인' 문구를 없애고 D2가 합친 문장을 한 문장으로 바꿔 충돌이 사라졌다 | — |
| 차단기 오탐 | 정정이 적은 때 소수 건이 차단기를 연다 | 최소 모수(`min_decisions`)와 사람의 재개(숫자는 DA4) |
| LLM 관여 건의 자동 처리(11/09 D1) | 검증(C1~C9)을 통과하면 LLM이 관여한 값·경계도 자동 승인된다. C4는 원문 근거의 존재만 보므로 인용은 맞지만 해석이 틀린 경우(표의 옆 행 값 등)는 못 잡는다. **LLM 분할 보조(보류)가 구현된 뒤에는** 분할 신호가 있어 호출했는데 폴백(`none`·`invalid`·`error`·`skipped`)한 줄글이 `single`로 진행해 **여러 부품이 한 품번으로 자동 등록**될 수 있다. 규칙 분할만 있는 지금도 규칙이 `single`로 본 줄글 다중 부품 문서는 확인 없이 단일로 진행한다(이 위험은 LLM 여부와 무관하게 있다) | ① 분할 신호가 있었는데 확인 없이 `single`인 문서는 자동 대상에서 제외(C6) ② 첫 단계는 규칙 분할+단일 문서만(`hold_split_origins`, S2) ③ 정정 기록(T7)과 R1 되돌리기 ④ 자동 승인 건의 표본 검토와 shadow 비교(출처별 오판 수를 4.3절에서 따로 센다) ⑤ 사람이 원하면 `hold_split_origins`에 출처를 더해 다시 조인다(settings 한 줄, 코드 변경 없음) |
| 순차 처리자의 한계(11/09 D3) | 처리자가 하나라서 앞 건이 느리면 뒤 건이 기다린다. 서버 프로세스가 둘 이상이면 처리자가 둘이 되어 순차 보장이 깨진다. 앞 건이 사람 검토 대기(hold)로 남아 아직 마스터에 없으면, 서로 다른 파일의 같은 부품은 중복으로 보이지 않는다(같은 sha256만 막는다). 최종 방어인 `register`의 재판정은 confirmed만 막는다 | 시간 한도와 중지(P11), 단일 프로세스 가정(Q13), shadow 데이터로 확인, 정정·R1 |
| 되돌리기의 한계(11/09 D5) | R1은 이 시스템의 마스터에서 품번을 무효로 둘 뿐 이미 BOM·발주·재고·도면에 퍼진 참조를 바꾸지 못한다. 무효 사실을 소비처에 알리는 일은 이 CR 범위 밖이다 | 상세에 사유·대체 품번을 보임, 소비처 통지는 E1 이후, 협력사 품번 처리는 Q12 |

## 10. 정할 것(11/09 재정리)

번호는 이 개정에서 다시 매겼다(옛 Q1~Q16 → 아래). 해결된 질문은 삭제했고, 숫자 기준은 10.2절 '데이터 후 결정'으로 옮겼다.

### 10.1 열린 질문

| # | 질문 | 이 문서의 기본값 | 이유 / 바뀌면 |
| --- | --- | --- | --- |
| Q1 | 자동 조건의 '이상' 범위: 경고 이슈와 `suspected` 중복 후보를 이상으로 볼지 | **이상으로 본다**(이슈 0건·후보 0건) | ERP·PLM 전 단계라 보수적으로 시작. 경고를 일부 허용하면 자동 비율은 오르지만 오등록 비용이 큼. 완화하려면 경고 코드별 허용 목록을 settings로(조이기만 하는 원칙과 충돌하므로 별도 승인) |
| Q2 | 자동 연결(기존 품번에 자동으로 붙이기) | **하지 않는다**(P5). 중복 후보는 항상 사람 | 오연결이 오등록보다 눈에 안 띄고 번진다. 나중에 '협력사 품번 입력값으로 확정 + 속성 충돌 0 + 점수 1.0'만 후보로 논의 |
| Q3 | 보존 기간과 자동 승인 사유 노출 범위 | 보존: **삭제하지 않음**(연 1GB 안팎 추정, 정책으로 정하면 그때 승인). 노출: 이력 화면에서 누구나 조건 통과/실패와 값 요약, 원문 인용은 기존 검토 화면과 같은 범위, trace id는 표시만(링크 없음) | 감사 가치는 길게 남는 데 있다. 권한 구분은 SSO 뒤(검토자 권한 미결) |
| Q4 | 불변성을 DB 수준(PostgreSQL 트리거)으로도 막을지 | 앱 수준(갱신·삭제 메서드 없음 + 테스트)만. 트리거는 두지 않는다 | Alembic 개정이 PostgreSQL 전용 DDL을 갖게 되고 SQLite 개발 파일과 갈라진다(운영 DB 방언 규칙). 필요하면 DB 권한 분리(앱 계정에 UPDATE/DELETE 미부여)를 운영 문서로 |
| Q5 | `map_class` trace id와 정규화 규칙 식별자를 저장할지 | 저장하지 않는다. 클래스는 LangSmith thread, 규칙은 읽을 때 재계산 | State(`class_signals` 확장)·Evidence 변경은 승인 사항이다. 다만 11/09 D1로 LLM 관여를 기록으로 감사하는 비중이 커졌으므로 shadow 기간에 감사 질문 2(5.8절)가 막히면 다시 묻는다 |
| Q6 | 이해관계자 설명 자료 형식 | 1.1절 그대로 `docs/`에 한국어 설명 문서 + 필요하면 슬라이드 한 장(그림은 파이프라인 도식). 새 도구 없음 | 같은 사실을 한 곳에서 유지. 슬라이드는 요청이 오면 |
| Q7 | 운영 지표 화면의 우선순위 | 1) 사람 검토 사유 분포 2) 중복 방지 건수 3) 처리 시간 4) 온톨로지 제안 건수 5) 자동 등록 비율(정책 뒤). 자동 비율은 정정·표본 오판과 같은 카드에 둔다 | 피드백은 '쓰임이 안 보임'이라 사유·중복 방지가 가장 직접적이다. 자동 비율만 따로 올리면 착시 |
| Q8 | 정책 이름·버전 표기와 `ConsumerProfile` 도입 시점 | `auto-policy v1`부터. 프로필은 ERP·PLM 연동이 정해진 뒤 | 지금은 소비처가 하나라 추상화를 미룬다(골격만) |
| Q9 | **새 원칙 한 문장**(부록 B) 승인. 원칙 11 한 줄·'무엇을 만드나' 문구·PRD 8절 문단·DECISIONS T3 갱신과 함께 | 한 문장: "승인 주체는 사람 또는 승인된 코드 정책(순수 함수)이며, LLM은 승인하지 않는다(지금 단계)". **원칙 3 본문은 이번에 바꾸지 않는다**(11/09 D2) | 승인 전에는 P1(정책 함수)을 구현하지 않는다. `CR-NEXT-free-form-split`의 원칙 3 문구는 보류라 같이 승인받지 않는다 |
| Q10 | 계약 버전 | 호환 검사가 통과하면 "5" 유지 | 선택 필드·새 모델만이라 호환 가능. 실패하면 "6" |
| Q11 | 정정 기록 입력 경로 | CLI `registry policy correct <review_id> --kind … --by 이름 --note …`를 먼저. 웹(A-42)은 SSO 뒤 | 정정은 신중한 일이고 권한 구분이 없다. 웹 버튼은 `web_decisions`와 같이 설정 스위치로 |
| Q12 | **되돌리기(R1) 모델 상세**(11/09 D5): ① 대체 품번을 필수로 할지 ② 무효 품번을 가리키는 협력사 품번의 처리 ③ 무효 사건에 `policy_correction`을 자동으로 같이 쓸지 | ① 선택(대체가 없는 값 오류도 있다) ② 대체 품번이 있으면 그 품번으로 따라가고(`SUPERSEDED_BY`) 없으면 후보 없음. 간선 `REFERS_TO` 자체는 옮기지 않는다 ③ 같이 쓰지 않고 사람이 CLI로 따로 기록 | 협력사 품번을 옮기는 것은 판단이라 사람 몫. 후보 없음이면 같은 협력사 품번 문서가 새 품번으로 등록될 수 있는데 이것이 맞는지가 쟁점. 바뀌면 `void_part` 시그니처가 달라진다 |
| Q13 | **순차 처리자의 보장 범위**(11/09 D3) | 단일 서버 프로세스를 가정한다. 서버가 둘 이상이면 `live`를 쓰지 않는다고 운영 문서에 적는다 | 처리자가 프로세스마다 하나라 둘 이상이면 순차 보장이 깨진다. 둘 이상을 지원하려면 운영 DB의 처리자 임대(새 표·행)가 필요하고 스키마 승인 사항이다 |

### 10.2 데이터 후 결정(지금 숫자를 정하지 않는다, 11/09 D4)

운영 지표(V2a)와 `shadow` 데이터를 본 뒤 사용자가 정한다. 이 문서의 숫자(부록 A)는 자리 표시일 뿐 켜는 근거가 아니다.

| # | 정할 것 | 정할 때 볼 자료 | 옛 질문 |
| --- | --- | --- | --- |
| DA1 | `shadow → live` 켜는 기준(건수·기간·오판 허용) | 4.3절 일치·오판 표(출처별 포함), 보수적 보류율, 모집단 난이도. 표본 크기와 오판률 상한의 관계(0건 오판이 n건이면 95% 상한 약 3/n) | Q2 |
| DA2 | 표본 검토 비율과 주당 최소 건수 | 오판 유형 분포, 검토 소요 시간 | Q3 |
| DA3 | 일부 자동의 일일 상한 `max_per_day` | 하루 도착량, 처리 시간(V2a) | Q4(숫자) |
| DA4 | 차단기 기준(창·최소 모수·정정/표본 오판 건수) | 정정·표본 오판 발생률 | Q6 |
| DA5 | `min_class_score` 하한 | shadow의 클래스 점수 분포와 `set_class` 오판 | 부록 A |
| DA6 | 순차 처리자의 대기 시간 한도 | 등록까지 걸리는 시간 분포(V2a) | P11 |

### 10.3 정리 기록(삭제·이동한 질문)

- **삭제(해결)**: 옛 Q14('`auto_decide`를 새 정책으로 합칠지'). 11/09 D1로 `CR-NEXT-free-form-split` L15가 폐기돼 `auto_decide`를 바꾸지 않는 것으로 끝났다
- **삭제(폐기)**: 옛 Q13의 '두 CR의 원칙 3 문구를 합쳐 승인'과 부록 B의 합친 문장. 11/09 D2로 새 원칙은 한 문장이고 LLM 분할 보조의 문구는 보류다(새 Q9)
- **삭제(코드·PRD로 해결됨)**: 체크 디짓(PRD 품번 형식 절에 이미 '체크 디짓은 없다', D-d), 피치 관례값(`pitch`는 `required: false`이고 핵심 속성이 아니라 C4에 영향 없음: `ontology/constraints.yaml`·`classes.yaml`). 두 질문은 이 문서의 목록에는 없었고 새로 만들지도 않는다
- **이동**: 옛 Q2·Q3·Q4(숫자)·Q6 → DA1~DA4
- **번호 변경**: 옛 Q1→Q1, Q5→Q2, Q7→Q3, Q8→Q4, Q9→Q5, Q10→Q6, Q11→Q7, Q12→Q8, Q13→Q9(내용 변경), Q15→Q10, Q16→Q11. 새 질문 Q12·Q13

## 11. 단계 2: AI 검토자(방향만, 구현 아님)

11/09 사용자가 다음 단계로 정한 방향이다. **이 절은 구현을 정하지 않는다.** 단계 1(이 문서의 코드 정책 + 되돌리기 + 순차 처리)이 운영되며 쌓은 데이터를 보고 별도 CR로 다시 설계한다.

### 11.1 목표

온톨로지 규칙을 근거로 LLM이 후보를 **검토하고 승인하고 값을 수정**하는 시스템. 단계 1의 코드 정책은 조건을 하나라도 어기면 사람에게 넘기는데, 그 보류 사유(`conditions`의 실패 코드 분포)가 단계 2가 줄이려는 일감이다.

### 11.2 현재 원칙과 충돌하는 곳

| 원칙 | 지금 문구의 요지 | 충돌 | 필요한 것 |
| --- | --- | --- | --- |
| 3 | 변환·병합·점수·판정은 코드가 한다. LLM이 낸 confidence로 분기하지 않는다. LLM은 map_class·extract(그래프)와 정해진 그래프 밖 서비스에서만 부른다 | 'LLM이 승인한다'는 판정을 LLM이 하는 일이다. 새 호출 위치(검토)도 생긴다. 이 CR의 새 원칙 한 문장도 '지금 단계'로 한정했다 | **별도 CR + 원칙 변경 승인.** 문구 방향(제안만, 이 문서는 바꾸지 않는다): "승인·수정은 AI 검토자가 제안하고, 코드 검증을 통과한 것만 반영한다(제안 → 코드 검증 → 반영)" |
| 5 | 사람 수정값은 `overrides`에만 둔다. LLM 노드는 `overrides`를 읽지도 쓰지도 않는다 | AI 검토자가 값을 고치려면 `overrides`를 읽거나 써야 하고, AI 수정을 사람 수정과 구분해 담을 자리가 없다 | AI 수정값은 `overrides`와 분리된 자리(제안 데이터)에 두고 코드 검증 뒤에만 반영, 사람 수정이 항상 이긴다는 문구. State·계약 변경이므로 승인 필요 |
| 4 | 모든 값은 Evidence를 갖고 `methods`를 누적한다. 모르면 null, 모호하면 ambiguous 이슈. 추측으로 채우지 않는다 | AI 수정값도 Evidence(원문 인용 + 근거 온톨로지 규칙)와 `methods`가 있어야 한다. 'AI가 고쳤다'는 출처가 `methods`에 누적돼야 한다 | `methods`에 AI 검토 출처 추가, 수정값의 원문 인용 재검증을 코드가 한다 |

### 11.3 선행 조건

1. **평가**: 단계 1이 남기는 데이터(정책 판정 스냅샷, 사람 결정과의 비교)로 AI 검토자를 **사람 라벨에 대해 평가**한다: 일치율과 **오승인 0건** 기준(숫자는 데이터 후 결정). 사람의 plain 승인이 훑어보기일 수 있다는 라벨 신뢰 문제(9절)를 먼저 푼다
2. **수정 범위 제한과 수정 이력**: 고칠 수 있는 속성·변경 폭의 한계(예: 핵심 속성 수정은 사람), 수정 전·후 값·근거·모델·프롬프트 버전·trace를 남기는 이력
3. **온톨로지 근거 인용**: 승인·수정의 근거로 어떤 온톨로지 규칙·어휘 항목을 썼는지 남긴다(단계 1의 `explain_normalization`을 재사용)
4. **롤백**: 잘못된 AI 승인은 R1(무효 + 대체)로, 잘못된 AI 수정은 수정 이력으로 되돌린다
5. **권한·SSO**: AI 검토자와 사람 검토자를 구분하고, AI 검토자를 켜고 끄는 권한을 정한다(지금 검토자는 이름 입력뿐이다)

### 11.4 안전 구조 후보(결정 아님)

| 후보 | 내용 | 장단점 |
| --- | --- | --- |
| (가) 정책을 못 푸는 AI 검토자 | AI 검토자는 코드 정책(C1~C9)을 풀지 못한다. 정책의 hold 이유를 **줄이는 방향으로만** 일한다(예: 모호한 값에 근거를 찾아 제안, 클래스 경합 해소 제안). 제안이 반영되면 코드 정책이 다시 평가하고 모든 조건을 통과해야 승인된다 | 승인 주체가 계속 코드라 단계 1의 안전이 유지된다. 대신 코드 조건에 걸리는 건(예: 중복 후보)은 AI가 풀 수 없다 |
| (나) 제안 → 코드 검증 → 반영 | AI 검토자는 수정·승인을 **제안 데이터**로만 내고, 코드가 원문 인용·온톨로지 제약·변경 폭을 검증한 것만 반영한다(온톨로지 제안 CR-003과 같은 구조) | 원칙 3·5의 정신(LLM 출력은 검증 전에 반영 안 함)과 맞다. 검증 규칙을 코드로 쓰는 일이 커진다 |

두 후보는 겹칠 수 있다(제안 → 검증 → 정책 재평가).

### 11.5 단계 1에서 미리 남겨 둘 데이터

- **정책 판정 스냅샷**: `policy_decision`(T2)이 `hold`도 조건별 사유·`observed`·재조회 결과·`inputs_digest`로 남긴다(이미 설계에 있다. 단계 2의 평가 자료다)
- **사람 결정과의 비교**: shadow 쌍(4.3절)과 hold 건의 사람 결정(`review_action`)·사람 수정(`evidence_event(stage=review)`, `overrides` 전·후). hold 건의 같은 라운드 payload는 덮어써질 수 있으므로 판정 스냅샷의 해시와 보관 원본으로 다시 만들 수 있게 한다
- **LLM 관여 이력**: `llm_involvement`(모델·프롬프트 버전·trace id·원문 근거), 분할 출처. 단계 2는 이 기록 위에서 'AI 검토자의 관여'를 같은 모양으로 더한다
- **정정·표본 검토·R1 무효 사건**: AI 검토자의 오승인 평가 기준 자료

### 11.6 결정할 질문(구현 상세는 단계 2의 별도 CR에서)

| # | 질문 | 생각해 볼 방향 |
| --- | --- | --- |
| S2-1 | AI 검토자의 권한 범위: 승인만? 값 수정까지? 고칠 수 있는 속성은? | 처음에는 '정책이 통과하도록 근거를 보강하는 제안'만(후보 (가)) |
| S2-2 | 원칙 변경 방식: 원칙 3·5를 직접 고칠지, '제안 → 코드 검증 → 반영' 구조라 지금 문구 안에서 해석할지 | 문구 변경이 정직하다(해석으로 넘기면 원칙이 흐려진다) |
| S2-3 | 평가 기준: 사람 라벨 대비 일치율·오승인 0건의 숫자와 표본 크기, 라벨의 신뢰를 어떻게 확보하나 | 단계 1 데이터를 본 뒤(D4와 같은 원칙) |
| S2-4 | 수정 반영의 책임: 수정 이력·롤백 단위, 반영 뒤에도 사람 표본 검토를 얼마나 둘지 | R1과 수정 이력의 조합 |
| S2-5 | 권한·SSO: AI 검토자 계정과 사람 구분, 누가 켜고 끄나 | SSO 결정(검토자 권한 미결)과 함께 |

## 부록 A. 설정 키와 시작 후보 값(승인 전, 측정한 값이 아니다)

**숫자는 모두 자리 표시이고 켜는 근거가 아니다(11/09 D4: 데이터 후 결정, 10.2절).** 키와 구조만 이 문서가 정한다.

```yaml
auto_register:                 # 이 CR. 처음 정한 값이고 운영하며 조정한다
  mode: off                    # off | shadow | live. 기본 off. shadow는 사람 검토를 그대로 두므로 먼저 켠다. live는 R1·순차 처리자 뒤
  hold_split_origins: [llm, manual_from_llm, manual]   # C6. 조이기만 하는 값(11/09 D1). 첫 단계는 규칙 분할+단일 문서만. 비우면 출처로는 막지 않는다
  min_class_score: 0.90        # C5. 코드가 계산한 클래스 점수(mapping.score 공식)의 하한. mapping.threshold(0.70) 이상만 허용. 데이터 후(DA5)
  max_per_day: 20              # C9. live 일일 자동 승인 상한(S2). 0이면 live여도 승인 없음. 데이터 후(DA3)
  worker:
    step_timeout_seconds: 300  # P11. 한 건의 제출~종료 대기 한도. 넘으면 자동 처리 중지. 데이터 후(DA6)
  sample_review:
    rate: 0.50                 # 자동 승인 건 중 사후 표본 검토 대상 비율(안정 뒤 낮춘다). 데이터 후(DA2)
    min_per_week: 5
  breaker:                     # 데이터 후(DA4)
    window_days: 7
    min_decisions: 20          # 이 수 미만이면 평가하지 않음
    max_corrections: 1         # 기록된 정정 수가 이 값 이상이면 열림
    max_sample_failures: 1     # 표본 검토 오판 수가 이 값 이상이면 열림

metrics:
  max_window_days: 90
  max_rows: 20000              # 사유 분포 등 Python 집계의 행 상한. 넘으면 truncated
  cache_seconds: 60
```

코어 조건은 settings에 없다(P3). `hold_split_origins`는 조건을 더 조이는 값이라 이 원칙과 충돌하지 않는다. `POLICY_VERSION`은 코드 상수, 지문은 `auto_policy.lock`.

## 부록 B. 문구 제안(승인 전, 이 CR은 CLAUDE.md·PRD를 바꾸지 않는다)

**새 원칙 한 문장(11/09 D2, Q9)**: 승인 주체는 사람 또는 승인된 코드 정책(순수 함수)이며, LLM은 승인하지 않는다(지금 단계). 번호·위치는 사용자가 정한다. **원칙 3 본문은 이번에 바꾸지 않는다.**

**폐기(11/09 사용자 결정)**: 이전 제안의 원칙 3 추가 문장("…LLM이 나눈 후보는 어떤 설정으로도 자동 승인하지 않는다"). 이유: D1이 LLM 관여를 게이트가 아니라 기록으로 정했다.

**폐기(11/09 사용자 결정)**: `CR-NEXT-free-form-split` 부록 1의 합친 문장(옛 Q13). 이유: D2로 새 원칙은 이 한 문장이고, LLM 분할 보조의 원칙 3 문구는 그 문서에서 보류다.

**CLAUDE.md 원칙 11**: 판단의 순수 함수 목록에 `auto_policy.evaluate`를 더한다.

**CLAUDE.md '무엇을 만드나'**: "…기존 품번과 중복을 찾은 뒤 담당자 검토(또는 승인된 자동 정책의 판정과 감사 기록)를 거쳐 Neo4j 부품 마스터에 등록하는…"

**PRD 8절 review_mode 표 뒤에 추가할 문단(개요)**: 자동 등록 정책은 그래프 밖 실행기 훅이 `auto_policy.evaluate`로 판정하고, 단일 처리자가 한 건씩 승인 직전에 현재 마스터를 다시 조회한 뒤 사람이 누르는 것과 같은 승인 경로로 제출한다. `auto_decide`(평가 전용)와 별개다. 조건·단계·기록은 이 CR의 3~5절을 따른다.

**DECISIONS T3 갱신안**: "자동 승인 범위: `off`이면 전건 검토. `shadow`는 기록만. `live`는 `auto-policy`의 모든 조건을 만족한 건만 자동이고 R1(되돌리기)과 순차 처리자가 있어야 한다(켜는 기준: 데이터 후 결정, DA1)."
