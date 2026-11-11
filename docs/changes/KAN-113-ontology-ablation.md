# KAN-113 온톨로지·LLM 활용 개선 과제와 1단계 비교 실험

- 상태: **제안 전체 정리 + 1단계(비교 실험) 구성·지표 초안 + ⓒ 기준선 1회 측정(2026-11-10) + 대시보드 기능 제안**
- 작성: 2026-11-10, KAN-113 브랜치(main `0544bee` 기준, KAN-111·KAN-112 포함)
- 범위(1단계): `eval/`·`tests/`·이 문서. `src/`, 프롬프트(`src/registry/llm/prompts`), `ontology/`, `data/gold/`, `data/seed/`, settings 값,
  계약, State는 바꾸지 않는다. 기존 LangSmith 데이터셋 `spec-extraction-v0`은 팀 공용이라 고치지 않는다
- 이 문서의 구성: 1~6절은 개선 과제 제안 전체, 7~12절은 1단계 비교 실험의 상세, 13절은 대시보드 기능 제안

---

## 1. 개요
OPMS(parts-registry)의 온톨로지·LLM 활용을 기술적으로 드러내고 효과를 정량으로 입증하기 위한 개선 과제다. 다음 네 가지를 다룬다.

1. 온톨로지 유무 비교 실험
2. 판정 근거 추적
3. 규격 동치 추론
4. 관계·에이전트 요소 확장

## 2. 배경
OPMS는 협력사 부품 사양서(md, txt, xlsx, csv)를 온톨로지 규칙으로 분류·추출·정규화·검증하고, 중복을 찾아 Neo4j 부품 마스터에 등록하는 LangGraph 파이프라인이다.

### 2.1 어필이 약한 원인
- 온톨로지는 클래스 매핑, 속성 명세, 정규화, 검증, 중복 점수에 실제로 쓰인다. 그러나 외부에서는 "YAML 설정 파일을 읽는 고정 워크플로"로 보여 온톨로지·에이전트 활용이 드러나지 않는다.
- 효과를 재는 지표가 없다(중복 등록률, 오병합률, 자동 등록률).
- 온톨로지에 관계(짝 부품, 대체품, BOM)와 규격 표준(KS/DIN/ISO) 속성이 없다.
- LLM 노드가 map_class와 extract 두 개뿐이라 에이전트라고 부르기 어렵다.
- 의사결정에서 어떤 온톨로지 규칙이 작동했는지 사용자에게 보이지 않는다.

### 2.2 알려진 약점
- strengthGrade가 중복 판정 키에 없다.
- 후보 비교에서 class_code를 보지 않는다.
- auto_decide가 경고나 중복 의심이 있어도 신규로 승인한다.

## 3. 제안 목록

| # | 제안 | 목적 | 규모 |
|---|---|---|---|
| 1 | 온톨로지 유무 비교 실험 | 효과를 수치로 입증 | 소 |
| 2 | 판정 근거 추적(provenance) | 온톨로지가 의사결정에 쓰임을 가시화 | 소~중 |
| 3 | 규격 동치 추론(DIN/ISO/KS) | 이름이 아니라 규칙으로 같은 부품을 판정하는 시연 장면 | 중 |
| 4 | 관계 추가와 에이전트 요소 보강 | 온톨로지 표현력과 에이전트성 강화 | 중~대 |

## 4. 제안 상세
- **1. 비교 실험**: 세 구성을 같은 gold 데이터로 비교한다. ⓐ LLM만, ⓑ LLM + 온톨로지 어휘, ⓒ 온톨로지 정규화·검증·중복 점수 전체.
  지표는 중복 탐지 precision/recall, 오병합률, 필수 속성 누락률, 사람 검토 비율이다. 상세는 7~12절.
- **2. 근거 추적**: 각 결정에 발동한 규칙과 온톨로지 버전을 기록하고 검토 화면에 표시한다.
  예: "호칭경 M10 → 피치 1.5(pitch_lookup), 필수 속성 strengthGrade 누락(constraints.yaml)".
- **3. 규격 동치**: 규격 속성과 동치 매핑(예: DIN 933 ≈ ISO 4017)을 추가한다. strengthGrade를 중복 키에 넣고, 후보 비교에 class_code를 반영한다.
- **4. 관계·에이전트 보강**
  - 관계: 짝 부품(볼트–너트–와셔)과 대체품 관계, 나사 규격 호환성 검증 규칙.
  - 에이전트: 검증 위반을 피드백으로 재추출하는 자기 교정 루프, LLM이 온톨로지 조회를 도구로 호출하는 방식.
  - 기존 CR-003(LLM 제안 + 관리자 apply)을 "사람 승인형 온톨로지 자가 진화"로 정리해 소개한다.

## 5. 추천 진행 방법
진행 순서는 1 → 2 → 3 → 4다. 1과 2는 기존 구조를 거의 바꾸지 않고 `eval/`, `data/gold/`를 활용한다.

- **1단계(비교 실험)**: 먼저 gold 데이터로 세 구성을 비교해 기준선을 만든다. 이후 개선 효과를 같은 지표로 반복 측정한다.
- **2단계(근거 추적)**: 결정 로그 스키마를 정하고 검토 화면에 근거를 노출한다.
- **3단계(규격 동치)**: 시연 시나리오 하나를 먼저 정한다. 협력사 A는 DIN, B는 ISO로 적은 같은 볼트가 중복으로 묶이는 장면이다. 시나리오에 필요한 속성과 매핑만 추가한다.
- **4단계(관계·에이전트)**: 1~3단계 결과를 보고 범위를 정한다. "에이전트"라는 표현은 실제로 루프나 도구 호출이 들어간 부분에만 쓴다.

