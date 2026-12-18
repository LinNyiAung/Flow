import { useState, useEffect } from 'react';
import { Shield, Crown, Trash2, KeyRound, Users } from 'lucide-react';
import { apiRequest, errorMessage, changeAdminRole, sendAdminResetCode, ApiError } from './api';
import { useConfirm, useNotify } from './ui';
import {
  Badge, Button, Card, DataTable, EmptyState, ErrorState, Modal, PageHeader, Skeleton, TextField, cx, errorClass, labelClass, selectClass,
} from './kit';

const enc = encodeURIComponent;
const EMPTY_ADMIN_FORM = { name: '', email: '', password: '', role: 'admin' };

const getAdmins = (token) => apiRequest('/api/admin/admins', { token });
const createAdmin = (token, data) => apiRequest('/api/admin/admins', { token, method: 'POST', body: data });
const deleteAdmin = (token, adminId) => apiRequest(`/api/admin/admins/${enc(adminId)}`, { token, method: 'DELETE' });

const ROLE_LABELS = { super_admin: 'Super admin', admin: 'Admin', moderator: 'Moderator' };
const ROLE_RANK = { super_admin: 3, admin: 2, moderator: 1 };
const ROLE_TONE = { super_admin: 'gold', admin: 'jade', moderator: 'blue' };
const roleLabel = (role) => ROLE_LABELS[role] || String(role || '');
const RESET_REASONS = {
  recent: 'a code was sent a moment ago',
  hourly_limit: 'too many codes were sent in the last hour',
  locked: 'the account is locked after wrong codes',
};
const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '');
const fmtLastLogin = (iso) => (iso ? new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'Never');
const fmtCreated = (iso) => (iso ? new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '');

const CREATE_ROLES = [
  { value: 'moderator', label: 'Moderator', desc: 'Read-only access' },
  { value: 'admin', label: 'Admin', desc: 'Full access' },
  { value: 'super_admin', label: 'Super Admin', desc: 'All privileges' },
];

/** The first reason the create-admin form can't be sent yet, or null when it can. */
const createFormProblem = (form) => {
  if (!form.name.trim() || !form.email.trim() || !form.password.trim()) return 'Please fill in all fields';
  if (form.password.length < 8) return 'Password must be at least 8 characters';
  return null;
};

function Avatar({ name }) {
  return (
    <span aria-hidden="true" className="flex-shrink-0 w-9 h-9 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-xs font-extrabold">
      {(name || '?').charAt(0).toUpperCase()}
    </span>
  );
}

