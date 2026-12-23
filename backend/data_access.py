"""MySQL 数据访问层。

负责健康记录、用药记录、提醒、告警的 MySQL 读写，并保持与原有 JSON 接口一致的数据结构。
用户标识仍沿用外部 user_id（如 default），通过 users.username 映射到内部主键。
"""

import json
import time
import uuid
from datetime import date, datetime, time as dt_time, timedelta

from db import db_cursor, db_transaction, execute, query_all, query_one


HEALTH_RECORD_TYPES = {"bp", "bs", "weight", "temp"}
ALERT_SEVERITIES = {"URGENT", "WARN", "INFO", "BLOCK"}


# ==================== 通用工具 ====================

def _gen_id(prefix):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{ts}_{uuid.uuid4().hex[:4]}"


def _to_num(value):
    """把 Decimal / 字符串数值转换为 int 或 float，空值返回 None。"""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return int(value)
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return int(num) if num.is_integer() else num


def _to_int_or_none(value):
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_datetime(value, default=None):
    """解析时间字符串 / 时间戳，统一返回本地时区的 naive datetime。"""
    if value is None or value == "":
        return default
    if isinstance(value, datetime):
        dt = value
        return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e11:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts)
        except (ValueError, OSError):
            return default

    s = str(value).strip()
    if not s:
        return default

    raw = s[:-1] + "+00:00" if s.endswith("Z") else s
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        dt = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            return default
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def _to_iso(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _to_ms(value):
    """转为毫秒时间戳。"""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return int(num) if num > 1e11 else int(num * 1000)
    dt = _parse_datetime(value)
    return int(dt.timestamp() * 1000) if dt else None


def _time_to_str(value):
    """把 MySQL TIME（timedelta / time / 字符串）转为 HH:MM。"""
    if value is None:
        return ""
    if isinstance(value, timedelta):
        total = int(value.total_seconds())
        return f"{total // 3600:02d}:{(total % 3600) // 60:02d}"
    if isinstance(value, dt_time):
        return value.strftime("%H:%M")
    s = str(value).strip()
    parts = s.split(":")
    if len(parts) >= 2:
        try:
            return f"{int(parts[0]):02d}:{int(parts[1]):02d}"
        except ValueError:
            pass
    return s[:5]


def _normalize_time(value, default="08:00"):
    s = _time_to_str(value).strip()
    if not s:
        return default
    parts = s.split(":")
    try:
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0
        if 0 <= hour < 24 and 0 <= minute < 60:
            return f"{hour:02d}:{minute:02d}"
    except (ValueError, IndexError):
        pass
    return default


def _json_dump(value):
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def _json_load(value):
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _parse_date(value):
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    dt = _parse_datetime(value)
    return dt.date() if dt else None


# ==================== 用户映射 ====================

def resolve_elder_id(user_id, create=False):
    """把外部 user_id（如 default）映射为 users.id；不存在时可自动创建占位老人账号。"""
    username = str(user_id)
    row = query_one(
        "SELECT id FROM users WHERE username = %s AND deleted_at IS NULL",
        (username,),
    )
    if row:
        return row["id"]

    if not create:
        return None

    try:
        with db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO users (username, password_hash, role, name)
                VALUES (%s, %s, %s, %s)
                """,
                (username, "!", "elder", ""),
            )
            elder_id = cursor.lastrowid
            cursor.execute(
                "INSERT IGNORE INTO elder_profiles (elder_user_id) VALUES (%s)",
                (elder_id,),
            )
        return elder_id
    except Exception:
        # 并发创建时回退为再次查询
        row = query_one(
            "SELECT id FROM users WHERE username = %s AND deleted_at IS NULL",
            (username,),
        )
        if row:
            return row["id"]
        raise


def get_user_by_username(username):
    return query_one(
        "SELECT * FROM users WHERE username = %s AND deleted_at IS NULL",
        (username,),
    )


def get_user_by_phone(phone):
    return query_one(
        "SELECT * FROM users WHERE phone = %s AND deleted_at IS NULL",
        (phone,),
    )


def get_user_by_id(user_id):
    return query_one(
        "SELECT * FROM users WHERE id = %s AND deleted_at IS NULL",
        (_to_int_or_none(user_id),),
    )


def create_user(username, password_hash, role="elder", name="", phone=None,
                gender="unknown", birth_year=None):
    """创建登录用户；老人角色同时初始化老人档案。"""
    with db_transaction() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO users
                  (username, phone, password_hash, role, name, gender, birth_year)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (username, phone or None, password_hash, role, name, gender, birth_year),
            )
            user_id = cursor.lastrowid
            if role == "elder":
                cursor.execute(
                    "INSERT IGNORE INTO elder_profiles (elder_user_id) VALUES (%s)",
                    (user_id,),
                )
    return get_user_by_id(user_id)


def update_user_last_login(user_id):
    execute(
        "UPDATE users SET last_login_at = %s WHERE id = %s",
        (datetime.now(), user_id),
    )


def ensure_user_profile(user_id, profile):
    """根据旧版 profile JSON 更新 users 与 elder_profiles。"""
    elder_id = resolve_elder_id(user_id, create=True)
    profile = profile or {}

    gender_raw = str(profile.get("gender") or "").strip().lower()
    if gender_raw in ("男", "male", "m"):
        gender = "male"
    elif gender_raw in ("女", "female", "f"):
        gender = "female"
    else:
        gender = "unknown"

    birth_year = _to_int_or_none(profile.get("birthYear"))
    age = _to_int_or_none(profile.get("age"))
    if birth_year is None and age is not None:
        birth_year = datetime.now().year - age

    height = profile.get("heightCm")
    if height is None:
        height = profile.get("height")
    weight = profile.get("weight")
    if weight is None:
        weight = profile.get("weightKg")

    chronic = profile.get("chronicDiseases") or []
    allergies = profile.get("allergies") or []
    medications = profile.get("currentMedications") or []
    medical_notes = profile.get("medicalNotes") or ""

    with db_transaction() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE users
                SET name = %s, gender = %s, birth_year = %s, phone = %s
                WHERE id = %s
                """,
                (
                    profile.get("name", "") or "",
                    gender,
                    birth_year,
                    profile.get("phone", "") or "",
                    elder_id,
                ),
            )
            cursor.execute(
                """
                INSERT INTO elder_profiles
                  (elder_user_id, height_cm, weight_kg, chronic_diseases,
                   allergies, long_term_medications, medical_notes)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                  height_cm = VALUES(height_cm),
                  weight_kg = VALUES(weight_kg),
                  chronic_diseases = VALUES(chronic_diseases),
                  allergies = VALUES(allergies),
                  long_term_medications = VALUES(long_term_medications),
                  medical_notes = VALUES(medical_notes)
                """,
                (
                    elder_id,
                    height,
                    weight,
                    _json_dump(chronic),
                    _json_dump(allergies),
                    _json_dump(medications),
                    medical_notes,
                ),
            )
    return elder_id


