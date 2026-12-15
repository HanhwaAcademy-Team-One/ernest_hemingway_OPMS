"""파이프라인 State 스키마. PRD 5절(#state)을 그대로 옮긴 것이다. 필드를 바꾸려면 먼저 팀에 묻는다."""
from typing import Annotated, Literal, TypedDict

Level = Literal["error", "warning"]
Method = Literal["llm", "code", "human"]
Stage = Literal["map_class", "extract", "normalize", "validate", "dedupe",
                "review", "reserve", "register"]
Presence = Literal["stated", "stated_none", "not_found"]

class Block(TypedDict):            # 파싱 결과 한 조각
    block_id: str                  # 텍스트 "b3", 엑셀 "Sheet1!A4", (이후 PDF "p2-b5")
    kind: Literal["text", "kv", "table_row"]
    text: str
    page: int | None
    sheet: str | None
    cell: str | None

class Evidence(TypedDict):
    raw_text: str | None           # 값이 들어 있는 원문 구절 그대로. not_found면 None
    block_id: str | None
    methods: list[Method]          # 처리 이력 누적: ["llm", "code"]
    confidence: float
    trace_id: str | None           # 이 값을 만든 LLM 호출의 LangSmith trace id
    note: str | None               # "복합 표기에서 분해", "단위 없음, 기준 단위로 간주" 등

class PropValue(TypedDict):
    prop_key: str                  # "length"
    value: str | float | None      # 정규화 후 값. 개념형은 '선택 가능한 개념 코드 또는 None'만(불변식, 아래)
    unit: str | None               # 정규화 후 단위(기준 단위)
    raw_value: str | None          # 정규화 전 값(LLM 또는 사람이 준 그대로)
    raw_unit: str | None
    candidates: list[str] | None   # 개념형이 모호할 때 후보 코드(예: ["SUS304", "SUS316"]). 그 외 None
    presence: Presence
    evidence: Evidence

class Issue(TypedDict):
    stage: Stage                   # 이 이슈를 만든 단계. 교체 단위
    level: Level
    prop_key: str | None
    code: str                      # 6절 이슈 코드표
    message: str
    data: dict | None              # 후보 목록, 충돌 값 등

class DupCandidate(TypedDict):
    part_no: str
    class_code: str
    score: float
    verdict: Literal["confirmed", "suspected"]
    capped: bool                   # 불완전 값 때문에 suspected로 제한됐는가
    class_capped: bool             # 후보 클래스가 문서 클래스와 달라(같은 계열의 형제) suspected로 제한됐는가(KAN-115)
    via: Literal["supplier_part_no", "key_props"]
    supplier_part_source: Literal["input", "document"] | None   # via=supplier_part_no일 때 그 협력사 품번의 출처
    matched: dict[str, bool | None]           # 핵심 속성별 일치. None = 비교 제외
    conflicts: dict[str, dict]                # {prop: {"doc": .., "part": ..}}
    part_values: dict[str, str | float | None]  # 기존 품번의 핵심 속성값(정규형: 개념은 코드, 숫자는 기준 단위). payload의 label·key_values

class DocField(TypedDict):          # 온톨로지 밖 문서 메타데이터
    value: str | None
    raw_text: str | None
    block_id: str | None
    confidence: float

class ReviewDecision(TypedDict, total=False):
    # contracts.ReviewDecisionIn과 필드가 같다(auto_hold만 내부용으로 더 있음). 동기화 테스트로 맞춘다
    action: Literal["approve", "edit", "set_class", "reject", "recheck", "auto_hold"]  # auto_hold는 계약에 없다. recheck: 중복만 다시(CR-004)
    reviewer: str
    class_code: str                # set_class일 때. 현재 클래스 그대로 진행할 때도 같은 코드로 set_class
    edits: dict[str, str | float | None]       # prop_key -> 값(단위 포함 문자열 허용)
    reject_reason: str             # reject일 때. 9절 사유 코드
    link_to: str | None            # 기존 품번에 연결할 때 part_no, 신규면 None
    accept_conflicts: bool         # link_to의 속성 충돌·계열 차이를 알고 승인함
    confirm_doc_supplier_part_no: bool   # 문서에서 읽은 협력사 품번을 확인했고 마스터에 저장해도 됨
    confirm_doc_supplier: bool     # 문서에서 읽은 협력사를 확인했고 그 협력사의 단가를 마스터에 저장해도 됨(협력사·단가)
    accept_price_change: bool      # 같은 (협력사, 부품)의 다른 단가를 알고 바꿔도 됨(price_conflict 뒤)
    quote_edits: dict[str, str | float | None]  # 견적 값(unit_price·currency·quantity·amount) -> 값. quote_overrides로 간다
    review_round: int              # 담당자가 본 라운드. 웹 재개는 필수, CLI는 생략 시 현재 라운드
    comment: str

