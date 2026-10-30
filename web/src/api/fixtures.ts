// 생성물: pnpm build:fixtures (web/scripts/build-fixtures.ts). 직접 고치지 않는다.
// 원본: data/gold(예시 파일·예시 선택), data/seed·ontology(협력사·시드 품목·클래스 트리), contracts/examples(검토 payload).
// Step 10에서 가짜 API와 함께 지운다.
import type { ClassNode, PartView, ReviewPayload, SupplierView } from '../contract.gen';
import spec03Round1 from '../../../contracts/examples/ReviewPayload.spec03_round1.json';
import spec03Round2 from '../../../contracts/examples/ReviewPayload.spec03_round2.json';
import spec05 from '../../../contracts/examples/ReviewPayload.spec05_doc_supplier_part.json';
import spec06 from '../../../contracts/examples/ReviewPayload.spec06_low_confidence.json';
import spec06After from '../../../contracts/examples/ReviewPayload.spec06_after_set_class.json';
import spec07 from '../../../contracts/examples/ReviewPayload.spec07_no_class.json';

export type TemplateName = 'spec03' | 'spec05' | 'spec06' | 'spec07';

export interface Template {
  /** 첫 검토 화면 */
  round1: ReviewPayload;
  /** 오류를 모두 고친 뒤 중복 판정이 바뀌는 경우의 duplicates·issues(spec_03 → B-10234 confirmed) */
  resolved?: ReviewPayload;
  /** 저신뢰 매핑에서 set_class 후 추출이 끝난 화면 */
  afterSetClass?: ReviewPayload;
}

const payload = (data: unknown) => data as ReviewPayload;

export const TEMPLATES: Record<TemplateName, Template> = {
  spec03: { round1: payload(spec03Round1), resolved: payload(spec03Round2) },
  spec05: { round1: payload(spec05) },
  spec06: { round1: payload(spec06), afterSetClass: payload(spec06After) },
  spec07: { round1: payload(spec07) }
};

/** gold 사양서(spec_NN)별 예시. gold의 첫 검토 화면 모양으로 골랐다(build-fixtures.ts의 templateOf). */
const TEMPLATE_BY_SPEC: Record<string, TemplateName> = {
  "spec_01": "spec03",
  "spec_02": "spec03",
  "spec_03": "spec03",
  "spec_04": "spec03",
  "spec_05": "spec05",
  "spec_06": "spec06",
  "spec_07": "spec07",
  "spec_08": "spec03"
};

/** 업로드한 파일 이름의 spec_NN으로 예시를 고른다. gold에 없는 이름은 spec_03 예시. */
export function pickTemplate(filename: string): TemplateName {
  const spec = /spec_\d+/i.exec(filename)?.[0].toLowerCase();
  return (spec && TEMPLATE_BY_SPEC[spec]) || 'spec03';
}

/** [파일 이름, 크기(바이트), 협력사] — data/specs의 실제 파일과 gold의 inputs */
export const SAMPLE_FILES: [string, number, string | null][] = [
  ["spec_01_hexbolt_clean.md",600,"SupplierA"],
  ["spec_02_hexbolt_variant.xlsx",5093,"SupplierB"],
  ["spec_03_bom_sts.txt",45,null],
  ["spec_04_flange_inch.md",369,"SupplierA"],
  ["spec_05_supplier_known.xlsx",5111,"SupplierB"],
  ["spec_06_bolt_generic.md",220,"SupplierA"],
  ["spec_07_not_a_part.txt",475,"SupplierB"],
  ["spec_08_rule_violations.md",383,"SupplierA"]
];

export const SUPPLIERS: SupplierView[] = [
  {
    "code": "SupplierA",
    "name": "가상 협력사 A"
  },
  {
    "code": "SupplierB",
    "name": "가상 협력사 B"
  }
];

export const CLASS_TREE: ClassNode = {
  "code": "MechanicalPart",
  "label": "기계 부품",
  "leaf": false,
  "part_count": 3,
  "children": [
    {
      "code": "Fastener",
      "label": "체결 부품",
      "leaf": false,
      "part_count": 3,
      "children": [
        {
          "code": "Bolt",
          "label": "볼트",
          "leaf": false,
          "part_count": 3,
          "children": [
            {
              "code": "HexBolt",
              "label": "육각볼트",
              "leaf": true,
              "part_count": 2,
              "children": []
            },
            {
              "code": "HexFlangeBolt",
              "label": "육각플랜지볼트",
              "leaf": true,
              "part_count": 1,
              "children": []
            }
          ]
        }
      ]
    }
  ]
};

