import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/goals/goals_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// A goals list that could not be read never says that there are no goals.

final _en = AppLocalizations(const Locale('en'));

late bool _down;
late List<Map<String, dynamic>> _goals;

const _car = {
  'id': 'g1',
  'book_id': 'u1',
  'name': 'A car',
  'target_amount': 1000,
  'current_amount': 100,
  'goal_type': 'savings',
  'status': 'active',
  'progress_percentage': 10,
  'currency': 'mmk',
  'created_at': '2026-11-10T12:00:00Z',
  'updated_at': '2026-11-10T12:00:00Z',
};

Future<void> _pump(WidgetTester tester, {String lang = 'en', Size phone = const Size(390, 844), double scale = 1}) async {
  tester.view.physicalSize = phone * 3;
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearAllTestValues);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => NotificationProvider()),
    ],
    child: MaterialApp(
      locale: Locale(lang),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: GoalsScreen(),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 't'});
    _down = true;
    _goals = [];
    ApiService.httpClientOverride = MockClient((request) async {
      if (_down) return http.Response('{"detail": "down"}', 500);
      return http.Response(jsonEncode(request.url.path == '/api/goals' ? _goals : <String, dynamic>{}), 200);
    });
  });
  tearDown(() => ApiService.httpClientOverride = null);

  testWidgets('a failed load says so, and Try Again reads them', (tester) async {
    _goals = [_car];
    await _pump(tester);
    expect(find.text(_en.goalsLoadFailed), findsOneWidget);
    expect(find.text(_en.noGoalsYet), findsNothing);
    _down = false;
    await tester.tap(find.text(_en.tryAgain));
    await tester.pumpAndSettle();
    expect(find.text(_en.goalsLoadFailed), findsNothing);
    expect(find.text('A car'), findsOneWidget);
  });

  testWidgets('no goals is said once that is known', (tester) async {
    _down = false;
    await _pump(tester);
    expect(find.text(_en.goalsLoadFailed), findsNothing);
    expect(find.text(_en.noGoalsYet), findsOneWidget);
  });

  testWidgets('a list that is there stays when it is read again and that fails; another filter does not show it',
      (tester) async {
    _down = false;
    _goals = [_car];
    await _pump(tester);
    _down = true;
    await tester.drag(find.text('A car'), const Offset(0, 500));
    await tester.pumpAndSettle();
    expect(find.text('A car'), findsOneWidget);
    await tester.tap(find.text(_en.achieved).first);
    await tester.pumpAndSettle();
    expect(find.text('A car'), findsNothing);
    expect(find.text(_en.goalsLoadFailed), findsOneWidget);
  });

  for (final lang in ['en', 'my']) {
    testWidgets('it fits a narrow phone with large text ($lang)', (tester) async {
      await _pump(tester, lang: lang, phone: const Size(320, 568), scale: 2);
      final retry = find.text(AppLocalizations(Locale(lang)).tryAgain);
      await tester.scrollUntilVisible(retry, 100, scrollable: find.byType(Scrollable).first);
      expect(retry, findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
}
