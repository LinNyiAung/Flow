import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:provider/provider.dart';

/// Moves money between two of the person's accounts, or between one of them
/// and the family wallet: from and to, an amount, a date (today) and a note.
/// Pops `true` once the money moved (the caller refreshes its book and says
/// so); a refusal shows on the screen in the server's own words.
///
/// * From and to are the person's non-archived accounts, plus "Family wallet"
///   for a member of a family (not while the family is read-only). From also
///   offers the archived accounts, marked, so one can be emptied; money never
///   goes into an archived account.
/// * The currency is the from-account's, so the to-choices are the accounts in
///   that currency, without the from-account itself. Out of the family wallet
///   the currency is the to-account's.
class MoveMoneyScreen extends StatefulWidget {
  const MoveMoneyScreen({super.key});

  static const Key fromKey = ValueKey('move-from-field');
  static const Key toKey = ValueKey('move-to-field');
  static const Key amountKey = ValueKey('move-amount');
  static const Key noteKey = ValueKey('move-note');
  static const Key dateKey = ValueKey('move-date');
  static const Key submitKey = ValueKey('move-submit');

  /// The accounts the from-side offers: the non-archived ones, then the
  /// archived ones (marked), then the family wallet when [wallet].
  static List<AccountChoice> fromChoices(AccountProvider provider, AppLocalizations l, {required bool wallet}) => [
        for (final a in provider.activeAccounts) AccountChoice(id: a.id, name: a.name, kind: a.kind),
        for (final a in provider.archivedAccounts) AccountChoice(id: a.id, name: a.name, kind: a.kind, archived: true),
        if (wallet) AccountChoice(id: familyWalletId, name: l.accountFamilyWallet),
      ];

  /// The accounts the to-side offers, given the chosen [fromId] (an account id
  /// or [familyWalletId], or null): see the class comment. [wallet]: the family
  /// wallet is on offer.
  static List<AccountChoice> toChoices(
    AccountProvider provider,
    AppLocalizations l, {
    required String? fromId,
    required bool wallet,
  }) {
    final from = fromId == null || fromId == familyWalletId ? null : provider.byId(fromId);
    return [
      for (final a in provider.activeAccounts)
        if (a.id != fromId && (from == null || a.currency == from.currency))
          AccountChoice(id: a.id, name: a.name, kind: a.kind),
      if (wallet && fromId != familyWalletId) AccountChoice(id: familyWalletId, name: l.accountFamilyWallet),
    ];
  }

  @override
  State<MoveMoneyScreen> createState() => _MoveMoneyScreenState();
}

