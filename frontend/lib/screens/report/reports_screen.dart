import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/widgets/book_chip.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/platform/file_saver.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/by_account_card.dart';
import 'package:frontend/widgets/error_snack_bar.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:frontend/widgets/progress_meter.dart';
import 'package:frontend/widgets/stat_tile.dart';
import 'package:open_filex/open_filex.dart';
import 'package:provider/provider.dart';
import '../../models/report.dart';
import '../../services/api_service.dart';
import '../../widgets/app_drawer.dart';
import 'package:frontend/utils/book_currency.dart';

/// Fetches a single-currency report (tests pass a fake).
typedef ReportLoader = Future<FinancialReport> Function({
  required ReportPeriod period,
  DateTime? startDate,
  DateTime? endDate,
  Currency? currency,
});

/// Fetches the family's "who we spent on" breakdown (tests pass a fake).
typedef BreakdownLoader = Future<FamilyBreakdown> Function({
  required DateTime start,
  required DateTime end,
  required Currency currency,
});

class ReportsScreen extends StatefulWidget {
  const ReportsScreen({
    super.key,
    ReportLoader? reportLoader,
    BreakdownLoader? breakdownLoader,
    this.saveFile = saveReportFile,
    this.openFile = OpenFilex.open,
  })  : reportLoader = reportLoader ?? _apiReport,
        breakdownLoader = breakdownLoader ?? _apiBreakdown;

  static const Key excelRowKey = ValueKey('export-excel');

  final ReportLoader reportLoader;
  final BreakdownLoader breakdownLoader;

  /// Where an exported file goes, and what opens it (tests pass fakes).
  final Future<String?> Function(ReportFile file) saveFile;
  final Future<OpenResult> Function(String path) openFile;

  static Future<FamilyBreakdown> _apiBreakdown({
    required DateTime start,
    required DateTime end,
    required Currency currency,
  }) =>
      ApiService.getFamilyBreakdown(start, end, currency: currency);

  static Future<FinancialReport> _apiReport({
    required ReportPeriod period,
    DateTime? startDate,
    DateTime? endDate,
    Currency? currency,
  }) =>
      ApiService.generateReport(period: period, startDate: startDate, endDate: endDate, currency: currency);

  @override
  _ReportsScreenState createState() => _ReportsScreenState();
}

/// There is nothing in the period to put in a file.
class _NoEntries implements Exception {
  const _NoEntries();
}

class _ReportsScreenState extends State<ReportsScreen> {
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();
  ReportPeriod _selectedPeriod = ReportPeriod.month;
  Currency? _selectedCurrency;
  DateTime? _customStartDate;
  DateTime? _customEndDate;
  FinancialReport? _report;
  MultiCurrencyFinancialReport? _multiCurrencyReport;
  bool _isLoading = false;
  bool _isDownloading = false;
  String? _error;

  // "Who we spent on" (Family mode, single currency). [_breakdownRequest]
  // marks the latest request: an answer for an older period, currency or book
  // is dropped.
  FamilyBreakdown? _breakdown;
  bool _breakdownLoading = false;
  String? _breakdownError;
  int _breakdownRequest = 0;
  bool _wasFamily = false;

