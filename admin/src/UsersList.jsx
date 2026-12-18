import { Search, Crown, Eye, RefreshCw } from 'lucide-react';
import { PLAN_BADGE, planLabel } from './planLabels';

const fmtNum = (v) => (Number(v) || 0).toLocaleString();
const fmtUsd = (v) => `$${(Number(v) || 0).toFixed(4)}`;

// The Users tab. The Dashboard owns the data, the draft inputs and the applied filters (its loader keys on them);
// this component only draws them and reports changes.
export default function UsersList({
  writable, loading, tabError, users, hasMore, loadingMore, onLoadMore,
  searchQuery, onSearchQuery, subscriptionFilter, onSubscriptionFilter,
  sortDraft, onSortDraft, statusDraft, onStatusDraft,
  onSearch, onReset, onOpenUser,
}) {
  return (
    <div className="animate-slideIn">
      <div className="mb-6 md:mb-8 mt-2 md:mt-0">
        <h1 className="text-3xl md:text-4xl font-bold mb-2 bg-gradient-to-br from-slate-100 to-slate-400 bg-clip-text text-transparent">User Management</h1>
        <p className="text-slate-400 font-medium text-sm md:text-base">
          {writable ? 'Manage user accounts and subscriptions' : 'View user accounts and subscriptions (read-only)'}
        </p>
      </div>
      <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 p-4 md:p-6 rounded-2xl border border-white/5 mb-6 flex flex-col md:flex-row gap-4">
        <div className="flex-1">
          <input type="text" placeholder="Search by name or email..." value={searchQuery}
            onChange={(e) => onSearchQuery(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') onSearch(); }}
            className="w-full px-4 py-3.5 bg-slate-900/50 border border-slate-600/20 rounded-xl text-slate-100 text-[15px] outline-none focus:border-blue-500/50" />
        </div>
        <div className="flex gap-4">
          <select value={subscriptionFilter} onChange={(e) => onSubscriptionFilter(e.target.value)}
            className="flex-1 md:flex-none px-4 py-3.5 bg-slate-900/50 border border-slate-600/20 rounded-xl text-slate-100 text-[15px] outline-none cursor-pointer focus:border-blue-500/50">
            <option value="">All Subscriptions</option>
            <option value="free">Free</option>
            <option value="plus">Plus</option>
            <option value="pro">Pro</option>
          </select>
          <select value={sortDraft} onChange={(e) => onSortDraft(e.target.value)} aria-label="Sort"
            className="flex-1 md:flex-none px-4 py-3.5 bg-slate-900/50 border border-slate-600/20 rounded-xl text-slate-100 text-[15px] outline-none cursor-pointer focus:border-blue-500/50">
            <option value="newest">Newest joined</option>
            <option value="oldest">Oldest joined</option>
            <option value="last_active">Last active</option>
            <option value="ai_cost">AI cost this month</option>
          </select>
          <select value={statusDraft} onChange={(e) => onStatusDraft(e.target.value)} aria-label="Suspended filter"
            className="flex-1 md:flex-none px-4 py-3.5 bg-slate-900/50 border border-slate-600/20 rounded-xl text-slate-100 text-[15px] outline-none cursor-pointer focus:border-blue-500/50">
            <option value="">All accounts</option>
            <option value="active">Not suspended</option>
            <option value="suspended">Suspended</option>
          </select>
          <button onClick={onSearch} className="px-6 py-3.5 bg-gradient-to-br from-blue-500 to-violet-500 rounded-xl text-white text-[15px] font-semibold flex items-center gap-2 hover:-translate-y-0.5 transition-transform">
            <Search size={18} /><span className="hidden md:inline">Search</span>
          </button>
          <button onClick={onReset} title="Clear filters and reload"
            className="px-4 py-3.5 bg-slate-500/20 border border-slate-400/20 rounded-xl text-slate-400 text-[15px] font-semibold flex items-center gap-2 hover:bg-slate-500/30 transition-colors">
            <RefreshCw size={18} className={loading ? 'animate-spin' : ''} />
          </button>
        </div>
      </div>
      <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 rounded-2xl border border-white/5 overflow-hidden">
        {loading ? (
          <div className="p-16 flex items-center justify-center"><RefreshCw size={28} className="animate-spin text-blue-500" /></div>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse min-w-[1100px]">
                <thead>
                  <tr className="bg-slate-900/50 border-b border-white/5">
                    {['User', 'Subscription', 'Activity', 'Last active', 'Language', 'AI cost (this month, UTC)', 'Joined', 'Actions'].map((header, i) => (
                      <th key={header} className={`px-6 py-4 text-left text-slate-400 text-xs font-semibold tracking-wider uppercase ${i === 7 ? 'text-center' : ''}`}>{header}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {users.map((user, index) => (
                    <tr key={user.id} className="border-b border-white/5 hover:bg-slate-800/50 transition-all duration-200 animate-slideIn" style={{ animationDelay: `${Math.min(index, 20) * 50}ms` }}>
                      <td className="px-6 py-5">
                        <div className="flex items-center gap-3">
                          <div className="w-11 h-11 bg-gradient-to-br from-blue-500 to-violet-500 rounded-xl flex items-center justify-center text-white font-bold shadow-md">{(user.name || '?').charAt(0).toUpperCase()}</div>
                          <div>
                            <div className="text-[15px] font-semibold text-slate-100 mb-1">
                              {user.name}
                              {user.suspended && <span className="ml-2 px-2 py-0.5 rounded-full border text-[11px] font-semibold bg-red-500/15 border-red-500/30 text-red-300">Suspended</span>}
                            </div>
                            <div className="text-xs text-slate-400">{user.email}</div>
                          </div>
                        </div>
                      </td>
                      <td className="px-6 py-5">
                        {/* The plan the user has now: an expired Plus reads Free (the stored plan is only rewritten by the hourly expiry job). */}
                        <div className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[13px] font-semibold border ${PLAN_BADGE[user.effective_plan ?? user.subscription_type] ?? PLAN_BADGE.free}`}>
                          {(user.effective_plan ?? user.subscription_type) !== 'free' && <Crown size={14} />}
                          {String(user.effective_plan ?? user.subscription_type ?? 'free').toUpperCase()}
                        </div>
                        {user.effective_plan === 'free' && user.subscription_type !== 'free' && (
                          <div className="text-[11px] text-slate-500 mt-1">{planLabel(user.subscription_type)} expired</div>
                        )}
                      </td>
                      <td className="px-6 py-5">
                        <div className="text-sm text-slate-300 mb-1">{fmtNum(user.total_transactions)} transactions</div>
                        <div className="text-xs text-slate-500">{fmtNum(user.total_goals)} goals</div>
                        <div className="text-xs text-slate-500">{fmtNum(user.device_count)} {user.device_count === 1 ? 'device' : 'devices'}</div>
                      </td>
                      <td className="px-6 py-5 text-sm text-slate-400">
                        {user.last_active ? new Date(user.last_active).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : 'Never'}
                      </td>
                      <td className="px-6 py-5 text-sm text-slate-400">{user.language ? String(user.language).toUpperCase() : ''}</td>
                      <td className="px-6 py-5 text-sm text-slate-300">{fmtUsd(user.ai_cost_month)}</td>
                      <td className="px-6 py-5 text-sm text-slate-400">
                        {user.created_at ? new Date(user.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : ''}
                      </td>
                      <td className="px-6 py-5 text-center">
                        <button onClick={() => onOpenUser(user)} className="inline-flex items-center gap-1.5 px-4 py-2 bg-blue-500/15 border border-blue-500/30 rounded-lg text-blue-400 text-[13px] font-semibold hover:bg-blue-500/25 transition-colors">
                          <Eye size={14} /> View
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {users.length === 0 && !tabError && <div className="p-16 text-center text-slate-400">No users found</div>}
            {hasMore && (
              <div className="p-4 border-t border-white/5 flex justify-center">
                <button onClick={onLoadMore} disabled={loadingMore}
                  className="px-5 py-2.5 bg-slate-700/50 border border-white/10 rounded-xl text-slate-300 text-sm font-semibold hover:bg-slate-700 transition-colors flex items-center gap-2 disabled:opacity-50">
                  {loadingMore && <RefreshCw size={14} className="animate-spin" />}
                  Load more ({users.length} shown)
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
