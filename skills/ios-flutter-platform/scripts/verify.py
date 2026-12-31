"""Validate integration invariants without opening an app or contacting a backend."""
import argparse
import json
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

from evc_signing import IGNORE, PUBLISHER, SEED, publisher, signing_plan
from inspect_project import (CONFIG, DELEGATE, PLIST, PROJECT, facebook_pin,
                             fb_version, package, privacy_source, read)
from project_layout import CONTRACT, MANIFEST, START, choose_layout
from project_tools import FILES, TOOLS
from implementation import implementation
from check_specifications import standard
from scan_webviews import files, scan


def verify(root, fb_sdk_version=None):
    name = package(root)
    layout = choose_layout(root, name, {})
    if layout.pending:
        raise ValueError('尚未接入，请先运行 inspect_project.py 确认项目架构')
    spec = standard()
    problems, notes = [], []
    def check(value, reason):
        if not value:
            problems.append(reason)

    def source(path):
        return read(root / path) if (root / path).is_file() else ''

    pub = source('pubspec.yaml')
    pbx = source(PROJECT)
    delegate = source(DELEGATE)
    check((root / MANIFEST).is_file(), '项目尚未记录 ' + MANIFEST)
    has_tests = (root / 'ios/RunnerTests').is_dir() and 'RunnerTests' in pbx
    plan = implementation(root, layout, has_tests)
    problems.extend(plan['issues'])
    notes.extend(plan['ownership']['review'])
    notes.extend(plan['architecture']['review'])
    check(not layout.is_v2 and layout.spec_version == spec['version'],
          '完成项目适配和 --connect 后再核对清单和标准版本')
    swift = '\n'.join(source(p) for p in layout.swift_sources)
    hot = source(layout.path('platform_hot/main.dart'))
    required = [*FILES, layout.path(PUBLISHER), layout.path(CONTRACT)]
    missing = [f for f in required if not (root / f).is_file()] + plan['missing']
    check(not missing, '缺少项目接入文件 ' + ', '.join(missing))
    if not layout.legacy:
        check(not (root / START).is_file(), '发现旧启动入口，请检查是否同时存在两份运行时')
    check(source('tools.cmd') == read(TOOLS / 'tools.cmd'), '检查 tools.cmd 是否仍为标准启动入口')
    menu = source('tool/menu.dart')
    check("choice == '0'" in menu and "choice.toLowerCase() == 'q'" in menu, '检查 tools.cmd 退出选项')
    for option, action in [('1', 'ios.main([])'), ('2', 'config.main([])'),
                           ('3', "platform.main(['--hot'])"), ('4', 'platform.main([])')]:
        check(re.search("'" + option + r"'\s*:\s*\([^)]*?run:\s*\(\)\s*=>\s*" + re.escape(action), menu),
              '检查 tools.cmd 菜单选项 ' + option)
    build = source('tool/build_platform.dart')
    for kind, folder in layout.modules.items():
        filename = layout.filenames[kind]
        target = rf"{kind}\(\s*'{re.escape(folder)}',\s*'{re.escape(filename)}',?\s*\)"
        check(re.search(target, build), '编译目标与项目记录不一致 ' + kind)
        check(folder in source('ios/Flutter/check_platform_resources.py'), '缺少 EVC 模块资源排除 ' + folder)
    check(layout.path('platform_hot/main.dart') in source('tool/sync_ios_config.dart'), '检查业务模块配置同步路径')
    check(layout.filenames['hot'] in menu, '菜单显示的热更文件名与实际产物不一致')
    check(IGNORE in source('.gitignore').splitlines(), '请在项目 .gitignore 中排除 ' + IGNORE)
    check('.evc-signing/' in source('tool/build_platform.dart') and
          not re.search(r'PLATFORM_(?:PATCH|EVC)_SIGNING_KEY|/ios_flutter/evc-signing/', source('tool/build_platform.dart')),
          '请将构建脚本的签名来源改为项目 .evc-signing/ed25519.seed')
    check(not re.search(r'(?m)^\s*-\s*[^#\n]*(?:\.evc-signing/|\.seed\b)', pub), '禁止将签名目录或种子打包为资源')
    signing = 'invalid'
    try:
        publisher(source(layout.path(PUBLISHER)))
        signing, _, _ = signing_plan(root, first_install=False, apply=False,
                                     publisher_file=layout.path(PUBLISHER))
        if signing == 'public_only':
            notes.append(f'仅有公钥，签名前需将原项目密钥安全恢复到 {SEED}')
        elif shutil.which('git') and any((d / '.git').exists() for d in (root, *root.parents)):
            ignored = subprocess.run(['git', 'check-ignore', '-q', '--', SEED], cwd=root, capture_output=True)
            check(ignored.returncode == 0, 'Git 未忽略项目密钥或密钥已被跟踪，请检查版本控制')
    except (OSError, ValueError) as error:
        problems.append(str(error))
    check(re.search(r'''(?m)^\s+dart_eval:\s*['"]?1\.0\.1['"]?\s*(?:#.*)?$''', pub), 'dart_eval 必须锁定 1.0.1')
    dirs = '|'.join(map(re.escape, [*layout.modules.values(), 'platform']))
    check(not re.search(r'(?m)^\s*-\s*[\x27"]?(?:\.?/?.*\.(?:evc|qjs)\b|(?:\./)?(?:' + dirs + r')/)', pub), '检查误打包的模块资源')
    check(f"modulePackage = '{layout.module}'" in source(layout.path(CONTRACT)), 'EVC 包名不匹配')
    dart = '\n'.join(source(p) for p in set(plan['roles'].values()) if p.startswith('lib/'))
    check(layout.channel in dart, '核对 Dart 侧的项目通道名')
    check(layout.channel in swift and 'FlutterMethodChannel' in swift, '核对原生通道绑定及其注册位置')
    if not re.search(r'AppLifecycleListener|WidgetsBindingObserver|lifecycleState|didChangeAppLifecycleState', dart):
        notes.append('从实际生命周期服务核实下载时限的暂停和恢复')
    if layout.retired_prompt:
        check(not (root / layout.retired_prompt).exists() and Path(layout.retired_prompt).name not in pbx,
              '核对旧下载提示源码与 Xcode 引用 ' + layout.retired_prompt)
    for command in ('presentHostWebPage', 'presentWebPage', 'requestTrackingAuthorization', 'initializeFacebook'):
        check(command in swift, '核对原生能力 ' + command)
    for marker in ('WKUserScript', 'webMessage', 'logEvent', 'logPurchase'):
        check(marker in swift, '核对 Runner 的脚本注入、消息转发及 SDK 执行接口 ' + marker)
    check(all(key in swift for key in ('isMainFrame', 'securityOrigin', 'forMainFrameOnly')),
          '核对平台消息同源、主框架与脚本注入权限')
    sources = [(p, text) for p, text in files(root) if p.startswith(('lib/', 'ios/Runner/'))]
    host = '\n'.join(text for p, text in sources if p.endswith('.dart'))
    other_channels = [p for p, text in sources if p.endswith('.swift') and p not in layout.swift_sources and
                      'FlutterMethodChannel' in text and
                      any(c in text for c in (layout.channel, 'ios_flutter/host'))]
    check(not other_channels, '检测到额外的原生框架通道 ' + ', '.join(other_channels))
    if not layout.designed and layout.symbol('IOSPlatformHost') not in delegate:
        notes.append('通过现有引擎、插件或 Scene 核实原生注册和释放次数')
    if not layout.designed and not any(re.search(r'\b' + re.escape(layout.symbol(k)) + r'\b', host)
               for k in ('PlatformStartup', 'PlatformManager')):
        notes.append('按实际状态所有者追踪首帧到宿主首页的调用，核实只启动一次')
    for path in layout.swift_sources:
        swift_file = Path(path).name
        check(swift_file + ' in Sources' in pbx or 'PBXFileSystemSynchronizedRootGroup' in pbx,
              '检查 Runner 源文件归属 ' + swift_file)
    check(pbx.count('productName = FacebookCore;') == 1 and 'FacebookCore in Frameworks' in pbx,
          '检查 FacebookCore 产品绑定和重复依赖。自定义 Pod 工程按实际链接验证')
    actual_fb = facebook_pin(pbx)
    if fb_sdk_version is not None:
        check(actual_fb == fb_sdk_version,
              f'Facebook iOS SDK 期望 {fb_sdk_version}，工程配置为 {actual_fb or "未识别到精确版本"}')
    elif actual_fb is None:
        notes.append('请从实际依赖管理器核实 Facebook SDK 的解析版本')
    before, embed, after = (pbx.find(s) for s in ['configure_info_plist.py', 'embed_and_thin', 'check_platform_resources.py'])
    check(0 <= before < embed < after and pbx.count('check_platform_resources.py') == 1, '检查 Flutter 嵌入前后脚本顺序')
    if re.search(r'IPHONEOS_DEPLOYMENT_TARGET = (?:[0-9]|1[0-4])(?:\.\d+)*;', pbx):
        notes.append('工程中仍有低于 iOS 15 的配置，核查是否属于 Runner')
    for file in [*required, *plan['roles'].values()]:
        if file.endswith('.dart') and name != 'ios_flutter':
            check('package:ios_flutter/' not in source(file), '残留源包导入 ' + file)
    plist = plistlib.loads((root / PLIST).read_bytes())
    privacy = privacy_source(plist)
    privacy_entry = 'presentPrivacyPolicy' in dart or 'presentPrivacyPolicy' in swift
    if privacy_entry:
        check('presentPrivacyPolicy' in swift and 'PrivacyUrl' in swift,
              'WEB-05 核对 Runner 的隐私协议入口和 PrivacyUrl 读取')
        check(privacy != 'invalid_type', 'PrivacyUrl 应为字符串')
        if '--privacy-html' not in pbx or '--privacy-html' not in source('ios/Flutter/check_platform_resources.py'):
            notes.append('WEB-05 核实隐私 HTML 已进入目标应用包，并补充 --privacy-html 或等效构建检查')
    check(bool(plist.get('NSUserTrackingUsageDescription')), '缺失 ATT 用途说明')
    if not plist.get('UIApplicationSceneManifest'):
        notes.append('检查旧版 Scene 与 Swift 测试兼容性')
    if plist.get('EnableDebugLog') is True:
        notes.append('EnableDebugLog 已开启，接口日志包含解密原文、Token 和网页地址，发布前请关闭')
    elif 'EnableDebugLog' in plist and plist['EnableDebugLog'] is not False:
        notes.append('请核对 EnableDebugLog 类型，Runner 读取 Info.plist 布尔值')
    for key in ('FacebookAutoLogAppEventsEnabled', 'FacebookAdvertiserIDCollectionEnabled', 'TestUserID'):
        if plist.get(key):
            notes.append('检查现有非空或开启的 ' + key)
    cfg = json.loads(source(CONFIG))
    if not isinstance(cfg, dict):
        raise ValueError('配置必须是 JSON 对象')
    keys = json.loads(read(TOOLS / CONFIG))
    retained = {'FACEBOOK_APP_ID': 'FacebookAppID', 'FACEBOOK_CLIENT_TOKEN': 'FacebookClientToken',
                'FACEBOOK_DISPLAY_NAME': 'FacebookDisplayName'}
    pending = [k for k in keys if not str(cfg.get(k, '')).strip() and not plist.get(retained.get(k))]
    for k in keys:
        if k in cfg and not isinstance(cfg[k], str):
            problems.append('配置字段必须为字符串 ' + k)
    if bool(cfg.get('AppAddress')) != bool(cfg.get('AppChannel')):
        notes.append('地址或渠道不完整，配置请求将被跳过')
    for field, key in [('PLATFORM_PATCH_URL', 'PlatformPatchURL'), ('FACEBOOK_APP_ID', 'FacebookAppID'),
                       ('FACEBOOK_CLIENT_TOKEN', 'FacebookClientToken'), ('FACEBOOK_DISPLAY_NAME', 'FacebookDisplayName')]:
        if cfg.get(field) and cfg[field] != plist.get(key):
            notes.append('核实配置同步 ' + field)
    if str(cfg.get('PLATFORM_PATCH_URL', '')).startswith('http://'):
        notes.append('HTTP 需要与 Runner 公钥匹配的 Ed25519 签名产物')
    if not cfg.get('PLATFORM_PATCH_URL') and plist.get('PlatformPatchURL'):
        notes.append('Runner 已有补丁地址，先核实再同步，避免清空原配置')
    for key in ('AppAddress', 'AppChannel'):
        var = '_' + key[0].lower() + key[1:]
        check(f'const {var} =' in hot, '缺少配置锚点 ' + var)
        if cfg.get(key) and f"const {var} = '';" in hot:
            notes.append('热更源码仍未同步 ' + key)
    if not shutil.which('openssl'):
        notes.append('本地 TLS 测试需要 PATH 中的 OpenSSL')
    hits = scan(root)
    privacy_hits = [f"{item['file']}:{item['line']}" for item in hits
                    if 'privacy' in item['signals'] and
                    (not privacy_entry or 'await_candidate' in item['signals']
                     or 'other_platform_fallback' in item['signals'])]
    if privacy_hits:
        notes.append('WEB-05 复核本 App 的隐私入口、旧网址和回退分支 ' + ', '.join(privacy_hits))
    return {'structural_checks': 'failed' if problems else 'passed', 'errors': problems,
            'framework': layout.record(), 'standard_version': spec['version'],
            'implementation': plan, 'download': spec['download'],
            'ownership': spec['ownership'], 'retry_tests': 'not_run', 'ownership_tests': 'not_run',
            'design': spec['design'], 'architecture_tests': 'not_run' if layout.designed else 'compatibility',
            'evc_signing': signing,
            'facebook_sdk_version': actual_fb,
            'privacy_policy_source': privacy,
            'review': notes, 'blank_fields': pending, 'webview_lines_to_review': len(hits),
            'host_call_locations': [f"{h['file']}:{h['line']}" for h in hits if 'host' in h['signals']],
            'not_checked': [*spec['ownership']['manualCases'], *spec['design']['manualCases'], 'Swift build',
                            'iOS wireless data prompt lifecycle', 'offline fallback on device',
                            'device ATT', 'native navigation', 'Facebook delivery']}


