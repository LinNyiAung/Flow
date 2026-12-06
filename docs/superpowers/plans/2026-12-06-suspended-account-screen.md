# Suspended Account Screen Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When the server says an account is suspended (HTTP 423, code `account_suspended`), the Flutter app shows one
"Your account is suspended" screen with the owner's contacts, "Check again" and "Sign out", wherever the person was.

**Architecture:**
- The HTTP client (`_ApiClient.send`) already inspects every response and signals the app root for maintenance. It
  gains a 423 `account_suspended` signal in the same place.
- `AuthProvider` holds a `suspended` state, set from three places: that signal, a refused sign-in, and a refused
  session restore.
- The root gate in `main.dart` shows the new `SuspendedScreen` right after the maintenance step.
- Contacts come from the existing public `GET /api/plan/public`.

**Tech Stack:** Flutter (Provider, http, `MockClient` in tests), the existing `localization_service.dart` strings.

**Spec:** docs/superpowers/specs/2026-12-06-suspended-account-screen-design.md

## Global Constraints

- Tasks 1-3 are app only. Task 4 (added after the manual check) is the one server change; no database or
  admin-panel change. The 423 body is `{"detail": {"code": "account_suspended", "message": ...}}`
  (`backend/account_guard.py`).
- Never show the admin's suspension reason. No Ko Toe Pwar mascot on the screen.
- Every new text exists in English and Myanmar (`localization_service.dart`, both maps plus a getter).
- A network or server failure while suspended never signs out and never removes the stored token.
- Maintenance comes first: under maintenance the maintenance screen shows, suspended or not.
- A 423 for a token that is no longer the stored one is ignored (same guard as `checkSessionInvalidated`).
- `flutter analyze` reports no new issues, and the full `flutter test` stays green.
- Run commands from `C:\projects\Flow\frontend`. Never read `.env` files.

### Strings (exact copy; key: English / Myanmar)

- `accountSuspendedTitle`: "Your account is suspended" / "သင့်အကောင့်ကို ရပ်ဆိုင်းထားပါသည်"
- `accountSuspendedBody`: "You can't use Toe Pwar with this account right now. Your data is safe and has not been
  deleted. If you think this is a mistake, please contact us." /
  "ဤအကောင့်ဖြင့် တိုးပွားကို ယခု အသုံးပြု၍ မရပါ။ သင့်ဒေတာများ လုံခြုံစွာ ရှိနေပြီး ဖျက်ထားခြင်း မရှိပါ။ မှားယွင်းနေသည်ဟု ထင်ပါက ကျွန်ုပ်တို့ထံ ဆက်သွယ်ပေးပါ။"
- `accountSuspendedCheckAgain`: "Check again" / "ပြန်စစ်ကြည့်ရန်"
- `accountSuspendedStill`: "Your account is still suspended." / "သင့်အကောင့်ကို ရပ်ဆိုင်းထားဆဲ ဖြစ်ပါသည်။"
- `accountSuspendedBackToSignIn`: "Back to sign in" / "အကောင့်ဝင်ရန် ပြန်သွားရန်"
- Sign out reuses `drawerLogout`. "Can't reach the server" reuses `errorNetworkUnreachable` (`ApiService.networkErrorMessage`).

## Review Focus

1. **Suspended while a pushed screen is open** (e.g. adding a transaction): the suspended screen replaces it. The root
   handler clears the navigator stack, as session expiry does. Test: Task 3.
2. **A late 423 for an older session after a new sign-in:** ignored, so the healthy session stays. Test: Task 1
   (client) and Task 2 (provider).
3. **"Check again" offline:** stays on the screen with the network message, and the token is kept. Test: Task 2.
4. **Contacts call fails, or the owner set none:** the contact block is hidden, and the buttons still work.
   Test: Task 3.
5. **Myanmar at 360 px wide:** no overflow (the body is long). Test: Task 3.

---

### Task 1: The client notices a suspension, and the public contacts call

**Files:**
- Modify: `frontend/lib/services/api_service.dart`: `_ApiClient.send` (around lines 320-328), `ApiException`
  (around line 90), the `ApiService` hooks next to `onAppControlSignal`, and a new call next to the plan calls.
- Test: `frontend/test/suspended_account_test.dart` (new; group `client`)

