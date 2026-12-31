"""Inventory first-party web entry points. Do not emit URLs or source text."""
import argparse
import json
import os
import re
from pathlib import Path

from project_layout import BROWSER, CHANNEL, saved_layout

IGNORE = {'.git', '.dart_tool', '.symlinks', '.plugin_symlinks', '.pub-cache',
          'Pods', 'Carthage', 'DerivedData', 'build', 'vendor', 'third_party',
          'ephemeral', 'node_modules', 'generated', 'Generated', 'coverage',
          'platform_app', 'platform_hot', 'example', '.build'}
PLUGINS = ('webview_flutter', 'flutter_inappwebview', 'url_launcher',
           'flutter_webview_plugin', 'webview_flutter_wkwebview',
           'webview_flutter_android', 'webview_cookie_manager')
PRIVACY = re.compile(r'privacy|隐私|隱私', re.I)
RULES = [
    ('host', r'\bWebViewService\s*\.\s*open\s*\(|\bpresentHostWebPage\b|\b(?:present|open)PrivacyPolicy\b'),
    ('external', r'\b(?:externalApplication|externalNonBrowserApplication|openURL|UIApplication\.shared\.open)\b'),
    ('special', r'addJavaScriptChannel|addJavaScriptHandler|JavascriptChannel|evaluateJavascript|runJavaScript|onWebViewCreated|shouldOverrideUrlLoading|setNavigationDelegate|onNavigationRequest|WKScriptMessageHandler|NavigationDelegate|CookieManager|loadHtmlString|loadFlutterAsset|loadFile\s*\(|ASWebAuthenticationSession|(?:request|initial|http)Headers|httpMethod|URLRequestMethod\.POST'),
    ('in_app', r'LaunchMode\.(?:inAppBrowserView|inAppWebView)|forceWebView\s*:\s*true|forceSafariVC\s*:\s*true'),
    ('native', r'\b(?:WKWebView|SFSafariViewController|UIWebView|WKNavigationDelegate|WKWebViewConfiguration)\b'),
    ('browser', r'WebView|Web_View|InAppBrowser|BrowserPage|BrowserScreen|openBrowser|WebPage|loadRequest|launchUrl(?:String)?\s*\(|\blaunch\s*\(|\bopenURL\s*\(|url_launcher'),
    ('entry', r'privacy|terms(?:Of(?:Use|Service))?|agreement|help(?:Center)?|aboutUs|faq|policyUrl|supportUrl|https?://|隐私|协议|帮助|关于我们|常见问题|活动页'),
]
PATTERNS = [(label, re.compile(p, re.I)) for label, p in RULES]
# Only an entire await statement with an unused result is eligible for this helper.
LAUNCH = re.compile(
    r"(?m)^(?P<indent>[ \t]*)await\s+launchUrl\(\s*"
    r"(?P<uri>[a-zA-Z_]\w*(?:\.\w+)*|Uri\.parse\(\s*(?:[a-zA-Z_]\w*(?:\.\w+)*|'https?://[^'\n\\]*'|\"https?://[^\"\n\\]*\")\s*\))"
    r"\s*,\s*mode\s*:\s*LaunchMode\.(?:inAppWebView|inAppBrowserView)\s*,?\s*\)\s*;[ \t]*$"
)


# A named URL is extractable on a simple standalone full-screen route.
# The caller must still verify the destination and dismissal semantics.
ROUTE = re.compile(
    r"(?m)^(?P<indent>[ \t]*)await\s+Navigator(?:\.of\(\s*\w+\s*\))?\.push(?:<void>)?\(\s*"
    r"(?:\w+\s*,\s*)?(?:Material|Cupertino)PageRoute(?:<void>)?\(\s*builder\s*:\s*"
    r"\(\s*\w+\s*\)\s*=>\s*(?:const\s+)?\w+\(\s*url\s*:\s*"
    r"(?P<uri>\w+(?:\.\w+)*|'https?://[^'\n\\]*'|\"https?://[^\"\n\\]*\")"
    r"\s*,?\s*\)\s*,?\s*\)\s*,?\s*\)\s*;[ \t]*$"
)


