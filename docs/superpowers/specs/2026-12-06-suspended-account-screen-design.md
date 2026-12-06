# Suspended account screen (Toe Pwar app)

Date: 2026-12-06. The owner approved what the person sees ("ok") and approach A ("ok"). It was on the "what's left" list
after admin user management (area B) added suspending.

## Why

An admin can suspend a person from the admin panel (`user_admin_routes.py`). The server then refuses them with HTTP
423 `{"detail": {"code": "account_suspended", "message": <their language>}}`, both at sign-in and on every authenticated
request (`account_guard.py`). The app handles this poorly today:

- **At sign-in:** the login screen shows the server's line "This account is suspended. Please contact us." It doesn't
  say how to contact anyone.
- **Already signed in:** nothing catches 423, so every screen fails with that line as an error. After a restart,
  session restore treats 423 as a transient failure and shows the "can't reach the server, retry" screen, which is
  wrong, because retrying never helps.

The owner usually suspends someone who is actively using the app, so the signed-in case matters most.

## What the person comes away with (approved)

1. **It's a suspension, not a bug or a network problem**, so they stop retrying and reinstalling.
2. **Their data is safe.** Suspending only sets `users.suspended_at`; nothing is deleted.
3. **How to reach the owner:** tappable contacts from the owner's details on the admin Plans page (email, Viber,
   Telegram, Facebook, Messenger).
4. **A way forward:**
   - **"Check again":** a suspension does not sign the person out (after the server change below). When the owner
     lifts it, one tap brings them back into the app without a password.
   - **"Sign out":** a shared phone can then sign in with another account.

**Not shown:**
- the admin's suspension reason (it's an internal note; the owner explains when contacted);
- no Ko Toe Pwar mascot (a serious moment, like sign-in; see the mascot placement rules).

**Not possible on this screen:** seeing or changing money data, or deleting the account (they ask the owner).

```
        [ lock icon ]
   Your account is suspended
 You can't use Toe Pwar with this
 account right now. Your data is
 safe and has not been deleted.
 If you think this is a mistake,
 please contact us:

 [ contact lines: Viber, Telegram, Messenger, Facebook, Email ]

      [ Check again ]
        Sign out
```

English and Myanmar, following the app language as every other screen does.

## Approaches

- **A, chosen: catch 423 `account_suspended` everywhere.** This works like maintenance. The app's HTTP client already
  inspects every response and signals the app root for maintenance and paused features
  (`ApiService.checkAppControlSignal`). The suspended code is caught in the same place, and the root gate in
  `main.dart` shows the suspended screen whatever the person was doing.
  - Good: one consistent experience, and no screen ever shows the raw error.
  - Cost: it touches the central gate shared with maintenance, sign-in and session restore, so it needs careful tests.
- **B, rejected: only at sign-in and app start.** Smaller, but someone suspended mid-use keeps seeing errors until they
  restart, and that's the common case.
- **Push notification on suspend, rejected.** It tells them, but doesn't stop the broken screens.

## How it behaves

**Three ways in, one screen:**

1. **Sign-in refused with 423 `account_suspended`.** No session exists, so the screen offers "Back to sign in" instead
   of "Check again" and "Sign out".
2. **Session restore at app start gets 423.** The session is kept. The screen shows instead of the retry screen and
   the login screen.
3. **Any authenticated request while in use gets 423.** Only when the token that request used is still the stored
   one, the same guard the session-expired handling uses. The app root switches to the screen.

**Check again:**
- Re-checks the session with the request the app already uses for restoring it.
- Success: the person goes straight to home, as after a normal restore.
- Still suspended: stays, with a short "Still suspended" note.
- Network or server failure: stays, with the app's usual "can't reach the server" message; it never signs out.

**Sign out:** the app's normal sign-out (it clears the token and per-user state), then the login screen.

**Contacts:**
- Come from the existing public endpoint `GET /api/plan/public` (`owner_contact`; no sign-in needed; the website uses
  it). The app gains a call for it.
- Shown with the existing `OwnerContactBlock` widget.
- If the call fails, or the owner set no contacts, the contact block is hidden and the rest of the screen still works.

**Gate order:**
- Maintenance comes first, as today: under maintenance nobody gets in anyway.
- The suspended screen comes before the session-restore retry screen, login and home.
- The suspended state belongs to the session that got it. Signing out clears it, and so does a successful "Check
  again".

**While suspended:**
- Nothing in the background keeps calling the server and failing. Home and its screens are not built.
- An older installed app keeps today's behaviour: it shows the server's line, as before.

## Server change (added after the manual check; the owner chose it)

The manual check found that the admin "Suspend" action also signed the person out everywhere
(`user_admin_routes.suspend_user` called `users_db.sign_out_everywhere`, which bumps `password_version`). The session
check runs before the suspension check, so a signed-in person got 401 "session expired", never 423: the screen never
appeared mid-use and "Check again" could never work. The owner chose the small server change:

- Suspend keeps the person's sign-in. It still forgets their phones for push notifications (`user_devices`).
- Every authenticated request, token renewal included, is still refused with 423 while suspended, so nothing opens up.
- After unsuspend, the same sign-in works again; "Check again" (or the next app start) registers the phone for pushes
  again.
- A token that expires during a long suspension can't be renewed (renewal is refused too). The person then lands on
  the sign-in screen after the suspension is lifted, which is fine.
- If the owner suspends someone because the account looks taken over, they can also press "Sign out everywhere" in
  the admin panel; unsuspend alone brings back every phone that was signed in.

## Non-goals and anti-goals

- No database or admin-panel change. The only server change is the one above.
- Not showing the admin's reason. No in-app appeal form.
- Anti-goal: a suspended person ever lands on the "can't reach the server" retry screen, or sees raw 423 errors on
  ordinary screens.
- Anti-goal: a network blip while suspended signs the person out or loses their session.
- Anti-goal: a late 423 for an older session pulls a newer, healthy session into the suspended screen.

## Tests (Flutter, no real server)

- The client signals `account_suspended` on a 423 from any authenticated request. The signal is ignored for another
  423 code and for a stale token.
- The root gate shows the suspended screen:
  - after a 423 on restore, not the retry screen;
  - after a 423 at sign-in, with "Back to sign in";
  - mid-use, with home gone.
- Check again:
  - success leads to home;
  - still suspended stays, with the note;
  - a network error stays and keeps the token.
- Sign out leads to login, with the token cleared.
- Contacts: shown when the public call returns them; the block is hidden when the call fails or returns none.
- English and Myanmar strings exist for every new text.

## Deploy

Server deploy (the suspend change above, no migration) plus an app release (Android rebuild). Ship the app first, then the server.
With the old app, the new server makes a restart while suspended land on the "can't reach the server" retry screen (the old server sent it to sign-in).

## Left to the builder

- exact wording within the approved meaning;
- the icon;
- the "Still suspended" note's form;
- where the suspended state lives (auth provider vs app root), following how maintenance does it.
