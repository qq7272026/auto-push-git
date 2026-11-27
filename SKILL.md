---
name: dual-git-release
description: 双平台（GitHub + Gitee）私有源码推送 + 独立公开更新仓发版工具（零 MCP）。当用户说「推送到 GitHub 和 Gitee」「发布新版本」「双平台发版」「建私仓推代码并发布更新」时使用。所有智能体通用。
---

# 双平台自动推码与发版（GitHub + Gitee，零 MCP）

## 0. 硬规则

1. **令牌仅存本机、严禁泄露**：只通过 `scripts/dual_release.py` 从本机目录（`--secrets-dir` / 环境变量 `DUAL_RELEASE_SECRETS_DIR` / `~/.dual-git-release/`）或脚本预留位读取令牌；严禁把令牌打印到回复、写入 `.git/config` 或提交到仓库。
2. **源码私仓与更新公开仓分离**：默认源码推私有仓（`--source-repo`），成品安装包与 `latest.json` 发到独立公开更新仓（`--updates-repo`），确保客户端匿名下载更新且源码不外泄。
3. **发版前确认用户意图**：仅在用户明确要求建仓、推送或发布时执行远端写入。
4. **首次运行缺少令牌时立刻引导**：若命令返回退出码 `2`（未配置令牌），把脚本输出的两个官方令牌获取链接与本地填写方式直接转告用户，等用户填好后再运行 `check-tokens` 继续。

## 1. 脚本命令

主脚本位于本技能目录下的 `scripts/dual_release.py`（纯 Python 3 标准库，零依赖）。执行前先把 `$S` 指向本机安装路径：

```powershell
# 0) 首次配置令牌（交互引导并校验保存到 ~/.dual-git-release/）
python $S init

# 1) 检查令牌与账号（只输出用户名，不输出令牌）
python $S check-tokens --non-interactive

# 2) 幂等创建双平台私有源码仓 + 公开更新仓（开源项目可加 --public-source）
python $S ensure-repos --source-repo my-app --updates-repo my-app-updates --desc "My App"

# 3) 提交并双推源码（可选打 tag；公开仓库可加 --public 自动将 Gitee 切换为公开）
python $S push-source --repo-dir "/path/to/project" --source-repo my-app --branch main --message "release v1.0.0" --tag v1.0.0

# 4) 创建双平台公开更新仓 Release、上传附件、更新 latest.json，并自动匿名 HTTP 200/206 验真
python $S publish-release \
  --updates-repo my-app-updates \
  --version 1.0.0 \
  --asset "/path/to/MyApp.exe" \
  --asset-name "MyApp-1.0.0-x64.exe" \
  --extra-asset "/path/to/MyApp-1.0.0-x64.zip" \
  --extra-asset-name "MyApp-1.0.0-x64.zip" \
  --notes "更新说明内容"
```

## 2. 公开更新仓 `latest.json` 约定

`publish-release` 会按各平台默认分支（Gitee 通常为 `master`，GitHub 通常为 `main`）在更新仓根目录写入 `latest.json`：

- Gitee 主源：`https://gitee.com/<gitee_owner>/<updates-repo>/raw/<default_branch>/latest.json`
- GitHub 镜像：`https://raw.githubusercontent.com/<github_owner>/<updates-repo>/<default_branch>/latest.json`

线上 Release 附件名必须使用纯 ASCII（通过 `--asset-name` 指定），避免中文文件名在平台侧被改名导致 404。

## 3. 完成判据

单次发布必须同时满足以下全部条件：
1. `push-source` 退出码为 `0`，GitHub 与 Gitee 远端指向同一最新 commit SHA。
2. `publish-release` 退出码为 `0`，输出中 Gitee 与 GitHub 的 `latest.json` 均为目标版本号，且两个 `downloadUrl` 匿名探测均返回 HTTP `200`/`206`、字节数与本地产物一致。
3. 本机目标仓库的 `.git/config` 仅含纯 HTTPS 地址，不含任何令牌明文。
