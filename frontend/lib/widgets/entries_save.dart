import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:intl/intl.dart';
import 'package:provider/provider.dart';

/// The most entries that are saved at once.
const int maxEntriesAtOnce = 50;

/// One entry (or a money move that was heard) on a page that can save several.
/// It is the same one however often it is corrected; another photo or
/// recording makes another one.
class HeldEntry {
  HeldEntry(this.data, {this.isOn = true, this.category});

  ExtractedTransactionData data;

  /// Ticked for saving, where the page has ticks.
  bool isOn;

  /// Its category with what it is shown with, when it was picked in the form.
  CategoryPick? category;
}

/// The own account that was picked for one of [entries], which are for the
/// family book: several at once can only be paid from its wallet. Null: none.
String? ownAccountPicked(AccountProvider? accounts, Iterable<HeldEntry> entries) {
  if (accounts == null) return null;
  for (final HeldEntry(:data) in entries) {
    final id = AccountPickerField.resolve(
      accounts,
      currency: data.currency,
      isFamilyBook: true,
      selectedId: data.accountId,
      isIncome: data.type == TransactionType.inflow,
    );
    if (id != null && id != familyWalletId) return accounts.byId(id)?.name;
  }
  return null;
}

/// The "Selected total" line: inflows minus outflows of the entries in
/// [selected]. A move is not spending or income, so it never counts.
///
/// In one currency it's the app's money format ("-Ks5,700", "+$15.50").
/// Mixed currencies can't share a symbol, so it's the plain number
/// ("+15.50"), with no sign once it rounds to zero ("0.00", not "-0.00").
String voiceSelectedTotal(List<ExtractedTransactionData> selected) {
  selected = [for (final t in selected) if (!t.isMove) t];
  double total = 0;
  for (final t in selected) {
    total += t.type == TransactionType.inflow ? t.amount : -t.amount;
  }
  final currencies = selected.map((t) => t.currency).toSet();
  if (currencies.length == 1) return formatMoney(total, currencies.first, showPlus: true);

  final number = _mixedTotalFormat.format(total.abs());
  if (number == _mixedTotalFormat.format(0)) return number;
  return '${total < 0 ? '-' : '+'}$number';
}

final _mixedTotalFormat = NumberFormat('#,##0.00', 'en_US');

