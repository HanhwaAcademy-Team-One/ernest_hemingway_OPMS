// 부품 상세(S-04)가 출처 문구를 서버의 origin 값으로만 고르는지, 이전 전 품목(A-09 409)을 기존 오류 표시로 보이는지 본다.
// 응답은 계약 예시(contracts/examples)를 주는 fetch 대역(fetchStub.ts)이다. 출처 판단과 409 변환은 백엔드 테스트가 본다(CR-002 D10).
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { ApiError, ClassNode, PartExport, PartView } from '../contract.gen';
import { ToastProvider } from '../components/ui';
import PartsPage from '../pages/PartsPage';
import { example, stubApi, type Reply } from './fetchStub';

const PART_NO = 'P-00000000001';
const seedPart = example<PartView>('PartView.p00000000001');
const provenanceMissing: ApiError = {
  error: {
    code: 'PROVENANCE_MISSING',
    message: '부품 출처 기록이 없습니다. 관리자가 `registry migrate parts --apply`를 실행해야 합니다',
    details: { part_no: PART_NO, command: 'registry migrate parts --apply' }
  }
};

/** A-09 응답 하나로 부품 상세 화면을 그린다. 목록(A-08)·내보내기(A-10)·클래스 트리(A-15)는 정상 응답 */
function openPart(detail: Reply) {
  stubApi([
    ['GET', /^\/parts\/[^/?]+\/export$/, [{ body: example<PartExport>('PartExport.p00000000001'), def: 'PartExport' }]],
    ['GET', /^\/parts\/[^/?]+$/, [detail]],
    ['GET', /^\/parts(\?|$)/, [{ body: { items: [], total: 0, page: 1, size: 200 }, def: 'PartPage' }]],
    ['GET', /^\/classes$/, [{ body: [example<ClassNode>('ClassNode.tree')], def: 'ClassNode[]' }]]
  ]);
  render(
    <ToastProvider>
      <MemoryRouter initialEntries={[`/parts/${PART_NO}`]}>
        <Routes>
          <Route path="/parts/:partNo" element={<PartsPage />} />
        </Routes>
      </MemoryRouter>
    </ToastProvider>
  );
}

describe('부품 상세의 출처 문구(서버 origin 값의 문구 표)', () => {
  it('origin=seed이고 연결 문서가 없으면 초기 등록 데이터', async () => {
    openPart({ body: { ...seedPart, documents: [] }, def: 'PartView' });
    expect(await screen.findByText(/초기 등록 데이터/)).toBeInTheDocument();
    expect(screen.queryByText(/연결된 문서가 없습니다/)).not.toBeInTheDocument();
  });

  it('origin=review이고 연결 문서가 없으면 연결된 문서가 없습니다', async () => {
    const reviewPart: PartView = { ...seedPart, documents: [], origin: 'review', created_by_review: '01JBX3K5Q7R8S9T0V1W2X3Y4Z5' };
    openPart({ body: reviewPart, def: 'PartView' });
    expect(await screen.findByText(/연결된 문서가 없습니다/)).toBeInTheDocument();
    expect(screen.queryByText(/초기 등록 데이터/)).not.toBeInTheDocument();
  });

  it('A-09가 409 PROVENANCE_MISSING이면 기존 오류 표시가 서버 message를 보인다', async () => {
    openPart({ status: 409, body: provenanceMissing, def: 'ApiError' });
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(provenanceMissing.error.message);
    expect(alert).toHaveTextContent('409 PROVENANCE_MISSING');
  });
});

// CR-006 5절 5: 연결 문서의 원본 내려받기 아이콘은 서버 값 source_kind가 있을 때만
describe('부품 상세 연결 문서 원본 내려받기(CR-006)', () => {
  it('source_kind가 있는 연결 문서에만 내려받기 아이콘이 있다', async () => {
    const [first] = seedPart.documents;
    if (!first) throw new Error('예시 PartView에 연결 문서가 없습니다');
    const stored = { ...first, doc_id: '01JBXB1A1B3D5F7H9K1N3Q5T7W', filename: 'stored.md', source_kind: 'text' as const };
    const legacy = { ...first, filename: 'legacy.md', source_kind: null };
    openPart({ body: { ...seedPart, documents: [stored, legacy] }, def: 'PartView' });
    expect(await screen.findByRole('button', { name: 'stored.md 원본 내려받기' })).toBeInTheDocument();
    expect(screen.getByText('legacy.md')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'legacy.md 원본 내려받기' })).not.toBeInTheDocument();
  });
});
