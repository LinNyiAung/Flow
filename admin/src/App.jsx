import { lazy, Suspense, useState, useEffect, useLayoutEffect, useCallback, useMemo, useRef } from 'react';
import { AlertCircle, CheckCircle, Clock } from 'lucide-react';
import Texts from './Texts';
import Categories from './Categories';
import KoToePwar from './KoToePwar';
import Tunables from './Tunables';
import Overview from './Overview';
import UsersList from './UsersList';
import UserDetail from './UserDetail';
import AppVersions from './AppVersions';
import ForgotPassword from './ForgotPassword';
import ProfileSettings from './ProfileSettings';
import ErrorBoundary from './ErrorBoundary';
import { ConfirmProvider, NoticeProvider, useNotify } from './ui';
import {
  apiRequest, errorMessage, onUnauthorized, loadStoredSession, storeSession, clearSession,
  canWrite, isSuperAdmin,
} from './api';
import { Button, ErrorState, NoteBar, Skeleton, TextField } from './kit';
import { navFor, allPages } from './nav';
import { refusalText } from './refusals';
import { shortcutLabel } from './search';
import { useTheme } from './theme';
import { AuthPage } from './shell/AuthPage';
import { BrandMark } from './shell/BrandMark';
import { Sidebar } from './shell/Sidebar';
import { PhoneTopBar, PhoneMenu } from './shell/PhoneTopBar';
import { SearchPalette } from './shell/SearchPalette';

// Pages only some admins open are loaded when first visited, so the main bundle stays smaller.
const AIUsageStats = lazy(() => import('./AIUsageStats'));
const AISettings = lazy(() => import('./AISettings'));
const PlansSettings = lazy(() => import('./PlansSettings'));
const Money = lazy(() => import('./Money'));
const Admins = lazy(() => import('./Admins'));
const AdminLogs = lazy(() => import('./AdminLogs'));
const RecentlyDeleted = lazy(() => import('./RecentlyDeleted'));
const FamilyBooks = lazy(() => import('./FamilyBooks'));
const Currencies = lazy(() => import('./Currencies'));
const Jobs = lazy(() => import('./Jobs'));
const ServerHealth = lazy(() => import('./ServerHealth'));
const Alerts = lazy(() => import('./Alerts'));
const Funnel = lazy(() => import('./Funnel'));
const Renewals = lazy(() => import('./Renewals'));
const UpgradeRequests = lazy(() => import('./UpgradeRequests'));
const FeedbackManagement = lazy(() => import('./FeedbackManagement'));
const Broadcast = lazy(() => import('./Broadcast'));
const AppControl = lazy(() => import('./AppControl'));
const SavedGroups = lazy(() => import('./SavedGroups'));

const PageLoading = () => (
  <div aria-busy="true" aria-label="Loading page" className="flex flex-col gap-4">
    <Skeleton className="h-8 w-40" />
    <Skeleton className="h-64 w-full" />
  </div>
);

