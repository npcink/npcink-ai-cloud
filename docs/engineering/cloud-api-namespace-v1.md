# Cloud API 路径和调用边界

Status: current
Owner: Cloud API
Authority: self

状态：119 开发环境已切换，非生产发布。路径按调用者区分，`v1` 表示接口版本，不表示公开访问。

| 调用者 | 入口 | 边界 |
| --- | --- | --- |
| 站点 / Addon | `/v1/runtime/execute`、`/v1/runs/*`、`/v1/catalog/models` | 站点签名与 scope；列表、详情和修订不接受内部令牌代替签名 |
| 浏览器 | `/admin/*`、`/portal/*` | 页面、会话与登录路径不改；不是站点 API |
| 后台 Web | `/api/admin/*` → `/internal/admin/v1/*` | 前端代理按规则校验会话、方法和权限，再调用管理接口；非管理服务仍走独立规则 |
| 只读 CLI（[当前契约](admin-cli-read-coverage-v1.md)） | `/internal/admin/v1/overview`、`/internal/admin/v1/runtime-telemetry` 等 | 只允许指定 GET；审计元数据仍用 `/internal/service/audit-events` 和 `/summary`，禁止正文 |
| 内部服务 | `/internal/service/*` | 非管理服务，如站点开通、计量、运行诊断和运维操作；没有改成公开接口 |

## 0.2.1 模型绑定（本地候选）

