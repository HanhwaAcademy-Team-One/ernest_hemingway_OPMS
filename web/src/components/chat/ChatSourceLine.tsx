// 답 전체의 출처 한 줄. 서버가 준 sources의 label을 중복 없이 작게 보인다(끌 수 없다).
// source_id가 sources에 없으면(계약 위반) 숨기지 않고 '출처 불명'을 보인다.
import type { ChatSource } from '../../contract.gen';

function titleOf(s: ChatSource): string {
  const parts = [`환경 ${s.environment}`, s.verification === 'human_reviewed' ? '사람이 검토한 안내' : '서버 값'];
  if (s.observed_at) parts.push(`조회 ${s.observed_at}`);
  return parts.join(' · ');
}

export function SourceLine({ ids, sources }: { ids: readonly string[]; sources: readonly ChatSource[] }) {
  const unique = Array.from(new Set(ids));
  if (unique.length === 0) return null;
  const items = unique.map((id) => {
    const s = sources.find((x) => x.source_id === id);
    return { label: s ? s.label : '출처 불명', title: s ? titleOf(s) : id };
  });
  // 라벨이 같은 출처(환경만 다른 경우 등)도 한 번만 보인다
  const shown = items.filter((it, i) => items.findIndex((x) => x.label === it.label) === i);
  return (
    <p className="font-label-sm text-label-sm text-outline break-words" data-testid="chat-sources">
      출처: {shown.map((it, i) => (
        <span key={it.label} title={it.title}>{i > 0 && ' · '}{it.label}</span>
      ))}
    </p>
  );
}
