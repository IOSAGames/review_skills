# EVC 二进制、装载与运行权限

[总目录](index.md) · [模块业务](platform.md) · [原生通道](native.md)

## RUN-01 模块身份

空模块和业务模块分别编译成独立 EVC，使用同一个内部包名、库和入口，可在同一补丁 URL 交换部署。宿主不依赖文件名判断模块类型。编译器和加载器按 ARC-03 使用相同版本。

| 标识 | 新项目默认 | 已接入旧版 |
|---|---|---|
| 内部包名 | `<namespace>_runtime` | `platform_v2` |
| 空模块入口与产物 | `<namespace>_core/main.dart`、`<namespace>_core.evc` | `platform_app/main.dart`、`platform.evc` |
| 业务模块入口与产物 | `<namespace>_live/main.dart`、`<namespace>_live.evc` | `platform_hot/main.dart`、`platform_hot.evc` |

库定位固定为 `package:<evcPackage>/main.dart`。公开异步入口语义为 `Future<void> initialization(Map host, Map<String, String> configuration)`。保持参数名 `host`、`configuration`，字节码须导出该入口。编译结束、运行开始前均验证。项目清单为本项目实际值的依据。

## RUN-02 加载判定

- HTTP 先按 ENC-03 验签，验证成功只加载有效载荷。裸文件、缺失公钥、签名错误均不得执行。
- HTTPS 先尝试读取原始 EVC。基线在原始装载报告格式异常时再尝试签名文件。其他装载异常直接失败。不能把这一兼容规则解释为 HTTPS 一律验签。
- 将有效字节范围独立交给解码器，避免切片把末尾签名或其他缓冲区内容带入。验证导出库与入口，再初始化运行时。没有通过的字节不调用业务入口。
- 每次新会话使用独立运行环境与配置副本。允许网络访问。文件访问仅限 Runner 授予的模块专用绝对目录，缺失、空或相对路径不授予文件访问。宿主异步能力返回值需可在 EVC 中等待。

## RUN-03 宿主能力白名单

下表是 EVC 允许获取的全部宿主回调。通道方法见 IOS-02。网页无法直接调用这张表。业务 EVC 按 OWN-02 在其运行环境内访问业务接口，按 OWN-03、OWN-04 通过回调返回命令。HTTP 代理、直接发送 SDK 事件和购买上报均不新增为宿主回调。

| 名称 | 输入 | 结果与作用 |
|---|---|---|
| `requestTrackingAuthorization` | 无 | 异步整数状态，同一会话复用请求 |
| `initializeFacebook` | 字符串 ID、Token | 异步返回空字符串表示已受理，原生平台错误返回错误码 |
| `registerPostMessage` | 模块可调用对象 | 注册本会话处理函数，接收消息 Map，返回命令 Map |
| `pauseHostMusic` | 无 | 异步登记本会话暂停 |
| `resumeHostMusic` | 无 | 异步释放本会话暂停 |
| `presentWebPage` | URL、设置 Map、脚本字符串 | 异步受理平台页，宿主附加会话标识 |

不向 EVC 开放下载提示、普通网页入口、任意原生方法调用或签名密钥。禁止将新增工具或调试操作隐式加入能力表。

## RUN-04 初始化预算和清理

同一模块只运行一次入口，所有调用共享完成状态。从执行初始化开始，累计可用时间 **15 秒**，不含下载、装载和等待 ATT 回调的时间。ATT 返回后继承剩余预算。例如已经执行 4 秒时申请 ATT，等待 30 秒后余 11 秒。配置请求自身超时也受该剩余预算约束。

初始化完成即撤销该定时器，仍保留页面消息需要的运行环境。未处理异常或超时时关闭桥接，宿主收到初始化失败。释放时使未完成初始化退出，拒绝后续能力调用，清除回调，归还本会话音乐暂停，异步请求关闭本会话窗口，不能无限等待原生关闭。旧会话只能移除仍归自己所有的通道处理器。