const Admins = ({ token, currentAdmin }) => {
  const [refreshKey, setRefreshKey] = useState(0);
  const [list, setList] = useState({ key: null, items: [], error: null });
  const [showCreate, setShowCreate] = useState(false);
  const [form, setForm] = useState(EMPTY_ADMIN_FORM);
  const [touched, setTouched] = useState(false); // the admin has typed in the form
  const [creating, setCreating] = useState(false);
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
        setList({ key: refreshKey, items: [], error: errorMessage(err, 'Failed to load data') });
      });
    return () => { cancelled = true; };
  }, [token, refreshKey]);

  const reload = () => setRefreshKey((k) => k + 1);

  const openCreate = () => {
    setForm(EMPTY_ADMIN_FORM);
    setTouched(false);
    setShowCreate(true);
  };

  const editForm = (patch) => {
    setForm((f) => ({ ...f, ...patch }));
    setTouched(true);
  };

  const problem = createFormProblem(form);

  const handleCreate = async () => {
    if (problem) { setTouched(true); return; }
    setCreating(true);
    try {
      await createAdmin(token, form);
      notify('success', `Admin ${form.email} created.`);
      setShowCreate(false);
      reload();
    } catch (err) {
      notify('error', errorMessage(err, 'Failed to create admin'));
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (adm) => {
    const done = await askConfirm({
      title: `Delete admin ${adm.email}?`,
      message: 'They can no longer sign in to the panel.',
      confirmLabel: 'Delete',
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
    <select value={adm.role} onChange={(e) => handleRoleChange(adm, e.target.value)} aria-label={`Role of ${adm.email}`}
      className={cx(selectClass, '!h-8 !w-auto !text-[13px] !font-semibold cursor-pointer')}>
      {Object.entries(ROLE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select>
  ));

  const actionCell = (adm, own) => (!own ? (
    <>
      <Button size="sm" icon={KeyRound} onClick={() => handleSendCode(adm)}>Send reset code</Button>
      <Button size="sm" variant="danger" icon={Trash2} onClick={() => handleDelete(adm)}>Delete</Button>
    </>
  ) : (
    <span className="text-[13px] text-muted font-medium">Current User</span>
  ));

  return (
    <>
      <div className="animate-slideIn flex flex-col gap-6">
        <PageHeader
          group="Owner"
          title="Admin Management"
          description="Manage administrator accounts and permissions"
          actions={<Button variant="primary" icon={Shield} onClick={openCreate}>Create New Admin</Button>}
        />

        {list.error && !loading && <ErrorState title={list.error} onRetry={reload} />}

        <Card padded={false} className={list.error && !loading && admins.length === 0 ? 'hidden' : undefined}>
          {loading && admins.length === 0 ? (
            <div aria-busy="true" aria-label="Loading admins" className="flex flex-col gap-3 p-5">
              <Skeleton className="h-4 w-1/3" />
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          ) : admins.length === 0 ? (
            !list.error && <div className="p-4"><EmptyState icon={Users} title="No admins found" /></div>
          ) : (
            <>
              <div className="hidden md:block">
                <DataTable minWidth={900} aria-label="Admins">
                  <thead>
                    <tr>
                      <th scope="col">Admin</th>
                      <th scope="col">Email</th>
                      <th scope="col">Role</th>
                      <th scope="col">Last Login</th>
                      <th scope="col">Created</th>
                      <th scope="col" className="!text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {admins.map((adm) => {
                      const own = adm.id === currentAdmin.id;
                      return (
                        <tr key={adm.id}>
                          <td>
                            <div className="flex items-center gap-2.5 min-w-0">
                              <Avatar name={adm.name} />
                              <span className="font-bold text-ink flex items-center gap-1.5 min-w-0 break-words">
                                {adm.name}
                                {adm.role === 'super_admin' && <Crown size={15} aria-label="Super admin" className="text-gold flex-shrink-0" />}
                              </span>
                            </div>
                          </td>
                          <td className="break-all">{adm.email}</td>
                          <td>{roleCell(adm, own)}</td>
                          <td className="whitespace-nowrap">{fmtLastLogin(adm.last_login)}</td>
                          <td className="whitespace-nowrap">{fmtCreated(adm.created_at)}</td>
                          <td><div className="flex items-center justify-end gap-2">{actionCell(adm, own)}</div></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </DataTable>
              </div>

              {/* Phones: one card per admin (PhoneAdmins). */}
              <ul className="md:hidden list-none m-0 p-3 flex flex-col gap-2.5">
                {admins.map((adm) => {
                  const own = adm.id === currentAdmin.id;
                  return (
                    <li key={adm.id} className="flex flex-col gap-3 p-3.5 rounded-[14px] bg-card border border-line min-w-0">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <Avatar name={adm.name} />
                        <div className="flex flex-col gap-px min-w-0 flex-1">
                          <span className="font-bold text-ink flex items-center gap-1.5 min-w-0 break-words">
                            {adm.name}
                            {adm.role === 'super_admin' && <Crown size={15} aria-label="Super admin" className="text-gold flex-shrink-0" />}
                          </span>
                          <span className="text-xs text-muted break-all">{adm.email}</span>
                        </div>
                        {roleCell(adm, own)}
                      </div>
                      <div className="text-xs text-muted flex flex-wrap gap-x-3 gap-y-1">
                        <span>Last login {fmtLastLogin(adm.last_login)}</span>
                        <span>Created {fmtCreated(adm.created_at)}</span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">{actionCell(adm, own)}</div>
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </Card>
      </div>

      {showCreate && (
        <Modal
          title="Create New Admin"
          size="sm"
          closeOnBackdrop={false}
          onClose={() => { if (!creating) setShowCreate(false); }}
          footer={(
            <>
              <Button onClick={() => setShowCreate(false)} disabled={creating}>Cancel</Button>
              <Button variant="primary" icon={Shield} onClick={handleCreate} busy={creating} disabled={!!problem}>
                {creating ? 'Creating...' : 'Create Admin'}
              </Button>
            </>
          )}
        >
          {[{ label: 'Full Name', field: 'name', type: 'text', placeholder: 'Enter admin name...' },
            { label: 'Email Address', field: 'email', type: 'email', placeholder: 'Enter admin email...' },
            { label: 'Password', field: 'password', type: 'password', placeholder: 'Minimum 8 characters...' }].map(({ label, field, type, placeholder }) => (
            <TextField key={field} label={label} type={type} value={form[field]} placeholder={placeholder}
              onChange={(e) => editForm({ [field]: e.target.value })} />
          ))}
          <div className="flex flex-col gap-1.5">
            <span className={labelClass}>Role</span>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              {CREATE_ROLES.map((role) => (
                <button key={role.value} type="button" onClick={() => editForm({ role: role.value })} aria-pressed={form.role === role.value}
                  className={cx(
                    'p-3 rounded-xl border text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-jade',
                    form.role === role.value ? 'border-jade bg-jade-container text-jade' : 'border-outline bg-card text-body hover:bg-hover',
                  )}>
                  <div className="text-sm font-bold mb-0.5">{role.label}</div>
                  <div className="text-xs opacity-80">{role.desc}</div>
                </button>
              ))}
            </div>
          </div>
          {touched && problem && <p role="alert" className={`m-0 ${errorClass}`}>{problem}</p>}
        </Modal>
      )}
    </>
  );
};

export default Admins;
