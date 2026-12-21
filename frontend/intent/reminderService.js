/**
 * 提醒服务 - ReminderService
 *
 * 功能：
 * - 定时轮询后端检查到期提醒与重提醒
 * - 浏览器 Notification 推送
 * - 用药确认：吃了 / 首次没吃(安排重提醒) / 再次没吃(记漏服并通知子女)
 */

import { API_BASE } from "../config.js";
const POLL_INTERVAL = 30 * 1000;
const FAST_POLL_INTERVAL = 10 * 1000;
const RESCHEDULE_DELAY_MS = 10 * 60 * 1000;

class ReminderService {
  constructor(userId = "default") {
    this.userId = userId;
    this.polling = false;
    this.pollTimer = null;
    this.onReminderTriggered = null;
    this.onMissedMedication = null;
    this.notificationEnabled = false;
    this._seenReminderKeys = new Set();
    this._rescheduleTimers = new Map();
    this._fastPollUntil = 0;
    this._initNotification();
  }

  async _initNotification() {
    if (!("Notification" in window)) return;
    if (Notification.permission === "granted") {
      this.notificationEnabled = true;
    } else if (Notification.permission !== "denied") {
      const perm = await Notification.requestPermission();
      this.notificationEnabled = perm === "granted";
    }
  }

  start(onReminderTriggered, onMissedMedication) {
    if (this.polling) return;
    this.onReminderTriggered = onReminderTriggered;
    this.onMissedMedication = onMissedMedication || null;
    this.polling = true;
    console.log("[ReminderService] 提醒轮询已启动，间隔30秒");
    this._poll();
    this._scheduleNextPoll(POLL_INTERVAL);
  }

  stop() {
    this.polling = false;
    if (this.pollTimer) {
      clearTimeout(this.pollTimer);
      this.pollTimer = null;
    }
    for (const timerId of this._rescheduleTimers.values()) {
      clearTimeout(timerId);
    }
    this._rescheduleTimers.clear();
    console.log("[ReminderService] 提醒轮询已停止");
  }

  _scheduleNextPoll(interval) {
    if (!this.polling) return;
    if (this.pollTimer) clearTimeout(this.pollTimer);
    const delay = Date.now() < this._fastPollUntil ? FAST_POLL_INTERVAL : interval;
    this.pollTimer = setTimeout(() => {
      this._poll().finally(() => this._scheduleNextPoll(POLL_INTERVAL));
    }, delay);
  }

  _enableFastPoll(minutes = 12) {
    this._fastPollUntil = Date.now() + minutes * 60 * 1000;
  }

  _scheduleLocalReschedule(reminderId) {
    const existing = this._rescheduleTimers.get(reminderId);
    if (existing) clearTimeout(existing);

    const timerId = setTimeout(() => {
      console.log("[ReminderService] 本地重提醒计时到点，立即轮询:", reminderId);
      this._rescheduleTimers.delete(reminderId);
      this._enableFastPoll(15);
      this._poll();
    }, RESCHEDULE_DELAY_MS);

    this._rescheduleTimers.set(reminderId, timerId);
    this._enableFastPoll(15);
    console.log(`[ReminderService] 已设置本地重提醒：${reminderId}，10 分钟后触发`);
  }

  _reminderKey(reminder) {
    return `${reminder.reminderId}_${reminder.triggeredAt || reminder.round || 0}`;
  }

  async _poll() {
    if (!this.polling) return;
    try {
      const res = await fetch(`${API_BASE}/reminders/check/${this.userId}`);
      if (!res.ok) return;
      const json = await res.json();
      const triggered = json.data || [];

      for (const reminder of triggered) {
        const key = this._reminderKey(reminder);
        if (this._seenReminderKeys.has(key)) continue;
        this._seenReminderKeys.add(key);
        this._handleTriggered(reminder);
      }

      const autoMissed = json.autoMissed || [];
      for (const missed of autoMissed) {
        if (this.onMissedMedication) {
          this.onMissedMedication(missed);
        }
      }
    } catch (e) {
      console.error("[ReminderService] 轮询失败:", e);
    }
  }

  _handleTriggered(reminder) {
    console.log("[ReminderService] 提醒触发:", reminder);

    const title = reminder.isReschedule ? "银发健康助手 - 再次提醒" : "银发健康助手 - 提醒";
    if (this.notificationEnabled) {
      try {
        new Notification(title, {
          body: reminder.message,
          icon: "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>💊</text></svg>",
          tag: this._reminderKey(reminder),
          requireInteraction: true,
        });
      } catch (e) {
        console.error("[ReminderService] 通知推送失败:", e);
      }
    }

    if (this.onReminderTriggered) {
      this.onReminderTriggered(reminder);
    }
  }

  async confirmReminder(reminderId, action = "done") {
    try {
      const res = await fetch(
        `${API_BASE}/reminders/confirm/${this.userId}/${reminderId}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action }),
        }
      );
      const result = await res.json();
      if (action === "done" || action === "missed") {
        const timerId = this._rescheduleTimers.get(reminderId);
        if (timerId) {
          clearTimeout(timerId);
          this._rescheduleTimers.delete(reminderId);
        }
      }
      return result;
    } catch (e) {
      console.error("[ReminderService] 确认提醒失败:", e);
      return { ok: false };
    }
  }

  /** 首次提醒点「没吃」：安排 10 分钟后重提醒，暂不记漏服 */
  async deferReminder(reminderId) {
    const result = await this.confirmReminder(reminderId, "defer");
    if (result.ok) {
      this._scheduleLocalReschedule(reminderId);
    }
    return result;
  }

  /** 再次提醒点「没吃」：记为漏服并通知子女端 */
  async markMissed(reminderId) {
    const result = await this.confirmReminder(reminderId, "missed");
    if (result.ok && result.data && this.onMissedMedication) {
      this.onMissedMedication(result.data);
    }
    return result;
  }

  /** @deprecated 请用 deferReminder 或 markMissed */
  async skipReminder(reminderId, reason = "") {
    return this.deferReminder(reminderId);
  }

  async scheduleReschedule(reminderId) {
    try {
      const res = await fetch(
        `${API_BASE}/reminders/reschedule/${this.userId}/${reminderId}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
        }
      );
      return await res.json();
    } catch (e) {
      console.error("[ReminderService] 安排重提醒失败:", e);
      return { ok: false };
    }
  }

  async getReminderHistory() {
    try {
      const res = await fetch(`${API_BASE}/reminders/history/${this.userId}`);
      const json = await res.json();
      return json.data || [];
    } catch (e) {
      console.error("[ReminderService] 获取历史失败:", e);
      return [];
    }
  }

  async addReminder(reminderData) {
    try {
      const reminder = {
        message: reminderData.message,
        time: reminderData.time,
        type: reminderData.type || "activity",
        date: reminderData.date || new Date().toISOString().split("T")[0],
        enabled: true,
        repeat: "once",
      };

      const res = await fetch(`${API_BASE}/memory/reminders/${this.userId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(reminder),
      });

      const json = await res.json();
      if (json.ok) {
        console.log("[ReminderService] 提醒已添加:", reminder);
      }
      return json;
    } catch (e) {
      console.error("[ReminderService] 添加提醒失败:", e);
      return { ok: false, error: e.message };
    }
  }
}

export { ReminderService };
