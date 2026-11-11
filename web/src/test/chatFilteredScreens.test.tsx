// 챗봇 이동(KAN-130): "보여줘"는 질문 조건이 걸린 화면으로 바로 이동한다. chatTargetPath가 만든 주소로 목록 화면을 열면
// 화면이 주소의 쿼리를 읽어 첫 요청부터 그 조건으로 서버에 묻고(거르기는 서버), 필터 표시가 그 조건을 보인다.
// 화면이 판단하지 않는다: 여기서는 주소 → 요청·필터 표시만 본다.
import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { ChatLinkTarget, ClassNode, DocumentPage, OntologyProposalPage, PartPage } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import { chatTargetPath } from '../lib/paths';
import PartsPage from '../pages/PartsPage';
import ProposalsPage from '../pages/ontology/proposals/ProposalsPage';
import StatusPage from '../pages/StatusPage';
import { example, stubApi, type Call } from './fetchStub';

const target = (screen: ChatLinkTarget['screen'], query: Record<string, string>): ChatLinkTarget => ({ screen, id: null, query });
const gets = (calls: Call[], prefix: string) => calls.filter((c) => c.method === 'GET' && c.path.startsWith(prefix)).map((c) => c.path);

describe('챗봇 링크 주소로 연 목록 화면이 조건을 건다(KAN-130)', () => {
  it('등록 부품 목록: class와 q가 첫 요청에 실리고 검색어 칸에 보인다', async () => {
    const url = chatTargetPath(target('parts', { class: 'Bolt', q: 'M8' }));
    expect(url).toBe('/parts?class=Bolt&q=M8');
    const calls = stubApi([
      ['GET', /^\/classes$/, [{ body: [example<ClassNode>('ClassNode.tree')], def: 'ClassNode[]' }]],
      ['GET', /^\/parts(\?|$)/, [{ body: { items: [], total: 0, page: 1, size: 200 } satisfies PartPage, def: 'PartPage' }]]
    ]);
    render(
      <ToastProvider>
        <MemoryRouter initialEntries={[url]}>
          <Routes><Route path="/parts" element={<PartsPage />} /></Routes>
        </MemoryRouter>
      </ToastProvider>
    );
    await waitFor(() => expect(gets(calls, '/parts?').length).toBeGreaterThan(0));
    const request = new URL(gets(calls, '/parts?')[0] as string, 'http://x').searchParams;
    expect([request.get('class'), request.get('q')]).toEqual(['Bolt', 'M8']);
    expect(screen.getByLabelText('부품 검색')).toHaveValue('M8');
  });

  it('온톨로지 제안 목록: status가 첫 요청에 실리고 그 상태 칩이 눌린 채로 보인다', async () => {
    const url = chatTargetPath(target('ontology_proposals', { status: 'accepted' }));
    expect(url).toBe('/ontology/proposals?status=accepted');
    const calls = stubApi([['GET', /^\/ontology-proposals(\?.*)?$/, [{ body: example<OntologyProposalPage>('OntologyProposalPage.default'), def: 'OntologyProposalPage' }]]]);
    render(
      <MemoryRouter initialEntries={[url]}>
        <Routes><Route path="/ontology/proposals" element={<ProposalsPage />} /></Routes>
      </MemoryRouter>
    );
    await screen.findAllByTestId('proposal-row');
    expect(calls[0]?.path).toBe('/ontology-proposals?status=accepted&page=1&size=25');
    expect(screen.getByRole('button', { name: '등록 승인' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: '전체' })).toHaveAttribute('aria-pressed', 'false');
  });

  it('처리 현황: status가 첫 요청에 실리고 그 상태 선택지가 골라진 채로 보인다', async () => {
    const url = chatTargetPath(target('documents', { status: 'failed' }));
    expect(url).toBe('/documents?status=failed');
    const empty: DocumentPage = { items: [], total: 0, page: 1, size: 200 };
    const calls = stubApi([['GET', /^\/documents\?/, [{ body: empty, def: 'DocumentPage' }]]]);
    render(<MemoryRouter initialEntries={[url]}><StatusPage /></MemoryRouter>);
    await waitFor(() => expect(gets(calls, '/documents?status=failed').length).toBeGreaterThan(0));
    expect(gets(calls, '/documents?status=failed')[0]).toBe('/documents?status=failed&page=1&size=25');
    expect(within(screen.getByRole('group', { name: '상태' })).getByRole('radio', { name: '실패' })).toBeChecked();
  });

  it('허용되지 않는 값이 섞인 서버 query는 걸러진 주소로 열려 화면에 알 수 없는 조건이 걸리지 않는다', async () => {
    const url = chatTargetPath(target('ontology_proposals', { status: 'applied', evil: 'x' }));
    expect(url).toBe('/ontology/proposals');
    const calls = stubApi([['GET', /^\/ontology-proposals(\?.*)?$/, [{ body: example<OntologyProposalPage>('OntologyProposalPage.default'), def: 'OntologyProposalPage' }]]]);
    render(
      <MemoryRouter initialEntries={[url]}>
        <Routes><Route path="/ontology/proposals" element={<ProposalsPage />} /></Routes>
      </MemoryRouter>
    );
    await screen.findAllByTestId('proposal-row');
    expect(calls[0]?.path).toBe('/ontology-proposals?page=1&size=25');
  });
});
