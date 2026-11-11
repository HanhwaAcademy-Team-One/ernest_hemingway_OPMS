// 스키마 버전 상세의 처음 탭(KAN-130 S14): 챗봇의 "스키마 구조 보여줘"는 /ontology/versions/{버전}?tab=schema로 이동하고
// 화면은 주소의 tab을 처음 여는 탭으로 읽는다(없거나 모르는 값이면 지금까지처럼 요약). 화면이 판단하지 않는다: 주소 → 탭만 본다.
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { ChatLinkTarget, OntologySchemaView, OntologyVersionView } from '../contract.gen';
import { useChatGo, type ChatGo } from '../components/chat/useChatGo';
import { chatTargetPath } from '../lib/paths';
import VersionPage from '../pages/ontology/VersionPage';
import { VERSION_TAB_LABELS, versionTabOf } from '../pages/ontology/common';
import { example, stubApi, type Call } from './fetchStub';

const version = () => example<OntologyVersionView>('OntologyVersionView.v0_4_0');
const schema = () => example<OntologySchemaView>('OntologySchemaView.small');

function Where() {
  const { pathname, search } = useLocation();
  return <output data-testid="where">{pathname + search}</output>;
}

function renderAt(url: string): Call[] {
  const calls = stubApi([
    ['GET', /^\/ontology\/versions\/[^/]+\/schema$/, [{ body: schema(), def: 'OntologySchemaView' }]],
    ['GET', /^\/ontology\/versions\/[^/]+$/, [{ body: version(), def: 'OntologyVersionView' }]]
  ]);
  render(
    <MemoryRouter initialEntries={[url]}>
      <Routes><Route path="/ontology/versions/:version" element={<><VersionPage /><Where /></>} /></Routes>
    </MemoryRouter>
  );
  return calls;
}

const schemaCalls = (calls: Call[]) => calls.filter((c) => /\/schema$/.test(c.path));
const target = (query: Record<string, string> | null): ChatLinkTarget => ({ screen: 'ontology_version', id: '0.4.0', query });

describe('versionTabOf: 주소의 tab 값 → 탭', () => {
  it('화면에 있는 탭의 값만 받고 나머지는 요약이다', () => {
    expect(Object.keys(VERSION_TAB_LABELS)).toEqual(['summary', 'schema']);
    expect(versionTabOf('schema')).toBe('schema');
    expect(versionTabOf('summary')).toBe('summary');
    for (const bad of [null, '', 'Schema', 'rules', 'toString', '__proto__', 'constructor']) expect(versionTabOf(bad), String(bad)).toBe('summary');
  });
});

describe('VersionPage 처음 탭', () => {
  it('tab 없이 열면 요약 탭이고 스키마를 부르지 않는다(지금까지의 동작)', async () => {
    const calls = renderAt('/ontology/versions/0.4.0');
    expect(await screen.findByRole('tab', { name: '요약' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: '스키마' })).toHaveAttribute('aria-selected', 'false');
    expect(schemaCalls(calls)).toHaveLength(0);
  });

  it('?tab=schema로 열면 스키마 탭에서 시작하고 스키마를 한 번 부른다', async () => {
    const calls = renderAt('/ontology/versions/0.4.0?tab=schema');
    expect(await screen.findByRole('tab', { name: '스키마' })).toHaveAttribute('aria-selected', 'true');
    await screen.findAllByTestId('class-row');
    expect(schemaCalls(calls).map((c) => c.path)).toEqual(['/ontology/versions/0.4.0/schema']);
  });

  it('모르는 tab 값이면 요약으로 열린다', async () => {
    const calls = renderAt('/ontology/versions/0.4.0?tab=rules');
    expect(await screen.findByRole('tab', { name: '요약' })).toHaveAttribute('aria-selected', 'true');
    expect(schemaCalls(calls)).toHaveLength(0);
  });

  it('탭을 바꾸면 주소도 맞춘다(요약은 tab을 지운다)', async () => {
    renderAt('/ontology/versions/0.4.0');
    await userEvent.click(await screen.findByRole('tab', { name: '스키마' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/ontology/versions/0.4.0?tab=schema'));
    await userEvent.click(screen.getByRole('tab', { name: '요약' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/ontology/versions/0.4.0'));
  });
});

describe('챗봇 링크 → 스키마 탭', () => {
  it('chatTargetPath는 허용 표의 tab만 상세 주소에 싣는다', () => {
    expect(chatTargetPath(target({ tab: 'schema' }))).toBe('/ontology/versions/0.4.0?tab=schema');
    expect(chatTargetPath(target({ tab: 'summary' }))).toBe('/ontology/versions/0.4.0?tab=summary');
    expect(chatTargetPath(target({ tab: 'rules' }))).toBe('/ontology/versions/0.4.0'); // 화면에 없는 탭은 버린다
    expect(chatTargetPath(target({ tab: 'schema', evil: '1' }))).toBe('/ontology/versions/0.4.0?tab=schema'); // 모르는 키만 버린다
    expect(chatTargetPath(target({ evil: '1' }))).toBe('/ontology/versions/0.4.0');
    expect(chatTargetPath(target(null))).toBe('/ontology/versions/0.4.0');
    expect(chatTargetPath({ screen: 'ontology_version', id: 'v 1.0', query: { tab: 'schema' } })).toBe('/ontology/versions/v%201.0?tab=schema');
  });

  it('다른 상세 화면은 query를 붙이지 않는다', () => {
    expect(chatTargetPath({ screen: 'part', id: 'P-1', query: { tab: 'schema' } })).toBe('/parts/P-1');
    expect(chatTargetPath({ screen: 'ontology_proposal', id: 'X1', query: { status: 'draft' } })).toBe('/ontology/proposals/X1');
  });

  it('챗봇이 만든 주소로 열면 스키마 탭이 바로 보인다', async () => {
    const url = chatTargetPath(target({ tab: 'schema' }));
    renderAt(url);
    expect(await screen.findByRole('tab', { name: '스키마' })).toHaveAttribute('aria-selected', 'true');
    await screen.findAllByTestId('class-row');
  });

  it('useChatGo가 스키마 탭이 걸린 주소로 이동한다(이동 버튼과 자동 이동이 같은 함수를 쓴다)', () => {
    let chat: ChatGo | null = null;
    let where = '';
    function Probe() {
      chat = useChatGo();
      const { pathname, search } = useLocation();
      where = pathname + search;
      return null;
    }
    render(<MemoryRouter initialEntries={['/documents']}><Probe /></MemoryRouter>);
    act(() => { expect((chat as ChatGo | null)?.go(target({ tab: 'schema' }))).toBe(true); });
    expect(where).toBe('/ontology/versions/0.4.0?tab=schema');
    act(() => { expect((chat as ChatGo | null)?.go(target(null))).toBe(true); });
    expect(where).toBe('/ontology/versions/0.4.0'); // 버전 상세를 보여 달라는 질문은 쿼리 없이(요약)
  });
});
