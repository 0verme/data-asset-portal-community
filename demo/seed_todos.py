"""Insert-only examples for the local Community SQLite demo."""

import json


def seed_todos(connection):
    # Do not graft demo links or events onto existing tasks on replay, or
    # resolve synthetic names against unrelated objects in an edited catalog.
    if connection.execute("SELECT 1 FROM p_governance_todo LIMIT 1").fetchone():
        return
    if connection.execute(
        "SELECT COUNT(*) FROM p_indicator_item WHERE is_deleted='N' AND "
        "((indicator_pk=1 AND indicator_id='PRD00001') OR (indicator_pk=2 AND indicator_id='PRD00002'))"
    ).fetchone()[0] != 2:
        return
    examples = [
        ("demo-intake", "梳理门店新开业日期的统计规则", "先向业务团队确认定义，再关联资产。", "medium", None, None),
        ("demo-review", "核对在售商品数与商品动销率的统计范围", "确认动销率分母是否包含临时下架商品。",
         "high", "admin", "2025-12-01"),
    ]
    for key, title, description, priority, owner, due in examples:
        review = key == "demo-review"
        note = "已核对两项指标的登记口径，等待业务复核。" if review else ""
        connection.execute(
            "INSERT INTO p_governance_todo (todo_id,title,description,priority,assignee,due_date,"
            "note,resolution,source,status,is_deleted,row_version,created_by,updated_by,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,'','manual',?,'N',?,'admin','admin',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",
            (key, title, description, priority, owner, due, note, "review" if review else "pending", 3 if review else 1),
        )
        initial = dict(title=title, description=description, priority=priority, status="pending")
        if review:
            connection.executemany(
                "INSERT INTO p_governance_todo_asset (todo_id,asset_type,asset_pk,active) VALUES (?,'indicator',?,'Y')",
                [(key, 1), (key, 2)],
            )
            initial.update(assignee=owner, dueDate=due, assets="indicator:PRD00001, indicator:PRD00002")
        history = [("create", {k: dict(before=None, after=v) for k, v in initial.items()})]
        if review:
            history.extend([
                ("start", {"status": dict(before="pending", after="in_progress")}),
                ("submit", {"status": dict(before="in_progress", after="review"), "note": dict(before="", after=note)}),
            ])
        connection.executemany(
            "INSERT INTO p_governance_todo_event (todo_id,row_version,action,actor,reason,changes_json,created_at) "
            "VALUES (?,?,?,'admin','演示数据',?,CURRENT_TIMESTAMP)",
            [(key, version, action, json.dumps(changes, ensure_ascii=False))
             for version, (action, changes) in enumerate(history, 1)],
        )
