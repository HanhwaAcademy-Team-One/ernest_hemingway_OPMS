"""노드 간 데이터 계약 (설계안 16절).

- ParsedDocument: 01 파싱 출력 (파서 고유 객체 대신 공통 JSON)
- ClassMappingResult: 02 LLM 출력
- PropertyExtractionResult: 03 LLM 출력
- RetryContext: 03 재시도 입력
- ModelExecutionInfo: 모델 호출 기록

[처음 보는 사람을 위한 설명]
이 파일은 "노드 사이에 주고받는 데이터가 어떤 모양인지"만 정의한다. 실행 로직은 없다.

- Pydantic(BaseModel): 클래스에 필드와 타입을 적어 두면, 객체를 만들 때 타입을 자동으로 검사하고
  `model_dump()` / `model_dump_json()`으로 dict·JSON 변환, `model_validate()`로 역변환을 해 준다.
  잘못된 값(예: page에 문자열)이 들어오면 바로 오류가 나므로 노드 간 계약을 코드로 강제할 수 있다.
- Field(description=...): 필드 설명. 사람이 읽는 문서 역할도 하지만, LLM 호출 시 이 클래스를
  JSON Schema로 바꿔 모델에 넘기므로(Structured Outputs) 모델도 이 설명을 읽고 값을 채운다.
- Literal["a", "b"]: 정해진 문자열 중 하나만 허용하는 타입.
- `str | None`: 값이 없을 수 있음(null). 03 추출에서 "원문에 없으면 null"을 표현하는 데 쓴다.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# 블록 종류. 파서마다 이름이 다른 라벨을 이 6가지로 통일한다.
BlockType = Literal["text", "heading", "list_item", "table", "caption", "other"]
# 경고 심각도. error가 하나라도 있으면 파싱 결과를 "failed"로 보고 다른 전략을 시도한다.
Severity = Literal["info", "warning", "error"]


# ---------------------------------------------------------------------------
# 01 문서 파싱
# ---------------------------------------------------------------------------


# 문서를 잘게 나눈 한 조각(문단·제목·표 하나 등).
#
# LLM은 근거를 댈 때 이 block_id를 가리키고, 코드는 그 블록에 근거 문구가 실제로 있는지 확인한다.
# bbox는 화면에서 원본 위에 위치를 표시할 때 쓴다. pt(포인트)는 PDF 좌표 단위로 1pt = 1/72인치.
class Block(BaseModel):
    block_id: str
    page: int = Field(description="1부터 시작. Excel은 시트 순번")
    type: BlockType
    text: str
    rows: list[list[str]] | None = Field(default=None, description="표일 때만 존재")
    bbox: list[float] | None = Field(
        default=None, description="[left, top, right, bottom], 좌상단 원점, PDF pt 단위"
    )
    label: str | None = Field(default=None, description="파서가 붙인 원래 라벨")
    sheet: str | None = None


# 파싱 품질 검사에서 발견한 문제. code에 따라 다음 파싱 전략이 정해진다(parsing.FALLBACK_RULES).
class ParseWarning(BaseModel):
    code: str
    message: str
    severity: Severity = "warning"
    page: int | None = None
    block_id: str | None = None


# 페이지 크기와 품질 지표.
#
# 텍스트 레이어: PDF 안에 글자 정보가 들어 있는 층. 워드 등에서 만든 PDF에는 있고,
# 종이를 스캔한 PDF에는 없어서(그림뿐) OCR로 글자를 읽어야 한다.
class PageInfo(BaseModel):
    page: int
    width: float | None = None
    height: float | None = None
    text_layer_chars: int | None = Field(default=None, description="PDF 텍스트 레이어 글자 수")
    coverage: float | None = Field(
        default=None, description="텍스트 레이어 토큰 중 파싱 결과에 포함된 비율"
    )


# 01 파싱의 최종 출력. 어떤 파서를 썼든 이 모양으로 바꿔서 02·03에 넘긴다.
#
# status: success(경고 없음) / degraded(경고 있음, 사용은 가능) / failed(오류 있음).
class ParsedDocument(BaseModel):
    doc_id: str
    source_file: str
    file_type: Literal["pdf", "xlsx"]
    parser: str = Field(description="사용한 파싱 전략 이름")
    status: Literal["success", "degraded", "failed"]
    pages: list[PageInfo] = []
    blocks: list[Block] = []
    warnings: list[ParseWarning] = []
    elapsed_ms: int | None = None
    from_cache: bool = False

    def block_map(self) -> dict[str, Block]:
        return {b.block_id: b for b in self.blocks}

    def llm_view(self) -> dict:
        """LLM 입력용으로 bbox·라벨 등 불필요한 정보를 뺀 형태."""
        return {
            "doc_id": self.doc_id,
            "source_file": self.source_file,
            "blocks": [
                {"block_id": b.block_id, "page": b.page, "type": b.type, "text": b.text}
                for b in self.blocks
            ],
        }


# ---------------------------------------------------------------------------
# 02 · 03 LLM 출력 (Structured Outputs 스키마로도 사용)
# ---------------------------------------------------------------------------


# LLM이 제시한 근거 위치. 코드가 이 블록에 text가 실제로 있는지 다시 확인한다(validators.py).
class Evidence(BaseModel):
    block_id: str
    page: int
    text: str = Field(description="원문 그대로의 근거 문구")


# 02 클래스 매핑 결과. class_id가 null이면 "후보 중 맞는 클래스가 없음"이라는 뜻이다.
class ClassMappingResult(BaseModel):
    class_id: str | None
    reason: str
    evidence: Evidence | None
    needs_review: bool


# 속성 하나의 추출 결과. 값은 원문 표현 그대로(raw)이며 단위 변환은 04 정규화의 몫이다.
class ExtractedAttribute(BaseModel):
    property_id: str
    raw_value: str | None
    raw_unit: str | None = Field(
        description="값과 떨어진 열·표 머리글에 단위가 있을 때만 원문 그대로. 값에 단위가 붙어 있으면 null"
    )
    evidence: Evidence | None


class PropertyExtractionResult(BaseModel):
    class_id: str
    attributes: list[ExtractedAttribute]
    needs_review: bool
    warnings: list[str]


# ---------------------------------------------------------------------------
# 코드 검증 · 재시도 · 실행 기록
# ---------------------------------------------------------------------------


# 코드 검증에서 찾은 문제. retryable=True이면 03을 다시 호출해 볼 가치가 있다는 뜻이다.
class ValidationIssue(BaseModel):
    code: str
    message: str
    property_id: str | None = None
    retryable: bool = False


# 03 재시도 때 LLM에 함께 넘기는 정보. 실패한 속성만 다시 찾게 해서 토큰을 아낀다.
class RetryContext(BaseModel):
    failed_property_ids: list[str]
    errors: list[dict]
    instruction: str = (
        "해당 속성값이 원문에 실제로 있는지 다시 확인한다. 값이 없으면 null을 유지한다."
    )


# LLM 호출 1회의 기록. 토큰 수·지연 시간·비용을 모아 방법별 비교에 쓴다.
#
# reasoning_tokens: 추론 모델이 답을 내기 전에 내부적으로 "생각"하는 데 쓴 토큰. 출력 토큰으로 과금된다.
class ModelExecutionInfo(BaseModel):
    node: str
    model: str
    reasoning_effort: str | None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    latency_ms: int
    cost_usd: float | None = None
    error: str | None = None
