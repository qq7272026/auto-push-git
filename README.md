# auto-push-git

零 MCP、纯 Python 标准库的 **GitHub + Gitee 双平台自动推码与发版 Skill**，适用于各类 AI 编程智能体（DSH、Antigravity、Claude Code、Codex、Cursor 等）与命令行日常使用。

一句话让 AI 帮你完成：**私有源码双平台同步推送** + **独立公开更新仓发版（自动上传 Release 附件、生成 `latest.json`、匿名下载验真）**。

---

## 核心特性

- **零依赖、零 MCP**：仅使用 Python 3 标准库 + 本机 `git`，不装 Node/Go 插件、不占上下文 Token。
- **源码私有 + 更新公开分离**：源码推往私有仓，成品安装包与 `latest.json` 发往独立公开更新仓，既保护源码又支持客户端免登录自动更新（先 Gitee 国内高速下载，不通自动回退 GitHub）。
- **令牌仅留本机、自动脱敏**：支持本机向导保存、环境变量或脚本顶部预留位；推送时通过临时 HTTP Header 鉴权，**绝不写入 `.git/config`**，日志与报错自动遮罩明文及 URL 编码令牌。
- **首次使用自动引导**：下载后第一次运行会自动提示获取 GitHub 与 Gitee 令牌的官方直达链接与所需权限，填入后立即生效。
- **内置发版验真**：每次 `publish-release` 结束后自动匿名请求 Gitee 与 GitHub 的 `latest.json` 和安装包直链，核对版本号、SHA-256 与精确字节数。

---

## 工作原理

```text
本地项目目录
   ├── push-source ──────▶ GitHub 私有源码仓（代码 + tag）
   │                   └── Gitee  私有源码仓（代码 + tag）
   │
   └── publish-release ──▶ GitHub 公开更新仓（Release 附件 + latest.json）
                       └── Gitee  公开更新仓（Release 附件 + latest.json）
                                     │
                                     ▼
                           自动匿名 HTTP 200/206 验真
```

---

## 快速安装

### 1. 克隆到你的智能体全局 Skill 目录

选择你使用的工具对应的技能目录（也可以直接下载源码压缩包解压）：

```bash
# Antigravity
git clone https://github.com/qq7272026/auto-push-git.git ~/.gemini/config/skills/dual-git-release

# DSH
git clone https://github.com/qq7272026/auto-push-git.git ~/.dsh/skills/dual-git-release

# Claude Code
git clone https://github.com/qq7272026/auto-push-git.git ~/.claude/skills/dual-git-release
```

国内访问慢可直接使用 Gitee 镜像：

```bash
git clone https://gitee.com/huoquans/auto-push-git.git ~/.dsh/skills/dual-git-release
```

---

## 首次使用：配置本机 Token

### 获取个人访问令牌（直达链接）

1. **GitHub Token**（Classic Token，勾选 `repo` 权限）：
   https://github.com/settings/tokens/new?scopes=repo&description=auto-push-git
2. **Gitee 私人令牌**（勾选 `user_info`、`projects` 权限）：
   https://gitee.com/profile/personal_access_tokens/new

### 三种本机填写方式（任选其一）

#### 方式 A：交互式向导（推荐）

首次运行任意命令，或手动执行：

```bash
python scripts/dual_release.py init
```

按提示粘贴两个令牌（隐藏输入），脚本会自动在线校验账号有效性，并保存到用户本机目录 `~/.dual-git-release/`（不在任何代码仓库内，天然避免误提交）。

#### 方式 B：手动创建本机令牌文件 / 指定目录

在 `~/.dual-git-release/` 下创建两个纯文本文件，各自填入对应令牌：

- `~/.dual-git-release/github-token.txt`
- `~/.dual-git-release/gitee-token.txt`

如果希望放在自定义路径，可设置环境变量 `DUAL_RELEASE_SECRETS_DIR` 或命令行传入 `--secrets-dir <目录>`。

#### 方式 C：填入脚本顶部预留位（仅限本机）

打开 `scripts/dual_release.py`，顶部已预留：

```python
GITHUB_TOKEN = ""
GITEE_TOKEN = ""
```

> **安全提醒**：方式 C 仅适合在本机副本中使用，**切勿把填有真实令牌的脚本提交或分享给他人**。

### 令牌读取优先级

`--secrets-dir` / 环境变量 `DUAL_RELEASE_SECRETS_DIR` ＞ 环境变量 `GITHUB_TOKEN` / `GITEE_TOKEN` ＞ `~/.dual-git-release/` ＞ 脚本顶部预留位。

---

## 常用命令速查

```bash
# 1. 校验两个平台令牌是否生效（仅输出登录用户名）
python scripts/dual_release.py check-tokens

# 2. 幂等创建双平台私有源码仓 + 公开更新仓（开源仓库可加 --public-source）
python scripts/dual_release.py ensure-repos \
  --source-repo my-app \
  --updates-repo my-app-updates \
  --desc "我的项目简介"

# 3. 提交本地变更并双推源码和 tag
python scripts/dual_release.py push-source \
  --repo-dir "/path/to/my-app" \
  --source-repo my-app \
  --branch main \
  --message "release v1.0.0" \
  --tag v1.0.0

# 4. 在双平台公开更新仓发版、上传安装包、更新 latest.json 并自动匿名验真
python scripts/dual_release.py publish-release \
  --updates-repo my-app-updates \
  --version 1.0.0 \
  --asset "/path/to/MyApp.exe" \
  --asset-name "MyApp-1.0.0-x64.exe" \
  --extra-asset "/path/to/MyApp-1.0.0-x64.zip" \
  --extra-asset-name "MyApp-1.0.0-x64.zip" \
  --notes "1.0.0 首个正式版"
```

安装为 Skill 后，在支持 Skill 的 AI 对话中直接说：

> 「把这个项目推送到 GitHub 和 Gitee，并发布 v1.0.0 更新包」

AI 会自动读取 `SKILL.md` 并调用上述命令完成发布。

---

## 公开更新仓 `latest.json` 协议

每次发版会在 Gitee 与 GitHub 公开更新仓根目录自动写入 `latest.json`：

```json
{
  "version": "1.0.0",
  "tag": "v1.0.0",
  "notes": "1.0.0 首个正式版",
  "assetName": "MyApp-1.0.0-x64.exe",
  "downloadUrl": "https://gitee.com/<owner>/my-app-updates/releases/download/v1.0.0/MyApp-1.0.0-x64.exe",
  "sha256": "<64位小写SHA-256>",
  "size": 9140736,
  "publishedAt": "2026-11-27T15:00:00Z"
}
```

客户端自动更新可内置两条固定清单地址（先请求 Gitee，失败自动切换 GitHub）：

- Gitee：`https://gitee.com/<owner>/<updates-repo>/raw/master/latest.json`
- GitHub：`https://raw.githubusercontent.com/<owner>/<updates-repo>/main/latest.json`

---

## 运行单元测试

```bash
python -m unittest discover -s scripts -p "test_*.py" -v
```

## 开源协议

[MIT License](LICENSE)
