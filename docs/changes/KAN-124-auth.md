# KAN-124 로그인(인증) 설계

- 상태: **팀에 보여 주기 위한 구현(머지 전)**. 팀장이 "일단 만들어 보라"고 했고 규칙 해제·계약·설정 추가는 승인됨(11/10, 장혁 전달)
- 브랜치: `KAN-124-인증-방법-제안` (main 97b984e에서 시작, Draft PR #42) → `KAN-124-인증-DB-저장`(그 위 + main 병합, 11/11.
  발표용으로 줄인 곳을 계속 쓸 수 있게 바꿈: 계정·세션을 운영 DB로, 요청의 reviewer를 선택 칸으로, 시도 횟수 제한 끔. 아래 표는 이 브랜치 기준)
- 바깥 근거: Jira KAN-124 첨부 보고서 'OPMS 인증·보안 도입 방안 비교 검토'의 A안(자체 서버 세션)을 줄인 것

## 한 줄 요약

사이트에 들어오면 로그인 화면이 나오고, 로그인해야 `/api/v1` 전체를 쓸 수 있다.
승인·반려 기록의 검토자 이름은 화면에 입력한 값이 아니라 **로그인한 계정 이름**이다.
새 라이브러리 없음, LangGraph·온톨로지·파싱 코드 변경 없음. 운영 DB에 로그인 표 둘(`auth_account`·`auth_session`, 개정 `0004_auth`)을 더한다.

## 구성

| 무엇 | 어떻게 | 파일 |
|---|---|---|
| 계정 | 운영 백엔드는 **운영 DB 표 `auth_account`**(이름은 대소문자 무시 고유). 데모 백엔드(`REGISTRY_BACKEND=gold`)는 운영 DB가 임시 폴더라 git 밖 JSON 파일(`AUTH_USERS_FILE`, 0600). 고르는 곳은 `context.account_source` 하나이고 서버와 CLI가 같이 쓴다. 공개 가입 없음. `registry auth add-user·passwd·disable·enable·list·import-file` | `auth.py`, `stores/auth_store.py`, `context.py`, `cli_auth.py` |
| 비밀번호 | 표준 라이브러리 `hashlib.scrypt`(N=2^17, r=8, p=1, OWASP 권고). 해시 문자열에 파라미터를 적는다 | `auth.py` |
| 세션 | **운영 DB 표 `auth_session`**(서버를 다시 켜도 로그인 유지). 토큰은 `secrets.token_urlsafe(32)`, 표에는 SHA-256만. 유휴 60분·절대 8시간. 마지막 사용 시각은 60초(`session_touch_seconds`)에 한 번만 쓴다(요청마다 쓰기 잠금을 잡지 않게, 유휴 만료가 최대 1분 일찍 걸릴 수 있다). 계정 하나의 세션은 20개(`max_sessions_per_account`)까지, 넘으면 그 계정의 가장 오래 쓰지 않은 것부터 지운다(다른 계정은 밀어내지 못한다). 비밀번호를 바꾸거나 계정을 끄면 CLI가 그 계정의 세션을 지우고, 해시 지문 검사도 끊는다. 같은 브라우저가 다시 로그인하면 예전 세션을 지운다. 만료된 세션은 다음 로그인 때 지운다 | `stores/auth_store.py`, `routes_auth.py` |
| 쿠키 | HTTPS 요청이면 `__Host-opms_session` + Secure, HTTP 요청이면 `opms_session`(Secure 없음, 11/11 HTTP 배포 대비). 둘 다 HttpOnly, SameSite=Strict, Path=/. 이름이 달라 HTTP 쿠키는 HTTPS 요청에서 읽지 않는다. 설정 스위치 없음 | `api/auth_guard.py`(session_cookie), `api/routes_auth.py` |
| CSRF | 따로 토큰을 두지 않는다. SameSite=Strict + 기존 요청 출처 검사(BUG-006, `api/guards.py`) | — |
| 시도 제한 | **꺼 둠(11/11 사용자 결정)**: 같은 와이파이의 한 사람이 일부러 틀려 모두의 새 로그인을 막는 일을 없앤다. 장치(해시 계산 전 확인, (이름, 주소)·이름 전체·주소 전체 세 키)는 남기고 값만 100만 회로 둬 닿지 않는다. 다시 켜려면 settings 값을 예전(5·50·30, 10분)으로. 동시 로그인 계산 2개(넘으면 429, 기다리지 않음)와 로그인 본문 4KB는 그대로 | `auth.py`, `routes_auth.py`, settings |
| 보호 범위 | 본문을 읽기 전 미들웨어(`LoginRequiredMiddleware`) + `/api/v1` 라우터 의존성(`require_user`) 이중. 새 경로도 저절로. `/api/health`·`/api/auth/login`만 공개. `/api/` 응답은 `Cache-Control: no-store` | `api/app.py`, `api/auth_guard.py` |
| 검토자 이름 | 본문에 `reviewer`가 있는 9개 경로 모두 `bind_reviewer`로 로그인 이름으로 바꾼다. 요청의 `reviewer`는 **선택 칸**(보내지 않아도 되고 보내도 무시, 스키마에 deprecated 표시. 웹이 보내지 않게 고치는 것은 다음 단계) | 라우트 5곳, `contracts.py` |
| 역할 | admin·reviewer. 온톨로지 제안 판단(A-35)만 admin(아니면 403 `FORBIDDEN_ROLE`) | `routes_proposal_review.py` |
| 배포 주소 | `PUBLIC_HOST` 환경 변수를 Host 허용 목록에 더한다(settings.yaml은 개발·배포 공용) | `config.py`, `guards.py` |
| 웹 | `AuthGate`가 앱 전체를 감싼다. 401이면 로그인 화면, 로그아웃·만료 때 챗봇 대화·예전 이름을 지운다. 검토자 칸은 로그인 이름(읽기 전용). 왼쪽 아래 사용자 카드도 로그인 이름·역할 | `web/src/components/auth/*`, `client.ts`, `reviewerName.ts` |
| 배포 | Nginx(HTTPS) → 127.0.0.1:8000, `--proxy-headers`. **서버에서 검증하지 않음** | `deploy/` |

