# 공개 시연 배포(KAN-124)

EC2 한 대에 Nginx(HTTPS) → FastAPI(127.0.0.1:8000) → PostgreSQL·Neo4j(127.0.0.1)로 올리는 절차다.
설계와 이유는 `docs/changes/KAN-124-auth.md`.

## HTTP로 배포할 때(HTTPS 없이)

HTTPS 없이 `http://서버IP`로 열어도 로그인이 된다(11/11). 서버가 요청이 HTTP인지 HTTPS인지 보고 쿠키를 알아서 고른다:
HTTPS면 `__Host-opms_session`(Secure), HTTP면 `opms_session`(Secure 없음). 따로 켤 설정은 없다.

- **할 일은 하나**: `.env`에 `PUBLIC_HOST=서버IP`(또는 도메인, 포트·`http://` 없이). 없으면 요청 출처 검사(BUG-006)가 모르는 주소라며
  400 `INVALID_HOST`로 막는다. 잘못 적으면(포트를 붙이는 등) 서버가 시작할 때 바로 알려 준다
- 이 경우 아래 '순서'의 2(인증서)·7(Nginx)은 건너뛰고 uvicorn을 `--host 0.0.0.0`으로 띄우거나 Nginx를 HTTP로만 둔다.
  보안 그룹은 쓰는 포트만 연다(DB 포트는 열지 않는다)
- **주의**: HTTP는 암호화가 없다. 같은 네트워크에서 비밀번호와 로그인 토큰을 엿볼 수 있고, 토큰을 훔치면 그 사람으로 승인·반려할 수 있다.
  시연용 계정에는 다른 곳에서 쓰는 비밀번호를 쓰지 않고, 시연이 끝나면 `registry auth disable`로 끈다

## 검증 상태

- **서버에서 검증하지 않았다.** 11/10 기준 시연 서버가 없다. 아래 순서와 `nginx.conf.example`은 설계에 맞춰 쓴 것이다.
- 서버 없이 확인한 것: Nginx 뒤처럼 `X-Forwarded-Proto: https`를 붙인 쓰기 요청이 요청 출처 검사를 통과하고,
  머리가 빠지면 403이 나는 것(`tests/unit/test_auth_api.py::test_writes_pass_the_origin_check_behind_an_https_proxy`).
## 순서

1. **보안 그룹**: 들어오는 것은 443·80(인증서 발급과 HTTPS로 보내기)만 연다. 22(SSH)는 관리자 주소만.
   8000·5432·7474·7687·7688은 열지 않는다(docker-compose가 127.0.0.1에만 묶는다).
2. **인증서**: 도메인이 있으면 certbot `--webroot -w /var/www/certbot -d 도메인`. 도메인이 없으면 Let's Encrypt IP 인증서
   (2026-01부터 일반 제공, 유효 약 6일이라 갱신 후크가 필요하다). HTTPS가 안 되면 위 'HTTP로 배포할 때'의 주의를 확인한 뒤 HTTP로 연다.
3. **웹 빌드**: `pnpm --dir web install && pnpm --dir web build --base=/` 후 `web/dist`를 `/srv/opms/web/dist`로.
   `vite.config.ts`의 `base: './'`(미리보기 단일 HTML용)는 `/review/…` 같은 깊은 주소에서 자산 경로가 깨지므로 배포는 `--base=/`로 빌드한다.
4. **환경 변수**(`.env`, 커밋하지 않는다): 평소 값에 더해 `PUBLIC_HOST=도메인`(포트 없이). 계정 파일 위치를 바꾸려면 `AUTH_USERS_FILE`.
   `AUTH_DISABLED`(개발 PC 전용 로그인 끄기)는 넣지 않는다. `PUBLIC_HOST`와 함께 있으면 서버가 시작하지 않는다.
5. **계정**: `uv run registry auth add-user 이름 --role admin` (비밀번호 12자 이상, 화면에 보이지 않게 두 번).
   검토자는 `--role reviewer`(기본). 끄기 `disable`, 비밀번호 바꾸기 `passwd`, 목록 `list`. 서버를 켠 채로 써도 된다.
6. **API**: `uv run uvicorn registry.api.app:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1`
   (workers는 1. 세션이 서버 메모리에 있다). 재시작하면 모두 다시 로그인한다.
   `--forwarded-allow-ips`는 Nginx 주소(127.0.0.1)만 둔다. `*`로 두면 누구나 `X-Forwarded-For`를 꾸며 로그인 잠금을 피한다.
7. **Nginx**: `nginx.conf.example`을 고쳐 넣고 `nginx -t && systemctl reload nginx`.

## 확인(서버를 띄운 뒤, 회사망 PC에서)

- `http://도메인`이 `https://`로 넘어가고 인증서 경고가 없다
- 로그인하지 않고 `https://도메인/api/v1/documents`가 401 `UNAUTHENTICATED`
- `https://도메인/docs`·`/openapi.json`이 API 문서를 보이지 않는다(웹 화면으로 떨어진다)
- `http://공인IP:8000`, `:7474`에 닿지 않는다
- 로그인 → 업로드 → 처리 → 검토 → 승인 → 원본 내려받기 → 로그아웃 → 뒤로 가기로 열리지 않음
- 검토자(reviewer) 계정으로 온톨로지 제안 판단이 403 `FORBIDDEN_ROLE`
- 같은 PC에서 같은 아이디로 비밀번호를 5번 틀리면 그 PC에서 10분 동안 429 `LOGIN_THROTTLED`.
  잠금은 PC가 아니라 **공인 주소** 단위다. 회사망·학원 와이파이처럼 주소를 같이 쓰는 PC는 함께 잠기고,
  다른 주소(예: 휴대폰 데이터)에서는 로그인된다

## 발표 당일

- **발표 PC는 시작 전에 로그인해 둔다.** 로그인한 세션은 시도 제한에 걸리지 않는다(유휴 60분·절대 8시간 안에서).
  반대로 새 로그인은 막힐 수 있다: 같은 공인 주소(같은 와이파이)에서 누구든 30번 틀리면 그 주소의 새 로그인이 10분 동안 모두 429이고,
  서로 다른 주소 10곳에서 한 아이디로 5번씩 틀리면 그 아이디는 어디서나 10분 동안 잠긴다(settings `auth`의 30·50회)
- 발표 중 60분 넘게 화면을 두면 유휴 만료로 로그인 화면이 나온다. 쉬는 시간 뒤에는 새로 고쳐 확인한다
- 막혔을 때: 휴대폰 데이터 등 다른 주소에서 로그인하거나 10분 기다린다. 서버를 재시작하면 잠금이 풀리지만 모든 세션도 끊긴다

## 끝난 뒤

시연이 끝나면 계정을 `disable`하고 보안 그룹의 443·80을 닫는다. 과금 리소스(EC2, 탄력적 IP)를 정리한다.
