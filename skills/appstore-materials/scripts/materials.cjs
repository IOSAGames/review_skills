'use strict';
const { basename } = require('node:path');
const { domainToASCII } = require('node:url');
const { readJob, requireValue: ensure } = require('./files.cjs');
const { checkPublicText, checkPageText } = require('./submission-copy.cjs');

function clean(value, label, multiline = false) {
  ensure(typeof value === 'string' && value.trim(), '缺少 ' + label);
  const result = value.trim().replace(/\r\n?/g, '\n').replace(/[ \t]+$/gm, '');
  ensure(multiline || !result.includes('\n'), label + ' 只能写一行');
  ensure(!/\n[ \t]*\n[ \t]*\n/.test(result), label + ' 内部至多留一空行');
  return result;
}

function link(value, label) {
  if (!value?.trim()) {
    console.warn('待发布或待提供 ' + label);
    return '待发布（请补充公开网址）';
  }
  const v = clean(value, label);
  const url = new URL(v);
  ensure(/^https?:\/\//i.test(v) && !/\s/.test(v) && !url.username && !url.password &&
    !/^(localhost|127\..*|\[::1\])$/i.test(url.hostname), '请提供公开网址 ' + label);
  return v;
}

function reviewNotes(paragraphs) {
  ensure(Array.isArray(paragraphs) && paragraphs.length >= 2, 'review 需要多个英文段落');
  const parts = paragraphs.map(p => clean(p, 'review', true));
  checkPublicText(parts.join('\n'), '审核备注');
  const notes = parts.join('\n\n');
  ensure(/[a-z]/i.test(notes) && !/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u.test(notes),
    '审核备注需使用英文');
  ensure(!/^(?:\s*#|\s*[-*•]\s)|\*\*|`|<\/?[a-z][^>]*>|\[[^\]]+\]\(/im.test(notes),
    '审核备注需使用纯文本');
  const steps = [...notes.matchAll(/^(\d+)[.)] +\S/gm)];
  ensure(steps.length >= 2 && steps.every((step, i) => Number(step[1]) === i + 1),
    '步骤请从 1 开始逐行连续编号');
  ensure(/in[- ]app purchases?|\bIAPs?\b/i.test(notes), '请明确说明内购情况');
  const bytes = Buffer.byteLength(notes);
  ensure(bytes <= 4000, '审核备注超过 4000 字节');
  console.log('审核备注字节数', bytes, '操作步骤', steps.length);
  return notes;
}

function escapeHtml(s) {
  return s.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
}

