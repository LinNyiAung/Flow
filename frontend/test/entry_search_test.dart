import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The search field over the entries list, and what the list says before its
/// first answer is there.

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

const _at = '2026-11-10T12:00:00Z';

Map<String, dynamic> _entry(String id, {String sub = 'Lunch', String? note, num amount = 1200}) => {
      'id': id,
      'book_id': 'u1',
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': sub,
      'description': note,
      'date': _at,
      'amount': amount,
      'currency': 'mmk',
      'created_at': _at,
      'updated_at': _at,
    };

/// The list requests, as their query parameters.
final List<Map<String, String>> _asked = [];

/// Answers a list request; may take its time.
late Future<http.Response> Function(Map<String, String> query) _list;

/// What the server holds; the default [_list] searches in it.
List<Map<String, dynamic>> _entries = [];

Future<http.Response> _find(Map<String, String> query) async {
  final search = query['search'];
  final found = [
    for (final e in _entries)
      if (search == null || '${e['description']} ${e['sub_category']}'.toLowerCase().contains(search.toLowerCase())) e
  ];
  return _json(found.take(int.parse(query['limit']!)).toList());
}

Future<http.Response> _serve(http.Request request) async {
  final path = request.url.path;
  if (path == '/api/transactions' && request.method == 'GET') {
    _asked.add(request.url.queryParameters);
    return _list(request.url.queryParameters);
  }
  if (path.startsWith('/api/transactions/') && request.method == 'DELETE') {
    _entries.removeWhere((e) => path.endsWith('/${e['id']}'));
    return _json({'message': 'ok'});
  }
  return switch (path) {
    '/api/accounts' => _json({'accounts': [], 'last_used': {}, 'family_wallet': null}),
    '/api/dashboard/balance' => _json({
        'balances': {
          'mmk': {'currency': 'mmk', 'balance': 1, 'available_balance': 1}
        }
      }),
    _ when path.startsWith('/api/categories/') => _json([
        {
          'main_category': 'Food',
          'sub_categories': ['Lunch'],
        }
      ]),
    _ => _json({}),
  };
}

class _Notifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

class _Family extends FamilyProvider {
  _Family({required bool readOnly}) {
    debugApply(FamilyOverview(
      family: Family(id: 'f', name: 'Aung family', readOnly: readOnly),
      myMemberId: 'm1',
      myRole: 'owner',
      members: const [FamilyMember(id: 'm1', displayName: 'Dad', kind: 'account', role: 'owner', isMe: true)],
    ));
  }
  @override
  Future<void> refresh() async {}
}

Future<void> _open(
  WidgetTester tester, {
  Widget screen = const TransactionsListScreen(),
  Locale locale = const Locale('en'),
  Size size = const Size(390, 844),
  double text = 1,
  FamilyProvider? family,
  BookModeProvider? books,
}) async {
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _Notifications()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      if (family != null) ChangeNotifierProvider<FamilyProvider>.value(value: family),
      if (books != null) ChangeNotifierProvider<BookModeProvider>.value(value: books),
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
      home: screen,
    ),
  ));
  await _some(tester);
}

