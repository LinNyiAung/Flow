import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/screens/accounts/account_history_screen.dart';
import 'package:frontend/screens/accounts/accounts_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/figure_row.dart';
import 'package:frontend/widgets/progress_meter.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The rows of the account page and the Accounts screen, with the app's theme:
/// at every width and text size, and the colours in dark.
///
/// The repo has no Manrope files (`google_fonts` fetches them when the app
/// runs, which tests switch off), so Latin text is drawn in the Flutter SDK's
/// Roboto, or in Manrope when `MANROPE_DIR` names a folder holding
/// `400.ttf` to `800.ttf`.

late ThemeData _light;
late ThemeData _dark;

const _account = Account(id: 'a', name: 'KBZPay', kind: 'mobile_wallet', currency: 'mmk');
const _title = 'Bought land';

http.Response _json(Object? body) =>
    http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json; charset=utf-8'});

void _serve({num running = 0, num amount = 125000000, String type = 'outflow', List<num> balances = const []}) {
  ApiService.httpClientOverride = MockClient((request) async {
    final path = request.url.path;
    if (path == '/api/accounts') {
      return _json({
        'accounts': [
          for (final (i, balance) in balances.indexed)
            {'id': 'a$i', 'name': 'Acc $i', 'kind': 'cash', 'currency': 'mmk', 'balance': balance, 'position': i}
        ],
      });
    }
    if (path.endsWith('/analysis')) {
      return _json({
        'income': 511,
        'balance_points': [
          {'date': '2026-12-01', 'balance': 0},
          {'date': '2026-12-02', 'balance': 511},
        ],
      });
    }
    return _json({
      'items': [
        {
          'id': 't',
          'book_id': 'u1',
          'type': type,
          'main_category': 'Food',
          'sub_category': 'Lunch',
          'description': _title,
          'date': '2026-12-01T12:00:00',
          'amount': amount,
          'currency': 'mmk',
          'created_at': '2026-12-01T05:00:00Z',
          'updated_at': '2026-12-01T05:00:00Z',
          'running_balance': running,
        }
      ],
      'next': null,
    });
  });
}

