import { useState, useEffect } from 'react';
import { Search, RefreshCw, Eye, ChevronDown, ChevronUp } from 'lucide-react';
import { aiUsageDetailPath, aiUsageRowKey, apiRequest, errorMessage, parseLocalDate } from './api';
import { useNotify } from './ui';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, IconButton, Modal, PageHeader, SelectField, Skeleton,
  Spinner, StatCard, TextField, cx,
} from './kit';

// Safe number helpers so a missing field can't crash rendering.
const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : Number(v) || 0);
const fmtInt = (v) => num(v).toLocaleString();
const fmtCost = (v, digits = 4) => `$${num(v).toFixed(digits)}`;
const initial = (s) => (typeof s === 'string' && s.length ? s.charAt(0).toUpperCase() : '?');

// Providers in a stable order: the three known ones first, then any other, alphabetically.
const KNOWN_PROVIDERS = ['openai', 'gemini', 'claude'];
const PROVIDER_LABELS = { openai: 'OpenAI', gemini: 'Gemini', claude: 'Claude' };
// The chart colours, in the same order for every provider so a column keeps its colour.
const PROVIDER_TEXT = { openai: 'text-chart-1', gemini: 'text-chart-2', claude: 'text-chart-3' };
const OTHER_PROVIDER_TEXT = 'text-body';
const providerLabel = (p) => PROVIDER_LABELS[p] ?? String(p);
const providerText = (p) => PROVIDER_TEXT[p] ?? OTHER_PROVIDER_TEXT;
const costMap = (obj) => (obj && typeof obj === 'object' && !Array.isArray(obj) ? obj : {});
const orderedProviders = (...maps) => {
  const present = new Set(maps.flatMap((m) => Object.keys(costMap(m))));
  return [
    ...KNOWN_PROVIDERS.filter((p) => present.has(p)),
    ...[...present].filter((p) => !KNOWN_PROVIDERS.includes(p)).sort(),
  ];
};

const USERS_PAGE_SIZE = 50;

// The date range as request parameters; the end date covers its whole day (the backend filters with $lte).
const dateRange = (startDate, endDate) => {
  const start = parseLocalDate(startDate);
  const end = parseLocalDate(endDate, true);
  return {
    start_date: start ? start.toISOString() : undefined,
    end_date: end ? end.toISOString() : undefined,
  };
};

const isFeatureStats = (obj) => obj && typeof obj === 'object' && !Array.isArray(obj);

// A small tag on a usage record: "rejected", "cancelled" or "estimated".
const UsageTag = ({ title, children }) => (
  <span title={title}><Badge tone="gold">{children}</Badge></span>
);

const Avatar = ({ name, large }) => (
  <span
    aria-hidden="true"
    className={cx(
      'flex-shrink-0 rounded-full bg-jade-container text-jade inline-flex items-center justify-center font-extrabold',
      large ? 'w-12 h-12 text-lg' : 'w-8 h-8 text-[11px]',
    )}
  >
    {initial(name)}
  </span>
);

// The clickable title row of a section that opens and closes.
const SectionToggle = ({ title, expanded, onToggle }) => (
  <h2 className="m-0">
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={expanded}
      className="w-full flex items-center justify-between gap-3 px-5 py-4 bg-card text-ink border border-line rounded-2xl hover:bg-hover text-left text-[15px] font-extrabold focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade"
    >
      <span className="break-words min-w-0">{title}</span>
      {expanded ? <ChevronUp size={18} aria-hidden="true" className="flex-shrink-0 text-muted" /> : <ChevronDown size={18} aria-hidden="true" className="flex-shrink-0 text-muted" />}
    </button>
  </h2>
);

