# P18-G｜119 WordPress 开发网关（非生产）

## 变更前归档 · 2026-12-23

基线：Cloud 仓库 `5d7fac65`，119 运行 `53742a0f` / 前端 `710a4b40`，Toolbox #516。原先只在 119 的 `~/npcink/wp119/native-article/articles.js`，只读绑定 edge `/etc/nginx/articles.js`，SHA256 `68e9c4ac897eee8862943067b08a1492b69dc533386c34c17dce8f0ad8226316`。操作机私有原件 `~/.npcink/wp119/p18-g/before.js`，不含账户配置。不是生产代理，也不由 Cloud 源码同步接管。

Addon `class-cloud-runtime-client.php` 签名 → WP edge Nginx 精确 POST `/v1/runtime/execute`（640 KiB）→ `articles.gate` → 原始字节经 `@native_article_checked`、单文件 preview.sock → Cloud `app/api/routes/runtime.py` 验签、授权，运行层做路由和预算。`cleanup` 只收媒体状态/删除，`allowed` 收文章查询、单篇更新/撤回，`media` 收像素查询、索引、撤回；两个 GET 幂等回执前缀由 `receipt` 校验。权益、连接、上传、批次、下载、确认和运行 GET 是 Nginx 其他路径，不随此文件开放。

问题：入口重复写签名头、回执、知识库信封和固定 20/60 秒。Smart Ask 的 `Smart_Ask::read_preview_followup` 默认被拒，前两次受限验收都靠现场改 JS、重载、再恢复。Cloud `contract_validation.py` 对该契约显式零重试且无备用时标记 single_provider_attempt，并不限制成一次试点。过去的模型输出失败和本地校验拒绝都有 Cloud run，不是网关 403。

计划：合并公共校验，以正整数上限代替固定超时；保留各入口载荷、来源、数据分类、签名头、存储、禁止直写及原有清理例外。不能因为后端验签就允许任意已签名调用。以容器本地短效、一次、精确匹配测试输入的离线许可代替按题改代理；无许可默认关闭。不在网关解释自然语言、不设管理端点、不保存明文。权限、预算和外发审批先于签发；许可不是用户授权或预算账本。

先测试文章/媒体/清理/回执，拒绝错误站点、签名头缺失、越界、扩权、未许可、过期和重放；再在专用锁内校验原文件和服务版本，备份、语法检查、重载、复测双端及签名权益。禁止实发索引和用真实消费制造负例。异常仅在候选摘要仍匹配时原位恢复基线、校验并重载；漂移暂停。只有新调用方、安全缺口或可复现阻塞再扩范围，不恢复按题补丁。

## 操作边界

源码 [articles.js](../../deploy/wp119/articles.js)，离线 `node tests/contract/wp119-edge.mjs`。仅合并公共信封、签名头存在性、回执判断；原知识库 20/60 秒变为正整数上限。`site-knowledge-status` 仍不带 TTL/policy；媒体删除仍要求明确的清理策略，不能连同其他请求放宽。Cloud 才验证签名。严禁用本文件替换其他 Nginx 配置。

选择器默认关闭：edge 容器的 `/run/wp119-selector` 正常不存在。仅单次明确获准的合成草稿验收，在项目独占锁内核对站点、版本、价格、累计预算及零重试/备用后，操作机从**已审查的预期输入**计算许可，不从待放行的网络流量自动签发。按 Addon 序列化字段顺序，解析请求和第二条消息 JSON，只将 observation.reference 替为 `article_UUID`，依次对第二条消息及外层做 JS JSON.stringify，UTF-8 SHA256 小写十六进制即文件名。对每个已授权输入只创建一个空文件，专用临时目录 root:nginx 0730，使用容器时钟。禁止通配、复制生产输入、自动重发或在窗口中续期。最大 3200 字节、1200 输出 token、15 秒、no_store、仅一次。10 分钟内由 worker 在转发前 unlink，竞争失败、过期、缺文件或异常拒绝。后端拒绝也不返还许可。收尾删除本次未用文件和空目录，不向 WordPress 提供目录权限。不重载、不向请求加授权头。Cloud 预算仍独立生效。

变更文件须用 `scripts/dev119.py` 的专用锁、校验当前挂载摘要、原位写（单文件绑定）、`nginx -t`、reload、复核。仅当当前与已审候选相同时允许反向恢复。宿主文件不替换 inode，未动 Socket；复验见[119 迁移规范](../119-development-migration-v1.md)。无外发权限时只运行离线用例，不将通过等同于实发模型成功。

## 网关验证回填 · 2026-12-23

- 归档 `e4bafce2` → 候选 `c21ffe93`，挂载 SHA256 `e6ad6b06df3ac4a8416ba93a5629f5ad78d17e5d3bdb0bfbcc126a151b662aba`。初次核对发现另一会话已更新 API，停下复查后按 `f3bf0362c859` / `710a4b40` 验收，不回退 Cloud。119 另存 `~/npcink/p18g-edge-backup/before.js`。仅更新 WP edge 绑定脚本并 reload，无站点权限、生产或账单变更。
- Node 108 项，包括文章、媒体、删除、状态及回执正反例；119 容器内 nginx 用户 njs 0.8.10 临时隔离目录：文章通过、无许可拒绝、单次通过、重放拒绝。知识库用合成载荷，未真实改索引。切换后 `nginx -t`、18010 新连接、授权 overview、18020、Addon 签名权益 GET、临时编辑登录和移除通过。
- 真实浏览器 + 合成草稿 + DeepSeek Flash：两轮许可按预期各消费一次，清单原序 3、1、2 → 大于 500KB 原序 3、1。再以六份许可验证时前三次转发，第三次 Cloud 已接收，模型 600/600 后 `provider.output_contract_invalid`，其余三份未用即撤销。无网关重载，未启用转换。**网关验收不代表模型可靠性或替换恢复验收**。细节仅在操作机 `~/.npcink/wp119/p18-516/README.md`。未验证生产或人工验收。

## 2026-12-23 文章审阅 v2 · 实施前记录

基线 `5871d50e`，119 edge `e6ad6b06` 仅放行受限知识库与临时选择器。Toolbox → Addon 已签名，合成审阅离线 403、现场无运行记录。计划在原 POST 入口为 `article_review_cloud_request.v2` 单独核对信封、8192 字节、30 秒、零重试、无备用、不存储。沿用一次消费机制，使用独立 `/run/wp119-review/` 空文件，文件名为离线审查过的合成请求原始字节 SHA256，不归一化正文，不从网络自动签发。目录权限、时钟和销毁同选择器。禁止复用许可；仅获准的单次验收可临时创建，平时关闭。Cloud 仍验签、授权、限额及控制 2400 输出 token。验证错配、过期、重放、原入口与回退；如有异常撤许可并按原摘要恢复网关，仅新契约阻塞或安全问题重开。非生产。
