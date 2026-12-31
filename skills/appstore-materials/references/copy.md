# 文案、网页和审核备注

## 通用写法

根据本次发行版本核对实际服务、权限、授权前后的数据处理、区域差异、网络依赖与审核路径。功能受远程配置影响时，交代影响和复现条件。已有计划未验证落地时仍按已确认事实处理，不能可靠描述时标记相关资料待核实。技术支持从实际使用问题写起。

## 商店字段

- 关键词以真实玩法、目标或用途为核心，约 15 个，去重，用半角逗号无额外空格拼接。避开应用名、公司名、竞品、无关热词和未提供的玩法。按 [App Store Connect 字段规范](https://developer.apple.com/help/app-store-connect/reference/app-information/platform-version-information/) 检查每词超过两个字符，总计不超过 100 个 UTF-8 字节，逗号也计入。优先换成更短的准确词，仍超限则减少数量并说明。
- 游戏描述不超过 2700 个字符（含标点、空格、换行）。首段说明玩家做什么，随后说明决策、目标、反馈与可反复体验的内容。普通应用用“应用描述”，介绍典型任务和用户收益。纯文本，不填充不存在的模式、奖品、排名或承诺。
- 宣传文本不超过 170 个字符，聚焦一个当前版本可体验的亮点。不要复制描述首段。

## 网页

两页都使用上架名，直接以正式版本面向用户发布，不署公司名。可按项目风格设计配色、背景、布局、分隔线和链接样式，确保手机和桌面均便于阅读。需要定制时，在临时 JSON 顶层用可选的 `page_css` 字符串为两页追加 CSS，例如 `"page_css": "main { max-width: 72ch; }"`。脚本会转义正文并生成独立的 UTF-8 单页和可点击邮箱。正文使用纯文本，不加图、卡片、导航、脚本、表单或外部资源。

- 标题、各节标题、正文、日期和联系方式均不得出现 `Draft for review`、`Contact email pending confirmation`、`TBD`、草稿、待确认等提示或同义翻译。不要把工作进度、上线状态、内部备注或占位符写给读者。发现旧文案含这些内容时，依据已知事实改写并重新校验。
- 本次任务若已指定联系邮箱，在每次写入和校验的 JSON 顶层填入 `email`，单独做一页时也一样。保留地址的大小写和 `+` 别名。用户更换邮箱时同步更新本次资料里的联系方式。联系小标题用页面语言写成“联系我们”或 `Contact`，正文可直接指向下方邮箱。
- 未指定邮箱时省略 `email` 或留空，无需询问。照常传入项目名 `name`，脚本生成 `support@项目名.com`，使用小写字母和数字，去掉空格、下划线等符号并保留内部连字符。项目名不含可用的英文字母时，优先使用英文上架名或 Bundle ID 末段。
- 技术支持页面简述如何获得帮助、常见问题或排查步骤，以及反馈时可提供的版本、设备和复现步骤。避免承诺未经确认的回复时限。
- 隐私协议仅针对目标正式版保留的数据处理，说明数据类别、收集方式、用途、共享对象与保护措施、保留期限或规则、撤回同意及删除请求、联系方式。若实际涉及 Facebook SDK、广告标识符或 ATT，写清用途、授权和拒绝后的行为。按实际收集与共享情况说明设备和网络信息，不杜撰用途、保留期限或第三方承诺。
- 两个 URL 使用项目或用户提供的公开完整链接。核实页面可访问、与应用和用途一致。无链接时保留空值，仅在 `资料.txt` 的网址字段标记待发布，不影响两份正式网页。能访问旧页面不代表本次本地更新已上线。

## 英文 App Review Notes

先按首次打开场景走一次流程。写成连贯的短文，只给操作步骤编号，避免把要求逐项翻译成六个问题。材料按以下自然顺序组织，可根据项目合并段落。

- 开头简述目标用户要解决的问题、用途、玩法或核心操作、可观察到的结果。紧接着说明是否登录、网络、权限、初始设置和必要准备。若要登录，核对有效审核账号是否已提供给专用字段。不要将真实凭据放入文件。
- 单独一段逐行写 `1. `、`2. ` 等，从启动写到完成一次操作并看到结果。使用真实英文界面按钮名和次序，处理首次引导和权限分支。无文字控件写位置和可识别图标。只有其他语言界面时，给英文位置和含义说明，明确语言，不把译文伪称为原按钮名。不要凭惯例编造 Play、Start 等。
- 按实际用途说明外部服务及相关限制，和隐私协议保持一致。核实不同发行地区的内容或功能差异，需要时给出可复现的验证步骤和材料说明。
- 无内购时明确写 `There are no in-app purchases.` 若核实存在内购，按实际说明内容、购买入口和用途。
- 全文纯英文、客观简洁，不加标题、Markdown、称呼、落款、宣传语或交付说明。段落间恰好一空行，同组步骤或服务之间只换行。总计至多 4000 个 UTF-8 字节。必须准确描述本次审核可见的功能、服务和差异，详见 [审核指南 2.3](https://developer.apple.com/app-store/review/guidelines/#accurate-metadata)。

## 写入与校验

用 Node.js 18+ 和 [materials.cjs](../scripts/materials.cjs)。在临时目录新建 UTF-8 JSON。以下为字段结构，按项目替换所有示意内容。`review` 为段落数组，使用 JSON 的 `\n` 分隔同一段内的行。每个 `sections` 子数组为小标题和正文，正文可用 `\n\n` 分段。网页标题应包含上架名。

```json
{
  "name": "项目名",
  "store_name": "上架名",
  "bundle_id": "com.example.application",
  "game": true,
  "lang": "en",
  "keywords": ["关键词之一", "关键词之二"],
  "description": "游戏或应用描述",
  "promo": "宣传文本",
  "privacy_url": "",
  "support_url": "",
  "email": "",
  "support": {
    "title": "上架名与技术支持标题",
    "sections": [["小标题", "支持正文"]],
    "contact": "Contact"
  },
  "privacy": {
    "title": "上架名与隐私协议标题",
    "sections": [["Ad measurement", "The app uses the Facebook SDK for ad attribution and to measure the effectiveness of its advertising campaigns."], ["其他小标题", "按实际情况写明 IDFA 的使用、共享、保留与删除等条款"]],
    "contact": "Contact"
  },
  "review": ["英文用途及准备要求", "1. 第一步\n2. 第二步", "The app uses the Facebook SDK for ad attribution and to measure the effectiveness of its advertising campaigns.", "The same content is available in all regions where the app is distributed. 继续用英文说明功能、监管、素材和内购情况"]
}
```

```text
node "<skill>/scripts/materials.cjs" write "<项目根目录>" "<临时目录>/copy.json"
node "<skill>/scripts/materials.cjs" check "<项目根目录>" "<临时目录>/copy.json"
```

- 已有不同内容时先比较并保留用户手工修改，确认属于本次更新再给 `write` 加 `--replace`。`check` 只读，对比磁盘内容并报告字数、字节数及待办。
- 脚本不会自行补写服务用途、权限或地区声明，需核对最终文案与实际功能和数据处理是否一致。
- 只做部分交付时，可省略无关页或 `review`，省略 `keywords` 时不写资料汇总。核对页面可见邮箱、链接目标和资料汇总一致。完整任务中缺项或网址待发布要向用户说明。