## 6. 유의사항과 완료 조건

### 6.1 유의사항
- gold, ontology, 테스트 기대값을 바꿔서 테스트를 통과시키지 않는다.
- 온톨로지 변경은 CR 문서와 버전 올림을 거친다(제안 작성 때 0.7.0, 2026-11-10 현재 0.9.0. KAN-112 D30).
- 3단계에서 SHACL/OWL 내보내기는 유지보수 비용이 늘어서 선택 사항으로 둔다.

### 6.2 완료 조건(제안)

| 항목 | 상태/설명 |
|---|---|
| [ ] 세 구성의 비교 결과 표 | 세 구성의 비교 결과 표가 있고 오병합률·precision/recall이 기록됨 |
| [ ] 검토 화면에서 결정별 근거 표시 | 검토 화면에서 결정별 발동 규칙과 온톨로지 버전을 확인할 수 있음 |
| [ ] 규격 다른 동일 부품 중복 시연 | 규격이 다른 동일 부품이 중복으로 판정되는 시연 케이스 1건 이상 |
| [ ] 선택적 프로토타입 | (선택) 짝 부품·대체품 관계 또는 자기 교정 루프의 프로토타입 |

---

## 7. [1단계] 비교 구성

| 단계 | ⓐ LLM만(`--mode none`) | ⓑ LLM + 온톨로지 어휘(`--mode vocab`) | ⓒ 온톨로지 전체(`--mode full`) |
|---|---|---|---|
| parse | 그대로 | 그대로 | 그대로 |
| map_class(LLM) | 평가 전용 프롬프트. 클래스 코드 목록만 준다(정의·구별 기준 없음) | 지금 노드(온톨로지 클래스 정의·구별 기준) | 지금 노드 |
| extract(LLM) | 평가 전용 프롬프트. 속성 키 이름만 준다(라벨·동의어·개념 코드·단위·값 표 없음) | 지금 노드(속성 명세·개념 어휘·단위) | 지금 노드 |
| normalize | 끔: 추출값을 그대로 `normalized`에 옮긴다(단위 변환·개념 해소·값 표 채우기 없음) | ⓐ와 같음 | 지금 노드 |
| validate | 끔: 이슈 없음, 재추출 루프 없음 | ⓐ와 같음 | 지금 노드 |
| dedupe | **평가 전용 LLM 판정**(아래) | ⓐ와 같음 | 지금 노드(핵심 속성 점수) |
| stage_review 이후 | 그대로(`review_mode="auto"`, `register_mode="dry_run"`) | 그대로 | 그대로 |

- **ⓐ와 ⓑ의 차이는 LLM에게 준 온톨로지 어휘뿐이다.** 정규화·검증·중복 판정은 둘 다 같은 대체 구현을 쓴다.
  ⓑ와 ⓒ의 차이는 정규화·검증·중복 점수(코드 규칙)다.
- **ⓐ에도 클래스 코드와 속성 키 이름은 준다.** 출력 키가 정답과 다르면 채점 자체가 안 되기 때문이다(채점 가능성을 위한 최소 스키마).
  값은 엄격히 비교한다. ⓐ가 "아연도금"을 `ZincPlated`로 내지 못해 틀리는 것은 "부품 마스터에 바로 쓸 수 있는 값인가"를 잰 결과다.
- **ⓐ·ⓑ의 LLM 중복 판정**(사용자 결정 11/09): 시드 품번 전체(지금 3건)를 원문 속성 그대로 주고
  `{duplicate_of: 품번|null, verdict: confirmed|suspected|null}`을 받는다. 시드가 작아서 가능한 방식이며 후보 검색은 없다(한계).
- **CLAUDE.md 원칙 3의 예외**: 그래프에서 LLM은 map_class·extract에서만 부른다. ⓐ·ⓑ의 LLM dedupe는 `eval/`의 `node_overrides`로만
  끼우는 평가 전용 대체 노드이고 운영 그래프·`src/`에는 없다. 변환·판정을 LLM에 맡기는 것이 바로 이 실험이 재려는 대상이다.
- **ⓐ 전용 프롬프트**는 `eval/prompts/`에 두고 version을 붙인다(`versions.lock` 밖). 실험 메타데이터에 version과 해시를 남긴다.
- **호출 수**: ⓐ·ⓑ는 map 1 + extract 1 + dedupe 1 = 실행당 3회(validate가 없어 재추출 없음). `settings.llm.max_calls_per_invocation`은 바꾸지 않는다.
- **같은 모델**: 세 구성 모두 같은 모델·추론 강도로 돌린다(모델 차이와 온톨로지 효과를 가를 수 없게 되므로).

## 8. [1단계] 지표 정의
한 실험(구성 × 반복 1회)의 예제 전체를 모아 계산한다(summary evaluator). 반복 3회의 평균과 범위(최소~최대)를 결과표에 적는다.
기존 평가자 5개(class_match, prop_accuracy, issue_f1, duplicate_verdict_accuracy, no_fabrication)도 그대로 함께 기록한다.

