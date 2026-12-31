"""Stable, project-local bindings. Never use arbitrary paths from a manifest."""
import json
import re
from dataclasses import dataclass, field

import project_design as design
from check_specifications import standard

MANIFEST = 'framework_manifest.json'
VERSION = '4.0.0'
V3 = '3.0.0'
OLD_VERSION = '2.0.0'
BASE = 'lib/ios_platform/'
CONTRACT = BASE + 'src/evc/contract.dart'
PUBLISHER = BASE + 'src/patch_signature.dart'
TRANSPORT = BASE + 'services/patch_repository.dart'
LIFECYCLE = BASE + 'src/download_lifecycle.dart'
START = BASE + 'startup.dart'
MANAGER = BASE + 'services/platform_manager.dart'
BROWSER = BASE + 'services/webview_service.dart'
CHANNEL = BASE + 'src/host_channel.dart'
SWIFT = 'ios/Runner/IOSPlatformHost.swift'
WEB = 'ios/Runner/WebViewController.swift'
TEST = 'ios/RunnerTests/IOSPlatformTests.swift'
LIBRARIES = {'getx': 'get', 'provider': 'provider', 'bloc': 'flutter_bloc',
             'riverpod': 'flutter_riverpod'}
ARCHITECTURES = ('flutter', *LIBRARIES)


# Only identity, constants and tool locations are fixed. Role paths are read-only
# inputs to the linking step. No runtime file can be overwritten via a binding.
DART_ROLES = {
    START: 'startupEntry', MANAGER: 'runtimeModule', CHANNEL: 'hostChannel',
    BROWSER: 'webViewService', TRANSPORT: 'transport', LIFECYCLE: 'downloadLifecycle',
    BASE + 'src/evc/runtime.dart': 'runtime', BASE + 'services/music_service.dart': 'playback',
}
TYPES = {'PlatformStartup': 'startupClass', 'PlatformManager': 'managerClass',
         'WebViewService': 'browserClass', 'IOSPlatformHost': 'nativeClass',
         'MusicService': 'musicClass'}
OVERRIDES = {*DART_ROLES.values(), *TYPES.values(), 'nativeSources', 'nativeTests', 'testRoot'}


def validate_bindings(values):
    if not isinstance(values, dict) or set(values) - OVERRIDES:
        raise ValueError('仅支持已定义的项目职责映射 ' + ', '.join(sorted(OVERRIDES)))
    for key, value in values.items():
        if key == 'nativeSources':
            if (not isinstance(value, list) or not value or
                    not all(isinstance(v, str) and re.fullmatch(r'ios/Runner/[A-Za-z_]\w*\.swift', v, re.ASCII)
                            for v in value) or len({v.lower() for v in value}) != len(value)):
                raise ValueError('nativeSources 需要不同的 Runner Swift 文件，桥接文件排首位')
            continue
        pattern = (r'[A-Za-z_]\w*' if key in TYPES.values() else
                   r'ios/RunnerTests/[A-Za-z_]\w*\.swift' if key == 'nativeTests' else
                   r'test(?:/[a-zA-Z0-9_-]+)*' if key == 'testRoot' else
                   r'lib/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+\.dart')
        if not isinstance(value, str) or not re.fullmatch(pattern, value, re.ASCII):
            raise ValueError('无效的项目职责映射 ' + key)


# Inspect declared dependencies before suggesting an integration strategy.
def architecture_signals(root, sources):
    pub = (root / 'pubspec.yaml').read_text(encoding='utf-8-sig')
    section = re.search(r'(?ms)^dependencies:[^\n]*\n(.*?)(?=^[^#\s]|\Z)', pub)
    direct = section[1] if section else ''
    scores = {}
    for key, lib in LIBRARIES.items():
        if re.search(r'(?m)^\s+' + lib + r'\s*:', direct):
            scores[key] = 0
    for path, data in sources:
        if not path.startswith('lib/') or not path.endswith('.dart'):
            continue
        for key in scores:
            if re.search(r"""(?m)^\s*(?:import|export)\s+['"]package:""" + LIBRARIES[key] + '/', data):
                scores[key] += 10 if path == 'lib/main.dart' else 1
    return scores


def detect(scores):
    best = max(scores.values(), default=0)
    winners = [k for k, value in scores.items() if value == best and value]
    return winners[0] if len(winners) == 1 else 'flutter'