# ==================== 健康记录 ====================

def _map_health_type(record_type):
    if record_type in ("wt", "weight"):
        return "weight"
    if record_type in HEALTH_RECORD_TYPES:
        return record_type
    return None


def _health_row_to_record(row):
    record_type = row["record_type"]
    extra = _json_load(row.get("extra")) or {}
    record = dict(extra)
    record["id"] = row["external_id"]
    record["time"] = _to_iso(row.get("measured_at") or row.get("created_at"))
    record["createdAt"] = _to_iso(row.get("created_at"))

    if record_type == "bp":
        record["systolic"] = _to_num(row.get("value1"))
        record["diastolic"] = _to_num(row.get("value2"))
        record["unit"] = row.get("unit") or "mmHg"
        record["measurementContext"] = row.get("measure_context") or ""
    elif record_type == "bs":
        record["value"] = _to_num(row.get("value1"))
        record["unit"] = row.get("unit") or "mmol/L"
        record["type"] = row.get("measure_context") or ""
    elif record_type == "weight":
        record["value"] = _to_num(row.get("value1"))
        record["unit"] = row.get("unit") or "kg"
    else:
        record["value"] = _to_num(row.get("value1"))
        record["unit"] = row.get("unit") or "℃"

    if row.get("source"):
        record["source"] = row["source"]
    if row.get("note"):
        record["note"] = row["note"]
    return record


