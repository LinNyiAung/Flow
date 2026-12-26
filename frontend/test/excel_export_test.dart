import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/report.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/report/reports_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:open_filex/open_filex.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Excel beside PDF in "Export this report".

final _en = AppLocalizations(const Locale('en'));

FinancialReport _report(int entries) => FinancialReport(
      period: ReportPeriod.month,
      startDate: DateTime(2026, 11, 1),
      endDate: DateTime(2026, 11, 30, 23, 59, 59),
      totalInflow: 0,
      totalOutflow: 0,
      netBalance: 0,
      inflowByCategory: const [],
      outflowByCategory: const [],
      goals: const [],
      totalAllocatedToGoals: 0,
      totalTransactions: entries,
      inflowCount: 0,
      outflowCount: 0,
      averageDailyInflow: 0,
      averageDailyOutflow: 0,
      generatedAt: DateTime(2026, 11, 11),
      currency: Currency.thb,
    );

PlanStatus _status(Plan plan) => PlanStatus(plan: plan, features: {
      PlanFeature.reports: FeatureAllowance(
          mode: plan == Plan.free ? FeatureAllowance.modeLocked : FeatureAllowance.modeIncluded),
    });

late List<http.Request> _requests;
late http.Response Function() _file;
late List<Object> _entries;
late List<ReportFile> _saved;
late ResultType _openAnswer;

List<http.Request> _calls(String path) => [for (final r in _requests) if (r.url.path == path) r];

Future<void> _pump(
  WidgetTester tester, {
  int entries = 12,
  Plan plan = Plan.plus,
  Locale locale = const Locale('en'),
  Size phone = const Size(390, 844),
  double scale = 1,
}) async {
  tester.view.physicalSize = phone * 3;
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearAllTestValues);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider(create: (_) => AuthProvider()),
      ChangeNotifierProvider(create: (_) => PlanProvider(loader: () async => _status(plan))),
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
      routes: {'/subscription': (_) => const Scaffold(body: Text('the plans'))},
      home: ReportsScreen(
        reportLoader: ({required period, startDate, endDate, currency}) async => _report(entries),
        saveFile: (file) async {
          _saved.add(file);
          return '/files/${file.filename}';
        },
        openFile: (path) async => OpenResult(type: _openAnswer),
      ),
    ),
  ));
  await tester.pumpAndSettle();
  final context = tester.element(find.byType(ReportsScreen));
  await Provider.of<PlanProvider>(context, listen: false).refresh();
  await tester.pumpAndSettle();
}

Future<void> _openSheet(WidgetTester tester) async {
  await tester.tap(find.byIcon(Icons.ios_share_rounded));
  await tester.pumpAndSettle();
}

