import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import 'package:frontend/models/custom_insight.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/providers/custom_insight_provider.dart';
import 'package:frontend/screens/insights/custom_insight_report_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/custom_insight_ranges.dart';
import 'package:frontend/utils/custom_insight_text.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/providers/app_control_provider.dart';
import 'package:frontend/widgets/paused_feature.dart';
import 'package:frontend/widgets/plan_limit_sheet.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import 'package:frontend/widgets/save_guard.dart';

/// Opens a report.
Future<void> openCustomInsightReport(BuildContext context, String reportId) {
  return Navigator.of(context).push<void>(
    MaterialPageRoute(builder: (_) => CustomInsightReportScreen(reportId: reportId)),
  );
}

// ── The create form ─────────────────────────────────────────────────────

/// Today's date (date-only) on the phone. The server refuses a range that
/// ends after the asker's today, which it reads in the phone's zone (the
/// X-Timezone header), so the two agree.
DateTime customInsightToday([DateTime? now]) {
  final local = (now ?? DateTime.now()).toLocal();
  return DateTime(local.year, local.month, local.day);
}

/// Opens the "New custom insight" sheet. A created report is announced with a
/// snackbar; a reused one (the user already has it) is opened. [today] is for
/// tests; it defaults to the phone's today ([customInsightToday]).
Future<void> showCustomInsightForm(BuildContext context, {DateTime? today}) async {
  final messenger = ScaffoldMessenger.of(context);
  final l = AppLocalizations.of(context);
  final day = today ?? customInsightToday();

  final result = await showAppBottomSheet<CustomInsightCreateResult>(
    context: context,
    builder: (_) => _CustomInsightForm(today: day),
  );
  if (result == null || !context.mounted) return;

  if (!result.reused && result.report.isPending) {
    messenger.showSnackBar(SnackBar(content: Text(l.customInsightCreating)));
    return;
  }
  if (result.reused) {
    messenger.showSnackBar(SnackBar(content: Text(l.customInsightReused)));
  }
  await openCustomInsightReport(context, result.report.id);
}

/// Allows at most [max] characters counted the way the server counts them
/// (code points), so a long Myanmar text is not cut earlier or let through.
class _CodePointLimit extends TextInputFormatter {
  _CodePointLimit(this.max);
  final int max;

  @override
  TextEditingValue formatEditUpdate(TextEditingValue oldValue, TextEditingValue newValue) {
    if (newValue.text.runes.length <= max) return newValue;
    final cut = String.fromCharCodes(newValue.text.runes.take(max));
    return TextEditingValue(text: cut, selection: TextSelection.collapsed(offset: cut.length));
  }
}

class _CustomInsightForm extends StatefulWidget {
  const _CustomInsightForm({required this.today});

  final DateTime today;

  @override
  State<_CustomInsightForm> createState() => _CustomInsightFormState();
}

class _CustomInsightFormState extends State<_CustomInsightForm> with SaveGuard {
  final TextEditingController _instruction = TextEditingController();
  late DateRangeChoice _range = quickRange(CustomQuickRange.last30Days, widget.today);

  /// The quick range chosen; null when the dates were picked by hand.
  CustomQuickRange? _quick = CustomQuickRange.last30Days;
  String? _preset;
  String? _error;

  DateTime get _today => widget.today;

  @override
  void dispose() {
    _instruction.dispose();
    super.dispose();
  }

  CustomRangeProblem? get _problem => customRangeProblem(_range.start, _range.end, _today);

  void _chooseQuick(CustomQuickRange quick) {
    setState(() {
      _quick = quick;
      _range = quickRange(quick, _today);
      _error = null;
    });
  }

  Future<void> _pickRange() async {
    final picked = await showDateRangePicker(
      context: context,
      firstDate: DateTime(_today.year - 3, 1, 1),
      lastDate: _today,
      initialDateRange: DateTimeRange(start: _range.start, end: _range.end),
    );
    if (picked == null || !mounted) return;
    setState(() {
      _quick = null;
      _range = DateRangeChoice(
        DateTime(picked.start.year, picked.start.month, picked.start.day),
        DateTime(picked.end.year, picked.end.month, picked.end.day),
      );
      _error = null;
    });
  }

  void _togglePreset(String preset) {
    setState(() {
      _preset = _preset == preset ? null : preset;
      if (_preset != null) _instruction.clear();
      _error = null;
    });
  }

  Future<void> _submit() async {
    PlanLimitException? limit;
    await guardSave(() async => limit = await _create());
    if (limit != null && mounted) await showPlanLimitSheet(context, limit!);
  }

