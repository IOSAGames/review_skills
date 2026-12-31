"""Small scoped edits for Flutter's standard Swift Runner. Leave custom graphs to Codex."""
import hashlib
import plistlib
import re

from project_layout import TEST
from inspect_project import facebook_pin, facebook_requirement, fb_version

ID = r'[0-9A-Fa-f]{24}'


def delegate(text, layout):
    host = layout.symbol('IOSPlatformHost')
    owner = layout.symbol('iosPlatformHost')
    if any(key in text for key in ('ios_flutter/host', layout.channel)) and host + '()' not in text:
        raise ValueError('已有原生 host channel，先合并并保留单个所有者')
    if host + '()' in text:
        if owner + '.register(with:' in text and owner + '.prepare(' in text:
            return text
        raise ValueError('检查已有桥接初始化与注册 ' + host)
    cls = r'(?m)^([^\n/]*\bclass\s+AppDelegate\s*:\s*FlutterAppDelegate[^{]*\{)'
    launch = r'(didFinishLaunchingWithOptions\s+(\w+):[^{]+?\)\s*->\s*Bool\s*\{)'
    register = r'(?m)^([ \t]*)GeneratedPluginRegistrant\.register\(with:\s*(\w+\.pluginRegistry|self)\)[ \t]*$'
    if any(len(re.findall(expr, text)) != 1 for expr in (cls, launch, register)):
        raise ValueError('自定义 AppDelegate 生命周期。按 ios-integration.md 合并 prepare 和 register')
    text = re.sub(cls, rf'\1\n  private let {owner} = {host}()', text)
    text = re.sub(launch, rf'\1\n    {owner}.prepare(\2)', text)
    return re.sub(register, rf'\g<0>\n\1{owner}.register(with: \2)', text)


def clear_retired_privacy_url(data, retired):
    """Clear only the exact literal retired by a reviewed privacy migration."""
    current = plistlib.loads(data)
    value = current.get('PrivacyUrl')
    if not isinstance(value, str) or not value.strip() or value.strip() not in retired:
        return data
    current['PrivacyUrl'] = ''
    if data.startswith(b'bplist'):
        result = plistlib.dumps(current, fmt=plistlib.FMT_BINARY, sort_keys=False)
    else:
        result = re.sub(rb'(<key>\s*PrivacyUrl\s*</key>\s*<string>)[^<]*(</string>)',
                        rb'\1\2', data, count=1)
    if plistlib.loads(result) != current:
        raise ValueError('请手动清理 Info.plist 中的旧隐私协议地址并保留其余字段')
    return result


def plist_defaults(data):
    current = plistlib.loads(data)
    defaults = {
        'NSUserTrackingUsageDescription': 'We use your advertising identifier to measure which app installs and in-app events come from Facebook ads.',
        'FacebookAutoLogAppEventsEnabled': False,
        'FacebookAdvertiserIDCollectionEnabled': False,
        'PrivacyUrl': '',
    }
    missing = {k: v for k, v in defaults.items() if k not in current}
    if not missing:
        return data
    if data.startswith(b'bplist'):
        return plistlib.dumps({**current, **missing}, fmt=plistlib.FMT_BINARY, sort_keys=False)
    # Preserve project comments, ordering and string placeholders.
    subset = plistlib.dumps(missing, sort_keys=False).split(b'<dict>\n', 1)[1].split(b'</dict>')[0]
    if b'\r\n' in data:
        subset = subset.replace(b'\n', b'\r\n')
    pos = data.rfind(b'</dict>')
    if pos == -1:
        raise ValueError('不支持的 Info.plist 格式')
    result = data[:pos] + subset + data[pos:]
    if plistlib.loads(result) != {**current, **missing}:
        raise ValueError('Info.plist 合并验证失败')
    return result


def ios_floor(v):
    return '15.0' if int(v.split('.')[0]) < 15 else v


