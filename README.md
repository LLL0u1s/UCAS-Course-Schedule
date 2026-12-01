# UCAS-Course-Schedule

[![CI](https://github.com/LLL0u1s/UCAS-Course-Schedule/actions/workflows/ci.yml/badge.svg)](https://github.com/LLL0u1s/UCAS-Course-Schedule/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

基于 **GitHub Actions** 定时抓取中国科学院大学（UCAS）轻新课堂周课表，自动生成兼容 Apple 日历 / Google 日历 / Outlook 的 `.ics` 订阅链接。

**无需电脑开机 · 无需本地定时脚本 · 无需授予系统日历权限 · iPhone / iPad / Mac / Android 多端自动同步。**

---

## 核心特性

- **全自动云端同步**：默认每天北京时间 **22:00** 自动抓取最新课表并发布，也支持随时在 GitHub Actions 手动一键触发。
- **动态滚动窗口 + 历史课程永久保留**：默认自动抓取 `今天 - 30 天` 至 `今天 + 180 天` 的课表，跨学期无需手动修改日期；同时自动保留私有快照中所有早于当前窗口的历史课程，过去上过的课不会从日历中消失（也可通过变量设定按天自动清理）。
- **连堂合并 + 可选课前提醒**：自动合并同日连堂/重叠课程；默认不内嵌提醒（交由日历客户端统一设置），支持一键开启课前 **15 分钟**（或自定义分钟数）提醒。
- **课程变动智能识别与私密推送**：自动将同课程在同日或 ±7 天内的删增配对为字段级变更（例如「教室变更」「教师变更」「调课改时间」），支持通过 **Bark（iOS）**、**ntfy** 或自定义 **Webhook** 实时推送提醒。
- **防误清空保护**：若教务接口临时异常返回 0 门课程，自动拦截发布并保留线上旧课表，避免日历被意外清空。
- **双托管模式 + 隐私保护**：同时支持 **GitHub Pages** 与 **GitHub Secret Gist**；在公开仓库运行时自动脱敏日志并加密历史快照分支。
- **模板自动更新 + 60 天防暂停保活**：无需配置额外 Token——每日课表同步时自动加载模板最新代码，每周自动同步仓库代码文件并通过单测校验；若连续 45 天无新提交自动推送轻量保活提交并刷新定时任务，避免 GitHub 60 天无活动自动停用 `schedule`。

---

## AI Agent 一句话自动配置（最省事）

如果你正在使用支持终端工具的 AI Agent（如 **Claude Code**、**Codex**、**Cursor**、**Antigravity** 等），且本机已安装并登录 GitHub CLI（`gh auth login`），直接复制下面这段话发给 Agent，即可全程自动完成私有仓库创建、方案匹配、配置与首次同步验证：

```text
使用此模板 https://github.com/LLL0u1s/UCAS-Course-Schedule ，帮我配置我自己私有的课表日历订阅：请先读取仓库 README，根据我的 GitHub 账号类型选择最合适的私有托管方案（GitHub Pro/学生包用私有仓库 + GitHub Pages，Free 用私有仓库 + Secret Gist），通过 gh CLI 创建或更新私有仓库、引导我安全配置凭据与可选的课前提醒/变动推送、触发首次同步并验证部署，最后把可直接订阅的日历链接发给我。
```

> [!TIP]
> 如果不希望在对话中直接输入学号与密码，可让 Agent 建好私有仓库后停下，自行在仓库 `Settings → Secrets and variables → Actions`（或本地终端 `gh secret set`）录入 `UCAS_USERNAME` 与 `UCAS_PASSWORD`，再让 Agent 继续触发同步和验证。手动部署请直接看下方分步教程。

---

## 第一步：选择适合你的部署方式（必看）

所有方案的**功能完全一致**（历史保留、提醒、推送、日历订阅 100% 相同），区别仅在于你的 GitHub 账号类型与隐私需求：

| 方案 | 适用人群 | 创建仓库方式 | 托管方式 | 课表隐私 | 配置难度 |
|---|---|---|---|---|---|
| **方案 1（最推荐）** | 拥有 **GitHub 学生包** 或 GitHub Pro<br>（国科大 `@mails.ucas.ac.cn` 邮箱可免费申请学生包） | 点右上角 **Use this template** → 选 **Private（私有）** | GitHub Pages | **最高**（全链路私有，仅持有随机链接可访问） | 极简（无需 PAT） |
| **方案 2（免费账号推荐）** | **GitHub Free 免费账号**（不想公开课表） | 点右上角 **Use this template** → 选 **Private（私有）** | Secret Gist | **最高**（全链路私有，仅持有 Gist 链接可访问） | 多 1 步（需建 Gist 和 Token） |
| **方案 3（仅测试 / 不介意公开）** | GitHub Free 免费账号且不介意课表可见 | 直接点 **Fork**（必为公开仓库） | GitHub Pages | **较低**（见下方隐私说明） | 极简（无需 PAT） |

> [!WARNING]
> **为什么更推荐「Use this template → Private」而不是直接 Fork？**
> - GitHub 不允许将公开仓库的 Fork 改为私有。
> - 如果你在**公开仓库**中运行 GitHub Pages，尽管学号、密码、推送地址存在加密 Secrets 中**绝对安全**，且本项目会自动脱敏日志并加密 `state` 快照分支，但 GitHub Actions 上传的 `github-pages` 构建产物包仍允许其他已登录 GitHub 的用户下载，从而看到你的课表内容。
> - 使用 **Use this template → Private** 创建私有副本（方案 1 或方案 2），即可彻底避免他人查看仓库、日志、构建产物或课表。

---

## 5 分钟快速部署教程

### 1. 创建你自己的仓库

- **推荐（方案 1 / 方案 2）**：点击本页右上角绿色按钮 **`Use this template`** → **`Create a new repository`**，仓库名任填（如 `UCAS-Course-Schedule-private`），可见性选择 **`Private`**，点击创建。
- **次选（方案 3）**：直接点击右上角 **`Fork`**。

> 提示：通过 `Use this template` 创建的仓库默认启用 Actions；通过 `Fork` 创建的仓库需进入新仓库的 **`Actions`** 标签页点击 **`I understand my workflows, go ahead and enable them`** 启用工作流。

---

### 2. 配置仓库 Secrets

进入你新建仓库的 **`Settings`** → **`Secrets and variables`** → **`Actions`** → **`Secrets`** → 点击 **`New repository secret`**，按你选择的方案填写：

#### 所有方案必填（UCAS 轻新课堂登录凭据）

| Secret 名称 | 说明 |
|---|---|
| `UCAS_USERNAME` | 你的国科大学号 |
| `UCAS_PASSWORD` | 轻新课堂登录密码（未修改过一般为初始密码，可在手机端「轻新课堂」App 验证） |

#### 若选 GitHub Pages 模式（方案 1 / 方案 3）

| Secret 名称 | 说明 |
|---|---|
| `ICS_SECRET_PATH` | 随机生成的 8–128 位字母/数字路径（不含或含 `.ics`），用于防止他人猜测你的订阅链接 |

可用下面任意一行命令在本地终端生成 32 位随机字符串作为 `ICS_SECRET_PATH`：

```bash
# macOS / Linux（Python）
python3 -c "import secrets; print(secrets.token_hex(16))"

# macOS / Linux（OpenSSL）
openssl rand -hex 16

# Windows PowerShell
-join ((1..16) | ForEach-Object { '{0:x2}' -f (Get-Random -Maximum 256) })
```

配置完 Secret 后，还需启用 GitHub Pages：
- 进入你仓库的 **`Settings`** → **`Pages`** → **`Build and deployment`** → **`Source`** 下拉框选择 **`GitHub Actions`**。

#### 若选 Secret Gist 模式（方案 2 · 免费私有仓库推荐）

1. 访问 [https://gist.github.com](https://gist.github.com)，新建一个 Gist：
   - **Filename**：填 `course.ics`
   - **内容**：随便填一行占位文字（如 `placeholder`）
   - 点击右下角下拉箭头，选择 **`Create secret gist`**（务必选 **Secret** 而非 Public！）
   - 创建后复制浏览器地址栏末尾的 ID（例如 `https://gist.github.com/你的用户名/a1b2c3d4e5f6...` 中的 `a1b2c3d4e5f6...`）。
2. 访问 [GitHub Personal Access Tokens (classic)](https://github.com/settings/tokens/new)：
   - **Note**：填 `ucas-schedule-gist`
   - **Expiration**：建议选较长期限或 `No expiration`
   - **Scopes**：**仅勾选 `gist`** 一项即可（最小权限原则）
   - 点击生成并复制 `ghp_...` 开头的 Token。
3. 在仓库 Secrets 中添加以下两项（**无需**设置 `ICS_SECRET_PATH`，也**无需**开启 GitHub Pages）：

| Secret 名称 | 说明 |
|---|---|
| `GIST_ID` | 上一步创建的 Secret Gist ID |
| `GIST_TOKEN` | 仅勾选了 `gist` 权限的 Personal Access Token |

---

### 3. 首次手动运行（建议顺手补录本学期开学至今的课表）

1. 进入你仓库的 **`Actions`** 标签页 → 左侧点击 **`Sync UCAS Course Schedule`**。
2. 点击右侧 **`Run workflow`** 下拉按钮：
   - 如果想把本学期开学至今（早于 30 天前）的课表也一并收录进历史，在 **`start_date`** 填入开学日期（例如 `2026-09-01`），其余保持默认；
   - 点击绿色 **`Run workflow`**，等待约 30–50 秒变为绿色对勾即可！
3. 以后每天北京时间 **22:00** 自动同步时，系统会自动保留早于当前滚动窗口的全部历史课程，无需再手动指定日期。

---

## 获取订阅链接并添加到日历

### 订阅链接格式

- **GitHub Pages 模式**：
  ```text
  webcal://<你的GitHub用户名>.github.io/<你的仓库名>/<你的ICS_SECRET_PATH>.ics
  ```
  > 若客户端不支持 `webcal://`，把开头的 `webcal://` 改成 `https://` 即可。
- **Secret Gist 模式**：
  ```text
  https://gist.githubusercontent.com/<你的GitHub用户名>/<你的GIST_ID>/raw/course.ics
  ```
  > 注意：URL 中 `/raw/` 后面**不要**带长串 commit hash，直接写 `/raw/course.ics` 才能永久自动指向最新版本！在 Apple 日历中也可将 `https://` 替换为 `webcal://`。

### 各大平台对 URL 动态订阅的支持概览

> 注意区分「**URL 动态订阅**（源日历更新后手机自动同步变化）」与「**静态 `.ics` 导入**（仅导入当前快照，后续调课不会自动更新）」。

| 平台 | 原生日历动态 URL 订阅 | 说明与推荐方案 |
|---|---|---|
| **Apple**（iOS / iPadOS / macOS） | ✅ 原生完美支持 | 直接支持 `webcal://` / `https://` 动态订阅，存至 iCloud 可自动同步全部苹果设备 |
| **Android**（小米、OPPO/一加、vivo、荣耀、三星、Pixel 等） | ❌ / ⚠️ 普遍不可靠 | 大多数系统日历无通用 URL 动态订阅入口（少数虽有「URL 导入」，但多为一次性导入或刷新不稳定）。推荐使用下方 **ICSx⁵ 桥接原生日历**，或 **Outlook / Google 日历网页版中转** |
| **HarmonyOS**（华为鸿蒙） | ❌ / ⚠️ 随版本差异大 | **HarmonyOS 4 及以下**（兼容安卓）直接使用下方安卓通用方法（ICSx⁵ / Outlook 中转）；**HarmonyOS 5+ / NEXT（纯血鸿蒙）**无法直接安装安卓 APK，推荐用 **Outlook 网页版订阅**或支持 CalDAV 的日历服务中转 |

---

### Apple 设备订阅步骤（macOS / iPhone / iPad）

- **macOS 日历（推荐，一次订阅全苹果设备同步）**：
  1. 打开「日历」App → 顶部菜单栏 **`文件`** → **`新建日历订阅…`**；
  2. 粘贴上方订阅链接 → 点击「订阅」；
  3. **位置**选择 **`iCloud`**（所有登录同一 Apple ID 的 iPhone / iPad 会自动同步该订阅日历）；
  4. **自动刷新**建议选择 **`每小时`** 或 **`每天`**。
- **iPhone / iPad 日历**：
  - 打开「日历」→ 底部 **`日历`** → **`添加日历`** → **`添加订阅日历`** → 粘贴订阅链接并点击「订阅」。

---

### 安卓通用动态订阅方法

#### 方法一：ICSx⁵ 桥接原生系统日历（最推荐 · 全安卓通用）

[ICSx⁵](https://icsx5.bitfire.at/) 是开源的安卓日历订阅同步器（由知名开源项目 DAVx⁵ 团队维护），能把任意 `https://...ics` 链接直接注册为安卓系统日历账户——**课表会直接显示在你手机自带的日历 App 和桌面小组件里**，并按设定频率后台自动更新。

1. **下载安装**：推荐从 **[F-Droid](https://f-droid.org/packages/at.bitfire.icsdroid/)** 下载免费开源版（或在 Google Play 获取）。
2. **添加订阅链接**：
   - 打开 ICSx⁵ 并授予**日历读写权限**；
   - 点击右下角 **`+`**，粘贴你的 `https://...ics` 订阅链接，填写日历名称（如 `UCAS 课表`）并选好颜色；
   - 在 ICSx⁵ 设置中调整同步间隔（例如每 `4 小时` 或每 `12 小时` 同步一次）。
3. **在系统日历中勾选显示**：
   - 打开手机自带的「日历」App → 进入 **`日历账户 / 显示日历 / 管理日历`** → 勾选刚添加的 `UCAS 课表` 账户。
4. **国产手机防杀后台设置（确保自动更新）**：
   - 国产 ROM 省电策略较严，建议在系统设置中对 **ICSx⁵** 开启：**允许自启动** + 电池/省电策略设为 **`无限制 / 允许后台运行`**（小米、华为、OPPO、vivo 均建议在应用信息里设置一次，必要时在最近任务卡片下拉加锁）。

#### 方法二：Microsoft Outlook 网页版中转（国内直连稳定 · 免折腾保活 · 兼容纯血鸿蒙）

如果不想装同步工具、不想折腾国产手机后台保活，或者使用 **HarmonyOS NEXT（纯血鸿蒙）**：

1. 电脑或手机浏览器登录 [Outlook 日历网页版](https://outlook.live.com/calendar/)；
2. 左侧点击 **`添加日历`** → **`从 Web 订阅`** → 粘贴 `https://...ics` 订阅链接，输入日历名称并点击导入；
3. 在手机上安装 **Microsoft Outlook** App 登录同一微软账号即可查看；或在安卓系统日历中添加 Exchange / Outlook 账户并开启日历同步。
   > 注：Outlook 云端拉取外部 `.ics` 的刷新间隔通常在数小时至 24 小时之间，适合对即时刷新要求不高的同学。

#### 方法三：Google 日历网页版中转（适合有稳定国际网络环境的同学）

1. 在电脑端打开 [Google 日历网页版](https://calendar.google.com/)；
2. 左侧「其他日历」旁点击 **`+`** → **`通过网址添加`** → 粘贴 `https://...ics` 链接；
3. 手机端登录同一 Google 账号并在系统设置开启日历同步即可（注：Google 日历外部订阅刷新较慢，通常 12–24 小时一次）。

---

## 进阶配置（全部可选）

### 1. 仓库 Variables（`Settings → Secrets and variables → Actions → Variables`）

| Variable 名称 | 默认值 | 说明 |
|---|---|---|
| `CALENDAR_NAME` | `UCAS 课表` | 订阅日历在 Apple 日历中的默认显示名称 |
| `ALARM_MINUTES` | `0`（不提醒） | 课前提醒分钟数，设为 `15` 即为每门课生成提前 15 分钟 `VALARM` 提醒（也可在手动运行工作流时通过下拉框临时切换 `0`/`15`） |
| `HISTORY_RETENTION_DAYS` | `0`（永久保留） | 历史课程保留天数；设为正整数（如 `365`）时自动清理早于 `今天 - N 天` 的历史课程 |
| `SCHEDULE_START_DATE` | 空（动态滚动窗口） | 强制固定查询开始日期（`YYYY-MM-DD`），留空则使用 `今天 - 30 天` |
| `SCHEDULE_END_DATE` | 空（动态滚动窗口） | 强制固定查询结束日期（`YYYY-MM-DD`），留空则使用 `今天 + 180 天` |
| `GIST_FILENAME` | `course.ics` | Secret Gist 模式下的文件名 |
| `TEMPLATE_REF` | `main`（上游模板最新版） | 控制自动同步与运行时拉取的上游版本：留空默认追踪 `main`；填入版本标签（如 `v1.0.0`）可锁定版本；填入 `self` 则完全使用当前仓库本地代码、不拉取上游 |
| `AUTO_SYNC_TEMPLATE` | `true`（开启） | 是否启用每周自动同步模板文件与 60 天保活工作流（`Sync Template & Keepalive`），设为 `false` 可关闭 |

### 2. 课程变动实时推送（可选 Secrets）

当检测到教室更换、教师更换、调课改时间或新增/取消课程时，会自动向已配置的通道发送中文明细（例如：`变更（2026-10-12 13:30–16:10 自然语言处理基础）：教室 教一楼107 → 教一楼203`）。无变动时完全静默。

| Secret 名称 | 说明与示例 |
|---|---|
| `BARK_URL` | [Bark](https://github.com/Finb/Bark)（iOS 推荐）推送地址，例如 `https://api.day.app/<你的DeviceKey>`（支持自建 Bark） |
| `NTFY_URL` | [ntfy](https://ntfy.sh)（iOS/Android/桌面通用）推送地址，例如 `https://ntfy.sh/<你的私密随机Topic>`（支持自建 ntfy） |
| `NTFY_TOKEN` | 若 ntfy Topic 开启了访问鉴权，填入 Bearer Token；公开免费 Topic 留空即可 |
| `WEBHOOK_URL` | 通用 JSON Webhook 地址，收到 POST JSON：`{"title", "body", "markdown", "stats"}` |
| `STATE_ENCRYPTION_KEY` | 仅公开仓库可选：自定义 `state` 分支快照加密口令（不填则自动使用 `ICS_SECRET_PATH` 或 `GIST_ID`） |

### 3. 修改每日同步时间

编辑 [.github/workflows/sync-schedule.yml](.github/workflows/sync-schedule.yml) 中的 `cron` 表达式（GitHub Actions 使用 **UTC 时间**，北京时间 = UTC + 8）：
- 当前默认：`0 14 * * *`（每日北京时间 22:00）
- 例如改为每日早晚各一次（07:30 和 21:30）：`30 23,13 * * *`

---

## 本地调试与离线测试

需要 Python 3.11+：

```bash
git clone https://github.com/LLL0u1s/UCAS-Course-Schedule.git
cd UCAS-Course-Schedule
python3 -m pip install -r requirements.txt

# 运行全部离线单元测试（不访问网络）
PYTHONPATH=src python3 -m unittest discover -s tests -v

# 使用本地 config.toml 导出单文件 ICS 测试
cp config.example.toml config.toml
# 编辑 config.toml 填入你的学号和密码后执行：
PYTHONPATH=src python3 -m ucas_schedule --config config.toml --ics-out ./course.ics --no-notify
```

---

## 常见问题 FAQ

<details>
<summary><strong>1. 我直接 Fork 了仓库，为什么每天 22:00 没有自动运行？</strong></summary>

GitHub 默认禁用 Fork 仓库的定时工作流。请进入你仓库的 **`Actions`** 标签页，点击提示横幅启用工作流，并手动执行一次 **`Sync UCAS Course Schedule`**。
</details>

<details>
<summary><strong>2. 运行超过两个月后定时任务会自动暂停吗？</strong></summary>

GitHub 平台默认规定：若仓库默认分支连续 **60 天**无任何新提交，系统会自动停用 `schedule` 定时任务。本模板已内置 **`Sync Template & Keepalive`** 工作流（零额外配置），每周自动同步上游代码并在超过 45 天无提交时自动推送保活提交、刷新定时任务，避免被自动停用。如果你使用了早期版本或手动关闭了 `AUTO_SYNC_TEMPLATE`，在收到停用邮件后进入 Actions 页面点击 **`Enable workflow`** 重新开启即可。
</details>

<details>
<summary><strong>3. 怀疑订阅链接泄露了怎么办？</strong></summary>

- **Pages 模式**：在 Secrets 中把 `ICS_SECRET_PATH` 换成一个新生成的随机字符串，手动触发一次工作流（勾选 `force_deploy`），旧链接立即失效（404）。
- **Secret Gist 模式**：删除旧 Gist，新建一个 Secret Gist 并更新 `GIST_ID` Secret，再手动触发一次工作流。
</details>

<details>
<summary><strong>4. 为什么开启了 <code>ALARM_MINUTES=15</code> 但 Apple 日历里没有响铃？</strong></summary>

在 macOS / iOS「日历」中查看该订阅日历的「显示简介 / 设置」，确认**未勾选「移除提醒（Remove Alerts）」**，并等待日历完成一次刷新（macOS 可按 `⌘R` 立即刷新）。
</details>

<details>
<summary><strong>5. 偶尔出现网络超时或连接失败怎么办？</strong></summary>

客户端已内置 20 秒超时与最多 3 次指数退避重试，可抵御偶发的跨洋网络抖动；若某次定时同步因学校接口临时维护失败，不会覆盖线上已有的有效 `.ics`，等次日自动同步或手动重跑即可。
</details>

---

## 隐私与免责声明

- 本项目为非官方开源工具，与中国科学院大学及轻新课堂官方无任何关联。
- 所有抓取与同步操作均运行在你自己的 GitHub 账号与私有配置下，代码仓库本身不收集、不存储、不中转任何用户的学号、密码或课表数据。
- 请勿在公开 Issue 或 PR 中贴出你的真实学号、密码或订阅链接。请合理控制定时频率，避免对教务服务器造成不必要压力。

## License

[MIT License](LICENSE)
