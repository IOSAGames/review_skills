'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { readJob, requireValue: ensure } = require('./files.cjs');
const { checkPublicText } = require('./submission-copy.cjs');
const sizes = { iPhone: [1206, 2622], iPad: [2048, 2732] };
let sharp;
const rgb = /^#[0-9a-f]{6}$/i;
const pixel = fraction => Math.round(fraction);

// A caption and a contained, unmodified screenshot on an independent background.
async function compose(src, width, height, slide, dir, device, font) {
  const bg = slide.background?.[device] ?? slide.background ?? '#101221';
  ensure(typeof bg === 'string' && bg, '请指定有效背景');
  const base = rgb.test(bg)
    ? sharp({ create: { width, height, channels: 3, background: bg } })
    : sharp(path.resolve(dir, bg)).rotate().resize(width, height, { fit: 'cover' });
  const overlays = [];
  const title = slide.title?.trim();
  const top = pixel(height * (title ? 0.195 : 0.043));
  const space = height - top - pixel(height * 0.043);
  const shot = await sharp(src).rotate().resize(pixel(width * 0.9), space,
    { fit: 'inside' }).png().toBuffer({ resolveWithObject: true });
  const left = pixel((width - shot.info.width) / 2);
  const y = top + pixel((space - shot.info.height) / 2);
  if (title) {
    const ink = slide.color || '#ffffff';
    ensure(rgb.test(ink) && title.split('\n').length <= 2, '标题最多两行，颜色使用 #RRGGBB');
    const caption = title.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
    const text = '<span foreground="' + ink + '">' + caption + '</span>';
    const rendered = await sharp({ text: { text, font: font + ' 192', rgba: true, align: 'center' } })
      .png().toBuffer();
    const label = await sharp(rendered).resize(pixel(width * 0.88), pixel(height * 0.117),
      { fit: 'inside' }).png().toBuffer({ resolveWithObject: true });
    overlays.push({ input: label.data, left: pixel((width - label.info.width) / 2),
      top: pixel((y - label.info.height) / 2) });
  }
  overlays.push({ input: shot.data, left, top: y });
  const composed = await base.flatten({ background: '#101221' }).composite(overlays).png().toBuffer();
  return sharp(composed).removeAlpha();
}

async function render(slide, device, w, h, dir, font) {
  const name = slide[device];
  ensure(typeof name === 'string' && name.length, '缺少 ' + device + ' 对应的素材');
  const src = path.resolve(dir, name);
  const meta = await sharp(src).metadata();
  ensure(['png', 'jpeg', 'webp'].includes(meta.format) && (meta.pages || 1) === 1, '需要静态 PNG/JPEG/WebP 素材');
  let image;
  if (slide.layout === 'frame') {
    image = await compose(src, w, h, slide, dir, device, font);
  } else {
    ensure(!slide.title && !slide.background, '标题和背景只适用于 frame 排版');
    if (slide.layout === 'full') {
      const size = meta.autoOrient || meta;
      ensure(Math.abs((size.width / size.height) / (w / h) - 1) < 0.002,
        '整幅截图的比例与成品不符，请重新排版 ' + name);
    }
    image = sharp(src).rotate().resize(w, h, { fit: 'cover' }).flatten({ background: '#101221' });
  }
  return image.toColourspace('srgb').png().toBuffer();
}

async function main() {
  const { data, dir, action, file, save } = readJob('visuals.cjs');
  const runtime = path.join(require('node:os').homedir(), '.cache', 'codex-runtimes',
    'codex-primary-runtime', 'dependencies', 'node');
  try { sharp = require(require.resolve('sharp', { paths: [__dirname, runtime] })); }
  catch (err) { throw new Error('请使用带 sharp 的 Node.js 环境或设置 NODE_PATH\n' + err.message); }
  const devices = data.devices ?? Object.keys(sizes);
  ensure(Array.isArray(devices) && devices.length && new Set(devices).size === devices.length
    && devices.every(d => typeof d === 'string' && Object.hasOwn(sizes, d)), '请指定 Release 支持的 iPhone、iPad 设备');
  const phoneSize = data.iPhoneSize ?? '1206x2622';
  ensure(['1206x2622', '1320x2868'].includes(phoneSize), '不支持的 iPhoneSize');
  const outputs = new Map();
  const seen = new Map();
  async function add(name, slide, device, w, h) {
    const content = action === 'check' ? fs.readFileSync(file(name)) :
      await render(slide, device, w, h, dir, data.font || 'Arial Bold');
    const meta = await sharp(content).metadata();
    ensure(meta.format === 'png' && meta.width === w && meta.height === h &&
      !meta.hasAlpha && meta.space === 'srgb' && (meta.pages || 1) === 1, '尺寸、格式或透明度异常 ' + name);
    const pixels = await sharp(content).raw().toBuffer();
    const hash = crypto.createHash('sha256').update(pixels).digest('hex');
    ensure(!seen.has(hash), '重复图片 ' + name + ' / ' + seen.get(hash));
    seen.set(hash, name);
    outputs.set(name, content);
    console.log(name, w, h);
  }
  ensure(Array.isArray(data.slides) && data.slides.length === 5, '需要五组宣传图');
  const posters = data.slides.filter(slide => slide.layout === 'poster').length;
  ensure(posters <= (data.game === true ? 2 : 0), '仅游戏可含最多两组纯海报');
  for (const [i, slide] of data.slides.entries()) {
    ensure(['poster', 'frame', 'full'].includes(slide.layout), '第 ' + (i+1) + ' 组排版类型不正确');
    if (slide.title) checkPublicText(slide.title, '第 ' + (i+1) + ' 组宣传图的标题');
    for (const device of devices) {
      const large = device === 'iPhone' && phoneSize === '1320x2868';
      const [w, h] = large ? [1320, 2868] : sizes[device];
      const stem = 'images/' + (large ? 'iPhone-1320x2868' : device) + '/0' + (i+1);
      const poster = slide.layout === 'poster';
      const other = stem + (poster ? '.png' : '-poster.png');
      ensure(!fs.existsSync(file(other)), '发现同序号旧文件，请先保留到其他位置 ' + other);
      await add(stem + (poster ? '-poster.png' : '.png'), slide, device, w, h);
    }
  }
  if (posters) console.warn('纯海报组数', posters, '仅用于宣传，请与商店截图区分');
  if (action === 'write') save(outputs);
  else console.log('已核验 PNG 文件数', outputs.size);
}
main().catch(err => { console.error(err.message); process.exitCode = 1; });