/// Taps the Excel row.
Future<void> _export(WidgetTester tester) async {
  await _openSheet(tester);
  await tester.tap(find.byKey(ReportsScreen.excelRowKey));
  // Not until all is still: what was said would be gone.
  for (var i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 't'});
    _requests = [];
    _entries = [];
    _openAnswer = ResultType.done;
    _saved = [];
    _file = () => http.Response.bytes([80, 75, 3, 4], 200, headers: {
          'content-disposition': 'attachment; filename=entries_thb_20261101_20261130.xlsx',
        });
    ApiService.httpClientOverride = MockClient((request) async {
      _requests.add(request);
      return switch (request.url.path) {
        '/api/reports/export.xlsx' => _file(),
        '/api/transactions' => http.Response(jsonEncode(_entries), 200),
        _ => http.Response('{}', 200),
      };
    });
  });
  tearDown(() {
    ApiService.httpClientOverride = null;
    ApiService.bookMode = BookMode.personal;
  });

  testWidgets("the report's own period and currency, saved under the server's name", (tester) async {
    await _pump(tester);
    await _export(tester);
    final request = _calls('/api/reports/export.xlsx').single;
    expect(request.method, 'GET');
    expect(request.url.queryParameters, {
      'start_date': '2026-11-01',
      'end_date': '2026-11-30',
      'currency': 'thb',
    });
    expect(_calls('/api/transactions'), isEmpty);
    expect(_saved.single.filename, 'entries_thb_20261101_20261130.xlsx');
    expect(_saved.single.mimeType, ReportFile.excel);
    expect(_saved.single.bytes, [80, 75, 3, 4]);
    expect(find.text(_en.excelSaved), findsOneWidget);
    expect(find.text(_en.open), findsOneWidget);
  });

  testWidgets('of the book that is open', (tester) async {
    for (final (book, header) in [(BookMode.personal, null), (BookMode.family, 'family')]) {
      ApiService.bookMode = book;
      await _pump(tester);
      await _export(tester);
      expect(_calls('/api/reports/export.xlsx').last.headers['X-Book'], header);
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('a phone with nothing that opens the file says so', (tester) async {
    await _pump(tester);
    await _export(tester);
    _openAnswer = ResultType.noAppToOpen;
    await tester.tap(find.text(_en.open));
    await tester.pumpAndSettle();
    expect(find.text(_en.noAppToOpenFile), findsOneWidget);
  });

  testWidgets('the PDF is still asked for as before', (tester) async {
    await _pump(tester);
    await _openSheet(tester);
    await tester.tap(find.text('PDF'));
    await tester.pumpAndSettle();
    expect(_calls('/api/reports/download'), hasLength(1));
    expect(_calls('/api/reports/export.xlsx'), isEmpty);
  });

  testWidgets('a plan without reports goes to the plans, for the file as for the PDF', (tester) async {
    await _pump(tester, plan: Plan.free);
    await _export(tester);
    await tester.pumpAndSettle();
    expect(find.text('the plans'), findsOneWidget);
    expect(_calls('/api/reports/export.xlsx'), isEmpty);
  });

  testWidgets('a plan that ended meanwhile goes there too', (tester) async {
    _file = () => http.Response(
        jsonEncode({'detail': {'code': 'plan_feature_locked', 'message': 'Not in your plan', 'feature': 'reports'}}),
        403);
    await _pump(tester);
    await _export(tester);
    await tester.pumpAndSettle();
    expect(find.text('the plans'), findsOneWidget);
  });

  testWidgets('no entries is said, and no empty file is made', (tester) async {
    await _pump(tester, entries: 0);
    await _export(tester);
    expect(find.text(_en.excelNoEntries), findsOneWidget);
    expect(_calls('/api/transactions').single.url.queryParameters['currency'], 'thb');
    expect(_calls('/api/reports/export.xlsx'), isEmpty);
    expect(_saved, isEmpty);
  });

  testWidgets('only moves, which the report does not count: there is a file', (tester) async {
    _entries = [
      {
        'id': 't1',
        'book_id': 'u1',
        'type': 'outflow',
        'main_category': 'Transfer',
        'sub_category': 'Transfer',
        'date': '2026-11-10T09:30:00',
        'amount': 100,
        'currency': 'thb',
        'move_id': 'm1',
        'move_kind': 'own_accounts',
        'created_at': '2026-11-10T09:30:00Z',
        'updated_at': '2026-11-10T09:30:00Z',
      }
    ];
    await _pump(tester, entries: 0);
    await _export(tester);
    expect(_calls('/api/reports/export.xlsx'), hasLength(1));
    expect(find.text(_en.excelSaved), findsOneWidget);
  });

  testWidgets("too many entries: the server's own words", (tester) async {
    _file = () => http.Response(
        jsonEncode({'detail': {'code': 'export_too_long', 'message': 'More than 10,000 entries. Choose a shorter period.'}}),
        422);
    await _pump(tester);
    await _export(tester);
    expect(find.text('More than 10,000 entries. Choose a shorter period.'), findsOneWidget);
    expect(_saved, isEmpty);
  });

  testWidgets('a server without it, and no connection', (tester) async {
    _file = () => http.Response('{"detail": "Not Found"}', 404);
    await _pump(tester);
    await _export(tester);
    expect(find.text(_en.excelUnavailable), findsOneWidget);

    _file = () => throw const SocketException('gone');
    ScaffoldMessenger.of(tester.element(find.byType(ReportsScreen))).clearSnackBars();
    await tester.pumpAndSettle();
    await _export(tester);
    expect(find.textContaining(_en.excelFailed), findsOneWidget);
    // It can be tried again.
    expect(find.byIcon(Icons.ios_share_rounded), findsOneWidget);
  });

  for (final lang in ['en', 'my']) {
    for (final scale in [1.0, 2.0]) {
      testWidgets('the sheet fits a narrow phone and names its rows ($lang x$scale)', (tester) async {
        final handle = tester.ensureSemantics();
        final l = AppLocalizations(Locale(lang));
        await _pump(tester, locale: Locale(lang), phone: const Size(320, 568), scale: scale);
        while (tester.takeException() != null) {} // the report under it is not what is looked at
        await _openSheet(tester);
        expect(tester.takeException(), isNull);
        await tester.ensureVisible(find.byKey(ReportsScreen.excelRowKey));
        await tester.pumpAndSettle();
        expect(find.byKey(ReportsScreen.excelRowKey).hitTestable(), findsOneWidget);
        final row = tester.getSemantics(find.byKey(ReportsScreen.excelRowKey)).getSemanticsData();
        expect(row.label, 'Excel\n${l.excelOneRowEach}');
        expect(row.hasFlag(SemanticsFlag.isButton), isTrue);
        expect(row.hasAction(SemanticsAction.tap), isTrue);
        await tester.ensureVisible(find.text(l.sendItOn));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        handle.dispose();
      });
    }
  }
}
