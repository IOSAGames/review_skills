---
name: ios-flutter-platform
description: 接入、升级或验证 iOS Flutter 平台，涵盖启动、EVC、WKWebView、ATT 和 Facebook App Events。适用于明确的工程接入任务或项目关联指令中的 Flutter 步骤。
---

# iOS Flutter 平台接入 4.0

## 执行范围

按用户或项目关联指令中的目标工程和 SDK 版本执行。已有接入先核对清单和实际功能，复用已通过的实现。普通开发、只读检查、资料回传和网页发布不触发工程改造。
只负责本地工程及测试。输出 SDK 版本、发行设备、实际功能与数据处理、测试结果和签名产物状态。项目关联、账号、平台参数写入、上传、发布及资料回传均由任务中的相应步骤处理。

## 完整接入范围

按用户确认的目标版本和功能设计直接实现。完整接入包含工程修改、构建与测试。不得自行删减功能、改成仅 Debug 生效、只连接本机回环或用模拟实现替代正式功能。

逐项追踪实际入口、构建条件、配置来源及运行结果。发现历史接入仅覆盖调试路径时，依照本轮设计补齐差异。测试替身仅用于测试。确实无法实现的部分要说明具体限制和影响，并继续独立工作。分别报告实现范围、实测结果和未验证项。不得隐藏实际功能或虚报验证结果。

用户显式调用技能并限定检查、网页迁移或单项升级时，只执行指定范围。只检查时不写文件。

以[框架功能标准](specifications/index.md)和[验收矩阵](specifications/acceptance.md)为行为依据。先读[接入与架构](specifications/architecture.md)和[宿主与热更模块职责边界](specifications/ownership.md)，按职责读取下方对应章节。用宿主现有的加载状态、依赖、服务、生命周期和测试方式实现。复用已满足要求的项目代码。Skill 仅携带 [构建工具](assets/toolchain/)，所有运行时代码由你在目标工程中编写或合并。不检索原框架、其他 App 或旧分发包借用实现。不得只替换类名、目录或增加转发层。

`<S>` 是本目录，`<P>` 是应用根。使用 Python 3.10+，macOS 可用 `python3`。项目签名需要支持 Ed25519 的 OpenSSL 或 Python cryptography。

## 1. 识别目标并记录原状

读取工程约定，确认应用根目录、各入口和目标 SDK。使用已配置的 dart-mcp-server 注册该根目录。先看已有修改及分析、测试基线。只用当前项目的 SDK，不切换全局 SDK。

```sh
python "<S>/scripts/check_specifications.py"
python "<S>/scripts/inspect_project.py" "<P>"
python "<S>/scripts/scan_webviews.py" "<P>" --json
```

保存接入前的网页清单与文件位置到工作记录。每次整套接入都要按 [网页迁移](references/webview-migration.md) 追踪调用方、路由和 URL，确定迁移及保留范围。用[升级说明](references/architecture.md)判断是否已接入旧版本。旧版与现有实现逐项合并，保持单一运行时、通道和公钥。

**项目隐私协议单独处理。** 整套接入、网页迁移或单独调整隐私入口时，按 [WEB-05](specifications/webview.md) 和[迁移步骤](references/webview-migration.md) 改造所有现有入口，包括已接入的页面。删除原隐私网址及其常量、配置和兜底分支，不迁入 `PrivacyUrl`。iOS 每次打开只读取 Runner 的 `Info.plist` 中的 `PrivacyUrl`，有新地址时使用该地址，缺失、空串或全空白时展示包内隐私协议 HTML。核对 `privacy_policy`、实际打包结果和旧网址清理结果。保留正文、同意逻辑和用户协议。没有入口时不新增按钮。

先读项目根的 `framework_manifest.json`。已有记录时按其映射维护。用户明确要求重构存量项目时按[升级说明](references/architecture.md)切换设计，保留发布标识。读取 `host_profile` 的实际入口、导入路径与候选位置，打开原文件追到状态、页面、播放器和生命周期的真实持有者。不要将 `architecture_signals` 或依赖名当作方案。识别不准时首次接入可指定 `--architecture flutter|getx|provider|bloc|riverpod` 和 `--namespace 项目标识`。不要为了套用方案安装新的状态管理库。

## 2. 自动确定 Facebook iOS SDK 版本

