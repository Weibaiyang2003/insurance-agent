import { Alert, Button, Form, Input, InputNumber, Radio, Select, Spin } from 'antd';
import { useEffect, useId, useRef, useState } from 'react';

import { ApiError, calculatePremium, getProductPricingSchema } from './api';
import { formatPremium, samePricingAnswers } from './pricing';
import type {
  PremiumCalculateResponse,
  PricingAnswers,
  PricingOption,
  PricingSchemaDefinition,
  PricingSchemaField,
  PricingSchemaResponse,
} from './types';

interface PremiumCalculatorProps {
  productId: number;
  accessToken?: string | null;
  initialAnswers?: PricingAnswers;
  initialQuote?: PremiumCalculateResponse | null;
  initialQuotedAnswers?: PricingAnswers;
  onAnswersChange?: (answers: PricingAnswers) => void;
  onQuoted?: (quote: PremiumCalculateResponse, answers: PricingAnswers, planLabel: string) => void;
  onSessionExpired?: () => void;
  compact?: boolean;
}

type TemplateState =
  | { status: 'loading' }
  | { status: 'unavailable' }
  | { status: 'error'; message: string }
  | { status: 'ready'; template: PricingSchemaResponse };

function numericField(field: PricingSchemaField): boolean {
  return field.type === 'integer' || field.type === 'number' || field.type === 'money';
}

function optionsFor(field: PricingSchemaField, schema: PricingSchemaDefinition): PricingOption[] {
  const options = field.options_ref ? schema[field.options_ref] : field.options;
  if (!Array.isArray(options)) return [];
  return (options as NonNullable<PricingSchemaField['options']>).map((option) => {
    const normalized = typeof option === 'object' ? option : { value: option, label: String(option) };
    const { value } = normalized;
    if (field.type !== 'money' || typeof value !== 'number') return normalized;
    const label = value !== 0 && value % 10000 === 0
      ? `${formatPremium(value / 10000)}万元`
      : `${formatPremium(value)}元`;
    return { ...normalized, label };
  });
}

function defaultAnswers(schema: PricingSchemaDefinition): PricingAnswers {
  const answers: PricingAnswers = {};
  for (const field of schema.fields) {
    const first = optionsFor(field, schema)[0];
    if (first) answers[field.key] = first.value;
    else if (numericField(field)) {
      answers[field.key] = Math.min(field.max ?? Infinity, Math.max(field.min ?? -Infinity, 30));
    }
  }
  return answers;
}

function validateField(field: PricingSchemaField, value: string | number | undefined): string | undefined {
  if (value === undefined || value === null || value === '' || (typeof value === 'string' && !value.trim())) {
    return field.required ? `请填写${field.label}` : undefined;
  }
  if (!numericField(field)) return undefined;
  const number = Number(value);
  if (!Number.isFinite(number)) return '请输入有效数字';
  if (field.type === 'integer' && !Number.isInteger(number)) return '请输入整数';
  if (field.min !== undefined && number < field.min) return `不能小于 ${field.min}`;
  if (field.max !== undefined && number > field.max) return `不能大于 ${field.max}`;
}

function planName(schema: PricingSchemaDefinition, code: string): string {
  const field = schema.fields.find((item) => item.key === 'plan_code');
  const options = field ? optionsFor(field, schema) : schema.plan_options;
  return options?.find((option) => String(option.value) === code)?.label ?? code;
}

function formatExpiry(value: string): string {
  return new Date(value).toLocaleString('zh-CN', { hour12: false });
}

