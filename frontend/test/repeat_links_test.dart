import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/recurring_transaction.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/repeats/repeat_screen.dart';
import 'package:frontend/screens/transactions/edit_transaction_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/repeat_text.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

Transaction _entry({String? repeatId}) {
  final d = DateTime(2026, 11, 10, 12);
  return Transaction(
    id: 't1',
    bookId: 'u1',
    type: TransactionType.outflow,
    mainCategory: 'Housing',
    subCategory: 'Rent',
    date: d,
    amount: 300,
    currency: Currency.usd,
    createdAt: d,
    updatedAt: d,
    repeatId: repeatId,
  );
}

Future<void> _openEdit(WidgetTester tester, Transaction t) async {
  SharedPreferences.setMockInitialValues({});
  tester.view.physicalSize = const Size(390, 844) * 3;
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
    ],
    child: MaterialApp(
      locale: const Locale('en'),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: EditTransactionScreen(transaction: t),
    ),
  ));
  await tester.pumpAndSettle();
}

Map<String, dynamic> _json({Object? repeatId}) => {
      'id': 't1',
      'book_id': 'u1',
      'type': 'outflow',
      'main_category': 'Housing',
      'sub_category': 'Rent',
      'date': '2026-11-10T12:00:00',
      'amount': 300,
      'currency': 'usd',
      'created_at': '2026-11-10T12:00:00Z',
      'updated_at': '2026-11-10T12:00:00Z',
      if (repeatId != null) 'repeat_id': repeatId,
    };

