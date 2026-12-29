import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/screens/auth/forgot_password_screen.dart';
import 'package:frontend/screens/auth/login_screen.dart';
import 'package:frontend/screens/auth/register_screen.dart';
import 'package:frontend/screens/auth/verify_email_screen.dart';
import 'package:frontend/screens/home/home_screen.dart';

import '../support/accounts.dart';
import '../support/harness.dart';

/// Unique address for this run's registration test; shared with the
/// unverified-login test that runs right after it.
final String _regEmail = 'e2e.${DateTime.now().millisecondsSinceEpoch}@example.com';
const String _regPassword = 'RegPass123';

/// The code in the last e-mail to the new account.
Future<String?> _code() async {
  final mail = await latestMailTo(_regEmail, contains: '');
  return mail == null ? null : RegExp(r'\b(\d{6})\b').firstMatch(mail)?.group(1);
}

void authFlows() {
  group('01 Auth', () {
    e2eTest('auth: wrong password shows error', (t) async {
      step('enter wrong password');
      final fields = find.byType(TextFormField);
      await enter(fields.at(0), plus.email);
      await enter(fields.at(1), 'WrongPass999');
      await hideKeyboard();
      await tap(find.widgetWithText(FilledButton, L.signIn));
      // An error banner (error_outline icon) must appear; we must stay on login.
      await expectSoon(find.byIcon(Icons.error_outline_rounded),
          'Login with a wrong password shows no error banner');
      check(find.byType(HomeScreen).evaluate().isEmpty,
          'Login with a wrong password reached Home');
    });

    e2eTest('auth: empty fields show validation', (t) async {
      step('submit empty login');
      await tap(find.widgetWithText(FilledButton, L.signIn));
      await expectSoon(find.text(L.enterEmailError), 'No "enter email" validation message on empty login');
      await expectSoon(find.text(L.enterPasswordError), 'No "enter password" validation on empty login');
    });

    e2eTest('auth: login success (Plus) then logout', (t) async {
      await login(plus);
      step('home visible');
      check(find.byType(HomeScreen).evaluate().isNotEmpty, 'Home not shown after login');
      await logout();
      check(find.byType(LoginScreen).evaluate().isNotEmpty, 'Login not shown after logout');
      step('login again after logout');
      await login(plus);
      await logout();
    });

    e2eTest('auth: register validation + success → check your email', (t) async {
      step('open register');
      await tap(find.textContaining(L.createAnAccount, findRichText: true));
      await waitFor(find.byType(RegisterScreen));
      final fields = find.byType(TextFormField);
      step('submit empty');
      await tap(find.widgetWithText(FilledButton, L.createAccountButton));
      await expectSoon(find.text(L.pleaseEnterName), 'Register: no name-required message');
      step('short password');
      await enter(fields.at(0), 'E2E Tester');
      await enter(fields.at(1), _regEmail);
      await enter(fields.at(2), '123');
      await enter(fields.at(3), '123');
      await hideKeyboard();
      await tap(find.widgetWithText(FilledButton, L.createAccountButton));
      await expectSoon(find.text(L.passwordMinLengthError), 'Register: no min-length message for a 3-char password');
      step('mismatch');
      await enter(fields.at(2), _regPassword);
      await enter(fields.at(3), '${_regPassword}x');
      await hideKeyboard();
      await tap(find.widgetWithText(FilledButton, L.createAccountButton));
      await expectSoon(find.text(L.passwordsNotMatch), 'Register: no mismatch message');
      step('invalid email');
      await enter(fields.at(1), 'not-an-email');
      await enter(fields.at(3), _regPassword);
      await hideKeyboard();
      await tap(find.widgetWithText(FilledButton, L.createAccountButton));
      await expectSoon(find.text(L.enterValidEmailError), 'Register: no invalid-email message');
      step('existing email');
      await enter(fields.at(1), plus.email);
      await hideKeyboard();
      await tap(find.widgetWithText(FilledButton, L.createAccountButton));
      await expectSoon(find.byIcon(Icons.error_outline_rounded),
          'Register with an already-registered e-mail shows no error');
      step('valid registration');
      await enter(fields.at(1), _regEmail);
      await hideKeyboard();

      await tap(find.widgetWithText(FilledButton, L.createAccountButton));
      final asked = await expectSoon(find.byType(VerifyEmailScreen), 'Register success did not ask for the code',
          timeout: const Duration(seconds: 30));
      if (!asked) return;
      step('code e-mail captured');
      check(await _code() != null, 'No e-mail with a code was sent to $_regEmail');
      step('back to sign in without the code');
      await tap(find.byKey(VerifyEmailScreen.differentAddressKey));
      await waitFor(find.byType(RegisterScreen));
      Navigator.of(t.element(find.byType(RegisterScreen))).pop();
      await waitFor(find.byType(LoginScreen));
    });

    e2eTest('auth: unverified login asks for the code, wrong code, then the right one signs in', (t) async {
      step('login unverified');
      final fields = find.byType(TextFormField);
      await enter(fields.at(0), _regEmail);
      await enter(fields.at(1), _regPassword);
      await hideKeyboard();
      await tap(find.widgetWithText(FilledButton, L.signIn));
      final asked = await expectSoon(find.byType(VerifyEmailScreen), 'Unverified login did not ask for the code');
      if (!asked) return;
      final code = await _code();
      if (code == null) {
        appBug('No e-mail with a code for $_regEmail');
        return;
      }
      final boxes = find.descendant(of: find.byType(VerifyEmailScreen), matching: find.byType(EditableText)).first;
      step('wrong code');
      await t.enterText(boxes, code == '000000' ? '111111' : '000000');
      await expectSoon(find.text(L.wrongCodeError), 'A wrong code shows no message');
      step('right code');
      await t.enterText(boxes, code);
      await expectSoon(find.byType(HomeScreen), 'The right code did not sign in',
          timeout: const Duration(seconds: 40));
    });

    e2eTest('auth: forgot password request + wrong code + full reset', (t) async {
      step('open forgot password');
      await tap(find.text(L.forgotPasswordQuestion));
      await waitFor(find.byType(ForgotPasswordScreen));
      step('invalid email validation');
      await tap(find.text(L.sendCodeButton));
      await expectSoon(find.text(L.enterEmailError), 'Forgot password: no email-required message');
      step('request code for deleteme... (uses empty account)');
      await enter(find.byType(TextFormField).first, empty.email);
      await hideKeyboard();
      await tap(find.text(L.sendCodeButton));
      final onOtp = await expectSoon(find.byType(OtpVerificationScreen),
          'Requesting a reset code did not open the code screen', timeout: const Duration(seconds: 30));
      if (!onOtp) return;
      step('wrong code');
      // Scoped to the code screen: during the push transition the previous
      // screen's e-mail field is still in the tree and would come first.
      final otpField = find.descendant(of: find.byType(OtpVerificationScreen), matching: find.byType(EditableText)).first;
      await t.enterText(otpField, '000000');
      await settle(2500);
      await expectSoon(find.byIcon(Icons.error_outline_rounded), 'Wrong OTP shows no error');
      step('read real code from outbox');
      final mail = await latestMailTo(empty.email, contains: '');
      final code = mail == null ? null : RegExp(r'\b(\d{6})\b').firstMatch(mail)?.group(1);
      if (code == null) {
        appBug('No 6-digit OTP found in the reset e-mail: ${mail?.substring(0, mail.length.clamp(0, 200))}');
        return;
      }
      await t.enterText(otpField, code);
      await settle(2500);
      final onReset = await expectSoon(find.byType(ResetPasswordScreen), 'Correct OTP did not open the new-password step',
          timeout: const Duration(seconds: 20));
      if (!onReset) return;
      step('short new password');
      final pw = find.byType(TextFormField);
      await enter(pw.at(0), '12');
      await enter(pw.at(1), '12');
      await hideKeyboard();
      await tap(find.text(L.saveAndSignInButton));
      await expectSoon(find.text(L.minimumSixCharactersError), 'Reset: no min-length message');
      step('set same password again (keeps seed state)');
      await enter(pw.at(0), empty.password);
      await enter(pw.at(1), empty.password);
      await hideKeyboard();
      await tap(find.text(L.saveAndSignInButton));
      final r = await waitAny([find.text(L.passwordResetTitle), find.byType(HomeScreen)],
          timeout: const Duration(seconds: 30));
      check(r >= 0, 'Password reset did not finish (no success screen / home)');
    });
  });
}
