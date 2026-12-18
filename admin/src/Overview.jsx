import {
  Users, Activity, TrendingUp, Crown, Zap, RefreshCw, DollarSign, Target, ArrowUpCircle,
} from 'lucide-react';
import Trends from './Trends';

const fmtNum = (v) => (Number(v) || 0).toLocaleString();

// The Overview tab: today's numbers and the trend charts. The Dashboard loads `stats` and `systemStats`.
export default function Overview({ token, stats, systemStats, loading, adminName }) {
  if (loading && !(stats && systemStats)) {
    return <div className="p-20 flex items-center justify-center"><RefreshCw size={32} className="animate-spin text-blue-500" /></div>;
  }
  if (!(stats && systemStats)) return null;
  return (
    <div className="animate-slideIn">
      <div className="mb-8 mt-2 md:mt-0">
        <h1 className="text-3xl md:text-4xl font-bold mb-2 bg-gradient-to-br from-slate-100 to-slate-400 bg-clip-text text-transparent">Dashboard Overview</h1>
        <p className="text-slate-400 font-medium text-sm md:text-base">Welcome back, {adminName}. Here's what's happening today.</p>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 md:gap-6 mb-8 md:mb-10">
        {[
          { label: 'Total Users', value: stats.total_users, icon: Users, color: 'text-blue-500', bg: 'bg-blue-500/10' },
          { label: 'Free Users', value: stats.free_users, icon: Users, color: 'text-emerald-500', bg: 'bg-emerald-500/10' },
          { label: 'Plus Users', value: stats.plus_users, icon: Crown, color: 'text-amber-500', bg: 'bg-amber-500/10' },
          { label: 'Pro Users', value: stats.pro_users, icon: Crown, color: 'text-violet-400', bg: 'bg-violet-500/10' },
          { label: 'Paid Users (Plus + Pro)', value: stats.paid_users, icon: Crown, color: 'text-orange-400', bg: 'bg-orange-500/10' },
          { label: 'Active (7 days)', value: stats.active_users_last_7_days, icon: Activity, color: 'text-violet-500', bg: 'bg-violet-500/10' },
          { label: 'New Users (30d)', value: stats.new_users_last_30_days, icon: TrendingUp, color: 'text-pink-500', bg: 'bg-pink-500/10' },
          { label: 'Total Transactions', value: stats.total_transactions, icon: DollarSign, color: 'text-cyan-500', bg: 'bg-cyan-500/10' },
          { label: 'Total Goals', value: stats.total_goals, icon: Target, color: 'text-orange-500', bg: 'bg-orange-500/10' },
          { label: 'Active Today', value: systemStats.active_users_today, icon: Zap, color: 'text-yellow-500', bg: 'bg-yellow-500/10' },
          { label: 'Pending Upgrade Requests', value: systemStats.pending_upgrade_requests, icon: ArrowUpCircle, color: 'text-amber-400', bg: 'bg-amber-500/10' },
        ].map((stat, index) => (
          <div key={stat.label} className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 p-5 md:p-7 rounded-2xl border border-white/5 shadow-xl hover:-translate-y-1 hover:shadow-2xl transition-all duration-300 animate-slideIn" style={{ animationDelay: `${index * 100}ms` }}>
            <div className="flex justify-between items-start mb-4 md:mb-5">
              <div className={`w-12 h-12 md:w-14 md:h-14 ${stat.bg} rounded-2xl flex items-center justify-center`}>
                <stat.icon size={24} className={`md:w-7 md:h-7 ${stat.color}`} strokeWidth={2} />
              </div>
            </div>
            <div className="text-3xl md:text-4xl font-bold text-slate-100 mb-2">{fmtNum(stat.value)}</div>
            <div className="text-sm text-slate-400 font-medium">{stat.label}</div>
          </div>
        ))}
      </div>
      <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 p-6 md:p-8 rounded-2xl border border-white/5">
        <h2 className="text-xl md:text-2xl font-bold mb-6 text-slate-100">Recent Activity</h2>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-6">
          {[
            { label: 'New Today', value: systemStats.new_users_today, color: 'text-blue-500' },
            { label: 'New This Week', value: systemStats.new_users_this_week, color: 'text-violet-500' },
            { label: 'New This Month', value: systemStats.new_users_this_month, color: 'text-pink-500' },
            { label: 'Active This Week', value: systemStats.active_users_this_week, color: 'text-emerald-500' },
          ].map((item) => (
            <div key={item.label}>
              <div className="text-xs md:text-sm text-slate-400 mb-2">{item.label}</div>
              <div className={`text-2xl md:text-3xl font-bold ${item.color}`}>{fmtNum(item.value)}</div>
            </div>
          ))}
        </div>
      </div>
      <Trends token={token} />
    </div>
  );
}
