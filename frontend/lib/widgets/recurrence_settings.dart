import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_locale.dart';
import '../models/recurring_transaction.dart';
import 'package:frontend/services/localization_service.dart';
import '../services/api_service.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/widgets/entry_sheet.dart';

/// The Repeat panel: [RecurrenceSettings] over a Done button. Every choice goes
/// to [onChanged] at once; null is repeat off, which [canBeOff] false doesn't
/// offer (a repeat is stopped with its own button).
Future<void> showRepeatSheet(
  BuildContext context, {
  TransactionRecurrence? initial,
  required DateTime date,
  bool canBeOff = true,
  required ValueChanged<TransactionRecurrence?> onChanged,
}) =>
    showEntrySheet<void>(
      context,
      title: AppLocalizations.of(context).repeatLabel,
      builder: (_) => RecurrenceSettings(
        initialRecurrence: initial,
        transactionDate: date,
        canBeOff: canBeOff,
        onRecurrenceChanged: onChanged,
      ),
      footer: (_) => const SheetDoneButton(),
    );

/// The schedule of a repeat: how often, on which day, until when, and the next
/// dates that makes.
///
/// With [canBeOff] there is an Off choice, and without an enabled
/// [initialRecurrence] it is the chosen one: nothing is reported until another
/// is tapped. Without it, showing this means repeat is on: with no enabled
/// [initialRecurrence] it starts from defaults based on [transactionDate]
/// and reports that recurrence right away.
class RecurrenceSettings extends StatefulWidget {
  final TransactionRecurrence? initialRecurrence;
  final DateTime transactionDate;
  final Function(TransactionRecurrence?) onRecurrenceChanged;
  final bool canBeOff;

  const RecurrenceSettings({
    Key? key,
    this.initialRecurrence,
    required this.transactionDate,
    required this.onRecurrenceChanged,
    this.canBeOff = false,
  }) : super(key: key);

  @override
  _RecurrenceSettingsState createState() => _RecurrenceSettingsState();
}

class _RecurrenceSettingsState extends State<RecurrenceSettings> {
  /// Null: repeat is off.
  RecurrenceFrequency? _selectedFrequency;
  int? _selectedDayOfWeek;
  int? _selectedDayOfMonth;
  int? _selectedMonth;
  int? _selectedDayOfYear;
  DateTime? _endDate;
  List<DateTime> _previewDates = [];
  bool _isLoadingPreview = false;

  /// Counts the previews asked for: only the last one's answer is shown.
  int _previewAsked = 0;

