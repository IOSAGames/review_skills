---
name: appstore-project-sync
description: 查询 App Store 管理平台、关联本地项目、配置工程参数、核验并上传签名 EVC、回传商店资料及截图、核对 Git 远端和验收。按用户或项目关联指令指定的步骤执行。
---

# 管理平台客户端

本技能只处理平台交互。使用当前任务指定的步骤，不安装或调度其他技能，不编写 Flutter 功能、生成文案或发布网页。响应中的 next 和 nextAction 是状态提示。单独“绑定项目”只执行 bind，单独“获取配置”先执行 plan；不要据此扩展到完整接入。

## 关联与查询

在 App 根目录后台运行。下文命令指 `python -X utf8 -B "<本技能目录>/scripts/sync.py" <命令> --manager-url "<接口地址>" --id "<项目ID>"`。有绑定时可沿用同一 ID，禁止按项目名猜测。检查本地独立仓库、当前分支和目标项目是否对应。缺少 Git 可用 ensure-git。不要切换分支或账号。

Windows 管理机复用 P1-LAN-Manager 的本机授权会话。管理目录取 APPSTORE_MANAGER_HOME 或技能目录中保留的 manager.path。远程使用 APPSTORE_MANAGER_URL 与 APPSTORE_MANAGER_TOKEN。地址不同或身份冲突时停止相关写入。令牌、连接凭据、私钥与配置值不得输出或入库。

| 命令 | 范围 |
|---|---|
| `inspect` | 仅检查本地工程、分支、截图设备和文件缺项，无需连接平台 |
| `plan` | 读取平台状态、配置匹配结果和回执，传递顶层 facebook 版本、local.screenshotDevices、目标项目的 `proposedRepoName`、分支和缺项给当前任务。不会安装或更新技能 |
| `bind` | 保存本机关联。第 3 步有既有 origin 时关联仓库和当前分支，保留签名及历史资料。不会初始化或上传 |
| `configure` | 工程结构通过后，将平台参数写入 Git 忽略的 tool/config.json，复验配置并生成本机更新工具。不会构建、上传 |
| `onboard` | 对已验证工程按项目配置调用原有构建工具，通过管理端核验签名、上传差异、回读 CDN、确认初始化并同步现有资料。仅在任务要求初始化或更新且发布范围获准时执行 |
| `upload-evc` | 只上传本地已构建、已签名且与配置相符的两份产物，不重新编译。由平台核对项目公钥及 CDN，首次通过后确认初始化 |
| `sync` | 回传现有资料、截图和工程检查结果。已保存参数的第 3 步也可独立回传，不会触发 EVC 构建上传 |
| `verify-remote` | 只复核已关联仓库的当前分支、公钥及提交，不推送，不回传资料 |
| `verify` | 等同于 `plan --require-complete`。退出码 2 表示还有待办。分别报告初始化、工程验证、网站、截图、远端提交和资料回传状态 |
| `install-tool` | 为已绑定工程补装本机更新工具 |

## 写入和续跑

- setupStep 为 1、2 时先在平台保存参数。第 3 步可关联、回传资料和独立发布网站，初始化仍须通过平台的签名与 CDN 校验。没有 S3 或工程校验未通过时记录影响，继续可执行的独立步骤。不要用本地绑定或 Flutter 单元测试代替平台验收。
- 核对本地工作区、平台目录与发布授权。保留已有项目签名，公钥不一致或验签失败时停止上传。两个签名文件各不超过 4 MiB。相同文件跳过，已授权的不同内容会覆盖同名文件。上传后按回读结果判断，网络中断先核对状态，再复验未完成项。local.configMatches 仅表示本地参数一致。local.setupMatches 还需本地构建和远端回执一致。
- 设备识别以标准 Runner Release 配置优先。仅有 Release-<名称> 时核对各配置是否一致。找不到 Runner 的资料仓库按历史双设备模式处理，自定义原生目标需人工核对范围。按 Release 设备回传 AppStore/资料.txt、App Review Notes.txt、privacy.html、support.html 和 images 下每种支持设备五张截图。iPhone 优先使用完整的 iPhone-1320x2868 目录。只回传与实际发行行为一致的资料。有冲突保留人工修改并指出具体字段。
- Git 写入仅限已授权的目标。核对当前分支、CI 触发条件、工作区、暂存区和历史。保留无关改动。Flutter 项目将 framework_manifest.json 及其中 publisher 对应的公钥源码一起提交，检查 publisherInCommit。严禁提交私钥、签名种子、.evc-signing、tool/config.json、本机绑定、凭据或更新入口。不要强推或改写历史。
- 已有 origin 沿用原授权。核对并提交本次范围后用 `sync --push <完整HEAD> --approve` 推送及回读。已一致时用 verify-remote。推送失败仍可单独 sync，外部操作结果未知时先复核再重试。
- 本地没有远端且平台未绑定仓库时，首次申请建库授权前使用 `plan` 中对应项目的 `proposedRepoName` 展示完整目标。例如 `Test Demo` 对应 `Test-Demo`。获准后在推送命令追加 `--new-repo "<已确认的仓库名>"`，可用 `--github <平台账号ID>` 选择账号。沿用用户明确指定的其他合法仓库名。已授权的建议名不重复询问，不改项目名或 App 名。
- 遇到 GitHub 错误时，转述管理端返回的 HTTP 状态、脱敏原因和请求 ID。仅有 403 时无法确定具体缺失的权限。先用 `plan` 核对绑定，禁止重复建库或接管同名仓库。
- configure 或 onboard 生成 AppStore-Update.cmd 或 AppStore-Update.command。菜单用于手动 Git 更新、重建并上传或仅上传已有产物。不要自动打开窗口。只在 verify 返回 0、complete=true 且要求的测试通过时报告完整接入成功。构建、真机、发布与提审结果分开说明。
