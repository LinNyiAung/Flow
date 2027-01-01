import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/read_entries.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final _en = AppLocalizations(const Locale('en'));

/// A 1x1 PNG.
final _photo = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==');
final _recording = Uint8List.fromList(utf8.encode('the very same recording'));

const _down = 'The AI service is temporarily unavailable. Please try again later.';
const _entry = {
  'type': 'outflow',
  'main_category': 'Food',
  'sub_category': 'Lunch',
  'date': '2026-12-26T00:00:00Z',
  'amount': 4500,
  'currency': 'mmk',
  'confidence': 0.9,
};

final _read = {
  'transactions': [_entry],
  'total_count': 1,
  'overall_confidence': 0.9,
};

late ThemeData _light;

final List<http.Request> _requests = [];

/// The answers of each path, first to last.
late Map<String, List<FutureOr<http.Response>>> _answers;

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

List<http.Request> _sent(String path) => [for (final r in _requests) if (r.url.path.endsWith(path)) r];

/// What the upload carried, without the boundary drawn for each request.
String _upload(http.Request r) {
  final boundary = RegExp('boundary=(.+)').firstMatch(r.headers['content-type']!)!.group(1)!;
  return latin1.decode(r.bodyBytes).replaceAll(boundary, '');
}

Future<void> _pump(WidgetTester tester, Widget screen) async {
  tester.view.physicalSize = const Size(390 * 3, 1400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
    ],
    child: MaterialApp(
      theme: _light,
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
  await _settle(tester);
}

/// Pumps without waiting for the mascot, who never stops moving while it reads.
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

/// Lets the system open and read a picked file, outside the test's own clock.
Future<void> _loadFile(WidgetTester tester) async {
  for (var i = 0; i < 10; i++) {
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 20)));
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Widget _receipt() => ImageInputScreen(initialPhoto: XFile.fromData(_photo, path: 'receipt.png'));

Widget _voice() => VoiceInputScreen(initialRecording: (bytes: _recording, filename: 'recording.webm'));

