"""Preview or apply an incremental integration. Never run pub, Xcode or uploads here."""
import argparse
from dataclasses import replace
import hashlib
import json
import os
import plistlib
import re
import shutil
import tempfile
from pathlib import Path

from evc_signing import IGNORE, PUBLISHER, SEED, create_seed, signing_plan
from inspect_project import (BASELINE, CONFIG, DELEGATE, DEPS, PLIST, PROJECT,
                             facebook_pin, fb_version, package, read)
from latest_fb_sdk import latest_fb_sdk
from project_layout import (ARCHITECTURES, BROWSER, MANIFEST, START, V3, VERSION, architecture_signals, choose_layout)
from project_tools import TOOLS, constants, tools_for
from implementation import implementation
from check_specifications import standard
from scan_webviews import PLUGINS, files, migrate_entries, privacy_literals, scan
from upgrade_retry import (PROMPT_DIGEST, prompt_template_digest,
                           without_prompt_reference)
from xcode import clear_retired_privacy_url, delegate, ios_floor, pbx_merge, plist_defaults

# Upgrade only exact previous templates after normalizing imports and newlines.
PREVIOUS_TOOLS = {
    'tool/build_platform.dart': {
        'b1145f8317f0ab528cfd3edb8ccef19c01669c40f0c7b30fa3f2c2b5271b1d10',
    },
    'ios/Flutter/check_platform_resources.py': {
        'e76fe15ce62a41ee5bd315c0b89fe6bfc6fa5d0276a376297e7254eda1902913',
    },
}


def resolve_path(root, name):
    p = root / name
    if p.is_symlink() or not p.resolve().is_relative_to(root) or p.absolute() != p.resolve():
        raise ValueError('拒绝写入链接或工程外路径 ' + name)
    return p


def upgrade_pin(path, text):
    """Lift numeric, project-local Flutter pins only. Preserve channels and custom SDKs."""
    baseline = BASELINE['flutter']
    if path.endswith('.flutter-version'):
        old = text.strip()
    else:
        value = json.loads(text)
        field = 'flutter' if path == '.fvmrc' else 'flutterSdkVersion'
        old = value.get(field) if isinstance(value, dict) else None
    if not isinstance(old, str) or not re.fullmatch(r'\d+\.\d+\.\d+', old):
        return text
    if tuple(map(int, old.split('.'))) >= tuple(map(int, baseline.split('.'))):
        return text
    if path.endswith('.flutter-version'):
        return text.replace(old, baseline, 1)
    pattern = r'("' + field + r'"\s*:\s*")' + re.escape(old) + '"'
    if len(re.findall(pattern, text)) != 1:
        raise ValueError('请核对多个 Flutter SDK 版本 ' + path)
    return re.sub(pattern, lambda m: m[1] + baseline + '"', text)


def version_value(key, old, wanted):
    if key == 'dart_eval':
        if old.startswith(('{', '&', '*')) or not old:
            raise ValueError('dart_eval 来源需要手工处理')
        return wanted
    if key == 'flutter_test':
        return old
    if not old or old.startswith(('{', '&', '*')):
        raise ValueError(f'请手工合并 {key} 的非标准依赖来源')
    def semver(v):
        m = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', v)
        return tuple(int(x or 0) for x in m.groups()) if m else None
    current, minimum = semver(old), semver(wanted)
    if not current:
        if old.strip(' "\'') == 'any':
            return wanted
        raise ValueError('请手工处理版本约束 ' + key)
    if current >= minimum:
        return old
    # Preserve a compatible upper bound when lifting a lower bound.
    m = re.fullmatch(r'''["']?>=\s*[\d.]+\s*<\s*([\d.]+)["']?''', old)
    if m and semver(m[1]) and semver(m[1]) > minimum:
        return "'>=" + '.'.join(map(str, minimum)) + ' <' + m[1] + "'"
    return wanted


