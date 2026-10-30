// @vitest-environment node
// 운영 빌드 번들에 가짜 API(mockServer·예시 데이터)가 들어가지 않는지 본다(PRD 9.2절, CLAUDE.md).
import { mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { build } from 'vite';
import { afterAll, expect, it } from 'vitest';
import { MOCK_MARKER } from '../api/mockServer';

const outDir = mkdtempSync(join(tmpdir(), 'registry-web-build-'));
afterAll(() => rmSync(outDir, { recursive: true, force: true }));

it('운영 빌드에 가짜 API 코드가 없다', async () => {
  await build({ mode: 'production', logLevel: 'silent', build: { outDir, emptyOutDir: true } });
  const assets = readdirSync(join(outDir, 'assets'));
  expect(assets.filter((f) => f.endsWith('.js'))).toHaveLength(1); // 가짜 API 청크가 따로 생기지도 않는다
  const js = assets.filter((f) => f.endsWith('.js')).map((f) => readFileSync(join(outDir, 'assets', f), 'utf8')).join('\n');
  for (const needle of [MOCK_MARKER, 'BOLT, HEX M8-30', 'STALE_ROUND', '가상 협력사 A']) expect(js).not.toContain(needle);
}, 180_000);
