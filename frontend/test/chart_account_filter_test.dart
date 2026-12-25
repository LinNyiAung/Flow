import 'dart:async';
import 'dart:convert';

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/screens/charts/inflow_analytics_screen.dart';
import 'package:frontend/screens/charts/outflow_analytics_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The account button and the list by account on the two analytics screens.

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

class _Auth extends AuthProvider {
  @override
  Currency get defaultCurrency => Currency.mmk;
}

class _Books extends BookModeProvider {
  _Books(this._family);
  bool _family;
  @override
  bool get isFamily => _family;
  void show({required bool family}) {
    _family = family;
    notifyListeners();
  }
}

Map<String, dynamic> _account(String id, String name, {String currency = 'mmk', bool archived = false}) =>
    {'id': id, 'name': name, 'kind': 'cash', 'currency': currency, 'archived': archived};

final _twoCurrencies = [
  _account('cash', 'Cash'),
  _account('kbz', 'KBZPay'),
  _account('idle', 'Idle'),
  _account('usd1', 'Dollars', currency: 'usd'),
  _account('usd2', 'Old dollars', currency: 'usd', archived: true),
];

/// What `GET /api/accounts` answers, and whether it fails.
late List<Map<String, dynamic>> _served;
late bool _serverDown;
late int _accountCalls;

/// Holds the answer of the account list, or of the next download, until
/// completed.
Completer<void>? _accountGate;
Completer<void>? _downloadGate;

/// Whether downloads fail, and whether there is also a kyat entry of today.
late bool _downloadFails;
late bool _entryToday;

final _server = MockClient((request) async {
  // The pages read other things too (the category icons).
  if (request.url.path != '/api/accounts') return http.Response('{}', 404);
  _accountCalls++;
  await _accountGate?.future;
  if (_serverDown) return http.Response(jsonEncode({'detail': 'down'}), 500);
  return http.Response(jsonEncode({'accounts': _served}), 200,
      headers: {'content-type': 'application/json; charset=utf-8'});
});

typedef _Entry = (String? account, String category, double amount, int monthsAgo);

const List<_Entry> _kyat = [
  ('cash', 'Food', 1000, 0),
  ('kbz', 'Transport', 3000, 0),
  ('kbz', 'Food', 500, 0),
  ('someone-elses', 'Food', 200, 0),
  (null, 'Food', 100, 0),
  ('cash', 'Food', 400, 1),
];

const List<_Entry> _dollars = [('usd1', 'Food', 7, 0), ('usd2', 'Food', 3, 0)];

/// Legs of a move of each kind, on accounts that have entries.
const _moves = [('cash', 'own_accounts'), ('kbz', 'family_wallet'), ('cash', 'family_payment')];

late List<_Entry> _mmkEntries;
late int _downloads;

/// The first day the latest download asked for.
DateTime? _from;

Future<List<Transaction>> _loader({
  int limit = 50,
  int skip = 0,
  TransactionType? type,
  DateTime? startDate,
  DateTime? endDate,
  Currency? currency,
}) async {
  _downloads++;
  _from = startDate;
  final now = DateTime.now();
  final gate = _downloadGate;
  _downloadGate = null;
  if (gate != null) await gate.future;
  if (_downloadFails) throw Exception('no connection');
  return [
    if (_entryToday && currency == Currency.mmk)
      Transaction(
        id: 'today',
        bookId: 'u1',
        type: type!,
        mainCategory: 'Food',
        subCategory: 'Other',
        date: now,
        amount: 50,
        currency: currency!,
        accountId: 'cash',
        createdAt: now,
        updatedAt: now,
      ),
    for (final (i, m) in _moves.indexed)
      Transaction(
        id: 'm$i',
        bookId: 'u1',
        type: type!,
        mainCategory: 'Transfer',
        subCategory: 'Other',
        date: DateTime(now.year, now.month, 1, 12),
        amount: 10000,
        currency: currency!,
        accountId: m.$1,
        moveId: 'move$i',
        moveKind: m.$2,
        createdAt: now,
        updatedAt: now,
      ),
    for (final (i, e) in (currency == Currency.mmk ? _mmkEntries : _dollars).indexed)
      Transaction(
        id: 't$i',
        bookId: 'u1',
        type: type!,
        mainCategory: e.$2,
        subCategory: 'Other',
        date: DateTime(now.year, now.month - e.$4, 1, 12),
        amount: e.$3,
        currency: currency!,
        accountId: e.$1,
        createdAt: now,
        updatedAt: now,
      ),
  ];
}

