import 'package:flutter/material.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/entry_sheet.dart';
import 'package:provider/provider.dart';

/// What the app sends in place of an account id for the family's wallet: the
/// server resolves it to the wallet in the entry's currency (made when the
/// family has none yet).
const String familyWalletId = 'family_wallet';

/// One thing the picker offers: an account of the person, or the family wallet.
class AccountChoice {
  final String id;
  final String name;

  /// The account's kind (`cash`, ...); null for the family wallet.
  final String? kind;

  /// An archived account (offered only where money may leave it).
  final bool archived;

  const AccountChoice({required this.id, required this.name, this.kind, this.archived = false});

  bool get isFamilyWallet => id == familyWalletId;
}

/// The account an entry is paid from / received into: a tappable field that
/// opens the list of accounts in [currency].
///
/// * Personal book: the person's non-archived accounts in [currency].
/// * Family book ([isFamilyBook]): "Family wallet" plus the person's own
///   accounts in [currency]; only "Family wallet" for income ([isIncome]) or
///   where nothing can be paid from an own account ([walletOnly]).
/// * [selectedId] (an account id, or [familyWalletId]) is what the form holds;
///   null shows the default (the last-used account in [currency], or the
///   family wallet). An archived account that is [selectedId] stays on the
///   list, so an old entry keeps showing its own account.
/// * No account in [currency] (personal book): the field reads "Add an
///   account" and opens that sheet.
///
/// Draws nothing where there is no [AccountProvider] in the tree. The form
/// sends [resolve]d id, or what [idForSave] returns.
class AccountPickerField extends StatefulWidget {
  const AccountPickerField({
    super.key,
    required this.currency,
    required this.isFamilyBook,
    required this.selectedId,
    required this.onChanged,
    required this.label,
    this.isIncome = false,
    this.walletOnly = false,
    this.asCell = false,
    this.whyWallet,
  });

  static const Key fieldKey = ValueKey('account-picker');
  static Key choiceKey(String id) => ValueKey('account-choice-$id');

  final Currency currency;
  final bool isFamilyBook;

  /// An account id, [familyWalletId], or null for the default.
  final String? selectedId;
  final ValueChanged<String> onChanged;

  /// "Paid from" or "Received into".
  final String label;

  /// Income entry: in the family book only the Family wallet can receive it
  /// (the server refuses an own account on anything but spending).
  final bool isIncome;

  /// Family book: only the Family wallet is offered and sent, whatever the
  /// type, for a save that cannot pay a bill from an own account (voice
  /// review's batch save makes no family payments, Ruling F-I1).
  final bool walletOnly;

  /// Drawn as an [EntryCell] of an entry form's details.
  final bool asCell;

  /// Why the Family wallet is used and not the account that was picked: said in
  /// the list, and the wallet stands out.
  final String? whyWallet;

  /// Family book and only the wallet can take it (income, or [walletOnly]).
  static bool _walletOnly(bool isFamilyBook, bool isIncome, bool walletOnly) =>
      isFamilyBook && (isIncome || walletOnly);

  /// What the picker offers for [currency] (see the class comment).
  static List<AccountChoice> choices(
    AccountProvider provider,
    AppLocalizations l, {
    required Currency currency,
    required bool isFamilyBook,
    String? selectedId,
    bool isIncome = false,
    bool walletOnly = false,
  }) {
    final code = currency.code;
    if (_walletOnly(isFamilyBook, isIncome, walletOnly)) return [AccountChoice(id: familyWalletId, name: l.accountFamilyWallet)];
    return [
      if (isFamilyBook) AccountChoice(id: familyWalletId, name: l.accountFamilyWallet),
      for (final a in provider.accounts)
        if (a.currency == code && (!a.archived || a.id == selectedId))
          AccountChoice(id: a.id, name: a.name, kind: a.kind),
    ];
  }

