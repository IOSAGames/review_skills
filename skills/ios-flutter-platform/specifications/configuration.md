# 业务配置和同步

[总目录](index.md) · [Runner 快照](native.md) · [工具菜单](tools.md)

## CFG-01 输入字段

项目根 `tool/config.json` 是本地构建输入。UTF-8 JSON 对象，字段值为字符串，读取时去首尾空白。保留其他工具拥有的字段，发现同名异构配置先隔离或手工合并。标准空配置如下。

```json
{
  "AppAddress": "",
  "AppChannel": "",
  "PLATFORM_PATCH_URL": "",
  "FACEBOOK_APP_ID": "",
  "FACEBOOK_CLIENT_TOKEN": "",
  "FACEBOOK_DISPLAY_NAME": ""
}
```

| 字段 | 目的地 | 空值、省略和约束 |
|---|---|---|
| `AppAddress` | 业务模块的 `_appAddress` | 去掉末尾斜杠。允许协议、主机、可选端口和路径，禁止用户信息、查询或片段。显式空清除，旧配置省略保留现有值 |
| `AppChannel` | 业务模块的 `_appChannel` | 显式空清除，省略保留。与 API 地址任一个为空都跳过请求 |
| `PLATFORM_PATCH_URL` | Runner `PlatformPatchURL` | 必填键，值可为空。空时删除 plist 旧值并跳过热更，不影响本地编译。非空为单个完整下载地址 |
| `FACEBOOK_APP_ID` | `FacebookAppID` 和受管的 URL Scheme | 可省略，非空只能含数字，空时不覆盖已有值。运行时另按 FB-03 验证 |
| `FACEBOOK_CLIENT_TOKEN` | `FacebookClientToken` | 可省略，非空才写入 |
| `FACEBOOK_DISPLAY_NAME` | `FacebookDisplayName` | 可省略，按配置名、原 Facebook 名、应用显示名、Bundle 名顺序取可用名称 |

两个地址非空时均须为可解析的 HTTP(S) 绝对 URL，主机非空，端口 1 至 65535，无空白或反斜杠。缺少必填键、错误类型、非法地址或非法 ID 在落盘前失败，错误输出不包含敏感值。

## CFG-02 首次接入与保留原值

优先保留目标已有配置。首次补齐缺失值可从目标 plist、已有业务模块明确的字面量和应用名取得。环境变量、构建替换符、flavor 差异或动态表达式需保持原注入方式。不能用模板空值清除未知现有配置。新项目不带原工程服务器、渠道、测试 URL、应用 ID、令牌或签名身份。

字段缺失和用户主动写入空串按 CFG-01 分别处理。已有业务模块中无法安全解析的常量应先确认来源。配置可为空，接入和宿主启动不要求业务服务在线。API 和渠道只配置一个时报告不完整。

## CFG-03 同步的修改范围

- 修改业务入口的两个顶层字符串常量，保留其余代码、注释和自定义逻辑。对特殊字符、引号、换行和 Dart 插值正确转义。同步所需声明找不到或类型错误时停止并保留原文件。
- 更新 plist 时保持 XML 或二进制格式、无关字段、URL 类型和 URL Scheme。注册新 `fb<APP_ID>` 一次，替换旧受管 ID 的 scheme 并去重，其他 scheme 保持。移除废弃的 `PlatformPatchSHA256`。不能无损保留的二进制日期精度须显式报错。无变化时不重写文件。
- `TestUserID` 和 `EnableDebugLog` 是可选键。默认生成的 `Info.plist` 中均不包含这两个键。接入、重跑、配置同步和构建均不为缺失的键补写空字符串或布尔 NO。保留项目已有的显式值及类型。运行时缺少前者则跳过测试地址，缺少后者则关闭调试日志。
- Runner 的 `PrivacyUrl` 缺失时补空字符串。若仍指向迁移前的旧隐私网址，清空该值并清除对应构建配置中的旧地址。保留独立配置的新地址和显式空值。按 WEB-05 使用构建后 plist 的值，空值展示包内隐私协议 HTML。不得从旧代码或平台配置回填地址。
- 新增 `FacebookAutoLogAppEventsEnabled` 和 `FacebookAdvertiserIDCollectionEnabled` 时默认 false。配置真实用途的 `NSUserTrackingUsageDescription`。既有更严格限制应保留。
- 不自动放宽 ATS，不把局域网调试说明当作公网权限开关。同步与编译遵循 BUILD-02 的事务边界。