void main() {
  final en = AppLocalizations(const Locale('en'));
  final my = AppLocalizations(const Locale('my'));

  group('Transaction.fromJson', () {
    test('reads repeat_id', () {
      expect(Transaction.fromJson(_json(repeatId: 'r1')).repeatId, 'r1');
    });
    test('repeat_id missing is null', () {
      expect(Transaction.fromJson(_json()).repeatId, isNull);
    });
  });

  group('Edit entry', () {
    testWidgets('an entry in a repeat shows the part-of-repeat row and no Repeat switch', (tester) async {
      await _openEdit(tester, _entry(repeatId: 'r1'));
      expect(find.byKey(const ValueKey('entry-part-of-repeat')), findsOneWidget);
      expect(find.text(en.partOfRepeat), findsOneWidget);
      expect(find.byType(Switch), findsNothing);
    });

    testWidgets('the part-of-repeat row adds the schedule once the repeat is read', (tester) async {
      ApiService.httpClientOverride = MockClient((request) async {
        if (request.url.path != '/api/repeats/r1') return http.Response('[]', 200);
        return http.Response(
            jsonEncode({
              'id': 'r1',
              'book_id': 'u1',
              'type': 'outflow',
              'category_id': 'c1',
              'main_category': 'Housing',
              'sub_category': 'Rent',
              'amount': 300,
              'currency': 'usd',
              'for_whom': [],
              'schedule': {'frequency': 'monthly', 'day_of_month': 1},
              'starts_at': '2026-11-01T09:00:00',
              'status': 'active',
              'can_change': true,
              'can_stop': true,
            }),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'});
      });
      addTearDown(() => ApiService.httpClientOverride = null);
      await _openEdit(tester, _entry(repeatId: 'r1'));
      expect(find.text('${en.partOfRepeat} · Monthly on the 1st'), findsOneWidget);
    });

    testWidgets('the row keeps the plain label when the repeat cannot be read', (tester) async {
      ApiService.httpClientOverride = MockClient((request) async => http.Response('no', 500));
      addTearDown(() => ApiService.httpClientOverride = null);
      await _openEdit(tester, _entry(repeatId: 'r1'));
      expect(find.text(en.partOfRepeat), findsOneWidget);
      expect(find.textContaining('${en.partOfRepeat} ·'), findsNothing);
    });

    testWidgets('an entry whose repeat was deleted meanwhile is a plain entry', (tester) async {
      ApiService.httpClientOverride = MockClient((request) async => http.Response(
          jsonEncode({
            'detail': {'code': 'not_found', 'message': 'Repeat not found.'}
          }),
          404,
          headers: {'content-type': 'application/json; charset=utf-8'}));
      addTearDown(() => ApiService.httpClientOverride = null);
      await _openEdit(tester, _entry(repeatId: 'r1'));
      expect(find.byKey(const ValueKey('entry-part-of-repeat')), findsNothing);
      expect(find.text('Repeat not found.'), findsNothing);
    });

    testWidgets('an entry without a repeat shows neither', (tester) async {
      await _openEdit(tester, _entry());
      expect(find.byKey(const ValueKey('entry-part-of-repeat')), findsNothing);
      expect(find.byType(Switch), findsNothing);
    });

    for (final (status, goesOn) in [('active', true), ('stopped', false), ('ended', false)]) {
      testWidgets('the delete sheet of an entry whose repeat is $status', (tester) async {
        ApiService.httpClientOverride = MockClient((request) async => request.url.path == '/api/repeats/r1'
            ? http.Response(
                jsonEncode({
                  'id': 'r1',
                  'book_id': 'u1',
                  'type': 'outflow',
                  'main_category': 'Housing',
                  'sub_category': 'Rent',
                  'amount': 300,
                  'currency': 'usd',
                  'schedule': {'frequency': 'monthly', 'day_of_month': 1},
                  'status': status,
                }),
                200)
            : http.Response('[]', 200));
        addTearDown(() => ApiService.httpClientOverride = null);
        await _openEdit(tester, _entry(repeatId: 'r1'));
        await tester.tap(find.byIcon(Icons.delete_outline_rounded));
        await tester.pumpAndSettle();
        // The spec's wording.
        expect(find.text('The repeat keeps going. You can stop it in Repeats.'), goesOn ? findsOneWidget : findsNothing);
        expect(find.text(en.repeatStaysAsItIs), findsNothing);
      });
    }

    testWidgets('a repeat that was stopped from the entry is not said to keep going', (tester) async {
      var status = 'active';
      ApiService.httpClientOverride = MockClient((request) async => request.url.path == '/api/repeats/r1'
          ? http.Response(
              jsonEncode({
                'id': 'r1',
                'book_id': 'u1',
                'type': 'outflow',
                'main_category': 'Housing',
                'sub_category': 'Rent',
                'amount': 300,
                'currency': 'usd',
                'schedule': {'frequency': 'monthly', 'day_of_month': 1},
                'status': status,
              }),
              200)
          : http.Response('[]', 200));
      addTearDown(() => ApiService.httpClientOverride = null);
      await _openEdit(tester, _entry(repeatId: 'r1'));
      await tester.ensureVisible(find.byKey(const ValueKey('entry-part-of-repeat')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('entry-part-of-repeat')));
      await tester.pumpAndSettle();
      expect(find.byType(RepeatScreen), findsOneWidget);
      status = 'stopped';
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      await tester.tap(find.byIcon(Icons.delete_outline_rounded));
      await tester.pumpAndSettle();
      expect(find.text(en.deleteConfirmMessage), findsOneWidget);
      expect(find.text(en.repeatKeepsGoing), findsNothing);
    });

    testWidgets('the delete sheet says what is true either way when the repeat could not be read', (tester) async {
      ApiService.httpClientOverride = MockClient((_) async => http.Response('{"detail": "down"}', 500));
      addTearDown(() => ApiService.httpClientOverride = null);
      await _openEdit(tester, _entry(repeatId: 'r1'));
      await tester.tap(find.byIcon(Icons.delete_outline_rounded));
      await tester.pumpAndSettle();
      expect(find.text(en.repeatKeepsGoing), findsNothing);
      expect(find.text(en.repeatStaysAsItIs), findsOneWidget);
    });

    testWidgets('the delete sheet of a plain entry does not', (tester) async {
      await _openEdit(tester, _entry());
      await tester.tap(find.byIcon(Icons.delete_outline_rounded));
      await tester.pumpAndSettle();
      expect(find.text(en.deleteConfirmMessage), findsOneWidget);
      expect(find.text(en.repeatKeepsGoing), findsNothing);
    });
  });

  group('repeatScheduleText', () {
    final cases = <String, RecurrenceConfig>{
      'monthly 31': RecurrenceConfig(frequency: RecurrenceFrequency.monthly, dayOfMonth: 31),
      'weekly Monday': RecurrenceConfig(frequency: RecurrenceFrequency.weekly, dayOfWeek: 0),
      'daily': RecurrenceConfig(frequency: RecurrenceFrequency.daily),
      'annually 5 March': RecurrenceConfig(frequency: RecurrenceFrequency.annually, month: 3, dayOfYear: 5),
    };
    cases.forEach((name, config) {
      test('$name: filled in and different in en and my', () {
        final e = repeatScheduleText(config, en);
        final m = repeatScheduleText(config, my);
        expect(e, isNotEmpty);
        expect(m, isNotEmpty);
        expect(e, isNot(m));
        expect(e, isNot(contains('{')));
        expect(m, isNot(contains('{')));
      });
    });

    test('English wording', () {
      expect(repeatScheduleText(cases['monthly 31']!, en), 'Monthly on the 31st');
      expect(repeatScheduleText(cases['weekly Monday']!, en), 'Every Monday');
      expect(repeatScheduleText(cases['daily']!, en), 'Daily');
      expect(repeatScheduleText(cases['annually 5 March']!, en), 'Every year on 5 March');
    });
  });
}