  /// Asks for the report and closes the form with it, or says here why there
  /// is none; a plan limit is returned, for its own sheet.
  Future<PlanLimitException?> _create() async {
    // The form is a modal sheet, so a SnackBar would sit behind its barrier:
    // the paused message goes in the form's own error line instead.
    final control = AppControlProvider.maybeOf(context, listen: false);
    if (control != null && control.isPaused('custom_reports')) {
      setState(() => _error = control.pausedMessage('custom_reports'));
      return null;
    }
    if (_problem != null) return null;
    final provider = context.read<CustomInsightProvider>();
    final text = _instruction.text.trim();
    final request = CustomInsightRequest(
      startDate: _range.start,
      endDate: _range.end,
      preset: _preset,
      // The server takes a preset or a question, never both.
      instruction: _preset == null && text.isNotEmpty ? text : null,
    );
    setState(() => _error = null);
    final result = await provider.create(request);
    if (!mounted) return null;
    if (result != null) {
      closeForm(result);
      return null;
    }
    final limit = provider.lastPlanLimit;
    final l = AppLocalizations.of(context);
    setState(() {
      _error = limit == null
          ? customErrorText(l, provider.lastErrorCode, provider.lastError ?? '', resetsAt: provider.lastErrorResetsAt)
          : null;
    });
    return limit;
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final problem = _problem;
    final paused = AppControlProvider.maybeOf(context)?.isPaused('custom_reports') ?? false;

    Widget rangeChip(String key, String label, CustomQuickRange quick) {
      final choice = quickRange(quick, _today);
      final usable = customRangeProblem(choice.start, choice.end, _today) == null;
      return ChoiceChip(
        key: Key('custom-range-$key'),
        label: Text(label),
        selected: _quick == quick,
        onSelected: usable && !isSaving ? (_) => _chooseQuick(quick) : null,
      );
    }

    return FormGuard(
      saving: isSaving,
      child: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(l.customInsightNew, style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 16),
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              rangeChip('last30Days', l.customRangeLast30Days, CustomQuickRange.last30Days),
              rangeChip('last3Months', l.customRangeLast3Months, CustomQuickRange.last3Months),
              rangeChip('thisYear', l.customRangeThisYear, CustomQuickRange.thisYear),
              ChoiceChip(
                key: const Key('custom-range-pick'),
                avatar: Icon(Icons.date_range_rounded, size: 18, color: _quick == null ? scheme.onPrimary : AppTheme.accentFor(context)),
                label: Text(l.customRangePick),
                selected: _quick == null,
                onSelected: isSaving ? null : (_) => _pickRange(),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            customRangeText(l, _range.start, _range.end),
            key: const Key('custom-range-summary'),
            style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
          ),
          if (problem != null)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                customRangeProblemText(l, problem),
                key: const Key('custom-range-problem'),
                style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.error),
              ),
            ),
          const SizedBox(height: 16),
          TextField(
            key: const Key('custom-instruction-field'),
            controller: _instruction,
            enabled: !isSaving,
            minLines: 2,
            maxLines: 4,
            maxLength: customInstructionMaxLength,
            maxLengthEnforcement: MaxLengthEnforcement.none,
            inputFormatters: [_CodePointLimit(customInstructionMaxLength)],
            buildCounter: (context, {required currentLength, required isFocused, maxLength}) => Text(
              '${_instruction.text.runes.length}/$customInstructionMaxLength',
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
            decoration: InputDecoration(
              labelText: l.customInstructionLabel,
              hintText: l.customInstructionHint,
              alignLabelWithHint: true,
            ),
            onChanged: (value) {
              // Typing replaces the ready-made question.
              if (value.isNotEmpty && _preset != null) setState(() => _preset = null);
            },
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              for (final preset in CustomInsightPreset.all)
                ChoiceChip(
                  key: Key('custom-preset-$preset'),
                  label: Text(customPresetLabel(l, preset)),
                  selected: _preset == preset,
                  onSelected: isSaving ? null : (_) => _togglePreset(preset),
                ),
            ],
          ),
          const SizedBox(height: 12),
          const PlanUsageLine(feature: PlanFeature.insightCustom, padding: EdgeInsets.only(bottom: 4)),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(
                _error!,
                key: const Key('custom-insight-error'),
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.error),
              ),
            ),
          PausedLook(
            featureKey: 'custom_reports',
            child: FilledButton(
              key: const Key('custom-insight-create'),
              onPressed: isSaving || (problem != null && !paused) ? null : _submit,
              child: isSaving
                  ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2.5))
                  : Text(l.customInsightCreate),
            ),
          ),
        ],
      ),
      ),
    );
  }
}
