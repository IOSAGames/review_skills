"""Local bridge for the appstore-project-sync Codex skill. Standard library only."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from ios_project import inspect_ios, local, read_plist

HERE = Path(__file__).resolve().parent
SKILL_VERSION = "1.0.1"
BINDING = ".appstore-platform.json"
LAUNCHERS = ("AppStore-Update.cmd", "AppStore-Update.command")
GIT_SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|github_pat_[\w]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|https?://[^\s/@]+:[^\s/@]+@|[?&]token=[\w-]{16,}|AKIA[0-9A-Z]{16}"
)
PROTECTED = re.compile(
    r"(?i)(?:^|/)(?:tool/config\.json|private\.xcconfig|\.env(?:\..*)?|\.evc-signing|\.appstore-platform\.json|\.runtime|\.netrc|\.npmrc|\.pypirc|\.ssh|id_(?:ed25519|rsa)|(?:credentials|service[-_]?account)[^/]*\.json|key\.properties|local\.properties)(?:/|$)|\.(?:p8|p12|pfx|pem|key|seed|jks|keystore|mobileprovision|dpapi|db|ipa)$"
)
SOURCE = (
    "pubspec.yaml",
    "ios/Runner.xcodeproj/project.pbxproj",
    "ios/Podfile.lock",
    "codemagic.yaml",
    "codemagic.yml",
    "framework_manifest.json",
    "lib/main.dart",
    "tools.cmd",
)
COPY = re.compile(r"(?i)(?:资料|商店资料|应用资料|materials|metadata|appstore)\.(?:md|txt)")
NOTES = re.compile(r"(?i)(?:审核备注|(?:app[ _-]?)?review[ _-]?notes)\.txt")
PAGE = re.compile(r"(?i)(?:隐私政策|隐私协议|技术支持|privacy(?:[ _-]?policy)?|support)\.html?")
REPO = re.compile(r"(?:https://[a-zA-Z0-9.-]+/|git@[a-zA-Z0-9.-]+:)[\w.-]+(?:/[\w.-]+)+", re.ASCII)
SKILLS = ("ios-flutter-platform", "appstore-materials", "cloudflare-page-upload")
CONFIG_KEYS = ("AppAddress", "AppChannel", "FACEBOOK_APP_ID", "FACEBOOK_CLIENT_TOKEN")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    check(not path.is_symlink() and path.stat().st_size < 262144, "绑定记录异常")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    check(isinstance(data, dict), "无效绑定记录")
    return data


def manager_origin(value):
    error = "管理平台接口地址请使用 HTTPS 根地址或 http://127.0.0.1:端口"
    check(value and not re.search(r"[\s\\?#@]", value), error)
    parsed = urllib.parse.urlsplit(value)
    check(parsed.hostname and parsed.path in ("", "/", "/api", "/api/"), error)
    port = parsed.port
    if parsed.scheme == "http":
        check(parsed.hostname == "127.0.0.1" and port, error)
        return f"http://127.0.0.1:{port}"
    check(parsed.scheme == "https" and port != 0, error)
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname.encode("idna").decode()
    return "https://" + host + (f":{port}" if port and port != 443 else "")


def session(expected_url=None):
    url, token = os.getenv("APPSTORE_MANAGER_URL"), os.getenv("APPSTORE_MANAGER_TOKEN")
    if not url and not token:
        locator = HERE.parent / "manager.path"
        home = os.getenv("APPSTORE_MANAGER_HOME") or (
            locator.read_text(encoding="utf-8-sig").strip() if locator.is_file() else str(HERE.parents[2])
        )
        check(sys.platform == "win32" and Path(home).is_absolute(), "请配置管理端位置或本地转发地址")
        stored = Path(home) / ".runtime" / "lan-session.dpapi"
        check(stored.is_file(), "请先启动本机 P1-LAN-Manager.cmd，或设置 APPSTORE_MANAGER_HOME")
        script = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Security
$s=Get-Content -Raw -LiteralPath $env:SYNC_SESSION_FILE | ConvertFrom-Json
$p=Get-Process -Id $s.process
if($p.ProcessName -ne 'node' -or $p.StartTime.ToFileTimeUtc().ToString() -ne $s.started -or !(Get-NetTCPConnection -State Listen -LocalPort $s.port -LocalAddress 127.0.0.1 -OwningProcess $p.Id)){throw 'offline'}
$b=[Security.Cryptography.ProtectedData]::Unprotect([Convert]::FromBase64String($s.secret),$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
$v=[Text.Encoding]::UTF8.GetString($b)
if($v -cne "$($s.process)/$($s.started)/$($s.port)/"+$v.Split('/')[-1]){throw 'mismatch'}
[Console]::Write("$($s.port) "+$v.Split('/')[-1])
"""
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env={**os.environ, "SYNC_SESSION_FILE": str(stored)},
            capture_output=True,
            timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
            cwd=HERE,
        )
        check(proc.returncode == 0, "本机管理端会话已失效，请检查后台服务")
        port, token = proc.stdout.decode("ascii").split()
        url = "http://127.0.0.1:" + port
    check(url and token and re.fullmatch(r"[!-~]{16,4096}", token), "请配置有效的管理平台地址和会话")
    url = manager_origin(url)
    # A pasted prompt can select a project but cannot redirect an existing credential.
    if expected_url is not None:
        check(manager_origin(expected_url) == url, "指令中的接口地址与已授权管理平台不一致，请核对连接")
    return url, token


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Manager:
    def __init__(self, expected_url=None):
        self.url, self.token = session(expected_url)
        self.client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def post(self, data, endpoint="connect"):
        raw = isinstance(data, bytes)
        req = urllib.request.Request(
            self.url + "/api/" + endpoint,
            data if raw else json.dumps(data, ensure_ascii=False).encode(),
            {
                "Origin": self.url,
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/octet-stream" if raw else "application/json",
            },
        )
        try:
            with self.client.open(req, timeout=210) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                msg = json.load(e).get("error")
            except ValueError:
                msg = None
            raise ValueError(msg or "管理端请求失败，HTTP " + str(e.code)) from None


def find_git():
    # Winget may have installed Git after the current Codex session inherited PATH.
    configured = shutil.which("git")
    if configured and Path(configured).resolve().parent != Path.cwd():
        return configured
    if sys.platform == "win32":
        for key, subdir in (("ProgramFiles", "Git"), ("LOCALAPPDATA", "Programs/Git")):
            if os.getenv(key):
                exe = Path(os.environ[key]) / subdir / "cmd" / "git.exe"
                if exe.is_file():
                    return str(exe)
    return None


