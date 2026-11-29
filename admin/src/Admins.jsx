import { useState, useEffect } from 'react';
import { Shield, Crown, Trash2, RefreshCw, AlertCircle, KeyRound } from 'lucide-react';
import { apiRequest, errorMessage, changeAdminRole, sendAdminResetCode, ApiError } from './api';
import { useConfirm, useNotify } from './ui';

const enc = encodeURIComponent;
const EMPTY_ADMIN_FORM = { name: '', email: '', password: '', role: 'admin' };

const getAdmins = (token) => apiRequest('/api/admin/admins', { token });
const createAdmin = (token, data) => apiRequest('/api/admin/admins', { token, method: 'POST', body: data });
const deleteAdmin = (token, adminId) => apiRequest(`/api/admin/admins/${enc(adminId)}`, { token, method: 'DELETE' });

const ROLE_LABELS = { super_admin: 'Super admin', admin: 'Admin', moderator: 'Moderator' };
const ROLE_RANK = { super_admin: 3, admin: 2, moderator: 1 };
const roleLabel = (role) => ROLE_LABELS[role] || String(role || '');
const RESET_REASONS = {
  recent: 'a code was sent a moment ago',
  hourly_limit: 'too many codes were sent in the last hour',
  locked: 'the account is locked after wrong codes',
};
// From the lg breakpoint up the header and every row use this one grid, so the columns line up.
// Columns: Admin, Email (takes the rest), Role, Last login, Created, Actions.
const DESKTOP_GRID = 'lg:grid lg:grid-cols-[10rem_minmax(0,1fr)_8rem_6.5rem_6rem_14.5rem] lg:gap-x-3 lg:items-center';
const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '');

