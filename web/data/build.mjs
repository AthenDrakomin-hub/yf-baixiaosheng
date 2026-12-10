// YF 百晓生 · 快照数据构建
//
//   cd web && node data/build.mjs
//
// 作用：把每份 day-YYYY-MM-DD.json（契约信封原文，可直接给真实产出替换）
// 包成同名 .js，形如 `window.YF_DATA["2026-12-10"] = {...}`。
// 之所以要包：双击 index.html 打开时，浏览器对 file:// 的 fetch() 有跨域限制，
// 而 <script src> 不受限。用 http 服务打开时 app.js 仍然可以直接 fetch 同名 .json。
//
// 约定：.json 是唯一真源；.js 是派生物。改数据请改 .json，然后重跑本脚本。

import { readFileSync, writeFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const dayFiles = readdirSync(HERE).filter((f) => /^day-\d{4}-\d{2}-\d{2}\.json$/.test(f)).sort();

for (const f of dayFiles) {
  const raw = readFileSync(join(HERE, f), 'utf8');
  const obj = JSON.parse(raw);
  const name = f.replace(/\.json$/, '');
  writeFileSync(
    join(HERE, `${name}.js`),
    `/* 自动生成，勿手改。源：data/${f}（重跑 node data/build.mjs 再生）。 */\n` +
      `window.YF_DATA = window.YF_DATA || {};\nwindow.YF_DATA[${JSON.stringify(obj.trade_date)}] = ${raw.trim()};\n`,
    'utf8'
  );
}

const manifest = JSON.parse(readFileSync(join(HERE, 'manifest.json'), 'utf8'));
manifest.trade_dates = dayFiles.map((f) => f.slice(4, 14));
writeFileSync(join(HERE, 'manifest.json'), JSON.stringify(manifest, null, 1) + '\n', 'utf8');
writeFileSync(join(HERE, 'manifest.js'), `window.YF_MANIFEST = ${JSON.stringify(manifest, null, 1)};\n`, 'utf8');

console.log(`built ${dayFiles.length} day(s): ${manifest.trade_dates.join(', ')}`);
