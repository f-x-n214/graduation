-- 银发健康助手 MySQL 初始化脚本（最小合集）
-- 适用版本：MySQL 8.0+
-- 包含：用户、老人档案、家庭绑定授权、健康记录、用药记录、提醒、提醒执行记录、告警

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

CREATE DATABASE IF NOT EXISTS silver_health
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;

USE silver_health;

-- ============================================================
-- 1. 用户账号表
-- ============================================================
CREATE TABLE IF NOT EXISTS users (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '用户ID',
  username VARCHAR(50) NOT NULL COMMENT '登录用户名',
  phone VARCHAR(20) DEFAULT NULL COMMENT '手机号',
  password_hash VARCHAR(255) NOT NULL COMMENT '密码哈希',
  role ENUM('elder', 'child', 'admin') NOT NULL DEFAULT 'elder' COMMENT '角色：老人/子女/管理员',
  name VARCHAR(50) NOT NULL DEFAULT '' COMMENT '姓名',
  gender ENUM('male', 'female', 'unknown') NOT NULL DEFAULT 'unknown' COMMENT '性别',
  birth_year SMALLINT UNSIGNED DEFAULT NULL COMMENT '出生年份',
  avatar VARCHAR(255) DEFAULT NULL COMMENT '头像地址',
  status ENUM('active', 'disabled') NOT NULL DEFAULT 'active' COMMENT '账号状态',
  last_login_at DATETIME DEFAULT NULL COMMENT '最后登录时间',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  deleted_at DATETIME DEFAULT NULL COMMENT '软删除时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_users_username (username),
  UNIQUE KEY uk_users_phone (phone),
  KEY idx_users_role_status (role, status)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci
  COMMENT = '用户账号表';

-- ============================================================
-- 2. 老人健康档案表（与 users 一对一）
-- ============================================================
CREATE TABLE IF NOT EXISTS elder_profiles (
  elder_user_id BIGINT UNSIGNED NOT NULL COMMENT '老人用户ID',
  height_cm DECIMAL(5, 1) DEFAULT NULL COMMENT '身高(cm)',
  weight_kg DECIMAL(5, 1) DEFAULT NULL COMMENT '体重(kg)',
  chronic_diseases JSON DEFAULT NULL COMMENT '慢性病列表，如 ["高血压","糖尿病"]',
  allergies JSON DEFAULT NULL COMMENT '过敏史列表',
  long_term_medications JSON DEFAULT NULL COMMENT '长期用药列表',
  medical_notes TEXT COMMENT '其他病史备注',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (elder_user_id),
  CONSTRAINT fk_elder_profiles_user
    FOREIGN KEY (elder_user_id) REFERENCES users (id)
    ON DELETE CASCADE
    ON UPDATE CASCADE
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci
  COMMENT = '老人健康档案表';

-- ============================================================
-- 3. 家庭绑定授权表
-- ============================================================
CREATE TABLE IF NOT EXISTS family_bindings (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '绑定ID',
  invite_code VARCHAR(16) DEFAULT NULL COMMENT '邀请码（待接受时生成）',
  child_user_id BIGINT UNSIGNED DEFAULT NULL COMMENT '子女/照护者用户ID（接受邀请后填写）',
  elder_user_id BIGINT UNSIGNED NOT NULL COMMENT '老人用户ID',
  relation VARCHAR(20) NOT NULL DEFAULT '' COMMENT '关系：son/daughter/spouse/child等',
  child_label VARCHAR(50) DEFAULT NULL COMMENT '子女称呼（如：大儿子）',
  phone VARCHAR(20) DEFAULT NULL COMMENT '子女手机号',
  status ENUM('pending', 'active', 'rejected', 'revoked') NOT NULL DEFAULT 'pending' COMMENT '绑定状态',
  can_view_health TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否可查看健康数据',
  can_view_medication TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否可查看用药记录',
  can_manage_reminders TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否可代管提醒',
  can_receive_alerts TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否接收告警通知',
  requested_by_user_id BIGINT UNSIGNED DEFAULT NULL COMMENT '发起绑定的人',
  authorized_by_user_id BIGINT UNSIGNED DEFAULT NULL COMMENT '确认授权的人',
  authorized_at DATETIME DEFAULT NULL COMMENT '授权时间',
  revoked_at DATETIME DEFAULT NULL COMMENT '解绑时间',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_binding_invite (invite_code),
  UNIQUE KEY uk_binding_child_elder (child_user_id, elder_user_id),
  KEY idx_binding_elder_status (elder_user_id, status),
  KEY idx_binding_child_status (child_user_id, status),
  CONSTRAINT fk_binding_child
    FOREIGN KEY (child_user_id) REFERENCES users (id)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT fk_binding_elder
    FOREIGN KEY (elder_user_id) REFERENCES users (id)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT fk_binding_requested_by
    FOREIGN KEY (requested_by_user_id) REFERENCES users (id)
    ON DELETE SET NULL
    ON UPDATE CASCADE,
  CONSTRAINT fk_binding_authorized_by
    FOREIGN KEY (authorized_by_user_id) REFERENCES users (id)
    ON DELETE SET NULL
    ON UPDATE CASCADE
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci
  COMMENT = '家庭绑定授权表';

-- ============================================================
-- 4. 健康记录表
-- ============================================================
CREATE TABLE IF NOT EXISTS health_records (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '记录ID',
  external_id VARCHAR(64) NOT NULL COMMENT '外部记录ID（接口返回的id，兼容旧JSON数据）',
  elder_user_id BIGINT UNSIGNED NOT NULL COMMENT '老人用户ID',
  record_type ENUM('bp', 'bs', 'weight', 'temp') NOT NULL COMMENT '记录类型：血压/血糖/体重/体温',
  value1 DECIMAL(8, 2) DEFAULT NULL COMMENT '主数值：收缩压/血糖/体重/体温',
  value2 DECIMAL(8, 2) DEFAULT NULL COMMENT '次数值：舒张压（仅血压使用）',
  unit VARCHAR(20) NOT NULL DEFAULT '' COMMENT '单位：mmHg/mmol/L/kg/℃',
  measure_context VARCHAR(30) DEFAULT NULL COMMENT '测量场景：空腹/餐后/随机等',
  measured_at DATETIME NOT NULL COMMENT '测量时间',
  note VARCHAR(500) DEFAULT NULL COMMENT '备注',
  source VARCHAR(32) DEFAULT NULL COMMENT '来源：regex/llm/reminder等',
  extra JSON DEFAULT NULL COMMENT '扩展字段（兼容旧JSON结构）',
  created_by_user_id BIGINT UNSIGNED DEFAULT NULL COMMENT '录入人',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_health_external (external_id),
  KEY idx_health_elder_type_time (elder_user_id, record_type, measured_at),
  KEY idx_health_created_by (created_by_user_id),
  CONSTRAINT fk_health_elder
    FOREIGN KEY (elder_user_id) REFERENCES users (id)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT fk_health_created_by
    FOREIGN KEY (created_by_user_id) REFERENCES users (id)
    ON DELETE SET NULL
    ON UPDATE CASCADE
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci
  COMMENT = '健康记录表';

-- ============================================================
-- 5. 用药记录表
-- ============================================================
CREATE TABLE IF NOT EXISTS medication_records (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '记录ID',
  external_id VARCHAR(64) NOT NULL COMMENT '外部记录ID（接口返回的id，兼容旧JSON数据）',
  elder_user_id BIGINT UNSIGNED NOT NULL COMMENT '老人用户ID',
  drug_name VARCHAR(100) NOT NULL COMMENT '药物名称',
  dosage_amount DECIMAL(8, 2) DEFAULT NULL COMMENT '剂量数值',
  dosage_unit VARCHAR(20) DEFAULT NULL COMMENT '剂量单位，如片/粒/ml',
  taken_at DATETIME NOT NULL COMMENT '服药时间',
  status ENUM('taken', 'skipped') NOT NULL DEFAULT 'taken' COMMENT '服药状态：已服/跳过',
  note VARCHAR(255) DEFAULT NULL COMMENT '备注',
  source VARCHAR(32) DEFAULT NULL COMMENT '来源：regex/llm/reminder等',
  record_type VARCHAR(32) DEFAULT NULL COMMENT '记录类型：chat/reminder',
  adherence_status VARCHAR(16) DEFAULT NULL COMMENT '依从性状态：taken/missed',
  status_label VARCHAR(32) DEFAULT NULL COMMENT '状态展示文案',
  reminder_id VARCHAR(64) DEFAULT NULL COMMENT '关联提醒外部ID',
  missed_source VARCHAR(32) DEFAULT NULL COMMENT '漏服来源',
  confirm_round TINYINT DEFAULT NULL COMMENT '提醒确认轮次',
  extra JSON DEFAULT NULL COMMENT '扩展字段（兼容旧JSON结构）',
  created_by_user_id BIGINT UNSIGNED DEFAULT NULL COMMENT '录入人',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_med_external (external_id),
  KEY idx_med_elder_taken_at (elder_user_id, taken_at),
  KEY idx_med_created_by (created_by_user_id),
  CONSTRAINT fk_med_elder
    FOREIGN KEY (elder_user_id) REFERENCES users (id)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT fk_med_created_by
    FOREIGN KEY (created_by_user_id) REFERENCES users (id)
    ON DELETE SET NULL
    ON UPDATE CASCADE
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci
  COMMENT = '用药记录表';

-- ============================================================
-- 6. 提醒表
-- ============================================================
CREATE TABLE IF NOT EXISTS reminders (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '提醒ID',
  external_id VARCHAR(64) NOT NULL COMMENT '外部提醒ID（接口返回的id，兼容旧JSON数据）',
  elder_user_id BIGINT UNSIGNED NOT NULL COMMENT '老人用户ID',
  created_by_user_id BIGINT UNSIGNED DEFAULT NULL COMMENT '创建人',
  reminder_type VARCHAR(32) NOT NULL DEFAULT 'medication' COMMENT '提醒类型：medication/blood_pressure/blood_sugar/temperature等',
  title VARCHAR(100) NOT NULL DEFAULT '' COMMENT '提醒标题',
  message TEXT DEFAULT NULL COMMENT '提醒文案',
  drug_name VARCHAR(100) DEFAULT NULL COMMENT '药物名称（用药提醒使用）',
  dosage VARCHAR(50) DEFAULT NULL COMMENT '剂量描述',
  remind_time TIME NOT NULL COMMENT '提醒时间，如 08:00',
  frequency VARCHAR(20) NOT NULL DEFAULT 'daily' COMMENT '频率：daily/weekly/monthly/once/days_N',
  weekdays JSON DEFAULT NULL COMMENT '每周提醒的星期，如 [1,3,5]',
  start_date DATE DEFAULT NULL COMMENT '生效开始日期',
  end_date DATE DEFAULT NULL COMMENT '生效结束日期',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
  last_triggered_at DATETIME DEFAULT NULL COMMENT '上次触发时间',
  extra JSON DEFAULT NULL COMMENT '扩展字段（兼容旧JSON结构）',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_reminder_external (external_id),
  KEY idx_reminder_elder_enabled (elder_user_id, enabled),
  KEY idx_reminder_created_by (created_by_user_id),
  CONSTRAINT fk_reminder_elder
    FOREIGN KEY (elder_user_id) REFERENCES users (id)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT fk_reminder_created_by
    FOREIGN KEY (created_by_user_id) REFERENCES users (id)
    ON DELETE SET NULL
    ON UPDATE CASCADE
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci
  COMMENT = '提醒表';

-- ============================================================
-- 7. 提醒执行记录表
-- ============================================================
CREATE TABLE IF NOT EXISTS reminder_logs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '执行记录ID',
  reminder_id BIGINT UNSIGNED NOT NULL COMMENT '提醒ID',
  elder_user_id BIGINT UNSIGNED NOT NULL COMMENT '老人用户ID',
  scheduled_at DATETIME NOT NULL COMMENT '应执行时间',
  action ENUM('done', 'missed', 'skipped') NOT NULL DEFAULT 'missed' COMMENT '执行结果',
  confirmed_at DATETIME DEFAULT NULL COMMENT '确认时间',
  confirmed_by_user_id BIGINT UNSIGNED DEFAULT NULL COMMENT '确认人',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_reminder_log_schedule (reminder_id, scheduled_at),
  KEY idx_reminder_log_elder_confirmed (elder_user_id, confirmed_at),
  KEY idx_reminder_log_confirmed_by (confirmed_by_user_id),
  CONSTRAINT fk_reminder_log_reminder
    FOREIGN KEY (reminder_id) REFERENCES reminders (id)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT fk_reminder_log_elder
    FOREIGN KEY (elder_user_id) REFERENCES users (id)
    ON DELETE CASCADE
    ON UPDATE CASCADE,
  CONSTRAINT fk_reminder_log_confirmed_by
    FOREIGN KEY (confirmed_by_user_id) REFERENCES users (id)
    ON DELETE SET NULL
    ON UPDATE CASCADE
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci
  COMMENT = '提醒执行记录表';

-- ============================================================
-- 8. 告警表
-- ============================================================
CREATE TABLE IF NOT EXISTS alerts (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '告警ID',
  external_id VARCHAR(64) NOT NULL COMMENT '外部告警ID（接口返回的id，兼容旧JSON数据）',
  elder_user_id BIGINT UNSIGNED NOT NULL COMMENT '老人用户ID',
  severity ENUM('URGENT', 'WARN', 'INFO', 'BLOCK') NOT NULL DEFAULT 'INFO' COMMENT '告警级别',
  alert_type VARCHAR(64) NOT NULL DEFAULT '' COMMENT '告警类型：health.bp_high/symptom.bleeding等',
  category VARCHAR(50) NOT NULL DEFAULT '' COMMENT '告警分类：血压/血糖/症状/趋势/依从性',
  title VARCHAR(100) NOT NULL DEFAULT '' COMMENT '告警标题',
  message TEXT NOT NULL COMMENT '告警内容',
  data JSON DEFAULT NULL COMMENT '告警附加数据',
  source VARCHAR(50) DEFAULT NULL COMMENT '告警来源',
  event_time BIGINT DEFAULT NULL COMMENT '原始事件时间（毫秒时间戳）',
  extra JSON DEFAULT NULL COMMENT '扩展字段（兼容旧JSON结构）',
  status ENUM('unread', 'read') NOT NULL DEFAULT 'unread' COMMENT '读取状态',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  read_at DATETIME DEFAULT NULL COMMENT '已读时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_alert_external (external_id),
  KEY idx_alert_elder_status_time (elder_user_id, status, created_at),
  CONSTRAINT fk_alert_elder
    FOREIGN KEY (elder_user_id) REFERENCES users (id)
    ON DELETE CASCADE
    ON UPDATE CASCADE
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_unicode_ci
  COMMENT = '告警表';

SET FOREIGN_KEY_CHECKS = 1;