**Interfaces:**
- Produces:
  - `static const String ApiService.accountSuspendedCode = 'account_suspended'`.
  - `bool get ApiException.isAccountSuspended`: `statusCode == 423 && code == 'account_suspended'`.
  - `static void Function(String token)? ApiService.onAccountSuspended`: called with the request's bearer token when an
    authenticated request is refused with 423 `account_suspended`, the path is not in `_sessionCheckExemptPaths`, and
    that token is still the stored one (`getToken()`).
  - `static Future<OwnerContact> ApiService.getPublicOwnerContact()`: `GET /api/plan/public` without an
    `Authorization` header. It parses `owner_contact` with `OwnerContact.fromJson`, and throws `ApiException` on a
    non-200 like other calls.

- [ ] **Step 1: Write the failing tests** (group `client`, using `ApiService.httpClientOverride = MockClient(...)` and
  `SharedPreferences.setMockInitialValues({'access_token': 'tok-a'})` as in `session_renewal_test.dart`):
  - `a 423 account_suspended on an authenticated call signals the stored token`: a call such as
    `ApiService.getCurrentUser()` answered 423 with the suspended body. Expect `onAccountSuspended` called once with
    `'tok-a'`, and the thrown `ApiException` has `isAccountSuspended == true`.
  - `another 423 code does not signal`: body code `'locked'`. Expect no call.
  - `a 423 for a token that is no longer stored does not signal`: change the stored token to `'tok-b'` inside the mock
    before answering. Expect no call.
  - `a 423 on the login call does not signal`: `ApiService.login(...)` answered 423. Expect no call; the exception has
    `isAccountSuspended == true` and the server's message.
  - `getPublicOwnerContact reads owner_contact without auth`: assert the request has no `Authorization` header, path
    `/api/plan/public`, and the returned `OwnerContact.viber == '+959123456789'`.
  - `getPublicOwnerContact throws on a 500`.
- [ ] **Step 2: Run them and see them fail.** `flutter test test/suspended_account_test.dart`. Expect compile errors
  or failures on the missing members.
- [ ] **Step 3: Implement.** Add 423 to the status codes `send` inspects. Decode the body once and call a new
  `ApiService.checkAccountSuspended(request, statusCode, body)` (shaped like `checkSessionInvalidated`). Add the
  getter, the hook and the call.
- [ ] **Step 4: Run them and see them pass.** Also run `flutter test test/suspended_login_test.dart test/app_control_test.dart`
  (unchanged, still green).
- [ ] **Step 5: Commit.** `feat(app): notice a suspended account on any call; public owner contacts call`

### Task 2: AuthProvider knows the account is suspended

**Files:**
- Modify: `frontend/lib/providers/auth_provider.dart`: `login` (around line 396), `checkAuthStatus` (around line
  677), `logout` (around line 494), and new members.
- Test: `frontend/test/suspended_account_test.dart` (group `auth provider`)

**Interfaces:**
- Consumes: `ApiException.isAccountSuspended` and `ApiService.getCurrentUser()` (Task 1).
- Produces:
  - `enum AccountSuspension { withSession, atSignIn }` (in `auth_provider.dart`).
  - `AccountSuspension? get suspended`: null when not suspended.
  - `bool handleAccountSuspended(String token)`: sets `withSession` only when `token` is still the stored token. Then
    it notifies and returns true; otherwise it returns false and changes nothing. Calling it again while already
    suspended returns false and does not notify.
  - `enum SuspendedCheck { cleared, stillSuspended, unreachable }`.
  - `Future<SuspendedCheck> checkSuspendedAgain()`: calls `getCurrentUser()`.
    - Success: `suspended = null`, and the user is set exactly as a successful restore does (including
      `_onUserSignedIn`, renewal and FCM registration when no user was loaded). Returns `cleared`.
    - A 423 suspended answer: returns `stillSuspended`.
    - Anything else: returns `unreachable`; the token is kept and `suspended` is unchanged.
  - `void backToSignIn()`: clears an `atSignIn` suspension and notifies.
