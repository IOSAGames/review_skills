"""Stage, validate and update the four skills and their workflows. Python 3.10+."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
SYNC = "appstore-project-sync"
WORKFLOWS = {"associate": "workflows/associate.md"}
REQUIRED = {
    SYNC: ("scripts/sync.py", "scripts/ios_project.py", "scripts/project_update.py"),
    "ios-flutter-platform": ("scripts/integrate.py", "scripts/verify.py", "scripts/inspect_project.py",
                             "specifications/index.md", "assets/toolchain/tools.cmd"),
    "appstore-materials": ("scripts/materials.cjs", "scripts/visuals.cjs", "scripts/submission-copy.cjs"),
    "cloudflare-page-upload": ("scripts/publish.py",),
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def regular(path):
    return not path.is_symlink() and not (getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def inventory(folder, source=False):
    check(regular(folder) and folder.is_dir(), f"Invalid directory: {folder}")
    files = {}
    for item in sorted(folder.rglob("*")):
        check(regular(item) and item.resolve().is_relative_to(folder.resolve()), f"Unsafe path: {item}")
        name = item.relative_to(folder).as_posix()
        check(item.name != ".git", f"Refusing to replace a Git checkout: {folder}")
        if item.is_dir() or "__pycache__" in item.parts or item.suffix in (".pyc", ".pyo"):
            continue
        check(item.is_file(), f"Not a regular file: {item}")
        if source:
            check(item.name not in ("manager.path", ".env", ".appstore-platform.json")
                  and item.suffix not in (".p8", ".pem", ".p12", ".seed", ".dpapi"), f"Local file: {item}")
        files[name] = hashlib.sha256(item.read_bytes()).hexdigest()
    return files


def validate(folder, name):
    for filename in ("SKILL.md", "agents/openai.yaml", *REQUIRED[name]):
        path = folder / filename
        check(path.is_file() and path.stat().st_size, f"Missing {name}/{filename}")
    front = (folder / "SKILL.md").read_text(encoding="utf-8-sig").split("\n---\n", 1)
    check(len(front) == 2 and front[0].startswith("---\n") and
          re.findall(r"^name: *([\w-]+) *$", front[0], re.M) == [name], f"Wrong skill name: {name}")
    for file in folder.rglob("*.py"):
        compile(file.read_bytes(), str(file), "exec")


def revision():
    if not (ROOT / ".git").exists():
        return "archive"
    try:
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.DEVNULL, text=True).strip()
        head = git("rev-parse", "--verify", "HEAD")
        dirty = git("status", "--porcelain", "--", "skills", "workflows", "manifest.json", "VERSION", "scripts")
        return head + ("+local" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "local"


def install(home, update=False, manager=None, check_only=False):
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    check(manifest["syncProtocol"] == 2 and set(manifest["skills"]) == REQUIRED.keys(),
          "Expected the four review skills and syncProtocol 2")
    check(manifest.get("workflows") == WORKFLOWS, "Expected workflows/associate.md in manifest")
    check(manifest["version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip(), "Version mismatch")
    home = Path(home).expanduser().resolve()
    dest = home / "skills"
    check(not dest.is_symlink() and (not dest.exists() or regular(dest)), "Unsafe skills directory")
    check(not ROOT.is_relative_to(dest) and not dest.is_relative_to(ROOT / "skills"), "Source and target overlap")
    if manager:
        manager = Path(manager).resolve(strict=True)
        check(manager.is_dir(), "Manager home must be a directory")
    state = home / ".review-skills"
    check(not state.is_symlink() and (not state.exists() or regular(state)), "Unsafe installer state directory")
    check(not home.is_relative_to(ROOT / "workflows"), "Source and target overlap")
    targets = {name: dest / name for name in REQUIRED}
    targets["workflows"] = state / "workflows"
    state.mkdir(parents=True, exist_ok=True)
    lock = state / "install.lock"
    with lock.open("x", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    try:
        with tempfile.TemporaryDirectory(dir=state) as tmp:
            stage = Path(tmp)
            changes, original = [], {}
            info = dict(manifest, revision=revision())
            for name, old in targets.items():
                src = ROOT / "skills" / name if name in REQUIRED else ROOT / "workflows"
                new = stage / name
                expected = inventory(src, source=True)
                if name == "workflows":
                    for path in WORKFLOWS.values():
                        check(Path(path).name in expected, f"Missing {path}")
                for filename in expected:
                    (new / filename).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src / filename, new / filename)
                check(inventory(new) == expected, f"Source changed while copying {name}")
                if name in REQUIRED:
                    validate(new, name)
                else:
                    for path in WORKFLOWS.values():
                        check((stage / path).read_text(encoding="utf-8-sig").strip(), f"Empty {path}")
                check(not old.is_symlink(), f"Linked directory: {old}")
                original[name] = inventory(old) if old.exists() else None
                if name == SYNC:
                    if manager:
                        (new / "manager.path").write_text(str(manager), encoding="utf-8")
                    elif (old / "manager.path").is_file():
                        shutil.copy2(old / "manager.path", new / "manager.path")
                if inventory(new) != original[name]:
                    check(update or check_only or not old.exists(), f"{name} differs. Use --update to back up and replace it.")
                    changes.append(name)
            check(info["revision"] == revision(), "Checkout changed during installation")
            info["changed"] = [name for name in changes if name in REQUIRED]
            info["workflowsChanged"] = "workflows" in changes
            if check_only:
                return info
            dest.mkdir(exist_ok=True)
            backup = state / ("backup-" + uuid.uuid4().hex)
            moved, placed = [], []
            try:
                for name in changes:
                    old = targets[name]
                    check(not old.is_symlink() and (inventory(old) if old.exists() else None) == original[name],
                          f"Local changes during update: {name}")
                    if old.exists():
                        backup.mkdir(exist_ok=True)
                        old.rename(backup / name)
                        moved.append(name)
                    (stage / name).rename(old)
                    placed.append(name)
                if moved:
                    info["backup"] = str(backup)
                receipt = stage / "installed.json"
                receipt.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
                receipt.replace(state / "installed.json")
            except BaseException:
                for name in reversed(placed):
                    targets[name].rename(stage / name)
                for name in reversed(moved):
                    (backup / name).rename(targets[name])
                raise
            return info
    finally:
        lock.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", type=Path, default=os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    parser.add_argument("--manager-home", type=Path, help="Override the Windows manager directory; otherwise preserve manager.path")
    parser.add_argument("--update", action="store_true", help="Back up and replace changed skills and workflows")
    parser.add_argument("--check", action="store_true", help="Validate and compare without installing")
    args = parser.parse_args()
    try:
        print(json.dumps(install(args.codex_home, args.update, args.manager_home, args.check), ensure_ascii=False, indent=2))
    except (OSError, KeyError, ValueError, SyntaxError) as exc:
        sys.exit(f"Review skills installation failed: {exc}")
