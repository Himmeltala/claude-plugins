import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mcp"))

import common  # noqa: E402
import remote_tools  # noqa: E402
import server  # noqa: E402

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
            self.assertEqual(common.resolve_host("a", config)["host"], "10.0.0.1")
            with mock.patch.dict(os.environ, {"REMOTE_TEST_PW": "secret"}, clear=False):
                self.assertEqual(common.secret_value("${ENV:REMOTE_TEST_PW}"), "secret")

    def test_missing_env_is_error(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(common.ToolError):
                common.secret_value("${ENV:NOT_SET_PW}")

    def test_unknown_host_is_error(self):
        with self.assertRaises(common.ToolError):
            common.resolve_host("nope", {"hosts": {}})

    def test_decode_windows_gbk_output(self):
        self.assertEqual(common.decode_output("中文错误".encode("gb18030")), "中文错误")
        self.assertEqual(common.decode_output("utf8".encode("utf-8")), "utf8")


class TestBuilders(unittest.TestCase):
    def setUp(self):
        self.linux = {"alias": "l", "os": "linux", "host": "10.0.0.1", "port": 22,
                      "user": "root", "password": "pw", "transport": "auto"}
        self.windows = {"alias": "w", "os": "windows", "host": "10.0.0.2", "port": 22,
                        "user": "administrator", "password": "pw", "shell": "cmd",
                        "smb_share": "C$", "transport": "auto"}

    def test_ssh_uses_sshpass_env(self):
        argv, env = remote_tools.build_ssh_exec(self.linux, "uptime")
        self.assertEqual(argv[:2], ["sshpass", "-e"])
        self.assertEqual(env["SSHPASS"], "pw")
        self.assertIn("ssh", argv)
        self.assertNotIn("BatchMode=yes", argv)
        self.assertEqual(argv[-1], "uptime")

    def test_key_auth_skips_sshpass(self):
        cfg = dict(self.linux, key_path="~/.ssh/id_ed25519")
        cfg.pop("password")
        argv, env = remote_tools.build_ssh_exec(cfg, "uptime")
        self.assertNotIn("sshpass", argv)
        self.assertIn("-i", argv)
        self.assertEqual(env, {})

    def test_powershell_is_encoded(self):
        argv, _ = remote_tools.build_ssh_exec(self.windows, "Get-Date", "powershell")
        prefix = "powershell -NoProfile -EncodedCommand "
        self.assertTrue(argv[-1].startswith(prefix))
        decoded = base64.b64decode(argv[-1][len(prefix):]).decode("utf-16-le")
        self.assertEqual(decoded, "Get-Date")

    def test_scp_upload_and_download(self):
        up, _ = remote_tools.build_scp(self.linux, "/tmp/a.txt", "/tmp/a.txt", "upload")
        self.assertEqual(up[-2], "/tmp/a.txt")
        self.assertEqual(up[-1], "root@10.0.0.1:/tmp/a.txt")
        win_up, _ = remote_tools.build_scp(self.windows, "/tmp/a.txt", "C:\\tmp\\a.txt", "upload")
        self.assertEqual(win_up[-1], "administrator@10.0.0.2:C:/tmp/a.txt")
        down, _ = remote_tools.build_scp(self.linux, "/tmp/b.txt", "/root/b.txt", "download")
        self.assertEqual(down[-2], "root@10.0.0.1:/root/b.txt")
        self.assertEqual(down[-1], "/tmp/b.txt")

    def test_smb_path_mapping(self):
        self.assertEqual(remote_tools.parse_smb_path("C$", "C:\\Users\\a.txt"), ("C$", "Users/a.txt"))
        self.assertEqual(remote_tools.parse_smb_path("C$", "D:\\x\\y"), ("D$", "x/y"))
        self.assertEqual(remote_tools.parse_smb_path("D$", "tools\\a.exe"), ("D$", "tools/a.exe"))
        self.assertEqual(remote_tools.parse_smb_path("C$", "//host/share/a/b"), ("share", "a/b"))

    def test_smb_command_strings(self):
        argv, script = remote_tools.build_smb_command(self.windows, "C$", "upload", local=r"C:\a b.txt", remote="Users/a b.txt")
        self.assertEqual(script, 'put "C:\\a b.txt" "Users/a b.txt"')
        self.assertEqual(argv[0], "smbclient")
        _, script = remote_tools.build_smb_command(self.windows, "C$", "download", local="/tmp/a.txt", remote="Users/a.txt")
        self.assertEqual(script, 'get "Users/a.txt" "/tmp/a.txt"')
        _, script = remote_tools.build_smb_command(self.windows, "C$", "list", remote="Users")
        self.assertEqual(script, 'ls "Users"')


class TestTools(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config_path = Path(self.temp.name) / "hosts.json"
        self.config_path.write_text(json.dumps({"hosts": {
            "w": {"os": "windows", "host": "10.0.0.2", "user": "administrator",
                  "password": "pw", "transport": "smb", "smb_share": "C$"},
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
        self.assertEqual(data["hosts"][0]["alias"], "w")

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
        listing = rpc(self.proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [item["name"] for item in listing["result"]["tools"]]
        self.assertEqual(len(names), 6)
        self.assertIn("remote_exec", names)

    def test_unknown_method(self):
        resp = rpc(self.proc, {"jsonrpc": "2.0", "id": 3, "method": "no/such"})
        self.assertEqual(resp["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
