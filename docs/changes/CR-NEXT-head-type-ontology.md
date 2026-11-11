# CR-NEXT 머리 모양을 값으로 구분하는 온톨로지: `headType` 개념 속성과 클래스의 고정 값 제약

- 상태: **승인됨(사용자 11/12 "바로 해주세요. 병렬로", 9절 Q1~Q12는 기본값 채택).** **진행 현황(11/12, U10 시점): U1~U6·U8 구현·병합 완료(`PDM`), U7(계약 7·웹 표시) 진행 중, U9(온톨로지 내용·gold) 대기, U10(문서)은 U1~U6·U8의 결과만 반영했다(아래 '단위 진행표'와 11절 '구현 중 달라진 점').** 계획했던 순서: U1 → U2~U8 병렬 → U7 → U9 온톨로지 내용(**사용자가 직접 승인했으므로 코딩 에이전트가 `PDM` 브랜치에 적용한다. 병합·`ontology sync`는 사람·관리자가 확인한다**) → U10 문서. CLAUDE.md의 '온톨로지 변경은 관리자가 한다'는 그대로 두고(이 문서가 고치지 않는다), 이번 U9만 사용자가 직접 승인한 작업이다. 11/09 초안 때 이 문서만 있던 상태는 지났고, 단위별 코드는 5절 순서로 들어간다
- 작성: 2026-11-09, 설계 세션. **개정 2026-11-12**: 기준을 현재 저장소로 옮겼다(1.1절 '옛 → 새'). CR 번호는 사용자가 부여한다(그때까지 NEXT)
- 기준(11/12 개정): **`PDM` 브랜치 `1a3efee`**(온톨로지 0.19.0, 계약 6, 작업은 브랜치 `PDM-cr2`의 worktree). 아래 1절·4절의 `파일:줄`은 11/09 초안 때 `origin/main` `1e1ab9e`(PR #22 병합 뒤)를 읽은 값이라 줄 번호가 달라졌을 수 있다(구현 단위가 확인한다). 현재 클래스 구성·버전·계약 번호는 1.1절이 정본이다. 프롬프트의 임시 처방은 만들지 않았다(사용자 결정 11/09). 이 CR이 제안 프롬프트를 처음 바꾼다
- 원문: 운영 기록과 사용자 결정(11/09). **사용자의 도메인 사실: 속성이 같아도 머리 모양이 다르면 다른 볼트(클래스)다**(육각볼트 ↔ 소켓(렌치)볼트·버튼 렌치볼트·접시 렌치볼트·캐리지볼트·아이볼트·U볼트·앵커볼트). 지금 온톨로지는 형제 리프를 '서로 다른 구분 속성의 존재'로만 구분해서, 새 종류의 볼트 제안이 L5로 탈락(운영 기록 1건)하거나 프롬프트 1.2.0에서 LLM이 '구분할 측정 가능한 치수값이 없다'며 포기했다(21건 중 19건)
- 근거 문서: CLAUDE.md(원칙 1·2·3·4·16, '멈추고 물어볼 것'), docs/PRD.md #storage·#neo4j·10절 '표기 일치'·컴파일·lint, `docs/changes/CR-003-ontology-agent.md`, `CR-007-ontology-versions.md`, `CR-004`(dedupe 범위 D22)
- 요청: PDM 요청서 `opms-request-bolt-shape.md`(11/11, CAD 형상으로 볼트 종류를 판단하려는 PDM 쪽 필요. 새 리프 2개·`FLAT HEAD CAP SCREW` 확인·`driveType` 후속·`headDiameter` 비요청·Q4·Q6을 이 문서가 4.9·4.10절·2절·8절·9절 Q13·Q14로 받았다)
- 결정 번호: `H1`~`H22`(3절), 프로젝트 결정 `D43`(`docs/DECISIONS.md`). 질문: `Q1`~`Q12`(9절, 기본값 채택), `Q13`·`Q14`(이 CR 범위 밖 별도 논의), `Q15`(11/12 개정에서 생긴 것)

## 단위 진행표 (11/12, U10 시점)

| 단위 | 상태 | 커밋(`PDM` 병합) | 구현 결과의 요점 |
|---|---|---|---|
| U1 스키마·컴파일·스냅샷·diff | 완료·병합 | `dc20901`(병합 `740a0b6`), 첫 커밋 `1d25d69`(변경 전 스냅샷 0.19.0 고정) | `ConstraintSpec.fixed`, 컴파일 검사, `EffectiveProperty.fixed`(None이면 해시·JSON에서 뺌), `fixed_values`·`dedupe_class_codes`, diff `fixed_change`, `protection_violations`. 해시 불변, `COMPILER_VERSION` "1" 유지 |
| U2 lint | 완료·병합 | `67107b0`(병합 `38b8d1e`) | `_siblings` 쌍 단위(H7). 고정 값이 없으면 결과·문장 불변 |
| U3 dedupe 범위 | 완료·병합 | `4150f0b`(병합 `8f6596b`) | `DedupeScope.class_codes`, dedupe·register 재확인이 `dedupe_class_codes`. 재확인 힌트의 한계 확인(11절 7행) |
| U4 노드 | 완료·병합 | `a6ce91f`(병합 `280ea3d`) | extract는 고정 속성을 묻지 않음, normalize 채움, validate `not_in_allowed` |
| U5 map_class | 완료·병합 | `597efda`(병합 `ecab5d3`) | 후보 표 '고정 값' 열, `class_mapping` **0.5.0** |
| U6 제안 | 완료·병합 | `9d7afd8`(병합 `5395003`) | `fixed_concept`·`ProposedConstraint.fixed`·후처리·apply·그래프, `ontology_proposal` **1.2.0** |
| U7 계약·화면 | **진행 중**(다른 에이전트) | — | 계약 6 → 7, `contracts/`·`contract.gen.ts` 재생성, 화면 칸. 끝나면 PRD 9절 계열을 고친다 |
| U8 마이그레이션 | 완료·병합 | `bf10049`(병합 `e7ce605`) | `registry migrate fixed-values [--apply] [--batch-size 500]`. `MIGRATE_ORDER` 밖 선택 단계. **어떤 DB에도 아직 실행하지 않았다** |
| U9 온톨로지 내용 | **완료·병합**(11/12) | — | 0.20.0 내용과 `tests/fixtures/ontology` 복사본. **사용자 결정(11/12): `headType`은 소켓·버튼·접시 머리 볼트(`SocketHeadBolt`·`ButtonHeadBolt`·`CountersunkHeadBolt`)만 고정하고 `Bolt` 속성으로 두지 않는다. 육각·플랜지·나비볼트는 고정을 달지 않는다(gold 기대값 수정 0: `Bolt.headType`이나 고정을 달면 normalize가 키를 늘려 gold 28건이 깨진다). `Wing` 개념은 만들어 두었고 고정은 gold 갱신과 함께 후속.** `map_class` 후보 상한 20 → 25(리프 21개). 병합·`sync`·백필은 사람·관리자 |
| U10 문서 | 이 문서 11절·10절 체크리스트로 **일부 완료** | (이 커밋) | PRD·DECISIONS·CLAUDE.md '명령어' 한 항목. 계약 7과 U9 결과는 쓰지 않았다 |

## 승인이 필요한 변경 (CLAUDE.md '멈추고 물어볼 것')

| 항목 | 이 CR에서 | 승인 필요 |
|---|---|---|
| State 필드 | **없음**. `normalized`·`property_specs`의 내용이 달라질 뿐 키·형식은 같다 | 아니오 |
| Issue 코드 | **없음**. 고정 값 위반은 기존 `not_in_allowed`(validate, error)를 쓴다(H12) | 아니오 |
| interrupt payload·resume 형식 | **없음**. 저장되는 `ReviewPayload`의 모양은 그대로다 | 아니오 |
| 계약(`contracts.py`) | 읽기 전용 필드 셋에 `fixed: str \| None`을 더한다: `ProposedConstraintView`, `SchemaEffectivePropertyView`, `GraphEffectiveProperty`(8.2절). `CONTRACT_VERSION` "6" → "7"(Q8. 6은 `fit_check`(D40)가 이미 올렸다. **7은 구현 뒤 확정**한다). `contracts/`·`web/src/contract.gen.ts`는 재생성 | **예** |
| Protocol 시그니처 | **없음**. `OntologySource`·`ProductRepo`·`OpsRepo`·`DocParser`·`LLM`·`ProposalStore`는 그대로. `CompiledOntology`(스냅샷 모델)에 읽기 메서드가 늘고 `similarity.DedupeScope`에 필드가 늘 뿐이다 | 아니오(알림) |
| 온톨로지 YAML 스키마 | `constraints.yaml`의 항목에 선택 필드 `fixed`(개념 코드)를 더한다. 기존 파일은 그대로 읽힌다(H1). `classes.yaml`·`properties.yaml` 스키마는 그대로 | **예** |
| 컴파일 결과 형식 | `EffectiveProperty.fixed`(None이면 해시에서 뺀다 → 지금 스냅샷 해시 불변, H5). `COMPILER_VERSION`은 "1" 그대로(Q7) | **예** |
| lint·diff 판정 | lint `_siblings`가 '고정 값이 다르면 구분됨'을 본다(H7). `diff_compiled`에 고정 값 변경 행을 더한다(H15). 새 lint 코드는 없다 | **예** |
| Neo4j 그래프 모델 | 새 라벨·관계 유형·제약·인덱스 **없음**. `:HAS_PROPERTY` 관계 속성 `fixed`가 생길 수 있다(`loader.graph_rows`가 `declared`를 그대로 옮긴다). `:Part`는 기존 속성 하나(`headType`)와 기존 `:HAS_VALUE` 연결이 는다 | **예**(모델 변경으로 본다) |
| 운영 DB 스키마(Alembic) | **없음**. 제안 본문 JSON 안의 선택 필드(`ProposedConstraint.fixed`, 기본 None)뿐이라 열·표 변경이 아니다 | 아니오(알림) |
| settings.yaml | **없음**. 임계값·가중치를 바꾸지 않는다(핵심 속성에 넣지 않으므로, H9) | 아니오 |
| `ontology/` 내용 | `headType` 속성, `head_type` 체계 개념 10개, `Bolt`·`HexBolt`·`HexFlangeBolt`·`SocketHeadBolt`·`WingBolt` 제약, 새 리프 `ButtonHeadBolt`·`CountersunkHeadBolt`, 표기 행, 버전 0.19.0 → 0.20.0(4.9절 초안). **사용자 직접 승인(11/12)으로 코딩 에이전트가 `PDM` 브랜치에 적용한다(U9). 병합·`ontology sync`는 사람·관리자가 확인한다** | **예**(승인됨) |
| 프롬프트 | `class_mapping` 0.4.0 → **0.5.0**, `ontology_proposal` 1.1.0 → **1.2.0**(H17. 11/12 U10 정정: 초안의 '0.3.0 → 0.4.0'은 낡은 표기였다). `extract`·`extract_retry`는 그대로. `versions.lock` 갱신 | **예** |
| gold 기대값 | `data/gold/spec_*.json`의 `checkpoints.normalize`와 `final_answers.props`에 `headType` 키가 늘어난다(7.3절). dedupe·extract·map_class 기대는 그대로 | **예** |
| 데이터 이전 | 새 명령 `registry migrate fixed-values`(기존 `:Part`에 클래스의 고정 값을 채운다, H19). 운영 DB·Neo4j 백업 뒤 사람이 실행 | **예** |
| 의존성 | 없음 | 아니오 |

**바꾸지 않는 것**: State 필드, Issue 코드, interrupt payload·resume 형식, Protocol 시그니처, 운영 DB 스키마, settings.yaml, 의존성, `:DedupeLock` 키 규칙, `dedupe`의 점수·임계값(`similarity.score_candidates`), `key_properties`·`blocking_key`, 협력사 품번 경로, `ontology/`에서 코드가 한 번이라도 쓴 기존 코드, 제안이 '추가만 한다'는 규칙(CR-003 E1), 코딩 에이전트가 온톨로지를 적용하지 않는다는 일반 선(CLAUDE.md. 이번 U9만 사용자가 직접 승인한 예외이고 병합·sync는 사람 몫이다)

---

## 1. 배경과 현재 코드(사실)

아래는 모두 main `1e1ab9e`의 코드를 읽어 확인했다(실행으로 확인한 것은 '실행'이라고 적었고, 없으면 읽기다).

| 무엇 | 지금 | 위치 |
|---|---|---|
| 클래스 | `MechanicalPart > Fastener > Bolt`, 리프 `HexBolt`(구분 속성 없음), `HexFlangeBolt`(`distinguishing_properties: [flangeDiameter]`). `Bolt`만 `key_properties`(threadSize·length·material·surfaceTreatment, blocking은 threadSize)를 두므로 계열 루트다 | `ontology/classes.yaml` |
| 형제 구분 | lint `_siblings`가 같은 부모의 **리프**를 `own_distinguishing` 집합으로 묶고, 묶음이 둘 이상이면 각 리프를 W4로, 새 리프(제안 검사의 엄격 모드)는 L5로 낸다. 빈 집합 둘도 같은 묶음이다 | `ontology/lint.py:142-153`, `:31` |
| 구분 속성의 뜻 | '속성의 **존재**'다. `CompiledClass.distinguishing`(조상 경로 합)·`own_distinguishing`·`sibling_markers`(형제의 구분 속성 중 이 클래스에 없는 것). 값의 차이를 적을 곳이 없다 | `ontology/compiled.py:44-59`, `compile.py:371-385` |
| 제약 | `constraints.yaml`은 클래스 → 속성 → `{required, min, max, severity}`다. 조상 경로를 따라 **적은 필드만** 덮어써 `EffectiveProperty`가 된다. 원본에 적힌 그대로는 `declared`에 있고 `graph_rows`가 `:HAS_PROPERTY` 관계 속성으로 옮긴다(`severity`는 `sev_<코드>`로 펼침) | `ontology/spec.py:81-87`, `compile.py:336-346`, `loader.py:148-152` |
| 스냅샷 해시 | `content_hash(content())`. `content()`는 `lookup`이 None이면 그 키를 뺀다(KAN-104가 옛 스냅샷의 해시를 지킨 방식) | `compiled.py:129-134` |
| dedupe 후보 범위 | `dedupe_scope`가 `family_root`와 `blocking_key`(`Bolt|threadSize=M8`)를 준다. dedupe는 `snapshot.descendants(family_root)` 전체를 후보 클래스로 `find_candidates`에 넘긴다. 즉 **같은 계열의 모든 리프가 후보다**. register도 같은 목록으로 :DedupeLock 안에서 재확인한다 | `similarity.py:96-114`, `nodes/dedupe.py:73-75`, `nodes/register.py:47` |
| dedupe 점수 | `key_properties`의 가중 일치율. confirmed ≥ 0.95, suspected ≥ 0.70(settings `dedupe`). 클래스는 점수에 들어가지 않는다. 기존 품번 값이 None이면 그 속성은 비교에서 뺀다 | `similarity.py:26-93`, `settings.yaml:27-30` |
| 클래스 판정 | `map_class`: 표기(`terms`)가 원문에 있는 리프를 앞에 두고(`rank_candidates`) LLM이 고른다. 점수는 코드가 `base + direct_term + distinguishing − competing`으로 계산하고, 구분 속성 근거가 없거나 형제 구분 속성이 문서에 보이면 상한 0.6을 건다 | `nodes/map_class.py:26-67` |
| 속성 추출 | `property_specs(class_code)`의 모든 유효 속성을 LLM에 묻는다. 빠진 것은 코드가 `not_found`로 채운다. 그래서 `normalized`의 키 집합은 `property_specs`와 같다 | `nodes/extract.py:90-158`, `nodes/normalize.py:84-108` |
| 개념 검증 | 개념형 값이 선택 가능한 개념이 아니면 `not_in_allowed`(`data.allowed`에 허용 코드) | `ontology/validation.py:87-91` |
| 저장 경계 | 등록은 `snapshot.project(class_code, values)`로 명세 안의 키만 `:Part`에 쓰고, 개념형은 `:HAS_VALUE {prop}`로 `:Concept`에 잇는다 | `nodes/register.py:32-53`, `stores/product_queries.py:23-32` |
| 제안(CR-003) | LLM 출력 `ClassProposal`·`PropertyProposal`·`ConstraintProposal{class_code, prop, is_required}`·`ConceptProposal` → 후처리 `draft.build_draft` → 정규형 `ProposalDraft` → `check_proposal`(가상 적용 compile + lint(엄격) + diff '추가만') → 관리자 `proposal apply`(YAML을 결정적으로 옮김). 제약의 `required`는 코드가 정한다(E32) | `llm/schemas.py:55-110`, `proposals/draft.py:159-164, 374-386`, `check.py:154-171, 346-361`, `apply.py:226-237` |
| 제안 프롬프트 | 1.1.0: '같은 부모 아래에 리프가 둘 이상이면 리프마다 서로 다른 구분 속성을 적는다'. 구분은 속성 존재로만 시킨다 | `llm/prompts/ontology_proposal.md` |
| 버전 올림 | patch = 라벨·표기·정의, minor = 제약·규칙·추가, major = 삭제·자료형·`family_root`·블로킹 집합 변경·리프→비리프 | `ontology/diff.py:1-12, 107-127` |
| gold | `check_normalize`는 `normalized`의 키 집합이 기대와 **같아야** 하고, `final_answers.props`도 키 집합을 비교한다. `check_extract`는 `attempts`에 적힌 속성만 본다 | `tests/gold/test_gold.py:75-95, 122-138` |

**이 사실에서 나온 결론 둘**

1. **머리 모양을 적을 곳이 없다.** 구분 속성은 존재만 말하므로, 같은 속성 집합을 쓰는 리프(육각볼트·소켓볼트·버튼볼트…)는 W4/L5가 되고, 제안 프롬프트는 '리프마다 다른 구분 속성'을 요구하니 LLM이 클래스마다 형태 속성을 새로 만들거나(우회) 포기한다.
2. **클래스가 달라도 dedupe는 분리하지 않는다**(4.4절). 계열 전체가 후보이고 점수에 클래스가 없다. 소켓볼트 클래스를 만들면 치수가 같은 육각볼트가 후보에 올라온다. (**11/12 U10 정정**: 초안은 '`confirmed` 중복(점수 1.0)이 된다'고 적었지만 틀렸다. `similarity.score_candidates`의 `class_capped`(KAN-115)가 후보 클래스가 다르면 점수와 관계없이 suspected까지만 보낸다. 같은 이유로 `HexBolt`와 `HexFlangeBolt`의 핵심 속성이 같아도 확정 중복이 아니라 suspected다. 11절 1행)

### 1.1 11/12 개정: 기준 갱신 (옛 → 새)

11/09 초안은 `origin/main` `1e1ab9e`(온톨로지 0.7.0, 계약 5)를 가정했다. 그 뒤 `PDM` 브랜치에 병합·적용된 것(0.15.0~0.19.0, `fit_check`)을 읽고 아래만 고쳤다. 1절 표와 3절·4절의 설계(H1~H22)는 이 변경으로 바뀌지 않는다.

| 항목 | 11/09 초안 | 11/12 개정(현재 `PDM` 1a3efee) |
|---|---|---|
| 온톨로지 버전 | 0.7.0 → 0.8.0 | **0.19.0 → 0.20.0**(minor. 속성·개념·리프 추가와 `declared` 변경뿐이다) |
| 계약 | 5 → 6 | **6 → 7**. 6은 `fit_check`(D40, `FitJudgementView` 등)가 이미 올렸다. 7은 이 CR의 읽기 전용 `fixed` 필드 셋이며 구현 뒤 확정한다 |
| 볼트 클래스 구성 | `Bolt` 아래 `HexBolt`·`HexFlangeBolt`(1절 표) | `Bolt` 아래 `HexBolt`·`HexFlangeBolt`·**`SocketHeadBolt`**(0.15.0, 구분 속성 `[socketSize]`)·`HandTightBolt` > `WingBolt`. 새 리프 `ButtonHeadBolt`·`CountersunkHeadBolt`를 이 CR이 더한다(4.9절) |
| 소켓 머리 클래스 이름 | 4.7·6.5절 예시 `HexSocketBolt` | 이미 적용된 **`SocketHeadBolt`**(라벨 '육각구멍붙이볼트', `docs/changes/onto-pdm-merge/socket-head-bolt-class.md`). 새 클래스를 만들지 않고 이 클래스에 `headType: {fixed: Socket}`을 건다 |
| 같은 구분 속성의 형제 | 없음(`flangeDiameter`만 구분 속성) | **`SocketHeadBolt`·`ButtonHeadBolt`·`CountersunkHeadBolt`가 모두 `[socketSize]`**라 값 없이는 W4다. 이 CR이 풀려는 바로 그 사례가 됐다 |
| 대체 규칙 | 언급 없음 | `rules.yaml`에 `substitutes`(`HexFlangeBolt`↔`HexBolt`, `WingBolt`↔`HexBolt` 등)가 이미 있어 '다른 부품이지만 대체 가능'은 규칙이 말한다. 머리가 다르면 dedupe 후보에서 빠지는 H8과 충돌하지 않는다(다른 부품이고, 대체는 별도 판정이다) |
| 시험 픽스처 | 7.3절 '`tests/fixtures/ontology`는 그대로' | `tests/fixtures/ontology`는 `ontology/`의 복사본이고 `test_fixture_is_copy_of_real_ontology`가 해시를 비교한다. **U9에서 같은 커밋에 복사본도 고친다**(7.3절). U1~U8은 별도 픽스처 `ontology_head`만 쓰므로 영향이 없다 |
| gold 영향 | `spec_01~06·08` | `HexBolt`·`HexFlangeBolt`를 쓰는 `spec_01~06·08~10`과, `WingBolt`에 고정 값을 걸면(Q15) `spec_12`(7.3절) |
| 온톨로지 적용 주체 | 관리자(U9) | 사용자 직접 승인(11/12)으로 코딩 에이전트가 `PDM` 브랜치에 적용. 병합·`ontology sync`는 사람·관리자 |
| 결정 번호 | 없음 | `DECISIONS.md` **D43**(`D42`까지 사용 중). PRD A-번호는 A-43까지 사용 중이고 이 CR은 새 경로를 만들지 않는다 |
| 요청서가 더한 것 | — | 새 리프 2개(4.9절), `FLAT HEAD CAP SCREW` 표기 확인(4.9절, 불확실), `driveType` 후속 값 초안(4.10절), 형상 비율표·`headDiameter`·`headHeight`는 OPMS에 두지 않음(2절 비목표·8절), PDM의 읽기 경로·CAD 근거 evidence는 별도 논의(Q13·Q14) |

---

## 2. 목표와 비목표

**목표**
1. 머리 모양을 **개념 값**(`headType`)으로 두고, 클래스가 그 값을 **고정**하는 것으로 형제를 구분한다(육각볼트 = `Hex`, 소켓볼트 = `Socket`). 속성이 같아도 값이 다르면 다른 클래스로 lint를 통과한다
2. 머리 모양이 다른 부품이 **중복 후보에서 서로 빠진다**. 점수·임계값·핵심 속성은 건드리지 않는다
3. 고정 값은 사람이 입력하지 않고 클래스에서 **코드가 채운다**(LLM이 만들지 않는다). 규칙은 데이터(YAML)에서 읽고 코드는 클래스·속성 이름으로 분기하지 않는다(원칙 1)
4. 제안 에이전트가 새 볼트 종류를 제안할 때 '새 속성'이 아니라 **기존 `headType`의 값을 고르고, 없으면 새 개념 값을 더하는** 길을 따른다
5. 지금의 스냅샷 해시·옛 버전 비교·제안 검사의 '추가만' 판정이 깨지지 않는다(하위 호환)
6. 기존 `HexBolt`·`HexFlangeBolt`와 이미 등록된 `:Part`에 값을 채우는 길이 있다

**비목표**
- 머리 모양 외의 형상(구동부 종류: 육각 구멍·십자, 나사 끝 모양)을 모델링하지 않는다. 같은 방식(`fixed`)을 다른 속성에 쓸 수는 있지만 이 CR이 속성을 더 만들지 않는다. **구동부 `driveType`은 별도 CR 후보이고 이 문서는 값 초안만 4.10절에 적는다**
- **형상 판정 비율표(머리 지름/나사 지름 등)와 `headDiameter`·`headHeight` 속성은 OPMS에 두지 않는다**(PDM 요청서 4절). 기하 조건을 표현하는 규칙 유형이 OPMS에 없고(새 규칙 유형은 코드 변경이다), 사양서에서 추출할 값이 아니라 CAD 측정 근거이며, `Bolt`에 두면 `extract`가 모든 유효 속성을 LLM에 묻는 탓에 사양서 추출 비용만 늘어난다. PDM 분류기 설정으로 두고, OPMS에 두고 싶으면 별도 CR로 논의한다
- PDM이 OPMS의 클래스·`fixed` 값을 읽는 길과 CAD 근거를 등록 요청의 evidence로 받는 일은 이 CR의 구현 범위가 아니다(9절 Q13·Q14)
- `headType`을 핵심 속성(`key_properties`)에 넣지 않는다(H9). 유사도 점수·`DupCandidate`·검토 화면의 핵심 속성 칸을 바꾸지 않는다
- 숫자(decimal)·문자열(string) 속성의 고정 값은 하지 않는다. 개념형만(H2)
- 클래스 이름·속성 이름으로 분기하는 코드를 두지 않는다
- 제안·apply·sync의 경계(원칙 2·3)와 웹이 apply·sync를 부르지 않는다는 선은 그대로다. U9의 `ontology/` 변경은 사용자가 직접 승인한 작업이라 코딩 에이전트가 `PDM` 브랜치에 적용하지만(제안 기능의 apply 경로가 아니다), 병합·`ontology sync`는 사람·관리자가 한다
- 완전히 별도인 '형상 개념 그래프'(머리 모양을 계층·관계로 모델링)를 이번에 만들지 않는다(H21)

---

## 3. 결정 목록

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| H1 | **고정 값은 `constraints.yaml` 항목의 선택 필드 `fixed`(개념 코드)로 쓴다.** `HexBolt: headType: {fixed: Hex}`. `ConstraintSpec`에 `fixed: str \| None = None`을 더하고, 조상 경로에서 `required`·`min`·`max`처럼 적은 필드만 덮어쓴다 | 이미 있는 '클래스 × 속성 제약 + 상속 + 덮어쓰기'를 그대로 쓴다. `declared`에 자동으로 들어가 `:HAS_PROPERTY` 관계 속성이 되고(코드 변경 없음), 제안은 제약 항목 하나(클래스, 속성, 값)로 표현된다(H16). 최소 변경 | `classes.yaml`에 `fixed_values:` 필드(`distinguishing_properties`의 짝): 상속 병합을 새로 짜야 하고 제안 스키마가 클래스 본문과 제약 두 곳으로 갈라진다. `equals`·`value`: 비교 연산자로 읽혀 모호 |
| H2 | **`fixed`는 개념형 속성에만 쓴다.** 값은 그 속성의 체계에 있는 **선택 가능한** 개념 코드여야 한다. 아니면 compile 오류 | 개념형 값은 '선택 가능한 개념 코드 또는 None'이라는 불변식(원칙 14)과 같다. 숫자·문자열의 고정은 뜻(허용 오차·표기)이 갈린다 | decimal·string 고정: 요구가 없고 비교 규칙이 필요하다 |
| H3 | **조상이 고정한 값을 후손이 다른 값으로 덮어쓰면 compile 오류**(`_check_flattened`). 후손이 고정을 지울 수도 없다(None = 상속) | 부모가 '육각 머리 볼트'면 자식은 육각이다. 덮어쓰기를 허용하면 구분이 거짓이 된다 | 덮어쓰기 허용 |
| H4 | **머리 모양 속성은 `headType`(ko '머리 모양', en 'Head type'), 체계 `head_type`, 자료형 concept, `Bolt`에 `required: false`로 둔다.** 모든 볼트 리프가 유효 속성으로 물려받는다 | 사용자가 정한 이름(Q1). 계열 루트에 두면 새 볼트 클래스가 속성을 다시 만들 필요가 없다. `required: false`: 고정 값이 있는 클래스는 코드가 채우고(H11), 없는 클래스는 문서에 없을 수 있다 | `required: true`: 고정 값이 없는 옛 클래스가 갑자기 필수 위반이 된다 |
| H5 | **`EffectiveProperty.fixed: str \| None = None`을 더하고 `content()`에서 None이면 뺀다.** `COMPILER_VERSION`은 올리지 않는다. 변경 전 스냅샷 JSON과 해시를 `tests/fixtures`에 고정해 불변을 테스트한다 | KAN-104가 `lookup`으로 같은 방식을 썼다(`compiled.py:79, 129-134`). 고정 값을 쓰는 원본만 해시가 바뀌므로 0.19.0 이하 스냅샷은 `hash` 검사(CR-007 V7)를 그대로 통과한다. 새 필드가 None일 때 형식이 같으므로 `COMPILER_VERSION`도 그대로(KAN-104와 같은 판단, Q7) | `COMPILER_VERSION` 올림: 옛 버전 열람이 '형식이 다르다'로 오해를 부른다 |
| H6 | **`CompiledOntology`에 읽기 메서드 둘**: `fixed_values(class_code) -> dict[str, str]`(유효 고정 값, 속성 키 → 개념 코드), `dedupe_class_codes(class_code) -> list[str]`(H8) | 판단(원칙 1)을 노드에 두지 않고 스냅샷 읽기 API에 둔다. 순수 함수 | 노드가 `classes[...].properties`를 직접 훑음 |
| H7 | **lint `_siblings`를 '쌍 단위'로 바꾼다.** 같은 부모의 두 리프가 (a) `own_distinguishing`이 같고 (b) 양쪽이 모두 고정한 속성 중 값이 다른 것이 **없으면** 구분되지 않은 것이다(W4, 새 리프는 L5). 고정 값이 하나도 없으면 지금 규칙과 **결과가 같다** | 의미 보존: `fixed`가 없는 온톨로지는 W4/L5가 한 글자도 달라지지 않는다. '한쪽만 고정'은 구분으로 보지 않는다 → 고정 값 없는 새 리프가 고정 값 있는 형제와 구분 속성도 같으면 L5로 막힌다(아래 구멍을 막는다) | 고정 값 서명이 같을 때만 같은 묶음: 한쪽만 고정한 쌍이 통과해 '아무 구분 없는 새 리프'가 들어온다 |
| H8 | **dedupe 후보 클래스를 '고정 값이 같은 클래스'로 좁힌다.** `dedupe_class_codes(c) = [x for x in descendants(family_root(c)) if fixed_values(x) == fixed_values(c)]`. `DedupeScope`에 `class_codes`를 더하고 dedupe·register가 `descendants(root)` 대신 쓴다(4.4절). 고정 값이 없는 온톨로지에서는 지금과 같다 | 4.4절 사실: 클래스가 달라도 후보에서 분리되지 않는다(점수는 `class_capped`로 suspected까지만, 11절 1행). 머리 모양이 다르면 다른 부품이라는 사용자 사실을 점수 가중치가 아니라 **후보 범위**로 지킨다. 클래스는 `:Part`에 늘 있어서 **백필 없이** 옛 품번에도 맞는다. 핵심 속성·점수·`DupCandidate`·검토 화면이 그대로다 | `headType`을 핵심 속성에(H9) |
| H9 | **`headType`은 핵심 속성에 넣지 않는다.** | 가중치로는 '다른 머리는 의심조차 아니다'를 만들 수 없다(가중치 1이면 불일치 점수 0.8 ≥ 0.70이라 **suspected로 뜬다**. 임계 아래로 내리려면 가중치 2 이상이고 settings 임계값에 묶인다). 옛 `:Part`에 값이 없으면 비교에서 빠져 오탐이 새고, `DupCandidate.matched`·`part_values`·`ReviewPayload` 고정 예시(v2~v4)·검토 화면 핵심 속성 칸이 모두 바뀐다. `part_label`은 이미 클래스 라벨로 머리 모양을 말한다 | 가중치 1~2로 편입(표 4.4) |
| H10 | **고정 값 속성은 extract가 LLM에 묻지 않는다.** extract는 `property_specs`의 요청 목록에서 `fixed_values(class)`의 속성을 뺀다. State의 `property_specs`는 그대로다 | 머리 모양은 '추출'이 아니라 '분류'(map_class)의 일이다. 묻지 않으면 LLM이 제품명 '육각볼트'를 근거로 `headType`을 인용했다가 표기가 안 풀려 `unresolved_concept`(error)가 되는 일이 없고, LLM 호출·`extract` 프롬프트·gold의 `extract` 기대가 그대로다 | 묻고 비교: 문서와 클래스의 불일치를 한 번 더 잡지만 표기 정비(`head_type` terms)가 선행돼야 하고 위 오류 위험이 있다. 클래스 오분류는 map_class의 '고정 값' 열과 low_confidence가 다룬다 |
| H11 | **normalize가 고정 값을 채운다**(코드, LLM 없음). 조건: 그 속성이 `fixed_values`에 있고 `normalized`에 없거나(extract가 안 물었다) 값·원문이 모두 없고 사람이 비우지 않았을 때. `PropValue`: **`value`=고정 개념 코드, `presence="stated"`, `raw_value`=코드, `evidence.raw_text`=None(not_found도 이미 None이라 화면이 다룬다), `methods=["code"]`, `confidence=1.0`, `note="클래스 {라벨}의 고정 값"`**(세부는 U4가 정하고 보고한다). 사람이 같은 속성에 준 값(overrides)이 있으면 채우지 않고 그 값을 검증한다 | 원칙 4: 값에는 Evidence와 methods가 있고, 이 값은 '추측'이 아니라 온톨로지가 정의한 값이라 출처를 `note`로 밝힌다. `Method`는 `llm·code·human`뿐이라 새 값을 만들지 않고 `code`를 쓴다(계약 변경 없음). 검토 화면은 `normalized`를 그대로 그리므로 화면 변경 없이 '머리 모양 = 육각(클래스 고정 값)'이 보인다 | register에서 `project()`가 채움: 검토자가 못 본다. 채우지 않음: `:Part`마다 값이 들쭉날쭉해 검색·내보내기(ERP·PLM)에 쓸 수 없다(Q5) |
| H12 | **고정 값 위반은 기존 `not_in_allowed`다.** validate의 개념 분기에서 `eff.fixed`가 있고 값이 다르면 `not_in_allowed`(등급은 스냅샷 `severity`, 기본 error), `data={"allowed": [fixed], "fixed": fixed}`, 문장 '머리 모양 'Socket'은(는) 육각볼트의 고정 값 'Hex'와 다릅니다. 클래스를 확인해 주세요' | 새 Issue 코드는 승인 사항이다. 위반은 사람이 값을 직접 고쳤거나(overrides) 클래스를 바꾼(set_class) 경우뿐이고, error라 승인이 막혀 클래스 판단으로 돌아간다. 이슈 표(`allowed`)를 읽는 화면이 그대로 쓴다 | `class_inconsistent`(warning): 승인이 막히지 않아 잘못 등록된다. 새 코드: 승인 필요 |
| H13 | **map_class 후보 표에 '고정 값' 열을 더하고 프롬프트에 한 규칙을 더한다**(`class_mapping` 0.4.0 → 0.5.0). 후처리·점수 공식은 바꾸지 않는다(`sibling_evidence` 확장은 하지 않는다, Q10) | 클래스 선택에서 LLM이 머리 모양을 근거로 쓰게 한다. 클래스 `terms`(렌치볼트·캡볼트 등)가 `rank_candidates`의 순위를 이미 정한다. 점수는 코드가 계산(원칙 3)이므로 LLM 출력에 새 필드를 만들지 않는다 | 고정 값을 `distinguishing`에 넣어 인용을 요구: 대부분의 사양서는 머리 모양을 표로 쓰지 않고 품명에만 쓴다 → 모든 육각볼트가 상한 0.6에 걸린다 |
| H14 | **Neo4j는 `declared`가 `:HAS_PROPERTY` 관계 속성 `fixed`로 가는 것 말고 바뀌지 않는다.** 런타임은 `:OntologyVersion.snapshot`(JSON)을 읽으므로 그래프의 `fixed`는 열람·질의용이다. `sync`의 동작(잠금·delete-stale·버전 기록)은 그대로 | 그래프 모델의 변경을 최소로 한다. 원칙 2(노드는 스냅샷만) 유지 | 새 관계 `FIXES_VALUE`(클래스 → 개념): 새 관계 유형·쿼리·delete-stale 한 줄이 생기고 얻는 것이 없다 |
| H15 | **`diff_compiled`에 고정 값 변경 행을 더한다.** 없음 → 값(좁힘)은 minor, **값 → 다른 값 또는 값 → 없음은 major**(특수 행 `field="fixed_change"`). `protection_violations`는 그런 클래스를 쓰는 `:Part`가 있으면 sync를 막는다 | 이미 등록된 품번의 뜻이 바뀌는 변경이다(블로킹 집합 변경과 같은 급, `diff.py:116`). 새 필드는 일반 필드 행으로도 나오므로 `expand_nested`·버전 열람(CR-007)이 그대로 보인다. 좁힘(마이그레이션)은 `revalidation_impacts`가 보고한다 | 모두 minor: 고정 값을 바꿔도 품번이 조용히 다른 뜻이 된다 |
| H16 | **제안은 제약 항목 하나로 표현한다.** `ConstraintProposal`에 `fixed_concept: str \| None`(LLM이 개념 코드 또는 null), `ProposedConstraint`에 `fixed: str \| None = None`(정규형, 기본 None이라 옛 제안 행을 그대로 읽는다), 검사 `apply_draft`가 `ConstraintSpec(required=…, fixed=…)`, apply가 `{"required": …, "fixed": …}`를 쓴다. `source_of`는 `declared`로 왕복하므로 코드 변경이 없다 | 새 클래스 + `headType` 고정 값 + (없으면) 새 개념 = 기존 요소 셋뿐이다. '추가만' 판정(`diff` added)에 그대로 들어가고, 기존 클래스·Bolt의 제약은 건드리지 않는다 | `ClassProposal.fixed_values` 필드: 본문이 둘로 갈라진다(H1 대안과 같다) |
| H17 | **`ontology_proposal` 프롬프트를 다음 판으로 올린다.** 규칙 3('기존 속성 먼저')과 '같은 부모의 리프는 서로 다른 구분 속성' 문장을 고쳐 '머리·형상 차이는 새 속성이 아니라 `headType`(또는 기존 형상 속성)의 값을 `fixed_concept`로 고르고, 없는 값이면 같은 체계(`head_type`)에 새 개념을 더한다'로 바꾼다. 기존 클래스 표에 '고정 값' 열을 더한다 | 본문을 바꾸면 version을 올린다(versions.lock 테스트) | 프롬프트만 고쳐 클래스마다 형태 속성을 두게 함: 속성이 클래스 수만큼 늘고 dedupe가 못 쓴다 |
| H18 | **`check.py`는 새 코드를 만들지 않는다.** 존재하지 않거나 선택 불가이거나 체계가 다른 `fixed` 개념, 조상과 모순되는 값은 가상 적용 compile 오류(`compile`)로, 구분 안 됨은 `lint:L5`로 나온다. 초안 후처리가 `fixed_concept`의 코드 형식을 검사하고(`codes_ok`), 그 개념이 제안에서 빠진 요소(근거 없음)면 제약도 뺀다(`_drop_unsupported`에 의존 한 줄) | 규칙은 compile·lint 한 곳에만 있고 check가 같은 규칙을 다시 구현하지 않는다(`check.py` 머리말) | check에 고정 값 전용 검사: 규칙이 둘이 된다 |
| H19 | **기존 `:Part` 백필은 새 명령 `registry migrate fixed-values [--apply]`.** 현재 스냅샷으로 각 `:Part`의 클래스 `fixed_values`를 채우고 `:HAS_VALUE`를 잇는다. `--apply` 없이 계획만, 멱등, 출처(`record_origin`)·`created_by_review`·`rev`를 건드리지 않는다. 기존 `part_migration.py` 방식을 따른다 | 정합 규칙(원칙 8): 결정적 값, MERGE, 재실행 안전. seed load는 seed 출처가 아닌 품목을 덮어쓰지 않으므로 쓸 수 없다. 백필 전에도 dedupe는 클래스로 분리하므로(H8) 백필은 검색·내보내기 품질용이고 정합 선행 조건이 아니다 | seed 재적재, 읽을 때만 유도(저장 안 함, Q6) |
| H20 | **온톨로지 변경은 minor 0.20.0**(4.9절, 0.19.0에서 올린다). `Bolt.headType`(속성 추가), 개념 추가, 새 리프 `ButtonHeadBolt`·`CountersunkHeadBolt`, `HexBolt`·`HexFlangeBolt`·`SocketHeadBolt`·`WingBolt`의 `declared` 변경은 모두 minor다. 없음 → 값 변경(H15)도 minor | `diff_compiled` 규칙 그대로 | major: 삭제·자료형 변경이 없다 |
| H21 | **별도의 형상 개념 그래프(머리 모양 계층·관계)는 만들지 않는다.** 체계의 `broader`(이미 있음)로 '플랜지류' 같은 묶음을 나중에 표현할 수 있다 | 지금 필요한 것은 '값으로 구분'뿐이다. 새 라벨·관계는 그래프 모델 변경(승인)이고 dedupe·검색·제안 모두 새 질의가 필요하다 | `:HeadType` 노드 + `HAS_HEAD` 관계 |
| H22 | **구현은 승인 뒤 단위별로(U2~U8은 병렬), 온톨로지 내용(U9)은 코드 단위(U1~U8)가 모두 병합된 뒤 한다.** 11/12 사용자가 U9를 직접 승인했으므로 코딩 에이전트가 `PDM` 브랜치에 적용하고, 병합·`ontology sync`는 사람·관리자가 한다. 그 전에는 `tests/fixtures`의 별도 온톨로지(`ontology_head`)로 모든 규칙을 검증한다 | CLAUDE.md는 코딩 에이전트가 `ontology/`를 바꾸지 않는 것이 일반 원칙이라 이 문서가 U9를 사용자 승인의 예외로 밝힌다. gold·eval 기대값 변경은 키 추가만 있음을 diff로 보이고 적용한다 | 코드와 온톨로지를 한 PR에 |

---

## 4. 단위별 설계

### 4.1 온톨로지 YAML 표현(H1~H4)

`constraints.yaml`의 항목에 선택 필드 하나가 는다. 기존 문서 주석('하위 클래스는 상위 제약을 물려받는다. 같은 속성을 다시 적으면 적은 필드만 덮어쓴다')이 그대로 적용된다.

```yaml
constraints:
  Bolt:
    headType:         {required: false}          # 새: 모든 볼트의 머리 모양
  HexBolt:
    headType:         {fixed: Hex}               # 새: 이 클래스는 머리 모양이 Hex다
  HexFlangeBolt:
    headType:         {fixed: HexFlange}
```

`spec.py`: `ConstraintSpec.fixed: str | None = None`(필드 하나, `extra="forbid"`라 지금은 `fixed`를 적으면 읽기 오류다 → 승인 후에만 쓴다).

컴파일 검사(`compile.py`):

| 단계 | 검사 | 오류 문장(예) |
|---|---|---|
| 1단계 `_check_constraints` | `fixed`는 자료형이 concept인 속성에만 | `constraints.HexBolt.headType: fixed는 concept 속성만 된다(string)` |
| 1단계 | `fixed`는 그 속성 체계의 **선택 가능한** 개념 코드 | `…: fixed 'Hex'은(는) 체계 head_type의 선택 가능한 개념이 아니다` |
| 2단계 `_check_flattened` | 조상 경로에서 고정한 값과 다른 값으로 덮어쓰지 않는다(H3) | `classes.X.headType: 조상 Y가 고정한 Hex와 다른 Socket으로 덮어쓸 수 없다` |

`_effective`(`compile.py:336-346`)는 필드 목록에 `fixed`를 더하고 기본값 None을 둔다. 그 밖의 컴파일 로직(`_flatten`)은 바뀌지 않는다.

### 4.2 스냅샷·읽기 API(H5·H6)

```python
class EffectiveProperty(_Frozen):
    required: bool; min: float | None; max: float | None
    severity: dict[str, Level]
    fixed: str | None = None              # 새. None이면 content()에서 뺀다

# CompiledOntology
def fixed_values(self, class_code: str) -> dict[str, str]:
    """유효 고정 값 {속성 키: 개념 코드}(키순). 없는 클래스면 빈 dict."""
def dedupe_class_codes(self, class_code: str) -> list[str]:
    """dedupe 후보 클래스. family_root 아래 클래스 중 유효 고정 값이 같은 것(자신 먼저, 나머지 코드순). family_root가 없으면 [class_code]."""
```

`content()`는 모든 클래스의 `properties[*]`에서 `fixed`가 None인 키를 뺀다. 그러면 고정 값이 하나도 없는 원본의 `content()`는 변경 전과 **바이트 단위로 같고** 해시도 같다. `CompiledClass.declared`는 `exclude_none`으로 만들어져 이미 같다. `class_info`·`leaf_classes` 등 기존 읽기 API의 반환 키는 바꾸지 않는다(`OntologySource` Protocol이 딕셔너리 모양을 문서로 약속한다). 고정 값은 `fixed_values`로만 읽는다.

### 4.3 lint 확장(H7)

`_siblings`(`lint.py:142-153`)를 '같은 부모·같은 `own_distinguishing`'으로 묶는 것까지는 그대로 두고, 묶음 안에서 **서로 구분되지 않는 쌍**만 남긴다.

```python
def _fixed_apart(a: dict[str, str], b: dict[str, str]) -> bool:
    """양쪽이 모두 고정한 속성 중 값이 다른 것이 있다."""
    return any(a[p] != b[p] for p in a.keys() & b.keys())

# 묶음(parent, own_distinguishing) 안에서
for code in members:
    twins = [o for o in members if o != code and not _fixed_apart(fixed[code], fixed[o])]
    if twins: yield LintFinding("L5" if code in new_classes else "W4", f"Class:{code}", reason(twins))
```

의미 보존: `fixed`가 어느 리프에도 없으면 `_fixed_apart`가 늘 False라 `twins == members − {code}`이고 결과(대상·코드·문장 모양)가 지금과 같다. 문장은 고정 값이 있을 때만 '(고정 값 {속성}={값}도 구분되지 않는다)'를 덧붙인다. 새 lint 코드는 없다(`ERROR_CODES`·`WARNING_CODES`·계약의 `lint:` 코드 목록이 그대로다).

| 시나리오 | 지금 | 이 CR 뒤 |
|---|---|---|
| `HexBolt`(Hex) + `SocketBolt`(Socket), 구분 속성 둘 다 없음 | W4(기존) / L5(새) | 통과(구분됨) |
| `HexBolt`(Hex) + 새 `FooBolt`(Hex) | L5 | **L5**(값이 같다) |
| `HexBolt`(Hex) + 새 `FooBolt`(고정 없음), 구분 속성 같음 | L5 | **L5**(한쪽만 고정이면 구분이 아니다) |
| `HexBolt`(고정 없음, 마이그레이션 전) + 새 `SocketBolt`(Socket) | L5 | **L5** → 마이그레이션(U9)이 제안보다 먼저여야 한다(7절) |
| `HexBolt`(Hex) + `HexFlangeBolt`(HexFlange, 구분 속성 flangeDiameter) | 통과(구분 속성이 다름) | 통과(묶음이 다름) |

### 4.4 dedupe 영향: 사실과 결론(H8·H9)

**읽은 사실**(`similarity.py`, `nodes/dedupe.py`, `nodes/register.py`, `stores/product_queries.py`)

- 후보 조회: `blocking_key`(`Bolt|threadSize=M8`) 인덱스와 `pc.code IN $class_codes`. `class_codes`는 `descendants(family_root)` = 계열의 **모든** 클래스다. 그러므로 클래스가 달라도 분리되지 않는다
- 점수: 핵심 속성(`threadSize·length·material·surfaceTreatment`) 가중 일치율. 클래스는 입력이 아니다
- register는 :DedupeLock(`blocking_key` 또는 `family:<root>`) 안에서 같은 `class_codes`로 다시 판정한다. 잠금 키는 계열·블로킹 값 단위라 머리 모양이 달라도 같은 잠금을 쓴다 → 직렬화만 늘고 정합은 깨지지 않는다
- `ops_repo`의 `new_part_event` 범위 판정은 `family_root`+`blocking_key`만 본다(`ops_repo.py:1683-1687`). 범위가 더 넓어 머리가 다른 신규 품번에도 재판정 알림이 더 뜰 수 있다. 재판정이 쓰는 후보 목록이 register와 같은 `class_codes`인지는 읽기만 했으므로 U3가 `ops_repo.py`·`memory_product_repo.py`의 사용처를 다시 확인해 보고한다

**결론: 클래스가 달라도 후보에서 분리되지 않는다(점수만 `class_capped`로 suspected까지로 눌린다). 별도 조치가 필요하다.** 선택지 비교(핵심 속성 4개가 같고 머리 모양만 다른 육각볼트 신규 문서를 기존 소켓볼트와 대조):

| 시나리오 | 지금(소켓 클래스가 있다고 가정) | A. `headType`을 핵심 속성에(가중치 1) | A'. 가중치 2 | **B. 후보 범위 분할(채택, H8)** |
|---|---|---|---|---|
| 같은 치수, 머리 다름(Hex 문서 ↔ Socket 품번) | 점수 1.0이지만 `class_capped`라 **suspected**(검토자가 매번 봄, 노이즈. 11/12 U10 정정: 초안은 'confirmed, 신규 등록이 막힌다'로 적었다) | 4/5 = 0.80 → **suspected로 뜬다**(검토자가 매번 봄, 노이즈) | 4/6 = 0.67 → 버려짐(단 임계값 0.70에 묶임) | 후보에서 제외 |
| 같은 치수, 같은 머리 | confirmed(정답) | 5/5 confirmed | confirmed | confirmed(변화 없음) |
| 같은 머리, 치수 하나만 다름(길이) | 3/4 = 0.75 suspected | 4/5 = 0.80 suspected | 5/6 = 0.83 suspected | 0.75 suspected(변화 없음) |
| 옛 `:Part`에 `headType` 없음(백필 전) | — | 그 속성이 비교에서 빠져 **오탐이 샌다** | 같음 | 영향 없음(클래스는 늘 있다) |
| 소켓 문서를 낮은 신뢰로 육각볼트로 잘못 분류 | 기존 소켓 품번과 suspected(`class_capped`) | 문서의 `headType`이 null이라 비교 제외 → confirmed 가능 | 같음 | **미탐**(후보 범위 밖). 보완: 문서가 머리 모양을 말하면 map_class '고정 값' 열이 막고, 검토자가 `set_class`로 고친 뒤 dedupe가 다시 돈다(`low_confidence` 경고는 그대로) |
| 협력사 품번이 이미 연결된 품번 | 점수 1.0 confirmed(`via=supplier_part_no`) | 같음 | 같음 | 같음(범위 분할은 key_props 경로만이다) |
| 검토자가 다른 머리의 품번에 `link-to` | 허용 | 허용 | 허용 | 허용(검토자의 명시 선택. `reserve_part_no`의 계열 검사는 그대로, 8절 위험) |

**현재 구성에서 달라지는 것(11/12 개정)**: 후보 범위는 고정 값이 같은 클래스끼리라서 `HexBolt`·`HexFlangeBolt`·`SocketHeadBolt`·`ButtonHeadBolt`·`CountersunkHeadBolt`·`WingBolt`는 서로 후보가 아니다(`Hex`·`HexFlange`·`Socket`·`Button`·`Countersunk`·`Wing`). 지금까지는 계열 전체가 후보라 `WingBolt`와 `HexBolt`의 핵심 속성이 같으면 suspected로 떴다(`class_capped`). 그 둘은 `substitutes` 규칙이 말하는 '다른 부품이지만 대체 가능'이다. `HandTightBolt`처럼 고정 값이 없는 클래스는 '고정 없음' 집합끼리만 후보다.

B를 고른 이유: (1) '다른 머리 = 다른 부품'을 가중치 합산이 아니라 구조로 지킨다 (2) 점수·settings·`DupCandidate`·`ReviewPayload` 예시·검토 화면이 그대로다(A는 이 모두를 바꾼다) (3) 백필이 선행 조건이 아니다 (4) 코드는 `fixed_values` 동등 비교 하나이고 클래스·속성 이름 분기가 없다. 미탐 시나리오는 B의 대가이며 사용자 사실(머리가 다르면 다른 볼트)이 그 방향이다. **U3 구현 결과(11/12)**: B의 실제 효과는 '확정 중복 오탐을 없앰'이 아니라 '같은 규격·다른 머리 후보가 suspected로 검토 화면에 뜨던 노이즈를 점수 계산 전에 없앰'이다. 같은 머리의 확정·길이만 다른 suspected는 그대로다(`tests/unit/test_dedupe_head_scope.py`가 이전 범위와 나란히 비교한다).

`similarity.py` 변경: `DedupeScope(family_root, blocking_key, class_codes)`, `dedupe_scope()`가 `snapshot.dedupe_class_codes(class_code)`를 담는다. `dedupe.py:74`는 `scope.class_codes`를, `register.py:47`은 같은 함수로 `class_codes`를 쓴다(D22: 세 곳이 한 함수). `service.py:190`의 범위 기록(운영 DB `dedupe_family`·`dedupe_blocking_key`)은 두 값만 저장하므로 열·표 변경이 없다.

### 4.5 분류·추출·정규화·검증 영향(H10~H13)

| 노드 | 변경 | LLM·프롬프트 |
|---|---|---|
| map_class | `candidates_table`이 열 하나('고정 값': `headType=Hex(육각 머리)` 꼴, 없으면 `-`)를 더한다. `fixed_values(code)`로 읽으므로 `leaf_classes()` 딕셔너리는 그대로다. `postprocess`·`score`는 그대로 | `class_mapping` 0.4.0 → 0.5.0: 후보 표 형식 줄에 열 추가, 규칙 한 줄('원문이 말하는 머리 모양이 후보의 고정 값과 다르면 그 후보를 고르지 않는다'). 출력 스키마는 그대로 |
| extract | 요청 목록(`targets or keys`)에서 `fixed_values(class)`의 키를 뺀다. `property_specs`·State는 그대로 | `extract` 프롬프트 그대로 |
| normalize | 병합·정규화 뒤에 고정 값 채움(H11). 채운 속성은 `normalized`에 들어가므로 `NODE_WRITES`는 그대로 | 없음(원칙 3) |
| validate | 개념 분기에서 `eff.fixed`와 다르면 `not_in_allowed`(H12) | 없음 |
| dedupe·register | 4.4절 | 없음 |
| review·decision | 그대로. 사람이 `edit`로 `headType`을 다른 값으로 주면 validate가 error로 막는다 | 없음 |

채움 조건(코드로 고정, 노드 안에 클래스·속성 이름이 없다):

```python
for key, fixed in snapshot.fixed_values(class_code).items():
    pv = merged.get(key)                      # extract가 안 물었으므로 보통 None
    human = pv is not None and "human" in pv["evidence"]["methods"]
    if pv is None or (not human and pv["value"] is None and pv["raw_value"] is None):
        done[key] = fixed_prop(key, fixed, class_label)   # methods ["code"], note "클래스 {라벨}의 고정 값"
```

사람이 값을 비웠으면(`not_found` + human) 채우지 않는다(`lookup_value`의 `blank_by_human`과 같은 규칙). 사람이 클래스를 바꾸면(`set_class`) 파이프라인이 다시 돌아 새 클래스의 고정 값이 채워진다.

### 4.6 Neo4j·sync·스냅샷(H14·H15)

| 대상 | 변화 |
|---|---|
| `:OntologyVersion.snapshot` | `EffectiveProperty.fixed`가 있는 클래스만 JSON이 길어진다. 옛 버전은 그대로 읽히고 해시가 일치한다(H5) |
| `:Class -[:HAS_PROPERTY {required, fixed}]-> :Property` | `graph_rows`가 `declared`를 옮기므로 코드 변경 없이 `fixed` 관계 속성이 생긴다. 새 라벨·유형·제약·인덱스 없음 |
| `:Part` | `headType` 속성과 `:HAS_VALUE {prop:'headType'}` → `:Concept`. 개념형 속성의 기존 방식(`RELINK_CONCEPT_VALUES`)이고 `sync`가 `head_type` 개념을 먼저 만든다 |
| `registry ontology diff`/`sync` | 보고에 '고정 값 변경'이 나온다. 0.19.0 → 0.20.0은 minor(필요 minor, 실제 minor). `revalidation_impacts`가 기존 품목을 새 스냅샷으로 다시 검사하지만 `headType`이 필수가 아니고 값이 없어 새 error가 없다 |
| `protection_violations` | H15: 고정 값의 변경·삭제가 그 클래스의 `:Part`가 있을 때 sync를 막는 줄 하나. 새 `PartUsage`는 필요 없다(`usage.classes`로 충분) |

### 4.7 제안(CR-003) 흐름(H16~H18)

LLM 출력(`llm/schemas.py`):

```python
class ConstraintProposal(BaseModel):
    class_code: str
    prop: str
    is_required: bool
    fixed_concept: str | None     # 새. 이 클래스가 그 속성을 고정할 기존·제안 개념 코드. 없으면 null
```

OpenAI strict 모드는 필드를 모두 필수로 보므로 기본값을 두지 않는다. 출력 스키마가 바뀌므로 프롬프트 판이 오른다(H17). 정규형 `ProposedConstraint.fixed: str | None = None`(기본값이라 DB에 저장된 옛 제안 본문을 그대로 읽는다. `ProposalDraft`는 `extra="forbid"`지만 없는 필드는 기본값이다). 내용 지문(`digest.py`)은 저장된 본문 dict를 그대로 쓰므로 옛 제안의 지문은 변하지 않는다.

에이전트의 새 흐름(예: 아직 없는 머리 모양의 볼트 사양서. 소켓 머리는 이미 `SocketHeadBolt`가 있어 예로 쓰지 않는다. 11/09 초안의 `HexSocketBolt`를 이름만 바꾼 것이 아니다):

1. 새 클래스(예: 캐리지볼트 `CarriageBolt`, `parent: Bolt`)를 제안한다. **새 속성은 만들지 않는다**
2. 제약 항목 `(CarriageBolt, headType, fixed_concept="Carriage")` 하나를 낸다(`is_required`는 표시용)
3. `head_type` 체계에 `Socket`이 이미 있으면 개념 제안은 없다. 없는 모양(예: `Torx`)이면 `ConceptProposal(scheme="head_type", code="Torx", pref_label=…, broader=null, quote=…)`을 더한다. 인용은 지금처럼 필수다
4. 구분 속성(`distinguishing`)은 머리 모양이 다를 때는 비워 둔다. 같은 머리에서 다른 치수 속성으로만 갈리는 때(플랜지 지름)에만 적는다

코드 쪽(`proposals/`):

| 파일 | 변경 |
|---|---|
| `draft.py` | `_constraints`가 `fixed_concept`를 정규화(`clean_opt`)하고 `codes_ok`로 코드 형식을 본다. `forced_required`는 그대로(고정 속성은 required를 강제하지 않는다). `_drop_unsupported`에 '제약이 기대는 개념(`fixed`)이 근거 없음으로 빠지면 제약도 뺀다' 한 줄. `ProposedConstraint.fixed` |
| `check.py` | `apply_draft`가 `ConstraintSpec(required=c.required, fixed=c.fixed)`. 나머지는 그대로(H18). 새 클래스의 `headType` 제약은 기존 `Bolt` 제약을 바꾸지 않는 '추가'라 `_additive`를 통과한다. `source_of`는 `declared`로 왕복(변경 없음, 해시 왕복 테스트로 고정) |
| `apply.py` | `constraint_entries`가 `fixed`가 있으면 `{"required": …, "fixed": …}`를 쓴다. 결정적 이동(원칙 2) 그대로. 기존 클래스 제약은 덧붙이지 않는다는 오류도 그대로 |
| `llm/render.py` | `class_tree_table`에 '고정 값' 열(`headType=Hex`), 형식 줄 갱신. `concepts_table`은 그대로(체계 `head_type`의 값이 보인다) |
| `graph.py` | 새 클래스의 유효 속성을 만드는 곳(114-121행, 626행 근처)에 `fixed`를 싣는다. 노드·간선 종류는 늘리지 않는다 |

원칙 16: `fixed_concept`는 LLM 출력이므로 코드 형식(ASCII 1~64자) 검사와 `escape_text`를 거친다. 표 칸에 들어가는 '고정 값'은 개념 코드(ASCII)뿐이라 `|`·마크업이 들어갈 수 없다. 제안 문장(개념의 `pref_label`)이 적용 전에는 제안 행·화면·LangSmith 밖에 쓰이지 않는다는 선은 그대로다.

**프롬프트 임시 처방은 두지 않는다**(사용자 결정 11/09). 프롬프트만 고쳐 '클래스마다 형태 속성'을 두게 하면 속성이 클래스 수만큼 늘고 필수(`forced_required`)로 강제되며 `deg` 단위가 없다. 그래서 이 CR이 오기 전에는 렌치볼트 같은 같은 속성·다른 머리 볼트의 제안이 검사에서 탈락할 수 있다(실패 이유는 화면에 보인다).

### 4.8 계약·화면(읽기 전용 표시)

| 계약 모델 | 변경 | 화면 |
|---|---|---|
| `ProposedConstraintView` | `fixed: str \| None` | 제안 상세의 제약 줄에 '고정 값' 한 칸(서버 값을 그리기만) |
| `SchemaEffectivePropertyView` | `fixed: str \| None` | 스키마 열람의 유효 속성 표에 '고정 값' 칸 |
| `GraphEffectiveProperty` | `fixed: str \| None` | 제안 그래프의 클래스 상세 |

`CONTRACT_VERSION`을 "7"로 올리는 것이 지금까지의 관례다(CR-007·CR-010. 6은 `fit_check` 읽기 전용 모델이 이미 올렸고 이 CR은 그 위에 7을 얹는다. 번호는 구현 뒤 확정한다). 모양이 바뀌는 건 읽기 전용 응답 셋의 선택 필드뿐이고 `ReviewPayload`는 그대로다(Q8). 판단은 서버가 하고 화면은 그리기만 한다(CLAUDE.md '화면에서 판단하지 않는다').

### 4.9 기존 온톨로지·데이터 마이그레이션과 내용 초안(H19·H20, U9)

**`ontology/` 변경 초안(0.19.0 → 0.20.0)**. 사용자가 U9를 직접 승인했으므로(11/12) 코드 단위(U1~U8)가 병합된 뒤 코딩 에이전트가 `PDM` 브랜치에 적용한다. 이 문서의 코드 블록은 적용된 것이 아니고, 현재 `ontology/`(0.19.0)를 읽어 다시 쓴 초안이다. **11/12 개정에서 `fixed` 없이 복사본에 먼저 컴파일해 확인했다**: 아래 내용(`fixed` 제약만 뺀 상태)은 컴파일되고 새 개념·표기·클래스가 모두 읽혔다. 경고는 W4 3건(소켓·버튼·접시 세 리프의 구분 속성 `[socketSize]`가 같다)뿐이며, 이 경고가 U1(`fixed`)·U2(lint 쌍 단위)가 푸는 바로 그 사례다. 그래서 U9는 U1·U2 뒤여야 한다. 현재 클래스 구성은 `Bolt` 아래 `HexBolt`·`HexFlangeBolt`(구분 속성 `flangeDiameter`)·`SocketHeadBolt`(`socketSize`)·`HandTightBolt` > `WingBolt`이다.

```yaml
### classes.yaml  (Bolt 아래 새 리프 둘. SocketHeadBolt 뒤)
  ButtonHeadBolt:
    parent: Bolt
    label: {ko: 버튼헤드볼트, en: Button head cap screw}
    definition: 낮은 돔형 머리에 육각 구멍이 있어 육각 렌치로 조이는 볼트
    distinguishing_properties: [socketSize]
  CountersunkHeadBolt:
    parent: Bolt
    label: {ko: 접시머리볼트, en: Countersunk head cap screw}
    definition: 윗면이 평평한 90도 원뿔 머리에 육각 구멍이 있어 체결면에 묻히는 볼트
    distinguishing_properties: [socketSize]

### properties.yaml  (threadDirection 앞)
  headType:         {label: {ko: 머리 모양, en: Head type}, datatype: concept, scheme: head_type}

### constraints.yaml  (기존 항목에 줄을 더하고, 새 리프 둘은 SocketHeadBolt와 같은 필수 제약을 쓴다)
  Bolt:
    headType:         {required: false}          # 새: 모든 볼트의 머리 모양
  HexBolt:
    headType:         {fixed: Hex}
  HexFlangeBolt:
    headType:         {fixed: HexFlange}
  SocketHeadBolt:
    headType:         {fixed: Socket}
  ButtonHeadBolt:
    headType:         {fixed: Button}
    strengthGrade:    {required: true}
    socketSize:       {required: true, min: 1.5}
  CountersunkHeadBolt:
    headType:         {fixed: Countersunk}
    strengthGrade:    {required: true}
    socketSize:       {required: true, min: 1.5}
  WingBolt:
    headType:         {fixed: Wing}              # Q15(기본값: 건다)
```

```csv
# vocab/concepts.csv (scheme,code,pref_label,broader,selectable,is_none)
head_type,Hex,육각 머리,,true,false
head_type,HexFlange,육각 플랜지 머리,,true,false
head_type,Socket,소켓 머리(원통머리 육각 구멍),,true,false
head_type,Button,버튼 머리,,true,false
head_type,Countersunk,접시 머리,,true,false
head_type,Carriage,캐리지(둥근 머리 네모 목),,true,false
head_type,Eye,아이 머리,,true,false
head_type,U,U자형,,true,false
head_type,Anchor,앵커형,,true,false
head_type,Wing,나비 머리(손조임),,true,false

# vocab/terms.csv (target_type,target_code,text,lang) 추가
class,ButtonHeadBolt,버튼헤드볼트,ko
class,ButtonHeadBolt,버튼 렌치볼트,ko
class,ButtonHeadBolt,Button head cap screw,en
class,ButtonHeadBolt,BUTTON HEAD SCREW,en
class,CountersunkHeadBolt,접시머리볼트,ko
class,CountersunkHeadBolt,접시 렌치볼트,ko
class,CountersunkHeadBolt,Countersunk head cap screw,en
property,headType,머리 형상,ko
property,headType,Head style,en
concept,Hex,6각 머리,ko
concept,Socket,렌치 머리,ko
concept,Socket,Socket head,en
```

`ontology.yaml`의 `version`은 `0.20.0`. 기타(`Other`) 개념은 두지 않는다: 모르는 모양은 값을 비우고(원칙 4) 제안 흐름이 새 개념을 더한다. 값 이름과 `HexFlange`·`Socket`·`Wing`의 뜻은 Q2·Q15. `Eye`·`U`·`Anchor`는 머리가 아니라 형상이다(8절 위험 1행).

**표기 선택(L4 방지)**: 순수 `렌치볼트`는 쓰지 않는다. 시험이 만드는 가상 클래스 `SocketBolt`의 표기와 겹쳐 L4 오류가 나기 때문이다(`socket-head-bolt-class.md`가 같은 이유로 뺐다). 새 리프의 '버튼 렌치볼트'·'접시 렌치볼트'는 완전 일치가 아니라 겹치지 않는다. 맨 '육각'을 `Hex`에 걸지 않는다(8절 표기 충돌).

**U9가 정하기 전에 확인할 것(11/12, 불확실)**: `FLAT HEAD CAP SCREW`(그리고 개념 `Flat head`)를 `CountersunkHeadBolt`의 표기로 걸지 않았다. `socket-head-bolt-class.md`는 컨트롤러 CAD의 `FLAT HEAD CAP SCREW M3*6`을 소켓 머리의 근거로 들었는데 'flat head cap screw'는 보통 **접시머리(Countersunk)**를 뜻한다. 그 부품이 어느 쪽인지는 **실제 CAD 형상으로 확인해야 하고 지금은 단정하지 않는다**. PDM 쪽 확인(11/12)으로는 로컬 로봇 STEP(컨트롤러 `Controller HCP2 R00 3D(A Seires).stp`)에 그 문자열이 없고 47개 부품을 형상으로 분류해도 볼트가 없었다(그 부품은 다른 파일일 수 있다). U9는 이 표기를 (a) 접시머리 표기로 걸거나 (b) 소켓 표기로 두거나 (c) 확인 전까지 걸지 않는 것 중 정하고 근거를 보고한다. 기본값은 (c)다. 현재 `ontology/`의 `SocketHeadBolt` 표기에도 이 문자열은 없다.

**기존 클래스**: `HexBolt = Hex`, `HexFlangeBolt = HexFlange`, `SocketHeadBolt = Socket`, `WingBolt = Wing`(Q2·Q15). `HexFlangeBolt`의 구분 속성 `flangeDiameter`·`SocketHeadBolt`의 `socketSize`는 그대로 둔다(둘 다 구분되는 것은 해가 없고, 속성 존재 기반 `sibling_markers`·map_class 상한 규칙이 그대로 동작한다). `HandTightBolt`는 비리프라 값을 고정하지 않는다.

**기존 `:Part`**: 클래스에서 유도할 수 있다(`fixed_values`). 순서와 이유:

| 순서 | 일 | 누가 | 왜 이 순서 |
|---|---|---|---|
| 1 | U1~U8 병합(코드). `ontology/`는 0.19.0 그대로 | 코딩 에이전트 | 코드가 `fixed`를 읽을 수 있어야 0.20.0 원본이 컴파일된다 |
| 2 | 0.20.0 원본 적용(`ontology/`와 같은 내용의 `tests/fixtures/ontology` 복사본, 버전·클래스·리프 목록 기대값, gold의 `headType` 키 한 줄씩) | 코딩 에이전트(`PDM` 브랜치. 사용자 11/12 직접 승인) | 복사본 해시 시험이 같은 커밋을 요구한다. 기대값 변경은 키·집합 확대뿐임을 diff로 보인다 |
| 3 | 병합 → eval → `registry ontology diff`(minor, 영향 0건 확인) → `sync` | 사람·관리자 | `head_type` 개념이 Neo4j에 있어야 :HAS_VALUE를 이을 수 있다. 병합·sync는 사람 몫 |
| 4 | `registry migrate fixed-values`(계획) → `--apply` → `registry reconcile` | 관리자(백업 뒤) | dedupe는 백필과 무관하게 클래스로 분리하므로 순서 위험이 없다. 검색·내보내기용 |
| 5 | 새 볼트 종류 제안(U6 이후)이 처음으로 L5 없이 통과 | 관리자 | 기존 형제가 고정을 가진 뒤여야 한다(4.3절 표 4행) |

진행 중인 검토 건은 고정 버전(0.19.0 이하)에 묶여 있고 register가 `ontology_changed`로 재고정(repin)을 안내하는 기존 흐름을 따른다. 재고정 뒤 normalize가 다시 돌아 `headType`이 채워진다.

### 4.10 후속 후보: 구동부 `driveType`(값 초안만, 이 CR의 범위 밖)

PDM 요청서 3절. CAD에서는 머리 윗면의 오목한 모양으로 구동부를 읽을 수 있고, 같은 `headType`이라도 구동부가 다르면 다른 부품이다(예: 팬헤드 십자 vs 팬헤드 별). 이 CR은 구동부를 **비목표**로 두므로 **별도 CR 후보**로 값 초안만 기록한다(승인·구현 없음, 우선순위 낮음).

- 속성 초안: `driveType`(개념, 체계 `drive_type`), `Bolt`에 `required: false`
- 값 초안: `HexSocket`(육각 구멍), `Torx`(별 구멍), `Phillips`(십자), `Slotted`(일자), `ExternalHex`(외육각, 구멍 없음)
- 지금 목록에는 팬헤드가 없어 클래스 추가는 하지 않고 값만 먼저 합의한다. 그 CR이 열리면 이 CR의 `fixed`를 그대로 재사용할 수 있다(`driveType: {fixed: HexSocket}`를 소켓·버튼·접시에. 코드 변경 없이 온톨로지 추가만이다)

---

## 5. 구현 단위·순서

```
U1 스키마·컴파일·스냅샷·diff ─┬─▶ U2 lint ─────────┐
                              ├─▶ U3 dedupe 범위 ───┤
                              ├─▶ U4 normalize·extract·validate ─┤
                              ├─▶ U5 map_class 렌더·프롬프트 ────┼─▶ U7 계약·화면 ─▶ U10 문서
                              ├─▶ U6 제안(스키마·초안·검사·apply·프롬프트·그래프) ┘
                              └─▶ U8 마이그레이션 명령
                                         (모두 병합) ─▶ U9 온톨로지 내용(사용자 승인, 코딩 에이전트가 PDM 브랜치에 적용)
```

| 단위 | 범위 | 소유 파일 | 선후·병렬 | 완료 기준 명령 |
|---|---|---|---|---|
| U1 | `ConstraintSpec.fixed`, compile 검사 셋, `EffectiveProperty.fixed`·`content()`, `fixed_values`·`dedupe_class_codes`, `diff` 고정 값 변경 행·`protection_violations` 한 줄, `source_of` 왕복 확인. **첫 커밋: 변경 전 스냅샷 JSON·해시를 `tests/fixtures/snapshots`에 고정**, `tests/fixtures/ontology_head` 추가 | `ontology/spec.py`, `compiled.py`, `compile.py`, `diff.py`, `tests/unit/test_compile.py`·`test_ontology_diff.py`, 새 `tests/fixtures/ontology_head/`, `tests/fixtures/snapshots/` | 선행(승인 뒤 첫 단위). 이후 U2~U6·U8이 병렬 가능 | `-m "not neo4j"`, `tests/gold` |
| U2 | lint `_siblings` 쌍 단위(H7), W4/L5 문장, 새 `lint` 표 테스트 | `ontology/lint.py`, `tests/unit/test_lint.py` | U1 뒤. U3~U8과 병렬(파일 겹침 없음) | `pytest tests/unit/test_lint.py tests/unit/test_compile.py` |
| U3 | `DedupeScope.class_codes`, dedupe·register 연결, 시나리오 테스트 | `similarity.py`, `nodes/dedupe.py`, `nodes/register.py`, `tests/unit/test_dedupe.py`, `tests/integration/test_register_neo4j.py`, `tests/integration/test_dedupe_neo4j.py` | U1 뒤 | 단위 + `-m neo4j test_dedupe_neo4j.py` |
| U4 | extract 요청 목록, normalize 채움, validate `not_in_allowed` | `nodes/extract.py`, `nodes/normalize.py`, `ontology/validation.py`, `tests/unit/test_extract.py`·`test_normalize_validate.py` | U1 뒤 | `-m "not neo4j"` |
| U5 | `candidates_table` 열, `class_mapping` 0.5.0, `versions.lock` | `llm/render.py`, `llm/prompts/class_mapping.md`, `versions.lock`, `tests/unit/test_map_class.py`·`test_prompt_versions.py` | U1 뒤. U6과 `render.py`·`versions.lock`이 겹친다(함수·키가 다름) → 병합 순서만 정한다 | 단위 + 프롬프트 잠금 테스트 |
| U6 | `ConstraintProposal.fixed_concept`, `ProposedConstraint.fixed`, 후처리·검사·apply·render·그래프, `ontology_proposal` 판 올림 | `llm/schemas.py`, `proposals/draft.py`·`check.py`·`apply.py`·`graph.py`, `llm/render.py`, `llm/prompts/ontology_proposal.md`, 테스트 | U1·U2 뒤(L5 판정이 필요). U7이 U6 모델을 쓴다 | 단위 + `tests/unit/test_proposal_*.py` |
| U7 | 계약 필드 셋, `CONTRACT_VERSION`, 예시, `contracts/`·`contract.gen.ts` 재생성, 화면 칸 셋 | `contracts.py`, `contract_examples.py`, `api/ontology_views.py`·`proposals/graph.py`의 뷰 변환, `web/src/pages/…`, 테스트 | U1·U6 뒤 | `registry contracts export && pnpm --dir web gen:types`, `pnpm --dir web typecheck lint test build` |
| U8 | `registry migrate fixed-values` + 계획·적용·멱등(`reconcile`은 확장하지 않았다, 11절 12행) | 새 `stores/fixed_value_migration.py`, `cli.py`, `ops_commands.py`, 테스트(Neo4j) | U1 뒤 | `-m neo4j` 새 테스트 |
| U9 | **온톨로지 내용(4.9절 초안), `tests/fixtures/ontology` 복사본, 버전·클래스 기대값, gold의 `headType` 키, 그 뒤 diff·sync·백필** | `ontology/`, `tests/fixtures/ontology/`, `tests/unit/test_compile.py`·`test_ontology_diff.py`·`test_compiled_api.py` 등 기대값, `data/gold/`, `data/seed/`·`data/demo_seed/`(필요 시) | U1·U2를 포함한 U1~U8 병합 뒤. **사용자가 직접 승인했으므로(11/12) 코딩 에이전트가 `PDM` 브랜치에 적용한다**(원칙 2의 예외로 밝힘). **병합·`ontology diff`·`sync`·백필은 사람·관리자**(7절) | 적용분: `-m "not neo4j"`, `tests/gold`. 나머지는 관리자 절차(7절) |
| U10 | PRD(#neo4j 제약 필드, #storage lint·diff, 10.5절 읽기 API, #nodes normalize·extract, 부록 A.1 프롬프트 등. 위치는 이 문서 끝의 '10. U10에서 고칠 PRD 위치'), DECISIONS D43의 '예정' 확정, 이 문서 '구현 중 달라진 점' | `docs/` | 마지막 | 문서 검토 |

**겹침**: `llm/render.py`·`versions.lock`(U5·U6), `compiled.py`(U1만), `tests/unit/test_contracts.py`(U7만). 다른 CR이 `lint.py`·`compile.py`·`diff.py`를 고치면 U1·U2와 겹친다(다른 CR이 `ontology_proposal.md`를 고치면 U6과 겹친다).

---

## 6. 테스트 계획

단위는 LLM·Docker·네트워크 없이 돈다. 규칙이 필요한 테스트는 `tests/fixtures/ontology_head`(H4의 `headType`+`fixed`를 가진 별도 온톨로지)를 `compile_ontology()`로 컴파일한다. 기존 `tests/fixtures/ontology`와 기대값은 바꾸지 않는다.

### 6.1 U1 컴파일·스냅샷·diff

- 호환: **변경 전 코드로 만든** 스냅샷 JSON과 해시(고정 파일)를 읽어 `content_hash(content()) == hash`. 현재 `ontology/`를 컴파일하면 해시가 변경 전과 같다(`fixed`가 없으니 불변)
- `fixed`가 있는 원본: `EffectiveProperty.fixed`가 상속·덮어쓰기대로 병합, `declared`에 포함, JSON 왕복(`from_json`)과 해시 재계산 일치
- 컴파일 오류 표(4.1절) 행마다: string 속성에 fixed, 없는 개념, 선택 불가 개념, 다른 체계의 개념, 후손이 다른 값으로 덮어씀, 후손이 같은 값을 다시 적음(허용)
- `fixed_values`·`dedupe_class_codes`: 고정 없는 온톨로지에서 `descendants(root)`와 같다(회귀), 고정이 같은 클래스끼리·다른 클래스는 제외, family_root 없는 클래스, 없는 클래스
- diff 표: 없음 → 값(minor), 값 → 다른 값(major, `fixed_change` 행), 값 → 없음(major), `Bolt.headType` 속성 추가(minor). `bump_of` 판정·`expand_nested`로 새 필드가 보인다
- `protection_violations`: 고정 값을 바꿀 클래스에 `:Part`가 있으면 위반, 없으면 통과
- `source_of(compiled)` → 재컴파일 해시 일치(고정 값 포함)

### 6.2 U2 lint 표 테스트

H7 표(4.3절)의 5행 + `fixed` 없는 온톨로지의 **기존 W4/L5 결과 동일**(기존 `test_lint`의 모든 케이스를 그대로 통과), 세 형제(Hex·Socket·고정 없음)에서 고정 없는 리프와 그 짝(4.3절 스니펫: 구분되지 않는 짝이 있는 리프를 모두 지목. 11/12 U10 정정: 초안은 '고정 없는 리프만'이라 적어 4.3절과 어긋났다), `new_classes`에서 L5, 메시지에 구분되지 않는 쌍 이름.

### 6.3 U3 dedupe 시나리오(4.4절 표의 행을 그대로)

- 같은 치수·다른 머리: 후보 없음(점수 계산 전에 제외), 같은 치수·같은 머리: confirmed, 길이만 다름: suspected(변화 없음)
- register 재확인: 다른 머리 품번이 등록돼 있어도 `duplicate_appeared`가 나지 않는다. 같은 머리는 지금처럼 stale
- 고정 없는 온톨로지(기존 픽스처)에서 `class_codes`가 `descendants(root)`와 같다(회귀)
- `by_supplier_part` 경로는 클래스 범위를 보지 않는다(회귀)
- Neo4j(`@pytest.mark.neo4j`): 같은 `blocking_key`에 두 머리의 `:Part`가 있을 때 `find_candidates`가 한쪽만 돌려준다

### 6.4 U4 노드

normalize: 고정 값 채움(methods `["code"]`, note), 사람이 준 값은 채우지 않고 검증, 사람이 비운 값은 채우지 않음, 고정 없는 클래스는 채움 없음, `set_class` 뒤 새 클래스의 값. extract: 요청 목록에서 고정 속성이 빠지고 `extraction_attempts`·`property_specs`는 그대로. validate: 다른 값이면 `not_in_allowed`(`data.allowed==[fixed]`), 같은 값이면 이슈 없음, 등급은 스냅샷 `severity`.

### 6.5 U5·U6 프롬프트·제안

- `versions.lock`: 두 프롬프트의 판·해시 갱신(본문을 바꾸고 version을 그대로 두면 실패하는 기존 테스트가 잡는다)
- `candidates_table`·`class_tree_table`의 열 수와 내용, 고정 없는 클래스는 `-`
- 초안: `fixed_concept` 정규화·코드 형식 위반(text_rejected)·빠진 개념에 기댄 제약 제거
- 검사(`check_proposal`), 가짜 LLM 출력으로: ① 새 리프(예 `CarriageBolt`, Carriage) + 기존 개념 → 통과(`draft`) ② 새 개념 `Torx`와 함께 → 통과 ③ 이미 있는 값(Hex)을 쓴 새 리프 → `lint:L5` ④ 고정 없는 새 리프 → `lint:L5` ⑤ 없는 개념 코드 → `compile` 오류 ⑥ 기존 `Bolt`의 제약을 덧붙임 → `not_additive`(그대로)
- apply: YAML 결정적 이동(기대 파일), `fixed` 포함 줄, 옛 제안(필드 없음)의 출력이 변경 전과 **바이트 동일**(CRLF·LF 기대 파일 기존 테스트 그대로)
- 제안 그래프: `GraphEffectiveProperty.fixed`

### 6.6 U7·U8·gold

- 계약: 새 필드의 예시·스키마(`ajv`), `CONTRACT_VERSION`, `ReviewPayload` 고정 예시(v2~v4)가 그대로 통과(모양 불변)
- 웹: 고정 값 칸 렌더(서버 값만), `typecheck·lint·test·build`
- 마이그레이션(Neo4j): 계획만(쓰기 0), `--apply`(채움 + `:HAS_VALUE`), 재실행 0건, `record_origin`·`created_by_review`·`rev` 불변, 클래스에 고정이 없으면 건드리지 않음, 동시 등록과 겹쳐도 같은 값(결정적 MERGE)
- gold(U9 몫, 7.3절): 새 기대값이 아닌 것(map_class·extract·dedupe·issues·path·allowed_actions)은 **그대로 통과**해야 한다. `normalize`·`final_answers.props`는 `headType` 키 한 줄씩이 늘 때만 통과한다

---

## 7. 오류·경합·보안·마이그레이션

### 7.1 오류와 롤백

| 상황 | 동작 |
|---|---|
| 0.20.0 원본이 `fixed`를 모르는 옛 코드로 컴파일 | `ConstraintSpec`이 `extra="forbid"`라 `read_source`가 형식 오류로 멈춘다(조용히 무시하지 않는다). 그래서 코드(U1~U8)가 먼저다 |
| `registry migrate fixed-values` 중 중단 | 멱등이라 다시 실행한다. 트랜잭션은 품목 묶음 단위이고 부분 적용된 묶음도 다음 실행이 이어서 채운다 |
| sync가 막힘(`protection_violations`) | 고정 값을 바꿀 때만이고 이번 변경(없음 → 값)은 막히지 않는다. 막히면 Neo4j는 그대로다(기존 동작) |
| 롤백 | 0.20.0을 되돌리려면 0.21.0(올림)에서 `fixed`·`headType`을 지운다(버전은 낮출 수 없다). `:Part.headType`은 남지만 `project()`가 현재 명세에 없는 키를 쓰지 않고, 속성 삭제는 major·제품 보호 검사 대상이라 값이 있는 동안은 막힌다(그 값을 지우는 명령은 이 CR에 없다, 8절) |

### 7.2 경합·멱등

- 등록 경로: `:DedupeLock` 키는 그대로다(H8). 후보 목록만 좁아졌으므로 동시에 같은 부품을 등록하는 두 건이 직렬화되는 성질이 같다. 머리가 다른 두 건은 같은 잠금을 쓰지만 서로 후보가 아니다(직렬화 비용만)
- 마이그레이션과 등록의 경합: 둘 다 같은 클래스의 같은 고정 값을 결정적으로 쓴다(`SET p += {headType: 고정 값}`, `MERGE :HAS_VALUE`). 어느 쪽이 먼저여도 결과가 같다. 값이 이미 있고 고정 값과 다르면(사람이 다른 값으로 올린 경우) 덮어쓰지 않고 보고한다. 소유 검사(`created_by_review`)와 `rev` 처리는 기존 `stores/part_migration.py`의 규칙을 U8이 읽어 따르고 보고한다(이 문서는 그 파일을 읽지 않았다)
- 원칙 8(`interrupt()` 앞 부수 효과 없음): 새 쓰기는 normalize(State만)와 별도 마이그레이션 명령뿐이다

### 7.3 gold·테스트 기대값 영향(U9, 사용자 승인 필요)

| 변경 | 파일 | 내용 |
|---|---|---|
| `normalize` 기대 | `data/gold/spec_01~06·08~10*.json`(`HexBolt`·`HexFlangeBolt`를 쓰는 것. 09·10은 후보마다), Q15 기본값대로 `WingBolt`에 고정 값을 걸면 `spec_12_wing_bolt_quote.json` | `headType` 한 줄(`HexBolt`는 `Hex`, `HexFlangeBolt`는 `HexFlange`, `WingBolt`는 `Wing`) + `methods ["code"]`·note |
| `final_answers.props` | 같은 파일 | 같은 줄 |
| 그대로 | `extract`·`map_class`·`dedupe`·`issues_by_stage`·`path`·`allowed_actions`, `*.llm.json`(LLM 대역) | 기존 `HexBolt`↔`HexFlangeBolt` 교차 중복이 gold에 없고(spec_04는 같은 클래스), extract가 `headType`을 묻지 않으므로(이 근거는 11/09 기준이라 U9가 `spec_09·10`·`spec_12`의 dedupe·후보 기대를 다시 확인한다) |
| 그 밖 | **U1~U8은 `tests/fixtures/ontology`를 바꾸지 않는다**(새 픽스처 `ontology_head`를 별도 폴더에 둔다). **U9는 `tests/fixtures/ontology`를 `ontology/`와 같은 내용으로 복사한다**(`test_fixture_is_copy_of_real_ontology`가 해시를 비교한다). 버전(0.19.0 → 0.20.0)·클래스 수·`Bolt` 하위·리프 목록 기대값(`test_compile`·`test_ontology_diff`·`test_compiled_api` 등)은 클래스·속성 집합이 늘어서 생기는 변화이고 지우거나 건너뛰지 않는다. 계약 고정 예시, `data/seed`·`data/demo_seed`(값을 채울 필요 없음. `seed load`는 `project()`를 거치지 않는 정규형을 쓴다) | 바꾸지 않는다 |

기대값을 바꿔 통과시키는 것이 아니라 **명세가 바뀌어 키가 늘어난 것**이다. 각 파일의 변경이 키 한 줄뿐임을 diff로 보이고 사용자가 승인한 뒤에 한다(CLAUDE.md '하지 말 것').

### 7.4 보안·신뢰 경계

- `fixed`는 `ontology/`의 값(사용자·관리자 승인)이고 문서 텍스트가 아니다. 문서 내용이 고정 값을 만들거나 바꿀 길이 없다(채움은 클래스에서만)
- 제안의 `fixed_concept`는 LLM 출력이라 코드 형식·컴파일·lint를 거치고, 그 개념의 `pref_label`은 지금처럼 신뢰할 수 없는 제안 문장으로 취급한다(원칙 16). 프롬프트 표에 넣는 새 열은 코드(ASCII)와 승인된 라벨뿐이다
- Cypher는 파라미터 바인딩(원칙 12). 새 쿼리는 마이그레이션의 `MATCH … SET`·`MERGE` 둘이고 문자열을 조립하지 않는다. DDL 변경 없음

---

## 8. 남은 위험

| 위험 | 영향 | 대응 |
|---|---|---|
| **값의 의미가 머리가 아니다**: `Eye`·`U`·`Anchor`는 '머리'가 아니라 형상이고, `Button`·`Countersunk`는 구동부(육각 구멍)가 같다 | `headType`이 '머리 모양'을 넘어 '볼트 형상'이 될 수 있다. 값 이름·라벨 혼선 | 라벨을 '머리 모양'으로 두되 정의에 '머리가 없는 형상 포함'을 적는다(Q1·Q2). 구동부는 별도 속성으로 나중에(비목표) |
| **조합**: 소켓 플랜지·육각 플랜지 나사처럼 두 축이 겹치는 모양 | 값이 조합 수만큼 늘어난다(`HexFlange`를 한 값으로 둔 이유) | `broader`로 묶음 표현 가능(H21). 두 축이 독립으로 많아지면 속성을 둘로 나누는 후속 CR |
| **미탐**: 머리를 잘못 분류하면 후보 범위 밖이라 기존 부품 중복을 놓친다(4.4절 표) | 같은 부품이 두 품번으로 등록될 수 있다 | map_class '고정 값' 열·`low_confidence`·검토자 `set_class` 뒤 dedupe 재실행. 협력사 품번 경로는 범위 분할과 무관해 그대로 찾는다. 모니터링은 운영에서 `reconcile` 보고로 |
| 검토자가 다른 머리의 품번에 `link-to` | 서로 다른 형상이 한 품번으로 묶인다 | 지금도 계열 안의 임의 연결이 허용돼 있다(`reserve_part_no`). 이번 CR은 바꾸지 않고, 같은 고정 값인지 경고하는 이슈는 후속 요청(새 Issue 코드라 승인 필요) |
| 고정 값 없는 클래스가 섞임(마이그레이션 전·새로 만든 클래스) | 한쪽만 고정이면 dedupe 분할이 '고정 없음' 집합에 모인다 | lint가 새 리프를 L5로 막고(H7) 기존은 W4로 보인다. U9의 순서(고정 먼저) |
| **`headType` 표기 충돌**: '육각'이 Hex도 Socket('육각 구멍')도 가리킬 수 있다 | `resolve_term`이 모호/오해 | 개념 표기는 4.9절 초안처럼 보수적으로 둔다(맨 '육각'을 `Hex`에 걸지 않는다). 클래스 표기(`렌치볼트`·`캡볼트`)는 `rank_candidates`를 위한 것이고 L4가 클래스 간 같은 표기를 막는다. 관리자가 `terms.csv`로 정비 |
| 클래스 표기의 접두 겹침(`육각볼트`가 `육각볼트(렌치)` 안에 포함) | 순위가 흔들림 | `term_in_text`는 토큰 경계를 보지만 완전 방지는 아니다. gold에 소켓볼트 사양서를 더하는 것을 U9에서 권장 |
| 이 CR 전에 누가 형태 속성을 수동 제안·적용해 `ontology/`에 생김 | 속성 중복(예: `socketHeadHeight`) | 지우기는 major·제품 보호 대상. 관리자가 정하고 새 제안은 H17로 만든다 |
| `:Part.headType`을 지우는 길 없음(롤백) | 되돌리면 값이 남는다 | 남아도 `project()`가 현재 명세 밖 키를 쓰지 않고 읽기 API가 무시한다. 지우는 명령은 필요할 때 후속 |
| **`FLAT HEAD CAP SCREW`는 소켓인지 접시인지 불확실**: `socket-head-bolt-class.md`는 소켓의 근거로 들었지만 'flat head cap screw'는 보통 접시머리다. 로컬 로봇 STEP에는 그 문자열이 없다(PDM 확인 11/12) | 표기를 잘못 걸면 그 문자열의 부품이 틀린 클래스로 분류돼 머리 값이 틀리게 고정된다 | 4.9절 U9 확인 항목: 실제 CAD 형상으로 확인하기 전에는 걸지 않는다(기본 (c)) |
| **소켓·버튼·접시 세 리프의 구분이 표기·머리 값에만 기댄다**: 구분 속성이 모두 `[socketSize]`라 `socketSize`가 문서에 있어도 갈리지 않고, `map_class`의 형제 구분 속성 상한(0.6)도 걸리지 않는다. '육각구멍 볼트' 같은 모호한 품명은 세 후보가 모두 남는다 | 잘못 분류 시 4.4절 미탐과 같은 영향 | `rank_candidates`의 표기 순위, 후보 표 '고정 값' 열(H13), `low_confidence`, `set_class`. 모자라면 Q10의 후속 |
| **형상 비율표·`headDiameter`·`headHeight`를 OPMS에 두라는 요구**(PDM 요청서 4절) | `Bolt`에 두면 `extract`가 사양서마다 LLM에 묻고 추출 비용·`normalized` 키 집합(gold)이 바뀐다. 기하 조건은 OPMS 규칙 유형에 없다 | 두지 않는다(2절 비목표). PDM 분류기 설정이 정본이고, 필요하면 별도 CR |
| 큰 `declared`·`properties` JSON | 스냅샷이 약간 커진다 | 클래스 하나에 속성 하나 추가 수준. CR-007의 스냅샷 캐시 상한 계산에 영향 없음 |
| 이 CR을 구현하는 동안 다른 CR이 `lint.py`·`diff.py`·`compile.py`를 고침 | 병합 충돌 | 소유 파일을 단위별로 나누고(5절) U1을 먼저 병합 |
| **재확인 힌트가 머리 모양을 모른다**(U3 확인, 11/12): `ops_repo._recheck_condition`·`review_queue.matches`는 `family_root`·블로킹 키만 보고 dedupe의 `class_codes`는 보지 않는다 | 고정 값이 다른 클래스(예: 소켓볼트)의 새 품번 등록에도 같은 계열·같은 블로킹 키의 대기 건(육각볼트)에 '재확인' 표시가 뜰 수 있다. 다시 dedupe를 돌려도 후보가 아니라 결과는 같다(표시 노이즈, 등록 정합은 register 재확인이 보장) | 이 CR에서는 고치지 않는다. 고치려면 범위 기록(`dedupe_family`)·`new_part_event`·`review_queue.matches`를 바꾸는 운영 DB 변경이라 별도 승인이 필요하다(Q16) |

---

## 9. 정할 질문

기본값은 사용자가 답하지 않으면 구현 단위가 따를 값이다. 근거는 괄호 안과 해당 H 번호에 있다.

| # | 질문 | 기본값(이유) |
|---|---|---|
| **Q1** | 속성 이름·라벨·위치: `headType`, ko '머리 모양', en 'Head type', `Bolt`에 `required: false`로 둔다 | 예. 사용자가 부른 이름이고 계열 루트에 두면 새 볼트가 속성을 다시 만들지 않는다(H4). U·아이·앵커처럼 머리가 없는 형상도 이 속성의 값으로 쓴다 |
| **Q2** | 값 목록 초안(`Hex`·`Socket`·`Button`·`Countersunk`·`Carriage`·`Eye`·`U`·`Anchor`·`HexFlange`)을 승인하는가. `Flange`가 아니라 `HexFlange`로, `Socket`은 '원통머리 육각 구멍(캡)'으로 정의한다. `Other`는 두지 않는다 | 예. `HexFlangeBolt`의 머리는 육각 플랜지라 소켓 플랜지 같은 조합과 겹치지 않으려고 `HexFlange`다. 모르는 모양은 비우고 새 개념 제안으로 더한다(원칙 4) |
| **Q3** | `headType`을 핵심 속성(가중치 포함)에 넣는가 | **아니오**. 후보 범위 분할(H8)로 지킨다. 4.4절 표: 편입하면 불일치도 suspected로 뜨거나(가중치 1) 임계값에 묶이고(가중치 2), 옛 품번 오탐과 payload·화면 변경이 따른다(H9) |
| **Q4** | dedupe 분할 규칙: '고정 값이 같은 클래스끼리만 후보'(채택) vs '같은 리프 클래스만' vs '다른 머리도 후보에 넣되 suspected로 낮춤' | 고정 값이 같은 클래스끼리. 리프 단위는 같은 머리의 형제 오분류(예: 구분 속성만 다른 두 클래스) 중복을 놓치고 `family` 범위 설계(CR-004 D22)를 크게 바꾼다. 낮춰서 넣기는 노이즈가 지금 A안과 같다 |
| **Q5** | 고정 값을 `normalized`에 **채우는가**(검토 화면에 보이고 `:Part`에 저장) vs 채우지 않고 읽을 때만 유도 | 채운다(H11). 검색·내보내기(ERP·PLM)에 모든 품번이 같은 형식으로 값을 갖고, 검토자가 본다 |
| **Q6** | 기존 `:Part` 백필: 새 명령 `registry migrate fixed-values`(채택) vs seed 재적재 vs 저장하지 않고 유도만 | 새 명령(H19). dedupe 정합과 무관하므로 급하지 않고, 멱등 계획→적용이다 |
| **Q7** | 온톨로지 버전 0.19.0 → **0.20.0**(minor), `COMPILER_VERSION` 유지 | 예(H20·H5). 모든 변경이 추가·`declared` 변경이고 새 필드가 None이면 형식이 같다 |
| **Q8** | 계약: 읽기 전용 필드 셋에 `fixed`를 더하고 `CONTRACT_VERSION`을 "6" → "7"로 올리고(6은 `fit_check`가 이미 올렸다), 화면은 읽기 전용 칸만 더한다 | 예(관례. 번호는 구현 뒤 확정). 이 CR의 화면 표시를 U7로 분리해 코드 단위보다 늦게 나가도 서버·CLI가 동작한다 |
| **Q9** | (결정됨 11/09) 프롬프트 임시 처방 | 만들지 않는다. 이 CR의 U6이 프롬프트를 처음 바꾼다 |
| **Q10** | `map_class`에 '형제의 고정 값이 원문에 보이면 상한 0.6'(`sibling_evidence` 확장)을 더하는가 | **더하지 않는다**(v1). 후보 표의 '고정 값' 열과 LLM 판단, 클래스 `terms` 순위, 낮은 신뢰 경고로 충분한지 gold·eval 소켓 사양서로 먼저 본다. 모자라면 후속 CR(H13). `ClassSignals.sibling_evidence`는 문자열 목록이라 `headType=Socket` 꼴로 담을 수 있어 계약 변경이 없다 |
| **Q11** | 고정 값 위반의 등급·코드: `not_in_allowed`(error) 재사용 | 예(H12). `class_inconsistent`(warning)는 승인이 막히지 않는다. 새 코드는 승인 사항이라 쓰지 않는다 |
| **Q12** | 새 리프가 부모 계열의 고정 속성을 고정하지 않으면 막는가 | lint L5/W4가 '구분 안 됨'일 때만 막는다(H7). '고정 속성을 가진 계열의 모든 리프는 반드시 고정해야 한다'는 새 경고(W6)는 만들지 않는다. 운영하며 필요하면 후속 |

**이 CR 범위 밖의 별도 논의(11/12, PDM 요청서의 Q4·Q6)**: 아래 둘은 구현 범위에 넣지 않는다. 기본값은 PDM 요청서의 가정이다.

| # | 질문 | 기본값(이유) |
|---|---|---|
| **Q13** | PDM이 OPMS의 클래스와 `headType` 고정 값(`fixed`)을 읽는 길은 무엇인가: OPMS API(읽기 전용 스키마 열람 `GET /ontology/versions/{version}/schema`, A-31. `/api/v1` 전체가 로그인 대상이라 PDM용 계정이 필요하다) vs Neo4j `:OntologyVersion.snapshot` JSON을 직접 읽기(읽기 전용 계정은 Neo4j Community에서 만들 수 없다) | **API로 읽고, PDM이 스냅샷을 캐시한다**(PDM 요청서의 가정). 이 CR은 그 길을 만들지 않는다. 다만 U7이 `SchemaEffectivePropertyView`에 `fixed`를 싣는 것이 그 길의 전제이고, 호출 방식·계정·캐시 갱신·PDM용 전용 읽기 경로는 별도 논의다(D42의 PDM 연동 보류와 같이 본다) |
| **Q14** | PDM이 보낸 CAD 근거(형상 측정값·추정 표시)를 등록 요청의 evidence로 받아 검토 화면에 보여 줄 수 있는가 | **후속**(PDM 요청서의 가정: 가능하면 받아서 보여 준다). 이 CR에서 하지 않는다. 지금 `Evidence`·`ReviewPayload`·입력 계약에는 그런 근거를 실을 자리가 없고 계약·State 변경이라 별도 승인이 필요하다. PDM이 신규 부품을 요청하면 기존 검토 경로(A-01~A-10)로 받는다(D42) |
| **Q15** | (11/12 개정에서 생김) `WingBolt`도 머리 값 `Wing`(나비 머리)을 고정하는가 | **예, 고정한다**. 고정이 없는 클래스는 extract가 `headType`을 LLM에 묻고(H10은 고정 값만 뺀다) '나비' 같은 원문이 개념으로 풀리지 않아 `unresolved_concept`가 날 수 있다. 고정하면 코드가 채우고, `HexBolt`와 후보도 갈라진다(이미 `wing_bolt_for_hex_bolt` 대체 규칙이 있는 다른 부품). 대가: `Wing` 값 하나, `WingBolt` 제약 한 줄, gold `spec_12`의 키 한 줄. 아니오로 바꾸면 `Wing`·`WingBolt` 줄만 뺀다 |
| **Q16** | (11/12 U10에서 생김) 재확인 힌트가 dedupe의 후보 클래스(`class_codes`)를 보게 하는가 | **지금은 하지 않는다**. 표시 노이즈이고 정합 문제가 아니다. 하려면 운영 DB(범위 기록·`new_part_event`·`review_queue.matches`) 변경이라 별도 승인과 설계가 필요하다(8절 위험표) |

**남은 가정**: 현재 운영 DB에 등록된 `:Part`의 수·분포는 확인하지 못했다. 이미 적용된 형태 속성은 11/12 현재 `ontology/`를 읽어 `flangeDiameter`·`socketSize`·`wingSpan`뿐임을 확인했다(수동 제안 결과로 들어온 `headHeight`류는 없다). 확인 방법은 `registry ontology diff`·`registry reconcile`이고 관리자가 U9 전에 한다.

---

## 10. U10에서 고칠 PRD 위치 (체크리스트)

PRD 본문은 구현이 끝나야 정확해지므로 11/12 개정에서는 고치지 않았다(필드 이름·오류 문장·계약 번호가 구현 결과를 기준으로 한다). **U10(11/12)은 U1~U6·U8 결과로 확정된 위치만 고쳤고**(체크한 항목), 계약 7(U7)과 온톨로지 0.20.0·gold(U9)에 기대는 항목은 남겼다(체크하지 않은 항목). 위치는 앵커로 찾는다. PRD 맨 위에 'CR-NEXT 변경(11/12, 머리 모양…)' 상자를 더해 한눈에 보이게 했다.

- [x] **#nodes (7절)**: map_class의 후보 표 '고정 값' 열, extract가 `fixed_values` 속성을 묻지 않음(H10), normalize의 고정 값 채움(H11, methods `code`·note), validate의 고정 값 위반 `not_in_allowed`(H12) → 7절 '클래스의 고정 값' 항목
- [x] **#routing (8절)·#issues (6절)**: 바뀌는 것이 없음을 확인하는 줄(Issue 코드·무효화 표 불변). `not_in_allowed`의 `data.fixed` 보조 키만 설명 → 6절 `not_in_allowed` 행·기본 등급 문장, 맨 위 상자 4번(8절 본문은 바꾸지 않았다)
- [ ] **#contract (9절)**·**9.1절**: 계약 6 → 7(`CONTRACT_VERSION`), 새 필드 `fixed`가 `ProposedConstraintView`·`SchemaEffectivePropertyView`·`GraphEffectiveProperty`에 더해짐. 9절 표제 '(contract_version 6)'와 `contracts/examples` 설명 — **U7 뒤**(표제 문자열은 `tests/unit/test_contracts.py`가 잘라 쓰는 앵커이므로 바꿀 때 함께 확인한다)
- [ ] **#web-api (9.2절)**: A-31(스키마 열람)·A-34(제안 그래프)·A-18(제안 상세)의 응답 설명에 `fixed`. **새 A-번호는 없다**(A-43이 마지막) — **U7 뒤**
- [x] **#storage 10.1절**: `constraints.yaml` 설명과 예에 `fixed` 필드(개념형만, 조상 덮어쓰기 규칙). `properties.yaml`·`concepts.csv` 예는 그대로 둔다(`headType`·`head_type` 예는 U9 뒤에 필요하면 더한다)
- [x] **#storage 10.2절(컴파일·스냅샷)**: `EffectiveProperty.fixed`, `content()`가 None이면 해시에서 뺌, `COMPILER_VERSION` 유지, 컴파일 검사, lint 표의 L5·W4를 '고정 값이 다르면 구분됨(쌍 단위)'으로, 버전 올림 기준
- [ ] **#neo4j (10.3절)**: `:HAS_PROPERTY` 관계 속성에 `fixed`(새 라벨·유형·제약 없음)는 **반영했다**. `:Part`의 `headType`과 `:HAS_VALUE` 문장은 `headType`이 `ontology/`에 들어오는 **U9 뒤**
- [x] **10.4절 `registry ontology sync`/`diff`**: diff의 '고정 값 변경' 행(없음 → 값 minor, 값 변경·삭제 major, `fixed_change`), `protection_violations` 한 줄
- [x] **10.5절 `OntologySource`·`CompiledOntology`**: 읽기 메서드 `fixed_values`·`dedupe_class_codes`, `find_candidates(class_codes, …)` 설명(10.6절)
- [x] **#nodes dedupe·register(7절)와 10.7절 #ops-db**: 후보 클래스가 '고정 값이 같은 클래스'(`DedupeScope.class_codes`), `:DedupeLock` 키는 그대로, 재확인 힌트의 알려진 한계
- [x] **2절 인터페이스·CLI 목록**: `registry migrate fixed-values [--apply]`(2절 표와 11절 '클래스 고정 값 이전', 13절 디렉터리)
- [ ] **#gold (13.1절)**: `normalize`·`final_answers.props`에 `headType` 키가 늘어난 것(7.3절) — **U9 뒤**. 개발 순서 Step 2b 테스트 줄의 `descendants("Bolt")` 예(`Bolt, HexBolt, HexFlangeBolt`)는 확인했다: 0.15.0(`SocketHeadBolt`)·`HandTightBolt` 때 이미 낡았고(현행 픽스처·`ontology/`는 `Bolt, HandTightBolt, HexBolt, HexFlangeBolt, SocketHeadBolt, WingBolt`) 이 CR의 영향이 아니라서 고치지 않았다(과거 Step 지시문)
- [x] **부록 A.1**: `class_mapping` 0.4.0 → **0.5.0** 본문과 후보 표 형식(PRD 본문이 `class_mapping.md`와 글자까지 같음을 확인했다). `ontology_proposal`은 PRD 부록에 본문이 없어 11절 '제안 생성 서비스'와 맨 위 상자에 판 1.2.0·`fixed_concept`를 적었다
- [ ] **CR-003·CR-010 변경 안내 상자**: CR-003 상자 4번에 `fixed_concept`·`ProposedConstraint.fixed`·프롬프트 1.2.0은 **반영했다**. CR-010 상자·9.2절의 제안 그래프 `GraphEffectiveProperty.fixed`는 **U7 뒤**
- [ ] **가정과 부록(DECISIONS 연결)**: `docs/DECISIONS.md` D43에 구현 결과·사실 정정·남은 일 표는 **반영했다**. '예정' 표시 중 계약 7은 U7이 끝나야 확정으로 바꾼다. 이 문서의 11절 '구현 중 달라진 점'은 **작성했다**

## 11. 구현 중 달라진 점 (U10, 11/12)

U1~U6·U8의 코드를 읽어 확인한 것이다. 설계서 본문(1절·3절·4절)은 결정 이력이라 되도록 그대로 두고, 사실이 틀렸던 곳만 위에서 '11/12 U10 정정'으로 고쳤다. **세부는 코드가 기준이다.**

| # | 설계서의 서술 | 구현·확인된 사실 | 비고 |
|---|---|---|---|
| 1 | 1절 2번·4.4절 표·'현재 구성에서 달라지는 것': 다른 클래스여도 점수 1.0 **confirmed**, 신규 등록이 막힌다 | `similarity.score_candidates`의 `class_capped`(KAN-115)가 후보 클래스가 문서 클래스와 다르면 점수와 관계없이 **suspected까지만** 보낸다. H8의 실제 효과는 '같은 규격·다른 머리 후보가 suspected로 뜨던 노이즈를 점수 계산 전에 없앰'이다 | 결정(분할)은 바뀌지 않는다. `tests/unit/test_dedupe_head_scope.py`가 이전 범위와 나란히 비교한다. 설계서 4.4절 표와 1절을 정정했다 |
| 2 | 승인 표·H13·U5: `class_mapping` 0.3.0 → 0.4.0 | **0.4.0 → 0.5.0**(규칙 9 추가, 후보 표 형식 줄 '… \| 구분 속성 \| 고정 값'). `ontology_proposal`은 1.1.0 → **1.2.0**(클래스 표 '고정 값' 열, 규칙 3·형제 구분 문장) | `versions.lock` 갱신됨. 열이 항상 있어 현행 `ontology/`에서도 프롬프트 텍스트가 바뀐다(후보·점수·gold는 불변) |
| 3 | 6.2절: 세 형제에서 '고정 없는 리프만 지목' | 4.3절 스니펫대로 **구분되지 않는 짝이 있는 리프를 모두 지목**한다(`lint._siblings`가 리프마다 `twins`를 계산). 한쪽만 고정이면 구분이 아니다 | 6.2절 문장을 고쳤다 |
| 4 | 4.3절: 문장은 고정 값이 있을 때만 '(고정 값 …도 구분되지 않는다)'를 덧붙인다 | 두 꼴이다. 같은 속성·같은 값이 있으면 '(고정 값 {속성}={값}도 같아 구분되지 않는다)', 양쪽이 함께 고정한 속성이 없으면 '(양쪽이 함께 고정한 속성이 없어 고정 값으로도 구분되지 않는다)'. 고정 값이 하나도 없으면 전과 같은 문장 | 새 lint 코드는 없다 |
| 5 | 4.1절: 컴파일 검사 3행 | 구현은 넷이다: concept 속성만 / 개념 코드인가 / 그 체계의 선택 가능한 개념인가 / 조상 값 덮어쓰기(부모의 유효 고정 값과 비교, 같은 값 재선언은 허용) | 메시지: `…: fixed는 concept 속성만 된다(string)`, `…: fixed 'X'은(는) 개념 코드가 아니다`, `…: fixed 'X'은(는) 체계 S의 선택 가능한 개념이 아니다`, `classes.C.p: 조상 A이(가) 고정한 X와 다른 Y(으)로 덮어쓸 수 없다` |
| 6 | H15: 특수 행 `field="fixed_change"` | 모양: `section=class`, `field=fixed_change`, 대상 `Class:{코드}.{속성}.fixed(고정 값 변경)`, 전·후 값, level major. 두 스냅샷에 모두 있는 클래스만 비교하고 없음 → 값(좁힘)은 이 행이 아니라 일반 필드 행(minor)이다. `protection_violations` 문장: `클래스 {코드}의 고정 값 변경({속성}: {전}→{후}): 품목 N건(예: …)` | 상수 `diff.FIXED_CHANGE` |
| 7 | 4.4절: 재판정 후보 목록이 register와 같은 `class_codes`인지 U3가 `ops_repo.py`·`memory_product_repo.py`에서 확인 | register는 `dedupe_class_codes`를 쓴다(시험 `test_register_neo4j`·`test_dedupe_head_scope`). **재확인 힌트**(`ops_repo._recheck_condition`·`review_queue.matches`)는 `class_codes`를 보지 않는다 | 표시 노이즈이고 정합 문제가 아니다. 이 CR에서는 고치지 않는다(8절 위험표·Q16) |
| 8 | H6: `dedupe_class_codes(c)` 목록 컴프리헨션 | 순서가 정해졌다: **자신 먼저, 나머지는 코드순**. `family_root`가 없거나 없는 클래스면 `[class_code]`. `fixed_values`는 속성 키순 dict | `DedupeScope(family_root, blocking_key, class_codes)`. 운영 DB 범위 기록은 두 값만 저장(열 변경 없음) |
| 9 | H11: normalize 채움(세부는 U4가 정한다) | `value`=`raw_value`=개념 코드, `presence="stated"`, `methods=["code"]`, `confidence=1.0`, `raw_text`·`block_id`·`trace_id`=None, `note="클래스 {클래스 라벨}의 고정 값"`. 채움 조건: 값이 없거나(extract가 묻지 않음) 값·원문이 모두 비고 `human`이 아니며 `stated_none`이 아닐 때. 이슈 없음 | 채운 속성의 normalize 이슈는 내지 않는다(`issues`에서 뺀다) |
| 10 | 4.5절: 후보 표 값 형식 `headType=Hex(육각 머리)` | 구현은 **`속성키(속성 라벨)=개념코드(개념 라벨)`**(예: `headType(머리 모양)=Hex(육각 머리)`), 여럿이면 `, `, 없으면 `-`. 제안 프롬프트의 클래스 표(`class_tree_table`) 열은 `속성=개념 코드`(상속 포함) | 두 표가 다른 형식이다(후보 표는 LLM이 근거를 읽는 칸, 클래스 표는 코드 목록) |
| 11 | H12: 문장 | 구현: `{속성 라벨} '{값}'은(는) {클래스 라벨}의 고정 값 '{고정}'와 다릅니다. 클래스를 확인해 주세요`, `data={"allowed": [고정], "fixed": 고정}` | 기존 코드 `not_in_allowed` 재사용(Issue 코드 불변) |
| 12 | 5절 U8: 계획·적용·멱등·reconcile | 계획→적용, 충돌(다른 값)은 덮어쓰지 않고 보고, `concept_missing`(개념 노드가 없으면 쓰지 않음), **고정 속성이 블로킹 키면 대상에서 빼고 보고**(`blocking_key`가 낡는다), `updated_at` 불변, 현재 버전 잠금(sync와 직렬화), `--batch-size`(기본 500). **`reconcile`은 확장하지 않았다.** **`MIGRATE_ORDER`에 넣지 않았다**(순서 밖 선택 단계: 0.20.0 sync 뒤, `reconcile` 앞). 어떤 DB에도 아직 실행하지 않았다 | CLAUDE.md '명령어'에 한 항목, PRD 11절 '클래스 고정 값 이전' |
| 13 | H16~H18: 제안 | `ProposedConstraint.declared()`가 apply·그래프·가상 적용의 공통 모양(`fixed`가 없으면 `{"required": …}`뿐이라 옛 제안과 같다). 후처리 `_drop_unsupported`는 근거 없이 빠진 개념에 기댄 제약도 뺀다(`no_evidence` 경고) | 옛 제안 행·가짜 LLM 픽스처는 `fixed_concept: null`을 더했다(시험 입력, 기대값 변경 없음) |
| 14 | H5: 해시 | `content()`·`to_json()`이 `fixed`가 None이면 필드째 뺀다. 변경 전 스냅샷(0.19.0) JSON·해시를 `tests/fixtures/snapshots`에 고정한 시험이 불변을 확인한다. `COMPILER_VERSION` "1" 유지 | 설계대로 |

**이 절이 다루지 않는 것(U7·U9 대기)**: 계약 7의 필드·`CONTRACT_VERSION`·화면(U7), 온톨로지 0.20.0 내용·gold 기대값·개발 DB의 `sync`와 백필(U9·관리자). 이 둘이 끝나면 위 10절의 체크 안 된 항목과 DECISIONS D43의 '예정'을 확정으로 고친다.
