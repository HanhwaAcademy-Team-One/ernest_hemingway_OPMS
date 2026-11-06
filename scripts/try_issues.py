"""실제 모델로 사양서 8건을 그래프에 넣어 첫 검토 시점의 이슈 코드를 gold의 expected_issue_codes와 비교한다(PRD Step 6 완료 기준).

uv run python scripts/try_issues.py [--rounds 1] [--spec spec_03_bom_sts]   (.env의 LLM_MODEL·OPENAI_API_KEY를 쓴다. API 비용이 든다)

아직 구현하지 않은 Step의 단계 이슈(--skip-stages, 기본 dedupe)는 양쪽에서 빼고 비교한다. 어긋나면 gold test 결과와 함께 보고해
원인이 모델(추출)인지 규칙(코드)인지 가른다: gold test가 통과하는데 여기서 어긋나면 모델 쪽이다.
"""

from __future__ import annotations

import argparse
import json
import sys

from langchain_core.tracers.langchain import wait_for_all_tracers
from langgraph.checkpoint.memory import InMemorySaver

from registry.config import PROJECT_ROOT, get_settings
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.issues import ISSUE_CODES
from registry.lifecycle import active_issues
from registry.llm.client import CallBudget, get_chat_model
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.service import start_run
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo

GOLD_DIR = PROJECT_ROOT / "data" / "gold"
SPEC_DIR = PROJECT_ROOT / "data" / "specs"
SEED_DIR = PROJECT_ROOT / "data" / "seed"


def single_form_stems(stems: list[str]) -> list[str]:
    """다중 후보 gold(최상위 candidates, CR-012 4.9절)는 이 도구가 문서 하나 기준이라 건너뛰고 이름을 출력한다."""
    multi = [s for s in stems if "candidates" in json.loads((GOLD_DIR / f"{s}.json").read_text(encoding="utf-8"))]
    if multi:
        print(f"다중 후보 사양서는 건너뜀: {', '.join(multi)}")
    return [s for s in stems if s not in multi]


def in_scope(code_prop: str, skip: set[str]) -> bool:
    code = code_prop.split(":", 1)[0]
    return not set(ISSUE_CODES[code].stages) <= skip


def run_once(stem: str, skip: set[str]) -> tuple[list[str], list[str]]:
    gold = json.loads((GOLD_DIR / f"{stem}.json").read_text(encoding="utf-8"))
    settings = get_settings()
    ontology = FileOntologySource(PROJECT_ROOT / "ontology")
    ctx = RegistryContext(settings=settings, ontology=ontology,
                          products=InMemoryProductRepo.from_seed(ontology.compiled, SEED_DIR,
                                                                fmt=settings.part_no.to_format()),
                          ops=SqlOpsRepo("sqlite://"),
                          llm=get_chat_model(settings), llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
                          parsers=build_parsers(settings.upload, settings.split), review_mode="interrupt")
    graph = build_graph().compile(checkpointer=InMemorySaver())
    result = start_run(graph, ctx, SPEC_DIR / gold["source"], supplier=gold["inputs"]["supplier"],
                       supplier_part_no=gold["inputs"]["supplier_part_no"])
    got = sorted(f"{i['code']}:{i['prop_key'] or '-'}" for i in active_issues(result.state))
    want = sorted(gold["expected_issue_codes"])
    return [c for c in want if in_scope(c, skip)], [c for c in got if in_scope(c, skip)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--spec", action="append", help="사양서 이름(확장자 없이). 여러 번 줄 수 있다")
    parser.add_argument("--skip-stages", default="dedupe", help="비교에서 뺄 단계(쉼표로 구분)")
    args = parser.parse_args()
    skip = {s for s in args.skip_stages.split(",") if s}
    stems = single_form_stems(args.spec or sorted(p.stem for p in GOLD_DIR.glob("*.json")
                                                  if not p.name.endswith(".llm.json")))
    print(f"모델 {get_settings().LLM_MODEL}, {len(stems)}건 × {args.rounds}회, 비교에서 뺀 단계: {sorted(skip) or '없음'}")
    print("| 사양서 | 회 | gold | 실제 | 일치 |\n| --- | --- | --- | --- | --- |")
    mismatches = 0
    for stem in stems:
        for n in range(1, args.rounds + 1):
            want, got = run_once(stem, skip)
            mismatches += want != got
            print(f"| {stem} | {n} | {', '.join(want) or '-'} | {', '.join(got) or '-'} | {'O' if want == got else 'X'} |")
    wait_for_all_tracers()
    print(f"\n어긋남 {mismatches}건")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
