// 확인 카드 버튼 경로 확인: index.html을 jsdom에 올리고 fetch를 가짜로 바꾼다
const fs = require('fs');
const { JSDOM } = require(process.argv[3]);
let html = fs.readFileSync(process.argv[2], 'utf8');
// jsdom은 모듈 스크립트를 돌리지 않아 일반 스크립트 + async 함수로 감싼다(top-level await 때문)
html = html.replace('<script type="module">', '<script>(async () => {').replace('</script>\n</body>', '})();</script>\n</body>');
const calls = [];
const card = { action: 'reject', label: '반려', review_no: 'rv-0005', file: 'spec_05.xlsx', review_round: 1, class: '육각볼트',
  allowed_actions: ['approve', 'reject'], approve_blockers: [], changes: ['반려 사유를 골라 주세요'], reasons: [], needs: ['reject_reason'],
  request: [{ method: 'POST', path: '/drafts/X/reject', body: { review_round: 1 } }], card_id: 'C1',
  reject_reasons: { NOT_PART: '부품 문서가 아님', OTHER: '기타' } };
const ask = { answer: 'rv-0005 반려 확인 카드입니다.', answerable: true, route: 'site_action', reason: '', cypher: null, params: { tool: 'reject', args: { review: 'rv-0005' } },
  graph: null, weather: null, site: null, action_card: card, result_parts: [], result_refs: ['rv-0005'], followup_parts: [], virtual_terms: [], rows: [],
  truncated: false, attempts: 1, seconds: 1.0 };
const dom = new JSDOM(html, { runScripts: 'dangerously', url: 'http://127.0.0.1:8001/', beforeParse(w) {
  w.fetch = async (url, opts = {}) => {
    calls.push({ url, body: opts.body ? JSON.parse(opts.body) : null });
    const json = url === '/status' ? { model: 'openai:x', parts: 1, classes: 1, mode: 'tools' }
      : url === '/ask' ? ask
      : { ok: true, text: 'rv-0005을 반려했습니다.', action: 'reject', review_no: 'rv-0005', view: { status: 'done', action_id: 'A1' }, result_parts: [], result_refs: ['rv-0005'] };
    return { ok: true, status: 200, json: async () => json };
  };
  w.HTMLElement.prototype.scrollIntoView = () => {};
} });
const w = dom.window, d = w.document;
const tick = () => new Promise((r) => setTimeout(r, 50));
const check = (name, ok) => { console.log(`${ok ? 'OK ' : 'BAD'} ${name}`); if (!ok) process.exitCode = 1; };
(async () => {
  await tick();
  d.querySelector('#message').value = 'rv-0005 반려해줘';
  d.querySelector('#message').dispatchEvent(new w.Event('input'));
  d.querySelector('#composer').dispatchEvent(new w.Event('submit', { cancelable: true }));
  await tick(); await tick();
  const box = d.querySelector('.action-card');
  check('카드가 그려진다', !!box);
  const [go, cancel] = box.querySelectorAll('.action-row .btn');
  const select = box.querySelector('select');
  check('사유를 고르기 전에는 실행 버튼이 꺼져 있다', go.disabled === true);
  select.value = 'NOT_PART'; select.dispatchEvent(new w.Event('change'));
  check('사유를 고르면 켜진다', go.disabled === false);
  d.querySelector('#reviewer').value = '';
  go.click(); await tick();
  check('검토자 이름이 없으면 실행하지 않는다', !calls.some((c) => c.url === '/execute') && d.querySelector('#reviewer').classList.contains('missing'));
  d.querySelector('#reviewer').value = '김검토'; d.querySelector('#reviewer').dispatchEvent(new w.Event('input'));
  go.click(); await tick(); await tick();
  const exec = calls.find((c) => c.url === '/execute');
  check('실행 요청은 카드 번호·검토자·사유만 보낸다', !!exec && JSON.stringify(Object.keys(exec.body).sort()) === JSON.stringify(['card_id', 'reject_reason', 'reviewer'])
    && exec.body.card_id === 'C1' && exec.body.reviewer === '김검토' && exec.body.reject_reason === 'NOT_PART');
  check('결과 문장이 카드에 나온다', box.querySelector('.action-result').textContent === 'rv-0005을 반려했습니다.');
  check('실행 뒤 버튼이 꺼진다', go.disabled && cancel.disabled && box.classList.contains('done'));
  check('실행 결과가 앞 대화에 들어간다', d.querySelector('#counter').textContent.startsWith('앞 대화 2턴'));
  go.click(); await tick();
  check('다시 눌러도 두 번 보내지 않는다', calls.filter((c) => c.url === '/execute').length === 1);
})();
