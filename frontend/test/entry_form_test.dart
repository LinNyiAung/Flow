import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/amount_typing.dart';
import 'package:frontend/utils/line_breaks.dart';
import 'package:frontend/utils/usual_categories.dart';
import 'package:frontend/widgets/category_sheet.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/entry_form_parts.dart';
import 'package:google_fonts/google_fonts.dart';

import 'support/entry_rows_support.dart' show loadMyanmarFont;

/// The parts that the entry forms share: how an amount is typed, which
/// categories are tiles, and a page that keeps the keypad and Save in sight.

String _type(String keys, {int decimals = 0, String from = ''}) {
  var text = from;
  for (final key in keys.split(' ')) {
    text = typeAmount(text, key, decimals: decimals);
  }
  return text;
}

SubCategory _sub(String id, String name) => SubCategory(id: id, name: name);

Category _main(String name, List<SubCategory> subs) =>
    Category(mainCategory: name, subCategories: [for (final s in subs) s.name], subs: subs);

final _categories = [
  _main('Food & Daily Living', [_sub('g', 'Groceries'), _sub('r', 'Restaurants'), _sub('c', 'Coffee & Snacks')]),
  _main('Transportation', [_sub('f', 'Fuel'), _sub('t', 'Taxi')]),
  _main('Housing & Utilities', [_sub('rent', 'Rent'), _sub('e', 'Electricity'), _sub('m', 'Mobile Phone')]),
  _main('Health', [_sub('p', 'Pharmacy')]),
];

Transaction _entry(String main, String sub, String? id, int day, {TransactionType type = TransactionType.outflow, String? moveId}) =>
    Transaction(
      id: '$sub$day',
      bookId: 'u1',
      type: type,
      mainCategory: main,
      subCategory: sub,
      categoryId: id,
      date: DateTime(2026, 12, day),
      amount: 1,
      currency: Currency.mmk,
      createdAt: DateTime(2026),
      updatedAt: DateTime(2026),
      moveId: moveId,
    );

List<String> _names(List<CategoryPick> picks) => [for (final pick in picks) pick.sub];

class _Form extends StatefulWidget {
  const _Form({
    this.family = false,
    this.notice,
    this.start = '',
    this.currency = Currency.mmk,
    this.saving = false,
    this.amountError,
    this.categoryError,
    this.usual,
    this.chosen,
  });

  final bool family;
  final EntryNotice? notice;
  final String start;
  final Currency currency;
  final bool saving;
  final String? amountError;
  final String? categoryError;
  final List<CategoryPick>? usual;
  final CategoryPick? chosen;

  @override
  State<_Form> createState() => _FormState();
}

class _FormState extends State<_Form> {
  late String amount = widget.start;
  late CategoryPick? chosen = widget.chosen;
  int saves = 0;

  @override
  Widget build(BuildContext context) {
    EntryCell cell(String label) =>
        EntryCell(icon: Icons.notes_rounded, label: label, value: 'Whole family of $label', onTap: () {});
    return EntryFormPage(
      leading: IconButton(icon: const Icon(Icons.close_rounded), onPressed: () {}),
      title: AppLocalizations.of(context).addTransactionTitle,
      type: TransactionType.outflow,
      onType: (_) {},
      bookChip: widget.family ? const Text('Adding to: Aung family') : null,
      currency: widget.currency,
      amountText: amount,
      onCurrency: () {},
      amountError: widget.amountError,
      categoryError: widget.categoryError,
      usual: widget.usual ?? usualCategories(categories: _categories, type: TransactionType.outflow),
      chosen: chosen,
      onCategory: (pick) => setState(() => chosen = pick),
      onMore: () => setState(() => chosen = const CategoryPick(main: 'Health', sub: 'Pharmacy', id: 'p')),
      oneTileRow: widget.family,
      fuller: widget.family || widget.notice != null,
      details: [
        [cell('Paid from'), cell('Date')],
        if (widget.family) [cell('For whom'), cell('Repeat')],
        if (widget.family) [cell('Note')] else [cell('Note'), cell('Repeat')],
      ],
      notice: widget.notice,
      onKey: (key) => setState(() => amount = typeAmount(amount, key, decimals: widget.currency.decimals)),
      side: EntrySideButton(icon: Icons.add_rounded, label: AppLocalizations.of(context).addAnotherShort, onTap: () {}),
      saveLabel: 'Save $saves',
      saveReady: true,
      saving: widget.saving,
      onSave: () => setState(() => saves++),
    );
  }
}

