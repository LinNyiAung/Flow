import 'package:flutter/material.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/contact_details.dart';

/// "Contact us directly": the owner's email (tap: opens the email app), Viber
/// number (tap: opens a Viber chat), Telegram number or username (tap: opens
/// its t.me link), Facebook page and Messenger link (tap: opens the link; shown
/// without `https://`). When a link cannot be opened the shown value is copied
/// to the clipboard and a snackbar says so. Each line is hidden when the owner
/// has not set it, and the whole block when none is set.
class OwnerContactBlock extends StatelessWidget {
  const OwnerContactBlock({
    super.key,
    required this.contact,
    this.centered = false,
  });

  final OwnerContact contact;

  /// Centre the lines (inside the Upgrade screen's contact box) instead of
  /// aligning them to the start (inside the dialog).
  final bool centered;

  @override
  Widget build(BuildContext context) {
    if (contact.isEmpty) return const SizedBox.shrink();
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    return Column(
      key: const Key('owner-contact'),
      crossAxisAlignment:
          centered ? CrossAxisAlignment.center : CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          l.ownerContactTitle,
          style: TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.w700,
            color: scheme.onSurface,
          ),
        ),
        if (contact.hasEmail)
          _ContactLine(
            key: const Key('owner-contact-email'),
            icon: Icons.mail_outline_rounded,
            label: l.ownerContactEmail,
            value: contact.email,
            centered: centered,
            onTap: () => _open(
              context,
              mailtoUri(contact.email),
              contact.email,
              l.ownerContactEmailFailed(contact.email),
            ),
          ),
        if (contact.hasViber)
          _ContactLine(
            key: const Key('owner-contact-viber'),
            icon: Icons.chat_rounded,
            label: l.ownerContactViber,
            value: contact.viber,
            centered: centered,
            onTap: () => _open(
              context,
              viberChatUri(contact.viber),
              contact.viber,
              l.ownerContactViberFailed(contact.viber),
            ),
          ),
        if (contact.hasTelegram)
          _ContactLine(
            key: const Key('owner-contact-telegram'),
            icon: Icons.send_rounded,
            label: l.ownerContactTelegram,
            value: contact.telegram,
            centered: centered,
            onTap: () => _open(
              context,
              telegramUri(contact.telegram),
              contact.telegram,
              l.ownerContactTelegramFailed(contact.telegram),
            ),
          ),
        if (contact.hasFacebook)
          _linkLine(
            context,
            key: const Key('owner-contact-facebook'),
            icon: Icons.facebook,
            label: l.ownerContactFacebook,
            uri: facebookUri(contact.facebook),
            shown: contactLinkDisplay(contact.facebook),
            failed: l.ownerContactFacebookFailed,
          ),
        if (contact.hasMessenger)
          _linkLine(
            context,
            key: const Key('owner-contact-messenger'),
            icon: Icons.messenger_outline_rounded,
            label: l.ownerContactMessenger,
            uri: messengerUri(contact.messenger),
            shown: contactLinkDisplay(contact.messenger),
            failed: l.ownerContactMessengerFailed,
          ),
      ],
    );
  }

  /// A line for a link ([uri]) shown as [shown] (no `https://`), which is
  /// also what is copied when it cannot be opened.
  Widget _linkLine(
    BuildContext context, {
    required Key key,
    required IconData icon,
    required String label,
    required Uri uri,
    required String shown,
    required String Function(String link) failed,
  }) =>
      _ContactLine(
        key: key,
        icon: icon,
        label: label,
        value: shown,
        centered: centered,
        onTap: () => _open(context, uri, shown, failed(shown)),
      );

  Future<void> _open(
    BuildContext context,
    Uri uri,
    String value,
    String failedMessage,
  ) async {
    final messenger = ScaffoldMessenger.of(context);
    final opened = await openContactLink(uri, value);
    if (!opened) {
      messenger.showSnackBar(SnackBar(content: Text(failedMessage)));
    }
  }
}

class _ContactLine extends StatelessWidget {
  const _ContactLine({
    super.key,
    required this.icon,
    required this.label,
    required this.value,
    required this.centered,
    required this.onTap,
  });

  final IconData icon;
  final String label;
  final String value;
  final bool centered;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(8),
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 40),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          mainAxisAlignment:
              centered ? MainAxisAlignment.center : MainAxisAlignment.start,
          children: [
            Icon(icon, size: 18, color: AppTheme.accentFor(context)),
            const SizedBox(width: 8),
            Text(
              '$label: ',
              style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant),
            ),
            Flexible(
              child: Text(
                value,
                style: TextStyle(
                  fontSize: 13,
                  fontWeight: FontWeight.w600,
                  color: AppTheme.accentFor(context),
                  decoration: TextDecoration.underline,
                  decorationColor: AppTheme.accentFor(context),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
