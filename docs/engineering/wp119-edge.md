# P18-G｜119 WordPress 开发网关（非生产）

## 变更前归档 · 2026-12-23

基线：Cloud 仓库 `5d7fac65`，119 运行 `53742a0f` / 前端 `710a4b40`，Toolbox #516。原先只在 119 的 `~/npcink/wp119/native-article/articles.js`，只读绑定 edge `/etc/nginx/articles.js`，SHA256 `68e9c4ac897eee8862943067b08a1492b69dc533386c34c17dce8f0ad8226316`。操作机私有原件 `~/.npcink/wp119/p18-g/before.js`，不含账户配置。不是生产代理，也不由 Cloud 源码同步接管。

Addon `class-cloud-runtime-client.php` 签名 → WP edge Nginx 精确 POST `/v1/runtime/execute`（640 KiB）→ `articles.gate` → 原始字节经 `@native_article_checked`、单文件 preview.sock → Cloud `app/api/routes/runtime.py` 验签、授权，运行层做路由和预算。`cleanup` 只收媒体状态/删除，`allowed` 收文章查询、单篇更新/撤回，`media` 收像素查询、索引、撤回；两个 GET 幂等回执前缀由 `receipt` 校验。权益、连接、上传、批次、下载、确认和运行 GET 是 Nginx 其他路径，不随此文件开放。

问题：入口重复写签名头、回执、知识库信封和固定 20/60 秒。Smart Ask 的 `Smart_Ask::read_preview_followup` 默认被拒，前两次受限验收都靠现场改 JS、重载、再恢复。Cloud `contract_validation.py` 对该契约显式零重试且无备用时标记 single_provider_attempt，并不限制成一次试点。过去的模型输出失败和本地校验拒绝都有 Cloud run，不是网关 403。

计划：合并公共校验，以正整数上限代替固定超时；保留各入口载荷、来源、数据分类、签名头、存储、禁止直写及原有清理例外。不能因为后端验签就允许任意已签名调用。以容器本地短效、一次、精确匹配测试输入的离线许可代替按题改代理；无许可默认关闭。不在网关解释自然语言、不设管理端点、不保存明文。权限、预算和外发审批先于签发；许可不是用户授权或预算账本。

先测试文章/媒体/清理/回执，拒绝错误站点、签名头缺失、越界、扩权、未许可、过期和重放；再在专用锁内校验原文件和服务版本，备份、语法检查、重载、复测双端及签名权益。禁止实发索引和用真实消费制造负例。异常仅在候选摘要仍匹配时原位恢复基线、校验并重载；漂移暂停。只有新调用方、安全缺口或可复现阻塞再扩范围，不恢复按题补丁。
