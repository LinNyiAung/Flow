import 'package:frontend/services/currency_directory.dart';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/repeat.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/repeat_provider.dart';
import 'package:frontend/screens/repeats/repeats_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/repeat_text.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/currency_list_builder.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:frontend/widgets/recurrence_settings.dart';
import 'package:frontend/widgets/note_dialog.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';

/// One repeat: its template (amount, category, account, note, who it is for)
/// and its schedule. Those who may change it edit them with the same pickers
/// as adding an entry; changes apply from the next copy. Those who may stop it
/// get Stop (with a confirm); one that makes no more copies can be deleted
/// instead. A link lists the entries it made.
class RepeatScreen extends StatefulWidget {
  const RepeatScreen({super.key, required this.repeat});

  final Repeat repeat;

  @override
  State<RepeatScreen> createState() => _RepeatScreenState();
}

class _RepeatScreenState extends State<RepeatScreen> with SaveGuard {
  late Repeat _repeat;

  // The form: the repeat's fields as edited so far.
  late double _amount;
  late Currency _currency;
  String? _categoryId;
  late String _mainCategory;
  late String _subCategory;
  String? _mainCategoryMy;
  String? _subCategoryMy;
  String? _accountId;
  bool _accountChanged = false;

  /// Family book: what the copies are paid from, as the form holds it: one of
  /// my own accounts, or [familyWalletId] (see [_openingPayFrom]).
  late String _payFrom;

  /// Whether I chose the family wallet myself: a new currency then stays on it,
  /// and it is sent even where the field already showed it (my account is
  /// archived), so that restoring the account doesn't make it pay again.
  bool _walletPicked = false;
  late String _note;
  late List<String> _forWhom;
  late RecurrenceConfig _schedule;

  @override
  void initState() {
    super.initState();
    _load(widget.repeat);
  }

  /// Puts [repeat] in the form (the repeat as the server has it).
  void _load(Repeat repeat) {
    _repeat = repeat;
    _amount = repeat.amount;
    _currency = repeat.currency;
    _categoryId = repeat.categoryId;
    _mainCategory = repeat.mainCategory;
    _subCategory = repeat.subCategory;
    _mainCategoryMy = repeat.mainCategoryMy;
    _subCategoryMy = repeat.subCategoryMy;
    _accountId = repeat.accountId;
    _accountChanged = false;
    _payFrom = _openingPayFrom;
    _walletPicked = false;
    _note = repeat.note ?? '';
    _forWhom = repeat.forWhom;
    _schedule = repeat.schedule;
  }

  /// A stopped repeat cannot be changed; an ended one can (a later end date
  /// brings it back).
  bool get _editable => _repeat.canChange && _repeat.status != Repeat.statusStopped;

  bool get _familyBook => showsFamilyBook(context, listen: false) || _repeat.addedBy != null;

  /// Family book: my own account when I pay the copies (the response's
  /// `account_id` is the wallet; sending it back would drop the payment), else
  /// the family wallet: also while my account is archived, as the wallet pays
  /// then. As the family entry form opens.
  String get _openingPayFrom =>
      _repeat.paidFromArchived ? familyWalletId : _repeat.paidFromAccountId ?? familyWalletId;

  /// Whether I may choose what a family repeat's copies are paid from, as on a
  /// family entry: I pay them from my own account, or I set it up (the server
  /// lets only the one who set a repeat up be its payer).
  bool _mayPickFamilyAccount() {
    if (_repeat.paidFromAccountId != null) return true;
    final me = Provider.of<FamilyProvider?>(context, listen: false)?.me?.id;
    return me != null && _repeat.addedBy?.memberId == me;
  }

  /// The name of my account that pays the repeat; null when the app doesn't
  /// have it (accounts not read, or no longer there).
  String? _payingAccountName(BuildContext context) {
    final id = _repeat.paidFromAccountId;
    return id == null ? null : Provider.of<AccountProvider?>(context)?.byId(id)?.name;
  }

