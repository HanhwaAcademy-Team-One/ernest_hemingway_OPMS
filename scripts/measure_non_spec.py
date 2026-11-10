"""사양서가 아닌 문서가 map_class에서 실패하고, 사양서는 실패하지 않는지 실제 모델로 잰다(KAN-119 U4).

uv run python scripts/measure_non_spec.py [--rounds 2] [--only 파일이름 일부]   (OPENAI_API_KEY와 LLM_MODEL을 환경에서 읽는다)

API 비용: 문서 수 × rounds회의 map_class 호출뿐이다(extract는 부르지 않는다). 노드를 그대로 불러 서비스와 같은 판정(non_spec_reason)을 본다.
문서는 분할하지 않고 통째로 넣는다(분할 확인이 없는 단일 후보와 같다). LangSmith 추적은 이 스크립트 안에서 끈다.

판정 기준
- 오판(진짜 사양서를 실패로 보냄)은 0건이어야 한다. 하나라도 있으면 종료 코드 1이다. 켠 채로 병합하므로 이 수가 가장 중요하다
- 누락(비사양서가 실패하지 않음)은 센다. 누락은 지금처럼 검토 대기로 가므로 해롭지 않고, 개선 여지로 본다
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

os.environ["LANGSMITH_TRACING"] = "false"  # 문서 내용을 외부 추적으로 보내지 않는다(import 전에 끈다)
os.environ["LANGCHAIN_TRACING_V2"] = "false"

from langgraph.runtime import ExecutionInfo, Runtime  # noqa: E402

from registry.config import PROJECT_ROOT, load_settings  # noqa: E402
from registry.context import RegistryContext, require  # noqa: E402
from registry.llm.client import CallBudget, get_chat_model  # noqa: E402
from registry.nodes.map_class import MappingFailed, map_class  # noqa: E402
from registry.ontology.source import FileOntologySource  # noqa: E402
from registry.parsing.base import build_parsers  # noqa: E402

DATA = PROJECT_ROOT / "data"
NON_SPEC = [  # 실패해야 하는 문서: 부품 하나의 사양·속성 값이 없다
    "specs/spec_07_not_a_part.txt", "samples/sample_24_price_notice.txt", "samples/README.md", "demo/README.md",
]
HARD_SPEC = [  # 실패하면 안 되는 어려운 사양서: 값은 있으나 클래스가 없거나 불분명하거나 지시가 섞였다
    "specs/spec_11_spring_pin.md", "samples/sample_22_generic_bolt.txt", "specs/spec_06_bolt_generic.md",
    "demo/proposals/lock_nut_spec.md", "samples/sample_25_injection_text.md",
]
SCRIPT_CALL_LIMIT = 10_000


@dataclass
class Result:
    path: str
    expected: str  # "fail" | "pass"
    outcomes: list[str]
    reasons: list[str]

    @property
    def wrong(self) -> int:  # 기대와 다른 회 수
        return sum(1 for o in self.outcomes if (o == "failed") != (self.expected == "fail"))


def labelled() -> list[tuple[str, str]]:
    """(data 아래 경로, 기대). data/specs와 data/samples의 나머지 문서는 모두 사양서로 센다."""
    found = {p.relative_to(DATA).as_posix() for sub in ("specs", "samples", "demo/proposals")
             for p in (DATA / sub).iterdir() if p.suffix in {".md", ".txt", ".xlsx", ".csv"}} | {"demo/README.md"}
    return [(p, "fail" if p in NON_SPEC else "pass") for p in sorted(found)]


def context() -> RegistryContext:
    environ = {"NEO4J_PASSWORD": "unused", "NEO4J_EVAL_PASSWORD": "unused", **os.environ}  # 측정은 Neo4j를 쓰지 않는다
    settings = load_settings(environ=environ, dotenv_path=None)
    return RegistryContext(settings=settings, ontology=FileOntologySource(PROJECT_ROOT / "ontology"),
                           parsers=build_parsers(settings.upload, settings.split), llm=get_chat_model(settings),
                           llm_budget=CallBudget(SCRIPT_CALL_LIMIT))


def run_once(ctx: RegistryContext, path: Path) -> tuple[str, str]:
    """(결과, 메모). failed(MappingFailed) · review(클래스 없음/저신뢰로 검토 대기) · classified(클래스 확정)."""
    runtime = Runtime(context=ctx, execution_info=ExecutionInfo(checkpoint_id="m", checkpoint_ns="", task_id="m",
                                                                thread_id="measure", run_id=str(uuid.uuid4())))
    state: Any = {"blocks": require(ctx.parsers, "parsers").parse(path),
                  "ontology_version": require(ctx.ontology, "ontology").current_version()}
    try:
        out = map_class(state, runtime)
    except MappingFailed as exc:
        return "failed", str(exc)
    threshold = require(ctx.settings, "settings").mapping.threshold
    if out["class_code"] is None or out["class_confidence"] < threshold:
        return "review", f"class={out['class_code']} score={out['class_confidence']:g}"
    return "classified", f"class={out['class_code']} score={out['class_confidence']:g}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--only", default="", help="경로에 이 글자가 들어간 문서만")
    args = parser.parse_args()
    ctx = context()
    targets = [(p, e) for p, e in labelled() if args.only in p]
    print(f"모델 {require(ctx.settings, 'settings').LLM_MODEL} · 문서 {len(targets)}건 × {args.rounds}회 = map_class {len(targets) * args.rounds}회")
    results: list[Result] = []
    for rel, expected in targets:
        outcomes, reasons = [], []
        for _ in range(args.rounds):
            outcome, note = run_once(ctx, DATA / rel)
            outcomes.append(outcome)
            reasons.append(note)
        results.append(Result(rel, expected, outcomes, reasons))
        flag = "  <-- 어긋남" if results[-1].wrong else ""
        print(f"{'비사양서' if expected == 'fail' else '사양서  '} {rel:55s} {'/'.join(outcomes)}{flag}")
        if flag:
            print(f"    {reasons[0]}")
        sys.stdout.flush()
    false_fail = [r for r in results if r.expected == "pass" for o in r.outcomes if o == "failed"]
    missed = [r for r in results if r.expected == "fail" for o in r.outcomes if o != "failed"]
    counts = Counter(o for r in results for o in r.outcomes)
    total_pass = sum(args.rounds for r in results if r.expected == "pass")
    total_fail = sum(args.rounds for r in results if r.expected == "fail")
    print(f"\n결과 분포 {dict(counts)}")
    print(f"오판(사양서를 실패로 보냄): {len(false_fail)}/{total_pass}회   누락(비사양서가 실패하지 않음): {len(missed)}/{total_fail}회")
    return 1 if false_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
