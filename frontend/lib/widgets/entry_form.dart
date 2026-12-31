import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/amount_typing.dart';
import 'package:frontend/utils/category_icons.dart';
import 'package:frontend/utils/category_names.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/line_breaks.dart';
import 'package:frontend/utils/usual_categories.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/entry_form_parts.dart';

const _cardShadow = [BoxShadow(color: Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))];

double _scaled(BuildContext context, double size) => MediaQuery.textScalerOf(context).scale(size);

bool _inMyanmar(BuildContext context) => AppLocalizations.of(context).locale.languageCode == 'my';

/// How large the parts of an entry form are: the largest that the height has
/// room for (see [EntryFormPage]).
class EntrySizes {
  const EntrySizes._({
    required this.bar,
    required this.toggle,
    required this.toggleGap,
    required this.label,
    required this.tile,
    required this.tileFont,
    required this.cell,
    required this.cardGap,
    required this.dock,
    required this.dockGap,
    required this.key,
    required this.keyGap,
    required this.save,
    required this.amountFont,
  });

  final double bar;
  final double toggle;
  final double toggleGap;

  /// The line above the tiles; 0: there is none.
  final double label;
  final double tile;
  final double tileFont;
  final double cell;
  final double cardGap;
  final EdgeInsets dock;
  final double dockGap;
  final double key;
  final double keyGap;
  final double save;
  final double amountFont;

  static const full = EntrySizes._(
    bar: 56, toggle: 44, toggleGap: 0, label: 24, tile: 76, tileFont: 12, cell: 54, cardGap: 12, //
    dock: EdgeInsets.fromLTRB(12, 12, 12, 16), dockGap: 12, key: 48, keyGap: 8, save: 52, amountFont: 54,
  );

  /// [full] with the family's chip or a line above the keypad.
  static const fuller = EntrySizes._(
    bar: 56, toggle: 44, toggleGap: 0, label: 24, tile: 70, tileFont: 12, cell: 54, cardGap: 12, //
    dock: EdgeInsets.fromLTRB(12, 12, 12, 16), dockGap: 12, key: 48, keyGap: 8, save: 52, amountFont: 44,
  );

  /// Most Android phones: about 720 to 750 without the system bars.
  static const middle = EntrySizes._(
    bar: 52, toggle: 40, toggleGap: 0, label: 22, tile: 68, tileFont: 12, cell: 50, cardGap: 10, //
    dock: EdgeInsets.fromLTRB(12, 10, 12, 12), dockGap: 10, key: 46, keyGap: 6, save: 50, amountFont: 44,
  );

  static const small = EntrySizes._(
    bar: 48, toggle: 36, toggleGap: 4, label: 0, tile: 64, tileFont: 11, cell: 46, cardGap: 8, //
    dock: EdgeInsets.fromLTRB(12, 8, 12, 8), dockGap: 8, key: 42, keyGap: 6, save: 48, amountFont: 36,
  );

  double get keypad => 4 * key + 3 * keyGap;

  // Large text needs more than the drawn heights.

  double labelHeight(BuildContext context) =>
      label == 0 ? 0 : math.max(label, _scaled(context, 13) * (_inMyanmar(context) ? 1.6 : 1.3) + 6);

  double tileHeight(BuildContext context) =>
      math.max(tile, _Tile.lowIcon + _Tile.lowGap + 2 * _tileLineHeight(context, tileFont) + _Tile.edges);

  double cellHeight(BuildContext context) =>
      math.max(cell, _cellLabelHeight(context) + _scaled(context, 14) * 1.43 + 6);

  double dockHeight(BuildContext context, double width, EntryNotice? notice) =>
      dock.vertical + (notice == null ? 0 : notice.height(context, width - dock.horizontal) + dockGap) +
      keypad + dockGap + save;
}

double _cellLabelHeight(BuildContext context) => _scaled(context, 11) * (_inMyanmar(context) ? 1.6 : 1.36);

double _tileLine(BuildContext context) => _inMyanmar(context) ? 1.5 : 1.25;

double _tileLineHeight(BuildContext context, double font) => (_scaled(context, font) * _tileLine(context)).ceilToDouble();

/// Large text: fewer tiles beside each other, and one detail on a line.
bool _hasLargeText(BuildContext context) => _scaled(context, 12) > 18;

/// The page of an entry form: title bar, type, book chip, amount, category
/// tiles, details, and at the bottom, always in sight, the keypad and Save.
///
/// It takes the largest [EntrySizes] that fit the height, with two rows of
/// tiles where there is room, else one. With still less height what is between
/// the amount and the keypad scrolls, and in the smallest cases everything.
class EntryFormPage extends StatelessWidget {
  const EntryFormPage({
    super.key,
    required this.leading,
    required this.title,
    this.actions = const [],
    required this.type,
    required this.onType,
    this.bookChip,
    required this.currency,
    required this.amountText,
    required this.onCurrency,
    this.amountError,
    this.categoryError,
    required this.usual,
    required this.chosen,
    this.loadingCategories = false,
    this.tilesKey,
    required this.onCategory,
    required this.onMore,
    this.oneTileRow = false,
    this.fuller = false,
    required this.details,
    this.notice,
    required this.onKey,
    this.side,
    required this.saveLabel,
    required this.saveReady,
    required this.saving,
    required this.onSave,
  })  : footer = null,
        _locked = false;

  /// An entry that can only be looked at: no switch, no tiles, no keypad.
  const EntryFormPage.locked({
    super.key,
    required this.leading,
    required this.title,
    this.actions = const [],
    required this.type,
    required this.currency,
    required this.amountText,
    required this.details,
    this.notice,
    this.footer,
  })  : onType = null,
        bookChip = null,
        onCurrency = null,
        amountError = null,
        categoryError = null,
        usual = const [],
        chosen = null,
        loadingCategories = false,
        tilesKey = null,
        onCategory = null,
        onMore = null,
        oneTileRow = false,
        fuller = false,
        onKey = null,
        side = null,
        saveLabel = '',
        saveReady = false,
        saving = false,
        onSave = null,
        _locked = true;

  static const Key currencyKey = ValueKey('entry-currency');
  static const Key saveKey = ValueKey('entry-save');
  static const Key moreKey = ValueKey('category-more');
  static Key tileKey(CategoryPick pick) => ValueKey('category-tile-${pick.id ?? pick.sub}');

  final Widget leading;
  final String title;
  final List<Widget> actions;

  final TransactionType type;
  final ValueChanged<TransactionType>? onType;

  /// Which book the entry goes to (members of a family).
  final Widget? bookChip;

  final Currency currency;

  /// The amount as it was typed; empty: none yet.
  final String amountText;
  final VoidCallback? onCurrency;