  @override
  void initState() {
    super.initState();
    final initial = widget.initialRecurrence;
    // The days a schedule doesn't have come from the date, so that another
    // frequency has its day chosen, shown and sent.
    _initializeDefaults();
    if (initial != null && initial.enabled && initial.config != null) {
      final config = initial.config!;
      _selectedFrequency = config.frequency;
      _selectedDayOfWeek = config.dayOfWeek ?? _selectedDayOfWeek;
      _selectedDayOfMonth = config.dayOfMonth ?? _selectedDayOfMonth;
      _selectedMonth = config.month ?? _selectedMonth;
      _selectedDayOfYear = config.dayOfYear ?? _selectedDayOfYear;
      _endDate = config.endDate;
    } else {
      if (!widget.canBeOff) {
        _selectedFrequency = RecurrenceFrequency.monthly;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) _notifyChange();
        });
      }
    }
    _loadPreview();
  }

  void _initializeDefaults() {
    final date = widget.transactionDate;
    _selectedDayOfWeek = date.weekday - 1; // 0-6 for Monday-Sunday
    _selectedDayOfMonth = date.day;
    _selectedMonth = date.month;
    _selectedDayOfYear = date.day;
  }

  TransactionRecurrence? _recurrence() {
    final frequency = _selectedFrequency;
    if (frequency == null) return null;
    return TransactionRecurrence(
      enabled: true,
      config: RecurrenceConfig(
        frequency: frequency,
        dayOfWeek: frequency == RecurrenceFrequency.weekly ? _selectedDayOfWeek : null,
        dayOfMonth: frequency == RecurrenceFrequency.monthly ? _selectedDayOfMonth : null,
        month: frequency == RecurrenceFrequency.annually ? _selectedMonth : null,
        dayOfYear: frequency == RecurrenceFrequency.annually ? _selectedDayOfYear : null,
        endDate: _endDate,
      ),
      lastCreatedDate: widget.transactionDate,
      parentTransactionId: null,
    );
  }

  void _notifyChange() => widget.onRecurrenceChanged(_recurrence());

  /// Takes a choice over: shows it, asks for its dates and reports it.
  void _choose(VoidCallback change) {
    setState(change);
    _loadPreview();
    _notifyChange();
  }

  Future<void> _loadPreview() async {
    final asked = ++_previewAsked;
    final recurrence = _recurrence();
    if (recurrence == null) return;
    setState(() => _isLoadingPreview = true);

    try {
      final dates = await ApiService.previewRecurrence(
        recurrence: recurrence,
        startDate: widget.transactionDate,
        count: 5,
      );

      if (!mounted || asked != _previewAsked) return;
      setState(() {
        _previewDates = dates;
        _isLoadingPreview = false;
      });
    } catch (e) {
      if (!mounted || asked != _previewAsked) return;
      // The dates that are there belong to the choice before.
      setState(() {
        _previewDates = [];
        _isLoadingPreview = false;
      });
      print('Error loading preview: $e');
    }
  }

  Future<void> _pickEndDate() async {
    // The transaction date may have moved past the saved end
    // date (or past now + 365): clamp instead of asserting.
    final firstDate = widget.transactionDate.add(const Duration(days: 1));
    final bounds = DatePickerBounds.clamped(
      initialDate: _endDate ?? DateTime.now().add(const Duration(days: 365)),
      firstDate: firstDate,
      lastDate: laterDate(DateTime.now().add(const Duration(days: 3650)), firstDate),
    );
    final picked = await showDatePicker(
      context: context,
      initialDate: bounds.initialDate,
      firstDate: bounds.firstDate,
      lastDate: bounds.lastDate,
    );
    if (picked != null && mounted) _choose(() => _endDate = picked);
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final frequency = _selectedFrequency;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            if (widget.canBeOff)
              SheetChip(
                label: l.offLabel,
                selected: frequency == null,
                onTap: () => _choose(() => _selectedFrequency = null),
              ),
            for (final f in RecurrenceFrequency.values)
              SheetChip(
                label: f.getDisplayName(context),
                selected: frequency == f,
                onTap: () => _choose(() => _selectedFrequency = f),
              ),
          ],
        ),
        if (frequency == RecurrenceFrequency.weekly) ..._weekdays(l),
        if (frequency == RecurrenceFrequency.annually) ..._months(l),
        if (frequency == RecurrenceFrequency.monthly || frequency == RecurrenceFrequency.annually) ..._days(l),
        if (frequency != null) ...[
          const SizedBox(height: 16),
          _endDateBox(l),
          const SizedBox(height: 16),
          _preview(l),
        ],
      ],
    );
  }

  Widget _caption(String text) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Text(
          text,
          style: TextStyle(
            fontSize: 13,
            fontWeight: FontWeight.w600,
            color: Theme.of(context).colorScheme.onSurfaceVariant,
          ),
        ),
      );

  List<Widget> _weekdays(AppLocalizations l) {
    final short = [
      l.weekdayMon, l.weekdayTue, l.weekdayWed, l.weekdayThu, l.weekdayFri, l.weekdaySat, l.weekdaySun, //
    ];
    const full = [
      'weekdayMonday', 'weekdayTuesday', 'weekdayWednesday', 'weekdayThursday', //
      'weekdayFriday', 'weekdaySaturday', 'weekdaySunday',
    ];
    return [
      const SizedBox(height: 16),
      _caption(l.repeatOn),
      _ChipGrid(
        columns: 7,
        // Four and three, rather than one day left alone.
        narrower: 4,
        labels: short,
        semanticLabels: [for (final key in full) l.translate(key)],
        chosen: _selectedDayOfWeek,
        onChosen: (i) => _choose(() => _selectedDayOfWeek = i),
      ),
    ];
  }

  List<Widget> _months(AppLocalizations l) {
    final locale = dateLocaleOf(context);
    return [
      const SizedBox(height: 16),
      _caption(l.month),
      _ChipGrid(
        columns: 6,
        labels: [for (var m = 1; m <= 12; m++) AppDates.monthIn(DateTime(2026, m), locale: locale)],
        chosen: _selectedMonth == null ? null : _selectedMonth! - 1,
        onChosen: (i) => _choose(() => _selectedMonth = i + 1),
      ),
    ];
  }

  /// The day of the month, or of the month chosen for a yearly repeat.
  List<Widget> _days(AppLocalizations l) {
    final yearly = _selectedFrequency == RecurrenceFrequency.annually;
    final chosen = yearly ? _selectedDayOfYear : _selectedDayOfMonth;
    return [
      const SizedBox(height: 16),
      _caption(l.dayOfMonth),
      _ChipGrid(
        columns: 7,
        labels: [for (var d = 1; d <= 31; d++) '$d'],
        chosen: chosen == null ? null : chosen - 1,
        onChosen: (i) => _choose(() => yearly ? _selectedDayOfYear = i + 1 : _selectedDayOfMonth = i + 1),
      ),
    ];
  }

  Widget _endDateBox(AppLocalizations l) {
    final scheme = Theme.of(context).colorScheme;
    final end = _endDate;
    return Material(
      color: Theme.of(context).cardTheme.color,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: scheme.outline),
      ),
      clipBehavior: Clip.antiAlias,
      child: Row(
        children: [
          Expanded(
            child: MergeSemantics(
              child: Semantics(
                button: true,
                child: InkWell(
                  onTap: _pickEndDate,
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(minHeight: 52),
                    child: Padding(
                      padding: EdgeInsets.fromLTRB(16, 12, end == null ? 16 : 4, 12),
                      // Side by side, or the date under its label.
                      child: Wrap(
                        alignment: WrapAlignment.spaceBetween,
                        runAlignment: WrapAlignment.center,
                        spacing: 12,
                        runSpacing: 4,
                        children: [
                          Text(l.endDate, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
                          Text(
                            end == null ? l.neverEnds : AppDates.full(context, end),
                            style: TextStyle(
                              fontSize: 14,
                              color: end == null ? scheme.onSurfaceVariant : scheme.onSurface,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
          if (end != null)
            IconButton(
              tooltip: l.removeEndDate,
              icon: Icon(Icons.clear_rounded, color: scheme.onSurfaceVariant),
              onPressed: () => _choose(() => _endDate = null),
            ),
        ],
      ),
    );
  }

  /// [dates] in a line that breaks between them, never inside one.
  String _dateLine(List<DateTime> dates) =>
      dates.map((date) => AppDates.compactDay(context, date).replaceAll(' ', '\u00a0')).join(', ');

  Widget _preview(AppLocalizations l) {
    final scheme = Theme.of(context).colorScheme;
    final style = TextStyle(fontSize: 13, height: 1.5, color: scheme.onSecondaryContainer);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      decoration: BoxDecoration(color: scheme.secondaryContainer, borderRadius: BorderRadius.circular(12)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(l.next5Occurrences, style: style.copyWith(fontWeight: FontWeight.w700)),
          const SizedBox(height: 4),
          if (_isLoadingPreview)
            // As high as the dates, so that nothing under the finger moves.
            Stack(
              alignment: Alignment.center,
              children: [
                Visibility(
                  visible: false,
                  maintainSize: true,
                  maintainAnimation: true,
                  maintainState: true,
                  child: Text(
                    _dateLine(_previewDates.isEmpty ? List.filled(5, widget.transactionDate) : _previewDates),
                    style: style,
                  ),
                ),
                SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2, color: scheme.onSecondaryContainer),
                ),
              ],
            )
          else if (_previewDates.isEmpty)
            Text(l.noUpcomingOccurrences, style: style)
          else
            Text(_dateLine(_previewDates), key: const ValueKey('repeat-next-dates'), style: style),
        ],
      ),
    );
  }
}

/// Chips in rows of [columns] of the same width; fewer in a row where one would
/// be under 44 wide or the widest label has no room: then [narrower] first.
class _ChipGrid extends StatelessWidget {
  const _ChipGrid({
    required this.columns,
    required this.labels,
    this.semanticLabels,
    required this.chosen,
    required this.onChosen,
    this.narrower,
  });

  final int columns;
  final List<String> labels;
  final List<String>? semanticLabels;
  final int? chosen;
  final ValueChanged<int> onChosen;
  final int? narrower;

  static const _fontSize = 13.0;
  static const _padding = 2.0;

  double _widest(BuildContext context) {
    final painter = TextPainter(
      textDirection: Directionality.of(context),
      textScaler: MediaQuery.textScalerOf(context),
    );
    var widest = 0.0;
    for (final label in labels) {
      painter.text = TextSpan(
        text: label,
        style: DefaultTextStyle.of(context).style.copyWith(fontSize: _fontSize, fontWeight: FontWeight.w600),
      );
      painter.layout();
      if (painter.width > widest) widest = painter.width;
    }
    painter.dispose();
    return widest + 2 * _padding + 2;
  }

  @override
  Widget build(BuildContext context) {
    // Seven chips of 44 just fit a phone of 360 with this.
    final gap = columns == 7 ? 3.0 : 6.0;
    return LayoutBuilder(
      builder: (context, room) {
        final least = math.max(44.0, _widest(context));
        bool fits(int n) => (room.maxWidth - gap * (n - 1)) / n >= least;
        var n = columns;
        if (!fits(n)) n = narrower ?? n - 1;
        while (n > 2 && !fits(n)) {
          n--;
        }
        // Rounded down, so that the last one never wraps early.
        final width = ((room.maxWidth - gap * (n - 1)) / n * 100).floorToDouble() / 100;
        return Wrap(
          spacing: gap,
          runSpacing: gap,
          children: [
            for (final (i, label) in labels.indexed)
              SizedBox(
                width: width,
                child: SheetChip(
                  label: label,
                  semanticLabel: semanticLabels?[i],
                  selected: chosen == i,
                  fontSize: _fontSize,
                  padding: const EdgeInsets.symmetric(horizontal: _padding, vertical: 6),
                  onTap: () => onChosen(i),
                ),
              ),
          ],
        );
      },
    );
  }
}
