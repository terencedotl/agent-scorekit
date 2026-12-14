# Agent ScoreKit

[English](README.md) · [设计与复用](docs/design.md) · [文件规范](docs/files.md) · [回执适配](docs/adapters.md) · [宿主验证](docs/launch.md) · [Harbor 后端](docs/harbor.md)

Agent ScoreKit 1.0.0 用于比较智能体框架和插件配置。它冻结分配计划、核对实际运行条件、独立验收最终状态，并在同一批任务上比较严格通过率、成本和帕累托评分。离线评分无需联网、调用模型、安装复核 Skill 或启动服务。执行器负责跑任务，源码仓库另提供可选的宿主检查和 Harbor 后端。

## 通过 npm 安装

命令行工具需要 Node.js、npm 和已加入 PATH 的 CPython 3.12。启动器在 macOS 和 Linux 上调用 `python3.12`，在 Windows 上调用 `py -3.12`。本版本已在 Apple Silicon Mac 上使用 Node.js 24 和 CPython 3.12 验证，尚未验证 Linux 和 Windows。

```sh
npm install -g agent-scorekit@1.0.0
agent-scorekit --version
agent-scorekit demo out/comparison --panel configured
```

用浏览器打开 `out/comparison/report.html`。示例写完文件即退出。用 `agent-scorekit --help` 查看全部命令，用 `npm uninstall -g agent-scorekit` 卸载。也可从 [GitHub Release](https://github.com/terencedotl/agent-scorekit/releases/tag/v1.0.0) 下载发行包，再运行 `npm install -g ./agent-scorekit-1.0.0.tgz`。

npm 包提供离线评分命令。下文评分命令中的 `python3.12 -m agent_scorekit` 可替换为 `agent-scorekit`。[源码仓库](https://github.com/terencedotl/agent-scorekit) 另含示例生成器、可选 Harbor 执行器、宿主验证和项目 Skill。源码保留 `python3.12 -m harness_score` 入口和已有数据协议。

## 从源码运行

评分和合成数据示例使用本地项目副本和 CPython 3.12。无需安装 pip 依赖、Node、API 密钥或额外脚本。在项目根目录的 POSIX shell 中执行以下命令。程序写完文件即退出，没有服务地址。运行时可用 Ctrl+C 中止。

```sh
python3.12 --version
python3.12 -m agent_scorekit --version
python3.12 -m agent_scorekit --help
python3.12 -m agent_scorekit demo out/agent-scorekit
python3.12 -m unittest tests.test_scorecard tests.test_cli
```

用浏览器直接打开 `out/agent-scorekit/report.html`。点击方案名查看评分依据，点击 **Lost** 列查看相对基线退步的任务，点击 **Per pass** 列查看成本。切换资源只改变展示单位。`scorecard.json` 提供相同的数据，`report.md` 提供文本摘要，`report.json` 和 `attempts.jsonl` 保留完整分析和逐次记录。演示使用合成数据，默认重采样 10,000 次。输入或报告版本变化时使用新目录，重复写入只允许内容逐字节一致。HTML 内嵌任务标识和费用，请将真实实验数据和报告留在 Git 忽略的 `out/` 或 `.local/` 内。

## 复现实验

演示会生成下列命令需要的全部文件。真实实验应在执行前确定任务、干预条件、容忍界值、主要资源、保护条件、比较维度、权重、检验族、随机种子及停止规则。单独保存计划摘要。向外部执行器提供计划槽位和公开任务清单，单独保管验收答案。

```sh
D=out/agent-scorekit
python3.12 -m agent_scorekit freeze "$D/draft.json" --out "$D/plan.json"
python3.12 -m agent_scorekit validate "$D/plan.json" --tasks "$D/tasks.jsonl"
python3.12 -m agent_scorekit grade "$D/plan.json" "$D/receipts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out "$D/verdicts.jsonl"
python3.12 -m agent_scorekit validate "$D/plan.json" "$D/receipts.jsonl" "$D/verdicts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl"
python3.12 -m agent_scorekit score "$D/plan.json" "$D/receipts.jsonl" "$D/verdicts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out out/scorekit-reproduced
cmp "$D/report.json" out/scorekit-reproduced/report.json
cmp "$D/report.md" out/scorekit-reproduced/report.md
cmp "$D/report.html" out/scorekit-reproduced/report.html
cmp "$D/scorecard.json" out/scorekit-reproduced/scorecard.json
cmp "$D/attempts.jsonl" out/scorekit-reproduced/attempts.jsonl
python3.12 -m agent_scorekit reuse "$D/reuse.json"
```

状态验收器比较预先声明的字段、允许范围和严重违规项，不运行提交的代码。主观任务可以提供单独的外部盲评记录。仅有盲评时只做描述性分析。缺失槽位和核验故障会保留。执行失败、超时、耗尽预算均记为严格失败。验证命令检查结构并报告证据问题。退出码为 0 不能单独证明可比性。

对经过独立审计的留出实验，使用单独留存的摘要向 `score` 提供 `--pin`、`--audit-pin`、`--seal` 和 `--seal-pin`。[文件规范](docs/files.md) 说明了证据边界。本地计算摘要无法证明执行器身份。合成、历史、未核验或统计证据不足的面板均不能支持采用决策。

## 独立复核

普通演示的隔离状态为未知。以下独立示例生成与回执绑定的合成观察记录、截止封存文件、脱敏快照和复核费用记录。示例输出两个文件的字节摘要，以下 POSIX 命令用 `shasum` 核对本地往返过程。

```sh
D=out/sealed
python3.12 -m examples.review "$D"
python3.12 -m agent_scorekit review "$D/snapshot.json" --sha256 "$(shasum -a 256 "$D/snapshot.json" | cut -c 1-64)" --events "$D/events.json" --events-sha256 "$(shasum -a 256 "$D/events.json" | cut -c 1-64)" --out "$D/post"
python3.12 -m unittest tests.test_review -v
```

查看 `out/sealed/post/review.json`。再次复核同一份快照不会启动任务或增加被测费用。研究专用评分开销和封存后的复核开销分别列出。真实证据应使用独立取得的可信摘要。没有复核费用数据时同时省略两个事件选项。封存前暴露复核元数据、Skill 或答案，即使没有调用，也会使对应配对失去干净比较资格。保留原判分和成本。缺少同期证据时仅作描述性分析。详见[封存和复核](docs/files.md#sealed-isolation-evidence)。

## 比较与导入

```sh
python3.12 -m agent_scorekit demo out/panels --panel all
python3.12 -m examples.calibration
python3.12 -m examples.receipts g-harness out/g
python3.12 -m agent_scorekit adapt g-harness out/g/plan.json out/g/mapping.json out/g/trials.jsonl --manifest out/g/manifest.json --out out/g
python3.12 -m examples.receipts harbor out/harbor
python3.12 -m agent_scorekit adapt harbor out/harbor/plan.json out/harbor/mapping.json out/harbor/trials.jsonl --out out/harbor
TOY_SHA=$(python3.12 -m examples.pi_replay out/toy.zip)
python3.12 -m agent_scorekit replay out/toy.zip --sha256 "$TOY_SHA" --out out/toy-replay
```

可以单独选择 `--panel pi`、`dsh`、`native`、`harness`、`configured`、`context` 或 `upgrade`。快速诊断可增加 `--draws 101` 并使用新目录。Pi 面板包含未加载、已禁用、Trimmer、FreeHand、两种钩子顺序、SoL-Pi 和 Pi-CLM。DSH 演示使用虚构通用插件。受控跨框架比较和原生产品比较均涵盖 Pi、Codex、MiniMax Code、oh-my-pi 与 DSH。纯框架面板固定插件栈。配置系统面板固定实际模型、快照和路由，允许 Pi、Pi+TF、Pi+FT 与其他宿主共同对照。原生产品默认配置无法分离独立于模型的因果效应。所有演示均为假设场景。校准例子展示单条价格缺失时如何保留质量，同时阻止完整成本结论。

[适配指南](docs/adapters.md) 说明支持的 g-harness 清单及试验记录字段、Harbor v1 字段、独立补充证据、验收方法和不支持的结构。接入新执行器时，可直接生成与冻结槽位绑定的原生回执，或新增范围明确的文件转换器和反例测试。上游评分不能直接认定通过。预留金额与实付账单分开。回放压缩包仅用于机制诊断，不进行任务结果排名。

已获准使用私有文件时，将下列变量设为指定本地输入及独立提供的 SHA-256 摘要。公开演示跳过这组命令。

```sh
python3.12 -m agent_scorekit legacy "$EVIDENCE" --sha256 "$EVIDENCE_SHA" --cold-share 0.5 --out .local/history
python3.12 -m agent_scorekit replay "$REPLAY" --sha256 "$REPLAY_SHA" --out .local/mechanism
python3.12 -m agent_scorekit bridge "$MATRIX" --sha256 "$MATRIX_SHA" --out .local/bridge
```

`legacy` 区分 FreeHand 控制器批次、Sieve 最终标签与流程结果、Trimmer 传输汇总。冷缓存份额是假设的工作流比例。`replay` 核对五组槽位、输入行摘要、插件版本、实测顺序及请求汇总。无观察器时顺序保持为空。预期绕过也可能通过机制检查。这两类诊断不能证明任务通过、真实服务模型身份或实际节省。

`bridge` 核对单独的预检与校准压缩包。`slots.jsonl` 只含尚未授权的条件性分配，`attempts.jsonl` 只含独立的历史跨框架校准。首个合成析因算例仅校验算术，不做配对推断。各组记录不合并评分。后续如何绑定新面板见[适配指南](docs/adapters.md#preflight-and-cross-harness-calibration)。

单独选取获准的 FreeHand 0.2.0 压缩包。下列合成校验还需使用研究回归说明中指定的四个任务名称。两个增益任务共享一个簇，另选两个不同的簇，分别设置一次完整损失和一次仅冷缓存下的损失。

```sh
python3.12 -m agent_scorekit bridge "$CURRENT" --study freehand-0.2 --sha256 "$CURRENT_SHA" --out .local/current
python3.12 -m agent_scorekit pilot "$CURRENT" --sha256 "$CURRENT_SHA" --gain "$GAIN_A" --gain "$GAIN_B" --loss "$LOSS" --cold-loss "$COLD_LOSS" --out .local/pilot
```

新版预检逐行核对配置中的插件版本、顺序、对照及授权，不启动任何计划任务。试点校验使用真实计划中的配对、虚构结果和单独验收的评分样例。查看 `pairs.jsonl`、`draws.jsonl` 和 `report.md` 中按分配等权、按独立簇等权的结果。两个版本的记录分开保存。执行 `python3.12 -m unittest tests.test_pilot -v` 无需私有输入。

## 规划新的 Harbor 对比

在源码仓库里，从[题库预检](docs/harbor.md#plan-a-fresh-comparison)开始。规划智能体根据目标选择题组，预检会自动读取固定版本的题库，未指定目标时默认选取 `daily` 的 12 题。可以复用 Harbor 环境，也可以单独建一个 CPython 3.12 环境，只安装 PyYAML 来离线规划。

```sh
python3.12 -m venv .local/planner
P=.local/planner/bin/python
"$P" -m pip install PyYAML==6.0.4
"$P" -m runners harbor preflight --out out/daily
"$P" -m runners harbor preflight --profile research --no-model-judge --out out/research
"$P" -m runners harbor preflight --profile development --profile test_writing --out out/dev-tests
"$P" -m runners harbor preflight --task deepsynth/11 --samples 2 --out out/one
```

重复使用 `--profile` 或 `--task` 可按顺序合并去重。限制性题组 `no_model_judge` 和 `no_web_research` 与所选题目取交集，研究任务排除模型裁判后剩 3 题。用 `--agents arms.toml` 指定实际对比组。默认用 Nop 和 Oracle 两个规划对照组，各重复 1 次，日常题组共 24 个分配位置。执行前核对具体题目、数量、未知费用、服务依赖和原生评分规则，将 `preflight.json` 和打印的指纹保留在控制端。预检固定 Git 提交和题目目录，启动数为零，不授予下载、执行或付费许可。已有清单预检和离线评分无需 PyYAML。

### 执行与复验公开 Git 任务

阅读[公共任务执行说明](docs/harbor.md#run-published-git-tasks)，准备 `arms.toml` 和隔离的 Docker 运行环境。按需重复 `--task` 精确选题。下面三条命令分步执行。先检查预检输出，只有已获执行授权、无阻塞且显示 `explicit-public-gate` 时，才将保留的预检摘要赋给 `PREFLIGHT_SHA256`，单独执行第二条。它会下载原题、运行原生判卷器，并可能产生费用。用第二条输出的 `bundle_sha256` 设置 `BUNDLE_SHA256` 后可离线复验。

```sh
.venv/bin/python -m runners harbor preflight --task deepsynth/11 --agents arms.toml --check-runtime --out out/public-plan
.venv/bin/python -m runners harbor run out/public-plan --execute-public "$PREFLIGHT_SHA256" --out .local/public-job
python3.12 -m runners harbor verify .local/public-job --pin "$BUNDLE_SHA256" --out out/public-verified
```

原始记录保存在私有运行目录。查看 `report.json` 中逐题原始奖励和各基准汇总。缺失或无效奖励保留为未知。模型组需要单独提供受限凭据，个人登录状态不会自动继承。需要未配置的判卷服务、模拟器或其他运行环境的任务会明确显示阻塞原因。

## 可选的 Harbor 0.28.0 执行后端

[安装和执行指南](docs/harbor.md) · [本地 Docker 任务](docs/harbor.md#select-an-operators-local-task) · [外部历史记录](docs/harbor.md#import-standard-harbor-job-history)

静态预检、回执导入和封存复核无需安装 Harbor。可选的执行和运行时检查需要 macOS arm64、CPython 3.12、Seatbelt 和[固定版本的依赖](requirements-harbor.txt)。按照[隔离安装步骤](docs/harbor.md#installation-and-boundaries)，用 `uv` 将依赖一次性装入本地 `.venv`。使用新的输出目录。仅用标准库预检现有清单时省略 `--check-runtime`。

```sh
F=examples/harbor
D=out/harbor-counter
mkdir -p "$D"
python3.12 -m runners harbor preflight "$F/local.toml" --task-dir "$F/counter" --check-runtime --out "$D/plan" > "$D/check.json"
cat "$D/check.json"
```

核对冻结的任务、代理、计划和摘要。只有明确批准后，才使用下面独立的执行开关，在禁网环境中通过真实 Harbor 对合成计数器任务运行三次试验。该示例无需服务，不调用真实模型、插件或 Docker 工作负载。

```sh
APPROVAL=$(python3.12 -c 'import json,sys; print(json.load(sys.stdin)["preflight_sha256"])' < "$D/check.json")
python3.12 -m runners harbor run "$D/plan" --task-dir "$F/counter" --execute "$APPROVAL" --out "$D/job" > "$D/run.json"
cat "$D/run.json"
```

单独保留首次输出的 `bundle_sha256` 和 `seal_pin`。优先使用 `verify` 离线核对封存的原始试验，重新生成 Harbor 报告。复核不会启动新试验。

```sh
BUNDLE=$(python3.12 -c 'import json,sys; print(json.load(sys.stdin)["bundle_sha256"])' < "$D/run.json")
P="$D/verified"
python3.12 -m runners harbor verify "$D/job" --pin "$BUNDLE" --out "$P"
```

查看 `out/harbor-counter/verified/report.md` 中的原始奖励、功能检查、受保护字段变更、严格结果和 ATIF 可用情况。只有 Oracle 严格通过，实际账单和人工活跃时间仍未知。[独立复算](docs/harbor.md#preferred-offline-recheck) 使用导出的 `seal.json` 和原始 `seal_pin`，缺少封存证据时隔离状态为未知。显式执行 `python3.12 -m unittest runners.harbor_acceptance -v` 会另启三次计数器试验。

[固定的 Terminal-Bench 2.0 和 SWE-bench Verified 1.0 子集](docs/harbor.md#frozen-public-subsets) 也支持上述公共任务执行入口。`select` 可将自选本地任务绑定到原生 Oracle 或固定的镜像内离线代理。Docker 需要单独使用 `--execute-docker` 授权，并事先缓存镜像。该路径仅做了配置解析和授权检查。原生 Pi 不能证明 FreeHand 已启用，[授权核对](docs/harbor.md#plugin-evidence) 需要独立证据。本版本不执行 OSWorld-Verified 桌面任务。

## 可选的外部宿主验证

[宿主指南](docs/launch.md) 说明了隔离范围、固定入口及局限。下面第一条命令只导出静态能力目录、Harbor v0.28.0 的 `agents` 片段及 FrontierHarness CommandAgent 片段。这些导出的片段仅供配置参考。版本均写在 `kwargs.version`。CommandAgent 使用固定命令数组和带引号的 `INSTRUCTION_FILE`。须先核验镜像只允许本地操作，再启用显式保护开关。未绑定上游任务。

```sh
python3.12 -m runners bindings --out out/bindings
```

仅在已明确授权，且具备 macOS `sandbox-exec`、CPython 3.12、Node 24、托管的 Pi SDK 1.10.0 和 Codex CLI 0.177.3 时执行下列独立验证。每次启动使用新目录。两个真实宿主接收相同的合成输入并通过原生工具修改文件。Pi 使用内存响应，Codex 使用临时 IPv4 本机回环端口。禁止对外联网。复验重复使用已封存的结果，不新增启动。集成测试也会核对超时终止。

```sh
python3.12 -m runners hosts --out out/hosts
python3.12 -m runners verify out/hosts
python3.12 -m unittest runners.acceptance -v
```

### 本地 Pi 版本检查

对于已单独确认可信的本地 Pi 源码，请按[版本验证说明](docs/launch.md#measure-an-explicitly-authorized-pi-release)设置仓库根目录、完整提交 ID 和独立内容摘要。临时 SDK 客户端直接传入指定路径和授权。以下自选命令只在隔离环境内运行指定的被测插件版本。

```sh
python3.12 -m runners pi --freehand "$FREEHAND" 0.2.0 "$FH_REF" "$FH_SHA" --trimmer "$TRIMMER" 1.2.1 "$T_REF" "$T_SHA" --out .local/pi-release
python3.12 -m runners pi --freehand "$FREEHAND" 0.2.0 "$FH_REF" "$FH_SHA" --arm F --mode rpc --freehand-mode=feedback:openai/gpt-6.2-sol --out .local/pi-target
```

这组验证涵盖 P、T、F、TF、FT 及独立对照。`checks.md` 和 `feedback.json` 分列 JSON 与 RPC 授权、`off`、省略授权、本地 `on`、定向反馈、目标不符、已启用但无触发、Chat 与不支持的路径、实测顺序、精确召回和本地序列化副本。模型目录中的别名仅用于选择序列化方式。未真实调用模型、使用付费流量、证明远端送达或产生正式试点结果。

## 阅读报告

**帕累托评分**只在本次方案集合内有效。若另一方案在所有预先声明的目标上都不差且至少一项更好，它就支配当前方案。分数等于未支配当前方案的其他方案占比乘以 100。前沿方案可并列 100 分，缺少任一必要坐标时整组不评分。严重违规和受保护任务回退仍会单独阻止推荐。

**每次严格通过成本**按预定权重把全部尝试的消耗除以严格通过量。**共同通过成本**只在双方都严格通过且证据无异常的配对中等权比较。失败开销按原始消耗汇总。费用缺失时保留已知小计，缺失的合计或比率显示为横线。

- 先看计划覆盖、实际配置、已验证激活状态、证据缺口、功能结果和严格结果。控制器、缓存、预算、价格条件改变时分别建立新批次。
- 阅读双方通过、仅 A 通过、仅 B 通过、均未通过和未知的配对计数。检查丢失的通过项、各簇贡献、固定种子的分层整簇重采样区间、未定义次数及敏感性。报告分列单独效应、主效应、交互效应和顺序效应。
- C/W 纳入所有已尝试工作、重试、辅助调用及一次性分摊的共享开销。每项资源单独计算基线为 100 的吞吐指数。未知量保持为空。令牌、字节、目录估价、账单、经过时间和人类主动投入分别报告。复用窗口需要独立完成记录和同单位成本。
- 观测前沿仅比较完全相同分配上预先声明的维度。坐标缺失时不生成完整排名。质量界值、实质节省、严重违规、受保护用例和多重性另行决定是否满足采用条件。另列双轴投影和符合条件的方案。详见[决策规则](docs/design.md)。
- 配对研究 v1 要求 TF 同时对 P、T、F 通过六项联合界限。每个质量差下界必须高于 −5 个百分点，每次严格成功的运营美元成本比上界必须小于 0.90。质量区间触及界值时结论不确定，只有上界低于 −5 才判定损失。当前命令给出未做确认性校准的诊断百分位区间，不能据此正式选择组合、断言顺序等效或推荐通用默认配置。

## 项目内使用 Skill

在本项目内阅读 [skills/agent-scorekit/SKILL.md](skills/agent-scorekit/SKILL.md)，作为外部控制端的操作说明。不要让被测会话或其自动发现目录接触此文件。Skill 使用同一套离线命令，无需全局注册或安装。

## 许可证

Agent ScoreKit 采用 [Apache-2.0](LICENSE) 许可证。外部基准、模型、插件和服务受各自的许可及条款约束。
