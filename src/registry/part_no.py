"""신규 품번 형식과 예약의 닫힌 목록(CR-001 3절 #storage). 순수 함수만 두고 I/O는 하지 않는다.

- 형식은 settings.yaml의 part_no 절(prefix, digits) 하나에서 온다. 첫 발급 뒤에는 바꾸지 않는다(:Sequence에 기록해 검사)
- 예약 종료 사유(VOID_REASONS)와 예약 출처(ORIGINS)는 이 모듈에만 정의한다. 다른 곳은 이 상수만 쓴다(R1)
- 체크 디짓은 두지 않는다(D-d)
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# 접두어: 대문자·숫자·하이픈만, 숫자로 끝나지 않는다(번호와 이어 붙였을 때 경계가 모호하지 않게)
PREFIX_PATTERN = r"^[A-Z][A-Z0-9-]*[A-Z-]$|^[A-Z]$"
# 자릿수의 스키마 검증 경계(운영 임계값이 아니다). 18자리는 Neo4j int64 안전 범위다
MIN_DIGITS = 6
MAX_DIGITS = 18

# 쓰이지 않은 예약의 종료 사유(void_reason)
VOID_REJECTED = "rejected"  # 반려로 끝난 검토 건(T6, reconcile T8)
VOID_LINKED = "linked"  # 기존 품번에 연결해 커밋했다(T4, reconcile T8)
# 번호 충돌 롤백(T5). register 노드가 롤백 이슈 코드(issues.ISSUE_CODES의 part_no_collision)를 그대로 사유로 넘기므로
# 이슈 코드와 같은 문자열이어야 한다(Q9. tests/unit/test_part_no.py가 고정한다)
VOID_PART_NO_COLLISION = "part_no_collision"
VOID_REASONS: tuple[str, ...] = (VOID_REJECTED, VOID_LINKED, VOID_PART_NO_COLLISION)

# 예약이 나온 곳(origin)
ORIGIN_REVIEW = "review"  # 검토 건이 예약한 번호. origin이 없는 이전 데이터도 이것으로 본다
ORIGIN_SEED = "seed"  # 시드 품번의 예약(review_id 없음, used뿐, T0)
ORIGIN_IMPORT = "import"  # 자리만 둔다
ORIGINS: tuple[str, ...] = (ORIGIN_REVIEW, ORIGIN_SEED, ORIGIN_IMPORT)

_PREFIX_RE = re.compile(PREFIX_PATTERN)


@dataclass(frozen=True)
class PartNoFormat:
    """접두어 + 0으로 채운 고정 폭 순번(P-00000000001). 고정 폭이라 문자열 정렬이 번호 순서와 같다."""

    prefix: str
    digits: int
    _pattern: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not _PREFIX_RE.fullmatch(self.prefix):
            raise ValueError(f"품번 접두어는 대문자·숫자·하이픈이고 숫자로 끝나지 않아야 한다: {self.prefix!r}")
        if isinstance(self.digits, bool) or not MIN_DIGITS <= self.digits <= MAX_DIGITS:
            raise ValueError(f"품번 자릿수는 {MIN_DIGITS}~{MAX_DIGITS}이어야 한다: {self.digits!r}")
        # 숫자 칸은 ASCII만 받는다(\d는 전각·다른 문자 체계의 숫자도 받는다)
        pattern = re.compile(rf"{re.escape(self.prefix)}([0-9]{{{self.digits}}})")
        object.__setattr__(self, "_pattern", pattern)

    @property
    def max(self) -> int:
        """발급할 수 있는 가장 큰 순번."""
        return 10**self.digits - 1

    def format(self, n: int) -> str:
        """순번 n의 품번. 1 ≤ n ≤ max가 아니면 PartNoExhausted(str.format은 자릿수를 넘어도 자르지 않는다)."""
        if isinstance(n, bool) or not isinstance(n, int):
            raise TypeError(f"품번 순번은 정수여야 한다: {n!r}")
        if not 1 <= n <= self.max:
            raise PartNoExhausted(self, n)
        return f"{self.prefix}{n:0{self.digits}d}"

    def seq_of(self, part_no: str) -> int | None:
        """형식에 맞으면 순번, 아니면 None. format이 낼 수 없는 0(모두 0인 번호)도 None이다(seed load·reconcile용)."""
        m = self._pattern.fullmatch(part_no)
        if m is None:
            return None
        n = int(m.group(1))
        return n if n >= 1 else None

    def matches(self, part_no: str) -> bool:
        """format이 낼 수 있는 품번인가."""
        return self.seq_of(part_no) is not None

    @staticmethod
    def normalize_input(text: str) -> str:
        """사람이 입력한 품번(link_to)만: 앞뒤 공백 제거 → NFKC → 대문자화. 0을 채우지 않는다(Q14)."""
        return unicodedata.normalize("NFKC", text.strip()).upper()


def check_void_reason(reason: str) -> None:
    """예약 종료 사유는 VOID_REASONS만. 쓰기 전에 부른다."""
    if reason not in VOID_REASONS:
        raise ValueError(f"예약 폐기 사유는 {VOID_REASONS} 중 하나여야 한다: {reason!r}")


def check_origin(origin: str) -> None:
    """예약 출처는 ORIGINS만. 쓰기 전에 부른다."""
    if origin not in ORIGINS:
        raise ValueError(f"예약 출처는 {ORIGINS} 중 하나여야 한다: {origin!r}")


def _describe(prefix: str | None, digits: int | None) -> str:
    return f"prefix={prefix!r}, digits={digits!r}"


class PartNoFormatMismatch(RuntimeError):
    """설정의 형식과 :Sequence(name='part')에 기록된 형식이 다르다(하나만 기록된 손상 포함). 쓰지 않는다."""

    def __init__(self, configured: PartNoFormat, recorded_prefix: str | None, recorded_digits: int | None) -> None:
        super().__init__(
            f"settings.yaml part_no({_describe(configured.prefix, configured.digits)})가 :Sequence(name='part')에 기록된 "
            f"형식({_describe(recorded_prefix, recorded_digits)})과 다르다. 첫 발급 뒤에는 형식을 바꿀 수 없다. "
            "설정을 기록된 값으로 되돌리거나 DB를 초기화한다")
        self.configured = configured
        self.recorded_prefix = recorded_prefix
        self.recorded_digits = recorded_digits


class PartNoFormatUnrecorded(RuntimeError):
    """:Sequence(name='part')에 형식 기록이 없는데 발급 이력이 있다(CR-001 5절). 쓰지 않는다."""

    def __init__(self, configured: PartNoFormat) -> None:
        super().__init__(
            f":Sequence(name='part')에 품번 형식 기록이 없는데 발급 이력이 있어 현재 설정"
            f"({_describe(configured.prefix, configured.digits)})을 기록할 수 없다. 평가 DB는 `registry eval prepare`로, "
            "개발 DB는 초기화한 뒤 시드를 다시 적재한다(`registry seed load`)")
        self.configured = configured


class PartNoExhausted(RuntimeError):
    """순번이 형식의 범위(1~max) 밖이다. 상한을 넘으면 더 발급하지 않는다(ReservationWindowFull과 다른 예외)."""

    def __init__(self, fmt: PartNoFormat, n: int) -> None:
        super().__init__(f"품번 순번 {n}이(가) 형식 {fmt.prefix}+{fmt.digits}자리의 범위(1~{fmt.max}) 밖이다")
        self.fmt = fmt
        self.n = n