/// The save of the pages that hold one entry or several (the new entry form,
/// voice, photo): all or none, each stored once. Entries can be added,
/// corrected and taken away after a try that got no answer, so when the server
/// says that an earlier one was stored, the page closes as saved only if it
/// still holds exactly what was sent. Else everything stays, with the entries
/// that were sent marked ([isMarked]).
mixin EntriesSave<T extends StatefulWidget> on State<T>, SaveGuard<T> {
  /// What the page holds now, also what is not ticked.
  Iterable<HeldEntry> get heldEntries;

  /// In a try that got no answer: it may be stored.
  final Set<HeldEntry> _sent = {};
  bool _marksSent = false;
  bool _sentElsewhere = false;

  /// Whether [entry] says that it may be saved already. Only once the server
  /// said that an earlier try was stored: until then trying again is safe.
  bool isMarked(HeldEntry entry) => _marksSent && _sent.contains(entry);

  /// What the page held was sent from another page with this one's key (Split),
  /// and may be stored: it can't be marked here.
  void noteSentElsewhere() => _sentElsewhere = true;

  /// Another reading comes into the page. With nothing left in it of what was
  /// sent before, it is another thing to save. Else the key stays: with a new
  /// one, what was sent would be stored twice.
  void noteNewReading() {
    if (heldEntries.any(_sent.contains)) return;
    _sent.clear();
    _marksSent = false;
    renewSaveKey();
  }

  /// What the person put into [entries], for [SaveTries], in any order and
  /// without the accounts: the app may have chosen those. Not so those of a
  /// move. The day only: picking another one and going back loses the time.
  String _asTyped(List<HeldEntry> entries, BookMode book, TransactionRecurrence? recurrence) {
    final typed = [
      for (final HeldEntry(:data) in entries)
        jsonEncode([
          data.kind,
          data.type.name,
          data.currency.code,
          DateUtils.dateOnly(data.date).toString(),
          (data.amount * 100).round(),
          data.categoryId,
          data.mainCategory,
          data.subCategory,
          data.description?.trim(),
          data.forWhom,
          if (data.isMove) ...[data.accountId, data.toAccountId],
        ]),
    ]..sort();
    return jsonEncode({'book': book.name, 'repeat': recurrence?.enabled == true ? recurrence!.toJson() : null, 'entries': typed});
  }

  /// Saves [entries], each checked by the page, and closes the page; call it
  /// in [guardSave]. One alone is saved as one entry (with its [recurrence],
  /// and in the family book from an own account if that was picked), unless
  /// [together]. [onError] shows why it was not saved. True when the page
  /// stays because an earlier try was stored, and what may be stored is marked.
  Future<bool> saveEntries(
    List<HeldEntry> entries, {
    required BookMode book,
    required bool toFamily,
    required ValueChanged<String> onError,
    bool together = false,
    TransactionRecurrence? recurrence,
  }) async {
    final l = AppLocalizations.of(context);
    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final provider = Provider.of<TransactionProvider>(context, listen: false);
    final alone = entries.length == 1 && !together;
    final typed = _asTyped(entries, book, recurrence);

    final sending = <ExtractedTransactionData>[];
    final toSend = entries.where((e) => !e.data.isMove);
    // Once for all: each try can take long when the server doesn't answer.
    if (toSend.isNotEmpty && accounts != null && !accounts.loaded) {
      await accounts.load();
      if (!mounted) return false;
    }
    for (final entry in toSend) {
      final data = entry.data;
      // Asks for an account first where there is none in the currency. Several
      // for the family only from its wallet: a batch makes no family payments.
      final account = await AccountPickerField.idForSave(
        context,
        currency: data.currency,
        isFamilyBook: toFamily,
        selectedId: data.accountId,
        isIncome: data.type == TransactionType.inflow,
        walletOnly: !alone,
        loads: false,
      );
      if (!account.proceed || !mounted) return false;
      sending.add(data.copyWith(accountId: account.id));
      // Stays the choice, so that trying again names the same account.
      if (alone || !toFamily) entry.data = data.copyWith(accountId: account.id ?? data.accountId);
    }
    setState(() {});

    final bool saved;
    if (alone) {
      final one = sending.single;
      saved = await provider.createTransaction(
        type: one.type,
        mainCategory: one.mainCategory,
        subCategory: one.subCategory,
        categoryId: one.categoryId,
        date: one.date,
        description: one.description,
        amount: one.amount,
        currency: one.currency,
        forWhom: one.forWhom,
        accountId: one.accountId,
        recurrence: recurrence,
        context: context,
        bookOverride: book,
        saveKey: saveKey,
      );
    } else {
      saved = await provider.createTransactions(
        sending,
        moves: [for (final entry in entries) if (entry.data.isMove) entry.data],
        context: context,
        bookOverride: book,
        saveKey: saveKey,
      );
    }
    if (!mounted) return false;

    if (saved) {
      accounts?.load(); // the balances moved
      // Whoever opened the page says that one was added; how many only we know.
      entries.length == 1 ? closeForm(true) : closeSaying(true, l.savedTransactions(entries.length));
      return false;
    }
    if (provider.writeErrorCode == ApiService.alreadySavedCode) {
      accounts?.load();
      if (tries.isEmpty || tries.wereAll(typed)) {
        closeAlreadySaved(true);
        return false;
      }
      setState(() => _marksSent = true);
      final held = heldEntries.toSet();
      await stayUnsaved(_sentElsewhere || !_sent.every(held.contains)
          ? l.severalLookFirst
          : held.length == 1
              ? l.oneStillUnsaved
              : l.severalStillUnsaved);
      return mounted;
    }
    if (provider.writeOutcomeUnknown) {
      _sent.addAll(entries);
      tries.unanswered(typed, rows: entries.length > 1);
      noteMaybeStored();
    }
    onError(provider.writeError ?? l.genericErrorOccurred);
    return false;
  }
}

/// "Sent before: it may be saved already."
class SentBeforeNote extends StatelessWidget {
  const SentBeforeNote({super.key});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Row(
        children: [
          Icon(Icons.info_outline_rounded, size: 18, color: scheme.error),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              AppLocalizations.of(context).rowSentBefore,
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.error),
            ),
          ),
        ],
      ),
    );
  }
}

/// Says that [account], which was picked, can't pay for several entries of the
/// family at once.
class WalletOnlyNote extends StatelessWidget {
  const WalletOnlyNote({super.key = noteKey, required this.account});

  static const Key noteKey = ValueKey('wallet-only-note');

  final String account;

  @override
  Widget build(BuildContext context) => Text(
        AppLocalizations.of(context).severalFromWallet(account),
        style: TextStyle(fontSize: 13, height: 1.4, color: Theme.of(context).colorScheme.error),
      );
}