Future<void> _pump(
  WidgetTester tester,
  Widget form, {
  Size size = const Size(390, 844),
  double scale = 1,
  String language = 'en',
  FakeViewPadding padding = const FakeViewPadding(top: 24, bottom: 24),
  ThemeData? theme,
}) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = size;
  tester.view.padding = padding;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    key: UniqueKey(),
    theme: theme ?? AppTheme.light,
    locale: Locale(language),
    supportedLocales: const [Locale('en'), Locale('my')],
    localizationsDelegates: const [
      AppLocalizations.delegate,
      GlobalMaterialLocalizations.delegate,
      GlobalWidgetsLocalizations.delegate,
      GlobalCupertinoLocalizations.delegate,
    ],
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(scale)),
      child: child!,
    ),
    home: form,
  ));
  await tester.pump();
}

int _tiles(WidgetTester tester) => find
    .byWidgetPredicate((w) => w.key is ValueKey<String> && (w.key as ValueKey<String>).value.startsWith('category-tile-'))
    .evaluate()
    .length;

/// From the default list, short and long.
const _myanmarNames = [
  'စားသောက်ကုန်',
  'စားသောက်ဆိုင်',
  'တက္ကစီ',
  'ကော်ဖီနှင့် မုန့်',
  'မင်္ဂလာဆောင် / ပွဲများ',
  'ရုပ်ရှင်နှင့် စထရီးမင်း',
  'ဟို့စ်တင်းနှင့် ဒိုမိန်း',
  'ကိုယ်ပိုင်အကောင့်များအကြား',
  'ယာဉ် ပြုပြင်ထိန်းသိမ်းစရိတ်',
  'ရင်းနှီးမြှုပ်နှံမှု ဝန်ဆောင်ခ',
  'ကိုယ်လက်လေ့ကျင့်ခန်းနှင့် ဂျင်',
  'ဈေးကွက်ရှာဖွေရေးနှင့် ကြော်ငြာ',
  'ကိုယ်ပိုင်အလုပ်နှင့် စီးပွားရေး',
  'အလုပ်ကျွမ်းကျင်မှု မြှင့်တင်ရေး',
];

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    await loadMyanmarFont();
  });

  group('the English names on the tiles', () {
    // About as wide as the app's own font; that of the tests is twice as wide.
    setUpAll(() async {
      final fonts = '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts';
      final bytes = File('$fonts/roboto-bold.ttf').readAsBytesSync();
      await (FontLoader('Roboto')..addFont(Future.value(ByteData.sublistView(bytes)))).load();
    });

    List<String> usual() =>
        ['Groceries', 'Restaurants', 'Taxi', 'Mobile Phone', 'Coffee & Snacks', 'Electricity', 'Fuel'];

    for (final width in [320.0, 360.0, 390.0]) {
      for (final scale in [1.0, 1.3]) {
        testWidgets('are whole and large enough, $width x$scale', (tester) async {
          for (final name in [...usual(), 'Accommodation', 'Professional Development Courses']) {
            await _pump(
              tester,
              _Form(usual: [CategoryPick(main: 'Food', sub: name, id: 'x')]),
              size: Size(width, width < 390 ? 600 : 844),
              scale: scale,
              theme: ThemeData(fontFamily: 'Roboto'),
            );
            final tile = find.byKey(const ValueKey('category-tile-x'));
            final label = tester.renderObject<RenderParagraph>(
                find.descendant(of: find.descendant(of: tile, matching: find.byType(Text)), matching: find.byType(RichText)));
            final shown = label.text.toPlainText();
            expect(label.getMaxIntrinsicWidth(double.infinity), lessThanOrEqualTo(label.size.width + 0.5),
                reason: 'broken by the engine: $shown');
            expect(label.didExceedMaxLines, isFalse);
            final full = width < 390 ? 11 : 12;
            expect(label.text.style!.fontSize, greaterThanOrEqualTo(full * 0.78), reason: shown);
            if (name.startsWith('Professional')) {
              expect(shown, endsWith('…'));
            } else {
              expect(shown.replaceAll('-\n', '').replaceAll('\n', ' '), name);
            }
          }
        });
      }
    }
  });

  for (final language in ['en', 'my']) {
    testWidgets('an icon and a name never touch the edge of the tile, $language', (tester) async {
      final names = language == 'my' ? _myanmarNames : ['Taxi', 'Coffee & Snacks', 'Restaurants'];
      for (final size in const [Size(320, 568), Size(360, 640), Size(360, 740), Size(390, 844)]) {
        for (final scale in [1.0, 1.3, 2.0]) {
          for (final name in names) {
            await _pump(tester, _Form(usual: [CategoryPick(main: 'Food', sub: name, id: 'x')]),
                size: size, scale: scale, language: language);
            for (final key in [const ValueKey('category-tile-x'), EntryFormPage.moreKey]) {
              final tile = tester.getRect(find.byKey(key));
              for (final part in find.descendant(of: find.byKey(key), matching: find.byType(RichText)).evaluate()) {
                final rect = tester.getRect(find.byWidget(part.widget));
                final where = '$size x$scale $name: $rect in $tile';
                expect(rect.top, greaterThanOrEqualTo(tile.top + 3.9), reason: where);
                expect(rect.bottom, lessThanOrEqualTo(tile.bottom - 3.9), reason: where);
              }
            }
          }
        }
      }
    });
  }

  testWidgets('the whole height of the type switch can be tapped', (tester) async {
    final chosen = <TransactionType>[];
    await tester.pumpWidget(MaterialApp(
      localizationsDelegates: const [AppLocalizations.delegate, GlobalMaterialLocalizations.delegate, GlobalWidgetsLocalizations.delegate],
      supportedLocales: const [Locale('en')],
      home: Center(
        child: Material(child: EntryTypeToggle(selected: TransactionType.outflow, onChanged: chosen.add)),
      ),
    ));
    await tester.pumpAndSettle();
    final box = tester.getRect(find.byType(EntryTypeToggle));
    expect(box.height, 44);
    await tester.tapAt(box.topRight + const Offset(-1, 1));
    await tester.tapAt(box.bottomRight - const Offset(1, 1));
    expect(chosen, [TransactionType.inflow, TransactionType.inflow]);
  });

  testWidgets('a screen reader hears the amount with its currency, by itself', (tester) async {
    final handle = tester.ensureSemantics();
    await _pump(tester, const _Form(start: '4500'));
    final node = tester.getSemantics(find.byKey(const ValueKey('amount-display')));
    expect(node.label, '4,500 MMK');
    handle.dispose();
  });

  for (final size in const [Size(320, 568), Size(360, 640), Size(390, 844)]) {
    for (final scale in [1.0, 1.3]) {
      testWidgets('a Myanmar name on a tile breaks between two syllables only, $size x$scale', (tester) async {
        final picks = [for (final name in _myanmarNames) CategoryPick(main: 'Food', sub: name, id: name)];
        for (var i = 0; i < picks.length; i++) {
          for (final chosen in [null, picks[i]]) {
            await _pump(tester, _Form(usual: [picks[i]], chosen: chosen), size: size, scale: scale, language: 'my');
            final more = AppLocalizations(const Locale('my')).moreLabel;
            for (final (key, name) in [
              (ValueKey('category-tile-${picks[i].id}'), picks[i].sub),
              (EntryFormPage.moreKey, more),
            ]) {
              // Not the icons.
              final label = tester
                  .renderObjectList<RenderParagraph>(find.descendant(of: find.byKey(key), matching: find.byType(RichText)))
                  .singleWhere((p) => p.text.toPlainText().codeUnits.any((unit) => unit >= 0x1000 && unit <= 0x109F));
              final shown = label.text.toPlainText();
              final where = '$name, chosen: ${chosen != null}: $shown';
              final lines = shown.split('\n');
              expect(lines.length, lessThanOrEqualTo(key == EntryFormPage.moreKey ? 1 : 2), reason: where);
              expect(label.didExceedMaxLines, isFalse, reason: where);
              expect(label.getMaxIntrinsicWidth(double.infinity), lessThanOrEqualTo(label.size.width + 0.5),
                  reason: 'broken by the engine: $where');
              final breaks = LineBreaks(name);
              final ends = [...breaks.spaces, ...breaks.syllables, name.length];
              // Where each line ends in the name.
              var at = 0;
              for (final line in lines) {
                final part = line.replaceAll('…', '');
                expect(name.startsWith(part, at), isTrue, reason: where);
                at += part.length;
                if (at < name.length && name[at] == ' ') at++;
                expect(ends, contains(at), reason: where);
              }
              if (!shown.endsWith('…')) expect(at, name.length, reason: where);
              expect(name.length > 20 || !shown.contains('…'), isTrue, reason: 'cut off: $where');
            }
          }
        }
      });
    }
  }

  group('typing an amount', () {
    test('digits, 000, and the last one away', () {
      expect(_type('4 5 000'), '45000');
      expect(_type('4 5 000 ⌫'), '4500');
      expect(_type('000'), '', reason: 'nothing on an empty amount');
      expect(_type('0 000'), '0');
      expect(_type('0 7'), '7');
      expect(_type('⌫'), '');
    });

    test('at most 12 digits; 000 fills up what is left', () {
      expect(_type('5', from: '123456789012'), '123456789012');
      expect(_type('000', from: '12345678901'), '123456789010');
    });

    test('the dot only where the currency has decimals, and no more than it has', () {
      expect(_type('4 .'), '4');
      expect(_type('. 5', decimals: 2), '0.5');
      expect(_type('1 . 2 3 4 .', decimals: 2), '1.23');
      expect(_type('⌫', from: '15.5'), '15', reason: 'no dot is left behind in kyat');
      expect(_type('⌫', from: '15.5', decimals: 2), '15.');
    });

    test('is shown with thousands', () {
      expect(shownAmount(''), '0');
      expect(shownAmount('1234567'), '1,234,567');
      expect(shownAmount('1234.5'), '1,234.5');
      expect(typedAmount('12.'), 12);
      expect(typedAmount(''), null);
      expect(trimAmountTo('12.345', Currency.usd), '12.34');
      expect(trimAmountTo('12.3', Currency.mmk), '12');
      expect(amountAsTyped(12.50, Currency.usd), '12.5');
    });
  });

  group('the tiles', () {
    test('are the likely ones until there are entries', () {
      expect(_names(usualCategories(categories: _categories, type: TransactionType.outflow)),
          ['Groceries', 'Restaurants', 'Taxi', 'Mobile Phone', 'Coffee & Snacks', 'Electricity', 'Fuel']);
    });

    test('are found by their key when an admin has renamed them', () {
      SubCategory keyed(String id, String name, String? key) => SubCategory(id: id, name: name, key: key);
      final renamed = [
        _main('Food & Drinks', [
          keyed('a', 'Snacks', 'outflow:food_daily_living/fast_food'),
          keyed('r', 'Dining Out', 'outflow:food_daily_living/restaurants'),
          keyed('c', 'Tea Shop & Coffee', 'outflow:food_daily_living/coffee_snacks'),
          // An added one has no key.
          keyed('x', 'Taxi', null),
        ]),
        _main('Transportation', [keyed('t', 'Rides', 'outflow:transportation/taxi')]),
      ];
      expect(_names(usualCategories(categories: renamed, type: TransactionType.outflow, count: 3)),
          ['Dining Out', 'Rides', 'Tea Shop & Coffee']);
    });

    test('are the most used first, then the newest, then the likely ones', () {
      final usual = usualCategories(categories: _categories, type: TransactionType.outflow, recent: [
        _entry('Health', 'Pharmacy', 'p', 3),
        _entry('Transportation', 'Fuel', 'f', 5),
        // A renamed category is found by its id.
        _entry('Old', 'Old name', 'rent', 1),
        _entry('Old', 'Old name', 'rent', 2),
        // From an older server: by its names.
        _entry('Food & Daily Living', 'Coffee & Snacks', null, 4),
        // Not counted: another type, a move, and one that is gone.
        _entry('Transportation', 'Taxi', 't', 9, type: TransactionType.inflow),
        _entry('Transportation', 'Taxi', 't', 9, moveId: 'm'),
        _entry('Gone', 'Gone', 'gone', 9),
      ]);
      expect(_names(usual), ['Rent', 'Fuel', 'Coffee & Snacks', 'Pharmacy', 'Groceries', 'Restaurants', 'Taxi']);
    });

    test('are the first of each group when none is known', () {
      final other = [
        _main('A', [_sub('1', 'One'), _sub('2', 'Two')]),
        _main('B', [_sub('3', 'Three')]),
      ];
      expect(_names(usualCategories(categories: other, type: TransactionType.outflow)), ['One', 'Three']);
    });

    test('a chosen one that is not there takes the last place', () {
      final usual = usualCategories(categories: _categories, type: TransactionType.outflow);
      const pharmacy = CategoryPick(main: 'Health', sub: 'Pharmacy', id: 'p');
      expect(_names(shownTiles(usual, pharmacy, 3)), ['Groceries', 'Restaurants', 'Pharmacy']);
      expect(_names(shownTiles(usual, usual[1], 3)), ['Groceries', 'Restaurants', 'Taxi']);
      expect(_names(shownTiles(const [], pharmacy, 3)), ['Pharmacy']);
    });
  });

  group('the page', () {
    testWidgets('has two rows of tiles on usual phones and one on a small one; keypad and Save are in sight',
        (tester) async {
      for (final (size, tiles) in [
        (const Size(390, 844), 7),
        (const Size(412, 800), 7), // most Android phones: about 750 without the bars
        (const Size(360, 768), 7),
        (const Size(360, 720), 7),
        (const Size(360, 640), 3),
      ]) {
        await _pump(tester, const _Form(start: '4500'), size: size);
        expect(tester.takeException(), isNull, reason: '$size');
        expect(_tiles(tester), tiles, reason: '$size');
        expect(find.byType(Scrollable), findsNothing, reason: '$size');
        expect(tester.getRect(find.byKey(EntryFormPage.saveKey)).bottom, lessThanOrEqualTo(size.height - 24));
      }
    });

    testWidgets('makes room for a failed save without losing the label or a row', (tester) async {
      await _pump(
        tester,
        const _Form(
          notice: EntryNotice(kind: EntryNoticeKind.error, icon: Icons.error_outline_rounded, text: 'Failed', actionLabel: 'Try Again'),
        ),
      );
      expect(find.text('Category'), findsOneWidget);
      expect(_tiles(tester), 7);
    });

    testWidgets('a long message on a small phone: the amount, the keypad and Save stay', (tester) async {
      await _pump(
        tester,
        _Form(
          family: true,
          start: '4500',
          notice: EntryNotice(
            kind: EntryNoticeKind.error,
            icon: Icons.error_outline_rounded,
            text: 'The server could not be reached, and this is quite a long message about it.',
            actionLabel: 'Try Again',
          ),
        ),
        size: const Size(360, 640),
      );
      await tester.pump();
      for (final what in [
        find.byKey(const ValueKey('amount-display')),
        find.text('Try Again'),
        find.byKey(const ValueKey('keypad-1')),
        find.byKey(EntryFormPage.saveKey),
      ]) {
        expect(what.hitTestable(), findsOneWidget);
      }
      await tester.drag(find.byKey(const ValueKey('category-tile-g')), const Offset(0, -400));
      await tester.pump();
      expect(find.text('Note').hitTestable(), findsOneWidget);
      expect(find.byKey(const ValueKey('amount-display')).hitTestable(), findsOneWidget);
    });

    for (final size in const [Size(320, 568), Size(360, 640), Size(390, 844), Size(800, 360)]) {
      for (final language in ['en', 'my']) {
        testWidgets('a save without an answer: the message and Try Again are in sight, $size $language', (tester) async {
          final l = AppLocalizations(Locale(language));
          for (final scale in [1.0, 1.3, 2.0]) {
            for (final family in [false, true]) {
              final where = '$size x$scale $language, family: $family';
              var tries = 0;
              await _pump(
                tester,
                _Form(
                  family: family,
                  start: '4500',
                  notice: EntryNotice(
                    kind: EntryNoticeKind.error,
                    icon: Icons.error_outline_rounded,
                    text: l.saveMaybeStored,
                    actionLabel: l.tryAgain,
                    onAction: () => tries++,
                  ),
                ),
                size: size,
                scale: scale,
                language: language,
              );
              await tester.pumpAndSettle();
              expect(tester.takeException(), isNull, reason: where);
              // Its beginning; it may be longer than the page in the wide font
              // of the tests, and scrolls inside its box then.
              final message = tester.getRect(find.text(l.saveMaybeStored));
              expect(message.top, greaterThanOrEqualTo(tester.getRect(find.byType(AppBar)).bottom), reason: where);
              await tester.tapAt(message.topLeft + const Offset(4, 4));
              expect(find.text(l.tryAgain).hitTestable(), findsOneWidget, reason: where);
              expect(find.byKey(const ValueKey('amount-display')).hitTestable(), findsOneWidget, reason: where);
              await tester.tap(find.text(l.tryAgain));
              expect(tries, 1, reason: where);
              // And while the amount is typed.
              final key = find.byKey(const ValueKey('keypad-5'));
              await tester.ensureVisible(key);
              await tester.pumpAndSettle();
              await tester.tap(key);
              await tester.pumpAndSettle();
              expect(find.text('45,005').hitTestable(), findsOneWidget, reason: where);
            }
          }
        });
      }
    }

    testWidgets('fits everywhere: small, wide and low, large text, Myanmar, with every line', (tester) async {
      for (final size in const [Size(320, 568), Size(360, 640), Size(390, 844), Size(440, 1000), Size(800, 360)]) {
        for (final scale in [1.0, 1.3, 2.0]) {
          for (final language in ['en', 'my']) {
            for (final form in [
              const _Form(start: '123456789012'),
              const _Form(family: true, start: '4500'),
              const _Form(amountError: 'Please enter an amount', categoryError: 'Choose a category'),
              const _Form(
                family: true,
                notice: EntryNotice(
                  kind: EntryNoticeKind.error,
                  icon: Icons.error_outline_rounded,
                  text: 'The server could not be reached, and this is quite a long message about it.',
                  actionLabel: 'Try Again',
                ),
              ),
              _Form(notice: EntryNotice(kind: EntryNoticeKind.info, text: '2 entries', value: '-Ks7,000', onTap: () {})),
            ]) {
              await _pump(tester, form, size: size, scale: scale, language: language);
              expect(tester.takeException(), isNull, reason: '$size x$scale $language');
              final save = find.byKey(EntryFormPage.saveKey, skipOffstage: false);
              await tester.ensureVisible(save);
              await tester.pump();
              expect(tester.getRect(save).bottom, lessThanOrEqualTo(size.height - 23), reason: '$size x$scale $language');
              // Upright, the amount and all of the keypad are seen together.
              if (size.height > size.width && scale < 2) {
                expect(find.byKey(const ValueKey('amount-display')).hitTestable(), findsOneWidget);
                expect(find.byKey(const ValueKey('keypad-1')).hitTestable(), findsOneWidget);
              }
            }
          }
        }
      }
    });

    testWidgets('a tile is picked with one tap, and one from the list takes the last place', (tester) async {
      await _pump(tester, const _Form());
      await tester.tap(find.text('Taxi'));
      await tester.pump();
      expect(
        tester.getSemantics(find.byKey(const ValueKey('category-tile-t'))),
        matchesSemantics(
          label: 'Taxi', isButton: true, hasSelectedState: true, isSelected: true, hasEnabledState: true, isEnabled: true, hasTapAction: true, //
        ),
      );
      await tester.tap(find.byKey(EntryFormPage.moreKey));
      await tester.pump();
      expect(find.byKey(const ValueKey('category-tile-p')), findsOneWidget);
      expect(find.text('Fuel'), findsNothing);
      await tester.tap(find.text('Taxi'));
      await tester.pump();
      expect(find.text('Fuel'), findsOneWidget);
    });

    testWidgets('000 stands where the dot is, for a currency without decimals', (tester) async {
      await _pump(tester, const _Form());
      expect(find.byKey(const ValueKey('keypad-000')), findsOneWidget);
      expect(find.byKey(const ValueKey('keypad-.')), findsNothing);
      await _pump(tester, const _Form(currency: Currency.usd));
      expect(find.byKey(const ValueKey('keypad-000')), findsNothing);
      expect(find.byKey(const ValueKey('keypad-.')), findsOneWidget);
    });
  });

  group("a computer's keyboard", () {
    testWidgets('types the amount and saves', (tester) async {
      await _pump(tester, const _Form(currency: Currency.usd));
      for (final key in [
        LogicalKeyboardKey.digit4,
        LogicalKeyboardKey.numpad5,
        LogicalKeyboardKey.period,
        LogicalKeyboardKey.digit2,
        LogicalKeyboardKey.digit9,
        LogicalKeyboardKey.backspace,
      ]) {
        await tester.sendKeyEvent(key);
      }
      await tester.pump();
      expect(find.text('45.2'), findsOneWidget);
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pump();
      expect(find.text('Save 1'), findsOneWidget);
    });

    testWidgets('leaves a shortcut alone, and types nothing while saving', (tester) async {
      await _pump(tester, const _Form());
      await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.digit1);
      await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
      await tester.pump();
      expect(tester.widget<EntryFormPage>(find.byType(EntryFormPage)).amountText, '');
      await _pump(tester, const _Form(saving: true));
      await tester.sendKeyEvent(LogicalKeyboardKey.digit1);
      await tester.pump();
      expect(tester.widget<EntryFormPage>(find.byType(EntryFormPage)).amountText, '');
    });

    testWidgets('types nothing while a panel is open, and goes on after it', (tester) async {
      await _pump(tester, const _Form());
      final context = tester.element(find.byType(EntryFormPage));
      showDialog<void>(context: context, builder: (_) => const AlertDialog(content: TextField(autofocus: true)));
      await tester.pumpAndSettle();
      await tester.sendKeyEvent(LogicalKeyboardKey.digit1);
      Navigator.pop(context);
      await tester.pumpAndSettle();
      expect(tester.widget<EntryFormPage>(find.byType(EntryFormPage)).amountText, '');
      await tester.sendKeyEvent(LogicalKeyboardKey.digit2);
      await tester.pump();
      expect(tester.widget<EntryFormPage>(find.byType(EntryFormPage)).amountText, '2');
    });
  });
}
