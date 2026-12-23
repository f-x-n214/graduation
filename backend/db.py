"""MySQL 数据库连接与基础操作封装。

环境变量（可在项目根目录 .env 或 backend/.env 中配置）：
- DB_HOST      数据库地址，默认 localhost
- DB_PORT      端口，默认 3306
- DB_USER      用户名，默认 root
- DB_PASSWORD  密码，默认空
- DB_NAME      数据库名，默认 silver_health
"""

import os
from contextlib import contextmanager

import pymysql
from pymysql.cursors import DictCursor

try:
    from dotenv import load_dotenv

    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    load_dotenv(os.path.join(BASE_DIR, "..", ".env"))
    load_dotenv(os.path.join(BASE_DIR, ".env"))
except ImportError:
    pass


def get_db_config():
    """读取 MySQL 连接配置。"""
    return {
        "host": os.environ.get("DB_HOST", "localhost"),
        "port": int(os.environ.get("DB_PORT", "3306")),
        "user": os.environ.get("DB_USER", "root"),
        "password": os.environ.get("DB_PASSWORD", ""),
        "database": os.environ.get("DB_NAME", "silver_health"),
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": False,
        "connect_timeout": int(os.environ.get("DB_CONNECT_TIMEOUT", "5")),
        "read_timeout": int(os.environ.get("DB_READ_TIMEOUT", "10")),
        "write_timeout": int(os.environ.get("DB_WRITE_TIMEOUT", "10")),
    }


def get_connection():
    """创建一个新的 MySQL 连接。"""
    return pymysql.connect(**get_db_config())


@contextmanager
def get_db():
    """获取数据库连接，退出时自动关闭（不自动提交）。"""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def db_cursor(commit=False):
    """获取游标上下文；commit=True 时正常退出自动提交，异常时回滚。"""
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            yield cursor
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def db_transaction():
    """事务上下文：正常退出提交，发生异常回滚。"""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query_all(sql, params=None):
    """查询多行，返回字典列表。"""
    with db_cursor() as cursor:
        cursor.execute(sql, params or ())
        return list(cursor.fetchall())


def query_one(sql, params=None):
    """查询单行，返回字典或 None。"""
    with db_cursor() as cursor:
        cursor.execute(sql, params or ())
        return cursor.fetchone()


def execute(sql, params=None):
    """执行单条写操作，返回影响行数与自增 ID。"""
    with db_cursor(commit=True) as cursor:
        affected_rows = cursor.execute(sql, params or ())
        return {
            "affected_rows": affected_rows,
            "lastrowid": cursor.lastrowid,
        }


def execute_many(sql, seq_of_params):
    """批量执行写操作，返回影响行数。"""
    with db_cursor(commit=True) as cursor:
        affected_rows = cursor.executemany(sql, seq_of_params)
        return {"affected_rows": affected_rows}


def health_check():
    """检查数据库连接与当前数据库信息。"""
    try:
        with db_cursor() as cursor:
            cursor.execute("SELECT VERSION() AS version, DATABASE() AS db")
            row = cursor.fetchone() or {}
        return {
            "ok": True,
            "version": row.get("version"),
            "database": row.get("db"),
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
        }


if __name__ == "__main__":
    result = health_check()
    print(result)
    raise SystemExit(0 if result.get("ok") else 1)
