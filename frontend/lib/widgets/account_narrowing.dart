import 'dart:async';

import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/widgets/account_filter.dart';
import 'package:provider/provider.dart';

/// What the analytics pages share to show all entries or one account's: the
/// downloaded entries, the chosen account, and when the account list is read
/// again.
mixin AccountNarrowing<T extends StatefulWidget> on State<T> {
  /// Every downloaded entry of the currency.
  List<Transaction> allEntries = [];

  /// The chosen account; null for all accounts.
  String? accountId;

  /// The amounts of [allEntries] by account id ('' for none).
  Map<String, double> amountByAccount = {};

  /// The accounts the list was already read again for.
  final Set<String> _askedFor = {};

  int _download = 0;

  /// What [allEntries] are of: the currency, and the custom range (null for
  /// the all-time one of Daily, Monthly and Yearly).
  (Currency?, (DateTime, DateTime)?) _heldFor = (null, null);

  /// The currency the page shows.
  Currency? get pageCurrency;

  /// Makes the page's figures again, from [narrowedEntries].
  void recomputeShown();

  /// Forgets what was touched on the charts of the previous choice.
  void clearTouches();

  /// The entries to show, with [amountByAccount] made again.
  List<Transaction> narrowedEntries() {
    amountByAccount = {};
    for (final t in allEntries) {
      amountByAccount.update(t.accountId ?? '', (sum) => sum + t.amount, ifAbsent: () => t.amount);
    }
    return accountId == null ? allEntries : [for (final t in allEntries) if (t.accountId == accountId) t];
  }

  /// Entries of one currency or range are never shown under another: call when
  /// a download is wanted, and the held ones are dropped if they are of
  /// something else. Ones of the same are kept, so a failed refresh leaves the
  /// page as it was. A custom period without both dates has no range yet.
  void holdOnlyEntriesOf(Currency? currency, {required bool custom, DateTime? from, DateTime? to}) {
    final range = !custom
        ? null
        : from != null && to != null
            ? (DateUtils.dateOnly(from), DateUtils.dateOnly(to))
            : _heldFor.$2;
    final wanted = (currency, range);
    if (wanted == _heldFor) return;
    _heldFor = wanted;
    setState(() {
      allEntries = [];
      clearTouches();
      recomputeShown();
    });
  }

  /// A number for a new download: only the newest one's answer is used.
  int startDownload() => ++_download;
  bool isNewestDownload(int number) => number == _download;

  /// Does nothing for an account that is no longer offered (it went while the
  /// choice was open).
  void chooseAccount(String? id) {
    if (id != null && !filterAccounts(context, pageCurrency, listen: false).any((a) => a.id == id)) return;
    setState(() {
      accountId = id;
      clearTouches();
      recomputeShown();
    });
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    // The book or the accounts changed: a chosen account may be gone.
    final accounts = filterAccounts(context, pageCurrency);
    if (accountId != null && !accounts.any((a) => a.id == accountId)) {
      accountId = null;
      recomputeShown();
    }
  }

  /// Reads the account list again when a downloaded entry is on an account it
  /// lacks (added elsewhere), once for each. Not for build or
  /// didChangeDependencies: reading notifies at once.
  void readUnknownAccounts() {
    if (isFamilyBook(context)) return;
    final provider = Provider.of<AccountProvider?>(context, listen: false);
    // Before the first read there is nothing to compare with.
    if (provider == null || !provider.loaded) return;
    final unknown = {
      for (final t in allEntries)
        if (t.accountId != null && provider.byId(t.accountId!) == null) t.accountId!,
    }.difference(_askedFor);
    if (unknown.isEmpty) return;
    _askedFor.addAll(unknown);
    unawaited(provider.load());
  }

  /// Pull to refresh: the accounts as well as the entries.
  Future<void> refreshWithAccounts(Future<void> Function() loadEntries) async {
    // Also while a read is running, which may be older than what is wanted.
    final accounts =
        isFamilyBook(context) ? null : Provider.of<AccountProvider?>(context, listen: false)?.load();
    await Future.wait([if (accounts != null) accounts, loadEntries()]);
  }
}