def candidates(data):
    return {data.count('\n', 0, m.start()) + 1: m
            for pattern in (LAUNCH, ROUTE) for m in pattern.finditer(data)}


def files(root, include_tests=False, host=False, html_candidates=None):
    layout = saved_layout(root)
    # 4.x may share AppDelegate, main.dart and other preexisting service files.
    # Do not hide ordinary business URLs by dropping an entire directory or file.
    owned = set(layout.swift_sources) if layout and not layout.designed and not host else set()
    skip = set() if host or (layout and layout.designed) else {root / 'lib/ios_platform'}
    if layout:
        if not layout.designed and not host:
            skip.add(root / layout.root)
        skip.update(root / directory for directory in layout.modules.values())
    for base, dirs, names in os.walk(root, followlinks=False):
        directory = Path(base)
        dirs[:] = sorted(d for d in dirs if d not in IGNORE and not d.startswith('.')
                         and (include_tests or d not in {'test', 'integration_test', 'RunnerTests'})
                         and not (directory / d).is_symlink()
                         and directory / d not in skip
                         and (directory / d).resolve().is_relative_to(root))
        for name in sorted(names):
            path = directory / name
            if path.relative_to(root).as_posix() in owned:
                continue
            if path.is_symlink() or name.startswith('GeneratedPluginRegistrant'):
                continue
            if html_candidates is not None and path.suffix.lower() in {'.html', '.htm'}:
                html_candidates.append(path.relative_to(root).as_posix())
                continue
            if name != 'pubspec.yaml' and path.suffix not in {'.dart', '.swift', '.m', '.mm', '.h'}:
                continue
            if name.endswith(('.g.dart', '.freezed.dart', '.mocks.dart', '.gr.dart', '.gen.dart')):
                continue
            if path.suffix in {'.swift', '.m', '.mm', '.h'} and 'ios' not in path.relative_to(root).parts:
                continue
            data = path.read_text(encoding='utf-8-sig', errors='replace')
            if 'GENERATED CODE - DO NOT MODIFY' in data[:512]:
                continue
            if path.relative_to(root).as_posix() in {'ios/Runner/IOSPlatformHost.swift', 'ios/Runner/WebViewController.swift'} and (
                    'class IOSPlatformHost:' in data or 'class PlatformWebWindow' in data):
                continue
            yield path.relative_to(root).as_posix(), data


def scan(root):
    layout = saved_layout(root)
    browser = re.escape((layout and layout.symbol('WebViewService')) or 'WebViewService')
    hits = []
    for file, data in files(root):
        simple = candidates(data)
        lines = data.splitlines()
        for number, line in enumerate(lines, 1):
            if line.lstrip().startswith(('//', '*', '/*', '#')):
                continue
            if file.endswith('pubspec.yaml'):
                tags = ['dependency:' + p for p in PLUGINS if re.match(r'^\s*' + p + r'\s*:', line)]
            else:
                tags = [label for label, pattern in PATTERNS if pattern.search(line)]
                if PRIVACY.search(simple[number][0] if number in simple else line):
                    tags.append('privacy')
                if 'host' not in tags and re.search(r'\b' + browser + r'\s*\.\s*open\s*\(', line):
                    tags.append('host')
                if number in simple:
                    tags.append('await_candidate')
                    if simple[number].re is ROUTE:
                        tags.append('route')
            if 'await_candidate' in tags and re.search(
                    r'ios_platform_browser\.' + browser + r'\.open\([^;]*;\s*\}\s*else\s*\{\s*$',
                    '\n'.join(lines[max(0, number - 15):number - 1])):
                tags.remove('await_candidate')
                tags.append('other_platform_fallback')
            if tags:
                hits.append({'file': file, 'line': number, 'signals': tags})
    return hits


