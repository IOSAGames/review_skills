"""Publish two AppStore documents through the local management service."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

# Load the paired skill, never code from the project being published.
SYNC = Path(__file__).resolve().parents[2] / "appstore-project-sync" / "scripts"
if not (SYNC / "sync.py").is_file():
    sys.exit("请一并安装 appstore-project-sync 和 cloudflare-page-upload")
sys.path.insert(0, str(SYNC))
from ios_project import PBX, PLIST, apply_changes, privacy_changes
from sync import BINDING, GIT_SECRET, Manager, auth_mode, check, load, read_git, write_binding

NAMES = {"privacy": ("隐私协议网址", "隐私政策网址"), "support": ("技术支持网址", "支持网址")}
FIELDS = re.compile(
    r"^(?:#+[ \t]*)?(?:隐私协议网址|隐私政策网址|技术支持网址|支持网址|技术支持邮箱|App Review Notes|审核备注|"
    r"项目名|项目名称|上架名|应用名称|App 名称|App Name|包名|Bundle ID|关键词|关键字|Keywords|副标题|"
    r"应用描述|游戏描述|描述|Description|宣传文本|宣传语|更新说明|版权|营销网址)[ \t]*(?:[:：]|$)"
)


def read_file(root, name):
    folder = root / "AppStore"
    path = folder / name
    check(
        not folder.is_symlink()
        and not path.is_symlink()
        and path.is_file()
        and path.resolve().is_relative_to(root)
        and path.stat().st_size <= 750000,
        "请检查 AppStore/" + name + " 是否为项目内的普通文件（最大 750 KB）",
    )
    raw = path.read_bytes()
    check(raw.strip() and not GIT_SECRET.search(raw), name + " 为空或包含疑似密钥")
    return raw.decode("utf-8")


def fill_urls(text, urls, replace):
    # Standard materials.cjs layout and single-line legacy labels. Keep BOM, CRLF and other fields.
    newline = "\r\n" if "\r\n" in text else "\n"
    for kind, labels in NAMES.items():
        pattern = re.compile(
            r"(?m)^\ufeff?[ \t]*(?:#+[ \t]*)?(?:"
            + "|".join(labels)
            + r")[ \t]*(?:[：:][ \t]*(?P<value>[^\r\n]*))?(?=\r?$)"
        )
        found = list(pattern.finditer(text))
        check(len(found) <= 1, labels[0] + " 重复，请核对后再发布")
        if not found:
            # Keep App Review Notes last when adding missing fields.
            end = re.search(r"(?m)^(?:#+[ \t]*)?(?:App Review Notes|审核备注)[：:]?[ \t]*\r?$", text)
            pos = end.start() if end else len(text)
            separator = "" if end else newline * 3
            text = text[:pos] + separator + labels[0] + newline + urls[kind] + newline * 3 + text[pos:]
            continue
        item = found[0]
        start, stop = item.span("value")
        value = (item["value"] or "").strip()
        if not value:
            following = re.compile(r"(?:\r?\n[ \t]*)+([^\r\n]+)").match(text, item.end())
            if not following or FIELDS.match(following[1].strip()):
                pos = item.end()
                insert = ("" if item["value"] is not None else newline) + urls[kind]
                text = text[:pos] + insert + text[pos:]
                continue
            start, stop = following.span(1)
            value = following[1].strip()
        if value == urls[kind]:
            continue
        check(
            not value
            or value.startswith(("待发布", "待提供"))
            or (replace and re.fullmatch(r"https?://\S+", value)),
            labels[0] + " 存在不同内容，已保留。核对原网址后可指定 --replace-urls",
        )
        text = text[:start] + urls[kind] + text[stop:]
    return text


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["plan", "publish", "verify"])
    ap.add_argument("--root", type=Path, default=Path.cwd())
    ap.add_argument("--id")
    ap.add_argument("--manager-url")
    ap.add_argument("--profile", help="平台 Cloudflare 配置编号")
    ap.add_argument("--site", help="首次发布的站点名")
    ap.add_argument("--approve", action="store_true")
    ap.add_argument("--write-urls", action="store_true")
    ap.add_argument("--replace-urls", action="store_true")
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args()
    check(0 <= args.timeout <= 900, "等待时间须为 0 至 900 秒")
    root = args.root.resolve(strict=True)
    binding = root / BINDING
    check(not binding.is_symlink(), "无效的项目绑定")
    bound = binding.exists()
    saved = load(binding) if bound else {}
    pid = args.id or saved.get("projectId")
    check(pid and (not bound or saved.get("projectId") == pid), "先绑定目标项目或核对项目 ID")
    files = {k + ".html": read_file(root, k + ".html") for k in NAMES}
    hashes = {k: hashlib.sha256(files[k + ".html"].encode()).hexdigest() for k in NAMES}
    copy = read_file(root, "资料.txt") if args.write_urls else None
    runner = args.write_urls and ((root / PLIST).is_file() or (root / PBX).is_file())
    m = Manager(args.manager_url)
    listing = m.post({"op": "list"})
    project = next((p for p in listing["projects"] if p["id"] == pid), None)
    check(project, "管理平台中没有该项目")
    origin, branch, _ = read_git(root)
    auth_mode(project, saved, origin)
    if project.get("repo") and args.mode != "plan":
        check(project["refType"] == "branch" and project["ref"] == branch, "当前分支与平台不一致，未切换分支")
    prior = project.get("pages") or {}
    identity = ("profile", "site", "siteId", "domain")
    check(
        not saved.get("pages") or all(saved["pages"].get(k) == prior.get(k) for k in identity),
        "本地与平台站点不一致",
    )
    selected = args.profile or prior.get("profile")
    profile = next(
        (a for a in listing.get("cloudflare", []) if (a["id"] == selected if selected else a["default"])),
        None,
    )
    check(profile, "请在管理平台的系统与日志中配置 Cloudflare Pages 账号")
    site = args.site or project["proposedSite"]
    check(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,56}[a-z0-9])?", site), "站点名格式无效")
    check(not prior or (profile["id"] == prior["profile"] and site == prior["site"]), "禁止替换已绑定的站点")
    plan = dict(
        projectId=pid,
        projectName=project["name"],
        profile=profile["id"],
        account=profile["name"],
        site=site,
        files=list(files),
        hashes=hashes,
        writeRunner=runner,
    )
    if args.mode == "plan":
        return dict(status="planned", **plan)

    def check_binding():
        check(
            not binding.is_symlink() and binding.exists() == bound and (not bound or load(binding) == saved),
            "绑定已修改，请重新同步",
        )

    check_binding()
    if args.mode == "publish":
        check(args.approve, "请先确认两个文件的公开发布范围并指定 --approve")
        reply = m.post(
            dict(
                op="pagesPublish",
                id=pid,
                rev=project["rev"],
                profile=profile["id"],
                site=site,
                files=files,
                confirm=True,
            )
        )
    else:
        check(prior.get("deployment") and prior.get("hashes") == hashes, "没有对应本地文件的部署，不能回填")
        reply = m.post(dict(op="pagesVerify", id=pid, rev=project["rev"]))
    action = reply["action"]
    received = reply["pages"]
    expected = prior or received
    deployment = prior["deployment"] if args.mode == "verify" else received["deployment"]
    deadline = time.monotonic() + args.timeout
    while True:
        pages = reply["pages"]
        check(
            pages["site"] == site
            and pages["profile"] == profile["id"]
            and pages["siteId"]
            and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}\.pages\.dev", pages["domain"])
            and all(pages[k] == expected[k] for k in identity),
            "站点已改变，请核对绑定",
        )
        check(
            pages["hashes"] == hashes
            and pages["deployment"] == deployment
            and reply["status"] == pages["status"],
            "部署已改变，请重新核验",
        )
        if reply["status"] != "pending" or time.monotonic() >= deadline:
            break
        time.sleep(min(4, max(0, deadline - time.monotonic())))
        check_binding()
        reply = m.post(dict(op="pagesVerify", id=pid, rev=reply["rev"]))
    if reply["status"] != "verified":
        return dict(status=reply["status"], message=reply["message"], deployment=deployment, **plan)
    check(all(read_file(root, name) == content for name, content in files.items()), "本地文件已更新，未回填")
    urls = reply["urls"]
    check(all(urls[k] == "https://" + pages["domain"] + "/" + k for k in NAMES), "返回的网址与站点不一致")
    check_binding()
    if copy is not None:
        updated = fill_urls(copy, urls, args.replace_urls)
        changes = {root / "AppStore/资料.txt": (copy.encode(), updated.encode())}
        if runner:
            changes.update(privacy_changes(root, urls["privacy"], files["privacy.html"].encode(), args.replace_urls))
        check_binding()
        apply_changes(changes)
    if bound:
        write_binding(binding, {**project, "pages": pages})
    return dict(
        status="success", action=action, urls=urls, deployment=deployment, wroteUrls=copy is not None, **plan
    )


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        result = main()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        sys.exit(0 if result["status"] in ("success", "planned") else 2)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as err:
        print(
            str(err) if type(err) is ValueError else "请检查网页文件、平台会话和部署状态，再使用 verify 复查",
            file=sys.stderr,
        )
        sys.exit(1)
