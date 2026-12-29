import 'package:flutter/material.dart';
import 'package:pinput/pinput.dart';
import '../../services/localization_service.dart';
import '../../theme/app_theme.dart';

// What the screens around signing in share: the forgotten password and the code that confirms a new email address.

/// Full-bleed auth screen layout — no card, no gradient. The theme's
/// scaffold background (surface) shows straight through, matching the
/// register / login screens.
class AuthShell extends StatelessWidget {
  final Widget child;
  const AuthShell({super.key, required this.child});

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(24, 20, 24, 40),
        child: child,
      ),
    );
  }
}

class AuthBackArrow extends StatelessWidget {
  final VoidCallback onTap;
  const AuthBackArrow({super.key, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return Align(
      alignment: Alignment.centerLeft,
      child: IconButton(
        tooltip: AppLocalizations.of(context).goBack,
        onPressed: onTap,
        padding: EdgeInsets.zero,
        constraints: const BoxConstraints(minWidth: 40, minHeight: 40),
        icon: const Icon(Icons.arrow_back_rounded),
      ),
    );
  }
}

class AuthStepHeader extends StatelessWidget {
  final IconData icon;
  final String title;
  final String subtitle;
  const AuthStepHeader({super.key, required this.icon, required this.title, required this.subtitle});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const SizedBox(height: 8),
        Container(
          width: 64,
          height: 64,
          decoration: BoxDecoration(color: scheme.primaryContainer, borderRadius: BorderRadius.circular(20)),
          child: Icon(icon, size: 30, color: scheme.onPrimaryContainer),
        ),
        const SizedBox(height: 16),
        Text(
          title,
          style: theme.textTheme.titleLarge?.copyWith(
            fontSize: 28,
            fontWeight: FontWeight.w800,
            letterSpacing: -0.2,
            color: scheme.onSurface,
          ),
        ),
        const SizedBox(height: 6),
        Text(
          subtitle,
          style: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurfaceVariant, height: 1.4),
        ),
      ],
    );
  }
}

class AuthPrimaryButton extends StatelessWidget {
  final String label;
  final bool isLoading;
  final VoidCallback onPressed;

  const AuthPrimaryButton({
    super.key,
    required this.label,
    required this.isLoading,
    required this.onPressed,
  });

  @override
  Widget build(BuildContext context) {
    return FilledButton(
      onPressed: isLoading ? null : onPressed,
      child: isLoading
          ? const SizedBox(
              width: 22,
              height: 22,
              child: CircularProgressIndicator(strokeWidth: 2.4, color: Colors.white),
            )
          : Text(label),
    );
  }
}

class AuthErrorBanner extends StatelessWidget {
  final String message;
  const AuthErrorBanner({super.key, required this.message});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.all(12),
      margin: const EdgeInsets.only(bottom: 8),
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
              message,
              style: TextStyle(color: scheme.onErrorContainer, fontSize: 13, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
    );
  }
}

class BackToLoginButton extends StatelessWidget {
  const BackToLoginButton({super.key});

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    return Center(
      child: TextButton.icon(
        onPressed: () {
          // Back to the root AuthWrapper (shows login) — no stray screens.
          Navigator.of(context).pushNamedAndRemoveUntil('/', (route) => false);
        },
        icon: const Icon(Icons.arrow_back_rounded, size: 16),
        label: Text(localizations.backToLogin),
      ),
    );
  }
}

/// The six boxes of a code from an email.
class CodeBoxes extends StatelessWidget {
  const CodeBoxes({
    super.key,
    required this.controller,
    required this.focusNode,
    required this.hasError,
    required this.onTyping,
    required this.onCompleted,
  });

  final TextEditingController controller;
  final FocusNode focusNode;
  final bool hasError;

  /// Not when the boxes are emptied.
  final VoidCallback onTyping;
  final VoidCallback onCompleted;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final defaultPinTheme = PinTheme(
      width: 48,
      height: 56,
      textStyle: Theme.of(context).textTheme.titleLarge?.copyWith(
            fontSize: 22,
            fontWeight: FontWeight.w800,
            color: scheme.onSurface,
          ),
      decoration: BoxDecoration(
        color: Theme.of(context).cardTheme.color,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: scheme.outline),
      ),
    );
    // A box with a digit already committed reads with a jade-tinted border;
    // focused gets the full jade ring; a failed verification turns every
    // box's border error-red until the next edit clears it.
    final submittedPinTheme = defaultPinTheme.copyWith(
      decoration: defaultPinTheme.decoration!.copyWith(
        border: Border.all(color: AppTheme.accentFor(context).withValues(alpha: 0.45)),
      ),
    );
    final errorPinTheme = defaultPinTheme.copyWith(
      decoration: defaultPinTheme.decoration!.copyWith(
        border: Border.all(color: scheme.error, width: 1.5),
      ),
    );

    return Semantics(
      label: AppLocalizations.of(context).enterTheCodeTitle,
      child: Pinput(
        length: 6,
        controller: controller,
        focusNode: focusNode,
        defaultPinTheme: defaultPinTheme,
        focusedPinTheme: defaultPinTheme.copyWith(
          decoration: defaultPinTheme.decoration!.copyWith(
            border: Border.all(color: AppTheme.accentFor(context), width: 1.5),
          ),
        ),
        submittedPinTheme: submittedPinTheme,
        followingPinTheme: defaultPinTheme,
        errorPinTheme: errorPinTheme,
        forceErrorState: hasError,
        // Clear the error only when the user types: the code is wiped
        // programmatically after a failed attempt, and that change must
        // not hide the error it just showed.
        onChanged: (value) {
          if (value.isNotEmpty) onTyping();
        },
        onCompleted: (_) => onCompleted(),
      ),
    );
  }
}

/// "Didn't get it?", with how long until a new code can be sent, or the button for it.
class ResendCodeRow extends StatelessWidget {
  const ResendCodeRow({super.key, required this.secondsLeft, required this.isResending, required this.onResend});

  final int secondsLeft;
  final bool isResending;
  final VoidCallback onResend;

  String get _wait =>
      secondsLeft > 99 ? '${secondsLeft ~/ 60}:${(secondsLeft % 60).toString().padLeft(2, '0')}' : '${secondsLeft}s';

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    return Wrap(
      alignment: WrapAlignment.center,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text(
          localizations.didntGetItPrefix,
          style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
        ),
        secondsLeft > 0
            ? Text(
                '${localizations.resendInPrefix} $_wait',
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
              )
            : isResending
                ? SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2, color: AppTheme.accentFor(context)),
                  )
                : GestureDetector(
                    onTap: onResend,
                    child: Text(
                      localizations.sendNewCodeButton,
                      style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.accentFor(context)),
                    ),
                  ),
      ],
    );
  }
}
