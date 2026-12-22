# 119 本地文本模型联通验证

用途：不连接 M4 或付费模型，用合成标题请求检查真实推理。不是效果评测、常驻供应商或生产部署模板。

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

远端复跑文件 SHA-256（仅在个人目录，不属于 Cloud 发布包）：

```text
e30aeb10e0ceef8133e8f744c7137cb6804942749875b1ee37f5997fa75c3732  run.sh
e21a1455101fbf7f173c35ae000ad6d5b89abf8fd6745a74f98d01261c25bd48  probe.py
bad3005b39ece7e0dca6bb89292c8ce96054af36de9907fc7fca95340eebff4d  gate.py
```
