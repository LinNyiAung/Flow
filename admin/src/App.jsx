import { useState, useEffect, useCallback, useMemo } from 'react';
import {
  Users, Activity, Search, TrendingUp, AlertCircle, Crown, Zap, Eye, RefreshCw,
  DollarSign, Target, CheckCircle, Clock, ArrowUpCircle,
} from 'lucide-react';
import AIUsageStats from './AIUsageStats';
import AISettings from './AISettings';
import PlansSettings from './PlansSettings';
import AppControl from './AppControl';
import Texts from './Texts';
import Categories from './Categories';
import KoToePwar from './KoToePwar';
import Tunables from './Tunables';
import Trends from './Trends';
import Money from './Money';
import UpgradeRequests from './UpgradeRequests';
import AdminLogs from './AdminLogs';
import FeedbackManagement from './FeedbackManagement';
import UserDetail from './UserDetail';
import AppVersions from './AppVersions';
import Admins from './Admins';
import ForgotPassword from './ForgotPassword';
import Broadcast from './Broadcast';
import ProfileSettings from './ProfileSettings';
import ErrorBoundary from './ErrorBoundary';
import { ConfirmProvider, NoticeProvider, useNotify } from './ui';
import {
  apiRequest, errorMessage, onUnauthorized, loadStoredSession, storeSession, clearSession,
  canWrite, isSuperAdmin,
} from './api';
import { PLAN_BADGE, planLabel } from './planLabels';
import { Button, ErrorState, TextField } from './kit';
import { navFor, allPages } from './nav';
import { shortcutLabel } from './search';
import { useTheme } from './theme';
import { AuthPage } from './shell/AuthPage';
import { BrandMark } from './shell/BrandMark';
import { Sidebar } from './shell/Sidebar';
import { PhoneTopBar, PhoneMenu } from './shell/PhoneTopBar';
import { SearchPalette } from './shell/SearchPalette';

const enc = encodeURIComponent;
const USERS_PAGE_SIZE = 50;
const fmtNum = (v) => (Number(v) || 0).toLocaleString();
const SHORTCUT = shortcutLabel(typeof navigator === 'undefined' ? '' : navigator.platform);

// ─── API Service ──────────────────────────────────────────────────────────────
const api = {
  login: (email, password) =>
    apiRequest('/api/admin/login', { method: 'POST', body: { email, password }, auth: false }),
  getMe: (token) => apiRequest('/api/admin/me', { token }),
  getUsers: (token, params = {}) => apiRequest('/api/admin/users', { token, params }),
  getUser: (token, userId) => apiRequest(`/api/admin/users/${enc(userId)}`, { token }),
  getUserStats: (token) => apiRequest('/api/admin/stats/users', { token }),
  getSystemStats: (token) => apiRequest('/api/admin/stats/system', { token }),
};


const fmtUsd = (v) => `$${(Number(v) || 0).toFixed(4)}`;

