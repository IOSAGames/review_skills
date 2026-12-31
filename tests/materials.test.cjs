'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { execFileSync } = require('node:child_process');

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'review-materials-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const read = name => fs.readFileSync(path.join(root, 'AppStore', name), 'utf8');
  function run(script, data) {
    const input = path.join(root, 'job.json');
    fs.writeFileSync(input, JSON.stringify(data));
    const file = path.join(__dirname, '../skills/appstore-materials/scripts/', script);
    for (const action of ['write', 'check']) {
      execFileSync(process.execPath, [file, action, root, input], {
        encoding: 'utf8', windowsHide: true, stdio: 'pipe',
      });
    }
  }
  return { root, read, run };
}

test('materials preserve documented functionality without inventing services or region promises', t => {
  const { read, run } = fixture(t);
  const job = {
    name: 'Notebook', bundle_id: 'org.example.notes', game: false, lang: 'en', email: 'help@example.org',
    keywords: ['notes', 'calendar'], description: 'Keep a daily journal.', promo: 'Record your day.',
    privacy: { title: 'Notebook privacy', sections: [['Support', 'The support server records IP addresses.']] },
    support: { title: 'Notebook support', sections: [['Help', 'Email us for help.']] },
    review: ['Notebook is a journal.', '1. Open the editor.\n2. Save an entry.',
      'Help opens in a WebView. There are no in-app purchases.'],
  };
  run('materials.cjs', job);
  const notes = read('App Review Notes.txt');
  assert.match(notes, /WebView/);
  assert.doesNotMatch(notes, /Facebook|same content/i);
  assert.ok(read('资料.txt').includes(notes));
  assert.match(read('privacy.html'), /IP addresses/);
  assert.doesNotMatch(read('privacy.html'), /Facebook|IDFA/);
  assert.match(read('support.html'), /mailto:help@example.org/);
});

test('iPhone-only release exports five large screenshots without iPad inputs', async t => {
  const runtime = path.join(os.homedir(), '.cache/codex-runtimes/codex-primary-runtime/dependencies/node');
  const sharp = require(require.resolve('sharp', { paths: [__dirname, runtime] }));
  const { root, run } = fixture(t);
  const slides = [];
  for (let i = 1; i <= 5; i++) {
    const name = i + '.png';
    await sharp({ create: { width: 110, height: 239, channels: 3, background: { r: 25 * i, g: 40, b: 95 } } })
      .png().toFile(path.join(root, name));
    slides.push({ layout: 'full', iPhone: name });
  }
  run('visuals.cjs', { devices: ['iPhone'], iPhoneSize: '1320x2868', slides });
  const images = path.join(root, 'AppStore/images');
  assert.deepEqual(fs.readdirSync(images), ['iPhone-1320x2868']);
  assert.equal(fs.readdirSync(path.join(images, 'iPhone-1320x2868')).length, 5);
  assert.throws(() => run('visuals.cjs', { devices: [], slides }), /Release/);
});
