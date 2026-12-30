import 'dart:async';
import 'dart:convert';

import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// A 1x1 PNG.
final _photo = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==');

/// How a payment screenshot is called in each language.
const _screenshot = {'en': 'payment screenshot', 'my': 'ငွေပေးချေမှု စခရင်ရှော့'};

/// And a list of past payments.
const _history = {'en': 'payment history', 'my': 'ငွေပေးချေမှု မှတ်တမ်း'};

late ThemeData _light;

/// Set by a test: the photo is being read until this answers.
Completer<http.Response>? _reading;

Future<void> _pump(WidgetTester tester, Widget screen, String language, {double width = 320, double text = 2}) async {
  tester.view.physicalSize = Size(width * 3, 640 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    key: UniqueKey(),
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => NotificationProvider()),
    ],
    child: MaterialApp(
      theme: _light,
      locale: Locale(language),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(text)),
        child: child!,
      ),
      home: screen,
    ),
  ));
  await _settle(tester);
}

Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 200));
  }
}

/// Every text that names a payment screenshot is there in full.
void _expectNotCut(WidgetTester tester, [String language = 'en']) {
  final texts = find.textContaining(_screenshot[language]!);
  expect(texts, findsWidgets);
  for (final element in texts.evaluate()) {
    final paragraph = tester.renderObject<RenderParagraph>(
        find.descendant(of: find.byElementPredicate((e) => e == element), matching: find.byType(RichText)));
    expect(paragraph.didExceedMaxLines, isFalse, reason: paragraph.text.toPlainText());
  }
}

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    runZonedGuarded(() => _light = AppTheme.light, (error, _) {
      if (!'$error'.contains('Manrope')) throw error;
    });
    await Future<void>.delayed(const Duration(milliseconds: 300));
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    _reading = null;
    ApiService.httpClientOverride = MockClient((request) async {
      if (request.url.path.endsWith('/extract-multiple-from-image')) return _reading!.future;
      final list = request.url.path.endsWith('/transactions') || request.url.path.endsWith('/transactions/');
      return http.Response(list ? '[]' : '{}', list ? 200 : 404, headers: {'content-type': 'application/json'});
    });
  });
  tearDown(() => ApiService.httpClientOverride = null);

  // On the narrowest phone with the largest text: a text that does not fit
  // fails the test by itself (an overflow is an exception).
  for (final language in ['en', 'my']) {
    final l = AppLocalizations(Locale(language));
    final screenshot = _screenshot[language]!;

    testWidgets('the photo screen and its menu name payment screenshots ($language)', (tester) async {
      await _pump(tester, const ImageInputScreen(), language);
      expect(find.textContaining(screenshot), findsOneWidget);

      await tester.tap(find.text(l.tapToAddImagePlaceholder));
      await _settle(tester);
      final sheet = find.byType(BottomSheet);
      // The title, and the gallery: a screenshot is there, not in the camera.
      expect(find.descendant(of: sheet, matching: find.textContaining(screenshot)), findsNWidgets(2));
      expect(l.galleryListTileSubtitle, contains(screenshot));
      expect(l.cameraListTileSubtitle, isNot(contains(screenshot)));
      expect(l.galleryListTileSubtitle, contains(_history[language]!));
      expect(l.whatWeReadDescription, contains(_history[language]!));
    });

    testWidgets('the + menu says a payment screenshot can be read ($language)', (tester) async {
      await _pump(tester, const TransactionsListScreen(), language);
      await tester.tap(find.byType(FloatingActionButton));
      await _settle(tester);
      expect(find.textContaining(screenshot), findsOneWidget);
      expect(l.takeUploadPhoto, contains(screenshot));
    });

    test('what a plan without photos misses names them too ($language)', () {
      expect(l.planUpgradeDescImg, contains(screenshot));
    });
  }

  testWidgets('in the menus the texts are not cut on a phone', (tester) async {
    await _pump(tester, const TransactionsListScreen(), 'en', width: 360, text: 1);
    await tester.tap(find.byType(FloatingActionButton));
    await _settle(tester);
    _expectNotCut(tester);

    await _pump(tester, const ImageInputScreen(), 'en', width: 360, text: 1);
    await tester.tap(find.text(AppLocalizations(const Locale('en')).tapToAddImagePlaceholder));
    await _settle(tester);
    _expectNotCut(tester);
  });

  for (final language in ['en', 'my']) {
    testWidgets('nor the ways to add a photo on a small phone with large text ($language)', (tester) async {
      await _pump(tester, const ImageInputScreen(), language);
      await tester.tap(find.text(AppLocalizations(Locale(language)).tapToAddImagePlaceholder));
      await _settle(tester);
      _expectNotCut(tester, language);
    });
  }

  testWidgets('while the photo is read nothing calls it a receipt', (tester) async {
    _reading = Completer();
    await _pump(tester, ImageInputScreen(initialPhoto: XFile.fromData(_photo, path: 'shot.png')), 'en');
    for (var i = 0; i < 10; i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 20)));
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(find.byType(MascotWait), findsOneWidget);
    expect(find.textContaining(RegExp('receipt', caseSensitive: false)), findsNothing);
    _reading!.complete(http.Response('{}', 503));
    await _settle(tester);
  });
}
