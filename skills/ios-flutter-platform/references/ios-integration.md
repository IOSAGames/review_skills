# iOS Runner 融合

`scripts/xcode.py` 处理标准 Flutter Swift Runner 项目。检查原有插件、Scene、引擎、推送和 URL 回调。脚本遇到自定义图结构、Objective-C 入口、多目标、非标准 FBSDK 依赖或生命周期差异时，使用 `--manual native`，按原生标准增量合并以下内容。保留原签名、Team、Bundle ID、品牌、方向、权限、ATS、URL schemes、构建阶段及 flavor。

## 原生执行边界

按[职责边界](../specifications/ownership.md)检查实现。原生接收平台页参数，按实际主框架和初始同源校验注册处理器，以传入的 script 原文创建 WKUserScript。普通页、禁用 JS 或空脚本不注册。Flutter 只传递消息和命令，业务 EVC 解释网页动作。SDK 层只处理已验证命令中的事件名、数值和币种。检查 AppDelegate、Scene、Flutter 插件和自动记录设置，避免代发业务请求、重复初始化及重复埋点。保留系统隐私与原 App 的非平台行为。

## 原生注册

4.0 由 Codex 在当前项目完成注册。按已有引擎和窗口的创建、激活与释放顺序设计，按职责定位检查实现。

1. 将 `nativeSources` 中全部 Swift 文件加入 Runner 源码，包含独立窗口实现。将项目实现的原生测试放入 RunnerTests。Xcode 同步组不要重复添加显式文件引用。重名时重命名框架类并同步所有调用及测试。
2. 通过 AppDelegate 或现有引擎持有者保持通道存活。在原 `didFinishLaunchingWithOptions` 内保存启动参数，处理激活通知，保留返回值和 `super`。
3. 在 `didInitializeImplicitFlutterEngine` 原插件注册之后使用原 registry 登记项目通道。旧版 `GeneratedPluginRegistrant.register(with: self)` 使用同一 registry 的 `register(with: self)`。自建引擎使用实际主 Flutter 引擎的 registry；确保 presenter 属于活动 Scene。每个主引擎只注册一次。禁止并存旧 `ios_flutter/host` handler。
4. 复用已有 `SceneDelegate: FlutterSceneDelegate`。旧生命周期确需迁移时参照目标 Flutter SDK 自带 iOS 模板补齐 Scene 与 Info.plist 的 UIApplicationSceneManifest、主窗口 storyboard 和插件注册，保留原回调。不要同时独立声明和在 AppDelegate 中声明同一个类。按项目模块名适配 RunnerTests 中的 `@testable import Runner`，定制根控制器时调整窗口断言。

## 宿主隐私协议

