import { LockOutlined, MailOutlined, UserOutlined } from '@ant-design/icons';
import { Alert, Button, Form, Input, Modal } from 'antd';
import { useState } from 'react';

import { login, register } from './api';
import type { AuthSession } from './types';

interface AuthModalProps {
  open: boolean;
  onCancel: () => void;
  onSuccess: (session: AuthSession) => void;
}

interface AuthFormValues {
  account: string;
  email?: string;
  password: string;
}

export function AuthModal({
  open,
  onCancel,
  onSuccess,
}: AuthModalProps) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const registering = mode === 'register';
  const submitLabel = registering ? '注册' : '登录';

  async function submit({ account, email, password }: AuthFormValues) {
    setSubmitting(true);
    setError(null);
    try {
      const session = registering
        ? await register(account, email ?? '', password)
        : await login(account, password);
      onSuccess(session);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '操作失败，请稍后重试');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      title={null}
      footer={null}
      width={420}
      onCancel={() => { if (!submitting) onCancel(); }}
      afterClose={() => {
        setMode('login');
        setError(null);
      }}
      destroyOnHidden
      centered
    >
      <div className="auth-modal__header">
        <h2>{registering ? '注册保险优选账号' : '登录保险优选'}</h2>
      </div>
      <Form<AuthFormValues>
        key={mode}
        layout="vertical"
        onFinish={submit}
        requiredMark={false}
        preserve={false}
        disabled={submitting}
      >
        {error ? <Form.Item><Alert type="error" showIcon message={error} /></Form.Item> : null}
        <Form.Item
          label={registering ? '用户名' : '用户名或邮箱'}
          name="account"
          rules={[{ required: true, whitespace: true, message: registering ? '请输入用户名' : '请输入用户名或邮箱' }]}
        >
          <Input prefix={<UserOutlined />} size="large" autoComplete="username" />
        </Form.Item>
        {registering ? (
          <Form.Item
            label="邮箱"
            name="email"
            rules={[{ required: true, type: 'email', message: '请输入有效的邮箱' }]}
          >
            <Input prefix={<MailOutlined />} size="large" autoComplete="email" />
          </Form.Item>
        ) : null}
        <Form.Item
          label="密码"
          name="password"
          rules={registering
            ? [{ required: true, min: 6, message: '密码至少需要 6 位' }]
            : [{ required: true, message: '请输入密码' }]}
        >
          <Input.Password
            prefix={<LockOutlined />}
            size="large"
            autoComplete={registering ? 'new-password' : 'current-password'}
          />
        </Form.Item>
        <button className="auth-submit" type="submit" disabled={submitting}>
          {submitting ? `${submitLabel}中…` : submitLabel}
        </button>
        <Button
          type="link"
          block
          onClick={() => {
            setError(null);
            setMode(registering ? 'login' : 'register');
          }}
        >
          {registering ? '已有账号？去登录' : '没有账号？去注册'}
        </Button>
      </Form>
    </Modal>
  );
}
