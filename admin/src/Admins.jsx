import { useState, useEffect, useRef } from 'react';
import { ChevronDown, Trash2, Users, UserPlus } from 'lucide-react';
import { apiRequest, errorMessage, changeAdminRole, sendAdminResetCode, ApiError } from './api';
import { useConfirm, useNotify } from './ui';
import { fmtDay, fmtWhen } from './yangonTime';
import {
  ROLE_LABELS, ROLE_RANK, ROLE_TONE, adminCountText, createFormProblem, roleLabel,
} from './adminsShared';
import { personInitials } from './people';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, IconButton, PageHeader, ReloadButton, SelectField, Skeleton, TextField, cx, errorClass, selectClass,
} from './kit';

const enc = encodeURIComponent;
const EMPTY_ADMIN_FORM = { name: '', email: '', password: '', role: 'admin' };

const getAdmins = (token) => apiRequest('/api/admin/admins', { token });
const createAdmin = (token, data) => apiRequest('/api/admin/admins', { token, method: 'POST', body: data });
const deleteAdmin = (token, adminId) => apiRequest(`/api/admin/admins/${enc(adminId)}`, { token, method: 'DELETE' });

const RESET_REASONS = {
  recent: 'a code was sent a moment ago',
  hourly_limit: 'too many codes were sent in the last hour',
  locked: 'the account is locked after wrong codes',
};

const lastSignIn = (iso) => (iso ? fmtWhen(iso) : 'Never');

function Avatar({ name, email }) {
  return (
    <span aria-hidden="true" className="flex-shrink-0 w-8 h-8 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-[11px] font-extrabold">
      {personInitials(name, email)}
    </span>
  );
}

/** Name (with a "You" pill for your own row) over the email. */
function AdminCell({ adm, own }) {
  return (
    <div className="flex items-center gap-2.5 min-w-0">
      <Avatar name={adm.name} email={adm.email} />
      <div className="flex flex-col gap-px min-w-0">
        <span className="font-bold text-ink flex flex-wrap items-center gap-1.5 min-w-0 break-words">
          {adm.name}
          {own && <Badge tone="grey">You</Badge>}
        </span>
        <span className="text-xs text-muted break-all">{adm.email}</span>
      </div>
    </div>
  );
}