## API(계약 버전 5 유지, 모델만 추가)

| 경로 | 응답 |
|---|---|
| `POST /api/auth/login` `LoginIn{username, password}` | 200 `MeView{username, role}` + 쿠키. 401 `LOGIN_FAILED`(틀림·없음·꺼짐을 구분하지 않는다), 429 `LOGIN_THROTTLED`(Retry-After) |
| `GET /api/auth/me` | 200 `MeView`, 401 `UNAUTHENTICATED` |
| `POST /api/auth/logout` | 204(로그인 안 했어도) |
| `/api/v1/*` | 로그인 없으면 401 `UNAUTHENTICATED` |

## 테스트

- 기존 테스트는 고치지 않았다. `tests/conftest.py`의 세션 픽스처가 로그인 확인을 TEST_USER(admin)로, 이름 고정을 '본문 그대로'로
  바꿔 끼운다(BUG-006 `_test_client_host`와 같은 방식, 운영 코드에 테스트 분기 없음).
  그래서 기존 테스트 수천 개가 통과한다는 것은 **로그인이 기존 기능을 깨지 않았다**는 뜻이고, 로그인 자체를 검증하는 것은 아래 두 파일뿐이다.
- `tests/unit/test_auth_core.py`: 해시, 계정 원천 둘(운영 DB·파일)로 같은 시험, 세션(만료·touch 간격·재시작 뒤 유지·계정별 상한·토큰 해시만 저장), 계정 파일 → DB 옮기기, 시도 제한(가짜 시계)
- `tests/unit/test_auth_api.py`: 모든 `/api/v1` 경로 401(라우트 목록에서 뽑음), 쿠키 속성, 실패 응답 동일, 429, 로그아웃 뒤 쿠키 재사용 거부,
  admin 전용, **reviewer를 받는 모든 경로가 이름 고정을 거침**(남의 이름을 보내도·보내지 않아도, 새 경로가 빠뜨리면 실패), 요청 reviewer가 선택·deprecated, Nginx 뒤 HTTPS에서 쓰기 통과
- `web/src/test/auth.test.tsx`: 로그인 화면, 401 → 로그인, 로그아웃, 이름 고정, 왼쪽 아래 사용자 카드

## 보안 점검(11/10)

구현 뒤 공격자 입장에서 다시 보고, 테스트 클라이언트와 실제 uvicorn(데모 백엔드)에 직접 요청을 보내 확인했다.

| 발견 | 위험 | 조치 |
|---|---|---|
| FastAPI가 본문(JSON·업로드)을 의존성보다 먼저 읽는다. 로그인 없는 업로드도 끝까지 받아 임시 파일로 쓴 뒤 401이었다(실험: multipart 파싱 1회) | 로그인 없이 최대 52MB 요청을 반복해 디스크·CPU를 쓴다 | 본문을 읽기 전 미들웨어. 실제 서버에서 5MB 업로드가 1ms에 401 |
| 이름 하나를 어디서든 5번 틀리면 잠겼다 | 관리자 이름을 아는 사람이 일부러 틀려 발표 중 관리자를 내쫓는다 | (이름, 주소)로 잠그고 이름 전체는 50회. **줄였을 뿐 막지는 못했다**: 주소 하나로는 5번에서 멈추지만, 서로 다른 주소 10곳에서 5번씩이면 그 이름이 어디서나 10분 잠긴다(11/10 재평가에서 재현) |
| 잠긴 시도도 로그인 계산 자리(2개)를 먼저 잡았다 | 잠긴 공격자가 정상 로그인을 429로 막는다 | 잠금 확인을 자리 잡기 전에 |
| 로그인 본문 상한이 기본 1MB | 로그인 없이 큰 JSON | 4KB |
| API 응답에 캐시 지시가 없었다 | 여럿이 쓰는 PC에서 로그아웃 뒤 캐시에 데이터 | `/api/` 응답 `no-store` |
| 계정 파일 변경 감지가 (mtime, 크기)뿐 | 비밀번호를 바꿔 크기가 같으면 놓칠 수 있다 | inode도 본다(교체 쓰기라 늘 바뀐다) |

