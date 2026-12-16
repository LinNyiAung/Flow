import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/book_deletion.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/screens/family/family_deletion_sheet.dart';
import 'package:frontend/screens/family/family_deletions_screen.dart';
import 'package:frontend/screens/goals/goal_entry_tile.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final _en = AppLocalizations(const Locale('en'));
final _my = AppLocalizations(const Locale('my'));

// ---------------------------------------------------------------------------
// HTTP: ONE MockClient for the file (ApiService binds its inner client once).
// ---------------------------------------------------------------------------

late http.Response Function(http.Request) _respond;
final List<http.Request> _requests = [];
final _mock = MockClient((request) async {
  _requests.add(request);
  return _respond(request);
});

Future<T> _run<T>(Future<T> Function() call) => http.runWithClient(call, () => _mock);

http.Response _json(Object? body, [int status = 200]) => http.Response(jsonEncode(body), status,
    headers: {'content-type': 'application/json; charset=utf-8'});

// ---------------------------------------------------------------------------
// Data: what the server sends (see the snapshot shapes in the design).
// ---------------------------------------------------------------------------

const _deletedAt = '2026-11-12T08:00:00Z';

Map<String, dynamic> _txItem({String? description, String sub = 'Groceries', String? subMy}) => {
      'id': 't1',
      'book_id': 'b1',
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': sub,
      'main_category_my': 'အစားအသောက်',
      'sub_category_my': subMy,
      'date': '2026-11-10T00:00:00Z',
      'description': description,
      'amount': 60000,
      'currency': 'mmk',
      'created_at': '2026-11-10T01:00:00Z',
      'updated_at': '2026-11-10T01:00:00Z',
      'added_by': {'member_id': 'm2', 'display_name': 'Mum'},
      'for_whom': ['m3'],
    };

Map<String, dynamic> _record(String id, String type, String title, Map<String, dynamic> snapshot,
        {double? amount, String? currency = 'mmk'}) =>
    {
      'id': id,
      'item_type': type,
      'title': title,
      'amount': amount,
      'currency': currency,
      'deleted_at': _deletedAt,
      'deleted_by': {'member_id': 'm1', 'display_name': 'Dad'},
      'snapshot': snapshot,
    };

Map<String, dynamic> _entryRecord({String id = 'r1', String? description, String? subMy, List<Map>? forWhomNames}) =>
    _record(
      id,
      'entry',
      description ?? 'Groceries',
      {
        'version': 1,
        'item': _txItem(description: description, subMy: subMy),
        'for_whom_names': forWhomNames ??
            [
              {'member_id': 'm3', 'display_name': 'Kid'}
            ],
        'account_name': null,
        'paid_by': null,
        'payment_removed': false,
      },
      amount: 60000,
    );

Map<String, dynamic> _moveRecord({String id = 'r2', String direction = 'into_family'}) => _record(
      id,
      'move',
      direction == 'into_family' ? 'Moved to family wallet' : 'Moved from family wallet',
      {
        'version': 1,
        'item': {
          'move_id': 'mv1',
          'kind': 'family_wallet',
          'amount': 25000,
          'currency': 'mmk',
          'date': '2026-11-09T00:00:00Z',
          'description': null,
          'direction': direction,
          'member_id': 'm1',
          'member_name': 'Dad',
          'family_transaction_id': 't9',
          'wallet_account_id': 'w1',
        },
      },
      amount: 25000,
    );

