import 'dart:async';
import 'dart:convert';
import 'dart:ui' as ui;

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
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/theme_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/charts/inflow_analytics_screen.dart';
import 'package:frontend/screens/charts/outflow_analytics_screen.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/screens/insights/insights_screen.dart';
import 'package:frontend/screens/settings/notification_settings_screen.dart';
import 'package:frontend/screens/settings/settings_screen.dart';
import 'package:frontend/screens/welcome/welcome_guide_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Settings, the two analytics screens and Home's budgets on narrow phones and
/// with large text: nothing overflows, no text is squeezed or pushed off the
/// screen, and no money figure is cut or broken over lines.
///
/// English is drawn in the test font, whose letters are all as wide as they
/// are high (wider than Manrope's), Myanmar in the app's own font.

const _phones = [Size(320, 568), Size(360, 640), Size(400, 800)];
const _scales = [1.0, 1.3, 2.0];
const _languages = ['en', 'my'];

class _FakeNotifications extends NotificationProvider {
  @override
  int get unreadCount => 12;
  @override
  Future<void> fetchUnreadCount() async {}
}

enum _Has { free, trial, paid }

class _Auth extends AuthProvider {
  _Auth([this.has = _Has.free]);
  final _Has has;
  @override
  User get user => User(
        id: 'u1',
        name: 'Daw Khin Myat Noe Thandar Aung',
        email: 'khin.myat.noe.thandar.aung@example-company.com',
        createdAt: DateTime(2025),
        plan: has == _Has.free ? Plan.free : Plan.plus,
        isTrial: has == _Has.trial,
        subscriptionExpiresAt: has == _Has.free ? null : DateTime.now().add(const Duration(days: 20)),
        defaultCurrency: Currency.mmk,
      );
  @override
  Plan get plan => user.effectivePlan;
  @override
  bool get isPaid => user.isPaid;
  @override
  bool get isTrial => user.isTrial;
  @override
  DateTime? get subscriptionExpiresAt => user.subscriptionExpiresAt;
  @override
  Currency get defaultCurrency => Currency.mmk;
}

/// A budget over its limit and one near it.
List<Map<String, dynamic>> _budgets() {
  final now = DateTime.now();
  String day(int fromToday) => now.add(Duration(days: fromToday)).toIso8601String().substring(0, 10);
  return [
    for (final (name, spent) in [('Food and daily living at home', 13456789.0), ('ကားခနှင့် ဆီဖိုး', 9876543.0)])
      {
        'id': name,
        'book_id': 'u1',
        'name': name,
        'period': 'monthly',
        'start_date': day(-5),
        'end_date': day(20),
        'category_budgets': [],
        'total_budget': 10000000,
        'total_spent': spent,
        'remaining_budget': 10000000 - spent,
        'percentage_used': spent / 100000,
        'status': spent > 10000000 ? 'exceeded' : 'active',
        'is_active': true,
        'created_at': now.toIso8601String(),
        'updated_at': now.toIso8601String(),
        'currency': 'mmk',
      }
  ];
}

/// False for a person who has none yet.
bool _hasAccounts = true;

final _server = MockClient((request) async => http.Response(
      jsonEncode(request.url.path == '/api/budgets' ? _budgets() : request.url.path == '/api/notifications/preferences' ? {
        'user_id': 'u1',
        'preferences': <String, dynamic>{},
        'updated_at': '2026-12-20T12:00:00Z',
        'daily_reminder_time': '20:00',
      } : {
        'accounts': [
          for (final (i, name) in [if (_hasAccounts) ...['Cash at home', 'KBZPay', 'Savings at the bank', 'WavePay']].indexed)
            {
              'id': 'a$i',
              'name': name,
              'kind': 'cash',
              'currency': 'mmk',
              'balance': 1000,
              'position': i,
              'archived': false,
            }
        ]
      }),
      200,
      headers: {'content-type': 'application/json; charset=utf-8'},
    ));

/// Large kyat figures in every month of last year, and today, under long names.
Future<List<Transaction>> _bigYear({
  int limit = 50,
  int skip = 0,
  TransactionType? type,
  DateTime? startDate,
  DateTime? endDate,
  Currency? currency,
}) async {
  final now = DateTime.now();
  const names = [
    'Employment income and allowances from abroad',
    'Transportation',
    'အိမ်အသုံးစရိတ်နှင့် ရေမီးဖိုး အခွန်အခများ',
    'Health & Personal Care',
  ];
  return [
    for (final (n, day) in [
      for (var month = 1; month <= 12; month++) DateTime(now.year - 1, month, 1, 12),
      DateTime(now.year, now.month, now.day, 12),
    ].indexed)
      for (final (i, name) in names.indexed)
        Transaction(
          id: '$n-$i',
          bookId: 'u1',
          type: type!,
          mainCategory: name,
          subCategory: 'Other',
          // Last year's on four days in a row.
          date: n == 12 ? day : DateTime(day.year, day.month, 1 + i, 12),
          amount: 98765432.0 - 20000000 * i + n + 1,
          currency: currency!,
          createdAt: day,
          updatedAt: day,
        ),
  ];
}

