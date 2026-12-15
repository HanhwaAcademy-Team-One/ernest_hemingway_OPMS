"""gold 파일 검사(PRD Step 3). Neo4j·LLM 없이 돈다: uv run python scripts/check_gold.py

- 사양서(data/specs)·gold(data/gold/<spec>.json)·고정 LLM 출력(<spec>.llm.json)이 1:1인가
- gold의 class_code·prop_key·개념 코드·이슈 코드가 ontology/ 원본(compile_ontology)과 이슈 등록부에 있는가
- checkpoints가 묶음(parse·llm·normalize·dedupe) → 체크포인트 형식이고, 한 번만 나와야 하는 체크포인트가 한 번만 있는가
- 정답 필드와 checkpoints가 서로 맞는가(props = normalize 값, expected_issue_codes = issues_by_stage, duplicate_of = dedupe 1순위)
- .llm.json이 schemas.py로 검증되고(모르는 키 없이), 모든 인용·raw_text가 원문과 parse.must_contain의 같은 블록에 있는가

한 문서에 부품이 여럿인 사양서(CR-012 4.9절)의 gold는 다중 후보 형식이다: 최상위는 source·inputs·plan·candidates뿐이고,
정답 필드와 checkpoints는 candidates의 항목(후보 번호 순)에 있다. plan이 후보 수·번호·블록 id(겹침 없음)를 맞추고,
후보마다 위의 검사를 그대로 돈다. .llm.json도 {"candidates": [{class_mapping, extract}, …]}이고 항목 수가 .json의 candidates와 같다.
두 형식은 섞을 수 없다.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, get_args

import openpyxl
import yaml
from pydantic import BaseModel, ValidationError

from registry.config import PROJECT_ROOT
from registry.graph import NODES
from registry.issues import ISSUE_CODES
from registry.llm.gold_llm import is_multi_candidate
from registry.llm.schemas import ClassMappingOutput, ExtractionOutput
from registry.nodes.extract import SUPPLIER_KEY
from registry.ontology.compile import compile_ontology
from registry.ontology.compiled import CompiledOntology
from registry.quote_rules import QUOTE_KEYS
from registry.split.model import OptionMethod

GOLD_KEYS = ["source", "inputs", "class_code", "props", "expected_issue_codes", "duplicate_of", "duplicate_verdict",
             "traps", "checkpoints"]
GOLD_MULTI_KEYS = ["source", "inputs", "plan", "candidates"]  # 다중 후보 형식의 최상위 키
CANDIDATE_KEYS = ["candidate_no", *GOLD_KEYS[2:]]  # candidates 항목의 키: 단일 형식의 정답 필드와 checkpoints
PLAN_KEYS = ["method", "candidate_count", "recommended", "reasons", "needs_confirmation", "candidates"]
PLAN_CANDIDATE_KEYS = ["candidate_no", "block_ids", "common_block_ids", "label"]
PLAN_METHODS = set(get_args(OptionMethod))  # 분할로 나뉘는 방법(single 제외). split.model이 원본이다
LLM_SINGLE_KEYS = {"class_mapping", "extract"}
BUNDLES = ["parse", "llm", "normalize", "dedupe"]
# 단계별 이슈를 검사하는 묶음(그 단계를 맡은 Step). 정답지에 그 묶음이 없으면(저신뢰 경로) 마지막 묶음에 둔다
ISSUE_STAGE_BUNDLE = {"map_class": "llm", "extract": "llm", "normalize": "normalize", "validate": "normalize",
                      "dedupe": "dedupe"}
CHECKPOINTS = {"parse", "map_class", "extract", "normalize", "quote", "issues_by_stage", "dedupe", "path", "allowed_actions",
               "final_answers", "failure"}
# 속성이 아닌 견적(협력사·단가)의 이슈 prop_key와 quote 체크포인트의 키. 속성 명세에는 없다
QUOTE_ISSUE_PROPS = {*QUOTE_KEYS, SUPPLIER_KEY}
ONCE = ("parse", "map_class", "path", "allowed_actions", "final_answers")  # 정답지에 한 번만 나온다
# 실패로 끝나는 사양서(KAN-119): 그래프가 검토에 닿지 않아 map_class 결과(State에 합쳐지지 않음)와 허용 조치(payload 없음)가 없다
FAILURE_ONCE = ("parse", "failure", "path", "final_answers")
FAILURE_ABSENT = ("map_class", "allowed_actions")
FAILURE_KEYS = ["stage", "error", "reason_has"]
FINAL_ANSWERS = ["class_code", "props", "expected_issue_codes", "duplicate_of", "duplicate_verdict"]
ACTIONS = {"approve", "edit", "set_class", "reject"}
VERDICTS = {"confirmed", "suspected"}


def squash(text: str) -> str:
    """A.4의 근거 확인과 같은 비교: NFKC, 공백 무시."""
    return "".join(unicodedata.normalize("NFKC", text).split())


def source_text(path: Path) -> str:
    if path.suffix == ".xlsx":
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            return "\n".join(str(v) for ws in book.worksheets for row in ws.iter_rows(values_only=True)
                             for v in row if v is not None)
        finally:
            book.close()
    return path.read_text(encoding="utf-8")


def in_source(text_has: str, source: str) -> bool:
    """블록 텍스트 조각이 원문에서 왔는가. 파서가 짜 맞춘 텍스트(표 행 "머리글=값 | …", 엑셀 두 열 "키: 값")는
    머리글·키와 값을 따로 본다."""
    if squash(text_has) in squash(source):
        return True
    pieces = re.split(r" \| |=|: ", text_has)
    return len(pieces) > 1 and all(squash(p) in squash(source) for p in pieces)


def validated(model: type[BaseModel], data: Any, where: str, errors: list[str]) -> Any:
    try:
        obj = model.model_validate(data)
    except ValidationError as exc:
        errors.append(f"{where}: {model.__name__} 검증 실패 {exc.errors()[0]['loc']} {exc.errors()[0]['msg']}")
        return None
    # exclude_unset: 기본값이 있는 새 필드(협력사·단가)는 옛 gold에 키가 없어도 된다. 모르는 키나 바뀐 형식은 되돌린 값이 달라져 잡힌다
    if obj.model_dump(mode="json", exclude_unset=True) != data:
        errors.append(f"{where}: {model.__name__}에 없는 키가 있거나 형식이 바뀌었다")
    return obj


class GoldChecker:
    def __init__(self, root: Path, snapshot: CompiledOntology) -> None:
        self.root = root
        self.snapshot = snapshot
        seed = yaml.safe_load((root / "data" / "seed" / "parts.yaml").read_text(encoding="utf-8"))["parts"]
        self.seed_parts = {p["part_no"] for p in seed}
        suppliers = yaml.safe_load((root / "data" / "seed" / "suppliers.yaml").read_text(encoding="utf-8"))["suppliers"]
        self.suppliers = set(suppliers)
        self.errors: list[str] = []

    def err(self, where: str, message: str) -> None:
        self.errors.append(f"{where}: {message}")

    # ------------------------------------------------------------------ 파일 짝
    def check_pairs(self) -> list[str]:
        specs = {p.stem: p.name for p in (self.root / "data" / "specs").iterdir()
                 if p.is_file() and not p.name.startswith(".")}
        gold_dir = self.root / "data" / "gold"
        golds = {p.name.removesuffix(".json") for p in gold_dir.glob("*.json") if not p.name.endswith(".llm.json")}
        llms = {p.name.removesuffix(".llm.json") for p in gold_dir.glob("*.llm.json")}
        for stem in sorted(set(specs) | golds | llms):
            missing = [kind for kind, have in (("사양서", stem in specs), ("gold", stem in golds), ("llm", stem in llms))
                       if not have]
            if missing:
                self.err(stem, f"짝이 없다: {', '.join(missing)} 없음")
        return sorted(set(specs) & golds & llms)

    # ------------------------------------------------------------------ gold 한 건
    def check(self, stem: str) -> None:
        gold_dir = self.root / "data" / "gold"
        gold = json.loads((gold_dir / f"{stem}.json").read_text(encoding="utf-8"))
        llm = json.loads((gold_dir / f"{stem}.llm.json").read_text(encoding="utf-8"))
        form = gold_form(gold)
        if form == "mixed":
            self.err(stem, f"단일 형식과 다중 후보 형식의 키가 섞여 있다: {list(gold)}")
            return
        if form not in ("single", "multi"):
            self.err(stem, f"키가 형식과 다르다: {list(gold)}")
            return
        if llm_form(llm) != form:
            self.err(stem, f".llm.json 키 {sorted(llm)}이(가) {form} 형식 gold와 맞지 않는다")
            return
        spec_path = self.root / "data" / "specs" / gold["source"]
        if spec_path.stem != stem:
            self.err(stem, f"source {gold['source']}가 파일 이름과 다르다")
            return
        supplier = gold["inputs"]["supplier"]
        if supplier is not None and supplier not in self.suppliers:
            self.err(stem, f"inputs.supplier {supplier}이(가) suppliers.yaml에 없다")
        if form == "single":
            self.check_entry(stem, gold, llm, source_text(spec_path))
        else:
            self.check_multi(stem, gold, llm, source_text(spec_path))

    def check_multi(self, stem: str, gold: dict[str, Any], llm: dict[str, Any], source: str) -> None:
        """다중 후보 형식: plan을 맞추고, 후보마다 단일 형식과 같은 검사를 돈다(오류 위치는 '<사양서>#<후보 번호>')."""
        entries = gold["candidates"]
        blocks_of = self.check_plan(stem, gold["plan"], entries)
        if len(llm["candidates"]) != len(entries):
            self.err(stem, f".llm.json candidates {len(llm['candidates'])}개가 gold candidates {len(entries)}개와 다르다")
            return
        for entry, answers in zip(entries, llm["candidates"], strict=True):
            where = f"{stem}#{entry.get('candidate_no')}"
            if list(entry) != CANDIDATE_KEYS:
                self.err(where, f"후보 항목의 키가 형식과 다르다: {list(entry)}")
                continue
            one = {"source": gold["source"], "inputs": gold["inputs"],
                   **{k: v for k, v in entry.items() if k != "candidate_no"}}
            self.check_entry(where, one, answers, source)
            known = blocks_of.get(entry["candidate_no"])
            if known is not None and (outside := sorted(self.must_contain_ids(one) - known)):
                self.err(where, f"parse.must_contain의 블록 {outside}이(가) plan의 자기·공통 블록에 없다")

    def check_plan(self, stem: str, plan: dict[str, Any], entries: list[dict[str, Any]]) -> dict[int, set[str]]:
        """plan의 형식·후보 수·번호(1..N)·블록 id를 본다. 후보 번호 → 그 후보가 보는 블록 id(자기 + 공통)."""
        if list(plan) != PLAN_KEYS:
            self.err(stem, f"plan 키가 형식과 다르다: {list(plan)}")
            return {}
        if plan["method"] not in PLAN_METHODS:
            self.err(stem, f"plan.method {plan['method']!r}은(는) {sorted(PLAN_METHODS)} 중 하나여야 한다")
        if not isinstance(plan["needs_confirmation"], bool) or not isinstance(plan["reasons"], list):
            self.err(stem, "plan.needs_confirmation은 불리언, plan.reasons는 목록이어야 한다")
        rows = plan["candidates"]
        count = len(rows)
        if plan["candidate_count"] != count:
            self.err(stem, f"plan.candidate_count {plan['candidate_count']}이(가) plan.candidates {count}개와 다르다")
        if [r.get("candidate_no") for r in rows] != list(range(1, count + 1)):
            self.err(stem, "plan.candidates의 번호가 1..N 순서가 아니다")
        if [e.get("candidate_no") for e in entries] != list(range(1, count + 1)):
            self.err(stem, f"candidates의 번호·개수({len(entries)}개)가 plan.candidates({count}개)와 다르다")
        if bad := [r.get("candidate_no") for r in rows if list(r) != PLAN_CANDIDATE_KEYS]:
            self.err(stem, f"plan.candidates {bad}의 키가 {PLAN_CANDIDATE_KEYS}가 아니다")
            return {}
        own = [b for r in rows for b in r["block_ids"]]
        if dup := sorted({b for b in own if own.count(b) > 1}):
            self.err(stem, f"plan의 자기 블록 {dup}이(가) 여러 후보에 겹친다")
        for row in rows:
            if shared := sorted(set(row["block_ids"]) & set(row["common_block_ids"])):
                self.err(stem, f"plan 후보 {row['candidate_no']}의 자기 블록과 공통 블록이 겹친다: {shared}")
            if other := sorted((set(own) & set(row["common_block_ids"])) - set(row["block_ids"])):
                self.err(stem, f"plan 후보 {row['candidate_no']}의 공통 블록 {other}이(가) 다른 후보의 자기 블록이다")
        return {r["candidate_no"]: set(r["block_ids"]) | set(r["common_block_ids"]) for r in rows}

    @staticmethod
    def must_contain_ids(gold: dict[str, Any]) -> set[str]:
        return {b["block_id"] for bundle in gold["checkpoints"].values()
                for b in bundle.get("parse", {}).get("must_contain", [])}

    def check_entry(self, where: str, gold: dict[str, Any], llm: dict[str, Any], source: str) -> None:
        """정답 필드와 checkpoints를 가진 gold 한 건(단일 형식의 사양서 하나, 또는 다중 형식의 후보 하나)."""
        if not self.check_bundles(where, gold["checkpoints"]):
            return
        gold = {**gold, "checkpoints": merged(gold["checkpoints"])}
        class_code = gold["class_code"]
        if class_code is not None and not self.snapshot.is_leaf(class_code):
            self.err(where, f"class_code {class_code}이(가) 리프 클래스가 아니다")
            return
        specs = {s["prop_key"]: s for s in self.snapshot.property_specs(class_code)} if class_code else {}
        self.check_answers(where, gold, specs)
        self.check_checkpoints(where, gold, specs)
        self.check_llm(where, gold, llm, specs, source)

    def check_bundles(self, stem: str, bundles: dict[str, dict[str, Any]]) -> bool:
        if list(bundles) != [b for b in BUNDLES if b in bundles]:
            self.err(stem, f"묶음 {list(bundles)}이(가) {BUNDLES} 안에서 이 순서여야 한다")
            return False
        names = [name for bundle in bundles.values() for name in bundle]
        ok = True
        if unknown := set(names) - CHECKPOINTS:
            self.err(stem, f"모르는 체크포인트 {sorted(unknown)}")
            ok = False
        failing = "failure" in names
        for name in FAILURE_ONCE if failing else ONCE:
            if names.count(name) != 1:
                self.err(stem, f"체크포인트 {name}이(가) {names.count(name)}번 있다(한 번이어야 한다)")
                ok = False
        for name in FAILURE_ABSENT if failing else ():
            if name in names:
                self.err(stem, f"실패로 끝나는 사양서(failure)에는 체크포인트 {name}이(가) 없어야 한다")
                ok = False
        stages = [s for b in bundles.values() for s in b.get("issues_by_stage", {})]
        for stage in sorted({s for s in stages if stages.count(s) > 1}):
            self.err(stem, f"issues_by_stage.{stage}이(가) 여러 묶음에 있다")
            ok = False
        for bundle, names in bundles.items():
            for stage in names.get("issues_by_stage", {}):
                owner = ISSUE_STAGE_BUNDLE.get(stage)
                if owner in bundles and owner != bundle:
                    self.err(stem, f"issues_by_stage.{stage}은(는) {owner} 묶음에 있어야 한다({bundle} 묶음에 있음)")
                    ok = False
        if ok and next(b[n] for b in bundles.values() for n in b if n == "final_answers") != FINAL_ANSWERS:
            self.err(stem, f"final_answers는 {FINAL_ANSWERS}이다")
            ok = False
        return ok

    def check_value(self, where: str, spec: dict[str, Any], value: Any) -> None:
        if value is None:
            return
        if spec["datatype"] == "concept":
            if value not in {a["code"] for a in spec["allowed"]}:
                self.err(where, f"{value!r}은(는) {spec['scheme']}의 선택 가능한 개념이 아니다")
        elif spec["datatype"] == "decimal":
            if not isinstance(value, int | float) or isinstance(value, bool):
                self.err(where, f"{value!r}은(는) 숫자가 아니다")
        elif not isinstance(value, str) or (spec["pattern"] and not re.match(spec["pattern"], value)):
            self.err(where, f"{value!r}이(가) 문자열 형식({spec['pattern']})에 맞지 않는다")

    def check_answers(self, stem: str, gold: dict[str, Any], specs: dict[str, dict[str, Any]]) -> None:
        cp = gold["checkpoints"]
        props = gold["props"]
        if props and set(props) != set(specs):
            self.err(stem, f"props 키 {sorted(props)} != 속성 명세 {sorted(specs)}")
        for key, value in props.items():
            if key in specs:
                self.check_value(f"{stem}.props.{key}", specs[key], value)
        if props != {k: v.get("value") for k, v in cp.get("normalize", {}).items()}:
            self.err(stem, "props가 checkpoints.normalize의 value와 다르다")
        if class_code_of(cp) != gold["class_code"]:
            self.err(stem, "class_code가 checkpoints.map_class와 다르다")
        expected = sorted(gold["expected_issue_codes"])
        staged = sorted({c for codes in cp.get("issues_by_stage", {}).values() for c in codes})
        if "issues_by_stage" in cp and expected != staged:
            self.err(stem, f"expected_issue_codes {expected} != issues_by_stage의 합 {staged}")
        for code_prop in expected:
            code, _, prop = code_prop.partition(":")
            if code not in ISSUE_CODES:
                self.err(stem, f"이슈 코드 {code}이(가) 등록부에 없다")
            if prop != "-" and prop not in specs and prop not in QUOTE_ISSUE_PROPS:
                self.err(stem, f"이슈 {code_prop}의 속성이 명세에 없다")
        first = cp["dedupe"][0] if cp.get("dedupe") else None
        if (gold["duplicate_of"], gold["duplicate_verdict"]) != ((first["part_no"], first["verdict"]) if first else (None, None)):
            self.err(stem, "duplicate_of·duplicate_verdict가 checkpoints.dedupe 1순위와 다르다")

    def check_checkpoints(self, stem: str, gold: dict[str, Any], specs: dict[str, dict[str, Any]]) -> None:
        cp = gold["checkpoints"]
        if unknown_quote := sorted(set(cp.get("quote", {})) - set(QUOTE_KEYS)):
            self.err(stem, f"quote의 키 {unknown_quote}이(가) {list(QUOTE_KEYS)}에 없다")
        for key, want in cp.get("normalize", {}).items():
            if key not in specs:
                self.err(stem, f"normalize.{key}이(가) 속성 명세에 없다")
                continue
            for code in want.get("candidates") or []:
                if code not in {a["code"] for a in specs[key]["allowed"]}:
                    self.err(stem, f"normalize.{key}.candidates의 {code}이(가) 선택 가능한 개념이 아니다")
        for stage, codes in cp.get("issues_by_stage", {}).items():
            for code_prop in codes:
                code = code_prop.partition(":")[0]
                if code in ISSUE_CODES and stage not in ISSUE_CODES[code].stages:
                    self.err(stem, f"issues_by_stage.{stage}: {code}은(는) {stage} 단계에서 나오지 않는다")
        for cand in cp.get("dedupe", []):
            if cand["part_no"] not in self.seed_parts:
                self.err(stem, f"dedupe 후보 {cand['part_no']}이(가) 시드에 없다")
            if cand["verdict"] not in VERDICTS:
                self.err(stem, f"dedupe 판정 {cand['verdict']}")
        if unknown := [n for n in cp["path"] if n not in NODES]:
            self.err(stem, f"path에 없는 노드 {unknown}")
        failure = cp.get("failure")
        if failure is not None:
            if list(failure) != FAILURE_KEYS:
                self.err(stem, f"failure의 키는 {FAILURE_KEYS}이다")
            elif failure["stage"] not in NODES or cp["path"][-1:] != [failure["stage"]]:
                self.err(stem, f"path가 failure.stage {failure['stage']!r}로 끝나지 않는다")
            elif not failure["error"] or not failure["reason_has"]:
                self.err(stem, "failure.error·reason_has가 비어 있다")
            if gold["props"] or gold["duplicate_of"] is not None or gold["class_code"] is not None:
                self.err(stem, "실패로 끝나는 사양서는 class_code·props·duplicate_of가 비어 있어야 한다")
            return
        if cp["path"][-1:] != ["review"]:
            self.err(stem, "path가 review로 끝나지 않는다")
        if unknown := set(cp["allowed_actions"]) - ACTIONS:
            self.err(stem, f"allowed_actions에 모르는 조치 {sorted(unknown)}")
        signals = cp["map_class"].get("signals", {})
        for code in signals.get("competing", []):
            if not self.snapshot.is_leaf(code):
                self.err(stem, f"map_class.signals.competing의 {code}이(가) 리프가 아니다")

    # ------------------------------------------------------------------ 고정 LLM 출력
    def check_llm(self, stem: str, gold: dict[str, Any], llm: dict[str, Any], specs: dict[str, dict[str, Any]],
                  source: str) -> None:
        if set(llm) != {"class_mapping", "extract"}:
            self.err(stem, f".llm.json 키 {sorted(llm)}")
            return
        blocks = {b["block_id"]: b["text_has"] for b in gold["checkpoints"]["parse"]["must_contain"]}

        def quoted(where: str, block_id: str | None, text: str | None) -> None:
            if block_id is None or text is None:
                return
            if block_id not in blocks:
                self.err(where, f"블록 {block_id}이(가) parse.must_contain에 없다")
            elif squash(text) not in squash(blocks[block_id]):
                self.err(where, f"{text!r}이(가) 블록 {block_id}의 텍스트 {blocks[block_id]!r}에 없다")
            if squash(text) not in squash(source):
                self.err(where, f"{text!r}이(가) 원문에 없다")

        for block_id, text_has in blocks.items():
            if not in_source(text_has, source):
                self.err(f"{stem}.parse.{block_id}", f"{text_has!r}이(가) 원문에서 온 텍스트가 아니다")

        mapping = validated(ClassMappingOutput, llm["class_mapping"], f"{stem}.llm.class_mapping", self.errors)
        if mapping is not None:
            chosen = mapping.class_code
            if chosen is not None and not self.snapshot.is_leaf(chosen):
                self.err(stem, f"class_mapping.class_code {chosen}이(가) 리프가 아니다")
            if chosen != class_code_of(gold["checkpoints"]):
                self.err(stem, "class_mapping.class_code가 checkpoints.map_class와 다르다")
            fails = "failure" in gold["checkpoints"]
            if fails and (mapping.states_part_values or chosen is not None):
                self.err(stem, "실패로 끝나는 사양서의 class_mapping은 클래스 없음·states_part_values=false여야 한다")
            if not fails and chosen is None and not mapping.states_part_values:
                self.err(stem, "클래스가 없는데 값 없음(states_part_values=false)이면 map_class에서 실패한다. failure 체크포인트가 필요하다")
            distinguishing = (self.snapshot.class_info(chosen) or {}).get("distinguishing", []) if chosen else []
            for q in mapping.evidence:
                quoted(f"{stem}.llm.class_mapping.evidence", q.block_id, q.quote)
            for q in mapping.value_evidence:
                quoted(f"{stem}.llm.class_mapping.value_evidence", q.block_id, q.quote)
            if mapping.states_part_values != bool(mapping.value_evidence):  # 값 있음이면 인용이 있고, 없음이면 인용이 없다
                self.err(stem, "class_mapping.states_part_values와 value_evidence(값 인용 유무)가 맞지 않는다")
            for d in mapping.distinguishing_found:
                if d.prop_key not in distinguishing:
                    self.err(stem, f"distinguishing_found의 {d.prop_key}이(가) {chosen}의 구분 속성이 아니다")
                quoted(f"{stem}.llm.class_mapping.distinguishing_found", d.quote.block_id, d.quote.quote)
            for code in mapping.competing:
                if not self.snapshot.is_leaf(code):
                    self.err(stem, f"class_mapping.competing의 {code}이(가) 리프가 아니다")

        calls = gold["checkpoints"]["extract"].get("llm_calls", 0)
        if len(llm["extract"]) < calls:
            self.err(stem, f"extract 응답 {len(llm['extract'])}개 < llm_calls {calls}")
        for i, raw in enumerate(llm["extract"]):
            where = f"{stem}.llm.extract[{i}]"
            out = validated(ExtractionOutput, raw, where, self.errors)
            if out is None:
                continue
            keys = [p.prop_key for p in out.props]
            if i == 0 and set(keys) != set(specs):
                self.err(where, f"첫 추출이 명세의 모든 속성을 돌려주지 않는다: {sorted(keys)} != {sorted(specs)}")
            if unknown := set(keys) - set(specs):
                self.err(where, f"명세에 없는 속성 {sorted(unknown)}")
            for p in out.props:
                if p.presence == "not_found" and (p.value, p.unit, p.raw_text, p.block_id, p.confidence) != (None, None, None, None, 0):
                    self.err(where, f"{p.prop_key}: not_found인데 값·근거·confidence가 비어 있지 않다")
                quoted(f"{where}.{p.prop_key}", p.block_id, p.raw_text)
                if p.value is not None and p.raw_text is not None and squash(p.value) not in squash(source):
                    self.err(where, f"{p.prop_key}: value {p.value!r}이(가) 원문 그대로가 아니다")
            if out.supplier_part_no is not None:
                quoted(f"{where}.supplier_part_no", out.supplier_part_no.block_id, out.supplier_part_no.raw_text)
            for name in (SUPPLIER_KEY, *QUOTE_KEYS):  # 견적(협력사·단가)도 같은 인용 검사: 근거가 원문과 그 블록에 있고 값이 원문 그대로다
                field = getattr(out, name)
                if field is not None:
                    quoted(f"{where}.{name}", field.block_id, field.raw_text)
                    if squash(field.value) not in squash(source):
                        self.err(where, f"{name}: value {field.value!r}이(가) 원문 그대로가 아니다")


def gold_form(gold: dict[str, Any]) -> str:
    """gold .json의 형식: single(정답 필드가 최상위) · multi(candidates 항목) · mixed(두 형식의 키가 섞임) · unknown."""
    keys = list(gold)
    if keys == GOLD_KEYS:
        return "single"
    if keys == GOLD_MULTI_KEYS:
        return "multi"
    if is_multi_candidate(gold) and set(keys) & set(GOLD_KEYS[2:]):
        return "mixed"
    return "unknown"


def llm_form(llm: dict[str, Any]) -> str:
    """.llm.json의 형식: 최상위 두 키(single) 또는 candidates 하나(multi)."""
    if set(llm) == LLM_SINGLE_KEYS:
        return "single"
    return "multi" if set(llm) == {"candidates"} else "unknown"


def merged(bundles: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """묶음을 없애고 체크포인트 이름으로 합친다(extract처럼 두 묶음에 나뉜 것은 키 단위로 합친다)."""
    def merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        out = dict(a)
        for k, v in b.items():
            out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        return out

    flat: dict[str, Any] = {}
    for bundle in bundles.values():
        flat = merge(flat, bundle)
    return flat


def class_code_of(checkpoints: dict[str, Any]) -> str | None:
    """map_class 체크포인트의 클래스. 실패로 끝나는 사양서(failure)는 클래스가 없다."""
    return checkpoints["map_class"]["class_code"] if "map_class" in checkpoints else None


def check(root: Path = PROJECT_ROOT) -> tuple[list[str], list[str]]:
    """(검사한 사양서, 오류). 오류가 없으면 통과."""
    checker = GoldChecker(root, compile_ontology(root / "ontology"))
    stems = checker.check_pairs()
    for stem in stems:
        checker.check(stem)
    return stems, checker.errors


def main() -> int:
    stems, errors = check()
    for line in errors:
        print(f"- {line}")
    if errors:
        print(f"gold 검사 실패: 오류 {len(errors)}건")
        return 1
    print(f"gold 검사 통과: 사양서·gold·llm {len(stems)}쌍")
    return 0


if __name__ == "__main__":
    sys.exit(main())
