// 웹 화면 링크 확인: 답 아래에 서버가 준 링크만 그리고, http(s)가 아닌 주소는 버리고, 이름은 글자로만 넣는다
const fs = require('fs');
const { JSDOM } = require(process.argv[3]);
let html = fs.readFileSync(process.argv[2], 'utf8');
html = html.replace('<script type="module">', '<script>(async () => {').replace('</script>\n</body>', '})();</script>\n</body>');
const ask = { answer: '답', model: 'm', answerable: true, route: 'site_guide', reason: '', cypher: null, params: { items: ['upload.how'] }, graph: null, weather: null, site: null, guide: { items: ['upload.how'], pages: ['upload'] },
  action_card: null, result_parts: [], result_refs: [], followup_parts: [], virtual_terms: [], rows: [], truncated: false, attempts: 1, seconds: 1,
  links: [{ label: 'rv-0003 검토 화면', href: 'http://127.0.0.1:5173/review/01ABC' }, { label: '<b>나쁜</b>', href: 'javascript:alert(1)' },
          { label: '<img src=x>', href: 'http://127.0.0.1:5173/parts/P-1' }] };
const dom = new JSDOM(html, { runScripts: 'dangerously', url: 'http://127.0.0.1:8001/', beforeParse(w) {
  w.fetch = async (url) => ({ ok: true, status: 200, json: async () => (url === '/status' ? { model: 'm', models: [], parts: 1, classes: 1, mode: 'tools' } : ask) });
  w.HTMLElement.prototype.scrollIntoView = () => {};
} });
const w = dom.window, d = w.document;
const tick = () => new Promise((r) => setTimeout(r, 50));
const check = (name, ok) => { console.log(`${ok ? 'OK ' : 'BAD'} ${name}`); if (!ok) process.exitCode = 1; };
(async () => {
  await tick();
  d.querySelector('#message').value = 'rv-0003 보여줘';
  d.querySelector('#message').dispatchEvent(new w.Event('input'));
  d.querySelector('#composer').dispatchEvent(new w.Event('submit', { cancelable: true }));
  await tick(); await tick();
  const links = [...d.querySelectorAll('.msg-bot .links a')];
  check('서버 링크를 답 아래에 그린다', links.length === 2 && links[0].getAttribute('href') === 'http://127.0.0.1:5173/review/01ABC');
  check('javascript: 주소는 버린다', !links.some((a) => a.getAttribute('href').startsWith('javascript')));
  check('이름은 글자로만 넣는다', links[1].textContent.startsWith('<img src=x>') && !d.querySelector('.links img'));
  check('새 탭으로 열고 opener를 넘기지 않는다', links.every((a) => a.target === '_blank' && a.rel.includes('noopener')));
  const badges = [...d.querySelectorAll('.msg-bot .badge')].map((b) => b.textContent);
  check('사이트 안내 배지를 그린다', badges.includes('사이트 안내'));
  check('사이트 안내에는 0행 배지를 붙이지 않는다', !badges.some((b) => /행/.test(b)));
})();