def ensure_git(install=False):
    if not find_git() and install:
        if sys.platform == "win32":
            command = ["winget", "install", "--exact", "--id", "Git.Git", "--source", "winget", "--silent"]
        elif shutil.which("brew"):
            command = ["brew", "install", "git"]
        elif shutil.which("apt-get"):
            command = ([] if os.geteuid() == 0 else ["sudo", "-n"]) + ["apt-get", "install", "-y", "git"]
        else:
            raise ValueError("缺少 Git，请通过系统软件管理器安装后重试")
        check(shutil.which(command[0]), "找不到系统安装工具，请安装 Git 后重试")
        result = subprocess.run(command, cwd=HERE, capture_output=True, timeout=600)
        check(result.returncode == 0, "Git 安装失败，请检查系统安装权限与软件源")
    check(find_git(), "未检测到 Git，请运行 ensure-git 安装，安装后可能需要重新加载 PATH")
    return git(HERE, "--version")


def git(root, *args, optional=False, env=None, binary=False, local_auth=False, stdin=None):
    exe = find_git()
    check(exe, "未检测到 Git，请运行 ensure-git 安装")
    run_env = {k: v for k, v in os.environ.items() if not k.startswith(("APPSTORE_", "GIT_"))}
    run_env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1"})
    run_env.update(env or {})
    r = subprocess.run(
        [
            exe,
            *([] if args[0] == "commit" else ["-c", "core.hooksPath=" + str(HERE / "no-hooks")]),
            "-c",
            "core.fsmonitor=false",
            *([] if local_auth else ["-c", "credential.helper="]),
            *args,
        ],
        cwd=root,
        env=run_env,
        input=stdin,
        capture_output=True,
        timeout=260,
    )
    if r.returncode:
        if optional:
            return ""
        raise ValueError("Git 操作失败，请核对分支、提交、远端权限和网络。未强推或改写历史。")
    return r.stdout if binary else r.stdout.decode("utf-8").strip()


def normalize(url):
    check(REPO.fullmatch(url) and ".." not in url, "Git 地址须为无凭据的 HTTPS 或 git@ 地址")
    return url.removeprefix("https://").removeprefix("git@").replace(":", "/").removesuffix(".git")


def read_git(root):
    top = git(root, "rev-parse", "--show-toplevel", optional=True)
    check(not top or Path(top).resolve() == root, "请在独立 Git 仓库根目录操作，不能绑定父级仓库")
    if not top:
        return "", "", ""
    origin = git(root, "config", "--get-all", "remote.origin.url", optional=True)
    if origin:
        normalize(origin)
    elif git(root, "remote"):
        raise ValueError("已有其他远端，先核对并明确 origin，再运行同步")
    return (
        origin,
        git(root, "branch", "--show-current"),
        git(root, "rev-parse", "--verify", "HEAD", optional=True),
    )


DISPLAYS = {"iPhone": "APP_IPHONE_67", "iPad": "APP_IPAD_PRO_3GEN_129"}


def screenshot_devices(ios):
    if ios is None:
        # A materials-only repository has no Runner target. Keep legacy imports available.
        return list(DISPLAYS)
    return [d for d in DISPLAYS if d in ios["devices"].split(" / ")]


def screenshots(folder, root):
    if not folder.is_dir():
        return []
    check(folder.resolve().is_relative_to(root) and not folder.is_symlink(), "图片目录越界")
    return [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg")
            and not p.stem.lower().endswith("-poster")]


def collect(root, include_store=True):
    files, images = {}, []

    def add(path):
        check(
            path.resolve().is_relative_to(root) and not path.is_symlink() and path.stat().st_size <= 750000,
            "资料文件过大或为外部链接",
        )
        content = path.read_bytes()
        check(not GIT_SECRET.search(content), "导入文件含疑似密钥或访问令牌，请先移除")
        files[path.relative_to(root).as_posix()] = content.decode(
            "utf-8" if PAGE.fullmatch(path.name) else "utf-8-sig"
        )

    for path in SOURCE:
        if (root / path).is_file():
            add(root / path)
    store = root / "AppStore"
    if include_store and store.is_dir():
        check(not store.is_symlink() and store.resolve().is_relative_to(root), "AppStore 必须在项目内")
        for path in store.iterdir():
            if path.is_file() and any(pattern.fullmatch(path.name) for pattern in (COPY, NOTES, PAGE)):
                add(path)
        for device in screenshot_devices(inspect_ios(root, files)):
            display = DISPLAYS[device]
            pics = screenshots(store / "images" / device, root) or screenshots(store / device, root)
            if device == "iPhone":
                large = screenshots(store / "images" / "iPhone-1320x2868", root)
                if len(large) >= 5 or not pics:
                    pics = large
            check(len(pics) <= 10, "同规格截图最多 10 张")
            for pic in sorted(pics, key=lambda x: re.sub(r"\d+", lambda m: m[0].zfill(8), x.name.lower())):
                check(
                    not pic.is_symlink()
                    and pic.resolve().is_relative_to(root)
                    and pic.stat().st_size <= 10485760,
                    "图片过大或为外部链接",
                )
                images.append((pic, display))
    return files, images


def collect_for_upload(root):
    # Compare the Runner policy locally, without reading store text or screenshots.
    files, images = collect(root, include_store=False)
    policy = local(root, "AppStore/privacy.html")
    if policy.is_file() and policy.stat().st_size <= 750000:
        files["AppStore/privacy.html"] = policy.read_bytes().decode("utf-8")
    return files, images


def framework_probe(root, script):
    """Run only the paired skill's read-only checks. Never expose its raw project report."""
    path = HERE.parents[1] / SKILLS[0] / "scripts" / script
    if not path.is_file():
        return {}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("APPSTORE_", "PLATFORM_", "AWS_"))}
    proc = subprocess.run([sys.executable, "-B", str(path), str(root)], capture_output=True,
                          cwd=HERE, timeout=90, env={**env, "PYTHONUTF8": "1"})
    if proc.returncode:
        return {}
    try:
        report = json.loads(proc.stdout)
        return report if isinstance(report, dict) else {}
    except ValueError:
        return {}


