import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/accounts/account_history_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/screens/transactions/move_detail_view.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final List<http.Request> _requests = [];
late List<Map<String, dynamic>> _rows;
bool _historyFails = false;
late ThemeData _light;

final _en = AppLocalizations(const Locale('en'));

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _row(String id, String note, {num amount = 12, String? moveKind, String? repeatId}) => {
      'id': id,
      'book_id': 'u1',
      'type': 'outflow',
      'main_category': 'Food & Daily Living',
      'sub_category': 'Restaurants',
      'date': '2026-12-10T12:00:00',
      'description': note,
      'amount': amount,
      'currency': 'mmk',
      'created_at': '2026-12-10T12:00:00Z',
      'updated_at': '2026-12-10T12:00:00Z',
      'account_id': 'a',
      'repeat_id': repeatId,
      if (moveKind != null) 'move_id': 'mv-$id',
      if (moveKind != null) 'move_kind': moveKind,
      'running_balance': 100000,
    };

http.Response _answer(http.Request request) {
  final path = request.url.path;
  if (path == '/api/accounts') {
    return _json({
      'accounts': [
        {'id': 'a', 'name': 'Cash', 'kind': 'cash', 'currency': 'mmk', 'balance': 100000, 'position': 0}
      ],
      'last_used': {},
      'family_wallet': null,
    });
  }
  if (path.endsWith('/analysis')) {
    return _json({
      'account': {'id': 'a', 'name': 'Cash', 'kind': 'cash', 'currency': 'mmk', 'archived': false},
      'money_in': 0, 'money_out': 0, 'moved_in': 0, 'moved_out': 0, 'net_change': 0,
      'start_balance': 0, 'end_balance': 0, 'spending_by_category': [], 'income_by_category': [], 'balance_points': [],
    });
  }
  if (path.endsWith('/history')) {
    if (_historyFails) return _json({'detail': 'down'}, 500);
    final from = int.parse(request.url.queryParameters['before'] ?? '0');
    final limit = int.parse(request.url.queryParameters['limit']!);
    final page = _rows.skip(from).take(limit).toList();
    final next = from + page.length;
    return _json({'items': page, 'next': next < _rows.length ? '$next' : null});
  }
  if (path.startsWith('/api/categories/')) {
    return _json([
      {
        'main_category': 'Food & Daily Living',
        'sub_categories': ['Restaurants'],
      }
    ]);
  }
  if (path.startsWith('/api/transactions/') || path.startsWith('/api/moves/')) {
    final id = path.split('/').last.replaceFirst('mv-', '');
    final at = _rows.indexWhere((r) => r['id'] == id);
    if (request.method == 'DELETE') {
      _rows.removeAt(at);
      return _json({'message': 'ok'});
    }
    _rows[at] = {..._rows[at], ...jsonDecode(request.body) as Map<String, dynamic>};
    return _json(_rows[at]);
  }
  if (path == '/api/dashboard/balance') {
    final one = {'currency': 'mmk', 'balance': 0, 'available_balance': 0};
    return _json(request.url.queryParameters.containsKey('currency') ? one : {'balances': {'mmk': one}});
  }
  if (path == '/api/transactions') return _json([]);
  return _json({});
}

int _reads(String end) => _requests.where((r) => r.method == 'GET' && r.url.path.endsWith(end)).length;

class _Family extends FamilyProvider {
  _Family() {
    debugApply(FamilyOverview(
      family: const Family(id: 'f', name: 'Aung family'),
      myMemberId: 'm1',
      myRole: FamilyMember.roleMember,
      members: [const FamilyMember(id: 'm1', displayName: 'Dad', kind: 'account', role: 'member', isMe: true)],
    ));
  }
  @override
  Future<void> refresh() async {}
}

Future<void> _pump(WidgetTester tester, {bool familyMode = false}) async {
  tester.view.physicalSize = const Size(390 * 3, 1400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final books = BookModeProvider();
  if (familyMode) await books.setMode(BookMode.family);
  final accounts = AccountProvider();
  await accounts.load();
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<AccountProvider>.value(value: accounts),
      ChangeNotifierProvider<FamilyProvider>.value(value: _Family()),
      ChangeNotifierProvider<BookModeProvider>.value(value: books),
    ],
    child: MaterialApp(
      theme: _light,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: AccountHistoryScreen(account: const Account(id: 'a', name: 'Cash', kind: 'cash', currency: 'mmk')),
    ),
  ));
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

