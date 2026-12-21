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
- FastAPI 子路由、权限白名单、审计收据校验、前端代理、CLI 安装文件和代理配置必须一起更新。`fc870922` 的 119 候选仍挂载 `deploy/nginx.m4-preview.conf`，文件名不代表应启用旧 M4 Cloud。代理对管理 CLI 仅允许受限 GET，不能转发整个 internal 前缀。旧 CLI 不能与新管理接口混用。旧审计路径不回填，也不作为新路径的写入凭证。
- 回退时整组回退，不单独放宽代理或令牌。历史记录和旧设计文档可能包含原地址，不是当前接口规范。检查 `tests/api/test_{catalog_routes,admin_cli_tokens,removed_surfaces}.py`、`cli/tests` 及前端代理契约。
