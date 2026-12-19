# @Author: Himmeltala
# @Date: 2026-12-01 11:56:58
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\remote-access\tests\test_remote_tools.py
# @Description: 远程工具的单元测试

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mcp"))
LOG_PATH = Path(tempfile.mkdtemp(prefix="remote-access-test-")) / "remote-access.log"
os.environ["REMOTE_ACCESS_LOG"] = str(LOG_PATH)

import common  # noqa: E402
import log  # noqa: E402
import policies  # noqa: E402
import remote_tools  # noqa: E402
import smb_transport  # noqa: E402
import ssh_transport  # noqa: E402
import tunnels  # noqa: E402

SERVER = ROOT / "mcp" / "server.py"


def rpc(proc, payload):
    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    return json.loads(proc.stdout.readline())


class TestConfig(unittest.TestCase):
    def test_loads_plain_password_and_env_password(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "hosts.json"
            path.write_text(json.dumps({
                "hosts": {
                    "a": {"os": "linux", "host": "10.0.0.1", "user": "root", "password": "pw"},
                    "b": {"os": "linux", "host": "10.0.0.2", "user": "root", "password": "${ENV:REMOTE_TEST_PW}"},
                }
            }), encoding="utf-8")
            config = common.load_config(path)
            self.assertEqual(common.resolve_host("a", config).host, "10.0.0.1")
            with mock.patch.dict(os.environ, {"REMOTE_TEST_PW": "secret"}, clear=False):
                self.assertEqual(common.secret_value("${ENV:REMOTE_TEST_PW}"), "secret")

    def test_missing_env_is_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(common.ToolError):
                common.secret_value("${ENV:NOT_SET_PW}")

    def test_unknown_host_is_error(self):
        with self.assertRaises(common.ToolError):
            common.resolve_host("nope", {"hosts": {}})

    def test_host_config_defaults_and_capabilities(self):
        host = common.HostConfig.from_entry("w", {
            "host": "10.0.0.2", "user": "administrator", "os": "windows",
            "transport": "auto", "smb_share": "C$",
        })
        self.assertEqual(host.port, 22)
        self.assertEqual(host.shell, "cmd")
        self.assertTrue(host.can_fallback_to_smb())
        self.assertTrue(host.can_exec())
        smb_only = common.HostConfig.from_entry("w", {
            "host": "10.0.0.2", "user": "administrator", "os": "windows", "transport": "smb",
        })
        self.assertFalse(smb_only.can_exec())
        self.assertFalse(smb_only.can_fallback_to_smb())

    def test_decode_windows_gbk_output(self):
        self.assertEqual(common.decode_output("中文错误".encode("gb18030")), "中文错误")
        self.assertEqual(common.decode_output("utf8".encode("utf-8")), "utf8")

    def test_decode_output_prefers_configured_encoding(self):
        self.assertEqual(common.decode_output("中文".encode("cp936"), "cp936"), "中文")
        self.assertEqual(common.decode_output("中文abc".encode("utf-16-le")), "中文abc")
        self.assertEqual(common.decode_output("中文".encode("utf-16")), "中文")

    def test_redacts_secrets_in_log_text(self):
        text = log.redact("password=secret SSHPASS='abc' Authorization: Bearer xyz")
        self.assertNotIn("secret", text)
        self.assertNotIn("abc", text)
        self.assertNotIn("xyz", text)

    def test_run_command_timeout(self):
        with self.assertRaises(common.ToolError) as ctx:
            common.run_command([sys.executable, "-c", "import time; time.sleep(10)"], timeout=1)
        self.assertIn("超时", str(ctx.exception))
        self.assertEqual(common.DEFAULT_TRANSFER_TIMEOUT, 300)


class TestBuilders(unittest.TestCase):
    def setUp(self):
        self.linux = common.HostConfig(
            alias="l", host="10.0.0.1", user="root", password="pw"
        )
        self.windows = common.HostConfig(
            alias="w", host="10.0.0.2", user="administrator", password="pw",
            os="windows", shell="cmd", smb_share="C$",
        )

    def test_ssh_uses_sshpass_env(self):
        argv, env = ssh_transport.build_ssh_exec(self.linux, "uptime")
        self.assertEqual(argv[:2], ["sshpass", "-e"])
        self.assertEqual(env["SSHPASS"], "pw")
        self.assertIn("ssh", argv)
        self.assertNotIn("BatchMode=yes", argv)
        self.assertEqual(argv[-1], "uptime")

    def test_key_auth_skips_sshpass(self):
        cfg = replace(self.linux, key_path="~/.ssh/id_ed25519", password=None)
        argv, env = ssh_transport.build_ssh_exec(cfg, "uptime")
        self.assertNotIn("sshpass", argv)
        self.assertIn("-i", argv)
        self.assertEqual(env, {})

    def test_powershell_is_encoded_with_progress_suppressed(self):
        argv, _ = ssh_transport.build_ssh_exec(self.windows, "Get-Date", "powershell")
        prefix = "powershell -NoProfile -EncodedCommand "
        self.assertTrue(argv[-1].startswith(prefix))
        decoded = base64.b64decode(argv[-1][len(prefix):]).decode("utf-16-le")
        self.assertTrue(decoded.endswith("Get-Date"))
        self.assertIn("$ProgressPreference='SilentlyContinue'", decoded)
        self.assertIn("[Console]::OutputEncoding=[Text.Encoding]::UTF8", decoded)

    def test_utf8_output_prefixes_cmd(self):
        cfg = replace(self.windows, utf8_output=True)
        argv, _ = ssh_transport.build_ssh_exec(cfg, "dir C:\\")
        self.assertEqual(argv[-1], "chcp 65001>nul & dir C:\\")

    def test_scp_upload_and_download(self):
        up, _ = ssh_transport.build_scp(self.linux, "/tmp/a.txt", "/tmp/a.txt", "upload")
        self.assertEqual(up[-2], "/tmp/a.txt")
        self.assertEqual(up[-1], "root@10.0.0.1:/tmp/a.txt")
        win_up, _ = ssh_transport.build_scp(self.windows, "/tmp/a.txt", "C:\\tmp\\a.txt", "upload")
        self.assertEqual(win_up[-1], "administrator@10.0.0.2:C:/tmp/a.txt")
        down, _ = ssh_transport.build_scp(self.linux, "/tmp/b.txt", "/root/b.txt", "download")
        self.assertEqual(down[-2], "root@10.0.0.1:/root/b.txt")
        self.assertEqual(down[-1], "/tmp/b.txt")

    def test_smb_path_mapping(self):
        self.assertEqual(
            smb_transport.parse_smb_path("C$", "C:\\Users\\a.txt"), (None, "C$", "Users/a.txt")
        )
        self.assertEqual(
            smb_transport.parse_smb_path("C$", "D:\\x\\y"), (None, "D$", "x/y")
        )
        self.assertEqual(
            smb_transport.parse_smb_path("D$", "tools\\a.exe"), (None, "D$", "tools/a.exe")
        )
        self.assertEqual(
            smb_transport.parse_smb_path("C$", "//host/share/a/b"), ("host", "share", "a/b")
        )

    def test_smb_script_strings(self):
        self.assertEqual(
            smb_transport.build_smb_script("upload", local=r"C:\a b.txt", remote="Users/a b.txt"),
            'put "C:\\a b.txt" "Users/a b.txt"',
        )
        self.assertEqual(
            smb_transport.build_smb_script("download", local="/tmp/a.txt", remote="Users/a.txt"),
            'get "Users/a.txt" "/tmp/a.txt"',
        )
        self.assertEqual(smb_transport.build_smb_script("list", remote="Users"), 'ls "Users"')
        self.assertEqual(
            smb_transport.build_smb_script("stat", remote="Users/a.txt"), 'allinfo "Users/a.txt"'
        )

    def test_smb_rejects_foreign_unc_host(self):
        transport = smb_transport.SmbTransport(self.windows)
        with self.assertRaises(common.ToolError):
            transport.resolve("//other/share/a.txt")

    def test_ensure_ssh_dirs_linux_and_windows(self):
        with mock.patch.object(common, "run_command", return_value=common.ExecResult(0, "", "", 1)) as runner:
            ssh_transport.SshTransport(self.linux).ensure_dirs("/opt/app/a.jar", 5)
        self.assertEqual(runner.call_args[0][0][-1], "mkdir -p -- /opt/app")
        with mock.patch.object(common, "run_command", return_value=common.ExecResult(0, "", "", 1)) as runner:
            ssh_transport.SshTransport(self.windows).ensure_dirs("D:\\技术组\\app\\a.jar", 5)
        command = runner.call_args[0][0][-1]
        prefix = "powershell -NoProfile -EncodedCommand "
        decoded = base64.b64decode(command[len(prefix):]).decode("utf-16-le")
        # Windows PowerShell 5.1 的 New-Item 只支持 -Path
        self.assertIn("New-Item -ItemType Directory -Force -Path 'D:\\技术组\\app'", decoded)

    def test_windows_kind_uses_encoded_powershell_for_chinese_path(self):
        with mock.patch.object(common, "run_command", return_value=common.ExecResult(2, "", "", 1)) as runner:
            kind = ssh_transport.SshTransport(self.windows).kind("D:\\技术组\\a.txt", 5)
        self.assertEqual(kind, "dir")
        command = runner.call_args[0][0][-1]
        prefix = "powershell -NoProfile -EncodedCommand "
        decoded = base64.b64decode(command[len(prefix):]).decode("utf-16-le")
        self.assertIn("Test-Path -LiteralPath 'D:\\技术组\\a.txt'", decoded)

    def test_smb_kind_detects_missing_and_existing(self):
        transport = smb_transport.SmbTransport(self.windows)
        with mock.patch.object(
            transport, "_run", return_value=common.ExecResult(0, "NT_STATUS_NO_SUCH_FILE listing \\a", "", 1)
        ):
            self.assertEqual(transport.kind("C:\\a.txt", 5), "missing")
        with mock.patch.object(
            transport, "_run", return_value=common.ExecResult(0, "attributes: A", "", 1)
        ):
            self.assertEqual(transport.kind("C:\\a.txt", 5), "exists")


def decoded_ps(argv):
    prefix = "powershell -NoProfile -EncodedCommand "
    return base64.b64decode(argv[-1][len(prefix):]).decode("utf-16-le")


class TestLongRunning(unittest.TestCase):
    def setUp(self):
        self.linux = common.HostConfig(
            alias="l", host="10.0.0.1", user="root", password="pw"
        )
        self.windows = common.HostConfig(
            alias="w", host="10.0.0.2", user="administrator", password="pw",
            os="windows", shell="cmd",
        )

    def test_strip_ansi(self):
        self.assertEqual(common.strip_ansi("\x1b[2Khi\x1b[?25h"), "hi")
        self.assertEqual(common.strip_ansi(""), "")

    def test_linux_spawn_builds_nohup_and_parses_pid(self):
        with mock.patch.object(
            common, "run_command", return_value=common.ExecResult(0, "12345\n", "", 1)
        ) as runner:
            info = ssh_transport.SshTransport(self.linux).spawn("echo hi", "/tmp/a.log", 5)
        self.assertEqual(info["pid"], 12345)
        self.assertEqual(info["logPath"], "/tmp/a.log")
        command = runner.call_args[0][0][-1]
        self.assertIn("nohup sh -c 'echo hi' > /tmp/a.log 2>&1 & echo $!", command)

    def test_windows_spawn_uses_wmi_process_create(self):
        with mock.patch.object(
            common, "run_command", return_value=common.ExecResult(0, "777\r\n", "", 1)
        ) as runner:
            info = ssh_transport.SshTransport(self.windows).spawn("ping -n 100 127.0.0.1", "D:\\logs\\a.log", 5)
        self.assertEqual(info["pid"], 777)
        self.assertEqual(info["logPath"], "D:\\logs\\a.log")
        script = decoded_ps(runner.call_args[0][0])
        self.assertIn("Invoke-CimMethod -ClassName Win32_Process -MethodName Create", script)
        self.assertIn("cmd.exe /c ping -n 100 127.0.0.1 > \"D:\\logs\\a.log\" 2>&1", script)

    def test_spawn_reports_failure(self):
        with mock.patch.object(
            common, "run_command", return_value=common.ExecResult(1, "", "boom", 1)
        ):
            with self.assertRaises(common.ToolError):
                ssh_transport.SshTransport(self.linux).spawn("false", None, 5)

    def test_tail_and_kill_commands(self):
        with mock.patch.object(
            common, "run_command", return_value=common.ExecResult(0, "ok", "", 1)
        ) as runner:
            ssh_transport.SshTransport(self.linux).tail("/tmp/a b.log", 20, 5)
            ssh_transport.SshTransport(self.linux).kill(42, False, 5)
            ssh_transport.SshTransport(self.linux).kill(42, True, 5)
        linux = runner.call_args_list
        self.assertEqual(linux[0][0][0][-1], "tail -n 20 -- '/tmp/a b.log'")
        self.assertEqual(linux[1][0][0][-1], "kill -TERM 42")
        self.assertEqual(linux[2][0][0][-1], "kill -KILL 42")

        with mock.patch.object(
            common, "run_command", return_value=common.ExecResult(0, "", "", 1)
        ) as runner:
            ssh_transport.SshTransport(self.windows).tail("D:\\a b.txt", 20, 5)
            ssh_transport.SshTransport(self.windows).kill(42, True, 5)
        self.assertIn(
            "Get-Content -LiteralPath 'D:\\a b.txt' -Tail 20",
            decoded_ps(runner.call_args_list[0][0][0]),
        )
        self.assertEqual(runner.call_args_list[1][0][0][-1], "taskkill /PID 42 /T /F")

    def test_ports_commands(self):
        with mock.patch.object(
            common, "run_command", return_value=common.ExecResult(0, "", "", 1)
        ) as runner:
            ssh_transport.SshTransport(self.linux).ports(5)
        self.assertIn("ss -ltnp", runner.call_args[0][0][-1])
        with mock.patch.object(
            common, "run_command", return_value=common.ExecResult(0, "", "", 1)
        ) as runner:
            ssh_transport.SshTransport(self.windows).ports(5)
        self.assertIn("netstat -ano", runner.call_args[0][0][-1])


class TestOutputCleaningAndOps(unittest.TestCase):
    def setUp(self):
        self.linux = common.HostConfig(alias="l", host="10.0.0.1", user="root", password="pw")
        self.windows = common.HostConfig(alias="w", host="10.0.0.2", user="administrator",
                                         password="pw", os="windows", shell="cmd")

    def test_clean_clixml(self):
        raw = ('#< CLIXML\r\n<Objs Version="1.1.0.1" '
               'xmlns="http://schemas.microsoft.com/powershell/2004/04">'
               '<S S="Error">第一行_x000D__x000A_第二行</S></Objs>')
        self.assertEqual(common.clean_clixml(raw), "第一行\r\n第二行")
        self.assertEqual(common.clean_clixml("普通错误"), "普通错误")

    def test_wait_commands(self):
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "exited\n", "", 1)) as runner:
            result = ssh_transport.SshTransport(self.linux).wait(42, 10, 40)
        self.assertIn("timeout 10 sh -c 'while kill -0 42", runner.call_args[0][0][-1])
        self.assertEqual(result.stdout.strip(), "exited")
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "timeout\r\n", "", 1)) as runner:
            ssh_transport.SshTransport(self.windows).wait(42, 10, 40)
        self.assertIn("Get-Process -Id 42", decoded_ps(runner.call_args[0][0]))

    def test_wait_port_commands(self):
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "open\n", "", 1)) as runner:
            result = ssh_transport.SshTransport(self.linux).wait_port(25013, 30, 60)
        self.assertEqual(result.stdout.strip(), "open")
        self.assertIn("/dev/tcp/127.0.0.1/25013", runner.call_args[0][0][-1])
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "open\r\n", "", 1)) as runner:
            ssh_transport.SshTransport(self.windows).wait_port(25013, 30, 60)
        self.assertIn("Connect('127.0.0.1',25013)", decoded_ps(runner.call_args[0][0]))

    def test_sha256_commands(self):
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "abc", "", 1)) as runner:
            ssh_transport.SshTransport(self.linux).sha256("/tmp/a b.txt", 5)
        self.assertIn("sha256sum -- '/tmp/a b.txt'", runner.call_args[0][0][-1])
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "abc", "", 1)) as runner:
            ssh_transport.SshTransport(self.windows).sha256("D:\\a.txt", 5)
        self.assertIn("Get-FileHash -Algorithm SHA256 -LiteralPath 'D:\\a.txt'",
                      decoded_ps(runner.call_args[0][0]))

    def test_service_commands(self):
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "", "", 1)) as runner:
            ssh_transport.SshTransport(self.linux).service("restart", "nginx", 5)
        self.assertEqual(runner.call_args[0][0][-1], "systemctl restart nginx")
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "", "", 1)) as runner:
            ssh_transport.SshTransport(self.windows).service("status", "Spooler", 5)
        self.assertIn("Get-Service -Name 'Spooler'", decoded_ps(runner.call_args[0][0]))
        with self.assertRaises(common.ToolError):
            ssh_transport.SshTransport(self.linux).service("start", "", 5)

    def test_schtask_commands(self):
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "created", "", 1)) as runner:
            ssh_transport.SshTransport(self.windows).schtask(
                "create", "TestJob", "echo hi", "startup", None, 5)
        script = decoded_ps(runner.call_args[0][0])
        self.assertIn("Register-ScheduledTask -TaskName 'TestJob'", script)
        self.assertIn("New-ScheduledTaskTrigger -AtStartup", script)
        self.assertIn("/c echo hi", script)
        with mock.patch.object(common, "run_command",
                               return_value=common.ExecResult(0, "", "", 1)) as runner:
            ssh_transport.SshTransport(self.windows).schtask(
                "create", "OnceJob", "echo hi", "once", "2026-12-03 18:00", 5)
        script = decoded_ps(runner.call_args[0][0])
        self.assertIn("ParseExact('2026-12-03 18:00'", script)
        with self.assertRaises(common.ToolError):
            ssh_transport.SshTransport(self.linux).schtask("list", "", None, None, None, 5)


