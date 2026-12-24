import 'dart:async';
import 'dart:convert';

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/screens/accounts/account_analysis_card.dart';
import 'package:frontend/screens/accounts/account_history_screen.dart';
import 'package:frontend/screens/accounts/accounts_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/progress_meter.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:intl/intl.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The shape of `GET /api/accounts/{id}/analysis`.
Map<String, dynamic> _figures({
  num start = 1000,
  num income = 511,
  num spending = 311,
  num movedIn = 0,
  num movedOut = 0,
  num paidForFamily = 0,
  num end = 1200,
  List<Map<String, dynamic>> categories = const [],
  List<num> points = const [1000, 1500, 1200],
}) =>
    {
      'account_id': 'a',
      'currency': 'mmk',
      'start_date': '2026-12-01',
      'end_date': '2026-12-31',
      'start_balance': start,
      'income': income,
      'spending': spending,
      'moved_in': movedIn,
      'moved_out': movedOut,
      'paid_for_family': paidForFamily,
      'end_balance': end,
      'income_count': 1,
      'spending_count': 2,
      'spending_by_category': categories,
      'income_by_category': [],
      'balance_points': [
        for (final (i, balance) in points.indexed) {'date': '2026-12-0${i + 1}', 'balance': balance}
      ],
    };

Map<String, dynamic> _category(num amount, num percentage) => {
      'category': 'Food > Lunch',
      'main_category': 'Food',
      'main_category_my': 'အစားအသောက်',
      'sub_category_my': 'နေ့လည်စာ',
      'amount': amount,
      'percentage': percentage,
      'transaction_count': 2,
    };

/// A loader that records the windows asked for.
class _Loader {
  _Loader([this.answer]);
  Future<Map<String, dynamic>> Function(int call)? answer;
  final calls = <({String id, DateTime start, DateTime end})>[];

  Future<AccountAnalysis> call(String id, {required DateTime startDate, required DateTime endDate}) async {
    calls.add((id: id, start: startDate, end: endDate));
    return AccountAnalysis.fromJson(await (answer?.call(calls.length) ?? Future.value(_figures())));
  }
}

Widget _app(Widget home, {String lang = 'en'}) => MaterialApp(
      locale: Locale(lang),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: home,
    );

