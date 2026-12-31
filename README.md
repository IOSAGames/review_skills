# Review Skills

四个 Codex 技能独立维护在这个仓库。管理平台保存仓库地址、Git 版本和项目关联提示词。每次任务开始时检出一次，从同一份源码安装四个目录，执行期间不再更新。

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

默认安装到 `$CODEX_HOME/skills`，未设置时为 `~/.codex/skills`。可用 `--codex-home <目录>` 指定隔离环境。首次安装无需 --update。更新替换前会备份有变化的旧技能目录，保留原 manager.path。不要在已安装目录直接开发，修改源码仓库后重新安装。校验失败时保留原技能，安装过程中出现可捕获的文件错误时尝试恢复原目录。版本、提交和备份目录记录在 `.review-skills/installed.json`。备份仅保留在本机。

Windows 首次使用本机管理端，添加 `--manager-home <管理端根目录>`，也可以从管理端仓库运行 `./scripts/install-project-sync.ps1 -SkillsRoot ../review_skills -Update`。远程连接使用预设的 APPSTORE_MANAGER_URL 与 APPSTORE_MANAGER_TOKEN。不要把会话信息、连接文件、签名种子或业务配置提交到仓库。

## 项目关联与续跑

在管理端复制整段关联指令，在 App 根目录发送给 Codex。指令明确安排每个技能及目标项目。单独运行客户端不会调度其他技能。项目的第 3 步允许独立回传已有资料和核验网页。确认初始化仍需签名和 CDN 回执。Git 提交、网页公开和对象覆盖遵循当前任务的授权范围。工程功能或数据处理发生变化时请重新核对提交材料。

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
