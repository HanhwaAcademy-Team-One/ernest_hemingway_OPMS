// @vitest-environment node
// 운영 빌드 번들에 가짜 API 코드가 없는지 본다(PRD 9.2절, CLAUDE.md). 가짜 API(mockServer·예시 데이터)는 Step 10에서 지웠고,
// 화면 테스트의 fetch 대역과 계약 예시가 번들에 섞이지 않았는지도 확인한다.
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { build } from 'vite';
import { afterAll, expect, it } from 'vitest';

const outDir = mkdtempSync(join(tmpdir(), 'registry-web-build-'));
afterAll(() => rmSync(outDir, { recursive: true, force: true }));

it('가짜 API 파일이 없다', () => {
  for (const file of ['../api/mockServer.ts', '../api/fixtures.ts', '../api/productMock.ts', '../../scripts/build-fixtures.ts']) {
    expect(existsSync(join(__dirname, file))).toBe(false);
  }
});

it('운영 빌드에 가짜 API 코드가 없다', async () => {
  await build({ mode: 'production', logLevel: 'silent', build: { outDir, emptyOutDir: true } });
  const assets = readdirSync(join(outDir, 'assets'));
  expect(assets.filter((f) => f.endsWith('.js'))).toHaveLength(1);
  const js = assets.filter((f) => f.endsWith('.js')).map((f) => readFileSync(join(outDir, 'assets', f), 'utf8')).join('\n');
  // 가짜 API 표식, 예시 데이터(사양서 원문·협력사 이름·ULID 예시), fetch 대역
  for (const needle of ['parts-registry-mock-server', 'mockServer', 'BOLT, HEX M8-30', '가상 협력사 A', '01JBX3K7Q2M4V8N6R1T5Y9W0ZC', 'stubApi']) {
    expect(js).not.toContain(needle);
  }
  expect(js).toContain('/api/v1'); // 실제 API를 부른다
}, 180_000);
