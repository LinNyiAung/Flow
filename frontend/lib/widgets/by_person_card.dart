import 'package:flutter/material.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/by_account_card.dart';

/// Fetches the family book's spending per person it was for, from [start] to
/// [end] as whole days.
typedef ByPersonLoader = Future<FamilyBreakdown> Function(DateTime start, DateTime end, {Currency? currency});

/// "Who we spent on": the family book's spending from [start] to [end] by the
/// person it was for, Whole family first and then the largest first. A tap on
/// a person opens their page. Reads its own figures; nothing when there are
/// none.
class ByPersonCard extends StatefulWidget {
  const ByPersonCard({
    super.key = const ValueKey('by-person-card'),
    required this.start,
    required this.end,
    required this.currency,
    required this.loader,
    required this.onSelected,
  });

  final DateTime start;
  final DateTime end;
  final Currency currency;
  final ByPersonLoader loader;
  final ValueChanged<BreakdownRow> onSelected;

  @override
  State<ByPersonCard> createState() => _ByPersonCardState();
}

class _ByPersonCardState extends State<ByPersonCard> {
  FamilyBreakdown? _data;
  String? _error;
  int _request = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(ByPersonCard old) {
    super.didUpdateWidget(old);
    if (old.start != widget.start || old.end != widget.end || old.currency != widget.currency) _load();
  }

  Future<void> _load() async {
    final request = ++_request;
    // Never the figures of another period or currency while these load.
    setState(() {
      _data = null;
      _error = null;
    });
    try {
      final data = await widget.loader(widget.start, widget.end, currency: widget.currency);
      if (!mounted || request != _request) return;
      setState(() => _data = data);
    } catch (e) {
      if (!mounted || request != _request) return;
      setState(() => _error = e is ApiException ? e.message : AppLocalizations.of(context).genericErrorOccurred);
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final data = _data;
    final error = _error;
    final rows = [
      ...?data?.rows.where((r) => r.isWholeFamily),
      ...?data?.rows.where((r) => !r.isWholeFamily),
    ];
    if (data != null && rows.isEmpty) return const SizedBox.shrink();

    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(l.whoWeSpentOn, style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 4),
              if (error != null) ...[
                const SizedBox(height: 4),
                Text(error, style: TextStyle(fontSize: 13, color: scheme.error)),
                Align(
                  alignment: AlignmentDirectional.centerStart,
                  child: TextButton(
                    key: const ValueKey('by-person-retry'),
                    onPressed: _load,
                    child: Text(l.tryAgain),
                  ),
                ),
              ] else if (data == null)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 20),
                  child: Center(
                    child: SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2)),
                  ),
                )
              else
                for (final row in rows)
                  ShareRow(
                    key: ValueKey('by-person-row-${row.memberId ?? 'whole'}'),
                    name: row.isWholeFamily
                        ? l.wholeFamily
                        : row.isFormer
                            ? l.familyFormerName(row.displayName)
                            : row.displayName,
                    amount: row.amount,
                    share: data.totalSpent > 0 ? row.amount / data.totalSpent : 0,
                    currency: widget.currency,
                    color: scheme.error,
                    spokenShare: l.accountShareOfSpending,
                    onTap: () => widget.onSelected(row),
                    opensPage: true,
                  ),
            ],
          ),
        ),
      ),
    );
  }
}