- Behaviour changes:
  - `login`: a 423 suspended error sets `suspended = atSignIn`, leaves `error` null, and returns false. No token is
    stored.
  - `checkAuthStatus`: a 423 suspended error, with the token still stored and the check not superseded, sets
    `suspended = withSession`, keeps the token, and leaves `sessionRestoreFailed` false. It does not take the
    retry-screen path.
  - `logout` and `handleSessionExpired` clear `suspended`.

- [ ] **Step 1: Write the failing tests** (group `auth provider`, MockClient as in Task 1):
  - `restore answered 423 suspended: withSession, token kept, no retry screen`. Expect `suspended ==
    AccountSuspension.withSession`, `sessionRestoreFailed == false`, and the stored token still `'tok-a'`.
  - `login answered 423 suspended: atSignIn, no error, no token`.
  - `handleAccountSuspended ignores a token that is not stored`: stored `'tok-b'`, call with `'tok-a'`. Expect false
    and `suspended == null`.
  - `check again: cleared goes back to a signed-in user`: first answer 423, then 200 with a user. Expect `cleared`,
    `suspended == null`, and `isAuthenticated == true`.
  - `check again: still suspended`: expect `stillSuspended`, still `withSession`.
  - `check again offline keeps the token`: the mock throws `SocketException`. Expect `unreachable`, still
    `withSession`, and the token still stored.
  - `logout clears the suspension`, and `backToSignIn clears atSignIn`.
- [ ] **Step 2: Run them and see them fail.** `flutter test test/suspended_account_test.dart`
- [ ] **Step 3: Implement** the members and behaviour above.
- [ ] **Step 4: Run them and see them pass**, plus `flutter test test/session_renewal_test.dart test/fcm_registration_test.dart`.
- [ ] **Step 5: Commit.** `feat(app): AuthProvider tracks a suspended account`

### Task 3: The suspended screen and the gate

**Files:**
- Create: `frontend/lib/screens/auth/suspended_screen.dart`
- Modify:
  - `frontend/lib/main.dart`:
    - `AuthWrapper.build`: a new step right after the maintenance step (around line 525), before the
      session-restore retry step;
    - `_MyAppState.initState` and `dispose`: wire and unwire `ApiService.onAccountSuspended`;
    - `_refreshOnResume`: skip it while suspended.
  - `frontend/lib/services/localization_service.dart`: the five strings, in both maps, plus getters.
- Test: `frontend/test/suspended_screen_test.dart` (new)

**Interfaces:**
- Consumes: `AuthProvider.suspended`, `checkSuspendedAgain()`, `backToSignIn()`, `logout()` (Task 2);
  `ApiService.getPublicOwnerContact()` (Task 1); `OwnerContactBlock(contact:, centered: true)` (existing).
- Produces: `class SuspendedScreen extends StatefulWidget`, with a test seam
  `const SuspendedScreen({super.key, this.loadContact = ApiService.getPublicOwnerContact})`, where
  `final Future<OwnerContact> Function() loadContact`.
- Screen:
  - A lock icon, then `accountSuspendedTitle`, `accountSuspendedBody`, and the `OwnerContactBlock`. The block is hidden
    while loading, on failure, or when the contact is empty.
  - Scrollable, so long Myanmar text never overflows.
  - With `withSession`: a filled "Check again" button and a text "Sign out" button.
    - Check again shows progress while running.
    - `stillSuspended` shows `accountSuspendedStill` inline.
    - `unreachable` shows `ApiService.networkErrorMessage` inline.
  - With `atSignIn`: one "Back to sign in" button that calls `backToSignIn()`.
- Root wiring: `ApiService.onAccountSuspended = (token) { if (_authProvider.handleAccountSuspended(token))
  navigatorKey.currentState?.pushAndRemoveUntil(authWrapperRoute(), (r) => false); }`. This is the same route reset as
  `_handleSessionExpired`.

