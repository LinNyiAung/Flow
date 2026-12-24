import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:provider/provider.dart';

bool isFamilyBook(BuildContext context, {bool listen = false}) =>
    Provider.of<BookModeProvider?>(context, listen: listen)?.isFamily ?? false;

/// The accounts a page in [currency] can be narrowed to, archived ones
/// included: none in the family book, before the list is read, or with fewer
/// than two to tell apart. With [listen], the caller is rebuilt when any of that
/// changes.
List<Account> filterAccounts(BuildContext context, Currency? currency, {bool listen = true}) {
  final family = isFamilyBook(context, listen: listen);
  final provider = Provider.of<AccountProvider?>(context, listen: listen);
  if (family || provider == null || !provider.loaded || currency == null) return const [];
  final accounts = [for (final a in provider.accounts) if (a.currency == currency.code) a];
  return accounts.length < 2 ? const [] : accounts;
}

/// Reads the account list for [filterAccounts] if nobody has yet. A failure
/// leaves the page without the filter.
void loadFilterAccounts(BuildContext context) {
  if (isFamilyBook(context)) return;
  final provider = Provider.of<AccountProvider?>(context, listen: false);
  if (provider != null && !provider.loaded && !provider.isLoading) provider.load();
}

/// "All accounts" or the chosen account's name; a tap opens the choice.
class AccountFilterButton extends StatelessWidget {
  const AccountFilterButton({super.key, required this.accounts, required this.selectedId, required this.onSelected});

  final List<Account> accounts;
  final String? selectedId;
  final ValueChanged<String?> onSelected;

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    var label = l.accountAll;
    for (final a in accounts) {
      if (a.id == selectedId) label = a.name;
    }
    // Read as one button that says what the name is of.
    return MergeSemantics(
      child: Semantics(
        button: true,
        label: l.accountFilterSpoken(label),
        child: InkWell(
          key: const ValueKey('account-filter'),
          borderRadius: BorderRadius.circular(8),
          onTap: () => _pick(context),
          child: ExcludeSemantics(child: _face(scheme, label)),
        ),
      ),
    );
  }

  Widget _face(ColorScheme scheme, String label) {
    return Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: scheme.outline),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.account_balance_wallet_rounded, size: 16, color: scheme.onSurfaceVariant),
            const SizedBox(width: 6),
            Flexible(
              child: Text(
                label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurface),
              ),
            ),
            const SizedBox(width: 2),
            Icon(Icons.expand_more_rounded, size: 16, color: scheme.onSurfaceVariant),
          ],
        ),
      );
  }

  void _pick(BuildContext context) {
    final l = AppLocalizations.of(context);
    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) {
        Widget option(String? id, String name, {bool archived = false}) => ListTile(
              key: ValueKey('account-option-${id ?? 'all'}'),
              contentPadding: EdgeInsets.zero,
              title: Text(name),
              subtitle: archived ? Text(l.accountArchivedTag) : null,
              selected: id == selectedId,
              // The theme's primary is hard to read as text on the dark sheet.
              selectedColor: AppTheme.accentFor(context),
              trailing: id == selectedId ? const Icon(Icons.check_circle_rounded) : null,
              onTap: () {
                Navigator.pop(sheetContext);
                onSelected(id);
              },
            );
        // Scrolls when large text or a long list is higher than the screen.
        return SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(l.account, style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 12),
              option(null, l.accountAll),
              for (final a in accounts) option(a.id, a.name, archived: a.archived),
            ],
          ),
        );
      },
    );
  }
}