| 지표 | 분자 | 분모 | 좋은 방향 |
|---|---|---|---|
| 중복 탐지 precision | 출력 `duplicate_of`가 있고 정답 품번과 같은 건 | 출력 `duplicate_of`가 있는 건 | 높을수록 |
| 중복 탐지 recall | 출력 `duplicate_of`가 정답 품번과 같은 건 | 정답 `duplicate_of`가 있는 건 | 높을수록 |
| 오병합률 | 출력 `duplicate_of`가 있는데 정답과 다른 건(정답이 신규인 경우 포함) | 전체 건 | 낮을수록 |
| 오병합(확정) 건수 | 위 중 판정이 `confirmed`인 건(자동 연결될 위험) | — | 낮을수록 |
| 필수 속성 누락률 | 아래 대상 중 출력 값이 null인 속성 | 정답 클래스의 필수 속성(온톨로지 0.9.0 `constraints.yaml`) 중 정답 값이 null이 아닌 것, 모든 예제 합 | 낮을수록 |
| 사람 검토 비율 | `auto_decide`가 `auto_hold`한 건 | 전체 건 | 단독 해석 금지 |
| 잘못 자동 통과 | `auto_decide`가 승인했는데 클래스·속성·중복 중 하나라도 정답과 다른 건 | 전체 건 | 낮을수록 |

- **중복은 판정 단계에서 잰다.** 평가는 `dry_run`이고, `auto_decide`는 suspected여도 신규로 승인하므로(2.2절 약점) 등록 결과로는 오병합을 잴 수 없다.
- **필수 속성의 목록은 채점기가 온톨로지에서 읽는다.** 파이프라인이 온톨로지를 쓰지 않는 ⓐ·ⓑ도 같은 분모로 잰다. 값이 틀린 것은 누락이 아니라 prop_accuracy에서 잡는다.
- **사람 검토 비율은 '잘못 자동 통과'와 짝으로만 본다.** ⓐ·ⓑ는 이슈를 만들지 않아 거의 전부 자동 통과하므로 검토 비율만 보면 가장 좋아 보인다.
- 정답이 저신뢰(low_confidence, 정답 속성 없음)인 예제는 필수 속성 누락률의 분모에서 빠진다.

## 9. [1단계] 실험 조건

| 항목 | 값 |
|---|---|
| 모델 | `openai:gpt-6-luna`(사용자 결정 11/09. 실행 때 `LLM_MODEL=openai:gpt-6-luna`로 넘긴다. `.env`는 바꾸지 않음) |
| 추론 강도 | settings 그대로(`low`) |
| 온톨로지 | 0.9.0 |
| 프롬프트 | class_mapping 0.3.0, extract 0.3.1, extract_retry 0.2.0(ⓑ·ⓒ). ⓐ는 `eval/prompts/` |
| 데이터셋 | `spec-extraction-kan113`(현재 `data/gold`로 2026-11-09 23:43 UTC에 만듦, smoke 8건) |
| 반복 | 구성마다 3회(`--repetitions 3`) |
| 운영 DB | 호출마다 임시 SQLite(`--ops-db temp`), Neo4j는 평가 DB(`registry eval prepare`) |
| 재현 | 결과표용 실험은 커밋한 뒤 돌린다(메타데이터 `revision_id`에 `-dirty`가 없어야 한다) |

## 10. [1단계] ⓒ 기준선(2026-11-10, 1회)
실험 `openai:gpt-6-luna-cm0.3.0-ex0.3.1-rt0.2.0-aaceb3f8`, `revision_id` `0544bee-dirty`(11절 `--dataset` 변경이 커밋 전).

| 평가자 | 점수 |
|---|---|
| class_match | 1.00 |
| duplicate_verdict_accuracy | 1.00 |
| issue_f1 | 1.00 |
| prop_accuracy | 1.00 |
| no_fabrication(낮을수록 좋음) | 0.00 |

- 8건 합계 비용 약 $0.0044(건당 약 $0.0005), 지연 건당 2.8~19.2초(spec_02 엑셀이 가장 김). `:Part` 수 전후 같음(운영 8, 평가 3).
- **spec_06은 실행마다 결과가 바뀌었다.** 전날 실행(`…-01e40209`)에서는 클래스를 비웠고(class_match 0), 이번에는 HexBolt로 맞혔다. 3회 반복이 필요한 근거다.
- **smoke 8건에서 ⓒ가 이미 만점이다.** 지금 문제로는 구성 간 차이를 보여 줄 여유가 없으므로 시나리오 추가(12절)가 필요하다.

### 10.1 버려진 첫 실행: `spec-extraction-v0`의 낡은 정답
첫 실행(`…-01e40209`, 데이터셋 `spec-extraction-v0`)은 no_fabrication 0.406, prop_accuracy 0.911, issue_f1 0.958이었다.
감점 대부분은 모델 오류가 아니라 정답 차이였다.
- `spec-extraction-v0`의 smoke 예제는 2026-11-03 00:55 UTC(한국 시간 09:55)에 올린 그대로다(예제 버전).
  `build_dataset.py`는 같은 `source_path`의 예제를 건너뛰고 정답을 갱신하지 않으므로, 그 뒤 gold 변경 3건이 반영되지 않았다.

| gold 변경 | 날짜 | 바뀐 정답 | 해당 예제 | 채점 영향 |
|---|---|---|---|---|
| KAN-91 `ab66ec2` 육각플랜지볼트에 이면폭(선택) 추가 | 11/04 | `props`에 `widthAcrossFlats: null` 추가 | spec_04 | 없음(값이 null) |
| KAN-102 `2188617` 길이 300 mm 초과는 차단 대신 경고 | 11/05 | 이슈 `out_of_range:length` → `cross_rule:length` | spec_08 | issue_f1 0.667 |
| KAN-104 `7896617` 피치 생략은 보통 나사 피치 표로 채움(D28) | 11/06 | `pitch: null` → M8 1.25, M10 1.5 | spec_01·02·03·04·05 | prop:pitch 0점, no_fabrication 감점 |

