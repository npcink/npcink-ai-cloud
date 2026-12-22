# 119 本地文本模型联通验证

用途：不连接 M4 或付费模型，用合成标题请求检查真实推理。不是效果评测、常驻供应商或生产部署模板。

## 单次指定模型（2026-12-22）

在 M5 的本工作树执行，[入口](../deploy/ollama119/check.sh)仅支持以下两种开发验证，不修改站点设置。遇 `busy` 直接退出，确认同步空闲后再手工执行。

```sh
bash deploy/ollama119/check.sh --model ollama/qwen2.5:0.5b title
bash deploy/ollama119/check.sh --model ollama/qwen2.5:0.5b excerpt
```

1. 本地先严格匹配参数，核对 119 home 和 development。只调用已注册 Ability 的 `get_system_instruction()`，指令可能含站点风格，走 SSH 标准输入，不打印或写盘。不读取文章，不执行正式站点模型调用。
2. [119 入口](../deploy/ollama119/run.sh)再次校验模型与能力。使用固定 Cloud `e1fce95f` 镜像和单次隔离连接。[验证程序](../deploy/ollama119/connector.py)将合成正文和指令交给 `wordpress_operation.v1` 标准文本校验、输入转换、候选执行和输出规范化。模型选择不进入 WordPress 请求；不开放地址、密钥、任意模型、额外工具或写入。每次另有一次本地预热。
3. `up PASS` 要求精确命中、输出非空、双向计量、单条零价调用；关闭模型后使用相同指令和新临时库，`down PASS` 要求网络失败。两者都禁止重试和回退。缺参、错误模型、未知能力已验证拒绝；同步占锁时实测 `busy`。未运行 Addon 签名传输、编辑器 UI、共享业务路由或内容保存，不把测试替身当正式用量凭据。

2026-12-22 实机：标题 271 输入 / 18 输出，摘要 389 输入 / 15 输出；两项均 `up PASS`、`down PASS`，每次正常调用测试结算 0 元。结束后资源门禁显示 4 核 / 7 GiB 可用。离线 `tests/contract/test_119_ollama.py` 11 项通过，非编辑器验收。

[远端脚本](../deploy/ollama119/run.sh)放在个人目录 `~/npcink/ollama-smoke/run.sh`，`connector.py` 放入其 `connector/` 子目录。`connector/fixture.py` 为下方固定摘要的 `probe.py` 前 100 行（仅测试辅助定义，SHA-256 `f1098d868786b1c5fa08e0bf77158c576fc3e2b1b3a1f09c96ca2be3c888cc02`）。不要从未知文件抽取或载入。旧入口已备份 `run.sh.v1`；如需回退，取得维护授权和同一把锁、核对摘要后仅恢复入口，不重启共享服务。

## 为什么按需运行

[开发同步](119-development-migration-v1.md)要求识别全部运行中容器。额外常驻服务会阻断其他工作树同步。只保留 `dxy` 家目录 `~/npcink/ollama-smoke` 的模型文件、CPU 运行库、验证入口和个人引擎镜像；不改开发栈、模型代理、共享网络、供应商配置、索引或同步白名单。

按[共享机规则](119-rootless-development-pilot-v1.md)获得本次操作许可，在无同步任务时执行。运行期间占用同一把非阻塞锁；其他同步尝试可能提示忙，结束后重试，不抢锁。若资源门禁、镜像或模型摘要不符则停下核对。

```sh
ssh -F ~/.ssh/npcink-119.conf npcink-119 'cd ~/npcink/ollama-smoke && bash run.sh'
```