@dataclass(frozen=True)
class Layout:
    package: str
    namespace: str
    architecture: str
    legacy: bool = False
    bindings: dict = field(default_factory=dict)
    version: str = VERSION
    spec_version: str = ''
    adopted: bool = False

    @property
    def designed(self):
        return self.version == VERSION

    @property
    def pending(self):
        return self.designed and not self.bindings

    def previous_paths(self):
        old = Layout(self.package, self.namespace, self.architecture, self.legacy, version=V3, spec_version=self.spec_version)
        return [(key, old.path(key)) for key in DART_ROLES]

    @property
    def is_v2(self):
        return self.version == OLD_VERSION

    def __post_init__(self):
        if not isinstance(self.adopted, bool) or self.adopted and not self.designed:
            raise ValueError('无效的升级方式')
        if self.version not in (OLD_VERSION, V3, VERSION) or self.is_v2 and self.bindings:
            raise ValueError('不支持的项目清单版本')
        if not self.is_v2 and not self.spec_version:
            object.__setattr__(self, 'spec_version', standard()['version'])
        if not self.is_v2 and not re.fullmatch(r'\d+\.\d+\.\d+', self.spec_version):
            raise ValueError('功能标准版本无效')
        if not re.fullmatch(r'[a-z][a-z0-9]*(?:_[a-z0-9]+)*', self.namespace):
            raise ValueError('项目标识须为小写 snake_case，请指定 --namespace')
        if self.architecture not in ARCHITECTURES or not isinstance(self.legacy, bool):
            raise ValueError('框架架构或布局版本无效')
        if not re.fullmatch(r'[a-zA-Z_][a-zA-Z_0-9]*', self.package):
            raise ValueError('请检查 Flutter 包名')
        if self.designed:
            if not isinstance(self.bindings, dict) or self.legacy and not self.adopted:
                raise ValueError('请确认项目设计和原有发布身份')
            if not self.pending:
                design.validate(self.bindings, self.modules['hot'])
                if all(self.path(src) == path for src, path in self.previous_paths()):
                    raise ValueError('F02 仍在使用完整的旧默认布局，请从宿主职责重新设计')
        else:
            validate_bindings(self.bindings)

    @property
    def title(self):
        return ''.join(part.capitalize() for part in self.namespace.split('_'))

    @property
    def channel(self):
        return 'ios_flutter/host' if self.legacy else self.namespace + '/ios/host'

    @property
    def module(self):
        return 'platform_v2' if self.legacy else self.namespace + '_runtime'

    @property
    def modules(self):
        return {'app': 'platform_app', 'hot': 'platform_hot'} if self.legacy else {
            'app': self.namespace + '_core', 'hot': self.namespace + '_live'}

    @property
    def filenames(self):
        if self.legacy:
            return {'app': 'platform.evc', 'hot': 'platform_hot.evc'}
        return {key: name + '.evc' for key, name in self.modules.items()}

    @property
    def layered(self):
        return not self.legacy and self.architecture in ('bloc', 'provider', 'riverpod')

    @property
    def root(self):
        if self.designed and not self.adopted:
            # Reserved for two build constants only. No runtime lives here.
            return 'lib/src/' + self.namespace + '_evc/'
        if self.legacy:
            return BASE
        prefix = {'bloc': 'features', 'riverpod': 'features', 'getx': 'modules',
                  'provider': 'app', 'flutter': ''}[self.architecture]
        return 'lib/' + (prefix + '/' if prefix else '') + self.namespace + '_launch/'

    @property
    def symbols(self):
        if self.designed or self.legacy:
            return {}
        role = {'bloc': 'Bootstrap', 'getx': 'LaunchController', 'riverpod': 'LaunchService',
                'provider': 'LaunchModel', 'flutter': 'Coordinator'}[self.architecture]
        return {old: self.title + new for old, new in {
            'PlatformStartup': 'LaunchGate', 'PlatformManager': role,
            'MusicService': 'Playback', 'WebViewService': 'Browser',
            'IOSPlatformHost': 'RunnerBridge', 'WebViewController': 'BrowserController',
            'IOSPlatformTests': 'RunnerTests', 'WebViewSettings': 'BrowserOptions',
            'PlatformLog': 'RunnerLog',
            'PlatformWebWindow': 'WebWindow', 'WebEventBridge': 'WebEvents',
        }.items()} | {'iosPlatformHost': self.title[0].lower() + self.title[1:] + 'Bridge'}

    def symbol(self, identifier):
        if self.designed:
            return self.bindings.get(TYPES.get(identifier))
        if TYPES.get(identifier) in self.bindings:
            return self.bindings[TYPES[identifier]]
        return self.symbols.get(identifier, identifier)

    def path(self, source):
        if self.designed:
            if source in DART_ROLES or source == SWIFT:
                role = DART_ROLES.get(source, 'nativeBridge')
                return design.role_paths(self.bindings, role)[0]
            if source == TEST:
                return self.bindings.get('nativeTests')
            if source in (CONTRACT, PUBLISHER) and not self.adopted:
                return self.root + ('contract.dart' if source == CONTRACT else 'publisher.dart')
            if source not in (CONTRACT, PUBLISHER) and not source.startswith(('platform_hot/', 'platform_app/')):
                raise ValueError('4.0 仅从已核实的职责映射读取实现文件')
        if source == SWIFT and 'nativeSources' in self.bindings:
            return self.bindings['nativeSources'][0]
        if source == TEST and 'nativeTests' in self.bindings:
            return self.bindings['nativeTests']
        if DART_ROLES.get(source) in self.bindings:
            return self.bindings[DART_ROLES[source]]
        if source == TRANSPORT and not self.layered:
            return self.path(MANAGER)
        if self.legacy:
            return source
        native = {SWIFT: 'IOSPlatformHost', WEB: 'WebViewController', TEST: 'IOSPlatformTests'}
        if source in native:
            return source.rsplit('/', 1)[0] + '/' + self.symbol(native[source]) + '.swift'
        if source.startswith('platform_hot/'):
            return self.modules['hot'] + '/' + source.removeprefix('platform_hot/')
        if source.startswith('platform_app/'):
            return self.modules['app'] + '/' + source.removeprefix('platform_app/')
        if source.startswith('test/ios_platform/'):
            return source.replace('test/ios_platform/', 'test/' + self.namespace + '_launch/', 1)
        if source.startswith(BASE):
            service = 'data/' if self.layered else 'services/'
            paths = {
                'startup.dart': ('presentation/' if self.layered else '') + 'launch_gate.dart',
                'services/platform_manager.dart': ('domain/' if self.layered else '') + 'coordinator.dart',
                'services/music_service.dart': service + 'playback.dart',
                'services/webview_service.dart': service + 'browser.dart',
                'services/patch_repository.dart': service + 'patch_repository.dart',
                'src/host_channel.dart': 'native/runner_channel.dart',
                'src/download_lifecycle.dart': 'native/download_lifecycle.dart',
                'src/evc/runtime.dart': 'runtime/module.dart',
                'src/evc/contract.dart': 'runtime/contract.dart',
                'src/patch_signature.dart': 'runtime/publisher.dart',
            }
            return self.root + paths[source.removeprefix(BASE)]
        return source

    @property
    def extra_swift(self):
        return ['ios/Runner/' + self.title + 'Window.swift'] if self.layered else []

    @property
    def retired_prompt(self):
        if self.designed or self.legacy or self.layered:
            return None
        return 'ios/Runner/' + self.title + 'DownloadPrompt.swift'

    @property
    def swift_sources(self):
        if self.designed:
            if self.pending:
                return []
            return list(dict.fromkeys(p for role in design.SWIFT for p in design.role_paths(self.bindings, role)))
        if 'nativeSources' in self.bindings:
            return self.bindings['nativeSources']
        return [self.path(SWIFT), self.path(WEB), *self.extra_swift]

    def record(self):
        if self.designed:
            data = {
                'frameworkVersion': VERSION, 'integrationVersion': 4,
                'layout': 'legacy' if self.legacy else 'project', 'adopted': self.adopted,
                'package': self.package, 'namespace': self.namespace, 'architecture': self.architecture,
                'specificationVersion': self.spec_version, 'methodChannel': self.channel,
                'evcPackage': self.module, 'evcModules': {
                    key: {'source': path + '/main.dart', 'filename': self.filenames[key]}
                    for key, path in self.modules.items()
                },
                'publisher': self.path(PUBLISHER), 'contract': self.path(CONTRACT),
                'buildEntry': 'tool/build_ios.dart', 'toolMenu': 'tools.cmd',
            }
            if not self.pending:
                data.update({key: self.path(src) for src, key in DART_ROLES.items()})
                data.update(design=self.bindings, nativeBridge=self.path(SWIFT),
                            nativeSources=self.swift_sources, testRoot=self.bindings['testRoot'])
                for name in ('nativeTests', 'browserClass'):
                    if name in self.bindings:
                        data[name] = self.bindings[name]
            return data
        data = {
            'frameworkVersion': self.version, 'integrationVersion': 2 if self.is_v2 else 3,
            'layout': 'legacy' if self.legacy else 'project',
            'package': self.package, 'namespace': self.namespace, 'architecture': self.architecture,
            'startupEntry': self.path(START), 'runtimeModule': self.path(MANAGER),
            'nativeBridge': self.path(SWIFT), 'nativeSources': self.swift_sources,
            'methodChannel': self.channel, 'webViewService': self.path(BROWSER),
            'startupClass': self.symbol('PlatformStartup'), 'managerClass': self.symbol('PlatformManager'),
            'browserClass': self.symbol('WebViewService'), 'musicClass': self.symbol('MusicService'),
            'evcPackage': self.module, 'evcModules': {
                key: {'source': path + '/main.dart', 'filename': self.filenames[key]}
                for key, path in self.modules.items()
            },
            'publisher': self.path(PUBLISHER), 'buildEntry': 'tool/build_ios.dart',
            'toolMenu': 'tools.cmd', 'testRoot': self.bindings.get('testRoot', self.path('test/ios_platform/').rstrip('/')),
        }
        if not self.is_v2:
            data.update({key: self.path(src) for src, key in DART_ROLES.items()})
            data.update(specificationVersion=self.spec_version, nativeTests=self.path(TEST),
                        nativeClass=self.symbol('IOSPlatformHost'), contract=self.path(CONTRACT))
        return data


