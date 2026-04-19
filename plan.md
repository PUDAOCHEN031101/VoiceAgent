# 路线 C：工程师版「类 Siri」本地语音助手 — 实施计划

> 目标：麦克风 →（可选唤醒）→ 本地 STT → **云 LLM API**（工具调用，如硅基流动）→ **Windows 白名单执行** → 本地 TTS。  
> 原则：**WSL 负责 STT + 编排（代调云 API），Windows 负责采音与系统动作**；WSL↔Windows 用 `127.0.0.1`；LLM 走 **HTTPS 出网**。

### 文档与协作顺序（人与 A1）

- **过程与质量**（五段开发节奏、交付后四步深化、代码六法则、**进度事实源**）：见目录 **`docs/`**，**阅读顺序以 [`docs/README.md`](./docs/README.md) 为准**。  
- **技术里程碑与本架构**：仍以本文 `plan.md`（§0 起）为准；与 `docs/PROGRESS.md` 双写时，**模块是否交付以 `PROGRESS.md` 勾选状态为准**，架构与安全以本文为准。

---

## 0. 里程碑概览

| 阶段 | 交付物 | 完成标准 |
|------|--------|----------|
| M0 | 环境与网络基线 | Windows ↔ WSL 端口互通；防火墙不挡本机回环 |
| M1 | STT 管道 | 麦克风 → 音频片段 → 稳定文本（可按住说话） |
| M2 | 云 LLM + 工具协议 | 经 WSL `POST /agent` 转发后，模型能稳定输出 **JSON 工具调用**（schema 固定） |
| M3 | Windows 执行器 | 仅允许白名单动作；日志齐全 |
| M4 | TTS 闭环 | 执行结果可被朗读（可开关） |
| M5 |（可选）唤醒词 | hands-free；误触发可控 |
| M6 | 硬化 | 鉴权、危险操作二次确认、崩溃自恢复 |

---

## 1. 架构（固定这套，后续只换实现）

```mermaid
flowchart LR
  subgraph Win["Windows"]
    MIC[Mic / VAD]
    EXE[Action Executor\n127.0.0.1 白名单]
    TTS[TTS 播放]
  end
  subgraph WSL["WSL"]
    STT[STT 服务\nWhisper 系]
    AG[Agent 编排\nPOST /agent]
  end
  subgraph Cloud["公网 HTTPS"]
    API[云 LLM API\n硅基流动等]
  end
  MIC -->|WAV 或流式| STT
  STT -->|text| AG
  AG <-->|Chat/Tool| API
  AG -->|JSON tool calls| EXE
  EXE -->|可选摘要文本| TTS
```

**硬规则**

1. **执行器永远跑在 Windows**，只接受结构化命令（不要直接把自然语言交给 shell）。  
2. **WSL 只返回意图**（JSON），不直接 `rm -rf` 式碰 Windows。  
3. 所有 **本机**跨边界调用默认 **`127.0.0.1` + 随机本地 token**（Header 或 query），防局域网误触。  
4. **云 API Key** 仅放本机环境变量或密钥文件，**不进 git**；对上游日志避免回显完整用户句子的策略自定。  
5. 对「不可逆/高风险」动作（关机、删文件、改注册表、支付、打开带凭证的站点）必须 **二次确认**（例如先 TTS 问「确认吗」+ 第二次唤醒短语）。

---

## 2. M0：环境与网络基线

### 2.1 Windows

- [ ] 确认麦克风在 **设置 → 系统 → 声音 → 输入** 正常。  
- [ ] 确认 **隐私 → 麦克风** 对所用采集程序授权。  
- [ ] 选择一种「按住说话」热键方案（先别上唤醒词，降低变量）。

### 2.2 WSL

- [ ] 固定发行版与版本（例如 Ubuntu 22.04/24.04），避免依赖漂移。  
- [ ] 若希望 `localhost` 心智负担最低：评估 **WSL mirrored networking**（`%UserProfile%\.wslconfig`），改后 `wsl --shutdown`。  
  - 参考：`https://learn.microsoft.com/en-us/windows/wsl/networking`

### 2.3 连通性自检（必做）

- [ ] Windows `curl http://127.0.0.1:<wsl_port>/health` 能通。  
- [ ] WSL `curl http://127.0.0.1:<win_port>/health` 能通（若 NAT 不通，改用「Windows 主机 IP」方案并记录为固定配置）。  
- [ ] WSL 能 **HTTPS 访问云 API**（代理/防火墙按需放行）。  
- [ ] 记录：**STT 端口、Agent 编排端口**（本机 `POST /agent`）、**执行器端口** 到本文件末尾「运行配置表」；云 API 记 **Base URL + 模型名**（无本地端口）。