  /// The id the form holds: [selectedId] when it is on the list, else the
  /// default (the family wallet in the family book; the last-used account in
  /// [currency] in the personal one; null when there is none).
  static String? resolve(
    AccountProvider provider, {
    required Currency currency,
    required bool isFamilyBook,
    String? selectedId,
    bool isIncome = false,
    bool walletOnly = false,
  }) {
    if (_walletOnly(isFamilyBook, isIncome, walletOnly)) return familyWalletId;
    if (selectedId != null) {
      if (isFamilyBook && selectedId == familyWalletId) return selectedId;
      final account = provider.byId(selectedId);
      if (account != null && account.currency == currency.code) return selectedId;
    }
    if (isFamilyBook) return familyWalletId;
    return provider.defaultFor(currency.code)?.id;
  }

  /// The account to send when saving. Reads the accounts first if they were
  /// never loaded. A personal entry in a currency with no account opens "Add an
  /// account" first and goes on with the new one; [AccountSaveChoice.proceed]
  /// is false when that was dismissed. While the accounts can't be read it is
  /// [selectedId], which the page shows once they are; none: the server picks,
  /// as without an [AccountProvider]. [loads] false: whoever saves several
  /// entries has tried to read them already.
  static Future<AccountSaveChoice> idForSave(
    BuildContext context, {
    required Currency currency,
    required bool isFamilyBook,
    String? selectedId,
    bool isIncome = false,
    bool walletOnly = false,
    bool loads = true,
  }) async {
    final provider = Provider.of<AccountProvider?>(context, listen: false);
    if (provider == null) return const AccountSaveChoice(proceed: true);
    if (loads && !provider.loaded) await provider.load();
    if (!provider.loaded) {
      final id = _walletOnly(isFamilyBook, isIncome, walletOnly) ? familyWalletId : selectedId;
      return AccountSaveChoice(proceed: true, id: id);
    }
    String? id = resolve(provider,
        currency: currency,
        isFamilyBook: isFamilyBook,
        selectedId: selectedId,
        isIncome: isIncome,
        walletOnly: walletOnly);
    if (id == null && context.mounted) {
      await AccountEditSheet.show(context, currency: currency);
      id = resolve(provider,
          currency: currency,
          isFamilyBook: isFamilyBook,
          selectedId: selectedId,
          isIncome: isIncome,
          walletOnly: walletOnly);
      if (id == null) return const AccountSaveChoice(proceed: false);
    }
    return AccountSaveChoice(proceed: true, id: id);
  }

  @override
  State<AccountPickerField> createState() => _AccountPickerFieldState();
}

/// What [AccountPickerField.idForSave] decided.
class AccountSaveChoice {
  final bool proceed;
  final String? id;

  const AccountSaveChoice({required this.proceed, this.id});
}

