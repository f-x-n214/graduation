/**
 * 用药记录展示：区分「提醒用药」与「对话记录」
 */

/** 是否为提醒确认产生的用药记录 */
export function isReminderMedRecord(record) {
  return record?.source === 'reminder' || record?.recordType === 'reminder';
}

/** 获取用药记录展示信息 */
export function getMedRecordDisplay(record) {
  if (isReminderMedRecord(record)) {
    const isMissed =
      record.adherenceStatus === 'missed' || record.statusLabel === '漏服';
    return {
      icon: isMissed ? '⚠️' : '⏰',
      sourceLabel: '提醒用药',
      sourceClass: 'reminder',
      statusLabel: isMissed ? '漏服' : '按时服用',
      statusClass: isMissed ? 'missed' : 'taken',
      showStatus: true,
    };
  }

  return {
    icon: '💬',
    sourceLabel: '对话记录',
    sourceClass: 'chat',
    statusLabel: null,
    statusClass: null,
    showStatus: false,
  };
}

/** 生成单条用药记录 HTML */
export function buildMedRecordItemHtml(record, timeStr, doseStr) {
  const name = record.drugName || record.medicine || '未知药品';
  const display = getMedRecordDisplay(record);

  const statusHtml = display.showStatus
    ? `<span class="med-record-status med-record-status--${display.statusClass}">${display.statusLabel}</span>`
    : '';

  return `
    <div class="med-record-item med-record-item--${display.sourceClass}">
      <div class="med-record-icon">${display.icon}</div>
      <div class="med-record-info">
        <div class="med-record-name">${name}</div>
        <div class="med-record-dose">${doseStr || ''}</div>
        <span class="med-record-source med-record-source--${display.sourceClass}">${display.sourceLabel}</span>
      </div>
      <div class="med-record-meta">
        ${statusHtml}
        <div class="med-record-time">${timeStr}</div>
      </div>
    </div>
  `;
}

/** 用药记录列表顶部说明 */
export function buildMedRecordLegendHtml() {
  return `
    <div class="med-record-legend">
      <span class="med-record-legend__item"><span class="med-record-legend__dot med-record-legend__dot--reminder"></span>提醒用药：系统提醒后确认服用</span>
      <span class="med-record-legend__item"><span class="med-record-legend__dot med-record-legend__dot--chat"></span>对话记录：与助手聊天时主动记录</span>
    </div>
  `;
}
