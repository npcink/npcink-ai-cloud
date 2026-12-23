# V39–42｜开发工具、测试与简化收尾

基线 `bdc4a3bd`。先记录调查与拟处置，实施和验证见后续回填。旧实现按 `git show bdc4a3bd:<路径>` 查阅，不在当前树保留副本。

## V39 开发与运维入口

命令清单基线：根 132、frontend 33，165 个 active，无 deprecated；各自脚本映射未发现相同命令串。对 scripts 下 147 个跟踪文件筛查文件名、包入口、CI、测试、手册及跨仓引用。无已知包调用不代表可以删除。例如 `workspace_readonly_probe.py` 由 Addon `scripts/workspace-readonly-probe.php` 调用；`check-cloud-perimeter.sh` 由 Makefile 使用；媒体派生冒烟仍有包入口、操作手册和合同，涉及写入，未运行。旧 LocalWP 默认值不是当前操作授权，不在本轮改造媒体流程。M4 旧环境命令不得据此运行。

**拟退役** `scripts/plugin-observability-smoke.sh`。独立 Bash 脚本以 LocalWP 的 PHP、WP-CLI、数据库套接字执行 `Magick_AI_Cloud_Observability_Collector` 的状态、循环 flush、刷新摘要，再可选用本地 Docker 查事件表并打印开发入口。脚本会发送事件，并非只读。现有 Addon `includes/class-cloud-observability-collector.php` 使用 `Npcink_Cloud_Observability_Collector`；六个相邻仓未发现旧类或脚本调用。Cloud 仅 6 月实现摘要直接指向它，非包命令或 CI。环境和旧类都不适用，不改名迁往共享站点，不重建主动刷数工具。

替代：`tests/api/test_observability_routes.py` 离线验证签名、作用域、元数据、去重和留存；`test_plugin_event_history.py` 及 Admin、Portal 测试保护历史与隔离。查已有事实用受限 CLI `diagnostics events --dataset plugins` 或后台插件记录，见 [V18](plugin-observation-retirement.md)。均不等于验证站点实际发送。保留采集、接收、历史、授权及清理。只有出现无法离线复现的发送故障且另获站点及写入授权，才讨论受控 119 验证。

## V40 重复测试与退役门禁

基线对 tests 下 472 个 Python 文件做静态语法树比对：将 test_ 函数名归一，保留装饰器、参数、函数体；3933 个定义仅两组完全相同。安装与回滚、运行探测与执行及生产 Connector 冒烟分别导入不同的批准逻辑，不能合并或删掉负例。不是对全部语言和业务等价性的证明。

`tests/domain/test_retired_dev_tools_absent.py` 在禁止 `app.dev` 包之外，又通过导入父包分别探测 8 个子模块（三类故障演练、反馈/插件/门户演示种子、两种环境导入）。父包不存在时全部重复处理同一异常。拟保留父包导入断言，并直接检查源码目录及同名模块，阻止无 `__init__.py` 或不可导入的残留，不执行已退役代码。仓内未发现独立点名子测试的门禁。工具仍属于 `app.ops`，不恢复样例数据和环境配置。只有父包获得新的批准用途才重新评估逐项禁止。

## V41–42 文档与回退

区分当前规则、退役决策和历史证据。旧插件实现摘要的演示、LocalWP 验证及下一阶段告警建议已被 V18–23 取代；保留原设计和隐私边界。编辑观察手册仍约束预算、真人验收及停止条件，不再指向 V16 已删质量门禁。回退按项恢复基线文件；脚本即使恢复也不授权运行。验证旧入口及调用方、模拟父包回归、原有事件与权限测试、包命令清单、文档可达性和差异检查。不改产品、发布策略、站点、账本或 CI 任务。

### 残留复查补充（基线同上，文档更正前）

