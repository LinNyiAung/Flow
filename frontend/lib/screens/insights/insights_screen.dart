import 'dart:async';
import 'dart:ui';

import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:provider/provider.dart';

import 'package:frontend/models/app_config.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/providers/app_control_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/insight_errors.dart';
import 'package:frontend/utils/plan_limit_text.dart';
import 'package:frontend/utils/report_sections.dart';
import 'package:frontend/utils/safe_markdown.dart';
import 'package:frontend/screens/insights/custom_insights_tab.dart';
import 'package:frontend/widgets/book_chip.dart';
import 'package:frontend/widgets/error_snack_bar.dart';
import 'package:frontend/widgets/insight_markdown.dart';
import 'package:frontend/widgets/insight_notes.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/notification_bell.dart';
import 'package:frontend/widgets/plan_limit_sheet.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import 'package:frontend/widgets/stays_alive.dart';
import '../../models/insight.dart';
import '../../providers/insight_provider.dart';
import '../../widgets/app_drawer.dart';
import 'package:frontend/utils/book_currency.dart';

class InsightsScreen extends StatefulWidget {
  /// Route argument of `/insights` that opens the Custom tab (a failed custom
  /// insight's notification opens it there).
  static const String customTabArgument = 'custom';

  @override
  _InsightsScreenState createState() => _InsightsScreenState();
}

class _InsightsScreenState extends State<InsightsScreen> {
  /// The `insightType` of the Custom tab; weekly / monthly insights are the others.
  static const String _customType = 'custom';
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();

