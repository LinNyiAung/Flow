import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/repeat_provider.dart';
import 'package:frontend/screens/repeats/repeat_screen.dart';
import 'package:frontend/screens/repeats/repeats_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/services/notification_opener.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/app_bar_save_button.dart';
import 'package:frontend/widgets/entry_sheet.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final List<http.Request> requests = [];

/// What GET /api/repeats answers, and what the repeat's own GET, stop and
/// patch answer (by id). A null entry in [_missing] ids answers 404.
List<Map<String, dynamic>> _repeats = [];
final Set<String> _missing = {};

/// What GET /api/accounts lists (the person's accounts).
List<Map<String, dynamic>> _accounts = [];

/// Its `last_used` (currency -> account id), and whether it answers 500.
Map<String, String> _lastUsed = {};
bool _accountsFail = false;

Map<String, dynamic> account(String id, String currency) =>
    {'id': id, 'name': 'Cash $currency', 'kind': 'cash', 'currency': currency, 'balance': 0, 'position': 0};

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> repeat(
  String id, {
  String sub = 'Rent',
  String? description,
  double amount = 300,
  String currency = 'usd',
  String status = 'active',
  String? stoppedOn,
  String? nextDate = '2027-01-01',
  bool canChange = true,
  bool canStop = true,
  bool? canDelete,
  Map<String, dynamic>? addedBy,
  Map<String, dynamic>? schedule,
  String? accountId,
  String? paidFromAccountId,
  Map<String, dynamic>? paidBy,
  bool? paidFromArchived,
}) =>
    {
      'id': id,
      'book_id': 'u1',
      'type': 'outflow',
      'category_id': 'c-$sub',
      'main_category': 'Housing',
      'sub_category': sub,
      'main_category_my': null,
      'sub_category_my': null,
      'amount': amount,
      'currency': currency,
      'account_id': accountId,
      'description': description,
      'for_whom': <String>[],
      'added_by': addedBy,
      'paid_from_account_id': paidFromAccountId,
      // Left out unless given, as an older server leaves them out.
      if (paidBy != null) 'paid_by': paidBy,
      if (paidFromArchived != null) 'paid_from_archived': paidFromArchived,
      'schedule': schedule ?? {'frequency': 'monthly', 'day_of_month': 1},
      'starts_at': '2026-11-01T09:00:00',
      'status': status,
      'stopped_on': stoppedOn,
      'next_date': status == 'active' ? nextDate : null,
      'can_change': canChange,
      'can_stop': canStop,
      // Left out unless given, as an older server leaves it out.
      if (canDelete != null) 'can_delete': canDelete,
    };

void _installApi() {
  ApiService.httpClientOverride = MockClient((request) async {
    requests.add(request);
    final path = request.url.path;
    if (path == '/api/repeats' && request.method == 'GET') return _json({'items': _repeats});
    final match = RegExp(r'^/api/repeats/([^/]+)(/stop)?$').firstMatch(path);
    if (match != null) {
      final id = match.group(1)!;
      final index = _repeats.indexWhere((r) => r['id'] == id);
      if (_missing.contains(id) || index < 0) {
        return _json({
          'detail': {'code': 'not_found', 'message': 'Repeat not found.'}
        }, 404);
      }
      if (request.method == 'DELETE') {
        if (_repeats[index]['status'] == 'active') {
          return _json({
            'detail': {'code': 'still_active', 'message': 'Stop it first.'}
          }, 409);
        }
        _repeats.removeAt(index);
        return _json({'deleted': true});
      }
      if (match.group(2) != null) {
        _repeats[index] = {..._repeats[index], 'status': 'stopped', 'stopped_on': '2026-12-14', 'next_date': null, 'can_stop': false, 'can_delete': true};
      } else if (request.method == 'PATCH') {
        final body = jsonDecode(request.body) as Map<String, dynamic>;
        _repeats[index] = {
          ..._repeats[index],
          ...body,
          // Choosing the wallet takes the payment away, as on the server.
          if (body['account_id'] == familyWalletId) ...{'paid_from_account_id': null, 'paid_from_archived': false},
        };
      }
      return _json(_repeats[index]);
    }
    if (path == '/api/accounts') {
      if (_accountsFail) return _json({'detail': 'no'}, 500);
      return _json({'accounts': _accounts, 'last_used': _lastUsed, 'family_wallet': null});
    }
    if (path == '/api/transactions') return _json([]);
    if (path == '/api/categories/outflow') {
      return _json([
        {
          'id': 'm1',
          'main_category': 'Housing',
          'sub_categories': ['Rent', 'Utilities'],
          'subs': [
            {'id': 'c-Rent', 'name': 'Rent'},
            {'id': 'c-Utilities', 'name': 'Utilities'},
          ],
        }
      ]);
    }
    if (path.startsWith('/api/categories')) return _json([]);
    return _json({});
  });
}