`docs/plugin-observability-e2e-acceptance.md` 还复制了 LocalWP 直刷 PHP、旧演示种子及已退役接口验证；`plugin-observability-v1.md` 仍把健康分、人工告警与简报写成现行读模型。历史调用链见 [六月实现快照](../plugin-observability-implementation-summary.md)，原验收步骤与字段用基线查阅。拟将旧清单、示例与交接提示标为历史，去掉直接执行指引，按 `observability.py`、`plugin_events.py` 和签名汇总用例更正现行读模型。保留 v1 事件输入、v2 摘要、权限、留存与事件历史，不改变契约；旧工作流仅在 V18–23 重开条件满足后另议。

## 本地结果

归档 `4fea5402`、`14877415` → 实施 `bbe34174`。旧脚本、手动直刷副本及演示命令已去除；脚本名、旧类及专用刷新变量只在本记录用于追溯。9 个退役探测合为一个父包与源码检查，临时模拟 `dev.py`、`dev/__init__.py`、无初始化文件的 `dev/seed_plugin_observability_demo.py` 均被拒绝。保留所有包入口、CI 任务及五处独立批准校验。

本地 83 项定向测试通过；反馈门禁 18 项通过（部分重叠），Ruff、命令清单 165 项与文档可达性 725/725 通过。未运行旧脚本、远程命令、真实 WordPress 或供应商调用。无产品页面与运行时变更。CI 以 PR 为准。按[停止标准](../engineering/system-simplification.md#simplification-stop)结束全仓定期排查，不新开下一波清单。

## M4 专属工具退役前归档（2026-12-23，Cloud 384d3ac6 / Toolbox bf009ea5）

[开发环境迁移](../119-development-migration-v1.md)与[模型退役](../119-model-retirement.md)已取代 V39 的环境假设。以下为移除计划，不授权运行脚本。原实现可按 `git show 384d3ac6:<路径>` 查阅。

- 根包 16 个 `m4:preview:*` 经 `scripts/m4-preview.sh` 完成 SSH 传输、代理、构建、同步、晋升、隧道、测试和 Ollama 管理。6 个 `m4:frontend:*` 经 `scripts/m4-frontend-slot.sh` 管理独立前端槽及其 Compose/Nginx。拟移除上述入口、专用代理、日志过滤、清单、专用测试及旧管理脚本，不留第二套部署路径。Toolbox 可选 M4 门禁另按 ADR-009 收口。未在 GitHub 工作流找到直接调用，不代表所有外部副本已升级。
- `scripts/simplify_m4_routes.py` 按固定候选重排旧开发库；`scripts/configure_m4_ollama_preview.py` 探测并写入本地向量连接。旧目标已停用，不应在 119 重放。仅保留三组现有测试所需的纯数据构造器，放入测试目录。保留产品选择、预算、旧证据、空链及禁止覆盖管理员修订等独立合同。
- 替代：源码走 GitHub CI，开发版本走 `dev119:status`，同步和回退先看 `dev119:sync` / `dev119:rollback` 计划，实机另授权。119 仍引用 `deploy/nginx.m4-preview.conf`、`docker-compose.m4-preview.yml` 和前端启动路径，保留这些文件及保护。不改生产、宿主配置、数据、镜像、模型或凭据。
- 验证命令清单、旧引用、119 代理与版本保护、测试夹具消费者和跨仓入口。发现遗漏先停；按基线恢复对应代码并校验依赖，不启动旧栈。只有明确重新指定目标、核实机器与数据权限且 119 无法满足需求才重开。历史手册和演练记录不作为执行指令。

### 本地结果（归档 `81e0cfe5`，实现 `e1b49fa1`）

- 移除 22 个包命令、旧机器专用脚本和配套资源。清单核验：根 110、前端 33，均有归属。三个领域测试改用 `tests/local_vector_fixture.py`，不再导入可写配置工具。保留共享代理、前端启动、回环、停机、生产数据库拒绝和目录刷新测试。旧 CI 耗时快照仅作历史权重，不手工重写。
- 本地聚焦测试 237 通过、2 跳过（可选 Nginx 与浏览器回放）；补充路由断言和文档后相关 15 项通过，变更 Python 文件 Ruff、差异检查通过。Toolbox #525 已合入 `a1783d73`，旧参数退出 2，保留精确版本源码检查。未改应用、119 同步实现、共享运行文件或生产配置。未部署、未执行旧命令、未进行人工验收。
