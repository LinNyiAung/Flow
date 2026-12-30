import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/amount_typing.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/entry_rows.dart';
import 'package:frontend/widgets/note_dialog.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';

/// Divides a stored entry over several categories: 2 to 10 parts that add up to
/// it exactly, each an entry of its own afterwards. Pops true when it was saved,
/// [EditTransactionScreen.changedResult] when the entry changed meanwhile, and
/// [maybeStoredResult] when it was left after a try that may have been stored.
class SplitEntryScreen extends StatefulWidget {
  const SplitEntryScreen({
    super.key,
    required this.transactionId,
    required this.start,
    required this.total,
    required this.book,
  });

  static const int minParts = 2;
  static const int maxParts = 10;

  static const Key addPartKey = ValueKey('split-add-part');
  static const Key takeRestKey = ValueKey('split-take-rest');
  static const Key messageKey = ValueKey('split-message');
  static const Key pinnedKey = ValueKey('split-pinned');

  /// The stored entry to split.
  final String transactionId;

  /// What the parts start from; its category and note are the first part's.
  final EntryStart start;

  /// The amount to divide, in hundredths.
  final int total;

  final BookMode book;

  @override
  State<SplitEntryScreen> createState() => _SplitEntryScreenState();
}

/// The height of "Make this part ..." above the keypad.
const double _takeHeight = 44;

class _SplitEntryScreenState extends State<SplitEntryScreen> with SaveGuard, EntryRowsForm {
  EntryStart get _start => widget.start;
  Currency get _currency => _start.currency;

  @override
  TransactionType get rowsType => _start.type;

  /// An older kyat entry can have cents; its parts could not add up without.
  bool get _allowsHundredths => widget.total % smallestUnit(_currency) != 0;

  int get _decimals => _allowsHundredths ? 2 : _currency.decimals;

  /// What is not divided yet; below zero: the parts are too much.
  int get _left => widget.total - rowsTotal;

  /// The part that the keypad types into.
  late EntryRow _chosen;

  /// The parts that a Save found something missing in: that is marked until it
  /// is filled in.
  final Set<EntryRow> _marked = {};

  /// A Save found that something is wrong, and says what until it is not.
  bool _pointsOut = false;

  /// What a try to save, or to read the categories, answered.
  ({String text, bool retry})? _failed;

  /// The parts scroll and the keypad stays (not so in the smallest cases).
  bool _dockStays = true;

  /// The message above the keypad, to scroll to it.
  final GlobalKey _messagePlace = GlobalKey();

  @override
  void initState() {
    super.initState();
    _chosen = EntryRow(category: _start.category, note: _start.note);
    addRow(_chosen);
    addRow(EntryRow());
    loadCategories();
  }

  /// What is filled in is not marked again, and what a Save found wrong is not
  /// said again once nothing is.
  @override
  void rowsChanged() => setState(() {
        _failed = null;
        _marked.removeWhere(isComplete);
        if (_canSend) _pointsOut = false;
      });

  @override
  void categoriesFailed() {
    setState(() => _failed = (text: AppLocalizations.of(context).genericErrorOccurred, retry: false));
    _showMessage();
  }