late ThemeData _theme;
late ThemeData _dark;

Future<AccountProvider> _pump(
  WidgetTester tester, {
  required bool outflow,
  _Books? books,
  bool withAccounts = true,
  AccountProvider? accounts,
  double width = 400,
  double scale = 1,
  String lang = 'en',
  ThemeData? theme,
}) async {
  tester.view.physicalSize = Size(width * 3, 2400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  final provider = accounts ?? AccountProvider();
  await tester.pumpWidget(const SizedBox());
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => _Auth()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
      if (withAccounts) ChangeNotifierProvider<AccountProvider>.value(value: provider),
      if (books != null) ChangeNotifierProvider<BookModeProvider>.value(value: books),
    ],
    child: MaterialApp(
      locale: Locale(lang),
      theme: theme ?? _theme,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: outflow
          ? const OutflowAnalyticsScreen(transactionLoader: _loader)
          : const InflowAnalyticsScreen(transactionLoader: _loader),
    ),
  ));
  await tester.pumpAndSettle();
  return provider;
}

final _button = find.byKey(const ValueKey('account-filter'));
final _card = find.byKey(const ValueKey('by-account-card'));
Finder _row(String id) => find.byKey(ValueKey('by-account-row-$id'));

Finder _in(Finder parent, String text) => find.descendant(of: parent, matching: find.text(text));

/// The total, the number of entries and the average.
void _expectHero(String total, String count, String average) {
  final hero = find.byType(HeroCard);
  // With nothing to show, the total and the average read the same.
  expect(_in(hero, total), findsNWidgets(total == average ? 2 : 1), reason: 'total $total');
  expect(_in(hero, count), findsOneWidget, reason: 'count $count');
  expect(_in(hero, average), findsNWidgets(total == average ? 2 : 1), reason: 'average $average');
}

double _barTotal(WidgetTester tester) => tester
    .widget<BarChart>(find.byType(BarChart))
    .data
    .barGroups
    .fold(0.0, (sum, group) => sum + group.barRods.single.toY);

Future<void> _tap(WidgetTester tester, Finder target) async {
  await tester.ensureVisible(target);
  await tester.pumpAndSettle();
  await tester.tap(target);
  await tester.pumpAndSettle();
}

/// Picks an option in the account button's sheet (null: all accounts).
Future<void> _choose(WidgetTester tester, String? id) async {
  await _tap(tester, _button);
  await _tap(tester, find.byKey(ValueKey('account-option-${id ?? 'all'}')));
}

/// An account list that was read before the page opens.
Future<AccountProvider> _loaded(WidgetTester tester) async {
  final accounts = AccountProvider();
  await tester.runAsync(accounts.load);
  _accountCalls = 0;
  return accounts;
}

Future<void> _refresh(WidgetTester tester) async {
  final done = tester.widget<RefreshIndicator>(find.byType(RefreshIndicator)).onRefresh();
  await tester.pumpAndSettle();
  await done;
}

/// Picks today in the calendar behind the date card labelled [label].
Future<void> _pickDate(WidgetTester tester, String label) async {
  await _tap(tester, find.text(label));
  await _tap(tester, find.descendant(of: find.byType(DatePickerDialog), matching: find.byType(TextButton)).last);
}

double _contrast(Color a, Color b) {
  final one = a.computeLuminance(), other = b.computeLuminance();
  return (one > other ? one + 0.05 : other + 0.05) / (one > other ? other + 0.05 : one + 0.05);
}

