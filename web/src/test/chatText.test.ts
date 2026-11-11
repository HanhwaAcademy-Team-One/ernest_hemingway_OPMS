// 챗봇 답 문장 나누기(lib/chatText): 첫 줄 결론, 빈 줄, `• ` 글머리 줄, 이동 버튼 안내 줄을 덩어리로 가른다.
import { describe, expect, it } from 'vitest';
import { chatTextBlocks } from '../lib/chatText';

describe('chatTextBlocks', () => {
  it('결론 · 글머리 · 버튼 안내를 덩어리로 가른다', () => {
    const text = '현재 검토 대기는 9건이에요.\n\n• 승인 가능 5건\n• 조치 필요 4건\n• 목록: rv-0001, rv-0002 외 7건\n\n자세한 내용은 아래 버튼으로 볼 수 있어요.';
    expect(chatTextBlocks(text)).toEqual([
      { kind: 'text', text: '현재 검토 대기는 9건이에요.', gap: false },
      { kind: 'bullets', items: ['승인 가능 5건', '조치 필요 4건', '목록: rv-0001, rv-0002 외 7건'], gap: true },
      { kind: 'text', text: '자세한 내용은 아래 버튼으로 볼 수 있어요.', gap: true }
    ]);
  });

  it('빈 줄이 없는 연속 줄은 한 글 덩어리로 두고 줄바꿈을 지킨다', () => {
    expect(chatTextBlocks('조건에 맞는 결과가 없어요.\n품번이 없어요.\n\n다시 물어봐 주세요.')).toEqual([
      { kind: 'text', text: '조건에 맞는 결과가 없어요.\n품번이 없어요.', gap: false },
      { kind: 'text', text: '다시 물어봐 주세요.', gap: true }
    ]);
  });

  it('빈 줄이 여러 개여도 간격은 하나이고, 앞뒤 빈 줄은 무시한다', () => {
    expect(chatTextBlocks('\n\n첫 줄\n\n\n\n둘째 줄\n\n')).toEqual([
      { kind: 'text', text: '첫 줄', gap: false },
      { kind: 'text', text: '둘째 줄', gap: true }
    ]);
  });

  it('\\r\\n도 줄바꿈으로 읽고, 글머리 바로 뒤에 글이 이어지면 새 덩어리다', () => {
    expect(chatTextBlocks('결론이에요.\r\n• 하나\r\n• 둘')).toEqual([
      { kind: 'text', text: '결론이에요.', gap: false },
      { kind: 'bullets', items: ['하나', '둘'], gap: false }
    ]);
    expect(chatTextBlocks('• 하나\n마지막 줄')).toEqual([
      { kind: 'bullets', items: ['하나'], gap: false },
      { kind: 'text', text: '마지막 줄', gap: false }
    ]);
  });

  it('글머리가 없거나 빈 문장이면 단순하다. 마크업은 해석하지 않고 글 그대로 둔다', () => {
    expect(chatTextBlocks('')).toEqual([]);
    expect(chatTextBlocks('<b>굵게</b>')).toEqual([{ kind: 'text', text: '<b>굵게</b>', gap: false }]);
    expect(chatTextBlocks('•붙은 글머리')).toEqual([{ kind: 'text', text: '•붙은 글머리', gap: false }]); // `• ` 꼴이 아니면 글이다
  });
});