/** The first reason the create-admin form can't be sent yet, or null when it can. */
const createFormProblem = (form) => {
  if (!form.name.trim() || !form.email.trim() || !form.password.trim()) return 'Please fill in all fields';
  if (form.password.length < 8) return 'Password must be at least 8 characters';
  return null;
};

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

  return (
    <>
      <div className="animate-slideIn">
        <div className="mb-6 md:mb-8 mt-2 md:mt-0 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <h1 className="text-3xl md:text-4xl font-bold mb-2 bg-gradient-to-br from-slate-100 to-slate-400 bg-clip-text text-transparent">Admin Management</h1>
            <p className="text-slate-400 font-medium text-sm md:text-base">Manage administrator accounts and permissions</p>
          </div>
          <button onClick={openCreate} className="w-full md:w-auto px-6 py-3.5 bg-gradient-to-br from-blue-500 to-violet-500 rounded-xl text-white text-[15px] font-semibold flex items-center justify-center gap-2 hover:-translate-y-0.5 transition-transform shadow-lg shadow-blue-500/30">
            <Shield size={18} /> Create New Admin
          </button>
        </div>

        {list.error && !loading && (
          <div className="mb-6 p-4 bg-red-500/5 border border-red-500/20 rounded-2xl flex flex-col md:flex-row md:items-center gap-3">
            <AlertCircle size={20} className="text-red-400 flex-shrink-0" />
            <div className="flex-1 text-sm text-red-300">{list.error}</div>
            <button onClick={reload} className="px-4 py-2 bg-red-500/15 border border-red-500/30 rounded-lg text-red-300 text-sm font-semibold hover:bg-red-500/25 transition-colors flex items-center gap-2 self-start md:self-auto">
              <RefreshCw size={14} /> Retry
            </button>
          </div>
        )}

        <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 rounded-2xl border border-white/5 overflow-hidden">
          <div className={`hidden ${DESKTOP_GRID} px-6 py-4 bg-slate-900/50 border-b border-white/5 text-slate-400 text-xs font-semibold tracking-wider uppercase`}>
            <div>Admin</div>
            <div>Email</div>
            <div>Role</div>
            <div>Last Login</div>
            <div>Created</div>
            <div className="text-center">Actions</div>
          </div>
          {admins.map((adm, index) => {
            const own = adm.id === currentAdmin.id;
            return (
              <div key={adm.id} className={`flex flex-wrap items-center gap-x-4 gap-y-3 ${DESKTOP_GRID} px-4 md:px-6 py-5 border-b border-white/5 hover:bg-slate-800/50 transition-colors animate-slideIn`} style={{ animationDelay: `${index * 50}ms` }}>
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-11 h-11 flex-shrink-0 bg-gradient-to-br from-violet-500 to-pink-500 rounded-xl flex items-center justify-center text-white font-bold shadow-md">{(adm.name || '?').charAt(0).toUpperCase()}</div>
                  <div className="text-[15px] font-semibold text-slate-100 flex items-center gap-2 min-w-0 break-words">
                    {adm.name}
                    {adm.role === 'super_admin' && <Crown size={16} className="text-amber-500 flex-shrink-0" />}
                  </div>
                </div>
                <div className="basis-full lg:basis-auto min-w-0 text-sm text-slate-300 break-all">{adm.email}</div>
                <div>
                  {own ? (
                    <div className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[13px] font-semibold border ${adm.role === 'super_admin' ? 'bg-amber-500/15 border-amber-500/30 text-amber-500' : adm.role === 'admin' ? 'bg-violet-500/15 border-violet-500/30 text-violet-400' : 'bg-blue-500/15 border-blue-500/30 text-blue-400'}`}>
                      {roleLabel(adm.role)}
                    </div>
                  ) : (
                    <select value={adm.role} onChange={(e) => handleRoleChange(adm, e.target.value)} aria-label={`Role of ${adm.email}`}
                      className="px-3 py-2 bg-slate-800/60 border border-slate-600/40 rounded-lg text-slate-100 text-[13px] font-semibold outline-none focus:border-blue-500">
                      {Object.entries(ROLE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                  )}
                </div>
                <div className="text-sm text-slate-400">
                  <span className="lg:hidden text-slate-500 mr-1">Last login</span>
                  {adm.last_login ? new Date(adm.last_login).toLocaleDateString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'Never'}
                </div>
                <div className="text-sm text-slate-400">
                  <span className="lg:hidden text-slate-500 mr-1">Created</span>
                  {adm.created_at ? new Date(adm.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : ''}
                </div>
                <div className="basis-full lg:basis-auto flex flex-wrap lg:flex-nowrap items-center lg:justify-center gap-2">
                  {!own ? (
                    <>
                      <button onClick={() => handleSendCode(adm)} className="inline-flex items-center gap-1.5 px-3 py-2 whitespace-nowrap bg-blue-500/15 border border-blue-500/30 rounded-lg text-blue-400 text-[13px] font-semibold hover:bg-blue-500/25 transition-colors">
                        <KeyRound size={14} /> Send reset code
                      </button>
                      <button onClick={() => handleDelete(adm)} className="inline-flex items-center gap-1.5 px-3 py-2 whitespace-nowrap bg-red-500/15 border border-red-500/30 rounded-lg text-red-400 text-[13px] font-semibold hover:bg-red-500/25 transition-colors">
                        <Trash2 size={14} /> Delete
                      </button>
                    </>
                  ) : (
                    <span className="text-[13px] text-slate-500 font-medium">Current User</span>
                  )}
                </div>
              </div>
            );
          })}
          {admins.length === 0 && !loading && !list.error && <div className="p-16 text-center text-slate-400">No admins found</div>}
        </div>
      </div>

      {showCreate && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-50 animate-fadeIn p-4" onClick={() => !creating && setShowCreate(false)}>
          <div className="bg-gradient-to-br from-slate-800 to-slate-700 rounded-3xl p-6 md:p-10 max-w-lg w-full border border-white/10 shadow-2xl animate-slideIn max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-3 mb-8">
              <div className="w-12 h-12 bg-gradient-to-br from-blue-500 to-violet-500 rounded-xl flex items-center justify-center flex-shrink-0"><Shield size={24} className="text-white" /></div>
              <h2 className="text-2xl font-bold text-slate-100">Create New Admin</h2>
            </div>
            <div className="space-y-5 mb-8">
              {[{ label: 'Full Name', field: 'name', type: 'text', placeholder: 'Enter admin name...' },
                { label: 'Email Address', field: 'email', type: 'email', placeholder: 'Enter admin email...' },
                { label: 'Password', field: 'password', type: 'password', placeholder: 'Minimum 8 characters...' }].map(({ label, field, type, placeholder }) => (
                <div key={field}>
                  <label className="block text-slate-300 text-sm font-semibold mb-2">{label}</label>
                  <input type={type} value={form[field]} placeholder={placeholder}
                    onChange={(e) => editForm({ [field]: e.target.value })}
                    className="w-full px-4 py-3.5 bg-slate-800/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none transition-all focus:border-blue-500 focus:bg-slate-800/80" />
                </div>
              ))}
              <div>
                <label className="block text-slate-300 text-sm font-semibold mb-3">Role</label>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  {[{ value: 'moderator', label: 'Moderator', desc: 'Read-only access' }, { value: 'admin', label: 'Admin', desc: 'Full access' }, { value: 'super_admin', label: 'Super Admin', desc: 'All privileges' }].map(role => (
                    <button key={role.value} onClick={() => editForm({ role: role.value })}
                      className={`p-3 rounded-xl border-2 transition-all text-left ${form.role === role.value ? 'border-blue-500 bg-blue-500/10 text-blue-400' : 'border-slate-600/30 bg-slate-800/50 text-slate-400 hover:border-slate-500/50'}`}>
                      <div className="text-sm font-bold mb-1">{role.label}</div>
                      <div className="text-xs opacity-70">{role.desc}</div>
                    </button>
                  ))}
                </div>
              </div>
              {touched && problem && <p className="text-sm text-red-400">{problem}</p>}
            </div>
            <div className="flex gap-3">
              <button onClick={() => setShowCreate(false)} disabled={creating} className="flex-1 p-3.5 bg-slate-500/20 border border-slate-500/30 rounded-xl text-slate-400 text-sm font-semibold hover:bg-slate-500/30 transition-colors disabled:opacity-50">Cancel</button>
              <button onClick={handleCreate} disabled={creating || !!problem}
                className={`flex-1 p-3.5 rounded-xl text-white text-sm font-semibold transition-all flex items-center justify-center gap-2 ${creating || problem ? 'bg-slate-600 cursor-not-allowed' : 'bg-gradient-to-br from-blue-500 to-violet-500 hover:-translate-y-0.5 shadow-lg shadow-blue-500/30'}`}>
                {creating ? <><RefreshCw size={16} className="animate-spin" />Creating...</> : <><Shield size={16} />Create Admin</>}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
};

export default Admins;
