"""검토 대기 묶음 채우기(registry migrate review-queue, CR-004 D12). 운영 DB review_task.queue_group만 다룬다.

- 대상: in_review 검토 건. 현재 라운드 payload로 review_queue.group_of를 계산해 저장된 queue_group과 다르면 고친다
- 기본은 dry run이고 아무것도 쓰지 않는다. apply면 건마다 쓰기 트랜잭션 하나로(CR-008 P21, 쓰기 잠금을 오래 쥐지 않는다)
  '읽은 라운드가 그대로이고 저장된 값이 읽은 값과 같은 건'만 쓴다. 그 사이 새 라운드가 생긴 건은 record_payload가 이미 맞게 썼다
- 다시 돌리면 0건이다(멱등). 중간에 멈춰도 다시 돌리면 남은 건만 바뀐다
- dedupe 범위·워터마크는 채우지 않는다. 기존 대기 건은 다음 재판정(dedupe가 도는 재개) 뒤부터 재확인 표시가 생긴다(9절 R4).
  payload의 속성값으로 블로킹 키를 다시 만드는 추정을 하지 않는다
group_of나 그것이 읽는 규칙(issues.py의 kind, lifecycle의 차단 판단, agent_review의 판정)을 바꾸는 변경은 배포 때 이 명령의 --apply가 필수다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from registry.review_queue import group_of
from registry.stores.ops_repo import SqlOpsRepo


def plan_queue_groups(rows: list[dict[str, Any]]) -> tuple[int, list[dict[str, Any]]]:
    """list_in_review_payloads 행을 나눈다(순수 함수). (이미 맞는 건 수, 바꿀 건 [{review_id, review_round, before, after}])."""
    current = 0
    changes: list[dict[str, Any]] = []
    for row in rows:
        after = group_of(row["payload"])
        if row["queue_group"] == after:
            current += 1
        else:
            changes.append({"review_id": row["review_id"], "review_round": row["review_round"],
                            "before": row["queue_group"], "after": after})
    return current, changes


@dataclass(frozen=True)
class QueueMigration:
    applied: bool
    current: int = 0  # 이미 맞는 건 수
    changed: list[dict[str, Any]] = field(default_factory=list)  # 바꿀(바꾼) [{review_id, review_round, before, after}]
    skipped: int = 0  # apply 중 읽은 뒤 바뀌어 쓰지 않은 건 수(새 라운드·상태 변경)

    @property
    def changes(self) -> int:
        """바뀌는(바뀐) 건 수. 다시 돌리면 0이다."""
        return len(self.changed)

    def lines(self) -> list[str]:
        head = "적용" if self.applied else "dry run(쓰지 않음)"
        out = [f"{head}: 검토 대기 묶음(queue_group)을 고칠 검토 건 {len(self.changed)}건, 이미 맞음 {self.current}건"
               + (f", 읽은 뒤 바뀌어 건너뜀 {self.skipped}건" if self.skipped else "")]
        out += [f"  {row['review_id']} 라운드 {row['review_round']}: {row['before'] or '(없음)'} → {row['after']}"
                for row in self.changed]
        return out


def migrate_review_queue(ops: SqlOpsRepo, *, apply: bool) -> QueueMigration:
    """기본은 dry run(읽기만). apply면 건마다 조건부로 쓴다(멱등)."""
    current, changes = plan_queue_groups(ops.list_in_review_payloads())
    if not apply:
        return QueueMigration(applied=False, current=current, changed=changes)
    done = [row for row in changes
            if ops.replace_queue_group(row["review_id"], row["review_round"], row["before"], row["after"])]
    return QueueMigration(applied=True, current=current, changed=done, skipped=len(changes) - len(done))
