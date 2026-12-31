"""Read only allowlisted iOS fields. Edit standard Flutter Runner resources conservatively."""
import hashlib
import os
from pathlib import Path
import plistlib
import re
import tempfile

PLIST = "ios/Runner/Info.plist"
PBX = "ios/Runner.xcodeproj/project.pbxproj"
POLICY = "ios/Runner/privacy.html"
IDENTIFIER = r"[a-fA-F0-9]{24}"


def local(root, name):
    path = root / name
    if not path.is_relative_to(root) or path.resolve() != path or path.is_symlink():
        raise ValueError("iOS 文件必须在工程内且不能是链接")
    return path


def read_plist(root):
    path = local(root, PLIST)
    if not path.is_file():
        return {}
    try:
        data = plistlib.loads(path.read_bytes())
    except Exception as exc:
        raise ValueError("Runner Info.plist 格式无效") from exc
    if not isinstance(data, dict):
        raise ValueError("Runner Info.plist 不是字典")
    return data


def release_fields(root, pbx):
    values = {}

    def read_config(path, stack):
        if path in stack or len(stack) > 12 or not path.is_file():
            return
        if not path.is_relative_to(root / "ios") or path.resolve() != path or path.stat().st_size > 750000:
            return
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            include = re.fullmatch(r'\s*#include\??\s+"([\w./ -]+)"\s*', line)
            if include and ".." not in include[1] and not include[1].startswith("/"):
                read_config(path.parent / include[1], stack + [path])
            field = re.fullmatch(r'\s*(\w+)\s*=\s*([^;]+?)\s*(?://.*)?', line)
            if field:
                values[field[1]] = field[2].strip('"')

    read_config(root / "ios/Flutter/Release.xcconfig", [])
    # Prefer the Runner release build settings. Multiple distinct literal values are ambiguous.
    # A Debug or test target must not supply values for the Runner Release target.
    matches = re.findall(r'buildSettings\s*=\s*\{((?:[^{}]|\$\{\w+\})*)\};\s*name\s*=\s*"?(Release(?:-[\w.-]+)?)"?\s*;', pbx)
    configs = [body for body, name in matches if name == 'Release'] or [body for body, _ in matches]
    runner = [c for c in configs if re.search(r'INFOPLIST_FILE\s*=\s*"?Runner/Info.plist', c)]
    inherited = [c for c in configs if not re.search(r'\b(?:INFOPLIST_FILE|PRODUCT_BUNDLE_IDENTIFIER|TEST_HOST|GENERATE_INFOPLIST_FILE)\s*=', c)]
    settings = '\n'.join(runner or inherited) if re.search(r'buildSettings\s*=', pbx) else pbx
    for field in ("PRODUCT_BUNDLE_IDENTIFIER", "TARGETED_DEVICE_FAMILY", "PRODUCT_NAME"):
        options = {s.strip().strip('"') for s in re.findall(r"\b" + field + r"\s*=\s*([^;]+);", settings)
                   if not re.search(r"(?:UI)?Tests\"?$", s, re.I)}
        if len(options) == 1:
            values[field] = options.pop()
        elif len(options) > 1:
            values[field] = ""
    if values.get("TARGETED_DEVICE_FAMILY") in (None, "$(inherited)", "${inherited}"):
        options = {v.strip().strip('"') for c in inherited for v in
                   re.findall(r'\bTARGETED_DEVICE_FAMILY\s*=\s*([^;]+);', c)}
        if len(options) == 1:
            values["TARGETED_DEVICE_FAMILY"] = options.pop()

    def resolve(value):
        if not isinstance(value, str):
            return ""
        for _ in range(8):
            if "$" not in value:
                return value.strip()
            value = re.sub(r"\$[({](\w+)[)}]", lambda m: values.get(m[1], m[0]), value)
        return ""
    return resolve


def resource_phase(pbx):
    targets = re.findall(r"/\* Runner \*/\s*=\s*\{\s*isa = PBXNativeTarget;\s*buildConfigurationList\s*=[^;]+;"
                         r"\s*buildPhases\s*=\s*\((.*?)\);", pbx, re.S)
    if len(targets) != 1:
        return None
    for ref in re.findall(IDENTIFIER, targets[0]):
        match = re.search(r"(?m)^\s*" + ref + r"[^=\n]*=\s*\{\s*isa = PBXResourcesBuildPhase;"
                          r"[^{}]*?files\s*=\s*\((?P<files>.*?)\);", pbx, re.S)
        if match:
            return match
    return None


def registered(pbx):
    phase = resource_phase(pbx)
    if not phase:
        return False
    for entry in re.findall(IDENTIFIER, phase["files"]):
        build = re.search(entry + r"[^=\n]*=\s*\{isa = PBXBuildFile; fileRef = (" + IDENTIFIER + ")", pbx)
        if build and re.search(build[1] + r'[^=\n]*=\s*\{isa = PBXFileReference;[^{}]*?'
                               r'\bpath = "?(?:Runner/)?privacy\.html"?;', pbx):
            return True
    return False