Future<List<Transaction>> _nothing({
  int limit = 50,
  int skip = 0,
  TransactionType? type,
  DateTime? startDate,
  DateTime? endDate,
  Currency? currency,
}) async =>
    [];

late ThemeData _theme;

/// What is wrong on the screens shown by the test running now.
final _problems = <String>{};

/// False while Flutter's own calendar is open.
bool _collecting = true;

/// Shows [screen] and does [then], collecting the layout errors (not failing at
/// the first), and the texts that don't fit wherever [_look] is called.
Future<void> _show(
  WidgetTester tester,
  Widget screen, {
  required Size phone,
  required double scale,
  required String language,
  _Has has = _Has.free,
  required Future<void> Function() then,
}) async {
  tester.view.physicalSize = phone * 3;
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  final report = FlutterError.onError;
  FlutterError.onError = (details) {
    if (!_collecting) return;
    final where = RegExp(r'(\w+\.dart:\d+):\d+').firstMatch(details.toString())?[1];
    _problems.add('${details.exceptionAsString().split('\n').first} ($where)');
  };
  try {
    await tester.pumpWidget(MultiProvider(
      providers: [
        ChangeNotifierProvider<AuthProvider>(create: (_) => _Auth(has)),
        ChangeNotifierProvider<ThemeProvider>(create: (_) => ThemeProvider()),
        ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
        ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
        ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
        ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
        ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
        ChangeNotifierProvider<ChatProvider>(create: (_) => ChatProvider()),
        ChangeNotifierProvider<InsightProvider>(create: (_) => InsightProvider()),
        ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ],
      child: MaterialApp(
        locale: Locale(language),
        theme: _theme,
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
    await tester.pumpAndSettle();
    await then();
  } finally {
    FlutterError.onError = report;
  }
}

/// The paragraphs under [root] (texts and icons).
Iterable<RenderParagraph> _paragraphs(RenderObject root) sync* {
  if (root is RenderParagraph) yield root;
  final children = <RenderObject>[];
  root.visitChildrenForSemantics(children.add);
  for (final child in children) {
    yield* _paragraphs(child);
  }
}

bool _scrollsSideways(RenderObject object) {
  for (RenderObject? o = object; o != null; o = o.parent) {
    if (o is RenderAbstractViewport && o is RenderBox) {
      final direction = (o as dynamic).axisDirection as AxisDirection;
      if (axisDirectionToAxis(direction) == Axis.horizontal) return true;
    }
  }
  return false;
}

/// Where the lines of [p] are drawn on the screen.
Iterable<Rect> _lines(RenderParagraph p) => p
    .getBoxesForSelection(TextSelection(baseOffset: 0, extentOffset: p.text.toPlainText().length))
    .map((box) => MatrixUtils.transformRect(p.getTransformTo(null), box.toRect()));

/// Adds to [_problems] every text that is laid out now and does not fit.
void _look(WidgetTester tester) {
  final width = tester.view.physicalSize.width / tester.view.devicePixelRatio;
  for (final p in _paragraphs(tester.binding.rootElement!.renderObject!)) {
    final text = p.text.toPlainText();
    if (text.trim().isEmpty || !p.hasSize) continue;
    final name = text.length > 40 ? '${text.substring(0, 40)}…' : text.replaceAll('\n', ' ');
    if (p.getMaxIntrinsicHeight(p.constraints.maxWidth) > p.size.height + 0.5) {
      _problems.add('"$name" is higher than its box');
    }
    if (!p.softWrap && p.overflow != TextOverflow.ellipsis && p.getMaxIntrinsicWidth(double.infinity) > p.size.width + 0.5) {
      _problems.add('"$name" is wider than its box');
    }
    if (RegExp(r'Ks\d').hasMatch(text) && p.didExceedMaxLines) _problems.add('"$name" is cut');
    if (RegExp(r'^[+-]?Ks[\d,.]+$').hasMatch(text) && {for (final line in _lines(p)) line.top.round()}.length > 1) {
      _problems.add('"$name" is broken over lines');
    }
    final rect = MatrixUtils.transformRect(p.getTransformTo(null), Offset.zero & p.size);
    if ((rect.left < -0.5 || rect.right > width + 0.5) && !_scrollsSideways(p)) {
      _problems.add('"$name" leaves the screen');
    }
  }
}

/// The names under a chart's bars have a space between them and don't run over
/// the figures beside the bars, and the last bar has its name.
void _lookAtBarNames(WidgetTester tester) {
  final drawn = [
    for (final p in _paragraphs(tester.renderObject(find.byType(BarChart))))
      if (p.text.toPlainText().isNotEmpty)
        for (final line in _lines(p)) (p, line)
  ];
  final chart = tester.widget<BarChart>(find.byType(BarChart)).data;
  final area = tester.getRect(find.byType(BarChart));
  final left = area.left + chart.titlesData.leftTitles.sideTitles.reservedSize;
  final lastBar = area.right - (area.right - left) / chart.barGroups.length / 2;
  if (!drawn.any((d) => d.$2.left < lastBar && d.$2.right > lastBar)) _problems.add('the last bar has no name');

  bool isName(RenderParagraph p) => !p.text.toPlainText().startsWith('Ks');
  for (final (i, (one, here)) in drawn.indexed) {
    for (final (other, there) in drawn.skip(i + 1)) {
      final space = isName(one) && isName(other) ? 3.5 : -0.5;
      if (one != other && Rect.fromLTRB(here.left - space, here.top + 0.5, here.right + space, here.bottom - 0.5).overlaps(there)) {
        _problems.add('"${one.text.toPlainText()}" and "${other.text.toPlainText()}" in the chart run into each other');
        return;
      }
    }
  }
}

/// Goes through everything that scrolls up and down under [within], looking at
/// each part.
Future<void> _lookThrough(WidgetTester tester, {Finder? within}) async {
  _look(tester);
  var scrollables = find.byWidgetPredicate((w) => w is Scrollable && w.axisDirection == AxisDirection.down);
  if (within != null) scrollables = find.descendant(of: within, matching: scrollables);
  if (scrollables.evaluate().isEmpty) return;
  final position = tester.state<ScrollableState>(scrollables.first).position;
  while (position.pixels < position.maxScrollExtent - 0.5) {
    position.jumpTo((position.pixels + 300).clamp(0, position.maxScrollExtent));
    await tester.pump();
    _look(tester);
  }
}

/// [button] can be brought on the screen, whole, and pressed.
Future<void> _reach(WidgetTester tester, Finder button) async {
  await tester.ensureVisible(button);
  await tester.pumpAndSettle();
  final rect = tester.getRect(button);
  final screen = Offset.zero & (tester.view.physicalSize / tester.view.devicePixelRatio);
  if (rect.top < 0 || rect.bottom > screen.bottom) _problems.add('a button is out of reach');
}

/// Scrolls to [target] and taps it.
Future<void> _tap(WidgetTester tester, Finder target, {VoidCallback? before}) async {
  await tester.ensureVisible(target);
  await tester.pumpAndSettle();
  before?.call();
  await tester.tap(target);
  await tester.pumpAndSettle();
}

/// Holds a finger on bar [index] of [count] and checks its bubble: on the
/// screen, the label and the figure on a line each.
Future<void> _lookAtBubble(WidgetTester tester, int index, int count) async {
  await tester.ensureVisible(find.byType(BarChart));
  await tester.pumpAndSettle();
  final chart = tester.getRect(find.byType(BarChart));
  final titles = tester.widget<BarChart>(find.byType(BarChart)).data.titlesData;
  final left = chart.left + titles.leftTitles.sideTitles.reservedSize;
  final slot = (chart.right - left) / count;
  final finger = await tester.startGesture(Offset(left + slot * (index + 0.5), chart.center.dy));
  await tester.pump(const Duration(milliseconds: 200));

  final plot = tester.allRenderObjects.firstWhere((r) => '${r.runtimeType}' == 'RenderBarChart') as RenderBox;
  Rect? bubble;
  int? lines;
  expect(
    plot,
    paints
      ..something((method, args) {
        if (method == #drawRRect && (args[1] as Paint).color.toARGB32() == _theme.colorScheme.primary.toARGB32()) {
          bubble = (args[0] as RRect).outerRect;
        }
        if (bubble != null && method == #drawParagraph) lines = (args[0] as ui.Paragraph).numberOfLines;
        return lines != null;
      }),
  );
  final width = tester.view.physicalSize.width / tester.view.devicePixelRatio;
  final from = plot.localToGlobal(bubble!.topLeft), to = plot.localToGlobal(bubble!.bottomRight);
  if (from.dx < 0 || to.dx > width) _problems.add('the bubble of bar $index leaves the screen');
  if (lines != 2) _problems.add('the figure in the bubble of bar $index is broken over lines');
  await finger.up();
  await tester.pumpAndSettle();
}

void _expectNoProblems() {
  if (_problems.isNotEmpty) fail('Does not fit:\n${_problems.join('\n')}');
}

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() {
      _theme = AppTheme.light;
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
    _problems.clear();
    _collecting = true;
    _hasAccounts = true;
  });
  tearDown(() => ApiService.httpClientOverride = null);

  for (final phone in _phones) {
    for (final scale in _scales) {
      for (final language in _languages) {
        final at = '${phone.width.toInt()} dp, text x$scale, $language';
        final l = AppLocalizations(Locale(language));

        for (final has in _Has.values) {
          testWidgets('Settings, ${has.name} ($at)', (tester) async {
            await _show(tester, SettingsScreen(), phone: phone, scale: scale, language: language, has: has,
                then: () async {
              expect(tester.widget<Text>(find.textContaining('KBZPay')).data, contains('WavePay'));
              await _lookThrough(tester);
            });
            _expectNoProblems();
          });
        }

        testWidgets('Settings: About and Log out ($at)', (tester) async {
          await _show(tester, SettingsScreen(), phone: phone, scale: scale, language: language, then: () async {
            final list = find.byType(Scrollable).first;
            await tester.scrollUntilVisible(find.text(l.aboutToePwar), 200, scrollable: list);
            await tester.ensureVisible(find.text(l.aboutToePwar));
            await tester.pumpAndSettle();
            await tester.tap(find.text(l.aboutToePwar));
            await tester.pumpAndSettle();
            expect(find.text(l.copyrightNotice), findsOneWidget);
            await _lookThrough(tester, within: find.byType(AlertDialog));
            await _reach(tester, find.widgetWithText(TextButton, l.close));
            await tester.tap(find.text(l.close));
            await tester.pumpAndSettle();
            expect(find.byType(AlertDialog), findsNothing);

            await tester.scrollUntilVisible(find.text(l.drawerLogout), 200, scrollable: list);
            await tester.ensureVisible(find.text(l.drawerLogout));
            await tester.pumpAndSettle();
            await tester.tap(find.text(l.drawerLogout));
            await tester.pumpAndSettle();
            expect(find.text(l.dialogLogoutConfirm), findsOneWidget);
            await _lookThrough(tester, within: find.byType(BottomSheet));
            await _reach(tester, find.byType(FilledButton));
            await _reach(tester, find.widgetWithText(TextButton, l.dialogCancel));
            await tester.tap(find.text(l.dialogCancel));
            await tester.pumpAndSettle();
            expect(find.byType(BottomSheet), findsNothing);
          });
          _expectNoProblems();
        });

        testWidgets('Notification settings, the daily reminder on ($at)', (tester) async {
          // Notifications allowed on the phone.
          tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
              const MethodChannel('flutter.baseflow.com/permissions/methods'), (_) async => 1);
          await _show(tester, NotificationSettingsScreen(), phone: phone, scale: scale, language: language,
              then: () async {
            await _lookThrough(tester);
            await tester.scrollUntilVisible(find.byKey(NotificationSettingsScreen.reminderTimeKey), -200,
                scrollable: find.byType(Scrollable).first);
          });
          _expectNoProblems();
        });

        testWidgets('Notification settings, not allowed on the phone ($at)', (tester) async {
          tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
              const MethodChannel('flutter.baseflow.com/permissions/methods'), (_) async => 0);
          await _show(tester, NotificationSettingsScreen(), phone: phone, scale: scale, language: language,
              then: () async {
            expect(find.text(l.dailyReminderBlocked, skipOffstage: false), findsOneWidget);
            await _lookThrough(tester);
            await _reach(tester, find.text(l.openSettings));
          });
          _expectNoProblems();
        });

        testWidgets('The welcome guide, page by page ($at)', (tester) async {
          _hasAccounts = false;
          // Not allowed on the phone: the reminder's page says so.
          tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
              const MethodChannel('flutter.baseflow.com/permissions/methods'), (_) async => 0);
          await _show(tester, const WelcomeGuideScreen(), phone: phone, scale: scale, language: language,
              then: () async {
            final next = find.byKey(WelcomeGuideScreen.nextKey);
            for (final title in [
              l.welcomeHelloTitle,
              l.welcomeCurrencyTitle,
              l.welcomeAccountsTitle,
              l.welcomeReminderTitle,
              l.welcomeReadyTitle,
            ]) {
              expect(find.text(title), findsOneWidget);
              await _lookThrough(tester);
              await _reach(tester, find.byKey(WelcomeGuideScreen.skipKey));
              if (title == l.welcomeAccountsTitle) {
                // Another account, with a long name and a large amount.
                await _tap(tester, find.byKey(WelcomeGuideScreen.addAccountKey));
                await _reach(tester, find.byKey(WelcomeGuideScreen.kindKey('other')));
                await _tap(tester, find.byKey(WelcomeGuideScreen.kindKey('mobile_wallet')));
                await tester.enterText(
                    find.byKey(WelcomeGuideScreen.nameKey('new1')), 'A wallet with quite a long name of forty');
                await tester.enterText(find.byKey(WelcomeGuideScreen.amountKey('new1')), '123456789012');
                await _lookThrough(tester);
                await _tap(tester, find.byKey(WelcomeGuideScreen.removeKey('new1')));
                // What can go wrong here is said under the last field.
                await tester.enterText(find.byKey(WelcomeGuideScreen.amountKey('wave')), '1.234');
                await _tap(tester, next);
                await _lookThrough(tester);
                await _reach(tester, find.byKey(WelcomeGuideScreen.goOnKey));
                await tester.enterText(find.byKey(WelcomeGuideScreen.amountKey('wave')), '');
              }
              if (title == l.welcomeReminderTitle) await _reach(tester, find.text(l.openSettings));
              if (title == l.welcomeReadyTitle) {
                await _reach(tester, find.text(l.welcomeFirstEntry));
                await _reach(tester, find.text(l.welcomeGoHome));
              } else {
                await _tap(tester, next);
              }
            }
          });
          _expectNoProblems();
        });

        testWidgets("Home's budgets, one over its limit ($at)", (tester) async {
          await _show(tester, const HomeScreen(), phone: phone, scale: scale, language: language, then: () async {
            await _lookThrough(tester);
            final name = _budgets().first['name'] as String;
            expect(find.textContaining(name, skipOffstage: false), findsNWidgets(2), reason: 'the preview and the insight');
          });
          _expectNoProblems();
        });

        testWidgets('the count on the bell of the insights page ($at)', (tester) async {
          await _show(tester, InsightsScreen(), phone: phone, scale: scale, language: language, then: () async {
            expect(find.text('9+'), findsOneWidget);
            _look(tester);
          });
          // The rest of that page is not looked at here.
          _problems.removeWhere((problem) => !problem.contains('9+'));
          _expectNoProblems();
        });

        for (final outflow in [true, false]) {
          final name = outflow ? 'Outflow' : 'Inflow';
          Widget screen(TransactionLoader loader) => outflow
              ? OutflowAnalyticsScreen(transactionLoader: loader)
              : InflowAnalyticsScreen(transactionLoader: loader);

          testWidgets('$name analytics, every period ($at)', (tester) async {
            await _show(tester, screen(_bigYear), phone: phone, scale: scale, language: language, then: () async {
              expect(find.byType(BarChart), findsOneWidget);
              await _lookThrough(tester);
              _lookAtBarNames(tester);
              await _lookAtBubble(tester, 0, 12);
              await _lookAtBubble(tester, 11, 12);
              for (final period in [l.daily, l.yearly, l.custom]) {
                await _tap(tester, find.text(period));
                await _lookThrough(tester);
                _lookAtBarNames(tester);
              }
              // Both days of a custom range: today, as the calendar offers it.
              for (final (label, day) in [(l.startDate, 1), (l.endDateNoOp, 2)]) {
                await _tap(tester, find.text(label), before: () => _collecting = false);
                await tester.tap(find.descendant(of: find.byType(DatePickerDialog), matching: find.byType(TextButton)).last);
                // From here the page is built with the new date.
                _collecting = true;
                await tester.pumpAndSettle();
                expect(find.text(l.select), findsNWidgets(2 - day));
              }
              await _lookThrough(tester);
              _lookAtBarNames(tester);
            });
            _expectNoProblems();
          });

          testWidgets('$name analytics, no entries ($at)', (tester) async {
            await _show(tester, screen(_nothing), phone: phone, scale: scale, language: language, then: () async {
              expect(find.text(l.noDataAvailable), findsOneWidget);
              await _lookThrough(tester);
              await _tap(tester, find.byIcon(Icons.currency_exchange_rounded));
              expect(find.byType(ListTile), findsWidgets);
              await _lookThrough(tester, within: find.byType(BottomSheet));
            });
            _expectNoProblems();
          });
        }
      }
    }
  }
}