def merge_pub(pub, remove):
    for section, specs in DEPS.items():
        head = re.compile(r'(?m)^' + section + r':[ \t]*(?:#.*)?$')
        if not head.search(pub):
            if re.search(r'(?m)^' + section + r':', pub):
                raise ValueError('请展开或手工合并 pubspec 中的 ' + section)
            pub = pub.rstrip() + '\n\n' + section + ':\n'
        m = head.search(pub)
        start = m.end()
        nxt = re.search(r'(?m)^[^\s#]', pub[start:])
        end = start + nxt.start() if nxt else len(pub)
        block = pub[start:end]
        first = re.search(r'(?m)^( +)\w+ *:', block)
        indent = first[1] if first else '  '
        additions = []
        for key, wanted in specs.items():
            pattern = re.compile(r'(?m)^'+indent+key+r':[ \t]*([^#\n]*)')
            found = pattern.search(block)
            if found:
                old = found[1].rstrip()
                new = version_value(key, old, wanted)
                if new != old:
                    block = block[:found.start(1)] + new + block[found.start(1)+len(old):]
            else:
                if section != 'environment' and re.search(r'(?m)^  '+key+r':', pub):
                    raise ValueError('依赖已在其他分组，请手工合并 ' + key)
                if key == 'flutter_test':
                    wanted = '\n' + indent * 2 + 'sdk: flutter'
                additions.append('\n' + indent + key + ':' + ('' if wanted.startswith('\n') else ' ') + wanted)
        pub = pub[:start] + ''.join(additions) + block + pub[end:]
    for dep in remove:
        regex = r'''(?m)^  ''' + dep + r''': +['"~^<>= 0-9.*]+(?:#.*)?\n'''
        if len(re.findall(regex, pub)) != 1:
            raise ValueError('仅可清理简单直接依赖 ' + dep)
        pub = re.sub(regex, '', pub)
    return pub


def startup(text, layout):
    gate = layout.symbol('PlatformStartup')
    if gate + '(' in text or layout.symbol('PlatformManager') + '(' in text:
        return text
    simple = re.compile(
        r'(?m)^void main\(\)\s*\{\s*(?:WidgetsFlutterBinding\.ensureInitialized\(\);\s*)?'
        r'runApp\((?P<const>const )?(?P<app>\w+\(\))\);\s*\}'
    )
    if len(list(simple.finditer(text))) != 1 or len(re.findall(r'\brunApp\s*\(', text)) != 1:
        raise ValueError('已有启动业务，请使用 --manual startup 并按 flutter-integration.md 合并')
    def wrap(m):
        return ("void main() {\n  WidgetsFlutterBinding.ensureInitialized();\n  runApp(" +
                (m['const'] or '') + gate + "(child: " + m['app'] + "));\n}")
    text = simple.sub(wrap, text)
    if not re.search(r'(?m)^import ', text):
        raise ValueError('入口需手工导入 PlatformStartup')
    path = layout.path(START).removeprefix('lib/')
    return re.sub(r'(?m)^import ', f"import 'package:{layout.package}/{path}';\nimport ", text, count=1)


def merged_config(root, plist, layout):
    data = json.loads(read(TOOLS / CONFIG))
    for field, key in [('PLATFORM_PATCH_URL', 'PlatformPatchURL'), ('FACEBOOK_DISPLAY_NAME', 'FacebookDisplayName')]:
        value = plist.get(key, '')
        if isinstance(value, str) and '$(' not in value:
            data[field] = value
    if '$(' in str(plist.get('PlatformPatchURL', '')) or '$(' in str(plist.get('FacebookDisplayName', '')):
        raise ValueError('Runner 采用环境变量，使用 --manual config 保留原有构建注入')
    if not data['FACEBOOK_DISPLAY_NAME']:
        title = plist.get('CFBundleDisplayName') or plist.get('CFBundleName') or ''
        if '$(' not in title:
            data['FACEBOOK_DISPLAY_NAME'] = title
    # Do not erase a preconfigured hot module when importing a preexisting project.
    hot = root / layout.path('platform_hot/main.dart')
    if hot.exists():
        for key in ('AppAddress', 'AppChannel'):
            field = '_' + key[0].lower() + key[1:]
            m = re.search(r'''(?m)^const ''' + field + r'''\s*=\s*(['"])([^'"\n\\$]*)\1;''', read(hot))
            if m:
                data[key] = m[2]
            else:
                data.pop(key, None)
    if (root / CONFIG).exists():
        previous = json.loads(read(root / CONFIG))
        if not isinstance(previous, dict) or (previous and not set(previous).intersection(data)):
            raise ValueError('tool/config.json 可能属于其他工具，请先合并或隔离该配置')
        if all(k in previous for k in data):
            return read(root / CONFIG)
        data.update(previous)
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def commit(root, changes, retired=None):
    originals, applied = {}, []
    def replace(p, content):
        p.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as fh:
            temp = Path(fh.name)
            fh.write(content)
        try:
            if p.exists():
                shutil.copymode(p, temp)
            os.replace(temp, p)
        finally:
            temp.unlink(missing_ok=True)
    try:
        for name, content in changes.items():
            p = resolve_path(root, name)
            if name == SEED:
                originals[p] = None
                create_seed(p, content)
            else:
                originals[p] = p.read_bytes() if p.exists() else None
                replace(p, content)
            applied.append(p)
        if retired:
            name, expected = retired
            p = resolve_path(root, name)
            if p.read_bytes() != expected:
                raise ValueError('旧弹窗文件在接入期间已变动，请重新核对')
            p.unlink()
    except BaseException:
        for p in reversed(applied):
            if originals[p] is None:
                p.unlink()
            else:
                replace(p, originals[p])
        raise


