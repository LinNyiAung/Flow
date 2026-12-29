import 'dart:async';
import 'dart:math';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../providers/auth_provider.dart';
import '../../services/api_service.dart';
import '../../services/localization_service.dart';
import '../../widgets/error_snack_bar.dart';
import 'auth_parts.dart';

/// Asks for the code that was sent to a new person's [email], and signs them in with it. It holds the [password] they
/// just typed: the server wants it with the code.
class VerifyEmailScreen extends StatefulWidget {
  const VerifyEmailScreen({super.key, required this.email, required this.password, this.isNew = false});

  final String email;
  final String password;

  /// Right after creating the account, so a code is on its way. Otherwise the person came back to sign in: one is sent
  /// unless the last one still works.
  final bool isNew;

  static const differentAddressKey = ValueKey('verify-different-address');

  @override
  State<VerifyEmailScreen> createState() => _VerifyEmailScreenState();
}

class _VerifyEmailScreenState extends State<VerifyEmailScreen> {
  static const _lockout = Duration(minutes: 30); // as the server's

  final _code = TextEditingController();
  final _focus = FocusNode();
  bool _isVerifying = false;
  bool _isResending = false;
  String? _error;

  Timer? _timer;
  int _secondsLeft = 0;

  AuthProvider get _auth => Provider.of<AuthProvider>(context, listen: false);

  @override
  void initState() {
    super.initState();
    _countDown(const Duration(minutes: 1));
    if (!widget.isNew) _sendIfNeeded();
  }

  @override
  void dispose() {
    _timer?.cancel();
    _code.dispose();
    _focus.dispose();
    super.dispose();
  }

  /// Until a new code can be sent.
  void _countDown(Duration time) {
    _timer?.cancel();
    _secondsLeft = time.inSeconds;
    _timer = Timer.periodic(const Duration(seconds: 1), (timer) {
      // tick, as calls are left out while the person reads the email in another tab or app.
      setState(() => _secondsLeft = max(0, time.inSeconds - timer.tick));
      if (_secondsLeft == 0) timer.cancel();
    });
  }

  Future<void> _sendIfNeeded() async {
    final error = await _auth.resendVerificationCode(widget.email, onlyIfNeeded: true);
    if (!mounted || error == null) return;
    // Nothing was sent, so there is nothing to wait for.
    _timer?.cancel();
    setState(() {
      _secondsLeft = 0;
      _error = error;
    });
  }

  Future<void> _resend() async {
    setState(() {
      _isResending = true;
      _error = null;
    });
    final error = await _auth.resendVerificationCode(widget.email);
    if (!mounted) return;
    setState(() => _isResending = false);
    final l = AppLocalizations.of(context);
    if (error == null) {
      _code.clear();
      setState(() => _countDown(const Duration(minutes: 1)));
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(l.newCodeSentMessage)));
    } else {
      ScaffoldMessenger.of(context).showSnackBar(errorSnackBar(Theme.of(context).colorScheme, error));
    }
  }

  Future<void> _verify() async {
    if (_isVerifying) return; // the sixth digit and the button
    final l = AppLocalizations.of(context);
    if (_code.text.length < 6) {
      setState(() => _error = l.enterAllSixDigitsError);
      return;
    }
    setState(() {
      _isVerifying = true;
      _error = null;
    });
    final navigator = Navigator.of(context);
    try {
      await _auth.verifyEmail(email: widget.email, password: widget.password, code: _code.text);
      // The root shows the app now, or that the account is suspended; also for who went back meanwhile.
      if (navigator.mounted) navigator.pushNamedAndRemoveUntil('/', (route) => false);
    } catch (e) {
      if (!mounted) return;
      final code = e is ApiException ? e.code : null;
      setState(() {
        _isVerifying = false;
        _error = switch (code) {
          'wrong_code' => l.wrongCodeError,
          'code_expired' => l.codeExpiredError,
          'code_locked' => l.tooManyWrongCodesError,
          _ => e.toString().replaceAll('Exception: ', ''),
        };
        if (code == 'code_locked') _countDown(_lockout);
        if (code == 'code_expired') {
          _timer?.cancel();
          _secondsLeft = 0;
        }
      });
      // Kept when the server gave no answer about it, to try again.
      if (code != null) {
        _code.clear();
        _focus.requestFocus();
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      body: AuthShell(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            AuthBackArrow(onTap: () => Navigator.pop(context)),
            AuthStepHeader(
              icon: Icons.mark_email_unread_rounded,
              title: l.enterTheCodeTitle,
              subtitle: [
                if (!widget.isNew) l.emailNotVerifiedYet,
                '${l.sentCodeToPrefix} ${widget.email}.',
                if (widget.isNew) l.expiresInThirtyMinutes, // an earlier one may still be the one to type
              ].join(' '),
            ),
            const SizedBox(height: 24),
            CodeBoxes(
              controller: _code,
              focusNode: _focus,
              hasError: _error != null,
              onTyping: () {
                if (_error != null) setState(() => _error = null);
              },
              onCompleted: _verify,
            ),
            const SizedBox(height: 16),
            if (_error != null) AuthErrorBanner(message: _error!),
            const SizedBox(height: 4),
            AuthPrimaryButton(label: l.verifyCodeButton, isLoading: _isVerifying, onPressed: _verify),
            const SizedBox(height: 18),
            ResendCodeRow(secondsLeft: _secondsLeft, isResending: _isResending, onResend: _resend),
            const SizedBox(height: 14),
            Text(
              l.checkSpamHint,
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
            ),
            if (widget.isNew)
              Center(
                child: TextButton(
                  key: VerifyEmailScreen.differentAddressKey,
                  onPressed: () => Navigator.pop(context),
                  child: Text(l.useDifferentAddress),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