const enc = encodeURIComponent;
const USERS_PAGE_SIZE = 50;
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
  getFeedbackStats: (token) => apiRequest('/api/admin/feedback/stats', { token }),
};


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
  // The search box text (a draft: it reaches the query after a short pause) vs. the filters actually applied.
  const [searchQuery, setSearchQuery] = useState('');
  const [userFilters, setUserFilters] = useState({ search: '', subscription_type: '', sort: 'newest', status: '', tag: '', group: '' });
  const [broadcastGroupId, setBroadcastGroupId] = useState(null);   // a saved group picked on Saved groups, for Broadcast to read once
  const [selectedUser, setSelectedUser] = useState(null);
  const [familyId, setFamilyId] = useState(null);         // inside the Family books tab: the open family, or null for the list
  const [usersView, setUsersView] = useState('list');     // inside the Users tab: 'list' or 'deleted' (Recently deleted, super admin)
  const scrollBack = useRef(null);                        // where the list was scrolled to when a person opened
  const [menuOpen, setMenuOpen] = useState(false);       // the phone menu
  const [searchOpen, setSearchOpen] = useState(false);    // Ctrl K search
  const notify = useNotify();
  const [pendingRequests, setPendingRequests] = useState(0);  // count shown on the Upgrade Requests sidebar item
  const [pendingFeedback, setPendingFeedback] = useState(0);  // feedback waiting for review (Feedback sidebar item)

  const isSuper = isSuperAdmin(admin.role);
  const writable = canWrite(admin.role);

  const loadKey = `${activeTab}|${userFilters.search}|${userFilters.subscription_type}|${userFilters.sort}|${userFilters.status}|${userFilters.tag}|${userFilters.group}|${refreshKey}`;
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
          // With no filter on, the count line says "of N people": keep N fresh. A failure leaves the last N (or none).
          const unfiltered = !userFilters.search && !userFilters.subscription_type && !userFilters.status && !userFilters.tag && !userFilters.group;
          const [data, freshStats] = await Promise.all([
            api.getUsers(token, {
              search: userFilters.search,
              subscription_type: userFilters.subscription_type,
              sort: userFilters.sort,
              status: userFilters.status,
              tag: userFilters.tag,
              group: userFilters.group || undefined,   // an empty group is no filter
              skip: 0,
              limit: USERS_PAGE_SIZE,
            }),
            unfiltered ? api.getUserStats(token).catch(() => null) : null,
          ]);
          const items = Array.isArray(data) ? data : [];
          return () => {
            if (freshStats) setStats(freshStats);
            setUsersState({ key, items, hasMore: items.length === USERS_PAGE_SIZE });
          };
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
        // A saved group deleted since it was picked: say so and show the list without it (the filter is cleared).
        if (error?.detail?.code === 'group_not_found') {
          notify('info', refusalText('group_not_found'));
          setUserFilters((f) => ({ ...f, group: '' }));
          return;
        }
        console.error('Error loading data:', error);
        setTabStatus({ key, error: errorMessage(error, 'Failed to load data') });
      });

    return () => { cancelled = true; };
  }, [token, activeTab, userFilters.search, userFilters.subscription_type, userFilters.sort, userFilters.status, userFilters.tag, userFilters.group, isSuper, loadKey, notify]);

  const reload = () => setRefreshKey((k) => k + 1);

  // When the open person closes, the list is back on screen: restore where it was scrolled to.
  // After a plan change or a delete the list is reloading and still short (loading rows), so the first scroll stops
  // early: follow the page as it grows until the place is reached, for a few seconds, unless the admin scrolls first.
  useLayoutEffect(() => {
    if (selectedUser || scrollBack.current === null) return undefined;
    const target = scrollBack.current;
    scrollBack.current = null;
    window.scrollTo(0, target);
    if (Math.abs(window.scrollY - target) <= 1) return undefined;

    let done = false;
    let timer = null;
    const until = Date.now() + 4000;
    const stop = () => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      window.removeEventListener('wheel', stop);
      window.removeEventListener('touchstart', stop);
      window.removeEventListener('keydown', stop);
    };
    const follow = () => {
      if (done) return;
      window.scrollTo(0, target);
      if (Math.abs(window.scrollY - target) <= 1 || Date.now() > until) stop();
      else timer = setTimeout(follow, 50);
    };
    timer = setTimeout(follow, 50);
    window.addEventListener('wheel', stop, { passive: true });
    window.addEventListener('touchstart', stop, { passive: true });
    window.addEventListener('keydown', stop);
    return stop;
  }, [selectedUser]);

  // Pending upgrade requests (sidebar badge): the system stat is the count. Re-read when changing tab and after
  // anything that reloads the data (a plan change answers a request by itself). A failure keeps the last count on purpose: the badge is only a hint, so it never raises an error.
  useEffect(() => {
    let cancelled = false;
    api.getSystemStats(token)
      .then((data) => {
        if (!cancelled && Number.isFinite(data?.pending_upgrade_requests)) setPendingRequests(data.pending_upgrade_requests);
      })
      .catch(() => {});
    // Feedback waiting for review (the Feedback sidebar badge); same rule: a failure keeps the last count.
    api.getFeedbackStats(token)
      .then((data) => {
        if (!cancelled && Number.isFinite(data?.pending)) setPendingFeedback(data.pending);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [token, activeTab, refreshKey, badgeKey]);

  // Search as you type: the text reaches the query 300 ms after the last key, so a request never goes out on every key.
  // Clearing the box is a change like any other (the list reloads without the search).
  useEffect(() => {
    const typed = searchQuery.trim();
    if (typed === userFilters.search) return undefined;
    const timer = setTimeout(() => setUserFilters((f) => (f.search === typed ? f : { ...f, search: typed })), 300);
    return () => clearTimeout(timer);
  }, [searchQuery, userFilters.search]);

  // Enter does not wait for the pause.
  const handleSearchNow = () => {
    const typed = searchQuery.trim();
    setUserFilters((f) => (f.search === typed ? f : { ...f, search: typed }));
  };

  // Plan, status and sort apply at once. `patch` holds only what changed.
  const handleFilters = (patch) => setUserFilters((f) => ({ ...f, ...patch }));

  const handleClearFilters = () => {
    setSearchQuery('');
    setUserFilters((f) => ({ ...f, search: '', subscription_type: '', status: '', tag: '', group: '' }));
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
        tag: userFilters.tag,
        group: userFilters.group || undefined,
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

  // Choosing a page from the menu leaves any open person (a person is a page inside the Users tab).
  const handleNavClick = (tabId) => {
    if (tabId !== activeTab) {
      scrollBack.current = null; // a different page starts at the top
      window.scrollTo(0, 0);
    }
    setActiveTab(tabId);
    setSelectedUser(null);
    setUsersView('list');
    setFamilyId(null);
    setBroadcastGroupId(null);   // a group picked on Saved groups is only for the Broadcast opened from it
    setMenuOpen(false);
  };
  // Saved groups: "Broadcast" opens Broadcast with the group picked; a group's count opens Users filtered by it.
  const openBroadcastWithGroup = (groupId) => { handleNavClick('broadcast'); setBroadcastGroupId(groupId); };
  const openUsersWithGroup = (groupId) => {
    handleNavClick('users');
    setSearchQuery('');
    setUserFilters((f) => ({ ...f, search: '', subscription_type: '', status: '', tag: '', group: groupId }));
  };
  // A person's page links to their family: switch to Family books with that family open.
  const openFamily = (id) => {
    scrollBack.current = null;
    window.scrollTo(0, 0);
    setSelectedUser(null);
    setUsersView('list');
    setFamilyId(id);
    setActiveTab('family-books');
    setMenuOpen(false);
  };
  const closeMenu = useCallback(() => setMenuOpen(false), []);
  const closeSearch = useCallback(() => setSearchOpen(false), []);

  // Ctrl K (⌘ K on a Mac) opens or closes the search from anywhere.
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && String(e.key).toLowerCase() === 'k') {
        e.preventDefault();
        // Not while a pop-up, confirm box, action menu or limit picker is open (the search itself is the one dialog that may be).
        const blocked = document.querySelector('[aria-modal="true"]:not([aria-label="Search"]), [role="menu"], [data-popover]');
        if (blocked) return;
        setSearchOpen((open) => !open);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  // A person opens as a page over the tab they were opened from (the Users list, Upgrade requests, AI usage, or Ctrl K,
  // which opens it over the Users list). `from` stays the active tab (so the sidebar keeps showing it), the
  // breadcrumb names it, and closing the person returns to it as it was.
  // The page scrolls the whole window: remember where the list was, show the person from the top, and put the list
  // back where it was when the person closes.
  const showUser = (user, from = 'users') => {
    // Remember the place only when the person opens over that same list (not from Ctrl K on another page, whose
    // scroll would mean nothing on the list).
    if (activeTab !== from) scrollBack.current = null;   // a place saved on another tab means nothing on this one
    else if (scrollBack.current === null) scrollBack.current = window.scrollY;
    window.scrollTo(0, 0);
    setSelectedUser(user);
    setUsersView('list');
    setActiveTab(from);
    setMenuOpen(false);
  };

  // Users › Recently deleted (super admin): back to the list reloads it, so a restored person is on it again.
  const openDeleted = () => { window.scrollTo(0, 0); scrollBack.current = null; setUsersView('deleted'); };
  const closeDeleted = () => { window.scrollTo(0, 0); setUsersView('list'); reload(); };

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

  // Open a user's detail panel from elsewhere (the upgrade requests list, AI usage) by id; `from` is the page to return to.
  const openUserById = async (userId, from = 'upgrade-requests') => {
    try { showUser(await api.getUser(token, userId), from); }
    catch (error) { notify('error', errorMessage(error, 'Failed to load the user')); }
  };

  const groups = useMemo(() => navFor(admin.role), [admin.role]);
  const pages = useMemo(() => allPages(admin.role), [admin.role]);
  const pageTitle = pages.find((p) => p.id === activeTab)?.label ?? '';
  const badges = { 'upgrade-requests': pendingRequests, feedback: pendingFeedback };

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
        {/* Moderators: one blue note above every page (Settings is theirs to change, so it has none). */}
        {!writable && activeTab !== 'settings' && <NoteBar className="mb-6" />}
        <ErrorBoundary resetKey={`${activeTab}|${selectedUser?.id ?? ''}|${usersView}|${familyId ?? ''}`} onGoHome={() => handleNavClick('overview')}>

        {tabError && !selectedUser && (
          <div className="mb-6"><ErrorState title={tabError} onRetry={reload} /></div>
        )}

        {/* Overview Tab */}
        {activeTab === 'overview' && (
          <Overview token={token} stats={stats} systemStats={systemStats} loading={loading} adminName={adminName}
            adminRole={admin.role} onNavigate={handleNavClick}
            onReload={reload} onOpenRequests={() => handleNavClick('upgrade-requests')} />
        )}

        {/* App Versions Tab */}
        {activeTab === 'app-versions' && (
          <AppVersions token={token} adminRole={admin.role} />
        )}

        {/* AI Usage Tab */}
        {/* It stays mounted (hidden) while a person opened from it is shown, so its dates, sort and loaded rows are kept. */}
        {activeTab === 'ai-usage' && (
          <div className={selectedUser ? 'hidden' : undefined}>
            <Suspense fallback={<PageLoading />}>
              <AIUsageStats token={token} onOpenUser={(id) => openUserById(id, 'ai-usage')} refreshSignal={refreshKey} />
            </Suspense>
          </div>
        )}
        {activeTab === 'ai-usage' && selectedUser && (
          <UserDetail key={selectedUser.id} token={token} user={selectedUser} adminRole={admin.role} backLabel="AI usage & costs"
            onClose={() => setSelectedUser(null)}
            onListChanged={reload}
            onRefresh={() => refreshUser(selectedUser.id)}
            onOpenFamily={openFamily}
            onDeleted={() => { reload(); setSelectedUser(null); }} />
        )}

        {/* AI Providers Tab */}
        {activeTab === 'ai' && <Suspense fallback={<PageLoading />}><AISettings token={token} adminRole={admin.role} /></Suspense>}

        {/* Plans Tab */}
        {activeTab === 'plans' && <Suspense fallback={<PageLoading />}><PlansSettings token={token} adminRole={admin.role} /></Suspense>}
        {activeTab === 'currencies' && <Suspense fallback={<PageLoading />}><Currencies token={token} adminRole={admin.role} /></Suspense>}
        {activeTab === 'app-control' && <Suspense fallback={<PageLoading />}><AppControl token={token} adminRole={admin.role} /></Suspense>}
        {activeTab === 'texts' && <Texts token={token} adminRole={admin.role} />}
        {activeTab === 'categories' && <Categories token={token} adminRole={admin.role} />}
        {activeTab === 'ko-toe-pwar' && <KoToePwar token={token} adminRole={admin.role} />}
        {activeTab === 'numbers' && <Tunables token={token} adminRole={admin.role} />}

        {/* Upgrade Requests Tab */}
        {/* It stays mounted (hidden) while a person opened from it is shown, so its filter and loaded rows are kept. */}
        {activeTab === 'upgrade-requests' && (
          <div className={selectedUser ? 'hidden' : undefined}>
            <Suspense fallback={<PageLoading />}>
              <UpgradeRequests token={token} adminRole={admin.role} adminId={admin.id} onOpenUser={openUserById} onOpenUsers={() => handleNavClick('users')} onChanged={() => setBadgeKey((k) => k + 1)} pendingCount={pendingRequests} refreshSignal={refreshKey} />
            </Suspense>
          </div>
        )}
        {activeTab === 'upgrade-requests' && selectedUser && (
          <UserDetail key={selectedUser.id} token={token} user={selectedUser} adminRole={admin.role} backLabel="Upgrade requests"
            onClose={() => setSelectedUser(null)}
            onListChanged={reload}
            onRefresh={() => refreshUser(selectedUser.id)}
            onOpenFamily={openFamily}
            onDeleted={() => { reload(); setSelectedUser(null); }} />
        )}

        {/* Family books Tab (read-only) */}
        {/* It stays mounted (hidden) while the owner opened from it is shown, so its filter, search and loaded rows are kept. */}
        {activeTab === 'family-books' && (
          <div className={selectedUser ? 'hidden' : undefined}>
            <Suspense fallback={<PageLoading />}>
              <FamilyBooks token={token} familyId={familyId} onOpenFamily={(id) => { window.scrollTo(0, 0); setFamilyId(id); }} onCloseFamily={() => { window.scrollTo(0, 0); setFamilyId(null); }}
                onOpenUser={(id) => openUserById(id, 'family-books')} refreshSignal={refreshKey} />
            </Suspense>
          </div>
        )}
        {activeTab === 'family-books' && selectedUser && (
          <UserDetail key={selectedUser.id} token={token} user={selectedUser} adminRole={admin.role} backLabel="Family books"
            onClose={() => setSelectedUser(null)}
            onListChanged={reload}
            onRefresh={() => refreshUser(selectedUser.id)}
            onOpenFamily={openFamily}
            onDeleted={() => { reload(); setSelectedUser(null); }} />
        )}

        {/* Feedback Tab */}
        {activeTab === 'feedback' && <Suspense fallback={<PageLoading />}><FeedbackManagement token={token} adminRole={admin.role} adminId={admin.id} onChanged={() => setBadgeKey((k) => k + 1)} /></Suspense>}

        {/* Users Tab */}
        {activeTab === 'users' && selectedUser && (
          <UserDetail key={selectedUser.id} token={token} user={selectedUser} adminRole={admin.role}
            onClose={() => setSelectedUser(null)}
            onListChanged={reload}
            onRefresh={() => refreshUser(selectedUser.id)}
            onOpenFamily={openFamily}
            onDeleted={() => { reload(); setSelectedUser(null); }} />
        )}
        {activeTab === 'users' && !selectedUser && isSuper && usersView === 'deleted' && (
          <Suspense fallback={<PageLoading />}>
            <RecentlyDeleted token={token} onBack={closeDeleted} />
          </Suspense>
        )}
        {activeTab === 'users' && !selectedUser && !(isSuper && usersView === 'deleted') && (
          <UsersList
            onOpenDeleted={isSuper ? openDeleted : undefined}
            loading={usersLoading} tabError={tabError}
            users={users} hasMore={usersState.hasMore} loadingMore={loadingMoreUsers} onLoadMore={loadMoreUsers} pageSize={USERS_PAGE_SIZE}
            searchQuery={searchQuery} onSearchQuery={setSearchQuery} onSearchNow={handleSearchNow}
            plan={userFilters.subscription_type} status={userFilters.status} tag={userFilters.tag} group={userFilters.group} sort={userFilters.sort} onFilters={handleFilters}
            token={token} appliedSearch={userFilters.search}
            writable={writable}
            total={stats?.total_users ?? null}
            filtered={!!(userFilters.search || userFilters.subscription_type || userFilters.status || userFilters.tag || userFilters.group)}
            onReload={reload} onClearFilters={handleClearFilters} onOpenUser={openUser} />
        )}

        {/* Money Tab */}
        {activeTab === 'money' && isSuper && <Suspense fallback={<PageLoading />}><Money token={token} /></Suspense>}

        {/* Admins Tab */}
        {activeTab === 'admins' && isSuper && <Suspense fallback={<PageLoading />}><Admins token={token} currentAdmin={admin} /></Suspense>}

        {/* Settings Tab */}
        {activeTab === 'settings' && (
          <ProfileSettings token={token} admin={admin} onUpdateAdmin={onUpdateAdmin} onTokenRotated={onTokenRotated} onLogout={onLogout} />
        )}

        {/* Logs Tab */}
        {activeTab === 'logs' && isSuper && <Suspense fallback={<PageLoading />}><AdminLogs token={token} /></Suspense>}

        {/* Background jobs and Server health (super admin only) */}
        {activeTab === 'jobs' && isSuper && <Suspense fallback={<PageLoading />}><Jobs token={token} /></Suspense>}
        {activeTab === 'health' && isSuper && <Suspense fallback={<PageLoading />}><ServerHealth token={token} onNavigate={handleNavClick} /></Suspense>}
        {activeTab === 'alerts' && isSuper && <Suspense fallback={<PageLoading />}><Alerts token={token} adminEmail={admin.email} /></Suspense>}

        {/* Growth: Sign-up funnel and Renewals & conversion (every role) */}
        {activeTab === 'funnel' && <Suspense fallback={<PageLoading />}><Funnel token={token} adminRole={admin.role} /></Suspense>}
        {/* Renewals stays mounted (hidden) while a person opened from it is shown, so the window, loaded rows and numbers are kept. */}
        {activeTab === 'renewals' && (
          <div className={selectedUser ? 'hidden' : undefined}>
            <Suspense fallback={<PageLoading />}>
              <Renewals token={token} adminRole={admin.role} onOpenUser={(id) => openUserById(id, 'renewals')} onNavigate={handleNavClick} refreshSignal={refreshKey} />
            </Suspense>
          </div>
        )}
        {activeTab === 'renewals' && selectedUser && (
          <UserDetail key={selectedUser.id} token={token} user={selectedUser} adminRole={admin.role} backLabel="Renewals"
            onClose={() => setSelectedUser(null)}
            onListChanged={reload}
            onRefresh={() => refreshUser(selectedUser.id)}
            onOpenFamily={openFamily}
            onDeleted={() => { reload(); setSelectedUser(null); }} />
        )}

        {/* Broadcast Tab */}
        {activeTab === 'broadcast' && (
          <Suspense fallback={<PageLoading />}>
            <Broadcast token={token} writable={writable} initialGroupId={broadcastGroupId} onGroupRead={() => setBroadcastGroupId(null)} onOpenGroups={() => handleNavClick('groups')} />
          </Suspense>
        )}

        {/* Saved groups Tab (every role; moderators read only) */}
        {activeTab === 'groups' && (
          <Suspense fallback={<PageLoading />}>
            <SavedGroups token={token} adminRole={admin.role} onBroadcast={openBroadcastWithGroup} onOpenUsers={openUsersWithGroup} />
          </Suspense>
        )}
        </ErrorBoundary>
        </div>
      </div>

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
    setNotice('Your session has ended. Please sign in again.');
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
