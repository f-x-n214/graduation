"""家庭绑定授权服务（MySQL 版）。

绑定关系存储在 silver_health.family_bindings 表中：
- 老人发起邀请（pending，生成 invite_code，child_user_id 为空）
- 子女凭邀请码接受（active，写入 child_user_id / authorized_at）
- 授权粒度由 can_view_health / can_view_medication / can_manage_reminders / can_receive_alerts 控制

对外返回结构保持与旧版 SQLite 接口兼容（status 中 active 映射为 accepted）。
"""

import uuid
from datetime import datetime

from db import db_transaction, execute, query_all, query_one

# 旧接口权限类型 -> family_bindings 表的授权列
PERMISSION_COLUMNS = {
    "health": "can_view_health",
    "blood_pressure": "can_view_health",
    "blood_sugar": "can_view_health",
    "weight": "can_view_health",
    "exercise": "can_view_health",
    "diet": "can_view_health",
    "medication": "can_view_medication",
    "manage_reminders": "can_manage_reminders",
    "reminders": "can_manage_reminders",
    "emergency": "can_receive_alerts",
    "alerts": "can_receive_alerts",
}

NOTIFICATION_TYPES = ["medication_reminder", "missed_medication", "health_alert", "emergency"]

_BOND_SELECT = """
SELECT b.*,
       elder.username AS parent_username,
       elder.name AS parent_name,
       child.username AS child_username,
       child.name AS child_name
FROM family_bindings b
JOIN users elder ON elder.id = b.elder_user_id
LEFT JOIN users child ON child.id = b.child_user_id
"""


def _get_user(username):
    if not username:
        return None
    return query_one(
        "SELECT id, username, name, role FROM users WHERE username = %s AND deleted_at IS NULL",
        (username,),
    )


def _to_iso(value):
    if isinstance(value, datetime):
        return value.isoformat()
    return value or ""


def _bond_to_dict(row):
    return {
        "id": row["id"],
        "parent_id": row["parent_username"] or "",
        "parent_name": row["parent_name"] or "",
        "child_id": row["child_username"] or "",
        "child_name": row["child_name"] or "",
        "relationship": row["relation"] or "",
        "child_label": row["child_label"] or "",
        "phone": row["phone"] or "",
        "status": "accepted" if row["status"] == "active" else row["status"],
        "invite_code": row["invite_code"] or "",
        "created_at": _to_iso(row["created_at"]),
        "accepted_at": _to_iso(row["authorized_at"]),
        "revoked_at": _to_iso(row["revoked_at"]),
        "permissions": {
            "health": bool(row["can_view_health"]),
            "medication": bool(row["can_view_medication"]),
            "reminders": bool(row["can_manage_reminders"]),
            "emergency": bool(row["can_receive_alerts"]),
        },
    }


def _get_bond_row(bond_id):
    return query_one(_BOND_SELECT + " WHERE b.id = %s", (bond_id,))


