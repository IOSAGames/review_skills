# 宣传图

## 从实际素材开始

1. 查找项目提供的截图、录屏关键帧、角色、场景、美术源文件和可用授权。优先核对本次发行版本，避开真实个人信息、调试信息和测试广告。按能力在对应尺寸的模拟器、真机或项目可运行的同版界面取得真实画面。无法取得时，列明还需哪些页面与设备的截图，先做其余资料。不要伪造界面，不能拉伸手机画面充当平板截图。
2. 为五张图安排不同主题，只为 Release 实际支持的设备各出一版，顺序对应。例如第一张展示核心操作，第二张展示一次关键选择，第三张展示完成反馈，后两张取真实的变化或挑战。每张只讲一个重点，标题短而具体，保留玩法区、状态和按钮。选择用户正常使用中的画面，检查标题和画面内文字，确保与实际发行功能一致。各设备分别构图，避免文字贴边、错误裁剪、黑边和重复图。
3. 有足够截图时优先五组使用中画面。游戏允许其中最多两组为不带截图的独立游戏海报，成品文件名以 `-poster.png` 结尾。其余至少三组展示实际操作。非游戏全部用应用使用场景。海报只用于宣传，[审核指南 2.3.3](https://developer.apple.com/app-store/review/guidelines/#accurate-metadata) 要求商店截图展示实际使用。
4. iPhone 1206 × 2622 是中屏规格。对照 [截图规格](https://developer.apple.com/help/app-store-connect/reference/app-information/screenshot-specifications/) 与当前提交界面检查适用的大屏栏位，例如 1320 × 2868 或 1284 × 2778。若还需要大屏图，在交付时指出，不能擅自替换用户指定尺寸。iPad 按 2048 × 2732 出图。若应用不支持该设备，说明适用性，不冒充可提交的原生界面。

## 视觉方向

- 游戏海报借用类老虎机美术的光泽、饱和宝石色、暖金高光、立体描边、舞台灯光和庆祝感。围绕项目真实主题选用，禁止出现老虎机、转轴、拉杆、连线、777、JACKPOT、筹码、下注、现金奖励、赌场标识等博彩元素或暗示。非游戏遵循产品视觉。
- 需要原创画面时用可用的图像生成工具，从项目参考图提取造型、配色和材质，制作竖版背景或完整海报。背景预留标题和实拍界面区域，不让模型重绘游戏 UI。画面上的文字优先后期排版。生成完成后取得真实本地文件，逐一查看。没有生成能力时，可用已有授权美术和真实截图排版，不交付空白占位图或仅提示词。

## 精确导出

输入 devices 数组，使用任务中的 local.screenshotDevices 或从主应用 Release 目标核对设备。只支持 iPhone 时传 ["iPhone"]，无需任何 iPad 素材。未传 devices 的历史任务仍输出两种设备。iPhoneSize 可指定 "1320x2868" 写入 AppStore/images/iPhone-1320x2868/，默认 "1206x2622" 写入 images/iPhone/。iPad 使用 images/iPad/。回传商店截图需要每种发行设备五张实际画面，纯海报不计入。保留其他目录的历史文件。

用 [visuals.cjs](../scripts/visuals.cjs) 完成排版和批量导出。该脚本使用 Node.js 与 sharp，自动查找本机 Codex 运行环境。缺少依赖时可从临时目录提供 `NODE_PATH` 或改用现有排版工具并手动核验格式，不更改项目依赖。下面是游戏示例，路径相对于临时 JSON 所在目录。

```json
{
  "devices": ["iPhone", "iPad"],
  "game": true,
  "font": "Arial Bold",
  "slides": [
    {"layout":"full", "iPhone":"phone/01.png", "iPad":"pad/01.png"},
    {"layout":"frame", "iPhone":"phone/02.png", "iPad":"pad/02.png", "background":"art/bg.png", "title":"实际玩法短句", "color":"#FFF6CA"},
    {"layout":"frame", "iPhone":"phone/03.png", "iPad":"pad/03.png", "background":{"iPhone":"art/tall.png", "iPad":"art/wide.png"}},
    {"layout":"poster", "iPhone":"art/04p.png", "iPad":"art/04t.png"},
    {"layout":"poster", "iPhone":"art/05p.png", "iPad":"art/05t.png"}
  ]
}
```

- 非游戏将 `game` 设为 `false` 并使用五组带截图的画面。
- `full` 用于已按目标比例排版的整图或原始截图，`frame` 在背景上等比放入完整截图，可叠加一至两行标题。选用本机支持目标语言的粗体字体。背景可为 `#RRGGBB`、图片路径或按设备指定的图片，核对字体、标题对比度与主体位置。
- `poster` 只对完整海报等比居中裁切到目标尺寸，不用于真实截图。输入使用 PNG、JPEG 或 WebP，最终导出无透明通道的 sRGB PNG。若缺少部分素材，保留已完成的独立文件，不拿重复图片补足五组。
- `write` 先完成整批检查再写出。仅在核对差异和保留手工改动后，给 `write` 加 `--replace` 更新同名文件。`check` 读取成品检查尺寸、格式、透明度和重复像素，不检查画面真实性或美观程度。最后查看本次发行设备对应目录，核对每个恰好五张本次成品。

```text
node "<skill>/scripts/visuals.cjs" write "<项目根目录>" "<临时目录>/visuals.json"
node "<skill>/scripts/visuals.cjs" check "<项目根目录>" "<临时目录>/visuals.json"
```