在 `GET /internal/admin/v1/cli-resources` 原 `resource_read` 配置读取范围内增补固定 `dataset=bindings`，只含全局模型配置和原生契约。原三个数据集不变。不接受站点或其他参数，不查询站点授权、投递或存储配置，不新增代理路径或令牌权限。先更新服务端再更新 CLI；回退时反序。下节是 0.2.0 的切换前记录，[后续回执](admin-cli-read-coverage-v1.md#2026-12-30知识库模型与历史证据)已取代其中的待验状态。

## 0.2.0 资源只读增量（本地，尚未切换）

新令牌可选 `resource_read`，仅额外允许 `GET /internal/admin/v1/cli-resources?dataset=providers`（也可为 `models`、`profiles`）。不透传目录管理路由，不增加浏览器代理读取面。查询只允许一个 dataset；入口仅接受已授权的 CLI 令牌。详见[权限与验证](admin-cli-read-coverage-v1.md)。

119 已批准配对升级，不授权生产。只允许 API `0f173e8e`、前端 `2f9683cf` 的现场组合过渡。`prepare-proxy --build-only` 校验原配置、仅增加 `|cli-resources`，隔离测试 Nginx、保存恢复副本及双端构建回执，不切换。核对锁、留言、配额和在途；先私有备份并试恢复，再用正式迁移升至 0098、核对旧令牌全部未授权，原挂载原位写入校验过的配置并测试重载。仅从干净最新 GitHub master 经 `pnpm run dev119:sync --apply` 切换；同步不代做迁移或改代理，挂载、镜像或数据库不符即停。复核旧令牌 403、新授权 200、管理路径拒绝、吊销和审计。跨版本普通回退被拒，须专项恢复。回退时先关闭新增路由，回退配套应用，保留默认拒绝的新增列；降级删除列会丢失授权，须另行评估与批准。

## 硬切清单

- 旧 `/internal/service/admin/*` 不再注册。供应商账号为 `/internal/admin/v1/provider-connections`，模型选择为 `/internal/admin/v1/runtime-profiles`。二者分别管理连接和运行目标，不能用编辑任务名代替运行配置。
- 目录列表和详情只用 `/v1/catalog/models`、`/v1/catalog/models/{model_id}`；模型 ID 可包含斜线。目录修订仍用 `/v1/catalog/revision`。删除 `/v1/catalog/platform-models` 及其详情和修订别名，不增加重定向或双签名路径。返回字段 `platform_models` 没有改名。
- FastAPI 子路由、权限白名单、审计收据校验、前端代理、CLI 安装文件和代理配置必须一起更新。119 的实际挂载与仓库模板不同，不能按模板文件名推断目标。代理对管理 CLI 仅允许受限 GET，不能转发整个 internal 前缀。旧 CLI 不能与新管理接口混用。旧审计路径不回填，也不作为新路径的写入凭证。
- 回退时整组回退，不单独放宽代理或令牌。历史记录和旧设计文档可能包含原地址，不是当前接口规范。检查 `tests/api/test_{catalog_routes,admin_cli_tokens,removed_surfaces}.py`、`cli/tests` 及前端代理契约。

## 119 管理 CLI 路径切换（专项切换记录，非日常同步）

**119 开发切换回执（2026-12-21）：** #1603 与 #1605 已配套切换，前后端 `842e87fa`（文件树同 `dbc67a97`），本机 CLI 0.1.7。授权 overview 成功，匿名 overview、agent-feedback 和审计 GET 返回 401，overview POST 返回 405，旧 editor-adoption GET 返回 404。WordPress 签名读取及临时编辑后台通过。见[双入口验收与挂载故障](../119-development-migration-v1.md)。这不是生产发布或插件整包升级记录。下列准备过程只作历史参考，不重复执行。

**当时准备目标（#1603）：** 从两端 `18cf0b0e` 的实际挂载只移除 `|editor-adoption`，配套 CLI 0.1.7。保留 overview、agent-feedback、审计路径和方法、鉴权限制。`prepare-proxy` 只接受本次版本和摘要，不再支持下方历史切换。依赖和迁移继续对照原 BASE。普通同步、应用单独回退均不得跨越代理版本。准备不等于上线；单独批准切换前核实当前恢复点，切换后新增检查：旧 editor-adoption GET 返回 404，现有只读入口鉴权行为不变。

### 历史切换与共用约束

这次只迁移只读 CLI 的管理 GET 路由。现场是独立 `cloud.conf` 文件只读挂载到 `/etc/nginx/conf.d/default.conf`，不是仓库模板。禁止整文件覆盖、开放整个 `/internal/`、加双路由或直接改运行版本。2026-12-21 的只读观测：API `e95270cb` 和 `2e04b1ea` 整树相同，前端 `88dbfc0d`。它们是核对线索，不是硬编码的回退目标。

2026-12-21 开发回执：前后端 `0f3577cc`，CLI 0.1.6；授权 overview 与 WordPress 签名权益读取通过。普通同步仍以原 BASE 核对依赖和迁移，只允许两端运行提交与目标提交均匹配已复核的新代理模板，写操作前另验实际只读挂载和摘要。首次跨版本回退须恢复整组，不使用普通 rollback。以下是切换前的准备要求，不是再次切换授权。

1. **先确定版本。** 在独立预览提交中保留实际运行历史和候选历史，确认合并后整树与已测候选一致。重新查 `dev119:status`、隧道健康和两个 revision；任一变化先重新核对。确认无人同时更新，按[119 手册](../119-development-migration-v1.md)核对专用身份、项目锁、资源和空队列。`dev119:sync` 当前应拒绝固定配置变化，`--build-only` 也不例外。
2. **单独审批代理变更。** 获准后先保存当时的 current 镜像引用和 ID、挂载来源、配置原件与权限、CLI 版本和两插件原入口（链接本身及目标、实体目录）。确认可读可恢复，不使用 `previous` 代替。只在受限目录内处理配置，不输出完整文件。用本次现场版本与候选的 `deploy/nginx.m4-preview.conf` 提取唯一修改的 location 行。现场旧行必须恰好一次、新行零次；只换这一行，反向替换须逐字节还原。保留审计路径、GET、只读令牌限制、禁止转发请求头及正文、其余 internal 默认拒绝。
3. **先验证再换。** 用相同代理镜像、网络和候选只读挂载验证 `nginx -t`。单文件 bind mount 在宿主原子替换后可能仍指向旧文件；必须重新挂载（只重建本项目 proxy），核对容器内与宿主文件摘要及实际路由。不能只 reload。先在隔离环境验证应用镜像和配套 CLI，再协调短暂停写窗口。此处是方案，不授权执行或使用旧演练入口。
4. **固定配置单独记账。** 另行审查切换工具变更：保持镜像父版本 `BASE` 和其他 `FIXED` 比较不变，将代理模板独立固定到已批准版本，绑定现场配置摘要及实际挂载校验。仅在专项切换中允许精确旧→新配对，日常同步拒绝未知摘要、配置漂移和跨代理版本的单侧回退。没有配套工具与回退验证前，不运行 `--apply`，不删除保护项。
5. **验收与回退。** 核对健康及前后端 revision、新 CLI 授权只读 GET、无凭据 401、错误方法 405、旧管理地址和越界地址 404、原审计路径及后台会话。再换两插件，复核连接和原生检索。任一步失败停写，按已切换范围恢复原插件入口、CLI、代理挂载和当时的应用镜像，复核摘要、健康、旧路由和版本。`dev119:rollback` 只换应用，不等于整组回退。若现场另有写入或版本变化，停止并协调，不覆盖数据。

### 仅准备，不切换

在包含实际运行历史的干净预览提交，用项目 Python 运行 `python -B scripts/cloud119.py prepare-proxy` 查看计划；获准备份和构建才追加 `--build-only`。没有 `--apply`。此入口仅适用于上述一组版本及已核对的模板、现场配置摘要，不改变普通同步策略。保持专用锁、空队列、资源限额和双端祖先检查。使用同镜像无网络临时容器检查 `nginx -t`，仅证明语法，不证明实际网络和鉴权。

恢复目录位于 119 `~/npcink/dev119/proxy-prep-*`，保留 `original.conf`、`candidate.conf` 和 `before.json`（当时的版本、镜像和容器 ID、配置摘要，非完整环境）。只有最后生成 `ready.json` 的目录才可进入下一步核对。失败保留现场，不重启、不自动重试。切换前须复核镜像、配置和现场身份；过期即停止，不能凭准备回执直接部署。授权切换前只在临时目录模拟恢复，不对运行配置做故障注入。
