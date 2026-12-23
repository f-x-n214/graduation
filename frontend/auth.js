/**
 * 登录态与 JWT 工具
 * - 保存 / 读取 token 与当前用户
 * - 全局包装 fetch：API 请求自动携带 Authorization，401 时跳转登录页
 * - requireAuth / logout 供各页面接入
 */
import { API_BASE } from "./config.js";

const TOKEN_KEY = "silver_health_token";
const USER_KEY = "silver_health_user";

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function getCurrentUser() {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY) || "null");
  } catch {
    return null;
  }
}

export function getCurrentUserId() {
  const user = getCurrentUser();
  return user && user.username ? user.username : "";
}

export function saveAuth(token, user) {
  localStorage.setItem(TOKEN_KEY, token || "");
  localStorage.setItem(USER_KEY, JSON.stringify(user || {}));
}

export function clearAuth() {
  const user = getCurrentUser();
  if (user && user.username) {
    localStorage.removeItem(`silver_health_selected_elder_${user.username}`);
  }
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export function authHeaders(extra = {}) {
  const headers = { ...extra };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

function isTokenExpired(token) {
  try {
    const part = token.split(".")[1];
    if (!part) return false;
    const payload = JSON.parse(atob(part.replace(/-/g, "+").replace(/_/g, "/")));
    return typeof payload.exp === "number" && payload.exp * 1000 <= Date.now();
  } catch {
    return false;
  }
}

export function redirectToLogin() {
  if (window.location.pathname.endsWith("/login.html")) return;
  const next = encodeURIComponent(window.location.pathname + window.location.search);
  window.location.replace(`/login.html?next=${next}`);
}

export function requireAuth() {
  const token = getToken();
  if (!token || isTokenExpired(token)) {
    clearAuth();
    redirectToLogin();
    return null;
  }
  return getCurrentUser();
}

export function logout() {
  clearAuth();
  window.location.replace("/login.html");
}

// 自动为所有 API 请求附加 JWT，并在登录失效时统一跳转
const nativeFetch = window.fetch.bind(window);
window.fetch = async (url, options = {}) => {
  const urlStr = typeof url === "string" ? url : (url && url.url) || "";
  const isApi = urlStr.startsWith(API_BASE) || urlStr.startsWith("/api/");
  const isAuthEntry = /\/api\/auth\/(login|register)$/.test(urlStr);

  let opts = options;
  if (isApi && !isAuthEntry) {
    const headers = new Headers(options.headers || {});
    const token = getToken();
    if (token && !headers.has("Authorization")) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    opts = { ...options, headers };
  }

  const res = await nativeFetch(url, opts);
  if (isApi && !isAuthEntry && res.status === 401) {
    clearAuth();
    redirectToLogin();
    throw new Error("登录已过期，请重新登录");
  }
  return res;
};
