// 공용 검토자 이름 칸(CR-010 J9): 저장값으로 채우고, 바꾸면 저장하고, 저장소가 예외를 던져도 동작하고, 비면 요청을 막는다.
// 검토 화면에 상수 이름('검토자')이 남지 않았는지도 소스로 본다.
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import schema from '../../../contracts/registry_api.schema.json';
import ReviewerNameField from '../components/ReviewerNameField';
import { REVIEWER_MAX_LEN, REVIEWER_STORAGE_KEY, readReviewerName, saveReviewerName, useReviewerName } from '../lib/reviewerName';

/** 이름 칸 + 요청 단추. 단추는 require()가 이름을 주면 그 이름을 기록한다 */
function Harness({ sent }: { sent: string[] }) {
  const reviewer = useReviewerName();
  const [, rerender] = useState(0);
  return (
    <div>
      <ReviewerNameField reviewer={reviewer} />
      <button type="button" onClick={() => { const n = reviewer.require(); if (n) sent.push(n); rerender((x) => x + 1); }}>보내기</button>
    </div>
  );
}

const field = () => screen.getByLabelText(/검토자 이름/);

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.removeItem(REVIEWER_STORAGE_KEY);
});

describe('검토자 이름 칸', () => {
  it('저장값으로 채우고, 바꾸면 저장하고, 지우면 저장값도 지운다', async () => {
    const user = userEvent.setup();
    localStorage.setItem(REVIEWER_STORAGE_KEY, 'kim');
    render(<Harness sent={[]} />);
    expect(field()).toHaveValue('kim');
    await user.clear(field());
    expect(localStorage.getItem(REVIEWER_STORAGE_KEY)).toBeNull();
    await user.type(field(), '이영희');
    expect(localStorage.getItem(REVIEWER_STORAGE_KEY)).toBe('이영희');
    expect(readReviewerName()).toBe('이영희');
  });

  it('공백뿐인 저장값은 없는 것으로 본다', () => {
    localStorage.setItem(REVIEWER_STORAGE_KEY, '   ');
    expect(readReviewerName()).toBeNull();
  });

  it('비면 요청을 막고 문장을 보이며 칸에 초점을 준다. 채우면 앞뒤 공백을 뺀 이름을 준다', async () => {
    const user = userEvent.setup();
    const sent: string[] = [];
    render(<Harness sent={sent} />);
    await user.click(screen.getByRole('button', { name: '보내기' }));
    expect(sent).toEqual([]);
    expect(screen.getByRole('alert')).toHaveTextContent('검토자 이름을 입력해야 요청할 수 있습니다');
    expect(field()).toHaveFocus();
    expect(field()).toHaveAttribute('aria-invalid', 'true');
    await user.type(field(), ' 박 검토 ');
    expect(screen.queryByRole('alert')).toBeNull();
    await user.click(screen.getByRole('button', { name: '보내기' }));
    expect(sent).toEqual(['박 검토']);
  });

  it('저장소 읽기·쓰기가 예외를 던져도 칸은 동작하고 요청에 입력값을 쓴다', async () => {
    const user = userEvent.setup();
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('SecurityError'); });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('QuotaExceededError'); });
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => { throw new Error('SecurityError'); });
    expect(readReviewerName()).toBeNull();
    expect(() => saveReviewerName('kim')).not.toThrow();
    const sent: string[] = [];
    render(<Harness sent={sent} />);
    expect(field()).toHaveValue('');
    await user.type(field(), 'kim');
    await user.clear(field());
    await user.type(field(), 'lee');
    await user.click(screen.getByRole('button', { name: '보내기' }));
    expect(sent).toEqual(['lee']);
  });

  it('글자 상한은 계약 Reviewer의 maxLength와 같고 칸의 maxLength다', () => {
    const defs = schema.$defs as Record<string, { properties?: Record<string, { maxLength?: number; minLength?: number }> }>;
    for (const model of ['ApplyIn', 'ApproveIn', 'RejectIn', 'SetClassIn', 'RecheckIn', 'DraftEditsIn', 'ProposalRequestIn', 'ProposalDecisionIn']) {
      expect(defs[model]?.properties?.reviewer?.maxLength, model).toBe(REVIEWER_MAX_LEN);
      expect(defs[model]?.properties?.reviewer?.minLength, model).toBe(1);
    }
    render(<Harness sent={[]} />);
    expect(field()).toHaveAttribute('maxLength', String(REVIEWER_MAX_LEN));
  });
});

/** src 아래 운영 코드(.ts·.tsx, 테스트·생성물 제외) */
function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === 'test' ? [] : sources(path);
    return /\.tsx?$/.test(name) && name !== 'contract.gen.ts' ? [path] : [];
  });
}

describe('상수 검토자 이름 제거(J9)', () => {
  const root = join(__dirname, '..');
  it('운영 코드에 REVIEWER 상수와 요청용 고정 이름이 없다', () => {
    const offenders = sources(root).filter((path) => {
      const text = readFileSync(path, 'utf8');
      return /\bREVIEWER\b/.test(text) || /reviewer:\s*['"`]/.test(text) || /['"`]검토자['"`]/.test(text);
    }).map((p) => relative(root, p));
    expect(offenders).toEqual([]);
  });

  it('검토 화면은 공용 이름 칸과 훅을 쓴다', () => {
    const page = readFileSync(join(root, 'pages/ReviewPage.tsx'), 'utf8');
    expect(page).toContain('useReviewerName()');
    expect(page).toContain('<ReviewerNameField');
    const panel = readFileSync(join(root, 'pages/ontology/proposals/DecisionPanel.tsx'), 'utf8');
    expect(panel).toContain('useReviewerName()');
    expect(panel).toContain('<ReviewerNameField');
  });
});
