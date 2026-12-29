import 'dart:async';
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
      setState(() => _secondsLeft--);
      if (_secondsLeft <= 0) timer.cancel();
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
    try {
      await _auth.verifyEmail(email: widget.email, password: widget.password, code: _code.text);
      if (!mounted) return;
      // The root shows the app now, or that the account is suspended.
      Navigator.of(context).pushNamedAndRemoveUntil('/', (route) => false);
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
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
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
                l.expiresInThirtyMinutes,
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
            const SizedBox(height: 22),
            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: theme.cardTheme.color,
                borderRadius: BorderRadius.circular(16),
                boxShadow: [
                  BoxShadow(color: theme.cardTheme.shadowColor ?? Colors.black12, blurRadius: 3, offset: const Offset(0, 1)),
                ],
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(l.whyExtraStepTitle,
                      style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: scheme.onSurface)),
                  const SizedBox(height: 6),
                  Text(
                    l.emailVerificationExplanation,
                    style: TextStyle(
                        fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant, height: 1.6),
                  ),
                ],
              ),
            ),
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
