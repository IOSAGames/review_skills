# 现有网页入口的迁移

`WebViewService` 表示普通页能力。4.0 从 design.roles 定位实际服务或路由。只有兼容静态接口才填写 browserClass 并按行替换。普通网页需要 open 和 isIosRunner，隐私协议需要无参 openPrivacyPolicy。其余情况由 Codex 按宿主接口直接改造并测试，勿为满足示例额外新建一层。旧项目使用原映射。

## 先建立清单

运行 `python "<S>/scripts/scan_webviews.py" "<P>" --json`。记录相对路径与行号。脚本识别依赖、常见 API、原生控制器、页面名和业务文案。`signals` 是查找线索，同一个页面可能命中很多行。不要按匹配行计数。

- 从隐私政策、协议、帮助、关于、活动按钮及 URL 配置追到实际展示方法。反向查调用方、封装、命名路由、深链、菜单、富文本链接、手势和本地化 key。扫描未命中的别名、外部 path 包和自定义组件也要结合项目结构核实。只改项目自有代码。
- 逐入口确认 URL 来源、允许的 scheme、展示布局、导航结果、回调、登录态、授权和平台范围。一个封装被普通页、支付和授权共用时，在能区分业务的调用方分流。对已有 `host` 和 `other_platform_fallback` 核实是否仍传旧隐私地址。已符合要求的入口和平台自身的 `presentPlatform` 不重复改造。
- 排除 Pods、第三方包、自动生成文件、构建产物和框架内部实现。不得将普通网页改成平台窗口。

## 优先改造本 App 隐私协议

`privacy` 信号用于排查。逐一点击或追踪首次同意弹窗、登录、设置、关于、富文本内的隐私链接，包括已改过的 WebView 和外部浏览器入口。区分同一行中的用户协议、第三方政策和隐私设置按钮。仅对本 App 隐私政策执行 [WEB-05](../specifications/webview.md)。

1. 沿旧调用追到地址来源。删除获取、解析和空值门槛、硬编码、旧网址常量及专用参数。共用路由按业务用途分流。禁止将旧网址复制进 `PrivacyUrl`。若 plist 或构建变量里仍是被替换的原网址，清空对应值，另行设置的新值保持不变。
2. 在原有网页服务中处理平台差异。iOS 通过现有通道无参调用 `presentPrivacyPolicy`，按 [iOS 融合](ios-integration.md) 对接 Runner 和包内 HTML。原生直接入口复用同一解析逻辑。其他平台若曾共用旧地址，改用同一份本地协议或该平台独立的新配置。特殊布局和关闭回调按原流程融合。
3. 若已实现处理各目标平台的静态 `openPrivacyPolicy()`，且旧调用是无返回值依赖的独立 `await_candidate`，可在连接预览与应用中传 `--migrate-privacy lib/settings.dart:42`。该选项整体替换调用语句，不复制原调用到其他分支。只有能从所选语句中直接提取旧网址且与 plist 当前值完全匹配时，才会自动清空旧值。使用 `--manual native` 时由你在工程内完成清理。已接入普通页、多个分支或自定义接口则直接改造调用链。不要对隐私入口使用普通 `--migrate`。
4. 清理无用导入、专用配置、旧回退分支、注释、测试数据和资源中的旧链接。用原网址及可识别的路径片段在项目内复查，覆盖字符串拼接、各 flavor、翻译和包内 HTML。确认没有旧网址残留或重新注入，报告位置和清理数量，不回显旧网址。不要按域名批量删除其他业务链接。

## 其他网页的分类

| 情形 | 处理 |
|---|---|
| 独立普通 HTTP(S) 页面、用户协议、帮助、FAQ、活动、应用内浏览器 | iOS 调用 `WebViewService.open`，其他平台原样保留 |
| 依赖展示完毕后返回值、等待关闭再刷新、onPop、页面内返回协议 | 保留，`open` 在展示完成时返回，无法替代等待关闭 |
| 局部嵌入、自定义 JS、消息桥、下载上传、导航拦截、Cookie 共享、特殊 header、POST、本地 HTML/文件或 assets | 保留，列明依赖能力 |
| OAuth、登录授权、支付、通用链接、外部浏览器、其他应用、tel/mailto、原有平台窗口 | 保留原行为 |
| 默认打开方式或动态 URL 用途不明确 | 追踪实际模式，不能证实等价时保留并写明缺少的信息 |

## 其他网页的改造步骤

对已核实的独立 `await launchUrl(uri, mode: LaunchMode.inAppWebView);` 或 `inAppBrowserView`，可按扫描返回的 `await_candidate` 在同一次连接预览和连接写入命令中加入 `--migrate lib/settings.dart:42`。先确认该行是可执行代码，类型为 Uri，结果未被使用，且只传入普通 HTTP(S)。标有 `route` 的简单 `await Navigator.push(context, MaterialPageRoute(builder: (_) => HelpPage(url: targetUrl)));` 也可使用同一选项。先核实 url 是 String，页面直接展示该地址，并且不依赖返回时序。不要对注释、字符串或会改变控制流的单行分支使用行号替换。变更后重新扫描，行号会改变。

**其他兼容入口也要直接改造。** 对 Navigator/GoRouter 页面、WebViewWidget、InAppWebView、SFSafariViewController 和自定义封装，从原点击或服务入口改，避免先 push 空路由再弹出浏览器。仅 iOS 走框架。以下为旧版参考代码，将两条导入、类名和原业务调用替换为实际项目对应项。

```dart
import 'package:<package>/ios_platform/services/webview_service.dart';
import 'package:<package>/ios_platform/src/host_channel.dart' show isIosRunner;

Future<void> showHelp(BuildContext context, String targetUrl) async {
  if (isIosRunner) {
    await WebViewService.open(url: targetUrl, showCloseButton: true);
    return;
  }
  await openOriginalHelp(context, targetUrl);
}
```

- iOS 专用工程可直接替换原调用。跨平台保留其他分支。原生独有入口若不能上移到 Flutter，复用 `presentHostWebPage` 所用的普通展示逻辑并合并成共享 Swift 方法，不注入脚本。
- 原路径可能含动态 query、fragment 或签名。保留原始 URL 和编码，避免二次拼接。动态混用非网页链接时只对已确认的 HTTP(S) 分流。保留埋点、同意检查、去重、防连点和原错误提示。`invalid_url`、`host_busy`、`host_unavailable` 不能当成成功，原先依赖 bool 返回的调用需处理展示异常。不要把失败静默转为外部跳转。
- 只调用 `WebViewService.open(url: ..., showCloseButton: true)`，不授予 `window.iosapp`、FB 事件或背景音乐控制能力。

## 清理与复核

全局复查 import/export、动态路由、测试、生成源、其他平台及本地包。删除仅由已迁移页面使用的旧页面、控制器、路由和 import。确实无任何消费者时才清理第三方包及专属原生配置。可用 `integrate.py --connect` 的 `--remove-unused webview_flutter` 预览后应用简单直接依赖删除。仅迁移网页时加 `--manual native` 并省略 `--fb-sdk-version`，避免查询或更改 FBSDK。工具只检查引用，仍需确认插件注册或原生用途。不要编辑生成的注册表，运行项目的 pub get 刷新。

再次扫描并按实际入口汇总。验证保留分支，特别是其他平台、外部浏览器以及授权回调。报告迁移、保留、已接入和依赖清理的数量，附每个业务入口的前后文件位置和原因。
