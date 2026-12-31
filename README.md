# Review Skills

四个 Codex 技能和[项目关联流程](workflows/associate.md)在这个仓库维护。管理平台提供仓库地址、Git 版本、管理平台地址和项目 ID。每次任务开始时检出一次，从同一提交安装四个技能并读取流程，执行期间不再更新。

| 技能 | 输入 | 结果 |
|---|---|---|
| [appstore-project-sync](skills/appstore-project-sync/SKILL.md) | 授权会话、管理平台地址、项目 ID 和 App 根目录 | 项目状态、本地关联、配置、签名产物上传、资料回传及验收 |
| [ios-flutter-platform](skills/ios-flutter-platform/SKILL.md) | 工程及平台指定的 SDK 版本 | 本地工程、构建工具、验证记录 |
| [appstore-materials](skills/appstore-materials/SKILL.md) | 实际发行功能、设备、文案和截图 | AppStore 目录中的文字、网页和图片 |
| [cloudflare-page-upload](skills/cloudflare-page-upload/SKILL.md) | 管理端授权、项目 ID、两个 HTML 文件 | 公开网址、内容核验及资料与 Runner 回填 |

## 安装或更新

需要 Python 3.10+、Git 和仓库读取权限。检出管理端指定的分支、标签或提交，在仓库根目录运行以下命令。

~~~sh
python -X utf8 -B scripts/install.py --check
python -X utf8 -B scripts/install.py --update
~~~

默认安装到 `$CODEX_HOME/skills`，未设置时为 `~/.codex/skills`。可用 `--codex-home <目录>` 指定隔离环境。首次安装无需 `--update`。安装器将流程副本保存在同一主目录下的 `.review-skills/workflows/associate.md`。更新前备份有变化的技能与流程目录，保留原 `manager.path`。只修改流程时无需替换技能目录。校验失败时保留原文件，安装途中发生可捕获的文件错误时尝试恢复原目录。版本、提交、流程路径和备份目录记录在 `.review-skills/installed.json`。备份仅保留在本机。

Windows 首次使用本机管理端，添加 `--manager-home <管理端根目录>`，也可以从管理端仓库运行 `./scripts/install-project-sync.ps1 -SkillsRoot ../review_skills -Update`。远程连接使用预设的 APPSTORE_MANAGER_URL 与 APPSTORE_MANAGER_TOKEN。不要把会话信息、连接文件、签名种子或业务配置提交到仓库。

## 项目关联与续跑

在管理端复制关联指令，在 App 根目录发送给 Codex。按指定版本的 [workflows/associate.md](workflows/associate.md) 执行，第一步从同一检出安装或更新全部技能。续跑时重复发送关联指令，核对已有结果后补齐缺项。单独运行平台客户端只执行指定命令。

如果项目没有本地仓库且平台未绑定仓库，`bind` 会初始化 Git。已有远端或平台绑定时优先复用。两者都没有时，完成平台初始化并获授权后，使用默认 GitHub 账号按预览的仓库名创建私有仓库，关联 `origin`、推送并核验远端提交。 管理端和 `plan` 共用 `proposedRepoName`。例如项目 `Test Demo` 会预览为 `Test-Demo`，项目及 App 名称保持不变。

维护步骤、依赖关系和验收规则时，直接修改并提交 `workflows/associate.md`。使用 `main` 的新任务会读取最新提交。需要固定版本时，在管理端填写包含流程文件的标签或完整提交号。临时检出已清理时，核对安装回执的 `revision` 后可读取同一提交的本机流程副本。

本机客户端可在 App 根目录执行以下只读命令。在 macOS 或自定义 CODEX_HOME 环境替换脚本路径。

~~~powershell
$sync = "$HOME/.codex/skills/appstore-project-sync/scripts/sync.py"
python -X utf8 -B $sync plan --manager-url "<管理端地址>" --id "<项目ID>"
python -X utf8 -B $sync verify --manager-url "<管理端地址>" --id "<项目ID>"
~~~

verify 退出码 0 表示当前完整验收通过，2 表示尚有待办。检查输出中的 complete 及 delivery.checks。真机验证、构建、提审独立记录。

## 测试和发布

~~~sh
python -X utf8 -B -m unittest discover -s tests
python -X utf8 -B skills/ios-flutter-platform/scripts/check_specifications.py
python -X utf8 -B -m unittest discover -s skills/ios-flutter-platform/scripts -p test_project_layout.py
node --test tests/materials.test.cjs
~~~

资料脚本需要 Node.js 18+，图片校验依赖 sharp，可使用 Codex 自带运行时或 NODE_PATH。管理端联测使用同级仓库，或设置 REVIEW_SKILLS_ROOT 指向本仓库。在管理端运行 npm run check 和 npm run test:platform。发布时同步更新 VERSION、manifest.json 和 CHANGELOG.md，以 Git 提交或标签锁定配套版本。回退时从指定历史版本重新安装整个技能包。
