# CR-011 파이프라인 기본 LLM을 GPT-6.1 Sol에서 GPT-6.1 Terra로 낮춤

- 상태: **기본값 변경 구현 완료(2026-11-02, 브랜치 b3-c11). 확정은 사용자의 smoke 평가 뒤**(아래 '검증 계획')
- 작성: 2026-11-02, b3-c11 세션. 조사: `D:\opms_wt\reviews\model-terra-luna.md`(11/02, 읽기 전용 조사). 결정: 슈퍼바이저 opms-56(11/02)
- 범위: 설정 기본값·예시·주석, 테스트 기대값 1곳(승인된 사양 변경), PRD·DECISIONS 문구. 프롬프트 본문, `versions.lock`, settings 값,
  계약, State, 의존성, gold는 바꾸지 않는다. CLAUDE.md는 슈퍼바이저가 test/temp(9b274e9)에 이미 반영했다

## 배경
사용자 요청(11/02): "LLM 모델을 낮춘다. GPT-6.1 Terra 또는 Luna"(3차 묶음 지침 8번). 조사 후 슈퍼바이저가 고른다.

## 조사 요약(공식 출처, 2026-11-02 조회)

| | GPT-6.1 Sol(이전 기본) | **GPT-6.1 Terra(새 기본)** | GPT-6 Luna(평가 후보) |
|---|---|---|---|
| LangChain 문자열 | `openai:gpt-6.1-sol` | `openai:gpt-6.1-terra` | `openai:gpt-6-luna` |
| 출시(변경 기록) | 2026-09-29 | 2026-10-26 | 2026-09-22 |
| Standard 단가(100만 토큰당) 입력 / 캐시 / 출력 | $2.00 / $0.10 / $10.00 | $1.00 / $0.05 / $5.00 | $0.10 / $0.01 / $0.50 |
| 컨텍스트 / 최대 출력 | 1,050,000 / 128,000 | 같음 | 같음 |
| 추론 강도 | low~xhigh(none·minimal·max는 10/30 실호출에서 400) | none~max, 기본 medium | none~max, 기본 medium |
| temperature | 10/30 실호출에서 0을 400으로 거부 | 10/30 실호출에서 0을 400으로 거부 | 실호출 기록 없음 |
| 구조화 출력(json_schema) | 지원 | 지원 | 지원. Chat Completions의 함수 호출은 none일 때만(우리는 함수 호출을 쓰지 않는다) |

