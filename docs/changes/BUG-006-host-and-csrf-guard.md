# BUG-006 로컬 API의 Host·출처 검사(DNS rebinding·CSRF 하드닝)

- 상태: **구현 완료(2026-11-02), 검토 25(`reviews/BUG-006-review-25.md`: 결함 1·권고 2·사소 4) 반영.** 브랜치 b3-b6. 실제 브라우저로 악성 페이지를 띄워 보는 확인은 사람이 할 일(아래 '브라우저에서 확인할 항목')
- 작성: 2026-11-02, b3-b6 세션(CR-010 교차 검토 `reviews/CR-010-review-25.md` R4)
- 범위: `src/registry/api/guards.py`(새 미들웨어), `api/app.py`(미들웨어 붙이기), `settings.yaml`·`config.py`(`api.request_guard`, 슈퍼바이저 승인),
  테스트, PRD #web-api 한 줄. 계약(`contracts.py`)·Protocol·저장소·의존성 변경은 없다. `api/context.py`·실행기(CR-009 범위)는 건드리지 않았다

## 증상·위험
인증 없는 API를 `127.0.0.1:8000`에 연다(웹은 Vite 프록시로 같은 출처에서 부른다). 같은 PC의 브라우저에서 사용자가 연 다른 사이트의 페이지가
이 API를 부를 수 있는 길이 둘 있었다.

1. **DNS rebinding**: uvicorn·FastAPI에 Host 검사가 없다. 악성 페이지 `http://evil.example:8000`이 자기 도메인을 짧은 TTL 뒤 `127.0.0.1`로
   다시 풀면 브라우저는 그 페이지와 API를 같은 출처로 본다. 그러면 목록 GET(A-11·A-21)으로 ULID를 읽고 A-06 승인(Neo4j 등록)·A-07 반려·
   A-17 제안 요청·A-01 업로드를 보낼 수 있다. 수정 전 확인: `Host: evil.example:8000`으로 `GET /api/v1/suppliers`가 200이었다.
2. **CSRF(단순 요청)**: 브라우저는 `text/plain`·`multipart/form-data`·`application/x-www-form-urlencoded` 본문이나 타입 없는 Blob 본문을
   preflight 없이 다른 출처로 보낸다. CORS(`api/app.py:77`, 수정 전)는 응답 **읽기**만 막고 요청 자체는 서버에 닿는다. 다만 ULID를
   모르면 재개 경로(`/drafts/{review_id}/...`)는 쓸 수 없고, 업로드(A-01·A-26)는 ULID 없이도 된다.

## 원인(파일:줄)
- `src/registry/api/app.py:75-78`(수정 전): 미들웨어가 CORS·본문 상한뿐이다. Host·Origin을 보는 곳이 없다.
- `src/registry/api/app.py:40`: CORS 허용 출처 `DEV_ORIGINS`. CORS는 쓰기를 막는 장치가 아니다.
- 검토(R4)가 짚은 `fastapi/routing.py:461-464`(Content-Type이 없으면 본문을 JSON으로 읽는다)는 **설치된 FastAPI 0.162.0에서는 해당하지
  않는다.** 그 분기는 `if not actual_strict_content_type:`(`:463`) 안에 있고 `strict_content_type`의 기본값이 `True`다
  (`routing.py:411`, `applications.py:847-869`. FastAPI 문서 'Strict Content-Type'이 바로 이 CSRF를 막으려고 둔 값이다). 수정 전에 직접
  보낸 결과: 타입 없는 JSON 본문과 `text/plain` 본문의 A-07은 둘 다 422 `INVALID_REQUEST`(본문을 bytes로 받아 모델 검증 실패)였다.
  그래서 '본문을 읽어 실행된다'는 위험은 지금 버전에는 없고, 415 거부는 버전이 바뀌거나 누가 `strict_content_type=False`를 줄 때를 막는
  이중 장치이자 오류를 422 대신 정확한 415로 알리는 정리다. `pyproject.toml`은 `fastapi==0.162.0`으로 고정이다.

## 수정
`api/guards.py`의 `RequestGuardMiddleware`(순수 ASGI, 파이프라인 규칙 없음)를 가장 바깥에 붙였다(`app.add_middleware` 마지막 → 거부된 요청은
본문 상한·CORS·라우트에 닿지 않는다). 허용 목록은 요청 때 `app.state.services.settings.api.request_guard`에서 읽고, 서비스가 없으면
배포 settings.yaml의 같은 절(`guards.deployed_guard`)로 똑같이 검사한다(검사를 끄는 길이 없다). 검사 순서:

