import 'dart:async'; // Required for Timer
import 'package:flutter/material.dart';
import '../../services/api_service.dart';
import '../../services/localization_service.dart';
import 'auth_parts.dart';

class ForgotPasswordScreen extends StatefulWidget {
  const ForgotPasswordScreen({Key? key}) : super(key: key);

  @override
  State<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends State<ForgotPasswordScreen> {
  final _emailController = TextEditingController();
  final _formKey = GlobalKey<FormState>();
  bool _isLoading = false;
  String? _error;

  Future<void> _requestOtp() async {
    if (!_formKey.currentState!.validate()) return;

    setState(() {
      _isLoading = true;
      _error = null;
    });

    try {
      await ApiService.requestPasswordResetOtp(
        email: _emailController.text.trim(),
      );
      if (!mounted) return;
      Navigator.push(
        context,
        MaterialPageRoute(
          builder: (_) => OtpVerificationScreen(
            email: _emailController.text.trim(),
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString().replaceAll('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  @override
  void dispose() {
    _emailController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    return Scaffold(
      body: AuthShell(
        child: Form(
          key: _formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              AuthBackArrow(onTap: () => Navigator.pop(context)),
              AuthStepHeader(
                icon: Icons.lock_reset_rounded,
                title: localizations.resetPasswordTitle,
                subtitle: localizations.resetPasswordSubtitle,
              ),
              const SizedBox(height: 24),

              // Email field
              TextFormField(
                controller: _emailController,
                keyboardType: TextInputType.emailAddress,
                decoration: InputDecoration(
                  labelText: localizations.emailAddressLabel,
                  prefixIcon: const Icon(Icons.mail_outline_rounded),
                ),
                validator: (v) {
                  if (v == null || v.isEmpty) return localizations.enterEmailError;
                  if (!RegExp(r'^[\w-\.]+@([\w-]+\.)+[\w-]{2,4}$').hasMatch(v)) {
                    return localizations.enterValidEmailError;
                  }
                  return null;
                },
              ),
              const SizedBox(height: 16),

              if (_error != null) AuthErrorBanner(message: _error!),

              const SizedBox(height: 4),

              AuthPrimaryButton(
                label: localizations.sendCodeButton,
                isLoading: _isLoading,
                onPressed: _requestOtp,
              ),
              const SizedBox(height: 16),

              const BackToLoginButton(),
            ],
          ),
        ),
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Step 2 – OTP entry + resend
// ─────────────────────────────────────────────────────────────────────────────
class OtpVerificationScreen extends StatefulWidget {
  final String email;
  const OtpVerificationScreen({Key? key, required this.email}) : super(key: key);

  @override
  State<OtpVerificationScreen> createState() => _OtpVerificationScreenState();
}

class _OtpVerificationScreenState extends State<OtpVerificationScreen> {
  final pinController = TextEditingController();
  final focusNode = FocusNode();

  bool _isLoading = false;
  bool _isResending = false;
  String? _error;

  // Timer Variables
  Timer? _timer;
  int _secondsLeft = 60;

  @override
  void initState() {
    super.initState();
    _startTimer(); // Start the countdown when the screen loads
  }

  void _startTimer() {
    _timer?.cancel(); // Cancel any existing timer
    setState(() => _secondsLeft = 60);

    _timer = Timer.periodic(const Duration(seconds: 1), (timer) {
      if (!mounted) {
        timer.cancel();
        return;
      }

      if (_secondsLeft > 0) {
        setState(() => _secondsLeft--);
      } else {
        timer.cancel(); // Stop timer when it hits 0
      }
    });
  }

  String get _otp => pinController.text;

  Future<void> _verify() async {
    if (_otp.length < 6) {
      setState(() => _error = AppLocalizations.of(context).enterAllSixDigitsError);
      return;
    }

    setState(() {
      _isLoading = true;
      _error = null;
    });

    try {
      final resetToken = await ApiService.verifyPasswordResetOtp(
        email: widget.email,
        otp: _otp,
      );
      if (!mounted) return;

      _timer?.cancel(); // Cancel timer before navigating away

      Navigator.pushReplacement(
        context,
        MaterialPageRoute(
          builder: (_) => ResetPasswordScreen(
            email: widget.email,
            resetToken: resetToken,
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString().replaceAll('Exception: ', ''));
      pinController.clear();
      focusNode.requestFocus();
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _resend() async {
    setState(() {
      _isResending = true;
      _error = null;
    });

    try {
      await ApiService.requestPasswordResetOtp(email: widget.email);
      if (!mounted) return;

      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(AppLocalizations.of(context).newCodeSentMessage)),
      );

      _startTimer(); // Restart the timer only on success
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString().replaceAll('Exception: ', ''));
    } finally {
      if (mounted) setState(() => _isResending = false);
    }
  }

  @override
  void dispose() {
    _timer?.cancel(); // Crucial: prevent memory leaks
    pinController.dispose();
    focusNode.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    return Scaffold(
      body: AuthShell(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            AuthBackArrow(onTap: () => Navigator.pop(context)),
            AuthStepHeader(
              icon: Icons.mark_email_read_rounded,
              title: localizations.enterTheCodeTitle,
              subtitle: '${localizations.sentCodeToPrefix} ${widget.email}. ${localizations.expiresInTenMinutes}',
            ),
            const SizedBox(height: 24),

            CodeBoxes(
              controller: pinController,
              focusNode: focusNode,
              hasError: _error != null,
              onTyping: () {
                if (_error != null) setState(() => _error = null);
              },
              onCompleted: _verify,
            ),

            const SizedBox(height: 16),

            if (_error != null) AuthErrorBanner(message: _error!),

            const SizedBox(height: 4),

            AuthPrimaryButton(
              label: localizations.verifyCodeButton,
              isLoading: _isLoading,
              onPressed: _verify,
            ),

            const SizedBox(height: 18),

            ResendCodeRow(secondsLeft: _secondsLeft, isResending: _isResending, onResend: _resend),

            const SizedBox(height: 8),
            const BackToLoginButton(),
          ],
        ),
      ),
    );
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Step 3 – New password entry
// ─────────────────────────────────────────────────────────────────────────────
class ResetPasswordScreen extends StatefulWidget {
  final String email;
  final String resetToken;

  const ResetPasswordScreen({
    Key? key,
    required this.email,
    required this.resetToken,
  }) : super(key: key);

  @override
  State<ResetPasswordScreen> createState() => _ResetPasswordScreenState();
}

class _ResetPasswordScreenState extends State<ResetPasswordScreen> {
  final _formKey = GlobalKey<FormState>();
  final _newPasswordController = TextEditingController();
  final _confirmPasswordController = TextEditingController();
  bool _obscureNew = true;
  bool _obscureConfirm = true;
  bool _isLoading = false;
  String? _error;

  Future<void> _resetPassword() async {
    if (!_formKey.currentState!.validate()) return;

    setState(() {
      _isLoading = true;
      _error = null;
    });

    try {
      await ApiService.resetPassword(
        email: widget.email,
        resetToken: widget.resetToken,
        newPassword: _newPasswordController.text,
        confirmPassword: _confirmPasswordController.text,
      );
      if (!mounted) return;

      final scheme = Theme.of(context).colorScheme;
      final localizations = AppLocalizations.of(context);

      // Show success dialog then go to login
      await showDialog(
        context: context,
        barrierDismissible: false,
        builder: (dialogContext) => AlertDialog(
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 64,
                height: 64,
                decoration: BoxDecoration(color: scheme.primaryContainer, shape: BoxShape.circle),
                child: Icon(Icons.check_circle_rounded, color: scheme.onPrimaryContainer, size: 40),
              ),
              const SizedBox(height: 16),
              Text(
                localizations.passwordResetTitle,
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: scheme.onSurface),
              ),
              const SizedBox(height: 8),
              Text(
                localizations.passwordResetSuccessMessage,
                textAlign: TextAlign.center,
                style: TextStyle(color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 20),
              SizedBox(
                width: double.infinity,
                child: FilledButton(
                  onPressed: () {
                    Navigator.of(dialogContext).pop(); // close dialog
                    Navigator.of(context).pushNamedAndRemoveUntil('/', (route) => false);
                  },
                  child: Text(localizations.backToLogin),
                ),
              ),
            ],
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      final message = e.toString().replaceAll('Exception: ', '');
      // "Invalid or expired reset session. Please start over." — the reset
      // token is unusable, so send the user back to the start of the flow.
      if (e is ApiException &&
          e.statusCode == 400 &&
          message.toLowerCase().contains('reset session')) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
        Navigator.of(context).pop();
        return;
      }
      setState(() => _error = message);
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  @override
  void dispose() {
    _newPasswordController.dispose();
    _confirmPasswordController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    return Scaffold(
      body: AuthShell(
        child: Form(
          key: _formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              AuthStepHeader(
                icon: Icons.lock_outline_rounded,
                title: localizations.chooseNewPasswordTitle,
                subtitle: localizations.codeAcceptedSubtitle,
              ),
              const SizedBox(height: 22),

              // New password
              TextFormField(
                controller: _newPasswordController,
                obscureText: _obscureNew,
                enableSuggestions: false,
                autocorrect: false,
                decoration: InputDecoration(
                  labelText: localizations.newPasswordLabel,
                  prefixIcon: const Icon(Icons.lock_outline_rounded),
                  suffixIcon: IconButton(
                    tooltip: _obscureNew ? localizations.showPassword : localizations.hidePassword,
                    icon: Icon(_obscureNew ? Icons.visibility_rounded : Icons.visibility_off_rounded),
                    onPressed: () => setState(() => _obscureNew = !_obscureNew),
                  ),
                ),
                validator: (v) {
                  if (v == null || v.isEmpty) return localizations.pleaseEnterAPasswordError;
                  if (v.length < 6) return localizations.minimumSixCharactersError;
                  return null;
                },
              ),
              const SizedBox(height: 12),

              // Confirm password
              TextFormField(
                controller: _confirmPasswordController,
                obscureText: _obscureConfirm,
                enableSuggestions: false,
                autocorrect: false,
                decoration: InputDecoration(
                  labelText: localizations.confirmItLabel,
                  prefixIcon: const Icon(Icons.lock_outline_rounded),
                  suffixIcon: IconButton(
                    tooltip: _obscureConfirm ? localizations.showPassword : localizations.hidePassword,
                    icon: Icon(_obscureConfirm ? Icons.visibility_rounded : Icons.visibility_off_rounded),
                    onPressed: () => setState(() => _obscureConfirm = !_obscureConfirm),
                  ),
                ),
                validator: (v) {
                  if (v == null || v.isEmpty) return localizations.confirmPasswordError;
                  if (v != _newPasswordController.text) return localizations.passwordsNotMatch;
                  return null;
                },
              ),
              const SizedBox(height: 16),

              if (_error != null) AuthErrorBanner(message: _error!),

              const SizedBox(height: 4),

              AuthPrimaryButton(
                label: localizations.saveAndSignInButton,
                isLoading: _isLoading,
                onPressed: _resetPassword,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
