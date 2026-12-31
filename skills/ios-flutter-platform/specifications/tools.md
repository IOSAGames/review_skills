# 构建工具与资源边界

[总目录](index.md) · [同步规则](configuration.md) · [EVC 身份](runtime.md)

## BUILD-01 菜单和命令

保留项目根 `tools.cmd` 的双击和终端用法，自动切到脚本所在目录执行 `dart run tool/menu.dart`，操作结束恢复工作目录、返回退出码，非零退出时保留错误可见。工具在目标项目内独立运行，不要求 Skill、原始框架目录或手工输入项目内部模块路径。

| 编号 | 对应命令 | 必须产生的效果 | 保持不变 |
|---|---|---|---|
| 1 | `dart run tool/build_ios.dart` | 同步配置，编译空模块和业务模块，按规则签名 | 不创建 IPA、不发布 |
| 2 | `dart run tool/sync_ios_config.dart` | 仅同步配置到 plist 和业务源码 | 所有已存在的原始和签名 EVC |
| 3 | `dart run tool/build_platform.dart --hot` | 按当前源码只编译业务模块，按规则签名 | 不先同步，不改空模块 |
| 4 | `dart run tool/build_platform.dart` | 按当前源码编译两个模块，按规则签名 | 不先同步，不改业务源码和 plist |
| 0、q、Q、输入结束 | 退出 | 结束菜单 | 不执行新任务 |

清理编号首尾空白，无效编号提示并继续。每个任务重置退出码，失败后允许重新选择。菜单显示项目实际产物名称。构建命令可追加 `--remote`。`build_ios.dart` 兼容 `--prepare-only`。非法参数返回 64，执行失败返回非零并给出原因。选项 3、4 虽不同步仍会读取配置判断签名条件。

## BUILD-02 输出、签名与失败保护

1. 使用项目 SDK，分别收集目标模块的 Dart 源码和相对路径，过滤链接，统一换行，要求根入口 `main.dart`。按 RUN-01 编译并验证入口。工具适配项目的实际目录和模块名。
2. 原始字节写入 `build/platform/<filename>`。补丁配置为 HTTP 或明确传入 `--remote` 时，另按 ENC-03 签名到 `build/remote_patch/<filename>`。其他情况下本次只生成原始产物。不得把上一次遗留签名文件列作本次生成。
3. 同项目并发命令在进程内串行并持有跨进程排他锁（当前为 `build/.platform.lock`）。先读入和校验，完整准备模式按待同步源码编译。所有目标就绪才提交本次变更。
4. 文件在目标旁暂存，保留恢复副本，按单文件原子替换。失败时恢复已改部分，无法恢复需保留恢复材料并报告。相同内容可跳过。配置、编译、签名失败不得留下新旧混用的输出。
5. 产物仅保存在本地。原始、签名、已验签、已部署分别报告。不得自动替用户上传、签发到外部服务、归档或上架。

## BUILD-03 原生打包顺序与检查

Debug、Profile、Release 保持相同的 EVC 获取和权限规则。保留宿主已有构建阶段和错误传递。当前 Runner 按以下顺序执行。

1. `ios/Flutter/configure_info_plist.py` 处理 `BUILT_PRODUCTS_DIR/INFOPLIST_PATH` 的构建后 plist。Debug/Profile 且未禁用端口发布时去重开发调试服务并保留所需本地网络说明，供 Flutter 后续注入。Release 或禁用发布时清理调试用的 `_dartVmService._tcp` 和工具默认说明，保留宿主原有 Bonjour 服务和自定义用途描述。
2. 执行 Flutter `xcode_backend.sh embed_and_thin`。按工程实际脚本沙箱配置输入输出权限。
3. `ios/Flutter/check_platform_resources.py` 检查 `TARGET_BUILD_DIR/WRAPPER_NAME` 指向的实际应用包。应用包不存在、发现 EVC、QJS、模块资源目录、被扁平复制的模块源码、`.evc-signing` 或 `.seed` 均须使构建失败。核对实际内容，避免误伤同名无关资源。

有 WEB-05 入口的目标需包含可离线阅读的隐私 HTML。使用 `--privacy-html` 传入应用包内相对路径或合并等效检查，验证文件确实存在且非空，拒绝绝对路径和越界引用。复核本地化和相关样式资源。没有隐私入口的项目无需增加此项。

不得在 pubspec assets、原生资源或 Runner.app 中打包配置文件、模块源码、补丁产物和签名私钥。自动检查以外还要核对最终资源清单，特别是改名、大小写、额外 target 和资源复制脚本。
