// 출처 배지. 서버가 준 sources(label·환경·검증)를 그대로 그리고, 끌 수 없다.
// source_id가 sources에 없으면(계약 위반) 숨기지 않고 '출처 불명'을 보인다.
import type { ChatSource } from '../../contract.gen';
import { Badge, type Tone } from '../../pages/ontology/common';

const KIND_TONE: Record<ChatSource['kind'], Tone> = {
  registry_state: 'proc', part_master: 'proc', ontology: 'proc', human_guide: 'neutral', system_policy: 'neutral', external_service: 'review'
};

function toneOf(s: ChatSource): Tone {
  if (s.environment !== 'production') return 'review'; // 운영 값이 아닌 출처는 눈에 띄게
  return KIND_TONE[s.kind] ?? 'neutral';
}

function titleOf(s: ChatSource): string {
  const parts = [s.label, `환경 ${s.environment}`, s.verification === 'human_reviewed' ? '사람이 검토한 안내' : '서버 값'];
  if (s.observed_at) parts.push(`조회 ${s.observed_at}`);
  return parts.join(' · ');
}

export function SourceBadges({ ids, sources }: { ids: readonly string[]; sources: readonly ChatSource[] }) {
  const unique = Array.from(new Set(ids));
  return (
    <span className="inline-flex flex-wrap gap-space-xs align-middle" data-testid="source-badges">
      {unique.map((id) => {
        const s = sources.find((x) => x.source_id === id);
        return s
          ? <Badge key={id} tone={toneOf(s)} title={titleOf(s)}>{s.label}</Badge>
          : <Badge key={id} tone="err" title={id}>출처 불명</Badge>;
      })}
    </span>
  );
}