class TestPolicies(unittest.TestCase):
    class FakeTransport:
        def __init__(self, kind):
            self._kind = kind
            self.ensured = False

        def kind(self, remote, timeout):
            return self._kind

        def join(self, remote, name):
            return f"{remote}/{name}"

        def ensure_dirs(self, remote, timeout):
            self.ensured = True

    def test_guard_allows_missing(self):
        transport = self.FakeTransport("missing")
        self.assertTrue(policies.guard_remote_overwrite(transport, "/a", "a", False, 5, False))

    def test_guard_refuses_existing(self):
        transport = self.FakeTransport("file")
        with self.assertRaises(common.ToolError):
            policies.guard_remote_overwrite(transport, "/a", "a", False, 5, False)
        self.assertTrue(policies.guard_remote_overwrite(transport, "/a", "a", True, 5, False))

    def test_guard_unknown_can_defer(self):
        transport = self.FakeTransport("unknown")
        self.assertFalse(policies.guard_remote_overwrite(transport, "/a", "a", False, 5, True))
        with self.assertRaises(common.ToolError):
            policies.guard_remote_overwrite(transport, "/a", "a", False, 5, False)

    def test_fallback_only_on_connection_error(self):
        host = common.HostConfig.from_entry("w", {
            "host": "10.0.0.2", "user": "administrator", "os": "windows",
            "transport": "auto", "smb_share": "C$",
        })
        self.assertTrue(policies.can_fallback_to_smb(host, 255))
        self.assertFalse(policies.can_fallback_to_smb(host, 1))


