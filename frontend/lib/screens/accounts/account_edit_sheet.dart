import 'package:frontend/services/currency_directory.dart';
import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/typed_amount.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart' show AmountDigitsFormatter;
import 'package:frontend/widgets/currency_list_builder.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';

/// An opening balance as typed into the edit field: the currency's decimals at
/// least, two at most, no grouping ("1000" for kyat, "12.50" for dollars,
/// "1000.5" if that is what was stored; never "1000.0").
String openingBalanceText(double value, Currency currency) => formatStoredAmount(value, currency);

IconData accountKindIcon(String kind) => switch (kind) {
      'cash' => Icons.payments_outlined,
      'mobile_wallet' => Icons.phone_android_rounded,
      'bank' => Icons.account_balance_outlined,
      _ => Icons.account_balance_wallet_outlined,
    };

/// The sheet to add an account, or to edit [account]'s name, type and opening
/// balance (its currency is chosen when it is added). Saves through
/// [AccountProvider] and closes; a refusal shows the server's message in it.
class AccountEditSheet extends StatefulWidget {
  final Account? account;

  /// The currency a new account starts in (an entry in a currency with no
  /// account yet); ignored when editing.
  final Currency? currency;

  /// Why the sheet opened, said under its title when the person did not ask for
  /// it (saving an entry with no account to put it on).
  final String? reason;

  const AccountEditSheet({super.key, this.account, this.currency, this.reason});

  static Future<void> show(BuildContext context, {Account? account, Currency? currency, String? reason}) =>
      showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        showDragHandle: true,
        builder: (_) => AccountEditSheet(account: account, currency: currency, reason: reason),
      );

  @override
  State<AccountEditSheet> createState() => _AccountEditSheetState();
}

class _AccountEditSheetState extends State<AccountEditSheet> with SaveGuard {
  late final TextEditingController _name = TextEditingController(text: widget.account?.name ?? '');
  late final TextEditingController _opening = TextEditingController(
      text: widget.account == null || widget.account!.openingBalance == 0
          ? ''
          : openingBalanceText(widget.account!.openingBalance, widget.account!.currencyEnum));
  late final String _initialOpening;
  late String _kind = widget.account?.kind ?? 'cash';
  // A new account starts in a currency that can be chosen: the one asked for
  // (or kyat), else the first active one.
  late Currency _currency =
      widget.account?.currencyEnum ?? CurrencyDirectory.startingCurrency(widget.currency ?? Currency.mmk);
  String? _error;

  @override
  void initState() {
    super.initState();
    _initialOpening = _opening.text;
  }

  @override
  void dispose() {
    _name.dispose();
    _opening.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final l = AppLocalizations.of(context);
    // An opening balance the person did not touch is not sent: the stored one
    // stays, also when it was changed on another device since.
    final untouched = widget.account != null && _opening.text == _initialOpening;
    double? opening;
    if (!untouched) {
      final read = _opening.text.trim().isEmpty
          ? (value: 0.0, problem: null)
          : readTypedAmount(_opening.text, _currency, l,
              zero: true, minus: true, stored: widget.account?.openingBalance);
      if (read.value == null) {
        setState(() => _error = read.problem);
        return;
      }
      opening = read.value;
    }
    final provider = context.read<AccountProvider>();
    setState(() => _error = null);
    try {
      final account = widget.account;
      if (account == null) {
        await provider.create(
            name: _name.text, kind: _kind, currency: _currency, openingBalance: opening!, saveKey: saveKey);
      } else {
        await provider.update(account.id, name: _name.text, kind: _kind, openingBalance: opening);
      }
      closeForm();
    } catch (e) {
      if (!mounted) return;
      if (e is ApiException && e.isAlreadySaved) {
        closeAlreadySaved();
        return;
      }
      setState(() => _error = e.toString().replaceAll('Exception: ', ''));
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final editing = widget.account != null;
    return FormGuard(
      saving: isSaving,
      child: Padding(
      padding: EdgeInsets.fromLTRB(20, 0, 20, 20 + MediaQuery.of(context).viewInsets.bottom),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(editing ? l.accountEdit : l.accountAdd,
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: scheme.onSurface)),
            if (widget.reason != null) ...[
              const SizedBox(height: 6),
              Text(widget.reason!, style: TextStyle(fontSize: 13, height: 1.5, color: scheme.onSurfaceVariant)),
            ],
            const SizedBox(height: 16),
            TextField(
              controller: _name,
              maxLength: 40,
              decoration: InputDecoration(labelText: l.accountName),
            ),
            DropdownButtonFormField<String>(
              value: _kind,
              isExpanded: true,
              decoration: InputDecoration(labelText: l.accountKind),
              items: [
                for (final k in accountKinds)
                  DropdownMenuItem(
                    value: k,
                    child: Row(children: [
                      Icon(accountKindIcon(k), size: 20),
                      const SizedBox(width: 10),
                      Expanded(child: Text(l.accountKindName(k), overflow: TextOverflow.ellipsis)),
                    ]),
                  ),
              ],
              onChanged: (v) => setState(() => _kind = v ?? _kind),
            ),
            if (!editing) ...[
              const SizedBox(height: 12),
              CurrencyListBuilder(
                builder: (_) => DropdownButtonFormField<Currency>(
                  value: _currency,
                  decoration: InputDecoration(labelText: l.currency),
                  items: [
                    for (final c in CurrencyDirectory.choices(own: _currency))
                      DropdownMenuItem(value: c, child: Text(c.displayCode)),
                  ],
                  onChanged: (v) => setState(() => _currency = v ?? _currency),
                ),
              ),
            ],
            const SizedBox(height: 12),
            TextField(
              controller: _opening,
              keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
              inputFormatters: const [AmountDigitsFormatter()],
              decoration: InputDecoration(labelText: l.accountOpeningBalance),
            ),
            if (_error != null) ...[
              const SizedBox(height: 10),
              Text(_error!, style: TextStyle(color: scheme.error)),
            ],
            const SizedBox(height: 16),
            FilledButton(
              onPressed: isSaving ? null : () => guardSave(_save),
              child: isSaving
                  ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                  : Text(l.save),
            ),
          ],
        ),
      ),
      ),
    );
  }
}