def saved_layout(root):
    root = root.resolve()
    path = root / MANIFEST
    if path.is_symlink() or path.resolve() != path:
        raise ValueError('适配记录不能使用链接')
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        version = data['frameworkVersion']
        args = (data['package'], data['namespace'], data['architecture'], data['layout'] == 'legacy')
        if version == VERSION:
            layout = Layout(*args, bindings=data['design'], version=version,
                            spec_version=data['specificationVersion'], adopted=data['adopted'])
            if layout.pending:
                raise ValueError('4.0 项目缺少已确认的职责设计')
            design = layout.bindings
            refs = [*design['hostAnchors'], *(v for group in design['roles'].values() for v in group)]
            for rel in [*design['entrypoints'], *(ref.split('#')[0] for ref in refs),
                        layout.path(PUBLISHER), layout.path(CONTRACT), design['testRoot'], design.get('nativeTests')]:
                if rel and (root / rel).resolve() != root / rel:
                    raise ValueError('职责映射不能使用链接 ' + rel)
        elif version == OLD_VERSION:
            layout = Layout(*args, version=version)
            if layout.retired_prompt and data.get('nativeSources') == [*layout.swift_sources, layout.retired_prompt]:
                data['nativeSources'] = layout.swift_sources
        else:
            base = Layout(*args, version=version, spec_version=data['specificationVersion'])
            defaults = base.record()
            overrides = {k: data[k] for k in OVERRIDES if data[k] != defaults[k]}
            layout = Layout(base.package, base.namespace, base.architecture, base.legacy, overrides,
                            version=version, spec_version=data['specificationVersion'])
            for rel in [*layout.swift_sources, layout.path(TEST), layout.record()['testRoot'],
                        *(layout.path(src) for src in (*DART_ROLES, PUBLISHER, CONTRACT))]:
                if (root / rel).resolve() != root / rel:
                    raise ValueError('职责映射不能使用链接 ' + rel)
        if any(data.get(k) != v for k, v in layout.record().items()):
            raise ValueError('适配记录与当前版本不一致，先核对原有路径与版本，避免安装第二套实现')
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError('无法识别已有 ' + MANIFEST + '，请恢复项目的适配记录') from exc
    return layout


