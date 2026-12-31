import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/report.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/progress_meter.dart';

/// One row of [ByAccountCard]: an account's part of the page's total. [id] is
/// null for the entries on none of the person's accounts ("Other").
class AccountAmount {
  final String? id;
  final String name;
  final double amount;
  final double share;

  const AccountAmount({required this.id, required this.name, required this.amount, required this.share});
}

/// The rows of [amounts] (by account id) that are above zero, largest first.
/// Anything that isn't one of [accounts] is added up under "Other". None when
/// [accounts] is empty.
List<AccountAmount> accountAmounts(BuildContext context, List<Account> accounts, Map<String, double> amounts) {
  if (accounts.isEmpty) return const [];
  final other = AppLocalizations.of(context).accountKindName('other');
  final names = {for (final a in accounts) a.id: a.name};
  final byRow = <String?, double>{};
  for (final e in amounts.entries) {
    final id = names.containsKey(e.key) ? e.key : null;
    byRow[id] = (byRow[id] ?? 0) + e.value;
  }
  final shares = amountShares({for (final e in byRow.entries) e.key ?? '': e.value});
  return [
    for (final e in byRow.entries)
      if (e.value > 0)
        AccountAmount(id: e.key, name: names[e.key] ?? other, amount: e.value, share: shares[e.key ?? '']!),
  ]..sort((a, b) => b.amount.compareTo(a.amount));
}

/// A name with its figure; the figure drops to the next line when both don't
/// fit on one, and gets smaller when it is wider than the card.
Widget _line(Widget label, String figure, TextStyle style) => SizedBox(
      width: double.infinity,
      child: Wrap(
        alignment: WrapAlignment.spaceBetween,
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 12,
        children: [
          label,
          FittedBox(fit: BoxFit.scaleDown, child: Text(figure, maxLines: 1, style: style)),
        ],
      ),
    );

/// One line of a "total by ..." card: the name, its amount, and its share of
/// the total as a bar with a percentage. [opensPage] adds an arrow, for a row
/// that leads to another page.
class ShareRow extends StatelessWidget {
  const ShareRow({
    super.key,
    required this.name,
    required this.amount,
    required this.share,
    required this.currency,
    required this.color,
    required this.spokenShare,
    this.onTap,
    this.opensPage = false,
  });

  final String name;
  final double amount;
  final double share;
  final Currency currency;

  /// The share bar's colour.
  final Color color;

  /// What a screen reader says for a percentage ("40% of spending").
  final String Function(String percent) spokenShare;
  final VoidCallback? onTap;
  final bool opensPage;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final figures = Column(
      children: [
        _line(
          // In full: two names may differ only at the end.
          Text(name, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
          formatMoney(amount, currency),
          AppTheme.money(14, weight: FontWeight.w700, color: scheme.onSurface),
        ),
        const SizedBox(height: 7),
        Row(
          children: [
            Expanded(child: ExcludeSemantics(child: ProgressMeter(value: share, overrideColor: color))),
            const SizedBox(width: 8),
            Text(
              shareLabel(share),
              semanticsLabel: spokenShare(shareLabel(share)),
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppTheme.accentFor(context)),
            ),
          ],
        ),
      ],
    );
    return MergeSemantics(
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(8),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: opensPage
              ? Row(children: [
                  Expanded(child: figures),
                  const SizedBox(width: 4),
                  Icon(Icons.chevron_right_rounded, size: 20, color: scheme.onSurfaceVariant),
                ])
              : figures,
        ),
      ),
    );
  }
}

/// The page's total by account, with each account's share; a tap on an account
/// chooses it.
class ByAccountCard extends StatelessWidget {
  const ByAccountCard({
    super.key = const ValueKey('by-account-card'),
    required this.title,
    required this.rows,
    required this.currency,
    required this.color,
    required this.spokenShare,
    required this.onSelected,
  });

  final String title;
  final List<AccountAmount> rows;
  final Currency currency;

  /// The share bars' colour.
  final Color color;

  /// What a screen reader says for a percentage ("40% of spending").
  final String Function(String percent) spokenShare;
  final ValueChanged<String> onSelected;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(title, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 4),
            for (final row in rows)
              ShareRow(
                key: ValueKey('by-account-row-${row.id ?? 'other'}'),
                name: row.name,
                amount: row.amount,
                share: row.share,
                currency: currency,
                color: color,
                spokenShare: spokenShare,
                onTap: row.id == null ? null : () => onSelected(row.id!),
              ),
          ],
        ),
      ),
    );
  }
}

/// A report's accounts: each one's end balance, what came in and was spent,
/// and, when there was any, what moved and was paid for the family.
class AccountFigures extends StatelessWidget {
  const AccountFigures({super.key, required this.accounts, required this.currency});

  final List<AccountBreakdown> accounts;
  final Currency currency;

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

    Widget figure(String label, double value, Color color) => Padding(
          padding: const EdgeInsets.only(top: 6),
          child: _line(
            Text(label, style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant)),
            formatMoney(value, currency),
            AppTheme.money(13, weight: FontWeight.w700, color: color),
          ),
        );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final (i, a) in accounts.indexed) ...[
          // Not the theme's indent, which is for lists with icons.
          if (i > 0) const Divider(height: 24, indent: 0, endIndent: 0),
          Column(
            key: ValueKey('report-account-${a.accountId}'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(a.name, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700)),
              figure(l.accountEndBalance, a.endBalance,
                  a.endBalance < 0 && !roundsToZero(a.endBalance, currency) ? scheme.error : scheme.onSurface),
              figure(l.accountMoneyIn, a.income, AppTheme.accentFor(context)),
              figure(l.accountSpent, a.spending, scheme.error),
              for (final (label, value) in [
                (l.accountMovedIn, a.movedIn),
                (l.accountMovedOut, a.movedOut),
                (l.accountPaidForFamily, a.paidForFamily),
              ])
                if (!roundsToZero(value, currency)) figure(label, value, scheme.onSurface),
            ],
          ),
        ],
      ],
    );
  }
}
