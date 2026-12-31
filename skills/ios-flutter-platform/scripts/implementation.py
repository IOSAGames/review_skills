"""Inspect actual host responsibilities. File presence is only a linking prerequisite."""
import json
import re
import project_design as design
from ownership import inventory
from project_layout import DART_ROLES, TEST, MANIFEST, CONTRACT, PUBLISHER

PROMPT = re.compile(r'showDownloadRetry|dismissDownloadRetry|_waitingForRetry|'
                    r'downloadRetry\.presentIfNeeded|\bDownloadRetryPrompt\b')


def source(root, path):
    p = root / path
    if p.resolve() != p:
        raise ValueError('职责文件不能经过链接 ' + path)
    return p.read_text(encoding='utf-8-sig') if p.is_file() else ''


def targets(layout, has_tests):
    paths = {key: layout.path(src) for src, key in DART_ROLES.items()}
    if layout.designed:
        for role in design.DART + design.HOT:
            for index, path in enumerate(design.role_paths(layout.bindings, role)):
                paths[role if not index else f'{role}.{index}'] = path
    paths.update({f'native.{n}': p for n, p in enumerate(layout.swift_sources)})
    paths.update({k: folder + '/main.dart' for k, folder in layout.modules.items()})
    if has_tests:
        if not layout.path(TEST):
            raise ValueError('请在项目设计中定位已有 RunnerTests 目标的 nativeTests')
        paths['nativeTests'] = layout.path(TEST)
    return paths


def implementation(root, layout, has_tests):
    if layout.pending:
        return {'mode': 'design_required', 'roles': {}, 'missing': [], 'issues': [],
                'design_requirements': design.requirements(layout.modules['hot'], has_tests)}
    paths = targets(layout, has_tests)
    fixed = {layout.path(PUBLISHER), layout.path(CONTRACT)}
    if layout.designed and not layout.adopted and any(
            p.lower().startswith(layout.root.lower()) for p in paths.values()):
        raise ValueError('4.0 编译常量目录不能放置运行时实现')
    if {p.lower() for p in fixed}.intersection(p.lower() for p in paths.values()):
        raise ValueError('协议常量和公钥文件不能充当项目实现')
    tests = layout.record()['testRoot']
    base = root / tests
    if base.resolve() != base:
        raise ValueError('测试路径不能经过链接')
    bodies = {p: source(root, p) for p in dict.fromkeys(paths.values())}
    missing = [p for p, t in bodies.items() if not t.strip()]
    if not any(p.is_file() and p.resolve() == p and p.stat().st_size
               for p in base.rglob('*_test.dart')):
        missing.append(tests + '/**/*_test.dart')
    issues = []
    for kind in layout.modules:
        path = paths[kind]
        if bodies[path] and not re.search(r'\binitialization\s*\(', bodies[path]):
            issues.append('缺少 EVC 入口 ' + path)
    # Search the whole application including split helpers, not just the registered files.
    retired = None
    if layout.is_v2 and layout.retired_prompt and (root / MANIFEST).is_file():
        if layout.retired_prompt in json.loads(source(root, MANIFEST))['nativeSources']:
            retired = layout.retired_prompt
    for folder, ext in [('lib', '*.dart'), ('ios/Runner', '*.swift')]:
        for p in (root / folder).rglob(ext):
            rel = p.relative_to(root).as_posix()
            if p.resolve() != p or not p.is_file() or rel == retired:
                continue
            body = p.read_text(encoding='utf-8-sig', errors='replace')
            body = re.sub(r'(?m)^\s*//[^\n]*', '', body)
            if PROMPT.search(body) or layout.title + 'DownloadPrompt' in body:
                issues.append('移除旧下载提示及手动重试 ' + rel)
    ownership = inventory(root, layout, paths)
    issues.extend(ownership['issues'])
    architecture = design.audit(root, layout, bodies, ownership['hot_sources'])
    issues.extend(architecture['issues'])
    return {'roles': paths, 'testRoot': tests, 'missing': missing,
            'issues': issues, 'ownership': ownership, 'architecture': architecture}
