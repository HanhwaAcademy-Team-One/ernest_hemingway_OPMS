# KAN-124 로그인(인증) 설계

- 상태: **팀에 보여 주기 위한 구현(머지 전)**. 팀장이 "일단 만들어 보라"고 했고 규칙 해제·계약·설정 추가는 승인됨(11/10, 장혁 전달)
- 브랜치: `KAN-124-인증-방법-제안` (main 97b984e에서 시작)
- 바깥 근거: Jira KAN-124 첨부 보고서 'OPMS 인증·보안 도입 방안 비교 검토'의 A안(자체 서버 세션)을 줄인 것

## 한 줄 요약

사이트에 들어오면 로그인 화면이 나오고, 로그인해야 `/api/v1` 전체를 쓸 수 있다.
승인·반려 기록의 검토자 이름은 화면에 입력한 값이 아니라 **로그인한 계정 이름**이다.
새 라이브러리 없음, 운영 DB 표 변경 없음, LangGraph·온톨로지·파싱 코드 변경 없음.

## 구성

| 무엇 | 어떻게 | 파일 |
|---|---|---|
| 계정 | git 밖 JSON 파일(`AUTH_USERS_FILE`, 기본 `data/auth/users.json`, 0600). 공개 가입 없음. `registry auth add-user·passwd·disable·enable·list` | `src/registry/auth.py`, `src/registry/cli_auth.py` |
| 비밀번호 | 표준 라이브러리 `hashlib.scrypt`(N=2^17, r=8, p=1, OWASP 권고). 해시 문자열에 파라미터를 적는다 | `auth.py` |
| 세션 | 서버 메모리(uvicorn workers 1 전제). 토큰은 `secrets.token_urlsafe(32)`, 서버는 SHA-256만. 유휴 60분·절대 8시간. 비밀번호를 바꾸거나 계정을 끄면 기존 세션이 다음 요청에서 끊긴다. 같은 브라우저가 다시 로그인하면 예전 세션을 지운다 | `auth.py`, `routes_auth.py` |
| 쿠키 | `__Host-opms_session`, HttpOnly, Secure, SameSite=Strict, Path=/ | `api/routes_auth.py` |
| CSRF | 따로 토큰을 두지 않는다. SameSite=Strict + 기존 요청 출처 검사(BUG-006, `api/guards.py`) | — |
| 시도 제한 | 해시 계산·게이트 **전에** 건다. (이름, 주소)별 5회, 이름 전체 50회, 주소별 30회(모두 10분). 동시 로그인 계산 2개. 로그인 본문 4KB | `auth.py`, `routes_auth.py`, settings |
| 보호 범위 | 본문을 읽기 전 미들웨어(`LoginRequiredMiddleware`) + `/api/v1` 라우터 의존성(`require_user`) 이중. 새 경로도 저절로. `/api/health`·`/api/auth/login`만 공개. `/api/` 응답은 `Cache-Control: no-store` | `api/app.py`, `api/auth_guard.py` |
| 검토자 이름 | 본문에 `reviewer`가 있는 9개 경로 모두 `bind_reviewer`로 로그인 이름으로 바꾼다(계약 필드는 그대로) | 라우트 5곳 |
| 역할 | admin·reviewer. 온톨로지 제안 판단(A-35)만 admin(아니면 403 `FORBIDDEN_ROLE`) | `routes_proposal_review.py` |
| 배포 주소 | `PUBLIC_HOST` 환경 변수를 Host 허용 목록에 더한다(settings.yaml은 개발·배포 공용) | `config.py`, `guards.py` |
| 웹 | `AuthGate`가 앱 전체를 감싼다. 401이면 로그인 화면, 로그아웃·만료 때 챗봇 대화·예전 이름을 지운다. 검토자 칸은 로그인 이름(읽기 전용) | `web/src/components/auth/*`, `client.ts`, `reviewerName.ts` |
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
- `tests/unit/test_auth_core.py`: 해시, 계정 파일, 만료, 시도 제한(가짜 시계)
- `tests/unit/test_auth_api.py`: 모든 `/api/v1` 경로 401(라우트 목록에서 뽑음), 쿠키 속성, 실패 응답 동일, 429, 로그아웃 뒤 쿠키 재사용 거부,
  admin 전용, **reviewer를 받는 모든 경로가 이름 고정을 거침**(새 경로가 빠뜨리면 실패), Nginx 뒤 HTTPS에서 쓰기 통과