Map<String, dynamic> _goalRecord({String id = 'r3'}) => _record(
      id,
      'goal',
      'Trip',
      {
        'version': 1,
        'item': {
          'id': 'g1',
          'book_id': 'b1',
          'name': 'Trip',
          'target_amount': 500000,
          'current_amount': 150000,
          'target_date': null,
          'goal_type': 'savings',
          'status': 'active',
          'progress_percentage': 30,
          'created_at': '2026-10-01T00:00:00Z',
          'updated_at': '2026-11-01T00:00:00Z',
          'achieved_at': null,
          'currency': 'mmk',
        },
        'history': {
          'entries': [
            {
              'id': 'e3',
              'kind': 'withdraw',
              'amount': -20000,
              'created_at': '2026-11-05T00:00:00Z',
              'added_by': {'member_id': 'm2', 'display_name': 'Mum'}
            },
            {
              'id': 'e2',
              'kind': 'add',
              'amount': 70000,
              'created_at': '2026-11-03T00:00:00Z',
              'added_by': {'member_id': 'm1', 'display_name': 'Dad'}
            },
            {
              'id': 'e1',
              'kind': 'start',
              'amount': 100000,
              'created_at': '2026-10-01T00:00:00Z',
              'added_by': {'member_id': 'm1', 'display_name': 'Dad'}
            },
          ],
          'total': 3,
        },
      },
      amount: 150000,
    );

Map<String, dynamic> _budgetRecord({String id = 'r4'}) => _record(
      id,
      'budget',
      'Food budget',
      {
        'version': 1,
        'item': {
          'id': 'bu1',
          'book_id': 'b1',
          'name': 'Food budget',
          'period': 'monthly',
          'start_date': '2026-11-01',
          'end_date': '2026-11-30',
          'category_budgets': [
            {
              'main_category': 'Food',
              'sub_category': null,
              'allocated_amount': 80000,
              'spent_amount': 10000,
              'percentage_used': 12.5,
              'is_exceeded': false,
            },
            {
              'main_category': 'Transport',
              'sub_category': 'Bus',
              'allocated_amount': 20000,
              'spent_amount': 0,
              'percentage_used': 0,
              'is_exceeded': false,
            },
          ],
          'total_budget': 100000,
          'total_spent': 10000,
          'remaining_budget': 90000,
          'percentage_used': 10,
          'status': 'active',
          'description': null,
          'is_active': true,
          'created_at': '2026-10-30T00:00:00Z',
          'updated_at': '2026-10-30T00:00:00Z',
          'currency': 'mmk',
        },
      },
      amount: 100000,
    );

BookDeletion _parsed(Map<String, dynamic> json) => BookDeletion.fromJson(json);

BookDeletionPage _page(List<Map<String, dynamic>> items, {String? next}) =>
    BookDeletionPage(items: items.map(_parsed).toList(), nextBefore: next);

String _date(String iso, {String locale = 'en'}) => AppDates.fullIn(parseInstant(iso), locale: locale);

// ---------------------------------------------------------------------------
// Loader and pumping.
// ---------------------------------------------------------------------------

/// Records each call; answers with the next of [pages] (the last one repeats),
/// or throws when [pages] is empty.
class _Loader {
  _Loader(this.pages);
  final List<BookDeletionPage> pages;
  final calls = <String?>[];

  Future<BookDeletionPage> call({int limit = 30, String? before}) async {
    calls.add(before);
    if (pages.isEmpty) throw Exception('boom');
    final i = calls.length - 1;
    return pages[i < pages.length ? i : pages.length - 1];
  }
}

class _FakeFamily extends FamilyProvider {
  _FakeFamily() {
    debugApply(FamilyOverview(
      family: const Family(id: 'f1', name: 'Aung family'),
      myMemberId: 'm1',
      myRole: 'owner',
      members: const [
        FamilyMember(id: 'm1', displayName: 'Dad', kind: 'account', role: 'owner', isMe: true),
        FamilyMember(id: 'm2', displayName: 'Mum', kind: 'account', role: 'member'),
        FamilyMember(id: 'm3', displayName: 'Kid', kind: 'placeholder'),
        FamilyMember(id: 'm4', displayName: 'Uncle', kind: 'account', role: 'member', status: 'former'),
      ],
    ));
  }
}