class FamilyDB:
    def __init__(self, db_path=None):
        # 已迁移到 MySQL，无需初始化本地文件
        self.db_path = db_path

    # ==================== 绑定流程 ====================

    def create_bond_request(self, parent_id, relationship, child_label=None, phone=None):
        """老人端发起绑定请求，生成邀请码（pending）。"""
        parent = _get_user(parent_id)
        if not parent:
            return {"ok": False, "error": "老人账号不存在"}

        invite_code = ""
        for _ in range(5):
            code = uuid.uuid4().hex[:8].upper()
            if not query_one("SELECT id FROM family_bindings WHERE invite_code = %s", (code,)):
                invite_code = code
                break
        if not invite_code:
            return {"ok": False, "error": "邀请码生成失败，请重试"}

        relation = str(relationship or "child").strip()[:20] or "child"
        label = str(child_label or "").strip()[:50] or None
        phone_value = str(phone or "").strip()[:20] or None
        result = execute(
            """
            INSERT INTO family_bindings
              (invite_code, elder_user_id, relation, child_label, phone,
               status, requested_by_user_id)
            VALUES (%s, %s, %s, %s, %s, 'pending', %s)
            """,
            (invite_code, parent["id"], relation, label, phone_value, parent["id"]),
        )
        return {"ok": True, "invite_code": invite_code, "bond_id": result["lastrowid"]}

    def accept_bond_request(self, invite_code, child_id):
        """子女端凭邀请码接受绑定（pending -> active）。"""
        code = str(invite_code or "").strip().upper()
        if not code:
            return {"ok": False, "error": "邀请码无效或已过期"}

        child = _get_user(child_id)
        if not child:
            return {"ok": False, "error": "子女账号不存在"}

        with db_transaction() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM family_bindings WHERE invite_code = %s AND status = 'pending' FOR UPDATE",
                    (code,),
                )
                bond = cursor.fetchone()
                if not bond:
                    return {"ok": False, "error": "邀请码无效或已过期"}
                if bond["elder_user_id"] == child["id"]:
                    return {"ok": False, "error": "不能绑定自己的账号"}

                cursor.execute(
                    "SELECT id FROM family_bindings WHERE child_user_id = %s AND elder_user_id = %s AND status = 'active'",
                    (child["id"], bond["elder_user_id"]),
                )
                if cursor.fetchone():
                    return {"ok": False, "error": "已存在相同的绑定关系"}

                # 清理同组合的已撤销/已拒绝记录，避免唯一键冲突（支持解绑后重新绑定）
                cursor.execute(
                    "DELETE FROM family_bindings WHERE child_user_id = %s AND elder_user_id = %s AND status IN ('revoked', 'rejected')",
                    (child["id"], bond["elder_user_id"]),
                )
                cursor.execute(
                    """
                    UPDATE family_bindings
                    SET child_user_id = %s,
                        status = 'active',
                        authorized_by_user_id = %s,
                        authorized_at = %s
                    WHERE id = %s
                    """,
                    (child["id"], child["id"], datetime.now(), bond["id"]),
                )
                bond_id = bond["id"]

        row = _get_bond_row(bond_id)
        data = _bond_to_dict(row)
        return {
            "ok": True,
            "bond_id": data["id"],
            "parent_id": data["parent_id"],
            "relationship": data["relationship"],
            "child_label": data["child_label"],
            "data": data,
        }

    def reject_bond_request(self, invite_code):
        """拒绝（作废）待接受的邀请。"""
        code = str(invite_code or "").strip().upper()
        result = execute(
            "UPDATE family_bindings SET status = 'rejected' WHERE invite_code = %s AND status = 'pending'",
            (code,),
        )
        return {"ok": True, "updated": result["affected_rows"] > 0}

    def revoke_bond(self, bond_id):
        """撤销绑定关系。"""
        result = execute(
            """
            UPDATE family_bindings
            SET status = 'revoked', revoked_at = %s
            WHERE id = %s AND status IN ('pending', 'active')
            """,
            (datetime.now(), bond_id),
        )
        return {"ok": True, "updated": result["affected_rows"] > 0}

    def delete_bond(self, bond_id):
        """删除绑定关系。"""
        result = execute("DELETE FROM family_bindings WHERE id = %s", (bond_id,))
        return {"ok": True, "deleted": result["affected_rows"] > 0}

    # ==================== 绑定查询 ====================

    def get_parent_bonds(self, parent_id):
        """老人端查看自己发起的全部绑定关系（含待接受、已撤销等）。"""
        rows = query_all(
            _BOND_SELECT + " WHERE elder.username = %s ORDER BY b.created_at DESC, b.id DESC",
            (parent_id,),
        )
        return {"ok": True, "data": [_bond_to_dict(row) for row in rows]}

    def get_child_bonds(self, child_id):
        """子女端查看已生效的绑定关系。"""
        rows = query_all(
            _BOND_SELECT + " WHERE child.username = %s AND b.status = 'active' ORDER BY b.authorized_at DESC, b.id DESC",
            (child_id,),
        )
        return {"ok": True, "data": [_bond_to_dict(row) for row in rows]}

    def get_bond(self, bond_id):
        """获取单个绑定关系。"""
        row = _get_bond_row(bond_id)
        if not row:
            return {"ok": False, "error": "绑定关系不存在"}
        return {"ok": True, "data": _bond_to_dict(row)}

    def get_user_display_name(self, username):
        user = _get_user(username)
        return (user or {}).get("name") or ""

    # ==================== 权限管理 ====================

    def update_permission(self, bond_id, permission_type, enabled):
        """更新单个权限（映射到 4 个授权列）。"""
        column = PERMISSION_COLUMNS.get(str(permission_type or "").strip().lower())
        if not column:
            return {"ok": False, "error": "不支持的权限类型"}
        result = execute(
            f"UPDATE family_bindings SET {column} = %s WHERE id = %s",
            (1 if enabled else 0, bond_id),
        )
        if result["affected_rows"] == 0:
            return {"ok": False, "error": "绑定关系不存在"}
        return {"ok": True}

    def get_permissions(self, bond_id):
        """获取绑定关系的全部权限（同时兼容旧的细分权限键）。"""
        row = query_one(
            """
            SELECT can_view_health, can_view_medication, can_manage_reminders, can_receive_alerts
            FROM family_bindings WHERE id = %s
            """,
            (bond_id,),
        )
        if not row:
            return {"ok": False, "error": "绑定关系不存在"}
        health = bool(row["can_view_health"])
        medication = bool(row["can_view_medication"])
        reminders = bool(row["can_manage_reminders"])
        alerts = bool(row["can_receive_alerts"])
        return {
            "ok": True,
            "data": {
                "health": health,
                "blood_pressure": health,
                "blood_sugar": health,
                "weight": health,
                "exercise": health,
                "diet": health,
                "medication": medication,
                "reminders": reminders,
                "manage_reminders": reminders,
                "emergency": alerts,
                "alerts": alerts,
            },
        }

    # ==================== 通知订阅（映射到 can_receive_alerts） ====================

    def update_notification(self, bond_id, notification_type, enabled):
        result = execute(
            "UPDATE family_bindings SET can_receive_alerts = %s WHERE id = %s",
            (1 if enabled else 0, bond_id),
        )
        if result["affected_rows"] == 0:
            return {"ok": False, "error": "绑定关系不存在"}
        return {"ok": True}

    def get_notifications(self, bond_id):
        row = query_one("SELECT can_receive_alerts FROM family_bindings WHERE id = %s", (bond_id,))
        if not row:
            return {"ok": False, "error": "绑定关系不存在"}
        enabled = bool(row["can_receive_alerts"])
        return {"ok": True, "data": {t: enabled for t in NOTIFICATION_TYPES}}

    # ==================== 授权校验 ====================

    def ensure_child_permissions(self, parent_id, child_id):
        """兼容旧调用：新表使用统一的授权列，无需补齐权限行。"""
        return None

    def validate_access(self, child_id, parent_id, permission_type):
        """校验子女是否有权访问老人的某类数据（需 active 绑定且对应授权开启）。"""
        column = PERMISSION_COLUMNS.get(str(permission_type or "").strip().lower())
        if not column:
            return {"ok": True, "allowed": False}
        row = query_one(
            f"""
            SELECT b.{column} AS allowed
            FROM family_bindings b
            JOIN users child ON child.id = b.child_user_id
              AND child.username = %s AND child.deleted_at IS NULL
            JOIN users elder ON elder.id = b.elder_user_id
              AND elder.username = %s AND elder.deleted_at IS NULL
            WHERE b.status = 'active'
            LIMIT 1
            """,
            (child_id, parent_id),
        )
        return {"ok": True, "allowed": bool(row and row["allowed"])}
