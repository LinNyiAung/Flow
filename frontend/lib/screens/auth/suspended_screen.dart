import 'package:flutter/material.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/contact_details.dart';
import 'package:frontend/widgets/owner_contact_block.dart';
import 'package:provider/provider.dart';

/// Full-screen notice for an account the owner has suspended. Shows no
/// reason: only that the account cannot be used, that the data is safe, and
/// how to contact the owner (hidden when unknown or unreachable).
///
/// With a session ([AccountSuspension.withSession]) the person can check
/// again (the account may have been restored) or sign out; right after a
/// sign-in attempt ([AccountSuspension.atSignIn]) they can only go back to
/// the sign-in form.
class SuspendedScreen extends StatefulWidget {
  const SuspendedScreen({
    super.key,
    this.loadContact = ApiService.getPublicOwnerContact,
  });

  /// Reads the owner's contact details (a seam for tests).
  final Future<OwnerContact> Function() loadContact;

  @override
  State<SuspendedScreen> createState() => _SuspendedScreenState();
}

class _SuspendedScreenState extends State<SuspendedScreen> {
  OwnerContact _contact = OwnerContact.none;
  bool _checking = false;
  String? _message;

  @override
  void initState() {
    super.initState();
    _loadContact();
    // The screen that got the 423 may have shown the server's line as a
    // snackbar on the root messenger; it must not linger here.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) ScaffoldMessenger.maybeOf(context)?.clearSnackBars();
    });
  }

  Future<void> _loadContact() async {
    try {
      final contact = await widget.loadContact();
      if (mounted) setState(() => _contact = contact);
    } catch (_) {
      // No contact block; the buttons still work.
    }
  }

  Future<void> _checkAgain() async {
    final l = AppLocalizations.of(context);
    final auth = context.read<AuthProvider>();
    setState(() {
      _checking = true;
      _message = null;
    });
    final result = await auth.checkSuspendedAgain();
    if (!mounted) return; // cleared: the gate has already moved on
    setState(() {
      _checking = false;
      _message = switch (result) {
        SuspendedCheck.cleared => null,
        SuspendedCheck.stillSuspended => l.accountSuspendedStill,
        SuspendedCheck.unreachable => ApiService.networkErrorMessage,
      };
    });
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final auth = context.watch<AuthProvider>();
    final atSignIn = auth.suspended == AccountSuspension.atSignIn;

    return PopScope(
      canPop: false,
      child: Scaffold(
        body: SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 40),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    width: 96,
                    height: 96,
                    decoration: BoxDecoration(
                      color: scheme.primaryContainer,
                      borderRadius: BorderRadius.circular(28),
                    ),
                    child: Icon(Icons.lock_outline_rounded, size: 48, color: AppTheme.accentFor(context)),
                  ),
                  const SizedBox(height: 24),
                  Text(
                    l.accountSuspendedTitle,
                    textAlign: TextAlign.center,
                    style: theme.textTheme.titleLarge?.copyWith(
                      fontSize: 24,
                      fontWeight: FontWeight.w800,
                      color: scheme.onSurface,
                    ),
                  ),
                  const SizedBox(height: 12),
                  Text(
                    l.accountSuspendedBody,
                    textAlign: TextAlign.center,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      height: 1.5,
                      color: scheme.onSurfaceVariant,
                    ),
                  ),
                  if (!_contact.isEmpty) ...[
                    const SizedBox(height: 20),
                    OwnerContactBlock(contact: _contact, centered: true),
                  ],
                  if (_message != null) ...[
                    const SizedBox(height: 16),
                    Text(
                      _message!,
                      key: const Key('suspended-message'),
                      textAlign: TextAlign.center,
                      style: theme.textTheme.bodyMedium?.copyWith(color: scheme.error),
                    ),
                  ],
                  const SizedBox(height: 24),
                  if (atSignIn)
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton(
                        onPressed: auth.backToSignIn,
                        child: Text(l.accountSuspendedBackToSignIn, textAlign: TextAlign.center),
                      ),
                    )
                  else ...[
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton(
                        onPressed: _checking ? null : _checkAgain,
                        child: _checking
                            ? const SizedBox(
                                width: 20,
                                height: 20,
                                child: CircularProgressIndicator(strokeWidth: 2),
                              )
                            : Text(l.accountSuspendedCheckAgain, textAlign: TextAlign.center),
                      ),
                    ),
                    const SizedBox(height: 8),
                    TextButton(
                      onPressed: _checking ? null : auth.logout,
                      child: Text(l.drawerLogout, textAlign: TextAlign.center),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