/// A list that has more to load never settles (its spinner turns on).
Future<void> _some(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

final _field = find.byKey(TransactionsListScreen.searchKey);
final _clear = find.byKey(TransactionsListScreen.clearSearchKey);
final _en = AppLocalizations(const Locale('en'));

/// From the first frame that is drawn of the list, not only once it settled.
Future<void> _openStepByStep(WidgetTester tester, void Function() look) async {
  await _open(tester, screen: const SizedBox());
  tester.state<NavigatorState>(find.byType(Navigator).first)
      .push(MaterialPageRoute<void>(builder: (_) => const TransactionsListScreen()));
  for (var i = 0; i < 4; i++) {
    await tester.pump(const Duration(milliseconds: 16));
    look();
  }
  await _some(tester);
}

Future<void> _search(WidgetTester tester, String text) async {
  await tester.enterText(_field, text);
  await _some(tester);
}

void main() {
  testWidgets('the list opens as loading, never as failed', (tester) async {
    await _openStepByStep(tester, () {
      expect(find.text(_en.entriesLoadFailed, skipOffstage: false), findsNothing);
    });
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 't'});
    _asked.clear();
    _entries = [
      _entry('1', note: 'Mohinga with Ko Ko'),
      _entry('2', sub: 'Taxi'),
      _entry('3', note: 'Tea'),
    ];
    _list = _find;
    ApiService.httpClientOverride = MockClient(_serve);
    addTearDown(() => ApiService.httpClientOverride = null);
  });

  group('search', () {
    testWidgets('the text is searched once the typing rests, trimmed; the cross takes it away', (tester) async {
      await _open(tester);
      expect(_asked.single.containsKey('search'), isFalse, reason: 'no search, no parameter');
      expect(_clear, findsNothing);

      for (final text in [' t', ' ta', ' tax', ' taxi ']) {
        await tester.enterText(_field, text);
        await tester.pump(const Duration(milliseconds: 390));
      }
      expect(_asked, hasLength(1), reason: 'still typing');
      await _some(tester);
      expect(_asked, hasLength(2), reason: 'asked once');
      expect(_asked.last['search'], 'taxi');
      expect(find.text('Taxi'), findsOneWidget);
      expect(find.text('Lunch'), findsNothing);
      expect(find.text(_en.oneTransactionLabel), findsOneWidget);

      await tester.tap(_clear);
      await _some(tester);
      expect(_asked.last.containsKey('search'), isFalse);
      expect(find.text('Lunch'), findsNWidgets(2));
      expect(_clear, findsNothing);
      expect(tester.widget<TextField>(_field).controller!.text, isEmpty);
    });

    testWidgets('spaces alone, and a text typed and taken back after it was answered, ask nothing', (tester) async {
      await _open(tester);
      await _search(tester, '   ');
      expect(_asked, hasLength(1));
      await _search(tester, 'tea');
      await _search(tester, 'tea ');
      expect(_asked, hasLength(2));
    });

    testWidgets('signs in the text arrive as they were typed', (tester) async {
      await _open(tester);
      await _search(tester, r'50% & a_b\ #1 ထမင်း');
      expect(_asked.last['search'], r'50% & a_b\ #1 ထမင်း');
    });

    testWidgets('the keyboard\'s search key does not wait', (tester) async {
      await _open(tester);
      await tester.enterText(_field, 'tea');
      await tester.testTextInput.receiveAction(TextInputAction.search);
      await tester.pump(const Duration(milliseconds: 1));
      expect(_asked.last['search'], 'tea');
      await _some(tester);
      expect(_asked, hasLength(2));
    });

    testWidgets('a late answer to an older text is dropped', (tester) async {
      final slow = Completer<void>();
      _list = (query) async {
        if (query['search'] == 'tea') await slow.future;
        return _find(query);
      };
      await _open(tester);
      await _search(tester, 'tea');
      await _search(tester, 'taxi');
      expect(find.text('Taxi'), findsOneWidget);
      slow.complete();
      await _some(tester);
      expect(find.text('Taxi'), findsOneWidget);
      expect(find.text('Tea'), findsNothing);
    });

    testWidgets('an answer to the older text that comes while the next one is typed is dropped too, and the older '
        'text typed again is asked again', (tester) async {
      var slow = Completer<void>();
      _list = (query) async {
        if (query['search'] == 'tea') await slow.future;
        return _find(query);
      };
      await _open(tester);
      await _search(tester, 'tea');
      await tester.enterText(_field, 'teas');
      slow.complete();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Tea'), findsNothing, reason: 'the field says "teas"');
      await tester.enterText(_field, 'tea');
      await _some(tester);
      expect(_asked.map((q) => q['search']), [null, 'tea', 'tea']);
      expect(find.text('Tea'), findsWidgets);
    });

    testWidgets('it works with the filters, both ways', (tester) async {
      await _open(tester, screen: const TransactionsListScreen(initialType: TransactionType.outflow));
      await _search(tester, 'tea');
      expect(_asked.last['transaction_type'], 'outflow');
      expect(_asked.last['search'], 'tea');

      // Another filter, chosen before the typing has rested, takes the text along.
      await tester.enterText(_field, 'taxi');
      await tester.tap(find.byTooltip(_en.clearAllFiltersButton));
      await _some(tester);
      expect(_asked.last.containsKey('transaction_type'), isFalse);
      expect(_asked.last['search'], 'taxi', reason: 'the filters are cleared, the search stays');
      expect(_asked, hasLength(3), reason: 'asked once for both');
    });

    testWidgets('load more keeps the text and the filters', (tester) async {
      _entries = [for (var i = 0; i < 70; i++) _entry('$i', note: 'tea $i')];
      await _open(tester, screen: const TransactionsListScreen(initialType: TransactionType.outflow));
      await _search(tester, 'tea');
      expect(find.text('50 ${_en.transactionsCountSuffix}'), findsOneWidget);
      await tester.drag(find.byType(ListView), const Offset(0, -6000));
      await _some(tester);
      expect(_asked.last, containsPair('search', 'tea'));
      expect([for (final q in _asked.skip(1)) q['search']], everyElement('tea'));
      expect(_asked[2], containsPair('limit', '100'));
      expect(_asked.last, containsPair('transaction_type', 'outflow'));
      expect(find.text('70 ${_en.transactionsCountSuffix}'), findsOneWidget);
    });

    testWidgets('more of an older list that comes after a new text was typed is dropped', (tester) async {
      _entries = [for (var i = 0; i < 70; i++) _entry('$i', note: 'tea $i'), _entry('x', sub: 'Taxi')];
      final slow = Completer<void>();
      _list = (query) async {
        if (query['limit'] == '100') await slow.future;
        return _find(query);
      };
      await _open(tester);
      await tester.drag(find.byType(ListView), const Offset(0, -6000));
      await _some(tester);
      expect(_asked.last['limit'], '100');
      await _search(tester, 'taxi');
      slow.complete();
      await _some(tester);
      expect(find.text(_en.oneTransactionLabel), findsOneWidget);
    });

    testWidgets('no match says so, with the text, and offers to clear the search', (tester) async {
      await _open(tester);
      await _search(tester, 'zebra');
      expect(find.text(_en.searchNoMatch('zebra')), findsOneWidget);
      expect(find.text(_en.searchNoMatchFiltered), findsNothing, reason: 'no filter is on');
      expect(find.text(_en.noTransactions), findsNothing);
      await tester.tap(find.widgetWithText(OutlinedButton, _en.clearSearch));
      await _some(tester);
      expect(find.text('Lunch'), findsNWidgets(2));
      expect(tester.widget<TextField>(_field).controller!.text, isEmpty);
    });

    testWidgets('no match with a filter on says that the filter counts too', (tester) async {
      await _open(tester, screen: const TransactionsListScreen(initialType: TransactionType.outflow));
      await _search(tester, 'zebra');
      expect(find.text(_en.searchNoMatchFiltered), findsOneWidget);
    });

    testWidgets('the note shows in the rows while a search is on, on one line', (tester) async {
      _entries.add(_entry('4', note: 'tea ${'very long ' * 30}'));
      await _open(tester);
      expect(find.text('Tea'), findsNothing);
      await _search(tester, 'tea');
      expect(find.text('Tea'), findsOneWidget);
      final long = find.textContaining('very long');
      expect(tester.widget<Text>(long).maxLines, 1);
      expect(tester.widget<Text>(long).overflow, TextOverflow.ellipsis);
      expect(tester.takeException(), isNull);
      await tester.tap(_clear);
      await _some(tester);
      expect(find.text('Tea'), findsNothing);
    });

    testWidgets('back from an entry deleted there, the search is asked again and stays', (tester) async {
      await _open(tester);
      await _search(tester, 'lunch');
      expect(find.text('Lunch'), findsNWidgets(2));
      await tester.tap(find.text('Mohinga with Ko Ko'));
      await _some(tester);
      expect(find.byType(EditTransactionScreen), findsOneWidget);
      await tester.tap(find.byTooltip(_en.deleteTransactionTitle));
      await _some(tester);
      await tester.tap(find.widgetWithText(FilledButton, _en.delete));
      await _some(tester);
      expect(find.byType(EditTransactionScreen), findsNothing);
      expect(_asked.last['search'], 'lunch');
      expect(tester.widget<TextField>(_field).controller!.text, 'lunch');
      expect(find.text('Lunch'), findsOneWidget);
      expect(tester.testTextInput.isVisible, isFalse, reason: 'the keyboard does not come back');
    });

    testWidgets('a text longer than the server takes is cut, counted as the server does', (tester) async {
      await _open(tester);
      await _search(tester, 'a' * 150);
      expect(_asked.last['search'], 'a' * 100);
      // One Myanmar syllable is several code points.
      await _search(tester, 'မြို့' * 60);
      expect(_asked.last['search']!.runes.length, lessThanOrEqualTo(100));
      expect(_asked.last['search']!.runes.length, greaterThan(90));
    });

    testWidgets('a search that failed says so and shows nothing of the older list; it can be tried again',
        (tester) async {
      await _open(tester);
      _list = (_) async => _json({'detail': 'down'}, 500);
      await _search(tester, 'taxi');
      expect(find.text(_en.entriesLoadFailed), findsOneWidget);
      expect(find.text('Lunch'), findsNothing);
      expect(find.text(_en.searchNoMatch('taxi')), findsNothing, reason: 'nobody knows');
      _list = _find;
      await tester.tap(find.text(_en.tryAgain));
      await _some(tester);
      expect(find.text('Taxi'), findsOneWidget);
    });

    testWidgets('leaving while the typing waits does nothing afterwards', (tester) async {
      await _open(tester);
      await tester.enterText(_field, 'tea');
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 1));
      expect(_asked, hasLength(1));
      expect(tester.takeException(), isNull);
    });

    testWidgets('a screen reader has a name for the field, also with a text in it, and for the cross', (tester) async {
      final semantics = tester.ensureSemantics();
      await _open(tester);
      expect(tester.getSemantics(find.byType(EditableText)), containsSemantics(label: _en.searchEntries, isTextField: true));
      await _search(tester, 'tea');
      expect(tester.getSemantics(find.byType(EditableText)), containsSemantics(label: _en.searchEntries, isTextField: true));
      expect(find.byTooltip(_en.clearSearch), findsOneWidget);
      semantics.dispose();
    });

    for (final (language, size, text) in [
      ('en', const Size(320, 568), 1.0),
      ('my', const Size(320, 568), 1.0),
      ('en', const Size(320, 568), 2.0),
      ('my', const Size(320, 568), 2.0),
      // The keyboard is open.
      ('my', const Size(320, 300), 2.0),
    ]) {
      testWidgets('fits: $language ${size.width}x${size.height}, text x$text', (tester) async {
        final l = AppLocalizations(Locale(language));
        await _open(tester,
            screen: TransactionsListScreen(
              initialType: TransactionType.outflow,
              initialStartDate: DateTime(2026, 11, 1),
              initialEndDate: DateTime(2026, 11, 30),
            ),
            locale: Locale(language),
            size: size,
            text: text);
        expect(tester.takeException(), isNull);
        await _search(tester, 'tea');
        expect(tester.takeException(), isNull);
        await _search(tester, 'မရှိသောစာရင်း ' * 6);
        expect(tester.takeException(), isNull);
        expect(tester.getRect(_field).right, lessThanOrEqualTo(320));
        await tester.ensureVisible(find.widgetWithText(OutlinedButton, l.clearSearch));
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('the count above the list', () {
    final count = find.textContaining(_en.transactionsCountSuffix);

    testWidgets('no count while the first page is on its way; as high as with one', (tester) async {
      final slow = Completer<void>();
      _list = (query) async {
        await slow.future;
        return _find(query);
      };
      await _open(tester);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(count, findsNothing);
      final top = tester.getTopLeft(find.byType(RefreshIndicator)).dy;
      slow.complete();
      await _some(tester);
      expect(find.text('3 ${_en.transactionsCountSuffix}'), findsOneWidget);
      expect(tester.getTopLeft(find.byType(RefreshIndicator)).dy, moreOrLessEquals(top, epsilon: 0.5));
    });

    testWidgets('a first load that failed gives no count and does not say that there are no entries', (tester) async {
      _list = (_) async => _json({'detail': 'down'}, 500);
      await _open(tester);
      expect(count, findsNothing);
      expect(find.text(_en.noTransactions), findsNothing);
      expect(find.text(_en.entriesLoadFailed), findsOneWidget);
      _list = _find;
      await tester.tap(find.text(_en.tryAgain));
      await _some(tester);
      expect(find.text('3 ${_en.transactionsCountSuffix}'), findsOneWidget);
    });

    testWidgets('no entries at all is said once it is known', (tester) async {
      _entries = [];
      await _open(tester);
      expect(find.text('0 ${_en.transactionsCountSuffix}'), findsOneWidget);
      expect(find.text(_en.noTransactions), findsOneWidget);
    });

    testWidgets('the list stays when reading it again fails', (tester) async {
      await _open(tester);
      _list = (_) async => _json({'detail': 'down'}, 500);
      await tester.fling(find.byType(ListView), const Offset(0, 400), 1000);
      await _some(tester);
      expect(_asked, hasLength(2));
      expect(find.text('Lunch'), findsNWidgets(2));
      expect(find.text('3 ${_en.transactionsCountSuffix}'), findsOneWidget);
    });
  });

  testWidgets('a read-only family has no + button', (tester) async {
    final books = BookModeProvider();
    await books.setMode(BookMode.family);
    addTearDown(() => books.setMode(BookMode.personal));
    await _open(tester, books: books, family: _Family(readOnly: true));
    expect(find.byType(FloatingActionButton), findsNothing);
    await _open(tester, books: books, family: _Family(readOnly: false));
    expect(find.byType(FloatingActionButton), findsOneWidget);
  });
}
