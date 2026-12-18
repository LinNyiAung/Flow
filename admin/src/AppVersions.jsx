import { useState, useEffect } from 'react';
import {
  Smartphone, Plus, Edit2, Download, AlertTriangle, Trash2, AlertCircle, ExternalLink, Info,
} from 'lucide-react';
import {
  getAppVersions, createAppVersion, updateAppVersion, deleteAppVersion,
  errorMessage, canWrite, isSuperAdmin,
} from './api';
import { useConfirm, useNotify } from './ui';
import { useDiscardClose } from './useDiscardClose';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, IconButton, Modal, PageHeader, ReloadButton, Segmented, SelectField, Skeleton, Switch, TextArea, TextField,
} from './kit';
import {
  platformSummary, filterByPlatform, platformLabel, releasedText, versionCounts,
} from './appVersionsShared';

const VERSIONS_PAGE_SIZE = 50;

const EMPTY_VERSION_FORM = {
  version: '',
  platform: 'all',
  download_url: '',
  release_notes: '',
  is_force_update: false,
  min_supported_version: '',
};

// The Update column: "Optional" in plain grey, "Forced" as a red badge. People who can write press it to flip it
// (the confirmation dialog still runs); a moderator only sees the word.
function UpdateChip({ v, writable, onToggle }) {
  const title = v.is_force_update
    ? (v.is_active ? `People on versions older than v${v.version} must update` : 'Not enforced: this version is off')
    : 'Optional update';
  const word = v.is_force_update ? <Badge tone="red">Forced</Badge> : <span className="text-muted">Optional</span>;
  return writable ? (
    <button
      type="button"
      onClick={() => onToggle(v)}
      title={`${title}. Press to change.`}
      aria-label={`Update for v${v.version} on ${platformLabel(v.platform)}: ${v.is_force_update ? 'Forced' : 'Optional'}. Press to change`}
      className="bg-transparent border-0 p-0 text-[inherit] font-[inherit] cursor-pointer rounded-lg hover:opacity-80 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
    >
      {word}
    </button>
  ) : (
    <span title={title}>{word}</span>
  );
}

// A small round link to the version's download page (shown to moderators too).
function DownloadIcon({ v }) {
  return (
    <a
      href={v.download_url}
      target="_blank"
      rel="noreferrer"
      aria-label={`Open download link for v${v.version}`}
      title={v.download_url}
      className="inline-flex items-center justify-center flex-shrink-0 w-7 h-7 rounded-full border border-outline bg-card text-jade hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade"
    >
      <ExternalLink size={13} aria-hidden="true" />
    </a>
  );
}

// The Status column: a switch and "Active" / "Off" for people who can write, "On Active" text for a moderator.
function StatusCell({ v, writable, onToggle }) {
  const label = v.is_active ? 'Active' : 'Off';
  return (
    <div className="flex items-center gap-2 min-w-0">
      {writable
        ? <Switch checked={v.is_active} label={`v${v.version} active`} onChange={() => onToggle(v)} />
        : <Badge tone={v.is_active ? 'jade' : 'grey'}>{v.is_active ? 'On' : 'Off'}</Badge>}
      <span className="text-[13px] text-body">{label}</span>
    </div>
  );
}