def inspect_local(root, files, images):
    needed = []
    flutter = bool(re.search(r"(?m)^\s*flutter\s*:", files.get("pubspec.yaml", "")))
    verified = False
    fb = ""
    action = None
    framework_version = None
    if flutter:
        if "framework_manifest.json" not in files:
            report = framework_probe(root, "inspect_project.py")
            mode = (report.get("implementation") or {}).get("mode")
            action = "design_required" if mode == "design_required" else "integrate"
        else:
            data = framework_probe(root, "verify.py")
            try:
                manifest = json.loads(files["framework_manifest.json"])
                if isinstance(manifest, dict):
                    framework_version = manifest.get("frameworkVersion")
            except ValueError:
                pass
            verified = bool(framework_version and files.get("tools.cmd") and data.get("structural_checks") == "passed")
            fb = data.get("facebook_sdk_version") or ""
            if not verified:
                action = "repair"
        if not verified:
            needed.append(SKILLS[0])
    missing = [
        p
        for p in ("资料.txt", "App Review Notes.txt", "privacy.html", "support.html")
        if not files.get("AppStore/" + p, "").strip()
    ]
    ios = inspect_ios(root, files)
    devices = screenshot_devices(ios)
    if not devices:
        missing.append("需核对 Release 目标设备")
    for device in devices:
        count = sum(DISPLAYS[device] == kind for path, kind in images)
        if count < 5:
            missing.append(device.upper() + " " + str(count) + "/5")
    if missing:
        needed.append(SKILLS[1])
    return {
        "skillVersion": SKILL_VERSION,
        "ios": ios,
        "screenshotDevices": devices,
        "screenshotFolders": sorted({path.parent.relative_to(root).as_posix() for path, _ in images}),
        "skills": {name: (HERE.parents[1] / name / "SKILL.md").is_file() for name in SKILLS},
        "flutter": flutter,
        "verified": verified,
        "frameworkAction": action,
        "frameworkVersion": framework_version if verified else None,
        "facebook": fb,
        "needed": needed,
        "missing": missing,
        "files": list(files),
        "imageCount": len(images),
    }


def workspace(root):
    _, branch, head = read_git(root)
    dirty = not head or bool(git(root, "status", "--porcelain", "--untracked-files=normal"))
    return dict(branch=branch, head=head, dirty=dirty)


def check_history(root, commit, require_clean=True):
    check(
        not require_clean or not git(root, "status", "--porcelain", "--untracked-files=normal"),
        "推送前请核对未提交的文件，排除绑定文件和秘密后提交目标变更",
    )
    check(git(root, "rev-parse", "--is-shallow-repository") == "false", "浅克隆无法核对历史，请先补全历史")
    paths = git(
        root,
        "-c",
        "core.quotePath=false",
        "log",
        "--format=",
        "--name-only",
        "--no-renames",
        "-z",
        commit,
        binary=True,
    )
    check(
        not any(PROTECTED.search(s.decode("utf8", "replace").strip()) for s in paths.split(b"\0")),
        "历史包含签名文件、绑定记录或其他敏感路径，已停止推送",
    )
    ids = git(root, "rev-list", "--objects", "--no-object-names", commit).splitlines()
    # Batch read all reachable objects, including removed secrets and commit messages.
    check_objects(root, ids)


def check_objects(root, ids):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("APPSTORE_", "GIT_"))}
    with tempfile.TemporaryFile() as source:
        source.write(("\n".join(ids) + "\n").encode())
        source.seek(0)
        with subprocess.Popen(
            [find_git(), "--no-replace-objects", "cat-file", "--batch"],
            cwd=root,
            stdin=source,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
        ) as proc:
            try:
                for _ in ids:
                    header = proc.stdout.readline().split()
                    check(
                        len(header) == 3 and int(header[2]) <= 100 * 1024 * 1024,
                        "检测到超大文件或历史对象不完整",
                    )
                    size = int(header[2])
                    block = proc.stdout.read(size)
                    check(len(block) == size and proc.stdout.read(1) == b"\n", "无法完整检查 Git 历史")
                    check(not GIT_SECRET.search(block), "历史中含疑似私钥或令牌，已停止推送")
                check(proc.wait(timeout=15) == 0, "无法核对历史")
            finally:
                if proc.poll() is None:
                    proc.kill()


def push(m, root, p, commit):
    check(p["refType"] == "branch", "不能推送到标签")
    objects = git(root, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    with tempfile.TemporaryDirectory() as tmp:
        env = {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ALLOW_PROTOCOL": urllib.parse.urlsplit(m.url).scheme,
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": objects,
        }
        git(tmp, "init", "--bare", env=env)
        ticket = m.post(
            dict(op="push", id=p["id"], rev=p["rev"], repo=p["repo"], ref=p["ref"], confirm=True)
        )["ticket"]
        env.update(
            GIT_CONFIG_COUNT="3",
            GIT_CONFIG_KEY_0="http.extraHeader",
            GIT_CONFIG_VALUE_0="X-Project-Push: " + ticket,
            GIT_CONFIG_KEY_1="http.followRedirects",
            GIT_CONFIG_VALUE_1="false",
            GIT_CONFIG_KEY_2="http.proxy",
            GIT_CONFIG_VALUE_2="",
        )
        git(tmp, "push", m.url + "/api/git", commit + ":refs/heads/" + p["ref"], env=env)


def auth_mode(p, saved, origin):
    old = saved.get("github") or {}
    remotes = [normalize(x) for x in (origin, p["repo"], old.get("repository")) if x]
    check(len(set(remotes)) <= 1, "仓库绑定与本地 origin 不一致，请先核对")
    mode = p.get("authMode") or old.get("authMode")
    check(not old.get("authMode") or mode == old["authMode"], "授权模式与本地绑定不一致")
    if mode:
        check(mode in ("platform", "local"), "授权模式无效")
        return mode
    # Existing platform-created projects before authMode was introduced have a GitHub profile.
    if p["repo"] and p.get("github"):
        return "platform"
    return "local" if origin else "platform"


def push_local(root, p, commit, origin):
    check(origin and normalize(origin).lower().startswith("github.com/"), "其他 Git 服务请沿用原工作流推送")
    check(
        git(root, "remote", "get-url", "--push", "--all", "origin") == origin,
        "origin 推送目标与已确认的地址不一致",
    )
    # Keep local credentials and SSH agent on this computer. Never fall back to a platform token.
    git(
        root,
        "push",
        origin,
        commit + ":refs/heads/" + p["ref"],
        local_auth=True,
        env={"GIT_ALLOW_PROTOCOL": "https:ssh", "GCM_INTERACTIVE": "never"},
    )


def observed_head(root, project, origin):
    check(origin and normalize(origin).lower().startswith("github.com/"), "请核对本机 GitHub 远端")
    check(git(root, "remote", "get-url", "--all", "origin") == origin
          and git(root, "remote", "get-url", "--push", "--all", "origin") == origin,
          "origin 推送目标与已确认的地址不一致")
    ref = "refs/heads/" + project["ref"]
    output = git(root, "ls-remote", "--refs", origin, ref, local_auth=True,
                 env={"GIT_ALLOW_PROTOCOL": "https:ssh", "GCM_INTERACTIVE": "never"}).split()
    check(len(output) == 2 and output[1] == ref, "无法核对远端分支")
    return output[0]


def save_json(path, obj):
    out = tempfile.NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False)
    try:
        with out:
            json.dump(obj, out, ensure_ascii=False, indent=2)
            out.write("\n")
        os.replace(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)


