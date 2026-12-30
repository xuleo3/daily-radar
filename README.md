# Daily Radar · 个人定制每日早报

全云端运行（GitHub Actions 每天北京时间 **08:00** 自动执行，**无需本地电脑开机**），自动聚合：

- **海运垂直专栏**：滚装船（PCTC / Ro-Ro）、汽车出口、货代与集装箱运价、主流船公司（马士基、赫伯罗特、中远海运、达飞、MSC）动态（英文源由 DeepSeek 自动翻译提纯）。
- **窄赛道精选**：财经金融（华尔街见闻 + 财联社电报）、时政国际、AI 科技（量子位 + 新闻聚合），自动剔除八卦水文。
- **关注博主追踪 + 三级视频原话兜底**：
  - **YouTube 视频**：免登录直接拉取官方/自动字幕（失败则走路子 A）。
  - **B站视频（A → B 自动降级双保险）**：
    1. **路子 A（首选，不过期）**：云端用 `yt-dlp` 仅抽纯音频 → 调用免费语音识别 API（`Groq whisper-large-v3-turbo` 或 `硅基流动 SenseVoiceSmall`）转写原话。
    2. **路子 B（A 触发失败时自动切换）**：带 `BILI_SESSDATA` 直拉 B站官方 CC / AI 字幕。
    3. **兜底层**：若 A/B 均未配置或均受限，自动回落到「完整简介 + 时长 + 议题标签 + UP主置顶 + 高赞评论」。
- **全网大类热榜**：抖音热榜、微博热搜。
- **完全免费的 2 种送达方式（不用花钱开 PushPlus 实名！）**：
  1. **纯免费早报网页（推荐主力）**：GitHub Pages 每天 08:00 自动更新 `docs/index.html`，手机浏览器“添加到主屏幕”当 App 点开即看。
  2. **0 元微信提醒曲线方案**：配置免费 **QQ 邮箱 SMTP**（`EMAIL_SMTP_HOST=smtp.qq.com`）发早报邮件给自己，再在微信搜并开启自带的 **「QQ邮箱提醒」** 功能——每天 08:00 微信照样准时弹提醒，0 元、免实名、永不付费！

---

## 安全说明

- 所有 API Key 和邮箱授权码（`DEEPSEEK_API_KEY`、`SILICONFLOW_API_KEY`、`GROQ_API_KEY`、`BILI_SESSDATA`、`EMAIL_PASS`）**仅保存在本地 `.env`（已被 `.gitignore` 忽略）或 GitHub Repository Secrets**，代码中没有任何硬编码密钥。

---

## 3 步上线云端（0 元服务器 + 0 元微信提醒）

### 第 1 步：推送到 GitHub 仓库
```bash
git add .
git commit -m "init: daily radar briefing"
git branch -M main
git remote add origin https://github.com/你的用户名/daily-radar.git
git push -u origin main
```

### 第 2 步：配置 GitHub Secrets
进入仓库 **Settings → Secrets and variables → Actions → New repository secret**，填入：
- **核心必填**：
  - `DEEPSEEK_API_KEY`：你的 DeepSeek API Key
  - `REPORT_URL`：`https://你的用户名.github.io/daily-radar/`
- **路子 A 免费语音识别（已支持，填一个即可）**：
  - `SILICONFLOW_API_KEY`（硅基流动 `SenseVoiceSmall`）或 `GROQ_API_KEY`
- **路子 B 备胎（可选）**：
  - `BILI_SESSDATA`：网页版 B站 Cookie 中的 `SESSDATA`
- **0 元邮箱推送 → 微信「QQ邮箱提醒」（可选）**：
  - `EMAIL_SMTP_HOST`：`smtp.qq.com`
  - `EMAIL_SMTP_PORT`：`465`
  - `EMAIL_USER`：你的 QQ 邮箱（如 `123456@qq.com`）
  - `EMAIL_PASS`：QQ 邮箱设置 → POP3/SMTP 服务生成的 **16 位授权码**（不是 QQ 密码）
  - `EMAIL_TO`：收件邮箱（同自己 QQ 邮箱即可）

### 第 3 步：开启 GitHub Pages 并试跑
1. 进入 **Settings → Pages**：Source 选 **Deploy from a branch**，分支选 `main`，目录选 **`/docs`**，Save。
2. 进入 **Actions → Daily Radar Briefing → Run workflow** 手动试跑一次即可！