def register(pbx):
    if registered(pbx):
        return pbx
    phase = resource_phase(pbx)
    if not phase or "privacy.html" in pbx:
        raise ValueError("请核对自定义 Runner 的 Copy Bundle Resources 和 privacy.html 引用")
    build, ref = [hashlib.sha256(("Runner/privacy.html/" + k).encode()).hexdigest()[:24].upper()
                  for k in ("build", "ref")]
    if build in pbx or ref in pbx:
        raise ValueError("请检查 Runner 资源标识冲突")
    nl = "\r\n" if "\r\n" in pbx else "\n"
    index = phase.start("files")
    pbx = pbx[:index] + nl + "\t\t\t\t" + build + " /* privacy.html in Resources */," + pbx[index:]
    for section, line in [
        ("PBXBuildFile", f"{build} /* privacy.html in Resources */ = {{isa = PBXBuildFile; fileRef = {ref} /* privacy.html */; }};"),
        ("PBXFileReference", f"{ref} /* privacy.html */ = {{isa = PBXFileReference; lastKnownFileType = text.html; path = Runner/privacy.html; sourceTree = SOURCE_ROOT; }};"),
    ]:
        marker = f"/* Begin {section} section */"
        if pbx.count(marker) != 1:
            raise ValueError("请核对 Xcode 项目资源分区")
        pbx = pbx.replace(marker, marker + nl + "\t\t" + line)
    group = re.search(r"/\* Runner \*/\s*=\s*\{\s*isa = PBXGroup;\s*children = \(", pbx)
    if group:
        pbx = pbx[:group.end()] + nl + "\t\t\t\t" + ref + " /* privacy.html */," + pbx[group.end():]
    if not registered(pbx):
        raise ValueError("Runner 资源引用验证失败")
    return pbx


def device_families(resolve, fields):
    family = resolve("$(TARGETED_DEVICE_FAMILY)")
    if not family and isinstance(fields.get("UIDeviceFamily"), list):
        family = ",".join(map(str, fields["UIDeviceFamily"]))
    parts = {v.strip() for v in family.split(",")}
    return [name for key, name in [("1", "iPhone"), ("2", "iPad")] if key in parts]


def inspect_ios(root, files):
    if PBX not in files:
        return None
    pbx = files[PBX]
    fields = read_plist(root)
    resolve = release_fields(root, pbx)
    bundle = resolve(fields.get("CFBundleIdentifier", "$(PRODUCT_BUNDLE_IDENTIFIER)"))
    url = fields.get("PrivacyUrl", "")
    offline = local(root, POLICY)
    policy = files.get("AppStore/privacy.html")
    return {
        "bundle": bundle if re.fullmatch(r"[A-Za-z0-9.-]+", bundle) else "",
        "displayName": resolve(fields.get("CFBundleDisplayName") or fields.get("CFBundleName")),
        "devices": " / ".join(device_families(resolve, fields)),
        "privacyUrl": url if isinstance(url, str) and re.fullmatch(r"https://[a-zA-Z0-9.-]+/[\w./-]*", url) else "",
        "offline": bool(policy and offline.is_file() and offline.stat().st_size <= 750000
                        and offline.read_bytes() == policy.encode() and registered(pbx)),
    }


def privacy_changes(root, url, html, replace=False):
    plist, pbx, page = [local(root, name) for name in (PLIST, PBX, POLICY)]
    fields = read_plist(root)
    old = fields.get("PrivacyUrl", "")
    if old and old != url and not replace:
        raise ValueError("PrivacyUrl 已有其他网址，核对后用 --replace-urls 迁移")
    source = plist.read_bytes()
    project = pbx.read_bytes()
    content = page.read_bytes() if page.exists() else None
    if content is not None and content != html and not replace:
        raise ValueError("Runner/privacy.html 已有不同内容，请核对后用 --replace-urls 更新")
    changes = {page: (content, html), pbx: (project, register(project.decode()).encode())}
    if old != url:
        fields["PrivacyUrl"] = url
        if source.startswith(b"bplist"):
            updated = plistlib.dumps(fields, fmt=plistlib.FMT_BINARY, sort_keys=False)
        else:
            tag = b"<key>PrivacyUrl</key>"
            entry = tag + b"\n\t<string>" + url.encode("ascii") + b"</string>"
            if tag in source:
                updated = re.sub(rb"<key>PrivacyUrl</key>\s*<string(?:\s*/>|>[^<]*</string>)", entry, source, count=1)
            else:
                pos = source.rfind(b"</dict>")
                updated = source[:pos] + b"\t" + entry + b"\n" + source[pos:]
            if plistlib.loads(updated) != fields:
                raise ValueError("无法安全更新 PrivacyUrl，请核对现有格式")
        changes[plist] = (source, updated)
    return changes


def apply_changes(changes):
    staged = {}
    try:
        for path, (before, after) in changes.items():
            if before == after:
                continue
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                staged[path] = Path(tmp.name)
                tmp.write(after)
            if before is not None:
                staged[path].chmod(path.stat().st_mode & 0o777)
        for path, (before, _) in changes.items():
            if path.resolve() != path or path.is_symlink() or (path.read_bytes() if path.exists() else None) != before:
                raise ValueError("回填期间文件发生变化，请重新核验")
        for path, tmp in staged.items():
            os.replace(tmp, path)
    finally:
        for tmp in staged.values():
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    # Device-only preflight shared with appstore-materials. No Git or manager access.
    import json
    import sys
    root = Path(sys.argv[1]).resolve(strict=True)
    pbx = local(root, PBX)
    text = pbx.read_text(encoding="utf-8-sig") if pbx.is_file() else ""
    print(json.dumps(device_families(release_fields(root, text), read_plist(root))))