def write_binding(path, p, inspection=None):
    # The Pages helper only updates deployment metadata. Never copy a server
    # snapshot into a local verification result, even if both have the same HEAD.
    if inspection is None:
        prior = load(path) if path.exists() else {}
        check(not prior or prior.get("projectId") == p["id"], "绑定已修改")
        skills = prior.get("skills", {})
    else:
        status = "非 Flutter · 跳过"
        if inspection["flutter"]:
            status = "本地结构验证通过" if inspection["verified"] else (
                "需修复或复验" if inspection["frameworkAction"] == "repair" else "未接入"
            )
        skills = {
            SKILLS[0]: {"status": status, "version": inspection["frameworkVersion"]},
            SKILLS[1]: {"status": "有缺项" if inspection["missing"] else "本地文件齐备"},
        }
    obj = {
        "projectId": p["id"],
        "projectName": p["name"],
        "github": {
            "repository": p["repo"],
            "refType": p["refType"],
            "branch": p["ref"],
            "authMode": p.get("authMode"),
            "confirmed": p.get("remote"),
        },
        "pages": p.get("pages"),
        "skills": skills,
    }
    save_json(path, obj)


def setup_config(manager, project):
    op = "setupConfig" if project.get("setupStep") == 3 else "resumeConfig"
    return manager.post(dict(op=op, id=project["id"], rev=project["rev"]))


def prepare_ios(root, patch_url):
    windows = sys.platform == "win32"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("APPSTORE_", "PLATFORM_", "AWS_"))}
    cmd = [str(Path(os.environ["SystemRoot"]) / "System32/cmd.exe"), "/d", "/c"] if windows else []

    def run(command, message, selection=b""):
        proc = subprocess.run(
            cmd + command,
            cwd=root,
            input=selection,
            env=env,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW if windows else 0,
            timeout=600,
        )
        check(proc.returncode == 0, message)

    run(["tools.cmd"] if windows else ["dart", "run", "tool/menu.dart"],
        "准备 iOS 构建失败，请检查项目 SDK 和 tools.cmd 选项 1", b"1\n0\n")
    # The current toolchain automatically signs http only. HTTPS needs explicit --remote.
    if patch_url.lower().startswith("https://"):
        run(["dart", "run", "tool/build_platform.dart", "--remote"],
            "签名构建失败，请检查项目签名密钥和 tool/build_platform.dart --remote")


def signed_evc(root, name):
    def read(folder):
        path = root / "build" / folder / name
        check(path.is_file() and path.resolve() == path and not path.is_symlink()
              and 0 < path.stat().st_size <= 4 * 1024 * 1024,
              "缺少构建产物、路径异常或超过 4 MiB：" + folder + "/" + name)
        return path.read_bytes()

    signed = read("remote_patch")
    check(len(signed) > 64 and signed[:-64] == read("platform"), "签名文件与原始 EVC 不匹配，请重新构建")
    return {"name": name, "data": base64.b64encode(signed).decode("ascii")}


def publisher_path(manifest):
    check(isinstance(manifest, dict), "工程清单格式异常")
    name = manifest.get("publisher") or "lib/src/patch_signature.dart"
    check(isinstance(name, str) and name.startswith("lib/") and name.endswith(".dart")
          and not re.search(r"[\\:\x00-\x1f]", name) and not set(name.split("/")) & {"", ".", ".."},
          "请核对清单中的 Runner 公钥路径")
    return name


def publisher_value(text):
    keys = re.findall(r'''(?m)^\s*const\s+(?:String\s+)?platformPublisherKey\s*=\s*['"]([a-zA-Z0-9+/]{43}=)['"]\s*;''', text)
    check(len(keys) == 1, "无法识别项目公钥")
    return keys[0]


def publisher(root, manifest):
    path = local(root, publisher_path(manifest))
    check(path.is_file() and path.stat().st_size < 750000, "请核对清单中的 Runner 公钥文件")
    return publisher_value(path.read_text(encoding="utf-8-sig"))


def committed_text(root, head, name):
    # Inspect the commit's tree, never an ignored file, symlink or staged change.
    record = git(root, "--literal-pathspecs", "ls-tree", "-z", head, "--", name, binary=True)
    header, _, path = record.partition(b"\t")
    check(path == name.encode() + b"\0" and re.fullmatch(rb"100(?:644|755) blob [a-f0-9]{40}", header),
          "Git 提交缺少普通文件 " + name)
    oid = header.split()[-1].decode("ascii")
    check(int(git(root, "cat-file", "-s", oid)) < 750000, "Git 公钥或清单文件异常")
    return git(root, "cat-file", "blob", oid, binary=True).decode("utf-8-sig")


def committed_publisher(root, head, files, result):
    if not result["flutter"] and "framework_manifest.json" not in files:
        return None
    result["publisherInCommit"] = False
    try:
        manifest = json.loads(files["framework_manifest.json"])
        name = publisher_path(manifest)
        result["publisherFile"] = name
        current = publisher(root, manifest)
        if not head or publisher_path(json.loads(committed_text(root, head, "framework_manifest.json"))) != name:
            return None
        if publisher_value(committed_text(root, head, name)) != current:
            return None
        result["publisherInCommit"] = True
        return current
    except (ValueError, OSError, KeyError, TypeError):
        return None


