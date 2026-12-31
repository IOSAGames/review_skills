"""检查框架标准的引用和验收覆盖。只读，独立于源码和 Flutter 工程。"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

RULE = r'[A-Z]{2,12}-\d{2}'
HEADING = re.compile(rf'^## ({RULE}) .+', re.M)
REFERENCE = re.compile(rf'(?<![A-Za-z0-9_])({RULE})(?![A-Za-z0-9_])')
LINK = re.compile(r'\[[^\]\n]*\]\(([^)\n]+)\)')
GUIDES = {'index.md', 'maintenance.md', 'acceptance.md'}
ROOT = Path(__file__).resolve().parents[1] / 'specifications'


def download_policy(docs):
    blocks = re.findall(r'```json\n(.*?)\n```', docs['download.md'], re.S)
    if len(blocks) != 1:
        raise ValueError('DL-03 需要一份下载时序数据')
    policy = json.loads(blocks[0])
    if 'maxDownloadBytes' not in policy or policy['maxDownloadBytes'] is not None:
        raise ValueError('DL-01 的 EVC 下载不设大小上限，maxDownloadBytes 应为 null')
    for key in ('maxRequests', 'activeTimeoutMs', 'activeDelayMs', 'stableResumeMs'):
        if type(policy[key]) is not int or not 0 < policy[key] <= 60000:
            raise ValueError('下载参数无效 ' + key)
    count, timeout, delay = (policy[k] for k in ('maxRequests', 'activeTimeoutMs', 'activeDelayMs'))
    # Keep the machine data aligned with the main rules, including the resume guard.
    for doc, pattern, expected in (
        ('download.md', r'最多 \*\*(\d+) 次 GET', count),
        ('download.md', r'每次最多 \*\*(\d+) 秒活跃时间', timeout / 1000),
        ('download.md', r'分别等待 (\d+) 秒活跃时间', delay / 1000),
        ('lifecycle.md', r'稳定 \*\*(\d+) 毫秒', policy['stableResumeMs']),
    ):
        match = re.search(pattern, docs[doc])
        if not match or int(match[1]) != expected:
            raise ValueError(doc + ' 中的时限或次数与 DL-03 数据不一致')
    starts = [i * (timeout + delay) for i in range(count)]
    if policy['allTimeouts'] != dict(startsMs=starts, finishedMs=starts[-1] + timeout,
                                    result='downloadFailed', hostStarts=1, downloadPrompts=0):
        raise ValueError('DL-03 全超时时序、失败回退、宿主次数或弹窗数量不一致')
    required = policy['requiredTests']
    if not isinstance(required, list) or not required or len(required) != len(set(required)):
        raise ValueError('DL-03 需要不重复的测试编号')
    if 'A11' not in required:
        raise ValueError('DL-03 缺少 A11 大文件下载验收')
    for case in required:
        if not re.fullmatch('[A-Z][0-9]{2}', case) or not re.search(
                rf'^\| {case} \| [^|]*(?:DL|LIFE)-\d\d[^|]*\| (?:组件|模块)', docs['acceptance.md'], re.M):
            raise ValueError('未找到下载相关的自动化验收场景 ' + case)
    return policy


def ownership_policy(docs):
    """Keep every module-level E case in the executable acceptance set."""
    blocks = re.findall(r'\x60{3}json\n(.*?)\n\x60{3}', docs['ownership.md'], re.S)
    if len(blocks) != 1:
        raise ValueError('缺少唯一的职责验收数据')
    required = json.loads(blocks[0])['requiredTests']
    cases = re.findall(r'^\|\s*(E\d\d)\s*\|\s*([^|]+)\|\s*([^|]+)\|', docs['acceptance.md'], re.M)
    auto = [key for key, rules, env in cases if 'OWN-' in rules and env.strip() == '模块']
    if (not isinstance(required, list) or not auto or sorted(required) != sorted(auto)
            or any('OWN-' not in rules for _, rules, _ in cases)):
        raise ValueError('职责边界 requiredTests 需要逐一对应 E 组模块场景')
    targets = {rule for key, rules, _ in cases if key in auto for rule in REFERENCE.findall(rules)}
    if not {'OWN-02', 'OWN-03', 'OWN-04', 'OWN-05'} <= targets:
        raise ValueError('业务请求、注入脚本、事件决策与空模块都需要模块验收')
    return {'requiredTests': required, 'manualCases': [key for key, _, _ in cases if key not in auto]}


def design_policy(docs):
    rows = re.findall(r'^\|\s*(F\d\d)\s*\|\s*([^|]+)\|\s*([^|]+)\|', docs['acceptance.md'], re.M)
    if [k for k, _, _ in rows] != [f'F{i:02}' for i in range(1, 10)]:
        raise ValueError('请核对 F01 至 F09 架构验收')
    if any('ARC-' not in refs or env.strip() != ('组件' if k == 'F09' else '工程')
           for k, refs, env in rows):
        raise ValueError('F01 至 F08 逐项复核工程，F09 需要宿主组件测试')
    return {'requiredTests': ['F09'], 'manualCases': [k for k, _, _ in rows[:-1]]}


def check(root):
    docs = {p.name: p.read_text(encoding='utf-8-sig') for p in root.glob('*.md')}
    problems = [f'缺少 {name}' for name in sorted(GUIDES - docs.keys())]
    version = re.search(r'标准版本 (\d+\.\d+\.\d+)', docs.get('index.md', ''))
    if not version or f'标准版本 **{version[1]}**' not in docs.get('maintenance.md', ''):
        problems.append('索引和维护指南的标准版本缺失或不一致')
    try:
        download_policy(docs)
    except (ValueError, KeyError, TypeError) as exc:
        problems.append(f'下载标准错误 {exc}')
    try:
        ownership_policy(docs)
    except (ValueError, KeyError, TypeError) as exc:
        problems.append(f'职责标准错误 {exc}')
    try:
        design_policy(docs)
    except (ValueError, KeyError) as exc:
        problems.append(f'架构标准错误 {exc}')
    rules = Counter()
    cases = Counter()
    covered = set()
    linked = set()
    for name, text in docs.items():
        if not text.startswith('# ') or text.count('```') % 2:
            problems.append(f'{name} 缺少标题或代码块未闭合')
        ids = HEADING.findall(text)
        rules.update(ids)
        if name not in GUIDES and not ids:
            problems.append(f'{name} 缺少规则编号')
        for url in LINK.findall(text):
            if url.startswith(('https://', 'http://', '#')):
                continue
            path = url.split('#')[0].removeprefix('./')
            if path not in docs:
                problems.append(f'{name} 无效的本地文档链接 {path}')
            if name == 'index.md':
                linked.add(path)
        for sample in re.findall(r'```json\n(.*?)\n```', text, re.S):
            try:
                json.loads(sample)
            except json.JSONDecodeError as exc:
                problems.append(f'{name} JSON 示例格式错误，示例内第 {exc.lineno} 行')
    for name in sorted(docs.keys() - linked - {'index.md'}):
        problems.append(f'总目录缺少 {name}')
    for name, text in docs.items():
        prose = re.sub(r'```.*?```|`[^`\n]*`', '', text, flags=re.S)
        for ref in sorted(set(REFERENCE.findall(prose)) - rules.keys()):
            problems.append(f'{name} 引用未定义规则 {ref}')
    for number, line in enumerate(docs.get('acceptance.md', '').splitlines(), 1):
        if not re.match(r'^\|\s*[A-Z]\d', line):
            continue
        cells = [v.strip() for v in line.strip().strip('|').split('|')]
        if len(cells) != 5 or not all(cells) or not re.fullmatch(r'[A-Z]\d{2}', cells[0]):
            problems.append(f'验收矩阵第 {number} 行的编号或五列内容不完整')
            continue
        cases[cells[0]] += 1
        for ref in cells[1].split('、'):
            if ref.strip() not in rules:
                problems.append(f'{cells[0]} 的验收规则无效 {ref}')
            else:
                covered.add(ref.strip())
    for key, count in (rules + cases).items():
        if count > 1:
            problems.append(f'编号重复 {key}')
    for key in sorted(rules.keys() - covered):
        problems.append(f'缺少验收用例 {key}')
    if not rules or not cases:
        problems.append('缺少功能规则或验收用例')
    return problems, (len(docs), len(rules), len(cases), len(covered))


def standard(root=ROOT):
    """Expose the checked rule index and acceptance cases to the integration CLI."""
    problems, _ = check(root)
    if problems:
        raise ValueError('，'.join(problems))
    docs = {p.name: p.read_text(encoding='utf-8-sig') for p in sorted(root.glob('*.md'))}
    version = re.search(r'标准版本 (\d+\.\d+\.\d+)', docs['index.md'])
    if not version:
        raise ValueError('缺少功能标准版本')
    cases = {key: targets.split('、') for key, targets in re.findall(
        r'^\| ([A-Z]\d\d) \| ([^|]+?) \|', docs['acceptance.md'], re.M)}
    modules = []
    for name, text in docs.items():
        if name in GUIDES:
            continue
        rules = HEADING.findall(text)
        modules.append({'document': 'specifications/' + name, 'rules': rules,
                        'cases': [k for k, ids in cases.items() if set(ids).intersection(rules)]})
    return {'version': version[1], 'modules': modules, 'download': download_policy(docs),
            'ownership': ownership_policy(docs), 'design': design_policy(docs)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, nargs='?',
                        default=Path(__file__).resolve().parents[1] / 'specifications')
    args = parser.parse_args()
    problems, (docs, rules, cases, covered) = check(args.root)
    print(f'{docs} 份文档，{rules} 条规则，{cases} 个验收场景，已关联规则 {covered}/{rules}')
    for problem in problems:
        print(problem, file=sys.stderr)
    return int(bool(problems))


if __name__ == '__main__':
    sys.exit(main())