def evidence(lines, required):
    """Only executed Flutter test results count. Ignore suite discovery and skipped tests."""
    active, passed, failed, skipped = {}, set(), set(), set()
    total = 0
    done = False
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get('type')
        if kind == 'testStart':
            test = event['test']
            active[test['id']] = set(re.findall(r'\[([A-Z]\d\d)\]', test['name'])) & set(required)
        elif kind == 'testDone':
            keys = active.pop(event['testID'], set())
            if event.get('skipped') or event.get('hidden'):
                skipped.update(keys)
            elif event.get('result') == 'success':
                total += 1
                passed.update(keys)
            else:
                failed.update(keys)
        elif kind == 'done':
            done = event.get('success') is True
    return {'completed': done, 'total_passed': total, 'passed': sorted(passed - failed - skipped),
            'failed': sorted(failed), 'skipped': sorted(skipped),
            'missing': sorted(set(required) - (passed - skipped - failed))}


def run_tests(root, flutter, required):
    # Do not echo possibly sensitive raw API debug messages from the machine stream.
    with subprocess.Popen([flutter, 'test', '--no-pub', '--machine'], cwd=root,
                          stdout=subprocess.PIPE, text=True, encoding='utf-8', errors='replace') as child:
        report = evidence(child.stdout, required)
        report['exit_code'] = child.wait()
    return report


