import { useState, useEffect } from 'react';
import {
  Smartphone, Plus, Edit2, ToggleLeft, ToggleRight, Download, CheckCircle,
  AlertTriangle, Globe, Apple, ExternalLink, Trash2, RefreshCw, AlertCircle,
} from 'lucide-react';
import {
  getAppVersions, createAppVersion, updateAppVersion, deleteAppVersion,
  errorMessage, canWrite, isSuperAdmin,
} from './api';
import { useConfirm, useNotify } from './ui';

const VERSIONS_PAGE_SIZE = 50;

const EMPTY_VERSION_FORM = {
  version: '',
  platform: 'all',
  download_url: '',
  release_notes: '',
  is_force_update: false,
  min_supported_version: '',
};

/** Numeric dotted-version compare (2.10.0 > 2.1.0). Non-numeric parts compare as 0. */
const compareVersions = (a, b) => {
  const pa = String(a).split('.').map((n) => parseInt(n, 10) || 0);
  const pb = String(b).split('.').map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i += 1) {
    const d = (pa[i] || 0) - (pb[i] || 0);
    if (d !== 0) return d;
  }
  return 0;
};

const AppVersionManagement = ({ token, adminRole }) => {
  const [platformFilter, setPlatformFilter] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);
  const [list, setList] = useState({ key: null, items: [], hasMore: false, error: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [editingVersion, setEditingVersion] = useState(null); // null = create, object = edit
  const [form, setForm] = useState(EMPTY_VERSION_FORM);
  const [touched, setTouched] = useState(false); // the admin has typed in the form
  const [saving, setSaving] = useState(false);
  const askConfirm = useConfirm();
  const notify = useNotify();

  const writable = canWrite(adminRole);
  const queryKey = `${platformFilter}|${refreshKey}`;
  const loading = list.key !== queryKey;

  useEffect(() => {
    let cancelled = false;
    getAppVersions(token, { platform: platformFilter, skip: 0, limit: VERSIONS_PAGE_SIZE })
      .then((data) => {
        if (cancelled) return;
        const items = Array.isArray(data) ? data : [];
        setList({ key: queryKey, items, hasMore: items.length === VERSIONS_PAGE_SIZE, error: null });
      })
      .catch((err) => {
        if (cancelled) return;
        setList({ key: queryKey, items: [], hasMore: false, error: errorMessage(err, 'Failed to load app versions') });
      });
    return () => { cancelled = true; };
  }, [token, platformFilter, queryKey]);

  const reload = () => setRefreshKey((k) => k + 1);

  const loadMore = async () => {
    const keyAtStart = queryKey;
    setLoadingMore(true);
    try {
      const data = await getAppVersions(token, { platform: platformFilter, skip: list.items.length, limit: VERSIONS_PAGE_SIZE });
      const items = Array.isArray(data) ? data : [];
      setList((prev) => {
        if (prev.key !== keyAtStart) return prev;
        const seen = new Set(prev.items.map((v) => v.id));
        return { ...prev, items: [...prev.items, ...items.filter((v) => !seen.has(v.id))], hasMore: items.length === VERSIONS_PAGE_SIZE };
      });
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to load more versions'));
    } finally {
      setLoadingMore(false);
    }
  };

  // Replace a row with the server's copy right away, then refetch for consistency.
  const applyUpdated = (updated) => {
    if (updated && updated.id) {
      setList((prev) => ({ ...prev, items: prev.items.map((v) => (v.id === updated.id ? updated : v)) }));
    }
    reload();
  };

  const openCreate = () => {
    setEditingVersion(null);
    setForm(EMPTY_VERSION_FORM);
    setTouched(false);
    setShowForm(true);
  };

  const openEdit = (v) => {
    setEditingVersion(v);
    setForm({
      version: v.version,
      platform: v.platform,
      download_url: v.download_url,
      release_notes: v.release_notes || '',
      is_force_update: v.is_force_update,
      min_supported_version: v.min_supported_version || '',
    });
    setTouched(false);
    setShowForm(true);
  };

  const editForm = (patch) => {
    setForm((f) => ({ ...f, ...patch }));
    setTouched(true);
  };

  const formIncomplete = !form.version.trim() || !form.download_url.trim();

  const handleSave = async () => {
    if (formIncomplete) return;
    setSaving(true);
    try {
      // Empty fields are sent as null — the server clears them on update.
      const minSupported = form.min_supported_version.trim() || null;
      const releaseNotes = form.release_notes.trim() || null;
      if (editingVersion) {
        const updated = await updateAppVersion(token, editingVersion.id, {
          download_url: form.download_url.trim(),
          release_notes: releaseNotes,
          is_force_update: form.is_force_update,
          min_supported_version: minSupported,
        });
        setShowForm(false);
        applyUpdated(updated);
        notify('success', `Version ${editingVersion.version} saved.`);
      } else {
        await createAppVersion(token, {
          ...form,
          version: form.version.trim(),
          download_url: form.download_url.trim(),
          min_supported_version: minSupported,
          release_notes: releaseNotes,
        });
        setShowForm(false);
        reload();
        notify('success', `Version ${form.version.trim()} saved.`);
      }
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to save app version'));
    } finally {
      setSaving(false);
    }
  };

  const platformName = (p) => (p === 'android' ? 'Android' : p === 'ios' ? 'iOS' : 'all platforms');

  const setActive = async (v, isActive) => {
    applyUpdated(await updateAppVersion(token, v.id, { is_active: isActive }));
  };

  const setForce = async (v, isForce) => {
    applyUpdated(await updateAppVersion(token, v.id, { is_force_update: isForce }));
  };

  const handleToggleActive = async (v) => {
    if (v.is_active) {
      const done = await askConfirm({
        title: `Deactivate v${v.version} on ${platformName(v.platform)}?`,
        message: (
          <>
            The update check will ignore v{v.version}: it will no longer be offered to users on {platformName(v.platform)}
            {v.is_force_update || v.min_supported_version ? ', and its force-update / minimum-version rules stop being enforced.' : '.'}
          </>
        ),
        confirmLabel: 'Deactivate',
        tone: 'danger',
        errorText: 'Failed to toggle version status',
        run: () => setActive(v, false),
      });
      if (done) notify('success', `Version ${v.version} deactivated.`);
    } else {
      try {
        await setActive(v, true);
        notify('success', `Version ${v.version} activated.`);
      } catch (err) {
        notify('error', errorMessage(err, 'Failed to toggle version status'));
      }
    }
  };

  const handleToggleForce = async (v) => {
    if (!v.is_force_update) {
      const who = v.platform === 'android' ? 'every Android user' : v.platform === 'ios' ? 'every iOS user' : 'every user on all platforms';
      const done = await askConfirm({
        title: `Force-update ${who} to ${v.version}?`,
        message: (
          <>
            They can't use the app until they update: {who} running a version <strong>older than v{v.version}</strong> is
            blocked{v.is_active ? '' : ' (once this version is active)'}. This applies even if a newer, optional version exists.
          </>
        ),
        confirmLabel: 'Force update',
        tone: 'danger',
        errorText: 'Failed to toggle force update',
        run: () => setForce(v, true),
      });
      if (done) notify('success', `Version ${v.version} is now a forced update.`);
    } else {
      try {
        await setForce(v, false);
        notify('success', `Version ${v.version} is now an optional update.`);
      } catch (err) {
        notify('error', errorMessage(err, 'Failed to toggle force update'));
      }
    }
  };

  const handleDelete = async (v) => {
    const done = await askConfirm({
      title: `Delete v${v.version} (${platformName(v.platform)})?`,
      message: 'This version record will be permanently deleted. This cannot be undone.',
      confirmLabel: 'Delete',
      tone: 'danger',
      errorText: 'Failed to delete version',
      run: async () => {
        await deleteAppVersion(token, v.id);
        reload();
      },
    });
    if (done) notify('success', `Version ${v.version} deleted.`);
  };

  const platformIcon = (p) => {
    if (p === 'android') return <Globe size={14} className="text-emerald-400" />;
    if (p === 'ios') return <Apple size={14} className="text-blue-400" />;
    return <Smartphone size={14} className="text-slate-400" />;
  };

  const platformLabel = (p) => {
    if (p === 'android') return <span className="text-emerald-400">Android</span>;
    if (p === 'ios') return <span className="text-blue-400">iOS</span>;
    return <span className="text-slate-300">All Platforms</span>;
  };

  const versions = list.items;
  // Summary counts (over loaded versions)
  const total = versions.length;
  const active = versions.filter(v => v.is_active).length;
  const forceCount = versions.filter(v => v.is_force_update && v.is_active).length;
  const effectiveMin = versions
    .filter((v) => v.is_active && v.min_supported_version)
    .map((v) => v.min_supported_version)
    .sort(compareVersions)
    .pop();

  return (
    <div className="animate-slideIn">
      {/* Header */}
      <div className="mb-6 md:mb-8 mt-2 md:mt-0 flex flex-col md:flex-row md:items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl md:text-4xl font-bold mb-2 bg-gradient-to-br from-slate-100 to-slate-400 bg-clip-text text-transparent">
            App Version Management
          </h1>
          <p className="text-slate-400 font-medium text-sm md:text-base">
            Control app versions and force-update enforcement{!writable && ' (read-only)'}
          </p>
        </div>
        {writable && (
          <button
            onClick={openCreate}
            className="w-full md:w-auto px-6 py-3.5 bg-gradient-to-br from-blue-500 to-violet-500 rounded-xl text-white text-[15px] font-semibold flex items-center justify-center gap-2 hover:-translate-y-0.5 transition-transform shadow-lg shadow-blue-500/30"
          >
            <Plus size={18} />
            Publish New Version
          </button>
        )}
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-6">
        {[
          { label: 'Total Versions', value: `${total}${list.hasMore ? '+' : ''}`, color: 'text-blue-400', bg: 'bg-blue-500/10', icon: Smartphone },
          { label: 'Active Versions', value: active, color: 'text-emerald-400', bg: 'bg-emerald-500/10', icon: CheckCircle },
          {
            label: 'Active Forced Versions', value: forceCount, color: 'text-red-400', bg: 'bg-red-500/10', icon: AlertTriangle,
            hint: forceCount > 0
              ? 'Users below the newest of these must update.'
              : effectiveMin ? `No forced versions; min supported is v${effectiveMin}.` : 'No version is currently enforced.',
          },
        ].map((s) => (
          <div key={s.label} className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 p-5 rounded-2xl border border-white/5">
            <div className={`w-11 h-11 ${s.bg} rounded-xl flex items-center justify-center mb-3`}>
              <s.icon size={22} className={s.color} />
            </div>
            <div className={`text-3xl font-bold mb-1 ${s.color}`}>{s.value}</div>
            <div className="text-sm text-slate-400">{s.label}</div>
            {s.hint && <div className="text-xs text-slate-500 mt-1">{s.hint}</div>}
          </div>
        ))}
      </div>

      {/* Filters */}
      <div className="flex items-center gap-3 mb-5">
        <select
          value={platformFilter}
          onChange={(e) => setPlatformFilter(e.target.value)}
          className="px-4 py-2.5 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-300 text-sm outline-none focus:border-blue-500 cursor-pointer"
        >
          <option value="">All Platforms</option>
          <option value="android">Android</option>
          <option value="ios">iOS</option>
          <option value="all">All</option>
        </select>
        <button onClick={reload} className="p-2.5 bg-slate-700/50 border border-white/5 rounded-xl text-slate-400 hover:text-white transition-colors">
          <RefreshCw size={18} className={loading ? 'animate-spin' : ''} />
        </button>
      </div>

      {/* How Force Update Works */}
      <div className="bg-blue-500/5 border border-blue-500/20 rounded-2xl p-5 mb-6 flex items-start gap-3">
        <AlertCircle size={20} className="text-blue-400 mt-0.5 flex-shrink-0" />
        <div className="text-sm text-blue-300/80 leading-relaxed">
          <strong className="text-blue-300">How it works:</strong> On startup the app checks all <em>active</em> versions for its platform (plus "All Platforms").
          A user is <strong>forced</strong> to update if <em>any</em> active version newer than theirs is marked <strong>Forced</strong> — even when a newer optional version also exists —
          or if they are below the highest <strong>Min Supported Version</strong> among active versions{effectiveMin ? <> (currently <strong>v{effectiveMin}</strong>)</> : null}.
          Inactive versions are ignored entirely.
        </div>
      </div>

      {/* Versions Table */}
      <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 rounded-2xl border border-white/5 overflow-hidden">
        {loading && versions.length === 0 ? (
          <div className="p-16 flex items-center justify-center">
            <RefreshCw size={28} className="animate-spin text-blue-500" />
          </div>
        ) : list.error && !loading ? (
          <div className="p-16 text-center text-red-400">{list.error}</div>
        ) : versions.length === 0 ? (
          <div className="p-16 text-center">
            <Smartphone size={40} className="text-slate-600 mx-auto mb-3" />
            <div className="text-slate-400 text-lg font-semibold mb-1">No versions published yet</div>
            {writable && <div className="text-slate-500 text-sm">Click "Publish New Version" to get started.</div>}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse min-w-[900px]">
              <thead>
                <tr className="bg-slate-900/50 border-b border-white/5">
                  {['Version', 'Platform', 'Download URL', 'Force Update', 'Min Supported', 'Status', 'Published', ...(writable ? ['Actions'] : [])].map((h, i) => (
                    <th key={h} className={`px-5 py-4 text-left text-slate-400 text-xs font-semibold tracking-wider uppercase ${i === 7 ? 'text-center' : ''}`}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {versions.map((v, index) => {
                  const forceClasses = v.is_force_update
                    ? (v.is_active ? 'bg-red-500/15 border-red-500/30 text-red-400' : 'bg-red-500/5 border-red-500/20 text-red-400/60')
                    : 'bg-slate-700/50 border-slate-600/30 text-slate-500';
                  const forceLabel = v.is_force_update ? (v.is_active ? 'Forced' : 'Forced (inactive)') : 'Optional';
                  const forceTitle = v.is_force_update
                    ? (v.is_active
                      ? `Users on versions older than v${v.version} must update`
                      : 'Not enforced — this version is inactive')
                    : 'Optional update';
                  return (
                  <tr key={v.id} className="border-b border-white/5 hover:bg-slate-800/40 transition-colors animate-slideIn" style={{ animationDelay: `${Math.min(index, 20) * 40}ms` }}>
                    {/* Version */}
                    <td className="px-5 py-4">
                      <div className="text-base font-bold text-slate-100">v{v.version}</div>
                      {v.release_notes && (
                        <div className="text-xs text-slate-500 mt-0.5 max-w-[140px] truncate" title={v.release_notes}>
                          {v.release_notes}
                        </div>
                      )}
                    </td>

                    {/* Platform */}
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-1.5 text-sm font-semibold">
                        {platformIcon(v.platform)}
                        {platformLabel(v.platform)}
                      </div>
                    </td>

                    {/* Download URL */}
                    <td className="px-5 py-4">
                      <a href={v.download_url} target="_blank" rel="noreferrer"
                        className="flex items-center gap-1.5 text-blue-400 hover:text-blue-300 text-xs font-medium max-w-[180px] truncate transition-colors"
                        title={v.download_url}>
                        <ExternalLink size={12} className="flex-shrink-0" />
                        {String(v.download_url ?? '').replace(/^https?:\/\//, '').slice(0, 30)}{String(v.download_url ?? '').length > 35 ? '…' : ''}
                      </a>
                    </td>

                    {/* Force Update Toggle */}
                    <td className="px-5 py-4">
                      {writable ? (
                        <button
                          onClick={() => handleToggleForce(v)}
                          title={forceTitle}
                          className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-semibold border transition-all hover:brightness-125 ${forceClasses}`}
                        >
                          {v.is_force_update ? <AlertTriangle size={13} /> : <CheckCircle size={13} />}
                          {forceLabel}
                        </button>
                      ) : (
                        <span title={forceTitle} className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-semibold border ${forceClasses}`}>
                          {v.is_force_update ? <AlertTriangle size={13} /> : <CheckCircle size={13} />}
                          {forceLabel}
                        </span>
                      )}
                    </td>

                    {/* Min Supported Version */}
                    <td className="px-5 py-4">
                      {v.min_supported_version ? (
                        <span
                          title={v.is_active ? 'Users below this version must update' : 'Not enforced — this version is inactive'}
                          className={`px-2.5 py-1 border text-xs font-semibold rounded-lg ${v.is_active ? 'bg-amber-500/10 border-amber-500/30 text-amber-400' : 'bg-amber-500/5 border-amber-500/15 text-amber-400/50'}`}
                        >
                          ≥ v{v.min_supported_version}
                        </span>
                      ) : (
                        <span className="text-slate-600 text-xs">—</span>
                      )}
                    </td>

                    {/* Active Toggle */}
                    <td className="px-5 py-4">
                      {writable ? (
                        <button
                          onClick={() => handleToggleActive(v)}
                          className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-semibold border transition-all ${
                            v.is_active
                              ? 'bg-emerald-500/15 border-emerald-500/30 text-emerald-400 hover:bg-emerald-500/25'
                              : 'bg-slate-700/50 border-slate-600/30 text-slate-500 hover:border-slate-500/50'
                          }`}
                        >
                          {v.is_active ? <ToggleRight size={14} /> : <ToggleLeft size={14} />}
                          {v.is_active ? 'Active' : 'Inactive'}
                        </button>
                      ) : (
                        <span className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-semibold border ${
                          v.is_active ? 'bg-emerald-500/15 border-emerald-500/30 text-emerald-400' : 'bg-slate-700/50 border-slate-600/30 text-slate-500'
                        }`}>
                          {v.is_active ? <ToggleRight size={14} /> : <ToggleLeft size={14} />}
                          {v.is_active ? 'Active' : 'Inactive'}
                        </span>
                      )}
                    </td>

                    {/* Published date */}
                    <td className="px-5 py-4 text-xs text-slate-500">
                      {v.created_at ? new Date(v.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : ''}
                      <div className="text-slate-600 mt-0.5">{v.created_by_email}</div>
                    </td>

                    {/* Actions */}
                    {writable && (
                      <td className="px-5 py-4">
                        <div className="flex items-center justify-center gap-2">
                          <button
                            onClick={() => openEdit(v)}
                            className="p-2 text-slate-400 hover:text-blue-400 hover:bg-blue-500/10 rounded-lg transition-colors"
                            title="Edit"
                          >
                            <Edit2 size={15} />
                          </button>
                          {isSuperAdmin(adminRole) && (
                            <button
                              onClick={() => handleDelete(v)}
                              className="p-2 text-slate-400 hover:text-red-400 hover:bg-red-500/10 rounded-lg transition-colors"
                              title="Delete"
                            >
                              <Trash2 size={15} />
                            </button>
                          )}
                        </div>
                      </td>
                    )}
                  </tr>
                  );
                })}
              </tbody>
            </table>
            {list.hasMore && (
              <div className="p-4 border-t border-white/5 flex justify-center">
                <button
                  onClick={loadMore}
                  disabled={loadingMore}
                  className="px-5 py-2.5 bg-slate-700/50 border border-white/10 rounded-xl text-slate-300 text-sm font-semibold hover:bg-slate-700 transition-colors flex items-center gap-2 disabled:opacity-50"
                >
                  {loadingMore && <RefreshCw size={14} className="animate-spin" />}
                  Load more
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Create / Edit Modal */}
      {showForm && writable && (
        <div
          className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-50 animate-fadeIn p-4"
          onClick={() => setShowForm(false)}
        >
          <div
            className="bg-gradient-to-br from-slate-800 to-slate-700 rounded-3xl p-6 md:p-10 max-w-lg w-full border border-white/10 shadow-2xl animate-slideIn max-h-[90vh] overflow-y-auto"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Modal Header */}
            <div className="flex items-center gap-3 mb-7">
              <div className="w-12 h-12 bg-gradient-to-br from-blue-500 to-violet-500 rounded-xl flex items-center justify-center flex-shrink-0">
                <Smartphone size={22} className="text-white" />
              </div>
              <div>
                <h2 className="text-xl font-bold text-slate-100">
                  {editingVersion ? `Edit v${editingVersion.version}` : 'Publish New Version'}
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  {editingVersion ? 'Update version details below' : 'Fill in the details for the new app release'}
                </p>
              </div>
            </div>

            <div className="space-y-5">
              {/* Version & Platform row */}
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-slate-300 text-sm font-semibold mb-2">Version <span className="text-red-400">*</span></label>
                  <input
                    type="text"
                    placeholder="e.g. 2.1.0"
                    value={form.version}
                    disabled={!!editingVersion}
                    onChange={(e) => editForm({ version: e.target.value })}
                    className="w-full px-4 py-3 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none focus:border-blue-500 disabled:opacity-50 disabled:cursor-not-allowed"
                  />
                </div>
                <div>
                  <label className="block text-slate-300 text-sm font-semibold mb-2">Platform <span className="text-red-400">*</span></label>
                  <select
                    value={form.platform}
                    disabled={!!editingVersion}
                    onChange={(e) => editForm({ platform: e.target.value })}
                    className="w-full px-4 py-3 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none focus:border-blue-500 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <option value="all">All Platforms</option>
                    <option value="android">Android</option>
                    <option value="ios">iOS</option>
                  </select>
                </div>
              </div>

              {/* Download URL */}
              <div>
                <label className="block text-slate-300 text-sm font-semibold mb-2">
                  Download URL <span className="text-red-400">*</span>
                </label>
                <input
                  type="url"
                  placeholder="https://play.google.com/store/apps/..."
                  value={form.download_url}
                  onChange={(e) => editForm({ download_url: e.target.value })}
                  className="w-full px-4 py-3 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none focus:border-blue-500"
                />
                <p className="text-xs text-slate-500 mt-1">Play Store link, App Store link, or direct APK URL.</p>
              </div>

              {/* Min Supported Version */}
              <div>
                <label className="block text-slate-300 text-sm font-semibold mb-2">Min Supported Version</label>
                <input
                  type="text"
                  placeholder="e.g. 1.5.0 (optional)"
                  value={form.min_supported_version}
                  onChange={(e) => editForm({ min_supported_version: e.target.value })}
                  className="w-full px-4 py-3 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none focus:border-blue-500"
                />
                <p className="text-xs text-slate-500 mt-1">
                  While this version is active, users below this version are force-updated regardless of the force flag.
                  {editingVersion && ' Leave empty to clear it.'}
                </p>
              </div>

              {/* Release Notes */}
              <div>
                <label className="block text-slate-300 text-sm font-semibold mb-2">Release Notes</label>
                <textarea
                  rows={3}
                  placeholder="What's new in this version..."
                  value={form.release_notes}
                  onChange={(e) => editForm({ release_notes: e.target.value })}
                  className="w-full px-4 py-3 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none focus:border-blue-500 resize-none"
                />
              </div>

              {/* Force Update Toggle */}
              <div
                className={`p-4 rounded-xl border-2 cursor-pointer transition-all select-none ${
                  form.is_force_update
                    ? 'border-red-500/50 bg-red-500/10'
                    : 'border-slate-600/30 bg-slate-800/30 hover:border-slate-500/50'
                }`}
                onClick={() => editForm({ is_force_update: !form.is_force_update })}
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-3">
                    <AlertTriangle size={18} className={form.is_force_update ? 'text-red-400' : 'text-slate-500'} />
                    <div>
                      <div className={`text-sm font-semibold ${form.is_force_update ? 'text-red-300' : 'text-slate-300'}`}>
                        Force Update
                      </div>
                      <div className="text-xs text-slate-500 mt-0.5">Block users on older versions until they update</div>
                    </div>
                  </div>
                  <div className={`w-11 h-6 rounded-full relative transition-all ${form.is_force_update ? 'bg-red-500' : 'bg-slate-600'}`}>
                    <div className={`absolute top-0.5 w-5 h-5 bg-white rounded-full shadow transition-all ${form.is_force_update ? 'left-5' : 'left-0.5'}`} />
                  </div>
                </div>
              </div>

              {/* Force Update Warning */}
              {form.is_force_update && (
                <div className="bg-red-500/10 border border-red-500/30 rounded-xl p-3 flex items-start gap-2.5">
                  <AlertCircle size={16} className="text-red-400 mt-0.5 flex-shrink-0" />
                  <p className="text-xs text-red-300">
                    <strong>Warning:</strong> Force update will block all users on versions older than this one from using the app — even if a newer optional version exists. Use only for critical security fixes or breaking changes.
                  </p>
                </div>
              )}
            </div>

            {touched && formIncomplete && (
              <p className="text-xs text-amber-400 mt-5">Version and Download URL are required.</p>
            )}

            {/* Modal Actions */}
            <div className={`flex gap-3 ${touched && formIncomplete ? 'mt-3' : 'mt-8'}`}>
              <button
                onClick={() => setShowForm(false)}
                className="flex-1 p-3.5 bg-slate-500/20 border border-slate-500/30 rounded-xl text-slate-400 text-sm font-semibold hover:bg-slate-500/30 transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleSave}
                disabled={saving || formIncomplete}
                className={`flex-1 p-3.5 rounded-xl text-white text-sm font-semibold flex items-center justify-center gap-2 transition-all ${
                  saving || formIncomplete ? 'bg-slate-600 cursor-not-allowed' : 'bg-gradient-to-br from-blue-500 to-violet-500 hover:-translate-y-0.5 shadow-lg shadow-blue-500/30'
                }`}
              >
                {saving ? (
                  <><RefreshCw size={16} className="animate-spin" /> Saving...</>
                ) : (
                  <><Download size={16} /> {editingVersion ? 'Save Changes' : 'Publish Version'}</>
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default AppVersionManagement;