def integrate(args):
    root = args.root.resolve()
    name = package(root)
    if not (root / PLIST).is_file() or not (root / PROJECT).is_file():
        raise ValueError('先确认目标 iOS Runner 和 Info.plist')
    if root.is_relative_to(TOOLS.parents[1]):
        raise ValueError('不能将 Skill 本身作为目标')
    spec = standard()
    privacy_entries = getattr(args, 'migrate_privacy', [])
    if (args.migrate or privacy_entries or args.remove_unused) and not args.connect:
        raise ValueError('只在 --connect 阶段迁移网页或清理依赖')
    hits = scan(root)
    edits, custom, warnings = {}, [], []
    retired = None
    manual = set(args.manual)
    signals = architecture_signals(root, files(root))
    layout = choose_layout(root, name, signals, args.architecture, args.namespace)
    adopting = getattr(args, 'adopt_design', False)
    revising = getattr(args, 'revise_design', False)
    if revising and (not args.connect or not args.bindings or not layout.designed or layout.pending):
        raise ValueError('--revise-design 仅用于已有 4.0 清单，需同时指定 --connect 与 --bindings')
    prior_layout = layout
    if adopting and (not args.connect or not args.bindings or layout.version != V3 or not (root / MANIFEST).exists()):
        raise ValueError('--adopt-design 仅用于已完成 3.x 接入的项目，需同时指定 --connect 与 --bindings')
    if layout.pending and not args.bindings:
        raise ValueError('4.0 首次准备需先调查宿主并由 Codex 提供 --bindings，参见 inspect_project.py 的 design_requirements')
    if args.bindings:
        bindings = json.loads(read(args.bindings))
        if not bindings:
            raise ValueError('不允许空职责映射')
        if adopting:
            candidate = replace(layout, bindings=bindings, version=VERSION, adopted=True, spec_version=spec['version'])
        else:
            candidate = replace(layout, bindings=bindings)
        if not (adopting or revising) and (root / MANIFEST).exists() and candidate.record() != layout.record():
            raise ValueError('已有项目需沿用当前清单。请核对代码后单独迁移职责映射')
        layout = candidate
    if len([s for s in signals.values() if s]) > 1:
        warnings.append('检测到多种状态管理方式，请核对启动入口并确认采用 ' + layout.architecture)

    def stage(file, value):
        p = resolve_path(root, file)
        original = p.read_bytes() if p.is_file() else None
        if isinstance(value, str):
            if original and b'\r\n' in original:
                value = value.replace('\r\n', '\n').replace('\n', '\r\n')
            value = value.encode('utf-8-sig' if original and original.startswith(b'\xef\xbb\xbf') else 'utf-8')
        if original != value:
            edits[file] = value

    def source(file):
        return edits[file].decode('utf-8-sig').replace('\r\n', '\n') if file in edits else read(resolve_path(root, file))

    has_tests = (root / 'ios/RunnerTests').is_dir() and 'RunnerTests' in read(root / PROJECT)
    plan = implementation(root, layout, has_tests)
    warnings.extend(plan['ownership']['review'])
    warnings.extend(plan['architecture']['review'])
    if args.connect and (plan['missing'] or plan['issues']):
        raise ValueError('连接前请先按标准完成项目实现 ' + ', '.join(plan['missing'] + plan['issues']))
    if args.connect and not (root / MANIFEST).exists():
        raise ValueError('请先应用准备阶段，确认身份和签名后再连接项目')
    if args.connect and not layout.designed and layout.path(START) == 'lib/main.dart' and 'startup' not in manual:
        raise ValueError('启动逻辑已在 main.dart 内，使用 --manual startup 核对调用关系')
    first_install = not layout.legacy and not (root / MANIFEST).exists()
    if first_install and ((root / layout.root).exists() or (root / 'lib/src/host_channel.dart').exists()
                          and 'ios_flutter/host' in source('lib/src/host_channel.dart')):
        raise ValueError('发现已有框架或目标目录冲突。先核对适配记录，避免重复注册')
    target_fb = args.fb_sdk_version
    if target_fb is None and 'native' not in manual:
        target_fb = latest_fb_sdk()
    if not (root / MANIFEST).exists():
        stage(MANIFEST, json.dumps(layout.record(), ensure_ascii=False, indent=2) + '\n')
    ignore = source('.gitignore') if (root / '.gitignore').exists() else ''
    if IGNORE not in ignore.splitlines():
        stage('.gitignore', ignore + ('\n' if ignore and not ignore.endswith('\n') else '') + IGNORE + '\n')
    publisher_file = layout.path(PUBLISHER)
    status, public, seed = signing_plan(root, first_install=first_install, apply=args.apply,
                                       publisher_file=publisher_file)
    if status in ('generated', 'will_generate'):
        edits[SEED] = seed
    elif status == 'public_only':
        warnings.append(f'已有 Runner 公钥，未生成新密钥。签名前请将原项目密钥安全恢复到 {SEED}')
    for file, content in constants(layout, public).items():
        path = resolve_path(root, file)
        if not path.exists():
            stage(file, content)
        elif file != publisher_file and read(path) != content:
            custom.append(file)
    for file, content in tools_for(layout).items():
        if file == CONFIG:
            continue
        p = resolve_path(root, file)
        if not p.exists():
            stage(file, content)
            continue
        existing = read(p)
        if file == 'tools.cmd':
            content = content.decode('utf-8-sig').replace('\r\n', '\n')
        if existing == content:
            continue
        if layout.legacy and file in PREVIOUS_TOOLS:
            normalized = existing.replace(f'package:{name}/', 'package:ios_flutter/')
            if hashlib.sha256(normalized.encode()).hexdigest() in PREVIOUS_TOOLS[file]:
                stage(file, content)
                continue
        custom.append(file)
        if file == 'tool/build_platform.dart' and '.evc-signing/ed25519.seed' not in existing:
            warnings.append('检查已有签名工具与项目密钥路径')
    if first_install and custom and 'conflicts' not in manual:
        raise ValueError('先核对同名文件，确认手动合并后使用 --manual conflicts，不覆盖现有文件 ' + ', '.join(custom))

    if 'config' not in manual:
        stage(CONFIG, merged_config(root, plistlib.loads((root / PLIST).read_bytes()), layout))
    if args.connect:
        # Only old, flat v2 layouts registered a standalone download prompt.
        old = layout.retired_prompt
        if layout.is_v2 and old and (root / MANIFEST).exists():
            manifest = json.loads(source(MANIFEST))
            if old in manifest['nativeSources']:
                path = resolve_path(root, old)
                original = path.read_bytes() if path.exists() else None
                clean = original is None or prompt_template_digest(
                    layout, original.decode('utf-8-sig').replace('\r\n', '\n')) == PROMPT_DIGEST
                pbx = without_prompt_reference(source(PROJECT), old)
                in_use = any(Path(old).stem in source(p.relative_to(root).as_posix())
                             for folder in ('ios/Runner', 'ios/RunnerTests')
                             for p in (root / folder).rglob('*.swift') if p != path)
                if not clean or in_use or pbx is None:
                    raise ValueError('保留自定义下载提示或 Xcode 引用，请核对后手动合并 ' + old)
                elif 'native' in manual and (original is not None or pbx != source(PROJECT)):
                    raise ValueError('请先处理原生下载提示源码与 Xcode 引用 ' + old)
                else:
                    manifest['nativeSources'] = layout.swift_sources
                    stage(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
                    stage(PROJECT, pbx)
                    if original is not None:
                        retired = (old, original)
        if adopting or revising or layout.is_v2 or layout.spec_version != spec['version']:
            prior = json.loads(source(MANIFEST))
            if adopting or revising:
                # A deliberate redesign may replace runtime bindings only. Keep the
                # published EVC identity, signing material and unrelated metadata.
                known = prior_layout.record()
                for key in ('namespace', 'evcPackage', 'evcModules', 'methodChannel', 'publisher', 'contract'):
                    if known[key] != layout.record()[key]:
                        raise ValueError('升级不能改变发布身份 ' + key)
                prior = {k: v for k, v in prior.items() if k not in known}
            layout = replace(layout, version=V3 if layout.is_v2 else layout.version, spec_version=spec['version'])
            # Preserve all project-owned metadata. Do not repurpose an extra v2 key.
            changes = layout.record()
            for key in (prior.keys() & changes.keys()) - {'frameworkVersion', 'integrationVersion', 'specificationVersion'}:
                if prior[key] != changes[key]:
                    raise ValueError('请先核实升级前原记录 ' + key)
            prior.update(changes)
            stage(MANIFEST, json.dumps(prior, ensure_ascii=False, indent=2) + '\n')
    if args.connect and 'native' not in manual:
        for possible in ('ios/Podfile.lock', 'ios/Podfile', 'pubspec.yaml'):
            if (root / possible).exists() and re.search(r'(?i)\b(?:FBSDKCoreKit|FacebookCore|facebook_app_events|flutter_facebook_auth)\b', source(possible)):
                raise ValueError('已有 Facebook 插件或 CocoaPods，使用 --manual native 消除重复链接和初始化')
        if not layout.designed:
            stage(DELEGATE, delegate(source(DELEGATE), layout))
        stage(PLIST, plist_defaults((root / PLIST).read_bytes()))
        stage(PROJECT, pbx_merge(source(PROJECT), has_tests, layout, target_fb))
        if (root / 'ios/Podfile').is_file():
            stage('ios/Podfile', re.sub(r"""(?m)^(\s*platform\s*:ios\s*,\s*['"])([\d.]+)""",
                lambda m: m[1] + ios_floor(m[2]), source('ios/Podfile')))
        if b'UIApplicationSceneManifest' not in (root / PLIST).read_bytes() and 'UIApplicationSceneManifest' not in plistlib.loads((root / PLIST).read_bytes()):
            warnings.append('旧 Runner 需检查 Scene 生命周期，按 ios-integration.md 适配')
    if 'pubspec' not in manual:
        for pin in ('.fvmrc', '.fvm/fvm_config.json', '.flutter-version'):
            if (root / pin).is_file():
                original = source(pin)
                updated = upgrade_pin(pin, original)
                if updated != original:
                    stage(pin, updated)
                    warnings.append('确认项目命令实际使用更新后的 Flutter SDK ' + pin)
        for dep in args.remove_unused:
            if any(f'package:{dep}/' in data for path, data in files(root, include_tests=True) if path.endswith('.dart')):
                raise ValueError('仍有 Dart 引用，保留依赖 ' + dep)
            for path in root.rglob('*.dart'):
                if not any(d in path.relative_to(root).parts for d in ('.dart_tool', 'build', '.symlinks', 'Pods', '.plugin_symlinks')) and path.resolve().is_relative_to(root):
                    if f'package:{dep}/' in path.read_text(encoding='utf-8', errors='ignore'):
                        raise ValueError('仍有引用，保留依赖 ' + dep)
        stage('pubspec.yaml', merge_pub(source('pubspec.yaml'), args.remove_unused))
    if privacy_entries and not re.search(r'\bopenPrivacyPolicy\s*\(', source(layout.path(BROWSER))):
        raise ValueError('先在宿主网页服务实现 openPrivacyPolicy()，自定义接口按 WEB-05 直接合并')
    ordinary, privacy = {}, {}
    for entries, selected in ((args.migrate, ordinary), (privacy_entries, privacy)):
        for selection in entries:
            rel, number = selection.rsplit(':', 1)
            rel = Path(rel).as_posix()
            number = int(number)
            if not any(item['file'] == rel and item['line'] == number and 'await_candidate' in item['signals'] for item in hits):
                raise ValueError('找不到对应的 await_candidate ' + selection)
            selected.setdefault(rel, set()).add(number)
    retired_urls = set()
    for rel in sorted(ordinary.keys() | privacy.keys()):
        if not rel.startswith('lib/') or not rel.endswith('.dart'):
            raise ValueError('只自动改造当前应用 lib 下的 Dart 文件')
        pages, policies = ordinary.get(rel, set()), privacy.get(rel, set())
        if pages & policies:
            raise ValueError('同一入口不能同时按普通网页和隐私协议迁移 ' + rel)
        data = source(rel)
        stage(rel, migrate_entries(data, pages | policies, layout, policies))
        if policies:
            retired_urls.update(privacy_literals(data, policies))
    if retired_urls:
        plist = edits[PLIST] if PLIST in edits else (root / PLIST).read_bytes()
        cleaned = clear_retired_privacy_url(plist, retired_urls)
        if cleaned != plist:
            if 'native' in manual:
                raise ValueError('使用 --manual native 时请一并清空 PrivacyUrl 中的旧网址')
            stage(PLIST, cleaned)
    if args.connect and not layout.designed and 'startup' not in manual:
        stage('lib/main.dart', startup(source('lib/main.dart'), layout))
    if args.apply:
        commit(root, edits, retired)
    return {'mode': 'apply' if args.apply else 'preview', 'package': name,
            'phase': 'connect' if args.connect else 'prepare',
            'standard': spec, 'implementation': plan,
            'framework': layout.record(), 'architecture_signals': signals,
            'evc_signing': status,
            'requested_facebook_sdk_version': target_fb,
            'facebook_sdk_version': facebook_pin(source(PROJECT)),
            'changed': sorted(edits), 'removed_files': [retired[0]] if retired else [],
            'preserved_differences': custom, 'manual': sorted(manual),
            'review': warnings, 'web_signals_before': len(hits),
            'selected_web_entries': args.migrate, 'selected_privacy_entries': privacy_entries,
            'removed_dependencies': args.remove_unused}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--apply', action='store_true', help='默认仅预览')
    parser.add_argument('--connect', action='store_true', help='实现及测试齐备后连接启动入口、原生工程和网页')
    parser.add_argument('--bindings', type=Path, help='新工程由 Codex 按入口与职责创建的项目设计 JSON')
    parser.add_argument('--adopt-design', action='store_true', help='已核实 3.x 重构后在连接时切换至 4.0 设计，保留发布身份')
    parser.add_argument('--revise-design', action='store_true', help='已有 4.0 项目核实职责变化后在连接时更新映射')
    parser.add_argument('--namespace', help='首次接入的业务标识，默认采用项目包名')
    parser.add_argument('--architecture', choices=ARCHITECTURES, help='首次接入时按宿主实际状态管理方式选择')
    parser.add_argument('--fb-sdk-version', type=fb_version, metavar='X.Y.Z',
                        help='Facebook iOS SDK 精确版本，可带 v 前缀。省略时自动查询最新稳定版，--manual native 除外')
    parser.add_argument('--manual', action='append', default=[], choices=['startup', 'native', 'pubspec', 'config', 'conflicts'],
                        help='对应部分由 Codex 在本次接入中按项目实现或合并，保护同名文件')
    parser.add_argument('--migrate', action='append', default=[], metavar='lib/file.dart:LINE',
                        help='已核实的普通 await launchUrl 或独立 Navigator.push 入口，可重复传入')
    parser.add_argument('--migrate-privacy', action='append', default=[], metavar='lib/file.dart:LINE',
                        help='已核实的隐私协议入口，iOS 调用无参数 openPrivacyPolicy()，可重复传入')
    parser.add_argument('--remove-unused', action='append', default=[], choices=PLUGINS)
    try:
        print(json.dumps(integrate(parser.parse_args()), ensure_ascii=False, indent=2))
    except (OSError, ValueError, plistlib.InvalidFileException) as e:
        parser.error(str(e))


if __name__ == '__main__':
    main()