Widget _app(Widget home, {FamilyProvider? family, GlobalKey<NavigatorState>? navigatorKey, String lang = 'en'}) =>
    MultiProvider(
      providers: [
        ChangeNotifierProvider(create: (_) => RepeatProvider()),
        ChangeNotifierProvider(create: (_) => AccountProvider()),
        ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
        ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
        if (family != null) ChangeNotifierProvider<FamilyProvider>.value(value: family),
      ],
      child: MaterialApp(
        navigatorKey: navigatorKey,
        locale: Locale(lang),
        localizationsDelegates: const [
          AppLocalizations.delegate,
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        supportedLocales: const [Locale('en'), Locale('my')],
        home: home,
      ),
    );

Future<void> _pumpList(WidgetTester tester, {FamilyProvider? family, String lang = 'en', double width = 390}) async {
  tester.view.physicalSize = Size(width * 3, 900 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(_app(const RepeatsScreen(), family: family, lang: lang));
  await tester.pumpAndSettle();
}

/// Opens the repeat from the list, the way a person does.
Future<void> _openFromList(WidgetTester tester, String text,
    {FamilyProvider? family, String lang = 'en', double width = 390}) async {
  await _pumpList(tester, family: family, lang: lang, width: width);
  await tester.tap(find.text(text));
  await tester.pumpAndSettle();
}

void main() {
  final en = AppLocalizations(const Locale('en'));

  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    requests.clear();
    _repeats = [];
    _missing.clear();
    _accounts = [];
    _lastUsed = {};
    _accountsFail = false;
    _installApi();
  });
  tearDown(() => ApiService.httpClientOverride = null);

  group('the list', () {
    testWidgets('active ones come first under Active, an ended one under Stopped with its date', (tester) async {
      _repeats = [
        repeat('r1', sub: 'Rent', amount: 300000, currency: 'mmk'),
        repeat('r2', sub: 'Netflix', amount: 15.99, nextDate: '2026-12-12'),
        repeat('r3', sub: 'Phone', amount: 10000, currency: 'mmk', status: 'ended', stoppedOn: '2026-10-20'),
      ];
      await _pumpList(tester);

      double y(Finder f) => tester.getTopLeft(f).dy;
      final active = find.text(en.repeatsActive);
      final stopped = find.text(en.repeatsStopped);
      expect(active, findsOneWidget);
      expect(stopped, findsOneWidget);
      expect(y(active), lessThan(y(find.text('Rent'))));
      expect(y(find.text('Rent')), lessThan(y(find.text('Netflix'))));
      expect(y(find.text('Netflix')), lessThan(y(stopped)));
      expect(y(stopped), lessThan(y(find.text('Phone'))));

      expect(find.textContaining(en.repeatEndedOn(AppDates.fullIn(DateTime(2026, 10, 20), locale: 'en'))),
          findsOneWidget);
      expect(find.textContaining(en.repeatNextOn(AppDates.fullIn(DateTime(2027, 1, 1), locale: 'en'))),
          findsOneWidget);
      expect(find.textContaining('Monthly on the 1st'), findsNWidgets(3));
      expect(find.text('Ks300,000'), findsOneWidget);
    });

    testWidgets('the note is the name when there is one', (tester) async {
      _repeats = [repeat('r1', description: 'Flat rent')];
      await _pumpList(tester);
      expect(find.text('Flat rent'), findsOneWidget);
      expect(find.text('Rent'), findsNothing);
    });

    testWidgets('a stopped one with no date says just Stopped', (tester) async {
      _repeats = [repeat('r1', status: 'stopped')];
      await _pumpList(tester);
      // The header and the row's own line.
      expect(find.textContaining(en.repeatsStopped), findsNWidgets(2));
      expect(find.textContaining('stopped 2'), findsNothing);
    });

    testWidgets('no repeats shows the empty explanation', (tester) async {
      await _pumpList(tester);
      expect(find.text(en.repeatsEmpty), findsOneWidget);
      expect(find.text(en.repeatsActive), findsNothing);
    });

    testWidgets('a family book shows who set it up', (tester) async {
      _repeats = [
        repeat('r1', addedBy: {'member_id': 'm1', 'display_name': 'Aye'}),
      ];
      final family = FamilyProvider()..debugApply(FamilyOverview(family: Family(id: 'f1', name: 'Home')));
      await _pumpList(tester, family: family);
      expect(find.textContaining(en.repeatSetUpBy('Aye')), findsOneWidget);
    });
  });

  group('one repeat', () {
    testWidgets('who may only stop it sees Stop and nothing to edit', (tester) async {
      _repeats = [repeat('r1', canChange: false, canStop: true)];
      await _openFromList(tester, 'Rent');
      expect(find.byKey(const ValueKey('repeat-stop')), findsOneWidget);
      expect(find.byKey(const ValueKey('repeat-save')), findsNothing);
      await tester.tap(find.byKey(const ValueKey('repeat-amount')));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
      expect(find.byIcon(Icons.chevron_right_rounded), findsOneWidget, reason: 'only the entries link');
    });

    testWidgets('who may not stop it sees no Stop (Review Focus 4)', (tester) async {
      _repeats = [repeat('r1', canChange: false, canStop: false)];
      await _openFromList(tester, 'Rent');
      expect(find.byKey(const ValueKey('repeat-stop')), findsNothing);
      expect(find.byKey(const ValueKey('repeat-entries')), findsOneWidget);
    });

    testWidgets('a stopped repeat has no Stop even when allowed', (tester) async {
      _repeats = [repeat('r1', status: 'stopped', stoppedOn: '2026-11-03')];
      await _openFromList(tester, 'Rent');
      expect(find.byKey(const ValueKey('repeat-stop')), findsNothing);
    });

    testWidgets('the note says changes apply from the next copy', (tester) async {
      _repeats = [repeat('r1')];
      await _openFromList(tester, 'Rent');
      expect(find.text(en.repeatChangesFromNext), findsOneWidget);
    });

    testWidgets('Stop then confirm stops it once and shows it stopped', (tester) async {
      _repeats = [repeat('r1')];
      await _openFromList(tester, 'Rent');
      await tester.tap(find.byKey(const ValueKey('repeat-stop')));
      await tester.pumpAndSettle();
      expect(find.text(en.repeatStopTitle), findsOneWidget);
      expect(requests.where((r) => r.url.path.endsWith('/stop')), isEmpty, reason: 'nothing before the confirm');
      await tester.tap(find.byKey(const ValueKey('repeat-stop-confirm')));
      await tester.pumpAndSettle();
      expect(requests.where((r) => r.method == 'POST' && r.url.path == '/api/repeats/r1/stop').length, 1);
      expect(find.byKey(const ValueKey('repeat-stop')), findsNothing);
      expect(find.textContaining(en.repeatStoppedOn(AppDates.fullIn(DateTime(2026, 12, 14), locale: 'en'))),
          findsOneWidget);
    });

    for (final status in ['stopped', 'ended']) {
      testWidgets('Delete then confirm deletes one that is $status, says so and goes back to the list', (tester) async {
        _repeats = [repeat('r1', status: status, canStop: false, canDelete: true), repeat('r2', sub: 'Utilities')];
        await _openFromList(tester, 'Rent');
        await tester.tap(find.byKey(const ValueKey('repeat-delete')));
        await tester.pumpAndSettle();
        expect(find.text(en.repeatDeleteTitle), findsOneWidget);
        expect(find.text(en.repeatDeleteBody), findsOneWidget);
        expect(requests.where((r) => r.method == 'DELETE'), isEmpty, reason: 'nothing before the confirm');
        await tester.tap(find.byKey(const ValueKey('repeat-delete-confirm')));
        await tester.pumpAndSettle();
        expect(requests.where((r) => r.method == 'DELETE').map((r) => r.url.path), ['/api/repeats/r1']);
        expect(find.byType(RepeatScreen), findsNothing);
        expect(find.text(en.repeatDeleted), findsOneWidget);
        expect(find.text('Rent'), findsNothing);
        expect(find.text('Utilities'), findsOneWidget);
      });
    }

    testWidgets('Delete and its question fit a narrow phone in Myanmar', (tester) async {
      _repeats = [repeat('r1', status: 'stopped', canStop: false, canDelete: true)];
      await _openFromList(tester, 'Rent', lang: 'my', width: 320);
      await tester.ensureVisible(find.byKey(const ValueKey('repeat-delete')));
      await tester.tap(find.byKey(const ValueKey('repeat-delete')));
      await tester.pumpAndSettle();
      final my = AppLocalizations(const Locale('my'));
      expect(find.text(my.repeatDeleteBody), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('Delete then Cancel deletes nothing', (tester) async {
      _repeats = [repeat('r1', status: 'stopped', canStop: false, canDelete: true)];
      await _openFromList(tester, 'Rent');
      await tester.tap(find.byKey(const ValueKey('repeat-delete')));
      await tester.pumpAndSettle();
      await tester.tap(find.text(en.dialogCancel));
      await tester.pumpAndSettle();
      expect(requests.where((r) => r.method == 'DELETE'), isEmpty);
      expect(find.byType(RepeatScreen), findsOneWidget);
    });

    testWidgets('an active one has no Delete; right after Stop it has', (tester) async {
      _repeats = [repeat('r1', canDelete: false)];
      await _openFromList(tester, 'Rent');
      expect(find.byKey(const ValueKey('repeat-delete')), findsNothing);
      await tester.tap(find.byKey(const ValueKey('repeat-stop')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('repeat-stop-confirm')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('repeat-delete')), findsOneWidget);
    });

    testWidgets('who may not delete it, and an older server, show no Delete', (tester) async {
      _repeats = [repeat('r1', status: 'stopped', canDelete: false), repeat('r2', sub: 'Utilities', status: 'stopped')];
      await _openFromList(tester, 'Rent');
      expect(find.byKey(const ValueKey('repeat-delete')), findsNothing);
      await tester.pageBack();
      await tester.pumpAndSettle();
      await tester.tap(find.text('Utilities'));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('repeat-delete')), findsNothing);
    });

    testWidgets('one deleted meanwhile on another phone counts as deleted', (tester) async {
      _repeats = [repeat('r1', status: 'stopped', canDelete: true)];
      await _openFromList(tester, 'Rent');
      _repeats = [];
      await tester.tap(find.byKey(const ValueKey('repeat-delete')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('repeat-delete-confirm')));
      await tester.pumpAndSettle();
      expect(find.byType(RepeatScreen), findsNothing);
      expect(find.text(en.repeatsEmpty), findsOneWidget);
    });

    testWidgets('one that runs again meanwhile is not deleted, and says why', (tester) async {
      _repeats = [repeat('r1', status: 'ended', canDelete: true)];
      await _openFromList(tester, 'Rent');
      _repeats = [repeat('r1')];
      await tester.tap(find.byKey(const ValueKey('repeat-delete')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('repeat-delete-confirm')));
      await tester.pumpAndSettle();
      expect(find.byType(RepeatScreen), findsOneWidget);
      expect(find.text('Stop it first.'), findsOneWidget);
      expect(_repeats, hasLength(1));
    });

    testWidgets('changing the amount and saving sends the amount only', (tester) async {
      _repeats = [repeat('r1')];
      await _openFromList(tester, 'Rent');
      final save = find.byKey(const ValueKey('repeat-save'));
      expect(tester.widget<AppBarSaveButton>(save).onPressed, isNull, reason: 'nothing changed yet');
      await tester.tap(find.byKey(const ValueKey('repeat-amount')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '350');
      await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text(en.save)));
      await tester.pumpAndSettle();
      await tester.tap(save);
      await tester.pumpAndSettle();
      final patch = requests.singleWhere((r) => r.method == 'PATCH');
      expect(patch.url.path, '/api/repeats/r1');
      expect(jsonDecode(patch.body), {'amount': 350});
      expect(find.text(en.repeatUpdated), findsOneWidget);
    });

    Future<void> pickCurrency(WidgetTester tester, String label) async {
      await tester.tap(find.byKey(const ValueKey('repeat-currency')));
      await tester.pumpAndSettle();
      await tester.tap(find.text(label));
      await tester.pumpAndSettle();
    }

    const mmk = 'Ks - Myanmar Kyat (MMK)';
    const usd = '\$ - US Dollar (USD)';

    testWidgets('personal book: a currency change sends the currency and the account in it the picker shows',
        (tester) async {
      _accounts = [account('a-usd', 'usd'), account('a-mmk', 'mmk')];
      _repeats = [repeat('r1', accountId: 'a-usd')];
      await _openFromList(tester, 'Rent');
      await pickCurrency(tester, mmk);
      await tester.tap(find.byKey(const ValueKey('repeat-save')));
      await tester.pumpAndSettle();
      final patch = requests.singleWhere((r) => r.method == 'PATCH');
      // Not null: the server keeps an account in the old currency for null and refuses the change.
      expect(jsonDecode(patch.body), {'currency': 'mmk', 'account_id': 'a-mmk'});
      expect(find.text(en.repeatUpdated), findsOneWidget);
    });

    testWidgets('personal book: a currency with no account asks for one first; dismissed, nothing is sent',
        (tester) async {
      _accounts = [account('a-usd', 'usd')];
      _repeats = [repeat('r1', accountId: 'a-usd')];
      await _openFromList(tester, 'Rent');
      await pickCurrency(tester, mmk);
      expect(find.text(en.accountAdd), findsOneWidget, reason: 'the account field offers to add one');
      await tester.tap(find.byKey(const ValueKey('repeat-save')));
      await tester.pumpAndSettle();
      expect(find.text(en.accountAdd), findsNWidgets(2), reason: 'and the "Add an account" sheet is open');
      Navigator.of(tester.element(find.text(en.accountAdd).last)).pop();
      await tester.pumpAndSettle();
      expect(requests.where((r) => r.method == 'PATCH'), isEmpty);
    });

    testWidgets('changing the currency back leaves nothing to save', (tester) async {
      _repeats = [repeat('r1')];
      await _openFromList(tester, 'Rent');
      await pickCurrency(tester, mmk);
      await pickCurrency(tester, usd);
      expect(tester.widget<AppBarSaveButton>(find.byKey(const ValueKey('repeat-save'))).onPressed, isNull);
    });

    testWidgets('family book: a currency change sends the currency only', (tester) async {
      _repeats = [
        repeat('r1', addedBy: {'member_id': 'm1', 'display_name': 'Aye'}),
      ];
      await _openFromList(tester, 'Rent');
      await pickCurrency(tester, mmk);
      await tester.tap(find.byKey(const ValueKey('repeat-save')));
      await tester.pumpAndSettle();
      final patch = requests.singleWhere((r) => r.method == 'PATCH');
      expect(jsonDecode(patch.body), {'currency': 'mmk'});
    });

    group('family book: what the copies are paid from (RP-2)', () {
      const aye = {'member_id': 'm1', 'display_name': 'Aye'};
      FamilyProvider meAye() => FamilyProvider()
        ..debugApply(const FamilyOverview(
          family: Family(id: 'f1', name: 'Home'),
          myMemberId: 'm1',
          members: [
            FamilyMember(id: 'm1', displayName: 'Aye', kind: 'account', role: 'member', isMe: true),
            FamilyMember(id: 'm2', displayName: 'Mya', kind: 'account', role: 'owner'),
          ],
        ));

      Future<void> pickAccount(WidgetTester tester, String id) async {
        await tester.ensureVisible(find.byKey(AccountPickerField.fieldKey));
        await tester.tap(find.byKey(AccountPickerField.fieldKey));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(AccountPickerField.choiceKey(id)));
        await tester.pumpAndSettle();
      }

      Map<String, dynamic> patchBody() =>
          jsonDecode(requests.singleWhere((r) => r.method == 'PATCH').body) as Map<String, dynamic>;

      testWidgets('who set it up sees the Family wallet and switches to their own account', (tester) async {
        _accounts = [account('kbz', 'usd'), account('k-mmk', 'mmk')];
        _repeats = [repeat('r1', addedBy: aye, accountId: 'w-usd')];
        await _openFromList(tester, 'Rent', family: meAye());
        final field = find.byKey(AccountPickerField.fieldKey);
        expect(find.descendant(of: field, matching: find.text(en.accountFamilyWallet)), findsOneWidget);
        await tester.tap(field);
        await tester.pumpAndSettle();
        expect(find.byKey(AccountPickerField.choiceKey('k-mmk')), findsNothing, reason: 'only the repeat\'s currency');
        Navigator.of(tester.element(find.byKey(AccountPickerField.choiceKey('kbz')))).pop();
        await tester.pumpAndSettle();
        await pickAccount(tester, 'kbz');
        await tester.tap(find.byKey(const ValueKey('repeat-save')));
        await tester.pumpAndSettle();
        expect(patchBody(), {'account_id': 'kbz'});
      });

      testWidgets('the payer sees their own account and switches back to the Family wallet', (tester) async {
        _accounts = [account('kbz', 'usd')];
        _repeats = [repeat('r1', addedBy: aye, accountId: 'w-usd', paidFromAccountId: 'kbz')];
        await _openFromList(tester, 'Rent', family: meAye());
        final field = find.byKey(AccountPickerField.fieldKey);
        expect(find.descendant(of: field, matching: find.text('Cash usd')), findsOneWidget);
        expect(tester.widget<AppBarSaveButton>(find.byKey(const ValueKey('repeat-save'))).onPressed, isNull,
            reason: 'opening on their own account is no change');
        await pickAccount(tester, familyWalletId);
        await tester.tap(find.byKey(const ValueKey('repeat-save')));
        await tester.pumpAndSettle();
        expect(patchBody(), {'account_id': familyWalletId});
      });

      testWidgets('picking the account it already has leaves nothing to save', (tester) async {
        _accounts = [account('kbz', 'usd')];
        _repeats = [repeat('r1', addedBy: aye, accountId: 'w-usd')];
        await _openFromList(tester, 'Rent', family: meAye());
        await pickAccount(tester, 'kbz');
        await pickAccount(tester, familyWalletId);
        expect(tester.widget<AppBarSaveButton>(find.byKey(const ValueKey('repeat-save'))).onPressed, isNull);
      });

      testWidgets('an own account picked, then a new currency: only the currency is sent (the wallet in it)',
          (tester) async {
        _accounts = [account('kbz', 'usd')];
        _repeats = [repeat('r1', addedBy: aye, accountId: 'w-usd')];
        await _openFromList(tester, 'Rent', family: meAye());
        await pickAccount(tester, 'kbz');
        await pickCurrency(tester, mmk);
        await tester.tap(find.byKey(const ValueKey('repeat-save')));
        await tester.pumpAndSettle();
        expect(patchBody(), {'currency': 'mmk'});
      });

      testWidgets('paid from their own account, only the amount changed: no account is sent', (tester) async {
        _accounts = [account('kbz', 'usd')];
        _repeats = [repeat('r1', addedBy: aye, accountId: 'w-usd', paidFromAccountId: 'kbz')];
        await _openFromList(tester, 'Rent', family: meAye());
        await tester.tap(find.byKey(const ValueKey('repeat-amount')));
        await tester.pumpAndSettle();
        await tester.enterText(find.byType(TextField), '350');
        await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text(en.save)));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('repeat-save')));
        await tester.pumpAndSettle();
        expect(patchBody(), {'amount': 350});
      });

      testWidgets('a new currency, then their own account in it: both are sent', (tester) async {
        _accounts = [account('kbz', 'usd'), account('k-mmk', 'mmk')];
        _repeats = [repeat('r1', addedBy: aye, accountId: 'w-usd')];
        await _openFromList(tester, 'Rent', family: meAye());
        await pickCurrency(tester, mmk);
        await pickAccount(tester, 'k-mmk');
        await tester.tap(find.byKey(const ValueKey('repeat-save')));
        await tester.pumpAndSettle();
        expect(patchBody(), {'currency': 'mmk', 'account_id': 'k-mmk'});
      });

      // ---- a repeat I pay from my own account: a new currency in one save
      Finder inField(String text) =>
          find.descendant(of: find.byKey(AccountPickerField.fieldKey), matching: find.text(text));
      VoidCallback? saveAction(WidgetTester tester) =>
          tester.widget<AppBarSaveButton>(find.byKey(const ValueKey('repeat-save'))).onPressed;
      Future<void> save(WidgetTester tester) async {
        await tester.tap(find.byKey(const ValueKey('repeat-save')));
        await tester.pumpAndSettle();
      }

      Future<void> changeAmount(WidgetTester tester, AppLocalizations l) async {
        await tester.tap(find.byKey(const ValueKey('repeat-amount')));
        await tester.pumpAndSettle();
        await tester.enterText(find.byType(TextField), '350');
        await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text(l.save)));
        await tester.pumpAndSettle();
      }

      Map<String, dynamic> kbz({bool archived = false}) =>
          {...account('kbz', 'usd'), 'name': 'KBZPay', 'archived': archived};
      Map<String, dynamic> mine({bool archived = false}) => repeat('r1',
          addedBy: aye,
          accountId: 'w-usd',
          paidFromAccountId: 'kbz',
          paidBy: archived ? null : aye,
          paidFromArchived: archived);

      for (final lang in ['en', 'my']) {
        final l = AppLocalizations(Locale(lang));
        // The rows of the currency list, in this language.
        final toMmk = lang == 'en' ? mmk : 'Ks - ${Currency.mmk.labelFor(lang)}';
        final toUsd = lang == 'en' ? usd : '\$ - ${Currency.usd.labelFor(lang)}';

        testWidgets('$lang: paid from my own account: a new currency selects my account last used in it; one save sends both',
            (tester) async {
          _accounts = [kbz(), account('k-mmk', 'mmk'), {...account('w-mmk', 'mmk'), 'name': 'WavePay'}];
          _lastUsed = {'mmk': 'w-mmk'};
          _repeats = [mine()];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await pickCurrency(tester, toMmk);
          expect(inField('WavePay'), findsOneWidget, reason: 'the choice shows before saving');
          await save(tester);
          expect(patchBody(), {'currency': 'mmk', 'account_id': 'w-mmk'});
        });

        testWidgets('$lang: ... never an archived one: the first of mine that is not', (tester) async {
          _accounts = [kbz(), {...account('old', 'mmk'), 'archived': true}, account('k-mmk', 'mmk')];
          _lastUsed = {'mmk': 'old'};
          _repeats = [mine()];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await pickCurrency(tester, toMmk);
          expect(inField('Cash mmk'), findsOneWidget);
          await save(tester);
          expect(patchBody(), {'currency': 'mmk', 'account_id': 'k-mmk'});
        });

        testWidgets('$lang: ... with no account of mine in it, the Family wallet is selected and shown', (tester) async {
          _accounts = [kbz()];
          _repeats = [mine()];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          expect(inField('KBZPay'), findsOneWidget);
          await pickCurrency(tester, toMmk);
          expect(inField(l.accountFamilyWallet), findsOneWidget, reason: 'the wallet shows before saving');
          await save(tester);
          expect(patchBody(), {'currency': 'mmk', 'account_id': familyWalletId});
        });

        testWidgets('$lang: ... and back to its own currency: my account again, nothing to save', (tester) async {
          for (final accounts in [
            [kbz(), account('k-mmk', 'mmk')],
            [kbz()],
          ]) {
            _accounts = accounts;
            _repeats = [mine()];
            await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
            await pickCurrency(tester, toMmk);
            expect(saveAction(tester), isNotNull);
            await pickCurrency(tester, toUsd);
            expect(inField('KBZPay'), findsOneWidget);
            expect(saveAction(tester), isNull);
            await tester.pumpWidget(const SizedBox());
          }
        });

        testWidgets('$lang: ... after I chose the Family wallet myself, the wallet stays', (tester) async {
          _accounts = [kbz(), account('k-mmk', 'mmk')];
          _repeats = [mine()];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await pickAccount(tester, familyWalletId);
          await pickCurrency(tester, toMmk);
          expect(inField(l.accountFamilyWallet), findsOneWidget);
          await save(tester);
          expect(patchBody(), {'currency': 'mmk', 'account_id': familyWalletId});
        });

        testWidgets('$lang: ... while my accounts cannot be read the currency stays, and says why', (tester) async {
          _accounts = [kbz(), account('k-mmk', 'mmk')];
          _accountsFail = true;
          _repeats = [mine()];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await pickCurrency(tester, toMmk);
          expect(find.text(l.voiceMoveAccountsLoadFailed), findsOneWidget);
          expect(saveAction(tester), isNull, reason: 'the wallet is never chosen without showing it');
          // They can be read now: picking it again reads them and selects my account.
          _accountsFail = false;
          await pickCurrency(tester, toMmk);
          expect(inField('Cash mmk'), findsOneWidget);
          await save(tester);
          expect(patchBody(), {'currency': 'mmk', 'account_id': 'k-mmk'});
        });

        testWidgets('$lang: my account is archived: picking another of mine sends it; the archived one is not offered',
            (tester) async {
          _accounts = [kbz(archived: true), account('cash', 'usd')];
          _repeats = [mine(archived: true)];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await tester.tap(find.byKey(AccountPickerField.fieldKey));
          await tester.pumpAndSettle();
          expect(find.byKey(AccountPickerField.choiceKey('kbz')), findsNothing);
          await tester.tap(find.byKey(AccountPickerField.choiceKey('cash')));
          await tester.pumpAndSettle();
          expect(find.byKey(const ValueKey('repeat-account-archived')), findsNothing);
          await save(tester);
          expect(patchBody(), {'account_id': 'cash'});
        });

        testWidgets('$lang: my account is archived: a new currency is one save too, paid from the Family wallet as it is now',
            (tester) async {
          _accounts = [kbz(archived: true), account('k-mmk', 'mmk')];
          _repeats = [mine(archived: true)];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await pickCurrency(tester, toMmk);
          expect(inField(l.accountFamilyWallet), findsOneWidget);
          await pickCurrency(tester, toUsd);
          expect(saveAction(tester), isNull);
          await pickCurrency(tester, toMmk);
          await save(tester);
          // Named even though the field did not change: the server needs an account in the new currency.
          expect(patchBody(), {'currency': 'mmk', 'account_id': familyWalletId});
        });

        testWidgets('$lang: my account is archived: tapping the Family wallet it already shows keeps the repeat there',
            (tester) async {
          _accounts = [kbz(archived: true)];
          _repeats = [mine(archived: true)];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          final notice = find.byKey(const ValueKey('repeat-account-archived'));
          expect(inField(l.accountFamilyWallet), findsOneWidget);
          expect(notice, findsOneWidget);
          expect(saveAction(tester), isNull);
          await pickAccount(tester, familyWalletId);
          expect(inField(l.accountFamilyWallet), findsOneWidget);
          expect(notice, findsNothing, reason: 'the choice was taken');
          await save(tester);
          expect(patchBody(), {'account_id': familyWalletId});
          expect(saveAction(tester), isNull, reason: 'saved: nothing left to save');
          expect(notice, findsNothing);
        });

        testWidgets('$lang: my account is archived: another of mine, then the Family wallet, counts as picking the wallet',
            (tester) async {
          _accounts = [kbz(archived: true), account('cash', 'usd')];
          _repeats = [mine(archived: true)];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await pickAccount(tester, 'cash');
          await pickAccount(tester, familyWalletId);
          expect(find.byKey(const ValueKey('repeat-account-archived')), findsNothing);
          await save(tester);
          expect(patchBody(), {'account_id': familyWalletId});
        });

        testWidgets('$lang: my account is archived: the wallet picked but not saved, then opened again: nothing to save',
            (tester) async {
          _accounts = [kbz(archived: true)];
          _repeats = [mine(archived: true)];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await pickAccount(tester, familyWalletId);
          expect(saveAction(tester), isNotNull);
          await tester.pumpWidget(const SizedBox());
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          expect(find.byKey(const ValueKey('repeat-account-archived')), findsOneWidget);
          expect(saveAction(tester), isNull);
        });

        testWidgets('$lang: my account is archived: the wallet picked, then a new currency and back, is still sent',
            (tester) async {
          _accounts = [kbz(archived: true), account('k-mmk', 'mmk')];
          _repeats = [mine(archived: true)];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await pickAccount(tester, familyWalletId);
          await pickCurrency(tester, toMmk);
          await pickCurrency(tester, toUsd);
          expect(inField(l.accountFamilyWallet), findsOneWidget);
          await save(tester);
          expect(patchBody(), {'account_id': familyWalletId});
        });

        testWidgets('$lang: a repeat of mine already on the Family wallet: tapping the wallet is no change',
            (tester) async {
          _accounts = [kbz()];
          _repeats = [repeat('r1', addedBy: aye, accountId: 'w-usd', paidFromArchived: false)];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          await pickAccount(tester, familyWalletId);
          expect(saveAction(tester), isNull);
        });

        void fits(WidgetTester tester, Finder text) {
          final paragraph = tester.renderObject<RenderParagraph>(
              find.descendant(of: text, matching: find.byType(RichText)));
          expect(paragraph.didExceedMaxLines, isFalse);
          expect(paragraph.maxLines, isNull, reason: 'it wraps, never cut off');
          expect(tester.getRect(text).left, greaterThanOrEqualTo(0));
          expect(tester.getRect(text).right, lessThanOrEqualTo(360));
        }

        testWidgets('$lang: another member sees who pays, under who set it up', (tester) async {
          for (final name in ['Aye Aye', 'Daw Khin Khin Hnin Wai Myint Mo Aung', 'ဒေါ်ခင်ခင်နှင်းဝေမြင့်မိုအောင်ကျော်']) {
            final by = {'member_id': 'm2', 'display_name': name};
            _accounts = [account('mine', 'usd')];
            _repeats = [
              repeat('r1', addedBy: by, accountId: 'w-usd', paidBy: by, paidFromArchived: false, canChange: false)
            ];
            await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
            expect(tester.takeException(), isNull);
            final setUp = find.text(l.repeatSetUpBy(name));
            final paid = find.text(l.accountPaidBy(name));
            expect(paid, findsOneWidget);
            expect(tester.getTopLeft(paid).dy, greaterThanOrEqualTo(tester.getBottomLeft(setUp).dy));
            expect(tester.getBottomLeft(paid).dy,
                lessThan(tester.getTopLeft(find.byKey(const ValueKey('repeat-amount'))).dy));
            fits(tester, paid);
            expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
            await tester.pumpWidget(const SizedBox());
          }
        });

        testWidgets('$lang: the payer sees no such line: the account field says it', (tester) async {
          _accounts = [kbz()];
          _repeats = [mine()];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          expect(find.text(l.repeatSetUpBy('Aye')), findsOneWidget);
          expect(find.text(l.accountPaidBy('Aye')), findsNothing);
          expect(inField('KBZPay'), findsOneWidget);
          expect(find.byKey(const ValueKey('repeat-account-archived')), findsNothing);
        });

        testWidgets('$lang: my account is archived: it says so, the Family wallet shows as paying; a new amount sends '
            'the amount only', (tester) async {
          for (final name in ['KBZPay', 'ကေဘီဇက်ပေး မိသားစုအသုံးစရိတ် သီးသန့်အကောင့် (အဟောင်း)']) {
            requests.clear();
            _accounts = [
              {...kbz(archived: true), 'name': name}
            ];
            _repeats = [mine(archived: true)];
            await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
            expect(tester.takeException(), isNull);
            final notice = find.text(l.repeatPaidFromArchived(name));
            expect(notice, findsOneWidget);
            expect(l.repeatPaidFromArchived(name), contains(name));
            expect(tester.getTopLeft(notice).dy,
                greaterThanOrEqualTo(tester.getBottomLeft(find.byKey(AccountPickerField.fieldKey)).dy));
            fits(tester, notice);
            expect(inField(l.accountFamilyWallet), findsOneWidget);
            expect(saveAction(tester), isNull, reason: 'showing the wallet is no change');
            await changeAmount(tester, l);
            await save(tester);
            expect(patchBody(), {'amount': 350});
            expect(notice, findsOneWidget);
            await tester.pumpWidget(const SizedBox());
          }
        });

        testWidgets('$lang: an archived account the app does not have is "The account"', (tester) async {
          _accounts = [];
          _repeats = [mine(archived: true)];
          await _openFromList(tester, 'Rent', family: meAye(), lang: lang, width: 360);
          expect(find.text(l.repeatPaidFromArchived(null)), findsOneWidget);
          fits(tester, find.text(l.repeatPaidFromArchived(null)));
          expect(inField(l.accountFamilyWallet), findsOneWidget);
        });
      }

      test('the archived notice, word for word', () {
        expect(en.repeatPaidFromArchived('KBZPay'),
            'KBZPay is archived, so this is now paid from the Family wallet.');
        expect(en.repeatPaidFromArchived(null),
            'The account is archived, so this is now paid from the Family wallet.');
      });

      testWidgets('who pays, where I cannot change it (a stopped repeat of mine): the line, as there is no field',
          (tester) async {
        _accounts = [kbz()];
        _repeats = [
          {...mine(), 'status': 'stopped', 'can_change': false}
        ];
        await _openFromList(tester, 'Rent', family: meAye());
        expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
        expect(find.text(en.accountPaidBy('Aye')), findsOneWidget);
      });

      testWidgets('an older server (no paid_by, no paid_from_archived): no line, no notice, my account as today',
          (tester) async {
        _accounts = [kbz(archived: true)];
        _repeats = [repeat('r1', addedBy: aye, accountId: 'w-usd', paidFromAccountId: 'kbz')];
        await _openFromList(tester, 'Rent', family: meAye());
        expect(find.text(en.accountPaidBy('Aye')), findsNothing);
        expect(find.byKey(const ValueKey('repeat-account-archived')), findsNothing);
        expect(inField('KBZPay'), findsOneWidget);
        expect(saveAction(tester), isNull);
      });

      testWidgets('an income repeat offers only the Family wallet', (tester) async {
        _accounts = [account('kbz', 'usd')];
        _repeats = [
          {...repeat('r1', addedBy: aye, accountId: 'w-usd'), 'type': 'inflow'}
        ];
        await _openFromList(tester, 'Rent', family: meAye());
        await tester.ensureVisible(find.byKey(AccountPickerField.fieldKey));
        await tester.tap(find.byKey(AccountPickerField.fieldKey));
        await tester.pumpAndSettle();
        expect(find.byKey(AccountPickerField.choiceKey(familyWalletId)), findsOneWidget);
        expect(find.byKey(AccountPickerField.choiceKey('kbz')), findsNothing);
      });

      testWidgets('someone else\'s repeat has no account field, even where it can be changed', (tester) async {
        _accounts = [account('kbz', 'usd')];
        _repeats = [
          repeat('r1', addedBy: {'member_id': 'm2', 'display_name': 'Mya'}, accountId: 'w-usd'),
        ];
        await _openFromList(tester, 'Rent', family: meAye());
        expect(find.byKey(AccountPickerField.fieldKey), findsNothing);
      });
    });

    testWidgets('picking another category sends category_id only', (tester) async {
      _repeats = [repeat('r1')];
      await _openFromList(tester, 'Rent');
      await tester.tap(find.byKey(const ValueKey('repeat-category')));
      await tester.pumpAndSettle();
      // Every category is listed at once, under its group.
      await tester.tap(find.text('Utilities'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('repeat-save')));
      await tester.pumpAndSettle();
      final patch = requests.singleWhere((r) => r.method == 'PATCH');
      expect(jsonDecode(patch.body), {'category_id': 'c-Utilities'});
    });

    testWidgets('a new frequency takes its day from the start date, and is sent with it', (tester) async {
      _repeats = [repeat('r1')]; // monthly on the 1st, started on Sunday 1 November 2026
      await _openFromList(tester, 'Rent');
      await tester.ensureVisible(find.byKey(const ValueKey('repeat-schedule')));
      await tester.tap(find.byKey(const ValueKey('repeat-schedule')));
      await tester.pumpAndSettle();
      expect(find.widgetWithText(SheetChip, en.offLabel), findsNothing);
      await tester.tap(find.widgetWithText(SheetChip, en.weekly));
      await tester.pumpAndSettle();
      expect(tester.widget<SheetChip>(find.widgetWithText(SheetChip, en.weekdaySun)).selected, isTrue);
      await tester.tap(find.text(en.doneLabel));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('repeat-save')));
      await tester.pumpAndSettle();
      final patch = requests.singleWhere((r) => r.method == 'PATCH');
      final body = jsonDecode(patch.body) as Map<String, dynamic>;
      expect(body.keys, ['schedule']);
      expect(body['schedule']['frequency'], 'weekly');
      expect(body['schedule']['day_of_week'], 6);
    });

    testWidgets('a refused change shows the server message', (tester) async {
      _repeats = [repeat('r1')];
      await _openFromList(tester, 'Rent');
      _missing.add('r1');
      await tester.tap(find.byKey(const ValueKey('repeat-amount')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '350');
      await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text(en.save)));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('repeat-save')));
      await tester.pumpAndSettle();
      expect(find.text('Repeat not found.'), findsOneWidget);
    });

    testWidgets('the entries link opens the entries list for this repeat', (tester) async {
      _repeats = [repeat('r1')];
      await _openFromList(tester, 'Rent');
      await tester.ensureVisible(find.byKey(const ValueKey('repeat-entries')));
      await tester.tap(find.byKey(const ValueKey('repeat-entries')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      final list = tester.widget<TransactionsListScreen>(find.byType(TransactionsListScreen));
      expect(list.initialRepeatId, 'r1');
      expect(list.initialRepeatName, 'Rent');
    });
  });

  group('the entries screen and the opener', () {
    testWidgets('its app bar has the Repeats button, which opens /repeats', (tester) async {
      tester.view.physicalSize = const Size(390 * 3, 900 * 3);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MultiProvider(
        providers: [
          ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
          ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
        ],
        child: MaterialApp(
          localizationsDelegates: const [
            AppLocalizations.delegate,
            GlobalMaterialLocalizations.delegate,
            GlobalWidgetsLocalizations.delegate,
            GlobalCupertinoLocalizations.delegate,
          ],
          supportedLocales: const [Locale('en'), Locale('my')],
          routes: {'/repeats': (_) => const Scaffold(body: Text('repeats page'))},
          home: TransactionsListScreen(),
        ),
      ));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('entries-repeats')));
      await tester.pumpAndSettle();
      expect(find.text('repeats page'), findsOneWidget);
    });

    Future<void> pumpEntries(WidgetTester tester, Widget screen, String lang) async {
      tester.view.physicalSize = const Size(360 * 3, 640 * 3);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(_app(screen, lang: lang));
      await tester.pumpAndSettle();
    }

    for (final lang in ['en', 'my']) {
      testWidgets('$lang 360x640 with filters: the Repeats button is 48 dp and nothing overflows', (tester) async {
        final l = AppLocalizations(Locale(lang));
        await pumpEntries(
          tester,
          TransactionsListScreen(
            initialType: TransactionType.outflow,
            initialStartDate: DateTime(2026, 11, 1),
            initialEndDate: DateTime(2026, 11, 30),
            initialCurrency: Currency.mmk,
            initialRepeatId: 'r1',
            initialRepeatName: 'A repeat with a very long note that cannot fit on one line of a small phone',
          ),
          lang,
        );
        expect(tester.takeException(), isNull);
        final size = tester.getSize(find.byKey(const ValueKey('entries-repeats')));
        expect(size.width, greaterThanOrEqualTo(48));
        expect(size.height, greaterThanOrEqualTo(48));
        expect(tester.getRect(find.byKey(const ValueKey('entries-repeats'))).right, lessThanOrEqualTo(360));
        final chip = find.byKey(const ValueKey('entries-repeat-filter'));
        expect(tester.getRect(chip).left, greaterThanOrEqualTo(0));
        expect(tester.getRect(chip).right, lessThanOrEqualTo(360));
        // The name is shortened, so the words that say what the filter is stay.
        final label = find.descendant(of: chip, matching: find.text(l.repeatCopiesOf('A repeat with a very\u2026')));
        expect(label, findsOneWidget);
        expect(tester.widget<Text>(label).maxLines, 2);
        expect(tester.getSize(label).height, greaterThan(30), reason: 'it wraps onto a second line');
        expect(find.byTooltip(l.clearAllFiltersButton), findsOneWidget);
      });
    }

    testWidgets("a repeat's copies say so, and removing the chip lists everything again", (tester) async {
      await pumpEntries(tester, const TransactionsListScreen(initialRepeatId: 'r1', initialRepeatName: 'Rent'), 'en');
      expect(find.text(en.repeatCopiesOf('Rent')), findsOneWidget);
      expect(requests.lastWhere((r) => r.url.path == '/api/transactions').url.queryParameters['repeat_id'], 'r1');

      await tester.tap(find.byTooltip(en.clear));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('entries-repeat-filter')), findsNothing);
      expect(find.byTooltip(en.clearAllFiltersButton), findsNothing);
      expect(
          requests.lastWhere((r) => r.url.path == '/api/transactions').url.queryParameters.containsKey('repeat_id'),
          isFalse);
    });

    testWidgets('the unfiltered list has no repeat chip', (tester) async {
      await pumpEntries(tester, const TransactionsListScreen(), 'en');
      expect(find.byKey(const ValueKey('entries-repeat-filter')), findsNothing);
    });

    testWidgets('an ended notice for a repeat that is gone falls back to the entries', (tester) async {
      final key = GlobalKey<NavigatorState>();
      await tester.pumpWidget(MaterialApp(
        navigatorKey: key,
        home: const Scaffold(body: Text('home')),
        onGenerateRoute: (settings) => settings.name == '/transactions'
            ? MaterialPageRoute<void>(builder: (_) => const Scaffold(body: Text('entries page')))
            : null,
      ));
      final opener = NotificationOpener(navigatorKey: key, budgets: BudgetProvider(), goals: GoalProvider());
      _missing.add('gone');
      for (final type in ['recurring_transaction_ended', 'recurring_transaction_disabled']) {
        final opened = opener.open(type, subjectId: 'gone');
        await tester.pumpAndSettle();
        expect(await opened, isTrue, reason: type);
        expect(find.text('entries page'), findsOneWidget, reason: type);
        key.currentState!.pop();
        await tester.pumpAndSettle();
      }
      expect(requests.where((r) => r.url.path == '/api/repeats/gone').length, 2);
    });

    testWidgets('an ended notice for a repeat opens its screen', (tester) async {
      _repeats = [repeat('r1', status: 'ended', stoppedOn: '2026-10-20')];
      final key = GlobalKey<NavigatorState>();
      await tester.pumpWidget(_app(const SizedBox(), navigatorKey: key));
      await tester.pumpAndSettle(); // the localizations load first
      final opener = NotificationOpener(navigatorKey: key, budgets: BudgetProvider(), goals: GoalProvider());
      final opened = opener.open('recurring_transaction_ended', subjectId: 'r1');
      await tester.pumpAndSettle();
      expect(await opened, isTrue);
      expect(find.byType(RepeatScreen), findsOneWidget);
    });
  });
}

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}