class TestTools(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config_path = Path(self.temp.name) / "hosts.json"
        self.config_path.write_text(json.dumps({"hosts": {
            "w": {"os": "windows", "host": "10.0.0.2", "user": "administrator",
                  "password": "pw", "transport": "smb", "smb_share": "C$"},
            "wa": {"os": "windows", "host": "10.0.0.3", "user": "administrator",
                   "password": "pw", "transport": "auto", "smb_share": "C$"},
            "l": {"os": "linux", "host": "10.0.0.1", "user": "root",
                  "password": "pw", "transport": "auto"},
        }}), encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"REMOTE_ACCESS_CONFIG": str(self.config_path)}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_hosts_hides_password(self):
        data = remote_tools.tool_remote_hosts({})
        text = json.dumps(data, ensure_ascii=False)
        self.assertNotIn("password", text)
        self.assertNotIn('"pw"', text)
        self.assertIn("w", [item["alias"] for item in data["hosts"]])

    def test_exec_on_smb_windows_reports_openssh(self):
        with self.assertRaises(common.ToolError) as ctx:
            remote_tools.tool_remote_exec({"alias": "w", "command": "dir"})
        self.assertIn("OpenSSH", str(ctx.exception))

    def test_download_refuses_existing_file(self):
        local = Path(self.temp.name) / "exists.txt"
        local.write_text("keep", encoding="utf-8")
        with self.assertRaises(common.ToolError):
            remote_tools.tool_remote_download({"alias": "w", "remote": "C:\\a.txt", "local": str(local)})
        self.assertEqual(local.read_text(encoding="utf-8"), "keep")

    def test_upload_refuses_existing_remote_file(self):
        local = Path(self.temp.name) / "a.txt"
        local.write_text("x", encoding="utf-8")
        with mock.patch.object(ssh_transport.SshTransport, "kind", return_value="file"):
            with self.assertRaises(common.ToolError) as ctx:
                remote_tools.tool_remote_upload({"alias": "l", "local": str(local), "remote": "/opt/a.txt"})
        self.assertIn("已存在", str(ctx.exception))

    def test_upload_auth_error_does_not_fall_back_to_smb(self):
        local = Path(self.temp.name) / "a.txt"
        local.write_text("x", encoding="utf-8")
        failure = common.ExecResult(1, "", "Permission denied", 1)
        with mock.patch.object(ssh_transport.SshTransport, "kind", return_value="missing"), \
                mock.patch.object(ssh_transport.SshTransport, "ensure_dirs"), \
                mock.patch.object(smb_transport.SmbTransport, "upload") as smb_upload, \
                mock.patch.object(common, "run_command", return_value=failure):
            with self.assertRaises(common.ToolError) as ctx:
                remote_tools.tool_remote_upload({"alias": "wa", "local": str(local), "remote": "C:\\a.txt"})
            smb_upload.assert_not_called()
        self.assertIn("SCP 上传失败", str(ctx.exception))

    def test_upload_connection_error_falls_back_to_smb(self):
        local = Path(self.temp.name) / "a.txt"
        local.write_text("x", encoding="utf-8")
        failure = common.ExecResult(255, "", "Connection refused", 1)
        smb_ok = (common.ExecResult(0, "", "", 1), "C$", "a.txt")
        with mock.patch.object(ssh_transport.SshTransport, "kind", return_value="missing"), \
                mock.patch.object(ssh_transport.SshTransport, "ensure_dirs"), \
                mock.patch.object(smb_transport.SmbTransport, "kind", return_value="missing"), \
                mock.patch.object(smb_transport.SmbTransport, "ensure_dirs"), \
                mock.patch.object(smb_transport.SmbTransport, "upload", return_value=smb_ok), \
                mock.patch.object(common, "run_command", return_value=failure):
            data = remote_tools.tool_remote_upload({"alias": "wa", "local": str(local), "remote": "C:\\a.txt"})
        self.assertEqual(data["transport"], "smb")
        self.assertIn("SCP 上传失败", data["scpError"])

    def test_kill_rejects_invalid_pid(self):
        with self.assertRaises(common.ToolError):
            remote_tools.tool_remote_kill({"alias": "l", "pid": 0})
        with self.assertRaises(common.ToolError):
            remote_tools.tool_remote_kill({"alias": "l", "pid": "42"})

    def test_exec_strip_ansi_option(self):
        output = common.ExecResult(0, "\x1b[2Kdone", "", 1)
        with mock.patch.object(ssh_transport.SshTransport, "exec", return_value=output):
            data = remote_tools.tool_remote_exec({"alias": "l", "command": "x", "strip_ansi": True})
        self.assertEqual(data["stdout"], "done")

    def test_upload_if_changed_skips_identical(self):
        local = Path(self.temp.name) / "a.txt"
        local.write_text("x", encoding="utf-8")
        digest = common.sha256_file(local)
        with mock.patch.object(ssh_transport.SshTransport, "kind", return_value="file"), \
                mock.patch.object(ssh_transport.SshTransport, "sha256",
                                  return_value=common.ExecResult(0, digest, "", 1)), \
                mock.patch.object(ssh_transport.SshTransport, "upload") as upload:
            data = remote_tools.tool_remote_upload({
                "alias": "l", "local": str(local), "remote": "/opt/a.txt", "if_changed": True,
            })
        self.assertTrue(data["skipped"])
        upload.assert_not_called()

    def test_upload_if_changed_uploads_different(self):
        local = Path(self.temp.name) / "a.txt"
        local.write_text("x", encoding="utf-8")
        with mock.patch.object(ssh_transport.SshTransport, "kind", return_value="file"), \
                mock.patch.object(ssh_transport.SshTransport, "sha256",
                                  return_value=common.ExecResult(0, "0" * 64, "", 1)), \
                mock.patch.object(ssh_transport.SshTransport, "ensure_dirs"), \
                mock.patch.object(ssh_transport.SshTransport, "upload",
                                  return_value=common.ExecResult(0, "", "", 1)):
            data = remote_tools.tool_remote_upload({
                "alias": "l", "local": str(local), "remote": "/opt/a.txt", "if_changed": True,
            })
        self.assertNotIn("skipped", data)
        self.assertEqual(data["remote"], "/opt/a.txt")

    def test_tunnel_start_list_stop(self):
        host = common.HostConfig.from_entry("l", {
            "os": "linux", "host": "10.0.0.1", "user": "root", "password": "pw",
        })
        process = mock.Mock()
        process.pid = 4321
        process.poll.return_value = None
        with mock.patch.object(tunnels.subprocess, "Popen", return_value=process), \
                mock.patch.object(tunnels.common, "port_state", side_effect=["closed", "open"]):
            started = tunnels.start(host, "127.0.0.1", 18080, "127.0.0.1", 80, timeout=2)
        self.assertTrue(started["running"])
        self.assertEqual(started["local"], "127.0.0.1:18080")
        self.assertEqual(len(tunnels.list_tunnels()), 1)
        stopped = tunnels.stop(started["id"])
        self.assertTrue(stopped["stopped"])
        self.assertEqual(tunnels.list_tunnels(), [])

    def test_tunnel_requires_ports(self):
        with self.assertRaises(common.ToolError):
            remote_tools.tool_remote_tunnel_start({"alias": "l"})

    def test_tunnel_stop_unknown_id(self):
        with self.assertRaises(common.ToolError):
            remote_tools.tool_remote_tunnel_stop({"id": "missing"})

    def test_probe_uses_configured_ports(self):
        with mock.patch.object(common, "port_state", side_effect=lambda host, port: "open"):
            data = remote_tools.tool_remote_probe({"host": "10.0.0.9", "ports": [22, 445]})
        self.assertEqual([item["state"] for item in data["ports"]], ["open", "open"])


class TestProtocol(unittest.TestCase):
    def setUp(self):
        self.proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )

    def tearDown(self):
        self.proc.terminate()
        self.proc.wait(timeout=5)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None:
                stream.close()

    def test_initialize_and_tools_list(self):
        init = rpc(self.proc, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "0"}},
        })
        self.assertEqual(init["result"]["serverInfo"]["name"], "remote")
        self.assertRegex(init["result"]["serverInfo"]["version"], r"^\d+\.\d+\.\d+$")
        listing = rpc(self.proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [item["name"] for item in listing["result"]["tools"]]
        self.assertEqual(len(names), 16)
        for name in ("remote_exec", "remote_spawn", "remote_tail", "remote_kill", "remote_ports",
                     "remote_wait", "remote_service", "remote_schtask",
                     "remote_tunnel_start", "remote_tunnel_list", "remote_tunnel_stop"):
            self.assertIn(name, names)

    def test_unknown_method(self):
        resp = rpc(self.proc, {"jsonrpc": "2.0", "id": 3, "method": "no/such"})
        self.assertEqual(resp["error"]["code"], -32601)

    def test_initialize_version_negotiation(self):
        init = rpc(self.proc, {
            "jsonrpc": "2.0", "id": 5, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "0"}},
        })
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        same = rpc(self.proc, {
            "jsonrpc": "2.0", "id": 6, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "0"}},
        })
        self.assertEqual(same["result"]["protocolVersion"], "2024-11-05")
        fallback = rpc(self.proc, {
            "jsonrpc": "2.0", "id": 61, "method": "initialize",
            "params": {"protocolVersion": "1999-01-01", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "0"}},
        })
        self.assertEqual(fallback["result"]["protocolVersion"], "2025-06-18")

    def test_unknown_tool_is_protocol_error(self):
        resp = rpc(self.proc, {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                               "params": {"name": "no_such_tool", "arguments": {}}})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_invalid_arguments_is_protocol_error(self):
        resp = rpc(self.proc, {"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                               "params": {"name": "remote_probe", "arguments": {}}})
        self.assertEqual(resp["error"]["code"], -32602)
        self.assertIn("host", resp["error"]["message"])

    def test_execution_error_is_tool_result(self):
        resp = rpc(self.proc, {"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                               "params": {"name": "remote_tunnel_stop", "arguments": {"id": "missing"}}})
        self.assertNotIn("error", resp)
        self.assertTrue(resp["result"]["isError"])
        self.assertIn("隧道不存在", resp["result"]["content"][0]["text"])

    def test_params_not_object_is_protocol_error(self):
        resp = rpc(self.proc, {"jsonrpc": "2.0", "id": 10, "method": "ping", "params": [1]})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_arguments_not_object_is_protocol_error(self):
        resp = rpc(self.proc, {"jsonrpc": "2.0", "id": 11, "method": "tools/call",
                               "params": {"name": "remote_hosts", "arguments": [1]}})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_tool_name_not_string_is_protocol_error(self):
        resp = rpc(self.proc, {"jsonrpc": "2.0", "id": 12, "method": "tools/call",
                               "params": {"name": {"x": 1}, "arguments": {}}})
        self.assertEqual(resp["error"]["code"], -32602)

    def test_parse_error(self):
        self.proc.stdin.write("{bad json\n")
        self.proc.stdin.flush()
        resp = json.loads(self.proc.stdout.readline())
        self.assertEqual(resp["error"]["code"], -32700)

    def test_tool_call_writes_log_file(self):
        rpc(self.proc, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "remote_hosts", "arguments": {}}})
        text = LOG_PATH.read_text(encoding="utf-8")
        self.assertIn('"tool": "remote_hosts"', text)
        self.assertIn('"isError": false', text)


if __name__ == "__main__":
    unittest.main()