整套接入或调整 FBSDK 时，按 [FB-01](specifications/facebook.md) 自动确定版本，**不询问版本号，也不等待确认**。仅检查、单独迁移网页或处理其他模块时跳过此步骤，不改动 FBSDK。

- 本次调用已指定 FB SDK 版本号时，直接用该版本（`X.Y.Z` 或 `vX.Y.Z`），跳过最新版查询。
- 未指定时，运行 `python "<S>/scripts/latest_fb_sdk.py"` 获取官方最新稳定版。已有项目也按此规则处理。

用去掉 `v` 前缀的精确版本号替换下文全部 `<FB_VERSION>`。本次预览、写入、连接、复验和重跑都复用同一值。按 [iOS 接入](references/ios-integration.md) 核对现有依赖和兼容性。版本无法确定或依赖冲突无法解决时，报告原因，不自行换版或追问。

## 3. 按项目设计并准备工具

**先设计，再写入。** 按[项目适配](references/project-adaptation.md)和 ARC-07 至 ARC-09，从当前工程已有代码提出两种切实可用的组织方式，逐一比较对业务顺序、失败重试和资源释放的影响。自行选择符合宿主约束的一种。在工作记录中列出各项的依据与预计调用，再开始接入。不能按项目名、依赖库或固定组合选模板，不读写跨项目记录。

新项目在 `implementation.mode=design_required` 时，由你根据 `implementation.design_requirements` 在项目外的临时目录编写本次 `--bindings` JSON。只记录当前应用的相对路径和代码标识符。不要让用户填写。预览与写入均带同一文件。已有清单进行常规维护时，下面两条命令均去掉 `--bindings` 及其值。

```sh
python "<S>/scripts/integrate.py" "<P>" --bindings "<设计.json>" --fb-sdk-version "<FB_VERSION>"
python "<S>/scripts/integrate.py" "<P>" --bindings "<设计.json>" --fb-sdk-version "<FB_VERSION>" --apply
```

核对 `framework`、`implementation.roles`、`changed`、`preserved_differences` 和 `review`。准备只处理清单、工具链、配置、Dart 依赖和编译身份常量。`requested_facebook_sdk_version` 为本次目标版本，`facebook_sdk_version` 为当前 Xcode 精确版本，可为空。准备阶段不写原生依赖，连接时继续传入已选版本。首次写入生成独立 `.evc-signing/ed25519.seed`，同时排除 Git 跟踪。按[配置与签名](references/configuration.md)检查 `evc_signing`，已有公钥不换钥，只有公钥则保留并说明恢复方式。完整接入时，将 framework_manifest.json 与 publisher 指向的公钥源码一并纳入 Git，核对目标分支的提交包含当前公钥。签名种子只保留在工程本地。新工程无业务参数时保持地址为空。`Info.plist` 默认不添加 `TestUserID` 和 `EnableDebugLog`，保留项目显式配置。检查[配置](specifications/configuration.md)和[工具](specifications/tools.md)，保持 `tools.cmd` 操作一致。

## 4. 在同一次任务中实现各项职责

**整套接入和升级必须遵守 OWN-01 至 OWN-05。** 先追踪平台请求、JS 脚本和埋点的实际来源。把宿主中遗留的业务实现迁到 `evcModules.hot`，同时移除重复调用、随包脚本、备用映射和错误回退中的补发逻辑。保留原 App 无关的网络与分析业务。

- 业务 EVC 独立发送全部平台业务请求，负责参数、加解密、响应、接口日志、选址和缓存。宿主负责下载与验签 EVC，提供授权、设备快照、受限目录、音乐及生命周期能力。
- 业务 EVC 生成并传入完整 `window.iosapp` 脚本、页面设置和消息回调，决定 Facebook 初始化时机、事件触发与购买参数。宿主只在受限平台窗口注入传入原文、校验并转发消息、执行合法 SDK 命令。不得在宿主合成事件或备用脚本，不得把通用 HTTP、任意 JS 或 SDK 通道暴露给网页。普通页权限隔离、同源主框架和会话校验、ATT 控制不变。

按 `standard.modules` 将每组规则及用例对应到现有服务或拟新增实现。对照 `implementation.missing` 和 `implementation.architecture` 落实状态转换、请求取消、会话释放、窗口持有和业务数据路径。4.0 的启动入口和原生注册由你直接在目标工程融合，连接命令不会替你添加启动组件或 AppDelegate 对象。已有路径从列表中消失只说明文件存在，仍须核对实际调用、实现和测试。创建项目自己的测试，先验证失败路径，再连接入口。仅运行准备命令不能交付。随每组实现核对矩阵编号和跨端协议。

