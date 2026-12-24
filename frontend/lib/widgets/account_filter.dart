import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:provider/provider.dart';

/// The accounts a page in [currency] can be narrowed to, archived ones
/// included: none in the family book, before the list is read, or with fewer
/// than two to tell apart. The caller is rebuilt when any of that changes.
List<Account> filterAccounts(BuildContext context, Currency? currency) {
  final family = Provider.of<BookModeProvider?>(context)?.isFamily ?? false;
  final provider = Provider.of<AccountProvider?>(context);
  if (family || provider == null || !provider.loaded || currency == null) return const [];
  final accounts = [for (final a in provider.accounts) if (a.currency == currency.code) a];
  return accounts.length < 2 ? const [] : accounts;
}

/// Reads the account list for [filterAccounts] if nobody has yet. A failure
/// leaves the page without the filter.
void loadFilterAccounts(BuildContext context) {
  if (Provider.of<BookModeProvider?>(context, listen: false)?.isFamily ?? false) return;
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
    return InkWell(
      key: const ValueKey('account-filter'),
      borderRadius: BorderRadius.circular(8),
      onTap: () => _pick(context),
      child: Container(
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
      ),
    );
  }

  void _pick(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) {
        Widget option(String? id, String name, {bool archived = false}) => ListTile(
              key: ValueKey('account-option-${id ?? 'all'}'),
              contentPadding: EdgeInsets.zero,
              title: Text(name),
              subtitle: archived ? Text(l.accountArchivedTag) : null,
              selected: id == selectedId,
              trailing: id == selectedId ? Icon(Icons.check_circle_rounded, color: scheme.primary) : null,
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
