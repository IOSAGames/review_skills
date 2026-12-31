# iOS Runner 注册及双向通道

[总目录](index.md) · [配置](configuration.md) · [运行时](runtime.md)

## IOS-01 原生生命周期

由 AppDelegate 或项目已有的主引擎持有者保持原生通道存活，随引擎清理。在已有 `didFinishLaunchingWithOptions` 中保存启动参数并登记激活通知一次，保留原返回值、super、插件、推送、URL 回调。SceneDelegate 沿用原工程，按实际模块处理 UIApplicationSceneManifest 和窗口。不得创建另一套 Flutter 根。

主引擎的原插件注册完成后，在同一 registry 注册平台通道。隐式引擎使用 `didInitializeImplicitFlutterEngine` 提供的 registry，旧式引擎和自定义引擎使用原实际入口。UI 操作在主线程进行，presenter 属于目标 Scene。再次激活时同步已初始化的跟踪开关并处理待授权请求，不重新启动模块。

Swift 源和原生测试分别加入实际 Runner、RunnerTests 的编译目标，文件同步组避免重复 Sources。定制工程、Objective-C 入口、多 target 或多引擎逐项融合。原生构建顺序见 BUILD-03。

## IOS-02 Flutter 到 Runner

通道名在 Dart 和 Swift 端完全相同。新项目默认 `<namespace>/ios/host`，旧版 `ios_flutter/host`。同一主引擎只有一个注册者，采用 Flutter MethodChannel 标准方法编码。所有调用最终成功、失败或未实现时只回复一次。授权可等待用户。

| 方法 | 参数 | 成功结果 |
|---|---|---|
| `getRunnerConfiguration` | 无 | IOS-03 的字符串字典 |
| `requestTrackingAuthorization` | 无 | FB-02 整数 |
| `initializeFacebook` | `appId`、`clientToken` 字符串 | 原生已受理，桥接层按 RUN-03 处理结果 |
| `presentHostWebPage` | `url` 字符串、可选 `showCloseButton` 布尔 | 普通模态展示完成 |
| `presentPrivacyPolicy` | 无，仅供宿主打开本 App 的隐私协议 | 按 WEB-05 选取来源，普通页面展示完成。不可用作任意文件读取接口 |
| `presentWebPage` | 非空 `session`、`url` 字符串、`settings` 字典、`script` 字符串 | 平台窗口已展示或同会话已展示 |
| `dismissPlatformWebPage` | `session` 字符串 | 只关闭匹配窗口，失配时安全忽略 |

未识别的方法返回未实现。原生宿主或窗口不可用为 `host_unavailable`，URL 非法为 `invalid_url`，模态或窗口冲突为 `host_busy`，平台设置、脚本或会话不合法为 `invalid_settings`，FB 凭据缺失为 `invalid_credentials`。下载失败由宿主直接回退，不请求原生提示。不能把通道上的所有原生方法自动开放给 EVC。

## IOS-03 Runner 配置快照

初始化时构造字符串键值映射，不存在的可选值可省略。每个模块持有独立的配置副本。

| 键 | 输入来源 |
|---|---|
| `language` | 首选语言，缺失时系统 Locale 标识 |
| `region` | 首选语言对应地区、当前地区、空串，依次回退 |
| `timezone`、`offsetMinutes` | 当前自动更新的时区标识、距离 GMT 的有符号分钟数字字符串 |
| `EnableDebugLog` | plist 默认无此键。读取时缺省为 false，快照使用小写字符串 |
| `PlatformPatchURL`、`TestUserID` | plist 同名字符串。默认不添加 `TestUserID`，缺失时跳过测试地址 |
| `PrivacyUrl` | plist 同名字符串。快照用于 PLAT-02，宿主隐私入口独立按 WEB-05 读取，不向模块传递本地路径 |
| `FacebookAppID`、`FacebookClientToken` | plist 同名备用值 |
| `platform.*` | 本 Bundle 旧 UserDefaults 持久域中此前缀的字符串项，不传其他域 |
| `moduleDataDirectory` | PLAT-04 目录绝对路径，创建失败可省略 |

## IOS-04 Runner 到 Flutter

| 方法 | 内容 | 返回与约束 |
|---|---|---|
| `platformWebPageClosed` | 直接发送被关闭的 session 字符串 | 同会话才清除展示状态并解除暂停，重复和旧通知忽略 |
| `webMessage` | JS-02 的 body 字典 | 仅做跨语言类型转换，业务 EVC 解析并返回命令字典。无处理器时空结果 |

原生按 OWN-03、OWN-04 验证并执行模块命令。允许识别 `logEvent` 和 `logPurchase` 命令类型，不解析网页业务动作、不推导事件名和金额。会话标识由宿主创建且运行期唯一。通道回调归当前模块，替换时使用新的所有者。Swift 在发送消息及回调执行前按窗口会话校验。Flutter 移除处理器前按所有者校验。