- KAN-112(`2b3ad5c`, 11/09, D30)는 피치를 필수로 바꿨지만 smoke gold의 피치 값은 KAN-104에서 이미 바뀌어 있었다(KAN-112는 후보 점수 0.75 → 0.8만 바꿈. 평가 출력에 없는 값).
- spec_06·spec_07은 변경 없음.
- **팀 공유 필요**: `spec-extraction-v0`의 smoke 정답은 11/04 이후 gold 변경을 반영하지 못했다. 이 데이터셋으로 돌린 smoke 점수는 피치와 spec_08에서 거짓 감점이 난다.

## 11. [1단계] 이번에 바꾼 코드
- `eval/build_dataset.py`: `--dataset 이름`(기본 `spec-extraction-v0`), 시작할 때 `get_settings()`로 `.env`를 환경에 올린다
  (전에는 `.env`를 읽지 않아 `LANGSMITH_API_KEY`가 셸에 없으면 401이었다).
- `eval/run_eval.py`: `--dataset 이름`(기본 같음), 실험 메타데이터의 `dataset`에 그 이름을 남긴다.
- 테스트: `tests/unit/test_build_dataset.py`(기본값·지정값, LangSmith보다 설정을 먼저 읽음), `tests/unit/test_run_eval_args.py`(기본값·메타데이터).
  `uv run pytest -q -m "not neo4j"` 통과.

## 12. [1단계] 본 실험 데이터(2026-11-10)
팀이 주로 쓰는 `data/samples` 25건을 중심으로 하고, 빈 경우만 보충했다. 기존 `data/gold`·`data/samples`·`data/seed`·`data/demo_seed`는 바꾸지 않았다.

| 폴더 | 내용 |
|---|---|
| `data/seed_kan113/` | 평가 DB 시드 15건 = `data/seed` 3건 + `data/demo_seed` 12건. demo_seed에 피치가 없어 0.9.0 시드 검사를 통과하지 못하므로 보통 나사 피치(D28)를 넣었다(KAN-115 `6414969`의 값과 같음, 그 브랜치는 main 전) |
| `data/samples_kan113/` | 보충 사양서 5건: 강도 등급만 다름, 클래스만 다름, 피치만 다름(near-miss 3), DIN 933·ISO 4017 표기(같은 부품 2) |
| `data/gold_kan113/` | 정답 29건 = samples 24건 + 보충 5건. 필드는 `class_code`, `props`, `same_part_as`(같은 부품인 시드 품번, 없으면 null), `note` |

- **정답 기준**: 온톨로지 0.9.0의 정규형(개념 코드, mm, 피치 생략은 보통 나사), 비교 대상은 `data/seed_kan113`.
  `same_part_as`는 파이프라인의 기대 동작(confirmed/suspected)이 아니라 **실제로 같은 부품인가**다. 그래서 기존 gold와 달리
  이슈 코드·중복 판정 기대값은 적지 않고, 평가자는 그 둘을 채점하지 않는다(점수 없음).
- **구성**: 같은 부품 12건(samples 10 + DIN/ISO 2), near-miss 다른 부품 4건(sample_14 + 보충 3), 필수 속성 누락 4건(sample_08·19·23, sample_17은 재질 모호),
  신규·규칙·분류 등 나머지.
- **빠진 것**: sample_11(협력사 품번 GF-0620은 P-00000000004를 가리키는데 길이가 25로 다름)은 같은 부품인지 정답을 정할 수 없어 뺐다. 사람이 정하면 넣는다.
- **저신뢰 관례**: sample_22('볼트'만)는 spec_06과 같은 관례로 클래스 후보 HexBolt, 속성 없음.
- **한계**: 평가는 호출마다 시드에만 대어 비교한다(앞 건이 등록되지 않음). 그래서 "A사 DIN 문서와 B사 ISO 문서끼리 묶이는 장면"(5절 3단계)은
  잴 수 없고, DIN·ISO 문서가 각각 같은 시드 품번(P-00000000008)을 찾는지로 잰다.
- **데이터셋**: `spec-extraction-kan113`에 split `kan113`으로 올린다(기존 smoke 8건과 같은 데이터셋).

### 12.1 이번에 더 바꾼 코드
- `eval/build_dataset.py`: `--gold-dir`. source가 '폴더/파일'이면 `data/` 아래로 읽는다. 정답 필드는 gold에 있는 것만 올린다(`same_part_as` 추가).
- `eval/evaluators.py`: 정답에 `expected_issue_codes`·`duplicate_verdict`가 없으면 issue_f1·duplicate_verdict_accuracy는 점수를 내지 않는다.
- `eval/run_eval.py`: `--split` 여럿(`smoke kan113`), `--seed-dir`(평가 DB 시드 확인, 메타데이터 `seed_dir`).
- 테스트: 경로 규칙, 기존 gold 정답 필드 그대로, gold_kan113의 사양서 존재·필드·같은 부품의 클래스 일치, 평가자 미채점, run_eval 인자, 시드 검사 통과.