  /// What is missing, beside where it is missing.
  final String? amountError;
  final String? categoryError;

  /// The categories offered as tiles; the chosen one shows also when it is not
  /// among them. Without any only "More" is there.
  final List<CategoryPick> usual;
  final CategoryPick? chosen;
  final bool loadingCategories;

  /// On the tiles, for a page that scrolls to them.
  final GlobalKey? tilesKey;

  /// Null: none can be picked now.
  final ValueChanged<CategoryPick>? onCategory;
  final VoidCallback? onMore;

  /// The details have a third line (family book), so one row of tiles.
  final bool oneTileRow;

  /// Something more than usual is on the page: the parts are a bit smaller.
  final bool fuller;

  /// The lines of the details card, each of one or two [EntryCell]s.
  final List<List<Widget>> details;

  /// The one line above the keypad.
  final EntryNotice? notice;

  final ValueChanged<String>? onKey;

  /// The button beside Save.
  final EntrySideButton? side;
  final String saveLabel;

  /// Nothing is missing: Save is solid. It can be tapped before that too, and
  /// says then what is.
  final bool saveReady;
  final bool saving;
  final VoidCallback? onSave;

  /// Under the details of an entry that can't be changed: who added it, why.
  final Widget? footer;
  final bool _locked;

  @override
  Widget build(BuildContext context) => _SaveTaps(builder: _page);

  Widget _page(BuildContext context, ValueNotifier<int> taps) => LayoutBuilder(
        builder: (context, constraints) {
          final insets = MediaQuery.paddingOf(context);
          final height = constraints.maxHeight - insets.vertical;
          final width = constraints.maxWidth - insets.horizontal;
          final (sizes, rows, fits) = _locked ? (EntrySizes.full, 0, true) : _sizesFor(context, width, height);
          final (body, dock) =
              _locked ? (_lockedBody(context, sizes, width), null) : _body(context, width, height, sizes, rows, fits, taps);
          final page = Scaffold(
            appBar: AppBar(
              toolbarHeight: sizes.bar,
              leading: leading,
              titleSpacing: 0,
              // Dropped when the actions leave no room for a legible one.
              title: LayoutBuilder(
                builder: (context, bar) => bar.maxWidth < AppBarTitle.minWidth
                    ? const SizedBox.shrink()
                    : AppBarTitle(title, style: const TextStyle(fontSize: 18)),
              ),
              actions: [...actions, const SizedBox(width: 12)],
            ),
            // The note and the conversion have their own panels, which handle
            // the keyboard; this page stays as it is under them.
            resizeToAvoidBottomInset: false,
            body: body,
            // Here and not under the body, so that a message at the bottom of
            // the page comes above it and does not cover Save.
            bottomNavigationBar: dock == null ? null : SafeArea(top: false, bottom: false, child: dock),
          );
          if (_locked) return page;
          return AmountKeyboard(
            decimals: currency.decimals,
            onKey: saving ? null : onKey,
            onEnter: saving ? null : () => _tap(onSave!, taps),
            child: page,
          );
        },
      );

  /// Does what a button of the panel does, and counts it: the page may have
  /// something to say about it that is out of sight.
  void _tap(VoidCallback action, ValueNotifier<int> taps) {
    action();
    taps.value++;
  }

  double _chipHeight(BuildContext context) => bookChip == null ? 0 : 8 + math.max(44, _scaled(context, 13) * 1.6 + 12);

  double _cardWidth(double width) => width - 32;

  /// The lines of the details card on a page of [width], and their heights. A
  /// cell that shows its whole value ([EntryCell.wraps]) takes a line of its
  /// own where it has no room in half of one; the others close up.
  List<(List<Widget>, double)> _lines(BuildContext context, EntrySizes sizes, double width) {
    final half = _cardWidth(width) / 2;
    final large = _hasLargeText(context);
    bool alone(Widget cell) => large || cell is EntryCell && cell.wraps && !cell._fitsIn(context, half);
    var lines = details;
    if (details.any((line) => line.length > 1 && line.any(alone))) {
      lines = [];
      List<Widget>? open;
      for (final line in details) {
        for (final cell in line) {
          if (alone(cell)) {
            lines.add([cell]);
          } else if (open != null) {
            open.add(cell);
            open = null;
          } else {
            final started = [cell];
            lines.add(started);
            if (line.length > 1) open = started;
          }
        }
      }
    }
    final least = sizes.cellHeight(context);
    return [
      for (final line in lines)
        (
          line,
          [
            least,
            for (final cell in line)
              if (cell is EntryCell && cell.wraps) cell._height(context, _cardWidth(width) / line.length),
          ].reduce(math.max),
        ),
    ];
  }

  /// What the amount needs at least. A message under it takes from its height,
  /// unless large text makes that one tall ([_messageExtra]).
  double _amountHeight(BuildContext context, EntrySizes sizes) =>
      math.max(44, _amountScaler(context).scale(sizes.amountFont) * 1.1) + 4 + _messageExtra(context, sizes);

  double _messageExtra(BuildContext context, EntrySizes sizes) =>
      amountError == null && (sizes.label > 0 || categoryError == null) ? 0 : math.max(0, _messageHeight(context) - 18);

  double _messageHeight(BuildContext context) => _scaled(context, 12) * 1.5;

  double _tilesHeight(BuildContext context, EntrySizes sizes, int rows) =>
      rows * sizes.tileHeight(context) + (rows - 1) * 8;

  double _topHeight(BuildContext context, EntrySizes sizes) => sizes.toggle + sizes.toggleGap + _chipHeight(context);

  double _middleHeight(BuildContext context, EntrySizes sizes, int rows, double width) =>
      sizes.labelHeight(context) +
      _tilesHeight(context, sizes, rows) +
      2 * sizes.cardGap +
      _lines(context, sizes, width).fold(0, (sum, line) => sum + line.$2);

  (EntrySizes, int, bool) _sizesFor(BuildContext context, double width, double height) {
    // Large text: two beside each other, so always two rows of them.
    final large = _hasLargeText(context);
    final all = [fuller ? EntrySizes.fuller : EntrySizes.full, EntrySizes.middle, EntrySizes.small];
    for (final rows in [if (!oneTileRow || large) 2, if (!large) 1]) {
      for (final sizes in all) {
        final needed = sizes.bar +
            _topHeight(context, sizes) +
            _amountHeight(context, sizes) +
            _middleHeight(context, sizes, rows, width) +
            sizes.dockHeight(context, width, notice);
        if (needed <= height) return (sizes, rows, true);
      }
    }
    return (EntrySizes.small, large ? 2 : 1, false);
  }

