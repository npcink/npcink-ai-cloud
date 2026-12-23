# 119 本地文本模型联通验证

仅测常驻小模型请看[最短检查](119-model-retirement.md#后续-ai-最短检查)。下文另起临时容器，验证固定版本 Cloud 连接器。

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

## 从仓库恢复验证工具

已有 119 环境只需复跑，不例行重装。以下为灾备说明，不是自动部署授权。按[共享机操作手册](119-rootless-development-pilot-v1.md)先核对 dxy、Rootless 引擎、资源与工作窗口。不要打印共享配置。**没有已审核的 Cloud 镜像或同步门禁时停止**；本工具不重建共享栈。

1. 在 M5 本仓根目录用 Python 3.12 运行下方命令，生成独立暂存目录。生成器仅从现有测试提取辅助定义并将测试报价四项置零，摘要不符时拒绝生成。先检查 `gate.py` 与实际同步规则一致，不能为通过而降级。

```bash
set -eu
out=$(mktemp -d)
mkdir "$out/connector"
cp deploy/ollama119/run.sh "$out/"
cp deploy/ollama119/connector.py "$out/connector/"
cp scripts/cloud119_remote.py "$out/gate.py"
python3.12 deploy/ollama119/fixture_source.py > "$out/connector/fixture.py"
```

2. 仅通过专用 SSH 把这四个文件按相同结构放入个人目录下的新暂存目录。比对下方摘要。运行目录为 `~/npcink/ollama-smoke`，权限 0700。更新前取得同一把 `~/npcink/.p2-cdb94abe.lock` 非阻塞锁，核对基线并备份，不覆盖未知变化。运行前释放维护锁，脚本自行加锁。正常复跑不需 `probe.py`、`run.sh.v1` 或私有配置。
3. 若运行资产也丢失，从以下公开来源恢复，先验 SHA-256，再解包。使用 `docker --context rootless import` 导入 Ubuntu Base amd64 文件；将三份 conda-forge `linux-64` 包的 `pkg-*.tar.zst` 依次解到 `cpu/`。模型清单从 `registry.ollama.ai/v2/library/qwen2.5/manifests/0.5b` 取回，核对下文摘要，原样保存至 `models/manifests/registry.ollama.ai/library/qwen2.5/0.5b`。按清单从同仓 `blobs/<digest>` 获取 config 和所有层，逐项验证长度与摘要，保存为 `models/blobs/sha256-<hex>`。禁止不匹配时换用相似标签。

```text
e77b6f10c2590cef872b33ee9f635a0e3fd1f57fb074c0e52b5c7f56147a0c86  ubuntu-base-24.04.5-base-amd64.tar.gz
f0d21b19ba480c052c3bdc79209ae573bcfa8ce9f31e94877ea0324fa1574b6d  ollama-0.40.23-cpu_h3b4c4e6_0.conda
e3b7bb287d1685b15781a6d9e3408d6ddaff23f5a1d0d6c0140619dd3950fe72  libgcc-15.2.0-he0feb66_20.conda
b5eadda8fb0df262f0d424c4a0c8c1c8d65d904ce622f07936c793ea1b8a39d9  libstdcxx-15.2.0-h934c35e_20.conda
```

4. [运行脚本](../deploy/ollama119/run.sh)按本机内容 ID 固定基础镜像和两个 `npcink-cloud-119-runtime` 镜像。无参版本为 `710a4b401bb6d328c87cac30613880a85b2ba73f`，指定模型版本为 `e1fce95fdb109c276f239a243f137f4a567a2ad9`。导入时间、构建差异可改变 ID。再导入后核对来源、版本标签及 ID，另行审查更新固定值并复测，不能自动跟随最新镜像。先验无参，再验标题、摘要、拒绝及释放路径。

## 为什么按需运行

[开发同步](119-development-migration-v1.md)要求识别全部运行中容器。额外常驻服务会阻断其他工作树同步。只保留 `dxy` 家目录 `~/npcink/ollama-smoke` 的模型文件、CPU 运行库、验证入口和个人引擎镜像；不改开发栈、模型代理、共享网络、供应商配置、索引或同步白名单。

按[共享机规则](119-rootless-development-pilot-v1.md)获得本次操作许可，在无同步任务时执行。运行期间占用同一把非阻塞锁；其他同步尝试可能提示忙，结束后重试，不抢锁。若资源门禁、镜像或模型摘要不符则停下核对。

```sh
ssh -F ~/.ssh/npcink-119.conf npcink-119 'cd ~/npcink/ollama-smoke && bash run.sh'
```

- 入口只用 Rootless Docker。`gate.py` 是 `5de97784` 的 `scripts/cloud119_remote.py` 副本，仅调用 `budget()`，要求至少满足 API 构建余量。规则更新后先复核副本，不能用历史快照绕过新门禁。
- Ollama 容器无外网、无发布端口，模型目录只读；1 CPU、2 GiB、单并发、2048 上下文。临时 Cloud 副本仅共享它的回环网络，0.75 CPU、768 MiB，独立临时 SQLite，无共享配置或密钥。使用已有开发地址 `http://127.0.0.1:11434/v1`，无需放宽地址准入。
- [辅助模块生成器](../deploy/ollama119/fixture_source.py)复用 `tests/domain/test_runtime_provider_execution.py` 测试辅助逻辑，报价四项显式置零，执行候选链、适配器、预算结算及调用记录；路由候选、站点、用量接收器均为测试数据。固定镜像不会跟随正在开发的代码自动更新。

## 2026-12-22 实机记录

- 119 用户目录约 554 MiB（不含 Docker 镜像）。Docker Hub 直连超时，未改镜像源。采用 Ubuntu Base 24.04.5 amd64 导入独立镜像，挂载 conda-forge `ollama-0.40.23-cpu_h3b4c4e6_0`、libgcc / libstdcxx 15.2.0。Ubuntu、Conda 包与 Ollama registry 的模型各层均按发布摘要核对。仅使用 CPU 包，不使用未完成的 GPU 通用包下载。
- `qwen2.5:0.5b` 清单 SHA-256 `a8b0c51577010a279d933d14c2a8ab4b268079d44c5c8830c0a93900f1827c67`。最初只限 CPU 配额时推理引擎按宿主机开 48 线程，触发线程创建失败及超时，负载超过门禁时停止，恢复后显式限制推理和批处理各 1 线程。最终日志确认 1 线程，`ollama ps` 显示 458 MB、CPU、2048。
- 原生预热 HTTP 200；Cloud 副本通过 Responses 执行合成标题请求，非空结果，1 条调用，输入 43、输出 13 tokens，测试结算 0 元。停模型后新副本在无网络环境中请求同一地址，1 条 `provider.network_error`，两次均无重试、无回退。token 数不是固定断言。
- `--rm` 退出后恢复 13 个常驻服务，资源检查可用 4 CPU / 7 GiB，两类构建均可用。Cloud 健康 200，`wp119 option get home` 返回 `http://127.0.0.1:18020`。未切共享路由，未验证 WordPress 编辑器、共享 Admin 保存、真实账本或生产。若要验证完整编辑器链路，先确认隔离站点和单次专用路由，不能替换全站默认模型。
- 回退：不再调用即可。模型进程有 70 秒超时，脚本正常退出按本次完整 ID 停止；异常时先核对本次 ID 和归属，不按名称清理。文件及镜像保留，删除另行确认。

远端复跑文件 SHA-256（旧版入口为 run.sh.v1，不属于 Cloud 发布包）：

```text
8202de169eeb8f0cca9bfd49425abeb2e1cc03a0efa5fcd471a734fda08401c0  run.sh
3cff24d8625d0606e6ec49d8881ca170e8ecf61128587fde06ad4b71b9ddb01a  connector/connector.py
f1098d868786b1c5fa08e0bf77158c576fc3e2b1b3a1f09c96ca2be3c888cc02  connector/fixture.py
e30aeb10e0ceef8133e8f744c7137cb6804942749875b1ee37f5997fa75c3732  run.sh.v1
e21a1455101fbf7f173c35ae000ad6d5b89abf8fd6745a74f98d01261c25bd48  probe.py
bad3005b39ece7e0dca6bb89292c8ce96054af36de9907fc7fca95340eebff4d  gate.py
```

## 收尾前基线与重建决策

`8f99ee21` 的无参 `bash run.sh` 将 119 独有的 `probe.py` 送入 `710a4b40` 镜像；指定模型时使用 `e1fce95f` 和从前者手工截取的 `fixture.py`。两条入口都已实测，但 Git 缺少这两个辅助文件，机器丢失后无法照搬。仅更新文档摘要不能恢复执行逻辑。

计划保留两种调用及原镜像边界，让无参合成标题和指定模型共用已入库的验证驱动；从受审测试源码生成同一零价辅助模块。旧文件仅作回退，不改任何产品入口。应复跑无参、标题、摘要、拒绝路径、停机及释放检查。若固定镜像与新驱动不兼容，持锁恢复原 `run.sh` 和 `connector.py`；只有发现确实无法共用的契约差异才考虑重新拆分。

### 收尾复核（2026-12-22）

无参与显式入口现已共用 `connector.py`。从仓库生成的 `fixture.py` 与此前实测副本逐字节一致，辅助类漂移时拒绝生成；远端 `run.sh`、驱动和门禁摘要与本地一致。旧入口和驱动备份在个人目录的 `baseline-8f99ee21/`，回退时将二者分别恢复为 `run.sh` 和 `connector/connector.py`，保留原 `probe.py`。没有重装基础镜像、重建整台机器或迁移业务数据。

119 复测无参、标题、摘要分别为 43/12、271/16、389/16 输入/输出 tokens。三组均有一次成功零价调用和一次停机网络失败，未重试、未回退。错误模型在本地及远端均被拒绝，未知能力在本地被拒绝。模型容器残留 0，Cloud 健康 200。离线 `test_119_ollama.py` 与 `test_cloud119.py` 合计 45 项通过。此前回执属于各自版本，不作为当前主线代码的效果证明。