const SEED_PARTS: PartView[] = [
  {
    "part_no": "B-10234",
    "label": "육각볼트 M8 30mm SUS304 아연도금",
    "class_code": "HexBolt",
    "class_label": "육각볼트",
    "path": [
      "MechanicalPart",
      "Fastener",
      "Bolt",
      "HexBolt"
    ],
    "path_labels": [
      "기계 부품",
      "체결 부품",
      "볼트",
      "육각볼트"
    ],
    "values": [
      {
        "prop_key": "threadSize",
        "label": "나사 규격",
        "datatype": "string",
        "value": "M8",
        "unit": null,
        "display": "M8"
      },
      {
        "prop_key": "length",
        "label": "길이",
        "datatype": "decimal",
        "value": 30,
        "unit": "mm",
        "display": "30 mm"
      },
      {
        "prop_key": "material",
        "label": "재질",
        "datatype": "concept",
        "value": "SUS304",
        "unit": null,
        "display": "SUS304"
      },
      {
        "prop_key": "surfaceTreatment",
        "label": "표면처리",
        "datatype": "concept",
        "value": "ZincPlated",
        "unit": null,
        "display": "아연도금"
      },
      {
        "prop_key": "strengthGrade",
        "label": "강도 등급",
        "datatype": "string",
        "value": "A2-70",
        "unit": null,
        "display": "A2-70"
      }
    ],
    "supplier_parts": [
      {
        "supplier": "SupplierB",
        "supplier_name": "가상 협력사 B",
        "supplier_part_no": "HB-0830",
        "source": "seed"
      }
    ],
    "documents": [],
    "created_at": "2026-10-01T09:00:00+09:00",
    "created_by_review": "seed"
  },
  {
    "part_no": "B-10235",
    "label": "육각볼트 M10 40mm SCM435 무처리",
    "class_code": "HexBolt",
    "class_label": "육각볼트",
    "path": [
      "MechanicalPart",
      "Fastener",
      "Bolt",
      "HexBolt"
    ],
    "path_labels": [
      "기계 부품",
      "체결 부품",
      "볼트",
      "육각볼트"
    ],
    "values": [
      {
        "prop_key": "threadSize",
        "label": "나사 규격",
        "datatype": "string",
        "value": "M10",
        "unit": null,
        "display": "M10"
      },
      {
        "prop_key": "length",
        "label": "길이",
        "datatype": "decimal",
        "value": 40,
        "unit": "mm",
        "display": "40 mm"
      },
      {
        "prop_key": "material",
        "label": "재질",
        "datatype": "concept",
        "value": "SCM435",
        "unit": null,
        "display": "SCM435"
      },
      {
        "prop_key": "surfaceTreatment",
        "label": "표면처리",
        "datatype": "concept",
        "value": "Plain",
        "unit": null,
        "display": "무처리"
      },
      {
        "prop_key": "strengthGrade",
        "label": "강도 등급",
        "datatype": "string",
        "value": "10.9",
        "unit": null,
        "display": "10.9"
      }
    ],
    "supplier_parts": [],
    "documents": [],
    "created_at": "2026-10-01T09:00:00+09:00",
    "created_by_review": "seed"
  },
  {
    "part_no": "F-2001",
    "label": "육각플랜지볼트 M8 25mm SUS304 아연도금",
    "class_code": "HexFlangeBolt",
    "class_label": "육각플랜지볼트",
    "path": [
      "MechanicalPart",
      "Fastener",
      "Bolt",
      "HexFlangeBolt"
    ],
    "path_labels": [
      "기계 부품",
      "체결 부품",
      "볼트",
      "육각플랜지볼트"
    ],
    "values": [
      {
        "prop_key": "threadSize",
        "label": "나사 규격",
        "datatype": "string",
        "value": "M8",
        "unit": null,
        "display": "M8"
      },
      {
        "prop_key": "length",
        "label": "길이",
        "datatype": "decimal",
        "value": 25,
        "unit": "mm",
        "display": "25 mm"
      },
      {
        "prop_key": "material",
        "label": "재질",
        "datatype": "concept",
        "value": "SUS304",
        "unit": null,
        "display": "SUS304"
      },
      {
        "prop_key": "surfaceTreatment",
        "label": "표면처리",
        "datatype": "concept",
        "value": "ZincPlated",
        "unit": null,
        "display": "아연도금"
      },
      {
        "prop_key": "flangeDiameter",
        "label": "플랜지 지름",
        "datatype": "decimal",
        "value": 17,
        "unit": "mm",
        "display": "17 mm"
      },
      {
        "prop_key": "strengthGrade",
        "label": "강도 등급",
        "datatype": "string",
        "value": "A2-70",
        "unit": null,
        "display": "A2-70"
      }
    ],
    "supplier_parts": [],
    "documents": [],
    "created_at": "2026-10-01T09:00:00+09:00",
    "created_by_review": "seed"
  }
];

/** 10.1절 시드 품목(연결 문서 없음). 호출할 때마다 새 사본을 준다. */
export function seedParts(): PartView[] {
  return structuredClone(SEED_PARTS);
}