  /// The page, and the panel at the bottom unless that scrolls with it.
  (Widget, Widget?) _body(
    BuildContext context,
    double width,
    double height,
    EntrySizes sizes,
    int rows,
    bool fits,
    ValueNotifier<int> taps,
  ) {
    final top = [
      Padding(
        padding: EdgeInsets.fromLTRB(16, 0, 16, sizes.toggleGap),
        child: EntryTypeToggle(selected: type, onChanged: onType!, height: sizes.toggle),
      ),
      if (bookChip case final chip?)
        SizedBox(
          height: _chipHeight(context),
          child: Padding(padding: const EdgeInsets.fromLTRB(16, 8, 16, 0), child: Center(child: chip)),
        ),
    ];
    final amount = _amount(context, sizes);
    final middle = [
      if (sizes.label > 0) _categoryLine(context, sizes),
      Padding(
        key: tilesKey,
        padding: const EdgeInsets.symmetric(horizontal: 16),
        child: _tiles(context, sizes, rows),
      ),
      Padding(
        padding: EdgeInsets.symmetric(horizontal: 16, vertical: sizes.cardGap),
        child: _card(context, sizes, width),
      ),
    ];
    EntryDock dock({ScrolledNotice? scrolled}) => EntryDock(
          sizes: sizes,
          notice: notice,
          scrolled: scrolled,
          decimals: currency.decimals,
          onKey: onKey!,
          side: switch (side) {
            EntrySideButton(:final key, :final icon, :final label, :final onTap?) =>
              EntrySideButton(key: key, icon: icon, label: label, onTap: () => _tap(onTap, taps)),
            _ => side,
          },
          saveLabel: saveLabel,
          saveReady: saveReady,
          saving: saving,
          onSave: () => _tap(onSave!, taps),
        );

    if (fits) {
      final body = SafeArea(
        bottom: false,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [...top, Expanded(child: amount), ...middle],
        ),
      );
      return (body, dock());
    }
    final amountHeight = _amountHeight(context, sizes);
    final left = height - sizes.bar - _topHeight(context, sizes) - amountHeight -
        sizes.dockHeight(context, width, notice);
    // Enough to see that there is more, and to reach it.
    if (left >= sizes.tileHeight(context) + 24) {
      final body = SafeArea(
        bottom: false,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ...top,
            SizedBox(height: amountHeight, child: amount),
            Expanded(
              child: SingleChildScrollView(
                child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: middle),
              ),
            ),
          ],
        ),
      );
      return (body, dock());
    }
    // A long message above the keypad: the type and the chip scroll too. In
    // landscape, or with very large text, everything does. The amount, with what
    // is said under it, stays in sight when three rows of keys fit under it.
    final dockStays = left + _topHeight(context, sizes) >= sizes.tileHeight(context);
    final underAmount = height - sizes.bar - amountHeight + _messageExtra(context, sizes);
    final amountStays = dockStays || underAmount >= sizes.keypad - sizes.key - sizes.keyGap;
    final above = amountStays ? amountHeight : 0.0;
    final shownAmount =
        SizedBox(height: amountHeight, child: amountStays ? amount : _amount(context, sizes, bringsMessage: taps));
    final body = SafeArea(
      bottom: false,
      child: CustomScrollView(
        slivers: [
          SliverToBoxAdapter(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                ...top,
                // Else the amount, under them, is not all in sight.
                if (dockStays && left < 0) const _ComesInSight(under: 0, atOnce: true, child: SizedBox.shrink()),
              ],
            ),
          ),
          if (amountStays)
            PinnedHeaderSliver(
              child: ColoredBox(color: Theme.of(context).scaffoldBackgroundColor, child: shownAmount),
            )
          else
            SliverToBoxAdapter(child: shownAmount),
          SliverToBoxAdapter(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                ...middle,
                if (!dockStays) dock(scrolled: (under: above, maxHeight: height - sizes.bar - above - 16)),
              ],
            ),
          ),
        ],
      ),
    );
    return (body, dockStays ? dock() : null);
  }

  Widget _lockedBody(BuildContext context, EntrySizes sizes, double width) => SafeArea(
        child: ListView(
          padding: const EdgeInsets.only(bottom: 24),
          children: [
            SizedBox(height: math.max(120, _amountHeight(context, sizes) + 24), child: _amount(context, sizes)),
            Padding(
              padding: EdgeInsets.symmetric(horizontal: 16, vertical: sizes.cardGap),
              child: _card(context, sizes, width),
            ),
            if (notice case final shown?)
              Padding(padding: const EdgeInsets.fromLTRB(16, 0, 16, 12), child: _NoticeLine(shown)),
            if (footer case final shown?)
              Padding(padding: const EdgeInsets.symmetric(horizontal: 32, vertical: 4), child: shown),
          ],
        ),
      );

  /// Its text grows a little only: it is large already.
  TextScaler _amountScaler(BuildContext context) => MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.3);

  /// [bringsMessage]: a message under it scrolls into sight, again with each tap
  /// on Save.
  Widget _amount(BuildContext context, EntrySizes sizes, {ValueNotifier<int>? bringsMessage}) {
    final scheme = Theme.of(context).colorScheme;
    final shown = shownAmount(amountText);
    final size = shown.length > 12
        ? math.min(28.0, sizes.amountFont)
        : shown.length > 9
            ? math.min(38.0, sizes.amountFont)
            : sizes.amountFont;
    final ink = amountText.isEmpty
        ? scheme.onSurfaceVariant
        : type == TransactionType.inflow
            ? AppTheme.accentFor(context)
            : scheme.error;
    final message = amountError ?? (sizes.label == 0 ? categoryError : null);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Flexible(
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                CurrencyButton(key: currencyKey, currency: currency, onTap: onCurrency),
                const SizedBox(width: 10),
                Flexible(
                  child: Semantics(
                    container: true,
                    liveRegion: true,
                    label: '$shown ${currency.displayCode}',
                    excludeSemantics: true,
                    // A long amount shrinks to the width that there is.
                    child: FittedBox(
                      key: const ValueKey('amount-display'),
                      fit: BoxFit.scaleDown,
                      child: Text(
                        shown,
                        maxLines: 1,
                        softWrap: false,
                        textScaler: _amountScaler(context),
                        style: AppTheme.money(size, weight: FontWeight.w800, color: ink).copyWith(height: 1.1),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
          if (message != null)
            SizedBox(
              height: _messageHeight(context),
              child: bringsMessage == null
                  ? _Message(message)
                  : _ComesInSight(again: bringsMessage, child: _Message(message)),
            ),
        ],
      ),
    );
  }

  Widget _categoryLine(BuildContext context, EntrySizes sizes) {
    final l = AppLocalizations.of(context);
    return SizedBox(
      height: sizes.labelHeight(context),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 0, 20, 6),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Flexible(
              child: Text(
                l.categoryLabel,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  fontSize: 13,
                  height: 1.2,
                  fontWeight: FontWeight.w600,
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                ),
              ),
            ),
            if (categoryError case final message?) ...[
              const SizedBox(width: 12),
              Flexible(flex: 2, child: _Message(message)),
            ],
          ],
        ),
      ),
    );
  }

  Widget _tiles(BuildContext context, EntrySizes sizes, int rows) {
    final columns = _hasLargeText(context) ? 2 : 4;
    final room = rows * columns - 1;
    final shown = shownTiles(loadingCategories ? const [] : usual, chosen, room);
    final tiles = <Widget>[
      if (loadingCategories)
        for (var i = shown.length; i < room; i++)
          DecoratedBox(
            decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(16)),
          ),
      for (final pick in shown)
        _CategoryTile(
          key: tileKey(pick),
          pick: pick,
          selected: pick.isSame(chosen),
          font: sizes.tileFont,
          onTap: onCategory == null ? null : () => onCategory!(pick),
        ),
      _MoreTile(key: moreKey, type: type, font: sizes.tileFont, onTap: onMore!),
    ];
    return Column(
      children: [
        for (var first = 0; first < tiles.length; first += columns) ...[
          if (first > 0) const SizedBox(height: 8),
          SizedBox(
            height: sizes.tileHeight(context),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (var i = first; i < first + columns; i++) ...[
                  if (i > first) const SizedBox(width: 8),
                  Expanded(child: i < tiles.length ? tiles[i] : const SizedBox.shrink()),
                ],
              ],
            ),
          ),
        ],
      ],
    );
  }

  Widget _card(BuildContext context, EntrySizes sizes, double width) {
    final line = BorderSide(color: Theme.of(context).colorScheme.outlineVariant);
    return DecoratedBox(
      decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), boxShadow: _cardShadow),
      child: Material(
        color: Theme.of(context).cardTheme.color,
        borderRadius: BorderRadius.circular(16),
        clipBehavior: Clip.antiAlias,
        child: Column(
          children: [
            for (final (i, (cells, height)) in _lines(context, sizes, width).indexed)
              Container(
                height: height,
                foregroundDecoration: i == 0 ? null : BoxDecoration(border: Border(top: line)),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (final (j, cell) in cells.indexed)
                      Expanded(
                        child: Container(
                          foregroundDecoration: j == 0 ? null : BoxDecoration(border: Border(left: line)),
                          child: cell,
                        ),
                      ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// Counts the taps on Save and on the button beside it.
class _SaveTaps extends StatefulWidget {
  const _SaveTaps({required this.builder});

  final Widget Function(BuildContext context, ValueNotifier<int> taps) builder;

  @override
  State<_SaveTaps> createState() => _SaveTapsState();
}

class _SaveTapsState extends State<_SaveTaps> {
  final _taps = ValueNotifier(0);

  @override
  void dispose() {
    _taps.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.builder(context, _taps);
}

/// Scrolls to [child] when it appears: Save may be tapped far from it.
class _ComesInSight extends StatefulWidget {
  const _ComesInSight({super.key, this.under, this.atOnce = false, this.again, required this.child});

  /// How far below the top it is brought; null: to the middle.
  final double? under;
  final bool atOnce;

  /// Brings it into sight again when this changes.
  final Listenable? again;
  final Widget child;

  @override
  State<_ComesInSight> createState() => _ComesInSightState();
}

class _ComesInSightState extends State<_ComesInSight> {
  @override
  void initState() {
    super.initState();
    widget.again?.addListener(_bring);
    _bring();
  }

  @override
  void dispose() {
    widget.again?.removeListener(_bring);
    super.dispose();
  }

  void _bring() {
    WidgetsBinding.instance.ensureVisualUpdate();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      var alignment = 0.5;
      if (widget.under case final under?) {
        final room = Scrollable.of(context).position.viewportDimension - context.size!.height;
        alignment = room > 0 ? (under / room).clamp(0, 1) : 0;
      }
      Scrollable.ensureVisible(
        context,
        alignment: alignment,
        duration: Duration(milliseconds: widget.atOnce ? 0 : 300),
      );
    });
  }

  @override
  Widget build(BuildContext context) => widget.child;
}

/// The day of an entry in its cell: "Today", "Yesterday", or the date.
String entryDayText(BuildContext context, DateTime date) {
  final now = DateTime.now();
  if (DateUtils.isSameDay(date, now)) return AppLocalizations.of(context).todayLabel;
  if (DateUtils.isSameDay(date, DateTime(now.year, now.month, now.day - 1))) {
    return AppLocalizations.of(context).yesterdayLabel;
  }
  return AppDates.full(context, date);
}

/// What is missing, in red.
class _Message extends StatelessWidget {
  const _Message(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Semantics(
        liveRegion: true,
        child: FittedBox(
          fit: BoxFit.scaleDown,
          child: Text(
            text,
            maxLines: 1,
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: Theme.of(context).colorScheme.error),
          ),
        ),
      );
}

/// The currency of an amount: a button that opens the list, or its symbol alone
/// when it can't be changed ([onTap] null).
class CurrencyButton extends StatelessWidget {
  const CurrencyButton({super.key, required this.currency, required this.onTap});

  final Currency currency;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final symbol = Text(
      currency.symbol,
      maxLines: 1,
      textScaler: MediaQuery.textScalerOf(context).clamp(maxScaleFactor: 1.3),
      style: TextStyle(
        fontSize: 18,
        fontWeight: FontWeight.w700,
        color: onTap == null ? scheme.onSurfaceVariant : scheme.onSurface,
      ),
    );
    if (onTap == null) return symbol;
    return Semantics(
      button: true,
      label: '${AppLocalizations.of(context).currency}: ${currency.displayCode}',
      excludeSemantics: true,
      onTap: onTap,
      child: Material(
        color: AppTheme.trackFor(context),
        borderRadius: BorderRadius.circular(22),
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(22),
          child: Container(
            constraints: const BoxConstraints(minHeight: 44, maxHeight: 44),
            padding: const EdgeInsets.fromLTRB(14, 0, 8, 0),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [symbol, const SizedBox(width: 2), const Icon(Icons.expand_more_rounded, size: 20)],
            ),
          ),
        ),
      ),
    );
  }
}

class _CategoryTile extends StatelessWidget {
  const _CategoryTile({
    super.key,
    required this.pick,
    required this.selected,
    required this.font,
    required this.onTap,
  });

  final CategoryPick pick;
  final bool selected;
  final double font;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return _Tile(
      label: categoryLabel(context, pick.sub, pick.subMy),
      selected: selected,
      font: font,
      fill: selected ? scheme.primary : Theme.of(context).cardTheme.color,
      ink: selected ? scheme.onPrimary : scheme.onSurface,
      onTap: onTap,
      icon: (size) => Icon(
        iconForCategory(pick.icon, pick.main),
        size: size,
        color: selected ? scheme.onPrimary : AppTheme.accentFor(context),
      ),
    );
  }
}