const FeatureStatsSection = ({ title, data, expanded, onToggle }) => {
  if (!isFeatureStats(data)) return null;
  const total = isFeatureStats(data.total) ? data.total : {};
  return (
    <div className="flex flex-col gap-3">
      <SectionToggle title={title} expanded={expanded} onToggle={onToggle} />

      {expanded && (
        <Card>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {Object.entries(data).filter(([key, v]) => key !== 'total' && isFeatureStats(v)).map(([feature, d]) => (
              <div key={feature} className="p-4 bg-page border border-line-soft rounded-xl min-w-0">
                <h3 className="m-0 text-sm font-bold text-body mb-3 capitalize break-words">
                  {feature.replace(/_/g, ' ')}
                </h3>
                <div className="flex flex-col gap-2.5">
                  <div className="flex justify-between gap-2">
                    <span className="text-xs text-muted">Requests</span>
                    <span className="text-sm font-bold text-ink tabular-nums">{fmtInt(d.requests)}</span>
                  </div>
                  <div className="flex justify-between gap-2">
                    <span className="text-xs text-muted">Tokens</span>
                    <span className="text-sm font-bold text-ink tabular-nums">{fmtInt(d.tokens)}</span>
                  </div>
                  <div className="flex justify-between gap-2">
                    <span className="text-xs text-muted">Cost</span>
                    <span className="text-sm font-bold text-jade tabular-nums">{fmtCost(d.cost)}</span>
                  </div>
                  <div className="flex justify-between gap-2">
                    <span className="text-xs text-muted">Users</span>
                    <span className="text-sm font-bold text-ink tabular-nums">{fmtInt(d.unique_users)}</span>
                  </div>
                </div>
              </div>
            ))}
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 p-4 bg-jade-container rounded-xl">
            {[
              { label: 'Total Requests', value: fmtInt(total.requests) },
              { label: 'Total Tokens', value: fmtInt(total.tokens) },
              { label: 'Total Cost', value: fmtCost(total.cost) },
              { label: 'Total Users', value: fmtInt(total.unique_users) },
            ].map((s) => (
              <div key={s.label} className="min-w-0">
                <div className="text-xs font-semibold text-jade mb-1">{s.label}</div>
                <div className="text-2xl font-extrabold text-jade-deep tabular-nums break-words">{s.value}</div>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
};

const AIUsageStats = ({ token }) => {
  const [sortBy, setSortBy] = useState('total_cost');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);
  // Result of the last completed load, tagged with the query it answers.
  const [result, setResult] = useState({ key: null, data: null, error: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const notify = useNotify();

  const [selectedUser, setSelectedUser] = useState(null);
  const [featureFilter, setFeatureFilter] = useState('');
  const [detail, setDetail] = useState({ key: null, records: [], error: null });

  const [expandedSections, setExpandedSections] = useState({
    overview: true,
    users: true,
    budget: false,
    transaction: false
  });

  const queryKey = `${sortBy}|${startDate}|${endDate}|${refreshKey}`;
  const loading = result.key !== queryKey;

  useEffect(() => {
    let cancelled = false;
    const range = dateRange(startDate, endDate);

    Promise.all([
      apiRequest('/api/admin/ai-usage/stats', { token, params: range }),
      apiRequest('/api/admin/ai-usage/users', { token, params: { ...range, sort_by: sortBy, skip: 0, limit: USERS_PAGE_SIZE } }),
      apiRequest('/api/admin/ai-usage/stats/budgets', { token, params: range }),
      apiRequest('/api/admin/ai-usage/stats/transactions', { token, params: range }),
    ])
      .then(([stats, userUsage, budgetStats, transactionStats]) => {
        if (cancelled) return;
        setResult({
          key: queryKey,
          error: null,
          data: {
            stats: isFeatureStats(stats) ? stats : null,
            userUsage: Array.isArray(userUsage) ? userUsage : [],
            hasMore: Array.isArray(userUsage) && userUsage.length === USERS_PAGE_SIZE,
            exhausted: false,
            budgetStats: isFeatureStats(budgetStats) ? budgetStats : null,
            transactionStats: isFeatureStats(transactionStats) ? transactionStats : null,
          },
        });
      })
      .catch((err) => {
        if (cancelled) return;
        console.error('Error loading AI usage data:', err);
        setResult({ key: queryKey, data: null, error: errorMessage(err, 'Failed to load AI usage data') });
      });

    return () => { cancelled = true; };
  }, [token, sortBy, startDate, endDate, queryKey]);

  // A person's records, or a family book's own; the "No owner" row has none.
  const detailPath = selectedUser ? aiUsageDetailPath(selectedUser) : null;
  const detailKey = detailPath ? `${detailPath}|${featureFilter}` : null;
  const detailLoading = detailKey !== null && detail.key !== detailKey;

  useEffect(() => {
    if (!detailPath) return undefined;
    let cancelled = false;
    apiRequest(detailPath, {
      token,
      params: { feature_type: featureFilter, limit: 100 },
    })
      .then((records) => {
        if (!cancelled) setDetail({ key: detailKey, records: Array.isArray(records) ? records : [], error: null });
      })
      .catch((err) => {
        if (!cancelled) setDetail({ key: detailKey, records: [], error: errorMessage(err, 'Failed to load usage records') });
      });
    return () => { cancelled = true; };
  }, [token, detailPath, featureFilter, detailKey]);

  const refresh = () => setRefreshKey((k) => k + 1);

  // The next page of people only; the summary and budget panels are not asked again.
  const loadMore = async () => {
    const keyAtStart = queryKey;
    const loaded = result.data?.userUsage.length ?? 0;
    setLoadingMore(true);
    try {
      const page = await apiRequest('/api/admin/ai-usage/users', {
        token,
        params: { ...dateRange(startDate, endDate), sort_by: sortBy, skip: loaded, limit: USERS_PAGE_SIZE },
      });
      const rows = Array.isArray(page) ? page : [];
      setResult((prev) => {
        if (prev.key !== keyAtStart || !prev.data) return prev; // the query changed meanwhile: drop the stale page
        const seen = new Set(prev.data.userUsage.map(aiUsageRowKey));
        return {
          ...prev,
          data: {
            ...prev.data,
            userUsage: [...prev.data.userUsage, ...rows.filter((u) => !seen.has(aiUsageRowKey(u)))],
            hasMore: rows.length === USERS_PAGE_SIZE,
            exhausted: rows.length === 0,
          },
        };
      });
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to load more people'));
    } finally {
      setLoadingMore(false);
    }
  };

  const resetFilters = () => {
    // Batched into one render → the effect runs once with cleared filters.
    setStartDate('');
    setEndDate('');
    refresh();
  };

  const openUser = (user) => {
    setFeatureFilter('');
    setSelectedUser(user);
  };

  const toggleSection = (section) => {
    setExpandedSections(prev => ({ ...prev, [section]: !prev[section] }));
  };

  // Keep showing the last successful data while a reload is in flight.
  const data = result.data;
  const error = result.key === queryKey ? result.error : null;
  const stats = data?.stats;
  const userUsage = data?.userUsage ?? [];
  const userProviders = orderedProviders(stats?.cost_by_provider, ...userUsage.map((u) => u.cost_by_provider));
  const records = detail.key === detailKey ? detail.records : [];
  const detailError = detail.key === detailKey ? detail.error : null;

  if (loading && !data && !result.error) {
    return (
      <div aria-busy="true" aria-label="Loading AI usage" className="flex flex-col gap-4">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="AI"
        title="AI usage & costs"
        description="Monitor AI API usage and costs across all features"
        actions={loading ? <Spinner size={20} className="text-jade" /> : null}
      />
      <p className="m-0 -mt-4 text-[13px] text-muted">
        Costs are estimates from token counts and list prices (checked Nov 7, 2026); compare with your provider invoices.
      </p>

      {/* Date Range Filter */}
      <Card>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
          <TextField
            label="Start Date"
            type="date"
            value={startDate}
            max={endDate || undefined}
            onChange={(e) => setStartDate(e.target.value)}
          />
          <TextField
            label={<>End Date <span className="font-normal text-muted">(inclusive)</span></>}
            type="date"
            value={endDate}
            min={startDate || undefined}
            onChange={(e) => setEndDate(e.target.value)}
          />
          <div className="flex items-center gap-2">
            <Button variant="primary" icon={Search} onClick={refresh} className="flex-1">
              Filter
            </Button>
            <IconButton label="Clear dates and reload" icon={RefreshCw} onClick={resetFilters} />
          </div>
        </div>
      </Card>

      {error && <ErrorState title={error} onRetry={refresh} />}

      {data && (
        <>
          {/* Overall Stats */}
          <div className="flex flex-col gap-3">
            <SectionToggle title="Overall Statistics" expanded={expandedSections.overview} onToggle={() => toggleSection('overview')} />

            {expandedSections.overview && stats && (
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                {[
                  { label: 'Total Requests', value: fmtInt(stats.total_requests) },
                  { label: 'Total Tokens', value: fmtInt(stats.total_tokens) },
                  { label: 'Total Cost', value: fmtCost(stats.total_cost_usd) },
                  { label: 'Active Users', value: fmtInt(stats.total_users) },
                  ...orderedProviders(stats.cost_by_provider).map((p) => ({
                    label: `${providerLabel(p)} Cost`, value: fmtCost(costMap(stats.cost_by_provider)[p]),
                  })),
                  { label: 'Weekly Insights', value: fmtInt(stats.weekly_insights_requests) },
                  { label: 'Chat Requests', value: fmtInt(stats.chat_requests) }
                ].map((stat) => (
                  <StatCard key={stat.label} label={stat.label} value={stat.value} />
                ))}
              </div>
            )}
          </div>

          <FeatureStatsSection
            title="Budget Features Usage"
            data={data.budgetStats}
            expanded={expandedSections.budget}
            onToggle={() => toggleSection('budget')}
          />

          <FeatureStatsSection
            title="Transaction Extraction Usage"
            data={data.transactionStats}
            expanded={expandedSections.transaction}
            onToggle={() => toggleSection('transaction')}
          />

          {/* User Usage Table */}
          <div className="flex flex-col gap-3">
            <SectionToggle title="User AI Usage" expanded={expandedSections.users} onToggle={() => toggleSection('users')} />

            {expandedSections.users && (
              <>
                <Card>
                  <SelectField
                    aria-label="Sort users by"
                    value={sortBy}
                    onChange={(e) => setSortBy(e.target.value)}
                    className="md:max-w-xs"
                  >
                    <option value="total_cost">Sort by Total Cost</option>
                    <option value="total_tokens">Sort by Total Tokens</option>
                    <option value="total_requests">Sort by Total Requests</option>
                  </SelectField>
                </Card>

                <Card padded={false}>
                  {/* min-width grows with the provider columns; the wrapper scrolls sideways instead of the page */}
                  <DataTable minWidth={1000 + userProviders.length * 100}>
                    <thead>
                      <tr>
                        {['User', 'Requests', 'Tokens (In/Out)', 'Total Cost', ...userProviders.map(providerLabel), 'Chat', 'Insights', 'Actions'].map((header, i, all) => (
                          <th key={i} className={i === all.length - 1 ? 'text-center' : undefined}>
                            {header}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {userUsage.map((user) => (
                        <tr key={aiUsageRowKey(user)}>
                          <td>
                            <div className="flex items-center gap-3">
                              <Avatar name={user.user_name} />
                              <div className="min-w-0">
                                <div className="text-sm font-bold text-ink">{user.user_name}</div>
                                <div className="text-xs text-muted break-all">{user.user_email}</div>
                              </div>
                            </div>
                          </td>
                          <td>{fmtInt(user.total_requests)}</td>
                          <td>
                            <div className="text-sm text-body">{fmtInt(user.total_input_tokens)}</div>
                            <div className="text-xs text-muted">{fmtInt(user.total_output_tokens)}</div>
                          </td>
                          <td>
                            <div className="text-sm font-bold text-jade">{fmtCost(user.total_cost_usd)}</div>
                          </td>
                          {userProviders.map((p) => (
                            <td key={p} className={cx('font-semibold', providerText(p))}>{fmtCost(costMap(user.cost_by_provider)[p])}</td>
                          ))}
                          <td>{fmtInt(user.chat_requests_count)}</td>
                          <td>
                            <div className="text-sm text-body">{fmtInt(user.weekly_insights_count)}W</div>
                            <div className="text-xs text-muted">{fmtInt(user.monthly_insights_count)}M</div>
                          </td>
                          <td className="text-center">
                            {aiUsageDetailPath(user) ? (
                              <Button size="sm" icon={Eye} onClick={() => openUser(user)}>
                                Detail
                              </Button>
                            ) : (
                              <span className="text-xs text-muted" title="The family was deleted; its records have no book any more">—</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </DataTable>
                  {userUsage.length === 0 && <div className="p-12 text-center text-muted">No AI usage in this period</div>}
                  {data.hasMore && (
                    <div className="p-4 border-t border-line-soft flex justify-center">
                      <Button onClick={loadMore} busy={loadingMore}>
                        Load more
                      </Button>
                    </div>
                  )}
                  {data.exhausted && !data.hasMore && (
                    <div className="p-4 border-t border-line-soft text-center text-sm text-muted">No more.</div>
                  )}
                </Card>
              </>
            )}
          </div>
        </>
      )}

      {/* User Detail Modal */}
      {selectedUser && (
        <Modal title={selectedUser.user_name} onClose={() => setSelectedUser(null)} size="lg">
          <div className="flex items-center gap-3 -mt-2">
            <Avatar name={selectedUser.user_name} large />
            <div className="text-sm text-muted min-w-0 break-all">{selectedUser.user_email}</div>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {[
              { label: 'Total Requests', value: fmtInt(selectedUser.total_requests) },
              { label: 'Total Tokens', value: fmtInt(selectedUser.total_tokens) },
              { label: 'Total Cost', value: fmtCost(selectedUser.total_cost_usd) },
              { label: 'Chat Requests', value: fmtInt(selectedUser.chat_requests_count) }
            ].map((stat) => (
              <div key={stat.label} className="p-3 bg-page border border-line-soft rounded-xl min-w-0">
                <div className="text-xs text-muted mb-1">{stat.label}</div>
                <div className="text-lg font-extrabold text-ink tabular-nums break-words">{stat.value}</div>
              </div>
            ))}
          </div>

          <SelectField
            aria-label="Feature"
            value={featureFilter}
            onChange={(e) => setFeatureFilter(e.target.value)}
          >
            <option value="">All Features</option>
            <option value="chat">Chat</option>
            <option value="weekly_insight">Weekly Insights</option>
            <option value="monthly_insight">Monthly Insights</option>
            <option value="translation">Translation</option>
            <option value="custom_insight">Custom Insights</option>
            <option value="budget_suggestion">Budget Suggestion</option>
            <option value="budget_auto_create">Budget Auto Create</option>
            <option value="transaction_text_extraction">Text Extraction</option>
            <option value="transaction_image_extraction">Image Extraction</option>
            <option value="transaction_audio_transcription">Audio Transcription</option>
          </SelectField>

          <div className="flex flex-col gap-3 max-h-96 overflow-y-auto">
            {detailLoading ? (
              <div className="p-12 flex items-center justify-center">
                <Spinner size={24} className="text-jade" />
              </div>
            ) : detailError ? (
              <div role="alert" className="p-8 text-center text-red text-sm">{detailError}</div>
            ) : records.length === 0 ? (
              <EmptyState title="No usage records found" />
            ) : records.map((record) => (
              <div key={record.id} className="p-4 bg-page border border-line-soft rounded-xl">
                <div className="flex flex-wrap justify-between items-start gap-2 mb-3">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-ink capitalize mb-1">
                      {String(record.feature_type ?? '').replace(/_/g, ' ')}
                    </div>
                    <div className="text-xs text-muted break-words">
                      {providerLabel(record.provider ?? '')} · {record.model_name}
                      {record.served_differs && record.served_model ? ` (answered by ${record.served_model})` : ''}
                      {record.fallback_from ? ` (backup for ${providerLabel(record.fallback_from)})` : ''}
                    </div>
                    {(record.outcome === 'rejected' || record.outcome === 'cancelled' || record.cost_estimated) && (
                      <div className="flex flex-wrap gap-1.5 mt-1.5">
                        {record.outcome === 'rejected' && <UsageTag title="Billed, but the answer was unusable, so the next provider was asked">rejected</UsageTag>}
                        {record.outcome === 'cancelled' && <UsageTag title="The answer stopped early after text was sent">cancelled</UsageTag>}
                        {record.cost_estimated && <UsageTag title="Tokens or audio length were estimated, not reported by the provider">estimated</UsageTag>}
                      </div>
                    )}
                  </div>
                  <div className="text-xs text-muted">
                    {record.created_at ? new Date(record.created_at).toLocaleString() : ''}
                  </div>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div>
                    <div className="text-xs text-muted">Input Tokens</div>
                    <div className="text-sm font-bold text-ink tabular-nums">{fmtInt(record.input_tokens)}</div>
                  </div>
                  <div>
                    <div className="text-xs text-muted">Output Tokens</div>
                    <div className="text-sm font-bold text-ink tabular-nums">{fmtInt(record.output_tokens)}</div>
                  </div>
                  <div>
                    <div className="text-xs text-muted">Total Tokens</div>
                    <div className="text-sm font-bold text-body tabular-nums">{fmtInt(record.total_tokens)}</div>
                  </div>
                  <div>
                    <div className="text-xs text-muted">Cost</div>
                    <div className="text-sm font-bold text-jade tabular-nums">{fmtCost(record.estimated_cost_usd, 6)}</div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </Modal>
      )}
    </div>
  );
};

export default AIUsageStats;
