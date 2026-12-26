import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/screens/accounts/account_analysis_card.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/money_axis.dart';

/// One account's analysis, then its entries, newest first, each with the balance
/// right after it. Tapping one opens it as the Transactions list does; what it
/// changed there is read again on return.
/// The first page loads on open; "Load more" follows the server's cursor.
class AccountHistoryScreen extends StatefulWidget {
  final String accountId;
  final String name;
  final String currency;

  AccountHistoryScreen({super.key, required Account account})
      : accountId = account.id,
        name = account.name,
        currency = account.currency;

  @override
  State<AccountHistoryScreen> createState() => _AccountHistoryScreenState();
}

class _AccountHistoryScreenState extends State<AccountHistoryScreen> {
  final _items = <AccountHistoryItem>[];
  String? _next;
  bool _loading = true;
  String? _error;

  /// The rows are older than a change just made: the next read starts over.
  bool _stale = false;

  /// Only the latest request's answer is used.
  int _request = 0;

  /// Bumped to have the analysis read again.
  int _revision = 0;

  @override
  void initState() {
    super.initState();
    _fetch();
  }

  /// The next page; from the first one when the rows are stale, as many as are
  /// shown (they stay until the new ones are here).
  Future<void> _fetch() async {
    final request = ++_request;
    final again = _stale;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final page = again
          ? await ApiService.getAccountHistory(widget.accountId, limit: _items.length.clamp(50, 200))
          : await ApiService.getAccountHistory(widget.accountId, before: _next);
      if (!mounted || request != _request) return;
      setState(() {
        if (again) _items.clear();
        _stale = false;
        _items.addAll(page.items);
        _next = page.next;
        _loading = false;
      });
    } catch (e) {
      if (!mounted || request != _request) return;
      setState(() {
        _loading = false;
        _error = e.toString().replaceAll('Exception: ', '');
      });
      // The rows still shown are out of date, and "Try again" is under them.
      if (again) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(_error!)));
    }
  }

  /// The entries are the person's own, also while the app shows the family book.
  Future<void> _open(Transaction entry) async {
    final changed = await EditTransactionScreen.open(
      context,
      entry,
      siblings: [for (final item in _items) item.entry],
      book: BookMode.personal,
    );
    if (!changed || !mounted) return;
    _stale = true;
    _revision++;
    await _fetch();
  }

  String _title(Transaction t, bool my) {
    final text = t.description;
    if (text != null && text.trim().isNotEmpty) return text;
    return (my ? t.subCategoryMy : null) ?? t.subCategory;
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final currency = Currency.fromString(widget.currency);
    final my = l.locale.languageCode == 'my';
    return Scaffold(
      appBar: AppBar(title: Text(l.accountHistoryTitle(widget.name))),
      body: ListView(
        padding: const EdgeInsets.symmetric(vertical: 8),
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12),
            child: AccountAnalysisCard(accountId: widget.accountId, currency: widget.currency, revision: _revision),
          ),
          if (_items.isEmpty)
            Padding(
              padding: const EdgeInsets.all(24),
              child: Center(
                child: _loading
                    ? const CircularProgressIndicator()
                    : Column(mainAxisSize: MainAxisSize.min, children: [
                        Text(_error ?? l.accountHistoryEmpty,
                            style: TextStyle(color: scheme.onSurfaceVariant), textAlign: TextAlign.center),
                        if (_error != null) TextButton(onPressed: _fetch, child: Text(l.tryAgain)),
                      ]),
              ),
            )
          else ...[
            for (final item in _items) _entry(l, item, currency, my),
            if (_loading)
              const Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator()))
            else if (_error != null)
              Center(child: TextButton(onPressed: _fetch, child: Text(l.tryAgain)))
            else if (_next != null)
              Center(child: TextButton(onPressed: _fetch, child: Text(l.accountLoadMore))),
          ],
        ],
      ),
    );
  }

  Widget _entry(AppLocalizations l, AccountHistoryItem item, Currency currency, bool my) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final inflow = item.entry.type == TransactionType.inflow;
    final amount = formatMoney(inflow ? item.entry.amount : -item.entry.amount, currency, showPlus: true);
    final after = l.accountBalanceAfter(formatMoney(item.runningBalance, currency));
    final title = _title(item.entry, my);
    final date = l.formatPlanDate(item.entry.date);
    // Spelled out in full, so they are measured as they are drawn.
    final small = theme.textTheme.labelSmall!;
    final amountStyle = small.copyWith(
        fontWeight: FontWeight.w600, color: inflow ? AppTheme.accentFor(context) : scheme.error);
    final afterStyle =
        small.copyWith(fontSize: 12, color: item.runningBalance < 0 ? scheme.error : scheme.onSurfaceVariant);
    final beside = _fitsBeside(
      title,
      date,
      chartTextSize(context, amount, amountStyle),
      chartTextSize(context, after, afterStyle),
    );
    final figures = [
      FittedBox(fit: BoxFit.scaleDown, child: Text(amount, style: amountStyle)),
      Text(after, style: afterStyle),
    ];
    return ListTile(
      onTap: () => _open(item.entry),
      title: Text(title, maxLines: 1, overflow: TextOverflow.ellipsis),
      subtitle: beside
          ? Text(date)
          : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(date), ...figures]),
      trailing: beside
          ? Column(
              mainAxisAlignment: MainAxisAlignment.center,
              crossAxisAlignment: CrossAxisAlignment.end,
              children: figures,
            )
          : null,
    );
  }

  /// Whether the two figures fit at the right of the tile, a slot of a fixed
  /// height, and leave the date its line and the title its width (or half the
  /// tile, for a long one).
  bool _fitsBeside(String title, String date, Size amount, Size after) {
    final theme = Theme.of(context);
    final height = 56 + theme.visualDensity.baseSizeAdjustment.dy;
    // Less a notch and the tile's padding.
    final room = MediaQuery.sizeOf(context).width - MediaQuery.paddingOf(context).horizontal - 40;
    final titleWidth = chartTextSize(context, title, theme.textTheme.bodyLarge!).width;
    final dateWidth = chartTextSize(context, date, theme.textTheme.bodyMedium!).width;
    final needed = math.max(dateWidth, math.min(titleWidth, room / 2));
    return amount.height + after.height <= height && needed + 16 + math.max(amount.width, after.width) <= room;
  }
}