void _size(WidgetTester tester, double width, double height, {double scale = 1}) {
  tester.view.physicalSize = Size(width * 3, height * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
}

Future<void> _card(WidgetTester tester, _Loader loader, {String lang = 'en'}) async {
  _size(tester, 390, 1400);
  await tester.pumpWidget(_app(
    Scaffold(
      body: SingleChildScrollView(child: AccountAnalysisCard(accountId: 'a', currency: 'mmk', loader: loader.call)),
    ),
    lang: lang,
  ));
  await tester.pumpAndSettle();
}

final _now = DateTime.now();
DateTime _month(int back) => DateTime(_now.year, _now.month - back);
String _monthName(DateTime month) => DateFormat('MMMM y', 'en').format(month);

final _next = find.byKey(const ValueKey('analysis-next'));
final _previous = find.byKey(const ValueKey('analysis-previous'));
bool _enabled(WidgetTester tester, Finder button) => tester.widget<IconButton>(button).onPressed != null;

Map<String, dynamic> _entry(int i) => {
      'id': 't$i',
      'book_id': 'u1',
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': 'Lunch',
      'description': 'Entry $i',
      'date': '2026-12-01T12:00:00',
      'amount': 98765432,
      'currency': 'mmk',
      'created_at': '2026-12-01T05:00:00Z',
      'updated_at': '2026-12-01T05:00:00Z',
      'running_balance': -98765432,
    };

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

const _account = Account(id: 'a', name: 'KBZPay', kind: 'mobile_wallet', currency: 'mmk');

/// Texts that are higher or wider than their box, off the screen, or money
/// broken over lines.
List<String> _unfit(WidgetTester tester) {
  final width = tester.view.physicalSize.width / tester.view.devicePixelRatio;
  final problems = <String>{};
  void visit(RenderObject o) {
    if (o is RenderParagraph && o.hasSize) {
      final text = o.text.toPlainText();
      final money = RegExp(r'^[+-]?Ks[\d,.]+$').hasMatch(text);
      final lines = {
        for (final box in o.getBoxesForSelection(TextSelection(baseOffset: 0, extentOffset: text.length))) box.top.round()
      };
      if (money && lines.length > 1) problems.add('"$text" is broken over lines');
      if (money && o.didExceedMaxLines) problems.add('"$text" is cut');
      if (o.getMaxIntrinsicHeight(o.constraints.maxWidth) > o.size.height + 0.5) problems.add('"$text" is higher than its box');
      final rect = MatrixUtils.transformRect(o.getTransformTo(null), Offset.zero & o.size);
      if (rect.left < -0.5 || rect.right > width + 0.5) problems.add('"$text" leaves the screen');
    }
    o.visitChildren(visit);
  }

  visit(tester.binding.rootElement!.renderObject!);
  return problems.toList();
}

Future<void> _lookThrough(WidgetTester tester) async {
  expect(_unfit(tester), isEmpty);
  final position = tester.state<ScrollableState>(find.byType(Scrollable).first).position;
  while (position.pixels < position.maxScrollExtent - 0.5) {
    position.jumpTo((position.pixels + 250).clamp(0, position.maxScrollExtent));
    await tester.pump();
    expect(_unfit(tester), isEmpty);
  }
}

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));
  tearDown(() => ApiService.httpClientOverride = null);

  testWidgets('asks for the current month and shows its figures', (tester) async {
    final loader = _Loader();
    await _card(tester, loader);

    expect(loader.calls.single.id, 'a');
    expect(loader.calls.single.start, _month(0));
    expect(loader.calls.single.end, DateTime(_now.year, _now.month + 1, 0));
    expect(find.text(_monthName(_month(0))), findsOneWidget);
    for (final text in ['Money in', 'Spent', 'Start balance', 'End balance', 'Ks511', 'Ks311', 'Ks1,000', 'Ks1,200']) {
      expect(find.text(text), findsOneWidget, reason: text);
    }
  });

  testWidgets('moves and family bills of zero have no row', (tester) async {
    await _card(tester, _Loader());
    expect(find.text('Moved in'), findsNothing);
    expect(find.text('Moved out'), findsNothing);
    expect(find.text('Paid for family'), findsNothing);
  });

  testWidgets('moves and family bills are shown when there are any', (tester) async {
    await _card(tester, _Loader((_) async => _figures(movedIn: 11, movedOut: 22, paidForFamily: 33)));
    for (final text in ['Moved in', 'Moved out', 'Paid for family', 'Ks11', 'Ks22', 'Ks33']) {
      expect(find.text(text), findsOneWidget, reason: text);
    }
  });

  testWidgets('a balance below zero is in the error colour', (tester) async {
    await _card(tester, _Loader((_) async => _figures(end: -250)));
    final scheme = Theme.of(tester.element(find.text('End balance'))).colorScheme;
    expect(tester.widget<Text>(find.text('-Ks250')).style!.color, scheme.error);
  });

  testWidgets('the arrows move a month back and forth, never past the current one', (tester) async {
    final loader = _Loader();
    await _card(tester, loader);
    expect(_enabled(tester, _next), isFalse);

    await tester.tap(_previous);
    await tester.pumpAndSettle();
    expect(loader.calls.last.start, _month(1));
    expect(loader.calls.last.end, DateTime(_now.year, _now.month, 0));
    expect(find.text(_monthName(_month(1))), findsOneWidget);
    expect(_enabled(tester, _next), isTrue);

    await tester.tap(_next);
    await tester.pumpAndSettle();
    expect(loader.calls.last.start, _month(0));
    expect(_enabled(tester, _next), isFalse);
    expect(loader.calls.length, 3);
  });

  testWidgets('the year view asks for whole years and stops at this one', (tester) async {
    final loader = _Loader();
    await _card(tester, loader);

    await tester.tap(find.text('Year'));
    await tester.pumpAndSettle();
    expect(loader.calls.last.start, DateTime(_now.year));
    expect(loader.calls.last.end, DateTime(_now.year, 12, 31));
    expect(find.text('${_now.year}'), findsOneWidget);
    expect(_enabled(tester, _next), isFalse);

    await tester.tap(_previous);
    await tester.pumpAndSettle();
    expect(loader.calls.last.start, DateTime(_now.year - 1));
    expect(loader.calls.last.end, DateTime(_now.year - 1, 12, 31));
    expect(_enabled(tester, _next), isTrue);

    await tester.tap(_next);
    await tester.pumpAndSettle();
    expect(loader.calls.last.start, DateTime(_now.year));
    expect(_enabled(tester, _next), isFalse);

    await tester.tap(find.text('Month'));
    await tester.pumpAndSettle();
    expect(loader.calls.last.start, _month(0));
  });

  testWidgets('an empty period: zeros, no chart, nothing spent on', (tester) async {
    await _card(tester, _Loader((_) async => _figures(start: 0, income: 0, spending: 0, end: 0, points: const [])));
    expect(find.text('Ks0'), findsNWidgets(4));
    expect(find.byType(LineChart), findsNothing);
    expect(find.text('Most spent on'), findsNothing);
  });

  testWidgets('one point makes no chart', (tester) async {
    await _card(tester, _Loader((_) async => _figures(points: const [5])));
    expect(find.byType(LineChart), findsNothing);
  });

  testWidgets('the chart takes balances below zero, and is read as one sentence', (tester) async {
    final semantics = tester.ensureSemantics();
    await _card(tester, _Loader((_) async => _figures(start: -900, end: 200, points: const [-900, -1500, 200])));

    final chart = tester.widget<LineChart>(find.byType(LineChart)).data;
    expect(chart.minY, lessThanOrEqualTo(-1500));
    expect(chart.maxY, greaterThanOrEqualTo(200));
    expect([for (final spot in chart.lineBarsData.single.spots) spot.y], [-900, -1500, 200]);
    expect(find.bySemanticsLabel('Balance went from -Ks900 to Ks200'), findsOneWidget);
    // Neither the axis figures nor the dates under the line.
    final shortened = find.descendant(of: find.byType(LineChart), matching: find.textContaining('Ks'));
    expect(shortened, findsWidgets);
    final read = tester.getSemantics(find.bySemanticsLabel('Balance went from -Ks900 to Ks200'));
    expect(read.childrenCount, 0);
    semantics.dispose();
  });

  testWidgets('"Most spent on" names the categories in the chosen language', (tester) async {
    await _card(tester, _Loader((_) async => _figures(categories: [_category(150, 50)])));
    expect(find.text('Most spent on'), findsOneWidget);
    expect(find.text('Food > Lunch'), findsOneWidget);
    expect(find.text('Ks150'), findsOneWidget);
    expect(find.text('50% of total'), findsOneWidget);
    expect(tester.widget<ProgressMeter>(find.byType(ProgressMeter)).value, 0.5);
  });

  testWidgets('in Myanmar', (tester) async {
    await _card(tester, _Loader((_) async => _figures(categories: [_category(150, 50)])), lang: 'my');
    expect(find.text('ဝင်ငွေ'), findsOneWidget);
    expect(find.text('အစ လက်ကျန်'), findsOneWidget);
    expect(find.text('အစားအသောက် > နေ့လည်စာ'), findsOneWidget);
    expect(find.text('Money in'), findsNothing);
  });

  testWidgets('a failure has its own Try again', (tester) async {
    final loader = _Loader((call) async => call == 1 ? throw Exception('No figures') : _figures());
    await _card(tester, loader);
    expect(find.text('No figures'), findsOneWidget);
    expect(find.text('Money in'), findsNothing);

    await tester.tap(find.text('Try Again'));
    await tester.pumpAndSettle();
    expect(find.text('No figures'), findsNothing);
    expect(find.text('Money in'), findsOneWidget);
  });

  testWidgets('a slow older answer does not replace a newer one', (tester) async {
    final answers = <Completer<Map<String, dynamic>>>[];
    final loader = _Loader((_) => (answers..add(Completer())).last.future);
    _size(tester, 390, 1400);
    await tester.pumpWidget(_app(Scaffold(
      body: SingleChildScrollView(child: AccountAnalysisCard(accountId: 'a', currency: 'mmk', loader: loader.call)),
    )));
    await tester.pump();
    await tester.tap(_previous);
    await tester.pump();

    answers[1].complete(_figures(income: 222));
    await tester.pumpAndSettle();
    answers[0].complete(_figures(income: 111));
    await tester.pumpAndSettle();

    expect(find.text('Ks222'), findsOneWidget);
    expect(find.text('Ks111'), findsNothing);
  });

  testWidgets('a late failure of an older request does not replace newer figures', (tester) async {
    final answers = <Completer<Map<String, dynamic>>>[];
    final loader = _Loader((_) => (answers..add(Completer())).last.future);
    _size(tester, 390, 1400);
    await tester.pumpWidget(_app(Scaffold(
      body: SingleChildScrollView(child: AccountAnalysisCard(accountId: 'a', currency: 'mmk', loader: loader.call)),
    )));
    await tester.pump();
    await tester.tap(_previous);
    await tester.pump();

    // The older one fails while the newer is still on its way.
    answers[0].completeError(Exception('Too late'));
    // Not pumpAndSettle: the spinner is still turning.
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Too late'), findsNothing);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);

    answers[1].complete(_figures(income: 222));
    await tester.pumpAndSettle();
    expect(find.text('Ks222'), findsOneWidget);
  });

  testWidgets('the year is in Myanmar digits in Myanmar', (tester) async {
    await _card(tester, _Loader(), lang: 'my');
    await tester.tap(find.text('နှစ်'));
    await tester.pumpAndSettle();
    final year = DateFormat('y', 'my').format(_now);
    expect(year, isNot('${_now.year}'));
    expect(find.text(year), findsOneWidget);
    expect(find.text('${_now.year}'), findsNothing);
  });

  testWidgets("the divider spans the card's content", (tester) async {
    await _card(tester, _Loader());
    final divider = tester.widget<Divider>(find.byType(Divider));
    expect((divider.indent, divider.endIndent), (0, 0));
  });

  testWidgets('a screen reader gets no percentage from the category bars', (tester) async {
    final semantics = tester.ensureSemantics();
    await _card(tester, _Loader((_) async => _figures(categories: [_category(150, 50)], points: const [])));
    final read = <String>[];
    void visit(SemanticsNode node) {
      final data = node.getSemanticsData();
      read.addAll([data.label, data.value].where((text) => text.isNotEmpty));
      node.visitChildren((child) {
        visit(child);
        return true;
      });
    }

    visit(tester.binding.rootPipelineOwner.semanticsOwner?.rootSemanticsNode ??
        tester.getSemantics(find.byType(Scaffold)));
    expect(read.where((text) => RegExp(r'^\d+%?$').hasMatch(text.trim())), isEmpty);
    for (final text in ['Food > Lunch', 'Ks150', '50% of total']) {
      expect(read.any((r) => r.contains(text)), isTrue, reason: text);
    }
    semantics.dispose();
  });

  testWidgets('the request names both dates', (tester) async {
    final urls = <Uri>[];
    ApiService.httpClientOverride = MockClient((request) async {
      urls.add(request.url);
      return _json(_figures());
    });
    await ApiService.getAccountAnalysis('a', startDate: DateTime(2026, 2), endDate: DateTime(2026, 2, 28));
    expect(urls.single.path, '/api/accounts/a/analysis');
    expect(urls.single.queryParameters, {'start_date': '2026-02-01', 'end_date': '2026-02-28'});
  });

  group('on the account page', () {
    var entries = 0;
    var fail = false;
    final analysisCalls = <Uri>[];

    setUp(() {
      entries = 0;
      fail = false;
      analysisCalls.clear();
      ApiService.httpClientOverride = MockClient((request) async {
        if (request.url.path.endsWith('/analysis')) {
          analysisCalls.add(request.url);
          if (fail) return _json({'detail': 'down'}, 500);
          return _json(_figures(
            start: -98765432,
            income: 98765432,
            spending: 98765432,
            movedIn: 98765432,
            movedOut: 98765432,
            paidForFamily: 98765432,
            end: -98765432,
            categories: [_category(98765432, 100)],
            points: const [-98765432, 98765432, -98765432],
          ));
        }
        return _json({'items': [for (var i = 0; i < entries; i++) _entry(i)], 'next': null});
      });
    });

    Future<void> page(WidgetTester tester, {double width = 390, double scale = 1, String lang = 'en'}) async {
      _size(tester, width, 800, scale: scale);
      await tester.pumpWidget(_app(AccountHistoryScreen(account: _account), lang: lang));
      await tester.pumpAndSettle();
    }

    testWidgets('the analysis is there for an account with no entries', (tester) async {
      await page(tester);
      expect(find.byType(AccountAnalysisCard), findsOneWidget);
      expect(find.text('Money in'), findsOneWidget);
      expect(find.text('No entries on this account yet', skipOffstage: false), findsOneWidget);
    });

    testWidgets('the entries are there while the analysis is still loading', (tester) async {
      final analysis = Completer<http.Response>();
      ApiService.httpClientOverride = MockClient((request) async => request.url.path.endsWith('/analysis')
          ? analysis.future
          : _json({'items': [_entry(0)], 'next': null}));
      _size(tester, 390, 800);
      await tester.pumpWidget(_app(AccountHistoryScreen(account: _account)));
      // Not pumpAndSettle: the card's spinner is still turning.
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(milliseconds: 50));
      }
      expect(find.text('Entry 0'), findsOneWidget);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(find.text('Money in'), findsNothing);

      analysis.complete(_json(_figures()));
      await tester.pumpAndSettle();
      expect(find.text('Money in'), findsOneWidget);
    });

    testWidgets('a failed analysis does not hide the entries', (tester) async {
      entries = 2;
      fail = true;
      await page(tester);
      expect(find.text('Try Again'), findsOneWidget);
      expect(find.text('Entry 0'), findsOneWidget);
      expect(find.text('Entry 1'), findsOneWidget);
    });

    testWidgets('scrolling down the entries and back keeps the chosen period', (tester) async {
      entries = 40;
      await page(tester);
      await tester.tap(_previous);
      await tester.pumpAndSettle();

      final position = tester.state<ScrollableState>(find.byType(Scrollable).first).position;
      position.jumpTo(position.maxScrollExtent);
      await tester.pumpAndSettle();
      position.jumpTo(0);
      await tester.pumpAndSettle();

      expect(analysisCalls.length, 2);
      expect(find.text(_monthName(_month(1))), findsOneWidget);
    });

    for (final width in [320.0, 400.0]) {
      for (final lang in ['en', 'my']) {
        testWidgets('fits ${width.toInt()} dp at text x2, $lang', (tester) async {
          entries = 2;
          await page(tester, width: width, scale: 2, lang: lang);
          await _lookThrough(tester);
        });
      }
    }
  });

  group('on the Accounts screen', () {
    var balances = <num>[];

    setUp(() {
      balances = [750, 250, -100];
      ApiService.httpClientOverride = MockClient((request) async => _json({
            'accounts': [
              for (final (i, balance) in balances.indexed)
                {
                  'id': 'a$i',
                  'name': 'Savings at the bank $i',
                  'kind': 'mobile_wallet',
                  'currency': 'mmk',
                  'balance': balance,
                  'position': i,
                  'archived': false,
                }
            ],
            'family_wallet': [
              {'id': 'w', 'currency': 'mmk', 'balance': 98765432}
            ],
          }));
    });

    Future<void> screen(WidgetTester tester, {double width = 390, double scale = 1, String lang = 'en'}) async {
      _size(tester, width, 800, scale: scale);
      await tester.pumpWidget(ChangeNotifierProvider(
        create: (_) => AccountProvider(),
        child: _app(const AccountsScreen(), lang: lang),
      ));
      await tester.pumpAndSettle();
    }

    testWidgets('a bar and a percentage on each account above zero', (tester) async {
      final semantics = tester.ensureSemantics();
      await screen(tester);
      expect(find.text('75%'), findsOneWidget);
      expect(find.text('25%'), findsOneWidget);
      expect([for (final bar in tester.widgetList<ProgressMeter>(find.byType(ProgressMeter))) bar.value], [0.75, 0.25]);
      expect(find.bySemanticsLabel(RegExp('75% of your MMK money')), findsOneWidget);
      semantics.dispose();
    });

    testWidgets('no bar when only one account is above zero', (tester) async {
      balances = [750, -100];
      await screen(tester);
      expect(find.byType(ProgressMeter), findsNothing);
      expect(find.textContaining('%'), findsNothing);
    });

    testWidgets('a tiny share reads "<1%"', (tester) async {
      balances = [100000, 10];
      await screen(tester);
      expect(find.text('<1%'), findsOneWidget);
    });

    for (final width in [320.0, 400.0]) {
      for (final lang in ['en', 'my']) {
        testWidgets('fits ${width.toInt()} dp at text x2, $lang', (tester) async {
          balances = [98765432, 9876543, -98765432];
          await screen(tester, width: width, scale: 2, lang: lang);
          await _lookThrough(tester);
          expect(find.byType(ProgressMeter, skipOffstage: false), findsWidgets);
        });
      }
    }
  });
}
