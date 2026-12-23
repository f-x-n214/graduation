/**
 * 多老人切换上下文（子女端）
 * - 当前查看的老人按登录账号分别保存在 localStorage，跨页面保持一致
 * - 提供已绑定老人列表查询、选择解析等工具
 */
import { API_BASE } from "./config.js";
import { getCurrentUser } from "./auth.js";

function storageKey() {
  const user = getCurrentUser();
  const username = user && user.username ? user.username : "guest";
  return `silver_health_selected_elder_${username}`;
}

export function getSelectedElder() {
  try {
    return localStorage.getItem(storageKey()) || "";
  } catch {
    return "";
  }
}

export function setSelectedElder(parentId) {
  try {
    if (!parentId) {
      localStorage.removeItem(storageKey());
      return;
    }
    localStorage.setItem(storageKey(), parentId);
  } catch {
    // 忽略隐私模式下 localStorage 写入失败
  }
}

export function clearSelectedElder() {
  try {
    localStorage.removeItem(storageKey());
  } catch {
    // ignore
  }
}

export function elderDisplayName(elder) {
  if (!elder) return "";
  return elder.parent_name || elder.child_label || "父母";
}

/**
 * 获取当前子女账号已接受绑定的老人列表。
 * 每项包含 id / parent_id / parent_name / child_label / permissions 等字段。
 */
export async function fetchBoundElders() {
  const user = getCurrentUser();
  const childId = user && user.username ? user.username : "";
  if (!childId) return [];
  try {
    const res = await fetch(`${API_BASE}/family/bonds/child/${childId}`);
    if (!res.ok) return [];
    const data = await res.json();
    if (!data.ok || !Array.isArray(data.data)) return [];
    return data.data.filter((b) => b.status === "accepted" && b.parent_id);
  } catch (e) {
    console.error("加载已绑定老人列表失败:", e);
    return [];
  }
}

/**
 * 解析当前应选中的老人：
 * 优先 URL/调用方指定的 preferredId -> 上次保存的选择 -> 列表第一个。
 */
export function resolveSelectedElder(elders, preferredId) {
  const ids = (elders || []).map((e) => e.parent_id).filter(Boolean);
  if (preferredId && ids.includes(preferredId)) return preferredId;
  const saved = getSelectedElder();
  if (saved && ids.includes(saved)) return saved;
  return ids[0] || "";
}

export function findElder(elders, parentId) {
  return (elders || []).find((e) => e.parent_id === parentId) || null;
}
