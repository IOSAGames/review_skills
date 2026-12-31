# 平台页面 JS Bridge

[总目录](index.md) · [WebView](webview.md) · [事件上报](facebook.md)

## JS-01 注入与来源

平台脚本完整内容和消息协议由业务 EVC 按 OWN-03 生成。Runner 仅在平台设置允许 JavaScript 且脚本非空时才注册 `iosapp` 消息处理器，脚本在文档开始时仅注入主框架。普通网页不注册。消息依据 WebKit 提供的真实 frameInfo 和 securityOrigin 判断，不能信任消息体自行声明的来源。

接收须同时满足主框架、协议相同、主机相同、有效端口相同。协议和主机忽略大小写。按初始 URL 固定来源，HTTP 默认 80，HTTPS 默认 443，来源端口 0 按默认处理。子框架、跨域、协议改变或非等价端口拒绝。跨域跳转不得更新信任来源。

## JS-02 页面调用与信封

公开入口 `window.iosapp.postMessage(name, params)`。name 须为非空白字符串。字符串参数先 JSON.parse，失败丢弃。按现有兼容逻辑将缺省或假值归为空对象，最终必须是非数组对象。页面通过 `window.webkit.messageHandlers.iosapp.postMessage` 发送信封，以下为打开外部网页的示例。

```json
{"body":{"name":"openWindow","parameters":{"url":"https://example.invalid/help"}},"requestedURL":"https://example.invalid/help"}
```

仅精确动作 `openWindow` 且 `params.url` 为字符串时附加顶层 `requestedURL`。原生检查信封、body 字典及其 JSON 可序列化性，独立保留已验证 requestedURL。仅把 body 经 `webMessage` 送到当前会话的 EVC 回调。缺处理器、会话失效或数据类型错误时无副作用。

## JS-03 动作解析和指令

本节分支、动作别名和参数解析全部由业务 EVC 实现，原生仅复核并执行命令。先验证 `name` 为字符串、`parameters` 为 Map。精确的 `openWindow` 独立处理，要求非空字符串 url，返回含 `command=openURL` 和 `url` 的字典。原生再次按 WEB-01 校验，并要求 URL 等于本次信封中保存的 requestedURL，满足条件才调用系统外部打开接口。

其他动作对名称去首尾空白并转小写。`value` 缺失或 null 时默认为 0，允许数字或可解析的数字字符串，拒绝布尔、对象、NaN 和无穷值。`currency` 为字符串时直接传递，否则普通事件使用空串。购买必须有非空字符串币种。

| 规范化输入 | command | name |
|---|---|---|
| `completeregistration` | `logEvent` | `fb_mobile_complete_registration` |
| `addtowishlist` | `logEvent` | `fb_mobile_add_to_wishlist` |
| `addtocart` | `logEvent` | `fb_mobile_add_to_cart` |
| `purchased` | `logPurchase` | `purchased` |
| 其余非空名称 | `logEvent` | 规范化名称 |

事件命令只传 `command`、`name`、`value`、`currency`。不合规输入返回空结果。例如，`{"name":"Purchased","parameters":{"value":"12.50","currency":"USD"}}` 返回数值 12.5 的购买命令。预期原生行为见 FB-04。

## JS-04 执行边界

原生发送消息前、异步结果返回后各验证一次当前会话。过期响应、未知命令、错误字段和不匹配 URL 一律忽略。页面不能要求原生执行任意方法、授权、初始化 SDK 或控制音乐。只有平台业务模块经 RUN-03 可以请求列明的宿主能力。网页和平台业务模块均无下载弹窗接口。
