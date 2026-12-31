"""Find boundary violations without disclosing URLs, JavaScript or credentials.

This is a source inventory, not proof of runtime ownership. The signed-module
tests and the Runner checks exercise the actual dispatch path.
"""
import os
import re
from pathlib import Path

# Preserve strings (including JS literals) and line numbers while dropping comments.
_TOKENS = re.compile(
    r"""('{3}.*?'{3}|"{3}.*?"{3}|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*")|//[^\n]*|/\*.*?\*/""",
    re.S,
)
_DIRECTIVE = re.compile(r"""(?m)(?:^|(?<=;))\s*(?:part|import|export)\s+['"]([^'"\n]+\.dart)['"]""")
_BRIDGE = r"""window\s*(?:\.\s*iosapp\b|\[\s*['"]iosapp['"]\s*\])"""
_ENDPOINT = r"""(?:/platform/config\b|['"]ios-platform-api-v2['"])"""
_EVENT = r"""['"]fb_mobile_(?:complete_registration|add_to_cart|add_to_wishlist)['"]"""
# Generic SDK calls, channel names, WKUserScript(source: script, ...) and
# the EVC download GET are valid host code. Flag business-specific literals.
_HOST = (
    ('OWN-02', '配置接口或 v2 业务协议', _ENDPOINT),
    ('OWN-02', '远端凭据解析', r"""\[\s*['"]platform_(?:id|token)['"]\s*\]"""),
    ('OWN-02', '宿主接口日志', r'Config request body|Decrypted config response body'),
    ('OWN-03', '平台脚本正文', _BRIDGE + r"""|messageHandlers\s*\.\s*iosapp\s*\.\s*postMessage"""),
    ('OWN-04', '平台事件名映射', _EVENT),
    ('OWN-04', '网页动作处理', r"""(?:case\s+|==\s*)['"](?:addtocart|completeregistration|addtowishlist|purchased|openWindow)['"]"""),
    ('OWN-04', '网页动作映射表', r"""['"](?:addtocart|completeregistration|addtowishlist|purchased)['"]\s*:"""),
)
_REVIEW = (
    ('OWN-02', '确认请求不是平台业务接口',
     r'\b(?:postUrl|post|putUrl|patchUrl|deleteUrl|dataTask|uploadTask)\s*\(|\bURLSession\b'),
    ('OWN-03', '检查注入脚本来源和拼接',
     r"""WKUserScript\s*\(\s*source:\s*(?:#?["']|\w+\s*\+)|\bevaluateJavaScript\s*\("""),
    ('OWN-04', '确认固定埋点属于原 App',
     r"""\.log(?:Event|Purchase)\s*\(\s*(?:['"]|(?:name|amount)\s*:\s*['"0-9]|\.\w+)|\bAppEvents\.Name\(\s*rawValue:\s*["']"""),
)
_EMPTY = (
    ('OWN-05', '空模块含业务调用或网络、文件操作',
     r'\b(?:HttpClient|Socket|File|Directory|requestTrackingAuthorization|initializeFacebook|'
     r'registerPostMessage|presentWebPage|pauseHostMusic|resumeHostMusic|logEvent|logPurchase)\b'),
)
_HOT = (
    ('OWN-02', '业务请求', r'\b(?:postUrl|post|openUrl|send|request|POST)\b'),
    ('OWN-03', '平台页展示', r'\bpresentWebPage\b'),
    ('OWN-03', '平台消息注册', r'\bregisterPostMessage\b'),
    ('OWN-03', '平台注入脚本', _BRIDGE),
    ('OWN-03', '网页消息入口', r'\bpostMessage\b'),
    ('OWN-04', 'ATT 请求', r'\brequestTrackingAuthorization\b'),
    ('OWN-04', 'Facebook 初始化', r'\binitializeFacebook\b'),
    ('OWN-04', '事件命令', r'\blogEvent\b'),
    ('OWN-04', '购买命令', r'\blogPurchase\b'),
)


def code(path):
    text = path.read_text(encoding='utf-8-sig', errors='replace')
    return _TOKENS.sub(lambda m: m[1] if m[1] else '\n' * m[0].count('\n'), text)


def module_sources(root, layout, kind):
    """Follow module-local libraries and parts. Ignore unused files and tests."""
    folder = root / layout.modules[kind]
    package = 'package:' + layout.module + '/'
    pending = [folder / 'main.dart']
    found = {}
    while pending:
        path = pending.pop()
        if path in found:
            continue
        if not path.is_relative_to(folder) or path.resolve() != path:
            raise ValueError('模块不能通过链接或外部路径加载项目源码')
        if not path.is_file():
            continue
        body = found[path] = code(path)
        for uri in _DIRECTIVE.findall(body):
            if uri.startswith(package):
                target = folder / uri[len(package):]
            elif ':' not in uri:
                target = path.parent / uri
            else:
                continue
            pending.append(Path(os.path.normpath(target)))
    return found


def inventory(root, layout, roles):
    issues, review = [], []
    hot = module_sources(root, layout, 'hot')
    empty = module_sources(root, layout, 'app')
    if hot:
        body = '\n'.join(hot.values())
        for rule, label, pattern in _HOT:
            if not re.search(pattern, body):
                issues.append(f"{rule} 请核对业务 EVC 入口可达源码中的{label} {roles['hot']}")

    def inspect(path, body, rules, output):
        rel = path.relative_to(root).as_posix()
        for rule, label, pattern in rules:
            hit = re.search(pattern, body, re.I)
            if hit:
                line = body.count('\n', 0, hit.start()) + 1
                output.append(f'{rule} {rel}:{line} {label}')

    for path, body in empty.items():
        inspect(path, body, _EMPTY + _HOST, issues)
    owned = set(roles.values())
    for folder in ('lib', 'ios/Runner', 'assets'):
        for path in sorted((root / folder).rglob('*')):
            if path.suffix.lower() not in {'.dart', '.swift', '.m', '.mm', '.js', '.html'}:
                continue
            if not path.is_file() or path.resolve() != path:
                continue
            rel = path.relative_to(root).as_posix()
            if path.name.startswith('GeneratedPluginRegistrant') or rel.endswith(('.g.dart', '.freezed.dart')):
                continue
            platform = rel in owned or (not layout.designed and rel.startswith(layout.root))
            body = code(path)
            inspect(path, body, _HOST, issues if platform else review)
            if platform:
                inspect(path, body, _REVIEW, review)
    return {'hot_sources': sorted(p.relative_to(root).as_posix() for p in hot),
            'empty_sources': sorted(p.relative_to(root).as_posix() for p in empty),
            'issues': issues, 'review': review}