/// Opens the full list of categories.
class _MoreTile extends StatelessWidget {
  const _MoreTile({super.key, required this.type, required this.font, required this.onTap});

  final TransactionType type;
  final double font;
  final VoidCallback onTap;

  static const _icons = {
    TransactionType.outflow: [Icons.home_rounded, Icons.shopping_bag_rounded, Icons.favorite_rounded, Icons.school_rounded],
    TransactionType.inflow: [Icons.trending_up_rounded, Icons.card_giftcard_rounded, Icons.replay_rounded, Icons.store_rounded],
  };

  @override
  Widget build(BuildContext context) {
    final ink = Theme.of(context).colorScheme.onSecondaryContainer;
    return _Tile(
      label: AppLocalizations.of(context).moreLabel,
      // Its icons are higher than one icon.
      oneLine: true,
      font: font,
      fill: Theme.of(context).colorScheme.secondaryContainer,
      ink: ink,
      onTap: onTap,
      icon: (_) => SizedBox(
        width: 36,
        height: 34,
        child: Wrap(
          spacing: 4,
          runSpacing: 2,
          children: [for (final icon in _icons[type]!) Icon(icon, size: 16, color: ink)],
        ),
      ),
    );
  }
}

class _Tile extends StatelessWidget {
  const _Tile({
    required this.label,
    this.oneLine = false,
    this.selected,
    required this.font,
    required this.fill,
    required this.ink,
    required this.onTap,
    required this.icon,
  });

