"""KAN-113 형식별 비교용 가상 사양서와 정답을 만든다(같은 부품 6개 × md·txt·xlsx·csv = 24건).

    uv run python eval/make_format_samples.py

같은 부품을 원문 표기까지 똑같이 두고 담는 형식만 바꾼다. 그래서 형식 사이의 차이는 형식(파서·레이아웃) 때문이라고 말할 수 있다.
비교 대상은 평가 시드 data/seed_kan113. 정답(data/gold_kan113_formats)의 same_part_as는 실제로 같은 부품인 시드 품번이다.
값은 온톨로지 0.9.0 정규형(개념 코드, mm, 피치 생략은 보통 나사 D28).
PDF는 PDF 지원(KAN-116)이 main에 들어온 뒤 같은 부품으로 더한다.
"""

from __future__ import annotations

import csv
import io
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = ROOT / "data" / "samples_kan113_formats"
GOLD_DIR = ROOT / "data" / "gold_kan113_formats"
FORMATS = ("md", "txt", "xlsx", "csv")
SUPPLIER = "SupplierA"


@dataclass(frozen=True)
class Part:
    key: str
    title: str
    fields: tuple[tuple[str, str], ...]  # (원문 라벨, 원문 값) 문서에 적는 순서. 형식이 달라도 같은 글자
    memo: str  # txt 한 줄 표기(같은 값을 메모처럼)
    class_code: str
    props: dict[str, object]  # 정답(정규형)
    same_part_as: str | None
    note: str


def bolt(t: str, p: float, length: float, m: str | None, s: str, g: str | None) -> dict[str, object]:
    return {"threadSize": t, "pitch": p, "length": length, "material": m, "surfaceTreatment": s, "strengthGrade": g,
            "widthAcrossFlats": None}


PARTS = (
    Part("f1_new", "육각볼트", (("품명", "육각볼트"), ("나사 규격", "M8"), ("길이", "45 mm"), ("재질", "SUS316"),
                              ("표면처리", "아연도금"), ("강도 구분", "A4-80")),
         "육각볼트 M8×45, SUS316, 아연도금, 강도 구분 A4-80",
         "HexBolt", bolt("M8", 1.25, 45.0, "SUS316", "ZincPlated", "A4-80"), None, "신규"),
    Part("f2_dup_p00000000004_synonyms", "6각볼트", (("품명", "6각볼트"), ("나사 규격", "M6"), ("길이", "20 mm"),
                                                     ("재질", "STS304"), ("표면처리", "Zn"), ("강도 구분", "A2-70")),
         "6각볼트 M6×20, STS304, Zn, 강도 구분 A2-70",
         "HexBolt", bolt("M6", 1.0, 20.0, "SUS304", "ZincPlated", "A2-70"), "P-00000000004", "동의어 표기(6각볼트·STS304·Zn), 같은 부품"),
    Part("f3_near_p00000000006_finish", "육각볼트", (("품명", "육각볼트"), ("나사 규격", "M10"), ("길이", "50 mm"),
                                                    ("재질", "SUS304"), ("표면처리", "아연도금"), ("강도 구분", "A2-70")),
         "육각볼트 M10×50, SUS304, 아연도금, 강도 구분 A2-70",
         "HexBolt", bolt("M10", 1.5, 50.0, "SUS304", "ZincPlated", "A2-70"), None,
         "P-00000000006과 표면처리만 다름(아연도금 vs 아연도금+크로메이트) → 다른 부품"),
    Part("f4_dup_p00000000009_no_grade", "육각볼트", (("품명", "육각볼트"), ("나사 규격", "M16"), ("길이", "100 mm"),
                                                     ("재질", "SCM435"), ("표면처리", "아연도금+크로메이트")),
         "육각볼트 M16×100, SCM435, 아연도금+크로메이트",
         "HexBolt", bolt("M16", 2.0, 100.0, "SCM435", "ZincChromate", None), "P-00000000009",
         "강도 등급 누락(필수), 같은 부품"),
    Part("f5_dup_p00000000014_flange", "플랜지볼트", (("품명", "플랜지볼트"), ("나사 규격", "M12"), ("전장", "35 mm"),
                                                     ("플랜지 경", "25.5 mm"), ("재질", "SCM435"), ("표면처리", "아연도금"),
                                                     ("강도 구분", "10.9")),
         "플랜지볼트 M12, 전장 35 mm, 플랜지 경 25.5 mm, SCM435, 아연도금, 강도 구분 10.9",
         "HexFlangeBolt", {**bolt("M12", 1.75, 35.0, "SCM435", "ZincPlated", "10.9"), "flangeDiameter": 25.5},
         "P-00000000014", "플랜지볼트·전장·플랜지 경 표기, 같은 부품"),
    Part("f6_dup_p00000000008_inch", "육각볼트", (("품명", "육각볼트"), ("나사 규격", "M12"), ("길이", "3.15 inch"),
                                                 ("재질", "SCM435"), ("표면처리", "무처리"), ("강도 구분", "12.9")),
         "육각볼트 M12, 길이 3.15 inch, SCM435, 무처리, 강도 구분 12.9",
         "HexBolt", bolt("M12", 1.75, 80.01, "SCM435", "Plain", "12.9"), "P-00000000008",
         "길이 3.15 inch = 80.01 mm(허용 오차 0.2 안), 같은 부품"),
)


def md(part: Part) -> bytes:
    rows = "\n".join(f"| {k} | {v} |" for k, v in part.fields)
    return f"# 사양서 · {part.title}\n\n| 항목 | 값 |\n| --- | --- |\n{rows}\n".encode()


def txt(part: Part) -> bytes:
    return f"구매 요청 메모\n\n{part.memo}\n".encode()


def xlsx(part: Part, path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["항목", "값"])
    for k, v in part.fields:
        ws.append([k, v])
    wb.save(path)


def csv_bytes(part: Part) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([k for k, _ in part.fields])
    writer.writerow([v for _, v in part.fields])
    return buf.getvalue().encode()


def build() -> list[Path]:
    SPEC_DIR.mkdir(parents=True, exist_ok=True)
    GOLD_DIR.mkdir(parents=True, exist_ok=True)
    made = []
    for part in PARTS:
        for fmt in FORMATS:
            name = f"fmt_{part.key}.{fmt}"
            path = SPEC_DIR / name
            if fmt == "xlsx":
                xlsx(part, path)
            else:
                path.write_bytes({"md": md, "txt": txt, "csv": csv_bytes}[fmt](part))
            gold = {"source": f"samples_kan113_formats/{name}", "inputs": {"supplier": SUPPLIER, "supplier_part_no": None},
                    "class_code": part.class_code, "props": part.props, "same_part_as": part.same_part_as,
                    "note": f"[{fmt}] {part.note}"}
            (GOLD_DIR / f"fmt_{part.key}_{fmt}.json").write_bytes(
                (json.dumps(gold, ensure_ascii=False, indent=2) + "\n").encode())
            made.append(path)
    return made


def main() -> int:
    made = build()
    sys.stdout.buffer.write(f"사양서 {len(made)}건: {SPEC_DIR.relative_to(ROOT).as_posix()}, "
                            f"정답: {GOLD_DIR.relative_to(ROOT).as_posix()}\n".encode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