1. **Host**: 머리의 호스트(포트 제외, 소문자, IPv6는 `[::1]`처럼 대괄호째)가 `allowed_hosts`에 없거나 머리가 없으면 400 `INVALID_HOST`
2. **Origin**(POST·PUT·PATCH·DELETE만): `Origin`이 있으면 Host와 같은 출처(`{scheme}://{Host}`)이거나 `allowed_origins`에 있어야 한다.
   아니면 403 `FORBIDDEN_ORIGIN`(`details: {origin}`). `null`은 어느 쪽에도 맞지 않아 거부된다. `Origin`이 없으면 통과(CLI·curl·테스트)
3. **Content-Type**(쓰기 메서드이고 본문이 있을 때만: `Content-Length` ≠ 0 또는 `Transfer-Encoding`): 경로가 JSON 본문을 받으면
   `application/json`·`application/*+json`, 폼을 받으면 `multipart/form-data`·`application/x-www-form-urlencoded`. 아니면 415
   `UNSUPPORTED_MEDIA_TYPE`(`details: {expected, content_type}`). 경로별 형식은 `create_app`이 라우트를 모두 붙인 뒤 라우트 선언
   (`body_field`)으로 한 번 만들어 미들웨어에 넘기는 표다(A-01·A-26은 form, A-05·A-06·A-07·A-12·A-13·A-17·A-19·A-22는 JSON).
   본문 없는 A-02와 표에 없는 경로는 보지 않는다

오류 본문은 기존 형식 `{"error": {"code", "message", "details"}}`(`contracts.ApiError`)다. 거부 응답은 CORSMiddleware를 거치지 않으므로
요청의 Origin이 `allowed_origins`에 있을 때만 `Access-Control-Allow-Origin`(+`Vary: Origin`)을 직접 붙인다(개발 화면이 API를 바로 부를 때
415 본문을 읽게). `create_app`은 `strict_content_type=True`를 명시한다(기본값이지만 이 BUG의 전제라 적었다). HTTP만 검사한다(지금
websocket 라우트가 없다. 생기면 같은 Host·Origin 검사를 붙인다).

설정(`settings.yaml` `api.request_guard`, `config.RequestGuardSettings`):

| 키 | 값 | 근거 |
| --- | --- | --- |
| `allowed_hosts` | `127.0.0.1`, `localhost` | uvicorn `--host 127.0.0.1`과 Vite 프록시. Vite의 문자열 프록시 설정은 `changeOrigin: true`라(vite 5.4.8 `dep-CDnG8rE7.js:61502`) API에 오는 Host는 대상 `127.0.0.1:8000`이다. 점 없는 이름(`testserver` 등)은 두지 않는다(결정 4) |
| `allowed_origins` | `http://localhost:5173`, `http://127.0.0.1:5173` | **개발 전용.** Vite 개발 서버 화면. 프록시는 Origin을 바꾸지 않고 넘기므로 이 출처로 온다. CORS `DEV_ORIGINS`와 같다(테스트가 포함 관계를 지킨다). 같은 PC의 5173에 뜬 아무 개발 서버나 쓰기를 보낼 수 있으므로 운영 배포에서는 `[]`로 비운다 |

검증: 호스트는 `^(소문자 이름|[IPv6])$`(포트·scheme·`*` 거부, 1개 이상), 출처는 `^https?://호스트(:포트)?$`(끝 `/`·경로·`null`·대문자 거부).

### 결정

