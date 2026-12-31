"""Project-local evidence for 4.x. No templates, project history or network access."""
import os
import re
from collections import Counter, defaultdict, deque
from pathlib import Path

from ownership import _TOKENS

DART = ('startupEntry', 'hostReady', 'runtimeModule', 'transport', 'downloadLifecycle',
        'runtime', 'release', 'hostChannel', 'webViewService', 'playback')
SWIFT = ('nativeBridge', 'window', 'facebook')
HOT = ('request', 'address', 'script', 'events')
ROLE_GROUPS = {'dart': DART, 'swift': SWIFT, 'hot': HOT}
IDENT = r'[A-Za-z_]\w*'
LIBRARY = r'lib/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+\.dart'
NATIVE_TEST = r'ios/RunnerTests/[A-Za-z_]\w*\.swift'
ENTRY = re.compile(r'\bmain\s*\([^;{}]*\)\s*(?:async\s*)?(?:=>|\{)')
DIRECTIVE = re.compile(r"""(?m)(?:^|(?<=;))\s*(?:part(?!\s+of)|import|export)\s+((?:['"][^'"\n]+['"]|[^;'"{}])+);""")
SIGNALS = {
    'entry': r'\b(?:main|runApp|runZonedGuarded|ensureInitialized)\s*\(',
    'start': r'\b(?:initState|addPostFrameCallback|deferFirstFrame|allowFirstFrame|FutureBuilder|onReady|onInit|onLoad|wait)\b',
    'state': r'\b(?:State|StatefulWidget|ChangeNotifier|ValueNotifier|Bloc|Cubit|ProviderScope|GetxController|Notifier|ConsumerState|GameWidget)\b',
    'navigation': r'\b(?:MaterialApp|CupertinoApp|GoRouter|Navigator|GetMaterialApp|WidgetsApp|initialRoute|onGenerateRoute)\b',
    'lifecycle': r'\b(?:WidgetsBindingObserver|AppLifecycleListener|didChangeAppLifecycleState|dispose|onClose|cancel|onRemove)\b',
    'loading': r'\b\w*(?:splash|bootstrap|preload|loadGame|loadSave|restoreState|loading)\w*\b',
    'network': r'\b(?:HttpClient|Client|Dio|RetryClient|CancelToken|BaseClient)\b',
    'audio': r'\b\w*(?:Audio|Music|Sounds|Bgm)\w*\b',
    'native': r'\b(?:MethodChannel|FlutterMethodChannel|FlutterAppDelegate|FlutterSceneDelegate|GeneratedPluginRegistrant|didInitializeImplicitFlutterEngine|UIWindowScene|WKWebView|AppEvents)\b',
}
PROBES = {key: re.compile(pattern, re.I) for key, pattern in SIGNALS.items()}


def requirements(hot, tests):
    return {'entrypoints': 'lib/*.dart', 'hostAnchors': 'lib/…dart#identifier',
            'roles': ROLE_GROUPS, 'hotRoot': hot, 'testRoot': 'test/…',
            'nativeTestsRequired': tests, 'optional': ['browserClass']}


def validate(values, hot):
    required = {'entrypoints', 'hostAnchors', 'roles', 'testRoot'}
    if not isinstance(values, dict) or not required <= values.keys() or (
            values.keys() - required - {'browserClass', 'nativeTests'}):
        raise ValueError('4.0 需要完整的项目设计，请查看 design_requirements 与 project-adaptation.md')

    def check(value, pattern, key):
        if not isinstance(value, str) or not re.fullmatch(pattern, value, re.ASCII):
            raise ValueError('无效的项目路径或标识符 ' + key)

    def refs(items, pattern, key):
        if not isinstance(items, list) or not items:
            raise ValueError('请为实际职责提供非空数组 ' + key)
        for item in items:
            check(item, pattern, key)
        if len(items) != len(set(items)):
            raise ValueError('重复的职责定位 ' + key)

    refs(values['entrypoints'], LIBRARY, 'entrypoints')
    refs(values['hostAnchors'], LIBRARY + '#' + IDENT, 'hostAnchors')
    if not any(ref.split('#')[1] not in ('main', 'runApp', 'ensureInitialized') for ref in values['hostAnchors']):
        raise ValueError('F01 请定位宿主已有业务组件、加载步骤或服务')
    check(values['testRoot'], r'test(?:/[a-zA-Z0-9_-]+)*', 'testRoot')
    if 'nativeTests' in values:
        check(values['nativeTests'], NATIVE_TEST, 'nativeTests')
    if 'browserClass' in values:
        check(values['browserClass'], IDENT, 'browserClass')
    roles = values['roles']
    if not isinstance(roles, dict) or set(roles) != set(DART + SWIFT + HOT):
        raise ValueError('请逐项定位 Dart、Runner 和业务 EVC 的职责 ' + ', '.join(DART + SWIFT + HOT))
    for name, items in roles.items():
        path = (LIBRARY if name in DART else r'ios/Runner/[A-Za-z_]\w*\.swift' if name in SWIFT
                else re.escape(hot) + r'/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+\.dart')
        refs(items, path + '#' + IDENT, name)
    for group in (DART, HOT):
        if len({ref for role in group for ref in roles[role]}) == 1:
            raise ValueError('请提供具体的职责定位，不能把全部职责指向同一标识符')
    paths = [p for name in SWIFT for p in role_paths(values, name)]
    if len(set(paths)) != len({p.casefold() for p in paths}):
        raise ValueError('Swift 路径大小写冲突')