/// Types a 5 after the amount and saves.
Future<void> _changeAmount(WidgetTester tester) async {
  await _tap(tester, find.byKey(const ValueKey('keypad-5')));
  await _tap(tester, find.byKey(EntryFormPage.saveKey));
}

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() {
      _light = AppTheme.light;
      for (final w in FontWeight.values) {
        GoogleFonts.manrope(fontWeight: w);
        AppTheme.money(28, weight: w);
      }
    }, (error, _) {
      if (!'$error'.contains('Manrope')) throw error;
    });
    await Future<void>.delayed(const Duration(milliseconds: 300));
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    _requests.clear();
    _historyFails = false;
    _rows = [
      _row('e', 'Noodles'),
      _row('m', 'To savings', moveKind: 'own_accounts'),
      _row('p', 'Family bill', moveKind: 'family_payment'),
    ];
    ApiService.bookMode = BookMode.personal;
    ApiService.httpClientOverride = MockClient((request) async {
      _requests.add(request);
      return _answer(request);
    });
  });

  tearDown(() {
    ApiService.httpClientOverride = null;
    ApiService.bookMode = BookMode.personal;
  });

  testWidgets('a row opens its entry; a change shows in the history, the figures and the balances', (tester) async {
    await _pump(tester);
    await _tap(tester, find.text('Noodles'));
    expect(find.byType(EditTransactionScreen), findsOneWidget);
    final before = (_reads('/history'), _reads('/analysis'), _reads('/api/accounts'));
    await _changeAmount(tester);

    expect(find.byType(EditTransactionScreen), findsNothing);
    expect(find.text('-Ks125'), findsOneWidget);
    expect(find.text('Noodles'), findsOneWidget, reason: 'read again, not added a second time');
    expect(_reads('/history'), before.$1 + 1);
    expect(_reads('/analysis'), before.$2 + 1);
    expect(_reads('/api/accounts'), greaterThan(before.$3));
  });

  testWidgets('looking without changing reads nothing again', (tester) async {
    await _pump(tester);
    await _tap(tester, find.text('Noodles'));
    final before = _reads('/history');
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.byType(AccountHistoryScreen), findsOneWidget);
    expect(_reads('/history'), before);
  });

  testWidgets('a move opens as a move, and leaves the history once undone', (tester) async {
    await _pump(tester);
    await _tap(tester, find.text('To savings'));
    expect(find.byType(MoveDetailView), findsOneWidget);
    await _tap(tester, find.byKey(MoveDetailView.undoKey));
    await _tap(tester, find.byKey(MoveDetailView.undoConfirmKey));
    expect(find.byType(MoveDetailView), findsNothing);
    expect(find.text('To savings'), findsNothing);
    expect(find.text('Noodles'), findsOneWidget);
  });

  testWidgets('the payment of a family bill opens read-only and says how to take it back', (tester) async {
    await _pump(tester);
    await _tap(tester, find.text('Family bill'));
    expect(find.text(_en.moveIsPaymentNote), findsOneWidget);
    expect(find.byKey(MoveDetailView.undoKey), findsNothing);
  });

  testWidgets('in Family mode the entry is still the person\'s own', (tester) async {
    _rows[0] = _row('e', 'Noodles', repeatId: 'r1');
    await _pump(tester, familyMode: true);
    await _tap(tester, find.text('Noodles'));
    expect(find.byKey(ForWhomPicker.rowKey), findsNothing);
    expect(find.text(_en.entryNotYoursReason), findsNothing);
    expect(find.byKey(AccountPickerField.fieldKey), findsOneWidget);
    // Its repeat is in the other book, which the repeat screen can't show.
    await _tap(tester, find.byKey(const ValueKey('entry-part-of-repeat')));
    expect(find.byType(EditTransactionScreen), findsOneWidget);
    await _changeAmount(tester);

    expect(_requests.singleWhere((r) => r.method == 'PUT').headers.containsKey('X-Book'), isFalse);
    expect(_requests.firstWhere((r) => r.url.path == '/api/repeats/r1').headers.containsKey('X-Book'), isFalse);
    expect(ApiService.bookMode, BookMode.family);
    expect(find.text('-Ks125'), findsOneWidget);

    await _tap(tester, find.text('Noodles'));
    await _tap(tester, find.byIcon(Icons.delete_outline_rounded));
    await _tap(tester, find.widgetWithText(FilledButton, _en.delete));
    expect(_requests.singleWhere((r) => r.method == 'DELETE').headers.containsKey('X-Book'), isFalse);
    expect(find.text('Noodles'), findsNothing);
  });

  testWidgets('after "Load more" every row shown is read again, and more can follow', (tester) async {
    _rows = [for (var i = 0; i < 120; i++) _row('e$i', 'Entry $i')];
    await _pump(tester);
    Future<void> scrollTo(Finder finder) =>
        tester.scrollUntilVisible(finder, 600, scrollable: find.byType(Scrollable).first, maxScrolls: 100);
    await scrollTo(find.text(_en.accountLoadMore));
    await _tap(tester, find.text(_en.accountLoadMore));
    await scrollTo(find.text('Entry 60'));
    await _tap(tester, find.text('Entry 60'));
    await _changeAmount(tester);
    final last = _requests.lastWhere((r) => r.url.path.endsWith('/history'));
    expect(last.url.queryParameters, {'limit': '100'});
    expect(find.text('Entry 60'), findsOneWidget, reason: 'the place in the list is kept');
    expect(find.text('-Ks125'), findsOneWidget);
    await scrollTo(find.text(_en.accountLoadMore));
    await _tap(tester, find.text(_en.accountLoadMore));
    await scrollTo(find.text('Entry 119'));
  });

  testWidgets('a failed reload says so, keeps the rows, and Try again starts over', (tester) async {
    await _pump(tester);
    await _tap(tester, find.text('Noodles'));
    _historyFails = true;
    await _changeAmount(tester);
    expect(find.byType(SnackBar), findsOneWidget);
    expect(find.text('-Ks12'), findsWidgets);
    _historyFails = false;
    await _tap(tester, find.text(_en.tryAgain));
    expect(find.text('-Ks125'), findsOneWidget);
    expect(find.text('Noodles'), findsOneWidget);
  });
}