Future<void> _chooseCurrency(WidgetTester tester, String code) async {
  await _tap(tester, find.byIcon(Icons.currency_exchange_rounded));
  await _tap(tester, find.descendant(of: find.byType(BottomSheet), matching: find.textContaining(code)));
}

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() {
      _theme = AppTheme.light;
      _dark = AppTheme.dark;
      for (final weight in FontWeight.values) {
        AppTheme.money(28, weight: weight);
      }
    }, (error, _) {
      if (!'$error'.contains('Manrope')) throw error;
    });
    await Future<void>.delayed(const Duration(milliseconds: 300));
    final myanmar = FontLoader('NotoSansMyanmar')
      ..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Regular.ttf'))
      ..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Bold.ttf'));
    await myanmar.load();
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    ApiService.httpClientOverride = _server;
    _served = _twoCurrencies;
    _serverDown = false;
    _accountCalls = 0;
    _mmkEntries = _kyat;
    _downloads = 0;
    _accountGate = null;
    _downloadGate = null;
    _downloadFails = false;
    _entryToday = false;
  });
  tearDown(() => ApiService.httpClientOverride = null);

  for (final outflow in [true, false]) {
    final screen = outflow ? 'Outflow' : 'Inflow';

    testWidgets('$screen: the list is largest first and adds up to the total', (tester) async {
      await _pump(tester, outflow: outflow);
      _expectHero('Ks5,200', '6', 'Ks867');
      expect(_in(_card, outflow ? 'Paid from' : 'Received into'), findsOneWidget);
      for (final (id, name, amount, share) in [
        ('kbz', 'KBZPay', 'Ks3,500', '67%'),
        ('cash', 'Cash', 'Ks1,400', '27%'),
        // Not on an account of the person's: unknown or none.
        ('other', 'Other', 'Ks300', '6%'),
      ]) {
        expect(_in(_row(id), name), findsOneWidget, reason: name);
        expect(_in(_row(id), amount), findsOneWidget, reason: name);
        expect(_in(_row(id), share), findsOneWidget, reason: name);
      }
      expect(tester.getTopLeft(_row('kbz')).dy, lessThan(tester.getTopLeft(_row('cash')).dy));
      expect(tester.getTopLeft(_row('cash')).dy, lessThan(tester.getTopLeft(_row('other')).dy));
      // Nothing for an account without an amount, or of another currency.
      expect(_row('idle'), findsNothing);
      expect(_row('usd1'), findsNothing);
      // Spoken with what the share is of.
      expect(find.bySemanticsLabel(RegExp(outflow ? '67% of spending' : '67% of income')), findsOneWidget);
    });

    testWidgets('$screen: choosing an account narrows everything without a new download', (tester) async {
      await _pump(tester, outflow: outflow);
      expect(_in(_button, 'All accounts'), findsOneWidget);
      expect(_barTotal(tester), 5200);

      await _choose(tester, 'cash');
      _expectHero('Ks1,400', '2', 'Ks700');
      expect(_barTotal(tester), 1400);
      expect(find.text('Transport'), findsNothing);
      expect(find.text('Food'), findsWidgets);
      expect(_in(_button, 'Cash'), findsOneWidget);
      expect(_card, findsNothing);

      // Another period of the same entries: still no download, even for an
      // account with nothing to show.
      await _choose(tester, 'idle');
      _expectHero('Ks0', '0', 'Ks0');
      await _tap(tester, find.text('Yearly'));
      await _tap(tester, find.text('Monthly'));
      expect(_downloads, 1);

      await _choose(tester, null);
      _expectHero('Ks5,200', '6', 'Ks867');
      expect(_card, findsOneWidget);
      expect(_downloads, 1);
    });

    testWidgets('$screen: a tap on a row chooses the account; "Other" cannot be chosen', (tester) async {
      await _pump(tester, outflow: outflow);
      await tester.ensureVisible(_row('other'));
      await tester.tap(_row('other'), warnIfMissed: false);
      await tester.pumpAndSettle();
      _expectHero('Ks5,200', '6', 'Ks867');

      await _tap(tester, _row('kbz'));
      _expectHero('Ks3,500', '2', 'Ks1,750');
      expect(_in(_button, 'KBZPay'), findsOneWidget);
      await _tap(tester, _button);
      expect(find.byKey(const ValueKey('account-option-other')), findsNothing);
      expect(find.byKey(const ValueKey('account-option-usd1')), findsNothing);
      expect(find.byKey(const ValueKey('account-option-idle')), findsOneWidget);
      expect(_downloads, 1);
    });

    testWidgets('$screen: another currency goes back to all accounts', (tester) async {
      await _pump(tester, outflow: outflow);
      await _choose(tester, 'cash');
      await _chooseCurrency(tester, 'USD');
      expect(_in(_button, 'All accounts'), findsOneWidget);
      _expectHero(r'$10.00', '2', r'$5.00');
      // The archived account counts, and can be chosen.
      expect(_in(_row('usd2'), 'Old dollars'), findsOneWidget);
      await _chooseCurrency(tester, 'MMK');
      expect(_in(_button, 'All accounts'), findsOneWidget);
      _expectHero('Ks5,200', '6', 'Ks867');
    });

    testWidgets('$screen: a chosen account that is gone, or the family book, ends the choice', (tester) async {
      final books = _Books(false);
      final accounts = await _pump(tester, outflow: outflow, books: books);
      await _choose(tester, 'kbz');
      _served = [for (final a in _twoCurrencies) if (a['id'] != 'kbz') a];
      await accounts.load();
      await tester.pumpAndSettle();
      expect(_in(_button, 'All accounts'), findsOneWidget);
      _expectHero('Ks5,200', '6', 'Ks867');
      // What was on it counts under "Other" now.
      expect(_in(_row('other'), 'Ks3,800'), findsOneWidget);

      await _choose(tester, 'cash');
      books.show(family: true);
      await tester.pumpAndSettle();
      _expectHero('Ks5,200', '6', 'Ks867');
      expect(_button, findsNothing);
      expect(_card, findsNothing);
    });

    testWidgets('$screen: nothing by account in the family book or with one account', (tester) async {
      await _pump(tester, outflow: outflow, books: _Books(true));
      _expectHero('Ks5,200', '6', 'Ks867');
      expect(_button, findsNothing);
      expect(_card, findsNothing);
      expect(_accountCalls, 0);

      _served = [_account('cash', 'Cash'), _account('usd1', 'Dollars', currency: 'usd')];
      await _pump(tester, outflow: outflow);
      _expectHero('Ks5,200', '6', 'Ks867');
      expect(_button, findsNothing);
      expect(_card, findsNothing);
    });

    testWidgets('$screen: the page works as before without the accounts', (tester) async {
      _serverDown = true;
      await _pump(tester, outflow: outflow);
      _expectHero('Ks5,200', '6', 'Ks867');
      expect(_button, findsNothing);
      expect(_card, findsNothing);

      await _pump(tester, outflow: outflow, withAccounts: false);
      _expectHero('Ks5,200', '6', 'Ks867');
      expect(_button, findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('$screen: one row is no list, and the button stays', (tester) async {
      _mmkEntries = const [('cash', 'Food', 1000, 0), ('cash', 'Food', 400, 1)];
      await _pump(tester, outflow: outflow);
      expect(_card, findsNothing);
      expect(_button, findsOneWidget);
    });

    testWidgets('$screen: an account list already loaded is not read again', (tester) async {
      // Every entry's account is in the list.
      _mmkEntries = const [('cash', 'Food', 1000, 0), (null, 'Food', 100, 0)];
      final accounts = await _loaded(tester);
      await _pump(tester, outflow: outflow, accounts: accounts);
      expect(_button, findsOneWidget);
      expect(_accountCalls, 0);
    });

    testWidgets('$screen: an account that is gone while the sheet is open cannot be chosen', (tester) async {
      final accounts = await _pump(tester, outflow: outflow);
      await _tap(tester, _button);
      _served = [for (final a in _twoCurrencies) if (a['id'] != 'kbz') a];
      await tester.runAsync(accounts.load);
      await _tap(tester, find.byKey(const ValueKey('account-option-kbz')));
      expect(_in(_button, 'All accounts'), findsOneWidget);
      _expectHero('Ks5,200', '6', 'Ks867');
      expect(_card, findsOneWidget);
    });

    testWidgets('$screen: the chosen row of the sheet can be read, light and dark', (tester) async {
      for (final theme in [_theme, _dark]) {
        await _pump(tester, outflow: outflow, theme: theme);
        await _chooseCurrency(tester, 'USD');
        await _choose(tester, 'usd2');
        await _tap(tester, _button);
        final row = find.byKey(const ValueKey('account-option-usd2'));
        final sheet = theme.bottomSheetTheme.backgroundColor ?? theme.colorScheme.surface;
        for (final text in ['Old dollars', 'Archived']) {
          final colour = tester
              .renderObject<RenderParagraph>(find.descendant(of: _in(row, text), matching: find.byType(RichText)))
              .text
              .style!
              .color!;
          expect(_contrast(colour, sheet), greaterThanOrEqualTo(4.5), reason: '$text, ${theme.brightness}');
        }
      }
    });

    testWidgets('$screen: a slower, older download does not replace a newer one', (tester) async {
      await _pump(tester, outflow: outflow);
      for (final fails in [false, true]) {
        final held = Completer<void>();
        _downloadGate = held;
        // Dollars are still being read when kyat is chosen again. The spinner
        // never settles, so the frames are stepped.
        Future<void> step() async {
          await tester.pump();
          await tester.pump(const Duration(seconds: 1));
        }

        for (final code in ['USD', 'MMK']) {
          await tester.tap(find.byIcon(Icons.currency_exchange_rounded));
          await step();
          await tester.tap(find.descendant(of: find.byType(BottomSheet), matching: find.textContaining(code)));
          await step();
        }
        await tester.pumpAndSettle();
        _expectHero('Ks5,200', '6', 'Ks867');
        fails ? held.completeError(Exception('old and gone')) : held.complete();
        await tester.pumpAndSettle();
        _expectHero('Ks5,200', '6', 'Ks867');
        expect(find.byType(SnackBar), findsNothing);
      }
    });

    testWidgets('$screen: back to Custom with both dates set loads that range', (tester) async {
      await _pump(tester, outflow: outflow);
      await _tap(tester, find.text('Custom'));
      await _pickDate(tester, 'Start Date');
      await _pickDate(tester, 'End Date');
      await _tap(tester, find.text('Monthly'));
      final before = _downloads;
      final today = DateUtils.dateOnly(DateTime.now());
      await _tap(tester, find.text('Custom'));
      expect(_downloads, before + 1);
      expect(_from, today);
    });

    testWidgets('$screen: the button says what it is and what is chosen', (tester) async {
      final handle = tester.ensureSemantics();
      await _pump(tester, outflow: outflow);
      for (final (id, label) in [(null, 'Account: All accounts'), ('kbz', 'Account: KBZPay')]) {
        if (id != null) await _choose(tester, id);
        final node = find.bySemanticsLabel(label);
        expect(node, findsOneWidget);
        expect(tester.getSemantics(node), containsSemantics(isButton: true, hasTapAction: true));
      }
      handle.dispose();
    });

    testWidgets('$screen: long names in the list are shown in full', (tester) async {
      // 40 characters each, different only at the end.
      const names = ['Savings for the house at the KBZ bank 01', 'Savings for the house at the KBZ bank 02'];
      _served = [_account('cash', names[0]), _account('kbz', names[1])];
      await _pump(tester, outflow: outflow, width: 320, scale: 2);
      for (final (id, name) in [('cash', names[0]), ('kbz', names[1])]) {
        final text = _in(_row(id), name);
        await tester.ensureVisible(text);
        final drawn = tester.renderObject<RenderParagraph>(find.descendant(of: text, matching: find.byType(RichText)));
        expect(drawn.didExceedMaxLines, isFalse, reason: name);
        expect(drawn.size.height, greaterThanOrEqualTo(drawn.getMaxIntrinsicHeight(drawn.size.width) - 0.5),
            reason: name);
      }
    });

    testWidgets('$screen: after a failed currency change nothing of the old currency is shown', (tester) async {
      await _pump(tester, outflow: outflow);
      _downloadFails = true;
      await _chooseCurrency(tester, 'USD');
      expect(find.byType(SnackBar), findsOneWidget);
      _expectHero(r'$0.00', '0', r'$0.00');
      expect(find.byType(BarChart), findsNothing);
      expect(_card, findsNothing);

      // The next period tap reads them.
      _downloadFails = false;
      await _tap(tester, find.text('Yearly'));
      expect(_downloads, 3);
      _expectHero(r'$10.00', '2', r'$5.00');
    });

    testWidgets('$screen: a currency chosen before the Custom dates shows nothing of the old one', (tester) async {
      await _pump(tester, outflow: outflow);
      await _tap(tester, find.text('Custom'));
      await _chooseCurrency(tester, 'USD');
      _expectHero(r'$0.00', '0', r'$0.00');
      expect(_downloads, 1);
    });

    testWidgets('$screen: a Custom range that fails to load shows nothing of all time', (tester) async {
      await _pump(tester, outflow: outflow);
      await _tap(tester, find.text('Custom'));
      await _pickDate(tester, 'Start Date');
      _downloadFails = true;
      await _pickDate(tester, 'End Date');
      _expectHero('Ks0', '0', 'Ks0');
    });

    testWidgets('$screen: Monthly that fails after Custom does not keep the range, and Yearly reads again',
        (tester) async {
      _entryToday = true;
      await _pump(tester, outflow: outflow);
      await _tap(tester, find.text('Custom'));
      await _pickDate(tester, 'Start Date');
      await _pickDate(tester, 'End Date');
      _downloadFails = true;
      await _tap(tester, find.text('Monthly'));
      _expectHero('Ks0', '0', 'Ks0');
      _downloadFails = false;
      final before = _downloads;
      await _tap(tester, find.text('Yearly'));
      expect(_downloads, before + 1);
      _expectHero('Ks5,250', '7', 'Ks750');
    });

    testWidgets('$screen: a failed refresh of the same currency and range keeps the figures', (tester) async {
      _entryToday = true;
      await _pump(tester, outflow: outflow);
      _downloadFails = true;
      await _refresh(tester);
      expect(find.byType(SnackBar), findsOneWidget);
      _expectHero('Ks5,250', '7', 'Ks750');

      _downloadFails = false;
      await _tap(tester, find.text('Custom'));
      await _pickDate(tester, 'Start Date');
      await _pickDate(tester, 'End Date');
      final hero = find.descendant(of: find.byType(HeroCard), matching: find.byType(Text));
      final shown = [for (final t in tester.widgetList<Text>(hero)) t.data];
      _downloadFails = true;
      await _refresh(tester);
      expect([for (final t in tester.widgetList<Text>(hero)) t.data], shown);
    });

    testWidgets('$screen: another period during a download does not start a second one', (tester) async {
      await _pump(tester, outflow: outflow);
      final held = Completer<void>();
      _downloadGate = held;
      // The spinner never settles.
      Future<void> step() async {
        await tester.pump();
        await tester.pump(const Duration(seconds: 1));
      }

      await tester.tap(find.byIcon(Icons.currency_exchange_rounded));
      await step();
      await tester.tap(find.descendant(of: find.byType(BottomSheet), matching: find.textContaining('USD')));
      await step();
      await tester.tap(find.text('Yearly'));
      await step();
      expect(_downloads, 2);
      held.complete();
      await tester.pumpAndSettle();
      _expectHero(r'$10.00', '2', r'$5.00');
    });

    testWidgets('$screen: Daily, Monthly and Yearly download nothing', (tester) async {
      await _pump(tester, outflow: outflow);
      for (final period in ['Daily', 'Yearly', 'Monthly']) {
        await _tap(tester, find.text(period));
        _expectHero('Ks5,200', '6', 'Ks867');
      }
      expect(_downloads, 1);
    });

    testWidgets('$screen: pull to refresh reads the accounts again, even during another read', (tester) async {
      // Every entry's account is in the list.
      _mmkEntries = const [('cash', 'Food', 1000, 0), ('kbz', 'Food', 500, 0)];
      final accounts = await _pump(tester, outflow: outflow);
      expect(_accountCalls, 1);
      _served = [..._twoCurrencies, _account('wave', 'WavePay')];
      await _refresh(tester);
      expect(_accountCalls, 2);
      expect(_downloads, 2);
      await _tap(tester, _button);
      expect(find.byKey(const ValueKey('account-option-wave')), findsOneWidget);
      await _tap(tester, find.byKey(const ValueKey('account-option-all')));

      final held = Completer<void>();
      _accountGate = held;
      final running = accounts.load();
      final done = tester.widget<RefreshIndicator>(find.byType(RefreshIndicator)).onRefresh();
      await tester.pump();
      expect(_accountCalls, 4);
      held.complete();
      await tester.pumpAndSettle();
      await running;
      await done;
    });

    testWidgets('$screen: an entry on an account not in the list reads the list once', (tester) async {
      // One account so far: the second was added somewhere else.
      _served = [_account('cash', 'Cash')];
      _mmkEntries = const [('cash', 'Food', 1000, 0), ('new', 'Food', 300, 0), ('ghost', 'Food', 100, 0)];
      final accounts = await _loaded(tester);
      // The dollar accounts too: their entries are read below.
      _served = [_account('cash', 'Cash'), _account('new', 'New wallet'), ..._twoCurrencies.skip(3)];
      await _pump(tester, outflow: outflow, accounts: accounts);
      expect(_accountCalls, 1);
      expect(_in(_row('new'), 'Ks300'), findsOneWidget);
      expect(_in(_row('other'), 'Ks100'), findsOneWidget);

      // "ghost" stays unknown, and is not asked about again.
      await _chooseCurrency(tester, 'USD');
      await _chooseCurrency(tester, 'MMK');
      expect(_accountCalls, 1);

      // Another unknown one is.
      _mmkEntries = const [('cash', 'Food', 1000, 0), ('later', 'Food', 300, 0), ('ghost', 'Food', 100, 0)];
      await _chooseCurrency(tester, 'USD');
      await _chooseCurrency(tester, 'MMK');
      expect(_accountCalls, 2);
    });

    testWidgets('$screen: "Other" stays while the list is read, and when that fails', (tester) async {
      _mmkEntries = const [('cash', 'Food', 1000, 0), ('new', 'Food', 300, 0)];
      final accounts = await _loaded(tester);
      final held = Completer<void>();
      _accountGate = held;
      await _pump(tester, outflow: outflow, accounts: accounts);
      expect(_accountCalls, 1);
      expect(_in(_row('other'), 'Ks300'), findsOneWidget);
      _serverDown = true;
      held.complete();
      await tester.pumpAndSettle();
      expect(_in(_row('other'), 'Ks300'), findsOneWidget);
      await _choose(tester, 'cash');
      _expectHero('Ks1,000', '1', 'Ks1,000');
      expect(_accountCalls, 1);
    });

    testWidgets('$screen: the family book never reads the accounts', (tester) async {
      final accounts = await _loaded(tester);
      await _pump(tester, outflow: outflow, accounts: accounts, books: _Books(true));
      await _refresh(tester);
      expect(_downloads, 2);
      expect(_accountCalls, 0);
    });

    for (final lang in ['en', 'my']) {
      testWidgets('$screen: the button and the list fit every phone and text size, $lang', (tester) async {
        const long = 'Savings for the house at the KBZ bank no';
        _served = [_account('cash', long), _account('kbz', 'KBZPay'), _account('idle', 'Idle')];
        _mmkEntries = const [
          ('cash', 'Food', 987654321000, 0),
          ('kbz', 'Food', 1, 0),
          (null, 'Food', 5000000, 0),
        ];
        final problems = <String>[];
        var at = '';
        final report = FlutterError.onError;
        FlutterError.onError = (details) => problems.add('$at: ${details.exceptionAsString().split('\n').first}');
        try {
          for (final width in [320.0, 360.0, 400.0]) {
            for (final scale in [1.0, 1.3, 2.0]) {
              for (final chosen in [false, true]) {
                at = '${width.toInt()} dp x$scale, chosen: $chosen';
                await _pump(tester, outflow: outflow, width: width, scale: scale, lang: lang);
                if (chosen) await _choose(tester, 'cash');
                final shown = chosen ? _button : _card;
                await tester.ensureVisible(shown);
                for (final text in find.descendant(of: shown, matching: find.byType(RichText)).evaluate()) {
                  final paragraph = text.renderObject! as RenderParagraph;
                  final drawn = paragraph.text.toPlainText();
                  final rect = MatrixUtils.transformRect(
                      paragraph.getTransformTo(null), Offset.zero & paragraph.size);
                  if (rect.left < -0.5 || rect.right > width + 0.5) problems.add('$at: "$drawn" leaves the screen');
                  if (RegExp(r'Ks\d').hasMatch(drawn) && paragraph.didExceedMaxLines) {
                    problems.add('$at: "$drawn" is cut');
                  }
                }
                if (!chosen) {
                  expect(_row('cash'), findsOneWidget, reason: at);
                  expect(_in(_row('kbz'), '<1%'), findsOneWidget, reason: at);
                }
              }
            }
          }
        } finally {
          FlutterError.onError = report;
        }
        expect(problems, isEmpty);
      });
    }
  }
}
