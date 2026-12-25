import { FileProtectOutlined, ReloadOutlined, RightOutlined } from '@ant-design/icons';
import { Alert, Button, Drawer, Empty, Modal, Segmented, Spin } from 'antd';
import { useCallback, useEffect, useState } from 'react';

import { ApiError, getPolicy, listPolicies } from './api';
import { formatCategoryLabel } from './categoryLabels';
import type { PolicyRecord } from './types';

type PolicyStatusFilter = 'active' | 'all' | 'expired' | 'cancelled';

const STATUS_OPTIONS: Array<{ label: string; value: PolicyStatusFilter }> = [
  { label: '生效中', value: 'active' },
  { label: '全部', value: 'all' },
  { label: '已过期', value: 'expired' },
  { label: '已取消', value: 'cancelled' },
];

interface PoliciesDrawerProps {
  open: boolean;
  onClose: () => void;
  onSessionExpired: () => void;
}

export function PoliciesDrawer({
  open,
  onClose,
  onSessionExpired,
}: PoliciesDrawerProps) {
  const [statusFilter, setStatusFilter] = useState<PolicyStatusFilter>('active');
  const [policies, setPolicies] = useState<PolicyRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [selectedPolicy, setSelectedPolicy] = useState<PolicyRecord | null>(null);

  const loadPolicies = useCallback(
    async (status: PolicyStatusFilter) => {
      setLoading(true);
      setError(null);
      try {
        const res = await listPolicies(status);
        setPolicies(res.items ?? []);
      } catch (reason) {
        if (reason instanceof ApiError && reason.status === 401) {
          onClose();
          onSessionExpired();
          return;
        }
        setError(reason instanceof Error ? reason.message : '保单加载失败，请稍后重试');
      } finally {
        setLoading(false);
      }
    },
    [onClose, onSessionExpired],
  );

  useEffect(() => {
    if (!open) return;
    void loadPolicies(statusFilter);
  }, [open, statusFilter, loadPolicies]);

  async function openDetail(policyId: string) {
    setDetailLoading(true);
    setError(null);
    try {
      const detail = await getPolicy(policyId);
      setSelectedPolicy(detail);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        onClose();
        onSessionExpired();
        return;
      }
      setError(reason instanceof Error ? reason.message : '保单详情加载失败');
    } finally {
      setDetailLoading(false);
    }
  }

  return (
    <>
      <Drawer
        open={open}
        title={
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            <FileProtectOutlined />
            我的保单
          </span>
        }
        width={560}
        onClose={onClose}
        extra={
          <Button
            type="text"
            icon={<ReloadOutlined />}
            loading={loading}
            onClick={() => void loadPolicies(statusFilter)}
          >
            刷新
          </Button>
        }
      >
        <div style={{ display: 'grid', gap: 16 }}>
          <Segmented<PolicyStatusFilter>
            block
            value={statusFilter}
            options={STATUS_OPTIONS}
            onChange={setStatusFilter}
          />

          {error ? (
            <Alert
              type="error"
              showIcon
              message={error}
              action={
                <Button size="small" onClick={() => void loadPolicies(statusFilter)}>
                  重试
                </Button>
              }
            />
          ) : null}

          {loading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: '40px 0' }}>
              <Spin />
            </div>
          ) : policies.length === 0 ? (
            <Empty description="暂无保单记录，在智能顾问生成方案并完成投保后会显示在这里" />
          ) : (
            <div className="policy-card-grid">
              {policies.map((policy) => {
                const productName =
                  policy.product?.name ||
                  String(policy.policy_snapshot?.product_name || '保险产品');
                const category =
                  policy.product?.category ||
                  String(policy.policy_snapshot?.category || '');
                return (
                  <article
                    className="policy-card"
                    key={policy.id}
                    style={{ padding: 14, gap: 10 }}
                  >
                    <div className="policy-card__top">
                      <div>
                        <strong>{productName}</strong>
                        <span>保单号：{policy.policy_number}</span>
                      </div>
                      <em className={`policy-status policy-status--${policy.status || 'active'}`}>
                        {formatPolicyStatus(policy.status)}
                      </em>
                    </div>
                    <dl>
                      {category ? (
                        <div>
                          <dt>险种</dt>
                          <dd>{formatCategoryLabel(category)}</dd>
                        </div>
                      ) : null}
                      <div>
                        <dt>被保人</dt>
                        <dd>{policy.insured_name || '未提供'}</dd>
                      </div>
                      <div>
                        <dt>保障期间</dt>
                        <dd>{formatPeriod(policy.effective_at, policy.expires_at)}</dd>
                      </div>
                      {policy.coverage_amount !== null ? (
                        <div>
                          <dt>保额</dt>
                          <dd>¥{formatMoney(policy.coverage_amount)}</dd>
                        </div>
                      ) : null}
                      {policy.premium_amount !== null ? (
                        <div>
                          <dt>保费</dt>
                          <dd>¥{formatMoney(policy.premium_amount)} / 年</dd>
                        </div>
                      ) : null}
                    </dl>
                    <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                      <Button
                        type="link"
                        size="small"
                        loading={detailLoading}
                        onClick={() => void openDetail(policy.id)}
                      >
                        查看详情 <RightOutlined />
                      </Button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </Drawer>

      <Modal
        open={selectedPolicy !== null}
        title={
          selectedPolicy?.product?.name ||
          String(selectedPolicy?.policy_snapshot?.product_name || '保单详情')
        }
        footer={[
          <Button key="close" type="primary" onClick={() => setSelectedPolicy(null)}>
            关闭
          </Button>,
        ]}
        onCancel={() => setSelectedPolicy(null)}
        width={600}
      >
        {selectedPolicy ? (
          <div className="product-detail">
            <dl>
              <div>
                <dt>保单号</dt>
                <dd>{selectedPolicy.policy_number}</dd>
              </div>
              <div>
                <dt>投保申请号</dt>
                <dd>{selectedPolicy.application_no || '—'}</dd>
              </div>
              <div>
                <dt>保单状态</dt>
                <dd>{formatPolicyStatus(selectedPolicy.status)}</dd>
              </div>
              <div>
                <dt>险种分类</dt>
                <dd>
                  {formatCategoryLabel(
                    selectedPolicy.product?.category ||
                      String(selectedPolicy.policy_snapshot?.category || ''),
                  )}
                </dd>
              </div>
              <div>
                <dt>投保人</dt>
                <dd>{selectedPolicy.holder_name || '—'}</dd>
              </div>
              <div>
                <dt>被保人</dt>
                <dd>{selectedPolicy.insured_name || '—'}</dd>
              </div>
              <div>
                <dt>证件号（脱敏）</dt>
                <dd>{selectedPolicy.insured_id_no_masked || '—'}</dd>
              </div>
              <div>
                <dt>联系电话</dt>
                <dd>{selectedPolicy.insured_phone || '—'}</dd>
              </div>
              <div>
                <dt>保障期间</dt>
                <dd>{formatPeriod(selectedPolicy.effective_at, selectedPolicy.expires_at)}</dd>
              </div>
              <div>
                <dt>保额</dt>
                <dd>
                  {selectedPolicy.coverage_amount !== null
                    ? `¥${formatMoney(selectedPolicy.coverage_amount)}`
                    : '—'}
                </dd>
              </div>
              <div>
                <dt>保费 / 缴费方式</dt>
                <dd>
                  {selectedPolicy.premium_amount !== null
                    ? `¥${formatMoney(selectedPolicy.premium_amount)}（${formatFrequency(selectedPolicy.payment_frequency)}）`
                    : '—'}
                </dd>
              </div>
              <div>
                <dt>受益人</dt>
                <dd>{formatBeneficiary(selectedPolicy.beneficiary)}</dd>
              </div>
              <div>
                <dt>支付时间</dt>
                <dd>{formatDateTime(selectedPolicy.paid_at)}</dd>
              </div>
              <div>
                <dt>出单时间</dt>
                <dd>{formatDateTime(selectedPolicy.issued_at)}</dd>
              </div>
            </dl>
          </div>
        ) : null}
      </Modal>
    </>
  );
}

function formatPolicyStatus(status: string): string {
  switch (status) {
    case 'active':
      return '生效中';
    case 'pending':
      return '待生效';
    case 'expired':
      return '已过期';
    case 'cancelled':
      return '已取消';
    case 'terminated':
      return '已终止';
    default:
      return status || '未知';
  }
}

function formatFrequency(value: string | null): string {
  switch (value) {
    case 'annual':
      return '年缴';
    case 'monthly':
      return '月缴';
    case 'single':
      return '趸交';
    default:
      return value || '年缴';
  }
}

function formatMoney(value: number | string): string {
  const amount = Number(value);
  return Number.isFinite(amount) ? amount.toLocaleString('zh-CN') : String(value);
}

function formatDate(value: string | null): string {
  return value ? value.slice(0, 10) : '';
}

function formatDateTime(value: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('zh-CN', { hour12: false });
}

function formatPeriod(start: string | null, end: string | null): string {
  const s = formatDate(start);
  const e = formatDate(end);
  if (s && e) return `${s} 至 ${e}`;
  return s || e || '未提供';
}

function formatBeneficiary(value: Record<string, unknown> | unknown[] | null): string {
  if (!value) return '法定受益人';
  if (Array.isArray(value)) {
    return value
      .map((item) =>
        item && typeof item === 'object'
          ? String((item as Record<string, unknown>).name ?? (item as Record<string, unknown>).type ?? '')
          : String(item),
      )
      .filter(Boolean)
      .join('、') || '法定受益人';
  }
  return String(value.name ?? value.type ?? '法定受益人');
}