  String _scheduleJson(RecurrenceConfig c) => jsonEncode(c.toJson());

  /// Only the fields that differ from the repeat, as `RepeatUpdate` keys.
  Map<String, dynamic> _changes() => {
        if (_amount != _repeat.amount) 'amount': _amount,
        if (_currency != _repeat.currency) 'currency': _currency.code,
        if (_categoryId != null && _categoryId != _repeat.categoryId) 'category_id': _categoryId,
        if (_accountChanged) 'account_id': _accountId,
        // Family book: my own account makes me the payer of the next copies;
        // the wallet ('family_wallet') takes the payment away. On a repeat with
        // an account of mine the wallet picked by hand is always sent, and so is
        // what pays in a new currency (the server refuses it otherwise).
        if (_familyBook &&
            (_payFrom != _openingPayFrom ||
                (_repeat.paidFromAccountId != null && (_walletPicked || _currency != _repeat.currency))))
          'account_id': _payFrom,
        if (_note != (_repeat.note ?? '')) 'description': _note.isEmpty ? null : _note,
        if (!sameMembers(_forWhom, _repeat.forWhom)) 'for_whom': _forWhom,
        if (_scheduleJson(_schedule) != _scheduleJson(_repeat.schedule)) 'schedule': _schedule.toJson(),
      };

