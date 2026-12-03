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
assert.match(zh, /操作者授权第三十七批：[\s\S]*页头右侧[\s\S]*§2\.33/, 'ZH status must record batch 37 against §2.33, moving the cluster into the header-right block');
assert(
  zh.indexOf('## 2.32 页头例外计数为零时隐藏（2026-12-01 操作者授权）')
    < zh.indexOf('## 2.33 运行配置媒体识别簇移入页头右侧（2026-12-03 操作者授权）'),
  'ZH §2.33 must follow §2.32 without renumbering earlier sections',
);
assert.match(
  zh,
  /^## 2\.33 运行配置媒体识别簇移入页头右侧（2026-12-03 操作者授权）/m,
  'ZH §2.33 must describe the runtime media-recognition header-right move',
);
const zhSection = zh.slice(zh.indexOf('## 2.33'), zh.indexOf('## 2.34'));
assert.match(
  zhSection,
  /不得出现在页头计数行或 summaryAside[\s\S]*「模型供应商」「技术信息」下方[\s\S]*可见文字动作「配置」[\s\S]*justify-between/,
  'ZH §2.33 must require the packed header-right block and a visible Configure action',
);
assert.match(
  zhSection,
  /紧凑右对齐块/,
  'ZH §2.33 must place the media-recognition cluster as a compact right-aligned header block',
);
assert.match(
  zhSection,
  /01:00-06:00 Asia\/Shanghai · 100 张\/日/,
  'ZH §2.33 must pack the time window, timezone, and quota on the auxiliary line',
);
assert.doesNotMatch(
  zhSection,
  /作为紧凑条放在「托管配置目录」表格下方/,
  'ZH §2.33 must not still require the bar below the directory table',
);
assert.doesNotMatch(
  zhSection,
  /须作为紧凑条放在「托管配置目录」表格上方/,
  'ZH §2.33 must not still require the bar above the directory table',
);
assert.match(
  en,
  /^### 2\.32 Runtime-Profile Media-Recognition Header-Right Cluster \(operator-authorized 2026-12-03\)/m,
  'EN §2.32 must describe the runtime media-recognition header-right move',
);
assert(
  en.indexOf('### 2.31 Header Zero-Count Exception Chips (operator-authorized 2026-12-01)')
    < en.indexOf('### 2.32 Runtime-Profile Media-Recognition Header-Right Cluster (operator-authorized 2026-12-03)'),
  'EN §2.32 must follow §2.31 without renumbering earlier sections',
);
const enSection = en.slice(en.indexOf('### 2.32'), en.indexOf('### 2.33'));
assert.match(
  enSection,
  /must not appear in the page-header count row or summaryAside[\s\S]*title-row[\s\S]*visible text action[\s\S]*justify-between/,
  'EN §2.32 must require the packed header-right block and a visible Configure action',
);
assert.match(
  enSection,
  /compact right-aligned block under the title-row/,
  'EN §2.32 must place the media-recognition cluster as a compact right-aligned header block',
);
assert.match(
  enSection,
  /01:00-06:00 Asia\/Shanghai · 100 张\/日/,
  'EN §2.32 must pack the time window, timezone, and quota on the auxiliary line',
);
assert.doesNotMatch(
  enSection,
  /Place it as a compact bar below the hosted-profile directory table/,
  'EN §2.32 must not still require the bar below the directory table',
);
assert.doesNotMatch(
  enSection,
  /above the hosted-profile directory table|onto a compact bar above the/,
  'EN §2.32 must not still require the bar above the directory table',
);

