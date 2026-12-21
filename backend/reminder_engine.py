import json
import os
import time
from datetime import datetime, timedelta


HISTORY_DIR = os.path.join(os.path.dirname(__file__), "data", "reminder_history")
os.makedirs(HISTORY_DIR, exist_ok=True)

RESCHEDULE_DELAY_MINUTES = 10
SECOND_CONFIRM_TIMEOUT_MINUTES = 10


def _now_time_str():
    now = datetime.now()
    return f"{now.hour:02d}:{now.minute:02d}"


def _today_str():
    return datetime.now().strftime("%Y-%m-%d")


def _read_history(user_id):
    path = os.path.join(HISTORY_DIR, f"{user_id}_history.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = {"triggered": [], "confirmed": [], "reschedules": [], "pending": {}}
    if "pending" not in data:
        data["pending"] = {}
    if "reschedules" not in data:
        data["reschedules"] = []
    if "triggered" not in data:
        data["triggered"] = []
    if "confirmed" not in data:
        data["confirmed"] = []
    return data


def _write_history(user_id, data):
    path = os.path.join(HISTORY_DIR, f"{user_id}_history.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


class ReminderEngine:
    def __init__(self, memory_store):
        self.memory_store = memory_store
        self._notified_today = {}
        self._reschedule_times = {}

    def _get_pending(self, user_id):
        return _read_history(user_id).get("pending", {})

    def _set_pending(self, user_id, reminder_id, data):
        history = _read_history(user_id)
        history.setdefault("pending", {})
        if data is None:
            history["pending"].pop(reminder_id, None)
        else:
            history["pending"][reminder_id] = data
        _write_history(user_id, history)

    def _get_reminder_meta(self, user_id, reminder_id):
        reminders = self.memory_store.get_reminders(user_id)
        for r in reminders.get("reminders", []):
            if r.get("id") == reminder_id:
                return r
        return None

    def _restore_reschedule_times(self, user_id):
        """服务重启后从 pending 恢复重提醒计时"""
        now = datetime.now()
        pending_all = self._get_pending(user_id)
        for reminder_id, pending in pending_all.items():
            if pending.get("phase") != "rescheduled":
                continue
            rt = self._get_reschedule_datetime(pending)
            if rt and rt > now:
                self._reschedule_times[reminder_id] = rt

    def check_and_fire(self, user_id):
        self._restore_reschedule_times(user_id)
        now_str = _now_time_str()
        today = _today_str()
        reminders = self.memory_store.get_reminders(user_id)
        triggered = []

        notified_key = f"{user_id}_{today}"
        if notified_key not in self._notified_today:
            self._notified_today[notified_key] = set()

        for r in reminders.get("reminders", []):
            if not r.get("enabled", True):
                continue

            reminder_time = r.get("time", "08:00")
            reminder_id = r.get("id", "")

            if reminder_id in self._notified_today[notified_key]:
                continue

            if self._should_fire(reminder_time, now_str, r.get("frequency", "daily")):
                msg = self._build_message(r, user_id)
                entry = {
                    "reminderId": reminder_id,
                    "type": r.get("type", "medication"),
                    "drugName": r.get("drugName", ""),
                    "time": reminder_time,
                    "message": msg,
                    "triggeredAt": datetime.now().isoformat(),
                    "needConfirm": r.get("type") == "medication",
                    "isReschedule": False,
                    "round": 1,
                }
                triggered.append(entry)
                self._notified_today[notified_key].add(reminder_id)
                self._record_trigger(user_id, entry)

                if r.get("type") == "medication":
                    self._set_pending(user_id, reminder_id, {
                        "phase": "first",
                        "drugName": r.get("drugName", ""),
                        "scheduledTime": reminder_time,
                        "firstTriggeredAt": datetime.now().isoformat(),
                        "round": 1,
                        "frequency": r.get("frequency", "daily"),
                    })

                # 一次性非用药提醒触发后禁用；用药提醒需等确认/漏服流程结束后再禁用
                if r.get("frequency") == "once" and r.get("type") != "medication":
                    self.memory_store.toggle_reminder(user_id, reminder_id, False)

        return triggered

    def check_reschedule(self, user_id):
        """检查是否需要重提醒（首次点「没吃」后 10 分钟）"""
        now = datetime.now()
        reminders = self.memory_store.get_reminders(user_id)
        reschedules = []
        pending_all = self._get_pending(user_id)

        for reminder_id, pending in pending_all.items():
            if pending.get("phase") != "rescheduled":
                continue

            reschedule_at = self._get_reschedule_datetime(pending)
            if not reschedule_at:
                continue

            if reschedule_at > now:
                self._reschedule_times[reminder_id] = reschedule_at
                continue

            reminder = None
            for r in reminders.get("reminders", []):
                if r.get("id") == reminder_id:
                    reminder = r
                    break

            if not reminder:
                self._set_pending(user_id, reminder_id, None)
                if reminder_id in self._reschedule_times:
                    del self._reschedule_times[reminder_id]
                continue

            # 用药重提醒：即使 once 类型在首次触发后被标记禁用，仍应继续第二次提醒
            if not reminder.get("enabled", True) and reminder.get("type") == "medication":
                pass
            elif not reminder.get("enabled", True):
                self._set_pending(user_id, reminder_id, None)
                if reminder_id in self._reschedule_times:
                    del self._reschedule_times[reminder_id]
                continue

            msg = self._build_message(reminder, user_id, is_reschedule=True)
            entry = {
                "reminderId": reminder_id,
                "type": reminder.get("type", "medication"),
                "drugName": reminder.get("drugName", ""),
                "time": reminder.get("time", "08:00"),
                "message": msg,
                "triggeredAt": now.isoformat(),
                "isReschedule": True,
                "needConfirm": True,
                "round": 2,
            }
            reschedules.append(entry)
            self._record_reschedule(user_id, entry)

            pending.update({
                "phase": "second",
                "drugName": reminder.get("drugName", ""),
                "secondTriggeredAt": now.isoformat(),
                "round": 2,
                "confirmDeadline": (now + timedelta(minutes=SECOND_CONFIRM_TIMEOUT_MINUTES)).isoformat(),
            })
            self._set_pending(user_id, reminder_id, pending)
            if reminder_id in self._reschedule_times:
                del self._reschedule_times[reminder_id]

        return reschedules

    def _get_reschedule_datetime(self, pending):
        """从 pending 解析重提醒时间，必要时根据 deferredAt 补算"""
        reschedule_at_str = pending.get("rescheduleAt")
        if reschedule_at_str:
            try:
                return datetime.fromisoformat(reschedule_at_str)
            except ValueError:
                pass

        deferred_at_str = pending.get("deferredAt")
        if deferred_at_str:
            try:
                deferred_at = datetime.fromisoformat(deferred_at_str)
                return deferred_at + timedelta(minutes=RESCHEDULE_DELAY_MINUTES)
            except ValueError:
                pass

        return None

    def check_auto_missed(self, user_id):
        """第二次提醒后超时未确认，自动记为漏服"""
        now = datetime.now()
        pending_all = self._get_pending(user_id)
        auto_missed = []

        for reminder_id, pending in list(pending_all.items()):
            if pending.get("phase") != "second":
                continue
            deadline_str = pending.get("confirmDeadline")
            if not deadline_str:
                continue
            try:
                deadline = datetime.fromisoformat(deadline_str)
            except ValueError:
                continue
            if now < deadline:
                continue

            result = self._finalize_missed(user_id, reminder_id, source="auto_timeout")
            if result:
                auto_missed.append(result)

        return auto_missed

    def _should_fire(self, reminder_time, now_str, frequency):
        r_hour, r_min = map(int, reminder_time.split(":"))
        n_hour, n_min = map(int, now_str.split(":"))
        diff = (n_hour * 60 + n_min) - (r_hour * 60 + r_min)

        if frequency == "daily":
            return 0 <= diff <= 2
        elif frequency == "once":
            return 0 <= diff <= 2
        return False

    def _build_message(self, reminder, user_id, is_reschedule=False):
        profile = self.memory_store.get_profile(user_id)
        name = profile.get("name", "")
        prefix = f"{name}，" if name else ""

        r_type = reminder.get("type", "medication")
        drug = reminder.get("drugName", "")
        custom_msg = reminder.get("message", "")

        if custom_msg:
            return f"{prefix}{custom_msg}"

        if r_type == "medication":
            if is_reschedule:
                if drug:
                    return f"{prefix}再次提醒您：该吃{drug}了！如果还没吃，请尽快服用或点击「没吃」确认。"
                return f"{prefix}再次提醒您：该吃药了！如果还没吃，请尽快服用或点击「没吃」确认。"
            if drug:
                return f"{prefix}该吃{drug}了！您吃药了吗？"
            return f"{prefix}该吃药了！您吃药了吗？"
        elif r_type == "blood_pressure":
            return f"{prefix}该测血压啦！测完可以告诉我结果。"
        elif r_type == "blood_sugar":
            return f"{prefix}该测血糖了！是空腹还是餐后？"
        elif r_type == "checkup":
            return f"{prefix}别忘了体检哦！"
        elif r_type == "temperature":
            return f"{prefix}该量体温啦！测完可以告诉我结果。"
        else:
            return f"{prefix}该做健康记录了！"

    def _record_trigger(self, user_id, entry):
        history = _read_history(user_id)
        history["triggered"].append(entry)
        if len(history["triggered"]) > 200:
            history["triggered"] = history["triggered"][-200:]
        _write_history(user_id, history)

    def _record_reschedule(self, user_id, entry):
        history = _read_history(user_id)
        history["reschedules"].append(entry)
        if len(history["reschedules"]) > 200:
            history["reschedules"] = history["reschedules"][-200:]
        _write_history(user_id, history)

    def _maybe_disable_once_reminder(self, user_id, reminder_id):
        reminder = self._get_reminder_meta(user_id, reminder_id)
        if reminder and reminder.get("frequency") == "once":
            self.memory_store.toggle_reminder(user_id, reminder_id, False)

    def confirm_reminder(self, user_id, reminder_id, action="done"):
        """确认提醒：done=吃了, defer=首次没吃(安排重提醒), missed=漏服"""
        history = _read_history(user_id)
        pending = history.get("pending", {}).get(reminder_id, {})
        phase = pending.get("phase", "first")

        # 兼容旧前端：首次点「没吃」若传 skipped，视为 defer
        if action == "skipped" and phase != "second":
            action = "defer"

        entry = {
            "reminderId": reminder_id,
            "action": action,
            "confirmedAt": datetime.now().isoformat(),
            "phase": phase,
        }

        if action == "done":
            entry["recordSaved"] = True
            reminder = self._get_reminder_meta(user_id, reminder_id)
            drug = (reminder or {}).get("drugName", "") or pending.get("drugName", "")
            if drug:
                self._save_taken_record(user_id, drug, reminder_id, phase)
            if reminder_id in self._reschedule_times:
                del self._reschedule_times[reminder_id]
            self._set_pending(user_id, reminder_id, None)
            self._maybe_disable_once_reminder(user_id, reminder_id)

        elif action == "defer":
            entry["deferred"] = True
            self.schedule_reschedule(user_id, reminder_id)
            pending = self._get_pending(user_id).get(reminder_id, pending)
            pending["deferredAt"] = datetime.now().isoformat()
            self._set_pending(user_id, reminder_id, pending)

        elif action == "missed":
            if phase != "second":
                entry["action"] = "defer"
                entry["deferred"] = True
                self.schedule_reschedule(user_id, reminder_id)
                pending = self._get_pending(user_id).get(reminder_id, pending)
                pending["deferredAt"] = datetime.now().isoformat()
                self._set_pending(user_id, reminder_id, pending)
            else:
                entry["missed"] = True
                result = self._finalize_missed(user_id, reminder_id, source="user_confirm")
                entry["alertCreated"] = bool(result)
                self._maybe_disable_once_reminder(user_id, reminder_id)

        history = _read_history(user_id)
        history["confirmed"].append(entry)
        if len(history["confirmed"]) > 200:
            history["confirmed"] = history["confirmed"][-200:]
        _write_history(user_id, history)
        return entry

    def _save_taken_record(self, user_id, drug, reminder_id, phase):
        self.memory_store.save_record(user_id, "med", {
            "drugName": drug,
            "dose": {"amount": 1, "unit": "次"},
            "source": "reminder",
            "recordType": "reminder",
            "adherenceStatus": "taken",
            "statusLabel": "按时服用",
            "reminderId": reminder_id,
            "confirmRound": 2 if phase == "second" else 1,
        })

    def _finalize_missed(self, user_id, reminder_id, source="user_confirm"):
        pending = self._get_pending(user_id).get(reminder_id, {})
        if not pending:
            return None

        reminder = self._get_reminder_meta(user_id, reminder_id)
        drug = (reminder or {}).get("drugName", "") or pending.get("drugName", "药物")
        profile = self.memory_store.get_profile(user_id)
        parent_name = profile.get("name", "老人")

        self.memory_store.save_record(user_id, "med", {
            "drugName": drug,
            "dose": {"amount": 1, "unit": "次"},
            "source": "reminder",
            "recordType": "reminder",
            "adherenceStatus": "missed",
            "statusLabel": "漏服",
            "reminderId": reminder_id,
            "missedSource": source,
        })

        alert = {
            "id": f"alert_{int(time.time() * 1000)}_missed",
            "type": "missed_medication",
            "title": "漏服提醒",
            "message": f"{parent_name}在{pending.get('scheduledTime', '')}的{drug}未按时服用，请关注。",
            "severity": "WARN",
            "time": int(time.time() * 1000),
            "data": {
                "drugName": drug,
                "reminderId": reminder_id,
                "scheduledTime": pending.get("scheduledTime", ""),
                "source": source,
            },
            "source": "reminder_engine",
        }
        self.memory_store.save_alert(user_id, alert)

        self.memory_store.save_event(user_id, {
            "type": "reminder_missed",
            "description": f"{parent_name}漏服{drug}",
            "riskLevel": "WARN",
            "data": {
                "drugName": drug,
                "reminderId": reminder_id,
                "source": source,
            },
        })

        if reminder_id in self._reschedule_times:
            del self._reschedule_times[reminder_id]
        self._set_pending(user_id, reminder_id, None)
        self._maybe_disable_once_reminder(user_id, reminder_id)

        return {
            "reminderId": reminder_id,
            "drugName": drug,
            "status": "missed",
            "alert": alert,
        }

    def schedule_reschedule(self, user_id, reminder_id):
        """安排 10 分钟后重提醒"""
        reminder = self._get_reminder_meta(user_id, reminder_id)
        if not reminder:
            return None

        reschedule_time = datetime.now() + timedelta(minutes=RESCHEDULE_DELAY_MINUTES)
        self._reschedule_times[reminder_id] = reschedule_time

        pending = self._get_pending(user_id).get(reminder_id, {})
        pending["rescheduleAt"] = reschedule_time.isoformat()
        pending["phase"] = "rescheduled"
        self._set_pending(user_id, reminder_id, pending)

        return {
            "reminderId": reminder_id,
            "rescheduleTime": reschedule_time.isoformat(),
            "delayMinutes": RESCHEDULE_DELAY_MINUTES,
        }

    def get_missed_count(self, user_id, reminder_id):
        history = _read_history(user_id)
        count = 0
        for entry in history.get("confirmed", []):
            if entry.get("reminderId") == reminder_id and entry.get("missed"):
                count += 1
        return count

    def get_history(self, user_id):
        return _read_history(user_id)

    def get_medication_adherence(self, user_id, days=7):
        med_records = self.memory_store.query_records(user_id, "med", days)
        taken = sum(1 for r in med_records if r.get("adherenceStatus") == "taken")
        missed = sum(1 for r in med_records if r.get("adherenceStatus") == "missed")
        total = taken + missed
        adherence_rate = taken / total if total > 0 else 0

        return {
            "days": days,
            "total": total,
            "confirmed": taken,
            "missed": missed,
            "adherenceRate": round(adherence_rate, 2),
        }