export function PremiumCalculator({
  productId, accessToken, initialAnswers, initialQuote, initialQuotedAnswers,
  onAnswersChange, onQuoted, onSessionExpired, compact = false,
}: PremiumCalculatorProps) {
  const formId = useId();
  const quoteRequest = useRef<AbortController | null>(null);
  const [templateState, setTemplateState] = useState<TemplateState>({ status: 'loading' });
  const [reloadKey, setReloadKey] = useState(0);
  const [draft, setDraft] = useState<PricingAnswers | undefined>(initialAnswers);
  const [result, setResult] = useState(() => initialQuote
    ? { quote: initialQuote, answers: initialQuotedAnswers ?? initialAnswers ?? {} }
    : null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setTemplateState({ status: 'loading' });
    getProductPricingSchema(productId, undefined, controller.signal)
      .then((template) => {
        if (controller.signal.aborted) return;
        setDraft((current) => current ?? defaultAnswers(template.schema));
        setTemplateState({ status: 'ready', template });
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        if (reason instanceof ApiError && (reason.status === 404 || reason.code === 'PRICING_SCHEMA_NOT_FOUND')) {
          setTemplateState({ status: 'unavailable' });
        } else {
          const message = reason instanceof ApiError ? reason.message : '网络连接失败，请稍后重试';
          setTemplateState({ status: 'error', message });
        }
      });
    return () => {
      controller.abort();
      quoteRequest.current?.abort();
    };
  }, [productId, reloadKey]);

  if (templateState.status === 'loading') {
    return <div className="pricing-loading" role="status"><Spin size="small" /> 正在加载试算模板…</div>;
  }
  if (templateState.status === 'unavailable') {
    return <Alert type="info" showIcon message="该产品暂未配置在线保费试算模板，请参考年缴参考保费或咨询在线顾问" />;
  }
  if (templateState.status === 'error') {
    return (
      <Alert
        type="error"
        showIcon
        message="试算模板加载失败"
        description={templateState.message}
        action={<Button size="small" onClick={() => setReloadKey((key) => key + 1)}>重新加载</Button>}
      />
    );
  }

  const { schema, scenario } = templateState.template;
  const answers = draft ?? {};
  const quote = result?.quote;
  const quoteStale = result !== null && !samePricingAnswers(answers, result.answers);

  function changeAnswer(key: string, value: string | number | null | undefined) {
    const next = { ...answers };
    if (value === null || value === undefined || value === '') delete next[key];
    else next[key] = value;
    setDraft(next);
    setFieldErrors((current) => ({ ...current, [key]: '' }));
    setSubmitError(null);
    onAnswersChange?.(next);
  }

  async function submit() {
    const errors: Record<string, string> = {};
    const submitted: PricingAnswers = {};
    for (const field of schema.fields) {
      const value = answers[field.key];
      const error = validateField(field, value);
      if (error) errors[field.key] = error;
      else if (value !== undefined && (typeof value !== 'string' || value.trim())) {
        submitted[field.key] = value;
      }
    }
    setFieldErrors(errors);
    setSubmitError(null);
    if (Object.keys(errors).length || quoteRequest.current) return;

    const controller = new AbortController();
    quoteRequest.current = controller;
    setSubmitting(true);
    try {
      const nextQuote = await calculatePremium(
        { product_id: productId, scenario, answers: submitted }, accessToken, controller.signal,
      );
      if (controller.signal.aborted) return;
      setResult({ quote: nextQuote, answers: submitted });
      onQuoted?.(nextQuote, submitted, planName(schema, nextQuote.plan_code));
    } catch (reason) {
      if (controller.signal.aborted) return;
      if (accessToken && reason instanceof ApiError && reason.status === 401) onSessionExpired?.();
      setSubmitError(reason instanceof ApiError ? reason.message : '保费试算请求失败，请稍后重试');
    } finally {
      quoteRequest.current = null;
      if (!controller.signal.aborted) setSubmitting(false);
    }
  }

  function renderField(field: PricingSchemaField, id: string) {
    const options = optionsFor(field, schema);
    const value = answers[field.key];
    if (field.type === 'plan_select') {
      return (
        <Radio.Group id={id} name={id} className="pricing-plan-options" value={value} onChange={(event) => changeAnswer(field.key, event.target.value)}>
          {options.map((option) => (
            <Radio key={option.value} value={option.value}>
              <strong>{option.label}</strong>
              {option.description ? <small>{option.description}</small> : null}
            </Radio>
          ))}
        </Radio.Group>
      );
    }
    if (field.type === 'select' && options.length > 4) {
      return <Select id={id} value={value} options={options} onChange={(next) => changeAnswer(field.key, next)} />;
    }
    if (field.type === 'select' || (field.type === 'money' && options.length > 0)) {
      return (
        <Radio.Group
          id={id}
          name={id}
          className="pricing-option-buttons"
          value={value}
          options={options}
          optionType="button"
          onChange={(event) => changeAnswer(field.key, event.target.value)}
        />
      );
    }
    if (numericField(field)) {
      return (
        <InputNumber
          id={id}
          value={value === undefined ? null : Number(value)}
          min={field.min}
          max={field.max}
          precision={field.type === 'integer' ? 0 : undefined}
          step={field.type === 'integer' ? 1 : undefined}
          addonAfter={field.type === 'money' ? '元' : undefined}
          onChange={(next) => changeAnswer(field.key, next)}
        />
      );
    }
    return <Input id={id} value={value ?? ''} onChange={(event) => changeAnswer(field.key, event.target.value)} />;
  }

  return (
    <section className={compact ? 'pricing-calculator pricing-calculator--compact' : 'pricing-calculator'} aria-label="保费试算">
      <h3 className="pricing-calculator__title">{schema.title ?? '保费试算'}</h3>
      <Form layout="vertical" onFinish={() => void submit()} disabled={submitting}>
        <div className="pricing-fields">
          {schema.fields.map((field, index) => {
            const id = `${formId}-${index}`;
            const hint = field.min !== undefined && field.max !== undefined
              ? `范围 ${field.min} ~ ${field.max}`
              : field.min !== undefined ? `最小值 ${field.min}` : field.max !== undefined ? `最大值 ${field.max}` : undefined;
            const error = fieldErrors[field.key];
            return (
              <Form.Item
                key={field.key}
                className={field.type === 'plan_select' ? 'pricing-fields__plan' : undefined}
                label={field.label}
                htmlFor={id}
                required={field.required}
                extra={hint}
                validateStatus={error ? 'error' : undefined}
                help={error || undefined}
              >
                {renderField(field, id)}
              </Form.Item>
            );
          })}
        </div>
        {submitError ? <Alert type="error" showIcon message={submitError} /> : null}
        <Button type="primary" htmlType="submit" loading={submitting}>
          {quote ? '重新试算' : '试算保费'}
        </Button>
      </Form>

      {quote ? (
        <section className="pricing-quote" aria-label="本次试算结果" aria-live="polite">
          {quoteStale ? <Alert type="warning" showIcon message="参数已变更，请重新试算" /> : null}
          <div className="pricing-quote__headline">
            <div>
              <h4>模拟年缴保费</h4>
              <strong>¥{formatPremium(quote.annual_premium, 2)}</strong> <span>/ 年</span>
            </div>
            <div className="pricing-quote__plan">
              <span>保障计划</span>
              <b>{planName(schema, quote.plan_code)}</b>
            </div>
          </div>
          <dl className="pricing-quote__breakdown">
            {quote.breakdown.map((item, index) => (
              <div key={`${item.item}-${index}`}>
                <dt>{item.name === quote.plan_code ? planName(schema, item.name) : item.name}</dt>
                <dd>¥{formatPremium(item.premium, 2)}</dd>
              </div>
            ))}
          </dl>
          <dl className="pricing-quote__details">
            <div><dt>报价单号</dt><dd>{quote.quote_id}</dd></div>
            <div><dt>有效至</dt><dd>{formatExpiry(quote.expires_at)}</dd></div>
          </dl>
          {quote.warnings.length ? (
            <ul className="pricing-quote__warnings">
              {quote.warnings.map((warning) => <li key={warning}>{warning}</li>)}
            </ul>
          ) : null}
        </section>
      ) : null}
    </section>
  );
}