  bool get _isFamilyMode => Provider.of<BookModeProvider?>(context, listen: false)?.isFamily ?? false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final family = Provider.of<BookModeProvider?>(context)?.isFamily ?? false;
    if (family == _wasFamily) return;
    _wasFamily = family;
    final report = _report;
    if (family && report != null) {
      _loadBreakdown(report);
    } else {
      _dropBreakdown();
    }
  }

  void _dropBreakdown() {
    _breakdownRequest++;
    _breakdown = null;
    _breakdownLoading = false;
    _breakdownError = null;
  }

  Future<void> _loadBreakdown(FinancialReport report) async {
    final request = ++_breakdownRequest;
    setState(() {
      _breakdown = null;
      _breakdownError = null;
      _breakdownLoading = true;
    });
    try {
      final result = await widget.breakdownLoader(
        start: report.startDate,
        end: report.endDate,
        currency: report.currency,
      );
      if (!mounted || request != _breakdownRequest || !_isFamilyMode) return;
      setState(() {
        _breakdown = result;
        _breakdownLoading = false;
      });
    } catch (e) {
      if (!mounted || request != _breakdownRequest || !_isFamilyMode) return;
      setState(() {
        _breakdownError = e.toString().replaceAll('Exception: ', '');
        _breakdownLoading = false;
      });
    }
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      setState(() {
        _selectedCurrency = bookCurrency(context, listen: false);
      });
      _generateReport();
    });
  }

  Future<void> _generateReport() async {
    if (_selectedPeriod == ReportPeriod.custom &&
        (_customStartDate == null || _customEndDate == null)) {
      setState(() {
        _report = null;
        _multiCurrencyReport = null;
        _error = null;
      });
      return;
    }

    setState(() {
      _isLoading = true;
      _error = null;
      _dropBreakdown();
    });

    try {
      if (_selectedCurrency == null) {
        final multiReport = await ApiService.generateMultiCurrencyReport(
          period: _selectedPeriod,
          startDate: _customStartDate,
          endDate: _customEndDate,
        );

        setState(() {
          _multiCurrencyReport = multiReport;
          _report = null;
          _isLoading = false;
        });
      } else {
        final report = await widget.reportLoader(
          period: _selectedPeriod,
          startDate: _customStartDate,
          endDate: _customEndDate,
          currency: _selectedCurrency,
        );

        setState(() {
          _report = report;
          _multiCurrencyReport = null;
          _isLoading = false;
        });
        if (_isFamilyMode) _loadBreakdown(report);
      }
    } catch (e) {
      setState(() {
        _error = e.toString().replaceAll('Exception: ', '');
        _isLoading = false;
      });
    }
  }

  /// The PDF of [report], the one on the screen: another period may have been
  /// chosen since, whose report is not there (yet). Null: no single report is
  /// shown, and what is chosen counts.
  Future<void> _downloadReport(FinancialReport? report) async {
    final localizations = AppLocalizations.of(context);
    if (report != null) {
      // The server works out the days of a week, a month or a year from its
      // today: one that has ended by now is asked for by its days.
      final today = DateUtils.dateOnly(DateTime.now());
      final running = !today.isBefore(DateUtils.dateOnly(report.startDate)) && !today.isAfter(report.endDate);
      return _export(
        () => ApiService.downloadReportPdf(
          period: running ? report.period : ReportPeriod.custom,
          startDate: report.startDate,
          endDate: report.endDate,
          currency: report.currency,
        ),
        saved: localizations.reportDownloadedSuccessfully,
        failed: (e) => '${localizations.errorDownloadReport} ${_message(e)}',
      );
    }
    if (_selectedPeriod == ReportPeriod.custom &&
        (_customStartDate == null || _customEndDate == null)) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(localizations.selectStartEndDates)),
      );
      return;
    }

    await _export(
      () => ApiService.downloadReportPdf(
        period: _selectedPeriod,
        startDate: _customStartDate,
        endDate: _customEndDate,
        currency: _selectedCurrency,
      ),
      saved: localizations.reportDownloadedSuccessfully,
      failed: (e) => '${localizations.errorDownloadReport} ${_message(e)}',
    );
  }

  /// The entries behind [report] as an Excel file: its days and its currency.
  Future<void> _downloadExcel(FinancialReport report) {
    final localizations = AppLocalizations.of(context);
    return _export(
      () async {
        // The report leaves out moves, which the file has: with nothing in the
        // report, look whether there is anything at all.
        if (report.totalTransactions == 0) {
          final any = await ApiService.getTransactions(
              limit: 1, startDate: report.startDate, endDate: report.endDate, currency: report.currency);
          // The screen closes when the other book is opened, whose entries the
          // file would have.
          if (any.isEmpty || !mounted) throw const _NoEntries();
        }
        return ApiService.downloadEntriesExcel(
            startDate: report.startDate, endDate: report.endDate, currency: report.currency);
      },
      saved: localizations.excelSaved,
      failed: (e) => switch (e) {
        _NoEntries() => localizations.excelNoEntries,
        ApiException(statusCode: 404) => localizations.excelUnavailable,
        // Its message says what to do.
        ApiException(code: 'export_too_long') => _message(e),
        _ => '${localizations.excelFailed} ${_message(e)}',
      },
    );
  }

  String _message(Object e) => e.toString().replaceAll('Exception: ', '');

  /// Gets a file and saves it, or says what went wrong.
  Future<void> _export(
    Future<ReportFile> Function() fetch, {
    required String saved,
    required String Function(Object error) failed,
  }) async {
    final localizations = AppLocalizations.of(context);

    // Export is not in every plan (Free): send those users to the
    // Upgrade screen instead of letting the server reject the request.
    // Until the plan has loaded, a user without a paid plan counts as locked.
    final isPaid = Provider.of<AuthProvider>(context, listen: false).isPaid;
    final reportsLocked = Provider.of<PlanProvider>(context, listen: false)
        .isLocked(PlanFeature.reports, whenUnknown: !isPaid);
    if (reportsLocked) {
      Navigator.pushNamed(context, '/subscription');
      return;
    }

    setState(() => _isDownloading = true);

    try {
      final path = await widget.saveFile(await fetch());

      if (!mounted) return;
      setState(() => _isDownloading = false);

      // On the web the browser handles the download: there is no path to open.
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(saved),
          action: path == null
              ? null
              : SnackBarAction(
                  label: localizations.open,
                  onPressed: () => _open(path),
                ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      setState(() => _isDownloading = false);
      // The plan changed since the screen opened (e.g. it ended): the
      // server says plan_feature_locked.
      if (e is PlanLimitException) {
        Navigator.pushNamed(context, '/subscription');
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(errorSnackBar(Theme.of(context).colorScheme, failed(e)));
    }
  }

  Future<void> _open(String path) async {
    final result = await widget.openFile(path);
    // Many phones have nothing that opens an Excel file.
    if (result.type != ResultType.noAppToOpen || !mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(AppLocalizations.of(context).noAppToOpenFile)));
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

    return Scaffold(
      key: _scaffoldKey,
      drawer: AppDrawer(),
      drawerEdgeDragWidth: MediaQuery.of(context).size.width * 0.15,
      appBar: AppBar(
        title: BookAppBarTitle(localizations.financialReports, routeName: '/reports'),
        leading: IconButton(
          tooltip: localizations.openMenu,
          icon: const Icon(Icons.menu_rounded),
          onPressed: () => _scaffoldKey.currentState?.openDrawer(),
        ),
        actions: [
          if (_report != null)
            _isDownloading
                ? const Padding(
                    padding: EdgeInsets.only(right: 16),
                    child: Center(
                      child: SizedBox(
                        width: 20,
                        height: 20,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      ),
                    ),
                  )
                : IconButton(
                    icon: const Icon(Icons.ios_share_rounded),
                    tooltip: localizations.exportThisReport,
                    onPressed: _showExportSheet,
                  ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _generateReport,
        child: SingleChildScrollView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 130),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              _buildPeriodSelector(),
              if (_selectedPeriod == ReportPeriod.custom) ...[
                const SizedBox(height: 16),
                Row(
                  children: [
                    Expanded(
                      child: _buildDateSelector(localizations.startDate, _customStartDate, (date) {
                        setState(() => _customStartDate = date);
                        if (_customEndDate != null) _generateReport();
                      }),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: _buildDateSelector(localizations.endDateNoOp, _customEndDate, (date) {
                        setState(() => _customEndDate = date);
                        if (_customStartDate != null) _generateReport();
                      }),
                    ),
                  ],
                ),
              ],
              const SizedBox(height: 20),
              if (_isLoading)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 60),
                  child: SizedBox(
                    width: double.infinity,
                    child: Column(
                      children: [
                        const CircularProgressIndicator(),
                        const SizedBox(height: 16),
                        Text(localizations.generatingReport, style: TextStyle(color: scheme.onSurfaceVariant)),
                      ],
                    ),
                  ),
                )
              else if (_error != null)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 40),
                  child: SizedBox(
                    width: double.infinity,
                    child: Column(
                      children: [
                        Icon(Icons.error_outline_rounded, size: 56, color: scheme.error),
                        const SizedBox(height: 16),
                        Text(
                          localizations.errorTitle,
                          style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: scheme.error),
                        ),
                        const SizedBox(height: 8),
                        Text(_error!, style: TextStyle(color: scheme.onSurfaceVariant), textAlign: TextAlign.center),
                      ],
                    ),
                  ),
                )
              else if (_report != null)
                _buildReportContent(_report!)
              else if (_multiCurrencyReport != null)
                _buildMultiCurrencyReportContent(_multiCurrencyReport!)
              else if (_selectedPeriod == ReportPeriod.custom)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 60),
                  child: SizedBox(
                    width: double.infinity,
                    child: Column(
                      children: [
                        Icon(Icons.date_range_rounded, size: 56, color: scheme.outline),
                        const SizedBox(height: 16),
                        Text(
                          localizations.selectDatesToGenerateReport,
                          style: TextStyle(color: scheme.onSurfaceVariant, fontSize: 15),
                        ),
                      ],
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }

  // ── Export sheet ─────────────────────────────────────────────────

  /// Maps to the mockup's `var(--accent)` token — a lighter mint in dark
  /// mode, distinct from `--primary` (used for filled buttons). Neither
  /// light nor dark [ColorScheme] exposes this role directly, so it's
  /// derived from the theme's own accent constants.
  Color _accentColor(BuildContext context) =>
      Theme.of(context).brightness == Brightness.dark ? AppTheme.darkAccent : AppTheme.jade;

  Future<void> _showExportSheet() async {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    final report = _report;

    await showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) {
        Widget row(IconData icon, Color color, Color behind, String title, String subtitle, VoidCallback export,
                {Key? key, IconData end = Icons.download_rounded}) =>
            MergeSemantics(
              key: key,
              child: Semantics(
                button: true,
                child: InkWell(
                  onTap: () {
                    Navigator.pop(sheetContext);
                    export();
                  },
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 15),
                    child: Row(
                      children: [
                        Container(
                          width: 40,
                          height: 40,
                          decoration: BoxDecoration(color: behind, shape: BoxShape.circle),
                          child: Icon(icon, color: color, size: 22),
                        ),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
                              const SizedBox(height: 2),
                              Text(
                                subtitle,
                                style: TextStyle(
                                    fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(width: 8),
                        Icon(end, size: 20, color: scheme.onSurfaceVariant),
                      ],
                    ),
                  ),
                ),
              ),
            );
        final line = Divider(height: 1, indent: 70, color: Theme.of(context).dividerTheme.color);

        // Higher than a small phone when the text is large.
        return SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(localizations.exportThisReport,
                  style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
              const SizedBox(height: 4),
              if (report != null)
                Text(
                  '${AppDates.range(context, report.startDate, report.endDate)} · '
                  '${report.currency.displayCode} · ${localizations.entriesCount(report.totalTransactions)}',
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                ),
              const SizedBox(height: 18),
              Card(
                margin: EdgeInsets.zero,
                clipBehavior: Clip.antiAlias,
                child: Column(
                  children: [
                    row(Icons.picture_as_pdf_rounded, scheme.error, scheme.errorContainer, 'PDF',
                        localizations.chartsCategoryTablesDailyAverages, () => _downloadReport(report)),
                    if (report != null) ...[
                      line,
                      row(Icons.table_chart_rounded, scheme.primary, scheme.primaryContainer, 'Excel',
                          localizations.excelOneRowEach, () => _downloadExcel(report),
                          key: ReportsScreen.excelRowKey),
                    ],
                    line,
                    row(Icons.share_rounded, _accentColor(context), scheme.secondaryContainer, localizations.sendItOn,
                        localizations.samePdfToViberOrEmail, () => _downloadReport(report),
                        end: Icons.chevron_right_rounded),
                  ],
                ),
              ),
            ],
          ),
        );
      },
    );
  }

  // ── Selectors ────────────────────────────────────────────────────

  // Horizontally scrollable rather than Wrap — on narrow screens the four
  // period pills can run wider than the row, and wrapping them produces the
  // "two rows of filters" look this layout was meant to get away from. The
  // currency picker now lives inside the hero card itself (or, in the "All
  // Currencies" view where there's no single hero, the summary line above
  // the per-currency cards) rather than in this row.
  Widget _buildPeriodSelector() {
    final localizations = AppLocalizations.of(context);
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(
        children: _segments([
          _Segment(localizations.week, _selectedPeriod == ReportPeriod.week, () => _selectPeriod(ReportPeriod.week)),
          _Segment(localizations.month, _selectedPeriod == ReportPeriod.month, () => _selectPeriod(ReportPeriod.month)),
          _Segment(localizations.year, _selectedPeriod == ReportPeriod.year, () => _selectPeriod(ReportPeriod.year)),
          _Segment(localizations.custom, _selectedPeriod == ReportPeriod.custom, () => _selectPeriod(ReportPeriod.custom)),
        ]),
      ),
    );
  }

  void _selectPeriod(ReportPeriod period) {
    setState(() {
      _selectedPeriod = period;
      if (period == ReportPeriod.custom) {
        _customStartDate = null;
        _customEndDate = null;
        _report = null;
        _multiCurrencyReport = null;
      }
    });
    if (period != ReportPeriod.custom) {
      _generateReport();
    }
  }

  // One dropdown chip for currency, rather than a whole separate labeled row
  // of per-currency choice chips underneath the period selector.
  Widget _currencyFilterChip() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final label = _selectedCurrency == null
        ? localizations.allCurrencies
        : '${_selectedCurrency!.symbol} ${_selectedCurrency!.displayCode}';

    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: _pickCurrencyFilter,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: scheme.outline),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(label, style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurface)),
            Icon(Icons.expand_more_rounded, size: 16, color: scheme.onSurfaceVariant),
          ],
        ),
      ),
    );
  }

  // Same currency picker, styled to sit on the hero card's tonal fill —
  // matches the currency pill on the Dashboard's "Available to spend" card.
  Widget _currencyHeroChip() {
    final scheme = Theme.of(context).colorScheme;
    final label = _selectedCurrency == null ? '' : _selectedCurrency!.displayCode;

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
      decoration: BoxDecoration(color: scheme.surface, borderRadius: BorderRadius.circular(8)),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(label, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurface)),
          Icon(Icons.expand_more_rounded, size: 16, color: scheme.onSurface),
        ],
      ),
    );
  }

  void _pickCurrencyFilter() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final options = <Currency?>[null, ...CurrencyDirectory.all];

    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(localizations.currencyR, style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 12),
          for (final currency in options)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(
                currency == null
                    ? localizations.allCurrencies
                    : '${currency.symbol} ${currency.displayCode} · ${currency.labelFor(Localizations.localeOf(context).languageCode)}',
              ),
              trailing: _selectedCurrency == currency
                  ? Icon(Icons.check_circle_rounded, color: scheme.primary)
                  : null,
              onTap: () {
                setState(() => _selectedCurrency = currency);
                Navigator.pop(sheetContext);
                _generateReport();
              },
            ),
        ],
      ),
    );
  }

  // Mockup renders period filters as a row of discrete pills — filled
  // primary when selected, outlined otherwise (see "Reports" markup, lines
  // 449-452 of the prototype). Returned as a list (with gaps already
  // interspersed) so the caller can lay them out in a non-wrapping,
  // horizontally scrollable Row alongside the currency chip.
  List<Widget> _segments(List<_Segment> segments) {
    final scheme = Theme.of(context).colorScheme;
    final chips = segments.map((s) {
        return GestureDetector(
          onTap: s.selected ? null : s.onTap,
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 150),
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
            decoration: BoxDecoration(
              color: s.selected ? scheme.primary : Colors.transparent,
              border: s.selected ? null : Border.all(color: scheme.outline),
              borderRadius: BorderRadius.circular(8),
            ),
            child: Text(
              s.label,
              style: TextStyle(
                fontSize: 13,
                fontWeight: s.selected ? FontWeight.w600 : FontWeight.w500,
                color: s.selected ? scheme.onPrimary : scheme.onSurfaceVariant,
              ),
            ),
          ),
        );
      }).toList();
    final out = <Widget>[];
    for (var i = 0; i < chips.length; i++) {
      if (i > 0) out.add(const SizedBox(width: 8));
      out.add(chips[i]);
    }
    return out;
  }

  Widget _buildDateSelector(String label, DateTime? date, Function(DateTime) onDateSelected) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    return GestureDetector(
      onTap: () async {
        // A preset range can end after today (e.g. end of this month).
        final bounds = DatePickerBounds.clamped(
          initialDate: date ?? DateTime.now(),
          firstDate: DateTime(2020),
          lastDate: DateTime.now(),
        );
        final picked = await showDatePicker(
          context: context,
          initialDate: bounds.initialDate,
          firstDate: bounds.firstDate,
          lastDate: bounds.lastDate,
        );
        if (picked != null) onDateSelected(picked);
      },
      child: Card(
        margin: EdgeInsets.zero,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label, style: TextStyle(fontSize: 10, color: scheme.onSurfaceVariant)),
              const SizedBox(height: 4),
              Text(
                date != null ? AppDates.full(context, date) : localizations.select,
                style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w500),
              ),
            ],
          ),
        ),
      ),
    );
  }

  // ── Single currency report ───────────────────────────────────────

  Widget _buildReportContent(FinancialReport report) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    // Inclusive calendar days: the same divisor the backend uses for the
    // daily averages below (and the "Per day" tile).
    final days = report.daysCovered;
    final savedPct = report.totalInflow > 0
        ? ((report.totalInflow - report.totalOutflow) / report.totalInflow * 100)
        : 0.0;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        HeroCard(
          label:
              '${localizations.netLabel} · ${AppDates.range(context, report.startDate, report.endDate)}',
          value: formatMoney(report.netBalance, report.currency, showPlus: true),
          labelTrailing: _currencyHeroChip(),
          onLabelTap: _pickCurrencyFilter,
          stats: [
            StatTile(icon: Icons.savings_rounded, label: localizations.savedLabel, value: '${savedPct.toStringAsFixed(0)}%', stacked: true),
            StatTile(icon: Icons.receipt_long_rounded, label: localizations.entriesLabel, value: '${report.totalTransactions}', stacked: true),
            StatTile(
              icon: Icons.calendar_today_rounded,
              label: localizations.perDayLabel,
              stacked: true,
              // Same figure and format as "Average Daily Expenses" below, so
              // the two never read as different numbers ($13 vs $12.91).
              value: formatMoney(report.averageDailyOutflow, report.currency),
            ),
          ],
        ),
        const SizedBox(height: 16),
        // Labels wrap (long in Myanmar); both tiles in a row keep one height.
        IntrinsicHeight(child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Expanded(
              child: _smallSummaryCard(localizations.income, report.totalInflow, scheme.primary, Icons.arrow_upward_rounded, report.currency),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: _smallSummaryCard(localizations.expenses, report.totalOutflow, scheme.error, Icons.arrow_downward_rounded, report.currency),
            ),
          ],
        )),
        const SizedBox(height: 12),
        IntrinsicHeight(child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Expanded(child: _infoCard(localizations.goalsAllocated, formatMoney(report.totalAllocatedToGoals, report.currency), Icons.flag_rounded)),
            const SizedBox(width: 12),
            Expanded(child: _infoCard(localizations.daysCoveredLabel, '$days', Icons.event_note_rounded)),
          ],
        )),
        if (_isFamilyMode) ...[
          const SizedBox(height: 20),
          _buildBreakdownCard(report.currency),
        ],
        const SizedBox(height: 20),
        Text(localizations.dailyAverages, style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              children: [
                _averageRow(localizations.averageDailyIncome, report.averageDailyInflow, scheme.primary, report.currency),
                const Divider(height: 24),
                _averageRow(localizations.averageDailyExpenses, report.averageDailyOutflow, scheme.error, report.currency),
              ],
            ),
          ),
        ),
        if (report.inflowByCategory.isNotEmpty) ...[
          const SizedBox(height: 20),
          Text(localizations.incomeByCategory, style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                children: report.inflowByCategory
                    .take(5)
                    .map((cat) => _categoryRow(cat, scheme.primary, report.currency))
                    .toList(),
              ),
            ),
          ),
        ],
        if (report.outflowByCategory.isNotEmpty) ...[
          const SizedBox(height: 20),
          Text(localizations.expensesByCategory, style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                children: report.outflowByCategory
                    .take(5)
                    .map((cat) => _categoryRow(cat, scheme.error, report.currency))
                    .toList(),
              ),
            ),
          ),
        ],
        // Never in the family book, also not for a personal report still shown.
        if (!_isFamilyMode && report.byAccount.length >= 2) ...[
          const SizedBox(height: 20),
          Column(
            key: const ValueKey('report-by-account'),
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(localizations.accountByAccount, style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 12),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(18),
                  child: AccountFigures(accounts: report.byAccount, currency: report.currency),
                ),
              ),
            ],
          ),
        ],
      ],
    );
  }

  // ── Who we spent on (Family mode) ────────────────────────────────

  Widget _buildBreakdownCard(Currency currency) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final data = _breakdown;
    final rows = data == null
        ? const <BreakdownRow>[]
        : [...data.rows.where((r) => r.isWholeFamily), ...data.rows.where((r) => !r.isWholeFamily)];

    Widget body;
    if (_breakdownLoading) {
      body = const Padding(
        padding: EdgeInsets.symmetric(vertical: 20),
        child: Center(child: SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2))),
      );
    } else if (_breakdownError != null) {
      body = Text(_breakdownError!, style: TextStyle(color: scheme.error, fontSize: 13));
    } else if (data == null || rows.isEmpty) {
      body = Text(l.noFamilySpending, style: TextStyle(color: scheme.onSurfaceVariant, fontSize: 13));
    } else {
      body = Column(
        children: [
          for (var i = 0; i < rows.length; i++)
            _breakdownRow(rows[i], data.totalSpent, currency, last: i == rows.length - 1),
        ],
      );
    }

    return Card(
      key: const ValueKey('family-breakdown-card'),
      margin: EdgeInsets.zero,
      child: SizedBox(
        width: double.infinity,
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(l.whoWeSpentOn, style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 14),
              body,
            ],
          ),
        ),
      ),
    );
  }

  Widget _breakdownRow(BreakdownRow row, double total, Currency currency, {required bool last}) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final name = row.isWholeFamily
        ? l.wholeFamily
        : row.isFormer
            ? l.familyFormerName(row.displayName)
            : row.displayName;
    final share = total > 0 ? row.amount / total : 0.0;
    return Padding(
      padding: EdgeInsets.only(bottom: last ? 0 : 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Text(name, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
              ),
              const SizedBox(width: 8),
              Text(
                formatMoney(row.amount, currency),
                style: AppTheme.money(13, weight: FontWeight.w700, color: scheme.error),
              ),
            ],
          ),
          const SizedBox(height: 7),
          ProgressMeter(value: share),
        ],
      ),
    );
  }

  Widget _smallSummaryCard(String label, double amount, Color color, IconData icon, Currency currency) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, color: color, size: 22),
            const SizedBox(height: 8),
            Text(
              label,
              style: TextStyle(fontSize: 12, color: Theme.of(context).colorScheme.onSurfaceVariant),
            ),
            const SizedBox(height: 4),
            Text(
              formatMoney(amount, currency),
              style: AppTheme.money(17, weight: FontWeight.w700, color: color),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ),
      ),
    );
  }

  Widget _infoCard(String label, String value, IconData icon) {
    final scheme = Theme.of(context).colorScheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, color: scheme.primary, size: 22),
            const SizedBox(height: 8),
            Text(
              label,
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
            const SizedBox(height: 4),
            Text(
              value,
              style: AppTheme.money(16, weight: FontWeight.w700, color: scheme.onSurface),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ),
      ),
    );
  }

  Widget _averageRow(String label, double amount, Color color, Currency currency) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Expanded(
          child: Text(label, style: const TextStyle(fontSize: 14), maxLines: 1, overflow: TextOverflow.ellipsis),
        ),
        const SizedBox(width: 8),
        Text(
          formatMoney(amount, currency),
          style: AppTheme.money(15, weight: FontWeight.w700, color: color),
        ),
      ],
    );
  }

  Widget _categoryRow(CategoryBreakdown cat, Color color, Currency currency) {
    final localizations = AppLocalizations.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Expanded(
                child: Text(
                  reportCategoryLabel(context, cat),
                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              const SizedBox(width: 8),
              Text(
                formatMoney(cat.amount, currency),
                style: AppTheme.money(13, weight: FontWeight.w700, color: color),
              ),
            ],
          ),
          const SizedBox(height: 7),
          ProgressMeter(value: cat.percentage / 100, overrideColor: color),
          const SizedBox(height: 5),
          Text(
            '${cat.percentage.toStringAsFixed(1)}% ${localizations.ofTotal}',
            style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: Theme.of(context).colorScheme.onSurfaceVariant),
          ),
        ],
      ),
    );
  }

  // ── Multi-currency report ────────────────────────────────────────

  Widget _buildMultiCurrencyReportContent(MultiCurrencyFinancialReport report) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Icon(Icons.public_rounded, size: 16, color: scheme.onSurfaceVariant),
            const SizedBox(width: 6),
            Expanded(
              child: Text(
                '${AppDates.range(context, report.startDate, report.endDate)} · '
                '${report.totalTransactions} ${localizations.transactions.toLowerCase()} · '
                '${report.currencyReports.length} ${localizations.currencies.toLowerCase()}',
                style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            const SizedBox(width: 8),
            _currencyFilterChip(),
          ],
        ),
        const SizedBox(height: 16),
        ...report.currencyReports.map(_currencyReportCard),
      ],
    );
  }

  Widget _currencyReportCard(CurrencyReport currencyReport) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final currency = currencyReport.currency;
    final netBalance = currencyReport.netBalance;
    final balanceColor = netBalance >= 0 ? scheme.primary : scheme.error;

    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Flexible(
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                      decoration: BoxDecoration(
                        color: scheme.secondaryContainer,
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Text(
                        currency.labelFor(Localizations.localeOf(context).languageCode),
                        style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.primary),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    '${currencyReport.totalTransactions} ${localizations.txnsAbbrev}',
                    style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                  ),
                ],
              ),
              const Divider(height: 24),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Expanded(
                    child: Text(
                      localizations.netBalance,
                      style: TextStyle(fontSize: 14, color: scheme.onSurfaceVariant),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    formatMoney(netBalance, currency),
                    style: AppTheme.money(19, weight: FontWeight.w700, color: balanceColor),
                  ),
                ],
              ),
              const SizedBox(height: 16),
              Row(
                children: [
                  Expanded(
                    child: _miniStat(localizations.income, currencyReport.totalInflow, currencyReport.inflowCount, scheme.primary, currency),
                  ),
                  Container(width: 1, height: 40, color: scheme.outlineVariant),
                  const SizedBox(width: 16),
                  Expanded(
                    child: _miniStat(localizations.expenses, currencyReport.totalOutflow, currencyReport.outflowCount, scheme.error, currency),
                  ),
                ],
              ),
              const SizedBox(height: 16),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(color: scheme.surface, borderRadius: BorderRadius.circular(8)),
                child: Column(
                  children: [
                    _multiAverageRow(localizations.avgDailyIncome, currencyReport.averageDailyInflow, scheme.primary, currency),
                    const SizedBox(height: 6),
                    _multiAverageRow(localizations.avgDailyExpenses, currencyReport.averageDailyOutflow, scheme.error, currency),
                  ],
                ),
              ),
              if (currencyReport.inflowByCategory.isNotEmpty || currencyReport.outflowByCategory.isNotEmpty) ...[
                const SizedBox(height: 12),
                ExpansionTile(
                  tilePadding: EdgeInsets.zero,
                  title: Text(
                    localizations.viewCategories,
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.primary),
                  ),
                  children: [
                    if (currencyReport.inflowByCategory.isNotEmpty) ...[
                      Padding(
                        padding: const EdgeInsets.only(top: 8),
                        child: Text(
                          localizations.topIncomeCategories,
                          style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                        ),
                      ),
                      ...currencyReport.inflowByCategory.take(3).map(
                            (cat) => _miniCategoryRow(cat, scheme.primary, currency),
                          ),
                    ],
                    if (currencyReport.outflowByCategory.isNotEmpty) ...[
                      Padding(
                        padding: const EdgeInsets.only(top: 12),
                        child: Text(
                          localizations.topExpenseCategories,
                          style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                        ),
                      ),
                      ...currencyReport.outflowByCategory.take(3).map(
                            (cat) => _miniCategoryRow(cat, scheme.error, currency),
                          ),
                    ],
                  ],
                ),
              ],
              if (!_isFamilyMode && currencyReport.byAccount.length >= 2)
                Column(
                  key: const ValueKey('report-by-account'),
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Divider(height: 24, indent: 0, endIndent: 0),
                    Text(localizations.accountByAccount,
                        style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppTheme.accentFor(context))),
                    const SizedBox(height: 8),
                    AccountFigures(accounts: currencyReport.byAccount, currency: currency),
                  ],
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _miniStat(String label, double amount, int count, Color color, Currency currency) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant)),
        const SizedBox(height: 4),
        Text(
          formatMoney(amount, currency),
          style: AppTheme.money(16, weight: FontWeight.w700, color: color),
        ),
        Text('$count ${localizations.transactions}', style: TextStyle(fontSize: 10, color: scheme.onSurfaceVariant)),
      ],
    );
  }

  Widget _multiAverageRow(String label, double amount, Color color, Currency currency) {
    final scheme = Theme.of(context).colorScheme;
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Expanded(
          child: Text(
            label,
            style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ),
        const SizedBox(width: 8),
        Text(
          formatMoney(amount, currency),
          style: AppTheme.money(13, weight: FontWeight.w600, color: color),
        ),
      ],
    );
  }

  Widget _miniCategoryRow(CategoryBreakdown cat, Color color, Currency currency) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 7),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Expanded(
            child: Text(
              reportCategoryLabel(context, cat),
              style: const TextStyle(fontSize: 13),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ),
          const SizedBox(width: 8),
          Text(
            formatMoney(cat.amount, currency),
            style: AppTheme.money(13, weight: FontWeight.w600, color: color),
          ),
        ],
      ),
    );
  }
}

class _Segment {
  final String label;
  final bool selected;
  final VoidCallback onTap;
  _Segment(this.label, this.selected, this.onTap);
}