const Admins = ({ token, currentAdmin }) => {
  const [refreshKey, setRefreshKey] = useState(0);
  const [list, setList] = useState({ key: null, items: [], error: null });
  const [form, setForm] = useState(EMPTY_ADMIN_FORM);
  const [touched, setTouched] = useState(false); // the admin has typed in the form
  const [creating, setCreating] = useState(false);
  const formRef = useRef(null);
  const askConfirm = useConfirm();
  const notify = useNotify();

  const loading = list.key !== refreshKey;

  useEffect(() => {
    let cancelled = false;
    getAdmins(token)
      .then((data) => {
        if (cancelled) return;
        setList({ key: refreshKey, items: Array.isArray(data) ? data : [], error: null });
      })
      .catch((err) => {
        if (cancelled) return;
        console.error('Error loading data:', err);
        // A failed reload keeps the people already on screen, so a role change in flight is not hidden.
        setList((l) => ({ key: refreshKey, items: l.items, error: errorMessage(err, 'Failed to load data') }));
      });
    return () => { cancelled = true; };
  }, [token, refreshKey]);

  const reload = () => setRefreshKey((k) => k + 1);

  // The header's "Add admin" takes you to the form below.
  const goToForm = () => {
    formRef.current?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    document.getElementById('admin-add-name')?.focus({ preventScroll: true });
  };

  const editForm = (patch) => {
    setForm((f) => ({ ...f, ...patch }));
    setTouched(true);
  };

  const problem = createFormProblem(form);

  const handleCreate = async (e) => {
    e.preventDefault();
    if (problem) { setTouched(true); return; }
    setCreating(true);
    const sent = form;
    try {
      await createAdmin(token, sent);
      notify('success', `Admin ${sent.email} created.`);
      setForm(EMPTY_ADMIN_FORM);
      setTouched(false);
      reload();
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to create admin'));
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (adm) => {
    const done = await askConfirm({
      title: `Remove ${adm.name} as an admin?`,
      message: `${adm.email} can no longer sign in to this panel. Their past actions stay in the Activity log.`,
      confirmLabel: 'Remove admin',
      tone: 'danger',
      errorText: 'Failed to delete admin',
      run: async () => {
        await deleteAdmin(token, adm.id);
        reload();
      },
    });
    if (done) notify('success', `Admin ${adm.email} deleted.`);
  };

  const handleRoleChange = async (adm, newRole) => {
    if (newRole === adm.role) return;
    const lower = (ROLE_RANK[newRole] || 0) < (ROLE_RANK[adm.role] || 0);
    const done = await askConfirm({
      title: `Change ${adm.email}'s role?`,
      message: `${roleLabel(adm.role)} → ${roleLabel(newRole)}. It applies at once.`,
      confirmLabel: 'Change role',
      tone: lower ? 'danger' : 'warning',
      errorText: 'Failed to change the role',
      run: async () => {
        const updated = await changeAdminRole(token, adm.id, newRole);
        setList((l) => ({ ...l, items: l.items.map((a) => (a.id === adm.id ? { ...a, ...updated } : a)) }));
      },
    });
    if (done) notify('success', `${adm.email} is now ${roleLabel(newRole)}.`);
  };

  const handleSendCode = async (adm) => {
    const done = await askConfirm({
      title: `Send a password reset code to ${adm.email}?`,
      message: 'They get a code by email to set a new password; their current password keeps working until they do.',
      confirmLabel: 'Send code',
      tone: 'warning',
      errorText: 'Failed to send the reset code',
      run: async () => {
        try {
          await sendAdminResetCode(token, adm.id);
        } catch (err) {
          const d = err instanceof ApiError && err.detail && typeof err.detail === 'object' ? err.detail : null;
          if (d && d.code === 'reset_code_not_sent') {
            const why = RESET_REASONS[d.reason] || d.message || 'it was not allowed right now';
            throw new Error(`Not sent: ${why}.${d.retry_at ? ` Try again after ${fmtWhen(d.retry_at)}.` : ''}`);
          }
          throw err;
        }
      },
    });
    if (done) notify('success', `Reset code sent to ${adm.email}.`);
  };

  const admins = list.items;

  const roleCell = (adm, own) => (own ? (
    <Badge tone={ROLE_TONE[adm.role] || 'grey'}>{roleLabel(adm.role)}</Badge>
  ) : (
    <div className="relative inline-block">
      <label htmlFor={`role-${adm.id}`} className="sr-only">Role for {adm.name}</label>
      <select id={`role-${adm.id}`} value={adm.role} onChange={(e) => handleRoleChange(adm, e.target.value)}
        className={cx(selectClass, '!h-8 !w-auto !text-[13px] !font-semibold cursor-pointer')}>
        {Object.entries(ROLE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <ChevronDown size={14} aria-hidden="true" className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-muted" />
    </div>
  ));

  const actionCell = (adm, own) => (!own ? (
    <>
      <Button size="sm" onClick={() => handleSendCode(adm)}>Send reset code</Button>
      <IconButton size="sm" icon={Trash2} label={`Delete ${adm.name}`} onClick={() => handleDelete(adm)} className="!text-red" />
    </>
  ) : (
    <span className="text-[13px] text-muted font-medium">Your account</span>
  ));

  const shown = !(list.error && !loading && admins.length === 0);

  return (
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader
        group="Owner"
        title="Admins"
        description="Who can use this panel and what they are allowed to change."
        actions={(
          <>
            <Button variant="primary" icon={UserPlus} onClick={goToForm}>Add admin</Button>
            <ReloadButton onClick={reload} loading={loading} />
          </>
        )}
      />

      {list.error && !loading && <ErrorState title={list.error} onRetry={reload} />}

      {shown && (
        <Card title="Admins" subtitle={adminCountText(admins.length) || undefined} padded={false}>
          {loading && admins.length === 0 ? (
            <div aria-busy="true" aria-label="Loading admins" className="flex flex-col gap-3 p-5">
              <Skeleton className="h-4 w-1/3" />
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          ) : admins.length === 0 ? (
            <div className="p-4 pt-0"><EmptyState icon={Users} title="No admins found" /></div>
          ) : (
            <>
              <div className="hidden md:block border-t border-line">
                <DataTable minWidth={860} aria-label="Admins">
                  <thead>
                    <tr>
                      <th scope="col">Admin</th>
                      <th scope="col">Role</th>
                      <th scope="col">Last sign-in</th>
                      <th scope="col">Added</th>
                      <th scope="col" className="!text-right"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {admins.map((adm) => {
                      const own = adm.id === currentAdmin.id;
                      return (
                        <tr key={adm.id}>
                          <td><AdminCell adm={adm} own={own} /></td>
                          <td>{roleCell(adm, own)}</td>
                          <td className="whitespace-nowrap">{lastSignIn(adm.last_login)}</td>
                          <td className="whitespace-nowrap">{fmtDay(adm.created_at)}</td>
                          <td><div className="flex items-center justify-end gap-2">{actionCell(adm, own)}</div></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </DataTable>
              </div>

              {/* Phones: one card per admin (PhoneAdmins). */}
              <ul className="md:hidden list-none m-0 p-3 flex flex-col gap-2.5 border-t border-line">
                {admins.map((adm) => {
                  const own = adm.id === currentAdmin.id;
                  return (
                    <li key={adm.id} className="flex flex-col gap-3 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                      <div className="flex items-start justify-between gap-2.5 min-w-0">
                        <AdminCell adm={adm} own={own} />
                        {roleCell(adm, own)}
                      </div>
                      <div className="text-xs text-muted flex flex-wrap gap-x-3 gap-y-1">
                        <span>Last sign-in {lastSignIn(adm.last_login)}</span>
                        <span>Added {fmtDay(adm.created_at)}</span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">{actionCell(adm, own)}</div>
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </Card>
      )}

      <div className="flex flex-wrap items-start gap-4">
        <div className="flex-[2_1_520px] min-w-0">
          <Card title="Add an admin" subtitle="They can change the password after they sign in." id="add-admin">
            <form ref={formRef} onSubmit={handleCreate} noValidate className="flex flex-col gap-4">
              <div className="grid grid-cols-[repeat(auto-fit,minmax(min(220px,100%),1fr))] gap-4">
                <TextField id="admin-add-name" label="Full name" type="text" placeholder="Phyo Wai" value={form.name} disabled={creating}
                  autoComplete="off" onChange={(e) => editForm({ name: e.target.value })} />
                <TextField label="Email" type="email" placeholder="name@pahtama.com" value={form.email} disabled={creating}
                  autoComplete="off" onChange={(e) => editForm({ email: e.target.value })} />
                <TextField label="Temporary password" type="password" placeholder="At least 8 characters" value={form.password} disabled={creating}
                  autoComplete="new-password" onChange={(e) => editForm({ password: e.target.value })} />
                <SelectField label="Role" value={form.role} disabled={creating} onChange={(e) => editForm({ role: e.target.value })}>
                  {Object.entries(ROLE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </SelectField>
              </div>
              {touched && problem && <p role="alert" className={`m-0 ${errorClass}`}>{problem}</p>}
              <div>
                <Button type="submit" variant="primary" icon={UserPlus} busy={creating} disabled={!!problem}>
                  {creating ? 'Adding...' : 'Add admin'}
                </Button>
              </div>
            </form>
          </Card>
        </div>
        <div className="flex-[1_1_300px] min-w-0">
          <Card title="What each role can do">
            <div className="flex flex-col gap-3 min-w-0">
              {[
                ['moderator', 'Sees everything except the Owner pages. Cannot change anything except their own account.'],
                ['admin', 'Can change users, plans, texts and app settings.'],
                ['super_admin', 'Everything, plus Money, Admins and the Activity log.'],
              ].map(([role, text]) => (
                <div key={role} className="flex gap-2.5 items-start">
                  <Badge tone={ROLE_TONE[role]} className="flex-shrink-0">{roleLabel(role)}</Badge>
                  <span className="text-[13px] leading-[1.45] text-body">{text}</span>
                </div>
              ))}
            </div>
            <p className="m-0 text-[13px] font-medium leading-normal text-muted">Change someone&rsquo;s role from the Role box in the list above.</p>
          </Card>
        </div>
      </div>
    </div>
  );
};

export default Admins;
