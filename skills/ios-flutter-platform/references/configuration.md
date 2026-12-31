# 配置与本地构建

优先使用目标应用自身的配置。`tool/config.json` 是构建输入，禁止用其他应用的值补空。检查目标的环境变量占位符、flavor、xcconfig 和现有 Runner 值。其他业务凭据优先沿用目标项目原有来源，不要复制到新的受版本控制文件。若已有配置由环境管理，使用 `--manual config` 并保持原有注入机制。原文件属于其他工具时隔离路径并更新读取器、测试与说明。

| 字段 | 行为 |
|---|---|
| AppAddress、AppChannel | API 根地址和字符串渠道，同步到热更源码。任一为空跳过配置请求。显式空字符串会清掉对应源码值，旧配置省略字段则保持原常量 |
| PLATFORM_PATCH_URL | 同步到 Runner 的 PlatformPatchURL。显式空值移除该键并跳过下载。不要清空已有可用地址 |
| FACEBOOK_APP_ID、FACEBOOK_CLIENT_TOKEN | 备用凭据。只有非空时写入 plist，并随 ID 管理对应 fb scheme。远程凭据按整组优先，远程无效时回退本地，不混用两组 |
| FACEBOOK_DISPLAY_NAME | 优先保留已有显示名，新项目取应用显示名 |
| PrivacyUrl | 由各目标的 `Info.plist` 管理，缺失时补空串。迁移时清除旧隐私网址，保留独立配置的新地址。空值使用随包隐私 HTML。不要从 `tool/config.json`、远端选项或旧 URL 回填 |
| TestUserID、EnableDebugLog | 可选的 Runner 调试配置。默认不创建这两个键，只有需要时才分别设置测试网页地址和日志开关。保留项目显式配置 |

业务模块向根地址附加 `/platform/config`。保留 v2 信封与服务端协议，字段包含渠道、语言、地区、时区。网页按 TestUserID、远程 su、模块目录缓存、旧 UserDefaults 顺序选择。只缓存有效地址。

## 接口调试日志

需要本地调试时，在 `ios/Runner/Info.plist` 中添加或修改布尔键 `EnableDebugLog` 为 true，重新构建 Runner。调试结束可移除该键。未设置或值为 false 时不输出接口日志。该开关独立于构建模式，开启时完整解密结果可能包含 Token、Facebook ID、用户信息和带会话参数的网页地址。发布前关闭，勿把原文放入报告、聊天或上传的日志。

按 `[config]` 筛选控制台。请求前的 `POST` 显示实际接口地址，`Request parameters` 显示送入加密的 JSON。收到有效 v2 响应后，`Decrypted config response body` 显示解密后、解析 JSON 前的完整字符串。长文本按 `[part 1]`、`[part 2]` 等顺序分段，去掉各段前缀后直接拼接。解密失败时保留失败阶段提示。

升级已有应用时检查 `evcModules.hot.source` 中的请求和日志实现。保留自定义接口逻辑及地址、渠道，按需合并 `config_logging_test.dart`。使用 `tools.cmd` 选项 3 重新编译业务模块。新日志在应用加载更新后的业务 EVC 时生效。

## 项目级 EVC 签名

`integrate.py` 预览时只列出计划。首次应用时，安装器生成 32 字节随机 Ed25519 种子，独占创建 `.evc-signing/ed25519.seed`，并把对应公钥写入适配记录 `publisher` 指向文件的 `platformPublisherKey`。执行时需要支持 Ed25519 的 OpenSSL 或 Python `cryptography`。若系统 OpenSSL 不支持，可在隔离环境中用 `uv run --with cryptography python` 代替 `python` 运行安装与检查脚本。Dart 构建仍使用原有的 `cryptography` 包。

| evc_signing | 处理 |
|---|---|
| `will_generate` / `generated` | 预览或完成首次生成。首次生成后提醒用户将种子单独备份到安全存储 |
| `reused` | 已有项目种子。核对公钥后复用，不覆盖种子 |
| `public_only` | 已有公钥但无种子。只需要运行 App 的环境可继续使用公钥。签名机器须恢复原种子 |
| `invalid` | 核对种子长度、文件类型、公钥及两者是否匹配。不得靠重生成、关闭验签或修改公钥来绕过错误 |

- 将公钥与 `.gitignore` 一起提交。私有目录 `/.evc-signing/` 必须被 Git 忽略。不要把种子放入源码、Flutter 资源、Runner.app、Skill、分发 ZIP、日志或聊天。不要自动备份到外部服务。
- 换电脑、重新克隆或使用 CI 时，从该项目的安全备份把原始 32 字节文件恢复到同一相对路径，避免额外换行或编码转换。构建只读项目文件，不搜索用户目录，也不读取旧签名路径环境变量。签名时再次核对公钥，私钥丢失无法靠公钥恢复。
- 旧版接入保留既有公钥。安装器仅更新能识别的未定制旧签名工具和资源检查脚本。对保留差异的定制版本，按工具链合并 `_publisherKeyPair(root)`、签名路径和资源检查，再运行验证。不要自动搬运本机的旧种子。已发布 Runner 若要换钥，需要单独安排公钥更新和新旧补丁兼容。
- 在已有项目只需补齐签名时，先检查公钥是否存在和项目密钥状态。恢复匹配的密钥后直接验证，不需要改动业务配置。

## 命令

在目标应用根目录用项目 SDK 运行。Windows 可使用 `tools.cmd`，也可使用 `dart run tool/menu.dart`。

| 命令 | 用途 |
|---|---|
| `dart run tool/sync_ios_config.dart` | 仅写 Runner 配置与热更源码。先核对现有配置，防止覆盖环境占位符 |
| `dart run tool/build_ios.dart` | 同步配置、编译两个模块并按配置签名，不生成 IPA |
| `dart run tool/build_platform.dart` | 编译当前两个源码，不先同步 |
| `dart run tool/build_platform.dart --hot` | 仅编译当前业务模块，不改空模块和配置 |
| 追加 `--remote` | 显式生成签名版，HTTP 配置默认要求签名 |

原始产物位于 `build/platform/`，签名产物位于 `build/remote_patch/`。新项目实际编译出 `<namespace>_core.evc` 和 `<namespace>_live.evc`。旧版保持 `platform.evc`、`platform_hot.evc`。文件名以记录的 `evcModules` 为准，`tools.cmd` 的[操作方式](project-adaptation.md)始终相同。Runner 只下载所配置的单一 URL。保留原始 EVC 后附 Ed25519 签名的格式。签名构建及部署状态分开报告。

所有构建模式使用相同机制。
