'use strict';
const { requireValue: ensure } = require('./files.cjs');

// Catch speculative wording, not mentions of supported languages or distribution regions.
function hasSpeculativeTransfer(text) {
  const en = /\b(?:may|might|could)\s+(?:also\s+)?(?:send|transmit|upload|share|collect)\s+(?:(?:your|the|user|device|system|preferred)(?:['’]s)?\s+){0,4}(?:locale|language|region|country code|time[\s_-]*zone)\b/i;
  const zh = /(?:可能|或许|或許)(?:会|會)?(?:发送|發送|传输|傳輸|上传|上傳|上报|上報|共享|收集)(?:(?:用户|用戶|设备|裝置|設備|系统|系統|您|你)的?){0,3}(?:语言|語言|地区|地區|区域|區域|时区|時區)/;
  return en.test(text) || zh.test(text);
}

function checkPublicText(text, field) {
  ensure(!hasSpeculativeTransfer(text),
    field + ' 含推测性传输描述。请核对目标版本的实际数据处理和生效条件。');
}

function checkPageText(fields, page, email) {
  // Check each visible field before HTML escaping, including the title and contact heading.
  const unfinished = [
    /\b(?:draft (?:for|version|only|copy|privacy|policy|support|technical)|(?:working|preliminary|unpublished|policy|notice|support|is a) draft)\b/i,
    /(?:^|[\[(|:–—-]\s*)draft(?:$|\s*[\])|:–—-])/i,
    /\b(?:for (?:internal )?review only|not for publication|placeholder|tbd|tbc|coming soon)\b/i,
    /^(?:TODO|FIXME)(?:$|\s*[:–—-])/i,
    /\b(?:(?:pending|awaiting) (?:final )?(?:confirmation|approval|review|verification)|to be (?:confirmed|provided|determined|updated)|not yet (?:confirmed|verified))\b/i,
    /\b(?:contact|e-?mail|address)(?: is| *[:-])? *(?:pending|unconfirmed|unverified)\b/i,
    /草案|草稿版|初稿|待定|待(?:发布|發佈|上线|上線|审核|審核|确认|確認|核实|核實|补充|補充|完善|填写|填寫)|(?:暂|暫)未(?:确定|確定|提供)|尚未(?:确认|確認)|仅供(?:审阅|审核|内部)|占位符/,
    /(?:^|[【(: -]|协议|協議|政策|支持|支援|声明|为|為|是)草稿(?:$|[】): 。,、-])/,
    /\{\{[^{}]+\}\}|[\[{<](?:insert |your )?(?:(?:contact|support)[ _-])?(?:e-?mail|date|app name|project name|邮箱|日期|项目名)[\]}>]/i,
  ];
  for (const value of fields) {
    const text = value.normalize('NFKC').replace(/\s+/g, ' ').trim();
    ensure(!unfinished.some(pattern => pattern.test(text)),
      page + ' 含未定稿标记或占位文案，请改写为面向用户的正式内容并重新生成。');
    const addresses = text.match(/[\w.!#$%&'*+/=?^`{|}~-]+@(?:[a-z0-9-]+\.)+[a-z0-9-]+/gi) || [];
    ensure(addresses.every(address => address.toLowerCase() === email.toLowerCase()),
      page + ' 中的邮箱与本次联系邮箱不一致，请使用页面自带的联系入口。');
  }
}

module.exports = { checkPublicText, checkPageText };