def pbx_merge(text, has_tests, layout, fb_sdk_version):
    """Attach to the actual targets, not the first Sources/Frameworks in the file."""
    def obj(isa, select=None):
        pattern = (r'(?ms)^\t\t(' + ID + r')(?: /\* [^\n]*? \*/)? = \{\n\t\t\tisa = ' +
                   re.escape(isa) + r';.*?^\t\t\};')
        matches = [m for m in re.finditer(pattern, text) if not select or select(m)]
        if len(matches) != 1:
            raise ValueError(f'无法唯一定位 {isa}，按 ios-integration.md 合并自定义 Xcode 目标')
        return matches[0]

    def target(name):
        return obj('PBXNativeTarget', lambda m: bool(re.search(r'\bname = "?' + name + r'"?;', m[0])))

    def group(name):
        return obj('PBXGroup', lambda m: bool(re.search(r'\bpath = "?' + name + r'"?;', m[0])))

    def phase(name, kind):
        block = target(name)[0]
        return obj('PBX' + kind + 'BuildPhase', lambda m: m[1] in block)

    def ensure_ref(m, prop, ref, label):
        nonlocal text
        body = m[0]
        entry = f'\n\t\t\t\t{ref} /* {label} */,'
        key = f'{prop} = ('
        if key in body:
            if ref in body.split(key, 1)[1].split(');', 1)[0]:
                return
            updated = body.replace(key, key + entry, 1)
        else:
            if prop not in ('packageReferences', 'packageProductDependencies'):
                raise ValueError('缺少 Xcode 列表 ' + prop)
            updated = body[:-2] + f'\t{key}{entry}\n\t\t\t);\n\t\t}};'
        text = text[:m.start()] + updated + text[m.end():]

    def add(kind, label, fields):
        nonlocal text
        uid = hashlib.sha256(('ios-platform:' + kind + ':' + label).encode()).hexdigest()[:24].upper()
        start = f'/* Begin {kind} section */'
        if start not in text:
            anchor = '\n\t};\n\trootObject = '
            if text.count(anchor) != 1:
                raise ValueError('未知 PBXProject 结构')
            text = text.replace(anchor, f'\n{start}\n/* End {kind} section */\n' + anchor)
        line = f'\t\t{uid} /* {label} */ = {{isa = {kind}; {fields} }};'
        if uid in text:
            if not re.search(r'(?m)^\s*' + uid + ' .*? = ', text):
                raise ValueError('Xcode 对象冲突 ' + label)
            return uid
        text = text.replace(start, start + '\n' + line, 1)
        return uid

    def swift_file(name, owner='Runner'):
        existing = re.findall(r'(?m)^\s*(' + ID + r') [^\n]*?isa = PBXFileReference;[^\n]*?path = "?' + re.escape(name) + r'"?;', text)
        if existing:
            if len(existing) != 1 or existing[0] not in group(owner)[0]:
                raise ValueError('同名 Swift 文件需要手动合并 ' + name)
            ref = existing[0]
        else:
            ref = add('PBXFileReference', name, f'lastKnownFileType = sourcecode.swift; path = {name}; sourceTree = "<group>";')
            ensure_ref(group(owner), 'children', ref, name)
        sources = phase(owner, 'Sources')
        linked = re.findall(r'(?m)^\s*(' + ID + r') [^\n]*?isa = PBXBuildFile;[^\n]*?fileRef = ' + ref, text)
        if not any(x in sources[0] for x in linked):
            label = name + ' in Sources'
            item = add('PBXBuildFile', label, f'fileRef = {ref} /* {name} */;')
            ensure_ref(phase(owner, 'Sources'), 'files', item, label)

    for path in layout.swift_sources:
        swift_file(path.rsplit('/', 1)[-1])
    if has_tests:
        swift_file(layout.path(TEST).rsplit('/', 1)[-1], 'RunnerTests')

    version = fb_version(fb_sdk_version)
    requirement = 'requirement = {kind = exactVersion; version = ' + version + '; }'
    if 'facebook-ios-sdk' not in text and not re.search(r'\b(?:FBSDKCoreKit|FacebookCore)\b', text):
        sdk = add('XCRemoteSwiftPackageReference', 'facebook-ios-sdk',
                  'repositoryURL = "https://github.com/meta/facebook-ios-sdk.git"; '
                  + requirement + ';')
        ensure_ref(obj('PBXProject'), 'packageReferences', sdk, 'facebook-ios-sdk')
        product = add('XCSwiftPackageProductDependency', 'FacebookCore',
                      f'package = {sdk} /* facebook-ios-sdk */; productName = FacebookCore;')
        ensure_ref(target('Runner'), 'packageProductDependencies', product, 'FacebookCore')
        lib = add('PBXBuildFile', 'FacebookCore in Frameworks', f'productRef = {product} /* FacebookCore */;')
        ensure_ref(phase('Runner', 'Frameworks'), 'files', lib, 'FacebookCore in Frameworks')
    elif facebook_pin(text) != version:
        req = facebook_requirement(text)
        if not req:
            raise ValueError('无法唯一定位 Facebook SDK 版本约束，请按 --manual native 合并')
        text = text[:req.start()] + requirement + text[req.end():]
    if 'FacebookCore' not in phase('Runner', 'Frameworks')[0] or 'FacebookCore' not in target('Runner')[0]:
        raise ValueError('工程含有其他 Facebook SDK 引用，请合并为单个可用的 FacebookCore 依赖')

    if 'check_platform_resources.py' not in text and 'configure_info_plist.py' not in text:
        hook = r'/bin/sh \"$FLUTTER_ROOT/packages/flutter_tools/bin/xcode_backend.sh\" embed_and_thin'
        if text.count(hook) != 1:
            raise ValueError('请在 Runner 的 Flutter embed_and_thin 前后合并构建检查')
        text = text.replace(hook, r'set -e\n/usr/bin/python3 \"$SRCROOT/Flutter/configure_info_plist.py\"\n'
                            + hook + r'\n/usr/bin/python3 \"$SRCROOT/Flutter/check_platform_resources.py\" \"$TARGET_BUILD_DIR/$WRAPPER_NAME\"')
    if any(text.count(name) != 1 for name in ('check_platform_resources.py', 'configure_info_plist.py')):
        raise ValueError('检查 Runner 的构建脚本是否缺失或重复')
    # Scope the deployment floor to the project defaults and the Runner target.
    for owner in (obj('PBXProject')[0], target('Runner')[0]):
        key = re.search(r'buildConfigurationList = (' + ID + ')', owner)[1]
        configurations = obj('XCConfigurationList', lambda m: m[1] == key)[0]
        for config in re.findall(r'(?m)^\s*(' + ID + r') ', configurations.split('buildConfigurations = (', 1)[1]):
            block = obj('XCBuildConfiguration', lambda m: m[1] == config)
            updated = re.sub(r'(IPHONEOS_DEPLOYMENT_TARGET = )([0-9.]+);',
                             lambda m: m[1] + ios_floor(m[2]) + ';', block[0])
            text = text[:block.start()] + updated + text[block.end():]
    return text
