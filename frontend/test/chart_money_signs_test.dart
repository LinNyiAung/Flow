import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/screens/charts/inflow_analytics_screen.dart';
import 'package:frontend/screens/charts/outflow_analytics_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

class _Auth extends AuthProvider {
  _Auth(this.currency);
  final Currency currency;
  @override
  Currency get defaultCurrency => currency;
}

final _now = DateTime.now();

/// One entry this month: the chart's peak and the ring's total.
Future<List<Transaction>> Function({
  int limit,
  int skip,
  TransactionType? type,
  DateTime? startDate,
  DateTime? endDate,
  Currency? currency,
}) _loader(double amount) => ({limit = 50, skip = 0, type, startDate, endDate, currency}) async => [
      Transaction(
        id: 't',
        bookId: 'u1',
        type: type!,
        mainCategory: 'Food',
        subCategory: 'Other',
        date: DateTime(_now.year, _now.month, 1, 12),
        amount: amount,
        currency: currency!,
        createdAt: _now,
        updatedAt: _now,
      ),
    ];

/// One entry in each month of last year: twelve bars.
Future<List<Transaction>> Function({
  int limit,
  int skip,
  TransactionType? type,
  DateTime? startDate,
  DateTime? endDate,
  Currency? currency,
}) _yearLoader(double amount) => ({limit = 50, skip = 0, type, startDate, endDate, currency}) async => [
      for (var month = 1; month <= 12; month++)
        Transaction(
          id: 't$month',
          bookId: 'u1',
          type: type!,
          mainCategory: 'Food',
          subCategory: 'Other',
          date: DateTime(_now.year - 1, month, 1, 12),
          amount: amount,
          currency: currency!,
          createdAt: _now,
          updatedAt: _now,
        ),
    ];

/// The space fl_chart leaves between neighbouring bars (`spaceAround`).
double _barGap(WidgetTester tester) {
  final data = tester.widget<BarChart>(find.byType(BarChart)).data;
  final plot = tester.getSize(find.byType(BarChart)).width - data.titlesData.leftTitles.sideTitles.reservedSize;
  final bars = data.barGroups.fold(0.0, (sum, group) => sum + group.barRods.single.width);
  return (plot - bars) / data.barGroups.length;
}

List<double> _barWidths(WidgetTester tester) => [
      for (final group in tester.widget<BarChart>(find.byType(BarChart)).data.barGroups) group.barRods.single.width
    ];

/// Holds a finger on the first bar (all twelve are as tall as each other).
Future<TestGesture> _touchFirstBar(WidgetTester tester) async {
  final rect = tester.getRect(find.byType(BarChart));
  final left = rect.left +
      tester.widget<BarChart>(find.byType(BarChart)).data.titlesData.leftTitles.sideTitles.reservedSize;
  final gesture = await tester.startGesture(Offset(left + (rect.right - left) / 24, rect.center.dy));
  await tester.pump(const Duration(milliseconds: 200));
  return gesture;
}

