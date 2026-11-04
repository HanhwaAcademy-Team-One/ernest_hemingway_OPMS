"""LangSmith 실험에서 사양서 하나의 trace(실행 단계, LLM 입력·출력)를 출력한다. 읽기 전용이다.

    uv run python eval/dump_trace.py diverse_07 "<실험 이름>"

첫 번째 인자는 사양서 파일 이름의 일부(예: diverse_07), 두 번째는 LangSmith 실험(프로젝트) 이름이다.
세 번째 인자로 반복 번호(1부터)를 줄 수 있다. 기본은 1번째.
"""

from __future__ import annotations

import json
import sys

MAX_CHARS = 4000


def short(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str, indent=1) if not isinstance(value, str) else value
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + f"\n... (총 {len(text)}자 중 {MAX_CHARS}자만)"


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    needle, project = sys.argv[1], sys.argv[2]
    nth = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    from langsmith import Client

    client = Client()
    roots = [r for r in client.list_runs(project_name=project, is_root=True) if needle in json.dumps(r.inputs, ensure_ascii=False, default=str)]
    roots.sort(key=lambda r: r.start_time)
    print(f"{project}: '{needle}' 루트 실행 {len(roots)}건")
    if len(roots) < nth:
        return 1
    root = roots[nth - 1]
    print(f"== 선택: {nth}번째, trace_id={root.trace_id}, status={root.status}, error={root.error}")
    print("== 루트 입력:", short(root.inputs))
    print("== 루트 출력:", short(root.outputs))
    runs = sorted(client.list_runs(project_name=project, trace_id=root.trace_id), key=lambda r: r.start_time)
    print(f"\n== 단계 {len(runs)}개")
    for r in runs:
        print(f"- {r.name} [{r.run_type}] 토큰={r.total_tokens} 오류={r.error}")
    for r in runs:
        if r.id == root.id:
            continue
        print(f"\n----- {r.name} [{r.run_type}] 토큰={r.total_tokens} 오류={r.error}")
        print("입력:", short(r.inputs))
        print("출력:", short(r.outputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())