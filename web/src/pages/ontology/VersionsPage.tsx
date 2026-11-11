// 온톨로지 스키마 버전 목록(CR-007 5.2절, A-29). sync로 기록된 버전의 메타데이터만 보인다. 순서·previous_version은 서버 값이다.
import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { listOntologyVersions } from '../../api/client';
import type { OntologyVersionPage } from '../../contract.gen';
import { Button, ErrorBanner, PageHeader, asError, type ShownError } from '../../components/ui';
import { TABLE_PAGE_SIZE } from '../../lib/paging';
import { Badge, dash, diffPath, shortCommit, versionPath, when } from './common';

const pageOf = (raw: string | null): number => {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 ? n : 1;
};

export default function VersionsPage() {
  const [params, setParams] = useSearchParams();
  const page = pageOf(params.get('page'));
  const [data, setData] = useState<OntologyVersionPage | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [base, setBase] = useState('');
  const [target, setTarget] = useState('');
  const navigate = useNavigate();

  useEffect(() => {
    let live = true;
    setError(null);
    listOntologyVersions({ page, size: TABLE_PAGE_SIZE }) // A-29
      .then((d) => { if (live) setData(d); })
      .catch((e: unknown) => { if (live) setError(asError(e)); });
    return () => { live = false; };
  }, [page]);

  const items = data?.items ?? [];
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;
  const go = (n: number) => setParams(n > 1 ? { page: String(n) } : {});
  // 고른 값이 지금 쪽 목록에 없어도(다른 쪽에서 골랐다) 선택 상자가 그 값을 보이게 한다. 비교는 보이는 값으로 간다(QueueFilters와 같은 방식)
  const missing = (v: string) => v !== '' && !items.some((x) => x.version === v);

  return (
    <div className="flex flex-col w-full gap-space-lg pb-space-xl">
      <PageHeader tag="ONTOLOGY" title="스키마 버전" />
      <ErrorBanner error={error} />

      <div className="bg-surface-container-lowest p-space-md rounded-panel border border-glass-edge shadow-glass flex flex-wrap items-end gap-space-md">
        <label className="flex flex-col gap-space-xs font-label-sm text-label-sm text-on-surface-variant">
          기준
          <select aria-label="기준 버전" value={base} onChange={(e) => setBase(e.target.value)}
            className="h-8 px-space-sm rounded-xl bg-surface-container-lowest border border-slate-line font-tabular-data text-label-md text-on-surface">
            <option value="">선택</option>
            {missing(base) && <option value={base}>{base}</option>}
            {items.map((v) => <option key={v.version} value={v.version}>{v.version}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-space-xs font-label-sm text-label-sm text-on-surface-variant">
          대상
          <select aria-label="대상 버전" value={target} onChange={(e) => setTarget(e.target.value)}
            className="h-8 px-space-sm rounded-xl bg-surface-container-lowest border border-slate-line font-tabular-data text-label-md text-on-surface">
            <option value="">선택</option>
            {missing(target) && <option value={target}>{target}</option>}
            {items.map((v) => <option key={v.version} value={v.version}>{v.version}</option>)}
          </select>
        </label>
        <Button variant="primary" icon="compare_arrows" disabled={!base || !target} onClick={() => navigate(diffPath(base, target))}>비교</Button>
      </div>

      <div className="flex flex-col bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="bg-panel-head text-outline uppercase font-label-md text-label-md">
                <th className="py-space-sm px-space-md font-semibold">버전</th>
                <th className="py-space-sm px-space-md font-semibold">반영 시각</th>
                <th className="py-space-sm px-space-md font-semibold">반영자</th>
                <th className="py-space-sm px-space-md font-semibold">git 커밋</th>
                <th className="py-space-sm px-space-md font-semibold">컴파일러</th>
                <th className="py-space-sm px-space-md font-semibold text-right">비교</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-container text-body-md font-body-md">
              {!data && !error && <tr><td colSpan={6} className="py-space-lg px-space-md text-center text-on-surface-variant">불러오는 중…</td></tr>}
              {data && items.length === 0 && (
                <tr><td colSpan={6} className="py-space-lg px-space-md text-center text-on-surface-variant">
                  기록된 온톨로지 버전이 없습니다. 관리자가 <code className="font-tabular-data">registry ontology sync</code>를 실행하면 생깁니다
                </td></tr>
              )}
              {items.map((v) => (
                <tr key={v.version} data-testid="version-row" className="hover:bg-slate-bg transition-colors">
                  <td className="py-space-sm px-space-md">
                    <div className="flex items-center gap-space-sm">
                      <Link to={versionPath(v.version)} className="font-tabular-data text-label-md font-semibold text-primary hover:underline">{v.version}</Link>
                      {v.current && <Badge tone="ok">현재</Badge>}
                    </div>
                  </td>
                  <td className="py-space-sm px-space-md font-tabular-data text-label-md text-on-surface-variant whitespace-nowrap">{when(v.applied_at)}</td>
                  <td className="py-space-sm px-space-md text-on-surface-variant">{dash(v.applied_by)}</td>
                  <td className="py-space-sm px-space-md">
                    <div className="flex items-center gap-space-xs">
                      <span className="font-tabular-data text-label-md text-on-surface-variant" title={v.git_commit ?? undefined}>{shortCommit(v.git_commit)}</span>
                      {v.git_dirty && <Badge tone="review">dirty</Badge>}
                    </div>
                  </td>
                  <td className="py-space-sm px-space-md font-tabular-data text-label-md text-on-surface-variant">{dash(v.compiler_version)}</td>
                  <td className="py-space-sm px-space-md text-right whitespace-nowrap">
                    {v.previous_version && (
                      <Link to={diffPath(v.previous_version, v.version)} className="font-body-sm text-body-sm text-primary hover:underline">이전과 비교</Link>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {data && (
          <div className="p-space-md flex items-center justify-between gap-space-md">
            <span className="font-label-sm text-label-sm text-outline">총 {data.total}개 · {data.page} / {pages} 쪽</span>
            <div className="flex items-center gap-space-xs">
              <Button variant="soft" icon="chevron_left" disabled={data.page <= 1} onClick={() => go(data.page - 1)}>이전</Button>
              <Button variant="soft" icon="chevron_right" disabled={data.page >= pages} onClick={() => go(data.page + 1)}>다음</Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