확인만 하고 그대로 둔 것:
- `/docs`·`/openapi.json`은 앱에서 열려 있다. Nginx가 `/api/`만 넘기므로 밖에서는 열리지 않는다(API는 127.0.0.1에만 묶는다)
- 같은 서버 안의 프로세스는 127.0.0.1에서 `X-Forwarded-For`를 꾸며 (이름, 주소) 잠금을 피할 수 있다. 밖에서는 Nginx가 덮어쓴다.
  이름 전체 50회 제한은 주소와 상관없이 걸린다. `--forwarded-allow-ips`를 `*`로 두면 안 된다
- (11/11 시도 제한을 꺼서 아래 문제는 없어졌다) 계정 잠금 자체는 남는다: 한 주소에서 이름을 바꿔 가며 30번이면 그 주소가 10분 잠긴다(회사망 공용 주소면 같은 회사 사람도).
  실수가 아니라 **일부러** 하면 같은 와이파이의 한 사람이 그 와이파이의 새 로그인을 모두 막을 수 있다(11/10 재평가에서 재현).
  이미 로그인한 세션은 끊기지 않으므로 발표 PC는 미리 로그인해 둔다(deploy/README.md '발표 당일'). 상한·방식을 바꾸는 것은 팀 결정으로 남긴다
- (11/11 바꿈) HTTP로도 로그인된다: 요청이 HTTP면 Secure 없는 쿠키를 준다. 교육 팀플이라 HTTP로 배포할 가능성이 높다는 사용자 결정이다.
  HTTP에서는 비밀번호·토큰이 평문이므로 공개 서버는 되도록 HTTPS로 연다(deploy/README.md 'HTTP로 배포할 때'). 실제 Chrome에서 비보안 출처(isSecureContext=false)로 로그인·새로 고침 유지를 확인했다
- CSP 머리는 넣지 않았다(Google Fonts 등 기존 화면 호환 확인 필요)

실제 서버(uvicorn, 데모 백엔드)에서 확인한 것: 로그인 없이 401, 틀린 비밀번호와 없는 계정이 같은 응답, 쿠키 속성,
Nginx 뒤처럼 `X-Forwarded-Proto: https`면 쓰기 통과·빠지면 403 `FORBIDDEN_ORIGIN`, reviewer의 제안 판단 403, 로그아웃 뒤 같은 쿠키 401,
같은 주소 5회 실패 뒤 429, 서버 로그에 비밀번호 없음.

## 하지 않은 것

회원가입, 비밀번호 찾기, 2단계 인증, JWT, CSRF 토큰, 여러 프로세스에 걸친 시도 제한(지금은 메모리), 업로드한 사람 기록(운영 DB 스키마 변경 필요),
제안 그래프의 판단 단추를 역할에 따라 숨기기(지금은 reviewer가 누르면 서버가 403. 서버 값 `decision.allowed`에 역할을 넣으려면 계약 변경)

## 진행 상황(인수인계)

- 11/10: 백엔드·웹·배포 문서 구현, 보안 점검과 수정(위 표), 테스트 통과(백엔드 6,022·부하 6·웹 564)
- 11/10: 실제 모드(실제 PostgreSQL·Neo4j·LLM)로 띄워 브라우저(Chrome)로 로그인·검토 화면·만료 화면을 확인하고 스크린샷을 찍었다
- 11/10: 최신 main(KAN-121) 위로 옮겨 Draft PR로 올렸다(팀 검토용, 머지 전)
- 11/10 밤: 보안 재평가 뒤 보완 셋을 마쳤다. ① 다시 로그인하면 같은 브라우저의 예전 세션을 서버에서 지운다(테스트 2개)
  ② deploy/README.md에 '발표 당일'(발표 PC 미리 로그인, 공인 주소 단위 잠금). CSP는 로그인 범위 밖이라 이 PR에 넣지 않는다
  ③ 이 문서의 표현 바로잡기(관리자 잠금은 주소 10개면 걸린다, 기존 테스트는 로그인을 바꿔 끼운 채 돈다). PR 본문도 같은 내용으로 고친다
