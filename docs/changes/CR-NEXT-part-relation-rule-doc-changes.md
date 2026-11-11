# CR-NEXT 부품 간 속성 비교 규칙(`fit_check`) 도입에 필요한 PRD·CLAUDE.md·DECISIONS 변경안

- 상태: **반영 완료(11/12, 브랜치 `PDM-docs`. 사용자 승인 11/11)**. 아래 1~3절은 반영 전의 제안 원문이고, 실제 반영 위치와 번호는 6절 표에 있다. 원문 제안과 달라진 점은 6절 끝에 적었다(결정 번호 `D39` → `D40`~`D42`, 규칙 유형 설명 위치 10.2절 → 10.5절 등). 구현(`fit_check`·로봇 부품·장비 온톨로지·`composed_of`·`process_flow`·계약 6)은 다른 브랜치에서 병렬로 진행 중이다.
- (반영 전 상태) 변경안 초안. `docs/PRD.md`·`CLAUDE.md`·`docs/DECISIONS.md`는 이 문서를 쓸 때 바꾸지 않았고 수정은 사용자 승인 뒤에 했다(CLAUDE.md: PRD와 충돌하면 멈추고 묻는다. `docs/DECISIONS.md` '작업 방식': 변경 요청은 `docs/changes/`에 설계서를 두고 승인받은 뒤 구현한다).
- 기준: 설계안 `CR-NEXT-part-relation-rule.md`와 사용자 승인 3건(11/11, `main-07` 전달): ① `fit_check` 규칙 유형 추가 방향, ② 홈 깊이는 분류 속성이 아니라 PDM이 호출 때 주는 문맥값, ③ OPMS에는 `process_condition`·`process_method`를 만들지 않는다.
- 앵커는 2026-11-11 `PDM` 브랜치(`3b63617`) 기준이다. 줄 번호는 바뀔 수 있어 절 이름을 함께 적었다.

## 1. `docs/PRD.md`

| # | 위치 | 지금 | 제안 |
|---|---|---|---|
| P1 | **2절 범위** 표 '온톨로지' 행(188줄 근처), '뼈대 이후' 열 | "…규칙 유형 추가, 규칙 편집 화면…" | `fit_check`를 '뼈대 이후: 부품 간 속성 비교(KAN-xxx)'로 한 문장 더한다. 뼈대 열의 "규칙 유형 2개"는 건드리지 않는다(`mates_with` 등은 이미 뼈대 이후에 들어온 것과 같은 방식) |
| P2 | **2절 범위** 표 '인터페이스' 행 | CLI·`langgraph dev` | '뼈대 이후' 열에 "외부 시스템(PDM)이 결합 적합성 판정을 읽기 전용 API로 호출"을 더한다 |
| P3 | **2절** 범위 설명 아래 문단 | "설계 변경, 발주·재고는 과제 전체에서 범위 밖이다…" | **범위 확장 한 문장**(사용자 허용 11/11, PDM 연결 목적, OPMS 품목관리에 영향 없음 조건): "온톨로지는 PDM 연결을 위해 분류 수준의 제조·결합 지식(층위·구매/제작·적합성 규칙)을 읽기 전용으로 가진다. 공정 라우팅 실행·작업 지시·조립 절차·토크·공구 안내는 범위 밖이며 PDM이 맡는다." |
| P4 | **10.1절** `rules.yaml` 행(889줄 근처) | "…(유형 `conditional_in`·`max_warn`)과 관계·특성 선언(유형 `mates_with`·`substitutes`…)" | 관계 선언 목록에 `fit_check`를 더한다 |
| P5 | **10.2절** '규칙 플러그인' 아래 유형 설명(1417~1419줄, `mates_with`·`class_trait`·`substitutes`) | 세 유형 | 네 번째 항목 추가(아래 초안 A) |
| P6 | **10.3절** `:Rule` 노드 설명(1317줄 근처) | "두 분류 이상을 잇는 `mates_with`·`substitutes`…" | `fit_check`를 목록에 더한다. 그래프 모델은 바뀌지 않는다 |
| P7 | **9.2절 웹 API** 표(마지막 `A-41` 다음) | A-41까지 | `A-42`·`A-43` 행 추가(아래 초안 B) |
| P8 | **9절 제목** `(contract_version 5)`와 **9.1절** | 계약 버전 5 | 새 응답 모델을 더하면 **6으로 올린다**(`CONTRACT_VERSION`, `contracts/`, `web/src/contract.gen.ts` 재생성). 읽기 전용 모델 추가라 호환은 유지된다(`scripts/check_contract_compat.py`로 확인) |
| P9 | **7절 또는 판정 절**(승인 가능 여부·허용 조치를 정하는 곳) | 서버 값만 쓴다 | "`fit_check` 판정은 참고 판정이며 승인 가능 여부·`allowed_actions`·`approve_blockers`에 쓰지 않는다"를 한 문장으로 못 박는다(등록 흐름 영향 없음의 근거) |

### 초안 A: 10.2절에 더할 항목

