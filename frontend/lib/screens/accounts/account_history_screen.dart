import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/money.dart';

/// One account's entries, newest first, each with the balance right after it.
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

  @override
  void initState() {
    super.initState();
    _fetch();
  }

  Future<void> _fetch() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final page = await ApiService.getAccountHistory(widget.accountId, before: _next);
      if (!mounted) return;
      setState(() {
        _items.addAll(page.items);
        _next = page.next;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = e.toString().replaceAll('Exception: ', '');
      });
    }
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
      body: _items.isEmpty
          ? Center(
              child: _loading
                  ? const CircularProgressIndicator()
                  : Column(mainAxisSize: MainAxisSize.min, children: [
                      Text(_error ?? l.accountHistoryEmpty,
                          style: TextStyle(color: scheme.onSurfaceVariant), textAlign: TextAlign.center),
                      if (_error != null) TextButton(onPressed: _fetch, child: Text(l.tryAgain)),
                    ]),
            )
          : ListView(
              padding: const EdgeInsets.symmetric(vertical: 8),
              children: [
                for (final item in _items)
                  ListTile(
                    title: Text(_title(item.entry, my), maxLines: 1, overflow: TextOverflow.ellipsis),
                    subtitle: Text(l.formatPlanDate(item.entry.date)),
                    trailing: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [
                        Text(
                          formatMoney(item.entry.type == TransactionType.inflow ? item.entry.amount : -item.entry.amount,
                              currency,
                              showPlus: true),
                          style: TextStyle(
                            fontWeight: FontWeight.w600,
                            color: item.entry.type == TransactionType.inflow ? scheme.primary : scheme.error,
                          ),
                        ),
                        Text(
                          l.accountBalanceAfter(formatMoney(item.runningBalance, currency)),
                          style: TextStyle(
                              fontSize: 12, color: item.runningBalance < 0 ? scheme.error : scheme.onSurfaceVariant),
                        ),
                      ],
                    ),
                  ),
                if (_loading)
                  const Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator()))
                else if (_error != null)
                  Center(child: TextButton(onPressed: _fetch, child: Text(l.tryAgain)))
                else if (_next != null)
                  Center(child: TextButton(onPressed: _fetch, child: Text(l.accountLoadMore))),
              ],
            ),
    );
  }
}
