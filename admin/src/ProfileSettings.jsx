import { lazy, Suspense, useState } from 'react';
import { apiRequest, canWrite, errorMessage } from './api';
import { useNotify } from './ui';
import { roleLabel } from './adminsShared';
import { personInitials } from './people';
import { Button, Card, PageHeader, Skeleton, TextField } from './kit';

// Loaded when Settings opens for a write role: keeps the main bundle small.
const TagsSettings = lazy(() => import('./TagsSettings'));

const updateProfile = (token, data) => apiRequest('/api/admin/me', { token, method: 'PUT', body: data });
const changePassword = (token, data) => apiRequest('/api/admin/change-password', { token, method: 'PUT', body: data });

const EMPTY_PASSWORD_FORM = { current_password: '', new_password: '', confirm_password: '' };
const PASSWORD_LABELS = { current_password: 'Current password', new_password: 'New password', confirm_password: 'Repeat new password' };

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
    <div className="animate-slideIn flex flex-col gap-6">
      <PageHeader title="Your account" description="Your name, email and password for this panel." />
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(340px,100%),1fr))] gap-4 items-start">
        <Card title="Profile" subtitle="Your name and the email you sign in with">
          <div className="flex items-center gap-3 min-w-0">
            <span aria-hidden="true" className="flex-shrink-0 w-12 h-12 rounded-full bg-jade-container text-jade inline-flex items-center justify-center text-base font-extrabold">
              {personInitials(admin.name, admin.email)}
            </span>
            <div className="flex flex-col min-w-0">
              <span className="font-bold text-ink break-words">{admin.name}</span>
              <span className="text-[13px] text-muted">{roleLabel(admin.role)}</span>
            </div>
          </div>
          <form onSubmit={handleProfileUpdate} className="flex flex-col gap-4">
            <TextField label="Full name" type="text" value={profileForm.name} disabled={loading.profile}
              onChange={(e) => setProfileForm({...profileForm, name: e.target.value})} />
            <TextField label="Email" type="email" value={profileForm.email} disabled={loading.profile}
              onChange={(e) => setProfileForm({...profileForm, email: e.target.value})}
              hint="Changing your email signs you out. Sign in again with the new one." />
            <div>
              <Button type="submit" variant="primary" busy={loading.profile}>Save profile</Button>
            </div>
          </form>
        </Card>

        <Card title="Password" subtitle="Changing it signs you out on other browsers.">
          <form onSubmit={handlePasswordChange} className="flex flex-col gap-4">
            {['current_password', 'new_password', 'confirm_password'].map((field) => (
              <TextField key={field} label={PASSWORD_LABELS[field]} type="password" value={passwordForm[field]} disabled={loading.password}
                autoComplete={field === 'current_password' ? 'current-password' : 'new-password'}
                placeholder={field === 'new_password' ? 'At least 8 characters' : undefined}
                error={field === 'confirm_password' && passwordMismatch ? "New passwords don't match" : null}
                onChange={(e) => setPasswordForm({...passwordForm, [field]: e.target.value})} />
            ))}
            <div>
              <Button type="submit" variant="primary" busy={loading.password} disabled={passwordInvalid}>Change password</Button>
            </div>
          </form>
        </Card>

        {canWrite(admin.role) && (
          <Suspense
            fallback={(
              <Card title="Tags" subtitle="Labels for people. Only admins see them.">
                <div aria-busy="true" aria-label="Loading tags" className="flex flex-col gap-3">
                  <Skeleton className="h-5 w-1/3" />
                  <Skeleton className="h-10 w-full" />
                </div>
              </Card>
            )}
          >
            <TagsSettings token={token} />
          </Suspense>
        )}
      </div>
    </div>
  );
};

export default ProfileSettings;
