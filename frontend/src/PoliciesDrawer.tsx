import {
  DownloadOutlined,
  FileProtectOutlined,
  FileTextOutlined,
  ReloadOutlined,
  RightOutlined,
} from '@ant-design/icons';
import { Alert, Button, Drawer, Empty, Modal, Segmented, Spin, Tabs, Tag } from 'antd';
import { useCallback, useEffect, useState } from 'react';

import {
  ApiError,
  getClaim,
  getClaimGuide,
  getPolicy,
  listClaims,
  listPolicies,
} from './api';
import { formatCategoryLabel } from './categoryLabels';
import type { ClaimGuideResponse, ClaimRecord, PolicyRecord } from './types';

type DrawerTab = 'policies' | 'claims';
type PolicyStatusFilter = 'active' | 'all' | 'expired' | 'cancelled';
type ClaimStatusFilter = 'all' | 'submitted' | 'reviewing' | 'approved' | 'rejected' | 'paid';

const POLICY_STATUS_OPTIONS: Array<{ label: string; value: PolicyStatusFilter }> = [
  { label: '生效中', value: 'active' },
  { label: '全部', value: 'all' },
  { label: '已过期', value: 'expired' },
  { label: '已取消', value: 'cancelled' },
];

const CLAIM_STATUS_OPTIONS: Array<{ label: string; value: ClaimStatusFilter }> = [
  { label: '全部', value: 'all' },
  { label: '已提交', value: 'submitted' },
  { label: '审核中', value: 'reviewing' },
  { label: '已通过', value: 'approved' },
  { label: '已支付', value: 'paid' },
  { label: '已拒赔', value: 'rejected' },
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
  const [activeTab, setActiveTab] = useState<DrawerTab>('policies');

  // 保单状态
  const [statusFilter, setStatusFilter] = useState<PolicyStatusFilter>('active');
  const [policies, setPolicies] = useState<PolicyRecord[]>([]);
  const [policiesLoading, setPoliciesLoading] = useState(false);
  const [policiesError, setPoliciesError] = useState<string | null>(null);
  const [policyDetailLoading, setPolicyDetailLoading] = useState(false);
  const [selectedPolicy, setSelectedPolicy] = useState<PolicyRecord | null>(null);

  // 理赔指引状态
  const [guideLoadingId, setGuideLoadingId] = useState<string | null>(null);
  const [claimGuide, setClaimGuide] = useState<ClaimGuideResponse | null>(null);

  // 理赔记录状态
  const [claimStatusFilter, setClaimStatusFilter] = useState<ClaimStatusFilter>('all');
  const [claims, setClaims] = useState<ClaimRecord[]>([]);
  const [claimsLoading, setClaimsLoading] = useState(false);
  const [claimsError, setClaimsError] = useState<string | null>(null);
  const [claimDetailLoading, setClaimDetailLoading] = useState(false);
  const [selectedClaim, setSelectedClaim] = useState<ClaimRecord | null>(null);

  const loadPolicies = useCallback(
    async (status: PolicyStatusFilter) => {
      setPoliciesLoading(true);
      setPoliciesError(null);
      try {
        const res = await listPolicies(status);
        setPolicies(res.items ?? []);
      } catch (reason) {
        if (reason instanceof ApiError && reason.status === 401) {
          onClose();
          onSessionExpired();
          return;
        }
        setPoliciesError(reason instanceof Error ? reason.message : '保单加载失败，请稍后重试');
      } finally {
        setPoliciesLoading(false);
      }
    },
    [onClose, onSessionExpired],
  );

  const loadClaims = useCallback(
    async (status: ClaimStatusFilter) => {
      setClaimsLoading(true);
      setClaimsError(null);
      try {
        const res = await listClaims({ status });
        setClaims(res.items ?? []);
      } catch (reason) {
        if (reason instanceof ApiError && reason.status === 401) {
          onClose();
          onSessionExpired();
          return;
        }
        setClaimsError(reason instanceof Error ? reason.message : '理赔记录加载失败，请稍后重试');
      } finally {
        setClaimsLoading(false);
      }
    },
    [onClose, onSessionExpired],
  );

  useEffect(() => {
    if (!open) return;
    if (activeTab === 'policies') {
      void loadPolicies(statusFilter);
    } else {
      void loadClaims(claimStatusFilter);
    }
  }, [open, activeTab, statusFilter, claimStatusFilter, loadPolicies, loadClaims]);

  async function openPolicyDetail(policyId: string) {
    setPolicyDetailLoading(true);
    setPoliciesError(null);
    try {
      const detail = await getPolicy(policyId);
      setSelectedPolicy(detail);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        onClose();
        onSessionExpired();
        return;
      }
      setPoliciesError(reason instanceof Error ? reason.message : '保单详情加载失败');
    } finally {
      setPolicyDetailLoading(false);
    }
  }

  async function openClaimGuide(policyId: string) {
    setGuideLoadingId(policyId);
    setPoliciesError(null);
    try {
      const guide = await getClaimGuide(policyId);
      setClaimGuide(guide);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        onClose();
        onSessionExpired();
        return;
      }
      setPoliciesError(reason instanceof Error ? reason.message : '理赔指引加载失败');
    } finally {
      setGuideLoadingId(null);
    }
  }

  async function openClaimDetail(claimId: string) {
    setClaimDetailLoading(true);
    setClaimsError(null);
    try {
      const detail = await getClaim(claimId);
      setSelectedClaim(detail);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        onClose();
        onSessionExpired();
        return;
      }
      setClaimsError(reason instanceof Error ? reason.message : '理赔详情加载失败');
    } finally {
      setClaimDetailLoading(false);
    }
  }

  function handleRefresh() {
    if (activeTab === 'policies') {
      void loadPolicies(statusFilter);
    } else {
      void loadClaims(claimStatusFilter);
    }
  }

  return (
    <>
      <Drawer
        open={open}
        title={
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            <FileProtectOutlined />
            保单与理赔中心
          </span>
        }
        width={600}
        onClose={onClose}
        extra={
          <Button
            type="text"
            icon={<ReloadOutlined />}
            loading={activeTab === 'policies' ? policiesLoading : claimsLoading}
            onClick={handleRefresh}
          >
            刷新
          </Button>
        }
      >
        <Tabs
          activeKey={activeTab}
          onChange={(key) => setActiveTab(key as DrawerTab)}
          items={[
            {
              key: 'policies',
              label: '我的保单',
              children: (
                <div style={{ display: 'grid', gap: 16 }}>
                  <Segmented<PolicyStatusFilter>
                    block
                    value={statusFilter}
                    options={POLICY_STATUS_OPTIONS}
                    onChange={setStatusFilter}
                  />

                  {policiesError ? (
                    <Alert
                      type="error"
                      showIcon
                      message={policiesError}
                      action={
                        <Button size="small" onClick={() => void loadPolicies(statusFilter)}>
                          重试
                        </Button>
                      }
                    />
                  ) : null}

                  {policiesLoading ? (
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
                            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                              <Button
                                size="small"
                                icon={<FileTextOutlined />}
                                loading={guideLoadingId === policy.id}
                                onClick={() => void openClaimGuide(policy.id)}
                              >
                                理赔指引
                              </Button>
                              <Button
                                type="link"
                                size="small"
                                loading={policyDetailLoading}
                                onClick={() => void openPolicyDetail(policy.id)}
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
              ),
            },
            {
              key: 'claims',
              label: '我的理赔',
              children: (
                <div style={{ display: 'grid', gap: 16 }}>
                  <Segmented<ClaimStatusFilter>
                    block
                    value={claimStatusFilter}
                    options={CLAIM_STATUS_OPTIONS}
                    onChange={setClaimStatusFilter}
                  />

                  {claimsError ? (
                    <Alert
                      type="error"
                      showIcon
                      message={claimsError}
                      action={
                        <Button size="small" onClick={() => void loadClaims(claimStatusFilter)}>
                          重试
                        </Button>
                      }
                    />
                  ) : null}

                  {claimsLoading ? (
                    <div style={{ display: 'flex', justifyContent: 'center', padding: '40px 0' }}>
                      <Spin />
                    </div>
                  ) : claims.length === 0 ? (
                    <Empty description="暂无理赔记录" />
                  ) : (
                    <div className="policy-card-grid">
                      {claims.map((claim) => (
                        <article
                          className="policy-card"
                          key={claim.id}
                          style={{ padding: 14, gap: 10 }}
                        >
                          <div className="policy-card__top">
                            <div>
                              <strong>案件号：{claim.claim_number}</strong>
                              {claim.policy?.policy_number ? (
                                <span>关联保单：{claim.policy.policy_number}</span>
                              ) : null}
                            </div>
                            <Tag color={claimStatusColor(claim.status)}>
                              {formatClaimStatus(claim.status)}
                            </Tag>
                          </div>
                          <p style={{ margin: 0, fontSize: 12, color: '#4d6165' }}>
                            {claim.status_message}
                          </p>
                          <dl>
                            <div>
                              <dt>理赔类型</dt>
                              <dd>{formatCategoryLabel(claim.claim_type)}</dd>
                            </div>
                            <div>
                              <dt>申请金额</dt>
                              <dd>
                                {claim.amount !== null ? `¥${formatMoney(claim.amount)}` : '—'}
                              </dd>
                            </div>
                            <div>
                              <dt>提交时间</dt>
                              <dd>{formatDateTime(claim.submitted_at)}</dd>
                            </div>
                            {claim.description ? (
                              <div>
                                <dt>理赔说明</dt>
                                <dd>{claim.description}</dd>
                              </div>
                            ) : null}
                          </dl>
                          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                            <Button
                              type="link"
                              size="small"
                              loading={claimDetailLoading}
                              onClick={() => void openClaimDetail(claim.id)}
                            >
                              查看详情 <RightOutlined />
                            </Button>
                          </div>
                        </article>
                      ))}
                    </div>
                  )}
                </div>
              ),
            },
          ]}
        />
      </Drawer>

      {/* 保单详情弹窗 (9.2) */}
      <Modal
        open={selectedPolicy !== null}
        title={
          selectedPolicy?.product?.name ||
          String(selectedPolicy?.policy_snapshot?.product_name || '保单详情')
        }
        footer={[
          selectedPolicy ? (
            <Button
              key="guide"
              icon={<FileTextOutlined />}
              onClick={() => {
                const id = selectedPolicy.id;
                setSelectedPolicy(null);
                void openClaimGuide(id);
              }}
            >
              查看理赔指引
            </Button>
          ) : null,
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

      {/* 理赔指引弹窗 (10.4 + 10.3 PDF 下载) */}
      <Modal
        open={claimGuide !== null}
        title={claimGuide ? `理赔指引 · ${claimGuide.product_name}` : '理赔指引'}
        footer={[
          claimGuide ? (
            <Button
              key="download"
              icon={<DownloadOutlined />}
              href={claimGuide.download_uri}
              target="_blank"
              rel="noreferrer"
            >
              下载理赔申请表 (PDF)
            </Button>
          ) : null,
          <Button key="close" type="primary" onClick={() => setClaimGuide(null)}>
            我知道了
          </Button>,
        ]}
        onCancel={() => setClaimGuide(null)}
        width={640}
      >
        {claimGuide ? (
          <div style={{ display: 'grid', gap: 16 }}>
            <section>
              <h4 style={{ margin: '0 0 8px' }}>理赔流程</h4>
              <div style={{ display: 'grid', gap: 8 }}>
                {claimGuide.steps.map((step) => (
                  <div
                    key={step.title}
                    style={{
                      padding: '8px 12px',
                      borderRadius: 6,
                      background: '#f5f9f9',
                      border: '1px solid #e1eceb',
                    }}
                  >
                    <strong style={{ display: 'block', marginBottom: 2 }}>{step.title}</strong>
                    <span style={{ fontSize: 13, color: '#4d6165' }}>{step.description}</span>
                  </div>
                ))}
              </div>
            </section>

            <section>
              <h4 style={{ margin: '0 0 8px' }}>理赔材料清单</h4>
              <div style={{ display: 'grid', gap: 8 }}>
                {claimGuide.materials.map((item) => (
                  <div
                    key={item.name}
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'flex-start',
                      gap: 12,
                      padding: '8px 12px',
                      borderRadius: 6,
                      border: '1px solid #e6eded',
                    }}
                  >
                    <div>
                      <strong>{item.name}</strong>
                      <div style={{ fontSize: 12, color: '#6b7d80' }}>{item.remark}</div>
                    </div>
                    <Tag color={item.required ? 'red' : 'default'}>
                      {item.required ? '必需' : '可选'}
                    </Tag>
                  </div>
                ))}
              </div>
            </section>

            {claimGuide.notes.length > 0 ? (
              <section>
                <h4 style={{ margin: '0 0 6px' }}>注意事项</h4>
                <ul style={{ margin: 0, paddingLeft: 18, color: '#4d6165', fontSize: 13 }}>
                  {claimGuide.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </section>
            ) : null}
          </div>
        ) : null}
      </Modal>

      {/* 理赔详情弹窗 (10.2) */}
      <Modal
        open={selectedClaim !== null}
        title={selectedClaim ? `理赔详情 · ${selectedClaim.claim_number}` : '理赔详情'}
        footer={[
          <Button key="close" type="primary" onClick={() => setSelectedClaim(null)}>
            关闭
          </Button>,
        ]}
        onCancel={() => setSelectedClaim(null)}
        width={560}
      >
        {selectedClaim ? (
          <div className="product-detail">
            <p>{selectedClaim.status_message}</p>
            <dl>
              <div>
                <dt>案件号</dt>
                <dd>{selectedClaim.claim_number}</dd>
              </div>
              <div>
                <dt>关联保单号</dt>
                <dd>{selectedClaim.policy?.policy_number || '—'}</dd>
              </div>
              <div>
                <dt>理赔状态</dt>
                <dd>{formatClaimStatus(selectedClaim.status)}</dd>
              </div>
              <div>
                <dt>理赔类型</dt>
                <dd>{formatCategoryLabel(selectedClaim.claim_type)}</dd>
              </div>
              <div>
                <dt>理赔金额</dt>
                <dd>
                  {selectedClaim.amount !== null ? `¥${formatMoney(selectedClaim.amount)}` : '—'}
                </dd>
              </div>
              <div>
                <dt>提交时间</dt>
                <dd>{formatDateTime(selectedClaim.submitted_at)}</dd>
              </div>
              <div>
                <dt>更新时间</dt>
                <dd>{formatDateTime(selectedClaim.updated_at)}</dd>
              </div>
              <div>
                <dt>理赔描述</dt>
                <dd>{selectedClaim.description || '—'}</dd>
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

function formatClaimStatus(status: string): string {
  switch (status) {
    case 'submitted':
      return '已提交';
    case 'reviewing':
      return '审核中';
    case 'approved':
      return '已通过';
    case 'rejected':
      return '已拒赔';
    case 'paid':
      return '已支付';
    default:
      return status || '未知';
  }
}

function claimStatusColor(status: string): string {
  switch (status) {
    case 'submitted':
      return 'blue';
    case 'reviewing':
      return 'orange';
    case 'approved':
      return 'cyan';
    case 'paid':
      return 'green';
    case 'rejected':
      return 'red';
    default:
      return 'default';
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
    return (
      value
        .map((item) =>
          item && typeof item === 'object'
            ? String(
                (item as Record<string, unknown>).name ??
                  (item as Record<string, unknown>).type ??
                  '',
              )
            : String(item),
        )
        .filter(Boolean)
        .join('、') || '法定受益人'
    );
  }
  return String(value.name ?? value.type ?? '法定受益人');
}