| # | 결정 | 근거 | 대안(버린 이유) |
| --- | --- | --- | --- |
| 1 | Host 검사를 Starlette `TrustedHostMiddleware`가 아니라 `guards.py`에 직접 쓴다(같은 규칙: 포트·대소문자 무시) | ① 오류를 프로젝트 형식(`INVALID_HOST`)으로 낸다(Starlette는 평문 `Invalid host header`) ② 허용 목록을 요청 때 서비스의 설정에서 읽어 `BodyLimitMiddleware`처럼 테스트 설정이 먹는다(Starlette는 생성 때 고정이라 `create_app`이 설정을 미리 읽어야 하고, 모듈 수준 `app = create_app()`이 import 때 `.env`를 읽게 된다) ③ 와일드카드가 필요 없다 | `TrustedHostMiddleware(allowed_hosts=get_settings()...)`: 위 ①② 때문에 버림. 규칙 자체는 같다 |
| 2 | 쓰기 요청의 Origin을 검사한다(같은 출처 또는 허용 목록). Origin이 없으면 통과 | 브라우저는 다른 출처의 POST·PUT·PATCH·DELETE(폼 제출 포함)에 Origin을 늘 붙인다. 그래서 단순 요청(multipart 업로드, 타입 없는 본문, 본문 없는 A-02)까지 한 장치로 막는다. CLI·curl·스크립트는 Origin을 보내지 않아 그대로 쓴다 | 사용자 정의 머리(`X-Requested-With`) 필수: 웹 `client.ts`와 Swagger `/docs`를 고쳐야 하고 curl 사용도 바뀐다. Origin 검사로 같은 효과라 버림. Referer 보조 검사: 최신 브라우저에서는 Origin이 있어 더할 것이 없음 |
| 3 | 업로드(A-01·A-26)는 multipart를 계속 받는다. 업로드의 CSRF는 Origin 검사가 막는다 | multipart는 CORS 단순 요청이라 preflight가 없다. Content-Type 검사만으로는 업로드를 지킬 수 없어서 Origin 검사를 둔다(결정 2) | 업로드에 사용자 정의 머리 필수: 결정 2와 같은 이유로 버림 |
| 4 | 배포 `allowed_hosts`에 `testserver`(TestClient 기본 Host)를 두지 않는다. 테스트는 `tests/conftest.py`의 자동 픽스처 `_test_client_host`가 미들웨어의 `guards.guard_config` 한 곳을 감싸 테스트에서만 더한다. '배포 settings.yaml에 testserver·점 없는 이름 없음' 테스트를 둔다(검토 25 D1) | Windows는 점 없는 이름을 DNS 검색 접미사·LLMNR·NBT-NS로 푼다. 같은 LAN의 공격자가 `testserver`를 자기 IP로 답한 뒤 127.0.0.1로 rebinding하면 `Host: testserver`로 Host·Origin 검사를 모두 통과한다. 감싸는 곳이 설정을 어디서 읽었든(서비스 설정·배포 settings.yaml) 미들웨어가 묻는 한 함수라, 병행 중인 CR-009·CR-010 테스트가 TestClient 기본 Host를 그대로 써도 된다 | 테스트마다 `base_url="http://127.0.0.1"`: 15곳 수정 + 병행 브랜치 충돌. 테스트 설정 로딩에서 더하기: 설정을 읽는 곳이 37곳(직접 `load_settings` 호출)이라 한 곳이 아니다. 환경 변수로 허용 Host 추가: 운영 코드에 테스트용 손잡이가 생긴다. 처음 구현(배포 목록에 `testserver`)은 위 rebinding 때문에 버림 |
| 5 | 서비스가 없어도 검사한다. 허용 목록은 배포 settings.yaml(`load_settings(environ={}, dotenv_path=None)`, 한 번 읽어 둔다)(검토 25 R1) | 'services가 늘 먼저 있다'는 외부 사실(uvicorn 수명 주기 순서)에 안전성을 기대지 않는다. 수명 주기 종료 뒤 남은 연결, `create_app(services=None)`을 다른 서버에서 쓰는 경우도 검사한다. `request_guard` 절에는 환경 값이 없어 settings.yaml만 읽으면 `get_settings()`와 같다 | `get_settings()`: `.env`를 `os.environ`에 올려 import·테스트에 부수 효과가 생겨 버림. 서비스가 없으면 검사하지 않기(처음 구현): fail-open이라 버림 |
| 6 | 경로별 본문 형식 표를 `create_app`이 라우트를 모두 붙인 뒤 라우트 선언(`APIRoute.body_field`, `fastapi.routing.iter_route_contexts`로 포함 라우터를 펼친 실제 경로)으로 만들어 미들웨어 생성 인자로 넘긴다. OpenAPI requestBody와 같음은 테스트가 지킨다(검토 25 R2) | 첫 쓰기 요청이 아니라 앱 생성 때 만들어 실패가 시작 실패로 드러난다. `include_in_schema=False` 쓰기 라우트도 빠지지 않는다. 처음 구현은 OpenAPI 문서에서 읽었는데, 앱 생성 때 `app.openapi()`를 부르면 앱마다 0.4~0.6초(측정)가 들어 테스트가 만드는 앱 수백 개에서 수 분이 늘어난다. 라우트 선언은 FastAPI가 본문을 읽는 규칙(`is_body_form`)과 같은 값이다 | OpenAPI를 시작 때 읽기: 위 비용, 숨긴 라우트 누락. OpenAPI를 첫 요청 때 읽기(처음 구현): 실패가 늦게 드러나 버림. 설정에 경로 표: 이중 관리라 버림. `iter_route_contexts`는 고정한 FastAPI 0.162의 공개 함수(이름에 밑줄 없음)이고, 바뀌면 `create_app`이 바로 실패하고 교차 확인 테스트가 잡는다 |
| 7 | 폼 경로는 `application/x-www-form-urlencoded`도 받는다 | FastAPI 폼 파싱이 두 형식을 다 받고, 기존 테스트(`test_archive_and_files_together_or_neither_is_422`)가 파일 없는 폼으로 422 사유를 확인한다. CSRF는 결정 2가 막으므로 형식을 좁혀 얻는 것이 없다 | multipart만: 기존 계약 동작(422 `archive_or_files`)이 415로 바뀌어 버림 |
| 8 | 거부 상태는 400·403·415. 계약(`contracts.py`)과 `ERROR_RESPONSES`는 바꾸지 않는다 | 미들웨어 응답이라 라우트의 OpenAPI 응답 목록과 무관하다. 본문 모델은 기존 `ApiError` 그대로 | 403을 `ERROR_RESPONSES`에 더하기: 모든 라우트 OpenAPI가 바뀌고 계약 산출물 변경이 따른다. 필요 없어 버림 |

