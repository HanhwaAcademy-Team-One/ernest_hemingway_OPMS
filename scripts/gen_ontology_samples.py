"""온톨로지(ontology/) 기준 가상 사양서 표를 결정적으로 만든다: 성공 95%, 실패 5%.

고정 난수 시드(RNG_SEED)로 항상 같은 파일을 만든다. 값의 범위(나사 규격·피치 표·재질·표면처리)는 ontology/에서 읽고
코드에 옮겨 적지 않는다. 표준 라이브러리와 PyYAML만 쓴다. 만든 문서는 가상 데이터다.

만드는 것(--out, 기본 data/samples/generated):
  bolts.csv · nuts.csv · washers.csv   품목 표(한 줄 = 후보 하나). 첫 열 NO가 manifest.csv의 키
  manifest.csv                          줄마다 의도(success·failure), 실패 종류, 기대 이슈 코드
  README.md                             개수 요약

성공 줄은 온톨로지의 필수 속성·형식·하한을 모두 지킨다. 실패 줄은 성공 줄 하나를 골라 한 곳을 망가뜨린 것이고,
실패 종류는 FAILURES 표 순서로 돌려 가며 고르므로 줄 수가 20 이상이면 종류가 모두 다르다.
분류·추출은 LLM이 하므로 '의도'는 기대일 뿐이다(scripts/check_generated_samples.py가 규칙 검증기로 의도를 확인한다).

예:
  python scripts/gen_ontology_samples.py                      # 200줄: 성공 190 · 실패 10
  python scripts/gen_ontology_samples.py --count 400 --out tmp/gen
"""

from __future__ import annotations

import argparse
import csv
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY_DIR = ROOT / "ontology"
DEFAULT_OUT = ROOT / "data" / "samples" / "generated"
RNG_SEED = 2111
FAIL_RATE = 0.05

BOLT_HEADER = ["NO", "품명", "규격", "피치", "길이(mm)", "재질", "표면처리", "강도 등급", "이면폭(mm)", "플랜지 지름(mm)", "육각구멍(mm)"]
NUT_HEADER = ["NO", "품명", "규격", "피치", "재질", "표면처리", "강도 등급", "이면폭(mm)", "플랜지 지름(mm)"]
WASHER_HEADER = ["NO", "품명", "규격", "내경(mm)", "외경(mm)", "두께(mm)", "재질", "표면처리", "톱니 종류"]

# (파일, 클래스, 줄 수 비율). 비율의 합은 1
MIX = [
    ("bolts", "HexBolt", 0.15), ("bolts", "HexFlangeBolt", 0.10), ("bolts", "SocketHeadBolt", 0.10),
    ("bolts", "ButtonHeadBolt", 0.075), ("bolts", "CountersunkHeadBolt", 0.075),
    ("nuts", "HexNut", 0.15), ("nuts", "HexFlangeNut", 0.10),
    ("washers", "FlatWasher", 0.125), ("washers", "SpringWasher", 0.075), ("washers", "ToothLockWasher", 0.05),
]
# 호칭별 육각구멍·이면폭·와셔 치수는 ISO 표준값(ISO 4762·4032·7089 기준). 온톨로지에는 이 값이 없어 여기에 둔다(생성용 가정)
SOCKET = {"M3": 2.5, "M4": 3.0, "M5": 4.0, "M6": 5.0, "M8": 6.0, "M10": 8.0, "M12": 10.0, "M16": 14.0, "M20": 17.0, "M24": 19.0}
FLATS = {"M3": 5.5, "M4": 7.0, "M5": 8.0, "M6": 10.0, "M8": 13.0, "M10": 16.0, "M12": 18.0, "M16": 24.0, "M20": 30.0, "M24": 36.0}
WASHER = {"M3": (3.2, 7.0, 0.5), "M4": (4.3, 9.0, 0.8), "M5": (5.3, 10.0, 1.0), "M6": (6.4, 12.0, 1.6), "M8": (8.4, 16.0, 1.6),
          "M10": (10.5, 20.0, 2.0), "M12": (13.0, 24.0, 2.5), "M16": (17.0, 30.0, 3.0), "M20": (21.0, 37.0, 3.0), "M24": (25.0, 44.0, 4.0)}