Future<void> _pump(WidgetTester tester, Widget home, {Locale locale = const Locale('en')}) async {
  tester.view.physicalSize = const Size(390 * 3, 1400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(ChangeNotifierProvider<FamilyProvider>.value(
    value: _FakeFamily(),
    child: MaterialApp(
      locale: locale,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: home,
    ),
  ));
  await tester.pumpAndSettle();
}

Future<void> _pumpList(WidgetTester tester, _Loader loader, {Locale locale = const Locale('en')}) =>
    _pump(tester, FamilyDeletionsScreen(loader: loader.call), locale: locale);

Finder _inSheet(Finder f) => find.descendant(of: find.byKey(FamilyDeletionSheet.sheetKey), matching: f);

Future<void> _open(WidgetTester tester, String id) async {
  await tester.tap(find.byKey(FamilyDeletionsScreen.rowKey(id)));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    _respond = (_) => _json({'items': [], 'next_before': null});
    _requests.clear();
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
  });

  group('models', () {
    test('a record of each type parses', () {
      final entry = _parsed(_entryRecord());
      expect(entry.itemType, BookDeletion.entry);
      expect(entry.entryItem!.amount, 60000);
      expect(entry.entryItem!.subCategory, 'Groceries');
      expect(entry.forWhomNames, ['Kid']);
      expect(entry.deletedBy.displayName, 'Dad');
      expect(entry.amount, 60000);
      expect(entry.currency, Currency.mmk);
      expect(entry.deletedAt, parseInstant(_deletedAt));
      expect(entry.goalItem, isNull);

      final goal = _parsed(_goalRecord());
      expect(goal.goalItem!.name, 'Trip');
      expect(goal.goalHistory.length, 3);
      expect(goal.entryItem, isNull);

      final budget = _parsed(_budgetRecord());
      expect(budget.budgetItem!.categoryBudgets.length, 2);

      expect(_parsed(_moveRecord()).moveIntoFamily, isTrue);
      expect(_parsed(_moveRecord(direction: 'out_of_family')).moveIntoFamily, isFalse);
    });

    test('an unknown version or a snapshot that does not parse gives null views and no throw', () {
      final v2 = _entryRecord();
      (v2['snapshot'] as Map)['version'] = 2;
      final future = _parsed(v2);
      expect(future.entryItem, isNull);
      expect(future.forWhomNames, isEmpty);

      final junk = _entryRecord();
      junk['snapshot'] = {'version': 1, 'item': 'junk'};
      expect(_parsed(junk).entryItem, isNull);

      final junkGoal = _goalRecord();
      junkGoal['snapshot'] = {'version': 1, 'item': {'name': 'x'}, 'history': 'junk'};
      final g = _parsed(junkGoal);
      expect(g.goalItem, isNull);
      expect(g.goalHistory, isEmpty);

      final v2Goal = _goalRecord();
      (v2Goal['snapshot'] as Map)['version'] = 2;
      expect(_parsed(v2Goal).goalHistory, isEmpty);

      final v2Move = _moveRecord();
      (v2Move['snapshot'] as Map)['version'] = 2;
      expect(_parsed(v2Move).moveIntoFamily, isFalse);

      final none = _record('r9', 'entry', 'x', {}, amount: null, currency: null);
      expect(_parsed(none).entryItem, isNull);
      expect(_parsed(none).amount, isNull);
      expect(_parsed(none).currency, isNull);
    });

    test('a page reads next_before, and null', () {
      final p = BookDeletionPage.fromJson({
        'items': [_entryRecord()],
        'next_before': 'r1',
      });
      expect(p.items.single.id, 'r1');
      expect(p.nextBefore, 'r1');
      expect(BookDeletionPage.fromJson({'items': [], 'next_before': null}).nextBefore, isNull);
    });

    test('a page skips a record it cannot read and keeps the good one', () {
      final noId = _entryRecord(id: 'x')..remove('id');
      final badType = _entryRecord(id: 'y')..['item_type'] = 7;
      final badDate = _entryRecord(id: 'z')..['deleted_at'] = 'not a date';
      final noDate = _entryRecord(id: 'w')..remove('deleted_at');
      final p = BookDeletionPage.fromJson({
        'items': [noId, badType, badDate, noDate, 'junk', _entryRecord(id: 'good')],
        'next_before': null,
      });
      expect(p.items.map((i) => i.id), ['good']);
    });

    test('the overview reads deletions_recent, 0 when absent', () {
      FamilyOverview o(Map<String, dynamic> extra) => FamilyOverview.fromJson({
            'family': {'id': 'f1', 'name': 'A'},
            ...extra,
          });
      expect(o({'deletions_recent': 4}).deletionsRecent, 4);
      expect(o({}).deletionsRecent, 0);
    });
  });

  group('api', () {
    test('getFamilyDeletions sends limit and before', () async {
      _respond = (_) => _json({'items': [], 'next_before': null});
      await _run(() => ApiService.getFamilyDeletions(limit: 30, before: 'abc'));
      expect(_requests.single.method, 'GET');
      expect(_requests.single.url.path, '/api/family/deletions');
      expect(_requests.single.url.query, 'limit=30&before=abc');
    });

    test('without before there is no before parameter', () async {
      _respond = (_) => _json({'items': [_entryRecord()], 'next_before': 'r1'});
      final page = await _run(() => ApiService.getFamilyDeletions());
      expect(_requests.single.url.queryParameters, {'limit': '30'});
      expect(page.items.single.id, 'r1');
      expect(page.nextBefore, 'r1');
    });

    test('no_family comes back as an ApiException with its code', () async {
      _respond = (_) => _json({
            'detail': {'code': 'no_family', 'message': 'You are not in a family.'}
          }, 409);
      Object? error;
      await _run(() async {
        try {
          await ApiService.getFamilyDeletions();
        } catch (e) {
          error = e;
        }
      });
      expect(error, isA<ApiException>());
      expect((error as ApiException).code, 'no_family');
    });
  });

  group('the list', () {
    final four = [
      _entryRecord(id: 'r1'),
      _moveRecord(id: 'r2'),
      _goalRecord(id: 'r3'),
      _budgetRecord(id: 'r4'),
    ];

    testWidgets('one row per record, with its icon, amount and who deleted it', (tester) async {
      final loader = _Loader([_page(four)]);
      await _pumpList(tester, loader);
      expect(loader.calls, [null]);
      for (final id in ['r1', 'r2', 'r3', 'r4']) {
        expect(find.byKey(FamilyDeletionsScreen.rowKey(id)), findsOneWidget);
      }
      Finder icon(String id, IconData i) =>
          find.descendant(of: find.byKey(FamilyDeletionsScreen.rowKey(id)), matching: find.byIcon(i));
      expect(icon('r1', Icons.receipt_long_rounded), findsOneWidget);
      expect(icon('r2', Icons.swap_horiz_rounded), findsOneWidget);
      expect(icon('r3', Icons.flag_rounded), findsOneWidget);
      expect(icon('r4', Icons.pie_chart_rounded), findsOneWidget);
      expect(find.text(formatMoney(60000, Currency.mmk)), findsOneWidget);
      expect(find.text(formatMoney(25000, Currency.mmk)), findsOneWidget);
      expect(find.text(formatMoney(150000, Currency.mmk)), findsOneWidget);
      expect(find.text(formatMoney(100000, Currency.mmk)), findsOneWidget);
      expect(find.text('Deleted by Dad · ${_date(_deletedAt)}'), findsNWidgets(4));
    });

    testWidgets('titles: a move by its direction, an entry without a note by its category', (tester) async {
      final loader = _Loader([_page(four)]);
      await _pumpList(tester, loader);
      expect(find.text('Moved to family wallet'), findsOneWidget);
      expect(find.text('Groceries'), findsOneWidget, reason: 'no note: the category');
      expect(find.text('Trip'), findsOneWidget);
      expect(find.text('Food budget'), findsOneWidget);
    });

    testWidgets('a move out of the family wallet reads by its direction', (tester) async {
      await _pumpList(tester, _Loader([_page([_moveRecord(direction: 'out_of_family')])]));
      expect(find.text(_en.transferFromFamily), findsOneWidget);
    });

    testWidgets('an entry with a note shows the note', (tester) async {
      final loader = _Loader([_page([_entryRecord(description: 'Rice and oil')])]);
      await _pumpList(tester, loader);
      expect(find.text('Rice and oil'), findsOneWidget);
      expect(find.text('Groceries'), findsNothing);
    });

    testWidgets('Show more loads before the last id and appends; it goes when there is no more', (tester) async {
      final loader = _Loader([
        _page([_entryRecord(id: 'r1'), _moveRecord(id: 'r2')], next: 'r2'),
        _page([_goalRecord(id: 'r3')]),
      ]);
      await _pumpList(tester, loader);
      expect(find.byKey(FamilyDeletionsScreen.loadMoreKey), findsOneWidget);
      expect(find.text(_en.familyDeletedLoadMore), findsOneWidget);
      await tester.tap(find.byKey(FamilyDeletionsScreen.loadMoreKey));
      await tester.pumpAndSettle();
      expect(loader.calls, [null, 'r2']);
      for (final id in ['r1', 'r2', 'r3']) {
        expect(find.byKey(FamilyDeletionsScreen.rowKey(id)), findsOneWidget);
      }
      expect(find.byKey(FamilyDeletionsScreen.loadMoreKey), findsNothing);
    });

    testWidgets('without a next page there is no Show more', (tester) async {
      await _pumpList(tester, _Loader([_page(four)]));
      expect(find.byKey(FamilyDeletionsScreen.loadMoreKey), findsNothing);
    });

    testWidgets('an empty page says nothing was deleted, with no mascot', (tester) async {
      await _pumpList(tester, _Loader([_page([])]));
      expect(find.text(_en.familyDeletedNone), findsOneWidget);
      expect(find.byType(Mascot), findsNothing);
    });

    testWidgets('a failing load says so, and Retry loads again', (tester) async {
      final loader = _Loader([]);
      await _pumpList(tester, loader);
      expect(find.text(_en.familyDeletedLoadFailed), findsOneWidget);
      expect(loader.calls.length, 1);
      await tester.tap(find.byKey(FamilyDeletionsScreen.retryKey));
      await tester.pumpAndSettle();
      expect(loader.calls.length, 2);
    });

    testWidgets('a failed refresh keeps the list and says so; a failed first load still shows the error view',
        (tester) async {
      var calls = 0;
      Future<BookDeletionPage> load({int limit = 30, String? before}) async {
        calls++;
        if (calls == 1) return _page(four);
        throw Exception('boom');
      }

      await _pump(tester, FamilyDeletionsScreen(loader: load));
      expect(find.byKey(FamilyDeletionsScreen.rowKey('r1')), findsOneWidget);
      await tester.fling(find.byType(Scrollable).first, const Offset(0, 400), 1000);
      await tester.pumpAndSettle();
      expect(calls, 2);
      expect(find.byKey(FamilyDeletionsScreen.rowKey('r1')), findsOneWidget, reason: 'the list stays');
      expect(find.byKey(FamilyDeletionsScreen.retryKey), findsNothing);
      expect(find.text(_en.familyDeletedLoadFailed), findsOneWidget, reason: 'the snackbar');
      expect(find.byType(SnackBar), findsOneWidget);
    });

    testWidgets('a Show more that comes back after a refresh is dropped (no duplicate rows)', (tester) async {
      final more = Completer<BookDeletionPage>();
      var firsts = 0;
      Future<BookDeletionPage> load({int limit = 30, String? before}) {
        if (before != null) return more.future;
        firsts++;
        return Future.value(_page([_entryRecord(id: 'r1'), _moveRecord(id: 'r2')], next: 'r2'));
      }

      await _pump(tester, FamilyDeletionsScreen(loader: load));
      await tester.tap(find.byKey(FamilyDeletionsScreen.loadMoreKey));
      await tester.pump();
      await tester.fling(find.byType(Scrollable).first, const Offset(0, 400), 1000);
      await tester.pumpAndSettle();
      expect(firsts, 2);
      more.complete(_page([_goalRecord(id: 'r3')]));
      await tester.pumpAndSettle();
      expect(find.byKey(FamilyDeletionsScreen.rowKey('r1')), findsOneWidget);
      expect(find.byKey(FamilyDeletionsScreen.rowKey('r2')), findsOneWidget);
      expect(find.byKey(FamilyDeletionsScreen.rowKey('r3')), findsNothing, reason: 'the stale page is ignored');
      expect(find.byKey(FamilyDeletionsScreen.loadMoreKey), findsOneWidget);
    });

    testWidgets('a former member who deleted is marked former', (tester) async {
      final record = _entryRecord();
      record['deleted_by'] = {'member_id': 'm4', 'display_name': 'Uncle'};
      await _pumpList(tester, _Loader([_page([record])]));
      expect(find.textContaining('Deleted by Uncle (former)'), findsOneWidget);
    });
  });

  group('the detail sheet', () {
    testWidgets('entry: category, note, who added it and who it was for', (tester) async {
      await _pumpList(tester, _Loader([_page([_entryRecord(description: 'Rice and oil')])]));
      await _open(tester, 'r1');
      expect(find.byKey(FamilyDeletionSheet.sheetKey), findsOneWidget);
      expect(_inSheet(find.text(_en.familyDeletedEntry)), findsOneWidget);
      expect(_inSheet(find.text('Rice and oil')), findsNWidgets(2), reason: 'title and note');
      expect(_inSheet(find.text('Groceries')), findsOneWidget);
      expect(_inSheet(find.text(formatMoney(60000, Currency.mmk))), findsOneWidget);
      expect(_inSheet(find.text('Added by Mum')), findsOneWidget);
      expect(_inSheet(find.text('Kid')), findsOneWidget);
      expect(_inSheet(find.text(_en.wholeFamily)), findsNothing);
      expect(_inSheet(find.text('Deleted by Dad · ${_date(_deletedAt)}')), findsOneWidget);
    });

    testWidgets('entry for the whole family says so', (tester) async {
      await _pumpList(tester, _Loader([_page([_entryRecord(forWhomNames: [])])]));
      await _open(tester, 'r1');
      expect(_inSheet(find.text(_en.wholeFamily)), findsOneWidget);
    });

    testWidgets('goal: target, saved and the whole history', (tester) async {
      await _pumpList(tester, _Loader([_page([_goalRecord()])]));
      await _open(tester, 'r3');
      expect(_inSheet(find.text(_en.familyDeletedGoal)), findsOneWidget);
      expect(_inSheet(find.text(formatMoney(500000, Currency.mmk))), findsOneWidget, reason: 'target');
      expect(_inSheet(find.text(formatMoney(150000, Currency.mmk))), findsNWidgets(2), reason: 'header and saved');
      expect(_inSheet(find.byType(GoalEntryTile)), findsNWidgets(3));
      expect(_inSheet(find.text('Mum')), findsOneWidget, reason: 'the history names who did it');
    });

    testWidgets('budget: the period, the total and a line per category', (tester) async {
      await _pumpList(tester, _Loader([_page([_budgetRecord()])]));
      await _open(tester, 'r4');
      expect(_inSheet(find.text(_en.familyDeletedBudget)), findsOneWidget);
      expect(_inSheet(find.textContaining(_en.monthly)), findsOneWidget);
      expect(_inSheet(find.text(formatMoney(100000, Currency.mmk))), findsNWidgets(2), reason: 'header and total');
      expect(_inSheet(find.text('Food')), findsOneWidget);
      expect(_inSheet(find.text(formatMoney(80000, Currency.mmk))), findsOneWidget);
      expect(_inSheet(find.text('Transport - Bus')), findsOneWidget);
      expect(_inSheet(find.text(formatMoney(20000, Currency.mmk))), findsOneWidget);
    });

    testWidgets('move: the direction and who made it', (tester) async {
      await _pumpList(tester, _Loader([_page([_moveRecord()])]));
      await _open(tester, 'r2');
      expect(_inSheet(find.text(_en.familyDeletedMove)), findsOneWidget);
      expect(_inSheet(find.text(_en.transferToFamily)), findsOneWidget, reason: 'the title only, once');
      expect(_inSheet(find.text('Added by Dad')), findsOneWidget);
      expect(_inSheet(find.text(formatMoney(25000, Currency.mmk))), findsOneWidget, reason: 'the header only, once');
    });

    testWidgets('move: "Added by" is the deleter\'s current name, not the one stored with the move', (tester) async {
      final record = _moveRecord();
      ((record['snapshot'] as Map)['item'] as Map)['member_name'] = 'Old Dad';
      await _pumpList(tester, _Loader([_page([record])]));
      await _open(tester, 'r2');
      expect(_inSheet(find.text('Added by Dad')), findsOneWidget);
      expect(_inSheet(find.textContaining('Old Dad')), findsNothing);
    });

    testWidgets('an unknown version shows only the header and the footer', (tester) async {
      final record = _entryRecord(description: 'Rice and oil');
      (record['snapshot'] as Map)['version'] = 2;
      await _pumpList(tester, _Loader([_page([record])]));
      await _open(tester, 'r1');
      expect(_inSheet(find.text('Rice and oil')), findsOneWidget, reason: 'the title only');
      expect(_inSheet(find.text('Added by Mum')), findsNothing);
      expect(_inSheet(find.text(_en.categoryLabel)), findsNothing);
      expect(_inSheet(find.text('Deleted by Dad · ${_date(_deletedAt)}')), findsOneWidget);
    });
  });

  group('Myanmar', () {
    const my = Locale('my');

    testWidgets('the list and an entry sheet use the Myanmar strings and category name', (tester) async {
      final loader = _Loader([
        _page([_entryRecord(id: 'r1', subMy: 'ကုန်စုံ'), _moveRecord(id: 'r2')]),
      ]);
      await _pumpList(tester, loader, locale: my);
      expect(find.text('ကုန်စုံ'), findsOneWidget, reason: 'no note: the Myanmar category name');
      expect(find.text(_my.transferToFamily), findsOneWidget);
      expect(find.textContaining('Dad ဖျက်ခဲ့သည် ·'), findsNWidgets(2));
      expect(_my.familyDeletedItems, 'ဖျက်ထားသောအရာများ');

      await _open(tester, 'r1');
      expect(_inSheet(find.text(_my.familyDeletedEntry)), findsOneWidget);
      expect(_inSheet(find.text('ကုန်စုံ')), findsNWidgets(2), reason: 'title and category');
      expect(_inSheet(find.text(_my.addedByName('Mum'))), findsOneWidget);
      expect(find.text('Deleted by Dad'), findsNothing);
    });

    test('the new strings exist in both languages', () {
      expect(_my.familyDeletedRecent(3), 'ပြီးခဲ့သော ရက် ၃၀ အတွင်း 3 ခု');
      expect(_en.familyDeletedRecent(3), '3 in the last 30 days');
      expect(_my.familyDeletedBy('Dad', 'x'), 'Dad ဖျက်ခဲ့သည် · x');
      for (final l in [_en, _my]) {
        for (final s in [
          l.familyDeletedItems,
          l.familyDeletedNone,
          l.familyDeletedLoadMore,
          l.familyDeletedLoadFailed,
          l.familyDeletedEntry,
          l.familyDeletedGoal,
          l.familyDeletedBudget,
          l.familyDeletedMove,
        ]) {
          expect(s.trim(), isNotEmpty);
        }
      }
    });
  });
}