def configure_local(manager, root, project, files, result, write=True):
    check(result["flutter"] and "tools.cmd" in files and "framework_manifest.json" in files,
          "请先使用 $ios-flutter-platform 接入当前 Flutter 项目")
    check(result["verified"], "ios-flutter-platform 结构检查未通过，请先修复并复验")
    data = setup_config(manager, project)
    manifest = json.loads(files["framework_manifest.json"])
    modules = manifest["evcModules"]
    public_key = publisher(root, manifest)
    pinned = project.get("publisher") or (project.get("evc") or {}).get("publisher")
    check(not pinned or pinned == public_key, "项目公钥不一致，请恢复原签名身份")
    app, hot = (modules[key]["filename"] for key in ("app", "hot"))
    check(all(isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,250}\.evc", name)
              for name in (app, hot)) and app.lower() != hot.lower(), "工程清单中的 EVC 文件名异常")
    patch_url = data["patchBase"] + app
    path = root / "tool/config.json"
    check(path.parent.is_dir() and not path.is_symlink() and path.resolve() == path
          and (root / "tools.cmd").resolve() == root / "tools.cmd", "配置文件或工具路径异常")
    check(not git(root, "ls-files", "--", "tool/config.json"), "tool/config.json 已被 Git 跟踪，请先保护本地配置")
    check(git(root, "check-ignore", "--", "tool/config.json", optional=True),
          "tool/config.json 没有被 Git 忽略，请检查工程的 .gitignore")
    config = load(path) if path.exists() else {}
    for key in CONFIG_KEYS:
        value = data["config"][key]
        check(isinstance(value, str) and value.strip(), "平台缺少配置项 " + key)
        config[key] = value
    config["PLATFORM_PATCH_URL"] = patch_url
    if not path.exists() or load(path) != config:
        check(write, "本地配置与平台不一致，请先执行 configure，已停止上传")
        save_json(path, config)
    return data, public_key, app, hot, config


def initialize(manager, root, project, files, result, refresh, update=None):
    data, public_key, app, hot, config = configure_local(manager, root, project, files, result, write=not update)
    patch_url = config["PLATFORM_PATCH_URL"]
    path = root / "tool/config.json"
    if not update:
        write_binding(root / BINDING, project, result)
        result["tool"] = install_launcher(root)
    if update != "existing":
        prepare_ios(root, patch_url)
    check(load(path) == config, "构建期间配置发生变化，请核对并重新关联")
    # These files identify the Flutter integration. Never send config.json or signing material.
    source = {name: files[name] for name in SOURCE if name in files}
    if (root / "ios/Runner/Info.plist").is_file():
        check(read_plist(root).get("PlatformPatchURL") == patch_url, "Runner 补丁网址与平台不一致")
    artifacts = dict(app=signed_evc(root, app), hot=signed_evc(root, hot))
    # Ensure local binding is durable before the server can certify the upload.
    write_binding(root / BINDING, project, None if update else result)
    check(read_git(root) == (result["origin"], result["branch"], result["commit"]),
          "构建期间仓库、分支或提交发生变化")
    uploaded = manager.post(dict(
        id=project["id"], rev=project["rev"], s3Rev=data["s3Rev"], patchUrl=patch_url,
        **artifacts, files=source,
        verified=result["verified"], workspace=workspace(root), repo=project["repo"] or result["origin"],
        ref=result["branch"], publisher=public_key, ios=inspect_ios(root, files),
        resume=not project.get("setupStep"), refresh=refresh, standalone=bool(update),
    ), "evc")["project"]
    if uploaded.get("setupStep") == 3:
        uploaded = manager.post(dict(op="finishSetup", id=uploaded["id"], rev=uploaded["rev"]))["project"]
    return uploaded


def matches_local_config(root, expected):
    """Compare just the local parameters, independent of build and upload receipts."""
    try:
        config = load(local(root, "tool/config.json"))
        name = load(local(root, "framework_manifest.json"))["evcModules"]["app"]["filename"]
        return (config.get("PLATFORM_PATCH_URL") == expected["patchBase"] + name and
                all(config.get(k) == expected["config"][k] for k in CONFIG_KEYS))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def matches_local_setup(root, project):
    """Only expose a boolean. Credentials stay off stdout and out of the binding."""
    receipt = project.get("evc") or {}
    if not project.get("configured") or project.get("setupStep") or not receipt.get("verifiedAt"):
        return False
    try:
        config = load(local(root, "tool/config.json"))
        if not all(isinstance(config.get(k), str) and config[k].strip() for k in CONFIG_KEYS):
            return False
        patch = config.get("PLATFORM_PATCH_URL")
        if not patch or patch != receipt.get("patchUrl") or read_plist(root).get("PlatformPatchURL") != patch:
            return False
        manifest = load(local(root, "framework_manifest.json"))
        if publisher(root, manifest) != receipt.get("publisher"):
            return False
        for kind in ("app", "hot"):
            name = manifest["evcModules"][kind]["filename"]
            if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,250}\.evc", name) or name != receipt[kind]:
                return False
            signed = local(root, "build/remote_patch/" + name)
            if not 64 < signed.stat().st_size <= 4 * 1024 * 1024:
                return False
            if hashlib.sha256(signed.read_bytes()).hexdigest() != receipt["hashes"][kind]:
                return False
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return True


def remaining(project, result):
    tasks = []
    checks = {item["key"]: item["ok"] for item in project.get("delivery", {}).get("checks", [])}
    if result.get("branchConflict"):
        tasks.append("check-branch")
    if project.get("setupStep") in (1, 2):
        tasks.append("setup")
    if result["flutter"] and not result["verified"]:
        tasks.append(SKILLS[0])
    if (not result.get("projectId") or project.get("setupStep") or
            (result["flutter"] and (not result.get("setupMatches") or not checks.get("config") or not checks.get("cdn")))):
        tasks.append("onboard")
    if result["missing"] or not all(checks.get(k, True) for k in ("copy", *result["screenshotDevices"])):
        tasks.append(SKILLS[1])
    ios = result.get("ios") or {}
    if (not all(checks.get(k, True) for k in ("privacy", "support", "runner"))
            or (result["flutter"] and (not ios.get("offline") or not ios.get("privacyUrl")))):
        tasks.append(SKILLS[2])
    remote = project.get("remote") or {}
    if (not checks.get("push") or result.get("dirty") or not result.get("commit")
            or result["commit"] != remote.get("commit") or result.get("publisherInCommit") is False):
        tasks.append("verify-or-push")
    if tasks or not project.get("delivery", {}).get("complete"):
        tasks.append("sync")
    return tasks