class ExtractionAttempt(TypedDict):  # 03 extract가 시도마다 추가(지우지 않음)
    retry_count: int               # 이 시도의 retry_count(첫 시도 0)
    props: dict[str, PropValue]    # 이 시도에서 받은 값(재추출이면 대상 속성만)
    trace_id: str | None

def merge_issues(old: dict[str, list[Issue]], new: dict[str, list[Issue]]) -> dict[str, list[Issue]]:
    """단계 키 단위로 교체한다. 빈 목록을 주면 그 단계 이슈가 지워진다."""
    return {**(old or {}), **(new or {})}

class PipelineState(TypedDict, total=False):
    review_id: str                 # = thread_id. ULID("01JBX3…"). 표시 번호 review_no("rv-0001")는 운영 DB에만
    doc_id: str                    # ULID. 표시 번호 doc_no("doc-0001")는 운영 DB에만
    source_path: str
    candidate_no: int | None       # 그래프 입력(CR-012). 한 문서에서 이 검토 건이 맡은 부품의 번호. 계획이 없거나 single이면 넣지 않는다. 노드는 쓰지 않는다
    candidate_block_ids: list[str] # 그래프 입력(CR-012). 이 후보 자신의 블록 id(원문 순서). parse가 이 블록과 common_block_ids만 남긴다. 노드는 쓰지 않는다
    common_block_ids: list[str]    # 그래프 입력(CR-012). 모든 후보가 함께 보는 공통 블록 id. map_class가 표기 신호에서 뺀다. 노드는 쓰지 않는다
    supplier: str | None           # 입력. data/seed/suppliers.yaml의 코드. 사내 문서면 None
    supplier_part_no: str | None   # 입력. 없으면 문서에서 읽은 값을 쓴다
    doc_supplier_part_no: DocField | None       # 03 extract가 문서에서 읽은 값
    doc_supplier: DocField | None               # 03 extract가 문서에서 읽은 협력사 이름(마스터 코드가 아니다). 사람이 확인하기 전에는 저장하지 않는다
    doc_quote: dict[str, PropValue]             # 03 extract가 문서에서 읽은 견적 원문 값(unit_price·currency·quantity·amount, 읽은 것만). 정규화 전
    ontology_version: str          # 01에서 고정, 재고정 시 갱신
    repinned: bool                 # 08 review가 '이번 재개에서' 버전을 다시 고정했는가. 매 재개마다 다시 계산(기본 False)
    blocks: list[Block]                         # 01
    class_candidates: list[dict]                # 02 [{class_code, label, rank_score}]
    class_code: str | None
    class_confidence: float                     # 02 코드가 계산한 매핑 점수
    class_signals: dict                         # 02 {direct_term: bool, distinguishing_ok: bool, competing: list[str], sibling_evidence: list[str]}. 점수의 competing은 len(competing)
    class_reason: str
    property_specs: list[dict]                  # 03 스냅샷에서 읽은 속성 명세
    extracted: dict[str, PropValue]             # 03 LLM 추출값(정규화 전). 재추출이면 대상 속성만 교체
    extraction_attempts: list[ExtractionAttempt]  # 03 시도별 원래 응답. 추가만 한다(set_class 때만 비움)
    overrides: dict[str, PropValue]             # 08 사람 수정값(정규화 전). 라운드 사이에 키 단위로 병합. LLM은 쓰지 않는다
    retry_count: int
    retry_targets: list[str]                    # 05가 정한 재추출 대상 속성
    normalized: dict[str, PropValue]            # 04 overrides > extracted 병합 후 정규화
    quote_overrides: dict[str, PropValue]       # 08 견적 값의 사람 수정값(정규화 전). 원칙 5의 예외: edits가 속성 키만 받아 따로 둔다. LLM은 쓰지 않는다
    quote: dict[str, PropValue]                 # 04 quote_overrides > doc_quote 병합 후 정규화(단가는 십진 문자열, 통화는 개념 코드 또는 None)
    issues_by_stage: Annotated[dict[str, list[Issue]], merge_issues]
    duplicates: list[DupCandidate]              # 06
    review_round: int                           # 마친 검토 라운드 수. 08이 '현재 라운드'(= +1)로 갱신
    decision: ReviewDecision                    # 08
    part_no: str | None                         # 09 reserve_part_no
    register_outcome: Literal["committed", "dry_run", "rolled_back", "stale"] | None   # 10. 라우팅은 이 값만 본다
    status: Literal["processing", "in_review", "needs_review",
                    "registered", "rejected", "failed"]
