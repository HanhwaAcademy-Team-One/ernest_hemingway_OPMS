// 챗봇 답 문장을 그리기 좋게 줄 단위로 나눈다(KAN-110 PRD 10절). 서버가 정한 문장의 모양을 읽어 줄을 묶을 뿐이고,
// 값·판단은 건드리지 않는다. 허용 서식은 줄바꿈과 `• ` 글머리, 상세 양식의 `■ ` 섹션 제목 줄뿐이다(서버가 마크다운을 정리해 보낸다).
// 상세 양식(KAN-130 S9, docs/changes/KAN-130-S9-form.md)은 `■ 제목` 줄 아래에 항목 줄(식별자 줄, 설명 줄)이나 글머리 줄이 빈 줄 없이 이어지고
// 섹션 사이에 빈 줄이 있다. 제목 줄은 덩어리 하나(heading)로 가르고, 그 아래 줄들은 gap 없는 다음 덩어리가 되어 제목에 붙어 보인다.

/** 글머리 줄의 머리 기호(서버 코드 문장과 같다) */
export const CHAT_BULLET = '•';

/** 섹션 제목 줄의 머리 기호(서버 form.py의 SECTION_MARK와 같다) */
export const CHAT_HEADING_MARK = '■';

/** 한 덩어리: 섹션 제목이면 heading, 글머리 줄 묶음이면 bullets, 아니면 text(줄바꿈을 그대로 둔 글). gap은 앞에 빈 줄이 있었는지 */
export type ChatTextBlock =
  | { kind: 'heading'; text: string; gap: boolean }
  | { kind: 'text'; text: string; gap: boolean }
  | { kind: 'bullets'; items: string[]; gap: boolean };

const BULLET_LINE = new RegExp(`^${CHAT_BULLET}\\s+(.*)$`);
const HEADING_LINE = new RegExp(`^${CHAT_HEADING_MARK}\\s+(.*)$`);

/** 문장을 덩어리로 나눈다. 빈 줄은 다음 덩어리의 gap이 되고(연속 빈 줄도 하나), 글머리 줄이 이어지면 한 덩어리다 */
export function chatTextBlocks(answer: string): ChatTextBlock[] {
  const blocks: ChatTextBlock[] = [];
  let gap = false;
  for (const line of answer.replace(/\r\n?/g, '\n').split('\n')) {
    if (line.trim() === '') {
      gap = blocks.length > 0;
      continue;
    }
    const bullet = BULLET_LINE.exec(line.trim());
    const heading = HEADING_LINE.exec(line.trim());
    const last = blocks[blocks.length - 1];
    if (heading) {
      blocks.push({ kind: 'heading', text: heading[1] ?? '', gap });
    } else if (bullet) {
      if (last && last.kind === 'bullets' && !gap) last.items.push(bullet[1] ?? '');
      else blocks.push({ kind: 'bullets', items: [bullet[1] ?? ''], gap });
    } else if (last && last.kind === 'text' && !gap) {
      last.text += `\n${line}`;
    } else {
      blocks.push({ kind: 'text', text: line, gap });
    }
    gap = false;
  }
  return blocks;
}
