# 공개 시연 배포(KAN-124)

EC2 한 대에 Nginx(HTTPS) → FastAPI(127.0.0.1:8000) → PostgreSQL·Neo4j(127.0.0.1)로 올리는 절차다.
설계와 이유는 `docs/changes/KAN-124-auth.md`.

## HTTP로 배포할 때(HTTPS 없이)

HTTPS 없이 `http://서버IP`로 열어도 로그인이 된다(11/11). 서버가 요청이 HTTP인지 HTTPS인지 보고 쿠키를 알아서 고른다:
HTTPS면 `__Host-opms_session`(Secure), HTTP면 `opms_session`(Secure 없음). 따로 켤 설정은 없다.

- **할 일은 하나**: `.env`에 `PUBLIC_HOST=서버IP`(또는 도메인, 포트·`http://` 없이). 없으면 요청 출처 검사(BUG-006)가 모르는 주소라며
  400 `INVALID_HOST`로 막는다. 잘못 적으면(포트를 붙이는 등) 서버가 시작할 때 바로 알려 준다
- 이 경우 아래 '순서'의 2(인증서)는 건너뛰고 Nginx를 HTTP로만 둔다(`nginx.conf.example`의 443 블록 내용을 80으로 옮긴다).
  보안 그룹은 쓰는 포트만 연다(DB 포트는 열지 않는다)
- **화면과 API는 Nginx 한 주소로 내보낸다. Vite 개발 서버(`pnpm dev --host`)로 공개하지 않는다.** Vite 프록시는 Host를
  `127.0.0.1:8000`으로 바꿔 보내므로 브라우저의 Origin(`http://서버IP:5173`)과 어긋나 로그인(POST)부터 403 `FORBIDDEN_ORIGIN`이다
  (11/11 확인). uvicorn만 `--host 0.0.0.0`으로 띄우면 API만 열리고 화면은 나오지 않는다
- Nginx는 Host를 **포트째** 넘긴다(`proxy_set_header Host $http_host;`). `$host`는 포트를 떼므로 80이 아닌 포트(예: 8080)로 열면
  같은 이유로 쓰기가 모두 403이다(11/11 확인: `Host: 서버IP` + `Origin: http://서버IP:8080` → 403, `Host: 서버IP:8080` → 200)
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
   **개발 PC의 `.env`를 서버로 그대로 복사하지 않는다**(그 안에 `AUTH_DISABLED=1`이 있을 수 있다). 서버를 띄운 뒤 시작 로그에
   "로그인을 껐다"가 없는지, 로그인하지 않은 브라우저에서 로그인 화면이 나오는지 본다.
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
- 비밀번호를 여러 번 틀려도 잠기지 않는다(settings `auth.lockout_enabled: false`, 11/11). 그래서 계정 비밀번호는 무작위로 만든다
  (예: `uv run python -c "import secrets; print(secrets.token_urlsafe(12))"`)

## 발표 당일

- **발표 PC는 시작 전에 로그인해 두고, 발표 중에는 서버를 다시 켜지 않는다**(유휴 60분·절대 8시간 안에서 유지, 다시 켜면 모두 다시 로그인).
  로그인 시도 잠금은 꺼져 있어 비밀번호를 틀리는 것만으로는 아무도 잠기지 않는다. 다만 누군가 로그인 요청을 **계속 쏟아부으면**
  동시 계산 자리 2개가 늘 차서 그동안 새 로그인이 429로 밀린다(11/11 확인: 연결 6개로 쏟는 동안 맞는 비밀번호 20번이 모두 429).
  이미 로그인한 화면은 영향이 없다
  HTTP라 같은 와이파이에서 엿볼 수 있으므로 발표 PC는 되도록 휴대폰 핫스팟으로 접속한다
- 발표 중 60분 넘게 화면을 두면 유휴 만료로 로그인 화면이 나온다. 쉬는 시간 뒤에는 새로 고쳐 확인한다
- 로그인 요청이 몰려 "잠시 뒤 다시 시도"(429)가 나오면 몇 초 뒤 다시 누른다(동시 로그인 계산 2개)

## 끝난 뒤

시연이 끝나면 계정을 `disable`하고 보안 그룹의 443·80을 닫는다. 과금 리소스(EC2, 탄력적 IP)를 정리한다.
