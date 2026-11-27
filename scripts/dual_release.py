#!/usr/bin/env python3
"""Dual-platform (GitHub + Gitee) source push & public updates release tool.

Zero external dependencies (Python 3 standard library only).
Tokens stay strictly on the local machine, are never written to .git/config,
and are automatically redacted from logs and error messages.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# =============================================================================
# 本地令牌预留位（可选）
# 推荐直接运行 `python scripts/dual_release.py init`，向导会校验并把令牌安全保存
# 到本机用户目录 ~/.auto-push-git/（不在仓库内，防止误提交）。
# 如果你更习惯直接填在脚本里，也可把令牌粘贴到下面两个引号中（仅限本机，切勿提交）：
#
#   GitHub Personal Access Token（经典令牌，勾选 repo 权限）：
#     https://github.com/settings/tokens/new?scopes=repo&description=auto-push-git
#
#   Gitee 私人令牌（勾选 user_info、projects 权限）：
#     https://gitee.com/profile/personal_access_tokens/new
# =============================================================================
GITHUB_TOKEN = ""
GITEE_TOKEN = ""

GITHUB_TOKEN_URL = "https://github.com/settings/tokens/new?scopes=repo&description=auto-push-git"
GITEE_TOKEN_URL = "https://gitee.com/profile/personal_access_tokens/new"
DEFAULT_SECRETS_DIR = Path.home() / ".auto-push-git"
SECRETS_DIR_ENV = "AUTO_PUSH_GIT_SECRETS_DIR"
LEGACY_SECRETS_DIR_ENV = "DUAL_RELEASE_SECRETS_DIR"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AutoPushGit/1.1"


class MissingTokensError(RuntimeError):
    """Raised when GitHub or Gitee personal access tokens have not been configured."""


def resolve_secrets_dir(cli_secrets_dir: str | None = None) -> Path:
    if cli_secrets_dir:
        return Path(cli_secrets_dir).expanduser()
    for env_key in (SECRETS_DIR_ENV, LEGACY_SECRETS_DIR_ENV):
        env_dir = os.environ.get(env_key, "").strip()
        if env_dir:
            return Path(env_dir).expanduser()
    return DEFAULT_SECRETS_DIR


def _read_token_file(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8").strip()


def format_token_setup_guide(secrets_dir: Path, missing: list[str]) -> str:
    missing_label = "、".join(missing)
    gh_file = secrets_dir / "github-token.txt"
    ge_file = secrets_dir / "gitee-token.txt"
    script_path = Path(__file__).resolve()
    return (
        f"[首次使用配置] 尚未检测到 {missing_label} 个人访问令牌（Token）。\n"
        "\n"
        "请按以下步骤获取令牌（仅保存在本机，绝不会上传或写入仓库）：\n"
        "  1. GitHub Token（勾选 `repo` 权限）：\n"
        f"     {GITHUB_TOKEN_URL}\n"
        "  2. Gitee 私人令牌（勾选 `user_info`、`projects` 权限）：\n"
        f"     {GITEE_TOKEN_URL}\n"
        "\n"
        "获取后，任选以下一种方式填入即可使用：\n"
        f"  方式 A（推荐，交互式引导并自动校验保存）：\n"
        f'    python "{script_path}" init\n'
        "  方式 B（手动写入本机令牌文件）：\n"
        f"    GitHub -> {gh_file}\n"
        f"    Gitee  -> {ge_file}\n"
        "  方式 C（填入本机脚本顶部预留位，切勿提交到公开仓库）：\n"
        f"    编辑 {script_path} 顶部的 GITHUB_TOKEN / GITEE_TOKEN\n"
    )


def save_tokens(secrets_dir: Path, gh_token: str, ge_token: str) -> tuple[Path, Path]:
    secrets_dir.mkdir(parents=True, exist_ok=True)
    gh_path = secrets_dir / "github-token.txt"
    ge_path = secrets_dir / "gitee-token.txt"
    gh_path.write_text(gh_token.strip() + "\n", encoding="utf-8")
    ge_path.write_text(ge_token.strip() + "\n", encoding="utf-8")
    if os.name != "nt":
        os.chmod(secrets_dir, 0o700)
        os.chmod(gh_path, 0o600)
        os.chmod(ge_path, 0o600)
    return gh_path, ge_path


def load_tokens(
    secrets_dir: Path | None = None,
    *,
    env: dict[str, str] | None = None,
    inline_github: str | None = None,
    inline_gitee: str | None = None,
    allow_interactive: bool = False,
) -> tuple[str, str]:
    target_dir = secrets_dir if secrets_dir is not None else resolve_secrets_dir()
    environ = env if env is not None else os.environ
    reserved_gh = (GITHUB_TOKEN if inline_github is None else inline_github).strip()
    reserved_ge = (GITEE_TOKEN if inline_gitee is None else inline_gitee).strip()

    gh = (
        _read_token_file(target_dir / "github-token.txt")
        or environ.get("GITHUB_TOKEN", "").strip()
        or reserved_gh
    )
    ge = (
        _read_token_file(target_dir / "gitee-token.txt")
        or environ.get("GITEE_TOKEN", "").strip()
        or reserved_ge
    )

    missing: list[str] = []
    if not gh:
        missing.append("GitHub")
    if not ge:
        missing.append("Gitee")
    if not missing:
        return gh, ge

    if allow_interactive and sys.stdin.isatty():
        return run_interactive_init(target_dir, existing_gh=gh, existing_ge=ge)

    raise MissingTokensError(format_token_setup_guide(target_dir, missing))


def run_interactive_init(
    secrets_dir: Path,
    *,
    existing_gh: str = "",
    existing_ge: str = "",
) -> tuple[str, str]:
    print("=== auto-push-git 首次使用令牌配置（仅保存在本机）===")
    print("1. GitHub Token 获取链接（勾选 repo）：")
    print(f"   {GITHUB_TOKEN_URL}")
    print("2. Gitee 私人令牌获取链接（勾选 user_info、projects）：")
    print(f"   {GITEE_TOKEN_URL}")
    print(f"令牌将保存到：{secrets_dir}\n")

    gh_prompt = "请输入 GitHub Token（直接回车保留已有配置）: " if existing_gh else "请输入 GitHub Token（输入内容已隐藏）: "
    ge_prompt = "请输入 Gitee 私人令牌（直接回车保留已有配置）: " if existing_ge else "请输入 Gitee 私人令牌（输入内容已隐藏）: "

    gh = getpass.getpass(gh_prompt).strip() or existing_gh
    ge = getpass.getpass(ge_prompt).strip() or existing_ge
    if not gh or not ge:
        raise MissingTokensError("GitHub 与 Gitee 令牌均不能为空，请重新运行 init 完成配置。")

    print("正在在线校验两个令牌的有效性...")
    gh_login, ge_login = get_accounts(gh, ge)
    gh_path, ge_path = save_tokens(secrets_dir, gh, ge)
    print(f"校验通过！GitHub={gh_login} | Gitee={ge_login}")
    print(f"已安全保存至：\n  {gh_path}\n  {ge_path}")
    return gh, ge


def redact_secrets(text: str, secrets: list[str]) -> str:
    result = text
    for secret in secrets:
        if secret:
            result = result.replace(secret, "***REDACTED***")
            encoded = urllib.parse.quote(secret, safe="")
            if encoded != secret:
                result = result.replace(encoded, "***REDACTED***")
    return result


def git_basic_auth_header(username: str, token: str) -> str:
    raw = f"{username}:{token}".encode("utf-8")
    b64 = base64.b64encode(raw).decode("ascii")
    return f"Authorization: Basic {b64}"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def encode_multipart_file(
    fields: dict[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    content_type: str = "application/octet-stream",
) -> tuple[bytes, str]:
    boundary = f"----DualReleaseBoundary{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for key, value in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
            f"{value}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
    )
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def http_json(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: Any = None,
    raw_bytes: bytes | None = None,
    timeout: int = 120,
    secrets: list[str] | None = None,
) -> tuple[int, Any]:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    data = raw_bytes
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            payload = resp.read()
            if not payload:
                return status, None
            try:
                return status, json.loads(payload.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                return status, payload.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        raw_err = err.read().decode("utf-8", errors="replace")
        safe_err = redact_secrets(raw_err, secrets or [])
        safe_url = redact_secrets(url, secrets or [])
        raise RuntimeError(f"HTTP {err.code} on {method} {safe_url}: {safe_err[:500]}") from None


def get_accounts(gh_token: str, ge_token: str) -> tuple[str, str]:
    _, gh_user = http_json(
        "GET",
        "https://api.github.com/user",
        headers={
            "Authorization": f"Bearer {gh_token}",
            "Accept": "application/vnd.github+json",
        },
        secrets=[gh_token, ge_token],
    )
    _, ge_user = http_json(
        "GET",
        f"https://gitee.com/api/v5/user?access_token={urllib.parse.quote(ge_token, safe='')}",
        secrets=[gh_token, ge_token],
    )
    gh_login = gh_user["login"]
    ge_login = ge_user["login"]
    return gh_login, ge_login


def ensure_github_repo(gh_token: str, owner: str, repo: str, private: bool, desc: str) -> str:
    headers = {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
    }
    try:
        http_json("GET", f"https://api.github.com/repos/{owner}/{repo}", headers=headers, secrets=[gh_token])
        return "exists"
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise
    http_json(
        "POST",
        "https://api.github.com/user/repos",
        headers=headers,
        body={
            "name": repo,
            "description": desc,
            "private": private,
            "auto_init": False,
        },
        secrets=[gh_token],
    )
    return "created"


def gitee_find_repo(ge_token: str, repo: str) -> dict[str, Any] | None:
    q = urllib.parse.quote(ge_token, safe="")
    _, repos = http_json(
        "GET",
        f"https://gitee.com/api/v5/user/repos?access_token={q}&type=personal&per_page=100",
        headers={"Accept": "application/json"},
        secrets=[ge_token],
    )
    if isinstance(repos, list):
        for item in repos:
            if isinstance(item, dict) and item.get("path", "").lower() == repo.lower():
                return item
    return None


def ensure_gitee_repo(
    ge_token: str,
    owner: str,
    repo: str,
    private: bool,
    desc: str,
    *,
    auto_init: bool = False,
) -> str:
    headers = {"Accept": "application/json"}
    existing = gitee_find_repo(ge_token, repo)
    status = "exists"
    if not existing:
        http_json(
            "POST",
            "https://gitee.com/api/v5/user/repos",
            headers=headers,
            body={
                "access_token": ge_token,
                "name": repo,
                "path": repo,
                "description": desc,
                "private": private,
                "auto_init": auto_init,
            },
            secrets=[ge_token],
        )
        status = "created"
    if not private and (not existing or existing.get("private", True)):
        # Gitee often creates repos as private by default; explicitly PATCH to public.
        # Note: Gitee rejects switching an empty repo to public (HTTP 422); caller can
        # pass --public on push-source to switch immediately after the first push.
        try:
            http_json(
                "PATCH",
                f"https://gitee.com/api/v5/repos/{owner}/{repo}",
                headers=headers,
                body={
                    "access_token": ge_token,
                    "name": repo,
                    "description": desc,
                    "private": False,
                },
                secrets=[ge_token],
            )
        except RuntimeError as exc:
            if "HTTP 422" in str(exc) and "空仓库" in str(exc):
                return f"{status}, pending-public-after-push"
            raise
    return status


def run_git(args: list[str], cwd: Path, secrets: list[str]) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out = redact_secrets(proc.stdout, secrets)
    if proc.returncode != 0:
        safe_cmd = redact_secrets(" ".join(args), secrets)
        raise RuntimeError(f"git {safe_cmd} failed (exit={proc.returncode}):\n{out[-1200:]}")
    return out.strip()


def build_latest_manifest(
    version: str,
    notes: str,
    asset_name: str,
    download_url: str,
    sha256: str,
    size: int,
    published_at: str | None = None,
) -> dict[str, Any]:
    return {
        "version": version,
        "tag": f"v{version}",
        "notes": notes,
        "assetName": asset_name,
        "downloadUrl": download_url,
        "sha256": sha256.lower(),
        "size": size,
        "publishedAt": published_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def github_upsert_release_and_assets(
    gh_token: str,
    owner: str,
    repo: str,
    tag: str,
    notes: str,
    assets: list[tuple[Path, str]],
) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
    }
    try:
        _, rel = http_json(
            "GET",
            f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{tag}",
            headers=headers,
            secrets=[gh_token],
        )
        rel_id = rel["id"]
        http_json(
            "PATCH",
            f"https://api.github.com/repos/{owner}/{repo}/releases/{rel_id}",
            headers=headers,
            body={"name": tag, "body": notes, "draft": False, "prerelease": False},
            secrets=[gh_token],
        )
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise
        _, rel = http_json(
            "POST",
            f"https://api.github.com/repos/{owner}/{repo}/releases",
            headers=headers,
            body={
                "tag_name": tag,
                "name": tag,
                "body": notes,
                "draft": False,
                "prerelease": False,
            },
            secrets=[gh_token],
        )
        rel_id = rel["id"]

    _, existing_assets = http_json(
        "GET",
        f"https://api.github.com/repos/{owner}/{repo}/releases/{rel_id}/assets",
        headers=headers,
        secrets=[gh_token],
    )
    existing_by_name = {item["name"]: item["id"] for item in (existing_assets or [])}

    urls: dict[str, str] = {}
    for file_path, upload_name in assets:
        if upload_name in existing_by_name:
            http_json(
                "DELETE",
                f"https://api.github.com/repos/{owner}/{repo}/releases/assets/{existing_by_name[upload_name]}",
                headers=headers,
                secrets=[gh_token],
            )
        upload_url = (
            f"https://uploads.github.com/repos/{owner}/{repo}/releases/{rel_id}/assets"
            f"?name={urllib.parse.quote(upload_name, safe='')}"
        )
        raw = file_path.read_bytes()
        _, uploaded = http_json(
            "POST",
            upload_url,
            headers={
                **headers,
                "Content-Type": "application/octet-stream",
                "Content-Length": str(len(raw)),
            },
            raw_bytes=raw,
            timeout=300,
            secrets=[gh_token],
        )
        urls[upload_name] = uploaded["browser_download_url"]
    return urls


def gitee_upsert_release_and_assets(
    ge_token: str,
    owner: str,
    repo: str,
    tag: str,
    notes: str,
    assets: list[tuple[Path, str]],
    target_branch: str = "master",
) -> dict[str, str]:
    q = urllib.parse.quote(ge_token, safe="")
    rel_id: int | None = None
    try:
        _, rel = http_json(
            "GET",
            f"https://gitee.com/api/v5/repos/{owner}/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}?access_token={q}",
            secrets=[ge_token],
        )
        if isinstance(rel, dict) and rel.get("id"):
            rel_id = rel["id"]
            http_json(
                "PATCH",
                f"https://gitee.com/api/v5/repos/{owner}/{repo}/releases/{rel_id}",
                body={
                    "access_token": ge_token,
                    "tag_name": tag,
                    "name": tag,
                    "body": notes,
                    "prerelease": False,
                },
                secrets=[ge_token],
            )
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise

    if rel_id is None:
        _, rel = http_json(
            "POST",
            f"https://gitee.com/api/v5/repos/{owner}/{repo}/releases",
            body={
                "access_token": ge_token,
                "tag_name": tag,
                "name": tag,
                "body": notes,
                "prerelease": False,
                "target_commitish": target_branch,
            },
            secrets=[ge_token],
        )
        rel_id = rel["id"]

    _, attach_list = http_json(
        "GET",
        f"https://gitee.com/api/v5/repos/{owner}/{repo}/releases/{rel_id}/attach_files?access_token={q}",
        secrets=[ge_token],
    )
    existing_by_name = {item["name"]: item["id"] for item in (attach_list or [])}

    urls: dict[str, str] = {}
    for file_path, upload_name in assets:
        if upload_name in existing_by_name:
            http_json(
                "DELETE",
                f"https://gitee.com/api/v5/repos/{owner}/{repo}/releases/{rel_id}/attach_files/{existing_by_name[upload_name]}?access_token={q}",
                secrets=[ge_token],
            )
        body_bytes, content_type = encode_multipart_file(
            fields={"access_token": ge_token},
            file_field="file",
            filename=upload_name,
            file_bytes=file_path.read_bytes(),
        )
        _, uploaded = http_json(
            "POST",
            f"https://gitee.com/api/v5/repos/{owner}/{repo}/releases/{rel_id}/attach_files",
            headers={
                "Content-Type": content_type,
                "Content-Length": str(len(body_bytes)),
            },
            raw_bytes=body_bytes,
            timeout=300,
            secrets=[ge_token],
        )
        urls[upload_name] = uploaded.get(
            "browser_download_url",
            f"https://gitee.com/{owner}/{repo}/releases/download/{tag}/{upload_name}",
        )
    return urls


def github_upsert_file(
    gh_token: str,
    owner: str,
    repo: str,
    file_path: str,
    content_bytes: bytes,
    message: str,
    branch: str = "main",
) -> None:
    headers = {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
    }
    sha: str | None = None
    try:
        _, existing = http_json(
            "GET",
            f"https://api.github.com/repos/{owner}/{repo}/contents/{file_path}?ref={branch}",
            headers=headers,
            secrets=[gh_token],
        )
        if isinstance(existing, dict):
            sha = existing.get("sha")
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise
    payload: dict[str, Any] = {
        "message": message,
        "content": base64.b64encode(content_bytes).decode("ascii"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha
    http_json(
        "PUT",
        f"https://api.github.com/repos/{owner}/{repo}/contents/{file_path}",
        headers=headers,
        body=payload,
        secrets=[gh_token],
    )


def gitee_upsert_file(
    ge_token: str,
    owner: str,
    repo: str,
    file_path: str,
    content_bytes: bytes,
    message: str,
    branch: str = "master",
) -> None:
    q = urllib.parse.quote(ge_token, safe="")
    sha: str | None = None
    try:
        _, existing = http_json(
            "GET",
            f"https://gitee.com/api/v5/repos/{owner}/{repo}/contents/{file_path}?access_token={q}&ref={branch}",
            secrets=[ge_token],
        )
        if isinstance(existing, dict) and existing.get("sha"):
            sha = existing["sha"]
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise
    b64 = base64.b64encode(content_bytes).decode("ascii")
    if sha:
        http_json(
            "PUT",
            f"https://gitee.com/api/v5/repos/{owner}/{repo}/contents/{file_path}",
            body={
                "access_token": ge_token,
                "content": b64,
                "sha": sha,
                "message": message,
                "branch": branch,
            },
            secrets=[ge_token],
        )
    else:
        http_json(
            "POST",
            f"https://gitee.com/api/v5/repos/{owner}/{repo}/contents/{file_path}",
            body={
                "access_token": ge_token,
                "content": b64,
                "message": message,
                "branch": branch,
            },
            secrets=[ge_token],
        )


def verify_anonymous_url(url: str, expected_size: int | None = None) -> tuple[int, int | None]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        status = resp.status
        content_range = resp.headers.get("Content-Range")
        total_size: int | None = None
        if content_range and "/" in content_range:
            tail = content_range.rsplit("/", 1)[1].strip()
            if tail.isdigit():
                total_size = int(tail)
        if total_size is None:
            cl = resp.headers.get("Content-Length")
            if cl and cl.isdigit():
                total_size = int(cl)
        if expected_size is not None and total_size is not None and total_size != expected_size:
            raise RuntimeError(
                f"Size mismatch on {url}: expected {expected_size}, got {total_size}"
            )
        return status, total_size


def verify_anonymous_manifest(
    url: str, expected_version: str, expected_sha256: str, expected_size: int
) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Manifest {url} returned HTTP {resp.status}")
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("version") != expected_version:
        raise RuntimeError(f"Manifest {url} version mismatch: {data.get('version')} != {expected_version}")
    if data.get("sha256") != expected_sha256:
        raise RuntimeError(f"Manifest {url} sha256 mismatch")
    if data.get("size") != expected_size:
        raise RuntimeError(f"Manifest {url} size mismatch: {data.get('size')} != {expected_size}")
    return data


def _load_tokens_for_args(args: argparse.Namespace) -> tuple[str, str]:
    secrets_dir = resolve_secrets_dir(args.secrets_dir)
    return load_tokens(secrets_dir, allow_interactive=not args.non_interactive)


def cmd_init(args: argparse.Namespace) -> None:
    secrets_dir = resolve_secrets_dir(args.secrets_dir)
    existing_gh = _read_token_file(secrets_dir / "github-token.txt")
    existing_ge = _read_token_file(secrets_dir / "gitee-token.txt")
    run_interactive_init(secrets_dir, existing_gh=existing_gh, existing_ge=existing_ge)


def cmd_check_tokens(args: argparse.Namespace) -> None:
    gh_token, ge_token = _load_tokens_for_args(args)
    gh_login, ge_login = get_accounts(gh_token, ge_token)
    print(f"GITHUB_OK login={gh_login}")
    print(f"GITEE_OK login={ge_login}")


def cmd_ensure_repos(args: argparse.Namespace) -> None:
    gh_token, ge_token = _load_tokens_for_args(args)
    gh_login, ge_login = get_accounts(gh_token, ge_token)
    source_private = not args.public_source
    vis_label = "private" if source_private else "public"
    gh_src = ensure_github_repo(gh_token, gh_login, args.source_repo, source_private, args.desc)
    ge_src = ensure_gitee_repo(ge_token, ge_login, args.source_repo, source_private, args.desc)
    print(f"GITHUB source={gh_login}/{args.source_repo} ({gh_src}, {vis_label})")
    print(f"GITEE  source={ge_login}/{args.source_repo} ({ge_src}, {vis_label})")
    if args.updates_repo:
        gh_upd = ensure_github_repo(
            gh_token, gh_login, args.updates_repo, False, f"{args.desc} public release updates"
        )
        ge_upd = ensure_gitee_repo(
            ge_token,
            ge_login,
            args.updates_repo,
            False,
            f"{args.desc} public release updates",
            auto_init=True,
        )
        print(f"GITHUB updates={gh_login}/{args.updates_repo} ({gh_upd}, public)")
        print(f"GITEE  updates={ge_login}/{args.updates_repo} ({ge_upd}, public)")


def cmd_push_source(args: argparse.Namespace) -> None:
    gh_token, ge_token = _load_tokens_for_args(args)
    secrets = [gh_token, ge_token]
    gh_login, ge_login = get_accounts(gh_token, ge_token)
    repo_dir = Path(args.repo_dir).resolve()
    if not repo_dir.is_dir():
        raise FileNotFoundError(f"Repo directory not found: {repo_dir}")

    if not (repo_dir / ".git").exists():
        run_git(["init", "-b", args.branch], repo_dir, secrets)
        print("Initialized git repository")

    for key, fallback in [("user.name", gh_login), ("user.email", f"{gh_login}@users.noreply.github.com")]:
        proc = subprocess.run(["git", "config", key], cwd=str(repo_dir), capture_output=True, text=True)
        if not proc.stdout.strip():
            run_git(["config", key, fallback], repo_dir, secrets)

    gh_url = f"https://github.com/{gh_login}/{args.source_repo}.git"
    ge_url = f"https://gitee.com/{ge_login}/{args.source_repo}.git"
    for remote_name, url in [("github", gh_url), ("gitee", ge_url)]:
        proc = subprocess.run(
            ["git", "remote", "get-url", remote_name],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            run_git(["remote", "set-url", remote_name, url], repo_dir, secrets)
        else:
            run_git(["remote", "add", remote_name, url], repo_dir, secrets)

    run_git(["add", "-A"], repo_dir, secrets)
    diff_proc = subprocess.run(
        ["git", "diff", "--cached", "--quiet"], cwd=str(repo_dir), capture_output=True
    )
    if diff_proc.returncode != 0:
        run_git(["commit", "-m", args.message], repo_dir, secrets)
        print(f"Committed: {args.message}")
    else:
        print("No staged changes; pushing existing HEAD")

    head_sha = run_git(["rev-parse", "--short", "HEAD"], repo_dir, secrets)
    if args.tag:
        run_git(["tag", "-f", args.tag, "HEAD"], repo_dir, secrets)

    for label, remote_name, username, token in [
        ("GITHUB", "github", gh_login, gh_token),
        ("GITEE", "gitee", ge_login, ge_token),
    ]:
        auth_cfg = [
            "-c",
            f"http.extraHeader={git_basic_auth_header(username, token)}",
            "-c",
            "credential.helper=",
        ]
        run_git([*auth_cfg, "push", remote_name, f"HEAD:refs/heads/{args.branch}"], repo_dir, secrets)
        if args.tag:
            run_git([*auth_cfg, "push", "-f", remote_name, f"refs/tags/{args.tag}"], repo_dir, secrets)
        print(f"{label} pushed {head_sha}" + (f" (tag {args.tag})" if args.tag else ""))

    if args.public:
        # Ensure Gitee switches to public once the repo is no longer empty.
        ge_info = gitee_find_repo(ge_token, args.source_repo) or {}
        if ge_info.get("private", True):
            http_json(
                "PATCH",
                f"https://gitee.com/api/v5/repos/{ge_login}/{args.source_repo}",
                headers={"Accept": "application/json"},
                body={
                    "access_token": ge_token,
                    "name": args.source_repo,
                    "private": False,
                },
                secrets=[ge_token],
            )
            print(f"GITEE  visibility switched to public: {ge_login}/{args.source_repo}")


def cmd_publish_release(args: argparse.Namespace) -> None:
    gh_token, ge_token = _load_tokens_for_args(args)
    gh_login, ge_login = get_accounts(gh_token, ge_token)

    primary_path = Path(args.asset).resolve()
    if not primary_path.is_file():
        raise FileNotFoundError(f"Primary asset not found: {primary_path}")
    primary_name = args.asset_name or primary_path.name
    primary_size = primary_path.stat().st_size
    primary_sha256 = sha256_file(primary_path)

    assets: list[tuple[Path, str]] = [(primary_path, primary_name)]
    extra_paths = args.extra_asset or []
    extra_names = args.extra_asset_name or []
    for idx, raw_extra in enumerate(extra_paths):
        ep = Path(raw_extra).resolve()
        if not ep.is_file():
            raise FileNotFoundError(f"Extra asset not found: {ep}")
        ename = extra_names[idx] if idx < len(extra_names) and extra_names[idx] else ep.name
        assets.append((ep, ename))

    tag = f"v{args.version}"
    notes = args.notes
    if args.notes_file:
        notes = Path(args.notes_file).read_text(encoding="utf-8").strip()

    ensure_github_repo(gh_token, gh_login, args.updates_repo, False, f"{args.updates_repo} public updates")
    ensure_gitee_repo(
        ge_token,
        ge_login,
        args.updates_repo,
        False,
        f"{args.updates_repo} public updates",
        auto_init=True,
    )

    ge_repo_info = gitee_find_repo(ge_token, args.updates_repo) or {}
    ge_branch = ge_repo_info.get("default_branch") or "master"
    _, gh_repo_info = http_json(
        "GET",
        f"https://api.github.com/repos/{gh_login}/{args.updates_repo}",
        headers={"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"},
        secrets=[gh_token],
    )
    gh_branch = gh_repo_info.get("default_branch") or "main"

    gh_urls = github_upsert_release_and_assets(
        gh_token, gh_login, args.updates_repo, tag, notes, assets
    )
    gh_download = gh_urls[primary_name]
    print(f"GITHUB release {tag} uploaded: {gh_download}")

    ge_urls = gitee_upsert_release_and_assets(
        ge_token, ge_login, args.updates_repo, tag, notes, assets, target_branch=ge_branch
    )
    ge_download = ge_urls[primary_name]
    print(f"GITEE  release {tag} uploaded: {ge_download}")

    published_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    gh_manifest = build_latest_manifest(
        args.version, notes, primary_name, gh_download, primary_sha256, primary_size, published_at
    )
    ge_manifest = build_latest_manifest(
        args.version, notes, primary_name, ge_download, primary_sha256, primary_size, published_at
    )
    gh_manifest_bytes = (json.dumps(gh_manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    ge_manifest_bytes = (json.dumps(ge_manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    github_upsert_file(
        gh_token,
        gh_login,
        args.updates_repo,
        "latest.json",
        gh_manifest_bytes,
        f"release {tag}: update latest.json",
        branch=gh_branch,
    )
    gitee_upsert_file(
        ge_token,
        ge_login,
        args.updates_repo,
        "latest.json",
        ge_manifest_bytes,
        f"release {tag}: update latest.json",
        branch=ge_branch,
    )

    time.sleep(2)

    gh_manifest_url = f"https://raw.githubusercontent.com/{gh_login}/{args.updates_repo}/{gh_branch}/latest.json"
    ge_manifest_url = f"https://gitee.com/{ge_login}/{args.updates_repo}/raw/{ge_branch}/latest.json"

    verify_anonymous_manifest(ge_manifest_url, args.version, primary_sha256, primary_size)
    ge_st, ge_sz = verify_anonymous_url(ge_download, expected_size=primary_size)
    print(f"VERIFY GITEE  manifest=OK ({ge_manifest_url}) | asset=HTTP {ge_st} ({ge_sz} bytes)")

    verify_anonymous_manifest(gh_manifest_url, args.version, primary_sha256, primary_size)
    gh_st, gh_sz = verify_anonymous_url(gh_download, expected_size=primary_size)
    print(f"VERIFY GITHUB manifest=OK ({gh_manifest_url}) | asset=HTTP {gh_st} ({gh_sz} bytes)")
    print(f"RELEASE_OK version={args.version} sha256={primary_sha256} size={primary_size}")


def _add_common_flags(target: argparse.ArgumentParser, *, suppress_defaults: bool) -> None:
    target.add_argument(
        "--secrets-dir",
        default=argparse.SUPPRESS if suppress_defaults else None,
        help="本地令牌目录（默认读取环境变量 AUTO_PUSH_GIT_SECRETS_DIR 或 ~/.auto-push-git）",
    )
    target.add_argument(
        "--non-interactive",
        action="store_const",
        const=True,
        default=argparse.SUPPRESS if suppress_defaults else False,
        help="缺失令牌时不进入交互向导，直接打印配置指南并以退出码 2 返回",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Dual GitHub + Gitee release utility (auto-push-git)",
    )
    _add_common_flags(parser, suppress_defaults=False)
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="交互式配置并校验 GitHub & Gitee 令牌，保存到本机目录")
    _add_common_flags(p_init, suppress_defaults=True)

    p_check = sub.add_parser("check-tokens", help="校验双平台令牌并输出登录账号")
    _add_common_flags(p_check, suppress_defaults=True)

    p_ensure = sub.add_parser("ensure-repos", help="幂等创建双平台源码仓与可选公开更新仓")
    _add_common_flags(p_ensure, suppress_defaults=True)
    p_ensure.add_argument("--source-repo", required=True)
    p_ensure.add_argument("--updates-repo", default="")
    p_ensure.add_argument("--public-source", action="store_true", help="将源码仓创建为公开仓库（默认私有）")
    p_ensure.add_argument("--desc", default="Managed project repository")

    p_push = sub.add_parser("push-source", help="提交并双推源码到 GitHub + Gitee")
    _add_common_flags(p_push, suppress_defaults=True)
    p_push.add_argument("--repo-dir", required=True)
    p_push.add_argument("--source-repo", required=True)
    p_push.add_argument("--branch", default="main")
    p_push.add_argument("--message", required=True)
    p_push.add_argument("--tag", default="")
    p_push.add_argument("--public", action="store_true", help="推送完成后确保 Gitee 仓库已设为公开")

    p_pub = sub.add_parser("publish-release", help="发布双平台公开更新仓 Release、更新 latest.json 并匿名验真")
    _add_common_flags(p_pub, suppress_defaults=True)
    p_pub.add_argument("--updates-repo", required=True)
    p_pub.add_argument("--version", required=True)
    p_pub.add_argument("--asset", required=True)
    p_pub.add_argument("--asset-name", default="")
    p_pub.add_argument("--extra-asset", action="append")
    p_pub.add_argument("--extra-asset-name", action="append")
    p_pub.add_argument("--notes", default="")
    p_pub.add_argument("--notes-file", default="")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "init":
            cmd_init(args)
        elif args.command == "check-tokens":
            cmd_check_tokens(args)
        elif args.command == "ensure-repos":
            cmd_ensure_repos(args)
        elif args.command == "push-source":
            cmd_push_source(args)
        elif args.command == "publish-release":
            cmd_publish_release(args)
    except MissingTokensError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
