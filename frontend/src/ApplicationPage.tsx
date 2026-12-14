import {
  ArrowLeftOutlined,
  CheckCircleOutlined,
  FileTextOutlined,
  HeartOutlined,
  IdcardOutlined,
  PayCircleOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import { Alert, Button, Steps, Tag } from 'antd';
import { useEffect, useState } from 'react';

import { ApiError, getProduct, markPlanItemInsured } from './api';
import { formatCategoryLabel } from './categoryLabels';
import { PremiumCalculator } from './PremiumCalculator';
import { formatPremium, referencePremiumText, samePricingAnswers } from './pricing';
import type { AuthSession, PremiumCalculateResponse, PricingAnswers, Product } from './types';

interface ApplicationPageProps {
  session: AuthSession;
  onBack: () => void;
  onSessionExpired: () => void;
}

const APPLICATION_STEPS = [
  { title: '保费试算', icon: <PayCircleOutlined /> },
  { title: '客户告知', icon: <FileTextOutlined /> },
  { title: '健康告知', icon: <HeartOutlined /> },
  { title: '保单信息', icon: <IdcardOutlined /> },
  { title: '确认支付', icon: <CheckCircleOutlined /> },
];

export function ApplicationPage({ session, onBack, onSessionExpired }: ApplicationPageProps) {
  const params = new URLSearchParams(window.location.search);
  const id = Number(params.get('product_id'));
  const productId = Number.isSafeInteger(id) && id > 0 ? id : null;
  const planId = params.get('plan_id');
  const itemId = params.get('item_id');
  const [currentStep, setCurrentStep] = useState(0);
  const [paying, setPaying] = useState(false);
  const [paid, setPaid] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [product, setProduct] = useState<Product | null>(null);
  const [productError, setProductError] = useState<string | null>(null);
  const [answers, setAnswers] = useState<PricingAnswers>();
  const [quoted, setQuoted] = useState<{
    quote: PremiumCalculateResponse;
    answers: PricingAnswers;
    planLabel: string;
  } | null>(null);

  useEffect(() => {
    if (productId === null) return;
    const controller = new AbortController();
    getProduct(productId, controller.signal)
      .then((detail) => {
        if (!controller.signal.aborted) setProduct(detail);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setProductError(reason instanceof ApiError ? reason.message : '暂时无法加载产品详情');
        }
      });
    return () => controller.abort();
  }, [productId]);

  const activeProduct = product?.id === productId ? product : null;
  const activeQuote = quoted?.quote.product_id === productId ? quoted : null;
  const quoteStale = activeQuote && answers && !samePricingAnswers(answers, activeQuote.answers);

  async function pay() {
    if (!planId || !itemId || paying || paid) return;
    setPaying(true);
    setError(null);
    try {
      await markPlanItemInsured(session.accessToken, planId, itemId);
      setPaid(true);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        onSessionExpired();
        return;
      }
      setError(reason instanceof Error ? reason.message : '支付失败，请稍后重试');
    } finally {
      setPaying(false);
    }
  }

  const isLastStep = currentStep === APPLICATION_STEPS.length - 1;

  return (
    <div className="application-page">
      <header className="advisor-header">
        <div className="brand">
          <span className="brand__mark"><SafetyCertificateOutlined /></span>
          <span><strong>保险优选</strong><small>投保流程</small></span>
        </div>
        <div>
          <span>{session.user.displayName || session.user.username}</span>
          <Button icon={<ArrowLeftOutlined />} onClick={onBack}>返回顾问</Button>
        </div>
      </header>

      <main className="application-shell">
        <section className="application-header">
          <span className="application-header__label">当前产品</span>
          {activeProduct ? (
            <>
              <h1>{activeProduct.name}</h1>
              <div className="application-product-meta">
                <Tag color="cyan">{formatCategoryLabel(activeProduct.category)}</Tag>
                <span>{activeProduct.insurer}</span>
                <span>年缴参考保费 {referencePremiumText(activeProduct)}</span>
              </div>
            </>
          ) : productId === null || productError ? (
            <Alert type="error" showIcon message={productId === null ? '缺少有效的产品 ID' : productError} />
          ) : (
            <p role="status">正在加载产品详情…</p>
          )}
        </section>

        <section className="application-flow">
          <Steps current={paid ? APPLICATION_STEPS.length : currentStep} items={APPLICATION_STEPS} />
          {error ? <Alert showIcon type="error" message={error} /> : null}
          {paid ? (
            <Alert
              showIcon
              type="success"
              message="投保成功"
              description="保单状态已更新为投保成功，后续可以在理赔演示中查询到这份保单。"
            />
          ) : (
            <div className="application-step-body">
              <h2>{APPLICATION_STEPS[currentStep].title}</h2>
              {currentStep === 0 && activeProduct ? (
                <PremiumCalculator
                  key={activeProduct.id}
                  productId={activeProduct.id}
                  accessToken={session.accessToken}
                  initialAnswers={answers ?? activeQuote?.answers}
                  initialQuote={activeQuote?.quote}
                  initialQuotedAnswers={activeQuote?.answers}
                  onAnswersChange={setAnswers}
                  onQuoted={(quote, submitted, planLabel) => setQuoted({ quote, answers: submitted, planLabel })}
                  onSessionExpired={onSessionExpired}
                />
              ) : currentStep === 0 ? null : isLastStep ? (
                <>
                  {activeQuote ? (
                    <section className="pricing-summary" aria-label="本次模拟试算摘要">
                      <h3>模拟试算摘要</h3>
                      {quoteStale ? <Alert type="warning" showIcon message="参数已变更，请返回第一步重新试算" /> : null}
                      <dl>
                        <div><dt>保险产品</dt><dd>{activeProduct?.name ?? '当前产品'}</dd></div>
                        <div><dt>保障计划</dt><dd>{activeQuote.planLabel}</dd></div>
                        <div><dt>年缴保费</dt><dd><strong>¥{formatPremium(activeQuote.quote.annual_premium, 2)}</strong> / 年</dd></div>
                        <div><dt>报价单号</dt><dd>{activeQuote.quote.quote_id}</dd></div>
                      </dl>
                    </section>
                  ) : null}
                  <p>本步骤为演示投保，试算金额仅供参考。</p>
                </>
              ) : (
                <p>演示版本暂不填写本步骤内容，点击按钮直接进入下一步。</p>
              )}
              {!planId || !itemId ? (
                <Alert
                  showIcon
                  type="warning"
                  message="缺少方案项信息"
                  description="当前入口没有携带 plan_id 或 item_id，无法在支付后更新投保状态。请从保险方案产品卡片进入投保流程。"
                />
              ) : null}
              <div className="application-actions">
                {currentStep > 0 ? (
                  <Button onClick={() => setCurrentStep((step) => step - 1)}>上一步</Button>
                ) : null}
                {isLastStep ? (
                  <Button
                    type="primary"
                    icon={<PayCircleOutlined />}
                    loading={paying}
                    disabled={!planId || !itemId}
                    onClick={() => void pay()}
                  >
                    支付
                  </Button>
                ) : (
                  <Button type="primary" onClick={() => setCurrentStep((step) => step + 1)}>
                    下一步
                  </Button>
                )}
              </div>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