def save_health_record(user_id, record_type, data):
    rt = _map_health_type(record_type)
    if not rt:
        raise ValueError(f"unsupported health record type: {record_type}")

    elder_id = resolve_elder_id(user_id, create=True)
    data = data or {}
    external_id = data.get("id") or _gen_id(rt)
    created_at = _parse_datetime(data.get("createdAt"), datetime.now())
    measured_at = _parse_datetime(
        data.get("time") or data.get("measuredAt") or data.get("createdAt"),
        created_at,
    )

    if rt == "bp":
        value1 = _to_num(data.get("systolic"))
        value2 = _to_num(data.get("diastolic"))
        unit = data.get("unit") or "mmHg"
        context = data.get("measurementContext") or ""
    elif rt == "bs":
        value1 = _to_num(data.get("value"))
        value2 = None
        unit = data.get("unit") or "mmol/L"
        context = data.get("type") or ""
    elif rt == "weight":
        value1 = _to_num(data.get("value"))
        value2 = None
        unit = data.get("unit") or "kg"
        context = None
    else:
        value1 = _to_num(data.get("value"))
        value2 = None
        unit = data.get("unit") or "℃"
        context = data.get("type") or ""

    note = data.get("note") or data.get("notes") or None
    source = data.get("source") or None
    handled = {
        "id", "_month", "time", "createdAt", "measuredAt",
        "systolic", "diastolic", "value", "unit", "type",
        "measurementContext", "note", "notes", "source",
    }
    extra = {k: v for k, v in data.items() if k not in handled}

    with db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            INSERT INTO health_records
              (external_id, elder_user_id, record_type, value1, value2, unit,
               measure_context, measured_at, note, source, extra,
               created_by_user_id, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
              record_type = VALUES(record_type),
              value1 = VALUES(value1),
              value2 = VALUES(value2),
              unit = VALUES(unit),
              measure_context = VALUES(measure_context),
              measured_at = VALUES(measured_at),
              note = VALUES(note),
              source = VALUES(source),
              extra = VALUES(extra)
            """,
            (
                external_id, elder_id, rt, value1, value2, unit,
                context, measured_at, note, source, _json_dump(extra),
                elder_id, created_at,
            ),
        )
    row = query_one(
        "SELECT * FROM health_records WHERE external_id = %s", (external_id,)
    )
    return _health_row_to_record(row) if row else _health_row_to_record({
        "external_id": external_id,
        "record_type": rt,
        "value1": value1,
        "value2": value2,
        "unit": unit,
        "measure_context": context,
        "measured_at": measured_at,
        "source": source,
        "note": note,
        "extra": _json_dump(extra),
        "created_at": created_at,
    })


def query_health_records(user_id, record_type, days=7):
    rt = _map_health_type(record_type)
    if not rt:
        raise ValueError(f"unsupported health record type: {record_type}")

    elder_id = resolve_elder_id(user_id, create=False)
    if not elder_id:
        return []

    if days == 1:
        cutoff = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        cutoff = datetime.now() - timedelta(days=days)

    rows = query_all(
        """
        SELECT * FROM health_records
        WHERE elder_user_id = %s AND record_type = %s AND measured_at >= %s
        ORDER BY measured_at ASC, id ASC
        """,
        (elder_id, rt, cutoff),
    )
    return [_health_row_to_record(r) for r in rows]


def delete_health_record(user_id, record_type, record_id):
    rt = _map_health_type(record_type)
    if not rt:
        raise ValueError(f"unsupported health record type: {record_type}")

    elder_id = resolve_elder_id(user_id, create=False)
    if not elder_id:
        return {"deleted": False, "id": record_id}

    row = query_one(
        """
        SELECT id FROM health_records
        WHERE elder_user_id = %s AND record_type = %s AND external_id = %s
        """,
        (elder_id, rt, record_id),
    )
    if not row:
        return {"deleted": False, "id": record_id}

    execute("DELETE FROM health_records WHERE id = %s", (row["id"],))
    return {"deleted": True, "id": record_id}


# ==================== 用药记录 ====================

MED_HANDLED_KEYS = {
    "id", "_month", "time", "createdAt",
    "drugName", "medicine", "dose", "dosage",
    "adherenceStatus", "statusLabel", "source", "recordType",
    "reminderId", "missedSource", "confirmRound",
    "note", "notes",
}


def _parse_dose(dose):
    if dose is None:
        return None, None
    if isinstance(dose, dict):
        amount = dose.get("amount")
        if amount is None:
            amount = dose.get("count")
        amount = _to_num(amount)
        unit = dose.get("unit")
        return amount, (str(unit) if unit not in (None, "") else None)
    return None, str(dose)


def _med_row_to_record(row):
    extra = _json_load(row.get("extra")) or {}
    record = dict(extra)

    if row.get("dosage_amount") is not None:
        dose = {
            "amount": _to_num(row.get("dosage_amount")),
            "unit": row.get("dosage_unit") or "",
        }
    elif row.get("dosage_unit"):
        dose = row.get("dosage_unit")
    else:
        dose = None

    record.update({
        "id": row["external_id"],
        "drugName": row.get("drug_name") or "",
        "dose": dose,
        "time": _to_iso(row.get("taken_at") or row.get("created_at")),
        "createdAt": _to_iso(row.get("created_at")),
    })

    mapping = (
        ("source", "source"),
        ("recordType", "record_type"),
        ("adherenceStatus", "adherence_status"),
        ("statusLabel", "status_label"),
        ("reminderId", "reminder_id"),
        ("missedSource", "missed_source"),
        ("confirmRound", "confirm_round"),
    )
    for key, column in mapping:
        if row.get(column) not in (None, ""):
            record[key] = row[column]
    if row.get("note") not in (None, ""):
        record["notes"] = row["note"]
    return record


def save_medication_record(user_id, data):
    elder_id = resolve_elder_id(user_id, create=True)
    data = data or {}
    external_id = data.get("id") or _gen_id("med")
    created_at = _parse_datetime(data.get("createdAt"), datetime.now())
    taken_at = _parse_datetime(
        data.get("time") or data.get("takenAt") or data.get("createdAt"),
        created_at,
    )

    drug_name = data.get("drugName") or data.get("medicine") or ""
    dose = data.get("dose") if data.get("dose") is not None else data.get("dosage")
    amount, unit = _parse_dose(dose)

    adherence_status = data.get("adherenceStatus") or None
    db_status = "skipped" if adherence_status == "missed" else "taken"
    status_label = data.get("statusLabel") or None
    source = data.get("source") or None
    record_type = data.get("recordType") or None
    reminder_id = data.get("reminderId")
    reminder_id = str(reminder_id) if reminder_id not in (None, "") else None
    missed_source = data.get("missedSource") or None
    confirm_round = _to_int_or_none(data.get("confirmRound"))
    note = data.get("notes") if data.get("notes") is not None else data.get("note")
    if note is not None and not isinstance(note, str):
        note = json.dumps(note, ensure_ascii=False)

    extra = {k: v for k, v in data.items() if k not in MED_HANDLED_KEYS}

    with db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            INSERT INTO medication_records
              (external_id, elder_user_id, drug_name, dosage_amount, dosage_unit,
               taken_at, status, note, source, record_type, adherence_status,
               status_label, reminder_id, missed_source, confirm_round, extra,
               created_by_user_id, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
              drug_name = VALUES(drug_name),
              dosage_amount = VALUES(dosage_amount),
              dosage_unit = VALUES(dosage_unit),
              taken_at = VALUES(taken_at),
              status = VALUES(status),
              note = VALUES(note),
              source = VALUES(source),
              record_type = VALUES(record_type),
              adherence_status = VALUES(adherence_status),
              status_label = VALUES(status_label),
              reminder_id = VALUES(reminder_id),
              missed_source = VALUES(missed_source),
              confirm_round = VALUES(confirm_round),
              extra = VALUES(extra)
            """,
            (
                external_id, elder_id, drug_name, amount, unit,
                taken_at, db_status, note, source, record_type,
                adherence_status, status_label, reminder_id, missed_source,
                confirm_round, _json_dump(extra), elder_id, created_at,
            ),
        )
    row = query_one(
        "SELECT * FROM medication_records WHERE external_id = %s", (external_id,)
    )
    if row:
        return _med_row_to_record(row)
    return {
        "id": external_id,
        "drugName": drug_name,
        "dose": dose,
        "time": _to_iso(taken_at),
        "createdAt": _to_iso(created_at),
    }