  void _say(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  String _message(Object e) => e.toString().replaceAll('Exception: ', '');

  Future<void> _save() async {
    var changes = _changes();
    if (changes.isEmpty) return;
    final l = AppLocalizations.of(context);
    final provider = context.read<RepeatProvider>();
    // Personal book, new currency: the account must be in it (the server
    // refuses one in the old currency). Send the account the picker shows
    // (the default in the new currency); with none in it yet, "Add an
    // account" opens first, as when adding an entry.
    if (!_familyBook && changes.containsKey('currency')) {
      final chosen = await AccountPickerField.idForSave(
        context,
        currency: _currency,
        isFamilyBook: false,
        selectedId: _accountId,
        isIncome: _repeat.type == TransactionType.inflow,
      );
      if (!chosen.proceed || !mounted) return;
      if (chosen.id != null) changes = {...changes, 'account_id': chosen.id};
    }
    try {
      final updated = await provider.update(_repeat.id, changes);
      if (!mounted) return;
      setState(() => _load(updated));
      _say(l.repeatUpdated);
    } catch (e) {
      if (mounted) _say(_message(e));
    }
  }

  Future<void> _stop() async {
    final l = AppLocalizations.of(context);
    final provider = context.read<RepeatProvider>();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(l.repeatStopTitle),
        content: Text(l.repeatStopBody),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(l.dialogCancel)),
          TextButton(
            key: const ValueKey('repeat-stop-confirm'),
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(l.repeatStopButton),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    await guardSave(() async {
      try {
        final stopped = await provider.stop(_repeat.id);
        if (!mounted) return;
        setState(() => _load(stopped));
        _say(l.repeatNowStopped);
      } catch (e) {
        if (mounted) _say(_message(e));
      }
    });
  }

  Future<void> _delete() async {
    final l = AppLocalizations.of(context);
    final provider = context.read<RepeatProvider>();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(l.repeatDeleteTitle),
        content: Text(l.repeatDeleteBody),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(l.dialogCancel)),
          TextButton(
            key: const ValueKey('repeat-delete-confirm'),
            onPressed: () => Navigator.pop(ctx, true),
            style: TextButton.styleFrom(foregroundColor: Theme.of(ctx).colorScheme.error),
            child: Text(l.repeatDeleteButton),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    await guardSave(() async {
      try {
        await provider.delete(_repeat.id);
        if (!mounted) return;
        _say(l.repeatDeleted);
        closeForm();
      } catch (e) {
        if (mounted) _say(_message(e));
      }
    });
  }

  Future<void> _editAmount() async {
    final value = await showAmountEntryDialog(context, currency: _currency, initialAmount: _amount);
    if (value != null && mounted) setState(() => _amount = value);
  }

  Future<void> _editNote() async {
    final note = await showNoteDialog(context, _note);
    if (note != null && mounted) setState(() => _note = note);
  }

  Future<void> _pickCurrency() async {
    final picked = await showModalBottomSheet<Currency>(
      context: context,
      showDragHandle: true,
      builder: (sheetContext) => SafeArea(
        child: CurrencyListBuilder(
          builder: (_) => Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              // Its own currency stays on offer (first) when switched off.
              for (final c in CurrencyDirectory.choices(own: _repeat.currency))
                ListTile(
                  title: Text('${c.symbol} - ${c.labelFor(Localizations.localeOf(context).languageCode)}'),
                  trailing: c == _currency ? const Icon(Icons.check_rounded) : null,
                  onTap: () => Navigator.pop(sheetContext, c),
                ),
            ],
          ),
        ),
      ),
    );
    if (picked == null || picked == _currency || !mounted) return;
    final back = picked == _repeat.currency;
    final payFrom = await _payFromIn(picked, back: back);
    if (payFrom == null || !mounted) return;
    setState(() {
      _currency = picked;
      // The account was in the old currency: the default one in the new
      // currency (sent as no account), or the repeat's own when back to its
      // currency.
      _accountId = back ? _repeat.accountId : null;
      _accountChanged = !back && !_familyBook;
      _payFrom = payFrom;
    });
  }

  /// Family book: what pays once the currency is [currency], shown in the
  /// account field before saving. The repeat's own again when [back] to its
  /// currency. When I pay it from my own account, my default account in the new
  /// currency (the personal entry form's rule), so I stay the payer; the family
  /// wallet when I have none, chose the wallet myself, or it was on the wallet.
  /// Null (after saying why) when my accounts can't be read: the wallet would
  /// take my payment away without the field showing it.
  Future<String?> _payFromIn(Currency currency, {required bool back}) async {
    if (!_familyBook || _walletPicked) return familyWalletId;
    if (back) return _openingPayFrom;
    if (_openingPayFrom == familyWalletId) return familyWalletId;
    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    if (accounts != null && !accounts.loaded) await accounts.load();
    if (!mounted) return null;
    if (accounts == null || !accounts.loaded) {
      _say(AppLocalizations.of(context).voiceMoveAccountsLoadFailed);
      return null;
    }
    return accounts.defaultFor(currency.code)?.id ?? familyWalletId;
  }

  Future<void> _pickCategory() async {
    final l = AppLocalizations.of(context);
    final List<Category> categories;
    try {
      categories = await ApiService.getCategories(_repeat.type);
    } catch (e) {
      if (mounted) _say(_message(e));
      return;
    }
    if (!mounted) return;
    final picked = await showAppBottomSheet<(Category, SubCategory)>(
      context: context,
      builder: (sheetContext) => SizedBox(
        height: MediaQuery.of(context).size.height * 0.7,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(l.pickCategoryTitle, style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 12),
            Expanded(
              child: ListView(
                children: [
                  for (final cat in categories)
                    if (cat.subs.isNotEmpty)
                      ExpansionTile(
                        initiallyExpanded: cat.subById(_categoryId) != null,
                        title: Text(categoryLabel(context, cat.mainCategory, cat.nameMy)),
                        children: [
                          for (final sub in cat.subs)
                            ListTile(
                              title: Text(categoryLabel(context, sub.name, sub.nameMy)),
                              trailing: sub.id == _categoryId ? const Icon(Icons.check_circle_rounded) : null,
                              onTap: () => Navigator.pop(sheetContext, (cat, sub)),
                            ),
                        ],
                      ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
    if (picked == null || !mounted) return;
    setState(() {
      _categoryId = picked.$2.id;
      _mainCategory = picked.$1.mainCategory;
      _mainCategoryMy = picked.$1.nameMy;
      _subCategory = picked.$2.name;
      _subCategoryMy = picked.$2.nameMy;
    });
  }

  Future<void> _editForWhom() async {
    final picked = await showForWhomSheet(context, selected: _forWhom);
    if (picked != null && mounted) setState(() => _forWhom = picked);
  }

  void _editSchedule() {
    final l = AppLocalizations.of(context);
    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) => SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(l.repeatLabel, style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 12),
            RecurrenceSettings(
              initialRecurrence: TransactionRecurrence(enabled: true, config: _schedule),
              transactionDate: _repeat.startsAt ?? DateTime.now(),
              onRecurrenceChanged: (recurrence) {
                final config = recurrence?.config;
                if (config != null && mounted) setState(() => _schedule = config);
              },
            ),
            const SizedBox(height: 12),
            SizedBox(
              width: double.infinity,
              child: FilledButton(onPressed: () => Navigator.pop(sheetContext), child: Text(l.doneLabel)),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final family = Provider.of<FamilyProvider?>(context);
    final editable = _editable;
    final picksAccount = editable && (!_familyBook || _mayPickFamilyAccount());
    // Who pays, unless it is me and the account field says so.
    final paidBy = picksAccount && _repeat.paidFromAccountId != null ? null : _repeat.paidBy;
    final statusLine = repeatStatusLine(context, _repeat);
    final scheduleText = [
      repeatScheduleText(_schedule, l),
      if (_schedule.endDate != null) AppDates.full(context, _schedule.endDate!),
    ].join(' · ');
    return FormGuard(
      saving: isSaving,
      child: Scaffold(
      appBar: AppBar(
        title: Text(repeatTitle(context, _repeat), maxLines: 1, overflow: TextOverflow.ellipsis),
        actions: [
          if (editable)
            AppBarSaveButton(
              key: const ValueKey('repeat-save'),
              label: l.save,
              saving: showsSpinner,
              onPressed: _changes().isEmpty ? null : () => guardSave(_save),
            ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
        children: [
          if (statusLine.isNotEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 8),
              child: Text(
                statusLine,
                key: const ValueKey('repeat-status'),
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
              ),
            ),
          if (_repeat.addedBy != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(
                l.repeatSetUpBy(memberRefName(l, _repeat.addedBy!, family)),
                style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant),
              ),
            ),
          if (paidBy != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(
                l.accountPaidBy(memberRefName(l, paidBy, family)),
                key: const ValueKey('repeat-paid-by'),
                style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant),
              ),
            ),
          Card(
            margin: EdgeInsets.zero,
            child: Column(
              children: [
                _FieldRow(
                  key: const ValueKey('repeat-amount'),
                  icon: Icons.payments_outlined,
                  label: l.amountLabel,
                  value: formatMoney(_amount, _currency),
                  onTap: editable ? _editAmount : null,
                ),
                if (editable)
                  _FieldRow(
                    key: const ValueKey('repeat-currency'),
                    icon: Icons.currency_exchange_rounded,
                    label: l.currency,
                    value: '${_currency.symbol} ${_currency.displayCode}',
                    onTap: _pickCurrency,
                  ),
                _FieldRow(
                  key: const ValueKey('repeat-category'),
                  icon: Icons.category_rounded,
                  label: l.categoryLabel,
                  value: categoryPathLabel(context,
                      main: _mainCategory, mainMy: _mainCategoryMy, sub: _subCategory, subMy: _subCategoryMy),
                  onTap: editable ? _pickCategory : null,
                ),
                if (picksAccount)
                  Padding(
                    padding: const EdgeInsets.all(12),
                    child: AccountPickerField(
                      currency: _currency,
                      isFamilyBook: _familyBook,
                      selectedId: _familyBook ? _payFrom : _accountId,
                      isIncome: _repeat.type == TransactionType.inflow,
                      label: _repeat.type == TransactionType.inflow ? l.accountReceivedInto : l.accountPaidFrom,
                      onChanged: (id) => setState(() {
                        if (_familyBook) {
                          _payFrom = id;
                          _walletPicked = id == familyWalletId;
                        } else {
                          _accountId = id;
                          _accountChanged = id != _repeat.accountId;
                        }
                      }),
                    ),
                  ),
                // Until I choose what pays: the field then shows my choice.
                if (picksAccount && _repeat.paidFromArchived && _payFrom == familyWalletId && !_walletPicked)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
                    child: Row(
                      key: const ValueKey('repeat-account-archived'),
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Icon(Icons.info_outline_rounded, size: 18, color: scheme.onSurfaceVariant),
                        const SizedBox(width: 10),
                        // Wraps; never cut short.
                        Expanded(
                          child: Text(
                            l.repeatPaidFromArchived(_payingAccountName(context)),
                            style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant),
                          ),
                        ),
                      ],
                    ),
                  ),
                _FieldRow(
                  key: const ValueKey('repeat-note'),
                  icon: Icons.notes_rounded,
                  label: l.descriptionLabel,
                  value: _note.isEmpty ? '-' : _note,
                  onTap: editable ? _editNote : null,
                ),
                if (_familyBook)
                  _FieldRow(
                    key: const ValueKey('repeat-for-whom'),
                    icon: Icons.groups_rounded,
                    label: l.forWhomLabel,
                    value: forWhomSummary(l, _forWhom, family),
                    onTap: editable ? _editForWhom : null,
                  ),
                _FieldRow(
                  key: const ValueKey('repeat-schedule'),
                  icon: Icons.repeat_rounded,
                  label: l.repeatLabel,
                  value: scheduleText,
                  onTap: editable ? _editSchedule : null,
                ),
              ],
            ),
          ),
          if (editable)
            Padding(
              padding: const EdgeInsets.fromLTRB(4, 10, 4, 0),
              child: Text(l.repeatChangesFromNext, style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant)),
            ),
          const SizedBox(height: 12),
          Card(
            margin: EdgeInsets.zero,
            child: _FieldRow(
              key: const ValueKey('repeat-entries'),
              icon: Icons.list_alt_rounded,
              label: l.repeatSeeEntries,
              onTap: () => Navigator.push(
                context,
                MaterialPageRoute<void>(builder: (_) => TransactionsListScreen(
                  initialRepeatId: _repeat.id,
                  initialRepeatName: repeatTitle(context, _repeat),
                )),
              ),
              chevron: true,
            ),
          ),
          if (_repeat.canStop && _repeat.isActive) ...[
            const SizedBox(height: 24),
            OutlinedButton.icon(
              key: const ValueKey('repeat-stop'),
              onPressed: _stop,
              icon: const Icon(Icons.stop_circle_outlined),
              label: Text(l.repeatStopButton),
              style: OutlinedButton.styleFrom(foregroundColor: scheme.error),
            ),
          ],
          if (_repeat.canDelete && !_repeat.isActive) ...[
            const SizedBox(height: 24),
            OutlinedButton.icon(
              key: const ValueKey('repeat-delete'),
              onPressed: _delete,
              icon: const Icon(Icons.delete_outline_rounded),
              label: Text(l.repeatDeleteButton),
              style: OutlinedButton.styleFrom(foregroundColor: scheme.error),
            ),
          ],
        ],
      ),
      ),
    );
  }
}

/// A label with its value; tappable (with a chevron) only where it can change.
class _FieldRow extends StatelessWidget {
  const _FieldRow({super.key, required this.icon, required this.label, this.value, this.onTap, this.chevron = false});

  final IconData icon;
  final String label;
  final String? value;
  final VoidCallback? onTap;
  final bool chevron;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Row(
          children: [
            Icon(icon, color: scheme.onSurface),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(label, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
                  if (value != null) ...[
                    const SizedBox(height: 2),
                    Text(value!, style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant)),
                  ],
                ],
              ),
            ),
            if (onTap != null && (chevron || value != null)) Icon(Icons.chevron_right_rounded, color: scheme.outline),
          ],
        ),
      ),
    );
  }
}
