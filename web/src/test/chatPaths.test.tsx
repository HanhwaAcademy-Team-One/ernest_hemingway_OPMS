// 챗봇 링크 대상 → 화면 경로(KAN-110 PRD 10절). screen 11종 × id 유무, 인코딩, 잘못된 조합의 안전한 대체, 기존 경로 함수 재사용.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { versionPath as ontologyVersionPath } from '../pages/ontology/common';
import { proposalPath as ontologyProposalPath } from '../pages/ontology/proposals/proposalText';
import type { ChatLinkTarget } from '../contract.gen';
import { chatTargetPath, partPath, proposalPath, reviewPath, splitPath, versionPath } from '../lib/paths';

type Screen = ChatLinkTarget['screen'];
const t = (screen: Screen, id: string | null = null): ChatLinkTarget => ({ screen, id, query: null });

describe('chatTargetPath', () => {
  it('목록 화면은 id가 없다', () => {
    expect(chatTargetPath(t('upload'))).toBe('/upload');
    expect(chatTargetPath(t('review_queue'))).toBe('/review');
    expect(chatTargetPath(t('documents'))).toBe('/documents');
    expect(chatTargetPath(t('parts'))).toBe('/parts');
    expect(chatTargetPath(t('ontology_versions'))).toBe('/ontology/versions');
    expect(chatTargetPath(t('ontology_proposals'))).toBe('/ontology/proposals');
  });

  it('목록 화면에 id가 와도 무시한다', () => {
    for (const s of ['upload', 'review_queue', 'documents', 'parts', 'ontology_versions', 'ontology_proposals'] as const) {
      expect(chatTargetPath(t(s, 'X1'))).toBe(chatTargetPath(t(s)));
    }
  });

  it('상세 화면은 id를 경로 조각으로 인코딩해 붙인다', () => {
    expect(chatTargetPath(t('review', '01JBX3K7Q2M4V8N6R1T5Y9W0ZC'))).toBe('/review/01JBX3K7Q2M4V8N6R1T5Y9W0ZC');
    expect(chatTargetPath(t('document_split', '01JDOC'))).toBe('/documents/01JDOC/split');
    expect(chatTargetPath(t('part', 'P-00000000001'))).toBe('/parts/P-00000000001');
    expect(chatTargetPath(t('part', 'B-10/2#3?x'))).toBe('/parts/B-10%2F2%233%3Fx');
    expect(chatTargetPath(t('ontology_version', 'v 2026.11'))).toBe('/ontology/versions/v%202026.11');
    expect(chatTargetPath(t('ontology_proposal', '01JPROP'))).toBe('/ontology/proposals/01JPROP');
  });

  it('상세 화면인데 id가 없거나 비었으면 그 목록으로 간다', () => {
    const cases: [Screen, string][] = [
      ['review', '/review'], ['document_split', '/documents'], ['part', '/parts'],
      ['ontology_version', '/ontology/versions'], ['ontology_proposal', '/ontology/proposals']
    ];
    for (const [screen, list] of cases) {
      expect(chatTargetPath(t(screen))).toBe(list);
      expect(chatTargetPath(t(screen, ''))).toBe(list);
      expect(chatTargetPath(t(screen, '   '))).toBe(list);
    }
  });

  it('알 수 없는 화면(서버가 더 새로울 때)은 검토 대기 목록으로 간다', () => {
    expect(chatTargetPath({ screen: 'brand_new' as Screen, id: 'x', query: null })).toBe('/review');
  });

  it('외부 주소나 경로를 닮은 id도 경로 조각으로만 쓴다', () => {
    expect(chatTargetPath(t('review', 'https://evil.example/x'))).toBe('/review/https%3A%2F%2Fevil.example%2Fx');
    expect(chatTargetPath(t('part', '../../etc'))).toBe('/parts/..%2F..%2Fetc');
  });
});

describe('경로 함수는 한 곳에 정의된다', () => {
  it('versionPath·proposalPath는 온톨로지 화면의 것을 그대로 다시 내보낸다', () => {
    expect(versionPath).toBe(ontologyVersionPath);
    expect(proposalPath).toBe(ontologyProposalPath);
    expect(partPath('P 1')).toBe('/parts/P%201');
    expect(reviewPath('r/1')).toBe('/review/r%2F1');
    expect(splitPath('d1')).toBe('/documents/d1/split');
  });

  it('라우트 정의(App.tsx)에 있는 경로 모양과 맞는다', () => {
    const app = readFileSync(join(__dirname, '../App.tsx'), 'utf8');
    for (const route of ['/upload', '/review', '/review/:reviewId', '/documents', '/documents/:docId/split', '/parts', '/parts/:partNo',
      '/ontology/versions', '/ontology/versions/:version', '/ontology/proposals', '/ontology/proposals/:proposalId']) {
      expect(app).toContain(`path="${route}"`);
    }
  });
});