Future<void> _pump(WidgetTester tester, Widget home,
    {required double width, double scale = 1, String lang = 'en', bool dark = false}) async {
  tester.view.physicalSize = Size(width * 3, 2400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  // A fresh tree for each size.
  await tester.pumpWidget(const SizedBox());
  await tester.pumpWidget(ChangeNotifierProvider(
    create: (_) => AccountProvider(),
    child: MaterialApp(
      locale: Locale(lang),
      theme: dark ? _dark : _light,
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

RenderParagraph _drawn(WidgetTester tester, Finder text) => tester.renderObject<RenderParagraph>(
    find.descendant(of: text, matching: find.byType(RichText), matchRoot: true));

/// Registers Latin letters under the family names `google_fonts` asks for, in
/// place of the test font, whose letters are all as wide as they are high.
Future<void> _loadLatin() async {
  final manrope = Platform.environment['MANROPE_DIR'];
  final roboto = '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts';
  for (final (weight, variant, standIn) in [
    (400, 'regular', 'regular'),
    (500, '500', 'medium'),
    (600, '600', 'medium'),
    (700, '700', 'bold'),
    (800, '800', 'black'),
  ]) {
    final bytes = File(manrope == null ? '$roboto/roboto-$standIn.ttf' : '$manrope/$weight.ttf').readAsBytesSync();
    await (FontLoader('Manrope_$variant')..addFont(Future.value(ByteData.sublistView(bytes)))).load();
  }
}

/// The accounts of one case: names and balances, all in one currency.
typedef _Case = ({String currency, List<num> balances});

const _longName = 'Savings for the house at the bank';
const _names = ['AYA Bank', _longName, 'KBZPay'];

const List<_Case> _cases = [
  (currency: 'mmk', balances: [0, 12500000, 45000]),
  (currency: 'usd', balances: [5.00, 29.69, 37.79]),
  (currency: 'usd', balances: [1673.22, 5.00]),
  (currency: 'usd', balances: [656.68, 1.00]),
  (currency: 'mmk', balances: [12500000, 45000]),
  (currency: 'mmk', balances: [1250000000000000, 350000]),
];

void _serveAccounts(_Case accounts, {List<String> names = _names}) {
  ApiService.httpClientOverride = MockClient((request) async => _json({
        'accounts': [
          for (final (i, balance) in accounts.balances.indexed)
            {
              'id': 'a$i',
              'name': names[i],
              'kind': 'mobile_wallet',
              'currency': accounts.currency,
              'balance': balance,
              'position': i,
            }
        ],
      }));
}

/// The width a name has when the balance is under it: the screen less the
/// list's gaps, the row's, the icon and the menu.
double _roomUnder(double width) => width - 32 - 16 - 40 - 14 - FigureRow.trailingWidth - 4;

/// The paragraph that reads [text] in the list of accounts.
RenderParagraph _inRow(WidgetTester tester, String text) =>
    _drawn(tester, find.descendant(of: find.byType(FigureRow), matching: find.text(text)));

void main() {
  setUpAll(() async {
    await _loadLatin();
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() {
      _light = AppTheme.light;
      _dark = AppTheme.dark;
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

  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));
  tearDown(() => ApiService.httpClientOverride = null);

  for (final running in [0, 45000, -125000000000]) {
    for (final lang in ['en', 'my']) {
      testWidgets('an entry row fits at every size, balance $running, $lang', (tester) async {
        _serve(running: running);
        final problems = <String>[];
        final report = FlutterError.onError;
        var at = '';
        FlutterError.onError = (details) => problems.add('$at: ${details.exceptionAsString().split('\n').first}');
        try {
          for (final width in [320.0, 360.0, 400.0]) {
            for (var tenths = 10; tenths <= 20; tenths++) {
              at = '${width.toInt()} dp x${tenths / 10}';
              await _pump(tester, AccountHistoryScreen(account: _account),
                  width: width, scale: tenths / 10, lang: lang);
              // The title keeps its whole width, or half of the row.
              final title = _drawn(tester, find.text(_title));
              final natural = title.getMaxIntrinsicWidth(double.infinity);
              final half = (_roomUnder(width) + FigureRow.trailingWidth - 12) / 2;
              if (title.size.width + 0.5 < (natural < half ? natural : half)) {
                problems.add('$at: the title is squeezed to ${title.size.width.round()}');
              }
            }
          }
        } finally {
          FlutterError.onError = report;
        }
        expect(problems, isEmpty);
      });
    }
  }

  testWidgets('at ordinary text size the figures are beside the title, the balance beside the name', (tester) async {
    // Short figures: the test font is far wider than the app's own.
    _serve(amount: 500);
    await _pump(tester, AccountHistoryScreen(account: _account), width: 400);
    expect(tester.getRect(find.text('-Ks500')).left, greaterThan(tester.getRect(find.text(_title)).right));

    _serve(balances: [500]);
    await _pump(tester, const AccountsScreen(), width: 400);
    final balance = tester.getRect(find.text('Ks500').last);
    expect(balance.left, greaterThan(tester.getRect(find.text('Acc 0')).right));
  });

  for (final lang in ['en', 'my']) {
    testWidgets('an account row fits at every size, $lang', (tester) async {
      final problems = <String>[];
      final report = FlutterError.onError;
      var at = '';
      FlutterError.onError = (details) => problems.add('$at: ${details.exceptionAsString().split('\n').first}');
      try {
        for (final accounts in _cases) {
          _serveAccounts(accounts);
          for (final width in [320.0, 360.0, 400.0]) {
            for (var tenths = 10; tenths <= 20; tenths++) {
              at = '${accounts.currency} ${accounts.balances.first}, ${width.toInt()} dp x${tenths / 10}';
              await _pump(tester, const AccountsScreen(), width: width, scale: tenths / 10, lang: lang);
              for (final (i, _) in accounts.balances.indexed) {
                final name = _inRow(tester, _names[i]);
                if (name.didExceedMaxLines && name.getMaxIntrinsicWidth(double.infinity) <= _roomUnder(width)) {
                  problems.add('$at: "${_names[i]}" is cut though it fits with the balance under it');
                }
              }
              final bars = [for (final bar in find.byType(ProgressMeter).evaluate()) bar.size!.width];
              for (final drawn in bars) {
                if (drawn < 24) problems.add('$at: a share bar is ${drawn.round()} wide');
                // Bars of different lengths could not be compared.
                if ((drawn - bars.first).abs() > 0.5) problems.add('$at: the share bars are $bars wide');
              }
              for (final percent in find.textContaining('%').evaluate()) {
                if (tester.getRect(find.byWidget(percent.widget)).right > width - 16) {
                  problems.add('$at: a percentage leaves the row');
                }
              }
            }
          }
        }
      } finally {
        FlutterError.onError = report;
      }
      expect(problems, isEmpty);
    });
  }

  testWidgets('the share bars have one length beside a notch', (tester) async {
    _serveAccounts((currency: 'mmk', balances: [12500000, 45000, 350000]));
    tester.view.padding = const FakeViewPadding(left: 59 * 3, right: 59 * 3);
    await _pump(tester, const AccountsScreen(), width: 852);
    final bars = [for (final bar in find.byType(ProgressMeter).evaluate()) bar.size!.width];
    expect(bars, hasLength(3));
    expect(bars, everyElement(closeTo(bars.first, 0.5)));
  });

  testWidgets('a balance stays at the right when the name has room beside it', (tester) async {
    _serveAccounts((currency: 'mmk', balances: [12500000, 45000]), names: ['KBZPay', 'Cash']);
    await _pump(tester, const AccountsScreen(), width: 360);
    final balance = tester.getRect(find.text('Ks12,500,000').last);
    expect(balance.left, greaterThan(tester.getRect(find.text('KBZPay')).right));
  });

  testWidgets('a long name that fits nowhere leaves a short balance at the right', (tester) async {
    _serveAccounts((currency: 'mmk', balances: [500, 45000]), names: ['$_longName and then some more', 'Cash']);
    await _pump(tester, const AccountsScreen(), width: 360);
    final balance = tester.getRect(find.text('Ks500').last);
    expect(balance.left, greaterThan(tester.getRect(find.textContaining(_longName)).right));
  });

  testWidgets('every balance in the list is drawn alike, beside the name or under it', (tester) async {
    _serve(balances: [500, 1250000000000000]);
    await _pump(tester, const AccountsScreen(), width: 320);
    final beside = find.text('Ks500');
    final under = find.text('Ks1,250,000,000,000,000').last;
    expect(tester.getRect(beside).left, greaterThan(tester.getRect(find.text('Acc 0')).right));
    expect(tester.getRect(under).top, greaterThanOrEqualTo(tester.getRect(find.text('Acc 1')).bottom));
    final one = _drawn(tester, beside).text.style!;
    final other = _drawn(tester, under).text.style!;
    expect((one.fontSize, one.fontWeight, one.letterSpacing), (other.fontSize, other.fontWeight, other.letterSpacing));
  });

  testWidgets('money in uses the accent that reads on dark', (tester) async {
    _serve(type: 'inflow', amount: 700, running: 700);
    await _pump(tester, AccountHistoryScreen(account: _account), width: 400, dark: true);
    for (final figure in ['Ks511', '+Ks700']) {
      expect(_drawn(tester, find.text(figure)).text.style!.color, AppTheme.darkAccent, reason: figure);
    }
    expect(tester.widget<LineChart>(find.byType(LineChart)).data.lineBarsData.single.color, AppTheme.darkAccent);
  });
}