  final String label;
  final bool oneLine;

  /// Null: not one to choose, only to tap.
  final bool? selected;
  final double font;
  final Color? fill;
  final Color ink;
  final VoidCallback? onTap;
  final Widget Function(double size) icon;

  /// The icon and what is under it where a name of two lines needs the height,
  /// and what stays free above and below.
  static const lowIcon = 20.0;
  static const lowGap = 2.0;
  static const edges = 8.0;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      selected: selected,
      enabled: onTap != null,
      label: label,
      excludeSemantics: true,
      onTap: onTap,
      child: DecoratedBox(
        decoration: BoxDecoration(borderRadius: BorderRadius.circular(16), boxShadow: _cardShadow),
        child: Material(
          color: fill,
          borderRadius: BorderRadius.circular(16),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: onTap,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 3),
              child: LayoutBuilder(
                builder: (context, constraints) {
                  final name = _TileName.of(context, label, constraints.maxWidth, font: font, oneLine: oneLine);
                  final low = 24 + 4 + name.height > constraints.maxHeight - edges;
                  return Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      icon(low ? lowIcon : 24),
                      SizedBox(height: low ? lowGap : 4),
                      Flexible(
                        child: Text(
                          name.lines.join('\n'),
                          maxLines: name.lines.length,
                          textAlign: TextAlign.center,
                          style: name.style.copyWith(color: ink),
                        ),
                      ),
                    ],
                  );
                },
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// The name on a tile: one line or two, a bit smaller when they are wider than
/// the tile. The text engine would break a long word, or a Myanmar syllable,
/// anywhere, so the lines are made here: at a blank, between two syllables, or
/// with a hyphen. What is still too long ends in "…".
class _TileName {
  const _TileName._(this.lines, this.style, this.height);

  final List<String> lines;
  final TextStyle style;
  final double height;

  /// The least of its size that it is drawn in.
  static const _smallest = 0.8;

  factory _TileName.of(BuildContext context, String text, double room, {required double font, bool oneLine = false}) {
    final base = DefaultTextStyle.of(context)
        .style
        .copyWith(fontSize: font, fontWeight: FontWeight.w600, height: _tileLine(context));
    double widthOf(String part) {
      final painter = TextPainter(
        text: TextSpan(text: part, style: base),
        textDirection: TextDirection.ltr,
        textScaler: MediaQuery.textScalerOf(context),
      )..layout();
      final width = painter.width;
      painter.dispose();
      return width;
    }

    final most = room / _smallest;
    final lines = oneLine ? [text] : _linesOf(text, widthOf, room, most);
    final widest = lines.map(widthOf).reduce(math.max);
    // A hair less, so that rounding does not break a line after all.
    final scale = widest <= room ? 1.0 : room / widest * 0.98;
    return _TileName._(
      lines,
      base.copyWith(fontSize: font * scale),
      lines.length * _tileLineHeight(context, font * scale),
    );
  }

  static List<String> _linesOf(String text, double Function(String) widthOf, double room, double most) {
    if (widthOf(text) <= room) return [text];
    // The two lines that are the most alike in width.
    (List<String>, double)? best(List<int> offsets, [String mark = '']) {
      (List<String>, double)? found;
      for (final at in offsets) {
        final lines = [text.substring(0, at).trimRight() + mark, text.substring(at)];
        final width = lines.map(widthOf).reduce(math.max);
        if (found == null || width < found.$2) found = (lines, width);
      }
      return found;
    }

    final breaks = LineBreaks(text);
    final atBlank = best(breaks.spaces);
    if (atBlank != null && atBlank.$2 <= room) return atBlank.$1;
    final offsets = [...breaks.spaces, ...breaks.syllables]..sort();
    final two = best(offsets);
    if (two != null && two.$2 <= most) return two.$1;
    if (offsets.isEmpty) {
      if (widthOf(text) <= most) return [text];
      final hyphened = best(breaks.hyphens, '-');
      if (hyphened != null && hyphened.$2 <= most) return hyphened.$1;
    }
    // As much as fits on each line.
    String cut(String part) {
      if (widthOf(part) <= most) return part;
      final syllables = LineBreaks(part).syllables;
      final starts = syllables.isEmpty
          ? [for (var n = part.characters.length - 1; n > 0; n--) part.characters.take(n).string]
          : [for (final at in syllables.reversed) part.substring(0, at)];
      return starts.map((start) => '${start.trimRight()}…').firstWhere((it) => widthOf(it) <= most, orElse: () => '…');
    }

    final end = offsets.where((at) => widthOf(text.substring(0, at).trimRight()) <= most).lastOrNull;
    return end == null ? [cut(text)] : [text.substring(0, end).trimRight(), cut(text.substring(end))];
  }
}

/// One detail of an entry: what it is, and its value. [onTap] null: it can't
/// be changed. [wraps]: the value takes the lines it needs, as there is nothing
/// to open where all of it could be read.
class EntryCell extends StatelessWidget {
  const EntryCell({
    super.key,
    required this.icon,
    required this.label,
    required this.value,
    this.valueColor,
    this.trailing,
    this.wraps = false,
    required this.onTap,
  });

