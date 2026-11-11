// 앱 전체(App + Layout)를 그리는 테스트용 도우미. 메뉴 숫자(A-11·A-15)는 계약 예시로, 업로드 창의 협력사 목록(A-14)은 빈 목록으로,
// 처리 현황 검토 대기 보기의 목록(A-21, KAN-114)과 첫 화면 대시보드(A-39~A-41·A-29·A-31, KAN-128)는 계약 예시로 대역이 준다.
// jsdom에는 matchMedia가 없어 데스크톱 폭(모바일 질의 false)으로 대신한다.
import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import App from '../App';
import { example, stubApi, type Call } from './fetchStub';

export function renderApp(path: string): Call[] {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
  const calls = stubApi([
    ['GET', /^\/documents/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'DocumentPage' }]],
    ['GET', /^\/classes$/, [{ body: [example('ClassNode.tree')], def: 'ClassNode[]' }]],
    ['GET', /^\/suppliers$/, [{ body: [], def: 'SupplierView[]' }]],
    ['GET', /^\/review-queue/, [{ body: example('ReviewQueuePage.example'), def: 'ReviewQueuePage' }]],
    ['GET', /^\/stats\/status-counts$/, [{ body: example('StatusCountsView.default'), def: 'StatusCountsView' }]],
    ['GET', /^\/stats\/reject-reasons/, [{ body: example('RejectReasonStatsView.all'), def: 'RejectReasonStatsView' }]],
    ['GET', /^\/stats\/agent$/, [{ body: example('AgentStatsView.default'), def: 'AgentStatsView' }]],
    ['GET', /^\/ontology\/versions$/, [{ body: example('OntologyVersionPage.two_versions'), def: 'OntologyVersionPage' }]],
    ['GET', /^\/ontology\/versions\/[^/]+\/schema$/, [{ body: example('OntologySchemaView.small'), def: 'OntologySchemaView' }]]
  ]);
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>
  );
  return calls;
}
