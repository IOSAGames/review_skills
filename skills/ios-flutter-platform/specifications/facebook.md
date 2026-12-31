# Facebook iOS SDK 与 ATT

[总目录](index.md) · [通道](native.md) · [事件命令](js-bridge.md)

## FB-01 版本选择

完整接入或调整 Facebook iOS SDK 时，不询问版本号。本次调用指定了 `X.Y.Z` 或 `vX.Y.Z` 时直接采用，跳过最新版查询。未指定时自动取[官方最新稳定版](https://github.com/meta/facebook-ios-sdk/releases/latest)，排除草稿和预发布版。新接入和已有项目遵循同一规则。预览、写入、连接和复验共用本次确定的精确版本。

检查官方 SPM 包、Package.resolved、Podfile.lock、相关 Flutter 插件和现有初始化位置。精确版本未识别时不能推断未安装。核对所选版本的可解析性及 API 兼容性。若无法核实最新版、指定版本无效或存在无法解决的依赖冲突，报告原因，不改用其他版本。仅检查或单独迁移网页时不查询、不修改 SDK。

新接入从 `https://github.com/meta/facebook-ios-sdk.git` 精确引用目标版本，将 `FacebookCore` 加入 Runner 的产品依赖和 Frameworks。已有 `facebook/facebook-ios-sdk` 官方引用时原位更新约束。已有 CocoaPods 或插件链接时通过既有依赖管理路径合并，保证单份链接和单次初始化。

## FB-02 授权

仅业务模块发起授权。每个模块共享同一授权 Future，Runner 汇聚同时等待者，系统请求最多一个在途。已确定的状态直接返回。未确定且应用未活跃时延后，到 active 再请求。若系统回调时状态仍未确定且应用已失活，保留等待者到再次激活。主线程向所有等待者各回传一次整数。

| 状态码 | 意义 | 允许广告标识符采集 |
|---|---|---|
| 0 | 未决定、通道无状态或授权调用异常后的回退 | 否 |
| 1 | 受限 | 否 |
| 2 | 拒绝 | 否 |
| 3 | 已授权 | 仅在项目其他授权条件也满足时允许 |

各状态返回后均继续业务。只暂停 RUN-04 的模块预算。SDK 初次配置后以及已初始化应用再次活跃时读取系统实际状态，同步 `isAdvertiserIDCollectionEnabled`。iOS 17 之前同时按适用 SDK 同步 `isAdvertiserTrackingEnabled`。保留项目已有更严格的隐私选择。不得用拒绝授权阻塞原业务。

## FB-03 凭据与初始化

由业务 EVC 决定是否及何时发起初始化，先对远端 `platform_id` 和 `platform_token` 去首尾空白。ID 至少 10 位，全部为 ASCII 数字。Token 至少 10 个字符且内部无空白。任一不合格就整组改用 Runner `FacebookAppID` 和 `FacebookClientToken`，同样验证。禁止跨来源拼接。两组都无效时跳过 SDK，继续选址。运行时远端凭据不写回 plist。

原生只接受非空 appId 和 clientToken。首次有效调用设置 SDK 参数、传入保存的启动选项、应用实际授权状态、标记初始化、激活 App Events。后续有效调用直接完成，不覆盖首次配置。原生平台错误通过错误码回传，记录后继续地址选择。空模块及普通页面均不能单独触发 SDK 初始化。

## FB-04 事件和购买

业务 EVC 按 OWN-04 决定触发条件和事件参数。Runner 收到 JS-03 的事件或购买命令后再次核验当前会话、SDK 已初始化、name 非空、value 为有限数字、currency 是字符串。普通事件通过 App Events 上报名称和数值，币种非空时才附加 currency 参数。购买要求币种非空，按金额和币种调用购买接口。一次有效命令只执行一次。SDK 不可用或校验失败时忽略，不在消息处理过程中补初始化。外部链接独立于 SDK 状态。