  final IconData icon;
  final String label;
  final String value;

  /// The usual ink unless given.
  final Color? valueColor;
  final Widget? trailing;
  final bool wraps;
  final VoidCallback? onTap;

  static const _padding = 12.0;
  static const _icon = 20.0;
  static const _iconGap = 10.0;

  static double _room(double width) => width - 2 * _padding - _icon - _iconGap;

  TextStyle _valueStyle(BuildContext context) => Theme.of(context).textTheme.bodyMedium!.copyWith(
        fontSize: 14,
        height: 1.43,
        fontWeight: FontWeight.w600,
        color: valueColor ?? Theme.of(context).colorScheme.onSurface,
      );

  TextPainter _painter(BuildContext context, String text, [double room = double.infinity]) => TextPainter(
        text: TextSpan(text: text, style: _valueStyle(context)),
        textDirection: TextDirection.ltr,
        textScaler: MediaQuery.textScalerOf(context),
      )..layout(maxWidth: room);

  double _widthOf(BuildContext context, String text) {
    final painter = _painter(context, text);
    final width = painter.width;
    painter.dispose();
    return width;
  }

  /// [value] with its lines for [room]. The text engine would break Myanmar in
  /// the middle of a word although there is a blank, so that is done here.
  String _broken(BuildContext context, double room) {
    if (!value.codeUnits.any((unit) => unit >= 0x1000 && unit <= 0x109F)) return value;
    final lines = <String>[];
    for (final word in value.split(' ')) {
      final longer = lines.isEmpty ? word : '${lines.last} $word';
      if (lines.isNotEmpty && _widthOf(context, longer) <= room) {
        lines.last = longer;
      } else {
        lines.add(word);
      }
    }
    return lines.join('\n');
  }

  (int, double) _linesIn(BuildContext context, double room) {
    final painter = _painter(context, _broken(context, room), room);
    final result = (painter.computeLineMetrics().length, painter.height);
    painter.dispose();
    return result;
  }

  /// Whether the value has room in a cell of [width]: two lines at most, and no
  /// word broken.
  bool _fitsIn(BuildContext context, double width) {
    final room = _room(width);
    return value.split(' ').every((word) => _widthOf(context, word) <= room) && _linesIn(context, room).$1 <= 2;
  }

  double _height(BuildContext context, double width) {
    final (lines, height) = _linesIn(context, _room(width));
    return _cellLabelHeight(context) + height + (lines > 1 ? 14 : 6);
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return MergeSemantics(
      child: Semantics(
        button: onTap != null,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: _padding),
            child: Row(
              children: [
                Icon(icon, size: _icon, color: scheme.onSurfaceVariant),
                const SizedBox(width: _iconGap),
                Expanded(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        label,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 11,
                          height: _inMyanmar(context) ? 1.6 : 1.36,
                          fontWeight: FontWeight.w600,
                          color: scheme.onSurfaceVariant,
                        ),
                      ),
                      if (value.isNotEmpty)
                        if (wraps)
                          LayoutBuilder(
                            builder: (context, constraints) => Text(
                              _broken(context, constraints.maxWidth),
                              semanticsLabel: value,
                              style: _valueStyle(context),
                            ),
                          )
                        else
                          Text(
                            value,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: _valueStyle(context),
                          ),
                    ],
                  ),
                ),
                if (trailing case final shown?) ...[const SizedBox(width: 8), shown],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

enum EntryNoticeKind { error, warning, info }

/// The line above the keypad: a failed save, why nothing can be saved, or the
/// entries that were added. Only one at a time.
class EntryNotice {
  const EntryNotice({
    this.key,
    required this.kind,
    this.icon,
    required this.text,
    this.value,
    this.onTap,
    this.actionLabel,
    this.onAction,
  });

  final Key? key;
  final EntryNoticeKind kind;
  final IconData? icon;

  /// As many lines as it needs.
  final String text;

  /// At the right: the total of the added entries.
  final String? value;

  /// Opens what it is about.
  final VoidCallback? onTap;
  final String? actionLabel;
  final VoidCallback? onAction;

  static const _padding = EdgeInsets.symmetric(horizontal: 14, vertical: 8);

  // The theme's style: [height] is also asked for outside of the page's Material.
  static TextStyle _style(BuildContext context, {bool bold = false}) => Theme.of(context)
      .textTheme
      .bodyMedium!
      .copyWith(fontSize: 14, height: 1.43, fontWeight: bold ? FontWeight.w800 : FontWeight.w600);

  static Size _measure(BuildContext context, String text, double width, {bool bold = false}) {
    final painter = TextPainter(
      text: TextSpan(text: text, style: _style(context, bold: bold)),
      textDirection: TextDirection.ltr,
      textScaler: MediaQuery.textScalerOf(context),
      locale: Localizations.maybeLocaleOf(context),
    )..layout(maxWidth: math.max(1, width));
    final size = painter.size;
    painter.dispose();
    return size;
  }

  /// What is beside the text does not get more than half of the line.
  static double _sideWidth(BuildContext context, String text, double width) =>
      math.min(_measure(context, text, double.infinity, bold: true).width.ceilToDouble() + 1, width / 2);

  /// The width of [text] in a line of [width]; [stacked]: with the button
  /// under it.
  double _textWidth(BuildContext context, double width, {required bool stacked}) {
    var left = width - _padding.horizontal;
    if (icon != null) left -= 20 + 10;
    if (value case final shown?) left -= 8 + _sideWidth(context, shown, width);
    if (stacked) return left;
    if (onTap != null) left -= 8 + 20;
    if (actionLabel case final shown?) left -= 8 + _sideWidth(context, shown, width);
    return left;
  }

  double _textHeight(BuildContext context, double width, {required bool stacked}) =>
      _measure(context, text, _textWidth(context, width, stacked: stacked).floorToDouble()).height.ceilToDouble();

  static double _buttonHeight(BuildContext context) => math.max(44, _scaled(context, 14) * 1.43 + 8);

  /// How high it is in a line of [width], and whether the button is under the
  /// text: where a long one takes less height that way.
  (double, bool) _layout(BuildContext context, double width) {
    final beside = math.max(44.0, _textHeight(context, width, stacked: false) + _padding.vertical);
    if (actionLabel == null) return (beside, false);
    final under = _padding.top + _textHeight(context, width, stacked: true) + _buttonHeight(context);
    return under < beside ? (under, true) : (beside, false);
  }

