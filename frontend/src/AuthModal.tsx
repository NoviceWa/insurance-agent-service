import { LockOutlined, MailOutlined, UserOutlined } from '@ant-design/icons';
import { Alert, Form, Input, Modal, Segmented } from 'antd';
import { useState } from 'react';

import { login, register } from './api';
import type { AuthSession } from './types';

interface AuthModalProps {
  open: boolean;
  onCancel: () => void;
  onSuccess: (session: AuthSession) => void;
}

type AuthMode = 'login' | 'register';

interface AuthFormValues {
  username: string;
  email?: string;
  password: string;
}

export function AuthModal({
  open,
  onCancel,
  onSuccess,
}: AuthModalProps) {
  const [mode, setMode] = useState<AuthMode>('login');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form] = Form.useForm<AuthFormValues>();

  async function submit(values: AuthFormValues) {
    setSubmitting(true);
    setError(null);
    try {
      const session =
        mode === 'login'
          ? await login({
              username: values.username.trim(),
              password: values.password,
            })
          : await register({
              username: values.username.trim(),
              email: (values.email ?? '').trim(),
              password: values.password,
            });
      form.resetFields();
      onSuccess(session);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '操作失败，请稍后重试');
    } finally {
      setSubmitting(false);
    }
  }

  function handleModeChange(nextMode: AuthMode) {
    setMode(nextMode);
    setError(null);
    form.resetFields();
  }

  return (
    <Modal
      open={open}
      title={null}
      footer={null}
      width={420}
      onCancel={() => {
        setError(null);
        onCancel();
      }}
      destroyOnHidden
      centered
    >
      <div className="auth-modal__header">
        <h2>欢迎来到安心保</h2>
        <p>{mode === 'login' ? '登录后可使用智能顾问服务' : '创建账号开始使用智能顾问'}</p>
      </div>
      <div style={{ marginBottom: 16 }}>
        <Segmented<AuthMode>
          block
          value={mode}
          options={[
            { label: '登录', value: 'login' },
            { label: '注册', value: 'register' },
          ]}
          onChange={handleModeChange}
        />
      </div>
      {error ? (
        <Alert
          style={{ marginBottom: 16 }}
          type="error"
          showIcon
          message={error}
        />
      ) : null}
      <Form<AuthFormValues>
        form={form}
        layout="vertical"
        onFinish={(values) => void submit(values)}
        requiredMark={false}
      >
        <Form.Item
          label={mode === 'login' ? '用户名或邮箱' : '用户名'}
          name="username"
          rules={[{ required: true, whitespace: true, message: mode === 'login' ? '请输入用户名或邮箱' : '请输入用户名' }]}
        >
          <Input
            prefix={<UserOutlined />}
            size="large"
            placeholder={mode === 'login' ? '请输入用户名或邮箱' : '请输入用户名'}
            autoComplete="username"
          />
        </Form.Item>
        {mode === 'register' ? (
          <Form.Item
            label="邮箱"
            name="email"
            rules={[
              { required: true, whitespace: true, message: '请输入邮箱' },
              {
                validator: (_, value: string | undefined) =>
                  !value || value.includes('@')
                    ? Promise.resolve()
                    : Promise.reject(new Error('邮箱格式不正确，需包含 @')),
              },
            ]}
          >
            <Input
              prefix={<MailOutlined />}
              size="large"
              placeholder="请输入邮箱"
              autoComplete="email"
            />
          </Form.Item>
        ) : null}
        <Form.Item
          label="密码"
          name="password"
          rules={[
            { required: true, message: '请输入密码' },
            ...(mode === 'register'
              ? [{ min: 6, message: '密码至少需要 6 位' }]
              : []),
          ]}
        >
          <Input.Password
            prefix={<LockOutlined />}
            size="large"
            placeholder={mode === 'register' ? '至少 6 位密码' : '请输入密码'}
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
          />
        </Form.Item>
        <button className="auth-submit" type="submit" disabled={submitting}>
          {submitting
            ? mode === 'login'
              ? '登录中...'
              : '注册中...'
            : mode === 'login'
              ? '登录'
              : '注册并登录'}
        </button>
      </Form>
    </Modal>
  );
}