def query_medication_records(user_id, days=7):
    elder_id = resolve_elder_id(user_id, create=False)
    if not elder_id:
        return []

    if days == 1:
        cutoff = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        cutoff = datetime.now() - timedelta(days=days)

    rows = query_all(
        """
        SELECT * FROM medication_records
        WHERE elder_user_id = %s AND taken_at >= %s
        ORDER BY taken_at ASC, id ASC
        """,
        (elder_id, cutoff),
    )
    return [_med_row_to_record(r) for r in rows]


def delete_medication_record(user_id, record_id):
    elder_id = resolve_elder_id(user_id, create=False)
    if not elder_id:
        return {"deleted": False, "id": record_id}
    row = query_one(
        """
        SELECT id FROM medication_records
        WHERE elder_user_id = %s AND external_id = %s
        """,
        (elder_id, record_id),
    )
    if not row:
        return {"deleted": False, "id": record_id}
    execute("DELETE FROM medication_records WHERE id = %s", (row["id"],))
    return {"deleted": True, "id": record_id}


# ==================== 提醒 ====================

REMINDER_HANDLED_KEYS = {
    "id", "userId", "type", "drugName", "time", "frequency", "enabled",
    "message", "createdAt", "updatedAt", "title", "dosage",
    "weekdays", "startDate", "endDate",
}


