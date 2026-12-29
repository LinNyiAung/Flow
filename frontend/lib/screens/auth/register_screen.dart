import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../providers/app_control_provider.dart';
import '../../providers/auth_provider.dart';
import '../../services/localization_service.dart';
import '../../theme/app_theme.dart';
import 'verify_email_screen.dart';

class RegisterScreen extends StatefulWidget {
  @override
  _RegisterScreenState createState() => _RegisterScreenState();
}

class _RegisterScreenState extends State<RegisterScreen> {
  final _formKey = GlobalKey<FormState>();
  final _nameController = TextEditingController();
  final _emailController = TextEditingController();
  final _passwordController = TextEditingController();
  final _confirmPasswordController = TextEditingController();
  bool _obscurePassword = true;
  bool _obscureConfirmPassword = true;

  /// The account made here, when the person came back from the code screen without a code.
  ({String email, String password})? _made;

  /// AuthProvider.error is shared with the login screen: only show it once
  /// this screen has made its own register attempt, so a login error (e.g.
  /// "Invalid credentials") never appears here.
  bool _showProviderError = false;

  @override
  void initState() {
    super.initState();
    // Drop the login screen's error (after the frame: notifying listeners
    // during build is not allowed).
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      Provider.of<AuthProvider>(context, listen: false).clearError();
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(24, 62, 24, 40),
          child: _buildForm(context),
        ),
      ),
    );
  }

  Widget _buildForm(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final closedMessage = AppControlProvider.maybeOf(context)?.pausedMessage('signups');
    final headingStyle = theme.textTheme.titleLarge?.copyWith(
      fontSize: 28,
      fontWeight: FontWeight.w800,
      letterSpacing: -0.2,
      color: scheme.onSurface,
    );

    return Form(
      key: _formKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          IconButton(
            tooltip: localizations.goBack,
            onPressed: () => Navigator.pop(context),
            padding: EdgeInsets.zero,
            constraints: const BoxConstraints(minWidth: 40, minHeight: 40),
            icon: const Icon(Icons.arrow_back_rounded),
          ),
          const SizedBox(height: 20),
          Text(localizations.createAnAccount, style: headingStyle),
          const SizedBox(height: 6),
          Text(
            localizations.registerTagline,
            style: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurfaceVariant, height: 1.4),
          ),
          const SizedBox(height: 26),

          // Name field
          TextFormField(
            controller: _nameController,
            decoration: InputDecoration(
              labelText: localizations.fullNameLabel,
              prefixIcon: const Icon(Icons.person_outline_rounded),
            ),
            validator: (value) {
              if (value == null || value.isEmpty) {
                return localizations.pleaseEnterName;
              }
              return null;
            },
          ),
          const SizedBox(height: 12),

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
              if (value.length < 6) {
                return localizations.passwordMinLengthError;
              }
              return null;
            },
          ),
          const SizedBox(height: 12),

          // Confirm password field
          TextFormField(
            controller: _confirmPasswordController,
            obscureText: _obscureConfirmPassword,
            decoration: InputDecoration(
              labelText: localizations.confirmPasswordLabel,
              prefixIcon: const Icon(Icons.lock_outline_rounded),
              suffixIcon: IconButton(
                tooltip: _obscureConfirmPassword ? localizations.showPassword : localizations.hidePassword,
                icon: Icon(
                  _obscureConfirmPassword ? Icons.visibility_rounded : Icons.visibility_off_rounded,
                ),
                onPressed: () {
                  setState(() {
                    _obscureConfirmPassword = !_obscureConfirmPassword;
                  });
                },
              ),
            ),
            validator: (value) {
              if (value == null || value.isEmpty) {
                return localizations.confirmPasswordError;
              }
              if (value != _passwordController.text) {
                return localizations.passwordsNotMatch;
              }
              return null;
            },
          ),
          const SizedBox(height: 18),

          // Consent line — replaces the old checkbox. Nothing about consent
          // is sent to the API either way, so this is a visual-only change.
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: scheme.outlineVariant,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.verified_user_rounded, size: 20, color: AppTheme.accentFor(context)),
                const SizedBox(width: 10),
                Expanded(
                  child: RichText(
                    text: TextSpan(
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant, height: 1.55),
                      children: [
                        TextSpan(text: localizations.byContinuingAcceptPrefix),
                        TextSpan(
                          text: localizations.termsLinkText,
                          style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.accentFor(context)),
                          recognizer: _tapGesture(_showTermsAndConditions),
                        ),
                        TextSpan(text: localizations.andConnector),
                        TextSpan(
                          text: localizations.privacyPolicyLinkText,
                          style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.accentFor(context)),
                          recognizer: _tapGesture(_showPrivacyPolicy),
                        ),
                        TextSpan(text: localizations.neverSellDataSuffix),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 20),

          // Sign-ups switched off by the owner: say so, with their message.
          if (closedMessage != null)
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              margin: const EdgeInsets.only(bottom: 12),
              decoration: BoxDecoration(
                color: scheme.errorContainer,
                borderRadius: BorderRadius.circular(12),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(Icons.info_outline_rounded, color: scheme.error, size: 20),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          localizations.signupsClosedTitle,
                          style: TextStyle(color: scheme.onErrorContainer, fontSize: 13, fontWeight: FontWeight.w800),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          closedMessage,
                          style: TextStyle(color: scheme.onErrorContainer, fontSize: 13, fontWeight: FontWeight.w600),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),

          // Error message
          Consumer<AuthProvider>(
            builder: (context, authProvider, child) {
              if (!_showProviderError || authProvider.error == null) {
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
                        style: TextStyle(color: scheme.onErrorContainer, fontSize: 13, fontWeight: FontWeight.w600),
                      ),
                    ),
                  ],
                ),
              );
            },
          ),

          // Register button
          Consumer<AuthProvider>(
            builder: (context, authProvider, child) {
              return SizedBox(
                width: double.infinity,
                child: FilledButton(
                  onPressed: authProvider.isLoading || closedMessage != null ? null : _register,
                  child: authProvider.isLoading
                      ? const SizedBox(
                          width: 22,
                          height: 22,
                          child: CircularProgressIndicator(strokeWidth: 2.4, color: Colors.white),
                        )
                      : Text(localizations.createAccountButton),
                ),
              );
            },
          ),
          const SizedBox(height: 16),

          Center(
            child: GestureDetector(
              onTap: () => Navigator.pop(context),
              child: RichText(
                text: TextSpan(
                  style: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurfaceVariant),
                  children: [
                    TextSpan(text: localizations.alreadyHaveAccountPrefix),
                    TextSpan(text: localizations.signIn, style: TextStyle(fontWeight: FontWeight.w700, color: AppTheme.accentFor(context))),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  void _register() async {
    if (_formKey.currentState!.validate()) {
      final authProvider = Provider.of<AuthProvider>(context, listen: false);
      final email = _emailController.text.trim();
      final password = _passwordController.text;
      if (_made == (email: email, password: password)) return _askForCode();
      setState(() => _showProviderError = true);
      final success = await authProvider.register(
        name: _nameController.text.trim(),
        email: email,
        password: password,
      );

      if (!mounted) return;
      if (success && authProvider.isAuthenticated) {
        // Already-verified account (e.g. verification disabled server-side).
        Navigator.of(context).pushNamedAndRemoveUntil('/', (route) => false);
        return;
      }
      if (success) {
        _made = (email: email, password: password);
        _askForCode();
      }
    }
  }

  void _askForCode() => Navigator.push(
        context,
        MaterialPageRoute(
          builder: (_) => VerifyEmailScreen(email: _made!.email, password: _made!.password, isNew: true),
        ),
      );

  GestureRecognizer _tapGesture(VoidCallback onTap) {
    final recognizer = TapGestureRecognizer()..onTap = onTap;
    return recognizer;
  }

  void _showTermsAndConditions() {
    showDialog(
      context: context,
      builder: (context) {
        final localizations = AppLocalizations.of(context);
        final dialogScheme = Theme.of(context).colorScheme;
        return AlertDialog(
          title: Row(
            children: [
              Icon(Icons.description_rounded, color: AppTheme.accentFor(context)),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  localizations.termsAndConditionsTitle,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ],
          ),
          content: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  localizations.welcomeToToePwarTagline,
                  style: TextStyle(fontWeight: FontWeight.w600, fontSize: 14, color: dialogScheme.onSurface),
                ),
                const SizedBox(height: 12),
                Text(
                  localizations.termsAndConditionsBody,
                  style: TextStyle(fontSize: 13, color: dialogScheme.onSurfaceVariant, height: 1.5),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: Text(localizations.close),
            ),
          ],
        );
      },
    );
  }

  void _showPrivacyPolicy() {
    showDialog(
      context: context,
      builder: (context) {
        final localizations = AppLocalizations.of(context);
        final dialogScheme = Theme.of(context).colorScheme;
        return AlertDialog(
          title: Row(
            children: [
              Icon(Icons.privacy_tip_rounded, color: AppTheme.accentFor(context)),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  localizations.privacyPolicyTitle,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ],
          ),
          content: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  localizations.yourPrivacyMattersTitle,
                  style: TextStyle(fontWeight: FontWeight.w600, fontSize: 14, color: dialogScheme.onSurface),
                ),
                const SizedBox(height: 12),
                Text(
                  localizations.privacyPolicyBody,
                  style: TextStyle(fontSize: 13, color: dialogScheme.onSurfaceVariant, height: 1.5),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: Text(localizations.close),
            ),
          ],
        );
      },
    );
  }

  @override
  void dispose() {
    _nameController.dispose();
    _emailController.dispose();
    _passwordController.dispose();
    _confirmPasswordController.dispose();
    super.dispose();
  }
}
