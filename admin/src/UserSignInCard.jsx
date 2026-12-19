import { Unlock } from 'lucide-react';
import { unlockResetCodes } from './api';
import { Badge, Button, Card } from './kit';
import { PersonRow } from './PersonRow';
import usePersonAction from './usePersonAction';
import { fmtDay, fmtWhen } from './yangonTime';

/**
 * "Sign-in": whether their email is verified, a red row while wrong reset codes have locked them out (write roles get
 * "Unlock now"), and their last app sign-in. Every role sees it; only write roles see the button.
 */
const UserSignInCard = ({ token, user, writable, onRefresh }) => {
  const { busy, run } = usePersonAction(onRefresh);
  const info = user.sign_in;
  if (!info) return null;   // a list row, before the person's own details have loaded

  const devices = Number(user.device_count) || 0;
  const lastSignIn = info.last_sign_in_at
    ? `${fmtWhen(info.last_sign_in_at)} · ${devices} ${devices === 1 ? 'device' : 'devices'} signed in`
    : 'Not since this was recorded';

  const unlock = () => run('unlock', () => unlockResetCodes(token, user.id), 'Unlocked. A new reset code can be sent now.');

  return (
    <Card title="Sign-in" subtitle="Their email, reset codes and sessions">
      <div className="flex flex-col">
        <PersonRow
          label={info.is_verified ? 'Email verified' : 'Email not verified'}
          note={info.is_verified && info.verified_at ? fmtDay(info.verified_at) : null}
          action={<Badge tone={info.is_verified ? 'jade' : 'gold'}>{info.is_verified ? 'Verified' : 'Not verified'}</Badge>}
        />
        {info.reset_locked_until && (
          <PersonRow
            tone="red"
            label={`Reset codes locked until ${fmtWhen(info.reset_locked_until)}`}
            note="Too many wrong codes. It unlocks by itself at that time."
            action={writable && <Button size="sm" icon={Unlock} onClick={unlock} busy={busy === 'unlock'}>Unlock now</Button>}
          />
        )}
        <PersonRow label="Last sign-in" note={lastSignIn} />
      </div>
    </Card>
  );
};

export default UserSignInCard;
