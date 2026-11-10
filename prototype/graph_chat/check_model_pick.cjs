// 모델 고르기 확인: 서버(/status)가 준 목록만 그리고, 고른 값을 /ask에 보내고, 답 머리에 모델 이름이 나온다
const fs = require('fs');
const { JSDOM } = require(process.argv[3]);
let html = fs.readFileSync(process.argv[2], 'utf8');
html = html.replace('<script type="module">', '<script>(async () => {').replace('</script>\n</body>', '})();</script>\n</body>');
const calls = [];
const models = [{ id: 'openai:gpt-6-luna', label: 'Luna' }, { id: 'openai:gpt-6.1-sol', label: 'Sol' }];
const answer = (model) => ({ answer: '답', model, answerable: true, route: 'site', reason: '', cypher: null, params: null, graph: null, weather: null,
  site: null, action_card: null, result_parts: [], result_refs: [], followup_parts: [], virtual_terms: [], rows: [], truncated: false, attempts: 1, seconds: 1.0 });
function page(saved) {
  return new JSDOM(html, { runScripts: 'dangerously', url: 'http://127.0.0.1:8001/', beforeParse(w) {
    if (saved !== undefined) w.localStorage.setItem('graphchat.model', saved);
    w.fetch = async (url, opts = {}) => {
      const body = opts.body ? JSON.parse(opts.body) : null;
      calls.push({ url, body });
      const json = url === '/status' ? { model: 'openai:gpt-6-luna', models, parts: 1, classes: 1, mode: 'tools' } : answer(body.model ?? 'openai:gpt-6-luna');
      return { ok: true, status: 200, json: async () => json };
    };
    w.HTMLElement.prototype.scrollIntoView = () => {};
  } });
}
const tick = () => new Promise((r) => setTimeout(r, 50));
const check = (name, ok) => { console.log(`${ok ? 'OK ' : 'BAD'} ${name}`); if (!ok) process.exitCode = 1; };
async function askOnce(dom, q) {
  const w = dom.window, d = w.document;
  d.querySelector('#message').value = q;
  d.querySelector('#message').dispatchEvent(new w.Event('input'));
  d.querySelector('#composer').dispatchEvent(new w.Event('submit', { cancelable: true }));
  await tick(); await tick();
  return calls.filter((c) => c.url === '/ask').at(-1).body;
}
(async () => {
  let dom = page(); await tick();
  let d = dom.window.document, select = d.querySelector('#model');
  check('서버 목록만 그리고 기본이 맨 앞', [...select.options].map((o) => o.textContent).join('|') === 'Luna (기본)|Sol' && !select.disabled);
  check('처음엔 기본 모델', select.value === 'openai:gpt-6-luna');
  select.value = 'openai:gpt-6.1-sol'; select.dispatchEvent(new dom.window.Event('change'));
  check('고른 모델을 보낸다', (await askOnce(dom, 'M8 볼트')).model === 'openai:gpt-6.1-sol');
  check('답 머리에 모델 이름', d.querySelector('.bot-head .meta').textContent.startsWith('Sol · '));
  dom = page('openai:gpt-6.1-sol'); await tick();
  check('다시 열면 고른 모델을 기억한다', dom.window.document.querySelector('#model').value === 'openai:gpt-6.1-sol');
  dom = page('openai:gpt-gone'); await tick();
  check('목록에 없는 기억 값은 기본으로', dom.window.document.querySelector('#model').value === 'openai:gpt-6-luna');
})();
