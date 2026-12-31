'use strict';
const fs = require('node:fs');
const path = require('node:path');

function requireValue(ok, reason) {
  if (!ok) throw new Error(reason);
}

function readJob(script) {
  const [action, root, input, ...flags] = process.argv.slice(2);
  requireValue(['write', 'check'].includes(action) && root && input &&
    (!flags.length || (action === 'write' && flags.length === 1 && flags[0] === '--replace')),
    'node ' + script + ' write|check PROJECT INPUT.json [--replace]');
  const project = fs.realpathSync(root);
  requireValue(fs.statSync(project).isDirectory(), '项目根目录不存在');
  const data = JSON.parse(fs.readFileSync(input, 'utf8').replace(/^\uFEFF/, ''));
  const out = path.join(project, 'AppStore');
  const file = relative => {
    let current = project;
    for (const part of ['AppStore', ...relative.split('/')]) {
      current = path.join(current, part);
      const stat = fs.lstatSync(current, { throwIfNoEntry: false });
      requireValue(!stat?.isSymbolicLink(), '输出路径包含链接，请核对 ' + current);
    }
    return current;
  };
  function save(files) {
    requireValue(files.size, '没有选择要输出的文件');
    const changes = [];
    for (const [name, content] of files) {
      const target = file(name);
      const exists = fs.existsSync(target);
      if (exists && fs.readFileSync(target).equals(Buffer.from(content))) continue;
      requireValue(action === 'write', '文件缺失或与输入不一致 ' + target);
      requireValue(!exists || flags.includes('--replace'), '文件已有不同内容，请先核对 ' + target);
      changes.push([target, content]);
    }
    for (const [target, content] of changes) {
      fs.mkdirSync(path.dirname(target), { recursive: true });
      const temp = target + '.' + require('node:crypto').randomUUID() + '.tmp';
      try {
        fs.writeFileSync(temp, content, { flag: 'wx' });
        fs.renameSync(temp, target);
      } finally {
        fs.rmSync(temp, { force: true });
      }
    }
    console.log(action, out, '文件数', files.size, '变更', changes.length);
  }
  return { data, action, file, save, project, dir: path.dirname(path.resolve(input)) };
}

module.exports = { readJob, requireValue };