const header = page.match(/<BackofficeConfigurationHeader[\s\S]*?\n      \/>/)?.[0] ?? '';
assert(header, 'runtime profiles must still render BackofficeConfigurationHeader');
assert.doesNotMatch(
  header,
  /summaryAside=/,
  'the media-recognition cluster must not return to the page-header count / summaryAside row',
);
assert.match(
  header,
  /configuredCount > 0[\s\S]*unconfiguredCount > 0[\s\S]*pausedCount > 0[\s\S]*attentionCount > 0/,
  'zero-hiding header counts from earlier batches must remain',
);
assert.match(
  header,
  /secondaryAction=\{\([\s\S]*action_open_suppliers[\s\S]*action_technical_info[\s\S]*data-ui="media-recognition-policy"[\s\S]*summaryItems=\{/,
  'the media-recognition cluster must sit in the header-right stack under the title-row supplier and technical-information links',
);
assert.match(
  header,
  /flex flex-col items-end[\s\S]*data-ui="media-recognition-policy"/,
  'the header-right stack must be a compact right-aligned column under the title-row links',
);

const mediaIdx = page.indexOf('data-ui="media-recognition-policy"');
const tableIdx = page.indexOf('<AdminDataTableFrame');
const tableCloseIdx = page.indexOf('</AdminDataTableFrame>');
const headerCloseIdx = page.indexOf('\n      />', page.indexOf('<BackofficeConfigurationHeader'));
assert(mediaIdx > 0, 'the media-recognition cluster must remain marked');
assert(tableCloseIdx > tableIdx, 'the hosted profile directory frame must still close');
assert(mediaIdx < headerCloseIdx, 'the media-recognition cluster must live inside the page header');
assert(mediaIdx < tableIdx, 'the media-recognition cluster must not sit below the hosted profile directory table');
assert(
  !(mediaIdx > tableIdx && mediaIdx < tableCloseIdx),
  'the media-recognition cluster must not sit inside the directory table chrome',
);
assert(
  page.indexOf('data-ui="media-recognition-policy"', mediaIdx + 1) === -1,
  'the media-recognition cluster must appear only once',
);

const barEnd = page.indexOf('</div>', page.indexOf('mediaRecognitionFeedback', mediaIdx));
const bar = page.slice(mediaIdx, barEnd > mediaIdx ? barEnd + 6 : mediaIdx + 4000);
assert.match(
  bar,
  /media_recognition_title[\s\S]*·[\s\S]*mediaRecognitionStatusLabel[\s\S]*action_configure[\s\S]*<dl[\s\S]*window_start[\s\S]*timezone[\s\S]*media_recognition_daily_limit_summary/,
  'line 1 must pack status, mid-dot, and a nearby Configure action; line 2 must keep 12px schedule/quota meta',
);
assert.match(
  bar,
  /flex min-w-0 flex-col items-end[\s\S]*flex min-w-0 flex-wrap items-center justify-end/,
  'the cluster must be a compact right-aligned two-line block rather than a stretched header aside',
);
assert.doesNotMatch(
  bar,
  /justify-between|btn-secondary/,
  'the media cluster must not stretch with justify-between or turn Configure into a secondary/icon-only button',
);
assert.match(
  bar,
  /window_start\}-\$\{savedMediaRecognitionPolicy\.window_end\} \$\{savedMediaRecognitionPolicy\.timezone\} ·/,
  'the auxiliary line must pack the time window, timezone, and quota as `01:00-06:00 Asia/Shanghai · …`',
);
assert.match(
  bar,
  /text-\[length:var\(--admin-font-body\)\][\s\S]*text-\[length:var\(--admin-font-meta\)\]/,
  'the cluster must use 14px body for status and 12px meta for the schedule and quota line',
);
assert.match(
  bar,
  /setMediaRecognitionExpanded\(true\)/,
  'Configure in the cluster must remain a visible text action that opens the editor',
);
assert.doesNotMatch(
  page.slice(tableIdx, tableCloseIdx + 24),
  /data-ui="media-recognition-policy"/,
  'the directory table frame must not contain the media-recognition cluster',
);
assert.match(
  page,
  /<Link href="\/admin\/ai-resources"[\s\S]*action_open_suppliers[\s\S]*action_technical_info/,
  'title-row model-supplier and technical-information actions must remain',
);

assert.match(pkg, /admin-runtime-media-bar-batch31-contract\.mjs/, 'check:admin-ui must hook the batch 31 contract');

console.log('admin-runtime-media-bar-batch31-contract: pass');
