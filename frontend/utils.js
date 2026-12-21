/**
 * 工具函数 - 字体大小设置
 * 字号使用 clamp() 随屏幕宽度自动缩放，兼容手机、平板与电脑
 */

// 各字号档位的流体缩放参数（min/vw/add/max 会乘以档位倍率）
const FONT_SPECS = {
  xs: { min: 12, vw: 0.35, add: 9, max: 16 },
  sm: { min: 13, vw: 0.5, add: 9, max: 19 },
  base: { min: 14, vw: 0.75, add: 8, max: 24 },
  md: { min: 15, vw: 0.9, add: 8, max: 27 },
  lg: { min: 16, vw: 1.05, add: 8, max: 30 },
  xl: { min: 18, vw: 1.3, add: 8, max: 36 },
  '2xl': { min: 20, vw: 1.6, add: 8, max: 42 },
  '3xl': { min: 22, vw: 2, add: 8, max: 52 },
  '4xl': { min: 26, vw: 2.4, add: 8, max: 62 }
};

const FONT_SCALES = {
  small: 0.9,
  medium: 1,
  large: 1.15,
  xlarge: 1.3
};

function buildConfig(scale) {
  const config = {};
  for (const [name, spec] of Object.entries(FONT_SPECS)) {
    const min = (spec.min * scale).toFixed(1);
    const vw = (spec.vw * scale).toFixed(3);
    const add = (spec.add * scale).toFixed(1);
    const max = (spec.max * scale).toFixed(1);
    config[name] = `clamp(${min}px, calc(${vw}vw + ${add}px), ${max}px)`;
  }
  return config;
}

// 字体大小配置 - 适合银发老人，随屏幕自适应
export const fontSizeConfigs = {
  small: buildConfig(FONT_SCALES.small),
  medium: buildConfig(FONT_SCALES.medium),
  large: buildConfig(FONT_SCALES.large),
  xlarge: buildConfig(FONT_SCALES.xlarge)
};

// 应用字体大小设置
export function applyFontSize() {
  const savedFontSize = localStorage.getItem('fontSize') || 'medium';
  const config = fontSizeConfigs[savedFontSize] || fontSizeConfigs.medium;

  const root = document.documentElement;
  root.style.setProperty('--font-xs', config.xs);
  root.style.setProperty('--font-sm', config.sm);
  root.style.setProperty('--font-base', config.base);
  root.style.setProperty('--font-md', config.md);
  root.style.setProperty('--font-lg', config.lg);
  root.style.setProperty('--font-xl', config.xl);
  root.style.setProperty('--font-2xl', config['2xl']);
  root.style.setProperty('--font-3xl', config['3xl']);
  root.style.setProperty('--font-4xl', config['4xl']);
}