---

## 3. M1：STT 管道（先按住说话）

### 3.1 选型（二选一或都试，择优）

- **Whisper.cpp / faster-whisper / whisper-server**：偏服务化，易对接。  
- 先选 **短片段 WAV**（例如 3–15s）走 HTTP，别一上来就搞流式全双工。

### 3.2 部署位置决策（实测驱动）

- [ ] 同一小段音频分别在 **Windows 原生**与 **WSL** 跑一遍，记录 RTF（实时率）与稳定性。  
- [ ] 把 STT 固定到更快、更省心的那一侧（不要凭感觉）。

### 3.3 交付

- [ ] `POST /stt`：上传音频 → 返回 `{"text":"..."}`  
- [ ] 噪声门限、最大时长、空音频拒识（避免幻听）

---

## 4. M2：云 LLM + 工具协议（核心）

### 4.1 云 API（硅基流动等）

- [ ] 在 WSL 起 **Agent 编排服务**（小 HTTP 服务即可）：接收 `user_text`，按固定 **tools schema** 调云侧 **Chat Completions / OpenAI 兼容** 接口。  
- [ ] **API Key**：环境变量（如 `SILICONFLOW_API_KEY`）或 `~/.config/voice-agent/secrets`，权限 `600`，**永不提交仓库**。  
- [ ] **超时、重试、限流**：避免卡死；失败时返回可播报错误码或降级文案。  
- [ ] 选定 1–2 个 **明确支持 tool/function calling** 的云端模型做主线；必要时备一个更小/更便宜模型做降级。

### 4.2 工具 schema（先小后大）

**第一版只开放 5–8 个工具**，例如：

- `open_url`  
- `launch_app`（只允许清单内路径）  
- `type_text`（默认关闭或强确认）  
- `media_volume`（步进调节）  
- `run_script`（只允许指定目录下的 `.ps1`）  
- `clipboard_set`（可选，默认关闭）

每个工具字段全部 **enum / pattern 约束**，避免模型胡写路径。

### 4.3 交付

- [ ] `POST /agent`：`{ "user_text": "..." }` → 返回  
  - 要么 `{"tools":[...]}`  
  - 要么 `{"reply":"...","tools":[]}`（闲聊不误触发）  
- [ ] 单轮对话里 **最多执行 N 次工具**（防死循环）。

---

## 5. M3：Windows 执行器（安全边界在这里）

### 5.1 进程形态

- [ ] 本地常驻服务：仅监听 `127.0.0.1`  
- [ ] 启动时生成 token，写入 `%LOCALAPPDATA%\...` 供本机客户端读取（或手动配置）

### 5.2 白名单实现要点

- [ ] `launch_app` 只能映射到 **预置别名 → 绝对路径**（例如 `edge` → `msedge` 或固定路径）  
- [ ] `run_script` 只允许 `C:\VoiceAgent\scripts\*.ps1`  
- [ ] 所有动作写 **append-only 日志**（时间、工具名、参数 hash、结果）

### 5.3 交付

- [ ] `POST /execute`：接收工具 JSON → 执行 → 返回 `{"ok":true,"detail":"..."}`  
- [ ] 异常不泄露敏感路径给上游（返回规范化错误码）

---

## 6. M4：TTS 闭环

- [ ] 选 Piper（完全本地）或系统 TTS（集成快）  
- [ ] 只对「需要确认」与「执行结果摘要」播报，避免骚扰  
- [ ] 音量与播放设备可选（耳机/扬声器）

---

## 7. M5（可选）：唤醒词 / hands-free

- [ ] 先 Windows 侧做 VAD + 唤醒（降低 WSL 音频坑）  
- [ ] 误唤醒策略：唤醒后 **8–12 秒**内没听到有效命令则退出  
- [ ] 夜间模式：自动关闭持续监听

---

## 8. M6：硬化清单（上线自用前必过）

- [ ] 危险工具默认关闭 + 二次确认  
- [ ] token 轮换与文件权限  
- [ ] 执行器崩溃自重启（任务计划程序 / nssm 等）  
- [ ] 资源上限：STT、**对云 API 的并发/队列/超时**、Agent 单实例  
- [ ] 备份：配置文件与脚本目录纳入 git（**密钥与 `.env` 真文件不进库**，仅示例 `.env.example`）

---

## 9. 推荐目录布局（示例）

```text
C:\VoiceAgent\
  bin\           # 执行器可执行文件
  scripts\       # 允许被调用的 PowerShell（白名单目录）
  logs\          # 日志
  config\        # aliases.json, policies.json

\\wsl$\<Distro>\home\<you>\voice-brain\
  stt/           # STT 服务代码与模型缓存
  agent/         # 编排：prompt、tool schema、调云 API 的客户端代码
```

