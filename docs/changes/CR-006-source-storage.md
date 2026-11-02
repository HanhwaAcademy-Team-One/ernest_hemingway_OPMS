# CR-006 업로드 원본 보관, 근거 원본 열람, 압축·폴더 업로드

- 상태: 설계 v2(2차 묶음. 교차 검토 `reviews/CR-006-25.md`·`reviews/CR-006-db.md`와 슈퍼바이저 opms-56 결정 반영)
- 기준: test/temp `4418d2e`(CR-003 U7 머지 뒤), docs/PRD.md, docs/DECISIONS.md, CLAUDE.md 원칙 1~16
- 원문 이슈: **#10** 업로드 원본 보관·근거 원본 열람, **#11** 압축(zip)·폴더 업로드. 연결: **#13**(온톨로지 버전 저장, CR-007이 병렬 설계)

### v2 변경 요약

| 검토 | 바꾼 것 | 절 |
|---|---|---|
| 25 D1 | CLAUDE.md는 어떤 단위도 고치지 않는다. U5 소유에서 뺐고, 개정 문안(명령어 줄, run 설명, 원칙 16 보충, CLI 업로드 상한)은 '사용자 반영 대기'로 따로 둔다 | 8.2, 8.4, **10** |
| 25 D2 | 새 응답 필드에 `= None` 기본값을 준다(CR-004 D24와 같은 방식). C0는 `views.py`를 건드리지 않고, 값은 U1이 채운다 | **4.1**, 8.2, 8.3 |
| 25 R1 | `split_blocks`·`TextParser`는 바꾸지 않는다. `split_spans`는 별도 함수다. A-24는 `split_spans`의 (kind, text) 투영이 `split_blocks`와 같을 때만 줄 범위를 준다. 텍스트 파이프라인 변경 0과 gold 76건 그대로를 완료 기준에 넣었다 | H18, 4.8, 7.2, 7.4 |
| 25 R2 | `start_document`는 `storage_key`가 있으면 `ctx.sources.local_path(storage_key)`를 쓰고, `path`는 대체값으로만 쓴다. 옛 경로를 든 체크포인트의 retry 절차를 적었다 | H12, 6.4 |
| 25 R3·db D3 | `.env.studio`는 커밋되는 파일이다(`git ls-files`로 확인). U1이 그 파일에 `SOURCE_STORE_DIR=data/studio/uploads` 한 줄을 더한다(비밀 값은 건드리지 않는다). reconcile 10c 문구에 '다른 운영 DB의 파일일 수 있음'을 넣는다 | H48, 4.7 |
| 25 R4 | 주입 위치는 `RegistryContext.sources`로 확정한다. `src/registry/nodes/**`가 `sources`를 읽지 않는지 정적 테스트로 확인한다 | H4, 7.1 |
| db D1 | `ZipFile`을 열기 전에 EOCD(zip64면 zip64 EOCD)에서 항목 수와 중앙 디렉터리 크기를 직접 읽어 413으로 막는다. 같은 함수를 xlsx `_check_archive`도 쓴다. 항목 수 상한은 묶음·xlsx 공통 `upload.max_zip_entries`로 옮겼다 | H46, 4.3, 4.6 |
| db D2 | `zipfile` 예외를 넓게 잡아 `ArchiveInvalid`로 바꾸고, 시드를 고정한 손상 퍼징 테스트를 둔다 | H47, 7.1 |
| db R1 | 표준 라이브러리만 쓰는 ASGI 본문 크기 미들웨어를 일반 모듈로 만든다. 상한은 경로별 표(settings `api.body_limit`)로 두고, 기본 상한에 A-01·A-25 행을 더한다. CR-005는 검색 경로 한 줄을 더한다 | H44, 4.3, 4.6 |
| db R2 | 항목마다 `min(max_bytes, 남은 합계) + 1`까지만 읽고, 누적이 넘으면 바로 멈춘다 | H25 |
| db R3 | `SOURCE_STORE_DIR`을 검증한다. 프로젝트 루트나 그 상위, `ontology/`, 운영 DB·체크포인트 폴더와 같거나 그것을 포함하면 시작을 거부한다. `keys()`는 루트와 `archives/` 한 단계만 본다 | H3, H1 |
| db R4 | `put`은 `os.link(임시, 최종)`로 최종 파일이 없을 때만 만들고, `FileExistsError`면 내용을 비교한다 | H6 |
| db R5 | 내려받기는 해시 계산과 전송을 스트리밍한다(`read` 대신 `open`). 동시 내려받기 게이트를 두고 그 수는 settings에 둔다 | H1, H45, 4.2 |
| db 사소 | `storage_key` 고유 인덱스, `filename*` 인코딩 문자 집합(RFC 5987 attr-char), H11 이전의 긴 이름은 내려받을 때 자름, 심볼릭 링크 판정은 `create_system == 3`일 때만, 이전한 옛 CLI 행의 retry는 원래 위치를 읽음, CLI run 정책은 PRD와 CLAUDE.md 문안에, 이름 시험(`CON.md`, `a.md.`, `a.md `, 전각 `／`) | H49, H16, H30, H39, 7.1, 10 |
| 슈퍼바이저 확정 | A-23~A-27과 검사 10은 가번호를 유지한다. 압축률 상한 없음(H26), 보관하지 않은 문서(10d)를 어긋남 수에 넣음, CLI run 동작 변경, A-01 256자 이상 422를 승인했다 | 9.1 |

C0 코드 조각은 **4.1절**(계약)이다. 설정 조각은 4.6절, 운영 DB 조각은 4.4절, 미들웨어·보관소 조각은 4.3절이다.

### 요약

- **보관소 Protocol `SourceFileStore`**(put·open·stat·local_path·keys)를 만들고, 지금은 로컬 볼륨 구현 `LocalSourceStore` 하나만 둔다. 키는 서버가 만든 상대 키(`{doc_id}.{확장자}`, `archives/{batch_id}.zip`)뿐이다. 그래서 나중에 S3·MinIO로 갈 때는 같은 키로 파일을 옮기고 조립만 바꾸면 된다(의존성은 그때 추가)
- 모든 업로드 경로(A-01 단건, 새 묶음 업로드, CLI `run`)가 원본을 보관소에 두고 `source_doc.storage_key`를 남긴다. SHA-256은 이미 `source_doc.sha256`에 있으므로, 내려받을 때 스트리밍으로 다시 계산해 맞춰 본다
- **보존 정책: 기한 없이 보관한다.** 삭제 API와 자동 정리는 없다(Protocol에 delete도 없다)
- 새 읽기 경로: 원본 내려받기(A-23), 텍스트 원본 줄 보기와 블록 → 줄 범위(A-24). 엑셀은 이미 있는 시트·셀 위치를 쓰고 내려받기만 한다
- 새 묶음 업로드(A-25): zip 하나 또는 폴더(파일 여러 개 + 상대 경로)를 받아 지원 형식(md·txt·xlsx)만 문서로 등록하고, 묶음 키 `batch_id`(ULID)로 묶는다. zip 원본도 보관한다. 표준 라이브러리 `zipfile`만 쓰고, 열기 전에 EOCD를 먼저 검사한다
- **저장되는 `ReviewPayload`·State·`Block`과 텍스트 파서는 바꾸지 않는다.** 계약 변경은 `DocumentView`·`PartDocumentRef`의 필드 추가(기본값 None)와 새 응답 모델뿐이다
- reconcile에 원본 보관 검사(가번호 검사 10)를 더하고, 새 운영 명령 `registry migrate sources`(기존 행에 보관 키 채우기)를 더한다
- 요청 본문 크기 미들웨어(경로별 상한 표)를 일반 모듈로 만들어 A-01·A-25부터 쓴다. 다른 CR은 표에 한 줄을 더하면 된다

---

## 1. 배경과 현재 코드

### 1.1 이슈

- **#10**: 업로드 파일을 로컬 폴더에 `{doc_id}.{확장자}`로 쓰기만 하고 다시 꺼낼 길이 없다. 근거 패널은 파싱한 블록만 보여 줘서, 그 줄이 원본의 어디였는지 사람이 확인할 수 없다. 데모 백엔드는 임시 폴더를 쓰고 끝날 때 지운다
- **#11**: 협력사는 사양서를 zip으로 묶어 보내고, 설계팀은 폴더째 올리고 싶어 한다. 지금은 파일을 하나씩 골라야 한다

### 1.2 현재 코드(읽은 그대로)

| 위치 | 내용 |
|---|---|
| `src/registry/api/requests.py:31-32` | `ALLOWED_EXTENSIONS = ("md", "txt", "xlsx")`, `XLSX_MAGIC = b"PK\x03\x04"` |
| `src/registry/api/requests.py:63-74` | `display_name`(역슬래시를 `/`로 바꾸고 경로를 뗀다), `_read_capped`(max_bytes+1까지만 읽고 넘으면 413) |
| `src/registry/api/requests.py:77-99` | A-01: 확장자 → 크기 → xlsx 매직 → 협력사 순으로 검사하고 `svc.upload_dir / f"{doc_id}.{ext}"`에 `write_bytes`로 쓴다(92-95행). 그다음 `service.register_document`를 부른다. 쓰기가 원자적이지 않아 중간에 죽으면 반쪽 파일이 남는다 |
| `src/registry/api/deps.py:31` | `ApiServices.upload_dir: Path` |
| `src/registry/context.py:121,135` | `Backend.upload_dir`. 운영은 `PROJECT_ROOT / "data" / "uploads"` 고정이고 환경 설정이 없다 |
| `src/registry/context.py:147,171-177` | 데모는 `tempfile.mkdtemp`의 `work/uploads`를 쓰고 `close()`가 `shutil.rmtree(work)`로 지운다 |
| `src/registry/service.py:168-185` | `register_document(ctx, source_path, ...)`: `path=str(path)`, `sha256=sha256_of(path)`(94행, 파일을 다시 읽는다), `size_bytes`를 기록한다 |
| `src/registry/service.py:204-214` | `start_document`(A-02): `source_doc.path`(213행)를 그래프 입력 `source_path`로 넘긴다 |
| `src/registry/cli.py:116-130` | CLI `run`: 사용자가 준 경로를 그대로 `start_run`에 넘긴다. 파일을 복사하지 않으므로 `source_doc.path`는 그 경로다(상대 경로일 수 있다). 원본을 고치거나 옮기면 `retry`가 다른 내용을 읽는다 |
| `src/registry/stores/ops_repo.py:35-44, 201-211` | `SourceDocRecord`·`SourceDocRow`: doc_id, doc_no, filename, path, **sha256**, size_bytes, supplier, supplier_part_no, uploaded_at. 해시는 이미 기록된다 |
| `src/registry/stores/ops_repo.py:357-359, 719-725` | `_ADD_COLUMNS`(고정 DDL)와 `_add_missing_columns`: 엔진을 처음 만들 때 없는 컬럼만 더한다(D22) |
| `src/registry/stores/ops_repo.py:709-716` | `documents_by_ids`(A-09 연결 문서) |
| `src/registry/state.py:10-16` | `Block`: block_id, kind, text, page, sheet, cell. **텍스트 블록에는 줄 위치가 없다.** block_id `b1`, `b2`…는 문서 순서다 |
| `src/registry/state.py:18-24` | `Evidence`: raw_text(원문 구절), block_id, methods, confidence, trace_id, note |
| `src/registry/parsing/text.py:21,28,50,88` | `ENCODINGS = ("utf-8-sig", "cp949")`, `read_text`, `split_blocks`(CRLF·CR을 LF로 바꾼 뒤 빈 줄로 문단을 나눈다), `TextParser`(block_id는 `enumerate(..., start=1)`이라 결정적). gold `parse.must_contain`이 이 분할을 고정한다 |
| `src/registry/parsing/excel.py:82-88` | xlsx는 그 자체가 ZIP이다. `_check_archive`가 `zipfile.ZipFile`을 연 뒤 `infolist()`의 크기 합을 `upload.max_bytes`로 막는다. block_id는 `시트!A3`이고 sheet·cell을 채운다 |
| `web/src/pages/review/SourcePanel.tsx` | 블록만 그린다. 위치 표시는 엑셀이면 `시트!셀`, 텍스트면 block_id |
| `web/src/pages/UploadPage.tsx:136` | `<input type="file" multiple accept=".md,.txt,.xlsx">`. 파일마다 A-01 → A-02를 부르고, A-02가 429면 오류 배너를 띄우고 멈춘다 |
| `web/src/pages/StatusPage.tsx` | `failed`에만 '다시 처리'(A-02)가 있다. `uploaded`로 남은 문서를 처리 시작할 버튼이 없다 |
| `data/uploads/` | 지금 파일 43개, 모두 `{doc_id}.{확장자}` 꼴(.gitignore 대상) |

### 1.3 조사에서 확인한 사실

- 파일 이름은 LLM 프롬프트에 들어가지 않는다(`src/registry/llm`·`nodes`·`proposals`에 `filename` 사용이 없다). 압축 안의 이름은 표시용 데이터로만 다룬다
- Starlette 1.10 `Request.form`의 기본 상한은 `max_files=1000`, `max_fields=1000`, `max_part_size=1MiB`(파일이 아닌 필드)이고, FastAPI는 이 기본값으로 부른다. 앱에는 요청 본문 전체 크기 상한이 없고, Starlette가 본문을 다 받아 임시 파일에 둔 뒤에야 핸들러가 돈다(A-01도 지금 그렇다)
- Starlette `FileResponse`는 `filename*`를 쓰지만 ASCII 대체 이름과 제어 문자 처리를 하지 않는다. 그래서 직접 만든다
- Windows의 `zipfile`은 `ZipInfo.filename`의 `os.sep`(역슬래시)을 `/`로 바꾼다. 원래 이름은 `ZipInfo.orig_filename`에만 남는다
- 실행 인터프리터는 CPython 3.12.10이다(`.venv/pyvenv.cfg`). `zipfile`은 겹치는 항목(zip quine 류)을 `BadZipFile`로 거부한다
- `zipfile.ZipFile()`은 열 때 중앙 디렉터리 전체를 `ZipInfo`로 만든다. 20MB 압축에 수십만 항목이 들어 있으면 항목 수를 검사하기 전에 메모리와 시간을 쓴다. xlsx의 `_check_archive`도 같은 경로다
- 손상된 압축은 `BadZipFile` 말고도 `struct.error`·`ValueError`·`EOFError`·`OverflowError`를 낸다. UTF-8 플래그(0x800)가 붙었는데 이름이 UTF-8이 아니면 열 때 `UnicodeDecodeError`가 나고, AES(압축 방식 99)는 읽을 때 `NotImplementedError`가 난다
- `.env.studio`는 git이 추적하는 파일이다(`git ls-files`). 비밀 값은 `.env`나 사용자 환경 변수에서 온다(README 47행). 평가 경로(`eval/target.py`)는 `start_run`이라 보관소를 쓰지 않는다

---

## 2. 목표와 비목표

### 목표

1. 업로드한 원본을 바이트 그대로, 기한 없이 보관하고 해시로 무결성을 확인한다
2. 검토자와 조회자가 원본을 내려받고, 텍스트 원본에서 근거 블록의 줄 범위를 본다
3. zip이나 폴더를 한 번에 올리면 지원 형식만 문서로 등록하고, 건너뛴 항목과 이유를 남긴다. 묶음 키로 다시 찾을 수 있다
4. 보관소 구현을 바꿀 자리(S3·MinIO)를 Protocol과 조립 지점으로 고정한다. 지금은 의존성을 더하지 않는다
5. 저장소 사이의 어긋남(행은 있는데 파일이 없음, 파일만 있음, 해시가 다름)을 reconcile이 찾는다
6. 요청 본문 크기를 앱 입구에서 경로별로 막는다
7. 파이프라인(parse 이후)의 동작은 바꾸지 않는다. 텍스트 파서는 그대로이고 gold 76건은 기대값 변경 없이 통과한다

### 비목표

