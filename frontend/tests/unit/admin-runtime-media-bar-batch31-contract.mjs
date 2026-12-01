#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const read = (rel) => readFileSync(resolve(root, rel), 'utf8');

const zh = read('../docs/admin-ui-spec.md');
const en = read('../docs/cloud-admin-ui-standard-v1.md');
const page = read('src/app/admin/runtime-profiles/page.tsx');
const pkg = read('../package.json');

function assert(condition, message) {
  if (!condition) {
    console.error(`FAIL ${message}`);
    process.exit(1);
  }
}
assert.match = (source, pattern, message) => {
  if (!pattern.test(source)) {
    console.error(`FAIL ${message}`);
    process.exit(1);
  }
};
assert.doesNotMatch = (source, pattern, message) => {
  if (pattern.test(source)) {
    console.error(`FAIL ${message}`);
    process.exit(1);
  }
};

assert.match(zh, /操作者授权第三十一批：[\s\S]*§2\.33/, 'ZH status must record batch 31 against §2.33');
assert.match(zh, /操作者授权第三十二批：[\s\S]*表格下方[\s\S]*§2\.33/, 'ZH status must record batch 32 against §2.33, moving the bar below the table');
assert(
  zh.indexOf('## 2.32 页头例外计数为零时隐藏（2026-12-01 操作者授权）')
    < zh.indexOf('## 2.33 运行配置媒体识别条移出页头（2026-12-01 操作者授权）'),
  'ZH §2.33 must follow §2.32 without renumbering earlier sections',
);
assert.match(
  zh,
  /^## 2\.33 运行配置媒体识别条移出页头（2026-12-01 操作者授权）/m,
  'ZH §2.33 must describe the runtime media-recognition bar move',
);
assert.match(
  zh,
  /## 2\.33[\s\S]*不得再出现在页头计数行或 summaryAside[\s\S]*托管配置目录[\s\S]*可见文字动作「配置」[\s\S]*justify-between/,
  'ZH §2.33 must require the packed bar below the directory and a visible Configure action',
);
assert.match(
  zh.slice(zh.indexOf('## 2.33'), zh.indexOf('## 3.')),
  /表格下方/,
  'ZH §2.33 must place the media-recognition bar below the directory table',
);
assert.doesNotMatch(
  zh.slice(zh.indexOf('## 2.33'), zh.indexOf('## 3.')),
  /放在「托管配置目录」表格上方/,
  'ZH §2.33 must not still require the bar above the directory table',
);
assert.match(
  en,
  /^### 2\.32 Runtime-Profile Media-Recognition Bar \(operator-authorized 2026-12-01\)/m,
  'EN §2.32 must describe the runtime media-recognition bar move',
);
assert(
  en.indexOf('### 2.31 Header Zero-Count Exception Chips (operator-authorized 2026-12-01)')
    < en.indexOf('### 2.32 Runtime-Profile Media-Recognition Bar (operator-authorized 2026-12-01)'),
  'EN §2.32 must follow §2.31 without renumbering earlier sections',
);
assert.match(
  en,
  /### 2\.32 Runtime-Profile Media-Recognition Bar[\s\S]*must not appear in the page-header count row or summaryAside[\s\S]*hosted-profile directory[\s\S]*visible text action[\s\S]*justify-between/,
  'EN §2.32 must require the packed bar below the directory and a visible Configure action',
);
assert.match(
  en.slice(en.indexOf('### 2.32'), en.indexOf('## 3.')),
  /below the hosted-profile directory table/,
  'EN §2.32 must place the media-recognition bar below the directory table',
);
assert.doesNotMatch(
  en.slice(en.indexOf('### 2.32'), en.indexOf('## 3.')),
  /above the hosted-profile directory table|onto a compact bar above the/,
  'EN §2.32 must not still require the bar above the directory table',
);

