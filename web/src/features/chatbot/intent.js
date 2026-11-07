// 검색 UI에서 사용하는 순수 함수. 값의 검증·정규화는 기존 서버가 수행한다.
export function flatten(nodes, parents = []) {
  const output = [];
  for (const node of nodes) {
    const path = [...parents, node.label];
    output.push({ ...node, path });
    output.push(...flatten(node.children || [], path));
  }
  return output;
}

export function classMatches(question, classIndex) {
  const condensed = question.replace(/\s+/g, '').toLowerCase();
  return classIndex.filter((node) =>
    condensed.includes(node.label.replace(/\s+/g, '').toLowerCase()) ||
    question.toLowerCase().includes(node.code.toLowerCase())
  ).sort((a, b) => b.label.length - a.label.length);
}

export function navigationAnswer(question) {
  const routes = [
    { words: /검토|승인|반려/, label: '검토 대기', path: '/review' },
    { words: /업로드|파일 올리기/, label: '문서 업로드', path: '/upload' },
    { words: /처리 현황|처리 상태|진행 상황/, label: '처리 현황', path: '/documents' },
    { words: /스키마|온톨로지 버전/, label: '스키마 버전', path: '/ontology/versions' },
    { words: /부품 목록|등록된 부품/, label: '등록 부품', path: '/parts' }
  ];
  if (!/어디|방법|화면|페이지|사이트|이동|사용법/.test(question)) return null;
  const chosen = routes.find((route) => route.words.test(question));
  return chosen ? `${chosen.label} 화면에서 확인할 수 있습니다. 이동 주소: ${chosen.path}` :
    '주요 화면: /upload(업로드), /documents(처리 현황), /review(검토 대기), /parts(부품 목록)';
}

// 조건값의 해석과 정규화는 A-22 서버가 수행한다. 화면은 필드 라벨·옵션을 이용해 요청 모양만 만든다.
export function extractCriteria(question, fields) {
  const lower = question.toLowerCase();
  const positions = [];
  for (const field of fields) {
    const aliases = [field.label, field.prop_key].filter(Boolean);
    let matched = null;
    for (const alias of aliases) {
      const index = lower.indexOf(alias.toLowerCase());
      if (index >= 0 && (!matched || index < matched.index)) matched = { index, length: alias.length };
    }
    if (matched) positions.push({ field, ...matched });
  }
  positions.sort((a, b) => a.index - b.index);
  const result = new Map();
  for (let i = 0; i < positions.length; i += 1) {
    const current = positions[i];
    const end = positions[i + 1]?.index ?? question.length;
    const tail = question.slice(current.index + current.length, end).replace(/^[\s:=]*(?:은|는|이|가)?\s*/, '');
    const option = [...(current.field.options || [])].sort((a, b) =>
      Math.max(b.code.length, b.label.length) - Math.max(a.code.length, a.label.length)
    ).find((item) => [item.code, item.label].some((s) => s && tail.toLowerCase().includes(s.toLowerCase())));
    const token = option?.code || tail.match(/[A-Za-z0-9.+-]+(?:\s*(?:mm|cm))?/i)?.[0]?.trim();
    if (token) result.set(current.field.prop_key, { kind: 'equals', prop_key: current.field.prop_key, value: token });
  }
  // 개념형 옵션은 속성 라벨을 생략해도 인식한다. 가능한 값 목록은 서버 A-23이 준다.
  for (const field of fields) {
    if (result.has(field.prop_key) || field.datatype !== 'concept') continue;
    const option = [...(field.options || [])].sort((a, b) => b.code.length - a.code.length)
      .find((item) => [item.code, item.label].some((s) => s && lower.includes(s.toLowerCase())));
    if (option) result.set(field.prop_key, { kind: 'equals', prop_key: field.prop_key, value: option.code });
  }
  return [...result.values()];
}