### 12.2 실행 순서
```bash
uv run registry eval prepare --seed-dir data/seed_kan113
uv run python eval/build_dataset.py --dataset spec-extraction-kan113 --gold-dir data/gold_kan113 --split kan113
LLM_MODEL=openai:gpt-6-luna uv run python eval/run_eval.py --dataset spec-extraction-kan113 --split smoke kan113 --seed-dir data/seed_kan113
```
기존 smoke 8건의 중복 정답(P-00000000001·003)은 seed_kan113에도 그대로 있다. 다만 후보가 늘어 smoke 결과가 data/seed만 쓸 때와 달라질 수 있다.

### 12.3 구성 스위치·지표·결과표(구현, 2026-11-10)
- `eval/modes.py`: `node_overrides(mode, catalog)`. ⓐ(`none`)는 map_class·extract·normalize·validate·dedupe·reserve_part_no·register를,
  ⓑ(`vocab`)는 normalize 뒤 다섯을 바꾼다. ⓒ(`full`)는 바꾸지 않는다.
  - 정규화를 끈 구성은 숫자 문자열만 숫자로 바꾼다(형식 변환). 단위 변환·개념 해소·값 표 채우기는 없다.
  - ⓐ의 분류는 클래스 코드를 고르면 점수 1, 못 고르면 0(저신뢰 경로)이다. 점수 공식은 온톨로지 규칙이라 쓰지 않는다.
  - 중복 LLM 판정에는 평가 시드 전체(부품 15건, 협력사 품번 포함)를 준다. 목록 밖 품번은 '후보 없음'으로 본다.
  - ⓐ·ⓑ는 예약·등록을 건너뛴다(값이 정규형이 아니라 등록 단계의 재검증·재판정이 의미 없다. 지표는 첫 검토와 auto_decide에서 잰다).
- `eval/prompts/`: `baseline_class`·`baseline_extract`·`baseline_dedupe` 0.1.0(`versions.lock` 밖, 실험 메타데이터에 version·해시).
- `eval/target.py`: `TargetDeps.node_overrides`, 출력에 `auto_action`(첫 검토의 auto_decide 결과).
- `eval/evaluators.py`: `kan113_metrics`(8절 지표 7개, summary evaluator). 기존 gold는 `duplicate_of`를, gold_kan113은 `same_part_as`를 정답으로 쓴다.
- `eval/run_eval.py`: `--mode none|vocab|full`, 실험 이름 끝에 `-none`·`-vocab`, 메타데이터 `ontology_mode`·`git_commit`, 결과 파일 `eval/results/<실험>.json`.
- `eval/results.py`·`eval/report.py`: 결과 파일들로 구성 × 지표 표(반복 평균과 범위), 실험 조건 표, 오병합·잘못 자동 통과 사양서 표.
- 테스트: `tests/unit/test_eval_modes.py`(구성별 노드, 가짜 모델로 그래프 끝까지, 지표 계산, 결과표).

### 12.4 실행(세 구성 × 3회)
결과표용 실험은 커밋한 뒤 돌린다(`git_commit`에 `-dirty`가 없어야 한다).
정식 결과는 `eval/results/step1/`에 모아 시험 실행 결과와 섞지 않는다. 커밋 표시(`git_commit`)는 추적 중인 파일의 변경만 본다(결과 파일 같은 새 파일은 무시).
```bash
uv run registry eval prepare --seed-dir data/seed_kan113
LLM_MODEL=openai:gpt-6-luna uv run python eval/run_eval.py --mode full  --dataset spec-extraction-kan113 --split smoke kan113 --seed-dir data/seed_kan113 --repetitions 3 --results-dir eval/results/step1
LLM_MODEL=openai:gpt-6-luna uv run python eval/run_eval.py --mode vocab --dataset spec-extraction-kan113 --split smoke kan113 --seed-dir data/seed_kan113 --repetitions 3 --results-dir eval/results/step1
LLM_MODEL=openai:gpt-6-luna uv run python eval/run_eval.py --mode none  --dataset spec-extraction-kan113 --split smoke kan113 --seed-dir data/seed_kan113 --repetitions 3 --results-dir eval/results/step1
uv run python eval/report.py --results-dir eval/results/step1 --out eval/results/step1/report.md
```
예제 37건 × 3회 × 실행당 최대 3회 = 구성마다 LLM 호출 최대 333회(Luna 기준 구성마다 약 $0.06).

### 12.5 3단계 미리 보기: 중복 판정 보강 실험(2026-11-10)
ⓒ 첫 실행(37건, 1회)에서 오병합(확정) 2건이 나왔다. 둘 다 2.2절의 알려진 약점이다.
- kan113_01(강도 등급만 A2-80) → P-00000000006(A2-70)과 확정 중복: 볼트 중복 핵심 속성은 threadSize·length·material·surfaceTreatment·pitch 5개이고
  strengthGrade는 없다(필수 검사에만 쓰인다). 모든 원격 브랜치의 `ontology/classes.yaml`도 같다.
- kan113_02(같은 값의 육각플랜지볼트) → 육각볼트 P-00000000006과 확정 중복: 후보를 볼트 계열 전체에서 찾고 클래스가 같은지는 보지 않는다.

**모의 재판정**(같은 추출 값, 규칙만 바꿔 다시 판정, LLM 재호출 없음, sample_17은 결과 파일로 재현되지 않아 실제 결과 사용):

