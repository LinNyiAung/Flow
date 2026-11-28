import { useState } from 'react';
import { Users, Lock, RefreshCw } from 'lucide-react';
import { apiRequest, errorMessage } from './api';
import { useNotify } from './ui';

const updateProfile = (token, data) => apiRequest('/api/admin/me', { token, method: 'PUT', body: data });
const changePassword = (token, data) => apiRequest('/api/admin/change-password', { token, method: 'PUT', body: data });

const EMPTY_PASSWORD_FORM = { current_password: '', new_password: '', confirm_password: '' };

const ProfileSettings = ({ token, admin, onUpdateAdmin, onTokenRotated, onLogout }) => {
  const [profileForm, setProfileForm] = useState({ name: admin.name, email: admin.email });
  const [passwordForm, setPasswordForm] = useState(EMPTY_PASSWORD_FORM);
  const [loading, setLoading] = useState({ profile: false, password: false });
  const notify = useNotify();

  // The mismatch shows once the admin has typed in the confirmation; the button stays disabled until the form can be sent.
  const passwordMismatch = passwordForm.confirm_password !== '' && passwordForm.new_password !== passwordForm.confirm_password;
  const passwordIncomplete = Object.values(passwordForm).some((v) => v === '');
  const passwordInvalid = passwordMismatch || passwordIncomplete;

  const handleProfileUpdate = async (e) => {
    e.preventDefault();
    setLoading(prev => ({ ...prev, profile: true }));
    try {
      const updated = await updateProfile(token, profileForm);
      if (updated.email !== admin.email) {
        // Signs out; the sign-in page shows this message.
        onLogout('Email updated. Please log in again.');
      } else {
        onUpdateAdmin(updated);
        notify('success', 'Profile updated.');
      }
    } catch (error) { notify('error', errorMessage(error, 'Failed to update profile')); }
    finally { setLoading(prev => ({ ...prev, profile: false })); }
  };

  const handlePasswordChange = async (e) => {
    e.preventDefault();
    if (passwordInvalid) return;
    setLoading(prev => ({ ...prev, password: true }));
    try {
      const data = await changePassword(token, passwordForm);
      // The server revokes the old session token and returns a fresh one.
      if (data?.access_token) onTokenRotated?.(data.access_token);
      notify('success', 'Password changed.');
      setPasswordForm(EMPTY_PASSWORD_FORM);
    } catch (error) { notify('error', errorMessage(error, 'Failed to change password')); }
    finally { setLoading(prev => ({ ...prev, password: false })); }
  };

  return (
    <div className="animate-slideIn max-w-4xl">
      <div className="mb-8 mt-2 md:mt-0">
        <h1 className="text-3xl md:text-4xl font-bold mb-2 bg-gradient-to-br from-slate-100 to-slate-400 bg-clip-text text-transparent">Admin Settings</h1>
        <p className="text-slate-400 font-medium text-sm md:text-base">Manage your profile and security settings</p>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 rounded-2xl border border-white/5 p-6 md:p-8">
          <div className="flex items-center gap-3 mb-6">
            <div className="w-10 h-10 bg-blue-500/10 rounded-lg flex items-center justify-center"><Users size={20} className="text-blue-500" /></div>
            <h2 className="text-xl font-bold text-slate-100">Profile Details</h2>
          </div>
          <form onSubmit={handleProfileUpdate} className="space-y-5">
            <div>
              <label className="block text-slate-300 text-sm font-semibold mb-2">Full Name</label>
              <input type="text" value={profileForm.name} onChange={(e) => setProfileForm({...profileForm, name: e.target.value})}
                className="w-full px-4 py-3.5 bg-slate-900/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none focus:border-blue-500 focus:bg-slate-900/80 transition-all" />
            </div>
            <div>
              <label className="block text-slate-300 text-sm font-semibold mb-2">Email Address</label>
              <input type="email" value={profileForm.email} onChange={(e) => setProfileForm({...profileForm, email: e.target.value})}
                className="w-full px-4 py-3.5 bg-slate-900/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none focus:border-blue-500 focus:bg-slate-900/80 transition-all" />
              <p className="text-xs text-amber-500/80 mt-2">Note: Changing your email will require you to log in again.</p>
            </div>
            <button type="submit" disabled={loading.profile}
              className="w-full py-3.5 bg-blue-500 hover:bg-blue-600 text-white rounded-xl font-semibold transition-colors flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed">
              {loading.profile ? <RefreshCw size={18} className="animate-spin" /> : 'Update Profile'}
            </button>
          </form>
        </div>

        <div className="bg-gradient-to-br from-slate-800/60 to-slate-700/30 rounded-2xl border border-white/5 p-6 md:p-8">
          <div className="flex items-center gap-3 mb-6">
            <div className="w-10 h-10 bg-violet-500/10 rounded-lg flex items-center justify-center"><Lock size={20} className="text-violet-500" /></div>
            <h2 className="text-xl font-bold text-slate-100">Security</h2>
          </div>
          <form onSubmit={handlePasswordChange} className="space-y-5">
            {['current_password', 'new_password', 'confirm_password'].map((field) => (
              <div key={field}>
                <label className="block text-slate-300 text-sm font-semibold mb-2 capitalize">{field.replace(/_/g, ' ')}</label>
                <input type="password" value={passwordForm[field]} onChange={(e) => setPasswordForm({...passwordForm, [field]: e.target.value})}
                  className="w-full px-4 py-3.5 bg-slate-900/50 border border-slate-600/30 rounded-xl text-slate-100 text-[15px] outline-none focus:border-violet-500 focus:bg-slate-900/80 transition-all" />
              </div>
            ))}
            {passwordMismatch && <p className="text-sm text-red-400">New passwords don't match</p>}
            <button type="submit" disabled={loading.password || passwordInvalid}
              className="w-full py-3.5 bg-violet-500 hover:bg-violet-600 text-white rounded-xl font-semibold transition-colors flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed">
              {loading.password ? <RefreshCw size={18} className="animate-spin" /> : 'Change Password'}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
};

export default ProfileSettings;
