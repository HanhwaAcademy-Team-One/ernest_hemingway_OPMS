"""고정 LLM 출력을 차례로 돌려주는 가짜 채팅 모델(PRD 13.1절). gold test와 Step 10의 데모 백엔드가 쓴다.

data/gold/<spec>.llm.json의 class_mapping(ClassMappingOutput 1개)과 extract(ExtractionOutput 목록), 그리고 있으면
ontology_proposal(OntologyProposalOutput 목록, CR-003 E28)을
with_structured_output(schema)의 스키마로 골라 앞에서부터 하나씩 준다. 준비된 응답보다 많이 부르면 실패한다
(재추출 횟수까지 검증된다). 남은 응답은 실패가 아니다(spec_06의 set_class 이후 추출 응답처럼 다음 라운드용일 수 있다).
여러 부품 사양서(CR-012 4.9절)의 .llm.json은 {"candidates": [{class_mapping, extract}, …]}(후보 번호 순)이고,
from_file(path, candidate_no)이 그 후보의 항목을 쓴다. 확정 계획의 후보 수가 항목 수와 다르면(후보 빼기·나누지 않기로 번호가
바뀐 문서) 다른 후보의 응답을 조용히 주지 않고 GoldLLMExhausted로 실패한다.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda
from pydantic import BaseModel

from registry.llm.schemas import ClassMappingOutput, ExtractionOutput, OntologyProposalOutput

def is_multi_candidate(data: Mapping[str, Any]) -> bool:
    """gold .json·.llm.json이 한 문서에 부품이 여럿인 다중 후보 형식인가(최상위에 candidates, CR-012 4.9절).
    gold를 읽는 모든 곳(응답 고르기, 평가 데이터셋, gold 테스트·검사, 시험 스크립트)이 이 판정 하나를 쓴다."""
    return "candidates" in data


def is_multi_candidate_file(path: str | Path) -> bool:
    return is_multi_candidate(json.loads(Path(path).read_text(encoding="utf-8")))


def single_form_stems(stems: Sequence[str], gold_dir: Path, notify: Callable[[str], None]) -> list[str]:
    """단일 형식 gold의 이름만 남긴다(순서 그대로). 다중 후보 gold는 문서 하나 기준인 시험 도구가 처리하지 못하므로 건너뛰고
    notify로 알린다(CLI 도구는 print를 넘긴다)."""
    multi = [s for s in stems if is_multi_candidate_file(gold_dir / f"{s}.json")]
    if multi:
        notify(f"다중 후보 사양서는 건너뜀: {', '.join(multi)}")
    return [s for s in stems if s not in multi]


# 구조화 출력 스키마 -> .llm.json의 키
RESPONSE_KEYS: dict[type[BaseModel], str] = {ClassMappingOutput: "class_mapping", ExtractionOutput: "extract",
                                             OntologyProposalOutput: "ontology_proposal"}
PIPELINE_KEYS = ("class_mapping", "extract")  # 그래프 노드의 응답 키. calls에 늘 있다(나머지 키는 준비했을 때만)


class GoldLLMExhausted(RuntimeError):
    """준비된 응답보다 많이 불렀다."""


class GoldLLM:
    def __init__(self, responses: Mapping[str, list[dict[str, Any]]], name: str = "gold") -> None:
        self.name = name
        self._responses = {key: list(items) for key, items in responses.items()}
        self.calls: dict[str, int] = {key: 0 for key in (*PIPELINE_KEYS, *self._responses)}
        self.kwargs: list[dict[str, Any]] = []  # with_structured_output에 넘어온 설정(method 등). 테스트가 확인한다

    @classmethod
    def from_file(cls, path: str | Path, candidate_no: int | None = None, planned_count: int | None = None) -> GoldLLM:
        """class_mapping은 객체 1개(없으면 null), extract와 ontology_proposal은 목록이다(ontology_proposal은 없어도 된다.
        없으면 제안 요청이 GoldLLMExhausted로 실패하고, 제안 서비스가 no_prepared_response로 기록한다).
        최상위에 candidates가 있으면(여러 부품 사양서) candidate_no번째 항목(1부터)이 위 형식이다. 번호가 없거나 항목에 없으면
        GoldLLMExhausted다(없는 후보의 응답을 지어내지 않는다). planned_count(확정 계획의 후보 수)를 주면 항목 수와 같아야 한다:
        후보를 빼거나 나누지 않으면 번호가 바뀌어 항목과 후보가 어긋난다. candidates가 없는 파일은 번호를 무시한다."""
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        if is_multi_candidate(data):
            items = data["candidates"]
            if planned_count is not None and planned_count != len(items):
                raise GoldLLMExhausted(f"{path.name}: 확정된 후보 {planned_count}개와 준비된 응답의 후보 {len(items)}개가 다르다"
                                       "(후보 빼기·나누지 않기를 고른 문서는 번호가 바뀌어 데모 응답으로 처리할 수 없다)")
            if candidate_no is None or not 1 <= candidate_no <= len(items):
                raise GoldLLMExhausted(f"{path.name}: 후보 {candidate_no}의 응답이 없다(후보 {len(items)}개)")
            data = items[candidate_no - 1]
        mapping = data.get("class_mapping")
        responses = {"class_mapping": [mapping] if mapping is not None else [],
                     "extract": list(data.get("extract") or [])}
        if "ontology_proposal" in data:
            responses["ontology_proposal"] = list(data["ontology_proposal"] or [])
        return cls(responses, name=path.name if candidate_no is None else f"{path.name}#{candidate_no}")

    def remaining(self, key: str) -> int:
        return len(self._responses.get(key, [])) - self.calls.get(key, 0)

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        if schema not in RESPONSE_KEYS:
            raise TypeError(f"GoldLLM은 {schema.__name__} 응답을 준비하지 않는다(가능: {[s.__name__ for s in RESPONSE_KEYS]})")
        key = RESPONSE_KEYS[schema]
        include_raw = bool(kwargs.get("include_raw"))
        self.kwargs.append(dict(kwargs))

        def respond(_input: Any) -> Any:
            parsed = schema.model_validate(self._next(key))
            return {"raw": None, "parsed": parsed, "parsing_error": None} if include_raw else parsed

        return RunnableLambda(respond, name=f"{self.name}:{key}")

    def _next(self, key: str) -> dict[str, Any]:
        items = self._responses.get(key, [])
        index = self.calls.get(key, 0)
        if index >= len(items):
            raise GoldLLMExhausted(f"{self.name}: {key} 응답이 {len(items)}개뿐인데 {index + 1}번째 호출이 왔다")
        self.calls[key] = index + 1
        return items[index]


class GoldNotFound(LookupError):
    """데모 백엔드: 업로드 파일과 SHA-256이 같은 data/specs 사양서(.llm.json이 있는 것)가 없다. 그 문서는 failed가 된다."""


class GoldLibrary:
    """데모 백엔드(REGISTRY_BACKEND=gold)의 채팅 모델(PRD 9.2절).

    호출이 속한 검토 건(config의 thread_id = review_id)의 (업로드 파일 SHA-256, 후보 번호)를 source_of_review로 받아, 같은 해시의
    data/specs 사양서의 .llm.json 응답을 준다. 여러 부품 사양서는 후보 번호의 항목을 쓴다(같은 문서의 검토 건이 후보마다 다른
    응답을 받는다). 검토 건마다 GoldLLM 하나를 두므로 재추출·set_class 뒤 추출도 순서대로 나온다.
    extra는 (사양서 폴더, 응답 폴더) 짝을 더 준다. 데모 전용 짝 data/demo/proposals(너트 사양서와 온톨로지 제안 응답, CR-010 X8)가
    쓴다(gold 평가 입력인 data/specs·data/gold는 건드리지 않는다). 서로 다른 사양서가 같은 해시면 시작할 때 ValueError다.
    planned_count_of_review는 그 검토 건 문서의 확정 계획 후보 수(없으면 None)다. 주면 여러 부품 사양서의 응답 항목 수와 맞는지 본다.
    """

    def __init__(self, specs_dir: Path, gold_dir: Path,
                 source_of_review: Callable[[str], tuple[str | None, int | None]], *,
                 planned_count_of_review: Callable[[str], int | None] | None = None,
                 extra: Sequence[tuple[Path, Path]] = ()) -> None:
        self._gold_by_sha: dict[str, Path] = {}
        for spec_dir, answer_dir in ((specs_dir, gold_dir), *extra):
            for spec in sorted(spec_dir.iterdir()):
                answer = answer_dir / f"{spec.stem}.llm.json"
                if not spec.is_file() or not answer.is_file():
                    continue
                sha = _sha256(spec)
                if sha in self._gold_by_sha:
                    raise ValueError(f"데모 백엔드: {spec}와 같은 해시의 사양서가 이미 있다({self._gold_by_sha[sha]}의 짝)")
                self._gold_by_sha[sha] = answer
        self._source_of_review = source_of_review
        self._planned_count_of_review = planned_count_of_review
        self._per_review: dict[str, GoldLLM] = {}
        self._lock = threading.Lock()

    def for_review(self, review_id: str) -> GoldLLM:
        with self._lock:
            if review_id not in self._per_review:
                sha, candidate_no = self._source_of_review(review_id)
                path = self._gold_by_sha.get(sha or "")
                if path is None:
                    raise GoldNotFound(f"데모 백엔드: 이 문서(sha256 {sha})와 같은 data/specs(또는 data/demo/proposals) "
                                       "사양서가 없다. 그 폴더의 파일을 그대로 올려야 한다")
                planned = self._planned_count_of_review(review_id) if self._planned_count_of_review else None
                self._per_review[review_id] = GoldLLM.from_file(path, candidate_no, planned)
            return self._per_review[review_id]

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        def respond(messages: Any, config: RunnableConfig) -> Any:
            review_id = (config.get("configurable") or {}).get("thread_id")
            if not review_id:
                raise GoldNotFound("데모 백엔드: 호출에 thread_id(review_id)가 없다")
            return self.for_review(str(review_id)).with_structured_output(schema, **kwargs).invoke(messages)

        return RunnableLambda(respond, name="gold-library")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
