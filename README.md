# xiaomi-notes-export

把小米笔记（小米便签）批量导出为本地 Markdown 的 Agent Skill：**导出 → 整理 → 校验 →（可选）分发**。
面向 AI Agent 设计：结构化输出、明确退出码、安全默认值，并在账号启用端到端加密时自动改走浏览器抓取。

## 为什么需要它

- 小米笔记没有官方批量导出，只能在手机上逐条分享；
- 换非小米手机时笔记搬不走；
- 长期不用的云端数据存在被清理的风险。

## 两条导出路径（自动分流）

| 账号类型 | 判定 | 路径 |
|---|---|---|
| 普通账号 | 正文为明文 | CLI 双轨导出（`mi-note-cli` 主用 / `mi-note-export` 兜底） |
| **E2EE 账号**（端到端加密 / 高级数据保护） | 正文以 `ARES` 开头的密文 | 浏览器读取已解密的 `.ProseMirror` 文本，**一次验证、会话常驻复用** |

判定方法与完整技术细节见 [`references/e2ee-browser-export.md`](references/e2ee-browser-export.md)。

## 快速开始

```bash
# 0) 环境体检
bash scripts/doctor.sh

# 1) 首次登录（用系统已装的 Chrome / Edge，不下载任何浏览器）
node scripts/login.js

# 2) 导出
bash scripts/export.sh                 # 普通账号：CLI 路径
node scripts/browser-export.js --out raw   # E2EE 账号：浏览器路径

# 3) 整理（生成索引、去重隔离）
python3 scripts/organize.py

# 4) 校验（完整性 + 元数据可信度）
python3 scripts/report.py
```

产物：

```
raw/          导出原样（只读）
organized/    INDEX.md + report.json + duplicates/
.state/       运行状态与导出结果
```

## 设计要点

- **只读云端**：不封装任何删除/回收站操作；导出不修改笔记。
- **`raw/` 只读**：整理、校验、分发层绝不写入 `raw/`。
- **零多余安装**：登录复用系统 Chrome/Edge；E2EE 路径只读浏览器渲染结果，不破解加密、不下载浏览器。
- **分发默认关闭**：`dispatch.enabled=false` + `dry_run=true` 双保险，需显式开启。
- **完整性可验证**：`report.py` 交叉核对「云端条数 vs 本地落盘数」，差异 > 0 即告警。

## 目录结构

```
├── SKILL.md                      Agent 入口（流程与硬约束）
├── README.md                     本文件
├── LICENSE                       MIT
├── .gitignore
├── assets/config.yaml            单一配置来源
├── scripts/
│   ├── doctor.sh                 环境体检
│   ├── login.js                  登录（Chrome→Edge，零下载）
│   ├── export.sh / export.py     双轨调度器
│   ├── browser-export.js         E2EE 账号浏览器抓取
│   ├── organize.py               整理（路径推导元数据、去重隔离）
│   ├── report.py                 完整性校验
│   ├── dispatch.py + dispatch/   分发（默认关闭）
│   ├── lib/config.py             零依赖配置解析
│   └── backends/                 两轨适配器
└── references/                   规格与手册
```

## 安装为 Skill

```bash
cp -r xiaomi-notes-export ~/.workbuddy/skills/
```

之后在任意会话中提及「导出小米笔记」即可触发。

## 已知限制

- 私密笔记需单独解锁，默认不导出；
- E2EE 账号每次重启电脑后首次导出仍需一次设备验证（会话不跨重启）；
- `created` 时间在 E2EE 路径下以文件 mtime 兜底（列表只显示「M月D日 HH:mm」，缺年份）；
- 云端文件夹为 0 时全部归「未分类」，不臆造层级。

## 许可

MIT
