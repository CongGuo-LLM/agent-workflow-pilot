# GitHub 研发 Agent 试点

用一个 Python 示例服务验证整条链路：Issue → 需求审核 → Codex 设计 → 设计审核 → Codex 提 PR → CI → 人工审核和合并 → 候选制品 → 发布审核 → GitHub 预发布 → 关闭 Issue。

## 一次性配置

1. 创建独立仓库 `agent-workflow-pilot`。把本目录作为仓库根目录提交到 `main`。创建 `agent-pilot` 仓库标签，并允许仓库使用 GitHub 托管的 Ubuntu runners。个人账号的配置见下文。
2. 创建组织级 GitHub Project，把仓库变量 `PILOT_PROJECT_NUMBER` 设为 Project URL 最后的数字。将 `Status` 设为单选字段，选项使用 `automation/project.py` 中的中文状态值。创建以下文本字段：`需求类型`、`优先级`、`关联分支`、`PR 链接`、`测试报告链接`、`制品地址`、`发布单号`、`审核人`。Issue 上 App 写入的状态评论是流程记录，Project 是镜像。
3. 创建两个组织 GitHub App，仅安装到试点仓库。由于首版使用 GitHub Actions 事件，App 的 Webhook 可关闭。

   | App | 权限 |
   |---|---|
   | 流程 App | 仓库权限 Contents、Issues、Pull requests、Actions 均为读写。组织 Projects 为读写。Actions 写用于重跑失败的构建。 |
   | 发布 App | 仓库权限 Contents 读写。用于创建试点标签和发布预发布。 |

4. 在仓库 Settings → Actions → Variables 配置 `PILOT_FLOW_APP_CLIENT_ID`、`PILOT_RELEASE_APP_CLIENT_ID`、`PILOT_PROJECT_NUMBER`、`PILOT_REVIEWER_IDS`。审核人变量为逗号分隔的数字用户 ID，可用 `gh api users/<login> --jq .id` 查询。可选变量 `PILOT_CODEX_MODEL` 用于指定组织已开通的模型；留空时使用官方 Codex Action 默认模型。
5. 创建以下 Actions Environment，部署分支只允许 `main`，把凭证保存为对应 Environment 的 Secrets。审核使用 Issue 评论，不需要配置 Environment 审核人。

   | Environment | Secrets |
   |---|---|
   | `pilot-control` | `PILOT_FLOW_APP_PRIVATE_KEY` |
   | `pilot-model` | `OPENAI_API_KEY` |
   | `pilot-publish` | `PILOT_FLOW_APP_PRIVATE_KEY`、`PILOT_RELEASE_APP_PRIVATE_KEY` |

6. 保护 `main`：必须通过 PR、至少一人批准、更新提交时取消过期批准、必需检查 `Pilot tests`、应用到管理员、禁用强推和绕过。将可合并或推送到 `main` 的主体限制为人工维护者，排除两个 App。试点仓库使用两条标签规则，第一条对所有标签限制创建并只允许发布 App 绕过，第二条对 `pilot-*` 限制更新和删除。保留 squash merge 或 merge commit，首版建议只开启 squash merge。GitHub 的必需检查选择器需要先出现一次 `Pilot tests` 结果；启用严格规则前可让初始 `main` 的 CI 先执行一次。

部署时验证流程 App 无法更新 `main` 或创建标签。流程 App 的 token 只交给受信任的流程任务，Codex 任务与 PR 测试都接触不到它。GitHub 将 Release API 和 Git 写操作归入 `Contents: write`，因此还依赖标签规则和可信任务的凭证隔离约束发布路径。管理员应限制能修改工作流、仓库变量和 Environment Secrets 的用户。[GitHub Releases API 权限说明](https://docs.github.com/en/rest/releases/releases#create-a-release)

### 个人账号配置

- 在个人账号下注册流程 App 和发布 App，只安装到试点仓库。流程 App 使用上表中的仓库权限。
- 使用个人 GitHub Project 时，将 `PILOT_PROJECT_OWNER_TYPE` 设为 `user`。如果要自动同步自定义字段，按 GitHub 文档配置个人 Project 的授权，将其保存为 `pilot-control` 和 `pilot-publish` 两个 Environment 的 `PILOT_PROJECT_TOKEN`。留空 `PILOT_PROJECT_NUMBER` 可以先用 Issue 评论记录流程状态，并用 Project 自带的 Auto-add 工作流收录带有 `agent-pilot` 标签的 Issue。[Projects 自动化权限](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/automating-projects-using-actions) [配置 Auto-add](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/adding-items-automatically)
- 在启用 Agent 前配置 `main` 和试点标签的保护规则及各 Environment。GitHub Pro 支持个人私有仓库的这些能力。GitHub Free 的公开仓库也支持，公开试点只录入示例代码和测试数据，流程仅接收 `PILOT_REVIEWER_IDS` 中账号创建的 Issue。[GitHub Rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/managing-rulesets) [Environment Secrets](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#environment-secrets)

## 跑一次真实试点

1. 用 **Agent 试点需求**模板创建 Issue。目标填写「新增服务健康检查」。验收条件填写「`GET /health` 返回 200，内容类型为 JSON，正文是 `{"status":"ok"}`；现有 `GET /` 和未知路径行为保持不变」。
2. 指定审核人根据状态评论提交 `/approve requirement r-…`。审阅 Codex 写回的设计后，提交 `/approve design d-…`。指令必须是新评论，复制状态评论里的完整版本。
3. 在 PR 检查 `Pilot tests`、代码及测试，通过后由维护者手动合并。合并后的 `main` CI 会再测一次、打包 ZIP 并回写候选编号。PR 使用普通 Issue 链接，Issue 保持打开。
4. 对照合并提交和 SHA-256，提交 `/approve release rel-…`。预发布显示可下载的 `pilot.zip`，且 Issue 显示版本、Release 链接并关闭，才算通过。可下载后用 `shasum -a 256 pilot.zip` 独立核验。

驳回用 `/reject <requirement|design|release> <版本> <原因>`。需求驳回后编辑正文重新提交；设计驳回会用同一批准需求和反馈生成新版；发布驳回保留候选，等待下一次批准。失败时按状态评论提示使用 `/retry`。制品保留 14 天，过期可按状态评论的 `/retry build` 重建候选并重新审核。看板漏写、Action 中断或 CI 回调遗漏时，审核人可运行 **Pilot Flow → Run workflow**，输入 Issue 编号进行对账。

## 本地验证

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 -m unittest discover -s automation -p 'test_*.py' -v
PYTHONPATH=src python3 automation/smoke.py
PYTHONPATH=src python3 -m pilot_demo
```

基线仅提供 `GET /`；健康检查由试点 Issue 实现。合并试点后，用 `PYTHONPATH=src python3 automation/smoke.py --require-health` 验收。基线和健康检查都只绑定本地回环地址。控制流程测试使用离线 GitHub 接口替身，不创建真实 PR、标签或预发布。
