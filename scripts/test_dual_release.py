import base64
import tempfile
import unittest
from pathlib import Path

from dual_release import (
    GITEE_TOKEN_URL,
    GITHUB_TOKEN_URL,
    MissingTokensError,
    build_latest_manifest,
    build_parser,
    encode_multipart_file,
    git_basic_auth_header,
    load_tokens,
    redact_secrets,
    save_tokens,
)


class DualReleaseTests(unittest.TestCase):
    def test_redact_secrets_masks_plain_and_url_encoded_tokens(self) -> None:
        raw = "failed at https://gitee.com/api?access_token=abc+123/xyz and Bearer ghp_secret999"
        redacted = redact_secrets(raw, ["abc+123/xyz", "ghp_secret999"])
        self.assertNotIn("abc+123/xyz", redacted)
        self.assertNotIn("ghp_secret999", redacted)
        self.assertIn("***REDACTED***", redacted)

        encoded_raw = "url=abc%2B123%2Fxyz"
        self.assertNotIn("abc%2B123%2Fxyz", redact_secrets(encoded_raw, ["abc+123/xyz"]))

    def test_git_basic_auth_header_encodes_credentials(self) -> None:
        header = git_basic_auth_header("user1", "tok123")
        self.assertTrue(header.startswith("Authorization: Basic "))
        decoded = base64.b64decode(header.split(" ", 2)[2]).decode("utf-8")
        self.assertEqual(decoded, "user1:tok123")

    def test_build_latest_manifest_canonical_shape(self) -> None:
        m = build_latest_manifest(
            version="1.2.0",
            notes="新增自动更新",
            asset_name="MyApp-1.2.0-x64.exe",
            download_url="https://gitee.com/demo-owner/my-app-updates/releases/download/v1.2.0/MyApp-1.2.0-x64.exe",
            sha256="AA" * 32,
            size=9_000_000,
            published_at="2026-11-27T15:00:00Z",
        )
        self.assertEqual(m["version"], "1.2.0")
        self.assertEqual(m["tag"], "v1.2.0")
        self.assertEqual(m["sha256"], "aa" * 32)
        self.assertEqual(m["size"], 9_000_000)
        self.assertEqual(m["assetName"], "MyApp-1.2.0-x64.exe")

    def test_encode_multipart_file_includes_fields_and_binary_payload(self) -> None:
        body, ctype = encode_multipart_file(
            fields={"access_token": "tok"},
            file_field="file",
            filename="MyApp.exe",
            file_bytes=b"\x00\x01MZ",
        )
        self.assertIn("multipart/form-data; boundary=", ctype)
        self.assertIn(b'name="access_token"\r\n\r\ntok\r\n', body)
        self.assertIn(b'name="file"; filename="MyApp.exe"', body)
        self.assertIn(b"\x00\x01MZ", body)

    def test_load_tokens_priority_secrets_dir_over_env_and_inline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sec_dir = Path(tmp)
            save_tokens(sec_dir, "gh_from_file", "ge_from_file")
            gh, ge = load_tokens(
                sec_dir,
                env={"GITHUB_TOKEN": "gh_from_env", "GITEE_TOKEN": "ge_from_env"},
                inline_github="gh_from_inline",
                inline_gitee="ge_from_inline",
            )
            self.assertEqual((gh, ge), ("gh_from_file", "ge_from_file"))

    def test_load_tokens_reads_inline_reserved_slots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gh, ge = load_tokens(
                Path(tmp),
                env={},
                inline_github="gh_inline_slot",
                inline_gitee="ge_inline_slot",
            )
            self.assertEqual((gh, ge), ("gh_inline_slot", "ge_inline_slot"))

    def test_missing_tokens_error_contains_setup_links_and_init_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(MissingTokensError) as ctx:
                load_tokens(Path(tmp), env={}, inline_github="", inline_gitee="", allow_interactive=False)
            msg = str(ctx.exception)
            self.assertIn(GITHUB_TOKEN_URL, msg)
            self.assertIn(GITEE_TOKEN_URL, msg)
            self.assertIn("init", msg)
            self.assertIn("github-token.txt", msg)
            self.assertIn("gitee-token.txt", msg)

    def test_save_tokens_persists_locally_and_loads_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sec_dir = Path(tmp) / "nested"
            gh_path, ge_path = save_tokens(sec_dir, "gh_saved_1", "ge_saved_2")
            self.assertTrue(gh_path.is_file())
            self.assertTrue(ge_path.is_file())
            gh, ge = load_tokens(sec_dir, env={}, inline_github="", inline_gitee="")
            self.assertEqual((gh, ge), ("gh_saved_1", "ge_saved_2"))

    def test_common_flags_work_before_and_after_subcommand(self) -> None:
        parser = build_parser()
        a1 = parser.parse_args(["--non-interactive", "--secrets-dir", "/tmp/a", "check-tokens"])
        a2 = parser.parse_args(["check-tokens", "--non-interactive", "--secrets-dir", "/tmp/b"])
        self.assertTrue(a1.non_interactive)
        self.assertEqual(a1.secrets_dir, "/tmp/a")
        self.assertTrue(a2.non_interactive)
        self.assertEqual(a2.secrets_dir, "/tmp/b")


if __name__ == "__main__":
    unittest.main()