  /// Scrolls as little as it takes to see what [place] gives, after the next
  /// frame.
  void _bringIntoSight(BuildContext? Function() place) {
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      // The end first: of what is higher than the room, its start stays.
      for (final policy in [ScrollPositionAlignmentPolicy.keepVisibleAtEnd, ScrollPositionAlignmentPolicy.keepVisibleAtStart]) {
        final what = mounted ? place() : null;
        if (what == null || !what.mounted) return;
        await Scrollable.ensureVisible(what, alignmentPolicy: policy, duration: const Duration(milliseconds: 200));
      }
    });
  }

  /// The whole part where there is room for it, else its amount.
  void _scrollTo(EntryRow row) => _bringIntoSight(() {
        final card = row.key.currentContext;
        if (card == null || !card.mounted) return null;
        final room = Scrollable.maybeOf(card)?.position.viewportDimension ?? 0;
        return (card.size?.height ?? 0) <= room ? card : row.amountPlace.currentContext;
      });

  /// After a message came up: it takes room from the parts, so the chosen
  /// amount is brought back; where everything scrolls, the message itself can
  /// be out of sight.
  void _showMessage() {
    if (_dockStays) {
      _scrollTo(_chosen);
    } else {
      _bringIntoSight(() => _messagePlace.currentContext);
    }
  }

  void _choose(EntryRow row) {
    setState(() => _chosen = row);
    _scrollTo(row);
  }

  void _type(String key) {
    if (isSaving) return;
    final typed = typeAmount(_chosen.amount, key, decimals: _decimals);
    if (typed == _chosen.amount) return;
    _chosen.amount = typed;
    rowsChanged();
    // Where everything scrolls, this would move the keys from under the finger.
    if (_dockStays) _scrollTo(_chosen);
  }

  void _addPart() {
    final row = EntryRow();
    addRow(row);
    _chosen = row;
    rowsChanged();
    _scrollTo(row);
  }

  void _removePart(EntryRow row) {
    final at = rows.indexOf(row);
    removeRow(row);
    _marked.remove(row);
    if (identical(row, _chosen)) _choose(rows[math.min(at, rows.length - 1)]);
  }

  Future<void> _editCategory(EntryRow row) async {
    setState(() {
      _chosen = row;
      // That the list could not be read: it is tried again now.
      if (_failed?.retry == false) _failed = null;
    });
    await pickCategory(row);
  }

  Future<void> _editNote(EntryRow row) async {
    setState(() => _chosen = row);
    final note = await showNoteDialog(context, row.note);
    if (note == null || !mounted || !rows.contains(row)) return;
    row.note = note;
    rowsChanged();
  }

  void _save() => guardSave(_checkAndSave);

  /// Whether the parts can be sent: all divided, over at least two of them,
  /// each with an amount and a category. An empty part is none. Save is solid
  /// then.
  bool get _canSend => _left == 0 && usedRows.length >= SplitEntryScreen.minParts && usedRows.every(isComplete);

  /// Why the parts can't be sent; null when they can.
  String? _problem(AppLocalizations l) {
    if (_canSend) return null;
    if (!usedRows.every(isComplete)) return l.rowsToFix;
    final left = _left;
    if (left == 0) return l.splitNeedsTwo;
    return left > 0 ? l.splitLeft(rowMoney(left, _currency)) : l.splitOver(rowMoney(-left, _currency));
  }

  /// Marks what is missing, and goes to the first part that lacks something.
  void _pointOut() {
    // A part with nothing in it is left out, unless one more is needed.
    final needed = _left != 0 || usedRows.length < SplitEntryScreen.minParts;
    final lacking = [for (final row in rows) if ((row.isUsed || needed) && !isComplete(row)) row];
    setState(() {
      _pointsOut = true;
      _marked
        ..clear()
        ..addAll(lacking);
      if (lacking.isNotEmpty) _chosen = lacking.first;
    });
    _showMessage();
  }

  Future<void> _checkAndSave() async {
    final l = AppLocalizations.of(context);
    setState(() => _failed = null);
    if (!_canSend) return _pointOut();
    final parts = usedRows.toList();

    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final provider = Provider.of<TransactionProvider>(context, listen: false);
    final messenger = ScaffoldMessenger.of(context);
    final typed = asTyped();
    final saved = await provider.splitTransaction(
      widget.transactionId,
      [
        for (final part in parts)
          (amount: amountOf(part).hundredths! / 100, categoryId: part.category!.id, description: _noteOf(part)),
      ],
      context: context,
      bookOverride: widget.book,
      saveKey: saveKey,
    );
    if (!mounted) return;

    if (saved) {
      accounts?.load(); // the balances moved
      messenger.showSnackBar(
        SnackBar(content: Text(l.savedTransactions(parts.length))),
      );
      closeForm(true);
    } else if (provider.writeErrorCode == ApiService.alreadySavedCode) {
      accounts?.load();
      if (tries.wereAll(typed)) return closeAlreadySaved(true);
      // An earlier try with this key was stored with other things in it. The
      // parts on the page are not, and stay.
      await stayUnsaved(l.splitAlreadyDone);
    } else if (provider.writeErrorCode == EditTransactionScreen.changedResult) {
      // Changed meanwhile: the parts are not of this entry any more.
      accounts?.load();
      messenger.showSnackBar(SnackBar(content: Text(provider.writeError ?? l.genericErrorOccurred)));
      closeForm(EditTransactionScreen.changedResult);
    } else {
      if (provider.writeOutcomeUnknown) {
        tries.unanswered(typed);
        noteMaybeStored();
      }
      setState(() => _failed = (text: provider.writeError ?? l.genericErrorOccurred, retry: true));
      _showMessage();
    }
  }

  String? _noteOf(EntryRow part) => part.note.trim().isEmpty ? null : part.note.trim();

  /// What is said above the keypad: what a save answered, else what a Save
  /// found wrong.
  ({String text, bool retry})? _message(AppLocalizations l) {
    if (_failed case final failed?) return failed;
    final problem = _pointsOut ? _problem(l) : null;
    return problem == null ? null : (text: problem, retry: false);
  }

  /// Gives the chosen part what the others leave.
  Widget? _takeRest(AppLocalizations l) {
    final left = _left;
    final rest = left + (amountOf(_chosen).hundredths ?? 0);
    if (left == 0 || rest <= 0) return null;
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      button: true,
      child: Material(
        key: SplitEntryScreen.takeRestKey,
        color: scheme.secondaryContainer,
        borderRadius: BorderRadius.circular(14),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: () {
            _chosen.amount = formatStoredAmount(rest / 100, _currency);
            rowsChanged();
          },
          child: SizedBox(
            height: _takeHeight,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  l.splitTakeRest(rowMoney(rest, _currency)),
                  maxLines: 1,
                  style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.onSecondaryContainer),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    return FormGuard(
      saving: isSaving,
      hasChanges: rows.length > SplitEntryScreen.minParts || rows.any((row) => row.hasChanges),
      leaveResult: leaveResult,
      child: LayoutBuilder(builder: (context, constraints) => _page(context, l, constraints)),
    );
  }

  Widget _page(BuildContext context, AppLocalizations l, BoxConstraints constraints) {
    final insets = MediaQuery.paddingOf(context);
    final height = constraints.maxHeight - insets.vertical;
    final width = constraints.maxWidth - insets.horizontal;
    // What is left for the parts. "Make this part" counts also while it is not
    // there, and the message never does: it takes of this room, so that nothing
    // on the page moves to another place when it comes.
    double room(EntrySizes sizes) =>
        height - sizes.bar - sizes.dockHeight(context, width, null) - _takeHeight - sizes.dockGap;
    // The total and two parts, or else the smallest.
    final sizes = [EntrySizes.full, EntrySizes.middle]
        .firstWhere((sizes) => room(sizes) >= 340, orElse: () => EntrySizes.small);
    // The width in a card: the page's margins, its padding and outline.
    final part = EntryRowCard.height(context, width - 48);
    final amount = EntryRowCard.amountRoom(context);
    // Less than a whole part, or than an amount under a message: then
    // everything scrolls.
    _dockStays = room(sizes) >= math.max(part, amount + sizes.dockGap + 44);

    final message = _message(l);
    final take = _takeRest(l);
    final dock = EntryDock(
      sizes: sizes,
      above: message == null && take == null
          ? null
          : Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (message != null)
                  _Message(
                    key: _messagePlace,
                    text: message.text,
                    onRetry: message.retry ? _save : null,
                    maxHeight: math.max(
                      44,
                      _dockStays
                          ? room(sizes) - amount - sizes.dockGap
                          // Under the pinned amount.
                          : height - sizes.bar - _pinnedHeight(context) - 24,
                    ),
                  ),
                if (message != null && take != null) SizedBox(height: sizes.dockGap),
                if (take != null) take,
              ],
            ),
      decimals: _decimals,
      onKey: _type,
      saveLabel: l.save,
      saveReady: _canSend,
      saving: showsSpinner,
      onSave: _save,
    );
    final parts = Padding(padding: const EdgeInsets.fromLTRB(16, 4, 16, 12), child: _parts(context, l));

    return Scaffold(
      appBar: AppBar(
        toolbarHeight: sizes.bar,
        leading: IconButton(
          tooltip: l.goBack,
          icon: const Icon(Icons.arrow_back_rounded),
          onPressed: () => Navigator.maybePop(context),
        ),
        titleSpacing: 0,
        title: AppBarTitle(l.splitTitle, style: const TextStyle(fontSize: 18)),
      ),
      // The note has its own panel, which handles the keyboard.
      resizeToAvoidBottomInset: false,
      body: AmountKeyboard(
        decimals: _decimals,
        onKey: isSaving ? null : _type,
        onEnter: isSaving ? null : _save,
        child: SafeArea(
          bottom: false,
          // Not lazy lists: what lacks something is scrolled to.
          child: _dockStays
              ? Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [Expanded(child: SingleChildScrollView(child: parts)), dock],
                )
              // Landscape, or very large text: everything scrolls, under the
              // amount that is typed.
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    _pinned(context, l),
                    Expanded(
                      child: SingleChildScrollView(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [parts, dock]),
                      ),
                    ),
                  ],
                ),
        ),
      ),
    );
  }

  double _pinnedHeight(BuildContext context) =>
      MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.3).scale(20) * 1.6 + 8;

  /// The chosen part and its amount, which stay while everything scrolls.
  Widget _pinned(BuildContext context, AppLocalizations l) {
    final scheme = Theme.of(context).colorScheme;
    final scaler = MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.3);
    // The part says it to a screen reader.
    return ExcludeSemantics(
      child: Container(
        key: SplitEntryScreen.pinnedKey,
        height: _pinnedHeight(context),
        color: Theme.of(context).scaffoldBackgroundColor,
        padding: const EdgeInsets.symmetric(horizontal: 20),
        child: Row(
          children: [
            Expanded(
              child: Text(
                l.splitPart(rows.indexOf(_chosen) + 1),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                textScaler: scaler,
                style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant),
              ),
            ),
            const SizedBox(width: 12),
            Flexible(
              flex: 2,
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  '${_currency.symbol}${shownAmount(_chosen.amount)}',
                  maxLines: 1,
                  textScaler: scaler,
                  style: AppTheme.money(20, weight: FontWeight.w800, color: scheme.onSurface),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _parts(BuildContext context, AppLocalizations l) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _summary(context, l),
          for (final (i, row) in rows.indexed)
            Padding(
              key: ObjectKey(row),
              padding: const EdgeInsets.only(bottom: 8),
              child: EntryRowCard(
                key: row.key,
                row: row,
                index: i,
                name: l.splitPart(i + 1),
                currency: _currency,
                chosen: identical(row, _chosen),
                loadingCategories: loadingCategories,
                amountProblem: _marked.contains(row) ? amountOf(row).problem : null,
                categoryProblem: _marked.contains(row) && row.category == null,
                onChoose: () => _choose(row),
                onPickCategory: () => _editCategory(row),
                onNote: () => _editNote(row),
                onRemove: rows.length > SplitEntryScreen.minParts ? () => _removePart(row) : null,
              ),
            ),
          if (rows.length < SplitEntryScreen.maxParts) _AddPartButton(label: l.splitAddPart, onTap: _addPart),
        ],
      );

  /// The total, what is left of it, and a bar with a colour for every part.
  Widget _summary(BuildContext context, AppLocalizations l) {
    final scheme = Theme.of(context).colorScheme;
    final left = _left;
    final total = rowMoney(widget.total, _currency);
    final bars = AppTheme.partBarsFor(context);
    final filled = [
      for (final (i, row) in rows.indexed)
        if (amountOf(row).hundredths case final amount?) (amount, bars[i % bars.length]),
    ];
    return Padding(
      padding: const EdgeInsets.fromLTRB(4, 0, 4, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 12,
            children: [
              FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  total,
                  semanticsLabel: l.splitTotal(total),
                  textScaler: MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.3),
                  style: AppTheme.money(32, weight: FontWeight.w800, color: scheme.onSurface),
                ),
              ),
              Semantics(
                liveRegion: true,
                child: Text(
                  left == 0
                      ? l.splitDone
                      : left > 0
                          ? l.splitLeft(rowMoney(left, _currency))
                          : l.splitOver(rowMoney(-left, _currency)),
                  style: TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                    color: left < 0
                        ? scheme.error
                        : left == 0
                            ? AppTheme.accentFor(context)
                            : scheme.onSurfaceVariant,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          ExcludeSemantics(
            child: ClipRRect(
              borderRadius: BorderRadius.circular(4),
              child: Container(
                height: 8,
                color: AppTheme.trackFor(context),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (final (i, (amount, color)) in filled.indexed) ...[
                      if (i > 0) const SizedBox(width: 2),
                      Expanded(flex: amount, child: ColoredBox(color: color)),
                    ],
                    if (left > 0) Spacer(flex: left),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// A button with a broken outline: a part that is not there yet.
class _AddPartButton extends StatelessWidget {
  const _AddPartButton({required this.label, required this.onTap});

  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Semantics(
        button: true,
        child: CustomPaint(
          foregroundPainter: _DashedOutline(AppTheme.hintFor(context)),
          child: Material(
            color: Colors.transparent,
            borderRadius: BorderRadius.circular(16),
            clipBehavior: Clip.antiAlias,
            child: InkWell(
              key: SplitEntryScreen.addPartKey,
              onTap: onTap,
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 52),
                child: Center(
                  heightFactor: 1,
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                    child: Text(
                      label,
                      textAlign: TextAlign.center,
                      style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppTheme.accentFor(context)),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      );
}

class _DashedOutline extends CustomPainter {
  const _DashedOutline(this.color);

  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1;
    final outline = Path()
      ..addRRect(RRect.fromRectAndRadius((Offset.zero & size).deflate(0.5), const Radius.circular(16)));
    for (final line in outline.computeMetrics()) {
      for (var from = 0.0; from < line.length; from += 8) {
        canvas.drawPath(line.extractPath(from, from + 4), paint);
      }
    }
  }

  @override
  bool shouldRepaint(_DashedOutline old) => old.color != color;
}

/// What is wrong, above the keypad. A long one scrolls in [maxHeight]; "Try
/// Again" beside it is always in sight.
class _Message extends StatefulWidget {
  const _Message({super.key, required this.text, required this.onRetry, required this.maxHeight});

  final String text;
  final VoidCallback? onRetry;
  final double maxHeight;

  @override
  State<_Message> createState() => _MessageState();
}

class _MessageState extends State<_Message> {
  final _scroll = ScrollController();

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final ink = scheme.onErrorContainer;
    final style = TextStyle(fontSize: 14, height: 1.43, fontWeight: FontWeight.w600, color: ink);
    final icon = Icon(Icons.error_outline_rounded, size: 20, color: ink);
    final text = Scrollbar(
      controller: _scroll,
      child: SingleChildScrollView(
        controller: _scroll,
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Text(widget.text, style: style),
      ),
    );
    final again = widget.onRetry == null
        ? null
        : Semantics(
            button: true,
            child: InkWell(
              onTap: widget.onRetry,
              child: ConstrainedBox(
                constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 10),
                  child: Center(
                    widthFactor: 1,
                    heightFactor: 1,
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        l.tryAgain,
                        maxLines: 1,
                        textScaler: MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.3),
                        style: style.copyWith(fontWeight: FontWeight.w800),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          );
    return Semantics(
      container: true,
      liveRegion: true,
      child: ConstrainedBox(
        constraints: BoxConstraints(minHeight: 44, maxHeight: widget.maxHeight),
        child: Material(
          key: SplitEntryScreen.messageKey,
          color: scheme.errorContainer,
          borderRadius: BorderRadius.circular(14),
          clipBehavior: Clip.antiAlias,
          child: LayoutBuilder(
            builder: (context, constraints) {
              // "Try Again" goes under the text where beside it would leave
              // the text a narrow column, and there is height for both.
              final under = again != null &&
                  widget.maxHeight >= 120 &&
                  (constraints.maxWidth < 340 || MediaQuery.textScalerOf(context).scale(14) > 17);
              final line = Row(
                children: [
                  const SizedBox(width: 12),
                  icon,
                  const SizedBox(width: 8),
                  Expanded(child: text),
                  if (again == null || under)
                    const SizedBox(width: 12)
                  else
                    ConstrainedBox(
                      constraints: BoxConstraints(maxWidth: constraints.maxWidth * 0.36),
                      child: again,
                    ),
                ],
              );
              return under
                  ? Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.end,
                      children: [Flexible(child: line), again],
                    )
                  : line;
            },
          ),
        ),
      ),
    );
  }
}