- [ ] **Step 1: Write the failing tests** (pump `AuthWrapper` with fake providers, following `_pump` in
  `test/mascot_errors_test.dart`):
  - `withSession shows title, body, Check again and Sign out, and no retry screen`.
  - `atSignIn shows Back to sign in, which returns to the login screen`.
  - `maintenance comes first`: app control blocked and suspended. Expect `MaintenanceScreen`.
  - `Check again cleared shows home; stillSuspended shows the still-suspended line; unreachable shows the network
    message` (a fake `AuthProvider` returning each `SuspendedCheck`).
  - `Sign out calls logout and shows login`.
  - `contacts shown when loadContact returns some` (find `Key('owner-contact-viber')`). `Hidden when loadContact
    throws, or returns OwnerContact.none`, and Check again is still there.
  - `a suspension while a pushed route is open replaces it`: push a dummy route, then trigger
    `ApiService.onAccountSuspended` with the stored token. Expect the dummy route gone and `SuspendedScreen` shown.
    This needs `MyApp` (or the same handler) wired as in `main.dart`.
  - `en and my at 360x640: no overflow` (`tester.takeException()` is null), as in `mascot_errors_test.dart`.
  - `no mascot on the screen`: find no mascot image widget (the same finder `mascot_errors_test.dart` uses).
- [ ] **Step 2: Run them and see them fail.** `flutter test test/suspended_screen_test.dart`
- [ ] **Step 3: Implement** the screen, the strings, the gate step and the root wiring.
- [ ] **Step 4: Run them and see them pass.** Then run `flutter analyze` (no new issues) and the full `flutter test`
  (green).
- [ ] **Step 5: Commit.** `feat(app): suspended account screen`

### Task 4: Suspend keeps the sign-in (server)

Added after the controller's manual check: the admin suspend action also signed the person out everywhere, so the app
got 401 "session expired" instead of 423 and the suspended screen could never show mid-use. The owner chose this
change (spec section "Server change").

**Files:**
- Modify: `backend/user_admin_routes.py` `suspend_user` (around line 118): replace
  `await users_db.sign_out_everywhere(user_id)` with forgetting the push devices only, `await devices_db.remove_all(user_id)`
  (`from sql import devices as devices_db`). Keep the order: suspend, forget devices, log.
- Modify: `backend/account_guard.py` module docstring: one sentence that suspending keeps the person's sessions (so
  the app can show its suspended screen and come back after unsuspend) while every request is refused.
- Test: `e2e/test_user_admin.py`.

**Interfaces:**
- Consumes: `devices_db.remove_all(user_id)` (existing, `backend/sql/devices.py`).
- Produces: after `POST /api/admin/users/{id}/suspend`, a token issued before the suspension gets 423
  `account_suspended` (not 401) on every authenticated route, and works again after unsuspend.

- [ ] **Step 1: Change the e2e checks first** (they fail against today's server):
  - `section_guard`: drop the `sign_out_everywhere` call from the inner `suspend()` helper (it mimicked the route).
    Replace the check "the old token is signed out (401, not 423)" with: the old token gets 423 `account_suspended`
    with the Myanmar message on `GET /api/auth/me` and on `POST /api/auth/renew-session`. After the unsuspend step,
    add: the old token gets 200 on `GET /api/auth/me`.
  - `section_actions`: the person's token is already ended by the "sign out" step before "suspend". Sign the person
    in again right before "suspend" and keep that header. Replace "the old token is 401 after suspend" with: that
    token gets 423 `account_suspended` on `GET /api/auth/me`. Keep "suspend removes the devices". After the unsuspend
    step, add: that same token gets 200 on `GET /api/auth/me`.
- [ ] **Step 2: Run them and see them fail.** Restart the stub, then `python run_backend_suite.py` or the single file
  from `C:\projects\Flow\e2e` (E2E_FAKE_AI=1, PYTHONIOENCODING=utf-8). Expect the new 423/200 checks to fail.
- [ ] **Step 3: Implement** the route change and the docstring sentence.
- [ ] **Step 4: Run them and see them pass**, then the full backend suite (green apart from date-dependent counts).
- [ ] **Step 5: Commit.** `fix(server): suspending keeps the sign-in so the app can show its suspended screen`

## After the tasks (controller)

- Check by hand against the local e2e stub, with the app on the web (the stub's 423 is real):
  - suspend a throwaway user from the admin panel while signed in;
  - check the screen, Check again (still suspended, then unsuspend, then back into the app), and Sign out;
  - check a sign-in attempt while suspended;
  - check 360 px in both languages.
- Release note line for the next app version: "A suspended account now sees a clear screen with how to contact us."
- Deploy: server (Task 4, no migration) plus the app release.
