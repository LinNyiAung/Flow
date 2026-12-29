import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../providers/app_control_provider.dart';
import '../../providers/auth_provider.dart';
import '../../services/localization_service.dart';
import '../../theme/app_theme.dart';
import '../../widgets/android_download_link.dart';
import '../../widgets/app_logo.dart';
import 'register_screen.dart';
import 'forgot_password_screen.dart';
import 'verify_email_screen.dart';

class LoginScreen extends StatefulWidget {
  /// True when rendered by AuthWrapper as the root route's body.
  final bool embedded;

  const LoginScreen({super.key, this.embedded = false});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _formKey = GlobalKey<FormState>();
  final _emailController = TextEditingController();
  final _passwordController = TextEditingController();
  bool _obscurePassword = true;

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final headingStyle = theme.textTheme.titleLarge?.copyWith(
      fontSize: 28,
      fontWeight: FontWeight.w800,
      letterSpacing: -0.2,
      color: scheme.onSurface,
    );

    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(24, 56, 24, 40),
            child: Form(
              key: _formKey,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  const AppLogo(size: 88),
                  const SizedBox(height: 18),
                  Text(localizations.toePwar, style: headingStyle),
                  const SizedBox(height: 4),
                  Text(
                    localizations.loginTagline,
                    textAlign: TextAlign.center,
                    style: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurfaceVariant),
                  ),
                  const SizedBox(height: 34),

                  // Email field
                  TextFormField(
                    controller: _emailController,
                    keyboardType: TextInputType.emailAddress,
                    decoration: InputDecoration(
                      labelText: localizations.emailLabel,
                      prefixIcon: const Icon(Icons.mail_outline_rounded),
                    ),
                    validator: (value) {
                      if (value == null || value.isEmpty) {
                        return localizations.enterEmailError;
                      }
                      if (!RegExp(r'^[\w-\.]+@([\w-]+\.)+[\w-]{2,4}$').hasMatch(value)) {
                        return localizations.enterValidEmailError;
                      }
                      return null;
                    },
                  ),
                  const SizedBox(height: 12),

                  // Password field
                  TextFormField(
                    controller: _passwordController,
                    obscureText: _obscurePassword,
                    decoration: InputDecoration(
                      labelText: localizations.passwordLabel,
                      prefixIcon: const Icon(Icons.lock_outline_rounded),
                      suffixIcon: IconButton(
                        tooltip: _obscurePassword ? localizations.showPassword : localizations.hidePassword,
                        icon: Icon(
                          _obscurePassword ? Icons.visibility_rounded : Icons.visibility_off_rounded,
                        ),
                        onPressed: () {
                          setState(() {
                            _obscurePassword = !_obscurePassword;
                          });
                        },
                      ),
                    ),
                    validator: (value) {
                      if (value == null || value.isEmpty) {
                        return localizations.enterPasswordError;
                      }
                      return null;
                    },
                  ),

                  // Forgot Password link
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton(
                      onPressed: () {
                        Navigator.push(
                          context,
                          MaterialPageRoute(builder: (_) => ForgotPasswordScreen()),
                        );
                      },
                      style: TextButton.styleFrom(
                        padding: EdgeInsets.zero,
                        minimumSize: const Size(0, 36),
                        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      ),
                      child: Text(localizations.forgotPasswordQuestion),
                    ),
                  ),
                  const SizedBox(height: 4),

                  // Error message
                  Consumer<AuthProvider>(
                    builder: (context, authProvider, child) {
                      if (authProvider.error == null) {
                        return const SizedBox.shrink();
                      }
                      return Container(
                        width: double.infinity,
                        padding: const EdgeInsets.all(12),
                        margin: const EdgeInsets.only(bottom: 12),
                        decoration: BoxDecoration(
                          color: scheme.errorContainer,
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Row(
                          children: [
                            Icon(Icons.error_outline_rounded, color: scheme.error, size: 20),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                authProvider.error!,
                                style: TextStyle(
                                  color: scheme.onErrorContainer,
                                  fontSize: 13,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                          ],
                        ),
                      );
                    },
                  ),

                  // Login Button
                  Consumer<AuthProvider>(
                    builder: (context, authProvider, child) {
                      return SizedBox(
                        width: double.infinity,
                        child: FilledButton(
                          onPressed: authProvider.isLoading ? null : _login,
                          child: authProvider.isLoading
                              ? const SizedBox(
                                  width: 22,
                                  height: 22,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2.4,
                                    color: Colors.white,
                                  ),
                                )
                              : Text(localizations.signIn),
                        ),
                      );
                    },
                  ),

                  const SizedBox(height: 18),

                  // Register link
                  GestureDetector(
                    onTap: _openRegister,
                    child: RichText(
                      text: TextSpan(
                        style: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurfaceVariant),
                        children: [
                          TextSpan(text: localizations.newHerePrefix),
                          TextSpan(
                            text: localizations.createAnAccount,
                            style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.accentFor(context)),
                          ),
                        ],
                      ),
                    ),
                  ),

                  // Web only: link to the latest Android APK (renders nothing,
                  // spacing included, anywhere else).
                  const AndroidDownloadLink(),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  void _login() async {
    if (_formKey.currentState!.validate()) {
      final authProvider =
          Provider.of<AuthProvider>(context, listen: false);
      final email = _emailController.text.trim();
      final password = _passwordController.text;
      final success = await authProvider.login(email: email, password: password);

      if (!mounted) return;
      if (authProvider.needsVerification) {
        Navigator.push(context, MaterialPageRoute(builder: (_) => VerifyEmailScreen(email: email, password: password)));
        return;
      }
      // Refused as suspended: the suspended screen is showing underneath a
      // pushed login, so reset to the root to reveal it.
      if (!success && !widget.embedded && authProvider.suspended != null) {
        Navigator.of(context).pushNamedAndRemoveUntil('/', (route) => false);
        return;
      }
      if (!success) return;
      // When shown by AuthWrapper (the root route), AuthWrapper itself
      // switches to the force-update check / HomeScreen. When this login
      // screen was pushed on top of something else, go back to a single
      // fresh root so no duplicate HomeScreens pile up.
      if (!widget.embedded) {
        Navigator.of(context).pushNamedAndRemoveUntil('/', (route) => false);
      }
    }
  }

  Future<void> _openRegister() async {
    // The owner has closed sign-ups: show their message instead.
    final closed = AppControlProvider.maybeOf(context, listen: false)?.pausedMessage('signups');
    if (closed != null) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(closed)));
      return;
    }
    // AuthProvider.error is shared between Login and Register: clear it when
    // leaving for Register and again when coming back, so neither screen
    // shows the other's error.
    Provider.of<AuthProvider>(context, listen: false).clearError();
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => RegisterScreen()),
    );
    if (!mounted) return;
    Provider.of<AuthProvider>(context, listen: false).clearError();
  }

  @override
  void dispose() {
    _emailController.dispose();
    _passwordController.dispose();
    super.dispose();
  }
}