// One platform: its latest version and the version below which people must update.
function PlatformCard({ name, summary }) {
  const cell = (label, value) => (
    <div className="flex flex-col gap-1 min-w-0">
      <div className="text-[13px] font-semibold text-body">{label}</div>
      <div className="text-[28px] leading-tight font-extrabold tracking-[-0.5px] text-ink tabular-nums break-words">{value ?? '\u2014'}</div>
    </div>
  );
  return (
    <Card className="!py-[18px]">
      <div className="flex items-center gap-3 min-w-0">
        <span aria-hidden="true" className="w-9 h-9 rounded-[10px] bg-page border border-line inline-flex items-center justify-center text-body flex-shrink-0">
          <Smartphone size={18} />
        </span>
        <span className="text-[15px] font-bold text-ink">{name}</span>
      </div>
      <div className="grid grid-cols-2 gap-3">
        {cell('Latest', summary.latest)}
        {cell('Must update below', summary.mustUpdateBelow)}
      </div>
    </Card>
  );
}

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
  const requestClose = useDiscardClose(touched, () => setShowForm(false), 'You have typed a version that is not saved yet.');

  const writable = canWrite(adminRole);
  // The list is always loaded whole; the All / Android / iOS control filters it here, so the two platform cards
  // above it stay right whichever one is picked.
  const queryKey = `${refreshKey}`;
  const loading = list.key !== queryKey;

  useEffect(() => {
    let cancelled = false;
    getAppVersions(token, { platform: '', skip: 0, limit: VERSIONS_PAGE_SIZE })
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
  }, [token, queryKey]);

  const reload = () => setRefreshKey((k) => k + 1);

  const loadMore = async () => {
    const keyAtStart = queryKey;
    setLoadingMore(true);
    try {
      const data = await getAppVersions(token, { platform: '', skip: list.items.length, limit: VERSIONS_PAGE_SIZE });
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
      title: `Delete v${v.version} for ${platformName(v.platform)}?`,
      message: v.is_active
        ? 'It is on, so deleting it stops the app from offering or enforcing it. This cannot be undone.'
        : 'It is already off, so nobody is asked to update because of it. Deleting removes it from this list for good. This cannot be undone.',
      confirmLabel: 'Delete version',
      tone: 'danger',
      errorText: 'Failed to delete version',
      run: async () => {
        await deleteAppVersion(token, v.id);
        reload();
      },
    });
    if (done) notify('success', `Version ${v.version} deleted.`);
  };

  const all = list.items;
  const versions = filterByPlatform(all, platformFilter);

  const rowActions = (v) => (
    <div className="flex items-center justify-end gap-1.5">
      <IconButton label={`Edit v${v.version}`} icon={Edit2} size="sm" onClick={() => openEdit(v)} />
      {isSuperAdmin(adminRole) && (
        <IconButton label={`Delete v${v.version}`} icon={Trash2} size="sm" onClick={() => handleDelete(v)} className="!text-red" />
      )}
    </div>
  );

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="App"
        title="App versions"
        description="Tell the app which versions are current, and which versions must update before they can be used."
        actions={(
          <>
            <ReloadButton onClick={reload} loading={loading} />
            {writable && <Button variant="primary" icon={Plus} onClick={openCreate}>Publish new version</Button>}
          </>
        )}
      />

      {/* Latest version and minimum, per platform */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <PlatformCard name="Android" summary={platformSummary(all, 'android')} />
        <PlatformCard name="iOS" summary={platformSummary(all, 'ios')} />
        <Card className="md:col-span-2 !p-3.5">
          <div className="flex items-start gap-2.5 px-3.5 py-3 rounded-xl bg-blue-container text-blue text-[13px] font-medium leading-normal">
            <Info size={17} aria-hidden="true" className="flex-shrink-0 mt-0.5" />
            <div className="min-w-0">
              On start, the app checks the active versions for its platform and for All platforms. A person must update if any active
              version newer than theirs is marked <b>Forced</b>, or if theirs is below the minimum.
            </div>
          </div>
        </Card>
      </div>

      {/* Versions */}
      <Card
        padded={false}
        title="All versions"
        subtitle={versionCounts(all, list.hasMore)}
        actions={(
          <Segmented
            label="Platform"
            value={platformFilter}
            onChange={setPlatformFilter}
            options={[{ value: '', label: 'All' }, { value: 'android', label: 'Android' }, { value: 'ios', label: 'iOS' }, { value: 'all', label: 'All platforms' }]}
          />
        )}
      >
        {loading && all.length === 0 ? (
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
              title={all.length === 0 ? 'No versions published yet' : `No ${platformName(platformFilter)} versions`}
              text={all.length === 0 && writable ? 'Press "Publish new version" to get started.' : undefined}
            />
          </div>
        ) : (
          <>
            {/* Wide screens: the table. */}
            <div className="hidden md:block border-t border-line">
              <DataTable minWidth={820} aria-label="App versions">
                <thead>
                  <tr>
                    {['Version', 'Platform', 'Min supported', 'Update', 'Status', 'Released', 'Release notes'].map((h) => (
                      <th key={h} scope="col">{h}</th>
                    ))}
                    {writable && <th scope="col"><span className="sr-only">Actions</span></th>}
                  </tr>
                </thead>
                <tbody>
                  {versions.map((v) => (
                    <tr key={v.id}>
                      <td>
                        <span className="inline-flex items-center gap-2">
                          <span className="font-extrabold text-ink">v{v.version}</span>
                          {v.download_url && <DownloadIcon v={v} />}
                        </span>
                      </td>
                      <td>{platformLabel(v.platform)}</td>
                      <td>{v.min_supported_version || '\u2014'}</td>
                      <td><UpdateChip v={v} writable={writable} onToggle={handleToggleForce} /></td>
                      <td><StatusCell v={v} writable={writable} onToggle={handleToggleActive} /></td>
                      <td>
                        <div className="whitespace-nowrap">{releasedText(v.created_at)}</div>
                        {v.created_by_email && <div className="text-xs text-muted mt-0.5 break-all">{v.created_by_email}</div>}
                      </td>
                      <td>
                        {v.release_notes
                          ? <span className="text-ink block max-w-[260px] truncate" title={v.release_notes}>{v.release_notes}</span>
                          : <span className="text-muted">{'\u2014'}</span>}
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
                    {v.download_url && <DownloadIcon v={v} />}
                    <span className="text-[13px] text-body">{platformLabel(v.platform)}</span>
                    <span className="ml-auto"><StatusCell v={v} writable={writable} onToggle={handleToggleActive} /></span>
                  </div>
                  {v.release_notes && <div className="text-xs text-muted break-words">{v.release_notes}</div>}
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] text-body">
                    <UpdateChip v={v} writable={writable} onToggle={handleToggleForce} />
                    <span>Min supported {v.min_supported_version || '\u2014'}</span>
                    <span>{releasedText(v.created_at)}{v.created_by_email ? ` \u00b7 ${v.created_by_email}` : ''}</span>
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
          title={editingVersion ? `Edit v${editingVersion.version}` : 'Publish new version'}
          size="md"
          onClose={requestClose}
          footer={(
            <>
              <Button onClick={requestClose}>Cancel</Button>
              <Button
                variant="primary"
                icon={Download}
                busy={saving}
                disabled={saving || formIncomplete}
                onClick={handleSave}
              >
                {saving ? 'Saving...' : editingVersion ? 'Save changes' : 'Publish version'}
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
              <option value="all">All platforms</option>
              <option value="android">Android</option>
              <option value="ios">iOS</option>
            </SelectField>
          </div>

          <TextField
            type="url"
            label="Download link *"
            placeholder="https://play.google.com/store/apps/..."
            value={form.download_url}
            onChange={(e) => editForm({ download_url: e.target.value })}
            hint="Play Store link, App Store link, or a direct APK link."
          />

          <TextField
            label="Min supported version"
            placeholder="e.g. 1.5.0 (optional)"
            value={form.min_supported_version}
            onChange={(e) => editForm({ min_supported_version: e.target.value })}
            hint={`While this version is active, users below this version are force-updated regardless of the force flag.${editingVersion ? ' Leave empty to clear it.' : ''}`}
          />

          <TextArea
            label="Release notes"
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
                  <div className={`text-sm font-bold ${form.is_force_update ? 'text-red-deep' : 'text-ink'}`}>Force update</div>
                  <div className="text-xs text-muted mt-0.5">Block people on older versions until they update.</div>
                </div>
              </div>
              <div className={`w-10 h-6 rounded-full relative flex-shrink-0 transition-colors ${form.is_force_update ? 'bg-red-fill' : 'bg-outline'}`}>
                <div className={`absolute top-0.5 w-5 h-5 bg-on-jade rounded-full shadow-sm transition-all ${form.is_force_update ? 'left-[18px]' : 'left-0.5'}`} />
              </div>
            </div>
          </div>

          {/* Force Update Warning */}
          {form.is_force_update && (
            <div className="bg-red-container text-red-deep rounded-xl p-3 flex items-start gap-2.5">
              <AlertCircle size={16} aria-hidden="true" className="text-red mt-0.5 flex-shrink-0" />
              <p className="m-0 text-xs">
                <strong>Warning:</strong> Force update will block all users on versions older than this one from using the app — even if a newer optional version exists. Use only for critical security fixes or breaking changes.
              </p>
            </div>
          )}

          {touched && formIncomplete && (
            <p role="alert" className="m-0 px-3 py-2 rounded-xl bg-gold-container text-gold text-xs font-medium">Version and download link are required.</p>
          )}
        </Modal>
      )}
    </div>
  );
};

export default AppVersionManagement;
