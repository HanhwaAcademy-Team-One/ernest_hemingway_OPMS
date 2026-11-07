// 읽기 전용 시제품: 계약 변경 없이 기존 /api/v1 조회 API만 호출한다.
// 사용자 입력은 실행 명령이 아니라 검색/안내 데이터다. 등록·승인·동적 Cypher는 수행하지 않는다.
const API = '/api/v1';
const feed = document.querySelector('#feed');
const form = document.querySelector('#composer');
const input = document.querySelector('#message');
const send = document.querySelector('#send');
const serverState = document.querySelector('#server-state');

let classTree = [];
let classIndex = [];
let busy = false;

async function readApi(path, options = {}) {
  const response = await fetch(API + path, {
    ...options,
    headers: options.body ? { 'Content-Type': 'application/json' } : undefined
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const message = payload?.error?.message || `서버 요청 실패 (${response.status})`;
    throw new Error(message);
  }
  return payload;
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function addTurn(role, text, parts = []) {
  const turn = element('article', `turn ${role}`);
  turn.append(element('div', 'sender', role === 'user' ? '나' : 'OPMS 도우미'));
  turn.append(element('div', 'bubble', text));
  if (parts.length) {
    const items = element('div', 'results');
    for (const part of parts) {
      const link = element('a', 'result');
      link.href = `/parts/${encodeURIComponent(part.part_no)}`;
      link.append(element('strong', '', `${part.part_no} · ${part.label}`));
      const desc = [part.class_label, ...(part.path_labels || [])].filter(Boolean);
      const unique = [...new Set(desc)];
      link.append(element('small', '', unique.join(' / ')));
      if (Array.isArray(part.matched) && part.matched.length) {
        const conditions = part.matched.map((m) =>
          `${m.prop_key}: ${m.display ?? '값 없음'} (${m.hit === true ? '일치' : m.hit === false ? '불일치' : '확인 불가'})`
        );
        link.append(element('small', '', conditions.join(' · ')));
      }
      items.append(link);
    }
    turn.append(items);
  }
  feed.append(turn);
  feed.scrollTop = feed.scrollHeight;
}

function flatten(nodes, parents = []) {
  const output = [];
  for (const node of nodes) {
    const path = [...parents, node.label];
    output.push({ ...node, path });
    output.push(...flatten(node.children || [], path));
  }
  return output;
}

function classMatches(question) {
  const condensed = question.replace(/\s+/g, '').toLowerCase();
  return classIndex.filter((node) =>
    condensed.includes(node.label.replace(/\s+/g, '').toLowerCase()) ||
    question.toLowerCase().includes(node.code.toLowerCase())
  ).sort((a, b) => b.label.length - a.label.length);
}

function navigationAnswer(question) {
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
function extractCriteria(question, fields) {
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

async function answerQuestion(question) {
  const nav = navigationAnswer(question);
  if (nav) {
    addTurn('assistant', nav);
    return;
  }
  if (!classTree.length) {
    addTurn('assistant', '서버에서 클래스 정보를 읽지 못했습니다. FastAPI를 실행하고 다시 시도해 주세요.');
    return;
  }

  const partNumber = question.match(/\b(?:P-\d{11}|B-\d+)\b/i)?.[0];
  if (partNumber) {
    const part = await readApi(`/parts/${encodeURIComponent(partNumber)}`);
    const values = (part.values || []).map((v) => `${v.label}: ${v.display ?? v.value ?? '-'}`);
    addTurn('assistant', `${part.part_no} 조회 결과\n클래스: ${part.path_labels?.join(' → ') || part.class_label}\n${values.join('\n') || '표시 가능한 속성이 없습니다.'}`);
    return;
  }

  const matches = classMatches(question);
  const current = matches[0];
  if (/계층|구조|상위|하위|클래스|분류/.test(question) && !/찾아|검색|조회/.test(question)) {
    if (!current) {
      addTurn('assistant', `현재 온톨로지 클래스: ${classIndex.map((node) => node.label).join(', ')}\n\n클래스 이름을 포함해 다시 질문해 주세요.`);
    } else {
      const children = (current.children || []).map((node) => node.label);
      addTurn('assistant', `${current.label}의 클래스 경로\n${current.path.join(' → ')}\n하위 클래스: ${children.length ? children.join(', ') : '없음'}\n\n이 정보는 서버의 클래스 트리 API에서 조회했습니다.`);
    }
    return;
  }
  if (!current && !/부품|제품|찾|검색|조회/.test(question)) {
    addTurn('assistant', '지금은 부품 검색·클래스 계층·사이트 위치 안내를 지원합니다. 예: “육각볼트 나사 규격 M8 길이 30 찾아줘”');
    return;
  }

  const scope = current || classTree[0];
  if (!scope) {
    addTurn('assistant', '검색 가능한 클래스가 없습니다.');
    return;
  }
  const fields = await readApi(`/classes/${encodeURIComponent(scope.code)}/search-properties`);
  const criteria = extractCriteria(question, fields);
  if (criteria.length) {
    const result = await readApi('/parts/search', {
      method: 'POST',
      body: JSON.stringify({ class_code: scope.code, criteria, mode: 'all', size: 5 })
    });
    const descriptions = result.criteria.map((c) => c.display);
    const summary = `${scope.label} 속성 검색 결과: ${result.total}건\n적용 조건: ${descriptions.join(' · ')}\n${result.total > result.items.length ? '처음 5건만 표시합니다.' : ''}`;
    addTurn('assistant', summary, result.items);
  } else if (current) {
    const params = new URLSearchParams({ class: scope.code, size: '5' });
    const result = await readApi(`/parts?${params.toString()}`);
    addTurn('assistant', `${scope.label}에 속한 등록 부품: ${result.total}건\n${result.total > result.items.length ? '처음 5건을 표시합니다.' : ''}\n정확한 검색은 “나사 규격 M8 길이 30”처럼 속성 라벨과 값을 함께 입력해 주세요.`, result.items);
  } else {
    addTurn('assistant', '검색할 클래스나 속성 조건을 더 알려 주세요. 예: “육각볼트 찾아줘”, “육각볼트 나사 규격 M8 길이 30”');
  }
}

async function submit(question) {
  const text = question.trim();
  if (!text || busy) return;
  busy = true;
  input.disabled = true;
  send.disabled = true;
  addTurn('user', text);
  try {
    await answerQuestion(text);
  } catch (error) {
    addTurn('assistant', `조회할 수 없습니다: ${error instanceof Error ? error.message : '알 수 없는 오류'}\n기존 OPMS API의 상태와 입력 조건을 확인해 주세요.`);
  } finally {
    busy = false;
    input.disabled = false;
    send.disabled = false;
    input.value = '';
    input.focus();
  }
}

form.addEventListener('submit', (event) => {
  event.preventDefault();
  void submit(input.value);
});
document.querySelectorAll('[data-prompt]').forEach((button) => {
  button.addEventListener('click', () => void submit(button.dataset.prompt || ''));
});

addTurn('assistant', '안녕하세요! 기존 OPMS에 등록된 부품을 조회하는 실험용 도우미입니다.\n\n왼쪽 질문 예시를 눌러 시작해 보세요. 이 버전에서는 실제 LLM을 호출하지 않습니다.');
try {
  const classes = await readApi('/classes');
  classTree = classes;
  classIndex = flatten(classes);
  serverState.textContent = `서버 연결됨 · 클래스 ${classIndex.length}개`;
  serverState.dataset.state = 'ok';
} catch {
  serverState.textContent = 'API 서버 연결 필요';
  serverState.dataset.state = 'error';
}
