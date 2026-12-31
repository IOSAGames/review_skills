"""Bind the shared, offline build tools to a project's existing identity."""
import re
from pathlib import Path

from project_layout import CONTRACT, PUBLISHER

TOOLS = Path(__file__).resolve().parents[1] / 'assets/toolchain'
FILES = (
    'tools.cmd', 'tool/config.json', 'tool/build_platform.dart', 'tool/build_ios.dart',
    'tool/ios_plist.dart', 'tool/menu.dart', 'tool/platform_files.dart', 'tool/sync_ios_config.dart',
    'ios/Flutter/check_platform_resources.py', 'ios/Flutter/configure_info_plist.py',
)


def tools_for(layout):
    paths = {'platform_app': layout.modules['app'], 'platform_hot': layout.modules['hot'],
             'platform.evc': layout.filenames['app'], 'platform_hot.evc': layout.filenames['hot']}
    pattern = re.compile(r'\b(?:' + '|'.join(map(re.escape, sorted(paths, key=len, reverse=True))) + r')\b')
    out = {'tools.cmd': (TOOLS / 'tools.cmd').read_bytes()}
    for path in FILES[1:]:
        text = (TOOLS / path).read_text(encoding='utf-8-sig')
        text = pattern.sub(lambda m: paths[m[0]], text)
        if path == 'tool/build_platform.dart':
            for source in (CONTRACT, PUBLISHER):
                original = 'package:ios_flutter/' + source[4:]
                if text.count(original) != 1:
                    raise ValueError('检查编译工具导入 ' + original)
                text = text.replace(original, 'package:' + layout.package + '/' + layout.path(source)[4:])
        out[path] = text
    return out


def constants(layout, public):
    # Shared protocol literals only. No executable implementation is installed.
    return {
        layout.path(PUBLISHER): f"const platformPublisherKey = '{public}';\n",
        layout.path(CONTRACT): (f"const modulePackage = '{layout.module}';\n"
                                "const moduleLibrary = 'package:$modulePackage/main.dart';\n"
                                "const moduleEntrypoint = 'initialization';\n"),
    }
