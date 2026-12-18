import { useState } from 'react';
import { apiRequest, errorMessage } from './api';
import { useNotify } from './ui';
import { Button, Card, PageHeader, TextField } from './kit';

const updateProfile = (token, data) => apiRequest('/api/admin/me', { token, method: 'PUT', body: data });
const changePassword = (token, data) => apiRequest('/api/admin/change-password', { token, method: 'PUT', body: data });

const EMPTY_PASSWORD_FORM = { current_password: '', new_password: '', confirm_password: '' };
const PASSWORD_LABELS = { current_password: 'Current Password', new_password: 'New Password', confirm_password: 'Confirm Password' };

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
    <div className="animate-slideIn flex flex-col gap-6 max-w-4xl">
      <PageHeader title="Admin Settings" description="Manage your profile and security settings" />
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 md:gap-6 items-start">
        <Card title="Profile Details">
          <form onSubmit={handleProfileUpdate} className="flex flex-col gap-4">
            <TextField label="Full Name" type="text" value={profileForm.name} onChange={(e) => setProfileForm({...profileForm, name: e.target.value})} />
            <TextField label="Email Address" type="email" value={profileForm.email} onChange={(e) => setProfileForm({...profileForm, email: e.target.value})}
              hint="Note: Changing your email will require you to log in again." />
            <div>
              <Button type="submit" variant="primary" busy={loading.profile}>Update Profile</Button>
            </div>
          </form>
        </Card>

        <Card title="Security">
          <form onSubmit={handlePasswordChange} className="flex flex-col gap-4">
            {['current_password', 'new_password', 'confirm_password'].map((field) => (
              <TextField key={field} label={PASSWORD_LABELS[field]} type="password" value={passwordForm[field]}
                error={field === 'confirm_password' && passwordMismatch ? "New passwords don't match" : null}
                onChange={(e) => setPasswordForm({...passwordForm, [field]: e.target.value})} />
            ))}
            <div>
              <Button type="submit" variant="primary" busy={loading.password} disabled={passwordInvalid}>Change Password</Button>
            </div>
          </form>
        </Card>
      </div>
    </div>
  );
};

export default ProfileSettings;
