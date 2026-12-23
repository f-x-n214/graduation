"""认证与 JWT 服务：注册、登录、令牌签发与校验。

环境变量：
- JWT_SECRET_KEY   JWT 签名密钥（未配置时使用开发默认值，生产环境必须设置）
- JWT_EXPIRE_DAYS  令牌有效期天数，默认 7 天
"""

import os
import re
from datetime import datetime, timedelta, timezone

import jwt
from werkzeug.security import check_password_hash, generate_password_hash

import data_access as da

JWT_ALGORITHM = "HS256"
DEFAULT_EXPIRE_DAYS = 7
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,20}$")
PHONE_PATTERN = re.compile(r"^1\d{10}$")


class AuthError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def _jwt_secret():
    return os.environ.get("JWT_SECRET_KEY") or "silver-health-dev-secret-please-change"


def _jwt_expire_days():
    try:
        days = int(os.environ.get("JWT_EXPIRE_DAYS", DEFAULT_EXPIRE_DAYS))
        return days if days > 0 else DEFAULT_EXPIRE_DAYS
    except (TypeError, ValueError):
        return DEFAULT_EXPIRE_DAYS


def hash_password(password):
    return generate_password_hash(password)


def verify_password(password, password_hash):
    if not password_hash or password_hash == "!":
        return False
    try:
        return check_password_hash(password_hash, password)
    except ValueError:
        return False


def public_user(row):
    """把 users 行转换为可返回给前端的用户信息（不含密码哈希）。"""
    created_at = row.get("created_at")
    return {
        "id": row.get("id"),
        "username": row.get("username") or "",
        "name": row.get("name") or "",
        "role": row.get("role") or "elder",
        "phone": row.get("phone") or "",
        "gender": row.get("gender") or "unknown",
        "birthYear": row.get("birth_year"),
        "createdAt": created_at.isoformat() if isinstance(created_at, datetime) else "",
    }


def create_access_token(user):
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user["id"]),
        "username": user["username"],
        "role": user.get("role", "elder"),
        "iat": now,
        "exp": now + timedelta(days=_jwt_expire_days()),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=JWT_ALGORITHM)


def decode_access_token(token):
    return jwt.decode(token, _jwt_secret(), algorithms=[JWT_ALGORITHM])


def parse_auth_header(header):
    if not header:
        return None
    parts = header.split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    return None


def authenticate_token(token):
    """校验 JWT 并返回当前用户公开信息；失败抛出 AuthError(401)。"""
    if not token:
        raise AuthError("未登录，请先登录", 401)
    try:
        payload = decode_access_token(token)
    except jwt.ExpiredSignatureError:
        raise AuthError("登录已过期，请重新登录", 401)
    except jwt.InvalidTokenError:
        raise AuthError("登录凭证无效，请重新登录", 401)

    user_id = payload.get("sub")
    row = da.get_user_by_id(user_id) if user_id else None
    if not row or row.get("status") != "active":
        raise AuthError("账号不存在或已被禁用", 401)
    return public_user(row)


def _parse_birth_year(payload):
    year = payload.get("birthYear")
    if year in (None, ""):
        age = payload.get("age")
        try:
            if age not in (None, ""):
                year = datetime.now().year - int(age)
        except (TypeError, ValueError):
            year = None
    try:
        year = int(year) if year not in (None, "") else None
    except (TypeError, ValueError):
        year = None
    if year is not None and not (1900 <= year <= datetime.now().year):
        return None
    return year


def register_user(payload):
    payload = payload or {}
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    name = str(payload.get("name") or "").strip()
    phone = str(payload.get("phone") or "").strip()
    role = str(payload.get("role") or "elder").strip().lower()

    if not USERNAME_PATTERN.match(username):
        raise AuthError("用户名需为 3-20 位字母、数字或下划线")
    if len(password) < 6 or len(password) > 64:
        raise AuthError("密码长度需在 6-64 位之间")
    if not name or len(name) > 20:
        raise AuthError("请填写 1-20 个字符的姓名")
    if role not in ("elder", "child"):
        raise AuthError("账号身份只能是老人或子女")
    if phone and not PHONE_PATTERN.match(phone):
        raise AuthError("手机号格式不正确")

    if da.get_user_by_username(username):
        raise AuthError("用户名已被注册", 409)
    if phone and da.get_user_by_phone(phone):
        raise AuthError("手机号已被注册", 409)

    gender_raw = str(payload.get("gender") or "").strip().lower()
    if gender_raw in ("male", "男", "m"):
        gender = "male"
    elif gender_raw in ("female", "女", "f"):
        gender = "female"
    else:
        gender = "unknown"

    try:
        row = da.create_user(
            username=username,
            password_hash=hash_password(password),
            role=role,
            name=name,
            phone=phone or None,
            gender=gender,
            birth_year=_parse_birth_year(payload),
        )
    except Exception as exc:
        if "Duplicate entry" in str(exc):
            raise AuthError("用户名或手机号已被注册", 409)
        raise
    if not row:
        raise AuthError("注册失败，请稍后重试", 500)
    return public_user(row)


def login_user(payload):
    payload = payload or {}
    account = str(
        payload.get("username") or payload.get("account") or payload.get("phone") or ""
    ).strip()
    password = str(payload.get("password") or "")
    if not account or not password:
        raise AuthError("请输入用户名和密码")

    row = da.get_user_by_username(account)
    if not row and PHONE_PATTERN.match(account):
        row = da.get_user_by_phone(account)
    if not row or not verify_password(password, row.get("password_hash")):
        raise AuthError("用户名或密码错误", 401)
    if row.get("status") != "active":
        raise AuthError("账号已被禁用，请联系管理员", 403)

    da.update_user_last_login(row["id"])
    return public_user(row)