> - **`fit_check`(부품 간 속성 비교)**: 왼쪽 분류의 decimal 속성이 오른쪽(다른 분류의 decimal 속성, 또는 호출 때 받는 문맥값)에 여유값 `margin.add`를 더한 값과 연산자(`ge`·`gt`·`le`·`lt`·`eq`)로 맞는지 판정한다. 결과는 통과(`ok`)·조건부(`conditional`, 여유가 `warn_within` 이하)·실패(`no`)·알 수 없음(`unknown`, 값이 비어 있다)이다. 선언형 규칙이라 등록 검증에는 걸리지 않는다(`evaluate`는 이슈를 내지 않는다). 컴파일러는 두 속성이 decimal이고 정규 단위가 같은지, 문맥 키가 `properties.yaml`에 선언돼 있는지, 같은 쌍에 규칙이 둘이 아닌지 확인한다. `substitutes`는 바꾸지 않는다(같은 종류 볼트의 길이 대체는 이 규칙을 따로 판정한다, 결정 4).

### 초안 B: 9.2절 표에 더할 행

| 번호 | 경로 | 설명 |
|---|---|---|
| A-42 | `POST /fit/judge` (`FitJudgeIn`: 대상·상대(품번 또는 분류+값 또는 문맥값), 선택 `rule_id`) | 적합성 판정(참고용, 읽기 전용). 응답 `FitJudgementView`: 규칙별 `verdict`·이유(닫힌 코드)·근거 규칙·`ontology_version`. 값은 서버가 정규화하고(단위 변환 포함) 화면은 그리기만 한다 |
| A-43 | `POST /fit/judge-batch` | 위 입력의 목록(상한 `settings.api`). 입력 순서대로 결과 |

## 2. `CLAUDE.md`

| # | 위치 | 지금 | 제안 |
|---|---|---|---|
| C1 | **하지 말 것** → "화면에서 판단하지 않는다" 항목 | "승인 가능 여부·허용 조치·이슈 등급은 서버 값(`allowed_actions`, `approve_blockers`, `pending_edits`, `issues`, 제안 판단의 `allowed`·`blockers`)만 본다" | 서버 값 목록에 **적합성 판정(`FitJudgementView`)**을 더한다. 외부 화면(PDM)도 같다: "결합 적합성은 서버 판정만 표시한다" |
| C2 | **원칙 3** | 파이프라인·챗봇의 LLM 사용 범위 | 바꾸지 않는다. 적합성 판정은 코드가 한다는 문장은 이미 "변환·병합·점수·판정은 코드가 한다"에 들어 있다 |
| C3 | **하지 말 것** → "FastAPI 라우트에 파이프라인 규칙을 넣지 않는다" | 라우트는 service와 실행기를 부른다 | 바꾸지 않는다. `fit` 라우트도 service의 순수 판정 함수를 부르고 계약 모델로 응답만 한다 |
| C4 | **멈추고 물어볼 것** | State·Issue 코드·Protocol·그래프 모델·운영 DB·의존성·settings·`ontology/` | 바꾸지 않는다. `fit_check`는 이 목록의 항목 중 **`ontology/` 내용 변경·`settings.yaml`(배치 상한)·계약 변경**에 해당해 각각 승인이 필요하다(6절) |
| C5 | **명령어** | — | 추가 없음 |

CLAUDE.md는 **원칙을 늘리지 않고 C1 한 줄만** 고치는 것을 추천한다. 규칙 유형 설명은 PRD에 둔다.

## 3. `docs/DECISIONS.md`

| # | 제안 |
|---|---|
| D1 | 새 결정 `D39`: "결합 적합성(볼트 길이 ≥ 홈 깊이 등)을 온톨로지 규칙 `fit_check`로 둔다. 오른쪽 값은 호출 때 받는 문맥값으로 시작한다. 조립 절차·토크·공구는 PDM이 맡고 OPMS에 `process_condition`·`process_method`를 만들지 않는다(11/11, 사용자 결정)". 근거 문서: `CR-NEXT-part-relation-rule.md` |
| D2 | `D38`(부품 사이의 관계)의 '남은 일'에 "적합성 판정 API는 D39로 이어진다"를 한 줄 더한다. 승인본 본문은 고치지 않는다(작업 방식) |

## 4. 변경 순서와 승인

| 순서 | 내용 | 승인 |
|---|---|---|
| 1 | 설계 결정은 확정됐다(`CR-NEXT-part-relation-rule.md` 6.3절: 여유값 고정 mm, 근사 치수는 모름·조건부, 같은 종류 대체는 별도 적합성 판정, API는 `fit_check`만, 분류 이름 `JointModule`, 기준 숫자 출처·담당자는 **담당자 미지정**) | 완료(사용자) |
| 2 | 위 PRD·CLAUDE.md·DECISIONS 변경을 한 번에 반영(문서만) | 사용자(PRD는 기준 문서) |
| 3 | 구현: `rules/fit_check.py`, lint W1 예외, 계약·라우트, 시험, `ontology/` 속성·규칙 | 단계별로 '멈추고 물어볼 것' 승인(`ontology/`·`settings.yaml`·계약) |
| 4 | 적용·머지는 온톨로지 관리자 | 관리자 |