  /// How high it is in a line of [width]: 44 at least, more for a long text.
  double height(BuildContext context, double width) => _layout(context, width).$1;
}

/// Where a line scrolls with the page: how far below the top a failed save is
/// brought, and how high it may be to be seen as a whole.
typedef ScrolledNotice = ({double under, double maxHeight});

class _NoticeLine extends StatelessWidget {
  const _NoticeLine(this.notice, {this.maxHeight = double.infinity});

  final EntryNotice notice;

  /// A longer text scrolls inside it.
  final double maxHeight;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final (fill, ink) = switch (notice.kind) {
      EntryNoticeKind.error => (scheme.errorContainer, scheme.onErrorContainer),
      EntryNoticeKind.warning => (scheme.tertiaryContainer, scheme.onTertiaryContainer),
      EntryNoticeKind.info => (scheme.secondaryContainer, scheme.onSecondaryContainer),
    };
    final bold = EntryNotice._style(context, bold: true).copyWith(color: ink);
    return LayoutBuilder(
      builder: (context, constraints) {
        Widget side(String text) => SizedBox(
              width: EntryNotice._sideWidth(context, text, constraints.maxWidth),
              child: FittedBox(
                fit: BoxFit.scaleDown,
                alignment: Alignment.centerRight,
                child: Text(text, maxLines: 1, style: bold),
              ),
            );
        final (height, under) = notice._layout(context, constraints.maxWidth);
        // A low line has no room for the button under some of the text.
        final stacked = under && maxHeight >= EntryNotice._padding.top + EntryNotice._buttonHeight(context) + 24;
        final text = Text(notice.text, style: EntryNotice._style(context).copyWith(color: ink));
        final line = [
          const SizedBox(width: 14),
          if (notice.icon case final icon?) ...[
            Icon(icon, size: 20, color: ink),
            const SizedBox(width: 10),
          ],
          Expanded(
            child: Align(
              alignment: Alignment.centerLeft,
              child: height > maxHeight ? _CutText(child: text) : text,
            ),
          ),
          if (notice.value case final value?) ...[const SizedBox(width: 8), side(value)],
        ];
        final end = [
          if (notice.onTap != null) ...[
            const SizedBox(width: 8),
            Icon(Icons.chevron_right_rounded, size: 20, color: ink),
          ],
          if (notice.actionLabel case final label?)
            Semantics(
              button: true,
              child: InkWell(
                onTap: notice.onAction,
                child: Padding(padding: const EdgeInsets.only(left: 8, right: 14), child: side(label)),
              ),
            )
          else
            const SizedBox(width: 14),
        ];
        return SizedBox(
          height: math.min(height, maxHeight),
          child: Semantics(
            container: true,
            liveRegion: true,
            button: notice.onTap != null,
            child: Material(
              key: notice.key,
              color: fill,
              borderRadius: BorderRadius.circular(14),
              clipBehavior: Clip.antiAlias,
              child: InkWell(
                onTap: notice.onTap,
                child: stacked
                    ? Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          SizedBox(height: EntryNotice._padding.top),
                          Expanded(child: Row(children: [...line, const SizedBox(width: 14)])),
                          SizedBox(
                            height: EntryNotice._buttonHeight(context),
                            child: Row(
                              mainAxisAlignment: MainAxisAlignment.end,
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: end,
                            ),
                          ),
                        ],
                      )
                    : Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [...line, ...end]),
              ),
            ),
          ),
        );
      },
    );
  }
}

/// A text that is higher than its line: it scrolls, and its bar always shows.
class _CutText extends StatefulWidget {
  const _CutText({required this.child});

  final Widget child;

  @override
  State<_CutText> createState() => _CutTextState();
}

class _CutTextState extends State<_CutText> {
  final _scroll = ScrollController();

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scrollbar(
        controller: _scroll,
        thumbVisibility: true,
        child: SingleChildScrollView(
          controller: _scroll,
          // Clear of the bar.
          padding: const EdgeInsets.only(right: 8),
          child: widget.child,
        ),
      );
}

/// The button beside Save: "Add another" or "Split".
class EntrySideButton {
  const EntrySideButton({this.key, required this.icon, required this.label, required this.onTap});

  final Key? key;
  final IconData icon;
  final String label;
  final VoidCallback? onTap;
}

/// The panel at the bottom: a line about the entry, the keypad, and Save. Below
/// it the panel goes on under the system's bar.
class EntryDock extends StatelessWidget {
  const EntryDock({
    super.key,
    this.sizes = EntrySizes.full,
    this.notice,
    this.scrolled,
    this.noticeMaxHeight = double.infinity,
    this.above,
    required this.decimals,
    required this.onKey,
    this.side,
    required this.saveLabel,
    required this.saveReady,
    required this.saving,
    required this.onSave,
  });

  final EntrySizes sizes;
  final EntryNotice? notice;

  /// Set where this scrolls with the page: a failed save is then brought into
  /// sight.
  final ScrolledNotice? scrolled;

  /// The highest the line may be where the page does not give it its own
  /// height with [scrolled].
  final double noticeMaxHeight;

  /// Another control above the keypad, with its own height.
  final Widget? above;

  /// The decimals of the currency that is typed.
  final int decimals;
  final ValueChanged<String> onKey;
  final EntrySideButton? side;
  final String saveLabel;
  final bool saveReady;
  final bool saving;
  final VoidCallback onSave;