LENGTHS = [6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80, 100, 120]
CARBON_BOLT_GRADES = ["8.8", "10.9", "12.9"]
NUT_GRADES = ["8", "10"]
STAINLESS_GRADE = {"SUS304": "A2-70", "SUS316": "A4-80"}
STAINLESS = set(STAINLESS_GRADE)
FASTENER_MATERIALS = ["SUS304", "SUS316", "SCM435", "SS400", "SWCH10A"]


@dataclass
class Ontology:
    labels: dict[str, str]          # 클래스 코드 -> 한국어 이름
    pitches: dict[str, dict[str, list[float]]]  # 호칭 -> {Coarse: [...], Fine: [...]}
    surfaces: dict[str, str]        # 표면처리 코드 -> 한국어 이름(선택 가능한 개념)
    materials: set[str]             # 선택 가능한 재질 코드


def load_ontology(directory: Path = ONTOLOGY_DIR) -> Ontology:
    classes = yaml.safe_load((directory / "classes.yaml").read_text(encoding="utf-8"))["classes"]
    props = yaml.safe_load((directory / "properties.yaml").read_text(encoding="utf-8"))["properties"]
    with (directory / "vocab" / "concepts.csv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return Ontology(
        labels={code: spec["label"]["ko"] for code, spec in classes.items()},
        pitches={k: {col: list(v) for col, v in cols.items()} for k, cols in props["pitch"]["lookup"]["table"].items()},
        surfaces={r["code"]: r["pref_label"] for r in rows if r["scheme"] == "surface_treatment" and r["selectable"] == "true"},
        materials={r["code"] for r in rows if r["scheme"] == "material" and r["selectable"] == "true"},
    )