## 웹 클라이언트
`web/src/api/client.ts:64`는 이미 JSON 본문에 `Content-Type: application/json`을 붙이고, FormData에는 머리를 정하지 않으며(브라우저가 multipart
경계를 넣는다), 본문 없는 A-02는 본문·머리 없이 보낸다. 바꿀 것이 없었고, 이를 지키는 vitest `web/src/test/client.test.ts`(3건)를 더했다.
Vite 프록시의 Host는 `127.0.0.1`(changeOrigin), Origin은 `http://localhost:5173` 또는 `http://127.0.0.1:5173`이라 둘 다 허용 목록에 있다.
Swagger(`/docs`)의 'Try it out'은 같은 출처라 통과한다.

## 남은 위험
- **인증이 없다**: 같은 PC의 다른 프로세스(curl, 악성 프로그램)는 Origin 없이 무엇이든 부를 수 있다. 이 BUG의 범위는 '브라우저의 다른 사이트'다.
  로컬 프로세스는 이미 사용자 권한을 가지므로 별도 위험으로 두지 않는다. 인증·SSO는 미결(검토자 권한·SSO 메모)
- **오래된 브라우저**: 다른 출처 POST에 Origin을 붙이지 않는 오래된 브라우저(Firefox 70 이전 등)에서는 Origin 검사가 빠진다. 그때도 Host
  검사로 rebinding은 막히고, 재개 경로는 ULID를 알아야 한다. 업로드(A-01·A-26)는 이 경우 막히지 않는다(업로드는 문서를 `uploaded`로 둘 뿐
  처리 시작 A-02·승인은 따로다)
- **허용한 출처의 페이지**: `localhost:5173`에 다른 개발 서버가 떠 있으면 그 페이지는 쓰기를 할 수 있다. 개발 PC에서 받아들이는 위험이다
- **같은 출처의 다른 포트**: 브라우저는 포트가 다르면 다른 출처로 본다. Host 검사는 포트를 보지 않으므로(`127.0.0.1:9999`에 띄운 악성 페이지는
  rebinding 없이도 원래 `127.0.0.1`이다) Host 검사로는 못 막고 Origin 검사(`http://127.0.0.1:9999`는 허용 목록에 없다)가 막는다
- **GET**: 읽기는 CORS가 응답을 숨기고 Host 검사가 rebinding을 막는다. 부수 효과 있는 GET이 생기면 이 문서의 전제가 깨진다(GET은 읽기만이라는
  지금 규칙 유지)
- **거부 응답의 CORS 머리**: 허용 출처에만 붙인다. 낯선 출처는 403 본문을 읽지 못하고 네트워크 오류로 본다(의도). Vite 프록시를 쓰는
  지금 화면은 같은 출처라 상관없다
- **websocket**: 검사하지 않는다(라우트가 없다). 더하면 같은 Host·Origin 검사를 붙인다(교차 사이트 WebSocket 탈취의 첫 방어)
- **포트 공개**: uvicorn을 `--host 0.0.0.0`으로 띄우면 다른 PC의 요청은 Host가 그 PC의 IP라 400이 된다. 공개하려면 인증을 먼저 들여야 하고,
  허용 목록에 IP를 더하는 것으로 풀지 않는다