- 入口只用 Rootless Docker。`gate.py` 是 `5de97784` 的 `scripts/cloud119_remote.py` 副本，仅调用 `budget()`，要求至少满足 API 构建余量。规则更新后先复核副本，不能用历史快照绕过新门禁。
- Ollama 容器无外网、无发布端口，模型目录只读；1 CPU、2 GiB、单并发、2048 上下文。临时 Cloud 副本仅共享它的回环网络，0.75 CPU、768 MiB，独立临时 SQLite，无共享配置或密钥。使用已有开发地址 `http://127.0.0.1:11434/v1`，无需放宽地址准入。
- `probe.py` 复用 `710a4b40` 的 `tests/domain/test_runtime_provider_execution.py` 测试辅助逻辑，报价四项显式置零，执行候选链、适配器、预算结算及调用记录；路由候选、站点、用量接收器均为测试数据。固定镜像不会跟随正在开发的代码自动更新。

## 2026-12-22 实机记录

- 119 用户目录约 554 MiB（不含 Docker 镜像）。Docker Hub 直连超时，未改镜像源。采用 Ubuntu Base 24.04.5 amd64 导入独立镜像，挂载 conda-forge `ollama-0.40.23-cpu_h3b4c4e6_0`、libgcc / libstdcxx 15.2.0。Ubuntu、Conda 包与 Ollama registry 的模型各层均按发布摘要核对。仅使用 CPU 包，不使用未完成的 GPU 通用包下载。
- `qwen2.5:0.5b` 清单 SHA-256 `a8b0c51577010a279d933d14c2a8ab4b268079d44c5c8830c0a93900f1827c67`。最初只限 CPU 配额时推理引擎按宿主机开 48 线程，触发线程创建失败及超时，负载超过门禁时停止，恢复后显式限制推理和批处理各 1 线程。最终日志确认 1 线程，`ollama ps` 显示 458 MB、CPU、2048。
- 原生预热 HTTP 200；Cloud 副本通过 Responses 执行合成标题请求，非空结果，1 条调用，输入 43、输出 13 tokens，测试结算 0 元。停模型后新副本在无网络环境中请求同一地址，1 条 `provider.network_error`，两次均无重试、无回退。token 数不是固定断言。
- `--rm` 退出后恢复 13 个常驻服务，资源检查可用 4 CPU / 7 GiB，两类构建均可用。Cloud 健康 200，`wp119 option get home` 返回 `http://127.0.0.1:18020`。未切共享路由，未验证 WordPress 编辑器、共享 Admin 保存、真实账本或生产。若要验证完整编辑器链路，先确认隔离站点和单次专用路由，不能替换全站默认模型。
- 回退：不再调用即可。模型进程有 70 秒超时，脚本正常退出按本次完整 ID 停止；异常时先核对本次 ID 和归属，不按名称清理。文件及镜像保留，删除另行确认。

远端复跑文件 SHA-256（旧版入口为 run.sh.v1，不属于 Cloud 发布包）：

```text
4e12dd99b098b92d29e32981d51e6176f6e63dd8fcca34dac76f0933ffd1b0fa  run.sh
9b77061656013f04f8cfcbacb4e263e76ad09b676f879ed64c292be19193a69d  connector/connector.py
e30aeb10e0ceef8133e8f744c7137cb6804942749875b1ee37f5997fa75c3732  run.sh.v1
e21a1455101fbf7f173c35ae000ad6d5b89abf8fd6745a74f98d01261c25bd48  probe.py
bad3005b39ece7e0dca6bb89292c8ce96054af36de9907fc7fca95340eebff4d  gate.py
```

## 收尾前基线与重建决策

`8f99ee21` 的无参 `bash run.sh` 将 119 独有的 `probe.py` 送入 `710a4b40` 镜像；指定模型时使用 `e1fce95f` 和从前者手工截取的 `fixture.py`。两条入口都已实测，但 Git 缺少这两个辅助文件，机器丢失后无法照搬。仅更新文档摘要不能恢复执行逻辑。

计划保留两种调用及原镜像边界，让无参合成标题和指定模型共用已入库的验证驱动；从受审测试源码生成同一零价辅助模块。旧文件仅作回退，不改任何产品入口。应复跑无参、标题、摘要、拒绝路径、停机及释放检查。若固定镜像与新驱动不兼容，持锁恢复原 `run.sh` 和 `connector.py`；只有发现确实无法共用的契约差异才考虑重新拆分。