| 实现范围 | 读取并落实 |
|---|---|
| 宿主启动与失败回退 | [Flutter 融合](references/flutter-integration.md)、[启动](specifications/startup.md)、[下载](specifications/download.md)、[生命周期](specifications/lifecycle.md)。EVC 下载不设文件大小上限，升级时移除旧限制并验证 A11。首帧后初始化，首次加两次自动重试，每次 5 秒，间隔 1 秒，只计活跃时间，稳定恢复 500 毫秒后继续。耗尽返回 `downloadFailed`，无弹窗，宿主只启动一次 |
| EVC 装载和宿主接口 | [运行时](specifications/runtime.md)、[签名](specifications/encryption.md)、[音乐](specifications/music.md)。使用项目公钥实现验签，核对导出、能力边界、ATT 等待和会话释放 |
| 两个 EVC | [业务流程](specifications/platform.md)、[接口](specifications/api.md)、[日志](specifications/logging.md)。实现空模块与独立业务入口、远程配置、协议互操作、地址缓存和消息。保留同步需要的顶层常量 |
| 原生与网页 | [iOS 融合](references/ios-integration.md)、[通道](specifications/native.md)、[Facebook 与 ATT](specifications/facebook.md)、[WebView](specifications/webview.md)、[消息](specifications/js-bridge.md)。保留普通页隔离及网页自身 Retry |
| 既有网页 | [迁移标准](specifications/webview-migration.md)、[扫描与改造](references/webview-migration.md)。普通网页保留原 URL，隐私协议使用无参 `presentPrivacyPolicy`。先核对本地 HTML 和各入口，再清理失效引用 |

## 5. 连接、验证与交付

```sh
python "<S>/scripts/integrate.py" "<P>" --connect --fb-sdk-version "<FB_VERSION>"
python "<S>/scripts/integrate.py" "<P>" --connect --fb-sdk-version "<FB_VERSION>" --apply
python "<S>/scripts/verify.py" "<P>" --fb-sdk-version "<FB_VERSION>" --flutter "<项目的 Flutter 可执行文件>"
```

连接前解决 `implementation.issues`，逐项核对 `implementation.ownership` 中的模块文件、源码命中与待审项，检查旧下载提示处理及引用。4.0 按 `implementation.architecture.host`、`topology` 和 `review` 逐项检查实际调用。兼容模式才会尝试自动包装简单入口和自动注册。自定义旧入口、原生工程、依赖与配置使用对应 `--manual startup|native|pubspec|config|conflicts`，由你在当前任务中合并。支持行号替换时，连接预览与应用对普通网页用 `--migrate lib/文件.dart:行号`，对隐私协议用 `--migrate-privacy lib/文件.dart:行号`。重跑时去掉旧行号和清理选项。核对 `removed_files`、配置、加载页、宿主首页和重复接入。保留所有未涉及的项目定制。

按[后台验证](references/verification.md)执行依赖解析、构建、Dart MCP 分析、Flutter 组件和实际 EVC 测试。将 DL-03 指定的编号标在真实测试名称中，例如 `[A12] [A14] 连续超时后进入首页一次`。按验收矩阵 E02 至 E05，用同一宿主对比两份本地签名业务 EVC 和空模块，在实际断言对应的测试名标记 `[E02]` 至 `[E05]`。4.0 接入增加 `[F09]` 真实宿主组件测试。检查退出码、`structural_checks`、`retry_tests`、`ownership_tests`、`architecture_tests` 和实际断言，单列 E01、E06、E07 的证据或未验原因。缺测试、跳过、只验证结构或未在设备观察的行为分别记录。仅使用本任务的调试实例。不开可见窗口，不操作桌面。

按 F01 至 F08 提交工程复核结论，列出项目已有代码位置、实际持有者、取消和失败路径、两方案取舍、复用的协议与安全检查。说明静态导入不能证明实际执行。报告 F09 实测及平台请求、脚本生成和事件决策的 EVC 源文件位置与宿主执行点、架构与真实调用链、标准版本、旧版迁移、用例证据、签名状态和备份提醒、EVC 文件名、工具菜单、Facebook 版本、网页清单和清理、配置缺口、复跑结果、设备未验项。保留未验证项。禁止输出敏感地址、令牌或私钥，禁止自动上传或发布。