---

## 10. 运行配置表（实施时填写）

| 服务 | 绑定地址 | 端口 | 所在 OS | 备注 |
|------|----------|------|---------|------|
| STT | 127.0.0.1 | | Windows / WSL | |
| Agent（编排+调云） | 127.0.0.1 | | WSL | 对外仅本机；内含云 Base URL / 模型名 |
| 云 LLM | HTTPS | — | 公网 | 如 api.siliconflow.cn（以官方为准） |
| Executor | 127.0.0.1 | | Windows | |
| TTS | | | Windows | |

---

## 11. 下一步（你选完我就能帮你细化到「接口 JSON 样例」级）

1. 你要 **按住热键** 还是 **唤醒词** 作为第一版交互？  
2. STT 跑 **Windows 还是 WSL**（GPU 给 STT 即可；LLM 已走云，不再占本机显存做推理）。

把答案补在本文件末尾「决策记录」即可。

---

## 12. wow-harness 协作约束（AI 工作流与本仓对齐）

本仓若使用 [wow-harness](https://github.com/NatureBlueee/wow-harness)（或兼容 fork）做 **Hook / Validator / 状态机** 治理，须遵守以下约定；**未安装 harness 时本节不阻塞语音助手功能开发**，仅作为「一旦接入」的契约。

### 12.1 项目判定

- 以仓库内是否存在 **`.wow-harness/MANIFEST.yaml`**（或上游文档规定的等价标记）作为 **「已接入 wow-harness」** 的判据；工具脚本向上查找该文件以决定是否启用 harness 路径。

### 12.2 运行时目录（真相源）

- **正式运行时真相源**：**`.wow-harness/state/`**（metrics、guard、proposals、logs、progress、`risk-snapshot.json`、`completion-proposal.json` 等，语义与上游仓库一致）。
- **兼容镜像目录**：**`.towow/`**（仅过渡期）；允许双写，但 **禁止新增「只写 `.towow/`、不写 `.wow-harness/state/`」的新逻辑**。
- 淘汰 `.towow/` 的前提：代码中不再以 `.towow/` 为主路径、Claude/Cursor hooks 全链路验收通过、至少一个稳定周期无回归，并在本文件「决策记录」与相关 runbook 中 **显式标注兼容期结束**。

### 12.3 Cursor / Claude 与重复执行

- 若本仓存在 **项目级** `.cursor/hooks.json` 或 `.claude/settings.json` hooks：须与 **全局 harness 分发器** 协调，遵循 **「有项目级则全局让位，无项目级则由全局接管」**，避免同一事件 **重复跑两套 hook**。

### 12.4 仓库与依赖形态

- **默认不把 `vendor/wow-harness` 作为子模块推入远程**（除非团队显式决策并文档化）；优先采用上游推荐的 **drop-in / adapt** 安装方式，或独立 fork 实验后再合并策略。
- **API Key、`.env`、密钥文件** 仍遵守 §1 硬规则：不进 git，不与 harness 状态目录混放为可提交产物。

### 12.5 文档分工

- 本 `plan.md`：**语音助手里程碑与架构** 仍以 §0–§11 为主。
- harness 自带的 ADR、registry、skill 清单：跟随 **`.wow-harness/`** 与上游文档；若接入完成，在下方「决策记录」中 **一行注明** harness 来源（上游 URL / 本地 fork 路径）即可。

---

## 决策记录

- 路线选择：**C（拼装）**  
- **LLM：云 API**（当前约定：**硅基流动**；OpenAI 兼容接口 + 自选支持 tool 的模型名）。  
- 交互方式（待填）：  
- WSL 发行版/版本：**Ubuntu 24.04（WSL2）**（已在本机使用，实施时保持即可）  
- **STT / GPU**（待填）：Windows / WSL（仅影响 Whisper 类部署位置）  
- **wow-harness**：**已接入**（来源：本机 `~/project/wow-harness`，经 `phase2_auto.py --scope explicit --projects <本仓>` 安装；`.wow-harness/MANIFEST.yaml` 已存在）。  
  - **Cursor**：仓库根 `/.cursor/hooks.json` 调用同仓内的 `scripts/install/wow_agent_dispatch.py`（与全局 `~/.wow-agent-hooks/` 分发器对齐；若本机曾装全局 Cursor hooks，二者择一即可，避免重复策略）。  
  - **路径说明**：文档中的 `/project/VoiceAgent` 在无权限创建 `/project` 的机器上等价于 **`/home/<you>/project/VoiceAgent`**（本机当前即 `~/project/VoiceAgent`）。  