- `web/src/test/auth.test.tsx`: 로그인 화면, 401 → 로그인, 로그아웃, 이름 고정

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
- 계정 잠금 자체는 남는다: 한 주소에서 이름을 바꿔 가며 30번이면 그 주소가 10분 잠긴다(회사망 공용 주소면 같은 회사 사람도).
  실수가 아니라 **일부러** 하면 같은 와이파이의 한 사람이 그 와이파이의 새 로그인을 모두 막을 수 있다(11/10 재평가에서 재현).
  이미 로그인한 세션은 끊기지 않으므로 발표 PC는 미리 로그인해 둔다(deploy/README.md '발표 당일'). 상한·방식을 바꾸는 것은 팀 결정으로 남긴다
- 로그인 화면은 HTTPS가 전제다. HTTP로 공개하지 않는다(쿠키가 Secure라 HTTP에서는 로그인이 유지되지 않는다)
- CSP 머리는 넣지 않았다(Google Fonts 등 기존 화면 호환 확인 필요)

실제 서버(uvicorn, 데모 백엔드)에서 확인한 것: 로그인 없이 401, 틀린 비밀번호와 없는 계정이 같은 응답, 쿠키 속성,
Nginx 뒤처럼 `X-Forwarded-Proto: https`면 쓰기 통과·빠지면 403 `FORBIDDEN_ORIGIN`, reviewer의 제안 판단 403, 로그아웃 뒤 같은 쿠키 401,
같은 주소 5회 실패 뒤 429, 서버 로그에 비밀번호 없음.

## 하지 않은 것

회원가입, 비밀번호 찾기, 2단계 인증, JWT, DB 세션, CSRF 토큰, 업로드한 사람 기록(운영 DB 스키마 변경 필요),
제안 그래프의 판단 단추를 역할에 따라 숨기기(지금은 reviewer가 누르면 서버가 403. 서버 값 `decision.allowed`에 역할을 넣으려면 계약 변경)

## 진행 상황(인수인계)

- 11/10: 백엔드·웹·배포 문서 구현, 보안 점검과 수정(위 표), 테스트 통과(백엔드 6,022·부하 6·웹 564)
- 11/10: 실제 모드(실제 PostgreSQL·Neo4j·LLM)로 띄워 브라우저(Chrome)로 로그인·검토 화면·만료 화면을 확인하고 스크린샷을 찍었다
- 11/10: 최신 main(KAN-121) 위로 옮겨 Draft PR로 올렸다(팀 검토용, 머지 전)
- 11/10 밤: 보안 재평가 뒤 보완 셋을 마쳤다. ① 다시 로그인하면 같은 브라우저의 예전 세션을 서버에서 지운다(테스트 2개)
  ② deploy/README.md에 '발표 당일'(발표 PC 미리 로그인, 공인 주소 단위 잠금). CSP는 로그인 범위 밖이라 이 PR에 넣지 않는다
  ③ 이 문서의 표현 바로잡기(관리자 잠금은 주소 10개면 걸린다, 기존 테스트는 로그인을 바꿔 끼운 채 돈다). PR 본문도 같은 내용으로 고친다
- 팀이 정할 것(재평가에서 나옴): 잠금 상한·방식(settings `auth`의 30·50회. 공용 와이파이 한 명이 새 로그인을 막는 것과 주소 10개로 관리자를 잠그는 것 사이의 맞바꿈)
- 남은 일: 팀 결정에 따라 PRD 웹 API 절(#web-api)에 로그인 API·검토자 이름 설명 반영, DECISIONS T7 갱신(제안만), 왼쪽 아래 고정 프로필 카드('검토자 · PLM 사양검증팀') 정리, 서버가 생기면 deploy/README.md '확인' 목록
- 11/11 새벽(진행 중, 브랜치 `KAN-124-인증-정석-구현`, worktree `/Users/user/hanwha/opms-kan124-auth-db`): 사용자 요청으로
  '발표용으로 줄인 곳'을 정석으로 바꾸는 별도 브랜치. PR #42(`KAN-124-인증-방법-제안`) 위 + main 병합(KAN-118). push까지, PR은 만들지 않음.
  계획: ① 계정을 운영 DB 표(`auth_account`)로(데모 백엔드는 운영 DB가 임시라 계정 파일 유지) ② 세션을 운영 DB 표(`auth_session`)로
  (재시작해도 로그인 유지, 계정별 세션 상한) ③ Alembic 0004 ④ 계정 파일 → DB 옮기기 명령 ⑤ 요청 본문 `reviewer`를 선택·무시(deprecated)로,
  웹은 보내지 않음 ⑥ 왼쪽 아래 프로필 카드에 로그인 사용자. 시도 제한은 메모리 그대로(프로세스 하나 전제)
- 로컬에서 띄우기: `uv run registry auth add-user 이름 --role admin` → `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1`
  → `pnpm --dir web dev` → http://localhost:5173 (Chrome·Firefox는 localhost의 Secure 쿠키를 받는다. Safari는 확인 필요)