def choose_layout(root, name, scores, architecture=None, namespace=None):
    saved = saved_layout(root)
    if saved:
        if (name != saved.package or (architecture and saved.architecture != architecture)
                or (namespace and saved.namespace != namespace)):
            raise ValueError('现有适配记录与包名或参数不一致，请显式迁移已有实现，不能重复安装')
        return saved
    legacy = (root / START).is_file()
    # A changed namespace must never hide a lost or partially merged installation.
    if (any((root / 'lib').glob('**/*_launch/native/runner_channel.dart')) or
            any((root / 'lib').glob('**/*_launch/runtime/publisher.dart')) or
            any((root / 'lib/src').glob('*_evc/publisher.dart')) or
            any((root / 'lib/src').glob('*_evc/contract.dart'))):
        raise ValueError('发现已有项目专属通道，请先恢复 ' + MANIFEST + '，不能重复接入')
    if not legacy and any((root / p).exists() for p in (SWIFT, CONTRACT, PUBLISHER)):
        raise ValueError('发现已有框架文件但缺少适配记录或原启动入口。请先恢复原项目记录并检查集成状态')
    if architecture in LIBRARIES and architecture not in scores:
        raise ValueError('请先确认当前项目实际使用 ' + LIBRARIES[architecture] + '，不要为接入额外引入状态库')
    slug = re.sub('_+', '_', name.lower()).strip('_')
    return Layout(name, namespace or slug, architecture or detect(scores), legacy, version=V3 if legacy else VERSION)