// ─── Login Page ───────────────────────────────────────────────────────────────
const LoginPage = ({ onLogin, notice }) => {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [forgot, setForgot] = useState(false);
  const [resetNotice, setResetNotice] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    try {
      const data = await api.login(email, password);
      onLogin(data.access_token, data.admin);
    } catch (err) {
      // Shows the server's message, e.g. "Incorrect email or password" or a lockout notice (429).
      setError(errorMessage(err, 'Invalid credentials. Please try again.'));
    } finally {
      setLoading(false);
    }
  };

  if (forgot) {
    return (
      <ForgotPassword
        initialEmail={email}
        onDone={(e, message) => { setEmail(e); setPassword(''); setError(''); setResetNotice(message); setForgot(false); }}
        onBack={(e) => { setEmail(e); setForgot(false); }}
      />
    );
  }

  return (
    <AuthPage>
      <div className="flex flex-col items-center gap-3 text-center">
        <BrandMark size={56} />
        <h1 className="m-0 text-2xl font-extrabold tracking-tight text-ink">Toe Pwar Admin</h1>
        <p className="m-0 text-sm text-muted">Sign in to manage the app.</p>
      </div>

      {resetNotice && !error ? (
        <div role="status" className="flex items-start gap-2.5 px-3.5 py-3 rounded-xl bg-jade-container text-jade text-[13px] font-medium leading-normal">
          <CheckCircle size={17} aria-hidden="true" className="flex-shrink-0 mt-px" />
          <div className="min-w-0 break-words">{resetNotice}</div>
        </div>
      ) : notice && !error && (
        <div role="status" className="flex items-start gap-2.5 px-3.5 py-3 rounded-xl bg-gold-container text-gold text-[13px] font-medium leading-normal">
          <Clock size={17} aria-hidden="true" className="flex-shrink-0 mt-px" />
          <div className="min-w-0 break-words">{notice}</div>
        </div>
      )}

      {error && (
        <div role="alert" className="flex items-start gap-2.5 px-3.5 py-3 rounded-xl bg-red-container text-red-deep text-[13px] font-medium leading-normal">
          <AlertCircle size={17} aria-hidden="true" className="flex-shrink-0 mt-px text-red" />
          <div className="min-w-0 break-words">{error}</div>
        </div>
      )}

      <form onSubmit={handleSubmit} className="flex flex-col gap-4 m-0">
        <TextField label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" />
        <TextField label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" />
        <button type="button" onClick={() => { setError(''); setResetNotice(''); setForgot(true); }}
          className="self-end -mt-2 bg-transparent border-0 p-0 text-[13px] font-bold text-jade hover:text-jade-deep cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-jade">
          Forgot password?
        </button>
        <Button type="submit" variant="primary" busy={loading} className="w-full !h-12 text-[15px] !font-bold">
          {loading ? 'Signing in...' : 'Sign in'}
        </Button>
      </form>
    </AuthPage>
  );
};


// ─── Dashboard ────────────────────────────────────────────────────────────────
// Tabs whose data is loaded by the Dashboard itself (others load their own).
const DASHBOARD_DATA_TABS = ['overview', 'users'];

