"""Mirror Issue state to an organization or personal Project."""

STATUS = {
    "requirements": "需求待审核",
    "revise": "待修订",
    "designing": "设计生成中",
    "design": "设计待审核",
    "coding": "开发中",
    "test": "测试中",
    "merge": "待合并",
    "build": "构建中",
    "release": "发布待审核",
    "publishing": "发布中",
    "published": "已发布",
    "blocked": "阻塞",
}


def sync_project(github, number, issue, state, reviewers, owner_type="organization"):
    if owner_type not in {"organization", "user"}:
        raise ValueError("Project owner type must be organization or user")
    project = github.graphql(
        """query($owner:String!, $number:Int!) {
          OWNER_TYPE(login:$owner) {
            projectV2(number:$number) {
              id fields(first:50) { nodes {
                ... on ProjectV2Field { id name dataType }
                ... on ProjectV2SingleSelectField { id name options { id name } }
              } }
            }
          }
        }""".replace("OWNER_TYPE", owner_type),
        owner=github.repository.split("/")[0],
        number=number,
    )[owner_type]["projectV2"]
    if not project:
        raise ValueError("Pilot Project not found")
    fields = {field["name"]: field for field in project["fields"]["nodes"] if "name" in field}
    item = github.graphql(
        """mutation($project:ID!, $issue:ID!) {
          addProjectV2ItemById(input:{projectId:$project,contentId:$issue}) { item { id } }
        }""",
        project=project["id"],
        issue=issue["node_id"],
    )["addProjectV2ItemById"]["item"]["id"]
    status_field = fields["Status"]
    status = next(
        option["id"] for option in status_field["options"] if option["name"] == STATUS[state["phase"]]
    )

    def update(field, value):
        github.graphql(
            """mutation($project:ID!, $item:ID!, $field:ID!, $value:ProjectV2FieldValue!) {
              updateProjectV2ItemFieldValue(input:{
                projectId:$project,itemId:$item,fieldId:$field,value:$value
              }) { projectV2Item { id } }
            }""",
            project=project["id"],
            item=item,
            field=field["id"],
            value=value,
        )

    update(status_field, {"singleSelectOptionId": status})
    pull = state.get("pr") or {}
    candidate = state.get("candidate") or {}
    release = state.get("release") or {}
    for name, text in {
        "需求类型": "功能",
        "优先级": "P2",
        "关联分支": pull.get("branch"),
        "PR 链接": pull.get("url"),
        "测试报告链接": state.get("ci_url"),
        "制品地址": release.get("asset_url") or candidate.get("url"),
        "发布单号": release.get("tag"),
        "审核人": ", ".join(map(str, sorted(reviewers))),
    }.items():
        field = fields[name]
        if text:
            update(field, {"text": text})
        else:
            github.graphql(
                """mutation($project:ID!, $item:ID!, $field:ID!) {
                  clearProjectV2ItemFieldValue(input:{
                    projectId:$project,itemId:$item,fieldId:$field
                  }) { projectV2Item { id } }
                }""",
                project=project["id"],
                item=item,
                field=field["id"],
            )
