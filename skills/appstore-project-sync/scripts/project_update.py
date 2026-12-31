"""Interactive updates for an already bound project. No credentials in the launcher."""

import json
from pathlib import Path
import re
import subprocess
import sys

import sync as core
from sync import check, git


def excluded(name):
    return (core.PROTECTED.search(name) or name in core.LAUNCHERS or name.lower().endswith(".evc")
            or name.startswith(("build/", ".dart_tool/", "node_modules/", "ios/Pods/")))


def changes(root):
    raw = git(root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", binary=True)
    staged, other = [], []
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        xy, name = entry[:2].decode("ascii"), entry[3:].decode("utf-8")
        check("U" not in xy and xy not in ("AA", "DD"), "请先处理 Git 冲突")
        if xy == "??" and excluded(name):
            continue
        if xy[0] not in (" ", "?"):
            staged.append((xy[0], name))
        else:
            other.append((xy[1], name))
    selected = staged or other
    check(not any(excluded(name) for _, name in selected), "待提交文件包含本地配置、签名或构建产物，请先核对暂存区")
    return bool(staged), selected


def check_index(root, selected):
    raw = git(root, "diff", "--cached", "--raw", "--no-renames", "--no-abbrev", "-z", binary=True)
    fields = raw.split(b"\0")
    paths, objects = set(), set()
    for header, path in zip(fields[::2], fields[1::2]):
        _, mode, _, oid, status = header.split()
        paths.add(path.decode("utf-8"))
        if status != b"D":
            check(mode != b"160000", "请单独核对子模块或嵌套仓库的提交")
            objects.add(oid.decode("ascii"))
    check(paths == {name for _, name in selected}, "暂存区与预览不同，请核对后重试")
    core.check_objects(root, objects)


def git_key(root, project, tree):
    files, _ = core.collect(root, include_store=False)
    flutter = bool(re.search(r"(?m)^\s*flutter\s*:", files.get("pubspec.yaml", "")))
    pinned = project.get("publisher") or (project.get("evc") or {}).get("publisher")
    if pinned or flutter or "framework_manifest.json" in files:
        key = core.committed_publisher(root, tree, files, {"flutter": flutter})
        check(key and (not pinned or pinned == key), "请核对并一起提交工程清单和正确的项目公钥源码")
        return key
    return None


def publish_git(manager, root, project, mode, snapshot):
    origin, branch, head = snapshot
    check(not project.get("setupStep") and project["repo"] and origin, "请先完成初始化和 Git 仓库绑定")
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "sequencer"):
        check(not Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", marker)).exists(),
              "请先完成当前合并、变基或其他 Git 操作")
    staged, selected = changes(root)
    if selected:
        print("仅提交以下已暂存内容，保留其余修改" if staged else "将提交以下修改（含新增和删除）")
        for status, name in selected:
            print(" ", status, json.dumps(name, ensure_ascii=False))
        message = input("输入提交说明并回车以提交和推送，留空取消 > ").strip()
        if not message:
            return
        check(not core.GIT_SECRET.search(message.encode()), "提交说明含疑似凭据")
        check(core.read_git(root) == snapshot and changes(root) == (staged, selected), "工作区发生变化，请重新预览")
        if not staged:
            paths = b"".join(name.encode() + b"\0" for _, name in selected)
            git(root, "--literal-pathspecs", "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul", stdin=paths)
        tree = git(root, "write-tree")
        check_index(root, selected)
        git_key(root, project, tree)
        check(git(root, "write-tree") == tree, "暂存区已变化，请核对后重试")
        git(root, "commit", "-F", "-", stdin=message.encode("utf-8"))
        head = git(root, "rev-parse", "HEAD")
        print("本地已提交", head[:12], "。若推送中断，可重新选择 1 重试。")
        check(git(root, "rev-parse", "HEAD^{tree}") == tree, "提交内容与预览不一致，已保留本地提交，请核对")
    else:
        check(head, "尚无可推送的提交")
        if input("没有新的可提交文件。推送当前提交 " + head[:12] + "？[y/N] ").strip().lower() != "y":
            return
    core.check_history(root, head, require_clean=False)
    key = git_key(root, project, head)
    updated = core.send_commit(manager, root, project, mode, origin, branch, head, key, upload=True, standalone=True)
    print("已推送并核对远端", branch, head[:12])
    if ((updated.get("sync") or {}).get("workspace") or {}).get("dirty"):
        print("当前工作区仍有未提交内容。")


def main(root):
    binding = root / core.BINDING
    check(binding.is_file(), "未找到项目绑定，请先运行 appstore-project-sync 配置项目")
    saved = core.load(binding)
    manager = core.Manager()
    index = manager.post(dict(op="list"))
    check(index.get("syncProtocol") == 2, "请更新管理平台")
    project = next((p for p in index["projects"] if p["id"] == saved.get("projectId")), None)
    check(project and project.get("setupStep") not in (1, 2), "项目不存在或未配置，请核对绑定和管理平台")
    core.ensure_git()
    snapshot = core.read_git(root)
    origin, branch, head = snapshot
    mode = core.auth_mode(project, saved, origin)
    previous = saved.get("github") or {}
    check(branch and (not project["repo"] or (project["refType"] == "branch" and branch == project["ref"]))
          and (not previous.get("repository") or (project["repo"] and branch == previous.get("branch"))),
          "当前分支或仓库与绑定不一致，请先核对")
    print("项目", project["name"], " · ", project["id"])
    print("Git ", project["repo"] or "尚未绑定", " · ", branch)
    print("1  提交并推送 Git\n2  重新构建、签名并上传 EVC 到 S3\n3  上传已有签名 EVC 到 S3\n0  退出")
    choice = input("请选择 > ").strip()
    if not choice or choice == "0":
        return
    check(core.read_git(root) == snapshot and core.load(binding) == saved, "项目绑定或仓库发生变化，请重新打开工具")
    if choice == "1":
        publish_git(manager, root, project, mode, snapshot)
        return
    check(choice in ("2", "3"), "无效选项")
    files, images = core.collect_for_upload(root)
    result = core.inspect_local(root, files, images)
    result.update(origin=origin, branch=branch, commit=head)
    updated = core.initialize(manager, root, project, files, result, False,
                              update="build" if choice == "2" else "existing")
    core.write_binding(binding, updated)
    print("两份签名 EVC 已与 CDN 核对一致。相同文件跳过，变更文件已上传到 S3。")


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]).resolve(strict=True))
    except (EOFError, KeyboardInterrupt):
        print("\n操作已中断，请核对项目状态。")
        sys.exit(1)
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as error:
        print(str(error) if type(error) is ValueError else "更新失败，请检查项目文件、管理平台连接和 Git 环境。")
        sys.exit(1)
