// @vitest-environment node
// 운영 빌드 번들에 가짜 API 코드가 없는지 본다(PRD 9.2절, CLAUDE.md). 가짜 API(mockServer·예시 데이터)는 Step 10에서 지웠고,
// 화면 테스트의 fetch 대역과 계약 예시가 번들에 섞이지 않았는지도 확인한다.
// 확장 기능(제품·BOM)의 목업 데이터 productMock.ts는 남긴다(PRD 2절, D8). VITE_FEATURE_PRODUCTS=false인 운영 빌드에는 없고,
// true면 동적 import라 따로 청크가 생긴다.
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { build } from 'vite';
import { afterAll, expect, it } from 'vitest';

const outDir = mkdtempSync(join(tmpdir(), 'registry-web-build-'));
afterAll(() => rmSync(outDir, { recursive: true, force: true }));

// 제품 목업 데이터의 표식(모듈 이름·제품 이름·제조사)
const PRODUCT_MOCK = ['productMock', 'CP-2200 원심펌프', '한빛기계'];

/** 운영 모드로 빌드하고 JS 파일 이름과 내용을 돌려준다. 플래그는 Vite가 읽는 process.env로 넘긴다 */
async function buildJs(featureProducts: 'true' | 'false'): Promise<{ files: string[]; js: string }> {
  const before = process.env.VITE_FEATURE_PRODUCTS;
  process.env.VITE_FEATURE_PRODUCTS = featureProducts;
  try {
    await build({ mode: 'production', logLevel: 'silent', build: { outDir, emptyOutDir: true } });
  } finally {
    if (before === undefined) delete process.env.VITE_FEATURE_PRODUCTS;
    else process.env.VITE_FEATURE_PRODUCTS = before;
  }
  const files = readdirSync(join(outDir, 'assets')).filter((f) => f.endsWith('.js'));
  return { files, js: files.map((f) => readFileSync(join(outDir, 'assets', f), 'utf8')).join('\n') };
}

it('가짜 API 파일이 없고 제품 목업 데이터는 남아 있다', () => {
  for (const file of ['../api/mockServer.ts', '../api/fixtures.ts', '../../scripts/build-fixtures.ts', '../../scripts/build-preview.ts']) {
    expect(existsSync(join(__dirname, file))).toBe(false);
  }
  expect(existsSync(join(__dirname, '../api/productMock.ts'))).toBe(true);
});

it('운영 빌드(VITE_FEATURE_PRODUCTS=false)에 가짜 API·제품 목업 코드가 없다', async () => {
  const { files, js } = await buildJs('false');
  expect(files).toHaveLength(1); // 제품 목업 청크도 생기지 않는다
  // 가짜 API 표식, 예시 데이터(사양서 원문·협력사 이름·ULID 예시), fetch 대역, 제품 목업 데이터
  for (const needle of ['parts-registry-mock-server', 'mockServer', 'BOLT, HEX M8-30', '가상 협력사 A', '01JBX3K7Q2M4V8N6R1T5Y9W0ZC', 'stubApi', ...PRODUCT_MOCK]) {
    expect(js).not.toContain(needle);
  }
  expect(js).toContain('/api/v1'); // 실제 API를 부른다
}, 180_000);

it('VITE_FEATURE_PRODUCTS=true면 제품 목업은 동적 import로 따로 청크가 된다', async () => {
  const { files, js } = await buildJs('true');
  expect(files.filter((f) => f.startsWith('productMock-'))).toHaveLength(1);
  expect(files).toHaveLength(2);
  expect(js).toContain('한빛기계');
  expect(js).not.toContain('mockServer');
}, 180_000);
