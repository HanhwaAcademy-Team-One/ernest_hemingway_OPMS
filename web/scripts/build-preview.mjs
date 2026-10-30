// 미리보기용 단일 HTML 만들기: MemoryRouter로 빌드한 뒤 CSS와 JS를 한 파일에 넣는다.
import { build } from 'vite';
import { readFileSync, readdirSync, writeFileSync, mkdirSync } from 'node:fs';

process.env.VITE_ROUTER = 'memory';
await build({ build: { outDir: 'dist-preview', emptyOutDir: true }, logLevel: 'warn' });
const dir = 'dist-preview/assets';
const files = readdirSync(dir);
const css = readFileSync(`${dir}/${files.find((f) => f.endsWith('.css'))}`, 'utf8');
const js = readFileSync(`${dir}/${files.find((f) => f.endsWith('.js'))}`, 'utf8').replace(/<\/script/gi, '<\\/script');
const fonts = [
  'https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap',
  'https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:opsz,wght,FILL,GRAD@20..48,100..700,0..1,-50..200'
].map((href) => `<link rel="stylesheet" href="${href}">`).join('\n');
mkdirSync('preview', { recursive: true });
writeFileSync('preview/react-mockup.html', `<title>K-PLM 제품 등록 목업</title>
${fonts}
<style>${css}
body { background: #f8f9ff; color: #0b1c30; font-family: Inter, "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", sans-serif; font-size: 13px; line-height: 18px; -webkit-font-smoothing: antialiased; }
</style>
<div id="root"></div>
<script type="module">${js}</script>
`);
console.log('preview/react-mockup.html', Math.round((css.length + js.length) / 1024), 'KB');
