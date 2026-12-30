import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/spending_pace_card.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Home before its figures are there: it never says that there is no money.

/// What is in Recent, and how often the accounts were asked for.
List<Map<String, dynamic>> _recent = [];

/// The chat with Ko Toe Pwar so far: (who, what).
List<(String, String)> _chat = [];
int _accountReads = 0;

/// The server answers once this is completed; false: with an error.
late Completer<bool> _server;
double _held = 0;

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Future<http.Response> _serve(http.Request request) async {
  if (request.url.path == '/api/accounts') _accountReads++;
  if (!await _server.future) return _json({'detail': 'down'}, 500);
  return switch (request.url.path) {
    '/api/dashboard/balance' => _json({
        'currency': 'mmk',
        'balance': _held,
        'available_balance': _held,
        'total_inflow': _held,
        'total_outflow': 0,
      }),
    '/api/transactions' => _json(_recent),
    '/api/chat/history' => _json([
        for (final (role, content) in _chat)
          {'role': role, 'content': content, 'timestamp': '2026-12-29T10:00:00Z'},
      ]),
    '/api/goals' || '/api/budgets' => _json([]),
    '/api/accounts' => _json({
        'accounts': [
          for (final (id, name) in [('a', 'Cash'), ('b', 'KBZPay')])
            {'id': id, 'name': name, 'kind': 'cash', 'currency': 'mmk', 'opening_balance': 0, 'balance': 0,
              'position': 0, 'archived': false},
        ],
        'last_used': {},
      }),
    _ => _json({}),
  };
}

late TransactionProvider _money;

Future<void> _openHome(WidgetTester tester,
    {Locale locale = const Locale('en'), double width = 390, double text = 1, BookModeProvider? books}) async {
  tester.view.physicalSize = Size(width * 3, 2600 * 3);
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  _server = Completer<bool>(); // made here: it must belong to the test's own clock
  _money = TransactionProvider();
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      if (books != null) ChangeNotifierProvider<BookModeProvider>.value(value: books),
      ChangeNotifierProvider<TransactionProvider>.value(value: _money),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<ChatProvider>(create: (_) => ChatProvider()),
      ChangeNotifierProvider<InsightProvider>(create: (_) => InsightProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => NotificationProvider()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
    ],
    child: MaterialApp(
      locale: locale,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: const HomeScreen(),
    ),
  ));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 100));
}