- S3·MinIO 구현(의존성 필요. 9절 후속)
- 보존 기한, 삭제, 법적 보존(legal hold). 보관소에 delete가 없다
- 원본 미리보기 렌더링(마크다운 HTML, 엑셀 표). 새 UI 라이브러리 금지와 XSS 위험 때문에 텍스트 원본은 글자 그대로 줄로만 보인다
- 압축 안의 압축 풀기, zip 밖의 압축 형식(7z·rar·tar), 폴더 끌어다 놓기(버튼으로 고르기만 된다)
- PDF·Docling, 인증(CLAUDE.md 금지). 내려받기 권한은 인증이 들어올 때 함께 정한다(9절)
- 저장되는 `ReviewPayload`·State·`Block`의 모양 변경(브리프 지침), 텍스트 파서 변경(25 R1)
- CLAUDE.md 수정. 개정 문안은 10절에 두고 사용자가 반영한다(25 D1)
- 온톨로지 스냅샷의 파일 내보내기(#13, CR-007 V1의 후속). 이 Protocol 위에 올릴 수 있게만 둔다

---

## 3. 결정 목록

### 3.1 보관소

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| H1 | **`SourceFileStore` Protocol**: `put(key, data) -> StoredSource`, `open(key) -> BinaryIO`(읽기 스트림, 부르는 쪽이 닫는다), `stat(key) -> int | None`(크기, 없으면 None), `local_path(key) -> Path`, `keys() -> Iterator[str]`. delete는 없다. 로컬 `keys()`는 루트와 `archives/` 한 단계만 `os.scandir`로 본다(재귀·rglob 없음) | 받는 쪽은 업로드 상한(문서 5MB, 압축 20MB)이 있어 바이트로 충분하다. 내보내는 쪽은 스트림이라 해시 계산과 전송에 파일 전체를 메모리에 올리지 않는다(db R5). `local_path`는 파서가 경로로 읽는 지금 구조(`DocParser.parse(path)`, State `source_path`)를 바꾸지 않는 이음매다. 원격 구현은 키마다 정해진 캐시 경로에 내려받아 돌려준다. delete가 없으면 실수로 원본을 지우는 길이 코드에 없다 | `read() -> bytes`(내려받기마다 20MB를 메모리에 올림), `exists`만(reconcile이 크기 비교를 못 함), delete 포함(보존 정책 없이 넣으면 쓰는 곳이 생긴다), 재귀 탐색(보관소 밖 파일까지 셀 수 있다) |
| H2 | **키는 서버가 만든 상대 키뿐이다**: 문서 `{doc_id}.{ext}`(ext는 md·txt·xlsx), 압축 `archives/{batch_id}.zip`. `KEY_PATTERN`으로 검사하고, 로컬 구현은 해석한 경로가 루트 아래인지 한 번 더 본다. 사용자 입력(파일 이름, 압축 안 경로)은 키에 들어가지 않는다 | 원칙 13(ULID 키, 표시 번호 금지). 경로 조작이 원천적으로 불가능하고, Windows 예약 이름(CON·NUL)이나 대소문자 충돌도 생기지 않는다. 지금 `data/uploads`의 43개 파일이 이미 이 꼴이라 옮길 필요가 없다 | 내용 주소(sha256) 키(같은 파일 중복 제거는 되지만 doc_id가 키인 지금 모델·보존 판단과 어긋남), 날짜 폴더 분할(지금 규모에서 불필요하고, 키가 불투명하므로 나중에 바꿀 수 있다) |
| H3 | **보관 위치는 환경 설정 `SOURCE_STORE_DIR`**(기본 `data/uploads`. 상대 경로면 `PROJECT_ROOT` 기준이고, `D:\registry\sources` 같은 절대 경로도 된다). 조립 지점 `context.source_store(settings)`가 `resolve()`한 뒤 검증한다. 다음과 **같거나 포함하면** `ValueError`로 시작을 거부한다: `PROJECT_ROOT`(그리고 그 상위), `ONTOLOGY_DIR`, SQLite `DATABASE_URL` 파일이 있는 폴더, 체크포인트 파일 폴더(`data/`). 프로젝트 안의 하위 폴더(`data/uploads`)는 된다 | 비밀이 아닌 배치 설정이라 `ONTOLOGY_DIR`·`DATABASE_URL`과 같은 자리(대문자 환경 필드)에 둔다. 기본값이 지금 폴더라 이전 없이 이어진다. 루트를 잘못 잡으면 reconcile 10c가 프로젝트 파일을 고아로 보고하거나 운영 DB 옆에 원본이 섞인다(db R3) | settings.yaml(임계값 파일이라 배치 경로를 두지 않는다), 하드코딩 유지, 검증 없음 |
| H4 | **보관소는 `RegistryContext.sources`로 주입한다. 노드는 읽지 않는다**(슈퍼바이저 확정). `src/registry/nodes/**`에서 `sources` 속성을 읽는 코드가 없음을 AST 정적 테스트로 지킨다 | 원본을 쓰는 곳은 `service.register_upload`(A-01·A-25·CLI run이 함께 씀), `service.start_document`, reconcile·migrate·내려받기다. 모두 ctx를 받는 service 함수라 주입점이 하나면 된다. CLI 테스트의 `_pipeline` 바꿔치기에도 가짜를 그대로 넣을 수 있다. CR-003이 `ProposalDeps`를 Backend에 둔 이유(웹이 서비스 모듈을 import하지 않게)와 `RegistryAudit`의 이유(reconcile 전용 읽기)는 여기에 해당하지 않는다. 노드 runtime context가 넓어지는 것은 정적 테스트가 막는다(25 R4) | `Backend.sources`(CLI run이 `_pipeline` 밖에서 따로 만들어야 하고 테스트 주입점이 둘이 된다), 노드가 직접 읽기(State 변경 필요) |
| H5 | 생성자는 파일 시스템을 건드리지 않는다. 폴더는 첫 `put`에서 만든다(검증 H3는 경로 계산만 한다) | `SqlOpsRepo`의 지연 엔진과 같은 이유다. `langgraph dev`의 기본 context나 테스트 조립이 폴더를 만들지 않게 한다 | 생성 때 mkdir |
| H6 | **원자적이고 덮어쓰지 않는 쓰기**: 같은 폴더의 임시 파일(`{이름}.tmp-{ULID}`)에 `open("xb")`로 쓰고 flush·`os.fsync`를 한 뒤 **`os.link(임시, 최종)`**(최종이 없을 때만 성공)를 하고 임시 파일을 지운다. `FileExistsError`면 기존 파일의 해시를 스트리밍으로 비교해 같으면 그대로 돌려주고(멱등), 다르면 `SourceKeyConflict`. 하드 링크를 지원하지 않는 파일 시스템(`os.link`가 `FileExistsError`가 아닌 `OSError`)이면 `os.open(최종, O_CREAT | O_EXCL | O_WRONLY)`로 직접 쓰고 fsync한다(배타 생성은 유지, 도중에 멈추면 반쪽 파일을 reconcile 10b가 크기로 찾는다) | '있는지 확인한 뒤 replace'는 두 요청이 같은 키에 동시에 쓰면 덮어쓸 수 있다(db R4). `os.link`는 NTFS·ext4에서 원자적인 '없을 때만 만들기'다. 반쪽 파일이 키 이름으로 보이지 않는다. 키가 새 ULID라 충돌은 정상 경로에 없고, 있어도 조용히 덮어쓰지 않는다(원칙 8의 '다른 건의 데이터에 쓰지 않는다'와 같은 태도) | `write_bytes` 직접(지금 코드), `os.replace`(덮어씀), 덮어쓰기 허용 |
| H7 | **해시**: `put`이 받은 바이트로 SHA-256과 크기를 계산해 `StoredSource`로 돌려주고, `register_document`는 그 값을 그대로 기록한다(파일을 다시 읽지 않는다). 내려받기(A-23·A-27)는 먼저 `open`으로 스트리밍하며 해시를 계산해 행과 비교하고, 다르면 409 `SOURCE_MISMATCH`다. 같으면 다시 `open`해 청크로 보낸다(H45) | `source_doc.sha256`은 이미 있다(1.2절). 조용히 바뀐 원본을 근거로 내보내지 않는다. 보관소는 덮어쓰지 않으므로(H6) 두 번 읽는 사이에 내용이 바뀌지 않는다 | 해시용 새 컬럼(중복), 내려받을 때 검사 생략, 보내면서 해시(다르다는 것을 알았을 때는 이미 200을 보낸 뒤다) |
| H8 | **보존: 기한 없이 보관한다.** 반려·실패한 문서도 지우지 않고, 운영 DB 행도 지우지 않는다(지금과 같다). 디스크 감시와 백업은 운영자 몫이며 `data/ops.sqlite`와 보관 폴더를 함께 백업한다 | 등록된 품목의 근거이자 반려 이유의 감사 기록이다. 문서당 상한이 5MB라 연 수천 건이어도 수 GB다. 삭제 규칙은 법무·품질 요구가 정해질 때 별도 CR로 한다(9절) | 반려 후 N일 삭제(근거가 없는 숫자, 원칙 1), 등록된 것만 보관 |
| H9 | **모든 업로드 경로가 보관한다**: A-01, A-25, CLI `run`. CLI `run`은 이제 업로드 정책(확장자, `max_bytes`, `max_name_chars`)을 거쳐 `register_upload(status=uploaded)` → `start_document`로 웹과 같은 길을 간다(슈퍼바이저 승인). 경로를 받는 `start_run`은 gold·평가·테스트 전용으로 남고 보관하지 않는다(`storage_key`는 null) | CLI 원본이 바뀌면 `retry`가 다른 내용을 읽는 지금 결함(1.2절)이 없어진다. gold·eval·기존 테스트(`start_run` 호출 20여 곳)를 건드리지 않는다 | CLI는 보관하지 않음(결함이 남는다), `start_run`까지 보관(평가 실행이 운영 보관소에 쓴다) |
| H10 | **업로드 검사를 `registry/uploads/policy.py`로 옮긴다**(허용 확장자, xlsx 매직, 표시 이름, 상한 읽기, 이름 길이). API·CLI·묶음이 같은 함수를 부르고, HTTP 오류로 바꾸는 것은 API만 한다 | 세 경로의 규칙이 갈라지지 않는다. 라우트에 규칙을 두지 않는다 | API에 두고 CLI가 api 모듈을 import(경계 위반) |
| H11 | **파일 이름 길이 상한 `upload.max_name_chars`(255)**: A-01은 넘으면 422 `FILENAME_TOO_LONG`, 묶음 항목은 `name_too_long`으로 건너뛴다(슈퍼바이저 승인). 이 상한 전에 들어온 긴 이름은 내려받을 때 확장자를 지키며 자른다(H16) | 지금 A-01은 이름 길이를 보지 않아 응답 헤더(Content-Disposition)와 표시가 한없이 커질 수 있다. 255는 흔한 파일 시스템의 이름 상한이다 | 받을 때 자르기(이름이 몰래 바뀐다), 상한 없음 |
| H12 | **`source_doc.path`는 '파이프라인이 읽던 로컬 경로'(대체값), 보관 원본은 `storage_key`다.** 새 업로드는 `path = str(sources.local_path(key))`로 기록한다. `start_document`(A-02, CLI run)는 **`storage_key`가 있으면 `ctx.sources.local_path(storage_key)`**를 그래프 입력 `source_path`로 쓰고, 없을 때만 `path`를 쓴다. 이미 시작한 검토 건의 retry는 체크포인트의 `source_path`를 그대로 읽는다(6.4절 절차) | 보관 위치를 옮겨도(`SOURCE_STORE_DIR` 변경) 아직 시작하지 않은 문서는 새 위치에서 읽힌다(25 R2). 진행 중인 체크포인트의 `source_path`는 State라 바꾸지 않는다. 기존 행의 path를 고치지 않으므로 이전이 필요 없다 | path를 키로 바꾸기(체크포인트와 어긋남), 항상 path(보관 위치를 옮기면 A-02가 깨진다) |
| H13 | 데모 백엔드는 `LocalSourceStore(work / "uploads")`를 쓴다(임시 폴더, 닫으면 지운다. 검증 H3의 대상이 아니다). 묶음 업로드, 내려받기, 원문 보기가 데모에서도 그대로 돈다 | 데모는 조립만 다르다(PRD 9.2절). `data/specs`를 zip으로 묶어 올려도 해시가 같아서 GoldLibrary가 그대로 고른다 | 데모에서 기능을 끔(분기가 생긴다) |

### 3.2 근거 원본 열람

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| H14 | **내려받기 A-23 `GET /documents/{doc_id}/source`**. 경로의 doc_id로 운영 DB 행을 찾고, 그 행의 `storage_key`로만 읽는다. 응답은 항상 `attachment`다 | 사용자 입력이 경로가 되지 않는다. md·txt를 같은 출처에서 inline으로 열면 브라우저가 내용을 해석(스니핑)해 저장형 XSS가 될 수 있다 | `?inline=1`, 정적 파일 마운트(경로가 드러나고 해시를 검사할 수 없다) |
| H15 | **Content-Type은 키의 확장자로, 허용 목록에서만 정한다**: md `text/markdown`, txt `text/plain`, xlsx `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, zip `application/zip`. 헤더는 `X-Content-Type-Options: nosniff`, `Content-Security-Policy: sandbox; default-src 'none'`, `Cache-Control: no-store`, `ETag: "<sha256>"`, `Content-Length` | 사용자가 준 이름이나 내용으로 형식을 정하지 않는다. charset은 붙이지 않는다(utf-8과 cp949가 섞여 있어 틀린 값을 주장하지 않기 위해) | `mimetypes.guess_type(filename)`(사용자 입력) |
| H16 | **Content-Disposition은 직접 만든다**: NFC 정규화 → 유니코드 범주 C(제어, 서식, 양방향 제어, 서로게이트) 제거 → `/`·`\` → `_` → 앞뒤 공백·점 제거 → `max_name_chars`를 넘으면 확장자를 지키며 자름 → 저장 확장자로 끝나지 않으면 붙임 → 비면 `download.{ext}`. 헤더는 `filename="<ASCII 대체: 비ASCII·따옴표·역슬래시·%는 _>"; filename*=UTF-8''<퍼센트 인코딩>`이고, 인코딩은 `quote(name, safe="!#$&+-.^_`|~")`(RFC 5987 attr-char만 그대로 두므로 `'`·`*`도 인코딩된다) | 헤더 주입(CR/LF)과 오른쪽-왼쪽 덮어쓰기 문자로 확장자를 위장하는 것(`spec\u202Etxt.exe`)을 막는다. 한글 이름이 깨지지 않는다 | Starlette `FileResponse(filename=)`(ASCII 대체와 제어 문자 처리가 없다), `quote` 기본 safe(`/`를 남긴다) |
| H17 | **텍스트 원문 보기 A-24 `GET /documents/{doc_id}/source/text`**: md·txt만 된다. 파서와 같은 디코딩(`ENCODINGS`)으로 줄 목록을 주고, **블록 → 줄 범위**는 서버가 계산해 준다 | 근거 패널에서 원본의 어느 줄인지 보여 주는 것이 #10의 '근거 원본 열람'이다. 엑셀은 이미 블록에 `sheet`·`cell`이 있어서 줄 범위가 필요 없다 | 마크다운 렌더링(새 라이브러리, XSS), 엑셀 미리보기(새 라이브러리) |
| H18 | **줄 범위는 읽을 때 계산하고, 파서는 바꾸지 않는다**(25 R1). `split_blocks`·`TextParser`·`read_text`는 그대로 둔다. `parsing/text.py`에는 줄 번호를 함께 내는 **별도 함수 `split_spans`**와 바이트를 받는 `decode_text`(같은 `ENCODINGS` 순서)만 더한다. A-24는 보관 원본을 디코딩해 ① `[(k, t) for k, t, _, _ in split_spans(text)] == split_blocks(text)`일 때만(투영이 일치할 때만) ② 현재 검토 payload의 블록 중 `b{i}`의 `kind`·`text`가 `split_spans`의 i번째와 같은 블록에만 줄 범위를 준다. 어느 하나라도 아니면 그 블록(①이면 전부)은 `locations`에서 빠진다 | 파서 코드를 건드리지 않으므로 gold와 파이프라인이 그대로다. 브리프 지침(payload를 바꾸지 않는다)도 지킨다. 지금까지 올라온 문서에도 바로 된다. `split_spans`가 파서와 어긋나거나 파서가 그사이 바뀌면 틀린 줄을 가리키지 않고 비운다(모르면 비운다는 원칙 4와 같은 태도). 판단은 서버가 한다 | `split_blocks`를 `split_spans`의 투영으로 바꾸기(파서 변경, gold 위험), `Block`·`BlockView`에 `line_start`·`line_end` 추가(State·payload 변경, 이전 필요, 기존 문서는 안 됨), 화면이 텍스트 검색(화면 판단, 같은 구절이 둘이면 틀림) |
| H19 | A-24는 payload의 `contract_version`을 검사하지 않는다(409 `PAYLOAD_OUTDATED` 없음) | 모든 버전의 payload에 있는 `blocks[].block_id·kind·text`만 읽는다. 원본 보기를 이전 명령에 묶을 이유가 없다 | A-04처럼 409 |
| H20 | **원본 종류는 서버 값 `source_kind`**(`text`·`spreadsheet`·null)로, `DocumentView`·`PartDocumentRef`에 더한다. 운영 DB의 `storage_key`만 보고 정한다(파일을 열지 않는다). 화면은 이 값으로 '원본 내려받기'와 '원문' 탭을 그린다 | 화면이 확장자로 판단하지 않는다. 목록 20행마다 파일 시스템을 보지 않는다(원격 보관소에서는 비용이 든다). 파일이 사라졌으면 A-23이 404 `SOURCE_MISSING`이고, reconcile이 찾는다 | `has_source: bool` 둘(텍스트 여부를 화면이 확장자로 판단), 목록마다 `stat` |

### 3.3 묶음 업로드

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| H21 | **묶음 업로드는 새 경로 A-25 `POST /upload-batches` 하나다**: multipart로 `archive`(.zip 하나) **또는** `files`(여러 개) + `paths`(같은 수의 상대 경로)를 받는다. 둘 다 같은 항목 검사(H24~H31)를 거친다. A-01은 그대로 단건이고, .zip을 보내면 415(메시지가 묶음 업로드를 안내한다) | A-01 응답은 `DocumentView` 하나다. 압축과 폴더는 둘 다 '이름 붙은 바이트 목록'이라 한 규칙으로 다룰 수 있다 | A-01이 zip도 받음(응답 모양이 둘), 폴더는 A-01 반복 + 묶음 열기/닫기 API(열린 묶음의 상태 관리가 생긴다) |
| H22 | **묶음 키 `batch_id`(ULID)**를 운영 DB `upload_batch`에 두고, `source_doc.batch_id`·`relative_path`로 문서를 잇는다. 표시 번호는 두지 않는다(묶음은 파일 이름과 시각으로 보인다) | 원칙 13. `id_sequence`를 늘리지 않는다 | 표시 번호 `bt-0001` |
| H23 | **협력사는 묶음 단위로 하나**(선택)이고, 협력사 품번 입력은 묶음에 없다. 문서에서 읽은 협력사 품번은 지금처럼 검토의 `confirm_doc_supplier_part_no` 없이는 저장되지 않는다 | 한 협력사가 보낸 꾸러미가 기본 사례다. 협력사는 검토 중 고칠 수 없으므로(DECISIONS '검토 중 협력사 수정' 비목표) 협력사가 섞인 묶음은 나눠 올리라고 안내한다. 원칙 16 그대로다 | 항목마다 협력사(압축에는 붙일 곳이 없다), 매니페스트 파일(형식이 하나 더 생긴다) |
| H24 | **2단계 처리**: 1단계에서 목록 검사 → 항목 읽기 → 내용 검사를 모두 메모리에서 끝내고, 문제가 없을 때만 2단계(보관·기록)를 한다. 1단계에서 실패하면 아무것도 쓰지 않는다 | 손상된 압축에서 앞쪽 몇 건만 등록되는 일을 없앤다. 메모리는 상한(압축 20MB + 해제 합 50MB)으로 묶인다 | 읽으면서 바로 등록(부분 등록이 흔해진다) |
| H25 | **상한**: 압축 크기 `upload.batch.max_archive_bytes` 20MB, ZIP 목록 항목 수 **`upload.max_zip_entries` 500**(디렉터리·건너뛴 항목 포함, 묶음·xlsx 공통, H46), 등록 항목 수 `max_members` 50, 등록 항목의 해제 크기 합 `max_unpacked_bytes` 50MB, 상대 경로 길이 `max_path_chars` 1024, 동시 묶음 처리 `max_concurrent` 2. 항목 하나의 상한은 기존 `upload.max_bytes`(5MB)와 `max_name_chars`. 검사 순서: EOCD의 항목 수(H46) → 목록의 선언 크기 합 → **항목마다 `min(max_bytes, max_unpacked_bytes − 지금까지 읽은 합) + 1`바이트까지만 읽고, 누적이 합계를 넘으면 바로 멈춰 413**(db R2) | 압축 폭탄은 '출력 크기'를 묶으면 막힌다. 남은 합계로 읽기를 줄이면 거짓 선언 크기로도 합계를 넘겨 읽을 수 없다. 선언 크기가 거짓이면 `zipfile`이 선언 크기까지만 내고 CRC 오류를 낸다(→ 422 `ARCHIVE_INVALID`). 처리 대기열(`api.max_queue` 20)보다 큰 묶음은 '업로드는 한 번에, 처리는 나눠서'다(H34) | 상한 없음, 항목마다 `max_bytes`까지 읽기(합계를 넘겨 읽을 수 있다) |
| H26 | **압축률 상한은 두지 않는다**(슈퍼바이저 확정) | 위의 절대 상한(항목당, 합계, 항목 수)이 자원을 묶으므로 비율 상한은 안전에 더하는 것이 없다. 반복이 많은 텍스트 표(md)는 100배 넘게 압축되므로 비율 상한은 정상 문서를 거부한다 | 비율 100·1000(오탐, 매직 넘버) |
| H27 | **압축 안의 압축은 풀지 않는다**: 확장자가 zip·7z·rar·tar·gz·tgz·bz2·xz면 `nested_archive`로 건너뛴다. **xlsx는 압축이 아니라 문서다**: 묶음 모듈은 xlsx 항목을 열지 않고 매직 바이트만 본다(`not_xlsx`). 압축 해제 크기와 항목 수 검사는 parse 때 `ExcelParser._check_archive`가 한다(H46) | 재귀가 없으면 폭탄 깊이 문제가 없다. xlsx가 ZIP이라는 사실과 '압축 묶음'을 섞지 않는다 | 한 단계까지 풀기 |
| H28 | **경로 정규화**: 이름의 `\`을 `/`로 바꾼다 → 범주 Cc·Cf 문자(제어, 양방향 제어, 영폭 문자)가 있으면 `unsafe_path` → 비슷하게 생긴 구분자(`LOOKALIKE_SEPARATORS`: U+2215 나눗셈 빗금, U+2044 분수 빗금, U+FF0F 전각 `／`, U+FF3C 전각 `＼`, U+29F8)가 있으면 `unsafe_path` → `/`로 시작(절대 경로), `//`(UNC), 어느 조각이든 `:`(드라이브 문자 `C:`, NTFS 대체 스트림 `a.md:x`)이면 `unsafe_path` → 조각으로 나눠 빈 조각과 `.`을 버리고, `..`이 있으면 `unsafe_path` → 조각마다 NFC → `max_path_chars`를 넘으면 `unsafe_path`. 정규화한 이름은 파일 시스템 경로로 쓰지 않는다(H2). 그래서 `CON.md`는 표시 이름 그대로 받고, `a.md.`·`a.md `는 확장자가 `md`가 아니어서 `unsupported_type`이다(끝의 점·공백을 지우는 Windows 규칙을 흉내 내지 않는다) | 저장 경로에 쓰지 않으므로 zip slip은 원천 차단이다. 그래도 표시와 `relative_path`에 위험하거나 오해할 이름을 남기지 않는다. macOS가 만든 압축은 한글이 NFD라 NFC로 맞춰야 이름이 정상으로 보이고 중복 판단이 맞다. 전각 빗금은 NFC로 바뀌지 않아 경로 구분자처럼 보이는 위장이 된다 | `..`만 지우고 나머지 허용, 거부 대신 이름 고치기, NFKC(이름을 바꾼다) |
| H29 | **이름 인코딩**: 범용 플래그 비트 11(0x800)이 있으면 UTF-8 그대로 쓴다. 없으면 `orig_filename.encode("cp437")`로 원래 바이트를 되살려 UTF-8(엄격) → cp949(엄격) 순으로 해석하고, 둘 다 안 되면 cp437 해석을 그대로 쓴다. `ZipFile(metadata_encoding=)`은 쓰지 않는다(항목마다 플래그가 다를 수 있다) | 한국 Windows 탐색기·알집·반디집은 cp949를 플래그 없이 쓰고, macOS는 UTF-8을 플래그 없이 쓰기도 한다. cp437은 256바이트 전체에 대응하므로 되살릴 때 손실이 없다. Windows의 `zipfile`이 `filename`의 역슬래시를 바꾸므로 `orig_filename`만 쓴다. 텍스트 파서의 `ENCODINGS` 순서와 같은 생각이다 | cp437 그대로(한글 깨짐), chardet류(의존성), Info-ZIP 유니코드 경로 확장 필드(0x7075) 해석(9절 후속) |
| H30 | **건너뛰는 항목**(묶음은 계속하고 이유를 남긴다): `unsafe_path`, `system_file`(어느 조각이든 `__MACOSX`·`.DS_Store`·`Thumbs.db`·`desktop.ini`(대소문자 무시), `.`으로 시작(숨김, AppleDouble `._x`), `~$`로 시작(Office 잠금 파일)), `symlink`(**`create_system == 3`(Unix)이고** 외부 속성 상위 16비트가 S_IFLNK), `encrypted`(플래그 비트 0), `unsupported_compression`(stored·deflated가 아님. AES 99 포함), `nested_archive`, `unsupported_type`, `name_too_long`, `too_large`, `empty`(0바이트), `not_xlsx`(xlsx인데 ZIP 매직이 아님), `duplicate_path`. 디렉터리 항목은 조용히 무시한다(항목 수에는 센다). 이름 목록은 코드 상수다(`ALLOWED_EXTENSIONS`·`ENCODINGS` 선례를 따른다. 숫자 상한만 settings에 둔다) | 정상 압축에 흔히 섞이는 OS 찌꺼기는 실패가 아니다. bzip2·lzma는 폭탄 비율이 더 크고 협력사 문서에 쓸 이유가 없어 공격면만 넓힌다. Windows·DOS가 만든 항목의 외부 속성 상위 비트는 뜻이 달라 S_IFLNK로 잘못 읽힐 수 있다 | 하나라도 있으면 전체 거부, 목록을 settings에 둠(임계값이 아닌 정책 이름표가 설정 파일에 섞인다), 시스템 종류와 상관없이 상위 비트 판정 |
| H31 | **중복 경로**: NFC + casefold가 같은 경로가 둘 이상이면 **모두** `duplicate_path`로 건너뛴다. 내용(해시)이 같은데 이름이 다르면 둘 다 등록한다(A-01처럼 `duplicate_of`로 알린다) | 같은 이름 항목이 둘이면 도구마다 다른 것을 풀어서 '사람이 본 파일'과 '등록된 파일'이 갈릴 수 있다(밀반입 수법). 어느 쪽이 맞는지 서버가 고르지 않는다. Windows·macOS는 대소문자를 구분하지 않는 파일 시스템이라 폴더에서도 같은 기준이 맞다 | 처음 것 등록(임의 선택), 마지막 것(zipfile `namelist` 동작) |
| H32 | **실패 정책**(표 6.2): 요청·목록·읽기 단계 실패는 묶음 전체 4xx이고 아무것도 쓰지 않는다. 등록할 항목이 0이면 422 `ARCHIVE_EMPTY`(건너뛴 목록을 details에 담는다). 2단계(보관·기록) 도중 서버 오류가 나면, 이미 등록한 문서는 각자 온전한 문서로 남고 묶음은 `registering`으로 남아 reconcile이 보고한다. 다시 올리면 새 묶음이 되고 앞의 문서는 `duplicate_of`로 보인다 | 문서마다 doc_id·review_id가 따로라 부분 등록도 정합하다. 파일 보관과 운영 DB를 한 트랜잭션으로 묶을 수 없으므로 원칙 8의 멱등 키로 대신한다 | 2단계 되돌리기(파일·행을 지우는 정리가 파괴 작업이 된다) |
| H33 | **묶음 순서와 이름**: 등록은 정규화 경로(casefold) 순이라 doc_no가 결정적이다. 묶음 이름은 압축이면 압축 파일의 표시 이름, 폴더면 모든 경로가 공유하는 첫 조각(없으면 "폴더")이다. 폴더의 `relative_path`는 첫 조각(폴더 이름)을 포함한다 | 같은 입력이면 같은 결과가 나온다. 사용자가 고른 폴더 이름이 보인다 | 업로드 순서 |
| H34 | **처리 시작은 자동으로 하지 않는다**: A-25는 문서를 `uploaded`로 만들고 끝난다. 화면이 문서마다 A-02를 부르고, 첫 429에서 나머지 처리 요청을 멈춘다. 문서 현황(S-02)에 `uploaded`용 '처리 시작'(A-02) 버튼을 더한다 | 묶음 50건은 대기열 20을 넘는다. 서버가 대기열을 넘겨 받으면 묶음 요청이 실행기 규칙을 품게 된다. 지금도 A-02가 429면 문서가 uploaded로 남는데 화면에서 다시 시작할 길이 없다(1.2절) | A-25가 들어가는 만큼 대기열에 넣기(일부만 처리, 규칙이 둘), 대기열 상한을 묶음 크기로 |
| H35 | 폴더 업로드에서는 `paths[i]`의 마지막 조각과 `files[i]`의 표시 이름이 같아야 한다(다르면 422 `INVALID_REQUEST`, `details.reason: path_name_mismatch`). 화면은 지원 확장자와 기존 크기 검사를 통과한 파일만 보내고, 서버는 모든 검사를 다시 한다 | 순서가 어긋난 요청을 막는다. 지원하지 않는 큰 파일(CAD, PDF)을 보내지 않아 요청이 작아진다. 화면의 사전 검사는 지금 A-01과 같은 수준이고, 최종 판단은 서버가 한다 | 화면이 아무것도 거르지 않음(대역폭, 본문 상한에 걸림), 화면이 숨김 파일까지 거름(서버 판단과 갈림) |
| H36 | **동시 묶음 처리 상한**: 프로세스 안 `ConcurrencyGate(upload.batch.max_concurrent)`(기다리지 않는 세마포어). 넘으면 429 `UPLOAD_BUSY`이고 아무것도 쓰지 않는다 | FastAPI 스레드 풀(기본 40)에서 묶음이 동시에 돌면 메모리가 묶음당 70MB씩 는다. 실행기와 같은 '프로세스 하나' 전제다(app.py 주석) | 상한 없음, 묶음도 실행기 대기열로(업로드 응답이 비동기가 되어 화면 흐름이 바뀐다) |
| H37 | 원본 압축은 `archives/{batch_id}.zip`으로 보관한다(문서마다 따로도 보관하므로 두 벌이 된다). 폴더 묶음은 보관할 원본 묶음이 없다 | 협력사가 '보낸 그대로'의 감사 기록이다(건너뛴 항목 포함). 압축 상한이 20MB라 비용이 작다 | 압축 버리기 |

### 3.4 정합·이전

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| H38 | **reconcile 원본 보관 검사(가번호 10)**는 모두 보고만 한다: 10a 키는 있는데 파일 없음, 10b 크기가 `size_bytes`와 다름(기본은 `stat`만), 10b' `--verify-sources`면 전부 스트리밍으로 읽어 SHA-256 비교, 10c 보관소에만 있는 파일(어느 행도 가리키지 않는 키. 출력에 "업로드 중이거나 같은 보관 폴더를 쓰는 다른 운영 DB(Studio·평가)의 파일일 수 있음"), 10d `storage_key`가 없는 문서(`registry migrate sources --apply` 안내), 10e `registering`으로 남은 묶음. 모두 어긋남 수에 넣는다(10d 포함, 슈퍼바이저 확정). 한 문서가 10a와 10b에 겹쳐 세지 않는다(파일이 없으면 10a만). `--apply`는 이 검사에서 아무것도 고치지 않는다 | 파일은 다시 만들 수 없고, 고아 파일 삭제는 파괴 작업이다. 해시 전수 검사는 문서 수 × 5MB를 읽으므로 선택으로 둔다 | `--apply`가 고아 삭제, 해시 검사를 기본으로, 10d를 정보로만 |
| H39 | **새 명령 `registry migrate sources [--apply]`**(기본 dry run, 멱등): `storage_key`가 null인 행마다 `path`를 찾는다(그대로 먼저, 상대 경로면 `PROJECT_ROOT` 기준도 본다). 해시가 같으면 `--apply`에서 `put(doc_key(doc_id, ext))`을 한 뒤 `storage_key`를 조건부로 채운다. 파일이 이미 보관소 위치에 있으면(지금 `data/uploads`의 43개) `put`이 멱등이라 키만 채운다. 없거나 해시가 다르면 보고만 한다. `path`는 바꾸지 않는다. **이전한 옛 CLI 행 중 이미 시작한 검토 건의 retry는 체크포인트의 원래 위치(`source_path`)를 읽는다.** 보관본은 내려받기·원문 보기·아직 시작하지 않은 문서의 A-02에 쓰인다 | 이전은 명시 명령으로만 한다(CR-002 방식). 기존 CLI 문서도 원본이 그대로면 보관된다. State는 바꾸지 않는다 | 엔진 시작 때 자동 채우기(파일을 읽는 부수 효과), path 갱신(H12), 체크포인트 고쳐 쓰기(State 변경) |
| H40 | 운영 순서(`ops_commands.MIGRATE_ORDER`)에 `registry migrate sources --apply`를 `review-payloads` 다음, `reconcile` 앞에 넣는다 | 순서는 하나로 고정한다(PRD #ops-db). reconcile 10d는 그 뒤에도 남은 것만 보인다 | 별도 안내 |
| H41 | 운영 DB 변경은 새 표 `upload_batch`, `source_doc` 컬럼 셋(`storage_key`·`batch_id`·`relative_path`), 인덱스 둘(H49)이다. 기존 파일에는 `_ADD_COLUMNS`의 고정 DDL과 새 `_ADD_INDEXES`(`CREATE [UNIQUE] INDEX IF NOT EXISTS`)를 쓴다. `source_doc.batch_id`에는 외래 키를 두지 않는다 | D22와 같은 방식이다. SQLite `ALTER TABLE ADD COLUMN`으로 고친 기존 DB와 `create_all`로 만든 새 DB의 스키마가 같아야 한다(외래 키를 두면 새 DB에만 생긴다). PostgreSQL에서도 같은 DDL이 돈다 | 외래 키(새·기존 DB가 갈림), Alembic(의존성) |
| H49 | **`storage_key` 고유 인덱스**: `source_doc`에 `uq_source_doc_storage_key`, `upload_batch`에 `uq_upload_batch_storage_key`(둘 다 `unique=True` 인덱스. null은 여러 개 허용, SQLite·PostgreSQL 같음). 모델의 `__table_args__`에 같은 이름의 `Index`를 선언해, `create_all`로 만든 새 DB에서는 `IF NOT EXISTS`가 건너뛴다 | 두 행이 한 파일을 가리키면 reconcile·내려받기의 전제(행 하나에 파일 하나)가 깨진다. 키는 doc_id에서 나오므로 정상 경로에서는 위반이 없고, `migrate sources`의 잘못된 재실행을 DB가 막는다 | 고유 제약 없음, 컬럼 `unique=True`(SQLite 자동 인덱스 이름이 달라 기존 DB와 갈린다) |

### 3.5 입구 보호와 압축 검사(v2)

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| H44 | **요청 본문 크기 미들웨어** `src/registry/api/body_limit.py`(표준 라이브러리만 쓰는 순수 ASGI 미들웨어, 파이프라인 규칙 없음). 상한은 **경로별 표** settings `api.body_limit.routes`(`method`, `path`, `max_bytes`)이고, 표에 없으면 `default_bytes`다. `path`는 `/api/v1/documents`처럼 정확한 경로이거나 `{name}` 자리 표시가 있는 틀(`/api/v1/drafts/{review_id}`)이다. 검사는 둘이다: `Content-Length`가 상한을 넘으면 본문을 받기 전에 413, 없거나(청크 전송) 거짓이면 `receive`를 감싸 누적 바이트가 넘는 순간 `BodyTooLarge`를 던져 응답이 시작되기 전이면 413을 보낸다. 오류 본문은 기존 형식 `{"error": {"code": "REQUEST_TOO_LARGE", "message", "details": {"max_bytes"}}}`이다. 상한은 요청 때 `app.state.services.settings`에서 읽는다(테스트가 넣은 설정이 그대로 먹는다). CR-005는 검색 경로(`POST /api/v1/parts/search`) 한 줄을 표에 더한다 | Starlette는 본문을 다 받아 임시 파일에 둔 뒤에야 핸들러가 돈다(1.3절). 앱 상한(`read_capped`)은 디스크를 다 쓴 다음이다. 경로마다 숫자를 코드에 두지 않는다(원칙 1). 표는 다른 CR이 줄 하나로 넓힐 수 있다 | 리버스 프록시에만 맡김(개발·데모 서버가 무방비), 라우트마다 의존성으로 검사(본문을 받은 뒤라 늦다), Starlette `max_part_size` 조정(파일 파트에는 안 걸린다) |
| H45 | **내려받기 스트리밍과 게이트**: A-23·A-27은 `open`으로 청크(`STREAM_CHUNK_BYTES` 64KiB, 지금 `sha256_of`와 같은 크기. 상수로 묶는다)를 읽어 해시를 먼저 확인하고(H7), `StreamingResponse`로 다시 청크를 보낸다. A-23·A-24·A-27은 `ConcurrencyGate(api.max_concurrent_downloads)` 자리를 잡고, 없으면 429 `DOWNLOAD_BUSY`다. 자리는 스트림 생성기의 `finally`에서 놓는다(클라이언트가 끊어도 놓인다) | 스레드 40개 × 20MB를 메모리에 올리고 매번 해시하면 서버가 무거워진다(db R5). A-24는 텍스트 전체(≤ 5MB)를 디코딩해야 하므로 `max_bytes + 1`까지만 읽는다 | 매번 전체를 메모리에 올림, 게이트 없음 |
| H46 | **EOCD 선검사** `src/registry/parsing/zipdir.py`의 `zip_directory(source) -> ZipDirectory(entries, cd_size, cd_offset)`(바이트나 경로를 받음). `ZipFile`을 열기 전에 꼬리 `22 + 65535`바이트에서 EOCD(`PK\x05\x06`)를 찾아 항목 수·중앙 디렉터리 크기·위치를 읽는다. 값이 0xFFFF·0xFFFFFFFF면 zip64 EOCD 위치 표시(`PK\x06\x07`) → zip64 EOCD(`PK\x06\x06`)의 8바이트 값을 읽는다. 항목 수가 `upload.max_zip_entries`를 넘거나, 중앙 디렉터리 크기·위치가 파일 길이를 벗어나거나, 항목 수가 `cd_size // 46`(중앙 디렉터리 항목 최소 크기)보다 크면 거부한다. A-25는 413 `ARCHIVE_LIMIT`(`limit: "entries"`)·422 `ARCHIVE_INVALID`, **xlsx `_check_archive`도 같은 함수를 먼저 부르고** 넘으면 `ParseError`다(나머지 크기 합 검사는 그대로) | `ZipFile()`이 열 때 중앙 디렉터리 전체를 객체로 만드는 비용을 항목 수 검사 앞에서 끊는다(db D1). xlsx도 같은 공격면이다. xlsx 파서 동작은 '항목 500개 초과 거부'라는 새 거부 경로 하나만 생긴다. gold xlsx 셋은 항목이 수십 개라 결과가 같고, gold 76건 그대로를 완료 기준으로 확인한다 | `ZipFile` 연 뒤 `len(infolist())`(늦다), xlsx는 그대로(같은 구멍이 남는다), 묶음과 xlsx 상한을 따로(설정 하나가 더 생기고 뜻이 같다) |
| H47 | **`zipfile` 예외는 넓게 잡는다**: `archive.py`의 열기·목록·읽기는 `ARCHIVE_ERRORS = (zipfile.BadZipFile, zipfile.LargeZipFile, struct.error, ValueError, EOFError, OverflowError, UnicodeDecodeError, NotImplementedError, RuntimeError, zlib.error, OSError, KeyError, IndexError)`를 `ArchiveInvalid`로 바꾼다(→ 422). `except Exception`은 쓰지 않는다(코드 결함을 가리지 않게). 시드를 고정한 손상 퍼징 테스트로 '성공 또는 `ArchiveInvalid`만'을 고정한다 | 좁게 잡으면 손상된 압축 하나로 500이 난다(db D2). 퍼징이 빠진 예외 종류를 찾는다 | `BadZipFile`만, `except Exception` |
| H48 | **Studio 분리**: 커밋되는 `.env.studio`에 `SOURCE_STORE_DIR=data/studio/uploads` 한 줄을 더한다(U1. 기존 줄과 비밀 값은 건드리지 않는다). `.env.example`에는 주석 줄 `# SOURCE_STORE_DIR=data/uploads`를 더한다. README Studio 절에 한 문장을 쓴다 | Studio는 운영 DB(`data/ops.studio.sqlite`)를 따로 쓰는데 보관 폴더가 같으면 운영 reconcile 10c가 Studio 파일을 고아로 본다(25 R3, db D3). 평가 경로는 `start_run`이라 해당 없다 | 10c 문구만 고치기(오탐이 남는다) |
| H50 | **CLAUDE.md는 고치지 않는다**(25 D1). 명령어·`run` 설명·원칙 16 보충·CLI 업로드 상한의 개정 문안을 10절에 두고, 사용자가 반영한다 | CLAUDE.md는 사용자가 소유하는 규칙 문서다 | U5가 직접 수정 |

### 3.6 다른 CR과의 연결

| # | 결정 | 근거 |
|---|---|---|
| H42 | **#13(CR-007)**: 온톨로지 스냅샷의 원본은 Neo4j에 둔다(CR-007 V1). 후속 `registry ontology export`가 이 Protocol 위에 올 수 있도록, 키 체계를 접두사로 넓힐 자리(예: `ontology/{version}.json`)만 9절에 적는다. 이번에는 `KEY_PATTERN`을 넓히지 않는다 | 쓰는 곳이 없는 키를 허용하면 검사가 느슨해진다 |
| H43 | API 번호는 **A-23~A-27(가번호)**, reconcile 검사 번호는 **10(가번호)**이다(슈퍼바이저 확정, C0에서 묶음 전체 번호를 확정한다). CR-007이 A-19~A-22를 가번호로 쓰므로 겹치지 않게 그 뒤를 쓴다 | 병렬 설계 |
| H51 | 본문 크기 미들웨어의 경로 표(H44)는 CR-005가 한 줄을 더하는 공용 설정이다. 표의 모양(`method`·`path`·`max_bytes`)을 바꾸려면 슈퍼바이저와 정한다 | 여러 CR이 같은 표를 쓴다 |

---

## 4. 계약 변경, API, 저장소 변경

### 4.1 계약(`src/registry/contracts.py`, C0 코드 조각)

`CONTRACT_VERSION` "3" → "4"는 묶음 전체에서 C0가 한 번 올린다. **`ReviewPayload`·`BlockView`는 바꾸지 않는다.** 그래서 저장된 payload는 `registry migrate review-payloads --apply`의 버전 값 올리기만으로 검증된다(이 CR이 더하는 변환 규칙은 없다). `DraftView.document`는 `DocumentView`라 새 필드가 보이지만, DraftView는 읽을 때 만드는 뷰다.

**새 응답 필드는 모두 `= None` 기본값을 준다**(CR-004 D24와 같은 방식). 응답 모델은 serialization 스키마로 내보내므로 생성되는 TS 타입에서는 여전히 필수이고(`contract.gen.ts`는 기본값과 상관없이 같다), C0만 머지된 상태에서도 기존 `document_view`·`documents_by_ids`가 그대로 돈다. **C0는 `views.py`를 건드리지 않는다.** 값은 U1이 채우고 U1 테스트가 '항상 채워진다'를 지킨다.

```python
# ---------------------------------------------------------------- 원본 보관·묶음 업로드(CR-006)
SourceKind = Literal["text", "spreadsheet"]  # sources.media.SOURCE_KINDS와 같다(get_args 비교 테스트)
UploadBatchKind = Literal["archive", "folder"]  # uploads.batch.BATCH_KINDS와 같다
UploadBatchStatus = Literal["registering", "complete"]  # uploads.batch.BATCH_STATUSES와 같다
BatchSkipReason = Literal[
    "unsafe_path", "system_file", "symlink", "encrypted", "unsupported_compression", "nested_archive",
    "unsupported_type", "name_too_long", "too_large", "empty", "not_xlsx", "duplicate_path",
]  # uploads.batch.SKIP_REASONS와 같다(get_args 비교 테스트)
TextEncoding = Literal["utf-8-sig", "cp949"]  # parsing.text.ENCODINGS와 같다(get_args 비교 테스트)


class UploadBatchRef(ContractModel):
    batch_id: str  # ULID
    kind: UploadBatchKind
    filename: str  # 압축 파일의 표시 이름 또는 폴더 이름(표시용)


class DocumentView(ContractModel):
    # ... 기존 필드 그대로(doc_id … proposal_state, uploaded_at, updated_at) ...
    # 아래 셋은 기존 필드 뒤에 붙인다. 기본값은 C0 단독 머지를 위한 것이고, 응답에서는 U1 이후 항상 채운다(CR-004 D24 방식)
    source_kind: SourceKind | None = None  # 보관된 원본의 종류. null이면 원본이 보관되지 않았다(A-23·A-24는 404 SOURCE_NOT_STORED)
    batch: UploadBatchRef | None = None  # 묶음 업로드(A-25)로 올린 문서면 그 묶음. 단건 업로드(A-01)·CLI는 null
    relative_path: str | None = None  # 묶음 안의 정규화한 상대 경로(표시용, '/' 구분). 묶음이 아니면 null


class PartDocumentRef(ContractModel):
    # ... 기존 필드 그대로(doc_id, doc_no, filename, review_id, review_no, linked_at) ...
    source_kind: SourceKind | None = None  # A-09 연결 문서의 원본 내려받기 표시용. DocumentView.source_kind와 같은 뜻


class SourceLineRange(ContractModel):
    line_start: int = Field(ge=1)  # 1부터, 포함
    line_end: int = Field(ge=1)  # 포함. line_start 이상


class SourceTextView(ContractModel):
    """A-24. 보관된 텍스트 원본(md·txt)을 파서와 같은 디코딩으로 줄 단위로 준다. 렌더링하지 않은 글자 그대로다."""

    doc_id: str
    filename: str
    encoding: TextEncoding  # 디코딩에 쓴 인코딩(파서와 같은 순서로 처음 성공한 것)
    lines: list[str]  # CRLF·CR을 LF로 맞춘 뒤 나눈 줄. lines[0]이 1번 줄
    # split_spans 투영이 split_blocks와 같을 때, 현재 검토 payload의 블록 중 block_id·kind·text가 같은 블록만.
    # payload가 없거나 투영이 다르면 빈 dict
    locations: dict[str, SourceLineRange]


class BatchSkipView(ContractModel):
    path: str  # 정규화한 상대 경로. 정규화할 수 없었으면(unsafe_path) 원래 이름의 범주 C 문자를 '?'로 바꾸고 max_path_chars로 자른 값
    reason: BatchSkipReason


class UploadBatchView(ContractModel):
    """A-25·A-26. 묶음 하나와 그 묶음으로 등록한 문서."""

    batch_id: str
    kind: UploadBatchKind
    filename: str
    supplier: str | None
    status: UploadBatchStatus  # registering은 등록 중이거나 등록 도중 멈춘 묶음(reconcile 검사 10e)
    archive_stored: bool  # 압축 원본을 A-27로 내려받을 수 있다(archive만 true). 파일이 사라졌으면 A-27이 404 SOURCE_MISSING
    documents: list[DocumentView]  # relative_path 순(casefold)
    skipped: list[BatchSkipView]  # 원래 목록 순
    uploaded_at: str
```

- 새 모델(`SourceTextView`, `UploadBatchView` 등)은 C0와 같은 때 생기고 쓰는 곳이 새 경로뿐이라 기본값이 필요 없다
- 요청 모델은 없다. A-25는 A-01처럼 multipart 폼이다(4.2절)
- 예시(`contract_examples.py`, C0): `DocumentView`가 들어가는 예시에 새 필드 셋(단건: `source_kind: "text"`, `batch: null`, `relative_path: null`), 새 예시 `SourceTextView`(locations 2개), `UploadBatchView`(archive, 문서 2건, 건너뜀 `system_file`·`unsupported_type` 각 1건)
- C0 소유 파일: `contracts.py`, `contract_examples.py`, `contracts/`(생성), `web/src/contract.gen.ts`(생성), `tests/unit/test_contracts.py`. `views.py`는 아니다

### 4.2 웹 API(PRD #web-api, 가번호 A-23~A-27)

| 번호 | 메서드·경로 | 동작 | 저장소 | 응답·오류 |
|---|---|---|---|---|
| (공통) | 모든 경로 | 본문 크기 미들웨어(H44). `Content-Length` 또는 누적 바이트가 경로 표의 상한을 넘으면 본문을 받기 전에(또는 넘는 순간) 막는다 | 없음 | 413 `REQUEST_TOO_LARGE`(`details: {max_bytes}`) |
| A-01(변경) | `POST /documents` | 검사를 `uploads.policy`로 옮기고, 보관은 `service.register_upload`(보관소 `put` → `source_doc` 기록, `storage_key` 포함)가 한다. 표시 이름이 `upload.max_name_chars`를 넘으면 422. `.zip`은 415이고 메시지가 '압축 파일은 묶음 업로드로'를 안내한다 | `SourceFileStore`, `OpsRepo` | 기존 + 422 `FILENAME_TOO_LONG`(`details: {max_chars}`), 413 `REQUEST_TOO_LARGE`(미들웨어) |
| A-23 | `GET /documents/{doc_id}/source` | 원본 내려받기(H14~H16, H45). 운영 DB 행 → `storage_key` → 게이트 → 스트리밍 해시 비교 → 청크 전송 | `OpsRepo.get_source_doc`, `SourceFileStore.open` | 200 바이트(허용 목록의 Content-Type, attachment), 404 `DOCUMENT_NOT_FOUND`, 404 `SOURCE_NOT_STORED`(`details: {doc_id, command: "registry migrate sources --apply"}`), 404 `SOURCE_MISSING`(`details: {doc_id, command: "registry reconcile"}`), 409 `SOURCE_MISMATCH`(`details: {doc_id, command: "registry reconcile --verify-sources"}`), 429 `DOWNLOAD_BUSY`(`details: {max_concurrent}`) |
| A-24 | `GET /documents/{doc_id}/source/text` | 텍스트 원문과 블록 → 줄 범위(H17~H19). 게이트 안에서 `max_bytes + 1`까지 읽고 해시를 확인한 뒤 디코딩한다 | 위 + `OpsRepo.task_of_doc`·`current_payload` | 200 `SourceTextView`, A-23의 404·409·429, 415 `SOURCE_NOT_TEXT`(`details: {doc_id, source_kind}`. 엑셀), 415 `SOURCE_NOT_TEXT`(`details.reason: "encoding"`. 두 인코딩 모두 실패) |
| A-25 | `POST /upload-batches` (multipart: `archive`? 또는 `files`[] + `paths`[], `supplier`?) | 묶음 업로드(H21~H37). 검사 순서는 아래에 | `SourceFileStore`, `OpsRepo` | 201 `UploadBatchView`, 아래 오류 |
| A-26 | `GET /upload-batches/{batch_id}` | 묶음 하나(문서·건너뜀) | `OpsRepo.get_upload_batch`·`tasks_of_batch` | 200 `UploadBatchView`, 404 `BATCH_NOT_FOUND` |
| A-27 | `GET /upload-batches/{batch_id}/source` | 압축 원본 내려받기(A-23과 같은 헤더·검사·게이트) | `OpsRepo.get_upload_batch`, `SourceFileStore.open` | 200 `application/zip`, 404 `BATCH_NOT_FOUND`, 404 `SOURCE_NOT_STORED`(폴더 묶음), 404 `SOURCE_MISSING`, 409 `SOURCE_MISMATCH`, 429 `DOWNLOAD_BUSY` |

**A-25 검사 순서**(앞에서 막히면 아무것도 쓰지 않는다)

0. 본문 크기 미들웨어(경로 표의 A-25 행). 넘으면 413 `REQUEST_TOO_LARGE`
1. `archive`와 `files`가 둘 다 있거나 둘 다 없으면 422 `INVALID_REQUEST`(`details.reason: "archive_or_files"`). 폴더인데 `len(paths) != len(files)`이면 422(`paths_mismatch`)
2. 묶음 게이트(H36) 자리를 잡는다. 없으면 429 `UPLOAD_BUSY`(`details: {max_concurrent}`). 아래 모든 단계는 자리 안에서 하고, 끝나면 놓는다
3. 협력사 → 422 `UNKNOWN_SUPPLIER`(`service.check_supplier`. 무거운 읽기 전에 본다)
4. 압축: 표시 이름의 확장자가 `zip`이 아니면 415 `UNSUPPORTED_FILE_TYPE` → `max_archive_bytes + 1`까지 읽어 넘으면 413 `FILE_TOO_LARGE`(`details: {max_bytes}`) → 매직(`PK\x03\x04`, 빈 압축은 `PK\x05\x06`)이 아니면 415 → **EOCD 선검사(H46)**: 항목 수가 넘으면 413 `ARCHIVE_LIMIT`(`details: {limit: "entries", max, actual}`), EOCD가 없거나 값이 파일과 맞지 않으면 422 `ARCHIVE_INVALID` → `zipfile.ZipFile` 열기·목록에서 `ARCHIVE_ERRORS`(H47)면 422 `ARCHIVE_INVALID`(`details.reason`: 예외 이름)
   폴더: 파트 수가 `max_zip_entries`를 넘으면 413(`limit: "entries"`). 파트마다 `paths[i]`의 마지막 조각과 표시 이름이 다르면 422(`path_name_mismatch`, `details.index`). 내용은 `max_bytes + 1`까지만 읽는다(넘으면 그 항목만 `too_large`)
5. 항목 계획(순수 함수 `plan_entries`): 정규화·건너뜀 판정(내용을 보지 않는 이유들)과 중복 경로. 받을 항목 수가 `max_members`를 넘으면 413(`limit: "members"`), 선언 크기 합이 `max_unpacked_bytes`를 넘으면 413(`limit: "unpacked_bytes"`)
6. 받을 항목을 경로 순으로 읽는다. 항목마다 `min(max_bytes, max_unpacked_bytes − 읽은 합) + 1`바이트까지만 읽고, 누적이 합계를 넘으면 그 자리에서 413(`unpacked_bytes`)(H25). 항목의 실제 크기가 `max_bytes`를 넘으면 그 항목은 `too_large`. `ARCHIVE_ERRORS`면 422 `ARCHIVE_INVALID`
7. 내용 검사(`too_large`·`empty`·`not_xlsx`)로 더 건너뛴다. 남은 항목이 0이면 422 `ARCHIVE_EMPTY`(`details: {skipped: [{path, reason}]}`)
8. 2단계: `batch_id = new_ulid()` → (압축이면) `put(archive_key)` → `add_upload_batch(status=registering)` → 경로 순으로 항목마다 `register_upload(..., status="uploaded", batch_id, relative_path, filename=마지막 조각)` → `finish_upload_batch(member_count, skipped)`(status complete) → 201

`SourceFileStore` 쓰기 오류나 운영 DB 오류는 다른 라우트처럼 500으로 끝난다(H32). 파일을 먼저 쓰고 행을 나중에 쓰는 순서는 A-01과 같다. 그래서 중간에 멈추면 '행이 없는 파일'(검사 10c)은 생길 수 있어도 '파일이 없는 행'은 생기지 않는다.

**공통**

- `ERROR_RESPONSES`는 그대로다(400·404·409·413·415·422·429). A-23·A-27의 200은 OpenAPI에 `responses={200: {"content": {"application/octet-stream": {}}}}`로 적는다(실제 Content-Type은 허용 목록 값)
- 라우트는 `api/sources.py`·`api/batches.py`의 함수를 부르고 응답만 한다. 체크포인터는 읽지 않는다(A-24는 운영 DB `review_payload`만 읽는다)
- 경로 매개변수 `doc_id`·`batch_id`는 운영 DB 기본키 조회에만 쓴다. 형식이 이상하면 행이 없으므로 404다

### 4.3 보관소·미들웨어·압축 모듈

```python
# src/registry/sources/store.py (U1)
"""원본 보관소(CR-006). 키는 서버가 만든 상대 키뿐이다. 노드는 읽지 않는다(RegistryContext.sources, 정적 테스트)."""

DOC_EXTENSIONS = ("md", "txt", "xlsx")  # uploads.policy.ALLOWED_EXTENSIONS와 같다(테스트로 고정)
ULID_CHARS = "[0-9A-HJKMNP-TV-Z]{26}"
KEY_PATTERN = re.compile(rf"^(?:{ULID_CHARS}\.(?:md|txt|xlsx)|archives/{ULID_CHARS}\.zip)$")
STREAM_CHUNK_BYTES = 1 << 16  # 스트리밍 해시·전송 청크. service.sha256_of도 이것을 쓴다


class InvalidSourceKey(ValueError): ...
class SourceMissing(LookupError): ...
class SourceKeyConflict(RuntimeError):
    """같은 키에 다른 내용이 이미 있다. 덮어쓰지 않는다."""


@dataclass(frozen=True)
class StoredSource:
    key: str
    sha256: str  # 소문자 16진수 64자
    size_bytes: int


def doc_key(doc_id: str, ext: str) -> str: ...  # f"{doc_id}.{ext.lower()}", KEY_PATTERN 검사
def archive_key(batch_id: str) -> str: ...  # f"archives/{batch_id}.zip"
def ext_of_key(key: str) -> str: ...
def sha256_stream(stream: BinaryIO) -> tuple[str, int]: ...  # (해시, 크기). STREAM_CHUNK_BYTES씩


class SourceFileStore(Protocol):
    def put(self, key: str, data: bytes) -> StoredSource:
        """원자적으로, 없을 때만 만든다. 같은 키에 같은 내용이 있으면 쓰지 않고 그것을 돌려준다(멱등).
        다른 내용이면 SourceKeyConflict."""
        ...

    def open(self, key: str) -> BinaryIO:
        """읽기 스트림. 부르는 쪽이 닫는다. 없으면 SourceMissing."""
        ...

    def stat(self, key: str) -> int | None:
        """크기(바이트). 없으면 None(reconcile 10a·10b)."""
        ...

    def local_path(self, key: str) -> Path:
        """파이프라인(parse)이 읽을 로컬 파일 경로. 로컬 구현은 보관 위치 그대로다. 원격 구현은 키마다 정해진 캐시 경로에
        내려받아 돌려준다(그 구현 때). 파일이 있는지는 보지 않는다."""
        ...

    def keys(self) -> Iterator[str]:
        """KEY_PATTERN에 맞는 키 전부(reconcile 10c). 로컬은 루트와 archives/ 한 단계만 본다. 임시 파일 등 다른 이름은 내지 않는다."""
        ...
```

```python
# src/registry/sources/local.py (U1)
class LocalSourceStore:
    """로컬 볼륨 구현. 생성자는 파일 시스템을 건드리지 않는다(첫 put에서 폴더를 만든다).
    키 → 경로: KEY_PATTERN 검사 → root.joinpath(*PurePosixPath(key).parts) → resolve()가 root.resolve() 아래인지 확인.
    put(H6): 같은 폴더의 '{이름}.tmp-{ULID}'에 open('xb') → write → flush → os.fsync → os.link(임시, 최종) → 임시 삭제.
      FileExistsError면 기존 파일을 sha256_stream으로 비교(같으면 멱등, 다르면 SourceKeyConflict).
      하드 링크를 지원하지 않으면(그 밖의 OSError) os.open(최종, O_CREAT|O_EXCL|O_WRONLY)로 직접 쓰고 fsync.
      어떤 실패에서도 임시 파일을 지운다.
    keys(): os.scandir(root)와 os.scandir(root / "archives")만(재귀 없음)."""

    def __init__(self, root: Path) -> None:
        self.root = root
```

```python
# src/registry/context.py (U1)
def source_store(settings: Settings) -> LocalSourceStore:
    """조립 지점 하나. settings.source_store_dir()를 resolve()하고 H3 검증을 한다(위반이면 ValueError로 시작 거부).
    비교 대상: PROJECT_ROOT와 그 상위(같거나 포함), PROJECT_ROOT / ONTOLOGY_DIR(같거나 포함하거나 그 안),
    sqlite DATABASE_URL 파일의 폴더(같거나 포함), CHECKPOINTS_PATH.parent(같거나 포함). 폴더를 만들지 않는다."""
```

```python
# src/registry/sources/media.py (U1)
SOURCE_KINDS = ("text", "spreadsheet")  # contracts.SourceKind와 같다
RFC5987_SAFE = "!#$&+-.^_`|~"  # attr-char 중 영숫자 밖의 문자. 나머지는 퍼센트 인코딩(' * 포함)


@dataclass(frozen=True)
class Media:
    kind: Literal["text", "spreadsheet"] | None  # 압축은 None
    content_type: str


MEDIA: dict[str, Media] = {
    "md": Media("text", "text/markdown"),
    "txt": Media("text", "text/plain"),
    "xlsx": Media("spreadsheet", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "zip": Media(None, "application/zip"),
}


def source_kind_of(storage_key: str | None) -> Literal["text", "spreadsheet"] | None: ...
def content_disposition(filename: str, ext: str, max_name_chars: int) -> str: ...  # H16
def download_headers(filename: str, key: str, sha256: str, size: int, max_name_chars: int) -> dict[str, str]: ...  # H15
```

```python
# src/registry/uploads/policy.py (U1, api/requests.py에서 옮김)
ALLOWED_EXTENSIONS = ("md", "txt", "xlsx")
XLSX_MAGIC = b"PK\x03\x04"


class UploadRejected(ValueError):
    def __init__(self, reason: Literal["unsupported_type", "too_large", "name_too_long"], filename: str,
                 limit: int | None = None) -> None: ...


def display_name(filename: str | None) -> str: ...  # 기존 동작 그대로
def ext_of(name: str) -> str: ...  # 마지막 '.' 뒤를 소문자로. 공백·점을 지우지 않는다('a.md ' → 'md ')
def read_capped(stream: BinaryIO, max_bytes: int) -> bytes: ...  # 넘으면 UploadRejected("too_large")
def check_document(name: str, data: bytes, upload: UploadSettings) -> str:
    """확장자·이름 길이·xlsx 매직. 통과하면 확장자(소문자)."""
```

```python
# src/registry/service.py (U1)
def register_document(ctx, source_path, *, filename=None, supplier=None, supplier_part_no=None,
                      status="processing", review_id=None, doc_id=None,
                      stored: StoredSource | None = None,  # 새: 주면 sha256·size를 다시 읽지 않고 storage_key를 기록한다
                      batch_id: str | None = None, relative_path: str | None = None) -> tuple[str, str]: ...


def register_upload(ctx: RegistryContext, data: bytes, *, ext: str, filename: str, supplier: str | None,
                    supplier_part_no: str | None, status: TaskStatus, batch_id: str | None = None,
                    relative_path: str | None = None) -> tuple[str, str]:
    """doc_id 발급 → require(ctx.sources).put(doc_key(doc_id, ext), data) → register_document(local_path(key), stored=...).
    A-01·A-25·CLI run이 함께 쓴다. (review_id, doc_id)."""


def _source_path(ctx: RegistryContext, doc: SourceDocRecord) -> str:
    """start_document의 그래프 입력(H12). storage_key가 있으면 require(ctx.sources).local_path(storage_key), 없으면 doc['path']."""
```

```python
# src/registry/api/body_limit.py (U1. 표준 라이브러리만, 파이프라인 규칙 없음)
class BodyTooLarge(Exception): ...


@dataclass(frozen=True)
class RouteLimit:
    method: str
    pattern: re.Pattern[str]  # path 틀의 {name}을 [^/]+로 바꾼 정규식(^…$)
    max_bytes: int


def compile_limits(cfg: BodyLimitSettings) -> tuple[list[RouteLimit], int]: ...  # (경로 표, 기본 상한)
def limit_for(method: str, path: str, routes: list[RouteLimit], default: int) -> int: ...  # 처음 맞는 행, 없으면 기본


class BodyLimitMiddleware:
    """HTTP 요청만 본다. 상한은 요청마다 scope['app'].state.services.settings.api.body_limit에서 읽는다(컴파일 결과는 설정 객체별로 한 번).
    Content-Length > 상한 → 본문을 받기 전에 413. 그 밖에는 receive를 감싸 누적 바이트가 상한을 넘으면 BodyTooLarge를 던지고,
    응답이 시작되기 전이면 413 JSON(ApiError 형식, code REQUEST_TOO_LARGE)을 보낸다. 시작된 뒤면 다시 던진다."""

    def __init__(self, app: ASGIApp) -> None: ...
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None: ...
```

`api/app.py`의 `create_app`에서 `app.add_middleware(BodyLimitMiddleware)`를 CORS 다음에 붙인다(U1).

```python
# src/registry/api/gates.py (U2가 내려받기 게이트, U3가 묶음 게이트에 쓴다. 모듈은 U1이 만든다)
class GateBusy(Exception): ...


class ConcurrencyGate:
    """기다리지 않는 세마포어. 자리가 없으면 GateBusy(라우트 쪽에서 429). 프로세스 하나 전제(app.py)."""

    def __init__(self, max_concurrent: int) -> None: ...
    def try_enter(self) -> Callable[[], None]: ...  # 자리를 잡고, 놓는 함수를 돌려준다(한 번만 놓인다)
```

`ApiServices`는 `upload_dir`를 없애고 `download_gate: ConcurrencyGate`(U1, 수명 주기에서 `settings.api.max_concurrent_downloads`로)와 `batch_gate: ConcurrencyGate`(U3, `settings.upload.batch.max_concurrent`)를 더한다.

```python
# src/registry/parsing/zipdir.py (U1. 표준 라이브러리 struct만. 파서와 묶음이 함께 쓴다)
EOCD_SIG = b"PK\x05\x06"
ZIP64_LOCATOR_SIG = b"PK\x06\x07"
ZIP64_EOCD_SIG = b"PK\x06\x06"
EOCD_MIN = 22
MAX_COMMENT = 65535
CD_ENTRY_MIN = 46  # 중앙 디렉터리 항목의 최소 크기(가변 필드 0)


class ZipDirectoryInvalid(ValueError): ...


@dataclass(frozen=True)
class ZipDirectory:
    entries: int
    cd_size: int
    cd_offset: int


def zip_directory(source: bytes | Path) -> ZipDirectory:
    """ZipFile을 열기 전에 EOCD(필요하면 zip64 EOCD)만 읽는다. EOCD가 없거나, 값이 파일 길이를 벗어나거나,
    entries > cd_size // CD_ENTRY_MIN이면 ZipDirectoryInvalid. 경로면 꼬리 EOCD_MIN + MAX_COMMENT 바이트와 zip64 레코드만 읽는다."""
```

`ExcelParser._check_archive`(U1): `zipfile.is_zipfile` 다음에 `zip_directory(path)`를 부르고, `ZipDirectoryInvalid`면 기존과 같은 '엑셀(ZIP) 파일이 아닙니다', `entries > upload.max_zip_entries`면 `ParseError("ZIP 항목 {n}개가 상한 {m}개를 넘습니다")`를 낸다. 나머지 크기 합 검사는 그대로다. `TextParser`와 `split_blocks`는 바꾸지 않는다.

```python
# src/registry/uploads/batch.py (U3. 파일 시스템·zipfile을 모른다)
BATCH_KINDS = ("archive", "folder")
BATCH_STATUSES = ("registering", "complete")
SKIP_REASONS = ("unsafe_path", "system_file", "symlink", "encrypted", "unsupported_compression", "nested_archive",
                "unsupported_type", "name_too_long", "too_large", "empty", "not_xlsx", "duplicate_path")
SYSTEM_NAMES = ("__macosx", ".ds_store", "thumbs.db", "desktop.ini")  # casefold 비교
SYSTEM_PREFIXES = (".", "~$")  # 숨김 파일·폴더(AppleDouble ._x 포함), Office 잠금 파일
NESTED_ARCHIVE_EXTENSIONS = ("zip", "7z", "rar", "tar", "gz", "tgz", "bz2", "xz")
LOOKALIKE_SEPARATORS = ("\u2215", "\u2044", "\uff0f", "\uff3c", "\u29f8")


@dataclass(frozen=True)
class Entry:
    """압축 목록 한 줄 또는 폴더 업로드 파일 하나(내용 전)."""
    index: int  # 원래 순서
    name: str  # 해석한 이름(압축은 decode_member_name, 폴더는 paths[i])
    is_dir: bool
    is_symlink: bool
    encrypted: bool
    compression_ok: bool
    declared_size: int  # 압축은 ZipInfo.file_size, 폴더는 읽은 길이


@dataclass(frozen=True)
class Skip:
    path: str
    reason: str  # SKIP_REASONS


@dataclass(frozen=True)
class Plan:
    accepted: list[tuple[Entry, str]]  # (항목, 정규화 경로). casefold 경로 순
    skipped: list[Skip]  # 원래 순서


class BatchLimitExceeded(ValueError):
    def __init__(self, limit: Literal["entries", "members", "unpacked_bytes"], maximum: int, actual: int) -> None: ...


def normalize_path(name: str, max_path_chars: int) -> str | None: ...  # None이면 unsafe_path(H28)
def plan_entries(entries: Sequence[Entry], upload: UploadSettings) -> Plan: ...  # H25·H28·H30·H31. BatchLimitExceeded
def read_budget(upload: UploadSettings, read_so_far: int) -> int: ...  # min(max_bytes, max_unpacked_bytes - read_so_far) + 1 (H25)
def check_content(path: str, data: bytes, upload: UploadSettings) -> str | None: ...  # too_large·empty·not_xlsx
def batch_name(kind: str, archive_name: str | None, paths: Sequence[str]) -> str: ...  # H33
```

```python
# src/registry/uploads/archive.py (U3. 표준 라이브러리 zipfile만)
ARCHIVE_ERRORS = (zipfile.BadZipFile, zipfile.LargeZipFile, struct.error, ValueError, EOFError, OverflowError,
                  UnicodeDecodeError, NotImplementedError, RuntimeError, zlib.error, OSError, KeyError, IndexError)


class ArchiveInvalid(ValueError): ...

def check_directory(data: bytes, upload: UploadSettings) -> ZipDirectory: ...  # zip_directory + max_zip_entries(BatchLimitExceeded)
def open_archive(data: bytes) -> zipfile.ZipFile: ...  # ARCHIVE_ERRORS → ArchiveInvalid
def decode_member_name(info: zipfile.ZipInfo) -> str: ...  # H29. orig_filename만 쓴다
def entries_of(archive: zipfile.ZipFile) -> list[Entry]: ...  # symlink는 create_system == 3일 때만(H30). ARCHIVE_ERRORS → ArchiveInvalid
def read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, budget: int) -> bytes: ...  # budget까지만. ARCHIVE_ERRORS → ArchiveInvalid
```

### 4.4 운영 DB(PRD #ops-db, U1)

```python
# stores/ops_repo.py
class SourceDocRow(Base):
    __tablename__ = "source_doc"
    __table_args__ = (Index("uq_source_doc_storage_key", "storage_key", unique=True),)  # CR-006 H49
    # ... 기존 컬럼 ...
    storage_key: Mapped[str | None] = mapped_column(String(64))  # CR-006. 보관소 키. null이면 보관하지 않은 문서(평가·테스트·이전 전)
    batch_id: Mapped[str | None] = mapped_column(String(26), index=True)  # CR-006. upload_batch.batch_id(외래 키 없음, H41)
    relative_path: Mapped[str | None]  # CR-006. 묶음 안의 정규화한 상대 경로


class UploadBatchRow(Base):
    """묶음 업로드(CR-006 A-25). 문서는 source_doc.batch_id로 잇는다."""

    __tablename__ = "upload_batch"
    __table_args__ = (Index("uq_upload_batch_storage_key", "storage_key", unique=True),)
    batch_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # archive·folder
    filename: Mapped[str]  # 표시용
    storage_key: Mapped[str | None] = mapped_column(String(64))  # archive만
    sha256: Mapped[str | None] = mapped_column(String(64))  # archive만
    size_bytes: Mapped[int | None]  # archive만(압축 크기)
    supplier: Mapped[str | None]
    status: Mapped[str] = mapped_column(String(16), default="registering", index=True)  # registering·complete
    member_count: Mapped[int] = mapped_column(default=0)  # 등록한 문서 수
    skipped: Mapped[Any] = mapped_column(JSON, default=list)  # [{path, reason}], 원래 순서
    uploaded_at: Mapped[str] = mapped_column(default=_now)
    updated_at: Mapped[str] = mapped_column(default=_now, onupdate=_now)


_ADD_COLUMNS = (
    ("source_doc", "supplier_part_no", "ALTER TABLE source_doc ADD COLUMN supplier_part_no VARCHAR"),
    ("source_doc", "storage_key", "ALTER TABLE source_doc ADD COLUMN storage_key VARCHAR(64)"),  # CR-006
    ("source_doc", "batch_id", "ALTER TABLE source_doc ADD COLUMN batch_id VARCHAR(26)"),  # CR-006
    ("source_doc", "relative_path", "ALTER TABLE source_doc ADD COLUMN relative_path VARCHAR"),  # CR-006
)
# 컬럼을 더한 뒤 실행한다. 이름은 모델의 인덱스 이름과 같아 create_all로 만든 새 DB에서는 건너뛴다
_ADD_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_source_doc_batch_id ON source_doc (batch_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_source_doc_storage_key ON source_doc (storage_key)",
)
```

- 이전: 새 표는 `create_all`이 만든다. 기존 파일의 컬럼과 인덱스는 `_add_missing_columns`(이름은 그대로 두고 `_ADD_INDEXES`도 실행한다)가 프로세스마다 첫 엔진 생성 때 한 번 더한다. 기존 행의 새 컬럼은 null이고, `registry migrate sources --apply`가 `storage_key`를 채운다. `batch_id`·`relative_path`는 기존 행에서 null이 맞다(묶음 업로드가 없었다)
- `SourceDocRecord`에 `storage_key`·`batch_id`·`relative_path`를 더하고, 새 `UploadBatchRecord`(TypedDict, 행과 같은 필드)를 둔다
- `OpsRepo` Protocol(선언과 구현 모두 U1):

```python
def add_source_doc(self, *, doc_id, doc_no, filename, path, sha256, size_bytes, supplier, supplier_part_no=None,
                   storage_key: str | None = None, batch_id: str | None = None,
                   relative_path: str | None = None) -> None: ...
def set_storage_key(self, doc_id: str, storage_key: str) -> bool:
    """storage_key가 null인 행만 바꾼다(조건부, migrate sources). 바꿨으면 True."""
def list_source_docs(self) -> list[SourceDocRecord]:
    """전체(uploaded_at, doc_id 순). reconcile 검사 10과 migrate sources."""
def add_upload_batch(self, *, batch_id: str, kind: str, filename: str, storage_key: str | None, sha256: str | None,
                     size_bytes: int | None, supplier: str | None) -> None: ...  # status=registering
def finish_upload_batch(self, batch_id: str, *, member_count: int, skipped: list[Mapping[str, str]]) -> None: ...
def get_upload_batch(self, batch_id: str) -> UploadBatchRecord | None: ...
def upload_batches_by_ids(self, batch_ids: list[str]) -> dict[str, UploadBatchRecord]: ...  # A-11을 한 번에
def list_upload_batches(self, *, status: str | None = None) -> list[UploadBatchRecord]: ...  # reconcile 10e
def tasks_of_batch(self, batch_id: str) -> list[ReviewTaskRecord]: ...  # A-26, relative_path 순
# documents_by_ids의 각 dict에 storage_key를 더한다(views가 source_kind로 바꾸고 storage_key는 응답에서 뺀다)
```

### 4.5 Neo4j: 변경 없음

`:SourceDoc` 노드(10.6절)는 바꾸지 않는다. 원본 파일과 키는 운영 DB와 보관소에만 있다.

### 4.6 settings.yaml·config(U1)

```yaml
upload:
  max_bytes: 5000000
  max_sheets: 5
  max_rows_per_sheet: 500
  max_blocks: 300
  max_name_chars: 255        # CR-006. 경로를 뗀 파일 이름 길이. A-01·CLI run은 거부, 묶음 항목은 건너뜀
  max_zip_entries: 500       # CR-006. ZIP 목록 항목 수(EOCD 선검사). 묶음 업로드와 xlsx 파서가 함께 쓴다
  batch:                     # 묶음 업로드(CR-006 A-25). 처음 정한 값이고 운영하며 조정한다
    max_archive_bytes: 20000000   # 압축 파일 자체 크기
    max_members: 50               # 문서로 등록하는 항목 수
    max_unpacked_bytes: 50000000  # 등록할 항목의 해제 크기 합(선언값으로 먼저, 읽은 값으로 다시)
    max_path_chars: 1024          # 정규화한 상대 경로 길이
    max_concurrent: 2             # 프로세스 안 동시 묶음 처리 수(넘으면 429 UPLOAD_BUSY)

api:
  max_queue: 20
  max_concurrent_downloads: 4     # CR-006. 원본 내려받기·원문 보기 동시 수(넘으면 429 DOWNLOAD_BUSY)
  body_limit:                     # CR-006. 요청 본문 크기 상한. 경로 표에서 처음 맞는 행, 없으면 default_bytes
    default_bytes: 1048576        # JSON 요청(저장분·재개·제안)은 수 KB다. Starlette max_part_size(1MiB)와 같다
    routes:
      - {method: POST, path: /api/v1/documents, max_bytes: 6000000}         # A-01: upload.max_bytes + 폼·multipart 여유 1MB
      - {method: POST, path: /api/v1/upload-batches, max_bytes: 52000000}   # A-25: max(압축, 해제 합) + 여유 2MB
      # CR-005가 검색 경로 한 줄을 더한다(POST /api/v1/parts/search)
```

```python
MULTIPART_MAX_FILES = 1000  # Starlette Request.form 기본 max_files. 폴더 파트 수가 이것을 넘으면 FastAPI가 먼저 400을 낸다


class UploadBatchSettings(_Section):
    """묶음 업로드(CR-006). 범위는 스키마 검증 경계다."""

    max_archive_bytes: int = Field(gt=0, strict=True)
    max_members: int = Field(gt=0, strict=True)
    max_unpacked_bytes: int = Field(gt=0, strict=True)
    max_path_chars: int = Field(gt=0, strict=True)
    max_concurrent: int = Field(gt=0, strict=True)


class UploadSettings(_Section):
    max_bytes: int
    max_sheets: int
    max_rows_per_sheet: int
    max_blocks: int
    max_name_chars: int = Field(gt=0, strict=True)
    max_zip_entries: int = Field(gt=0, le=MULTIPART_MAX_FILES, strict=True)
    batch: UploadBatchSettings

    @model_validator(mode="after")
    def _members_within_entries(self) -> UploadSettings:
        if self.batch.max_members > self.max_zip_entries:
            raise ValueError("upload.batch.max_members가 upload.max_zip_entries보다 크다")
        return self


class BodyLimitRoute(_Section):
    method: Literal["GET", "POST", "PATCH", "PUT", "DELETE"]
    path: str = Field(pattern=r"^/[A-Za-z0-9_\-/{}]*$")  # 정확한 경로 또는 {name} 자리 표시
    max_bytes: int = Field(gt=0, strict=True)


class BodyLimitSettings(_Section):
    default_bytes: int = Field(gt=0, strict=True)
    routes: tuple[BodyLimitRoute, ...]


class ApiSettings(_Section):
    max_queue: int
    max_concurrent_downloads: int = Field(gt=0, strict=True)
    body_limit: BodyLimitSettings


class Settings(_Section):
    # ... 기존 ...
    SOURCE_STORE_DIR: str = "data/uploads"  # CR-006. 원본 보관 위치(상대면 PROJECT_ROOT 기준). 검증은 context.source_store

    def source_store_dir(self) -> Path: ...  # 절대면 그대로, 상대면 PROJECT_ROOT / 값
```

- 값의 근거: 압축 20MB는 단건 상한(5MB)의 4배로 사양서 수십 건 꾸러미를 받는다. 항목 50은 검토자가 한 번에 다루는 양이고 대기열(20)의 2.5배다. 해제 합 50MB는 최대 크기 문서 10건분이라 메모리(동시 2 × 70MB)를 묶는다. ZIP 항목 500은 폴더·OS 찌꺼기가 섞인 꾸러미를 받으면서 Starlette 상한(1000)의 절반이고, xlsx(보통 수십 개)에도 넉넉하다. 경로 1024는 Windows 긴 경로 설정 없이 흔한 폴더 깊이를 담는다. 동시 묶음 2, 동시 내려받기 4는 화면 하나와 운영자 하나를 상정했다. 본문 상한은 각 업로드 상한에 multipart 여유를 더한 값이다. 모두 처음 정한 값이고 settings.yaml 주석에 그렇게 적는다
- 경로 표와 업로드 상한이 맞는지(A-01 행 ≥ `upload.max_bytes`, A-25 행 ≥ `max(max_archive_bytes, max_unpacked_bytes)`)는 검증기가 아니라 **배포 설정 테스트**로 지킨다(검증기가 경로 이름을 알면 설정 모델이 라우트에 묶인다)
- `.env.studio`(커밋 파일)에 `SOURCE_STORE_DIR=data/studio/uploads`, `.env.example`에 주석 줄(H48)

### 4.7 reconcile·migrate(U2)

```python
# src/registry/sources/audit.py (판단은 순수 함수)
@dataclass(frozen=True)
class SourceFindings:
    missing: list[dict[str, Any]] = field(default_factory=list)  # 10a [{doc_id|batch_id, doc_no?, storage_key}]
    size_mismatch: list[dict[str, Any]] = field(default_factory=list)  # 10b [{…, size_bytes, actual}]
    hash_mismatch: list[dict[str, Any]] = field(default_factory=list)  # 10b' --verify-sources만
    orphans: list[str] = field(default_factory=list)  # 10c 키
    not_stored: list[dict[str, Any]] = field(default_factory=list)  # 10d [{doc_id, doc_no, path}]
    incomplete_batches: list[dict[str, Any]] = field(default_factory=list)  # 10e [{batch_id, filename, uploaded_at}]

    @property
    def count(self) -> int: ...


def audit_sources(docs: list[SourceDocRecord], batches: list[UploadBatchRecord], store: SourceFileStore, *,
                  verify: bool) -> SourceFindings: ...
```

- `service.reconcile(..., verify_sources: bool = False)`: `require(ctx.sources, "sources")`로 검사 10을 하고 `ReconcileReport.sources: SourceFindings`를 채워 `problems`에 더한다. None 분기는 두지 않는다(보관소가 없으면 `require`가 실패한다)
- CLI `registry reconcile [--apply] [--verify-sources]`: JSON에 `"sources": {...}`를 넣고, 줄 출력은 `- 10 원본 파일 없음 N건(보고만)` 꼴이다. 10c 줄은 "보관소에만 있는 파일 N건(보고만. 업로드 중이거나 같은 보관 폴더를 쓰는 다른 운영 DB의 파일일 수 있음)"이다. 안내 문구는 `ops_commands`만 쓴다
- `registry migrate sources [--apply]`(새 모듈 `src/registry/stores/source_migration.py`): H39. 결과는 `{"keyed": [...], "copied": [...], "missing": [...], "changed": [...], "unsupported": [...]}`
- `ops_commands.py`: `MIGRATE_SOURCES = "registry migrate sources --apply"`, `RECONCILE_REPORT = "registry reconcile"`, `RECONCILE_VERIFY_SOURCES = "registry reconcile --verify-sources"`. `MIGRATE_ORDER`에서 `MIGRATE_SOURCES`를 `MIGRATE_REVIEW_PAYLOADS`와 `RECONCILE` 사이에 넣는다

### 4.8 텍스트 줄 범위(U2, 파서 불변)

```python
# src/registry/parsing/text.py — 기존 ENCODINGS·read_text·split_blocks·TextParser는 한 글자도 바꾸지 않는다(25 R1)
TextSpan = tuple[BlockKind, str, int, int]  # (kind, text, line_start, line_end). 줄은 1부터, 포함


def decode_text(data: bytes) -> tuple[str, str]:
    """(텍스트, 쓴 인코딩). read_text와 같은 ENCODINGS 순서. 실패하면 ParseError. A-24 전용(read_text는 이것을 부르지 않는다)."""


def split_spans(text: str) -> list[TextSpan]:
    """split_blocks와 같은 규칙을 줄 단위로 걸으며 줄 범위를 함께 낸다. 빈 줄([ \t]만 있는 줄)이 문단 경계다.
    kv·table_row는 그 줄, text 블록은 버퍼 첫 줄~끝 줄(사이에 건너뛴 공백 줄 포함). 파이프라인은 부르지 않는다."""
```

- A-24(`api/sources.py`): `text, enc = decode_text(data)` → `spans = split_spans(text)` → `if [(k, t) for k, t, _, _ in spans] != split_blocks(text): locations = {}` → 아니면 payload 블록 중 `block_id == f"b{i}"`이고 kind·text가 같은 것만 `SourceLineRange`로 만든다
- 같은 결과는 테스트로 확인한다. `data/specs`의 모든 md·txt와 고정 시드 무작위 문자열(빈 줄, 공백만 있는 줄, `\u3000`·`\x0c`만 있는 줄, CRLF·CR 섞임, 표 사이 문단)에서 투영이 `split_blocks`와 같아야 한다. 다르면 고칠 것은 `split_spans`이고 `split_blocks`가 아니다

---

## 5. 화면 변경

디자인은 web/docs/DESIGN.md와 tailwind 토큰만 쓴다. 새 라이브러리는 없다. 화면은 서버 값(`source_kind`, `locations`, `status`, `skipped`)만 보고 그린다.

1. **`api/client.ts`**: `downloadDocumentSource(docId): Promise<Blob>`(A-23), `getSourceText(docId)`(A-24), `uploadBatch({archive?: File; files?: {file: File; path: string}[]; supplier: string | null})`(A-25, FormData: `archive` 또는 같은 순서의 `files`·`paths`), `getUploadBatch(batchId)`(A-26), `downloadBatchSource(batchId)`(A-27). 내려받기는 `requestBlob`(성공이면 Blob, 실패면 JSON 오류 본문으로 `ApiError`)이라 오류가 기존 배너·토스트로 보인다. `DOWNLOAD_BUSY`·`UPLOAD_BUSY`·`REQUEST_TOO_LARGE`는 서버 메시지를 그대로 보인다
2. **`components/ui.tsx`**: `saveBlob(blob, filename)`(오브젝트 URL + 임시 `<a download>`, 바로 해제). 파일 이름은 서버의 `filename`을 쓴다
3. **검토 화면 근거 패널(`pages/review/SourcePanel.tsx`)**: 머리에 '파싱 결과 | 원문' 탭('원문'은 `document.source_kind === "text"`일 때만)과 '원본 내려받기' 아이콘 버튼(`source_kind`가 null이 아닐 때)을 둔다. 새 `pages/review/SourceText.tsx`는 '원문' 탭을 처음 열 때 A-24를 한 번 부르고, 줄 번호와 글자 그대로의 줄(`whitespace-pre-wrap break-words`, React 텍스트 노드. HTML로 해석하지 않는다)을 그린다. 속성 행에 마우스를 올리면(`hover` block_id) `locations[block_id]` 줄을 `bg-doc-highlight`로 칠하고 `scrollIntoView({block: "nearest"})`를 부른다. 오류 근거 블록(`errorBlocks`)은 지금처럼 옅게 칠한다. `locations`에 없는 블록이면 "이 블록의 원문 위치를 확인하지 못했습니다"를 작은 글씨로 보인다. 엑셀은 탭 없이 지금의 위치 표시(`시트!셀`)와 내려받기만 있다
4. **문서 현황(`pages/StatusPage.tsx`, S-02)**: 파일 이름 아래에 `relative_path`(있으면)를 보인다. 묶음 칩(`batch.filename`, 아이콘 `folder_zip`·`folder`)을 누르면 새 `pages/BatchModal.tsx`가 A-26으로 묶음의 문서 수, 건너뜀 목록(이유는 한국어 표시 이름 표: `unsafe_path` "안전하지 않은 경로" 등), '압축 원본 내려받기'(`archive_stored`)를 보인다. 행 동작에 원본 내려받기 아이콘(`source_kind`가 null이 아닐 때)과, `uploaded` 상태의 '처리 시작'(A-02. 지금 `failed`의 '다시 처리'와 같은 방식)을 더한다
5. **부품 상세(`pages/PartsPage.tsx`)**: 연결 문서 목록에 내려받기 아이콘(`source_kind`가 null이 아닐 때)
6. **업로드(`pages/UploadPage.tsx`, S-01)**
   - '파일 선택' 옆에 '폴더 선택'(숨긴 `<input type="file" webkitdirectory multiple>`. TS 속성은 `{...{ webkitdirectory: '' }}`)을 둔다. 파일 선택의 `accept`에 `.zip`을 더한다. 끌어다 놓기는 파일만 받는다(폴더는 버튼으로. 9절 후속)
   - 대기열 행 종류: `file`(지금 그대로), `archive`(.zip. "압축 파일 · 서버에서 풀어 문서별로 등록", 크기 표시. 압축 크기 판단은 서버 413), `folder`(폴더 이름, "파일 N개 중 올릴 파일 M개". 지원 확장자와 기존 크기 검사를 통과한 파일만 `{file, path: webkitRelativePath}`로 담는다. 0개면 제외 행)
   - 묶음 행에는 협력사 선택만 있고, 협력사 품번 칸은 비활성이다("묶음은 문서에서 읽음, 검토 때 확인")
   - 시작: 행 순서대로 단건은 A-01, 묶음은 A-25를 부른다. 그다음 받은 문서마다 A-02를 부른다. **A-02가 `QUEUE_FULL`이면 남은 처리 요청을 멈추고**(업로드는 이미 끝났다) 토스트 "처리 대기열이 가득 차 N건은 '처리 대기'로 남았습니다. 문서 현황에서 처리 시작을 누르세요"를 띄운다. 다른 오류는 지금처럼 배너로 보인다. 묶음에 건너뛴 항목이 있으면 토스트에 "묶음 X: 문서 N건, 건너뜀 K건(문서 현황의 묶음 칩에서 확인)"을 쓴다
   - 안내 카드(GUIDES)에 "압축(zip)·폴더: 지원 형식만 문서로 등록, OS 파일·숨김 파일은 건너뜀" 한 장을 더한다

---

## 6. 오류·경합·멱등·보안 검토

### 6.1 신뢰할 수 없는 입력(원칙 16)

| 위협 | 막는 곳 |
|---|---|
| 큰 요청 본문(디스크 채우기) | 본문 크기 미들웨어가 핸들러 전에 막는다(H44). 각 파트와 압축은 그다음에도 상한까지만 읽는다 |
| 경로 조작(`../`, 절대 경로, `C:`, UNC, 역슬래시, NTFS 대체 스트림, 전각 빗금) | 보관 키에 사용자 입력이 없다(H2). 압축 안의 이름은 `normalize_path`(H28)가 거부하고, 통과한 이름도 표시와 `relative_path`로만 쓴다. `LocalSourceStore`가 키 형식과 루트 아래인지 두 번 본다 |
| 보관 위치 오설정 | `SOURCE_STORE_DIR` 검증(H3) |
| 심볼릭 링크 항목 | `symlink`로 건너뛴다(Unix 항목만 판정, H30). 어차피 파일 시스템에 풀지 않는다 |
| 압축 폭탄(크기, 개수, 겹친 항목, 거짓 선언 크기) | EOCD 선검사(H46), H25 상한, 남은 합계로 줄인 읽기 상한, 거짓 선언 크기는 CRC 오류로 422, 겹친 항목은 `zipfile`이 거부, 재귀 없음(H27), 압축 방식 제한(H30), 동시 처리 상한(H36) |
| 손상된 압축 | `ARCHIVE_ERRORS`를 넓게 잡아 422(H47), 퍼징 테스트 |
| 암호 항목 | `encrypted`로 건너뛴다(암호를 묻지 않는다) |
| xlsx를 압축으로 착각 | 묶음 모듈은 xlsx 항목을 열지 않는다(H27). A-25의 `archive`는 확장자 zip과 매직을 둘 다 본다. xlsx 자체는 같은 EOCD 선검사를 parse 때 받는다 |
| 이름 위장(양방향 제어 문자, 영폭 문자, NFD, 비슷한 구분자) | 묶음은 Cc·Cf와 `LOOKALIKE_SEPARATORS`를 거부하고 NFC로 맞춘다(H28). 내려받기 헤더는 범주 C를 지운다(H16) |
| 이름 인코딩 오해 | H29. 해석이 틀려도 표시 이름이 깨질 뿐 저장이나 판단에 쓰이지 않는다 |
| 같은 이름 항목 밀반입 | 모두 건너뛴다(H31) |
| 헤더 주입(Content-Disposition의 CR/LF·따옴표) | H16 |
| 저장형 XSS(md 안의 HTML·스크립트) | 내려받기는 항상 attachment, nosniff, CSP sandbox(H14·H15). 원문 보기는 JSON 줄 목록을 React 텍스트로만 그린다 |
| 내려받기 폭주 | 게이트(H45), 스트리밍 |
| 문서 텍스트 | 원문 보기는 프롬프트에 들어가지 않는다. 파싱·추출 경로는 그대로다 |
| 문서에서 읽은 협력사 품번 | 묶음에서도 사람 확인 없이 저장하지 않는다(H23, 기존 `confirm_doc_supplier_part_no`) |
| 내려받기 권한 | 인증이 없다(CLAUDE.md, 메모리 '검토자 권한·SSO 미결'). 원문은 지금도 A-04 `blocks`로 전부 보이므로 노출 범위가 새로 넓어지지는 않는다. 인증이 들어오면 A-23·A-24·A-26·A-27을 함께 묶는다(9절) |

### 6.2 실패 정책(A-25)

| 단계 | 실패 | 결과 | 쓴 것 |
|---|---|---|---|
| 본문 크기 | 413 `REQUEST_TOO_LARGE` | 묶음 거부(본문을 받기 전에) | 없음 |
| 요청 형식 | 422 `INVALID_REQUEST` | 묶음 거부 | 없음 |
| 동시 처리 | 429 `UPLOAD_BUSY` | 묶음 거부, 다시 시도 | 없음 |
| 협력사 | 422 `UNKNOWN_SUPPLIER` | 묶음 거부 | 없음 |
| 압축 형식·크기 | 415·413 | 묶음 거부 | 없음 |
| EOCD·열기·항목 읽기(CRC, 해제, 암호, 손상) | 413 `ARCHIVE_LIMIT`(entries) 또는 422 `ARCHIVE_INVALID` | 묶음 거부 | 없음 |
| 등록 수·해제 합 | 413 `ARCHIVE_LIMIT` | 묶음 거부, 나눠 올리기 안내 | 없음 |
| 항목 정책(H30) | 건너뜀 | 나머지 등록, `skipped`에 남김 | 등록분 |
| 등록할 항목 0 | 422 `ARCHIVE_EMPTY` | 묶음 거부, 건너뛴 이유를 보인다 | 없음 |
| 2단계 도중 서버 오류 | 500 | 등록된 문서는 남고 묶음은 `registering`. reconcile 10e가 묶음을, 10c가 행 없는 파일을 보고 | 앞부분 |

### 6.3 경합·멱등

- **A-01·A-25는 멱등 요청이 아니다**(지금 A-01과 같다). 두 번 누르면 두 번 올라가고 `duplicate_of`가 알린다. 화면은 요청 중 버튼을 비활성으로 둔다(지금의 `busy`). 클라이언트 멱등 키는 9절 후속이다
- **`put`**: 키가 새 ULID라 충돌이 없다. 같은 키에 동시에 써도 `os.link`가 하나만 성공시키고, 나머지는 내용을 비교한다(H6). 같은 내용으로 다시 부르면 멱등이고 다른 내용은 거부한다. `migrate sources`의 재실행은 `put` 멱등 + `set_storage_key` 조건부 + 고유 인덱스(H49)로 같은 결과다
- **migrate와 서버 동시 실행**: 새 업로드는 처음부터 `storage_key`가 있어 대상이 아니다. 대상 행은 조건부로 갱신하므로 겹쳐도 한 번만 바뀐다
- **reconcile 10c와 진행 중 업로드**: `put`과 행 기록 사이에 돌면 그 파일이 잠깐 고아로 보인다. 보고 전용이라 해가 없고, 출력에 그렇게 적는다
- **묶음 동시 처리**: 묶음끼리 공유하는 상태가 없다(키와 행이 모두 새 ULID). 게이트는 자원 상한일 뿐이다. 게이트 테스트는 자리를 미리 잡은 상태로 호출해 스레드 타이밍에 기대지 않는다
- **내려받기 두 번 읽기**: 해시 확인과 전송 사이에 내용이 바뀌지 않는다(보관소는 덮어쓰지 않는다, H6). 파일이 그 사이 사라지면 전송 중 오류로 연결이 끊긴다(운영자가 지운 경우뿐이고, reconcile 10a가 잡는다)
- **interrupt 앞 부수 효과(원칙 8)**: 노드는 보관소를 쓰지 않는다(정적 테스트). 쓰기는 모두 그래프 밖(API·CLI)에서 한다
- **API 스레드와 체크포인터**: A-24는 운영 DB `review_payload`만 읽는다

### 6.4 Windows·운영

- 키는 `/` 구분이고 `PurePosixPath(key).parts`로 루트에 붙인다. 키에 예약 이름(CON·NUL)이나 대소문자 충돌이 생기지 않는다(대문자 ULID + 소문자 확장자). 표시 이름 `CON.md`는 파일 시스템에 쓰이지 않으므로 그대로 받는다
- `SOURCE_STORE_DIR`은 드라이브 문자가 있는 절대 경로도 된다. NTFS는 `os.link`(하드 링크)를 지원한다. 임시 파일이 같은 폴더에 있어 같은 볼륨이다. 백신이 임시 파일을 잡아 `os.link`나 삭제가 `PermissionError`를 내면 그 업로드는 500이고 남은 임시 파일은 `keys()`에 나오지 않는다(9절 후속 '임시 파일 보고')
- `zipfile`의 역슬래시 변환 때문에 이름은 `orig_filename`에서 되살린다(H29)
- **보관 위치를 옮기는 절차**(PRD #ops-db에 적는다):
  1. 서버를 멈추고 옛 폴더를 새 위치로 복사한다(키가 같으므로 폴더째)
  2. `SOURCE_STORE_DIR`을 바꾸고 `registry reconcile`로 10a·10c가 없는지 본다
  3. 아직 시작하지 않은 문서(`uploaded`)와 새 업로드는 `storage_key`로 새 위치를 읽는다(H12)
  4. **이미 시작한 검토 건의 체크포인트는 옛 절대 경로(`source_path`)를 든다.** parse를 마친 건(in_review 이후)은 다시 읽지 않으므로 영향이 없다. parse에서 실패한 건(`failed`, 파서 단계)을 `registry retry`하려면 옛 폴더를 지우지 말고 남겨 두거나, 반려 후 다시 올린다. 옛 폴더는 그런 건이 없을 때(`registry reconcile` 뒤 `failed` 목록 확인) 사람이 정리한다
- 이전한 옛 CLI 행도 같다(H39): 시작한 건의 retry는 원래 위치를 읽는다
- 데모 백엔드의 원본은 서버를 끄면 사라진다(지금의 업로드 폴더와 같다)
- Studio는 `.env.studio`의 `data/studio/uploads`를 쓴다(H48)

---

## 7. 테스트 계획

규칙이 필요한 테스트는 `tests/fixtures/ontology` 컴파일을 그대로 쓴다. 압축 픽스처는 테스트 안에서 `zipfile`로 만든다(이진 픽스처를 커밋하지 않는다). 위험한 항목(심볼릭 링크 속성, 플래그 비트, 거짓 선언 크기, 큰 항목 수의 EOCD)은 `ZipInfo`나 바이트를 직접 꾸며 쓴다. Neo4j 테스트는 없다(Neo4j 변경 없음).

### 7.1 단위(`-m "not neo4j"`)

| 파일 | 분기 |
|---|---|
| 새 `tests/unit/test_source_store.py` | put·open·stat·keys 왕복 / 같은 내용 재호출이 멱등(파일 수정 시각 그대로) / 다른 내용은 `SourceKeyConflict` / 최종 파일을 미리 만들어 둔 뒤 put → `os.link`의 `FileExistsError` 경로(같은 내용 멱등, 다른 내용 충돌) / `os.link`를 monkeypatch로 `OSError`(지원 안 함)로 만들면 배타 생성 경로로 쓰고, 그때 이미 있으면 충돌 / 잘못된 키(`../x.md`, `/abs.md`, `C:x.md`, `a\\b.md`, 소문자 ULID, 확장자 pdf)는 `InvalidSourceKey` / 없는 키 open은 `SourceMissing`, stat은 None / keys가 임시 파일, 다른 이름, 두 단계 아래 파일을 내지 않음 / 생성자가 폴더를 만들지 않음 / 쓰는 도중 예외면 임시 파일이 남지 않음 / `local_path`가 루트 아래 / 절대 경로 루트(`tmp_path`) |
| 새 `tests/unit/test_source_media.py` | Content-Disposition: ASCII, 한글(filename* 퍼센트 인코딩), 따옴표·`%`·`'`·`*`(인코딩됨), CR/LF, U+202E·U+200B, `/`·`\`, 앞뒤 공백·점, 빈 이름 → `download.md`, 확장자 없는 이름에 저장 확장자를 붙임, 300자 이름을 확장자를 지키며 자름 / 헤더 묶음(nosniff, CSP, no-store, ETag, Content-Length) / `MEDIA` 키 = `DOC_EXTENSIONS` + zip, `SOURCE_KINDS`와 계약 `get_args`가 같음 |
| 새 `tests/unit/test_upload_policy.py` | 기존 A-01 검사를 함수 단위로(확장자, 크기 +1, xlsx 매직, 표시 이름의 경로 떼기, `max_name_chars` 경계 255·256) / `ALLOWED_EXTENSIONS == DOC_EXTENSIONS` / `ext_of("a.md.")`·`ext_of("a.md ")`가 md가 아님 |
| 새 `tests/unit/test_body_limit.py` | 표에 맞는 경로·맞지 않는 경로(기본 상한), `{name}` 틀, 메서드가 다르면 기본 / `Content-Length` 초과는 앱을 부르지 않고 413(ApiError 형식) / `Content-Length` 없이 청크로 넘기면 413, 경계값(같음은 통과) / 거짓 `Content-Length`(작게 쓰고 더 보냄)도 413 / 응답이 시작된 뒤 넘는 경우는 다시 던짐 / 상한을 요청 때 services.settings에서 읽음(테스트 설정으로 작게) / **배포 설정 테스트**: settings.yaml의 A-01 행 ≥ `upload.max_bytes`, A-25 행 ≥ `max(max_archive_bytes, max_unpacked_bytes)` |
| 새 `tests/unit/test_zipdir.py` | 정상 EOCD, 주석이 있는 EOCD, 빈 압축, zip64(항목 0xFFFF 이상을 꾸민 레코드), EOCD 없음·잘림·위치가 파일 밖·`entries > cd_size // 46`은 `ZipDirectoryInvalid` / 경로 입력은 꼬리만 읽음 |
| 새 `tests/unit/test_upload_batch.py` | `normalize_path` 표: `a/b.md`, `a\\b.md`, `./a//b.md`, `../a.md`, `a/../b.md`, `/a.md`, `C:/a.md`, `C:a.md`, `\\\\srv\\s\\a.md`, `a.md:x`, 제어 문자, U+202E, NFD 한글 → NFC, 전각 `a／b.md`·`a＼b.md`·U+2215, `CON.md`(통과), `max_path_chars` 경계 / 건너뜀 이유 열둘 각각, `a.md.`·`a.md `는 `unsupported_type` / 디렉터리 항목은 skipped에 없고 항목 수에는 셈 / 중복(대소문자·NFC 차이)은 모두 건너뜀, 내용이 같은 다른 이름은 둘 다 받음 / 순서(casefold 경로) / 상한(경계값 같음은 통과, +1은 `BatchLimitExceeded`의 limit·max·actual) / `read_budget`이 남은 합계로 줄어듦 / `batch_name`(압축, 공통 첫 조각, 없음) / xlsx 항목은 `nested_archive`가 아니고 `.zip` 항목은 `nested_archive` / `SKIP_REASONS`·`BATCH_KINDS`·`BATCH_STATUSES`와 계약 `get_args`가 같음 |
| 새 `tests/unit/test_archive.py` | 이름 해석: UTF-8 플래그, 플래그 없는 cp949, 플래그 없는 UTF-8, 어느 것도 아니면 cp437 그대로 / Windows처럼 `filename`이 바뀌어도 `orig_filename` 기준(역슬래시 이름 항목) / 심볼릭 링크 속성: `create_system == 3`이면 symlink, 0(DOS)이면 아님 / 암호 플래그 / bzip2·lzma·99 항목은 `compression_ok=False` / 거짓 선언 크기 → `ArchiveInvalid` / 0x800 플래그 + 비UTF-8 이름 → `ArchiveInvalid` / 빈 압축(`PK\x05\x06`)이 열림 / `read_member`가 budget에서 멈춤 / **퍼징**: 정상 압축(md·xlsx 섞음)을 `random.Random(고정 시드)`로 200회 손상(바이트 뒤집기, 구간 지우기, 잘라내기, 헤더 필드 덮어쓰기)해 `check_directory`→`open_archive`→`entries_of`→`read_member`를 돌리면 결과는 '성공' 또는 `ArchiveInvalid`·`BatchLimitExceeded`뿐 |
| `tests/unit/test_parse.py` | `split_blocks`·`TextParser` 결과가 이 CR 전과 같음(기존 테스트 그대로) / `split_spans` 투영 == `split_blocks`(`data/specs` 전부, 무작위 문자열) / `split_spans` 줄 범위(kv, 표 행, 여러 줄 text, 공백 줄 사이, CRLF·CR) / `decode_text` 인코딩 반환(utf-8-sig, cp949) / xlsx: 항목 수가 `max_zip_entries`를 넘는 xlsx는 `ParseError`, EOCD가 깨진 xlsx는 기존 메시지, gold xlsx는 그대로 |
| `tests/unit/test_ops_schema.py` | 새 표, 컬럼, 인덱스 둘 / `_add_missing_columns`가 v3 모양의 기존 파일(옛 `source_doc`)에 컬럼 셋과 인덱스 둘을 더하고, 두 번 열어도 같음(기존 `test_add_missing_columns_is_idempotent` 확장) / 새 DB와 이전한 DB의 `source_doc` 컬럼·인덱스 집합이 같음 / `storage_key` 고유(같은 값 둘은 IntegrityError, null 둘은 됨) |
| `tests/unit/test_ops_web.py` | `set_storage_key` 조건부(두 번째는 False) / 묶음 add·finish·get·by_ids·list(status)·`tasks_of_batch` 순서 / `documents_by_ids`의 storage_key |
| `tests/unit/test_config.py` | 새 설정 읽기 / `max_members > max_zip_entries` 거부 / `max_zip_entries > 1000` 거부 / 경로 표의 잘못된 path·method 거부 / `SOURCE_STORE_DIR` 상대·절대(Windows 드라이브 문자 문자열) 해석 |
| `tests/unit/test_context.py` | 운영 조립의 `ctx.sources`가 `SOURCE_STORE_DIR` 루트 / 데모는 임시 폴더 아래 / 조립이 폴더를 만들지 않음 / **H3 검증**: 프로젝트 루트, 그 상위, `ontology/`, `ontology/` 안, 운영 DB 폴더(`data`)는 `ValueError`이고 `data/uploads`·바깥 절대 경로는 됨(`resolve` 뒤 비교, `..`가 섞인 값도) |
| `tests/unit/test_demo_backend.py` | `close`가 보관 폴더째 지움(`upload_dir` 대신 `ctx.sources.root`) / `data/specs` 셋을 zip으로 묶어 A-25 → 문서 셋 → A-02 → 첫 검토 payload가 단건 업로드와 같음 / A-23 바이트가 원본과 같음 |
| `tests/unit/test_api_flow.py` | `test_upload_checks`: 저장 경로 대신 `storage_key == f"{doc_id}.txt"`, 보관소 바이트 = 업로드 바이트, `.zip` → 415, 256자 이름 → 422 `FILENAME_TOO_LONG`, 본문 상한 초과 → 413 `REQUEST_TOO_LARGE` / A-02가 `storage_key`의 `local_path`를 그래프 입력으로 씀(행의 `path`를 다른 값으로 바꿔 둔 뒤에도 처리됨) |
| 새 `tests/unit/test_api_sources.py` | A-23: 200 바이트·헤더 셋, 한글 이름, 404 셋(행 없음, `storage_key` null, 파일 지움), 409(파일 바이트 바꿈), 429(게이트를 미리 채움) / A-24: md·cp949 txt의 줄과 locations, payload 전(uploaded)이면 빈 locations, payload 블록 텍스트를 바꾼 행만 locations에서 빠짐, `split_spans`를 투영이 달라지도록 monkeypatch하면 locations가 빔, 옛 `contract_version` payload도 200, xlsx 415, 디코딩 실패 415(`reason: encoding`) / `DocumentView`의 `source_kind` 셋(text·spreadsheet·null)과 `batch`·`relative_path`가 항상 채워짐 / A-09 `PartDocumentRef.source_kind` |
| 새 `tests/unit/test_api_batches.py` | A-25 압축: 섞인 항목(md·txt·xlsx·`__MACOSX/._a.md`·`.DS_Store`·`~$b.xlsx`·pdf·중첩 zip·`../x.md`·중복 이름 둘·`CON.md`·`a.md.`) → 201, 문서는 `uploaded`·`batch`·`relative_path`, skipped의 이유와 순서, 압축 원본 보관(`archive_stored`), supplier 전달 / 폴더: `files`+`paths` → 첫 조각 이름, `path_name_mismatch` 422, `paths_mismatch` 422 / 오류: 둘 다·둘 다 없음 422, 확장자·매직 415, 크기 413, EOCD 항목 수 413(`ZipFile`을 열지 않음 — `zipfile.ZipFile`을 monkeypatch로 감시), 깨진 압축 422, 거짓 선언 크기 422, 등록 수·해제 합 413(details), 남은 합계 예산으로 읽다가 넘으면 413, 0건 422(`skipped` details), 모르는 협력사 422 / 검사 순서: 협력사 오류가 큰 압축 읽기보다 먼저 / 거부된 요청은 보관소와 운영 DB에 아무것도 남기지 않음(keys·행 수 비교) / 게이트가 차 있으면 429이고 쓰지 않음(게이트를 미리 잡은 상태로 호출. 스레드 타이밍에 기대지 않는다) / 2단계 중 `register_upload` 두 번째에서 실패(가짜 ops) → 첫 문서는 남고 묶음은 registering / A-26·A-27, 폴더 묶음의 A-27은 404 `SOURCE_NOT_STORED`, 없는 묶음 404 |
| `tests/unit/test_cli_run.py` | `run`이 원본을 보관(키·바이트)하고 `start_document` 경로로 같은 결과 / 원본 파일을 고친 뒤 시작 전 처리도 보관본을 읽음 / 지원하지 않는 확장자·상한 초과·긴 이름은 아무것도 기록하기 전에 BadParameter |
| `tests/unit/test_reconcile.py` | 검사 10a·10b·10b'(`verify_sources`)·10c·10d·10e 각각, 한 문서가 10a와 10b에 겹치지 않음, `problems`에 더해짐, `--apply`가 검사 10에서 아무것도 바꾸지 않음 / CLI 출력 줄(10c 문구) |
| 새 `tests/unit/test_source_migration.py` | dry run은 무변경 / `--apply`: 보관소 위치의 파일은 키만, 다른 위치에 해시가 같으면 복사 + 키, 없음·해시 다름·확장자 밖은 보고 / 상대 경로를 `PROJECT_ROOT` 기준으로 찾음 / 두 번 돌리면 대상 없음 / `path` 컬럼 그대로 |
| `tests/unit/test_contracts.py` | 새 모델 예시 검증, `Literal` 동기화 넷, 새 필드의 기본값 None(C0 단독 상태에서 기존 뷰가 통과), serialization 스키마에서 필수 |
| `tests/unit/test_import_boundaries.py` | `registry.uploads`·`registry.sources`·`registry.parsing.zipdir`이 `registry.api`를 import하지 않음 / **`src/registry/nodes/**`를 AST로 읽어 `sources` 속성 접근(`*.sources`)과 `registry.sources` import가 없음**(25 R4) / `api/body_limit.py`가 `registry`의 파이프라인 모듈(nodes, graph, service)을 import하지 않음 |

### 7.2 gold

`uv run pytest -q tests/gold`가 **기대값 변경 없이 76건 그대로** 통과해야 한다. 텍스트 파서 코드는 바뀌지 않고(25 R1), xlsx 파서는 EOCD 선검사 한 경로만 더해지며 gold xlsx는 상한 안이다. `start_run` 경로도 그대로다.

### 7.3 웹(vitest)

| 파일 | 분기 |
|---|---|
| 새 `web/src/test/source.test.tsx` | '원문' 탭은 `source_kind: "text"`에만 있고 처음 열 때 A-24를 한 번 부름 / 마우스를 올린 block_id의 줄 범위가 강조되고 `scrollIntoView` 호출 / locations에 없는 블록 안내 / 엑셀은 탭 없음·내려받기 있음 / `source_kind: null`이면 내려받기 없음 / 내려받기 성공이 `saveBlob`(서버 filename), 404·429면 오류 표시 / 원문 텍스트의 `<script>`가 글자로 보임 |
| `web/src/test/upload.test.tsx` | 폴더 선택 → 폴더 행 하나(지원 M개, `webkitRelativePath`는 `Object.defineProperty`) / zip → 압축 행 / 시작하면 A-25 FormData(`files`·`paths` 순서, `supplier`) 뒤 문서마다 A-02 / A-02 `QUEUE_FULL`에서 남은 A-02를 부르지 않고 토스트 / 건너뜀 토스트 / 묶음 행의 협력사 품번 비활성 / 413 `REQUEST_TOO_LARGE` 메시지 표시 |
| 새 `web/src/test/status.test.tsx` | 묶음 칩 → A-26 모달(건너뜀 이유 표시 이름, 압축 내려받기) / `uploaded` 행의 '처리 시작'이 A-02 / `relative_path` 표시 |
| `web/src/test/parts.test.tsx` | 연결 문서 내려받기 아이콘 |
| `web/src/test/contract.test.ts` | 새 예시가 스키마를 통과(기존 방식) |

### 7.4 완료 기준(cr-006을 test/temp에 머지하기 전)

- `uv run pytest -q -m "not neo4j"`, `uv run pytest -q`(Docker), `uv run registry contracts export && pnpm --dir web gen:types`가 생성물 차이 없음, `pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web test && pnpm --dir web build`
- **파이프라인 변경 0**: `uv run pytest -q tests/gold`가 76건 그대로 통과(기대값 변경 없음). `git diff test/temp -- src/registry/parsing/text.py`에서 기존 함수(`read_text`·`split_blocks`·`TextParser`) 줄이 바뀌지 않음. `src/registry/nodes/`에 변경 없음
- 데모 백엔드 수동 확인: `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1` + `pnpm --dir web dev`. `data/specs` 여덟 개와 `.DS_Store`·`__MACOSX/`를 넣은 zip, 같은 파일들의 폴더를 올려 문서, 건너뜀, 묶음 모달, 처리 시작, 원문 줄 강조, 원본 내려받기(한글 이름)를 확인한다
- 운영 DB(사람이 실행): `uv run registry migrate sources`(dry run 결과 확인) → `--apply` → `uv run registry reconcile`이 검사 10에서 어긋남 없음(남는 10d는 원본을 잃은 CLI 문서뿐이고 목록으로 보고한다)

---

## 8. 구현 단위

### 8.1 브랜치

- C0가 머지된 test/temp에서 통합 브랜치 `cr-006`을 딴다. 단위마다 worktree 브랜치(`cr-006-u1-store` 등)에서 일하고 `cr-006`으로 머지한다. test/temp에는 U5까지 끝나고 7.4절을 통과한 `cr-006`만 머지한다

### 8.2 단위

```
C0(슈퍼바이저, 묶음 계약) ─▶ U1 보관소·업로드 기반·입구 보호 ─┬─▶ U2 열람·정합·이전 ─┐
                                                            ├─▶ U3 묶음 업로드 ───┼─▶ U5 문서
                         C0 ─▶ U4 웹(가짜 fetch로 시작) ─────────────────────────┘
                         (U2 ‖ U3 ‖ U4 병렬. U4의 수동 확인은 U2·U3 뒤)
```

| 단위 | 범위 | 소유 파일 | 선행·병렬 | 완료 기준 명령 |
|---|---|---|---|---|
| C0 계약(슈퍼바이저) | 4.1절 모델·필드(기본값 None)·Literal, 예시 | `src/registry/contracts.py`, `src/registry/contract_examples.py`, `contracts/`(생성), `web/src/contract.gen.ts`(생성), `tests/unit/test_contracts.py`. **`views.py`는 건드리지 않는다** | 묶음 C0 | `uv run pytest -q -m "not neo4j"`, `uv run registry contracts export && pnpm --dir web gen:types`, `pnpm --dir web typecheck` |
| U1 보관소·업로드 기반·입구 보호 | 4.3절 `sources/`(store·local·media), `uploads/policy.py`, `parsing/zipdir.py`와 xlsx `_check_archive` 선검사, `api/body_limit.py`·`api/gates.py`, 4.4절 운영 DB 전부(묶음 메서드 포함), 4.6절 설정 전부(`.env.studio`·`.env.example` 한 줄씩), `ctx.sources` 조립·H3 검증과 `upload_dir` 제거, `register_document`·`register_upload`·`start_document`의 `_source_path`, A-01 전환(422 `FILENAME_TOO_LONG`, .zip 안내), CLI `run` 전환, `views.document_view`·`documents_by_ids`의 실제 `source_kind`·`batch`·`relative_path`(A-11은 `upload_batches_by_ids`로 한 번에) | 새 `src/registry/sources/__init__.py`·`store.py`·`local.py`·`media.py`, 새 `src/registry/uploads/__init__.py`·`policy.py`, 새 `src/registry/parsing/zipdir.py`, `src/registry/parsing/excel.py`(`_check_archive`만), 새 `src/registry/api/body_limit.py`·`gates.py`, `src/registry/stores/ops_repo.py`, `src/registry/config.py`, `settings.yaml`, `.env.studio`(한 줄 추가만), `.env.example`(주석 한 줄), `src/registry/context.py`, `src/registry/service.py`(register·start_document), `src/registry/api/requests.py`, `src/registry/api/deps.py`, `src/registry/api/app.py`(미들웨어·ApiServices·download_gate), `src/registry/api/views.py`, `src/registry/cli.py`(`run`), `tests/api_util.py`, 새 `tests/unit/test_source_store.py`·`test_source_media.py`·`test_upload_policy.py`·`test_body_limit.py`·`test_zipdir.py`, `tests/unit/test_parse.py`(xlsx 선검사 분기만), `tests/unit/test_ops_schema.py`, `tests/unit/test_ops_web.py`, `tests/unit/test_config.py`, `tests/unit/test_context.py`, `tests/unit/test_cli_run.py`, `tests/unit/test_api_flow.py`, `tests/unit/test_demo_backend.py`, `tests/unit/test_import_boundaries.py`, `upload_dir`·`Backend(upload_dir=)`를 쓰는 테스트(`tests/integration/test_proposal_flow_neo4j.py`, `tests/unit/test_cli_part_no_ops.py`, `tests/unit/test_mark_synced.py`, `tests/unit/test_proposal_cli.py`) | C0 뒤 | `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`(76건 그대로) |
| U2 열람·정합·이전 | A-23·A-24(`api/sources.py`, `routes_documents.py`, 내려받기 게이트 사용), `parsing/text.py`의 `decode_text`·`split_spans`(기존 함수 불변), 검사 10(`sources/audit.py`, `service.reconcile`, CLI 출력·`--verify-sources`), `migrate sources`, `ops_commands` | 새 `src/registry/api/sources.py`, `src/registry/api/routes_documents.py`, `src/registry/parsing/text.py`(새 함수 둘만 추가), 새 `src/registry/sources/audit.py`, `src/registry/service.py`(reconcile 부분), `src/registry/cli.py`(reconcile·migrate), 새 `src/registry/stores/source_migration.py`, `src/registry/ops_commands.py`, 새 `tests/unit/test_api_sources.py`, `tests/unit/test_parse.py`(spans 분기), `tests/unit/test_reconcile.py`, 새 `tests/unit/test_source_migration.py`, reconcile을 부르는 테스트의 ctx 조립(`service.reconcile`·`_backend`를 grep해 `sources` 추가) | U1 뒤, U3·U4와 병렬 | `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`(76건 그대로) |
| U3 묶음 업로드 | `uploads/batch.py`·`archive.py`, A-25~A-27(`api/batches.py`, 새 `routes_batches.py`), 묶음 게이트, 라우터 등록 | 새 `src/registry/uploads/batch.py`·`archive.py`, 새 `src/registry/api/batches.py`, 새 `src/registry/api/routes_batches.py`, `src/registry/api/app.py`(라우터·batch_gate), `src/registry/api/deps.py`(`batch_gate`), `tests/api_util.py`(게이트 인자), 새 `tests/unit/test_upload_batch.py`·`test_archive.py`·`test_api_batches.py`, `tests/unit/test_demo_backend.py`(묶음 시나리오) | U1 뒤, U2·U4와 병렬. `views.py`·`requests.py`·`zipdir.py`·`body_limit.py`는 읽기만 한다(`requests.documents` 재사용) | `uv run pytest -q -m "not neo4j"` |
| U4 웹 | 5절 전부 | `web/src/api/client.ts`, `web/src/components/ui.tsx`, `web/src/pages/review/SourcePanel.tsx`, 새 `web/src/pages/review/SourceText.tsx`, `web/src/pages/ReviewPage.tsx`(document 넘기기), `web/src/pages/StatusPage.tsx`, 새 `web/src/pages/BatchModal.tsx`, `web/src/pages/UploadPage.tsx`, `web/src/pages/PartsPage.tsx`, 새 `web/src/test/source.test.tsx`·`status.test.tsx`, `web/src/test/upload.test.tsx`, `web/src/test/parts.test.tsx` | C0 뒤(생성 타입), U2·U3와 병렬. 7.4 수동 확인은 U2·U3 뒤 | `pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web test && pnpm --dir web build` |
| U5 문서 | PRD #web-api(A-01 변경, A-23~A-27, 검사 순서, 오류 코드, 본문 크기 미들웨어와 경로 표), #ops-db(표·컬럼·인덱스, 보관소, 보존 정책, 보관 위치 옮기기 절차, 백업, CLI run 업로드 정책), #runtime(`ctx.sources` 주입과 노드 미참조, reconcile 검사 10, `migrate sources`, 운영 순서), settings 절, 확장 기능에 S3 이음매. DECISIONS에 H1~H51 요약. README 한 줄(Studio 보관 폴더, `migrate sources`). **CLAUDE.md는 고치지 않는다**(10절 문안을 최종 보고에 싣는다) | `docs/PRD.md`, `docs/DECISIONS.md`, `README.md` | U1~U4 뒤 | 문서의 A-번호·검사 번호가 C0 확정값과 같음(grep), `uv run pytest -q`(Docker) 전체 |

### 8.3 같은 파일을 여러 단위가 고치는 경우(선후가 정해져 겹치지 않는다)

- `src/registry/api/views.py`: U1만(실제 값). C0·U2·U3은 고치지 않는다
- `src/registry/service.py`: U1(register·start_document) → U2(reconcile)
- `src/registry/cli.py`: U1(`run`) → U2(reconcile·migrate)
- `src/registry/api/app.py`·`deps.py`·`tests/api_util.py`: U1(미들웨어, `upload_dir` 제거, download_gate) → U3(batch_gate·라우터)
- `src/registry/parsing/excel.py`: U1(`_check_archive`)만. `src/registry/parsing/text.py`: U2(새 함수 추가)만
- `tests/unit/test_parse.py`: U1(xlsx 선검사 분기) → U2(spans 분기). 같은 파일의 다른 테스트 함수만 더한다
- `src/registry/stores/ops_repo.py`: U1만(U2·U3은 Protocol을 읽기만 한다). U2·U3에서 메서드가 더 필요하면 멈추고 슈퍼바이저에게 보고한다
- `tests/unit/test_demo_backend.py`: U1(close) → U3(묶음 시나리오 추가)

### 8.4 다른 CR과 겹칠 수 있는 파일(슈퍼바이저 조정)

| 파일 | 이 CR이 고치는 것 | 겹침 가능 |
|---|---|---|
| `src/registry/contracts.py`, `contract_examples.py` | 4.1절 | 묶음 전체(C0에서 모음) |
| `src/registry/api/views.py` | `document_view` 새 필드, `documents_by_ids` 변환 | CR-004(D24 방식으로 채우는 뷰), CR-007(새 뷰 함수) |
| `web/src/api/client.ts` | 함수 다섯, `requestBlob` | CR-005·CR-007(새 함수) |
| `settings.yaml`, `src/registry/config.py` | `upload.max_name_chars`·`max_zip_entries`·`batch`, `api.max_concurrent_downloads`·`body_limit`, `SOURCE_STORE_DIR` | CR-005(`api.body_limit.routes`에 한 줄), CR-007(`ontology_versions` 절) |
| `src/registry/api/body_limit.py` | 새 공용 모듈 | CR-005는 모듈을 고치지 않고 settings 경로 표에 한 줄만 더한다(H51) |
| `src/registry/service.py`, `cli.py`, `ops_commands.py` | reconcile 검사 10, `migrate sources`, `MIGRATE_ORDER`, `start_document` | reconcile 검사 번호·운영 순서를 바꾸는 다른 CR, CR-004(service의 워터마크 기록) |
| `src/registry/api/app.py`, `deps.py` | 미들웨어, 게이트 둘, 라우터, `upload_dir` 제거 | 새 라우터를 붙이는 CR-005·CR-007 |
| `src/registry/stores/ops_repo.py` | 컬럼 셋, 표 하나, `_ADD_INDEXES` | 운영 DB를 바꾸는 CR-004·CR-008 |
| `src/registry/context.py` | `ctx.sources` 조립과 검증, `upload_dir` 제거 | 조립을 바꾸는 CR-007(`OntologyCatalog`), CR-008 |
| `.env.studio`, `.env.example` | 한 줄씩 | 환경 변수를 더하는 다른 CR |
| `web/src/pages/review/SourcePanel.tsx`, `ReviewPage.tsx`, `StatusPage.tsx`, `UploadPage.tsx`, `PartsPage.tsx` | 5절 | 검토 화면·목록을 고치는 CR-004·CR-005 |
| `docs/PRD.md`, `docs/DECISIONS.md`, `README.md` | U5 | 묶음 전체 |
| `CLAUDE.md` | **고치지 않는다**(10절 문안) | 묶음 전체의 개정 문안을 슈퍼바이저가 모아 사용자에게 |

---

## 9. 남은 위험·후속

### 9.1 슈퍼바이저 결정(확정)

1. Protocol 추가·변경: 새 `SourceFileStore`(put·open·stat·local_path·keys), `OpsRepo`의 메서드 여덟과 `add_source_doc` 인자 셋을 받아들였다(D22 선례와 같은 성격)
2. 운영 DB 스키마: 새 표 `upload_batch`, `source_doc` 컬럼 셋, 인덱스 둘(고유 하나 포함, 4.4절)
3. settings 새 키: `upload.max_name_chars`·`max_zip_entries`·`batch` 다섯, `api.max_concurrent_downloads`·`body_limit`(4.6절 근거). 환경 필드 `SOURCE_STORE_DIR`(검증 포함)
4. 주입 위치는 `RegistryContext.sources`로 확정했다(H4, 노드 미참조 정적 테스트)
5. 동작 변경 둘 승인: CLI `run`이 원본을 보관소에 복사하고 `start_document` 경로로 간다(H9), A-01이 256자 이상 이름을 422로 막는다(H11)
6. 번호는 A-23~A-27, reconcile 검사 10으로 가번호를 유지한다(H43). C0에서 묶음 전체를 확정한다
7. 압축률 상한을 두지 않는다(H26). reconcile 10d를 어긋남 수에 넣는다(H38)
8. CLAUDE.md는 고치지 않고 10절 문안을 사용자에게 넘긴다(H50)

### 9.2 위험

- `split_spans`는 `split_blocks`와 규칙을 따로 구현한다(H18). 둘이 어긋나면 A-24의 줄 범위가 비지만 파이프라인과 gold에는 영향이 없다. 어긋남은 투영 비교 테스트가 잡고, 고칠 것은 `split_spans`다
- xlsx 파서에 EOCD 선검사가 더해진다(H46). 거부 경로만 새로 생기며 gold 76건으로 확인한다. 항목이 500개를 넘는 정상 엑셀(이미지·차트가 아주 많은 파일)이 있으면 그 문서는 failed(ParseError)가 되므로 `max_zip_entries`를 조정한다
- 묶음 50건을 올린 직후 화면이 A-02를 연속으로 부르면 대기열 20에서 429가 난다. 의도한 동작이고(H34) '처리 시작' 버튼으로 이어 간다
- 본문 크기 미들웨어는 응답이 이미 시작된 뒤 넘는 경우를 막지 못한다(다시 던져 연결이 끊긴다). 업로드 경로는 본문을 다 받은 뒤 응답하므로 해당하지 않는다
- 보관 위치를 옮기면 절대 경로를 든 체크포인트와 어긋난다(6.4절 절차)
- 인증이 없어 원본 내려받기를 누구나 할 수 있다(지금 A-04의 블록 노출과 같은 범위)

### 9.3 후속

- **S3·MinIO 구현**: `S3SourceStore`(의존성 필요: boto3 또는 minio. 그때 이유·버전·대안을 제시하고 승인받는다). 키를 그대로 객체 키로 쓰고(`aws s3 sync`류로 옮긴다), `open`은 객체 스트림, `local_path`는 `data/cache/sources/{key}`에 내려받는다. 그때 `service.start_document`·`retry_run`이 실행 전에 `local_path`로 캐시를 채우는 한 줄이 필요하다(지금 로컬 구현은 할 일이 없다). 'put이 없을 때만 만들기'는 조건부 쓰기(`If-None-Match: *`)로 옮긴다. 조립은 `context.source_store(settings)` 한 곳에 환경 필드 하나(`SOURCE_STORE_URL` 등)를 더한다
- **보존·삭제 CR**: 법무·품질 요구가 정해지면 `delete`, 보존 기한(settings), 법적 보존 표시, reconcile 연동을 둔다
- **#13 연결(CR-007 V1 후속)**: `registry ontology export <version>`이 이 Protocol에 스냅샷 JSON을 쓰려면 `KEY_PATTERN`에 `ontology/{semver}.json` 꼴을 더하고, `keys()`(한 단계 폴더 하나 추가)와 reconcile 10c가 그 접두사를 문서 키와 구분하게 한다
- Info-ZIP 유니코드 경로 확장 필드(0x7075) 해석, 폴더 끌어다 놓기(`DataTransferItem.webkitGetAsEntry`), 업로드 멱등 키(클라이언트가 보낸 ULID), 바이러스 검사 훅(업로드 정책 단계에 Protocol로), 임시 파일 잔여물 보고, 운영 앞단(리버스 프록시)의 본문 상한(미들웨어와 같은 값)
- **ERP·MES**: `storage_key`·`sha256`은 ERP 문서 관리의 첨부 파일 연동(품목과 근거 문서 원본 연결)과, MES 검사 성적서 같은 2차 문서를 같은 보관소에 두는 기반이다. `upload_batch`는 협력사 입고 문서 꾸러미(납품 패키지) 단위와 맞춘다. `PartExport`에 연결 문서의 `{doc_id, sha256, filename}`을 더하는 것은 별도 CR(계약 변경)이다

---

## 10. CLAUDE.md 개정 문안(사용자 반영 대기)

어떤 단위도 CLAUDE.md를 고치지 않는다(25 D1). 아래 문안은 슈퍼바이저가 묶음 최종 보고에 실어 사용자가 반영한다. 반영 전에도 구현과 테스트는 이 문안 없이 돈다.

1. **'명령어' 절에 더할 줄**
   - `- 원본 보관 이전(기존 문서에 보관 키 채우기): uv run registry migrate sources / uv run registry migrate sources --apply`
   - `- 저장소 정합 확인` 줄을 `uv run registry reconcile [--apply] [--verify-sources]`로 바꾼다(`--verify-sources`는 보관 원본 전체의 SHA-256을 다시 계산한다)
2. **'단건 실행' 줄 설명**: `- 단건 실행: uv run registry run data/specs/<file> [--supplier X --supplier-part-no Y] (X는 data/seed/suppliers.yaml의 코드. 원본은 보관소(SOURCE_STORE_DIR)에 복사한 뒤 처리하고, 웹 업로드와 같은 상한(settings.upload의 max_bytes·max_name_chars, 확장자 md·txt·xlsx)을 적용한다)`
3. **원칙 16 보충**(문장 끝에 더한다): `압축(zip)·폴더 업로드의 항목 이름과 상대 경로도 데이터다. 저장 경로·키에 쓰지 않고(보관 키는 서버가 만든 ULID 키뿐), 압축은 풀기 전에 settings.upload의 상한(max_zip_entries, batch.*)으로 막는다. 요청 본문 크기는 settings.api.body_limit의 경로별 상한으로 막는다.`
4. **'그래프 확인(.env.studio …)' 줄 괄호 안**: `별도 운영 DB` 뒤에 `·별도 원본 보관 폴더(data/studio/uploads, Studio 그래프 실행에서는 쓰이지 않고 .env.studio 값으로 CLI run을 돌릴 때만 쓰인다)`를 더한다(U5에서 문안을 고쳤다. 아래 '구현 중 달라진 점' H48)

---

## 구현 중 달라진 점

U1~U3(코드)과 U5(문서)를 2차 묶음 통합 브랜치 `batch2`에서 구현했다. 본문은 승인본 그대로 두고(가번호 포함) 달라진 점을 여기에 모은다. U4(웹)는 병렬로 진행 중이라 화면 구현의 세부는 U4 보고에 있다(PRD #web-api의 화면 문단은 5절 기준으로 적었다).

### 번호 대응(슈퍼바이저 확정)

| 본문 가번호 | 확정 번호 | 경로 |
| --- | --- | --- |
| A-23 | **A-24** | `GET /documents/{doc_id}/source` |
| A-24 | **A-25** | `GET /documents/{doc_id}/source/text` |
| A-25 | **A-26** | `POST /upload-batches` |
| A-26 | **A-27** | `GET /upload-batches/{batch_id}` |
| A-27 | **A-28** | `GET /upload-batches/{batch_id}/source` |
| reconcile 검사 10 | **검사 10**(그대로) | 원본 보관(CR-008 표시 번호 중복은 11) |

본문의 A-23~A-27은 위 표로 읽는다(예: 4.2절의 'A-25 검사 순서'는 A-26, 'A-27의 200'은 A-28). 코드·계약·테스트·PRD는 확정 번호를 쓴다.

### U1 보관소·업로드 기반·입구 보호

- **H3 검증 위치**(슈퍼바이저 후속): 4.3절은 조립 함수 `context.source_store(settings)`가 검증한다고 했지만, 검증은 `check_source_store_dir(settings)`로 따로 두고 API·CLI 시작 지점(`build_backend`, `build_context(check_sources=True)`(CLI `run`·`resume`·`retry`), `migrate sources`)에서만 부른다. Studio 기본 context(노드 경로)는 보관소를 쓰지 않으므로 검증 실패로 노드가 죽지 않게 했다. 운영 조립은 `LocalSourceStore(source_store_dir().resolve())`다
- **H6 대체 경로**(슈퍼바이저 후속, db 권고로 결정 변경): 본문의 '그 밖의 OSError면 배타 생성' 대신 링크 미지원 오류(Windows winerror 1·50, POSIX `EPERM`·`ENOTSUP`·`EOPNOTSUPP`·`EXDEV`)에서만 최종 키를 `O_CREAT|O_EXCL`로 직접 만들고, 쓰기에 실패하면 그 파일을 지운다. `PermissionError`·`ENOSPC`는 그대로 실패한다. 지원 여부는 보관소마다 첫 put에서 정해 기억하고, 시작은 거부하지 않는다
- **EOCD 선검사**(슈퍼바이저 후속): zipfile은 EOCD 항목 수가 아니라 `cd_size` 바이트만큼 돌며 항목을 만든다. 그래서 항목 수 검사만으로는 우회된다. `check_entries`가 `cd_size`에 바이트 상한 `cd_byte_cap = max_zip_entries × (46 + max_path_chars × 4 + 512)`을 두고(넘으면 묶음은 422 `ARCHIVE_INVALID`(`directory_bytes`), xlsx는 ParseError), 연 뒤 `check_member_count(len(infolist()))`를 다시 본다. EOCD 위치는 zipfile(`_EndRecData`)과 같은 규칙이다(끝 22바이트가 주석 없는 EOCD면 그것, 아니면 꼬리 22 + 65535바이트에서 마지막 서명, zip64 위치 표시는 EOCD−20, 중앙 디렉터리 시작 = EOCD 위치 − `cd_size`(zip64면 76바이트 더)). 예외는 `ZipDirectoryInvalid`(손상)와 `ZipEntriesExceeded(reason)`(상한) 둘이다
- **본문 크기 미들웨어**(슈퍼바이저 후속): `receive`에서 던진 예외를 FastAPI 폼 파싱이 400으로 바꾸므로, '넘침' 표지를 세우고 `send`를 감싸 넘친 뒤의 `http.response.start`를 413으로 바꿔치고 나머지 응답을 버린다. 테스트는 실제 A-01·A-26 라우트로 한다(`test_body_limit.py`·`test_api_flow.py`·`test_api_batches.py`). 미들웨어는 `registry`를 하나도 import하지 않고 설정 모양은 Protocol(`BodyLimitConfig`)로만 안다
- **업로드 정책**: 내용을 읽기 전에 확장자·이름 길이를 보는 `policy.check_name`을 따로 두었다(A-01 순서: 확장자 → 이름 길이 → 크기 → xlsx 매직 → 협력사). 확장자가 `ARCHIVE_EXTENSION`(zip)이면 415 메시지가 묶음 업로드를 안내한다. 이름이 비면 `upload`(`FALLBACK_NAME`)
- **A-11 묶음 읽기**: `DocumentView.batch`의 묶음 행은 `views`가 아니라 `requests.documents`가 `upload_batches_by_ids`로 한 번에 읽어 `document_view(..., batches=)`로 넘긴다
- **CR-008 규칙**: `add_source_doc`·`set_storage_key`·`add_upload_batch`·`finish_upload_batch`는 `write_session`, 조회는 `read_session`이다(슈퍼바이저 후속)

### U2 열람·정합·이전(U1 diff 검토 반영 포함)

- **U1 검토 R1**: `os.link` 성공 뒤 임시 파일 삭제가 실패해도(Windows WinError 32, 백신·색인기) put을 실패시키지 않는다(최종 파일은 이미 온전하다). 로그만 남기고, 남은 임시 파일(`{키}.tmp-{ULID}`)은 `LocalSourceStore.leftovers()`(로컬 구현만의 선택 기능 `LeftoverListing`. `SourceFileStore` Protocol은 그대로)로 reconcile 10c에 따로 보고한다(이름·크기·수정 시각. 나이 기준 숫자는 두지 않는다). `SourceFindings.leftovers`도 어긋남 수에 든다
- **U1 검토 R2**: zip64 EOCD 위치 규칙이 파이썬 패치에 따라 바뀔 수 있어, `ZipFile`을 연 뒤 `start_dir`이 선검사의 `cd_offset`과 다르면 거부한다(묶음 422 `ARCHIVE_INVALID`(`start_dir`), xlsx NOT_ZIP). 픽스처마다 `zipfile._EndRecData` 결과와 같은지 동등성 테스트를 둔다(`test_zipdir.py`·`test_archive.py`)
- **U1 검토 R3**: xlsx의 `zipfile.ZipFile(path)` 열기 예외(BadZipFile·ValueError·OSError·NotImplementedError·EOFError 등)를 `ParseError(NOT_ZIP)`로 바꾼다
- **U1 검토 사소**: `Content-Length`는 `isascii()`와 `isdigit()`가 함께 참일 때만 숫자로 본다. `policy.display_name`이 범주 C(Cf 포함) 문자를 지운다. 413 응답에 CORS 헤더가 없음을 `body_limit.py` 문서에 기록했다(미들웨어가 CORS보다 바깥. 지금 웹은 같은 출처)
- **게이트 놓기**(슈퍼바이저 후속): 생성기가 시작되기 전에 연결이 끊기면 생성기의 finally가 돌지 않으므로, 응답 객체(`GatedStream`)의 `__call__`을 try/finally로 감싸 파일을 닫고 자리를 놓는다. 응답을 만들기 전에 끝나는 경로(404·409·그 밖의 예외)도 놓는다. 놓는 함수는 한 번만 놓는다
- **공용 내려받기 함수**: A-24 문서 내려받기와 A-28 묶음 압축 내려받기의 게이트·스트리밍 해시·전송을 `api.sources.stream_stored(svc, StoredDownload)` 하나로 모았다(U3의 별도 구현을 대체, 마무리 교차 검토 후속). 오류 코드·details는 그대로다. A-28의 오류 details는 `{batch_id}`이고 `command`가 없다
- **A-25 상한**: `max_bytes + 1`까지만 읽어, 넘으면 기록 크기가 상한 안인데 파일이 큰 경우는 409 `SOURCE_MISMATCH`, 기록부터 상한 밖이면 415 `SOURCE_NOT_TEXT`(`reason: "too_large"`, `max_bytes`)다(본문에 없던 분기). 줄 목록은 새 함수 `normalized_lines`(CRLF·CR → LF 뒤 나누기)다. `read_text`·`split_blocks`·`TextParser`는 바뀌지 않았다
- **reconcile 검사 10**: `audit_sources(docs, batches, store, *, verify, leftovers=())`. `SourceFindings`에 `leftovers`와 `verified`가 더해졌다. 형식이 아닌 키가 운영 DB에 있으면(손으로 고친 행) 10a로 센다. CLI 줄은 `- 10 …` 꼴이고 JSON은 `"sources"`다
- **migrate sources**(H39와 순서가 다름): 본문은 `path`를 먼저 찾는다고 했지만, 보관소의 그 키를 먼저 본다(지금 `data/uploads`의 파일. 해시가 같으면 `keyed`, 다르면 `changed`로 보고만 하고 덮어쓰지 않는다). 없을 때만 `path`(그대로, 상대면 `PROJECT_ROOT` 기준도)를 찾아 `copied`·`missing`·`changed`다. `--apply`는 행마다 커밋(CR-008 규칙)하고, 그 사이 다른 실행이 채운 행은 `skipped`, 판정 뒤 파일이 바뀌었으면 보관하지 않고 `changed`다. 결과 키에 `skipped`가 더해졌다. 명령은 시작할 때 보관 위치를 검증한다
- **Windows `\\?\` 경로**: CR-008 U5가 부하 확인에서 동시 첫 업로드의 500(`InvalidSourceKey`)을 찾아 `put`이 키 폴더를 먼저 만든 뒤 경로를 확인하게 고쳤다(CR-008 설계서 '구현 중 달라진 점(U5)', `test_source_store_race.py`). U2는 남은 경우(보관 폴더가 없을 때 읽기가 첫 쓰기와 겹침)를 고쳤다: `_path`가 `resolve()` 결과의 확장 경로 접두어(`\\?\`, `\\?\UNC\`)를 떼고 대소문자를 운영체제 규칙으로 맞춰 비교한다(`plain_path`·`is_within`). 그래서 그 경우 결과가 `InvalidSourceKey`가 아니라 '없음'이다

### U3 묶음 업로드

- **검사 순서 보강**: 압축은 확장자(415) → **압축 파일 이름 길이(422 `FILENAME_TOO_LONG`)** → 크기(413) → 매직(415) → EOCD(413·422) → 열기·목록(422) → 연 뒤 `start_dir`·실제 항목 수(422·413)다. 이름 길이 검사는 본문에 없었다(묶음 이름이 응답과 내려받기 헤더에 쓰이므로 A-01과 같게 했다). 압축에 `paths`가 함께 오면 422 `archive_or_files`다
- **경로 정규화**: 위험 문자 범주에 본문의 Cc·Cf 말고 Cs·Zl·Zp와 `text_safety.HIDDEN_CHARS`를 더했다(`UNSAFE_CATEGORIES`, 표시 줄을 깨거나 보이지 않는 문자). `unsafe_path` 항목의 표시 경로는 `masked_name`(범주 C를 `?`로, `max_path_chars`로 자름)이다
- **읽기 판정**: 읽은 항목 하나는 `check_read(upload, read_so_far, data)`가 본다(항목 상한이면 `too_large`, 누적 합계를 넘으면 `BatchLimitExceeded("unpacked_bytes")`). 폴더 파트는 `seek`으로 길이만 재고 읽을 때 예산만큼만 읽는다. `Skip`에 원래 순서 `index`가 있다
- **모듈 시그니처**: `open_archive(data, directory, upload)`(선검사 결과를 받아 `start_dir`·항목 수를 다시 본다), `read_member(archive, index, budget)`, `ArchiveInvalid(reason)`. Literal 비교(`UploadBatchKind`·`UploadBatchStatus`·`BatchSkipReason` = `uploads.batch` 상수)는 U3이 넣었다
- **A-28**은 처음에 별도 구현이었고 U2가 공용 함수로 모았다(위)

### U5 문서

- PRD는 CR-006 부분만 고쳤다: 맨 앞 'CR-006 변경', #web-api(A-01 행, A-24~A-28 행, `DocumentView` 필드 목록, '원본 보관·근거 원본 열람·묶음 업로드' 문단: 본문 크기 미들웨어와 경로 표(CR-005 검색 행 포함), A-01·A-25·A-26 검사 순서, 내려받기 공통, 항목 규칙, 화면, 권한, 데모), #ops-db(표 `source_doc`·`upload_batch`, CLI `run` 문장, '원본 보관': Protocol·키·쓰기·보관 위치·보존(기한 없음, 삭제 경로 없음)·백업·위치 옮기기 절차·CLI `run` 정책·운영 DB 변경·settings·xlsx 선검사), #runtime('원본 보관소 주입', '원본 보관 정합'(검사 10a~10e와 남은 임시 파일), '원본 보관 이전', '운영 순서'), 개발 순서 끝 '확장 기능: 원본 보관소 S3·MinIO'. #layout 디렉터리 트리는 문서 마무리 단위 몫이다(슈퍼바이저 후속)
- DECISIONS에 CR-006 절(번호 대응, H1~H51 요약과 슈퍼바이저 결정, 운영 순서, CLAUDE.md 대기, 남은 위험)을 더했다
- README: 명령 표에 `migrate sources`, 단건 실행 블록의 `reconcile [--verify-sources]`와 `run`의 보관·상한 문장. Studio 보관 폴더 문장은 U1이 슈퍼바이저 문안대로 넣은 것을 그대로 둔다
- **H48 문안(10절 4)**: 본문은 '그래프 확인' 줄에 `·별도 원본 보관 폴더(data/studio/uploads)`를 더하라고 했지만, 그 값은 Studio 그래프 실행에서는 쓰이지 않는다(노드는 보관소를 읽지 않는다). 슈퍼바이저 후속대로 '`.env.studio` 값으로 CLI run을 돌릴 때만 쓰인다'를 괄호에 넣었다
- CLAUDE.md는 고치지 않았다(10절 문안은 사용자 반영 대기)

### 정리

| 항목 | 설계서 본문 | 구현 | 단위 |
| --- | --- | --- | --- |
| API 번호 | A-23~A-27 | **A-24~A-28** | C0 |
| H3 검증 | 조립 함수 안 | 시작 지점(`check_source_store_dir`), Studio 노드 경로는 안 함 | U1 |
| H6 대체 경로 | 그 밖의 OSError | 링크 미지원 errno만, 최종 키 배타 생성 + 실패 시 삭제, 지원 여부 기억 | U1 |
| 임시 파일 정리 실패 | put 실패 | 로그만, 10c에 남은 임시 파일 보고 | U2 |
| EOCD 우회 | 항목 수만 | `cd_size` 바이트 상한 + 연 뒤 항목 수 + `start_dir` 일치 | U1·U2 |
| xlsx 열기 예외 | (없음) | `ParseError(NOT_ZIP)` | U2 |
| 본문 413 | 응답 전이면 413 | '넘침' 표지 + 응답 시작 바꿔치기(폼 파싱의 400 대신) | U1 |
| 게이트 놓기 | 생성기 finally | 응답 `__call__` finally + 앞쪽 경로, 공용 `stream_stored` | U2 |
| A-25 상한 | `max_bytes + 1`까지 읽음 | 넘으면 409 또는 415 `too_large` | U2 |
| migrate sources | path 먼저 | 보관소 키 먼저, `skipped`, 행마다 커밋 | U2 |
| 압축 이름 길이 | (없음) | 422 `FILENAME_TOO_LONG` | U3 |
| 경로 위험 문자 | Cc·Cf | Cc·Cf·Cs·Zl·Zp + `HIDDEN_CHARS` | U3 |
| Windows `\\?\` | (없음) | 키 폴더 먼저(CR-008 U5), 접두어·대소문자에 강한 비교(U2) | CR-008 U5·U2 |
| 10절 4 문안 | 별도 원본 보관 폴더 | CLI run에만 쓰인다고 정확히 | U5 |

## 변경 이력

- v1(2026-11-01): 초안
- v2(2026-11-01): 교차 검토 25·db와 슈퍼바이저 결정 반영(머리말 'v2 변경 요약')
- 구현(2026-11-01): C0·U1·U2·U3을 batch2에 구현, U4(웹) 병렬, U5 문서. 본문은 승인본 그대로 두고 '구현 중 달라진 점'을 덧붙였다. 확정 번호 A-24~A-28·검사 10