const Dashboard = ({ token, admin, onLogout, onUpdateAdmin, onTokenRotated, themeChoice, onThemeChange }) => {
  const [activeTab, setActiveTab] = useState('overview');
  const [refreshKey, setRefreshKey] = useState(0);
  const [badgeKey, setBadgeKey] = useState(0);   // bumps the sidebar count only, so a list keeps its loaded pages
  const [tabStatus, setTabStatus] = useState({ key: null, error: null });
  const [stats, setStats] = useState(null);
  const [systemStats, setSystemStats] = useState(null);
  const [usersState, setUsersState] = useState({ key: null, items: [], hasMore: false });
  const [loadingMoreUsers, setLoadingMoreUsers] = useState(false);
  // Draft inputs vs. filters actually applied to the users query.
  const [searchQuery, setSearchQuery] = useState('');
  const [subscriptionFilter, setSubscriptionFilter] = useState('');
  const [sortDraft, setSortDraft] = useState('newest');
  const [statusDraft, setStatusDraft] = useState('');
  const [userFilters, setUserFilters] = useState({ search: '', subscription_type: '', sort: 'newest', status: '' });
  const [selectedUser, setSelectedUser] = useState(null);
  const [menuOpen, setMenuOpen] = useState(false);       // the phone menu
  const [searchOpen, setSearchOpen] = useState(false);    // Ctrl K search
  const notify = useNotify();
  const [pendingRequests, setPendingRequests] = useState(0);  // count shown on the Upgrade Requests sidebar item

  const isSuper = isSuperAdmin(admin.role);
  const writable = canWrite(admin.role);

  const loadKey = `${activeTab}|${userFilters.search}|${userFilters.subscription_type}|${userFilters.sort}|${userFilters.status}|${refreshKey}`;
  const tabLoadsData = DASHBOARD_DATA_TABS.includes(activeTab);
  const loading = tabLoadsData && tabStatus.key !== loadKey;
  const tabError = tabLoadsData && tabStatus.key === loadKey ? tabStatus.error : null;

  // Single loader keyed on tab + applied filters + refresh counter.
  // Stale (out-of-order) responses are dropped via `cancelled`.
  useEffect(() => {
    if (!DASHBOARD_DATA_TABS.includes(activeTab)) return undefined;
    let cancelled = false;
    const key = loadKey;

    const run = async () => {
      switch (activeTab) {
        case 'overview': {
          const [userStats, sysStats] = await Promise.all([api.getUserStats(token), api.getSystemStats(token)]);
          return () => { setStats(userStats); setSystemStats(sysStats); };
        }
        case 'users': {
          const data = await api.getUsers(token, {
            search: userFilters.search,
            subscription_type: userFilters.subscription_type,
            sort: userFilters.sort,
            status: userFilters.status,
            skip: 0,
            limit: USERS_PAGE_SIZE,
          });
          const items = Array.isArray(data) ? data : [];
          return () => setUsersState({ key, items, hasMore: items.length === USERS_PAGE_SIZE });
        }
        default:
          return null;
      }
    };

    run()
      .then((apply) => {
        if (cancelled) return;
        if (apply) apply();
        setTabStatus({ key, error: null });
      })
      .catch((error) => {
        if (cancelled) return;
        console.error('Error loading data:', error);
        setTabStatus({ key, error: errorMessage(error, 'Failed to load data') });
      });

    return () => { cancelled = true; };
  }, [token, activeTab, userFilters.search, userFilters.subscription_type, userFilters.sort, userFilters.status, isSuper, loadKey]);

  const reload = () => setRefreshKey((k) => k + 1);

  // Pending upgrade requests (sidebar badge): the system stat is the count. Re-read when changing tab and after
  // anything that reloads the data (a plan change answers a request by itself). A failure keeps the last count on purpose: the badge is only a hint, so it never raises an error.
  useEffect(() => {
    let cancelled = false;
    api.getSystemStats(token)
      .then((data) => {
        if (!cancelled && Number.isFinite(data?.pending_upgrade_requests)) setPendingRequests(data.pending_upgrade_requests);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [token, activeTab, refreshKey, badgeKey]);

  const handleSearch = () => {
    setUserFilters({ search: searchQuery.trim(), subscription_type: subscriptionFilter, sort: sortDraft, status: statusDraft });
    reload(); // also re-fetch when the filters didn't change
  };

  const handleResetUsers = () => {
    // All updates batch into one render → exactly one fetch with cleared filters.
    setSearchQuery('');
    setSubscriptionFilter('');
    setSortDraft('newest');
    setStatusDraft('');
    setUserFilters({ search: '', subscription_type: '', sort: 'newest', status: '' });
    reload();
  };

  const loadMoreUsers = async () => {
    const keyAtStart = usersState.key;
    setLoadingMoreUsers(true);
    try {
      const data = await api.getUsers(token, {
        search: userFilters.search,
        subscription_type: userFilters.subscription_type,
        sort: userFilters.sort,
        status: userFilters.status,
        skip: usersState.items.length,
        limit: USERS_PAGE_SIZE,
      });
      const items = Array.isArray(data) ? data : [];
      setUsersState((prev) => {
        if (prev.key !== keyAtStart) return prev; // filters changed meanwhile
        const seen = new Set(prev.items.map((u) => u.id));
        return { ...prev, items: [...prev.items, ...items.filter((u) => !seen.has(u.id))], hasMore: items.length === USERS_PAGE_SIZE };
      });
    } catch (error) {
      notify('error', errorMessage(error, 'Failed to load more users'));
    } finally {
      setLoadingMoreUsers(false);
    }
  };

  const handleNavClick = (tabId) => { setActiveTab(tabId); setMenuOpen(false); };
  const closeMenu = useCallback(() => setMenuOpen(false), []);
  const closeSearch = useCallback(() => setSearchOpen(false), []);

  // Ctrl K (⌘ K on a Mac) opens or closes the search from anywhere.
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && String(e.key).toLowerCase() === 'k') {
        e.preventDefault();
        setSearchOpen((open) => !open);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const showUser = (user) => setSelectedUser(user);

  // The list row has no detail fields (devices, budgets...): show it at once, then fill in the detail.
  const openUser = async (user) => {
    showUser(user);
    try {
      const detail = await api.getUser(token, user.id);
      setSelectedUser((cur) => (cur && cur.id === user.id ? { ...cur, ...detail } : cur));
    } catch (error) { notify('error', errorMessage(error, 'Failed to load this person')); } // the row stays shown
  };

  // After a person action: re-read the detail for the open modal and refresh that person's list row.
  // Rejects when the reload fails: UserActions tells the admin to close and reopen the person.
  const refreshUser = async (userId) => {
    const detail = await api.getUser(token, userId);
    const merged = { ...detail, suspended: !!detail.suspension };
    setSelectedUser((cur) => (cur && cur.id === userId ? { ...cur, ...merged } : cur));
    setUsersState((prev) => ({ ...prev, items: prev.items.map((u) => (u.id === userId ? { ...u, ...merged } : u)) }));
  };

  // Open a user's detail panel from elsewhere (the upgrade requests list) by id.
  const openUserById = async (userId) => {
    try { showUser(await api.getUser(token, userId)); }
    catch (error) { notify('error', errorMessage(error, 'Failed to load the user')); }
  };

  const groups = useMemo(() => navFor(admin.role), [admin.role]);
  const pages = useMemo(() => allPages(admin.role), [admin.role]);
  const pageTitle = pages.find((p) => p.id === activeTab)?.label ?? '';
  const badges = { 'upgrade-requests': pendingRequests };

  const users = usersState.items;
  const usersLoading = activeTab === 'users' && loading;
  const adminName = admin.name || admin.email || 'Admin';

  const navProps = {
    groups, activeId: activeTab, badges, admin, themeChoice, onThemeChange,
    onNavigate: handleNavClick, onOpenSearch: () => setSearchOpen(true), shortcut: SHORTCUT,
    onSignOut: () => onLogout(),
  };

  return (
    <div className="min-h-screen bg-page font-sans text-ink">

      <PhoneTopBar title={pageTitle} onOpenMenu={() => setMenuOpen(true)} onOpenSearch={() => setSearchOpen(true)} />
      <PhoneMenu open={menuOpen} onClose={closeMenu} {...navProps} />
      <Sidebar {...navProps} />
      <SearchPalette open={searchOpen} token={token} pages={pages} onClose={closeSearch} onOpenPage={handleNavClick} onOpenUser={openUser} />

      {/* Main Content */}
      <div className="md:ml-[248px] min-w-0 px-4 py-4 md:px-10 md:py-8">
        <div className="max-w-[1240px]">
        <ErrorBoundary resetKey={activeTab} onGoHome={() => setActiveTab('overview')}>

        {tabError && (
          <div className="mb-6"><ErrorState title={tabError} onRetry={reload} /></div>
        )}

        {/* Overview Tab */}
        {activeTab === 'overview' && loading && !(stats && systemStats) && (
          <div className="p-20 flex items-center justify-center"><RefreshCw size={32} className="animate-spin text-blue-500" /></div>
        )}
        {activeTab === 'overview' && stats && systemStats && (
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
        )}

        {/* App Versions Tab */}
        {activeTab === 'app-versions' && (
          <AppVersions token={token} adminRole={admin.role} />
        )}

        {/* AI Usage Tab */}
        {activeTab === 'ai-usage' && <AIUsageStats token={token} />}

        {/* AI Providers Tab */}
        {activeTab === 'ai' && <AISettings token={token} adminRole={admin.role} />}

        {/* Plans Tab */}
        {activeTab === 'plans' && <PlansSettings token={token} adminRole={admin.role} />}
        {activeTab === 'app-control' && <AppControl token={token} adminRole={admin.role} />}
        {activeTab === 'texts' && <Texts token={token} adminRole={admin.role} />}
        {activeTab === 'categories' && <Categories token={token} adminRole={admin.role} />}
        {activeTab === 'ko-toe-pwar' && <KoToePwar token={token} adminRole={admin.role} />}
        {activeTab === 'numbers' && <Tunables token={token} adminRole={admin.role} />}

        {/* Upgrade Requests Tab */}
        {activeTab === 'upgrade-requests' && (
          <UpgradeRequests token={token} adminRole={admin.role} onOpenUser={openUserById} onChanged={() => setBadgeKey((k) => k + 1)} refreshSignal={refreshKey} />
        )}

        {/* Feedback Tab */}
        {activeTab === 'feedback' && <FeedbackManagement token={token} adminRole={admin.role} />}

        {/* Users Tab */}
        {activeTab === 'users' && (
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
                  onChange={(e) => setSearchQuery(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') handleSearch(); }}
                  className="w-full px-4 py-3.5 bg-slate-900/50 border border-slate-600/20 rounded-xl text-slate-100 text-[15px] outline-none focus:border-blue-500/50" />
              </div>
              <div className="flex gap-4">
                <select value={subscriptionFilter} onChange={(e) => setSubscriptionFilter(e.target.value)}
                  className="flex-1 md:flex-none px-4 py-3.5 bg-slate-900/50 border border-slate-600/20 rounded-xl text-slate-100 text-[15px] outline-none cursor-pointer focus:border-blue-500/50">
                  <option value="">All Subscriptions</option>
                  <option value="free">Free</option>
                  <option value="plus">Plus</option>
                  <option value="pro">Pro</option>
                </select>
                <select value={sortDraft} onChange={(e) => setSortDraft(e.target.value)} aria-label="Sort"
                  className="flex-1 md:flex-none px-4 py-3.5 bg-slate-900/50 border border-slate-600/20 rounded-xl text-slate-100 text-[15px] outline-none cursor-pointer focus:border-blue-500/50">
                  <option value="newest">Newest joined</option>
                  <option value="oldest">Oldest joined</option>
                  <option value="last_active">Last active</option>
                  <option value="ai_cost">AI cost this month</option>
                </select>
                <select value={statusDraft} onChange={(e) => setStatusDraft(e.target.value)} aria-label="Suspended filter"
                  className="flex-1 md:flex-none px-4 py-3.5 bg-slate-900/50 border border-slate-600/20 rounded-xl text-slate-100 text-[15px] outline-none cursor-pointer focus:border-blue-500/50">
                  <option value="">All accounts</option>
                  <option value="active">Not suspended</option>
                  <option value="suspended">Suspended</option>
                </select>
                <button onClick={handleSearch} className="px-6 py-3.5 bg-gradient-to-br from-blue-500 to-violet-500 rounded-xl text-white text-[15px] font-semibold flex items-center gap-2 hover:-translate-y-0.5 transition-transform">
                  <Search size={18} /><span className="hidden md:inline">Search</span>
                </button>
                <button onClick={handleResetUsers} title="Clear filters and reload"
                  className="px-4 py-3.5 bg-slate-500/20 border border-slate-400/20 rounded-xl text-slate-400 text-[15px] font-semibold flex items-center gap-2 hover:bg-slate-500/30 transition-colors">
                  <RefreshCw size={18} className={usersLoading ? 'animate-spin' : ''} />
                </button>
              </div>
            </div>
            <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 rounded-2xl border border-white/5 overflow-hidden">
              {usersLoading ? (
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
                              <button onClick={() => openUser(user)} className="inline-flex items-center gap-1.5 px-4 py-2 bg-blue-500/15 border border-blue-500/30 rounded-lg text-blue-400 text-[13px] font-semibold hover:bg-blue-500/25 transition-colors">
                                <Eye size={14} /> View
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {users.length === 0 && !tabError && <div className="p-16 text-center text-slate-400">No users found</div>}
                  {usersState.hasMore && (
                    <div className="p-4 border-t border-white/5 flex justify-center">
                      <button onClick={loadMoreUsers} disabled={loadingMoreUsers}
                        className="px-5 py-2.5 bg-slate-700/50 border border-white/10 rounded-xl text-slate-300 text-sm font-semibold hover:bg-slate-700 transition-colors flex items-center gap-2 disabled:opacity-50">
                        {loadingMoreUsers && <RefreshCw size={14} className="animate-spin" />}
                        Load more ({users.length} shown)
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}

        {/* Money Tab */}
        {activeTab === 'money' && isSuper && <Money token={token} />}

        {/* Admins Tab */}
        {activeTab === 'admins' && isSuper && <Admins token={token} currentAdmin={admin} />}

        {/* Settings Tab */}
        {activeTab === 'settings' && (
          <ProfileSettings token={token} admin={admin} onUpdateAdmin={onUpdateAdmin} onTokenRotated={onTokenRotated} onLogout={onLogout} />
        )}

        {/* Logs Tab */}
        {activeTab === 'logs' && isSuper && <AdminLogs token={token} />}

        {/* Broadcast Tab */}
        {activeTab === 'broadcast' && <Broadcast token={token} writable={writable} />}
        </ErrorBoundary>
        </div>
      </div>

      {/* User Detail Window */}
      {selectedUser && (
        <UserDetail key={selectedUser.id} token={token} user={selectedUser} adminRole={admin.role}
          onClose={() => setSelectedUser(null)}
          onListChanged={reload}
          onRefresh={() => refreshUser(selectedUser.id)}
          onDeleted={() => { reload(); setSelectedUser(null); }} />
      )}

    </div>
  );
};


// ─── Root App ─────────────────────────────────────────────────────────────────
export default function AdminApp() {
  // Read the stored session once, synchronously (no setState-in-effect).
  const [session, setSession] = useState(loadStoredSession);
  // Token whose validity has been confirmed with GET /api/admin/me this page load.
  const [verifiedToken, setVerifiedToken] = useState(null);
  const [notice, setNotice] = useState('');
  // The one live theme subscription: "Match device" follows the computer on every screen, sign-in included.
  const { choice: themeChoice, setChoice: setThemeChoice } = useTheme();

  // Any 401 from any request → session cleared (by the api helper) → back to login.
  useEffect(() => onUnauthorized(() => {
    setSession({ token: null, admin: null });
    setVerifiedToken(null);
    setNotice('Your session has expired. Please sign in again.');
  }), []);

  // Validate a stored token on load and refresh the cached admin profile/role.
  useEffect(() => {
    const token = session.token;
    if (!token || verifiedToken === token) return undefined;
    let cancelled = false;
    api.getMe(token)
      .then((me) => {
        if (cancelled) return;
        storeSession(token, me);
        setSession((s) => (s.token === token ? { token, admin: me } : s));
        setVerifiedToken(token);
      })
      .catch((err) => {
        if (cancelled) return;
        // 401 is handled by onUnauthorized. For network/server errors keep the
        // stored session so the panel is still usable; requests will re-check.
        if (err?.status !== 401) setVerifiedToken(token);
      });
    return () => { cancelled = true; };
  }, [session.token, verifiedToken]);

  const handleLogin = (accessToken, adminInfo) => {
    storeSession(accessToken, adminInfo);
    setSession({ token: accessToken, admin: adminInfo });
    setVerifiedToken(accessToken); // fresh from login, no need to re-check
    setNotice('');
  };

  // A string argument is shown on the sign-in page (e.g. after an email change); a click event is not.
  const handleLogout = useCallback((message) => {
    clearSession();
    setSession({ token: null, admin: null });
    setVerifiedToken(null);
    setNotice(typeof message === 'string' ? message : '');
  }, []);

  // Profile edits update both the sidebar (via session state) and localStorage.
  const handleUpdateAdmin = (updated) => {
    const nextAdmin = { ...session.admin, ...updated };
    storeSession(null, nextAdmin);
    setSession((s) => ({ ...s, admin: nextAdmin }));
  };

  // Password change returns a fresh token (the old one is revoked server-side).
  const handleTokenRotated = (newToken) => {
    storeSession(newToken, null);
    setSession((s) => ({ ...s, token: newToken }));
    setVerifiedToken(newToken);
  };

  if (!session.token || !session.admin) return <LoginPage onLogin={handleLogin} notice={notice} />;

  if (verifiedToken !== session.token) {
    return (
      <AuthPage footer={null}>
        <div role="status" className="flex flex-col items-center gap-4 py-3">
          <BrandMark size={56} />
          <div className="w-40 h-1 rounded-sm bg-track overflow-hidden">
            <div className="w-[45%] h-full rounded-sm bg-jade animate-pulse" />
          </div>
          <p className="m-0 text-sm font-semibold text-body">Checking your session…</p>
        </div>
      </AuthPage>
    );
  }

  return (
    <NoticeProvider>
      <ConfirmProvider>
        <Dashboard
          token={session.token}
          admin={session.admin}
          onLogout={handleLogout}
          onUpdateAdmin={handleUpdateAdmin}
          onTokenRotated={handleTokenRotated}
          themeChoice={themeChoice}
          onThemeChange={setThemeChoice}
        />
      </ConfirmProvider>
    </NoticeProvider>
  );
}