def fmt(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


@dataclass
class Row:
    file: str
    cls: str
    cells: dict[str, str]
    expected: str = "success"
    kind: str = ""
    issue: str = ""
    note: str = ""
    no: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------- 성공 줄


def make_success(onto: Ontology, rng: random.Random, file: str, cls: str) -> Row:
    sizes = sorted(onto.pitches, key=lambda s: float(s[1:]))
    size = rng.choice([s for s in sizes if s in FLATS])
    series = rng.choices(["Coarse", "Fine"], weights=[4, 1])[0]
    options = onto.pitches[size].get(series) or onto.pitches[size]["Coarse"]
    pitch = rng.choice(options)
    surface = onto.surfaces[rng.choice(sorted(onto.surfaces))]
    name = onto.labels[cls]
    if file == "washers":
        inner, outer, thick = WASHER[size]
        material = rng.choice(["SUS304", "SUS316", "SS400", "SWCH10A"])
        cells = {"품명": name, "규격": size, "내경(mm)": fmt(inner), "외경(mm)": fmt(outer), "두께(mm)": fmt(thick),
                 "재질": material, "표면처리": surface}
        if cls == "ToothLockWasher":
            cells["톱니 종류"] = rng.choice(["외치", "내치"])
        return Row(file, cls, cells)
    material = rng.choice([m for m in FASTENER_MATERIALS if m in onto.materials])
    if material in STAINLESS:
        grade = STAINLESS_GRADE[material]
    else:
        grade = rng.choice(NUT_GRADES if file == "nuts" else CARBON_BOLT_GRADES)
    cells = {"품명": name, "규격": size, "피치": fmt(pitch), "재질": material, "표면처리": surface, "강도 등급": grade}
    if file == "nuts":
        if cls == "HexNut":
            cells["이면폭(mm)"] = fmt(FLATS[size])
        else:
            cells["플랜지 지름(mm)"] = fmt(round(float(size[1:]) * 1.5 + 2, 1))
        return Row(file, cls, cells)
    cells["길이(mm)"] = fmt(rng.choice([n for n in LENGTHS if n >= 1.5 * float(size[1:])]))
    if cls == "HexBolt":
        cells["이면폭(mm)"] = fmt(FLATS[size])
    elif cls == "HexFlangeBolt":
        cells["플랜지 지름(mm)"] = fmt(round(float(size[1:]) * 1.5 + 2, 1))
    else:
        cells["육각구멍(mm)"] = fmt(SOCKET[size])
    return Row(file, cls, cells)


# ---------------------------------------------------------------- 실패 줄: 성공 줄의 한 곳을 망가뜨린다


@dataclass(frozen=True)
class Failure:
    kind: str
    issue: str                       # 기대하는 이슈 코드(settings의 issue 코드)
    note: str
    applies: Callable[[Row], bool]
    mutate: Callable[[Row, Ontology, random.Random], None]


def _set(col: str, value: str) -> Callable[[Row, Ontology, random.Random], None]:
    def go(row: Row, _o: Ontology, _r: random.Random) -> None:
        row.cells[col] = value
    return go


def _unknown_name(row: Row, _o: Ontology, _r: random.Random) -> None:
    row.cells["품명"] = "미확인 체결구(소재 미상)"
    row.cls = ""


FAILURES: list[Failure] = [
    Failure("missing_surface_treatment", "missing_required", "필수 속성 표면처리가 비어 있다",
            lambda r: r.file == "bolts", _set("표면처리", "")),
    Failure("bad_strength_format", "format", "강도 등급 형식이 아니다(9.9X)",
            lambda r: r.file == "bolts", _set("강도 등급", "9.9X")),
    Failure("length_below_min", "out_of_range", "길이가 하한(3 mm) 아래다",
            lambda r: r.file == "bolts", _set("길이(mm)", "1")),
    Failure("bad_thread_format", "format", "나사 규격이 M숫자 형식이 아니다",
            lambda r: r.file == "bolts", _set("규격", "Φ8 x P1.25")),
    Failure("socket_size_below_min", "out_of_range", "육각구멍 크기가 하한(1.5 mm) 아래다",
            lambda r: r.cls in ("SocketHeadBolt", "ButtonHeadBolt", "CountersunkHeadBolt"), _set("육각구멍(mm)", "1")),
    Failure("missing_strength_grade", "missing_required", "너트의 필수 속성 강도 등급이 비어 있다",
            lambda r: r.file == "nuts", _set("강도 등급", "")),
    Failure("unresolved_material", "unresolved_concept", "알 수 없는 재질이다",
            lambda r: r.file == "nuts", _set("재질", "SUS999X")),
    Failure("flange_diameter_zero", "out_of_range", "플랜지 지름이 0이다",
            lambda r: r.cls == "HexFlangeNut", _set("플랜지 지름(mm)", "0")),
    Failure("thickness_zero", "out_of_range", "와셔 두께가 0이다",
            lambda r: r.file == "washers", _set("두께(mm)", "0")),
    Failure("unknown_part_name", "class_unresolved", "분류할 수 없는 품명이다",
            lambda r: r.file == "washers", _unknown_name),
    Failure("non_numeric_length", "format", "길이가 숫자가 아니다(약 30정도)",
            lambda r: r.file == "bolts", _set("길이(mm)", "약 30정도")),
    Failure("unresolved_surface_treatment", "unresolved_concept", "알 수 없는 표면처리다",
            lambda r: r.file == "washers", _set("표면처리", "특수 마감 Z")),
    Failure("missing_inner_diameter", "missing_required", "와셔의 필수 속성 내경이 비어 있다",
            lambda r: r.file == "washers", _set("내경(mm)", "")),
    Failure("negative_outer_diameter", "out_of_range", "와셔 외경이 음수다",
            lambda r: r.file == "washers", _set("외경(mm)", "-16")),
]


def counts(total: int) -> list[tuple[str, str, int]]:
    """줄 수를 MIX 비율대로 나눈다. 반올림 차이는 맨 앞 묶음이 받아 합이 total과 같다."""
    base = [(file, cls, int(total * share)) for file, cls, share in MIX]
    base[0] = (base[0][0], base[0][1], base[0][2] + total - sum(n for _, _, n in base))
    return base


def build(onto: Ontology, total: int, seed: int = RNG_SEED) -> list[Row]:
    rng = random.Random(seed)
    rows = [make_success(onto, rng, file, cls) for file, cls, n in counts(total) for _ in range(n)]
    failures = max(1, round(total * FAIL_RATE))
    taken: set[int] = set()
    for i in range(failures):
        spec = FAILURES[i % len(FAILURES)]
        candidates = [k for k, row in enumerate(rows) if k not in taken and row.expected == "success" and spec.applies(row)]
        k = rng.choice(candidates)
        taken.add(k)
        row = rows[k]
        spec.mutate(row, onto, rng)
        row.expected, row.kind, row.issue, row.note = "failure", spec.kind, spec.issue, spec.note
    rng.shuffle(rows)
    seen: dict[str, int] = {}
    for row in rows:
        seen[row.file] = seen.get(row.file, 0) + 1
        row.no = f"{row.file[0].upper()}-{seen[row.file]:03d}"
    return rows


# ---------------------------------------------------------------- 쓰기


def write(rows: list[Row], out: Path) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    headers = {"bolts": BOLT_HEADER, "nuts": NUT_HEADER, "washers": WASHER_HEADER}
    for file, header in headers.items():
        with (out / f"{file}.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(header)
            for row in (r for r in rows if r.file == file):
                w.writerow([row.no] + [row.cells.get(col, "") for col in header[1:]])
    with (out / "manifest.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["file", "NO", "expected_class", "expected", "failure_kind", "expected_issue", "note"])
        for row in sorted(rows, key=lambda r: (r.file, r.no)):
            w.writerow([f"{row.file}.csv", row.no, row.cls, row.expected, row.kind, row.issue, row.note])
    ok = sum(r.expected == "success" for r in rows)
    kinds: dict[str, int] = {}
    for row in rows:
        if row.kind:
            kinds[row.kind] = kinds.get(row.kind, 0) + 1
    lines = [
        "# 온톨로지 기준 가상 사양서 표",
        "",
        "`scripts/gen_ontology_samples.py`가 만든 파일입니다(고정 시드, 다시 만들면 같은 바이트). 회사·품번은 모두 가상입니다.",
        "",
        f"- 전체 {len(rows)}줄: 성공 {ok}줄({ok / len(rows):.1%}) · 실패 {len(rows) - ok}줄({(len(rows) - ok) / len(rows):.1%})",
        "- 파일: `bolts.csv`(볼트) · `nuts.csv`(너트) · `washers.csv`(와셔), 줄마다 의도는 `manifest.csv`",
        "- 성공 줄: 필수 속성·형식·하한을 모두 지킨다. 실패 줄: 성공 줄 한 곳을 망가뜨린 것(아래 종류)",
        "",
        "| 실패 종류 | 줄 수 |", "| --- | --- |",
        *[f"| {k} | {n} |" for k, n in sorted(kinds.items())],
        "",
        "분류·추출은 LLM이 하므로 의도는 기대일 뿐입니다. `scripts/check_generated_samples.py`가 규칙 검증기로 의도를 확인합니다.",
        "",
    ]
    (out / "README.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return {"total": len(rows), "success": ok, "failure": len(rows) - ok}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=200, help="전체 줄 수(기본 200: 성공 190, 실패 10)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=RNG_SEED)
    args = parser.parse_args()
    rows = build(load_ontology(), args.count, args.seed)
    summary = write(rows, args.out)
    print(f"{args.out}: 전체 {summary['total']}줄, 성공 {summary['success']}, 실패 {summary['failure']}")


if __name__ == "__main__":
    main()
