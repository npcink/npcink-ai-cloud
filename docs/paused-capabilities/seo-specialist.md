# SEO/AEO/GEO Specialist — Archive Note

Status: retired in the local development candidate.

## Original purpose

Provide specialist SEO/AEO/GEO analysis and recommendations beyond the general
WordPress AI editor assistance path.

## Why it is not retained in the Cloud runtime

The current Phase 1 objective is the normal WordPress AI editor loop. A
specialist task taxonomy would make Cloud a second WordPress product layer and
would expand prompt, workflow and routing ownership.

## Reusable lessons

- Keep specialist intent in WordPress Ability or another explicitly owned
  product layer.
- Keep Cloud generic: validate and execute the approved operation, then record
  bounded evidence.
- Do not infer product value from the existence of a route or contract.

## 技术交接

旧 Addon 同时拦截官方开关、功能列表、界面翻译、任务投影和运行请求。它把官方插件的功能选择
与 Cloud 是否实现专门任务混为一谈。参考 Addon 基线 `includes/class-cloud-discoverability-pause.php`。
现由 WordPress 提供文本和输出约束，Addon 经调用方授权走 `text_generation`。这不代表每个官方功能均已实测。
Cloud 对旧任务名在验证投影前返回 `wordpress_operation.task_not_allowed`，不应生成 run、计量或供应商调用。
`editorial_notes` 仍是独立适配，仅支持可读性、语法和无障碍；ALT 使用视觉输入，不应降级成猜测。

恢复前先检查官方插件是否已有入口。若有，直接验证通用请求、结构化响应与人工采纳；不要增加专属路由、
覆盖插件开关或复制 WordPress 的保存流程。检查 `tests/domain/test_retired_specialist_tasks.py` 和 Addon
`tests/behavior-wordpress-ai-standard-text.php`；Toolbox 的独立暂停及本地配置不属于本次 Cloud 迁移。
