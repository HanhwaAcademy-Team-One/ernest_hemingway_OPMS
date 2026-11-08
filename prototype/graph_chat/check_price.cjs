// 가상 가격 화면 확인: 답은 평소처럼 보이고, 토글을 켰을 때만 가상 범위·경고를 표시한다
const fs = require('fs');
const { JSDOM } = require(process.argv[3]);
let html = fs.readFileSync(process.argv[2], 'utf8');
html = html.replace('<script type="module">', '<script>(async () => {').replace('</script>\n</body>', '})();</script>\n</body>');
const ask = {
  answer: 'P-00000000001의 협력사 2곳을 비교했습니다.',
  model: 'm', answerable: true, route: 'purchase_compare', reason: '협력사별 가격과 납기를 비교한다.',
  cypher: 'MATCH (p:Part {part_no: $part_no}) RETURN p', params: { part_no: 'P-00000000001', price_preference: null },
  graph: null, weather: null, site: null, guide: null, action_card: null,
  result_parts: ['P-00000000001'], result_refs: [], followup_parts: [], virtual_terms: [],
  virtual_scope: 'all', virtual_notice: '이 답의 가격 이력과 비교 결과는 실험용 가상 데이터입니다. 실제 견적이나 구매 판단에 사용할 수 없습니다.',
  rows: [
    { 품번: 'P-00000000001', 협력사: '세림정공', '최신 단가(원)': 885, '최근 변동률(%)': -1.7, '납기(일)': 5 },
    { 품번: 'P-00000000001', 협력사: '한빛볼트', '최신 단가(원)': 910, '최근 변동률(%)': 3.4, '납기(일)': 3 },
  ],
  truncated: false, attempts: 1, seconds: 1, links: [],
};
const dom = new JSDOM(html, { runScripts: 'dangerously', url: 'http://127.0.0.1:8001/', beforeParse(w) {
  w.fetch = async (url) => ({ ok: true, status: 200, json: async () => (url === '/status' ? { model: 'm', models: [], parts: 1, classes: 1, mode: 'tools' } : ask) });
  w.HTMLElement.prototype.scrollIntoView = () => {};
} });
const w = dom.window, d = w.document;
const tick = () => new Promise((resolve) => setTimeout(resolve, 50));
const check = (name, ok) => { console.log(`${ok ? 'OK ' : 'BAD'} ${name}`); if (!ok) process.exitCode = 1; };
(async () => {
  await tick();
  d.querySelector('#message').value = 'P-00000000001 가격과 납기를 비교해줘';
  d.querySelector('#message').dispatchEvent(new w.Event('input'));
  d.querySelector('#composer').dispatchEvent(new w.Event('submit', { cancelable: true }));
  await tick(); await tick();
  const card = d.querySelector('.msg-bot');
  const badges = [...card.querySelectorAll('.badge')].map((node) => node.textContent);
  const virtualBadge = [...card.querySelectorAll('.badge')].find((node) => node.textContent === '가상 데이터 포함');
  const notice = card.querySelector('.notice.vonly');
  check('구매 비교 고정 쿼리 배지를 그린다', badges.includes('고정 쿼리 · 구매 비교'));
  check('답 문장은 가상 데이터라고 말하지 않는다', !card.querySelector('.answer').textContent.includes('가상'));
  check('토글을 끄면 가상 배지와 경고를 숨긴다', virtualBadge.classList.contains('vonly') && w.getComputedStyle(virtualBadge).display === 'none' && w.getComputedStyle(notice).display === 'none');
  check('비교 결과 표를 그린다', card.querySelector('table')?.textContent.includes('885'));
  check('고정 쿼리 입력값을 보여 준다', card.textContent.includes('고정 쿼리와 입력값') && card.textContent.includes('입력값만 LLM이 골랐습니다'));
  check('가격 도구의 쿼리는 미검증 표시를 하지 않는다', !card.querySelector('pre.unverified'));
  const toggle = d.querySelector('#show-virtual');
  toggle.checked = true;
  toggle.dispatchEvent(new w.Event('change'));
  check('토글을 켜면 결과 전체를 가상 범위로 표시한다', d.body.classList.contains('show-virtual') && card.classList.contains('virtual-scope'));
  check('토글을 켜면 배지와 구매 경고가 보인다', w.getComputedStyle(virtualBadge).display !== 'none' && w.getComputedStyle(notice).display !== 'none' && notice.textContent.includes('실제 견적이나 구매 판단에 사용할 수 없습니다'));
})();