def progress(root, project, result, expected=None):
    if result["flutter"]:
        result["setupMatches"] = result["verified"] and matches_local_setup(root, project)
        if expected is not None:
            result["configMatches"] = matches_local_config(root, expected)
            result["setupMatches"] = result["setupMatches"] and result["configMatches"] and expected["uploaded"]
    tasks = remaining(project, result)
    action = tasks[0] if tasks else None
    steps = {
        "check-branch": "平台和本地分支不一致，保留现场。",
        "setup": "项目参数尚未保存。",
        SKILLS[0]: "本地 Flutter 工程尚未通过结构验证。",
        "onboard": "尚未完成项目关联、配置或初始化核验。",
        SKILLS[1]: "商店文案、审核备注或截图待核对。",
        SKILLS[2]: "网页发布或 App 隐私配置待核对。",
        "verify-or-push": "仓库、工作区或远端提交待核对。",
        "sync": "有未完成的验收项，请核对回传结果。",
    }
    return dict(complete=not tasks, next=tasks, nextAction=steps.get(action))


def sync_images(manager, project, images):
    known = set(project.get("shotIds", []))
    shots = []
    for path, display in images:
        content = path.read_bytes()
        key = hashlib.sha256((display + hashlib.sha256(content).hexdigest()).encode()).hexdigest()
        if key not in known:
            uploaded = manager.post(content, "upload/" + display)["id"]
            check(uploaded == key, "截图上传后摘要不一致")
            known.add(key)
        shots.append(key)
    return shots


def install_launcher(root):
    windows = sys.platform == "win32"
    name = LAUNCHERS[0 if windows else 1]
    path = root / name
    check((HERE / "project_update.py").is_file(), "请更新完整的 appstore-project-sync 技能")
    check(not git(root, "ls-files", "--", name) and git(root, "check-ignore", "--", name, optional=True),
          name + " 必须是 Git 忽略的本地文件，请先核对")
    if windows:
        script = r"""@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
if not defined CODEX_HOME set "CODEX_HOME=%USERPROFILE%\.codex"
set "tool=%CODEX_HOME%\skills\appstore-project-sync\scripts\project_update.py"
cd /d "%SystemRoot%\System32" || exit /b 1
if not exist "%tool%" (
  echo Please install or update appstore-project-sync.
  pause
  exit /b 1
)
python -E -s -B -X utf8 "%tool%" "%~dp0."
set "result=%errorlevel%"
pause
exit /b %result%
""".replace("\n", "\r\n")
    else:
        script = """#!/bin/sh
tool="${CODEX_HOME:-$HOME/.codex}/skills/appstore-project-sync/scripts/project_update.py"
python3 -E -s -B -X utf8 "$tool" "$(dirname "$0")"
result=$?
if [ -t 0 ]; then printf 'Press Enter to close...'; read -r reply; fi
exit "$result"
"""
    data = script.encode("utf-8")
    check(not path.is_symlink(), name + " 不能是符号链接")
    if path.exists():
        check(path.is_file() and path.stat().st_size == len(data) and path.read_bytes() == data,
              name + " 已存在且内容不同，已保留原文件，请核对")
    else:
        with path.open("xb") as out:
            out.write(data)
    if not windows and not os.access(path, os.X_OK):
        path.chmod(0o700)
    return name


