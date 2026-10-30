// 가짜 API 예시 데이터(src/api/fixtures.ts) 생성. 실행: pnpm build:fixtures (Node 24의 TypeScript 타입 제거로 바로 돈다)
// - data/gold/*.json: 예시 파일 목록(이름·크기·협력사)과 사양서별 검토 화면 예시 선택
// - data/seed·ontology: scripts/export_web_fixtures.py가 계약 모델로 검증해 내보낸 협력사·시드 품목·클래스 트리
// - contracts/examples: 검토 payload(생성된 파일이 import한다)
// 이 스크립트와 가짜 API는 Step 10에서 데모 백엔드로 대체되며 함께 지운다.
import { spawnSync } from 'node:child_process';
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';

const ROOT = resolve(import.meta.dirname, '../..');
const OUT = join(ROOT, 'web/src/api/fixtures.ts');

type TemplateName = 'spec03' | 'spec05' | 'spec06' | 'spec07';

interface Checkpoints {
  map_class?: { class_code: string | null };
  dedupe?: { via: string }[];
  allowed_actions?: string[];
}

interface Gold {
  source: string;
  inputs: { supplier: string | null };
  /** 묶음(parse·llm·normalize·dedupe) → 체크포인트 이름 → 기대값 */
  checkpoints: Record<string, Checkpoints>;
}

/** 첫 검토 화면의 모양으로 예시를 고른다: 클래스 없음 → spec07, 추출 전(승인 불가) → spec06, 문서 협력사 품번 연결 → spec05. */
function templateOf(gold: Gold): TemplateName {
  const cp: Checkpoints = Object.assign({}, ...Object.values(gold.checkpoints));
  if (cp.map_class?.class_code === null) return 'spec07';
  if (!cp.allowed_actions?.includes('approve')) return 'spec06';
  if (cp.dedupe?.[0]?.via === 'supplier_part_no') return 'spec05';
  return 'spec03';
}

function exportSeed(): { suppliers: unknown; parts: unknown; class_tree: unknown } {
  const run = spawnSync('uv', ['run', '--quiet', 'python', 'scripts/export_web_fixtures.py'], { cwd: ROOT, encoding: 'buffer' });
  if (run.error) throw run.error;
  if (run.status !== 0) throw new Error(`export_web_fixtures.py 실패(${run.status}):\n${run.stderr.toString('utf8')}`);
  return JSON.parse(run.stdout.toString('utf8'));
}

const goldDir = join(ROOT, 'data/gold');
const golds: Gold[] = readdirSync(goldDir)
  .filter((f) => f.endsWith('.json') && !f.endsWith('.llm.json'))
  .sort()
  .map((f) => JSON.parse(readFileSync(join(goldDir, f), 'utf8')) as Gold);
const samples = golds.map((g) => [g.source, statSync(join(ROOT, 'data/specs', g.source)).size, g.inputs.supplier]);
const templates = Object.fromEntries(golds.map((g) => [g.source.split('_').slice(0, 2).join('_'), templateOf(g)]));
const seed = exportSeed();
const json = (value: unknown) => JSON.stringify(value, null, 2);
const rows = (items: unknown[]) => `[\n${items.map((item) => `  ${JSON.stringify(item)}`).join(',\n')}\n]`;

const body = `// 생성물: pnpm build:fixtures (web/scripts/build-fixtures.ts). 직접 고치지 않는다.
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
const TEMPLATE_BY_SPEC: Record<string, TemplateName> = ${json(templates)};

/** 업로드한 파일 이름의 spec_NN으로 예시를 고른다. gold에 없는 이름은 spec_03 예시. */
export function pickTemplate(filename: string): TemplateName {
  const spec = /spec_\\d+/i.exec(filename)?.[0].toLowerCase();
  return (spec && TEMPLATE_BY_SPEC[spec]) || 'spec03';
}

/** [파일 이름, 크기(바이트), 협력사] — data/specs의 실제 파일과 gold의 inputs */
export const SAMPLE_FILES: [string, number, string | null][] = ${rows(samples)};

export const SUPPLIERS: SupplierView[] = ${json(seed.suppliers)};

export const CLASS_TREE: ClassNode = ${json(seed.class_tree)};

const SEED_PARTS: PartView[] = ${json(seed.parts)};

/** 10.1절 시드 품목(연결 문서 없음). 호출할 때마다 새 사본을 준다. */
export function seedParts(): PartView[] {
  return structuredClone(SEED_PARTS);
}
`;

writeFileSync(OUT, body);
console.log(`${OUT}: 예시 파일 ${samples.length}건, 시드 품목 ${(seed.parts as unknown[]).length}건`);