def role_paths(design, key):
    return list(dict.fromkeys(ref.split('#')[0] for ref in design['roles'][key]))


def stripped(text, strings=False):
    def clean(m):
        if strings and m[1]:
            return m[0]
        return re.sub(r'[^\n]', ' ', m[0])
    return _TOKENS.sub(clean, text)


def dependencies(path, source, package, folder='lib'):
    prefix = 'package:' + package + '/'
    text = stripped(source, strings=True)
    masked = stripped(source)
    for directive in DIRECTIVE.finditer(text):
        if not masked[directive.start():directive.end()].strip():
            continue
        for uri in re.findall(r"""['"]([^'"]+\.dart)['"]""", directive[1]):
            if uri.startswith(prefix):
                target = Path(folder) / uri[len(prefix):]
            elif ':' not in uri and not uri.startswith('/'):
                target = Path(path).parent / uri
            else:
                continue
            target = Path(os.path.normpath(target)).as_posix()
            if target.startswith(folder + '/'):
                yield target


def graph(sources, package):
    nodes, edges = {}, {}
    for path, raw in sources:
        if not (path.startswith('lib/') and path.endswith('.dart') or
                path.startswith('ios/Runner/') and path.endswith('.swift')):
            continue
        nodes[path] = stripped(raw)
        if path.endswith('.dart'):
            edges[path] = sorted(set(dependencies(path, raw, package)))
    return nodes, edges


def reachable(edges, starts):
    parent = dict.fromkeys(starts)
    queue = deque(starts)
    while queue:
        node = queue.popleft()
        for child in edges.get(node, ()):
            if child not in parent:
                parent[child] = node
                queue.append(child)
    return parent


def trace(parent, path):
    chain = []
    while path in parent:
        chain.append(path)
        path = parent[path]
    return chain[::-1]


def profile(sources, package):
    """Only report project-relative locations. Never return source or literal values."""
    nodes, edges = graph(sources, package)
    starts = sorted(p for p in edges if ENTRY.search(nodes[p]))
    parent = reachable(edges, starts)
    hooks = {}
    for path, body in nodes.items():
        signals = {}
        for key, probe in PROBES.items():
            match = probe.search(body)
            if match:
                signals[key] = body.count('\n', 0, match.start()) + 1
        if signals:
            hooks[path] = {'first_lines': signals, 'import_path': trace(parent, path)}
    return {'entrypoints': starts, 'reachable_files': len(set(edges) & parent.keys()),
            'candidates': hooks, 'evidence': 'imports_and_identifiers_only'}


def sources(root):
    for path in sorted((root / 'lib').rglob('*.dart')):
        if path.is_file() and path.resolve() == path:
            yield path.relative_to(root).as_posix(), path.read_text(encoding='utf-8-sig', errors='replace')


def line_of(body, symbol):
    match = re.search(r'\b' + re.escape(symbol) + r'\b', body)
    return body.count('\n', 0, match.start()) + 1 if match else None


def host_context(root, layout):
    design = layout.bindings
    nodes, edges = graph(sources(root), layout.package)
    for path in design['entrypoints']:
        if not ENTRY.search(nodes.get(path, '')):
            raise ValueError('F01 请确认实际宿主 main 入口 ' + path)
    parent = reachable(edges, design['entrypoints'])
    anchors = {}
    for ref in design['hostAnchors']:
        path, symbol = ref.split('#')
        line = line_of(nodes.get(path, ''), symbol)
        if path not in parent or not line:
            raise ValueError('F01 宿主依据必须从实际入口可达且存在 ' + ref)
        anchors[ref] = {'line': line, 'import_path': trace(parent, path)}
    return nodes, edges, parent, anchors