def test_group(report, required):
    """Project one Flutter run onto a rule group, keeping the original suite status."""
    result = report.copy()
    for field in ('passed', 'failed', 'skipped', 'missing'):
        result[field] = sorted(set(report[field]).intersection(required))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--fb-sdk-version', type=fb_version, metavar='X.Y.Z', help='核对选定的 Facebook iOS SDK 精确版本')
    parser.add_argument('--flutter', help='指定目标 Flutter 可执行文件，追加 --no-pub 分析和全项目组件测试')
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        result = verify(root, args.fb_sdk_version)
    except (ValueError, OSError, plistlib.InvalidFileException) as e:
        parser.error(str(e))
    failed = bool(result['errors'])
    if args.flutter:
        flutter = shutil.which(args.flutter)
        if not flutter:
            parser.error('未找到指定的 Flutter SDK')
        analyze = subprocess.run([flutter, 'analyze', '--no-pub'], cwd=root, check=False,
                                 stdout=sys.stderr).returncode
        result['analysis_exit_code'] = analyze
        retry = result['download']['requiredTests']
        ownership = result['ownership']['requiredTests']
        design = result['design']['requiredTests'] if result['framework']['integrationVersion'] == 4 else []
        tests = run_tests(root, flutter, retry + ownership + design)
        if design:
            result['architecture_tests'] = test_group(tests, design)
        result['retry_tests'] = test_group(tests, retry)
        result['ownership_tests'] = test_group(tests, ownership)
        failed |= bool(analyze or tests['exit_code'] or tests['missing'] or tests['failed'] or not tests['completed'])
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    sys.exit(int(failed))


if __name__ == '__main__':
    main()