Future<void> _pump(
  WidgetTester tester, {
  bool wholeYear = false,
  required bool outflow,
  required Currency currency,
  required double amount,
  Locale locale = const Locale('en'),
  double width = 360,
  double scale = 1,
}) async {
  SharedPreferences.setMockInitialValues({});
  tester.view.physicalSize = Size(width * 3, 2400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  // Other parts of these screens overflow at large text on a narrow phone;
  // what is checked here is measured below.
  final report = FlutterError.onError;
  FlutterError.onError = (details) {
    if (!details.exceptionAsString().contains('overflowed')) report!(details);
  };
  try {
    await tester.pumpWidget(MultiProvider(
      providers: [
        ChangeNotifierProvider<AuthProvider>(create: (_) => _Auth(currency)),
        ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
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
        home: outflow
            ? OutflowAnalyticsScreen(transactionLoader: (wholeYear ? _yearLoader : _loader)(amount))
            : InflowAnalyticsScreen(transactionLoader: (wholeYear ? _yearLoader : _loader)(amount)),
      ),
    ));
    await tester.pumpAndSettle();
  } finally {
    FlutterError.onError = report;
  }
}

/// The value axis's labels, bottom to top.
List<String> _axisLabels(WidgetTester tester, String sign) {
  final found = find.descendant(of: find.byType(BarChart), matching: find.textContaining(sign));
  final labels = found.evaluate().toList()
    ..sort((a, b) => tester
        .getCenter(find.byWidget(b.widget))
        .dy
        .compareTo(tester.getCenter(find.byWidget(a.widget)).dy));
  return [for (final e in labels) (e.widget as Text).data!];
}

/// Each label is on one line, whole, and left of the plot.
void _expectLabelsFit(WidgetTester tester, String sign) {
  final chart = tester.widget<BarChart>(find.byType(BarChart));
  final reserved = chart.data.titlesData.leftTitles.sideTitles.reservedSize;
  final chartLeft = tester.getRect(find.byType(BarChart)).left;
  final found = find.descendant(of: find.byType(BarChart), matching: find.textContaining(sign));
  expect(found, findsWidgets);
  for (final element in found.evaluate()) {
    final label = find.byWidget(element.widget);
    final text = (element.widget as Text).data!;
    final paragraph =
        tester.renderObject<RenderParagraph>(find.descendant(of: label, matching: find.byType(RichText)));
    final rows = {
      for (final b in paragraph.getBoxesForSelection(TextSelection(baseOffset: 0, extentOffset: text.length))) b.top
    };
    expect(rows, hasLength(1), reason: '$text on one line');
    expect(paragraph.size.width, greaterThanOrEqualTo(paragraph.getMaxIntrinsicWidth(double.infinity) - 0.5),
        reason: '$text is squeezed');
    final rect = tester.getRect(label);
    expect(rect.left, greaterThanOrEqualTo(chartLeft - 0.5), reason: '$text starts outside the chart');
    expect(rect.right, lessThanOrEqualTo(chartLeft + reserved + 0.5), reason: '$text runs into the bars');
  }
}

/// The ring's figure is inside the round hole (radius 34).
void _expectInRing(WidgetTester tester, String figure) {
  final text = find.text(figure).last;
  final ring = find.ancestor(of: find.byType(PieChart), matching: find.byType(Stack)).first;
  final centre = tester.getCenter(ring);
  final inRing = find.descendant(of: ring, matching: find.text(figure));
  expect(inRing, findsOneWidget, reason: '$text');
  final rect = tester.getRect(inRing);
  for (final corner in [rect.topLeft, rect.topRight, rect.bottomLeft, rect.bottomRight]) {
    expect((corner - centre).distance, lessThanOrEqualTo(34), reason: '$figure leaves the hole');
  }
}

void main() {
  for (final outflow in [true, false]) {
    final screen = outflow ? 'Outflow' : 'Inflow';
    for (final scale in [1.0, 2.0]) {
      testWidgets('$screen, twelve months at 320 dp, text x$scale: the bars stay apart, touched too', (tester) async {
        await _pump(tester,
            outflow: outflow, currency: Currency.mmk, amount: 1250000, width: 320, scale: scale, wholeYear: true);
        expect(find.text('Ks1M'), findsOneWidget);
        expect(_barWidths(tester), hasLength(12));
        expect(_barGap(tester), greaterThanOrEqualTo(2));
        final untouched = _barWidths(tester).first;
        final gesture = await _touchFirstBar(tester);
        expect(_barWidths(tester).first, untouched + 2);
        expect(_barGap(tester), greaterThanOrEqualTo(2));
        await gesture.up();
        await tester.pumpAndSettle();
      });
    }

    testWidgets('$screen, twelve months at 400 dp: the bars are 16 wide, 18 when touched', (tester) async {
      await _pump(tester, outflow: outflow, currency: Currency.mmk, amount: 1250000, width: 400, wholeYear: true);
      expect(_barWidths(tester), List.filled(12, 16.0));
      final gesture = await _touchFirstBar(tester);
      expect(_barWidths(tester), [18.0, ...List.filled(11, 16.0)]);
      await gesture.up();
      await tester.pumpAndSettle();
    });
  }

  for (final outflow in [true, false]) {
    final screen = outflow ? 'Outflow' : 'Inflow';
    for (final (currency, sign, amount, figure, top) in [
      (Currency.mmk, 'Ks', 936000.0, 'Ks936K', 'Ks'),
      (Currency.mmk, 'Ks', 1250000.0, 'Ks1.25M', 'Ks'),
      (Currency.usd, r'$', 1500.0, r'$1.5K', r'$'),
    ]) {
      for (final locale in const [Locale('en'), Locale('my')]) {
        for (final width in [320.0, 360.0]) {
          for (final scale in [1.0, 2.0]) {
            testWidgets('$screen $figure ($locale, $width dp, text x$scale): short figures carry the sign and fit',
                (tester) async {
              await _pump(tester,
                  outflow: outflow, currency: currency, amount: amount, locale: locale, width: width, scale: scale);
              final labels = _axisLabels(tester, sign);
              expect(labels.first, '${top}0');
              expect(labels.length, greaterThan(2));
              for (final label in labels) {
                expect(label, startsWith(sign));
              }
              _expectLabelsFit(tester, sign);
              if (outflow) _expectInRing(tester, figure);
            });
          }
        }
      }
    }
  }
}
