"""Offline checks for project naming, registry reuse, launchers and web migration."""
import json
import plistlib
import subprocess
import sys
from dataclasses import replace
import tempfile
import unittest
from argparse import ArgumentTypeError, Namespace
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from integrate import commit, integrate, startup
from inspect_project import DELEGATE, PLIST, PROJECT, fb_version, inspect, privacy_source
from latest_fb_sdk import latest_fb_sdk
import project_design as design
from project_layout import (ARCHITECTURES, BROWSER, CHANNEL, DART_ROLES, MANIFEST, START, Layout,
                            OLD_VERSION, V3, architecture_signals, choose_layout, detect, saved_layout)
from project_tools import constants, tools_for, TOOLS
from check_specifications import ROOT, check, standard
from implementation import implementation
from verify import evidence, test_group as group_results
from scan_webviews import migrate_entries, privacy_literals, scan
from upgrade_retry import without_prompt_reference
from xcode import clear_retired_privacy_url, delegate, plist_defaults


class ProjectLayoutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.layout = Layout('host_app', 'harbor_run', 'provider', version=V3)

    def save(self, **override):
        data = {**self.layout.record(), **override}
        (self.root / MANIFEST).write_text(json.dumps(data), encoding='utf-8')

    def test_architecture_uses_host_imports_and_direct_dependencies(self):
        (self.root / 'pubspec.yaml').write_text(
            'dependencies:\n  provider: any\n  get: any\ndev_dependencies:\n  flutter_bloc: any\n')
        signals = architecture_signals(self.root, [
            ('lib/main.dart', "import 'package:provider/provider.dart';"),
            ('lib/view.dart', "import 'package:get/get.dart';"),
            ('lib/other.dart', "import 'package:flutter_bloc/flutter_bloc.dart';"),
        ])
        self.assertEqual(signals, {'provider': 10, 'getx': 1})
        self.assertEqual(detect(signals), 'provider')
        self.assertEqual(detect({'getx': 1, 'bloc': 1}), 'flutter')
        with self.assertRaises(ValueError):
            choose_layout(self.root, 'host_app', signals, architecture='bloc')

    def test_all_profiles_bind_only_the_offline_tools_and_constants(self):
        for kind in ARCHITECTURES:
            layout = Layout('host_app', 'harbor_run', kind, version=V3)
            files = tools_for(layout)
            self.assertEqual(files['tools.cmd'], (TOOLS / 'tools.cmd').read_bytes())
            self.assertTrue(all(p.startswith(('tool/', 'ios/Flutter/')) or p == 'tools.cmd' for p in files))
            self.assertIn('harbor_run_live.evc', files['tool/menu.dart'])
            self.assertIn('harbor_run_live/main.dart', files['tool/sync_ios_config.dart'])
            fixed = constants(layout, 'demo')
            self.assertEqual(len(fixed), 2)
            for path in fixed:
                self.assertIn('package:host_app/' + path[4:], files['tool/build_platform.dart'])
            for key, item in layout.record()['evcModules'].items():
                self.assertNotIn(item['source'], files)
                self.assertIn(item['filename'], files['tool/build_platform.dart'])
                self.assertIn(layout.modules[key], files['ios/Flutter/check_platform_resources.py'])
            self.assertFalse(any('DownloadPrompt' in path for path in layout.swift_sources))

    def test_project_owned_responsibilities_and_incomplete_implementations(self):
        self.layout = replace(self.layout, bindings={
            'startupEntry': 'lib/scene.dart', 'runtimeModule': 'lib/scene.dart',
            'transport': 'lib/updates.dart', 'downloadLifecycle': 'lib/updates.dart',
            'nativeSources': ['ios/Runner/SceneHost.swift'], 'nativeClass': 'SceneHost',
            'testRoot': 'test', 'browserClass': 'Reader',
        })
        self.save()
        layout = saved_layout(self.root)
        self.assertEqual(layout.record(), self.layout.record())
        app = implementation(self.root, layout, False)
        self.assertEqual(app['missing'].count('lib/updates.dart'), 1)
        self.assertIn('test/**/*_test.dart', app['missing'])
        (self.root / 'lib').mkdir()
        (self.root / 'lib/scene.dart').write_text("invokeMethod('showDownloadRetry');")
        self.assertTrue(implementation(self.root, layout, False)['issues'])
        for override in ({'startupEntry': 'lib/../../evil.dart'}, {'nativeSources': ['ios/Runner/../Other.swift']},
                         {'managerClass': 'bad()'}, {'testRoot': '..'}, {'publisher': 'lib/key.dart'}):
            with self.assertRaises(ValueError):
                replace(layout, bindings=override)

    def test_retry_acceptance_rejects_missing_failed_and_skipped_tests(self):
        events = []
        for i, case in enumerate(('A12', 'A13', 'A14', 'A16')):
            events.extend([json.dumps({'type': 'testStart', 'test': {'id': i, 'name': f'[{case}] case'}}),
                           json.dumps({'type': 'testDone', 'testID': i, 'skipped': i == 1,
                                       'result': 'failure' if i == 2 else 'success'})])
        report = evidence(events, standard()['download']['requiredTests'])
        self.assertFalse(report['completed'])
        self.assertEqual(report['missing'], ['A11', 'A13', 'A14', 'A17'])
        self.assertEqual(report['failed'], ['A14'])
        self.assertEqual(report['skipped'], ['A13'])

    def test_download_contract_drift_fails_offline(self):
        for file in ROOT.glob('*.md'):
            text = file.read_text(encoding='utf-8')
            if file.name == 'download.md':
                text = text.replace('"finishedMs": 17000', '"finishedMs": 18000')
            (self.root / file.name).write_text(text, encoding='utf-8')
        self.assertTrue(check(self.root)[0])
        actual = (ROOT / 'download.md').read_text(encoding='utf-8')
        (self.root / 'download.md').write_text(actual.replace('"stableResumeMs": 500', '"stableResumeMs": 50'), encoding='utf-8')
        self.assertTrue(check(self.root)[0])

    def test_download_policy_rejects_byte_caps_and_missing_large_file_coverage(self):
        policy = standard()['download']
        self.assertIsNone(policy['maxDownloadBytes'])
        self.assertIn('A11', policy['requiredTests'])
        for file in ROOT.glob('*.md'):
            self.write_source(file.name, file.read_text(encoding='utf-8'))
        before, block = (ROOT / 'download.md').read_text(encoding='utf-8').split('```json\n')
        _, after = block.split('\n```', 1)
        for change, expected in [
            ({'maxDownloadBytes': 4 * 1024 * 1024}, 'maxDownloadBytes'),
            ({'maxDownloadBytes': 0}, 'maxDownloadBytes'),
            ({'requiredTests': [case for case in policy['requiredTests'] if case != 'A11']}, 'A11'),
        ]:
            with self.subTest(change=change):
                doc = before + '```json\n' + json.dumps({**policy, **change}) + '\n```' + after
                self.write_source('download.md', doc)
                self.assertTrue(any(expected in issue for issue in check(self.root)[0]))

    def test_ownership_contract_matches_the_module_cases(self):
        for file in ROOT.glob('*.md'):
            text = file.read_text(encoding='utf-8')
            if file.name == 'ownership.md':
                text = text.replace(',"E04"', '')
            (self.root / file.name).write_text(text, encoding='utf-8')
        self.assertTrue(any('requiredTests' in msg for msg in check(self.root)[0]))
        self.assertEqual(standard()['ownership']['manualCases'], ['E01', 'E06', 'E07'])

    def test_module_evidence_is_required_independently_of_retry(self):
        spec = standard()
        retry = spec['download']['requiredTests']
        required = spec['ownership']['requiredTests']
        events = []
        for i, case in enumerate(retry + ['E02', 'E03', 'E04']):
            events.extend([json.dumps({'type': 'testStart', 'test': {'id': i, 'name': f'[{case}] check'}}),
                           json.dumps({'type': 'testDone', 'testID': i, 'skipped': case == 'E03',
                                       'result': 'failure' if case == 'E04' else 'success'})])
        report = evidence(events, retry + required)
        self.assertEqual(group_results(report, retry)['missing'], [])
        group = group_results(report, required)
        self.assertEqual(group['passed'], ['E02'])
        self.assertEqual(group['failed'], ['E04'])
        self.assertEqual(group['skipped'], ['E03'])
        self.assertEqual(group['missing'], ['E03', 'E04', 'E05'])

    def write_source(self, rel, source):
        file = self.root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(source, encoding='utf-8')

    def test_generic_native_primitives_and_download_are_allowed(self):
        self.write_source(self.layout.swift_sources[0], """
            // window.iosapp.postMessage is supplied by the module.
            let user = WKUserScript(source: script, injectionTime: .atDocumentStart, forMainFrameOnly: true)
            controller.add(handler, name: "iosapp")
            AppEvents.shared.logEvent(AppEvents.Name(rawValue: name), valueToSum: value)
            AppEvents.shared.logPurchase(amount: value, currency: currency)
        """)
        self.write_source(self.layout.record()['transport'], """
            /* URL https://example.invalid/platform/config */
            final client = HttpClient();
            final req = await client.getUrl(patchUri);
        """)
        self.write_source('lib/old_store.dart', "log('fb_mobile_add_to_cart');")
        self.write_source('test/simulation_test.dart', "const stub = 'window.iosapp = {}';")
        data = implementation(self.root, self.layout, False)['ownership']
        self.assertFalse(data['issues'])
        self.assertEqual(len(data['review']), 1)
        self.assertIn('lib/old_store.dart:1', data['review'][0])

    def test_host_rules_and_empty_module_are_diagnosed_without_source_text(self):
        self.write_source(self.layout.record()['runtimeModule'],
                          "final service = 'https://private.invalid/platform/config';")
        self.write_source(self.layout.swift_sources[0],
                          'let fallback = "window.iosapp.postMessage = handler"')
        self.write_source(self.layout.root + 'metrics.dart',
                          "const events = {'purchased': 'internal_purchase'};")
        self.write_source(self.layout.modules['app'] + '/main.dart',
                          "void initialization() { host['initializeFacebook'](); }")
        result = implementation(self.root, self.layout, False)
        self.assertEqual({msg.split()[0] for msg in result['issues']},
                         {'OWN-02', 'OWN-03', 'OWN-04', 'OWN-05'})
        self.assertNotIn('private.invalid', json.dumps(result))
        self.assertNotIn('internal_purchase', json.dumps(result))

    def test_disconnected_module_fragment_cannot_satisfy_the_check(self):
        folder = self.layout.modules['hot'] + '/'
        self.write_source(folder + 'main.dart', 'void initialization() {}')
        self.write_source(folder + 'unused.dart', "host['registerPostMessage'](parse);")
        info = implementation(self.root, self.layout, False)['ownership']
        self.assertTrue(any('消息注册' in msg for msg in info['issues']))
        self.assertEqual(info['hot_sources'], [folder + 'main.dart'])
        self.write_source(folder + 'main.dart',
                          "import 'package:" + self.layout.module + "/bridge.dart';\nvoid initialization() {}")
        self.write_source(folder + 'bridge.dart', "part 'messages.dart';")
        self.write_source(folder + 'messages.dart', "host['registerPostMessage'](parse);")
        info = implementation(self.root, self.layout, False)['ownership']
        self.assertFalse(any('消息注册' in msg for msg in info['issues']))
        self.assertEqual(len(info['hot_sources']), 3)
        self.write_source(folder + 'messages.dart', "part '../outside.dart';")
        with self.assertRaises(ValueError):
            implementation(self.root, self.layout, False)

    def test_optional_runner_keys_stay_absent_unless_configured(self):
        for fmt in (plistlib.FMT_XML, plistlib.FMT_BINARY):
            for explicit in ({}, {'TestUserID': 'https://example.invalid/test'},
                             {'EnableDebugLog': True}, {'TestUserID': '', 'EnableDebugLog': False}):
                with self.subTest(fmt=fmt, explicit=explicit):
                    data = plistlib.dumps({'CFBundleName': 'Original', **explicit}, fmt=fmt)
                    merged = plist_defaults(data)
                    result = plistlib.loads(merged)
                    for key in ('TestUserID', 'EnableDebugLog'):
                        if key in explicit:
                            self.assertEqual(result[key], explicit[key])
                            self.assertIs(type(result[key]), type(explicit[key]))
                        else:
                            self.assertNotIn(key, result)
                    self.assertEqual(result['PrivacyUrl'], '')
                    self.assertIs(result['FacebookAutoLogAppEventsEnabled'], False)
                    self.assertIs(result['FacebookAdvertiserIDCollectionEnabled'], False)
                    self.assertEqual(plist_defaults(merged), merged)

    def prepare_fixture(self):
        app = {
            'pubspec.yaml': b'name: harbor\ndependencies:\n  flutter:\n    sdk: flutter\n',
            'lib/main.dart': b'void main() { runApp(const Original()); }',
            PROJECT: b'original Xcode project', DELEGATE: b'original delegate',
            PLIST: plistlib.dumps({'CFBundleName': 'Original'}),
        }
        for path, value in app.items():
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(value)
        bindings = self.root / 'test_input.json'
        bindings.write_text(json.dumps(self.mapping()), encoding='utf-8')
        return app, Namespace(root=self.root, manual=[], architecture=None, namespace=None,
                              apply=False, connect=False, bindings=bindings, migrate=[],
                              remove_unused=[], fb_sdk_version=None)

    def test_facebook_latest_is_selected_once_even_with_existing_pin(self):
        _, args = self.prepare_fixture()
        release = {'tag_name': 'v21.3.1', 'draft': False, 'prerelease': False}
        for owner in ('facebook', 'meta'):
            self.write_source(PROJECT, f'''{{isa = XCRemoteSwiftPackageReference;
                repositoryURL = "https://github.com/{owner}/facebook-ios-sdk.git";
                requirement = {{kind = exactVersion; version = 17.0.0; }}; }}''')
            args.fb_sdk_version = None
            with patch('latest_fb_sdk.urlopen', return_value=BytesIO(json.dumps(release).encode())) as request:
                self.assertEqual(inspect(self.root)['facebook_sdk_version'], '17.0.0')
                request.assert_not_called()
                preview = integrate(args)
                self.assertEqual(preview['facebook_sdk_version'], '17.0.0')
                self.assertEqual(preview['requested_facebook_sdk_version'], '21.3.1')
                args.fb_sdk_version = preview['requested_facebook_sdk_version']
                self.assertEqual(integrate(args)['requested_facebook_sdk_version'], '21.3.1')
                request.assert_called_once()

    def test_facebook_rejects_non_stable_or_invalid_releases(self):
        release = {'tag_name': 'v21.3.1', 'draft': False, 'prerelease': False}
        for changed in ({'draft': True}, {'prerelease': True}, {'tag_name': 'v21.3.1-beta'}, {'tag_name': None}):
            body = BytesIO(json.dumps({**release, **changed}).encode())
            with self.subTest(changed=changed), patch('latest_fb_sdk.urlopen', return_value=body):
                with self.assertRaisesRegex(ValueError, '最新稳定版'):
                    latest_fb_sdk()

    def test_facebook_lookup_failure_does_not_write_or_fall_back(self):
        app, args = self.prepare_fixture()
        args.apply = True
        with patch('latest_fb_sdk.urlopen', side_effect=TimeoutError('offline')):
            with self.assertRaisesRegex(ValueError, '最新稳定版'):
                integrate(args)
        self.assertFalse((self.root / MANIFEST).exists())
        self.assertFalse((self.root / '.evc-signing').exists())
        for path, value in app.items():
            self.assertEqual((self.root / path).read_bytes(), value)

    def test_facebook_explicit_version_and_manual_native_skip_lookup(self):
        _, args = self.prepare_fixture()
        with patch('latest_fb_sdk.urlopen') as request:
            for version in ('17.1.0', 'v17.1.0'):
                args.fb_sdk_version = fb_version(version)
                self.assertEqual(integrate(args)['requested_facebook_sdk_version'], '17.1.0')
            with self.assertRaises(ArgumentTypeError):
                fb_version('v17.1')
            args.manual = ['native']
            args.fb_sdk_version = None
            self.assertIsNone(integrate(args)['requested_facebook_sdk_version'])
            request.assert_not_called()

    def test_prepare_does_not_connect_missing_implementations(self):
        app, args = self.prepare_fixture()
        args.fb_sdk_version = '18.0.0'
        before = inspect(self.root)
        self.assertEqual(before['implementation']['mode'], 'design_required')
        self.assertNotIn('startupEntry', before['framework'])
        with patch.object(args, 'bindings', None), self.assertRaisesRegex(ValueError, 'bindings'):
            integrate(args)
        preview = integrate(args)
        self.assertEqual(preview['phase'], 'prepare')
        self.assertEqual(preview['requested_facebook_sdk_version'], '18.0.0')
        self.assertIsNone(preview['facebook_sdk_version'])
        self.assertTrue(preview['implementation']['missing'])
        self.assertEqual(preview['framework']['integrationVersion'], 4)
        self.assertNotIn('startupClass', preview['framework'])
        self.assertNotIn('_launch/', str(preview['framework']))
        self.assertFalse((self.root / MANIFEST).exists())
        self.assertFalse((self.root / '.evc-signing').exists())
        args.apply = True
        with patch('integrate.signing_plan', return_value=('public_only', 'A' * 43 + '=', None)):
            integrate(args)
            self.assertFalse(integrate(args)['changed'])
        for path in ('lib/main.dart', PROJECT, PLIST, DELEGATE):
            self.assertEqual((self.root / path).read_bytes(), app[path])
        self.assertEqual((self.root / 'tools.cmd').read_bytes(), (TOOLS / 'tools.cmd').read_bytes())
        args.connect = True
        with self.assertRaisesRegex(ValueError, '连接前'):
            integrate(args)
        self.assertFalse((self.root / 'harbor_live/main.dart').exists())
        saved = (self.root / MANIFEST).read_bytes()
        args.adopt_design = True
        with self.assertRaisesRegex(ValueError, 'adopt-design'):
            integrate(args)
        args.adopt_design = False
        args.revise_design = True
        with self.assertRaisesRegex(ValueError, '连接前'):
            integrate(args)
        self.assertEqual((self.root / MANIFEST).read_bytes(), saved)

    def mapping(self):
        return {'entrypoints': ['lib/main.dart'], 'hostAnchors': ['lib/main.dart#Original'],
                'roles': {**{k: [f'lib/game.dart#{k}'] for k in design.DART},
                          **{k: [f'ios/Runner/Game.swift#{k}'] for k in design.SWIFT},
                          **{k: [f'harbor_live/main.dart#{k}'] for k in design.HOT}},
                'testRoot': 'test'}

    def active(self, mapping=None):
        layout = Layout('harbor', 'harbor', 'flutter', bindings=mapping or self.mapping())
        self.write_source('lib/main.dart', "import 'game.dart';\nvoid main() { runApp(Original()); }")
        self.write_source('lib/game.dart', '\n'.join('void ' + k + '() {}' for k in design.DART))
        self.write_source('ios/Runner/Game.swift', 'let bus = FlutterMethodChannel()\nbus.setMethodCallHandler {}\n'
                          + '\n'.join('func ' + k + '() {}' for k in design.SWIFT))
        self.write_source('harbor_live/main.dart', '\n'.join('void ' + k + '() {}' for k in design.HOT))
        return layout

    def audit(self, layout):
        return implementation(self.root, layout, False)['architecture']

    def test_project_profile_tracks_conditional_exports_and_parts_without_strings(self):
        info = design.profile([
            ('lib/main.dart', "import 'package:harbor/start.dart' if (dart.library.io) 'io.dart';\nvoid main() { runApp(Root()); }"),
            ('lib/start.dart', "export 'data/state.dart';"),
            ('lib/io.dart', "part 'tasks.dart';"),
            ('lib/data/state.dart', "class Save extends ChangeNotifier {}"),
            ('lib/tasks.dart', "void preloadTextures() {}"),
            ('lib/other.dart', "// void main() { runApp(X()); }\nconst s = 'private.invalid runApp(main())';"),
        ], 'harbor')
        self.assertEqual(info['entrypoints'], ['lib/main.dart'])
        self.assertEqual(info['reachable_files'], 5)
        self.assertEqual(info['candidates']['lib/tasks.dart']['import_path'],
                         ['lib/main.dart', 'lib/io.dart', 'lib/tasks.dart'])
        self.assertIn('state', info['candidates']['lib/data/state.dart']['first_lines'])
        self.assertNotIn('private.invalid', str(info))

    def test_design_rejects_partial_outside_and_forged_roles(self):
        for key, value in (('startupEntry', ['lib/../secret.dart#main']), ('window', ['ios/Runner/x.swift#bad()']),
                           ('request', ['lib/api.dart#request']), ('address', []), ('events', ['other_live/main.dart#a'])):
            plan = self.mapping()
            plan['roles'][key] = value
            with self.assertRaises(ValueError):
                Layout('harbor', 'harbor', 'flutter', bindings=plan)
        for bad in ({'roles': {}}, {'testRoot': '../test'}, {'hostAnchors': ['lib/main.dart#main']},
                    {'entrypoints': ['../lib/main.dart']}, {'nativeTests': 'lib/tests.dart'}):
            with self.assertRaises(ValueError):
                Layout('harbor', 'harbor', 'flutter', bindings={**self.mapping(), **bad})
        layout = self.active()
        self.write_source('lib/main.dart', "void main() { /* Original */ print('Original'); }")
        with self.assertRaisesRegex(ValueError, 'F01'):
            self.audit(layout)

    def test_v4_does_not_accept_default_v3_paths_or_one_placeholder(self):
        previous = Layout('harbor', 'harbor', 'flutter', version=V3)
        plan = self.mapping()
        for key, name in DART_ROLES.items():
            plan['roles'][name] = [previous.path(key) + '#' + name]
        with self.assertRaisesRegex(ValueError, 'F02'):
            Layout('harbor', 'harbor', 'flutter', bindings=plan)
        for group in (design.DART, design.HOT):
            plan = self.mapping()
            for role in group:
                plan['roles'][role] = plan['roles'][group[0]]
            with self.assertRaisesRegex(ValueError, '同一标识符'):
                Layout('harbor', 'harbor', 'flutter', bindings=plan)

    def test_design_same_flutter_dependency_different_execution_boundaries(self):
        one = self.active()
        first = self.audit(one)
        self.assertFalse(first['issues'])
        plan = self.mapping()
        plan['roles']['startupEntry'] = ['lib/main.dart#main']
        plan['roles']['transport'].append('lib/session.dart#cancel')
        plan['roles']['window'] = ['ios/Runner/Display.swift#close']
        plan['roles']['events'] = ['harbor_live/commands.dart#dispatch']
        two = self.active(plan)
        self.write_source('lib/game.dart', "export 'session.dart';\n" +
                          (self.root / 'lib/game.dart').read_text())
        self.write_source('lib/session.dart', 'void cancel() {}')
        self.write_source('ios/Runner/Display.swift', 'func close() {}')
        self.write_source('harbor_live/main.dart', "part 'commands.dart';\n" +
                          (self.root / 'harbor_live/main.dart').read_text())
        self.write_source('harbor_live/commands.dart', 'void dispatch() {}')
        second = self.audit(two)
        self.assertFalse(second['issues'])
        self.assertNotEqual(first['topology'], second['topology'])
        self.assertEqual(len(two.swift_sources), 2)
        events = next(d for d in second['topology'] if d['file'].endswith('commands.dart'))
        self.assertEqual(events['import_path'], ['harbor_live/main.dart', 'harbor_live/commands.dart'])
        self.assertEqual(one.architecture, two.architecture)
        self.assertEqual(tools_for(one), tools_for(two))
        self.layout = two
        self.save()
        self.assertEqual(saved_layout(self.root), two)
        self.save(nativeBridge='ios/Runner/Other.swift')
        with self.assertRaises(ValueError):
            saved_layout(self.root)

    def test_unreachable_implementations_and_literals_are_not_evidence(self):
        plan = self.mapping()
        plan['roles']['request'] = ['harbor_live/dead.dart#request']
        layout = self.active(plan)
        self.write_source('harbor_live/dead.dart', 'void request() {}')
        self.write_source('lib/main.dart', "/* import 'game.dart'; */ void main() {runApp(Original());}")
        self.write_source('ios/Runner/Game.swift', 'func nativeBridge() {} // window facebook')
        issues = self.audit(layout)['issues']
        for expected in ('F03', 'F05', 'F06', 'window', 'facebook'):
            self.assertIn(expected, str(issues))

    def test_old_structure_guard_detects_renamed_launch_and_network_pair(self):
        plan = self.mapping()
        plan['roles']['startupEntry'] = ['lib/main.dart#Existing']
        layout = self.active(plan)
        self.write_source('lib/main.dart', """import 'game.dart';
void main(){runApp(Original());}
class Existing extends StatefulWidget {
  void begin(){ binding.addPostFrameCallback(task); widget.resume?.call(); }
  Widget view() => ready ? widget.live : widget.waiting;
}""")
        path = self.root / 'lib/game.dart'
        self.write_source('lib/game.dart', path.read_text() +
                          'void boot() { task ??= run(); for (;;) { try { HttpClient(); } finally {} } }')
        self.assertIn('F07', str(self.audit(layout)['issues']))

    def test_v4_shared_sources_keep_business_web_entries_and_protect_new_identity(self):
        self.layout = self.active()
        self.save()
        self.write_source('ios/Runner/Game.swift', 'func openHelp() { let web = WKWebView() }')
        self.assertIn('ios/Runner/Game.swift', [e['file'] for e in scan(self.root)])
        with self.assertRaisesRegex(ValueError, '静态 open'):
            migrate_entries('', [], self.layout)
        (self.root / MANIFEST).unlink()
        self.write_source(self.layout.record()['publisher'], 'existing')
        with self.assertRaisesRegex(ValueError, '恢复'):
            choose_layout(self.root, 'harbor', {})

    def test_design_evidence_and_architecture_contract(self):
        required = standard()['design']
        self.assertEqual(required['requiredTests'], ['F09'])
        self.assertEqual(len(required['manualCases']), 8)
        for file in ROOT.glob('*.md'):
            self.write_source(file.name, file.read_text(encoding='utf-8').replace('| F09 |', '| F10 |'))
        self.assertIn('F09', str(check(self.root)[0]))
        self.assertEqual(evidence([], required['requiredTests'])['missing'], ['F09'])

    def test_record_stays_stable_after_dependencies_change(self):
        self.save(integrationNotes={'host': 'lib/main.dart'})
        self.assertEqual(choose_layout(self.root, 'host_app', {'bloc': 10}), self.layout)
        for args in ({'namespace': 'new_app'}, {'architecture': 'bloc'}):
            with self.assertRaises(ValueError):
                choose_layout(self.root, 'host_app', {}, **args)

    def test_old_prompt_migration_accepts_only_the_generated_file(self):
        self.layout = Layout('host_app', 'harbor_run', 'flutter', version=OLD_VERSION)
        retired = self.layout.retired_prompt
        self.assertTrue(retired)
        self.save(nativeSources=[*self.layout.swift_sources, retired])
        self.assertEqual(saved_layout(self.root), self.layout)
        self.save(nativeSources=[*self.layout.swift_sources, 'ios/Runner/Custom.swift'])
        with self.assertRaises(ValueError):
            saved_layout(self.root)
        self.assertIsNone(without_prompt_reference('path = ' + Path(retired).name + ';', retired))
        self.assertEqual(without_prompt_reference('unrelated', retired), 'unrelated')

    def test_prompt_edited_during_upgrade_rolls_back_other_changes(self):
        (self.root / 'old.swift').write_bytes(b'local edits')
        (self.root / 'main.dart').write_bytes(b'old')
        with self.assertRaises(ValueError):
            commit(self.root, {'main.dart': b'new'}, ('old.swift', b'generated'))
        self.assertEqual((self.root / 'main.dart').read_bytes(), b'old')
        self.assertEqual((self.root / 'old.swift').read_bytes(), b'local edits')

    def test_reject_untrusted_paths_and_lost_record(self):
        with self.assertRaises(ValueError):
            Layout('host_app', '../other', 'flutter')
        path = self.root / self.layout.path(CHANNEL)
        path.parent.mkdir(parents=True)
        path.touch()
        with self.assertRaises(ValueError):
            choose_layout(self.root, 'host_app', {}, namespace='another')
        self.save(publisher='../other.dart')
        with self.assertRaises(ValueError):
            saved_layout(self.root)

    def test_legacy_keeps_original_contract_and_outputs(self):
        path = self.root / START
        path.parent.mkdir(parents=True)
        path.touch()
        old = choose_layout(self.root, 'host_app', {'getx': 10})
        self.assertTrue(old.legacy)
        self.assertEqual(old.channel, 'ios_flutter/host')
        self.assertEqual(old.module, 'platform_v2')
        self.assertEqual(old.filenames['hot'], 'platform_hot.evc')
        self.assertEqual(tools_for(old)['tool/menu.dart'], (TOOLS / 'tool/menu.dart').read_text(encoding='utf-8'))

    def test_launch_and_native_registration_are_idempotent(self):
        main = "import 'package:flutter/widgets.dart';\nvoid main() {runApp(const MyApp());}"
        app = startup(main, self.layout)
        self.assertEqual(startup(app, self.layout), app)
        self.assertEqual(app.count('HarborRunLaunchGate('), 1)
        native = """class AppDelegate: FlutterAppDelegate {
  func application(didFinishLaunchingWithOptions options: Any?) -> Bool {
    GeneratedPluginRegistrant.register(with: self)
    return true
  }
}"""
        updated = delegate(native, self.layout)
        self.assertEqual(delegate(updated, self.layout), updated)
        self.assertEqual(updated.count('harborRunBridge.register('), 1)

    def test_privacy_source_and_html_inventory_do_not_expose_urls(self):
        self.prepare_fixture()
        self.write_source('AppStore/privacy.html', '<p>Privacy</p>')
        self.write_source('assets/zh/policy.htm', '<p>隐私</p>')
        self.write_source('build/Runner.app/privacy.html', '<p>old</p>')
        for values in ({}, {'PrivacyUrl': ''}, {'PrivacyUrl': ' \n\t'}, {'privacyurl': 'ignored'}):
            self.assertEqual(privacy_source(values), 'bundled_html')
        self.assertEqual(privacy_source({'PrivacyUrl': '$(APP_PRIVACY)'}), 'build_setting')
        self.assertEqual(privacy_source({'PrivacyUrl': False}), 'invalid_type')
        value = 'https://example.invalid/policy?a=1&secret=private'
        (self.root / PLIST).write_bytes(plistlib.dumps({'PrivacyUrl': value}))
        report = inspect(self.root)
        self.assertNotIn(value, json.dumps(report))
        self.assertEqual(report['privacy_policy'], {'source': 'configured_url', 'html_candidates': [
            'AppStore/privacy.html', 'assets/zh/policy.htm']})

    def test_privacy_migration_removes_the_original_call_and_matching_plist_only(self):
        old = 'https://example.invalid/privacy?a=1&b=2'
        code = f"""import 'package:url_launcher/url_launcher.dart';
Future<void> showPolicy() async {{
  await launchUrl(Uri.parse('{old}'), mode: LaunchMode.inAppWebView);
}}
"""
        self.write_source('lib/settings.dart', code)
        hit = next(hit for hit in scan(self.root) if hit['line'] == 3)
        self.assertIn('privacy', hit['signals'])
        self.assertIn('await_candidate', hit['signals'])
        with self.assertRaisesRegex(ValueError, 'migrate-privacy'):
            migrate_entries(code, [3], self.layout)
        result = migrate_entries(code, [3], self.layout, {3})
        self.assertNotIn(old, result)
        self.assertNotIn('launchUrl(', result)
        self.assertNotIn('ios_platform_runner', result)
        self.assertEqual(result.count('HarborRunBrowser.openPrivacyPolicy();'), 1)
        self.write_source('lib/settings.dart', result)
        self.assertFalse(any('await_candidate' in hit['signals'] for hit in scan(self.root)))
        retired = privacy_literals(code, {3})
        self.assertEqual(retired, {old})
        for fmt in (plistlib.FMT_BINARY, plistlib.FMT_XML):
            data = plistlib.dumps({'PrivacyUrl': old, 'Custom': 2}, fmt=fmt)
            updated = clear_retired_privacy_url(data, retired)
            self.assertEqual(plistlib.loads(updated), {'PrivacyUrl': '', 'Custom': 2})
            self.assertEqual(clear_retired_privacy_url(updated, retired), updated)
            for value in ('$(PRIVACY_URL)', 'https://example.invalid/new'):
                config = plistlib.dumps({'PrivacyUrl': value}, fmt=fmt)
                self.assertEqual(clear_retired_privacy_url(config, retired), config)

    def test_privacy_route_and_normal_web_entry_are_distinct(self):
        code = """import 'package:url_launcher/url_launcher.dart';
Future<void> showLinks() async {
  await Navigator.push(context, MaterialPageRoute(builder: (_) => PrivacyPage(url: legacyUrl)));
  await launchUrl(terms, mode: LaunchMode.inAppBrowserView);
}
"""
        result = migrate_entries(code, {3, 4}, self.layout, {3})
        self.assertNotIn('legacyUrl', result)
        self.assertEqual(privacy_literals(code, {3}), set())
        self.assertIn('HarborRunBrowser.openPrivacyPolicy();', result)
        self.assertIn('url: terms.toString()', result)
        self.assertIn('await launchUrl(terms,', result)
        self.assertEqual(result.count('isIosRunner'), 1)

    def test_privacy_resource_check_requires_a_nonempty_file_in_the_bundle(self):
        script = 'ios/Flutter/check_platform_resources.py'
        self.write_source(script, tools_for(self.layout)[script])
        bundle = self.root / 'Runner.app'
        bundle.mkdir()
        def run(*args):
            return subprocess.run([sys.executable, '-B', self.root / script, bundle, *args],
                                  capture_output=True).returncode
        self.assertEqual(run(), 0)
        self.assertNotEqual(run('--privacy-html', 'privacy.html'), 0)
        self.write_source('Runner.app/privacy.html', ' \n')
        self.assertNotEqual(run('--privacy-html', 'privacy.html'), 0)
        self.write_source('Runner.app/privacy.html', '<p>Privacy</p>')
        self.write_source('Runner.app/zh.lproj/privacy.html', '<p>隐私</p>')
        self.write_source('privacy.html', '<p>Outside</p>')
        self.assertEqual(run('--privacy-html', 'privacy.html', '--privacy-html', 'zh.lproj/privacy.html'), 0)
        self.assertNotEqual(run('--privacy-html', '../privacy.html'), 0)
        self.assertNotEqual(run('--privacy-html', bundle / 'privacy.html'), 0)
        self.write_source('Runner.app/forbidden.evc', 'module')
        self.assertNotEqual(run('--privacy-html', 'privacy.html'), 0)

    def test_migration_uses_own_channel_and_keeps_other_platform_branch(self):
        self.save()
        code = """import 'package:url_launcher/url_launcher.dart';
Future<void> help(Uri link) async {
  await launchUrl(link, mode: LaunchMode.inAppWebView);
}
"""
        file = self.root / 'lib/help.dart'
        file.parent.mkdir()
        migrated = migrate_entries(code, [3], self.layout)
        self.assertIn(self.layout.path(BROWSER)[4:], migrated)
        self.assertIn('HarborRunBrowser.open(', migrated)
        self.assertIn('await launchUrl(link, mode: LaunchMode.inAppWebView);', migrated)
        file.write_text(migrated, encoding='utf-8')
        for path in [*self.layout.swift_sources, self.layout.path(BROWSER), self.layout.path('platform_hot/main.dart')]:
            internal = self.root / path
            internal.parent.mkdir(parents=True, exist_ok=True)
            internal.write_text('WKWebView WebViewController launchUrl(')
        hits = scan(self.root)
        self.assertEqual(set(hit['file'] for hit in hits), {'lib/help.dart'})
        tags = [item for hit in hits for item in hit['signals']]
        self.assertEqual(tags.count('host'), 1)
        self.assertIn('other_platform_fallback', tags)
        self.assertNotIn('await_candidate', tags)


if __name__ == '__main__':
    unittest.main()