## 확인 방법
- `pytest -q tests/unit/test_request_guard.py`(새 파일): 낯선 Host 400(GET·쓰기, 수명 주기로 띄운 실제 조립, 서비스 없는 앱 포함),
  끝 점(`localhost.`·`127.0.0.1.`) 400, 픽스처를 되돌린 배포 목록에서 TestClient 기본 Host 400·127.0.0.1 통과, 허용 Host는 포트·대소문자
  무관 통과, 거부 응답의 CORS 머리는 허용 출처에만, 낯선·`null`·다른 포트·https Origin의 쓰기 403(업로드는 아무것도 저장하지 않음), 같은 출처·허용 출처·Origin 없음은 앱까지 감,
  Origin은 GET에 영향 없음, JSON 경로의 타입 없음·`text/plain`·urlencoded·multipart 415와 `details`, `application/json; charset=utf-8`·
  `+json` 통과, PATCH 타입 없음 415, 본문 없는 A-02 통과, A-01 multipart 201 → A-02 202, A-01 JSON 415, A-26 multipart 통과·`text/plain` 415,
  라우트 선언으로 만든 표 = OpenAPI requestBody(form은 A-01·A-26뿐, 모든 행이 자기 경로를 찾음), `include_in_schema=False` 라우트 포함·
  고정 경로 우선, `create_app`이 표를 미들웨어에 넘김, 순수 함수(`host_name`·`has_body`·`content_type_fits`·`origin_allowed`),
  설정 검증, CORS `DEV_ORIGINS` ⊆ `allowed_origins`
- `tests/unit/test_config.py`: 배포 값, 배포 settings.yaml에 `testserver`·점 없는 이름 없음, settings.yaml 변형(빈 목록·`*`·포트·`null`·끝 `/`) 거부
- `pnpm --dir web test`: `client.test.ts`

## 브라우저에서 확인할 항목
1. 데모 백엔드 + `pnpm --dir web dev`에서 업로드·처리·승인·반려·저장분·제안 요청이 그대로 되는지(Host·Origin이 허용 목록에 맞는지)
2. `http://127.0.0.1:8000/docs`에서 'Try it out'으로 A-07을 보내 404(없는 검토 건)가 오는지(403이 아니어야 한다)
3. 다른 포트(예: `python -m http.server 9999`)에 `fetch('http://127.0.0.1:8000/api/v1/documents', {method: 'POST', body: form})`를 하는
   페이지를 띄워 403 `FORBIDDEN_ORIGIN`이 오는지(브라우저 개발자 도구 네트워크 탭)

## 구현 뒤 발견: load 테스트 회귀와 수정
- **증상**: 머지(60f9865) 뒤 `pytest -q -m load tests/load`가 3건 모두 setup ERROR(`INVALID_HOST`). test/temp 6bc1143에서도 같다.
  load는 기본 실행(testpaths)에서 빠져 단위·gold 실행으로는 드러나지 않았다
- **원인**: testserver 허용 픽스처 `tests/conftest.py`의 `_test_client_host`가 함수 범위 autouse였다. pytest는 범위가 넓은 픽스처를
  먼저 만들므로, 픽스처 안에서 TestClient 요청을 보내는 module 범위 `reference`(`tests/load/test_runner_concurrency.py`의
  `reference` → `run_load` → `upload_and_process`)가 패치 전의 배포 `guard_config`로 돌아 400을 받았다. module 범위 픽스처의
  실패는 캐시되어 그 픽스처를 쓰는 테스트 3건(parametrize 2 + 1)이 모두 ERROR가 됐다
- **수정**: 같은 픽스처를 세션 범위 autouse(`pytest.MonkeyPatch.context()`)로 바꿨다. 세션 범위 autouse는 어느 범위의 픽스처보다 먼저
  서므로 픽스처 범위와 상관없이 testserver가 허용된다. 운영 검사·settings.yaml·환경 변수는 그대로다. 배포 목록을 보는
  `test_deployed_hosts_reject_the_test_client_host`는 함수 범위 monkeypatch로 `DEPLOYED_GUARD_CONFIG`를 덮고 끝나면 세션 패치로 돌아온다
- **회귀 검사**: `tests/unit/test_request_guard.py::test_test_client_host_is_allowed_before_module_scoped_fixtures`(module 범위 픽스처가 본
  `guard_config`가 패치된 것인지). 단위 실행에 들어가므로 load를 돌리지 않아도 범위 회귀를 잡는다

## 후속
- CR-010 J8(web_decisions 기본 true) 근거 문단에 '이 BUG-006의 Host·Origin 검사가 전제'라고 적는다(검토 R4 권고, CR-010 문서 몫)
- 인증이 들어오면 Origin 검사는 남기고(CSRF는 쿠키 인증에서 더 중요해진다) 허용 목록을 배포 설정으로 옮긴다