  /// When this screen opened, the insights it has shown since, and the one of
  /// them that was written while it was open: "Your insights are ready!" is
  /// said about that one, once.
  final DateTime _openedAt = DateTime.now();
  final Set<String> _shown = {};
  String? _justWritten;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      final insightProvider =
          Provider.of<InsightProvider>(context, listen: false);
      // The remembered English / မြန်မာ choice, before the first request.
      await insightProvider.loadPreferredLanguage();
      if (!mounted) return;
      // The Custom tab is opened only by its notification (the route argument);
      // any other visit starts on weekly (monthly on Free, below), also when the
      // last visit ended on Custom.
      if (ModalRoute.of(context)?.settings.arguments == InsightsScreen.customTabArgument) {
        insightProvider.setInsightType(_customType);
      } else if (insightProvider.insightType == _customType) {
        insightProvider.setInsightType('weekly');
      }
      // Weekly insights are not in every plan (Free): open on the monthly
      // insight there instead of a locked page.
      if (insightProvider.insightType == 'weekly' &&
          _isTypeLocked(insightProvider)) {
        insightProvider.setInsightType('monthly');
      }
      _fetchInsights();
      _fetchHealthScoreInputs();
    });
  }

  /// True when the shown insight type (weekly / monthly) is not in the user's
  /// plan. Until the plan has loaded, weekly counts as locked for a user
  /// without a paid plan and monthly as open.
  bool _isTypeLocked(InsightProvider insightProvider) {
    // The Custom tab has its own locked card.
    if (insightProvider.insightType == _customType) return false;
    final isWeekly = insightProvider.insightType == 'weekly';
    final isPaid = Provider.of<AuthProvider>(context, listen: false).isPaid;
    return Provider.of<PlanProvider>(context, listen: false).isLocked(
      isWeekly ? PlanFeature.insightWeekly : PlanFeature.insightMonthly,
      whenUnknown: isWeekly && !isPaid,
    );
  }

  // Health-score inputs, kept local to this screen so they never overwrite
  // the shared BudgetProvider / TransactionProvider state used by Home and
  // the Budgets screen (which may be filtered differently).
  List<Budget> _activeBudgets = [];
  Balance? _balance;

  // Cheap GETs (budgets + balance) that feed the health score card — not
  // AI calls, so safe to always refresh, unlike insights generation itself.
  Future<void> _fetchHealthScoreInputs() async {
    final currency = bookCurrency(context, listen: false);
    try {
      final results = await Future.wait([
        ApiService.getBudgets(activeOnly: true),
        ApiService.getBalance(currency: currency),
      ]);
      if (!mounted) return;
      setState(() {
        // Over-budget (exceeded) budgets must count — dropping them made the
        // budget component always 100.
        final now = DateTime.now();
        _activeBudgets = (results[0] as List<Budget>)
            .where((b) => b.countsTowardHealthScore(now))
            .toList();
        _balance = results[1] as Balance;
      });
    } catch (e) {
      debugPrint('Health score inputs failed: $e');
    }
  }

  /// Wraps a raw backend error in a localized, user-facing message chosen
  /// from the HTTP [statusCode] carried by the provider
  /// ([insightErrorMessage]). Falls back to a status embedded in the message
  /// (e.g. "Failed to get insights (502)"). Returns (message, details).
  (String, String?) _friendlyInsightError(String raw, int? statusCode, AppLocalizations localizations,
      {String? code}) {
    // A read-only family with no insight stored yet: say why, not "failed".
    if (code == 'family_read_only') return (localizations.familyReadOnlyBanner, null);
    final match = RegExp(r'^Failed to [a-z ]*insights?:\s*(\d{3})?:?\s*(.*)$', caseSensitive: false, dotAll: true)
        .firstMatch(raw.trim());
    final status = statusCode ??
        int.tryParse(match?.group(1) ?? '') ??
        int.tryParse(RegExp(r'\((\d{3})\)\s*$').firstMatch(raw)?.group(1) ?? '');
    final details = (match?.group(2) ?? raw).trim();
    return (
      insightErrorMessage(status, localizations, rawMessage: raw),
      // An AI company's own words ("you exceeded your quota") are not about
      // the person reading them.
      details.isEmpty || insightAiUnavailable(status, raw) ? null : details,
    );
  }

  /// True when the plan has no insight translation (Free), so မြန်မာ is
  /// locked and insights are shown in English.
  bool _translationLocked() {
    final isPaid = Provider.of<AuthProvider>(context, listen: false).isPaid;
    return !isPaid ||
        Provider.of<PlanProvider>(context, listen: false).isLocked(PlanFeature.insightTranslation);
  }

  /// The language the server is asked for: the toggle's choice, which starts
  /// on the app language; always English without translation. It is not the
  /// profile language.
  String _wantedLanguage(InsightProvider insightProvider) {
    final appLanguage = Localizations.localeOf(context).languageCode == 'my' ? 'mm' : 'en';
    return insightProvider.wantedLanguage(
      translationAvailable: !_translationLocked(),
      appLanguage: appLanguage,
    );
  }

  Future<void> _fetchInsights() async {
    final insightProvider = Provider.of<InsightProvider>(
      context,
      listen: false,
    );
    // The Custom tab has nothing to fetch here (it loads its own list), and a
    // locked type has nothing to fetch (the server would answer 403).
    if (insightProvider.insightType == _customType) return;
    if (_isTypeLocked(insightProvider)) return;
    _justWritten = null; // the page is replaced by the wait
    await insightProvider.fetchInsights(language: _wantedLanguage(insightProvider));
    if (!mounted) return;
    final insight = insightProvider.insight;
    if (insight == null) return;
    // The server answers the same way with a stored insight and with one it
    // wrote for this request; only the time it was written tells. A time after
    // now means that the phone's clock is wrong: then nothing is said.
    final isNew = _shown.add(insight.id) &&
        !_isWelcomeText(insight) &&
        insight.generatedAt.isAfter(_openedAt) &&
        insight.generatedAt.isBefore(DateTime.now().add(const Duration(seconds: 5)));
    if (isNew) setState(() => _justWritten = insight.id);
  }

  /// What the server sends when there is nothing to report on yet: a text of
  /// its own, in English, that covers no days. (The server knows it by the same
  /// words, see _is_placeholder_text in insights_service.py.)
  static bool _isWelcomeText(Insight insight) =>
      insight.periodStart == null &&
      insight.content.contains('Get Started with Your Financial Journey') &&
      RegExp('Welcome to To[ew] Pwar!').hasMatch(insight.content);

  @override
  Widget build(BuildContext context) {
    final insightProvider = Provider.of<InsightProvider>(context);
    // Rebuild when the user or the plan (locks, allowances) changes.
    context.watch<AuthProvider>();
    context.watch<PlanProvider>();
    final localizations = AppLocalizations.of(context);
    final typeLocked = _isTypeLocked(insightProvider);

    return Scaffold(
      key: _scaffoldKey,
      drawer: AppDrawer(),
      drawerEnableOpenDragGesture: true,
      drawerEdgeDragWidth: MediaQuery.of(context).size.width * 0.15,
      appBar: AppBar(
        leading: IconButton(
          tooltip: localizations.openMenu,
          icon: const Icon(Icons.menu_rounded),
          onPressed: () => _scaffoldKey.currentState?.openDrawer(),
        ),
        title: BookAppBarTitle(localizations.aiInsights, routeName: '/insights'),
        actions: [
          const NotificationBell(),
        ],
      ),
      body: insightProvider.insightType == _customType
          // The tab is its own scrolling list with its own pull-to-refresh.
          ? Column(
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
                  child: _periodToggle(insightProvider),
                ),
                const Expanded(child: CustomInsightsTab()),
              ],
            )
          : RefreshIndicator(
              // Ko Toe Pwar shows the wait: the arrow goes at once.
              onRefresh: () async => unawaited(_fetchInsights()),
              color: AppTheme.accentFor(context),
              child: typeLocked
                  ? _buildLockedBody(insightProvider)
                  : _buildInsightBody(insightProvider),
            ),
    );
  }

  // ── Insight ──────────────────────────────────────────────────────

  Widget _buildInsightBody(InsightProvider insightProvider) {
    final localizations = AppLocalizations.of(context);

    if (insightProvider.isLoading ||
        (insightProvider.insight == null && insightProvider.error == null)) {
      return _buildLoading(insightProvider, localizations);
    }

    // Full-page error only when there is no insight to show. (A failed
    // fetch clears the insight first, so a stale one never appears.)
    if (insightProvider.insight == null) {
      return _buildError(insightProvider, localizations);
    }
    if (_isWelcomeText(insightProvider.insight!)) return _buildEmpty(insightProvider, localizations);

    final scheme = Theme.of(context).colorScheme;
    final insight = insightProvider.insight!;
    final periodLabel = insightProvider.insightType == 'monthly'
        ? localizations.monthly
        : localizations.weekly;

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 130),
      children: [
        ..._healthScoreAboveSwitch(scheme),
        _periodToggle(insightProvider),
        const SizedBox(height: 8),
        // A Free user's monthly insight is counted ("1 of 1 left this month");
        // included insights show nothing here.
        PlanUsageLine(
          feature: insightProvider.insightType == 'monthly'
              ? PlanFeature.insightMonthly
              : PlanFeature.insightWeekly,
          padding: const EdgeInsets.only(bottom: 4),
        ),
        const SizedBox(height: 4),
        if (insight.id == _justWritten)
          StaysAlive(
            key: ValueKey('insights-ready-${insight.id}'),
            child: Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: MascotSays(
                pose: MascotPose.ideaHappy,
                motion: MascotMotion.celebrate,
                text: localizations.mascotInsightsReady,
                size: 110,
              ),
            ),
          ),
        _headerCard(insightProvider, periodLabel, scheme),
        const SizedBox(height: 12),
        ..._fullReportSectionCards(insightProvider, insight, scheme),
        const SizedBox(height: 14),
        Align(
          alignment: Alignment.centerRight,
          child: Text(
            AppDates.dateTime(context, insight.generatedAt),
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
          ),
        ),
      ],
    );
  }

  Widget _headerCard(
    InsightProvider insightProvider,
    String periodLabel,
    ColorScheme scheme,
  ) {
    final note = insightProvider.translationNote;
    // Written in the app's language from the code and the reset date, like the
    // limit sheet; the server's message only for a code the app doesn't know.
    final noteText = note == null
        ? ''
        : planLimitText(
            AppLocalizations.of(context),
            code: note.code,
            feature: 'insight_translation',
            resetsAt: note.resetsAt,
            fallbackMessage: note.message,
          );
    return Card(
      color: scheme.tertiaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Large text on a narrow phone: the languages on a line of their own.
            SizedBox(
              width: double.infinity,
              child: Wrap(
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 8,
                runSpacing: 8,
                children: [
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.lightbulb_rounded, size: 20, color: scheme.tertiary),
                      const SizedBox(width: 8),
                      Flexible(
                        child: Text(
                          periodLabel,
                          style: TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w700,
                            color: scheme.tertiary,
                          ),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                    ],
                  ),
                  FittedBox(fit: BoxFit.scaleDown, child: _languageToggle(insightProvider, scheme)),
                ],
              ),
            ),
            // The days the report covers, so an older one (a failed run, a quiet
            // period) never reads as the latest.
            if (insightProvider.insight?.periodStart != null && insightProvider.insight?.periodEnd != null) ...[
              const SizedBox(height: 4),
              Text(
                AppLocalizations.of(context).insightCovers(
                    AppDates.range(context, insightProvider.insight!.periodStart!, insightProvider.insight!.periodEnd!),
                    soFar: insightProvider.insight!.isPeriodToDate),
                key: const Key('insight-covers'),
                style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: scheme.onTertiaryContainer),
              ),
            ],
            // When the next insight arrives (the weekly / monthly schedule, or
            // the start of next month for a Free user's on-demand insight).
            NextInsightLine(nextAt: insightProvider.insight?.nextInsightAt),
            // Myanmar was asked for but the server refused to translate it (a
            // limit): the English insight is shown and this says why. It can
            // be closed.
            if (noteText.isNotEmpty) ...[
              const SizedBox(height: 6),
              InsightTranslationNote(
                message: noteText,
                onClose: insightProvider.dismissTranslationNote,
              ),
            ],
          ],
        ),
      ),
    );
  }

  // Computed locally from real budget/transaction data rather than asked
  // of the AI — a "score" implies something stable and comparable, and an
  // AI-generated number would vary between regenerations of the same
  // underlying data. Blends budget adherence (whether active budgets and their
  // categories are within their caps, BudgetHealth) with savings rate (inflow kept rather than spent,
  // scored against a 20%-of-income benchmark). Returns null when there's
  // no budget or balance data yet to score against.
  int? _computeHealthScore() {
    double? budgetScore;
    final activeBudgets = _activeBudgets;
    if (activeBudgets.isNotEmpty) {
      final total = activeBudgets.fold<double>(0, (sum, b) => sum + b.healthScore);
      budgetScore = total / activeBudgets.length;
    }

    double? savingsScore;
    final balance = _balance;
    if (balance != null && balance.totalInflow > 0) {
      final savingsRate = (balance.totalInflow - balance.totalOutflow) / balance.totalInflow;
      savingsScore = (savingsRate / 0.20 * 100).clamp(0, 100);
    }

    final scores = [if (budgetScore != null) budgetScore, if (savingsScore != null) savingsScore];
    if (scores.isEmpty) return null;
    return (scores.reduce((a, b) => a + b) / scores.length).round();
  }

  /// The score is about now, whatever period is chosen below it, so its card
  /// stands above the Weekly / Monthly switch and not among that period's report.
  List<Widget> _healthScoreAboveSwitch(ColorScheme scheme) {
    final score = _computeHealthScore();
    if (score == null) return const [];
    return [_healthScoreCard(score, scheme), const SizedBox(height: 12)];
  }

  Widget _healthScoreCard(int score, ColorScheme scheme) {
    final localizations = AppLocalizations.of(context);

    final Color accent;
    final String label;
    if (score >= 80) {
      accent = AppTheme.accentFor(context);
      label = localizations.healthScoreExcellent;
    } else if (score >= 60) {
      accent = AppTheme.accentFor(context);
      label = localizations.healthScoreGood;
    } else if (score >= 40) {
      accent = scheme.tertiary;
      label = localizations.healthScoreNeedsAttention;
    } else {
      accent = scheme.error;
      label = localizations.healthScoreAtRisk;
    }

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Row(
          children: [
            SizedBox(
              width: 56,
              height: 56,
              child: Stack(
                alignment: Alignment.center,
                children: [
                  CircularProgressIndicator(
                    value: score / 100,
                    strokeWidth: 5,
                    backgroundColor: scheme.surfaceContainerHighest,
                    valueColor: AlwaysStoppedAnimation<Color>(accent),
                  ),
                  // Large text stays inside the ring.
                  Padding(
                    padding: const EdgeInsets.all(14),
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        '$score',
                        style: TextStyle(fontSize: 15, fontWeight: FontWeight.w800, color: accent),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    localizations.healthScoreTitle,
                    style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    label,
                    style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: accent),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    localizations.healthScoreAsOfToday,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  // The report comes back as one long run of Markdown. Each of its sections
  // gets its own collapsed card (splitReport), so people open just the one they
  // care about instead of scrolling a dense wall of text. This also means the
  // full report is useful on its own even when the AI's separate
  // structured-summary JSON fails to parse for a given run: there's no
  // dependency between the two. A report without titles is one card.
  List<Widget> _fullReportSectionCards(InsightProvider insightProvider, Insight insight, ColorScheme scheme) {
    final content = _stripLeadingSummaryBlock(insightProvider.getContentForLanguage() ?? insight.content);
    var sections = splitReport(content);
    if (sections.isEmpty) {
      sections = [(title: AppLocalizations.of(context).customInsightFullInsight, body: content)];
    }

    return [
      for (final (i, section) in sections.indexed) ...[
        if (i > 0) const SizedBox(height: 12),
        _reportSectionCard(section, scheme),
      ],
    ];
  }

  Widget _reportSectionCard(ReportSection section, ColorScheme scheme) {
    final title = section.title == null
        ? null
        : Text(section.title!, style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.onSurface));
    final body = MarkdownBody(
      data: readableMarkdown(section.body),
      softLineBreak: true,
      styleSheet: insightMarkdownStyle(scheme.onSurface, scheme.onSurfaceVariant),
    );
    // Nothing to open: the text before the first title, or a title that only
    // stands above the next ones.
    if (title == null || section.body.isEmpty) {
      return Card(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
          child: Align(alignment: Alignment.centerLeft, child: title ?? body),
        ),
      );
    }
    return Card(
      clipBehavior: Clip.antiAlias,
      child: ExpansionTile(
        title: title,
        // Left-aligned like the rest of the screen (ExpansionTile centres
        // its children by default), and no border lines when expanded.
        expandedAlignment: Alignment.centerLeft,
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        shape: const Border(),
        collapsedShape: const Border(),
        childrenPadding: const EdgeInsets.fromLTRB(18, 0, 18, 18),
        children: [body],
      ),
    );
  }

  // In the header, next to the period label, rather than below the full
  // report — buried under a long scroll of sections, it wasn't reachable
  // without scrolling all the way down. The language is chosen here, not by
  // the app language; for a plan without translation (Free) မြန်မာ carries a
  // lock and opens the Upgrade screen.
  Widget _languageToggle(InsightProvider insightProvider, ColorScheme scheme) {
    final localizations = AppLocalizations.of(context);
    final locked = _translationLocked();

    Widget seg(String language, String label, {bool lock = false}) {
      final selected = insightProvider.currentLanguage == language;
      return InkWell(
        key: ValueKey('insight-lang-$language'),
        borderRadius: BorderRadius.circular(14),
        onTap: selected ? null : () => _selectInsightLanguage(insightProvider, language),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
          decoration: BoxDecoration(
            color: selected ? scheme.tertiary : Colors.transparent,
            borderRadius: BorderRadius.circular(14),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (lock) ...[
                Icon(Icons.lock_rounded, size: 12, color: scheme.onTertiaryContainer),
                const SizedBox(width: 4),
              ],
              Text(
                label,
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  color: selected ? scheme.onTertiary : scheme.onTertiaryContainer,
                ),
              ),
            ],
          ),
        ),
      );
    }

    return Container(
      padding: const EdgeInsets.all(2),
      decoration: BoxDecoration(
        border: Border.all(color: scheme.tertiary),
        borderRadius: BorderRadius.circular(16),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          seg('en', localizations.insightLangEnglish),
          seg('mm', localizations.insightLangMyanmar, lock: locked),
        ],
      ),
    );
  }

  /// A tap on English / မြန်မာ. The insight is shown in that language (a
  /// Myanmar translation that does not exist yet is made once by the server
  /// and stored). Without translation in the plan, မြန်မာ opens the Upgrade
  /// screen and the insight stays in English.
  Future<void> _selectInsightLanguage(InsightProvider insightProvider, String language) async {
    if (language == 'mm' && _translationLocked()) {
      await Navigator.pushNamed(context, '/subscription');
      return;
    }
    // A translation that has to be fetched takes the page's place for a while:
    // he doesn't come back with his news after it.
    if (language == 'mm' && insightProvider.insight?.contentMm == null) _justWritten = null;
    final success = await insightProvider.showLanguage(language);
    if (!mounted || success) return;
    // The server says the plan has no translation (the app's plan was out of
    // date) or the limit sheet explains a limit; otherwise show the failure.
    if (insightProvider.insight?.translationLocked == true) {
      await Navigator.pushNamed(context, '/subscription');
      return;
    }
    final planLimit = insightProvider.actionPlanLimit;
    if (planLimit != null) {
      await showPlanLimitSheet(context, planLimit);
      return;
    }
    final localizations = AppLocalizations.of(context);
    final raw = insightProvider.actionError;
    if (raw == null) return;
    ScaffoldMessenger.of(context).showSnackBar(
      errorSnackBar(
        Theme.of(context).colorScheme,
        _friendlyInsightError(raw, insightProvider.actionErrorStatusCode, localizations,
                code: insightProvider.actionErrorCode)
            .$1,
      ),
    );
  }

  Widget _periodToggle(InsightProvider insightProvider) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);

    Widget seg(String type, String label) {
      final selected = insightProvider.insightType == type;
      return Expanded(
        child: GestureDetector(
          key: ValueKey('insight-type-$type'),
          onTap: selected
              ? null
              : () async {
                  insightProvider.setInsightType(type);
                  await _fetchInsights();
                },
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 150),
            padding: const EdgeInsets.symmetric(vertical: 9),
            // The selected tab is a filled pill, like the app's other
            // segmented controls (e.g. Create Budget's period).
            decoration: BoxDecoration(
              color: selected ? scheme.primary : Colors.transparent,
              borderRadius: BorderRadius.circular(9),
            ),
            child: Text(
              label,
              textAlign: TextAlign.center,
              style: TextStyle(
                fontSize: 14,
                fontWeight: selected ? FontWeight.w700 : FontWeight.w600,
                color: selected ? scheme.onPrimary : scheme.onSurfaceVariant,
              ),
            ),
          ),
        ),
      );
    }

    return Container(
      padding: const EdgeInsets.all(4),
      decoration: BoxDecoration(
        color: AppTheme.trackFor(context),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        children: [
          seg('weekly', localizations.weekly),
          const SizedBox(width: 4),
          seg('monthly', localizations.monthly),
          const SizedBox(width: 4),
          seg(_customType, localizations.insightTabCustom),
        ],
      ),
    );
  }

  /// The space above Ko Toe Pwar on a page that he has to himself.
  double get _spaceAbove => MediaQuery.sizeOf(context).height * 0.09;

  Widget _buildLoading(InsightProvider insightProvider, AppLocalizations localizations) {
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 32),
      children: [
        _periodToggle(insightProvider),
        SizedBox(height: _spaceAbove),
        MascotWait(
          pose: MascotPose.ideaHappy,
          motion: MascotMotion.chart,
          title: insightProvider.insightType == 'monthly'
              ? localizations.mascotMonthWorking
              : localizations.mascotWeekWorking,
          subtitle: localizations.thisMayTakeFewSeconds,
          size: 260,
        ),
      ],
    );
  }

  /// Full-page state for a request the plan refused (nothing else to show).
  Widget _buildPlanLimit(PlanLimitException limit) {
    return ListView(
      padding: const EdgeInsets.symmetric(vertical: 80, horizontal: 24),
      children: [
        PlanLimitSheet(
          error: limit,
          onUpgrade: () => Navigator.pushNamed(context, '/subscription'),
        ),
      ],
    );
  }

  Widget _buildError(InsightProvider insightProvider, AppLocalizations localizations) {
    final planLimit = insightProvider.errorPlanLimit;
    if (planLimit != null) return _buildPlanLimit(planLimit);
    final scheme = Theme.of(context).colorScheme;
    final offline = isConnectionErrorMessage(insightProvider.error);
    // Without a connection the error itself says what to do.
    final (message, details) = offline
        ? (insightProvider.error!, null)
        : _friendlyInsightError(insightProvider.error!, insightProvider.errorStatusCode, localizations,
            code: insightProvider.errorCode);
    return ListView(
      padding: EdgeInsets.symmetric(vertical: _spaceAbove, horizontal: 32),
      children: [
        StaysAlive(
          child: Center(
            child: Mascot(
              MascotPose.forError(insightProvider.error),
              motion: offline ? MascotMotion.shrug : MascotMotion.oops,
              size: mascotSizeFor(context, 200),
            ),
          ),
        ),
        const SizedBox(height: 16),
        Center(
          child: Text(
            offline ? localizations.mascotOffline : localizations.failedToLoadInsights,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, height: 1.4),
            textAlign: TextAlign.center,
          ),
        ),
        const SizedBox(height: 8),
        Center(
          child: Text(
            message,
            style: TextStyle(fontSize: 14, color: scheme.onSurfaceVariant),
            textAlign: TextAlign.center,
          ),
        ),
        if (details != null) ...[
          const SizedBox(height: 8),
          Center(
            child: Text(
              '${localizations.errorDetailsLabel}: $details',
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant.withValues(alpha: 0.8)),
              textAlign: TextAlign.center,
              maxLines: 3,
              overflow: TextOverflow.ellipsis,
            ),
          ),
        ],
        const SizedBox(height: 20),
        Center(
          child: FilledButton.icon(
            onPressed: _fetchInsights,
            icon: const Icon(Icons.refresh_rounded),
            label: Text(localizations.tryAgain),
          ),
        ),
      ],
    );
  }

  Widget _buildEmpty(InsightProvider insightProvider, AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 130),
      children: [
        ..._healthScoreAboveSwitch(scheme),
        _periodToggle(insightProvider),
        SizedBox(height: _spaceAbove),
        StaysAlive(
          key: const ValueKey('no-insights-yet'),
          child: Center(
            child: Mascot(
              MascotPose.ideaHappy,
              motion: MascotMotion.idea,
              size: mascotSizeFor(context, 200),
            ),
          ),
        ),
        const SizedBox(height: 16),
        Text(
          localizations.mascotNoInsightsTitle,
          style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, height: 1.4),
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: 8),
        Text(
          localizations.mascotNoInsightsBody,
          style: TextStyle(fontSize: 14, height: 1.5, color: scheme.onSurfaceVariant),
          textAlign: TextAlign.center,
        ),
      ],
    );
  }

  // ── Locked (not in the plan) ─────────────────────────────────────

  // The health score is computed locally from the user's own budget and
  // transaction data (see _computeHealthScore) — it isn't an AI feature,
  // so it's shown for real even when the insights are locked rather than faked or
  // blurred. Only the AI-generated report sections below it are locked,
  // shown as a plain list of what's included rather than a wall of raw
  // report text run through a blur filter (which used to leak markdown
  // syntax like `##`/`---` as literal characters since it wasn't rendered
  // through MarkdownBody).
  Widget _buildLockedBody(InsightProvider insightProvider) {
    final scheme = Theme.of(context).colorScheme;
    final localizations = AppLocalizations.of(context);

    final lockedSections = <(String, String, String)>[
      ('📊', localizations.sectionLastWeekSummary, localizations.previewLastWeekSummary),
      ('📈', localizations.sectionWeekComparison, localizations.previewWeekComparison),
      ('💰', localizations.sectionSpendingAnalysis, localizations.previewSpendingAnalysis),
      ('📊', localizations.sectionBudgetPerformance, localizations.previewBudgetPerformance),
      ('🎯', localizations.sectionGoalsProgress, localizations.previewGoalsProgress),
      ('✨', localizations.sectionWinsAchievements, localizations.previewWinsAchievements),
      ('⚠️', localizations.sectionAreasAttention, localizations.previewAreasAttention),
      ('💡', localizations.sectionRecommendations, localizations.previewRecommendations),
      ('🎯', localizations.sectionWeeklyChallenge, localizations.previewWeeklyChallenge),
    ];

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 130),
      physics: const AlwaysScrollableScrollPhysics(),
      children: [
        ..._healthScoreAboveSwitch(scheme),
        // Keeps the other insight type one tap away (Free has the monthly one).
        _periodToggle(insightProvider),
        const SizedBox(height: 12),
        Card(
          clipBehavior: Clip.antiAlias,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 18, 18, 10),
                child: Row(
                  children: [
                    Icon(Icons.auto_awesome_rounded, size: 18, color: scheme.tertiary),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        localizations.whatYoullGetTitle,
                        style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: scheme.tertiary),
                      ),
                    ),
                  ],
                ),
              ),
              for (var i = 0; i < lockedSections.length; i++) ...[
                if (i > 0) Divider(height: 1, indent: 18, endIndent: 18, color: scheme.outlineVariant),
                _lockedSectionRow(lockedSections[i].$1, lockedSections[i].$2, lockedSections[i].$3, scheme),
              ],
            ],
          ),
        ),
        const SizedBox(height: 14),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(18),
            child: Column(
              children: [
                Text(
                  localizations.weeklyInsightsWithPlans,
                  style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600, height: 1.5),
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: 16),
                FilledButton.icon(
                  onPressed: () => Navigator.pushNamed(context, '/subscription'),
                  icon: const Icon(Icons.arrow_forward_rounded, size: 20),
                  label: Text(localizations.tryTrialFree(
                      (AppControlProvider.maybeOf(context)?.config ?? AppConfig.open).trialDays)),
                ),
                const SizedBox(height: 10),
                Text(
                  localizations.noCardRequiredCancelAnyTime,
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _lockedSectionRow(String emoji, String title, String subtitle, ColorScheme scheme) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(emoji, style: const TextStyle(fontSize: 16)),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: scheme.onSurface),
                ),
                const SizedBox(height: 6),
                // Not real data — a longer generic description of what the
                // section contains, blurred and wrapped over a few lines so
                // it reads as "there's real substance here", not just a
                // one-line label with a lock next to it.
                ImageFiltered(
                  imageFilter: ImageFilter.blur(sigmaX: 3.2, sigmaY: 3.2),
                  child: Text(
                    subtitle,
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant, height: 1.5),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          Padding(
            padding: const EdgeInsets.only(top: 2),
            child: Icon(Icons.lock_rounded, size: 16, color: scheme.onSurfaceVariant),
          ),
        ],
      ),
    );
  }

  // Safety net: `content` should already have the leading ```json summary
  // block stripped server-side (see insights_service.py's
  // _extract_insight_summary), but if that ever fails for a given
  // response — malformed JSON, a truncated generation, model drift — the
  // raw fenced block would otherwise render as one giant unbroken code
  // block covering the whole rest of the report (flutter_markdown treats
  // everything after an unclosed/unexpected fence as code), which is a
  // much worse failure than just not having the block stripped. This
  // mirrors the backend's own extraction (bounded search for the opening
  // fence, plain string search for the closing one) so the client can
  // recover on its own rather than depending on every future backend
  // response getting the stripping right.
  String _stripLeadingSummaryBlock(String content) {
    final windowEnd = content.length < 500 ? content.length : 500;
    final openMatch = RegExp(r'```(?:json)?\s*\n?', caseSensitive: false)
        .firstMatch(content.substring(0, windowEnd));
    if (openMatch == null) return content;

    final rest = content.substring(openMatch.end);
    final closeIdx = rest.indexOf('```');
    if (closeIdx == -1) return content;

    final remainder = rest.substring(closeIdx + 3).replaceFirst(RegExp(r'^\s*-{3,}\s*\n'), '');
    return remainder.trim();
  }

}