출처: [가격표](https://developers.openai.com/api/docs/pricing),
[gpt-6.1-sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol),
[gpt-6.1-terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra),
[gpt-6-luna](https://developers.openai.com/api/docs/models/gpt-6-luna),
[변경 기록](https://developers.openai.com/api/docs/changelog)(마지막 항목 10/30),
[추론 가이드](https://developers.openai.com/api/docs/guides/reasoning),
[폐기 일정](https://developers.openai.com/api/docs/deprecations)(셋 다 폐기 일정 없음). 모두 2026-11-02 조회.

- **"GPT-6.1 Luna"는 없다.** 가격표·변경 기록에 없고 `models/gpt-6.1-luna`는 404다. 잠긴 openai SDK 3.41.0의 모델 목록에도 없다.
- **코드 경로가 같다.** 잠긴 langchain-openai 1.7.3·openai 3.41.0에서 세 모델 모두 `init_chat_model` → ChatOpenAI, Chat Completions,
  최상위 `reasoning_effort: "low"`, strict json_schema `response_format`으로 같은 payload를 만든다(가짜 키로 오프라인 비교). 의존성을 올릴 필요가 없다.
- **비용(어림).** Sol 실측은 사양서 1건 실행 약 $0.0069(10/30). 같은 토큰 수면 Terra 약 $0.0035, Luna 약 $0.0004. 모델마다 low 강도의
  추론 토큰 수가 달라 실제 값은 smoke 평가로 다시 잰다.
- **품질.** 공식 추출·분류 벤치마크는 없다. 품질은 우리 smoke 평가로만 판단한다.

## 결정

| # | 결정 | 근거 | 대안 |
|---|---|---|---|
| 1 | 기본 LLM을 `openai:gpt-6.1-terra`로 바꾼다 | 단가 1/2, 같은 6.1 세대, low·json_schema 그대로, Chat Completions 경로 같음, 10/30에 이미 실호출 기록이 있다 | GPT-6 Luna: 1/20 단가지만 한 세대 앞 소형 모델. Sol도 spec_06·spec_04에서 어긋나므로 분류가 더 약한 모델은 위험이 크다 |
| 2 | `reasoning_effort: low`, `temperature: null`은 그대로 | Terra도 low를 받고 temperature를 거부한다. `none`은 `LlmSettings` 허용값 변경이라 별도 승인 대상 | none으로 더 줄이기(settings 변경, 이번 범위 밖) |
| 3 | GPT-6 Luna는 평가 후보로만 둔다 | smoke 8건으로는 분류·날조 억제를 믿기 어렵다. smoke 3회가 기준선을 모두 맞춰도 full 분할(30~50건 확장 뒤)에서 다시 본다 | 바로 기본값 |
| 4 | Sol은 비교 기준선으로 남긴다 | 10/30 Step 9 기준선(실험 `openai:gpt-6.1-sol-cm0.3.0-ex0.3.1-rt0.2.0-3f6818b2`)과 나란히 비교한다 | |
| 5 | 프롬프트 본문·version·`versions.lock`은 그대로 | 잠금 검사는 본문 해시만 본다. Terra에 맞춰 프롬프트를 고치게 되면 version 올림과 함께 별도 작업 | |
| 6 | `tests/unit/test_config.py`의 기본값 기대값을 `openai:gpt-6.1-terra`로 바꾼다 | 기본값 사양이 사용자 결정으로 바뀐 것이라 **승인된 사양 변경**이다(테스트를 통과시키려는 수정이 아니다). DECISIONS D23에 근거 | |

## 바꾼 곳

| 파일 | 내용 |
|---|---|
| `src/registry/config.py` | `LLM_MODEL` 기본값 `openai:gpt-6.1-terra`, `LlmSettings.reasoning_effort` 주석(Sol 10/30 거부 기록, Terra·Luna 모델 페이지 11/02) |
| `.env.example` | `LLM_MODEL=openai:gpt-6.1-terra` |
| `tests/unit/test_config.py` | 기본값 기대값(결정 6) |
| `settings.yaml` | `llm.temperature` 주석(Terra·Sol 둘 다 거부). 값은 그대로 |
| `src/registry/llm/client.py` | temperature 주석(Terra·Sol) |
| `docs/PRD.md` | 머리말 'CR-011 변경' 상자, 6번 상자(팀 결정), 1절 범위 표 LLM 행, #runtime 환경 변수 행, 부록 A 머리말, Step 0 `.env.example` 예시와 보고 항목, Step 5 1번 |
| `docs/DECISIONS.md` | D3 갱신, D23 새 행, 모델 사양 확인(Terra·Luna), 단가, Terra 환산과 '실측(11/xx, Terra)' 자리 |

일부러 그대로 둔 것(역사 기록): DECISIONS의 10/30 실측·Step 9 실험 이름·구현 기록의 'Sol' 문장(`openai:gpt-6.1-sol` 실험명 포함), D19 근거 문장.
평가 도구는 이미 실험 이름 앞에 모델을 붙인다(`eval/run_eval.py` `experiment_prefix` = `{LLM_MODEL}-cm…-ex…-rt…`, 메타데이터 `model`)라
Sol·Terra·Luna 실험이 이름으로 구분된다. 바꾸지 않았다. 검토 건마다 모델도 기록된다(`service.py`, `nodes/stage_review.py`).

## 검증 계획(사용자가 키를 넣고 돌린다)

1. 오프라인 회귀(키 불필요, 이 브랜치에서 통과): `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`(gold는 `GoldLLM`이라 모델과 무관)
2. 준비: `.env`에 `OPENAI_API_KEY`·`LANGSMITH_API_KEY`를 넣는다(값은 출력하지 않는다). 로컬 `.env`에 `LLM_MODEL=openai:gpt-6.1-sol` 줄이 있으면
   `openai:gpt-6.1-terra`로 바꾸거나 줄을 지운다. `docker compose up -d neo4j-eval`, `uv run registry eval prepare`
3. Terra smoke 3회(PowerShell. 셸 환경 변수가 `.env`보다 앞선다):
   `$env:PYTHONUTF8 = "1"; $env:LLM_MODEL = "openai:gpt-6.1-terra"; uv run python eval/run_eval.py --split smoke --repetitions 3`
   (최대 72호출, 약 $0.08, 최대 약 $0.21)
4. (선택) Luna smoke 3회: `$env:LLM_MODEL = "openai:gpt-6-luna"`로 같은 명령(약 $0.01). 첫 호출이 400(`response_format`·`reasoning_effort` 거부)이면 탈락
5. LangSmith에서 Sol 기준선 실험 `openai:gpt-6.1-sol-cm0.3.0-ex0.3.1-rt0.2.0-3f6818b2`(10/30)와 나란히 본다: 점수 5종, 호출당 입력·출력·추론 토큰과 비용,
   지연 중앙값·p99, 재추출(`retry_count=1`) 횟수, 실행 전후 `:Part` 수
6. 결과를 DECISIONS D23과 '실측(11/xx, Terra)' 줄에 적는다

합격 기준(Sol 10/30 기준선과 같을 것)

| 항목 | 기준 |
|---|---|
| 오류 | 0건 |
| class_match | 0.875 이상. 어긋나도 spec_06만(D21) |
| prop_accuracy · issue_f1 · duplicate_verdict_accuracy | 1.000 |
| no_fabrication | 0.000 |
| 반복 안정성 | 3회 사이 class_code·presence·ambiguous·인용 원문이 흔들리지 않음 |
| 매핑 경로 | 매핑 점수 0.70 기준으로 경로가 바뀐 사양서 없음(spec_04 경쟁 후보 확인) |
| 지연 | p99가 `request_timeout` 60초보다 한참 아래 |

## 롤백
기준을 못 맞추면 `.env`에 `LLM_MODEL=openai:gpt-6.1-sol`을 넣어 바로 되돌린다(코드 변경 없음). 기본값까지 되돌리려면 `config.py`·`.env.example`·
`test_config.py` 한 줄씩을 되돌리고 원인(사양서·필드)을 DECISIONS D23에 남긴다. 프롬프트 조정은 version 올림과 함께 별도 작업이다.

## 위험·후속
- 실호출 품질 확인 전에 기본값이 바뀐다. 평가 전 실제 문서 처리는 `.env`로 Sol을 고정하면 된다. 검토 건마다 `model`이 기록돼 섞임을 추적할 수 있다
- 진행 중인 검토 건은 State에 모델이 없어 edit·set_class로 다시 추출하면 새 모델로 돈다
- 온톨로지 제안(CR-003)도 같은 모델을 쓴다. 클래스 없는 검토 건 하나로 제안 1건(약 $0.01)을 따로 확인한다
- 확인 못 한 것: Luna + Chat Completions + json_schema + low의 실제 성공 여부, 모델별 low 추론 토큰 양, ChatGPT Pro API 크레딧을 Terra·Luna에 쓸 수 있는지(도움말 403)
- `reasoning_effort: none` 실험은 settings 허용값 변경이라 별도 승인 뒤
