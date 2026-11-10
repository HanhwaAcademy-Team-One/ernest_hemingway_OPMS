// 파일 첨부 → 업로드 카드 → 버튼 경로 확인. fetch는 가짜다
const fs = require('fs');
const { JSDOM } = require(process.argv[3]);
let html = fs.readFileSync(process.argv[2], 'utf8');
html = html.replace('<script type="module">', '<script>(async () => {').replace('</script>\n</body>', '})();</script>\n</body>');
const calls = [];
const card = { action: 'upload', label: '업로드', review_no: null, file: '<img src=x onerror=alert(1)>.md', size: 5, review_round: null, class: null,
  allowed_actions: [], approve_blockers: [], changes: ['올립니다'], reasons: [], needs: [], request: [{ method: 'POST', path: '/documents', body: { file: 'a.md' } }], card_id: 'U1' };
const dom = new JSDOM(html, { runScripts: 'dangerously', url: 'http://127.0.0.1:8001/', beforeParse(w) {
  w.fetch = async (url, opts = {}) => {
    calls.push({ url, body: opts.body });
    const json = url === '/status' ? { model: 'openai:x', parts: 1, classes: 1, mode: 'tools' }
      : url === '/upload-card' ? { answer: '업로드 확인 카드입니다.', answerable: true, route: 'site_action', reason: '', cypher: null, params: null, graph: null,
          weather: null, site: null, action_card: card, result_parts: [], result_refs: [], followup_parts: [], virtual_terms: [], rows: [], truncated: false, attempts: 0, seconds: 0 }
      : url === '/execute' ? { ok: true, text: 'doc-0009을 올렸고 아직 처리 중입니다.', action: 'upload', review_no: 'doc-0009', view: { status: 'processing' },
          pending: true, recheck: '/upload-status/D1', result_parts: [], result_refs: ['doc-0009'] }
      : { ok: true, text: 'doc-0009을 올렸고 처리가 끝났습니다(검토 번호 rv-0009).', action: 'upload', review_no: 'rv-0009', view: { status: 'in_review' },
          pending: false, recheck: null, result_parts: [], result_refs: ['rv-0009'] };
    return { ok: true, status: 200, json: async () => json };
  };
} });
const w = dom.window, d = w.document;
const tick = () => new Promise((r) => setTimeout(r, 50));
const check = (name, ok) => { console.log(`${ok ? 'OK ' : 'BAD'} ${name}`); if (!ok) process.exitCode = 1; };
(async () => {
  await tick();
  const input = d.querySelector('#file');
  const file = new w.File(['hello'], 'a.md', { type: 'text/markdown' });
  Object.defineProperty(input, 'files', { value: [file], configurable: true });
  input.dispatchEvent(new w.Event('change'));
  await tick(); await tick();
  const sent = calls.find((c) => c.url === '/upload-card');
  check('파일을 붙이면 업로드 카드만 요청한다(사이트로 보내지 않음)', !!sent && sent.body instanceof w.FormData && !calls.some((c) => c.url === '/execute'));
  const box = d.querySelector('.action-card');
  check('카드가 그려지고 파일 이름은 글자로만 나온다', !!box && !box.querySelector('img') && box.textContent.includes('<img'));
  d.querySelector('#reviewer').value = '';
  const go = box.querySelector('.action-row .btn');
  go.click(); await tick(); await tick();
  const exec = calls.find((c) => c.url === '/execute');
  check('업로드는 검토자 이름 없이 실행된다', !!exec && JSON.parse(exec.body).card_id === 'U1');
  const again = [...box.querySelectorAll('.btn')].find((b) => b.textContent === '결과 다시 확인');
  check('처리 중이면 결과 다시 확인 버튼이 생긴다', !!again);
  again.click(); await tick(); await tick();
  check('다시 확인은 서버가 준 주소로 묻는다', calls.some((c) => c.url === '/upload-status/D1'));
  check('끝난 결과가 카드에 나온다', box.querySelector('.action-result').textContent.includes('rv-0009') && box.classList.contains('done'));
})();