def privacy_literals(data, lines):
    """Return only complete URL literals in the selected calls, never guessed variable values."""
    matches = candidates(data)
    literals = set()
    for number in lines:
        arg = matches[number]['uri']
        if arg.startswith('Uri.parse('):
            arg = arg[len('Uri.parse('):-1].strip()
        if arg.startswith(("'", '"')) and '$' not in arg:
            literals.add(arg[1:-1].strip())
    return literals


def migrate_entries(data, lines, layout, privacy_lines=()):
    """Rewrite only reviewed standalone async statements."""
    browser = layout.symbol('WebViewService')
    if not browser:
        raise ValueError('请按项目已有网页接口直接迁移，行号自动替换仅用于静态 open 接口')
    package = layout.package
    if not re.search(r'(?m)^import ', data):
        raise ValueError('无直接 import，请在库级别适配')
    if re.search(r'(?m)^\s*part of\b', data):
        raise ValueError('part 文件请通过所属 library 合并导入')
    matches = candidates(data)
    for n in sorted(lines, reverse=True):
        if n not in matches:
            raise ValueError(f'第 {n} 行不再匹配单独的 await 调用，请重新扫描')
        m = matches[n]
        if n not in privacy_lines and PRIVACY.search(m[0]):
            raise ValueError(f'第 {n} 行疑似隐私协议，请核实后用 --migrate-privacy 或按实际用途手动改造')
        if m.re is LAUNCH and not re.search(r"(?m)^import\s+['\"]package:url_launcher/url_launcher.dart['\"]", data):
            raise ValueError('合并自定义导入时请按 webview-migration.md 改造')
        before = data[:m.start()]
        if re.search(r'else\s*\{\s*(?://[^\n]*)?\s*$', before) and f'ios_platform_browser.{browser}.open' in before[-500:]:
            raise ValueError('该行是已改造入口的其他平台分支')
        indent = m['indent']
        if n in privacy_lines:
            # The privacy service owns platform selection. Never copy the old URL into an else branch.
            replacement = f'{indent}await ios_platform_browser.{browser}.openPrivacyPolicy();'
            data = before + replacement + data[m.end():]
            continue
        uri = m['uri'] + ('.toString()' if m.re is LAUNCH else '')
        replacement = '\n'.join(indent + part for part in [
            'if (ios_platform_runner.isIosRunner) {',
            f'  await ios_platform_browser.{browser}.open(',
            f'    url: {uri},',
            '    showCloseButton: true,',
            '  );',
            '} else {',
            '  ' + m[0].lstrip().replace('\n', '\n  '),
            '}',
        ])
        data = before + replacement + data[m.end():]
    imports = [(BROWSER, 'ios_platform_browser')]
    if set(lines).difference(privacy_lines):
        imports.append((CHANNEL, 'ios_platform_runner'))
    for file, alias in imports:
        target = package + '/' + layout.path(file).removeprefix('lib/')
        statement = f"import 'package:{target}' as {alias};"
        if not re.search(r"import\s+['\"]package:" + re.escape(target) + r"['\"]\s+as\s+" + alias + ';', data):
            if re.search(r'\bas\s+' + alias + r'\b', data):
                raise ValueError(f'导入别名冲突 {alias}')
            data = re.sub(r'(?m)^import ', statement + '\nimport ', data, count=1)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    if not (root / 'pubspec.yaml').is_file():
        parser.error('需要 Flutter 项目根目录')
    hits = scan(root)
    if args.json:
        print(json.dumps(hits, ensure_ascii=False, indent=2))
    else:
        for item in hits:
            print(f"{item['file']}:{item['line']}  {', '.join(item['signals'])}")
        print(f'扫描命中 {len(hits)} 行。需沿路由与调用方确认实际入口，行数不等于页面数。')


if __name__ == '__main__':
    main()
