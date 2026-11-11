// 챗봇의 "○○ 보여줘" 이동(KAN-130 S11): 이동 대상 화면(ChatScreen) 11종 모두 경로를 만들고, 그 경로가 실제 라우트에 닿으며,
// useChatGo가 그 주소로 이동한다. 서버는 URL 문자열을 주지 않고 화면 종류와 id만 준다(웹이 경로를 만든다).
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { act, render } from '@testing-library/react';
import { MemoryRouter, matchPath, useLocation } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import type { ChatLinkTarget } from '../contract.gen';
import { useChatGo, type ChatGo } from '../components/chat/useChatGo';
import { chatTargetPath } from '../lib/paths';

type Screen = ChatLinkTarget['screen'];

/** 화면 → 대표 대상, 만들어져야 할 주소. Record라 계약의 ChatScreen이 늘면 typecheck가 여기서 잡는다 */
const SCREENS: Record<Screen, { target: ChatLinkTarget; path: string; question: string }> = {
  upload: { target: { screen: 'upload', id: null, query: null }, path: '/upload', question: '메인 페이지 보여줘' },
  documents: { target: { screen: 'documents', id: null, query: null }, path: '/documents', question: '처리 현황 보여줘' },
  review_queue: { target: { screen: 'review_queue', id: null, query: null }, path: '/review', question: '검토 대기 보여줘' },
  review: { target: { screen: 'review', id: '01JBX3K7Q2M4V8N6R1T5Y9W0ZC', query: null }, path: '/review/01JBX3K7Q2M4V8N6R1T5Y9W0ZC', question: 'rv-0003 보여줘' },
  document_split: { target: { screen: 'document_split', id: '01JC1A4K5N7Q9S1V3X5Z7B9D1F', query: null }, path: '/documents/01JC1A4K5N7Q9S1V3X5Z7B9D1F/split', question: 'doc-0010 분할 확인 보여줘' },
  parts: { target: { screen: 'parts', id: null, query: null }, path: '/parts', question: '등록 부품 보여줘' },
  part: { target: { screen: 'part', id: 'P-00000000004', query: null }, path: '/parts/P-00000000004', question: 'P-00000000004 보여줘' },
  ontology_versions: { target: { screen: 'ontology_versions', id: null, query: null }, path: '/ontology/versions', question: '스키마 버전 목록 보여줘' },
  ontology_version: { target: { screen: 'ontology_version', id: '0.4.0', query: null }, path: '/ontology/versions/0.4.0', question: '스키마 구조 보여줘' },
  ontology_proposals: { target: { screen: 'ontology_proposals', id: null, query: null }, path: '/ontology/proposals', question: '제안 목록 보여줘' },
  ontology_proposal: { target: { screen: 'ontology_proposal', id: '01JBX8W0A2C4E6G8J0M2P4S6VK', query: null }, path: '/ontology/proposals/01JBX8W0A2C4E6G8J0M2P4S6VK', question: '제안 상세 보여줘' }
};

/** App.tsx의 <Route path="..."> 목록(와일드카드 제외) */
function appRoutes(): string[] {
  const app = readFileSync(join(__dirname, '../App.tsx'), 'utf8');
  return [...app.matchAll(/<Route path="([^"]+)"/g)].map((m) => m[1] as string).filter((p) => p !== '*');
}

describe('챗봇 이동 대상 화면 11종(KAN-130 S11)', () => {
  it('11종이 모두 점검표에 있다', () => {
    expect(Object.keys(SCREENS)).toHaveLength(11);
  });

  for (const [name, { target, path, question }] of Object.entries(SCREENS)) {
    it(`${name}: "${question}" → ${path}`, () => {
      expect(chatTargetPath(target)).toBe(path);
    });
  }

  it('만든 경로마다 App.tsx의 실제 라우트가 있다(와일드카드로 떨어지지 않는다)', () => {
    const routes = appRoutes();
    for (const [name, { path }] of Object.entries(SCREENS)) {
      expect(routes.some((r) => matchPath({ path: r, end: true }, path) !== null), `${name}: ${path}`).toBe(true);
    }
  });

  it('상세 화면 id가 비면 그 목록 화면으로 간다(실제 라우트가 있는 목록)', () => {
    const routes = appRoutes();
    for (const screen of ['review', 'document_split', 'part', 'ontology_version', 'ontology_proposal'] as const) {
      const path = chatTargetPath({ screen, id: null, query: null });
      expect(routes.some((r) => matchPath({ path: r, end: true }, path) !== null), `${screen}: ${path}`).toBe(true);
    }
  });

  it('조건이 걸린 목록 화면은 허용 표의 키만 주소에 싣는다', () => {
    expect(chatTargetPath({ screen: 'parts', id: null, query: { class: 'HexBolt' } })).toBe('/parts?class=HexBolt');
    expect(chatTargetPath({ screen: 'ontology_proposals', id: null, query: { status: 'draft' } })).toBe('/ontology/proposals?status=draft');
    expect(chatTargetPath({ screen: 'documents', id: null, query: { status: 'failed' } })).toBe('/documents?status=failed');
    expect(chatTargetPath({ screen: 'review_queue', id: null, query: { group: 'blocked' } })).toBe('/documents?view=queue&group=blocked');
    // 조건을 읽지 않는 화면(스키마 버전 목록)과 모르는 키는 버려진다. 버전 상세는 tab만 읽는다(KAN-130 S14: 스키마 탭으로 바로 열기)
    expect(chatTargetPath({ screen: 'ontology_versions', id: null, query: { page: '2' } })).toBe('/ontology/versions');
    expect(chatTargetPath({ screen: 'ontology_version', id: '0.4.0', query: { tab: 'schema' } })).toBe('/ontology/versions/0.4.0?tab=schema');
    expect(chatTargetPath({ screen: 'ontology_version', id: '0.4.0', query: { page: '2' } })).toBe('/ontology/versions/0.4.0');
    expect(chatTargetPath({ screen: 'parts', id: null, query: { sort: 'name' } })).toBe('/parts');
  });

  it('useChatGo가 화면마다 그 주소로 이동한다', () => {
    let chat: ChatGo | null = null;
    let where = '';
    function Probe() {
      chat = useChatGo();
      const { pathname, search } = useLocation();
      where = pathname + search;
      return null;
    }
    vi.spyOn(window, 'confirm').mockReturnValue(true); // 검토 화면(/review/)을 떠날 때의 확인(GUARDED_PREFIX)은 승인한다
    render(<MemoryRouter initialEntries={['/documents']}><Probe /></MemoryRouter>);
    for (const [name, { target, path }] of Object.entries(SCREENS)) {
      act(() => { expect((chat as ChatGo | null)?.go(target), name).toBe(true); });
      expect(where, name).toBe(path);
    }
  });
});