- 팀이 정할 것(재평가에서 나옴): 잠금 상한·방식(settings `auth`의 30·50회) → 11/11 사용자 결정으로 시도 횟수 제한을 껐다(값 100만, 브랜치 `KAN-124-인증-DB-저장`)
- 남은 일: 팀 결정에 따라 PRD 웹 API 절(#web-api)에 로그인 API·검토자 이름 설명 반영, DECISIONS T7 갱신(제안만), 왼쪽 아래 고정 프로필 카드('검토자 · PLM 사양검증팀') 정리, 서버가 생기면 deploy/README.md '확인' 목록
- 11/11 새벽(브랜치 `KAN-124-인증-DB-저장`, worktree `/Users/user/hanwha/opms-kan124-auth-db`): 사용자 요청으로 '발표용으로 줄인 곳'을
  계속 쓸 수 있게 바꾼 별도 브랜치. PR #42 위 + main 병합(KAN-118). push까지 했고 PR은 만들지 않았다(팀장 재승인 전).
  ① 계정·세션을 운영 DB 표로(개정 0004_auth, 데모 백엔드는 계정 파일 유지) ② 계정 파일 → DB `registry auth import-file`
  ③ 세션은 재시작해도 유지, 계정별 상한 20, 마지막 사용 시각은 60초에 한 번 쓰기 ④ 요청 본문 `reviewer`를 선택·deprecated로(보내면 형식 검사는 그대로,
  웹은 아직 보낸다) ⑤ 왼쪽 아래 사용자 카드에 로그인 사용자. 시험: 백엔드 단위·PostgreSQL·부하·웹 전부 통과(수치는 커밋 메시지·보고)
  - 기대값을 바꾼 시험 하나: `test_contracts_multi_candidate.py::test_split_decision_in_limits_are_in_the_schema`가 SplitDecisionIn의
    reviewer를 '필수'로 단언하던 것을 '선택·deprecated'로(이번 계약 변경 자체). 등록부에 더한 것 둘: test_ops_concurrency의 OPS_DB_FILES,
    test_schema_pg의 REVISIONS(개정 목록) — 둘 다 "새 파일·개정을 더하면 함께 고친다"는 목록
  - **막힌 것**: CLAUDE.md '하지 말 것'의 인증 문장("계정·세션을 운영 DB에 두지 않고")은 에이전트 권한으로 고치지 못했다. 재승인 때 사람이 고친다
  - 다음 단계: 웹이 reviewer를 보내지 않게 정리(이름 입력 코드 삭제), 역할에 맞춘 판단 단추(계약 변경)
- 11/11 오전: 사용자 결정으로 시도 횟수 제한을 껐다(settings `max_failures_*` 100만). 잠금 동작 시험은 예전 값(5·50·30)을 시험 설정으로 넣어 그대로 보고,
  운영 값으로 60번 틀려도 잠기지 않음을 새 시험이 본다. 기대값을 바꾼 시험: `test_operating_values_follow_owasp_scrypt_and_cookie_prefix`의
  '주소 상한 > 이름 상한'을 '세 상한 모두 닿을 수 없음'으로. 브랜치 이름을 `KAN-124-인증-DB-저장`으로 바꿨다
- 11/11 오후: HTTP 배포 대비. 쿠키를 요청 scheme으로 고른다(HTTPS `__Host-`+Secure, HTTP 접두사 없음). 설정·계약 변경 없음.
  시험 2개(HTTP 로그인 유지, HTTP·HTTPS 쿠키가 섞이지 않음). 같은 변경을 PR #42 브랜치에도 넣는다. 배포 때 할 일은 `PUBLIC_HOST` 한 줄
- 로컬에서 띄우기(데모 백엔드): `REGISTRY_BACKEND=gold uv run registry auth add-user 이름 --role admin`(데모는 계정 파일에 쓴다)
  → `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1`
  → `pnpm --dir web dev` → http://localhost:5173 (개발 PC는 HTTP라 Secure 없는 `opms_session` 쿠키를 쓴다. Vite가 localhost에만 열려 127.0.0.1:5173으로는 닿지 않는다)
- 실제 모드(운영 DB): 서버·CLI를 끄고 `uv run registry migrate schema`로 확인 → `--apply`(개정 0004_auth) →
  계정 파일을 쓰던 곳이면 `uv run registry auth import-file`로 확인 → `--apply`(해시를 그대로 옮겨 비밀번호가 같다), 아니면 `registry auth add-user`.
  SQLite 운영 DB 파일은 서버·CLI가 열 때 표를 만든다(지금까지의 새 표와 같다)
