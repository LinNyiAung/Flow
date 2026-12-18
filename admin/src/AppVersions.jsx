import { useState, useEffect } from 'react';
import {
  Smartphone, Plus, Edit2, Download, CheckCircle,
  AlertTriangle, ExternalLink, Trash2, AlertCircle, RefreshCw,
} from 'lucide-react';
import {
  getAppVersions, createAppVersion, updateAppVersion, deleteAppVersion,
  errorMessage, canWrite, isSuperAdmin,
} from './api';
import { useConfirm, useNotify } from './ui';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, IconButton, Modal, PageHeader, SelectField, Skeleton, StatCard, TextArea, TextField,
} from './kit';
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



const PLATFORM_TONE = { android: 'jade', ios: 'blue' };
const PLATFORM_SHORT = { android: 'Android', ios: 'iOS' };

function PlatformBadge({ platform }) {
  return <Badge tone={PLATFORM_TONE[platform] ?? 'grey'}>{PLATFORM_SHORT[platform] ?? 'All Platforms'}</Badge>;
}

// The Force Update state: a button for people who can write, a plain badge for moderators.
function ForceChip({ v, writable, onToggle }) {
  const label = v.is_force_update ? (v.is_active ? 'Forced' : 'Forced (inactive)') : 'Optional';
  const title = v.is_force_update
    ? (v.is_active ? `Users on versions older than v${v.version} must update` : 'Not enforced — this version is inactive')
    : 'Optional update';
  const tone = v.is_force_update ? (v.is_active ? 'bg-red-container text-red' : 'bg-red-container/50 text-red/70') : 'bg-line-soft text-muted';
  const cls = `inline-flex items-center gap-1.5 h-[26px] px-2.5 rounded-lg text-xs font-bold whitespace-nowrap ${tone}`;
  const icon = v.is_force_update ? <AlertTriangle size={13} aria-hidden="true" /> : <CheckCircle size={13} aria-hidden="true" />;
  return writable ? (
    <button type="button" onClick={() => onToggle(v)} title={title} className={`${cls} cursor-pointer hover:brightness-95 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade`}>
      {icon}{label}
    </button>
  ) : (
    <span title={title} className={cls}>{icon}{label}</span>
  );
}

// The Active state, drawn as a switch for people who can write.
function ActiveChip({ v, writable, onToggle }) {
  const label = v.is_active ? 'Active' : 'Inactive';
  if (!writable) {
    return <Badge tone={v.is_active ? 'jade' : 'grey'}>{label}</Badge>;
  }
  return (
    <button
      type="button"
      onClick={() => onToggle(v)}
      className={`inline-flex items-center gap-2 h-[26px] pl-1.5 pr-2.5 rounded-full text-xs font-bold cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade ${v.is_active ? 'bg-jade-container text-jade' : 'bg-line-soft text-muted'}`}
    >
      <span className={`relative w-7 h-4 rounded-full flex-shrink-0 ${v.is_active ? 'bg-jade-fill' : 'bg-outline'}`}>
        <span className={`absolute top-0.5 left-0.5 w-3 h-3 rounded-full bg-on-jade transition-transform ${v.is_active ? 'translate-x-3' : ''}`} />
      </span>
      {label}
    </button>
  );
}

function MinBadge({ v }) {
  if (!v.min_supported_version) return <span className="text-muted text-xs">—</span>;
  return (
    <span
      title={v.is_active ? 'Users below this version must update' : 'Not enforced — this version is inactive'}
      className={`inline-flex items-center h-[22px] px-2 rounded-lg text-xs font-bold bg-gold-container text-gold ${v.is_active ? '' : 'opacity-60'}`}
    >
      ≥ v{v.min_supported_version}
    </span>
  );
}

