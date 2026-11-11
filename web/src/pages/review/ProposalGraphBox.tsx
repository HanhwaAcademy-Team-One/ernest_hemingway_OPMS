// 검토 화면 제안 카드의 관계 그래프(KAN-133). A-34를 읽어 제안 상세 화면과 같은 그래프를 보인다.
// 노드를 고르면 연결된 노드만 강조한다. 자세한 내용은 카드의 '상세보기'로 간다. 읽기에 실패해도 검토 작업은 막지 않는다.
import { useCallback, useEffect, useState } from 'react';
import { getProposalGraph } from '../../api/client';
import type { OntologyProposalView, ProposalGraphView } from '../../contract.gen';
import { Button, ErrorBanner, asError, type ShownError } from '../../components/ui';
import ProposalGraph from '../ontology/proposals/ProposalGraph';

interface Props {
  proposalId: string;
  /** 상태가 바뀌면 다시 읽는다(서버가 계산한 그래프의 상태·판단이 달라진다) */
  status: OntologyProposalView['status'];
}

export default function ProposalGraphBox({ proposalId, status }: Props) {
  const [view, setView] = useState<ProposalGraphView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const ctl = new AbortController();
    setError(null);
    getProposalGraph(proposalId, ctl.signal) // A-34
      .then((next) => {
        if (ctl.signal.aborted) return;
        setView(next);
        setSelectedId((prev) => (prev && next.nodes.some((n) => n.id === prev) ? prev : null));
      })
      .catch((e: unknown) => { if (!ctl.signal.aborted) setError(asError(e)); });
    return () => ctl.abort();
  }, [proposalId, status, attempt]);

  const onSelect = useCallback((id: string) => setSelectedId(id), []);

  return (
    <div role="group" aria-label="제안 관계 그래프 영역" className="flex flex-col gap-space-sm min-w-0">
      <ErrorBanner error={error} />
      {error && <div><Button variant="soft" icon="refresh" onClick={() => setAttempt((n) => n + 1)}>다시 시도</Button></div>}
      {!view && !error && <p className="font-body-sm text-body-sm text-on-surface-variant">그래프를 불러오는 중…</p>}
      {view && <ProposalGraph view={view} selectedId={selectedId} onSelect={onSelect} />}
    </div>
  );
}