| 지표 | 현재 | A 강도 등급 키 | B 같은 종류만 | A+B |
|---|---|---|---|---|
| 중복 precision | 0.71 | 0.75 | 0.79 | 0.79 |
| 중복 recall | 0.94 | 0.94 | 0.94 | 0.94 |
| 오병합률 | 0.16 | 0.14 | 0.11 | 0.11 |
| 오병합(확정) | 2 | 1 | 1 | 0 |

**실제 실험(ontology/·src/는 바꾸지 않는다)**: 사용자 결정(11/10) — 반영 여부는 실제로 돌려 본 뒤 정한다. 온톨로지 원본은 관리자 절차로만 바꾸므로 평가에서만 시험한다.
- A: `eval/variants.py`가 만드는 실험 사본 `eval/ontology_variants/strength_key/`(Bolt 핵심 속성에 strengthGrade, 그 필수 제약을 Bolt로 올림. 11/10 실험은 0.9.0 기준 사본 0.9.100, main 머지(온톨로지 0.11.0) 뒤 사본은 0.11.100).
  `registry eval prepare --src`로 평가 DB에만 올린다. eval prepare는 커밋된 원본만 받으므로 사본도 커밋한다.
- B: `--mode full_class`(지금 dedupe 결과에서 문서와 클래스가 다른 후보를 뺀다). 등록 단계의 재판정은 지금 코드라 예약·등록을 건너뛴다.
```bash
uv run registry eval prepare --src eval/ontology_variants/strength_key --seed-dir data/seed_kan113
uv run python eval/run_eval.py --mode full_class --ontology-dir eval/ontology_variants/strength_key --dataset spec-extraction-kan113 --split smoke kan113 --seed-dir data/seed_kan113 --repetitions 3
uv run registry eval prepare --seed-dir data/seed_kan113   # 끝나면 원래 온톨로지로 되돌린다
```
A만·B만도 같은 방식으로 돌릴 수 있다(A만: `--mode full --ontology-dir …`, B만: 원래 온톨로지로 prepare 후 `--mode full_class`).

### 12.6 결과표(2026-11-10, 6.2절 첫 완료 조건)
세 구성 모두 같은 커밋 `47657bb`, GPT-6 Luna, 온톨로지 0.9.0, `spec-extraction-kan113`(smoke 8 + kan113 29 = 37건), 3회 반복, 실행 오류 0건.
결과 파일 `eval/results/step1/`(ⓐ `…-none-571f4598`, ⓑ `…-vocab-590db9c8`, ⓒ `…-142435fe`), 전체 표 `eval/results/step1/report.md`.
값은 반복 평균, 괄호는 반복 범위.

| 지표 | ⓐ LLM만 | ⓑ LLM + 온톨로지 어휘 | ⓒ 온톨로지 전체 | 좋은 방향 |
|---|---|---|---|---|
| 중복 precision | 0.89 | 0.84 (0.79~0.88) | 0.71 | ↑ |
| 중복 recall | 1.00 | 0.94 | 0.94 | ↑ |
| 오병합률 | 0.05 | 0.08 (0.05~0.11) | 0.16 | ↓ |
| 오병합(확정) 건수 | 0.0 | 0.3 (0~1) | 2.0 | ↓ |
| 필수 속성 누락률 | 0.15 | 0.18 | 0.04 | ↓ |
| 사람 검토 비율 | 0.05 | 0.14 | 0.38 | - |
| 잘못 자동 통과 | 0.89 | 0.86 | 0.08 | ↓ |
| 클래스 정확도 | 1.00 | 1.00 | 0.98 (0.97~1.00) | ↑ |
| 속성 정확도 | 0.65 | 0.63 | 0.97 | ↑ |

LangSmith 평가자(예제별 평균): class_match 1.00 / 1.00 / 0.98, prop_accuracy 0.63 / 0.67 / 0.97, issue_f1(기존 gold 8건) 0.50 / 0.69 / 1.00,
duplicate_verdict_accuracy(기존 gold 8건) 0.92 / 0.92 / 1.00, no_fabrication 0.02 / 0.02 / 0.00. 속성별로 차이가 큰 것은
pitch 0.09 / 0.07 / 0.94(피치 생략 관례), surfaceTreatment 0.09 / 0.06 / 0.97(개념 코드), strengthGrade 0.61 / 0.61 / 0.97.

**읽는 법**
- **온톨로지의 효과는 값 품질과 자동 처리의 안전성에서 크다.** 속성 정확도 0.65·0.63 → 0.97, 필수 속성 누락률 0.15·0.18 → 0.04,
  잘못 자동 통과 0.89·0.86 → 0.08. ⓐ·ⓑ는 검증이 없어 이슈를 내지 않으므로 거의 전부 자동 승인되지만(사람 검토 0.05·0.14),
  그 대부분이 표준 형식이 아닌 값(아연도금 ≠ ZincPlated, 피치 없음)이다. ⓒ는 38%를 사람에게 보내고 자동 통과의 오류가 8%다.
- **중복 판정만 보면 이 데이터에서는 LLM 판정이 더 정확했다.** ⓒ의 오병합(확정) 2건은 12.5절의 두 약점(강도 등급 미비교, 클래스 미비교)이고,
  보강하면 0건이 된다(12.5절 실제 실험). 다만 ⓐ·ⓑ의 LLM은 **등록 부품 15건 전체를 한 번에** 보고 판단했다. 부품 마스터가 수천 건이면
  전부 줄 수 없어 후보 검색이 필요하고, 그 검색 기준이 곧 정규화된 핵심 속성이다. 이 결과를 "LLM이 중복 판정을 더 잘한다"로 일반화하지 않는다.
