# OrderShift

![License](https://img.shields.io/github/license/Ying136282/OrderShift) ![Release](https://img.shields.io/github/v/release/Ying136282/OrderShift) ![Platform](https://img.shields.io/badge/platform-Windows%2010%2B-0078D4)

![OrderShift Governance Cockpit](docs/screenshot/four_grid.png)

**Put governance on every team's desktop.**

> An open-source governance platform for AI teams — rooms are departments, ledgers are the audit trail, and nothing executes until you sign off.

## Why: govern AI by rules, not by pleading

1. **Constitution first** — Write your team's constitution into a gate: violations are blocked automatically, not begged away in prompts.
2. **5000 years of statecraft** — Your AI team is a digital bureaucracy. Run it like a state: time-tested governance structures, plugged in as parameters.
3. **You reign, not rule** — You keep exactly one action: the red-ink approval. AI proposes, you sign; nothing runs before your signature. The right to sign off is never delegated.
4. **Hard/soft boundary** — Morality goes in prompts (soft); law goes in the gate (hard). Hard constraints are never delegated to a persuadable prompt layer.

## Quick start

1. Download the installer from GitHub Releases — double-click and run (Windows 10+)
2. Pick a dynasty template: Qin / Han / Tang / Song / Ming
3. Answer a few questions about what your AI team does
4. The AI fills in the setup; you approve with one confirmation
5. Ignition: roles work, actions pass the gate, everything is logged — violations get blocked in real time

## Five-minute constitution (v0.3.0)

The app ships with a usable default constitution + house rules (HR-01~05) built in — new users don't start from zero:

Download → install → configure LLM → draft a house rule in the Council Hall → sign it into law. Your first house law is live in five minutes.

- On first launch the default world is copied into your data folder (`ORDERSHIFT_DATA_DIR`, default `D:\OrderShift-data\world\`) as your editable starting point
- Legislative flow in the Council Hall: draft → Speaker review (LLM argues the *other* side) → your red-ink verdict (approve / reject / hold) → saved to disk
- The constitution's axiom layer is read-only — your legislative freedom covers house rules and clauses only

## Repository layout

- `src/` — all code (UI, gate engine, tool executors, routing)
- `templates/` — five dynasty templates (Qin · Han · Tang · Song · Ming)
- `default_world/` — the built-in default constitution, house rules and world (your starting point)
- `examples/` — demo world with fake data, runnable standalone
- `start.bat` — source-mode fallback
- `config.example.yaml` — placeholder config

## License

Apache-2.0

---

[中文说明见下方 / Chinese version below](#ordershift中文)

# OrderShift（中文）

**把「治理」装进每个团队的桌面。**

> 给 AI 团队立规矩的治理平台——软件免费开源，建账服务收费。

## 为什么：管 AI 不靠劝，靠制度

1. **立宪** —— 给 AI 团队立宪法、家法，写进闸门，越界自动拦截，不靠提示词求它别乱来。
2. **五千年移植** —— 你的 AI 团队就是一家数字官僚机构。治它如治国：五千年治理建制，直接搬进参数。
3. **家主主位不主事** —— 你只保留一个动作：批红。AI 提案，你签字，签字之前什么都不执行。签发权永不让渡。
4. **软硬分界** —— 道德进提示词（软），法律进闸门（硬）。硬约束不托付给可以被引导的提示词层。

## 五步上手（v0.1.0 发布时附真命令）

1. 下载安装包（GitHub Releases，双击即用）
2. 选一套朝代骨架：秦制 / 汉制 / 唐制 / 宋制 / 明制
3. 答几个问题：你的 AI 团队干什么活
4. 建账：AI 按骨架填好设置，你批一个「确认」
5. 点火运行：岗位干活、过闸、留痕，越界拦截随时可看

## 五分钟立宪（v0.3.0）

应用自带一部可用的默认基本法（默认宪法 + 家规 HR-01~05），新用户不从零开始：

> 下载 → 装好 → 配 LLM → 打开议事厅改一条家规 → 批红生效。你的第一部家法五分钟上线。

- 首启动自动把默认世界三件落到你的数据目录（`ORDERSHIFT_DATA_DIR`，缺省 `D:\OrderShift-data\world\`）作可编辑初稿
- 议事厅立法四步：起草递案 → 议长席审议（LLM 反面说理）→ 家主批红（准/驳/缓）→ 生效落盘
- 宪法公理层只读不可改——立法自由度止于家规/条款级

## 目录

- `src/` —— 全部代码（界面、闸门引擎、工具执行器、路由）
- `templates/` —— 五朝骨架（秦·汉·唐·宋·明）
- `default_world/` —— 内置默认基本法三件（宪法/家规/世界·新用户真实起点）
- `examples/` —— 明制示例世界（假数据，可独立运行）
- `start.bat` —— 源码路径兜底
- `config.example.yaml` —— 假值配置

## 许可

Apache-2.0。代码全开，参数与判例工艺闭源。

> 免责声明：外部品装进你的世界时走你自己的工部/闸层——白名单自建，勿抄本仓白名单为默认值（本仓白名单数据不出仓）。
