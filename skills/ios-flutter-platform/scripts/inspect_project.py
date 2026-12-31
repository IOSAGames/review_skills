"""Preflight for a Flutter app (Python 3.10+, standard library)."""
import argparse
import json
import plistlib
import re
import shutil
from pathlib import Path
from xml.parsers.expat import ExpatError

from evc_signing import LEGACY_PUBLISHER, PUBLISHER, SEED
from scan_webviews import files, scan
from project_layout import MANIFEST, architecture_signals, choose_layout
from check_specifications import standard
from project_tools import FILES
from implementation import implementation
from project_design import profile

PROJECT = 'ios/Runner.xcodeproj/project.pbxproj'
DELEGATE = 'ios/Runner/AppDelegate.swift'
PLIST = 'ios/Runner/Info.plist'
CONFIG = 'tool/config.json'
BASELINE = {'flutter': '3.50.2', 'dart': '3.14.2', 'ios': '15.0',
            'dart_eval': '1.0.1', 'FacebookCore': 'latest'}
DEPS = {
    'environment': {'sdk': '^3.14.2', 'flutter': "'>=3.50.2'"},
    'dependencies': {'cryptography': '^2.9.0', 'dart_eval': '1.0.1'},
    'dev_dependencies': {'analyzer': '^14.7.0', 'crypto': '^3.0.8',
                         'pointycastle': '4.0.0', 'propertylistserialization': '^1.5.0',
                         'xml': '^7.2.0', 'flutter_test': '\n    sdk: flutter'},
}


def fb_version(value):
    version = value.strip().removeprefix('v')
    if not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', version):
        raise argparse.ArgumentTypeError('Facebook iOS SDK 版本应为三段数字，格式为 X.Y.Z 或 vX.Y.Z')
    return version


def facebook_requirement(pbx):
    """Find only the official Facebook package, including Xcode's multiline form."""
    packages = re.finditer(r'isa\s*=\s*XCRemoteSwiftPackageReference\s*;(?:[^{}]|\{[^{}]*\})*(?=\})', pbx)
    matches = [p for p in packages if re.search(
        r'repositoryURL\s*=\s*"?https://github\.com/(?:facebook|meta)/facebook-ios-sdk(?:\.git)?/?"?\s*;', p[0], re.I)]
    if len(matches) == 1:
        pkg = matches[0]
        return re.compile(r'requirement\s*=\s*\{([^{}]*)\}').search(pbx, pkg.start(), pkg.end())
    return None


def facebook_pin(pbx):
    req = facebook_requirement(pbx)
    if req and re.search(r'\bkind\s*=\s*exactVersion\s*;', req[1]):
        version = re.search(r'\bversion\s*=\s*"?([0-9]+\.[0-9]+\.[0-9]+)"?\s*;', req[1])
        if version:
            return version[1]
    return None


def read(p):
    return p.read_text(encoding='utf-8-sig')


def privacy_source(plist):
    """Describe the source without printing the actual URL or its query."""
    if not isinstance(plist, dict):
        return 'invalid_plist'
    value = plist.get('PrivacyUrl', '')
    if not isinstance(value, str):
        return 'invalid_type'
    if not value.strip():
        return 'bundled_html'
    return 'build_setting' if '$(' in value or '${' in value else 'configured_url'


def package(root):
    pub = read(root / 'pubspec.yaml')
    match = re.search(r'''(?m)^name:\s*['"]?([a-zA-Z_]\w*)['"]?\s*(?:#.*)?$''', pub)
    if not match or not re.search(r'(?m)^\s+sdk:\s*flutter\b', pub):
        raise ValueError('请选择有 pubspec.yaml 的 Flutter 应用根目录')
    return match[1]