  @override
  Widget build(BuildContext context) => Container(
        decoration: BoxDecoration(
          color: Theme.of(context).cardTheme.color,
          borderRadius: const BorderRadius.vertical(top: Radius.circular(24)),
          boxShadow: const [BoxShadow(color: Color(0x12101815), blurRadius: 12, offset: Offset(0, -2))],
        ),
        padding: sizes.dock + EdgeInsets.only(bottom: MediaQuery.paddingOf(context).bottom),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (notice case final shown?) ...[
              switch (scrolled) {
                (:final under, :final maxHeight) when shown.kind == EntryNoticeKind.error => _ComesInSight(
                    key: ValueKey(shown.text),
                    under: under,
                    child: _NoticeLine(shown, maxHeight: maxHeight),
                  ),
                _ => _NoticeLine(shown, maxHeight: noticeMaxHeight),
              },
              SizedBox(height: sizes.dockGap),
            ],
            if (above case final shown?) ...[shown, SizedBox(height: sizes.dockGap)],
            AmountKeypad(decimals: decimals, onKey: onKey, keyHeight: sizes.key, gap: sizes.keyGap),
            SizedBox(height: sizes.dockGap),
            SizedBox(
              height: sizes.save,
              child: LayoutBuilder(
                builder: (context, constraints) => Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    if (side case final button?) ...[
                      ConstrainedBox(
                        constraints: BoxConstraints(maxWidth: constraints.maxWidth * 0.48),
                        child: _sideButton(context, button),
                      ),
                      const SizedBox(width: 8),
                    ],
                    Expanded(child: _saveButton(context)),
                  ],
                ),
              ),
            ),
          ],
        ),
      );

  Widget _sideButton(BuildContext context, EntrySideButton button) {
    final ink = AppTheme.accentFor(context);
    return Semantics(
      button: true,
      child: Material(
        key: button.key,
        color: Colors.transparent,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(20),
          side: BorderSide(color: Theme.of(context).colorScheme.outline),
        ),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: saving ? null : button.onTap,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 0, 16, 0),
            child: FittedBox(
              fit: BoxFit.scaleDown,
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(button.icon, size: 20, color: ink),
                  const SizedBox(width: 6),
                  Text(
                    button.label,
                    maxLines: 1,
                    style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: ink),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _saveButton(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final ink = saveReady ? scheme.onPrimary : scheme.onSecondaryContainer;
    return Semantics(
      button: true,
      enabled: !saving,
      label: saving ? saveLabel : null,
      child: Material(
        key: EntryFormPage.saveKey,
        color: saveReady ? scheme.primary : scheme.secondaryContainer,
        borderRadius: BorderRadius.circular(20),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: saving ? null : onSave,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12),
            child: Center(
              child: saving
                  ? SizedBox(
                      width: 24,
                      height: 24,
                      child: CircularProgressIndicator(strokeWidth: 2.5, color: ink),
                    )
                  : FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        saveLabel,
                        maxLines: 1,
                        style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: ink),
                      ),
                    ),
            ),
          ),
        ),
      ),
    );
  }
}

/// The digits that amounts are typed with. [onKey] gets a digit, `000`, `.` or
/// [deleteKey] (see [typeAmount]).
class AmountKeypad extends StatelessWidget {
  const AmountKeypad({
    super.key,
    required this.decimals,
    required this.onKey,
    this.keyHeight = 48,
    this.gap = 8,
  });

  final int decimals;
  final ValueChanged<String> onKey;
  final double keyHeight;
  final double gap;

  @override
  Widget build(BuildContext context) => Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          for (final (i, row) in [
            const ['1', '2', '3'],
            const ['4', '5', '6'],
            const ['7', '8', '9'],
            lastKeypadRow(decimals),
          ].indexed) ...[
            if (i > 0) SizedBox(height: gap),
            Row(
              children: [
                for (final (j, label) in row.indexed) ...[
                  if (j > 0) SizedBox(width: gap),
                  Expanded(child: _key(context, label)),
                ],
              ],
            ),
          ],
        ],
      );

  Widget _key(BuildContext context, String label) => Semantics(
        button: true,
        child: Material(
          color: AppTheme.keyFor(context),
          borderRadius: BorderRadius.circular(14),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            key: ValueKey('keypad-$label'),
            onTap: () => onKey(label),
            child: SizedBox(
              height: keyHeight,
              child: Center(
                child: label == deleteKey
                    ? Icon(Icons.backspace_rounded, size: 22, semanticLabel: AppLocalizations.of(context).deleteLastDigit)
                    : FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text(label, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w600)),
                      ),
              ),
            ),
          ),
        ),
      );
}

/// Lets a computer's keyboard type the amount too: digits, Backspace, the dot
/// where the currency has decimals, and Enter for [onEnter]. Only while nothing
/// else on the page has the focus that takes the key, and no panel is open.
class AmountKeyboard extends StatefulWidget {
  const AmountKeyboard({
    super.key,
    required this.decimals,
    required this.onKey,
    required this.onEnter,
    required this.child,
  });

  final int decimals;
  final ValueChanged<String>? onKey;
  final VoidCallback? onEnter;
  final Widget child;

  @override
  State<AmountKeyboard> createState() => _AmountKeyboardState();
}

class _AmountKeyboardState extends State<AmountKeyboard> {
  final _focus = FocusNode(debugLabel: 'amount keyboard', skipTraversal: true);

  @override
  void didUpdateWidget(AmountKeyboard oldWidget) {
    super.didUpdateWidget(oldWidget);
    // The form lets go of the focus while it is saved, and gets it back when
    // that failed.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !(ModalRoute.of(context)?.isCurrent ?? true)) return;
      if (FocusScope.of(context, createDependency: false).focusedChild == null) _focus.requestFocus();
    });
  }

  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  KeyEventResult _onKeyEvent(FocusNode node, KeyEvent event) {
    if (event is KeyUpEvent) return KeyEventResult.ignored;
    final keys = HardwareKeyboard.instance;
    if (keys.isControlPressed || keys.isMetaPressed || keys.isAltPressed) return KeyEventResult.ignored;
    if (event.logicalKey == LogicalKeyboardKey.enter || event.logicalKey == LogicalKeyboardKey.numpadEnter) {
      // A button that was reached with Tab takes Enter itself. One Enter that is
      // held down saves once.
      if (!node.hasPrimaryFocus || event is! KeyDownEvent || widget.onEnter == null) return KeyEventResult.ignored;
      widget.onEnter!();
      return KeyEventResult.handled;
    }
    final key = _keyOf(event);
    if (key == null || widget.onKey == null) return KeyEventResult.ignored;
    widget.onKey!(key);
    return KeyEventResult.handled;
  }

  /// Not every system says which character a key of the number block types.
  static final _numpad = {
    LogicalKeyboardKey.numpad0: '0',
    LogicalKeyboardKey.numpad1: '1',
    LogicalKeyboardKey.numpad2: '2',
    LogicalKeyboardKey.numpad3: '3',
    LogicalKeyboardKey.numpad4: '4',
    LogicalKeyboardKey.numpad5: '5',
    LogicalKeyboardKey.numpad6: '6',
    LogicalKeyboardKey.numpad7: '7',
    LogicalKeyboardKey.numpad8: '8',
    LogicalKeyboardKey.numpad9: '9',
    LogicalKeyboardKey.numpadDecimal: '.',
  };

  String? _keyOf(KeyEvent event) {
    if (event.logicalKey == LogicalKeyboardKey.backspace) return deleteKey;
    final typed = event.character ?? _numpad[event.logicalKey];
    if (typed == null || typed.length != 1) return null;
    if (typed == '.') return widget.decimals > 0 ? '.' : null;
    final unit = typed.codeUnitAt(0);
    if (unit >= 0x30 && unit <= 0x39) return typed;
    // Myanmar digits.
    if (unit >= 0x1040 && unit <= 0x1049) return '${unit - 0x1040}';
    return null;
  }

  @override
  Widget build(BuildContext context) =>
      Focus(focusNode: _focus, autofocus: true, onKeyEvent: _onKeyEvent, child: widget.child);
}
