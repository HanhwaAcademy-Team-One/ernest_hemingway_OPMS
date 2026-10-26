// 미리보기용 단일 HTML 만들기: MemoryRouter로 빌드한 뒤 CSS와 JS를 한 파일에 넣는다.
import { build } from 'vite';
import { readFileSync, readdirSync, writeFileSync, mkdirSync } from 'node:fs';

process.env.VITE_ROUTER = 'memory';
await build({ build: { outDir: 'dist-preview', emptyOutDir: true }, logLevel: 'warn' });
const dir = 'dist-preview/assets';
const files = readdirSync(dir);
const css = readFileSync(`${dir}/${files.find((f) => f.endsWith('.css'))}`, 'utf8');
const js = readFileSync(`${dir}/${files.find((f) => f.endsWith('.js'))}`, 'utf8').replace(/<\/script/gi, '<\\/script');
mkdirSync('preview', { recursive: true });
writeFileSync('preview/react-mockup.html',
  `<title>제품 등록 React 목업</title>\n<style>${css}</style>\n<div id="root"></div>\n<script type="module">${js}</script>\n`);
console.log('preview/react-mockup.html', Math.round((css.length + js.length) / 1024), 'KB');
