import type { PricingAnswers, Product } from './types';

export function formatPremium(value: string | number, minimumFractionDigits = 0): string {
  return Number(value).toLocaleString('zh-CN', { minimumFractionDigits, maximumFractionDigits: 2 });
}

export function referencePremiumText({ min_premium: min, max_premium: max }: Product): string {
  if (min !== null && max !== null) {
    if (Number(min) === Number(max)) return `¥${formatPremium(min)} / 年`;
    return `¥${formatPremium(min)} ~ ¥${formatPremium(max)} / 年`;
  }
  if (min !== null) return `¥${formatPremium(min)} 起 / 年`;
  if (max !== null) return `¥${formatPremium(max)} 以内 / 年`;
  return '暂无参考保费';
}

export function samePricingAnswers(left: PricingAnswers, right: PricingAnswers): boolean {
  const keys = Object.keys(left);
  return keys.length === Object.keys(right).length && keys.every((key) => left[key] === right[key]);
}
