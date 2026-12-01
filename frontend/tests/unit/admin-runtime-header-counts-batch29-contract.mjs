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

assert.match(zh, /操作者授权第二十九批：[\s\S]*§2\.31/, 'ZH status must record batch 29 against §2.31');
assert(
  zh.indexOf('## 2.30 「编写服务通知」标题提示与选中编号')
    < zh.indexOf('## 2.31 运行配置页头计数与媒体识别摘要'),
  'ZH §2.31 must follow §2.30 without renumbering earlier sections',
);
assert.match(zh, /^## 2\.31 运行配置页头计数与媒体识别摘要/m, 'ZH §2.31 must exist in place');
assert.match(zh, /仅在计数大于 0 时显示/, 'ZH §2.31 must hide zero header counts');
assert.match(zh, /不得留下空的计数行/, 'ZH §2.31 must drop an empty chip row when every count is 0');
assert.match(zh, /状态（名称 \+ 已启用\/未启用）单独成组/, 'ZH §2.31 must restack the media status group');
assert.match(zh, /「配置」保持该簇右侧可见文字动作，不得改成仅图标按钮/, 'ZH §2.31 must keep Configure as a visible text action');
assert.match(zh, /不改「清除筛选」/, 'batch 29 must keep the clear-filters MUST NOT');
assert.match(zh, /不重挂或删除 `admin\.commercial_freeze_hint`/, 'batch 29 must keep the freeze-hint MUST NOT');
assert.match(zh, /不改标题行右侧「模型供应商」「技术信息」/, 'batch 29 must leave title-row actions in place');

assert(
  en.indexOf('### 2.29 Compose-Notice Title Hint and Selected IDs')
    < en.indexOf('### 2.30 Runtime-Profile Header Counts and Media Summary'),
  'EN §2.30 must follow §2.29 without renumbering earlier sections',
);
assert.match(en, /Show header counts[\s\S]*only when the count is greater than 0/, 'EN §2.30 must hide zero header counts');
assert.match(en, /do not leave an empty chip row/, 'EN §2.30 must drop an empty chip row when every count is 0');
assert.match(en, /Keep “配置” \/ “Configure” as a visible text action/, 'EN §2.30 must keep Configure as a visible text action');
assert.match(en, /Do not change “清除筛选” as a text link/, 'EN §2.30 must keep the clear-filters MUST NOT');
assert.match(en, /Do not re-hang or delete `admin\.commercial_freeze_hint`/, 'EN §2.30 must keep the freeze-hint MUST NOT');

const runtimeHeader = page.match(/<BackofficeConfigurationHeader[\s\S]*?\n      \/>/)?.[0] ?? '';
assert(runtimeHeader.includes('summaryItems={['), 'runtime profiles must still project summaryItems through the shared slot');
assert.match(
  runtimeHeader,
  /configuredCount > 0[\s\S]*unconfiguredCount > 0[\s\S]*pausedCount > 0[\s\S]*attentionCount > 0/,
  'runtime header must show configured, unconfigured, paused, and attention counts only when they are greater than 0',
);
assert.doesNotMatch(
  runtimeHeader,
  /data \? String\((configuredCount|unconfiguredCount|pausedCount|attentionCount)\) : '—'/,
  'runtime header must not keep a zero or placeholder chip when a count is 0',
);
assert.match(runtimeHeader, /summaryAside=\{data \? \(/, 'runtime profiles keeps media recognition in the header aside');
assert.match(runtimeHeader, /data-ui="media-recognition-policy"/, 'site media recognition stays marked in the page header');
assert.match(
  runtimeHeader,
  /flex min-w-0 flex-col items-start[\s\S]*mediaRecognitionStatusLabel[\s\S]*savedMediaRecognitionPolicy\.window_start[\s\S]*media_recognition_daily_limit_summary[\s\S]*action_configure/,
  'media summary must stack the status group above a combined window and quota meta line, with Configure nearby',
);
assert.doesNotMatch(
  runtimeHeader,
  /media-recognition-policy[\s\S]*btn btn-secondary/,
  'Configure in the media summary must be a text action, not a secondary button',
);
assert.doesNotMatch(
  runtimeHeader,
  /justify-between|xl:justify-end|xl:text-right/,
  'runtime profiles must not stretch the media-recognition cluster or strand Configure',
);
assert.doesNotMatch(runtimeHeader, /<details/, 'site media recognition must not be hidden in a disclosure');
assert.match(
  runtimeHeader,
  /text-\[length:var\(--admin-font-body\)\][\s\S]*text-\[length:var\(--admin-font-meta\)\]/,
  'media summary must use 14px body for status and 12px meta for the schedule and quota line',
);
assert.match(
  runtimeHeader,
  /setMediaRecognitionExpanded\(true\)/,
  'the media summary must keep a visible Configure action that opens the editor',
);
assert.match(
  page,
  /<Link href="\/admin\/ai-resources"[\s\S]*action_open_suppliers[\s\S]*action_technical_info/,
  'title-row model-supplier and technical-information actions must remain',
);

assert.match(pkg, /admin-runtime-header-counts-batch29-contract\.mjs/, 'check:admin-ui must hook the batch 29 contract');

console.log('admin-runtime-header-counts-batch29-contract: pass');