- ⓐ·ⓑ의 차이(어휘 유무)는 작다. 어휘는 분류·추출 단계에서만 쓰이고, 값을 표준 형식으로 바꾸는 것은 정규화(ⓒ)다.

**검증**: LangSmith에 기록이 온전히 올라간 실험 2개(`7cd9bd0e` 37건, `f300afe3` 37건)와 ⓒ의 올라간 41건을 행 단위로 대조해
LangSmith 평가자 점수와 로컬 재계산이 모두 같았다(점수가 다른 행 0건. LangSmith 쪽에 점수가 비어 있던 1건, 출력이 올라가지 않은 2건은 대조하지 못함).
11/10 15:42(KST) 실험 중간부터 LangSmith가 실행 기록을 받지 않았다(이후 실험 0건, 요약 점수만 들어감). 계정 사용 한도로 보이며 확인 중이다.

### 12.7 파일 형식별 비교(md·txt·xlsx·csv, 2026-11-10)
12.6의 결과를 형식별로 나누면(`eval/report.py`의 '파일 형식별' 절) 형식마다 담긴 문서가 달라, 차이가 형식 때문인지 내용 때문인지
가를 수 없다(예: ⓒ의 txt 사람 검토 0.86은 txt 7건에 '볼트'만·'스텐'·단가 안내문 같은 어려운 문서가 몰린 탓). csv는 단일 부품 문서가 없었고
PDF는 지원(KAN-116)이 main 전이다. 그래서 **같은 부품을 원문 표기까지 똑같이 두고 형식만 바꾼** 가상 사양서를 더했다.
- `eval/make_format_samples.py` → `data/samples_kan113_formats/`(24건) + `data/gold_kan113_formats/`(정답 24건, split `formats`)
- 부품 6개: 신규(F1), 동의어 표기 → P-00000000004(F2), 표면처리만 다름 → 다른 부품(F3), 강도 등급 누락 → P-00000000009(F4),
  플랜지볼트·전장·플랜지 경 → P-00000000014(F5), 길이 3.15 inch → P-00000000008(F6)
- 형식: md(항목·값 표), txt(메모 한 줄), xlsx(항목·값 두 열), csv(머리글 한 줄 + 값 한 줄). 24건 모두 운영 파서로 읽힌다
  (csv는 표 한 행, xlsx는 키-값, txt는 문장, md는 표 행으로 읽혀 같은 내용이 서로 다른 블록이 된다).
- PDF는 KAN-116이 main에 들어오면 같은 6개 부품으로 더한다.
```bash
uv run python eval/build_dataset.py --dataset spec-extraction-kan113 --gold-dir data/gold_kan113_formats --split formats
uv run python eval/run_eval.py --mode full --dataset spec-extraction-kan113 --split smoke kan113 formats --seed-dir data/seed_kan113 --repetitions 3 --results-dir eval/results/step2
```

### 12.8 시연·테스트용 데이터셋(2026-11-10, 저장소 밖)
사용자 요청으로 시연·테스트용 가상 사양서 60건(폴더 3개, 폴더마다 잘 되는·수정해야 하는·잘못된 case와 md·txt·xlsx·csv·pdf가 섞임)과
제안서 3단계 DIN/ISO 시연 한 쌍을 zip(`KAN113_demo_dataset.zip`)으로 만들어 사용자에게 전달했다. **저장소에는 넣지 않는다**(사용자 결정).
PDF는 만들 때만 `fpdf2==2.8.1`을 썼고(프로젝트 의존성 변경 없음), KAN-116과 같은 `pdfplumber==0.11.10`으로 글자·표가 추출되는 것을 확인했다.
평가에 쓰게 되면 정답에 분류(`case`)와 기대 결과(`expected_route`)를 두고, '기대 결과 일치'(`route_match_rate`) 지표와 분류별 표(`eval/report.py`)를 쓴다.
PDF는 PDF 지원(KAN-116) 전에는 `build_dataset --exclude-ext pdf`로 뺀다.

**아직 없는 것**: 처리 시간·토큰·비용. 이 세 실험은 사용량 기록 전 코드로 돌았다. `run_measured`(eval/usage.py)로 다시 돌리면 표의 '처리 시간·토큰·비용' 절이 채워진다.

---

## 13. 대시보드 기능 제안
4개 제안의 결과를 화면에서 보여 주는 대시보드 기능이다. 지금 웹에는 대시보드가 없다(업로드·문서·검토·부품·온톨로지 화면만 있다).

### 13.1 지켜야 할 제약(CLAUDE.md)
- **화면은 서버 값을 그리기만 한다.** 비율·등급·판정은 API가 계산해 주고, 화면에서 계산하거나 판단하지 않는다.
- **새 UI 라이브러리를 넣지 않는다.** 차트는 tailwind 토큰과 직접 그린 SVG로 만든다(`web/docs/DESIGN.md`).
- **API 라우트에 규칙을 넣지 않는다.** 집계는 `service.py` 쪽 함수가 하고 라우트는 계약 모델로 응답만 한다.
- **운영 DB 스키마, 계약(`contracts.py`), 의존성 변경은 승인이 필요하다.** 아래 표의 '새 기록 필요' 항목이 여기에 해당한다.
- 실험 결과는 LangSmith에 있다. 웹이 LangSmith를 직접 부르지 않도록 결과를 파일(예: `eval/results/*.json`, 커밋)로 내보내 API가 읽는 방식을 제안한다.