def send_commit(manager, root, project, mode, origin, branch, head, publisher_key, *, upload, standalone=False):
    check(project["repo"] and head and branch == project["ref"], "请先绑定仓库并核对分支")
    current_origin, current_branch, current_head = read_git(root)
    check((current_branch, current_head) == (branch, head) and current_origin == (origin or (project["repo"] if upload else "")),
          "仓库、分支或提交与推送目标不一致")
    if project.get("remote") and not project["remote"].get("pending"):
        # Invalidate the previous receipt before trying a new push.
        project = manager.post(dict(op="beginRemoteCheck", id=project["id"], rev=project["rev"]))["project"]
        write_binding(root / BINDING, project)
    if upload:
        if mode == "local":
            push_local(root, project, head, origin)
        else:
            push(manager, root, project, head)
    observed = observed_head(root, project, origin) if mode == "local" else None
    receipt = dict(op="confirmRemote", id=project["id"], rev=project["rev"], repo=project["repo"],
                   ref=branch, commit=head, observed=observed, publisher=publisher_key)
    if standalone:
        receipt["workspace"] = workspace(root)
    project = manager.post(receipt)["project"]
    write_binding(root / BINDING, project)
    return project


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", action="version", version="appstore-project-sync " + SKILL_VERSION)
    ap.add_argument("mode", choices=["ensure-git", "inspect", "plan", "bind", "configure", "install-tool",
                                     "onboard", "upload-evc", "sync", "verify-remote", "verify"],
                    help="项目查询、关联、初始化、资料回传和验收。verify 等同于 plan --require-complete")
    ap.add_argument("--skip-skill-update", action="store_true", help=argparse.SUPPRESS)  # Legacy read-only flag
    ap.add_argument("--require-complete", action="store_true", help="仅用于 plan，完整接入未通过时退出码为 2")
    ap.add_argument("--root", type=Path, default=Path.cwd())
    ap.add_argument("--manager-url", help="关联指令中的管理平台接口地址，必须与当前授权会话一致")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--id")
    group.add_argument("--create", metavar="PROJECT_NAME")
    ap.add_argument("--new-repo", metavar="SLUG")
    ap.add_argument("--github", metavar="PROFILE_ID")
    ap.add_argument("--push", metavar="FULL_COMMIT")
    ap.add_argument("--approve", action="store_true")
    ap.add_argument("--verify-remote", action="store_true")
    ap.add_argument("--refresh-evc", action="store_true", help=argparse.SUPPRESS)  # Legacy onboard alias.
    args = ap.parse_args()
    if args.mode in ("verify", "verify-remote", "upload-evc"):
        check(not (args.create or args.github or args.push or args.new_repo or args.refresh_evc or args.verify_remote),
              "请勿混用独立核验、上传与仓库写入参数")
    if args.mode == "verify":
        args.mode, args.require_complete = "plan", True
    if args.mode == "verify-remote":
        args.verify_remote = True
    if args.mode == "configure":
        check(not (args.create or args.github or args.approve), "configure 只为现有项目写本地配置")
    check(not args.require_complete or args.mode == "plan", "仅 plan 支持 --require-complete")
    check(not args.refresh_evc or args.mode == "onboard", "--refresh-evc 仅用于 onboard")
    version = ensure_git(args.mode == "ensure-git")
    if args.mode == "ensure-git":
        return {"git": version}
    check(args.mode == "sync" or not (args.push or args.new_repo), "仅 sync 可创建仓库或推送提交")
    check(not args.verify_remote or args.mode in ("sync", "verify-remote"), "仅 sync 可追加远端核验")
    root = args.root.resolve(strict=True)
    binding = root / BINDING
    check(not binding.is_symlink(), "绑定记录不能为符号链接")
    saved = load(binding) if binding.exists() else {}
    check(not binding.exists() or saved.get("projectId"), "绑定记录不完整，请先核对")
    bound = saved.get("projectId")
    if args.mode == "install-tool":
        check(bound and not (args.github or args.approve), "仅可为已绑定项目补装更新工具")
    check(
        not bound or (not args.create and (not args.id or args.id == bound)), "本地已有不同的项目绑定，已停止"
    )
    origin, branch, head = read_git(root)
    if args.mode == "install-tool":
        check(branch, "请先完成项目 Git 初始化")
        files, images, result, git_publisher = {}, [], {}, None
    else:
        files, images = collect_for_upload(root) if args.mode == "upload-evc" else collect(root)
        result = inspect_local(root, files, images)
        git_publisher = committed_publisher(root, head, files, result)
    result.update(
        projectId=bound,
        origin=origin,
        branch=branch,
        commit=head,
        dirty=workspace(root)["dirty"],
        git=version,
        hasCommitIdentity=all(
            git(root, "config", "--get", key, optional=True) for key in ("user.name", "user.email")
        ),
    )
    if args.mode == "inspect":
        return result
    m = Manager(args.manager_url)
    index = m.post({"op": "list"})
    pid = args.id or bound
    targets = [p for p in index["projects"] if p["id"] == pid]
    if pid:
        check(len(targets) == 1, "未找到对应项目，禁止同名替代")
    if args.mode == "plan":
        expected = None
        check(not args.require_complete or pid, "验收需要项目 ID 或已有绑定")
        compatible = index.get("syncProtocol") == 2
        if pid:
            result["authMode"] = auth_mode(targets[0], saved, origin)
            if result["flutter"]:
                target = targets[0]
                pinned = target.get("publisher") or (target.get("evc") or {}).get("publisher")
                remote = target.get("remote") or {}
                result["firstPublisher"] = not pinned
                result["publisherOnRemote"] = bool(
                    git_publisher and (not pinned or pinned == git_publisher)
                    and head == remote.get("commit") and not remote.get("pending")
                    and target["repo"] == remote.get("repo") and branch == remote.get("branch") == target["ref"])
            result["branchConflict"] = bool(targets[0]["repo"] and
                                            (branch != targets[0]["ref"] or targets[0]["refType"] != "branch"))
            if compatible and targets[0].get("setupStep") == 3 and index.get("hasStorage", True):
                # Check access before starting Flutter integration. Do not print the returned values.
                expected = setup_config(m, targets[0])
                result["evcUploaded"] = expected["uploaded"]
            elif compatible and targets[0].get("evc"):
                if args.require_complete and result["flutter"] and targets[0].get("configured"):
                    expected = setup_config(m, targets[0])
                result["evcUploaded"] = bool(targets[0]["evc"].get("verifiedAt") and
                                             any(x["key"] == "cdn" and x["ok"] for x in targets[0]["delivery"]["checks"]))
        plan = dict(
            syncProtocol=index.get("syncProtocol", 1),
            hasStorage=index.get("hasStorage"),
            skillBundle=index.get("skillBundle"),
            local=result,
            projects=targets if pid else index["projects"],
            profiles=index["profiles"],
            facebook=index["facebook"],
            cloudflare=index.get("cloudflare", []),
        )
        if pid:
            if compatible:
                plan.update(progress(root, targets[0], result, expected))
            else:
                plan.update(complete=False, next=["upgrade-manager"], nextAction="请先升级并重启管理端，需同步协议 2。")
            if args.require_complete and not plan["complete"]:
                print(json.dumps(plan, ensure_ascii=False, indent=2))
                sys.exit(2)
        return plan
    check(pid or args.create, "请指定 --id 或 --create")
    check(index.get("syncProtocol") == 2, "请先升级并重启管理端以启用完整接入")
    check(
        not (args.new_repo or args.push) or args.approve,
        "远端写操作须获得授权，再指定 --approve",
    )
    check(not args.new_repo or not origin, "已有远端，请复用现有仓库")
    check(files or images or head or args.mode == "install-tool", "项目目录没有可识别的工程、Git 提交或商店资料")
    if args.push:
        check(
            head and args.push == head and re.fullmatch("[a-f0-9]{40}", head),
            "请核对 HEAD，提供已批准的完整提交号",
        )
        check_history(root, head)
    if args.create:
        check(
            not any(x["name"] == args.create.strip() for x in index["projects"]),
            "存在同名项目，请先核对并使用对应 ID",
        )
        pid = m.post({"op": "createProject", "name": args.create}, "action")["id"]
        targets = [p for p in m.post({"op": "list"})["projects"] if p["id"] == pid]
    p = targets[0]
    if args.push or args.verify_remote or args.new_repo:
        pinned = p.get("publisher") or (p.get("evc") or {}).get("publisher")
        if pinned or result["flutter"] or "framework_manifest.json" in files:
            check(git_publisher, "请将 framework_manifest.json 和对应的项目公钥源码一并提交到 Git，禁止提交签名种子")
            check(not pinned or pinned == git_publisher, "Git 提交中的项目公钥与平台不一致")
    if p.get("setupStep") in (1, 2):
        check(args.create, "请先在平台完成前两步，再关联本地工程")
        return {"project": p, "message": "请先在平台完成前两步，再使用项目 ID 关联本地工程。"}
    if p.get("setupStep") == 3:
        check(args.mode in ("onboard", "bind", "configure", "install-tool", "upload-evc", "sync") and not args.verify_remote,
              "项目尚未初始化，可先单独回传资料")
        check(not (args.new_repo or args.push or args.github), "请先完成项目初始化，再操作 Git 仓库")
    mode = auth_mode(p, saved, origin)
    if args.mode in ("bind", "configure", "onboard") and not branch and not head and not p["repo"]:
        default = next((x["branch"] for x in index["profiles"] if x["default"]), "main")
        git(root, "init", "-b", default)
        origin, branch, head = read_git(root)
        result.update(branch=branch, origin=origin, commit=head)
    check(branch or not (head or origin or p["repo"]), "当前工作区没有活动分支，请核对本地仓库")
    check(mode != "local" or not (args.github or args.new_repo), "此项目使用本地 Git 授权")
    check(not args.push or p["repo"] or origin or args.new_repo, "请先绑定或创建仓库")
    check(not args.push or mode != "local" or origin, "缺少原项目的 origin，不能切换授权")
    previous = (saved.get("github") or {}).get("repository")
    if previous and p["repo"]:
        check(normalize(previous) == normalize(p["repo"]), "仓库绑定发生变化，请先核对")
    if p["repo"]:
        check(branch == p["ref"] and p["refType"] == "branch", "当前分支与平台不一致，已保留当前分支")
        check(origin or mode != "local", "未找到原仓库的 origin，请核对后再接入")
    if args.new_repo:
        check(not previous and not p["repo"], "已有仓库绑定，请复用")
        profile = next(
            (
                x
                for x in index["profiles"]
                if (
                    x["id"] == (args.github or p.get("github"))
                    if (args.github or p.get("github"))
                    else x["default"]
                )
            ),
            None,
        )
        check(profile, "请先在系统与日志设置 GitHub 账号")
    if (args.new_repo or args.push) and not origin:
        check(git(root, "rev-parse", "--show-toplevel", optional=True), "先在项目根目录初始化 Git 并核对文件")
    if head or branch:
        exclude = Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
        git_dir = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        check(not exclude.is_symlink() and exclude.resolve().is_relative_to(git_dir), "Git 排除文件异常")
        exclude.parent.mkdir(parents=True, exist_ok=True)
        existing = exclude.read_text("utf-8", errors="replace").splitlines() if exclude.exists() else []
        entries = ["/" + BINDING, "/.evc-signing/", "/tool/config.json", "/ios/Flutter/private.xcconfig"]
        if args.mode in ("configure", "onboard", "install-tool"):
            entries.extend("/" + name for name in LAUNCHERS)
        ignored = [x for x in entries if x not in existing]
        if ignored:
            with exclude.open("a", encoding="utf8") as f:
                f.write("\n" + "\n".join(ignored) + "\n")
    if args.mode == "install-tool":
        return dict(projectId=pid, tool=install_launcher(root))
    if args.mode == "upload-evc":
        check(result["flutter"] and result["verified"], "上传前须核对工程、配置及现有签名产物")
        p = initialize(m, root, p, files, result, False, update="existing")
        return dict(project=p, projectId=pid, evcUploaded=bool((p.get("evc") or {}).get("verifiedAt")),
                    initialized=p["delivery"]["initialized"], message="签名产物已核验。资料和远端状态请单独执行 verify 查询。")
    if args.mode == "configure":
        expected, *_ = configure_local(m, root, p, files, result)
        check(matches_local_config(root, expected), "本地配置写入后复验失败")
        write_binding(binding, p, result)
        return dict(projectId=pid, configured=True, complete=False, tool=install_launcher(root),
                    message="已写入本地构建配置，未构建、上传或更改平台验收状态。")
    if args.mode == "onboard" and result["flutter"] and not result["verified"]:
        write_binding(binding, p, result)
        result["projectId"] = pid
        return dict(project=p, local=result, message="完整接入待继续，先完成本地框架接入并复验，再运行 onboard。",
                    **progress(root, p, result))
    if args.mode == "onboard" and (p.get("setupStep") == 3 or p.get("configured")):
        p = initialize(m, root, p, files, result, args.refresh_evc)
        files, images = collect(root)
        result.update(inspect_local(root, files, images))
    result["projectId"] = pid
    write_binding(binding, p, result)
    if args.mode == "onboard" and "tool" not in result:
        result["tool"] = install_launcher(root)
    if args.mode == "bind" and p.get("setupStep") == 3:
        if origin and not p["repo"] and index.get("skillBundle"):
            p = m.post(dict(op="bindRepo", id=pid, rev=p["rev"], repo=origin, ref=branch))["project"]
            write_binding(binding, p, result)
        return dict(project=p, local=result, message="已保存项目关联，尚未初始化。", **progress(root, p, result))

    def act(op, **kw):
        return m.post(dict(op=op, id=pid, rev=p["rev"], **kw))

    if args.new_repo:
        p = act("createRepo", github=args.github, slug=args.new_repo, ref=branch, confirm=True)["project"]
        write_binding(binding, p, result)
    elif (not p.get("setupStep") and args.mode != "verify-remote"
          and ((origin and not p["repo"]) or args.github or (p["repo"] and not p.get("authMode")))):
        change = {"authMode": mode}
        if not p["repo"] and origin:
            change.update(repo=origin, refType="branch", ref=branch or "main")
        if args.github:
            change["github"] = args.github
        m.post(dict(op="editProject", id=pid, rev=p["rev"], **change), "action")
        p = next(x for x in m.post({"op": "list"})["projects"] if x["id"] == pid)
        write_binding(binding, p, result)
    if not origin and (args.new_repo or args.push):
        check(p["repo"] and normalize(p["repo"]).startswith("github.com/"), "托管推送仅支持 GitHub")
        normalize(p["repo"])
        git(root, "remote", "add", "origin", p["repo"])
    if args.mode == "bind":
        return dict(project=p, local=result, message="已保存关联，未执行资料回传。",
                    **progress(root, p, result))
    if args.mode == "verify-remote":
        check(p.get("repo") and branch and head and (origin or mode == "platform"), "请先核对仓库关联、分支和本地提交")
    if args.push or args.verify_remote:
        p = send_commit(m, root, p, mode, origin, branch, head, git_publisher, upload=bool(args.push),
                        standalone=args.mode == "verify-remote")
    if args.mode == "verify-remote":
        return dict(project=p, projectId=pid, remote=p.get("remote"), **progress(root, p, result))
    shots = sync_images(m, p, images)
    current = workspace(root)
    check(current["branch"] == branch and current["head"] == head, "同步期间工作区发生变化，请重新同步")
    p = act("sync", files=files, shots=shots, verified=result["verified"], ios=result["ios"],
            workspace=current)["project"]
    write_binding(binding, p, result)
    result["dirty"] = current["dirty"]
    status = progress(root, p, result)
    return dict(project=p, local=result, **status,
                message="已同步，请执行 plan --require-complete 验收。" if status["complete"] else "已同步，完整接入仍有待办。")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        print(
            (
                str(e)
                if type(e) is ValueError
                else "无法完成同步，请检查本地工程、管理端版本、网络和 Git 环境。"
            ),
            file=sys.stderr,
        )
        sys.exit(1)
