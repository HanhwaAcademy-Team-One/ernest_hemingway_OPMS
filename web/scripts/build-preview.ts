// 미리보기용 단일 HTML 만들기: MemoryRouter + 가짜 API로 빌드한 뒤 CSS와 JS를 한 파일에 넣는다.
// 실행: pnpm build:preview (Node 24의 TypeScript 타입 제거로 바로 돈다)
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { build } from 'vite';

process.env.VITE_ROUTER = 'memory';
process.env.VITE_PREVIEW_BUNDLE = 'true'; // 이 빌드만 가짜 API를 넣는다(vite.config.ts의 __MOCK_ENABLED__)
// 단일 파일이어야 하므로 가짜 API의 동적 import 청크도 진입 청크에 넣는다
await build({
  build: { outDir: 'dist-preview', emptyOutDir: true, rollupOptions: { output: { inlineDynamicImports: true } } },
  logLevel: 'warn'
});
const dir = 'dist-preview/assets';
const files = readdirSync(dir);
const read = (ext: string) => {
  const name = files.find((f) => f.endsWith(ext));
  if (!name) throw new Error(`${dir}에 ${ext} 파일이 없습니다`);
  return readFileSync(`${dir}/${name}`, 'utf8');
};
const css = read('.css');
const js = read('.js').replace(/<\/script/gi, '<\\/script');
const fonts = [
  'https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap',
  'https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:opsz,wght,FILL,GRAD@20..48,100..700,0..1,-50..200'
].map((href) => `<link rel="stylesheet" href="${href}">`).join('\n');
mkdirSync('preview', { recursive: true });
writeFileSync('preview/react-mockup.html', `<title>K-PLM 부품 등록 목업</title>
${fonts}
<style>${css}
body { background: #f8f9ff; color: #0b1c30; font-family: Inter, "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", sans-serif; font-size: 13px; line-height: 18px; -webkit-font-smoothing: antialiased; }
</style>
<div id="root"></div>
<script type="module">${js}</script>
`);
console.log('preview/react-mockup.html', Math.round((css.length + js.length) / 1024), 'KB');