function supportEmail(data, project) {
  const provided = data.email ?? '';
  ensure(typeof provided === 'string', 'email 应为单个联系邮箱地址');
  const email = provided.trim();
  if (email) {
    const [local, domain = '', ...extra] = email.split('@');
    const labels = domainToASCII(domain).split('.');
    const validLocal = /^[\p{L}\p{M}\p{N}.!#$%&'*+/=?^_`{|}~-]+$/u.test(local) && !/^\.|\.\.|\.$/.test(local);
    const validDomain = /^[\p{L}\p{M}\p{N}.-]+$/u.test(domain) && labels.length > 1 &&
      labels.every(label => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(label));
    ensure(!extra.length && validLocal && validDomain, 'email 格式有误，请提供单个联系邮箱地址');
    return email;
  }
  const names = [data.name, data.store_name, data.bundle_id?.split('.').at(-1)]
    .filter(s => typeof s === 'string' && s.trim())
    .map(s => s.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase());
  if (!names.length) names.push(basename(project).toLowerCase());
  for (const name of names) {
    const label = name.replace(/[^a-z0-9-]/g, '').replace(/^-+/, '').slice(0, 63).replace(/-+$/, '');
    if (label && (/[a-z]/.test(label) || !/\p{L}/u.test(name))) return 'support@' + label + '.com';
  }
  // Keep a non-Latin name usable when no Latin identifier is available.
  for (const name of names) {
    const label = domainToASCII(name.replace(/[^\p{L}\p{N}]/gu, '') + '.com').split('.')[0];
    if (label && label.length <= 63) return 'support@' + label + '.com';
  }
  throw new Error('无法生成域名，请从发布配置中读取项目名或 Bundle ID。');
}

function page(info, key, lang, email, pageCss = '') {
  ensure(/^[a-z]{2,3}(?:-[a-z0-9]{2,8})*$/i.test(lang), '请指定 lang，例如 en 或 zh-Hans');
  ensure(typeof pageCss === 'string' && !/<\/style|@import|url\s*\(/i.test(pageCss),
    'page_css 请使用独立的 CSS 样式，不含 HTML 标签或外部资源');
  const title = escapeHtml(clean(info.title, key + '.title'));
  const defaultContact = /^zh-(?:Hant|TW|HK|MO)\b/i.test(lang) ? '聯絡我們'
    : /^zh\b/i.test(lang) ? '联系我们' : 'Contact';
  const contactText = clean(info.contact?.trim() || defaultContact, key + '.contact');
  const contact = escapeHtml(contactText);
  ensure(Array.isArray(info.sections) && info.sections.length, '缺少 ' + key + '.sections');
  ensure(info.sections.every(row => Array.isArray(row) && row.length === 2), 'sections 每项应为 [标题, 正文]');
  const rows = info.sections;
  const sections = rows.map((row) => {
    const heading = escapeHtml(clean(row[0], '小标题'));
    const body = clean(row[1], '正文', true).split('\n\n')
      .map(p => '<p>' + escapeHtml(p).replaceAll('\n', '<br>') + '</p>').join('\n');
    return '<h2>' + heading + '</h2>\n' + body;
  }).join('\n');
  const copy = [title, sections, contact].join(' ');
  checkPageText([info.title, ...rows.flat(), contactText], key + '.html', email);
  checkPublicText(copy, key + '.html');
  const mail = escapeHtml(email);
  const target = escapeHtml(email.replace(/[%?#&]/g, encodeURIComponent));
  return `<!doctype html>
<html lang="${lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title>
<style>
:root { color-scheme: light dark; --paper: #fafbf9; --ink: #26383b; --accent: #006962; --line: #c9d9d5; }
@media (prefers-color-scheme: dark) {
  :root { --paper: #122021; --ink: #e6f0ee; --accent: #81ded0; --line: #3d5554; }
}
body { margin: 0; background: var(--paper); color: var(--ink); font: 1.0625rem/1.7 system-ui, sans-serif; overflow-wrap: anywhere; }
main { max-width: 66ch; margin: auto; padding: clamp(2rem, 7vw, 5rem) clamp(1.25rem, 5vw, 3rem); }
h1 { margin: 0; padding-bottom: .65em; border-bottom: 1px solid var(--line); font-size: clamp(1.85rem, 5vw, 2.5rem); line-height: 1.2; text-wrap: balance; }
h2 { color: var(--accent); font-size: 1.25rem; line-height: 1.35; margin: 1.65em 0 .45em; }
p { margin: 0 0 1em; }
a { color: var(--accent); text-underline-offset: .2em; }
a:focus-visible { outline: 2px solid currentColor; outline-offset: 4px; }
${pageCss.trim()}
</style>
</head>
<body>
<main>
<h1>${title}</h1>
${sections}
<h2>${contact}</h2>
<p><a href="mailto:${target}">${mail}</a></p>
</main>
</body>
</html>
`;
}

function summary(d, email, notes) {
  const name = clean(d.name, '项目名');
  const id = clean(d.bundle_id, '包名');
  ensure(/^[a-z0-9-]+(?:\.[a-z0-9-]+)*$/i.test(id), '请解析 iOS Bundle ID');
  ensure(typeof d.game === 'boolean', '请指定 game 为 true 或 false');
  ensure(Array.isArray(d.keywords) && d.keywords.length, 'keywords 必须是非空数组');
  const words = d.keywords.map(k => clean(k, '关键词'));
  ensure(words.every(k => [...k].length > 2 && !/[,，]/.test(k)), '每词需超过两个字符且不含逗号');
  ensure(new Set(words.map(k => k.toLowerCase())).size === words.length, '关键词有重复');
  const keywords = words.join(',');
  const bytes = Buffer.byteLength(keywords);
  const desc = clean(d.description, '描述', true);
  const promo = clean(d.promo, '宣传文本', true);
  checkPublicText([keywords, desc, promo].join('\n'), '商店文案');
  console.log('关键词数', words.length, '关键词字节数', bytes, '描述字符数', [...desc].length, '宣传字符数', [...promo].length);
  if (words.length < 13 || words.length > 17) console.warn('请核对关键词数量与字节限制，目标约 15 个');
  ensure(bytes <= 100, '关键词超过 100 字节');
  ensure([...desc].length <= 2700 && [...promo].length <= 170, '描述或宣传文本超出 2700 / 170 字符限制');
  const fields = [['项目名', name]];
  if (d.store_name && d.store_name !== name) fields.push(['上架名', clean(d.store_name, '上架名')]);
  fields.push(['包名', id], ['关键词', keywords], [d.game ? '游戏描述' : '应用描述', desc],
    ['宣传文本', promo], ['隐私协议网址', link(d.privacy_url, '隐私协议网址')],
    ['技术支持网址', link(d.support_url, '技术支持网址')], ['技术支持邮箱', email]);
  if (notes) fields.push(['App Review Notes', notes]);
  return fields.map(([label, value]) => label + '\n' + value).join('\n\n\n') + '\n';
}

function main() {
  const { data: d, project, save } = readJob('materials.cjs');
  const output = new Map();
  const notes = d.review ? reviewNotes(d.review) : null;
  if (notes) output.set('App Review Notes.txt', notes);
  if (d.keywords || d.privacy || d.support) {
    const mail = supportEmail(d, project);
    if (d.keywords) output.set('资料.txt', summary(d, mail, notes));
    for (const key of ['support', 'privacy']) {
      if (d[key]) output.set(key + '.html', page(d[key], key, d.lang, mail, d.page_css));
    }
  }
  save(output);
}
try { main(); } catch (err) { console.error(err.message); process.exitCode = 1; }