function DownloadLink({ url, className = '' }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      title={url}
      className={`flex items-center gap-1.5 text-jade hover:text-jade-deep text-xs font-semibold min-w-0 ${className}`}
    >
      <ExternalLink size={12} aria-hidden="true" className="flex-shrink-0" />
      <span className="truncate">
        {String(url ?? '').replace(/^https?:\/\//, '').slice(0, 30)}{String(url ?? '').length > 35 ? '…' : ''}
      </span>
    </a>
  );
}

const publishedOn = (v) => (v.created_at ? new Date(v.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '');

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
      // Empty fields are sent as null Ã¢â‚¬â€ the server clears them on update.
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

  const rowActions = (v) => (
    <div className="flex items-center justify-center gap-1.5">
      <IconButton label="Edit" icon={Edit2} size="sm" onClick={() => openEdit(v)} />
      {isSuperAdmin(adminRole) && (
        <IconButton label="Delete" icon={Trash2} size="sm" onClick={() => handleDelete(v)} className="!text-red" />
      )}
    </div>
  );

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="App"
        title="App Version Management"
        description={`Control app versions and force-update enforcement${!writable ? ' (read-only)' : ''}`}
        actions={writable && (
          <Button variant="primary" icon={Plus} onClick={openCreate}>Publish New Version</Button>
        )}
      />

      {/* Summary Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 md:gap-4">
        <StatCard label="Total Versions" value={`${total}${list.hasMore ? '+' : ''}`} />
        <StatCard label="Active Versions" value={active} />
        <StatCard
          className="col-span-2 sm:col-span-1"
          label="Active Forced Versions"
          value={forceCount}
          note={forceCount > 0
            ? 'Users below the newest of these must update.'
            : effectiveMin ? `No forced versions; min supported is v${effectiveMin}.` : 'No version is currently enforced.'}
        />
      </div>

      {/* How Force Update Works */}
      <div className="flex items-start gap-2.5 px-3.5 py-3 rounded-xl bg-blue-container text-blue text-[13px] font-medium leading-relaxed">
        <AlertCircle size={17} aria-hidden="true" className="flex-shrink-0 mt-0.5" />
        <div className="min-w-0">
          <strong>How it works:</strong> On startup the app checks all <em>active</em> versions for its platform (plus "All Platforms").
          A user is <strong>forced</strong> to update if <em>any</em> active version newer than theirs is marked <strong>Forced</strong> â€” even when a newer optional version also exists â€”
          or if they are below the highest <strong>Min Supported Version</strong> among active versions{effectiveMin ? <> (currently <strong>v{effectiveMin}</strong>)</> : null}.
          Inactive versions are ignored entirely.
        </div>
      </div>

      {/* Versions */}
      <Card
        padded={false}
        title="All versions"
        actions={(
          <>
            <div className="relative">
              <select
                aria-label="Platform filter"
                value={platformFilter}
                onChange={(e) => setPlatformFilter(e.target.value)}
                className="h-10 pl-3.5 pr-3 border border-outline rounded-xl bg-card text-sm font-medium text-ink cursor-pointer focus:outline-none focus:border-jade focus:ring-2 focus:ring-jade/25"
              >
                <option value="">All Platforms</option>
                <option value="android">Android</option>
                <option value="ios">iOS</option>
                <option value="all">All</option>
              </select>
            </div>
            <IconButton label="Reload" icon={RefreshCw} onClick={reload} className={loading ? '[&>svg]:animate-spin' : ''} />
          </>
        )}
      >
        {loading && versions.length === 0 ? (
          <div aria-busy="true" aria-label="Loading versions" className="flex flex-col">
            {Array.from({ length: 5 }, (_, i) => (
              <div key={i} className="flex items-center gap-4 px-5 py-3.5 border-t border-line-soft">
                <Skeleton className="h-3 w-16" />
                <Skeleton className="h-[22px] w-16" />
                <Skeleton className="h-3 flex-1 max-w-[260px]" />
                <Skeleton className="h-3 w-20 hidden md:block" />
              </div>
            ))}
          </div>
        ) : list.error && !loading ? (
          <div className="p-5 pt-0"><ErrorState title={list.error} /></div>
        ) : versions.length === 0 ? (
          <div className="p-5 pt-0">
            <EmptyState
              icon={Smartphone}
              title="No versions published yet"
              text={writable ? 'Click "Publish New Version" to get started.' : undefined}
            />
          </div>
        ) : (
          <>
            {/* Wide screens: the table. */}
            <div className="hidden md:block border-t border-line">
              <DataTable minWidth={900} aria-label="App versions">
                <thead>
                  <tr>
                    {['Version', 'Platform', 'Download URL', 'Force Update', 'Min Supported', 'Status', 'Published'].map((h) => (
                      <th key={h} scope="col">{h}</th>
                    ))}
                    {writable && <th scope="col" className="!text-center">Actions</th>}
                  </tr>
                </thead>
                <tbody>
                  {versions.map((v) => (
                    <tr key={v.id}>
                      <td>
                        <div className="text-base font-extrabold text-ink">v{v.version}</div>
                        {v.release_notes && (
                          <div className="text-xs text-muted mt-0.5 max-w-[140px] truncate" title={v.release_notes}>{v.release_notes}</div>
                        )}
                      </td>
                      <td><PlatformBadge platform={v.platform} /></td>
                      <td><DownloadLink url={v.download_url} className="max-w-[180px]" /></td>
                      <td><ForceChip v={v} writable={writable} onToggle={handleToggleForce} /></td>
                      <td><MinBadge v={v} /></td>
                      <td><ActiveChip v={v} writable={writable} onToggle={handleToggleActive} /></td>
                      <td className="text-xs text-muted">
                        {publishedOn(v)}
                        <div className="mt-0.5">{v.created_by_email}</div>
                      </td>
                      {writable && <td>{rowActions(v)}</td>}
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>

            {/* Phones: one card per version. */}
            <ul className="md:hidden list-none m-0 p-3 border-t border-line flex flex-col gap-2.5">
              {versions.map((v) => (
                <li key={v.id} className="flex flex-col gap-2.5 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="text-base font-extrabold text-ink">v{v.version}</span>
                    <PlatformBadge platform={v.platform} />
                    <span className="ml-auto"><ActiveChip v={v} writable={writable} onToggle={handleToggleActive} /></span>
                  </div>
                  {v.release_notes && <div className="text-xs text-muted break-words">{v.release_notes}</div>}
                  <div className="flex flex-wrap items-center gap-2">
                    <ForceChip v={v} writable={writable} onToggle={handleToggleForce} />
                    <MinBadge v={v} />
                  </div>
                  <DownloadLink url={v.download_url} />
                  <div className="text-xs text-muted break-words">
                    {publishedOn(v)}{v.created_by_email ? ` Â· ${v.created_by_email}` : ''}
                  </div>
                  {writable && <div className="flex justify-end border-t border-line-soft pt-2">{rowActions(v)}</div>}
                </li>
              ))}
            </ul>

            {list.hasMore && (
              <div className="p-3.5 border-t border-line flex justify-center">
                <Button size="sm" busy={loadingMore} onClick={loadMore}>Load more</Button>
              </div>
            )}
          </>
        )}
      </Card>

      {/* Create / Edit Modal */}
      {showForm && writable && (
        <Modal
          title={editingVersion ? `Edit v${editingVersion.version}` : 'Publish New Version'}
          size="md"
          closeOnBackdrop={false}
          onClose={() => setShowForm(false)}
          footer={(
            <>
              <Button onClick={() => setShowForm(false)}>Cancel</Button>
              <Button
                variant="primary"
                icon={Download}
                busy={saving}
                disabled={saving || formIncomplete}
                onClick={handleSave}
              >
                {saving ? 'Saving...' : editingVersion ? 'Save Changes' : 'Publish Version'}
              </Button>
            </>
          )}
        >
          <p className="m-0 text-xs text-muted">
            {editingVersion ? 'Update version details below' : 'Fill in the details for the new app release'}
          </p>

          <div className="grid grid-cols-2 gap-3">
            <TextField
              label="Version *"
              placeholder="e.g. 2.1.0"
              value={form.version}
              disabled={!!editingVersion}
              onChange={(e) => editForm({ version: e.target.value })}
            />
            <SelectField
              label="Platform *"
              value={form.platform}
              disabled={!!editingVersion}
              onChange={(e) => editForm({ platform: e.target.value })}
            >
              <option value="all">All Platforms</option>
              <option value="android">Android</option>
              <option value="ios">iOS</option>
            </SelectField>
          </div>

          <TextField
            type="url"
            label="Download URL *"
            placeholder="https://play.google.com/store/apps/..."
            value={form.download_url}
            onChange={(e) => editForm({ download_url: e.target.value })}
            hint="Play Store link, App Store link, or direct APK URL."
          />

          <TextField
            label="Min Supported Version"
            placeholder="e.g. 1.5.0 (optional)"
            value={form.min_supported_version}
            onChange={(e) => editForm({ min_supported_version: e.target.value })}
            hint={`While this version is active, users below this version are force-updated regardless of the force flag.${editingVersion ? ' Leave empty to clear it.' : ''}`}
          />

          <TextArea
            label="Release Notes"
            rows={3}
            placeholder="What's new in this version..."
            value={form.release_notes}
            onChange={(e) => editForm({ release_notes: e.target.value })}
          />

          {/* Force Update Toggle */}
          <div
            className={`p-3.5 rounded-xl border cursor-pointer select-none ${form.is_force_update ? 'border-red-line bg-red-container' : 'border-line bg-hover'}`}
            onClick={() => editForm({ is_force_update: !form.is_force_update })}
          >
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-3 min-w-0">
                <AlertTriangle size={18} aria-hidden="true" className={`flex-shrink-0 ${form.is_force_update ? 'text-red' : 'text-muted'}`} />
                <div className="min-w-0">
                  <div className={`text-sm font-bold ${form.is_force_update ? 'text-red-deep' : 'text-ink'}`}>Force Update</div>
                  <div className="text-xs text-muted mt-0.5">Block users on older versions until they update</div>
                </div>
              </div>
              <div className={`w-11 h-6 rounded-full relative flex-shrink-0 transition-colors ${form.is_force_update ? 'bg-red-fill' : 'bg-outline'}`}>
                <div className={`absolute top-0.5 w-5 h-5 bg-on-jade rounded-full shadow-sm transition-all ${form.is_force_update ? 'left-5' : 'left-0.5'}`} />
              </div>
            </div>
          </div>

          {/* Force Update Warning */}
          {form.is_force_update && (
            <div className="bg-red-container text-red-deep rounded-xl p-3 flex items-start gap-2.5">
              <AlertCircle size={16} aria-hidden="true" className="text-red mt-0.5 flex-shrink-0" />
              <p className="m-0 text-xs">
                <strong>Warning:</strong> Force update will block all users on versions older than this one from using the app â€” even if a newer optional version exists. Use only for critical security fixes or breaking changes.
              </p>
            </div>
          )}

          {touched && formIncomplete && (
            <p role="alert" className="m-0 px-3 py-2 rounded-xl bg-gold-container text-gold text-xs font-medium">Version and Download URL are required.</p>
          )}
        </Modal>
      )}
    </div>
  );
};

export default AppVersionManagement;
