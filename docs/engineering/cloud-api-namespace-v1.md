# Cloud API 路径和调用边界

状态：本地候选已硬切，未部署。路径按调用者区分，`v1` 表示接口版本，不表示公开访问。

| 调用者 | 入口 | 边界 |
| --- | --- | --- |
| 站点 / Addon | `/v1/runtime/execute`、`/v1/runs/*`、`/v1/catalog/models` | 站点签名与 scope；列表、详情和修订不接受内部令牌代替签名 |
| 浏览器 | `/admin/*`、`/portal/*` | 页面、会话与登录路径不改；不是站点 API |
| 后台 Web | `/api/admin/*` → `/internal/admin/v1/*` | 前端代理按规则校验会话、方法和权限，再调用管理接口；非管理服务仍走独立规则 |
| 只读 CLI 0.1.6 | `/internal/admin/v1/overview`、`/internal/admin/v1/runtime-telemetry` 等 | 只允许指定 GET；审计元数据仍用 `/internal/service/audit-events` 和 `/summary`，禁止正文 |
| 内部服务 | `/internal/service/*` | 非管理服务，如站点开通、计量、运行诊断和运维操作；没有改成公开接口 |

## 硬切清单

- 旧 `/internal/service/admin/*` 不再注册。供应商账号为 `/internal/admin/v1/provider-connections`，模型选择为 `/internal/admin/v1/runtime-profiles`。二者分别管理连接和运行目标，不能用编辑任务名代替运行配置。
- 目录列表和详情只用 `/v1/catalog/models`、`/v1/catalog/models/{model_id}`；模型 ID 可包含斜线。目录修订仍用 `/v1/catalog/revision`。删除 `/v1/catalog/platform-models` 及其详情和修订别名，不增加重定向或双签名路径。返回字段 `platform_models` 没有改名。
- FastAPI 子路由、权限白名单、审计收据校验、前端代理、CLI 安装文件和代理配置必须一起更新。119 的实际挂载与仓库模板不同，不能按模板文件名推断目标。代理对管理 CLI 仅允许受限 GET，不能转发整个 internal 前缀。旧 CLI 不能与新管理接口混用。旧审计路径不回填，也不作为新路径的写入凭证。
- 回退时整组回退，不单独放宽代理或令牌。历史记录和旧设计文档可能包含原地址，不是当前接口规范。检查 `tests/api/test_{catalog_routes,admin_cli_tokens,removed_surfaces}.py`、`cli/tests` 及前端代理契约。

## 119 管理 CLI 路径切换（待授权，非日常同步）

这次只迁移只读 CLI 的管理 GET 路由。现场是独立 `cloud.conf` 文件只读挂载到 `/etc/nginx/conf.d/default.conf`，不是仓库模板。禁止整文件覆盖、开放整个 `/internal/`、加双路由或直接改运行版本。2026-12-21 的只读观测：API `e95270cb` 和 `2e04b1ea` 整树相同，前端 `88dbfc0d`。它们是核对线索，不是硬编码的回退目标。

1. **先确定版本。** 在独立预览提交中保留实际运行历史和候选历史，确认合并后整树与已测候选一致。重新查 `dev119:status`、隧道健康和两个 revision；任一变化先重新核对。确认无人同时更新，按[119 手册](../119-development-migration-v1.md)核对专用身份、项目锁、资源和空队列。`dev119:sync` 当前应拒绝固定配置变化，`--build-only` 也不例外。
2. **单独审批代理变更。** 获准后先保存当时的 current 镜像引用和 ID、挂载来源、配置原件与权限、CLI 版本和两插件原入口（链接本身及目标、实体目录）。确认可读可恢复，不使用 `previous` 代替。只在受限目录内处理配置，不输出完整文件。用 `88dbfc0d` 与候选的 `deploy/nginx.m4-preview.conf` 提取唯一修改的 location 行。现场旧行必须恰好一次、新行零次；只换这一行，反向替换须逐字节还原。保留审计路径、GET、只读令牌限制、禁止转发请求头及正文、其余 internal 默认拒绝。
3. **先验证再换。** 用相同代理镜像、网络和候选只读挂载验证 `nginx -t`。单文件 bind mount 在宿主原子替换后可能仍指向旧文件；必须重新挂载（只重建本项目 proxy），核对容器内与宿主文件摘要及实际路由。不能只 reload。先在隔离环境验证应用镜像和配套 CLI，再协调短暂停写窗口。此处是方案，不授权执行或使用旧演练入口。
4. **固定配置单独记账。** 另行审查切换工具变更：保持镜像父版本 `BASE` 和其他 `FIXED` 比较不变，将代理模板独立固定到已批准版本，绑定现场配置摘要及实际挂载校验。仅在专项切换中允许精确旧→新配对，日常同步拒绝未知摘要、配置漂移和跨代理版本的单侧回退。没有配套工具与回退验证前，不运行 `--apply`，不删除保护项。
5. **验收与回退。** 核对健康及前后端 revision、新 CLI 授权只读 GET、无凭据 401、错误方法 405、旧管理地址和越界地址 404、原审计路径及后台会话。再换两插件，复核连接和原生检索。任一步失败停写，按已切换范围恢复原插件入口、CLI、代理挂载和当时的应用镜像，复核摘要、健康、旧路由和版本。`dev119:rollback` 只换应用，不等于整组回退。若现场另有写入或版本变化，停止并协调，不覆盖数据。