def inspect(root):
    pub = read(root / 'pubspec.yaml')
    html = []
    signals = architecture_signals(root, files(root, html_candidates=html))
    layout = choose_layout(root, package(root), signals)
    info = {'package': package(root), 'baseline': BASELINE, 'flutter_on_path': shutil.which('flutter'),
            'framework': layout.record(), 'manifest_exists': (root / MANIFEST).exists(),
            'architecture_signals': signals,
            'host_profile': profile(files(root, host=True), layout.package),
            'privacy_policy': {'source': 'missing_plist', 'html_candidates': sorted(html)},
            'evc_signing': {'project_seed_present': (root / SEED).is_file(),
                            'publisher_source_present': any((root / p).is_file() for p in (layout.path(PUBLISHER), LEGACY_PUBLISHER))},
            'platforms': [x for x in ['android', 'ios', 'web', 'macos', 'windows', 'linux'] if (root / x).is_dir()],
            'required_missing': [f for f in (PROJECT, DELEGATE, PLIST) if not (root / f).is_file()],
            'version_files': [p for p in ['.fvmrc', '.fvm/fvm_config.json', '.tool-versions', 'mise.toml', '.flutter-version'] if (root / p).is_file()],
            'versions': {}, 'hooks': {}, 'existing_tool_paths': [f for f in FILES if (root / f).exists()],
            'standard': standard(), 'implementation': implementation(
                root, layout, (root / 'ios/RunnerTests').is_dir() and (root / PROJECT).is_file()
                and 'RunnerTests' in read(root / PROJECT))}
    for key in ('sdk', 'flutter', 'dart_eval', 'cryptography', 'analyzer', 'xml', 'facebook_app_events', 'flutter_facebook_auth'):
        found = re.search(r'(?m)^  '+key+r''':[ \t]*['"]?([~^><= \d.*]+)''', pub)
        if found:
            info['versions'][key] = found[1].strip()
    cfg = root / '.dart_tool/package_config.json'
    if cfg.exists():
        data = json.loads(read(cfg))
        info['resolved'] = {k: data.get(k) for k in ('flutterRoot', 'flutterVersion', 'generatorVersion')}
    if (root / PLIST).is_file():
        try:
            info['privacy_policy']['source'] = privacy_source(plistlib.loads((root / PLIST).read_bytes()))
        except (plistlib.InvalidFileException, ExpatError, ValueError):
            info['privacy_policy']['source'] = 'invalid_plist'
    if (root / PROJECT).exists():
        pbx = read(root / PROJECT)
        info['iOS_targets'] = sorted(set(re.findall(r'IPHONEOS_DEPLOYMENT_TARGET = ([\d.]+);', pbx)))
        info['facebook_spm'] = 'facebook-ios-sdk' in pbx
        info['facebook_sdk_version'] = facebook_pin(pbx)
    probes = {'entry': r'\b(?:main|runApp|runZonedGuarded)\s*\(',
              'routing': r'\b(?:MaterialApp|CupertinoApp|GoRouter|GetMaterialApp|WidgetsApp|ProviderScope|MultiProvider)\b',
              'startup': r'(?i)splash|bootstrap|initializeHostBusiness|PlatformManager|PlatformStartup',
              'music': r'(?i)flame_audio|audioplayers|just_audio|AudioPlayer|musicService|backgroundMusic|playBgm',
              'native': r'FlutterAppDelegate|GeneratedPluginRegistrant\.register|FlutterSceneDelegate|FacebookCore|FBSDK|ios_flutter/host'}
    if not layout.designed:
        probes['startup'] += '|' + re.escape(layout.symbol('PlatformStartup')) + '|' + re.escape(layout.symbol('PlatformManager'))
        probes['music'] += '|' + re.escape(layout.symbol('MusicService'))
        probes['native'] += '|' + re.escape(layout.symbol('IOSPlatformHost'))
    probes['native'] += '|' + re.escape(layout.channel)
    for file, data in files(root):
        for name, regex in probes.items():
            hits = [n for n, line in enumerate(data.splitlines(), 1) if re.search(regex, line)]
            if hits:
                info['hooks'].setdefault(name, {})[file] = hits
    info['webview_signals'] = scan(root)
    return info


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    try:
        print(json.dumps(inspect(parser.parse_args().root.resolve()), indent=2, ensure_ascii=False))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