def audit(root, layout, bodies, hot_sources):
    """Recompute evidence at each check. Import reachability is not a proof of a call."""
    if not layout.designed:
        return {'mode': 'compatibility', 'review': ['既有布局按实际调用关系复核，未进行 4.0 重新设计'], 'issues': []}
    design = layout.bindings
    nodes, edges, parent, anchors = host_context(root, layout)
    issues, review = [], []
    locations, groups = {}, defaultdict(set)
    for role, refs in design['roles'].items():
        for ref in refs:
            path, symbol = ref.split('#')
            groups[path].add(role)
            if path not in nodes:
                nodes[path] = stripped(bodies.get(path, ''))
            line = line_of(nodes[path], symbol)
            if not line:
                issues.append('职责定位不存在 ' + role + ' ' + ref)
            elif role in DART and path not in parent:
                issues.append('F03 宿主入口未引用 ' + ref)
            elif role in HOT and path not in hot_sources:
                issues.append('F06 业务模块入口未引用 ' + ref)
            locations[ref] = line
    for entry in design['entrypoints']:
        if not set(role_paths(design, 'startupEntry')).intersection(reachable(edges, [entry])):
            issues.append('F03 入口未接入启动流程 ' + entry)
    if 'browserClass' in design:
        browser = role_paths(design, 'webViewService')[0]
        if not line_of(nodes[browser], design['browserClass']):
            issues.append('网页迁移类型与实际服务不一致 ' + browser)
    for path in hot_sources:
        key = root / path
        raw = bodies[path] if path in bodies else key.read_text(encoding='utf-8-sig')
        edges[path] = sorted(set(dependencies(path, raw, layout.module, layout.modules['hot'])))
    hot_parent = reachable(edges, [layout.modules['hot'] + '/main.dart'])
    # Describe the implementation without comparing it to any other application.
    topology = []
    for path, names in sorted(groups.items()):
        facts = Counter(re.findall(r'\b(?:for|while|switch|catch|finally|await|yield|Stream|Completer|Future|Timer|State|ChangeNotifier|actor|extension|protocol|deinit)\b', nodes[path]))
        topology.append({'file': path, 'roles': sorted(names), 'control_signals': facts,
                         'imports': sorted(set(edges.get(path, ())) & groups.keys()),
                         'import_path': trace(hot_parent if path in hot_sources else parent, path)})
    def same(a, b):
        return set(role_paths(design, a)) == set(role_paths(design, b))
    startup = '\n'.join(nodes[p] for p in role_paths(design, 'startupEntry'))
    jobs = '\n'.join(nodes[p] for p in role_paths(design, 'runtimeModule'))
    # The roles of a stock 3.x gate and coordinator remain identifiable after
    # renaming. Check multiple independent signals, never one common idiom.
    gate = all(re.search(pat, startup) for pat in (
        r'extends\s+StatefulWidget\b', r'\baddPostFrameCallback\b',
        r'\bwidget\.\w+\?\.call\s*\(', r'\bwidget\.\w+\s*:\s*widget\.\w+'))
    central = all(re.search(pat, jobs) for pat in (
        r'\?\?=\s*\w+\(', r'\bfor\s*\(', r'\bHttpClient\s*\(', r'\bfinally\s*\{'))
    if gate and central and same('runtimeModule', 'transport') and not same('startupEntry', 'runtimeModule'):
        issues.append('F07 启动包装及下载编排仍沿用旧组合，请按宿主的状态、资源所有权和失败路径重新设计')
    native = '\n'.join(nodes[p] for p in layout.swift_sources)
    if not (re.search(r'\bFlutterMethodChannel\b', native) and
            re.search(r'\b(?:setMethodCallHandler|addMethodCallDelegate)\b', native)):
        issues.append('F05 原生映射应包含实际的 Flutter 通道创建和消息注册位置')
    if not re.search(r'\b(?:AppDelegate|FlutterPlugin|SceneDelegate)\b', native):
        review.append('F05 追踪原生桥接对象的实例化、注册和释放，核对实际 AppDelegate 或引擎入口')
    if not set(p.split('#')[0] for p in anchors).intersection(groups):
        review.append('F01 核实宿主原有调用如何触发和持有独立实现')
    if same('runtimeModule', 'transport') and not same('transport', 'downloadLifecycle'):
        review.append('F04 检查下载的取消、时钟和会话是否有一致的释放路径')
    if same('nativeBridge', 'facebook') and not same('window', 'nativeBridge'):
        review.append('F05 检查事件执行、通道持有者与窗口的生存期')
    if same('request', 'address') and same('script', 'events'):
        review.append('F06 复核响应、选址、脚本与命令的实际数据依赖')
    review.append('F07 按调用与状态变化复核实际设计，静态导入不能证明调用或排除空转发')
    return {'mode': 'project', 'host': anchors, 'first_occurrences': locations,
            'topology': topology, 'issues': issues, 'review': review}