实现 [WEB-05](../specifications/webview.md) 时，在已有通道处理无参 `presentPrivacyPolicy`，复用普通 WKWebView 和原有错误提示。每次打开读取 [Bundle.main.infoDictionary](https://developer.apple.com/documentation/foundation/bundle/infodictionary) 中的 `PrivacyUrl`，用 `trimmingCharacters(in: .whitespacesAndNewlines)` 去首尾空白。非空时先复核 HTTP(S) 地址，再走普通网页加载。不让旧路由传参、平台配置或网页消息指定文件。

- 即使当前配置了网址，也要核实本地回退可用。检查 `inspect_project.py` 返回的 `privacy_policy.html_candidates` 和真实资源声明。优先复用当前项目已有的隐私 HTML 及本地化版本。若只有同一 App 的 `AppStore/privacy.html`，核实内容后将这一个文件加入 Runner 的 Copy Bundle Resources。不要打包整个 AppStore 目录。已有 Flutter asset 按实际注册键定位，避免重复复制。缺少 HTML 时可用项目已有的正式协议原文生成离线 HTML，保留正文和语言。没有可用内容时报告缺口，不编写占位协议。
- 缺键或值为空时直接定位固定资源。普通 Runner 资源可用 `Bundle.main.url(forResource: "privacy", withExtension: "html")`。核对真实路径和大小写。用 [loadFileURL(_:allowingReadAccessTo:)](https://developer.apple.com/documentation/webkit/wkwebview/loadfileurl%28_%3Aallowingreadaccessto%3A%29) 加载。单文件时两个参数传同一文件，有相对资源才允许读取其专用子目录。不要给整个包或沙箱读取权限，不开放通用 `file:` 导航。
- 资源复制和 Flutter 嵌入完成后，在下方 `check_platform_resources.py` 调用末尾追加 `--privacy-html "privacy.html"`，按实际包内相对路径调整，本地化文件可重复指定。旧工程若有自定义检查脚本，合并检查逻辑并保留原有校验。仅调整隐私入口且无该工具链时，使用现有打包流程并单独核对成品。

## EVC 下载失败回退

下载失败由 Dart 端自动处理。迁移旧版时移除 `showDownloadRetry`、`dismissDownloadRetry` 的调用与处理、原生下载提示对象及其激活回调。旧工程若单独编译下载弹窗 Swift 文件，核对 Xcode 引用、清单及原生测试。保留 ATT 的激活处理、系统权限提示和 WKWebView 的页面 Retry。

## SDK 版本选择

按 [FB-01](../specifications/facebook.md) 确定原生 `facebook-ios-sdk` 版本。先看 `inspect_project.py` 中的 `facebook_sdk_version`，它只显示官方 SPM 的精确版本。为 null 时检查 `Package.resolved`、`Podfile.lock` 和插件约束，区分未接入与非精确依赖。

首次预览前没有指定版本时，用 `latest_fb_sdk.py` 读取 GitHub 正式发布标签。接口不可用时可从[官方最新发布页](https://github.com/meta/facebook-ios-sdk/releases/latest)核实。直接运行 `integrate.py` 时，省略 `--fb-sdk-version` 也会查询最新稳定版。后续命令统一传 `--fb-sdk-version X.Y.Z`，复用首次确定的目标版本。若任务不涉及原生依赖或用户明确要求保留原约束，需要运行接入脚本时用 `--manual native` 并省略版本参数，跳过查询和原生修改。

检查所选版本的 `FacebookCore`、ATT 和 App Events 调用兼容性。切换后用项目依赖管理器更新并核对解析结果。无法在本机解析时明确报告只核对了工程声明。

## SDK、配置和构建

- 将 Runner 及不足的项目默认 iOS 版本提升到 15.0，保留更高值。对照 Podfile、xcconfig、各 flavor 的覆盖项。
- 通过 SPM 精确锁定目标版本，将产品 `FacebookCore` 加入 Runner 的 packageProductDependencies 和 Frameworks。选定版本与原版本不同时，明确告知将更改的版本。若 CocoaPods 或插件已链接 FBSDK，使用 `--manual native` 在原依赖管理器中落实所选版本，适配 import，不重复链接或重复激活。核对已有自动初始化、同意状态、登录与 URL 回调。目标是 App Events，不增加 Facebook 登录。
- 合并 `NSUserTrackingUsageDescription`，采用符合目标用途和语言的描述。新接入默认 `FacebookAutoLogAppEventsEnabled` 和 `FacebookAdvertiserIDCollectionEnabled` 为 false。自动和手工合并均不补写 `TestUserID` 或 `EnableDebugLog`，也不要通过 Xcode 构建设置注入默认值。ATT 仅由业务模块请求，等待 active 并复用已有授权结果。未授权不启用广告标识符采集。保留项目已有更严格的隐私选择。使用局域网测试时才按实际用途补充本地网络说明。
- `ios/Flutter/configure_info_plist.py` 在 Flutter 的 `embed_and_thin` 前运行，`ios/Flutter/check_platform_resources.py` 在其后检查实际应用包。将以下调用插入已有阶段，保留原命令和错误处理。脚本沙箱开启时按实际输入输出授权，避免改动无关 target。

```sh
/usr/bin/python3 "$SRCROOT/Flutter/configure_info_plist.py" || exit 1
/bin/sh "$FLUTTER_ROOT/packages/flutter_tools/bin/xcode_backend.sh" embed_and_thin || exit 1
/usr/bin/python3 "$SRCROOT/Flutter/check_platform_resources.py" "$TARGET_BUILD_DIR/$WRAPPER_NAME" || exit 1
```

普通页面由当前 Flutter presenter 模态展示。平台窗口归属当前 Scene 并独立管理。保留会话过滤、原始主框架的协议/主机/端口检查、外部 URL 复核以及消息字段校验。