class _MoveMoneyScreenState extends State<MoveMoneyScreen> {
  final _amount = TextEditingController();
  final _note = TextEditingController();
  String? _fromId;
  String? _toId;
  DateTime _date = DateTime.now();
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final provider = context.read<AccountProvider>();
      if (!provider.loaded && !provider.isLoading) provider.load();
    });
  }

  @override
  void dispose() {
    _amount.dispose();
    _note.dispose();
    super.dispose();
  }

  /// Whether "Family wallet" is on offer: a member of a family whose family
  /// takes new entries.
  bool _walletOffered(AccountProvider provider) {
    if (provider.familyWallet == null) return false;
    return !(Provider.of<FamilyProvider?>(context, listen: false)?.readOnly ?? false);
  }

  /// The currency of the move: the from-account's, else (out of the wallet)
  /// the to-account's; null while neither is an account.
  Currency? _currency(AccountProvider provider) {
    for (final id in [_fromId, _toId]) {
      if (id == null || id == familyWalletId) continue;
      final account = provider.byId(id);
      if (account != null) return account.currencyEnum;
    }
    return null;
  }

  double? get _parsedAmount {
    final value = double.tryParse(_amount.text);
    return value == null || value <= 0 ? null : value;
  }

  Future<void> _pick({required bool from}) async {
    final provider = context.read<AccountProvider>();
    final l = AppLocalizations.of(context);
    final wallet = _walletOffered(provider);
    final choices = from
        ? MoveMoneyScreen.fromChoices(provider, l, wallet: wallet)
        : MoveMoneyScreen.toChoices(provider, l, fromId: _fromId, wallet: wallet);
    if (choices.isEmpty) return;
    final current = from ? _fromId : _toId;
    final picked = await showModalBottomSheet<String>(
      context: context,
      showDragHandle: true,
      builder: (sheetContext) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          children: [
            for (final c in choices)
              ListTile(
                key: AccountPickerField.choiceKey(c.id),
                leading: Icon(c.isFamilyWallet ? Icons.family_restroom_rounded : accountKindIcon(c.kind ?? 'other')),
                title: Text(c.name),
                subtitle: c.archived ? Text(l.accountArchivedTag) : null,
                trailing: c.id == current
                    ? Icon(Icons.check_rounded, color: Theme.of(sheetContext).colorScheme.primary)
                    : null,
                onTap: () => Navigator.pop(sheetContext, c.id),
              ),
          ],
        ),
      ),
    );
    if (picked == null || !mounted) return;
    setState(() {
      _error = null;
      if (from) {
        _fromId = picked;
        // The to-side keeps its pick only while it is still on offer.
        final stillOffered = MoveMoneyScreen.toChoices(provider, l, fromId: _fromId, wallet: wallet)
            .any((c) => c.id == _toId);
        if (!stillOffered) _toId = null;
      } else {
        _toId = picked;
      }
      // Drop decimals the new currency does not have.
      final decimals = _currency(provider)?.decimals;
      if (decimals != null && _amount.text.contains('.')) {
        final parts = _amount.text.split('.');
        _amount.text = decimals == 0 ? parts.first : '${parts.first}.${parts[1].substring(0, parts[1].length.clamp(0, decimals))}';
      }
    });
  }

  Future<void> _pickDate() async {
    final bounds = DatePickerBounds.clamped(
      initialDate: _date,
      firstDate: DateTime(2000),
      lastDate: DateTime.now(),
    );
    final picked = await showDatePicker(
      context: context,
      initialDate: bounds.initialDate,
      firstDate: bounds.firstDate,
      lastDate: bounds.lastDate,
    );
    if (picked != null && mounted) setState(() => _date = picked);
  }

  Future<void> _submit() async {
    final provider = context.read<AccountProvider>();
    final amount = _parsedAmount;
    final from = _fromId;
    final to = _toId;
    if (amount == null || from == null || to == null || _busy) return;
    final l = AppLocalizations.of(context);
    final currency = _currency(provider);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ApiService.createMove(
        fromAccountId: from,
        toAccountId: to,
        amount: currency == null ? amount : double.parse(amount.toStringAsFixed(currency.decimals)),
        date: _date,
        description: _note.text,
      );
      await provider.load();
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (!mounted) return;
      // A Family-mode `no_family`: the app goes back to Personal and says why.
      if (e is ApiException && e.reported) {
        setState(() => _busy = false);
        return;
      }
      setState(() {
        _busy = false;
        _error = moveErrorMessage(l, e);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final provider = context.watch<AccountProvider>();
    final currency = _currency(provider);
    final decimals = currency?.decimals ?? 2;
    final canSubmit = !_busy && _parsedAmount != null && _fromId != null && _toId != null;

    return Scaffold(
      appBar: AppBar(title: Text(l.transferTitle)),
      body: SafeArea(
        // Nothing to move between: no active account, and no family wallet to
        // pair one with.
        child: provider.activeAccounts.isEmpty && provider.loaded && !_walletOffered(provider)
            ? Center(
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(l.moveNeedsAccounts, textAlign: TextAlign.center),
                      const SizedBox(height: 12),
                      FilledButton(onPressed: () => AccountEditSheet.show(context), child: Text(l.accountAdd)),
                    ],
                  ),
                ),
              )
            : SingleChildScrollView(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    _picker(MoveMoneyScreen.fromKey, l.moveFrom, _fromId, provider, scheme, () => _pick(from: true)),
                    const SizedBox(height: 10),
                    _picker(MoveMoneyScreen.toKey, l.moveTo, _toId, provider, scheme, () => _pick(from: false)),
                    const SizedBox(height: 14),
                    TextField(
                      key: MoveMoneyScreen.amountKey,
                      controller: _amount,
                      textAlign: TextAlign.center,
                      keyboardType: TextInputType.numberWithOptions(decimal: decimals > 0),
                      inputFormatters: [_AmountFormatter(decimals: decimals)],
                      style: AppTheme.money(28, weight: FontWeight.w800, color: scheme.onSurface),
                      decoration: InputDecoration(
                        labelText: currency == null ? l.amountLabel : '${l.amountLabel} · ${currency.displayCode}',
                        prefixText: currency == null ? null : '${currency.symbol} ',
                        hintText: '0',
                      ),
                      onChanged: (_) => setState(() => _error = null),
                    ),
                    const SizedBox(height: 12),
                    InkWell(
                      key: MoveMoneyScreen.dateKey,
                      onTap: _busy ? null : _pickDate,
                      borderRadius: BorderRadius.circular(12),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(color: scheme.outline),
                        ),
                        child: Row(
                          children: [
                            Icon(Icons.event_rounded, color: scheme.onSurface),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Text(
                                AppDates.full(context, _date),
                                style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            Icon(Icons.expand_more_rounded, color: scheme.onSurfaceVariant),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      key: MoveMoneyScreen.noteKey,
                      controller: _note,
                      maxLength: 200,
                      decoration: InputDecoration(
                        labelText: l.descriptionLabel,
                        hintText: l.descriptionHint,
                        counterText: '',
                      ),
                    ),
                    const SizedBox(height: 10),
                    Text(l.transferNotIncome,
                        style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant, height: 1.4)),
                    if (_error != null) ...[
                      const SizedBox(height: 12),
                      Container(
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(color: scheme.errorContainer, borderRadius: BorderRadius.circular(12)),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Icon(Icons.error_outline_rounded, color: scheme.error),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(_error!, style: TextStyle(color: scheme.onErrorContainer, height: 1.4)),
                            ),
                          ],
                        ),
                      ),
                    ],
                    const SizedBox(height: 16),
                    FilledButton(
                      key: MoveMoneyScreen.submitKey,
                      onPressed: canSubmit ? _submit : null,
                      child: _busy
                          ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                          : Text(l.transferMoveButton, textAlign: TextAlign.center),
                    ),
                  ],
                ),
              ),
      ),
    );
  }

  /// A tappable from / to field: its label and the chosen account's name.
  Widget _picker(Key key, String label, String? id, AccountProvider provider, ColorScheme scheme, VoidCallback onTap) {
    final l = AppLocalizations.of(context);
    String? name;
    IconData icon = Icons.account_balance_wallet_outlined;
    if (id == familyWalletId) {
      name = l.accountFamilyWallet;
      icon = Icons.family_restroom_rounded;
    } else if (id != null) {
      final account = provider.byId(id);
      name = account == null ? null : (account.archived ? '${account.name} (${l.accountArchivedTag})' : account.name);
      if (account != null) icon = accountKindIcon(account.kind);
    }
    return InkWell(
      key: key,
      onTap: _busy ? null : onTap,
      borderRadius: BorderRadius.circular(12),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: scheme.outline),
        ),
        child: Row(
          children: [
            Icon(icon, color: scheme.onSurface),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(label, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant)),
                  Text(
                    name ?? l.moveChooseAccount,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w600,
                      color: name == null ? scheme.onSurfaceVariant : scheme.onSurface,
                    ),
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

/// Digits only, with at most [decimals] after the point (0: whole numbers, no
/// point); 12 digits before it at most. An edit that doesn't fit is ignored.
class _AmountFormatter extends TextInputFormatter {
  _AmountFormatter({required this.decimals});

  final int decimals;

  @override
  TextEditingValue formatEditUpdate(TextEditingValue oldValue, TextEditingValue newValue) {
    final pattern = decimals == 0 ? RegExp(r'^\d{0,12}$') : RegExp('^\\d{0,12}(\\.\\d{0,$decimals})?\$');
    return pattern.hasMatch(newValue.text) ? newValue : oldValue;
  }
}
