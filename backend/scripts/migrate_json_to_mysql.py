"""把旧版 JSON 数据导入 MySQL。

默认迁移 default 用户的：
- profile -> users / elder_profiles
- bp / bs / weight / wt -> health_records
- med -> medication_records
- reminders -> reminders
- alerts -> alerts

脚本幂等，可重复执行（通过 external_id 唯一键更新）。
"""

import glob
import json
import os
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import data_access as da  # noqa: E402
from db import query_all, query_one  # noqa: E402

DATA_DIR = os.path.join(BACKEND_DIR, "data")
USER_ID = "default"


def _load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def migrate_profile():
    path = os.path.join(DATA_DIR, f"{USER_ID}_profile.json")
    if not os.path.exists(path):
        print("[migrate] 未找到 profile 文件，跳过")
        return
    profile = _load_json(path)
    da.ensure_user_profile(USER_ID, profile)
    print(f"[migrate] profile 已导入: {profile.get('name', '')}")


def migrate_health_records(kind):
    files = sorted(glob.glob(os.path.join(DATA_DIR, f"{USER_ID}_{kind}_*.json")))
    total = 0
    for path in files:
        container = _load_json(path)
        records = container.get("records", []) if isinstance(container, dict) else container
        for record in records or []:
            da.save_health_record(USER_ID, kind, record)
            total += 1
    print(f"[migrate] 健康记录 {kind}: {total} 条（{len(files)} 个文件）")
    return total


def migrate_medication_records():
    files = sorted(glob.glob(os.path.join(DATA_DIR, f"{USER_ID}_med_*.json")))
    total = 0
    for path in files:
        container = _load_json(path)
        records = container.get("records", []) if isinstance(container, dict) else container
        for record in records or []:
            da.save_medication_record(USER_ID, record)
            total += 1
    print(f"[migrate] 用药记录: {total} 条（{len(files)} 个文件）")
    return total


def migrate_reminders():
    path = os.path.join(DATA_DIR, f"{USER_ID}_reminders.json")
    if not os.path.exists(path):
        print("[migrate] 未找到 reminders 文件，跳过")
        return 0
    data = _load_json(path)
    reminders = data.get("reminders", []) if isinstance(data, dict) else (data or [])
    for reminder in reminders:
        da.add_reminder(USER_ID, reminder)
    print(f"[migrate] 提醒: {len(reminders)} 条")
    return len(reminders)


def migrate_alerts():
    path = os.path.join(DATA_DIR, f"{USER_ID}_alerts.json")
    if not os.path.exists(path):
        print("[migrate] 未找到 alerts 文件，跳过")
        return 0
    alerts = _load_json(path)
    for alert in alerts or []:
        da.save_alert(USER_ID, alert)
    print(f"[migrate] 告警: {len(alerts or [])} 条")
    return len(alerts or [])


def print_summary():
    elder = query_one("SELECT id, username, name FROM users WHERE username = %s", (USER_ID,))
    if not elder:
        print("[migrate] 未找到用户记录")
        return
    elder_id = elder["id"]
    print("\n====== MySQL 数据汇总 ======")
    print(f"用户: id={elder_id}, username={elder['username']}, name={elder['name']}")

    rows = query_all(
        "SELECT record_type, COUNT(*) AS cnt FROM health_records WHERE elder_user_id = %s GROUP BY record_type ORDER BY record_type",
        (elder_id,),
    )
    print("健康记录:", {r["record_type"]: r["cnt"] for r in rows})

    med = query_one("SELECT COUNT(*) AS cnt FROM medication_records WHERE elder_user_id = %s", (elder_id,))
    reminders = query_one("SELECT COUNT(*) AS cnt FROM reminders WHERE elder_user_id = %s", (elder_id,))
    alerts = query_one("SELECT COUNT(*) AS cnt FROM alerts WHERE elder_user_id = %s", (elder_id,))
    print(f"用药记录: {med['cnt']}, 提醒: {reminders['cnt']}, 告警: {alerts['cnt']}")

    profile = query_one(
        "SELECT height_cm, weight_kg, chronic_diseases FROM elder_profiles WHERE elder_user_id = %s",
        (elder_id,),
    )
    print("老人档案:", profile)


def main():
    migrate_profile()
    for kind in ("bp", "bs", "weight", "wt"):
        migrate_health_records(kind)
    migrate_medication_records()
    migrate_reminders()
    migrate_alerts()
    print_summary()


if __name__ == "__main__":
    main()