## 5. 확인하지 못한 것

- PRD의 위 절들은 줄 번호와 제목만 확인했다. 본문 전체를 고쳐 쓴 것이 아니라 변경 지점과 문장 초안이다.
- 계약 호환(`check_contract_compat.py`)과 `contracts/` 재생성은 구현 단계의 일이라 실행하지 않았다.
- P9(어느 절에 못 박을지)는 7절 '판정'과 9절 '검토 계약' 중 어디가 맞는지 승인 때 정한다.

## 6. 반영 결과(11/12, 브랜치 `PDM-docs`)

| 변경안 | 반영 위치 | 비고 |
|---|---|---|
| P1 | `docs/PRD.md` 2절 범위표 '온톨로지' 행 '뼈대 이후' 열 | `fit_check`에 더해 로봇 부품급·장비급 분류, `composed_of`·`process_flow`도 적었다. 뼈대 열의 "규칙 유형 2개"는 그대로 |
| P2 | 같은 표 '인터페이스' 행 '뼈대 이후' 열 | PDM이 `fit/judge`·`fit/judge-batch`(A-42·A-43)를 읽기 전용으로 호출 |
| P3 | 2절 표 아래 문단 | 범위 확장 문장(품목관리에 영향 없음 조건, 공정 라우팅·작업 지시·조립 절차·토크·공구는 PDM) |
| P4 | 10.1절 `rules.yaml` 행 | 관계·특성 선언 유형에 `fit_check`·`composed_of`·`process_flow` 추가. 예시 규칙 설명도 한 줄씩 |
| P5 | **10.5절** '규칙 플러그인' 아래 유형 설명(원안의 10.2절이 아니다. 유형 설명은 10.5절에 있다) | `fit_check`·`composed_of`·`process_flow` 항목 추가, `class_trait` 항목에 `assembly_level`·`sourcing`·`process_stage` 사용 예시 |
| P6 | 10.3절 `:Rule` 행 | `fit_check`·`composed_of`를 `WITH_CLASS` 목록에, `process_flow`를 `APPLIES_TO`만 있는 목록에 더했다. 그래프 모델 변경 없음 |
| P7 | 9.2절 웹 API 표(A-41 다음)와 표 아래 설명 목록 | **A-42** `POST /fit/judge`, **A-43** `POST /fit/judge-batch`. 설명 목록에 '적합성 판정' 항목 |
| P8 | 9절 제목, 9절 payload 예시의 `contract_version`, 9.1절 '계약 버전 기록' | 5 → 6. `CONTRACT_VERSION`·`contracts/`·`web/src/contract.gen.ts`는 구현에서 올린다. 저장된 v5 payload는 이전 올림과 같이 `migrate review-payloads --apply`로 올린다고 적었다(구현에서 확인) |
| P9 | 6절 끝('이슈 모델', 판정을 정하는 곳) | '`fit` 판정은 참고용'. 9.2절 설명 목록에도 같은 문장 |
| (추가) | PRD 맨 위 변경 요약 blockquote | CR-NEXT 요약 |
| (추가) | PRD 13절 디렉터리 구조 `rules/` 줄 | 규칙 유형마다 파일 하나로 갱신 |
| C1 | `CLAUDE.md` '하지 말 것' → '화면에서 판단하지 않는다' | 서버 값 목록에 `적합성 판정 fit 응답(참고용, PDM 같은 외부 화면도 서버 판정만 표시)` 한 줄. C2~C5는 변경 없음. 디렉터리·명령 설명이 새 규칙 유형 때문에 틀려지는 곳은 없었다 |
| D1 | `docs/DECISIONS.md` **D40** | 원안의 `D39`는 이미 CR-013-2(11/11)가 써서 번호를 `D40`으로 올렸다 |
| (추가) | `docs/DECISIONS.md` **D41**, **D42** | D41: 로봇 구조·제조 지식 범위 확장과 `process_condition`·`process_method` 미생성. D42: 매칭 API 보류와 `record_origin='pdm'` 미생성 |
| D2 | `docs/DECISIONS.md` '남은 일' 표의 새 행(D38 후속) | D38 본문은 고치지 않았다(작업 방식) |

원안과 달라진 점: ① 결정 번호(`D39` → `D40`·`D41`·`D42`), ② 규칙 유형 설명 위치(10.2절 → 10.5절), ③ `fit_check` 항목에 사용자 확정 사항(근사 치수는 알 수 없음·조건부, 쉬운 한국어 이유 문장 기본, 기준 숫자는 '담당자 미지정')을 반영했다, ④ `composed_of`·`process_flow`는 `CR-NEXT-robot-structure-ontology.md` 2절 기준 **명세 요약**이라 구현이 필드를 바꾸면 PRD를 다시 맞춘다.