final _tryAgain = find.text(_en.tryAgain);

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
    // The recorder itself, not used here.
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(const MethodChannel('com.llfbandit.record/messages'), (_) async => null);
    _requests.clear();
    _answers = {};
    ApiService.httpClientOverride = MockClient((request) async {
      _requests.add(request);
      for (final MapEntry(key: path, value: list) in _answers.entries) {
        if (request.url.path.endsWith(path) && list.isNotEmpty) return await list.removeAt(0);
      }
      return _json(<String, dynamic>{}, 404);
    });
  });
  tearDown(() => ApiService.httpClientOverride = null);

  testWidgets('a receipt that could not be read: Try again sends the same photo', (tester) async {
    _answers['/extract-multiple-from-image'] = [_json({'detail': _down}, 503), _json(_read)];
    await _pump(tester, _receipt());
    expect(find.text(_down), findsOneWidget);

    await tester.tap(_tryAgain);
    await _settle(tester);

    final sent = _sent('/extract-multiple-from-image');
    expect(sent, hasLength(2));
    expect(_upload(sent[1]), _upload(sent[0]));
    expect(_upload(sent[1]), allOf(contains('receipt.png'), contains(latin1.decode(_photo))));
    expect(find.text(_down), findsNothing);
    expect(_tryAgain, findsNothing);
    expect(find.byKey(ImageInputScreen.editKey), findsOneWidget);
    expect([for (final r in _requests) if (r.method == 'POST') r], hasLength(2), reason: 'nothing is stored yet');
  });

  testWidgets('a receipt being read again has no second Try again', (tester) async {
    final second = Completer<http.Response>();
    _answers['/extract-multiple-from-image'] = [_json({'detail': _down}, 503), second.future];
    await _pump(tester, _receipt());

    // Two taps before the screen is drawn again.
    await tester.tap(_tryAgain);
    await tester.tap(_tryAgain);
    await _settle(tester);
    expect(_sent('/extract-multiple-from-image'), hasLength(2));
    expect(_tryAgain, findsNothing);

    second.complete(_json(_read));
    await _settle(tester);
    expect(find.byKey(ImageInputScreen.editKey), findsOneWidget);
  });

  testWidgets('another photo being loaded: no Try again for the first, and one reading of the new one', (tester) async {
    final file = File('${Directory.systemTemp.createTempSync('receipt').path}/second.png')..writeAsBytesSync(_photo);
    const picker = MethodChannel('plugins.flutter.io/image_picker');
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(picker, (_) async => file.path);
    addTearDown(() => messenger.setMockMethodCallHandler(picker, null));

    _answers['/extract-multiple-from-image'] = [_json({'detail': _down}, 503), _json(_read), _json(_read)];
    await _pump(tester, _receipt());
    await tester.tap(find.text(_en.chooseDifferentImageButton));
    await _settle(tester);
    await tester.tap(find.text(_en.galleryListTileTitle));
    // The file is read by the system, so not before runAsync below.
    await _settle(tester);
    if (_tryAgain.evaluate().isNotEmpty) await tester.tap(_tryAgain);
    await _settle(tester);
    expect(_sent('/extract-multiple-from-image'), hasLength(1));
    expect(_tryAgain, findsNothing);
    expect(find.text(_en.mascotReadingPhoto), findsOneWidget);

    await _loadFile(tester);
    final sent = _sent('/extract-multiple-from-image');
    expect(sent, hasLength(2));
    expect(_upload(sent[1]), contains('second.png'));
    file.parent.deleteSync(recursive: true);
    expect(find.byKey(ImageInputScreen.editKey), findsOneWidget);
  });

  testWidgets('a photo that cannot be loaded leaves the screen usable', (tester) async {
    const picker = MethodChannel('plugins.flutter.io/image_picker');
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(picker, (_) async => '${Directory.systemTemp.path}/not-there/photo.png');
    addTearDown(() => messenger.setMockMethodCallHandler(picker, null));

    _answers['/extract-multiple-from-image'] = [_json({'detail': _down}, 503)];
    await _pump(tester, _receipt());
    await tester.tap(find.text(_en.chooseDifferentImageButton));
    await _settle(tester);
    await tester.tap(find.text(_en.galleryListTileTitle));
    await _settle(tester);
    await _loadFile(tester);
    expect(find.textContaining(_en.errorPickImage), findsOneWidget);
    expect(find.text(_en.mascotReadingPhoto), findsNothing);
    expect(
        tester.widget<OutlinedButton>(find.ancestor(
            of: find.text(_en.chooseDifferentImageButton), matching: find.byWidgetPredicate((w) => w is OutlinedButton))).enabled,
        isTrue);
  });

  testWidgets('a photo with no payment in it: it says so, without an entry or Try again', (tester) async {
    final zero = {..._entry, 'amount': 0, 'confidence': 0};
    _answers['/extract-multiple-from-image'] = [
      _json({..._read, 'transactions': [zero], 'nothing_found': true}),
    ];
    await _pump(tester, _receipt());
    expect(find.text(_en.noPaymentInPhoto), findsOneWidget);
    expect(_tryAgain, findsNothing);
    expect(find.byKey(ImageInputScreen.editKey), findsNothing);
    expect(find.byKey(saveTickedKey), findsNothing);
    expect(find.text(_en.mascotReadingPhoto), findsNothing);
    expect(
        tester.widget<OutlinedButton>(find.ancestor(
            of: find.text(_en.chooseDifferentImageButton), matching: find.byWidgetPredicate((w) => w is OutlinedButton))).enabled,
        isTrue);
  });

  testWidgets('a receipt whose amount could not be read is an entry to fill in', (tester) async {
    final zero = {..._entry, 'amount': 0, 'confidence': 0};
    for (final more in [const {'nothing_found': false}, const <String, Object>{}]) {
      _answers['/extract-multiple-from-image'] = [_json({..._read, 'transactions': [zero], ...more})];
      await tester.pumpWidget(const SizedBox());
      await _pump(tester, _receipt());
      expect(find.text(_en.noPaymentInPhoto), findsNothing);
      expect(find.byKey(ImageInputScreen.editKey), findsOneWidget);
    }
  });

  testWidgets('a receipt the plan refused has no Try again', (tester) async {
    _answers['/extract-multiple-from-image'] = [
      _json({
        'detail': {'code': 'plan_limit_reached', 'feature': 'entry', 'message': 'Used up'}
      }, 429),
    ];
    await _pump(tester, _receipt());
    expect(find.byKey(const Key('plan-limit-title')), findsOneWidget);
    expect(_tryAgain, findsNothing);
  });

  testWidgets('a recording that could not be heard: Try again sends the same recording', (tester) async {
    _answers['/transcribe-audio'] = [
      _json({'detail': _down}, 503),
      _json({'transcription': 'lunch 4500', 'voice_token': '4102444800.sig'}),
    ];
    _answers['/extract-multiple-from-text'] = [
      _json({
        'transactions': [_entry],
        'total_count': 1,
        'overall_confidence': 0.9,
      }),
    ];
    await _pump(tester, _voice());
    expect(find.text(_down), findsOneWidget);

    await tester.tap(_tryAgain);
    await tester.tap(_tryAgain);
    await _settle(tester);

    final sent = _sent('/transcribe-audio');
    expect(sent, hasLength(2));
    expect(_upload(sent[1]), _upload(sent[0]));
    expect(_upload(sent[1]), allOf(contains('recording.webm'), contains('the very same recording')));
    // One use: the text goes with the token of the reading that worked.
    final read = _sent('/extract-multiple-from-text');
    expect(read, hasLength(1));
    expect(jsonDecode(read.single.body)['voice_token'], '4102444800.sig');
    expect(find.byKey(VoiceInputScreen.itemKey(0)), findsOneWidget);
    expect(_tryAgain, findsNothing);
  });

  testWidgets('a recording heard but not read: Try again does not send the recording again', (tester) async {
    _answers['/transcribe-audio'] = [
      _json({'transcription': 'lunch 4500', 'voice_token': '4102444800.sig'}),
    ];
    _answers['/extract-multiple-from-text'] = [
      _json({'detail': _down}, 503),
      _json({
        'transactions': [_entry],
        'total_count': 1,
        'overall_confidence': 0.9,
      }),
    ];
    await _pump(tester, _voice());
    expect(_tryAgain, findsOneWidget);
    await tester.tap(_tryAgain);
    await _settle(tester);
    expect(_sent('/transcribe-audio'), hasLength(1));
    expect(_sent('/extract-multiple-from-text'), hasLength(2));
    expect(find.byKey(VoiceInputScreen.itemKey(0)), findsOneWidget);
  });

  testWidgets('a silent recording has nothing to try again', (tester) async {
    _answers['/transcribe-audio'] = [_json({'transcription': ''})];
    await _pump(tester, _voice());
    expect(find.text(_en.voiceNothingHeard), findsOneWidget);
    expect(_tryAgain, findsNothing);
  });
}