### 13.2 기능 목록

| # | 영역 | 기능 | 보여 주는 것 | 데이터 출처 | 지금 가능? | 연결 제안 |
|---|---|---|---|---|---|---|
| D1 | 온톨로지 효과 | **구성 비교 카드·막대** | ⓐ·ⓑ·ⓒ의 중복 P/R, 오병합률, 필수 속성 누락률, 사람 검토 비율, 잘못 자동 통과(3회 평균과 범위) | 실험 결과 파일 | 결과 파일 내보내기 필요 | 1 |
| D2 | 온톨로지 효과 | **버전별 지표 추이** | 온톨로지·프롬프트 버전이 바뀔 때마다 같은 지표가 어떻게 변했는지(선 그래프) | 실험 결과 파일 + `/ontology/versions` | 결과가 쌓이면 가능 | 1·3 |
| D3 | 운영 현황 | **처리 현황 요약** | 기간별 업로드 문서 수, 검토 건 상태(대기·검토 중·등록·반려), 평균 처리 시간 | `source_doc`, `review_task` | 가능(집계 API 새로) | 1 |
| D4 | 운영 현황 | **자동 등록률과 사람 검토 비율** | 에이전트 승인(D31)·사람 승인·반려의 비율 추이 | `review_action`(승인자 `agent`) | 가능(집계 API 새로) | 1·4 |
| D5 | 운영 현황 | **중복 판정 분포** | 신규·suspected·confirmed 비율, 사람이 중복 판정을 뒤집은 건수(실운영 오병합 신호) | `review_payload`, `review_action` | 가능(집계 API 새로) | 1·3 |
| D6 | 품질 | **이슈 Top N** | 이슈 코드·속성별 빈도(예: `missing_required:strengthGrade`), 클릭하면 해당 검토 건 목록 | `review_payload`의 issues | 가능(집계 API 새로) | 1·2 |
| D7 | 품질 | **협력사별 품질** | 협력사별 이슈율·필수 속성 누락률·사람 검토 비율 | `source_doc`, `review_payload` | 가능(집계 API 새로) | 1 |
| D8 | 근거 추적 | **규칙 발동 현황** | 규칙별 발동 횟수(pitch_lookup, constraints, cross_rule, 단위 변환 등)와 온톨로지 버전, 클릭하면 해당 결정 | 2단계의 결정 로그 | **새 기록 필요**(2단계 스키마) | 2 |
| D9 | 규격 동치 | **규격 동치로 묶인 중복** | DIN·ISO·KS 동치 매핑이 쓰인 중복 판정 건수, 시연 케이스 바로가기 | 3단계 매핑 + 중복 판정 근거 | **새 기록 필요**(3단계) | 3 |
| D10 | 온톨로지 진화 | **사람 승인형 온톨로지 자가 진화** | 제안 상태별 수(제안·수락·반영·거절), 버전 타임라인, 반영 전후 지표 변화 | `ontology_proposal`·`ontology_proposal_decision`, `/ontology/versions`, D2 | 대부분 가능 | 4(CR-003) |
| D11 | 에이전트 | **검토 에이전트 일치율** | 에이전트 판정과 담당자 첫 결정의 일치율, 심각한 불일치 건(D31 운영 기준 판단용) | `registry agent report`의 집계 | 가능(CLI 집계를 API로) | 4 |
| D12 | 에이전트 | **자기 교정 루프 성과** | 재추출 시도 수와, 재추출 뒤 검증 이슈가 사라진 비율 | 재추출 기록(extract retry) | 일부 새 기록 필요 | 4 |

### 13.3 화면 구성(초안)
- **상단 요약 카드 4개**: 오늘·이번 주 처리 건수(D3), 자동 등록률(D4), 사람 검토 비율(D4), 중복 의심 건수(D5).
- **탭 1 '운영'**: D3~D7. 기간·협력사·클래스 필터. 모든 숫자는 클릭하면 해당 검토 건 목록(`/review?…`)으로 간다.
- **탭 2 '온톨로지 효과'**: D1·D2·D10. 발표·보고용으로 실험 이름, 모델, 온톨로지 버전, 커밋을 카드 아래에 함께 표시한다.
- **탭 3 '근거·에이전트'**: D8·D9·D11·D12. 2~4단계가 진행되면 채운다.

### 13.4 추천 순서
1. **D1(구성 비교)**: 1단계 결과표가 나오면 바로 만든다. 6.2절 첫 완료 조건을 화면으로 보여 준다.
2. **D3~D6(운영 현황·품질)**: 기존 운영 DB만으로 가능하다. 집계 API와 계약만 새로 만든다(계약 변경은 승인 필요).
3. **D10·D11**: 기존 데이터(제안, 에이전트 리포트)로 가능하다.
4. **D8·D9·D12**: 2~4단계에서 기록이 생긴 뒤 만든다.

## 결정 기록(11/09~11/10, 사용자)
- 세 구성 모두 GPT-6 Luna로 돌린다.
- ⓐ·ⓑ의 중복 판정은 LLM에 맡긴다(평가 전용 예외).
- 낡은 `spec-extraction-v0`은 고치지 않고 KAN-113 전용 데이터셋을 새로 만든다.
- 확인 필요: ⓐ에 클래스 코드·속성 키 이름을 주는 범위(7절), 지표 분모(8절), 대시보드 기능의 범위와 순서(13절).