class _AccountPickerFieldState extends State<AccountPickerField> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final provider = Provider.of<AccountProvider?>(context, listen: false);
      if (provider != null && !provider.loaded && !provider.isLoading) provider.load();
    });
  }

  Future<void> _open(List<AccountChoice> choices, String? current) async {
    if (choices.where((c) => !c.isFamilyWallet).isEmpty && !widget.isFamilyBook) {
      await AccountEditSheet.show(context, currency: widget.currency);
      return;
    }
    final why = widget.whyWallet;
    final picked = await showEntrySheet<String>(
      context,
      title: widget.label,
      builder: (sheetContext) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SheetOptions(
            children: [
              for (final c in choices)
                SheetOption(
                  key: AccountPickerField.choiceKey(c.id),
                  icon: c.isFamilyWallet ? Icons.family_restroom_rounded : accountKindIcon(c.kind ?? 'other'),
                  label: c.name,
                  selected: c.id == current,
                  onTap: () => Navigator.pop(sheetContext, c.id),
                ),
            ],
          ),
          if (why != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(4, 12, 4, 0),
              child: Text(
                why,
                style: TextStyle(fontSize: 13, height: 1.5, color: Theme.of(sheetContext).colorScheme.tertiary),
              ),
            ),
        ],
      ),
    );
    if (picked != null) widget.onChanged(picked);
  }

  @override
  Widget build(BuildContext context) {
    final provider = Provider.of<AccountProvider?>(context);
    if (provider == null) return const SizedBox.shrink();
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    // Until the accounts are read the field has nothing true to say: it shows
    // the label with a spinner (or, after a failed read, a tap to try again);
    // Save then lets the server pick the account.
    if (!provider.loaded && widget.asCell) {
      return EntryCell(
        key: AccountPickerField.fieldKey,
        icon: Icons.account_balance_wallet_rounded,
        label: widget.label,
        // This is true, and sent, without them.
        value: AccountPickerField._walletOnly(widget.isFamilyBook, widget.isIncome, widget.walletOnly)
            ? l.accountFamilyWallet
            : '',
        trailing: provider.isLoading
            ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
            : Icon(Icons.refresh_rounded, size: 20, color: scheme.onSurfaceVariant),
        onTap: provider.isLoading ? null : provider.load,
      );
    }
    if (!provider.loaded) {
      return InkWell(
        key: AccountPickerField.fieldKey,
        onTap: provider.isLoading ? null : provider.load,
        borderRadius: BorderRadius.circular(12),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          constraints: const BoxConstraints(minHeight: 56),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: scheme.outline),
          ),
          child: Row(
            children: [
              Icon(Icons.account_balance_wallet_outlined, color: scheme.onSurfaceVariant),
              const SizedBox(width: 12),
              Expanded(
                child: Text(widget.label,
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant)),
              ),
              if (provider.isLoading)
                const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
              else
                Icon(Icons.refresh_rounded, color: scheme.onSurfaceVariant),
            ],
          ),
        ),
      );
    }
    final choices = AccountPickerField.choices(provider, l,
        currency: widget.currency,
        isFamilyBook: widget.isFamilyBook,
        selectedId: widget.selectedId,
        isIncome: widget.isIncome,
        walletOnly: widget.walletOnly);
    final current = AccountPickerField.resolve(provider,
        currency: widget.currency,
        isFamilyBook: widget.isFamilyBook,
        selectedId: widget.selectedId,
        isIncome: widget.isIncome,
        walletOnly: widget.walletOnly);
    final chosen = choices.where((c) => c.id == current).firstOrNull;
    final empty = chosen == null;
    if (widget.asCell) {
      return EntryCell(
        key: AccountPickerField.fieldKey,
        icon: Icons.account_balance_wallet_rounded,
        label: widget.label,
        value: empty ? l.accountAdd : chosen.name,
        valueColor: empty
            ? AppTheme.accentFor(context)
            : widget.whyWallet != null
                ? scheme.tertiary
                : null,
        onTap: () => _open(choices, current),
      );
    }
    return InkWell(
      key: AccountPickerField.fieldKey,
      onTap: () => _open(choices, current),
      borderRadius: BorderRadius.circular(12),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: scheme.outline),
        ),
        child: Row(
          children: [
            Icon(
              empty
                  ? Icons.add_circle_outline_rounded
                  : (chosen.isFamilyWallet ? Icons.family_restroom_rounded : accountKindIcon(chosen.kind ?? 'other')),
              color: scheme.onSurface,
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(widget.label, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant)),
                  Text(
                    empty ? l.accountAdd : chosen.name,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                  ),
                ],
              ),
            ),
            Icon(Icons.expand_more_rounded, color: scheme.onSurfaceVariant),
          ],
        ),
      ),
    );
  }
}

/// A read-only "Paid from: Family wallet" line, for another member's entry
/// whose account the person may not change.
class WalletLine extends StatelessWidget {
  const WalletLine({super.key, required this.label});

  static const Key lineKey = ValueKey('wallet-line');

  final String label;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final l = AppLocalizations.of(context);
    return Container(
      key: lineKey,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: scheme.outline),
      ),
      child: Row(
        children: [
          Icon(Icons.lock_outline_rounded, color: scheme.onSurfaceVariant, size: 20),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              '$label: ${l.accountFamilyWallet}',
              style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
            ),
          ),
        ],
      ),
    );
  }
}

/// A read-only line for an entry a family member paid from their own account:
/// "Paid by Aye". The account itself is theirs alone and never shown.
class PaidByLine extends StatelessWidget {
  const PaidByLine({super.key, required this.name});

  static const Key lineKey = ValueKey('paid-by-line');

  final String name;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      key: lineKey,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: scheme.outline),
      ),
      child: Row(
        children: [
          Icon(Icons.lock_outline_rounded, color: scheme.onSurfaceVariant, size: 20),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              AppLocalizations.of(context).accountPaidBy(name),
              style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
            ),
          ),
        ],
      ),
    );
  }
}