const header = page.match(/<BackofficeConfigurationHeader[\s\S]*?\n      \/>/)?.[0] ?? '';
assert(header, 'runtime profiles must still render BackofficeConfigurationHeader');
assert.doesNotMatch(
  header,
  /data-ui="media-recognition-policy"|summaryAside=/,
  'the media-recognition cluster must leave the page-header count / summaryAside row',
);
assert.match(
  header,
  /configuredCount > 0[\s\S]*unconfiguredCount > 0[\s\S]*pausedCount > 0[\s\S]*attentionCount > 0/,
  'zero-hiding header counts from earlier batches must remain',
);

const mediaIdx = page.indexOf('data-ui="media-recognition-policy"');
const tableIdx = page.indexOf('<AdminDataTableFrame');
const tableCloseIdx = page.indexOf('</AdminDataTableFrame>');
assert(mediaIdx > 0, 'the media-recognition cluster must remain marked');
assert(tableCloseIdx > tableIdx, 'the hosted profile directory frame must still close');
assert(mediaIdx > tableCloseIdx, 'the media-recognition bar must sit below the hosted profile directory table');
assert(
  !(mediaIdx > tableIdx && mediaIdx < tableCloseIdx),
  'the media-recognition bar must not sit inside the directory table chrome',
);
assert(
  page.indexOf('data-ui="media-recognition-policy"', mediaIdx + 1) === -1,
  'the media-recognition cluster must appear only once',
);
assert.doesNotMatch(page, /<section data-ui="media-recognition-policy"/, 'the media bar must not be a section below the directory');

const barEnd = page.indexOf('</div>', page.indexOf('mediaRecognitionFeedback', mediaIdx));
const bar = page.slice(mediaIdx, barEnd > mediaIdx ? barEnd + 6 : mediaIdx + 4000);
assert.match(
  bar,
  /media_recognition_title[\s\S]*·[\s\S]*mediaRecognitionStatusLabel[\s\S]*<dl[\s\S]*window_start[\s\S]*media_recognition_daily_limit_summary[\s\S]*action_configure/,
  'the bar must pack status, mid-dot, 12px schedule/quota meta, and a nearby Configure action',
);
assert.match(
  bar,
  /flex min-w-0 flex-wrap items-center gap-x-3/,
  'the bar must use a compact wrapping row rather than a stretched header aside',
);
assert.doesNotMatch(
  bar,
  /justify-between|xl:justify-end|xl:text-right|btn-secondary/,
  'the media bar must not stretch, right-align, or turn Configure into a secondary/icon-only button',
);
assert.match(
  bar,
  /text-\[length:var\(--admin-font-body\)\][\s\S]*text-\[length:var\(--admin-font-meta\)\]/,
  'the bar must use 14px body for status and 12px meta for the schedule and quota line',
);
assert.match(
  bar,
  /setMediaRecognitionExpanded\(true\)/,
  'Configure in the bar must remain a visible text action that opens the editor',
);
assert.doesNotMatch(bar, /border-b |border border-slate|divide-y|className="[^"]*border/, 'the bar must not add an extra rule that can stack with the table frame');
assert.match(
  page.slice(tableIdx - 160, (barEnd > mediaIdx ? barEnd : mediaIdx) + 80),
  /<div className="min-w-0">[\s\S]*<AdminDataTableFrame[\s\S]*<\/AdminDataTableFrame>[\s\S]*data-ui="media-recognition-policy"[\s\S]*<\/div>/,
  'the table and the bar below it must share one wrapper so page stack spacing does not sit between them as siblings',
);
assert.match(
  page,
  /<Link href="\/admin\/ai-resources"[\s\S]*action_open_suppliers[\s\S]*action_technical_info/,
  'title-row model-supplier and technical-information actions must remain',
);

assert.match(pkg, /admin-runtime-media-bar-batch31-contract\.mjs/, 'check:admin-ui must hook the batch 31 contract');

console.log('admin-runtime-media-bar-batch31-contract: pass');