Future<void> _answer(WidgetTester tester, bool ok) async {
  _server.complete(ok);
  for (var i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

final _zero = find.textContaining(RegExp(r'Ks\s?0'));
Finder _inHero(Finder finder) => find.descendant(of: find.byType(HeroCard), matching: finder);
Finder _inPace(Finder finder) => find.descendant(of: find.byType(SpendingPaceCard), matching: finder);

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 't'});
    _held = 0;
    _recent = [];
    _chat = [];
    _accountReads = 0;
    ApiService.httpClientOverride = MockClient(_serve);
    addTearDown(() => ApiService.httpClientOverride = null);
  });
  final en = AppLocalizations(const Locale('en'));

  testWidgets("the chat card shows his last answer without Markdown signs, and the person's words as typed",
      (tester) async {
    _chat = [('user', 'food?'), ('assistant', 'You spent **Ks 5,000** on food.\n\n- **Rice**')];
    await _openHome(tester);
    await _answer(tester, true);
    expect(find.text('You spent Ks 5,000 on food.\nRice'), findsOneWidget);
    expect(find.textContaining('**'), findsNothing);

    _chat = [('user', 'is 2 ** 3 = 8?')];
    await tester.pumpWidget(const SizedBox());
    await _openHome(tester);
    await _answer(tester, true);
    expect(find.text('is 2 ** 3 = 8?'), findsOneWidget);
  });

  testWidgets('the chat card greets in person only once the server said that there is no chat', (tester) async {
    final him = find.byWidgetPredicate((w) => w is Mascot && w.pose == MascotPose.aibuddyHappy);
    final face = find.byWidgetPredicate((w) => w is Mascot && w.pose == MascotPose.face);
    await _openHome(tester);
    expect(him, findsNothing, reason: 'still loading');
    expect(face, findsOneWidget);
    await _answer(tester, false);
    expect(him, findsNothing, reason: 'not known: it could not be read');
    expect(face, findsOneWidget);

    await tester.pumpWidget(const SizedBox());
    await _openHome(tester);
    await _answer(tester, true);
    expect(him, findsOneWidget);
    expect(face, findsNothing);

    // Read again (pull to refresh): he stays while it loads, and goes if it fails.
    _server = Completer<bool>();
    final chat = Provider.of<ChatProvider>(tester.element(find.byType(HomeScreen)), listen: false);
    unawaited(chat.loadChatHistory());
    await tester.pump(const Duration(milliseconds: 100));
    expect(chat.isLoading, isTrue);
    expect(him, findsOneWidget);
    await _answer(tester, false);
    expect(him, findsNothing);
    expect(face, findsOneWidget);
  });

  testWidgets('while the figures load it shows no zero and does not say that nothing was spent', (tester) async {
    _held = 5000;
    await _openHome(tester);
    expect(_zero, findsNothing);
    expect(find.textContaining(en.nothingSpent), findsNothing);
    final heroHeight = tester.getSize(find.byType(HeroCard)).height;
    final paceHeight = tester.getSize(find.byType(SpendingPaceCard)).height;

    await _answer(tester, true);
    expect(_inHero(find.text('Ks5,000')), findsWidgets);
    expect(_inPace(find.textContaining(en.nothingSpent)), findsOneWidget);
    expect(tester.getSize(find.byType(HeroCard)).height, moreOrLessEquals(heroHeight, epsilon: 0.5));
    expect(tester.getSize(find.byType(SpendingPaceCard)).height, moreOrLessEquals(paceHeight, epsilon: 0.5));
  });

  group('the accounts of the Recent rows', () {
    Map<String, dynamic> leg(String id, String type, String account) => {
          'id': id,
          'book_id': 'u1',
          'type': type,
          'main_category': 'Transfer',
          'sub_category': 'Transfer',
          'date': '2026-12-20T12:00:00',
          'amount': 100,
          'currency': 'mmk',
          'account_id': account,
          'move_id': 'm1',
          'move_kind': 'own_accounts',
          'created_at': '2026-12-20T12:00:00Z',
          'updated_at': '2026-12-20T12:00:00Z',
        };

    testWidgets('are read with the figures, once', (tester) async {
      _recent = [leg('l1', 'outflow', 'a'), leg('l2', 'inflow', 'b')];
      await _openHome(tester);
      await _answer(tester, true);
      expect(find.text('Cash → KBZPay'), findsWidgets);
      expect(find.text(en.moveBetweenMine), findsNothing);
      expect(_accountReads, 1);

      // Pulled down: they are there already.
      await tester.drag(find.byType(HeroCard), const Offset(0, 500));
      for (var i = 0; i < 20; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      expect(_accountReads, 1);
    });

    testWidgets('are not asked for in the family book', (tester) async {
      final books = BookModeProvider();
      await books.setMode(BookMode.family);
      addTearDown(() => ApiService.bookMode = BookMode.personal);
      await _openHome(tester, books: books);
      await _answer(tester, true);
      expect(_accountReads, 0);
    });
  });

  testWidgets('somebody who has nothing yet sees zero once that is known', (tester) async {
    await _openHome(tester);
    await _answer(tester, true);
    expect(_inHero(find.text('Ks0')), findsWidgets);
    expect(find.text(en.noTransactions), findsOneWidget);
  });

  testWidgets('a load that failed says neither zero, nothing spent nor no transactions; the next one can work',
      (tester) async {
    _held = 5000;
    await _openHome(tester);
    await _answer(tester, false);
    expect(_zero, findsNothing);
    expect(_inHero(find.text('—')), findsNWidgets(3));
    expect(_inPace(find.textContaining('—')), findsOneWidget);
    expect(find.textContaining(en.nothingSpent), findsNothing);
    expect(find.text(en.noTransactions), findsNothing);
    expect(find.text(en.homeLoadFailed), findsOneWidget);

    _server = Completer<bool>();
    await tester.tap(find.text(en.tryAgain));
    await tester.pump();
    expect(find.text(en.homeLoadFailed), findsNothing, reason: 'it is loading again');
    expect(find.text('—'), findsNothing);
    await _answer(tester, true);
    expect(_inHero(find.text('Ks5,000')), findsWidgets);
    expect(find.text('—'), findsNothing);
    expect(find.text(en.homeLoadFailed), findsNothing);
  });

  testWidgets('figures that are there stay while they are read again, also when that fails', (tester) async {
    _held = 5000;
    await _openHome(tester);
    await _answer(tester, true);
    _server = Completer<bool>();
    unawaited(_money.fetchBalance());
    unawaited(_money.fetchWeekSpending());
    await tester.pump(const Duration(milliseconds: 100));
    expect(_inHero(find.text('Ks5,000')), findsWidgets);
    await _answer(tester, false);
    expect(_inHero(find.text('Ks5,000')), findsWidgets);
    expect(_inPace(find.textContaining(en.nothingSpent)), findsOneWidget);
  });

  testWidgets('another book or person starts without figures, not with zero', (tester) async {
    _held = 5000;
    await _openHome(tester);
    await _answer(tester, true);
    _money.reset();
    await tester.pump();
    expect(_zero, findsNothing);
    expect(find.textContaining(en.nothingSpent), findsNothing);
  });

  testWidgets('a screen reader hears once for each of the two cards that it is loading', (tester) async {
    final semantics = tester.ensureSemantics();
    await _openHome(tester);
    expect(find.bySemanticsLabel(RegExp(RegExp.escape(en.loadingFigures))), findsNWidgets(2));
    expect(find.bySemanticsLabel(RegExp(en.nothingSpent)), findsNothing);
    await _answer(tester, true);
    expect(find.bySemanticsLabel(RegExp(RegExp.escape(en.loadingFigures))), findsNothing);
    semantics.dispose();
  });

  for (final (locale, width, text) in [('en', 320.0, 1.0), ('my', 320.0, 1.0), ('my', 360.0, 2.0)]) {
    testWidgets('fits while loading and after a failure: $locale, $width, text x$text', (tester) async {
      await _openHome(tester, locale: Locale(locale), width: width, text: text);
      expect(tester.takeException(), isNull);
      await _answer(tester, false);
      expect(tester.takeException(), isNull);
    });
  }
}