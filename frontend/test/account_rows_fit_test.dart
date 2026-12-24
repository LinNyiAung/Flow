import 'dart:async';
import 'dart:convert';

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
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The rows of the account page and the Accounts screen, with the app's theme:
/// at every width and text size, and the colours in dark.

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

void main() {
  setUpAll(() async {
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
              final half = (width - 40) / 2;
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

  testWidgets('every balance in the list is drawn alike, beside the name or under it', (tester) async {
    _serve(balances: [500, 1250000000000]);
    await _pump(tester, const AccountsScreen(), width: 400);
    final beside = find.text('Ks500');
    final under = find.text('Ks1,250,000,000,000').last;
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