def _reminder_row_to_dict(row):
    extra = _json_load(row.get("extra")) or {}
    item = dict(extra)
    item.update({
        "id": row["external_id"],
        "type": row.get("reminder_type") or "medication",
        "drugName": row.get("drug_name") or "",
        "time": _time_to_str(row.get("remind_time")) or "08:00",
        "frequency": row.get("frequency") or "daily",
        "enabled": bool(row.get("enabled")),
        "message": row.get("message") if row.get("message") is not None else (row.get("title") or ""),
        "createdAt": _to_iso(row.get("created_at")),
    })
    if row.get("dosage") and "dosage" not in item:
        item["dosage"] = row["dosage"]
    if row.get("weekdays"):
        item.setdefault("weekdays", _json_load(row.get("weekdays")))
    if row.get("start_date"):
        item.setdefault("startDate", _to_iso(row.get("start_date"))[:10])
    if row.get("end_date"):
        item.setdefault("endDate", _to_iso(row.get("end_date"))[:10])
    return item


def _upsert_reminder(elder_id, reminder, external_id=None):
    reminder = reminder or {}
    external_id = external_id or reminder.get("id") or _gen_id("remind")
    reminder_type = reminder.get("type") or "medication"
    drug_name = reminder.get("drugName") or reminder.get("medicine") or None
    message = reminder.get("message") or ""
    title = reminder.get("title") or (message[:100] if message else "")
    remind_time = _normalize_time(reminder.get("time"))
    frequency = reminder.get("frequency") or "daily"
    enabled = 1 if reminder.get("enabled", True) else 0
    dosage = reminder.get("dosage")
    weekdays = reminder.get("weekdays")
    start_date = _parse_date(reminder.get("startDate"))
    end_date = _parse_date(reminder.get("endDate"))
    created_at = _parse_datetime(reminder.get("createdAt"), datetime.now())

    extra = {k: v for k, v in reminder.items() if k not in REMINDER_HANDLED_KEYS}

    with db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            INSERT INTO reminders
              (external_id, elder_user_id, created_by_user_id, reminder_type,
               title, message, drug_name, dosage, remind_time, frequency,
               weekdays, start_date, end_date, enabled, extra, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
              reminder_type = VALUES(reminder_type),
              title = VALUES(title),
              message = VALUES(message),
              drug_name = VALUES(drug_name),
              dosage = VALUES(dosage),
              remind_time = VALUES(remind_time),
              frequency = VALUES(frequency),
              weekdays = VALUES(weekdays),
              start_date = VALUES(start_date),
              end_date = VALUES(end_date),
              enabled = VALUES(enabled),
              extra = VALUES(extra)
            """,
            (
                external_id, elder_id, elder_id, reminder_type,
                title, message, drug_name, dosage, f"{remind_time}:00", frequency,
                _json_dump(weekdays), start_date, end_date, enabled,
                _json_dump(extra), created_at,
            ),
        )
    return external_id


def get_reminders(user_id):
    elder_id = resolve_elder_id(user_id, create=False)
    if not elder_id:
        return {"userId": user_id, "reminders": []}
    rows = query_all(
        "SELECT * FROM reminders WHERE elder_user_id = %s ORDER BY id ASC",
        (elder_id,),
    )
    return {"userId": user_id, "reminders": [_reminder_row_to_dict(r) for r in rows]}


def add_reminder(user_id, reminder):
    elder_id = resolve_elder_id(user_id, create=True)
    external_id = reminder.get("id") or _gen_id("remind")
    _upsert_reminder(elder_id, reminder, external_id)
    row = query_one(
        "SELECT * FROM reminders WHERE external_id = %s", (external_id,)
    )
    return _reminder_row_to_dict(row) if row else None


def save_reminders(user_id, data):
    elder_id = resolve_elder_id(user_id, create=True)
    reminders = data.get("reminders", []) if isinstance(data, dict) else (data or [])
    for reminder in reminders:
        if not isinstance(reminder, dict):
            continue
        external_id = reminder.get("id") or _gen_id("remind")
        _upsert_reminder(elder_id, reminder, external_id)
    return get_reminders(user_id)


def remove_reminder(user_id, reminder_id):
    elder_id = resolve_elder_id(user_id, create=False)
    if elder_id:
        execute(
            "DELETE FROM reminders WHERE elder_user_id = %s AND external_id = %s",
            (elder_id, reminder_id),
        )
    return get_reminders(user_id)


def toggle_reminder(user_id, reminder_id, enabled=True):
    elder_id = resolve_elder_id(user_id, create=False)
    if elder_id:
        execute(
            """
            UPDATE reminders SET enabled = %s
            WHERE elder_user_id = %s AND external_id = %s
            """,
            (1 if enabled else 0, elder_id, reminder_id),
        )
    return get_reminders(user_id)


# ==================== 告警 ====================

ALERT_HANDLED_KEYS = {
    "id", "type", "title", "message", "severity",
    "time", "timestamp", "data", "source",
}


def _alert_row_to_dict(row):
    extra = _json_load(row.get("extra")) or {}
    alert = dict(extra)
    alert["id"] = row["external_id"]
    if row.get("alert_type"):
        alert["type"] = row["alert_type"]
    alert["title"] = row.get("title") or ""
    alert["message"] = row.get("message") or ""
    alert["severity"] = row.get("severity") or "INFO"
    data_value = _json_load(row.get("data"))
    if data_value is not None:
        alert["data"] = data_value
    if row.get("source"):
        alert["source"] = row["source"]
    if row.get("event_time") is not None:
        alert["time"] = int(row["event_time"])
    elif row.get("created_at"):
        alert["time"] = int(row["created_at"].timestamp() * 1000)
    return alert


def get_alerts(user_id):
    elder_id = resolve_elder_id(user_id, create=False)
    if not elder_id:
        return []
    rows = query_all(
        "SELECT * FROM alerts WHERE elder_user_id = %s ORDER BY id ASC",
        (elder_id,),
    )
    items = [_alert_row_to_dict(r) for r in rows]
    return items[-200:]


def save_alert(user_id, alert):
    elder_id = resolve_elder_id(user_id, create=True)
    alert = dict(alert or {})
    external_id = alert.get("id") or f"alert_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    alert.setdefault("id", external_id)

    severity = str(alert.get("severity") or "INFO").upper()
    if severity not in ALERT_SEVERITIES:
        severity = "INFO"
    alert_type = alert.get("type") or ""
    title = alert.get("title") or ""
    message = alert.get("message") or ""
    data_value = alert.get("data")
    source = alert.get("source") or None

    event_time = _to_ms(alert.get("time") if alert.get("time") is not None else alert.get("timestamp"))
    created_at = datetime.fromtimestamp(event_time / 1000) if event_time else datetime.now()

    category = alert.get("category") or (
        alert_type.split(".")[0] if isinstance(alert_type, str) and "." in alert_type else ""
    )
    extra = {k: v for k, v in alert.items() if k not in ALERT_HANDLED_KEYS}

    with db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            INSERT INTO alerts
              (external_id, elder_user_id, severity, alert_type, category,
               title, message, data, source, event_time, extra, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
              severity = VALUES(severity),
              alert_type = VALUES(alert_type),
              category = VALUES(category),
              title = VALUES(title),
              message = VALUES(message),
              data = VALUES(data),
              source = VALUES(source),
              event_time = VALUES(event_time),
              extra = VALUES(extra)
            """,
            (
                external_id, elder_id, severity, alert_type, category,
                title, message, _json_dump(data_value), source,
                event_time, _json_dump(extra), created_at,
            ),
        )
    return alert


# ==================== 清理 ====================

def clear_user_data(user_id):
    """清理该用户在 MySQL 中的健康记录、用药、提醒、告警。"""
    elder_id = resolve_elder_id(user_id, create=False)
    if not elder_id:
        return
    with db_transaction() as conn:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM alerts WHERE elder_user_id = %s", (elder_id,))
            cursor.execute("DELETE FROM medication_records WHERE elder_user_id = %s", (elder_id,))
            cursor.execute("DELETE FROM reminders WHERE elder_user_id = %s", (elder_id,))
            cursor.execute("DELETE FROM health_records WHERE elder_user_id = %s", (elder_id,))
