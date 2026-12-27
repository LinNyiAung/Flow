import 'package:flutter/material.dart';
import 'package:frontend/models/repeat.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/repeat_provider.dart';
import 'package:frontend/screens/repeats/repeat_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/repeat_text.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:frontend/widgets/book_chip.dart';
import 'package:provider/provider.dart';

/// The book's repeats: the active ones, then the stopped and ended ones. In a
/// family book each row also says who set it up. Tapping one opens it.
class RepeatsScreen extends StatefulWidget {
  const RepeatsScreen({super.key});

  @override
  State<RepeatsScreen> createState() => _RepeatsScreenState();
}

class _RepeatsScreenState extends State<RepeatsScreen> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<RepeatProvider>().load();
    });
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final provider = context.watch<RepeatProvider>();
    final active = [for (final r in provider.items) if (r.isActive) r];
    final stopped = [for (final r in provider.items) if (!r.isActive) r];
    return Scaffold(
      appBar: AppBar(title: BookAppBarTitle(l.repeatsTitle, routeName: '/repeats')),
      body: provider.items.isEmpty
          ? Center(child: _emptyState(l, provider))
          : RefreshIndicator(
              onRefresh: provider.load,
              color: AppTheme.accentFor(context),
              child: ListView(
                padding: const EdgeInsets.only(bottom: 24),
                children: [
                  if (active.isNotEmpty) ...[
                    _header(l.repeatsActive),
                    for (final r in active) _row(l, r),
                  ],
                  if (stopped.isNotEmpty) ...[
                    _header(l.repeatsStopped),
                    for (final r in stopped) _row(l, r),
                  ],
                ],
              ),
            ),
    );
  }

  Widget _header(String text) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 4),
        child: Text(
          text,
          style: TextStyle(
              fontSize: 13, fontWeight: FontWeight.w700, color: Theme.of(context).colorScheme.onSurfaceVariant),
        ),
      );

  Widget _emptyState(AppLocalizations l, RepeatProvider provider) {
    final scheme = Theme.of(context).colorScheme;
    if (provider.isLoading) return const CircularProgressIndicator();
    if (provider.error != null) {
      return Column(mainAxisSize: MainAxisSize.min, children: [
        Text(provider.error!, style: TextStyle(color: scheme.onSurfaceVariant), textAlign: TextAlign.center),
        TextButton(onPressed: provider.load, child: Text(l.tryAgain)),
      ]);
    }
    return Padding(
      padding: const EdgeInsets.all(24),
      child: Text(l.repeatsEmpty, style: TextStyle(color: scheme.onSurfaceVariant), textAlign: TextAlign.center),
    );
  }

  Widget _row(AppLocalizations l, Repeat r) {
    final family = Provider.of<FamilyProvider?>(context);
    final parts = [
      repeatScheduleText(r.schedule, l),
      repeatStatusLine(context, r),
      if (r.addedBy != null) l.repeatSetUpBy(memberRefName(l, r.addedBy!, family)),
    ].where((p) => p.isNotEmpty);
    return AppListRow(
      icon: Icons.repeat_rounded,
      title: repeatTitle(context, r),
      subtitle: parts.join(' · '),
      trailingText: formatMoney(r.amount, r.currency),
      onTap: () => Navigator.push(
        context,
        MaterialPageRoute<void>(builder: (_) => RepeatScreen(repeat: r)),
      ),
    );
  }
}

/// A repeat's name: its note, else its sub category (in the app's language).
String repeatTitle(BuildContext context, Repeat r) => r.note ?? categoryLabel(context, r.subCategory, r.subCategoryMy);

/// "next: 1 Jan", "stopped 3 Nov", "ended 20 Oct", or just "Stopped" for a
/// repeat stopped before the day was recorded. Empty for an active repeat
/// with no next copy.
String repeatStatusLine(BuildContext context, Repeat r) {
  final l = AppLocalizations.of(context);
  String day(DateTime d) => AppDates.full(context, d);
  if (r.isActive) return r.nextDate == null ? '' : l.repeatNextOn(day(r.nextDate!));
  final on = r.stoppedOn;
  if (on == null) return l.repeatsStopped;
  return r.isEnded ? l.repeatEndedOn(day(on)) : l.repeatStoppedOn(day(on));
}
