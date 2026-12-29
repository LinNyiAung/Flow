import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/screens/auth/auth_parts.dart';
import 'package:frontend/screens/auth/login_screen.dart';
import 'package:frontend/screens/auth/register_screen.dart';
import 'package:frontend/screens/auth/verify_email_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

// A new person confirms their email address with a 6-digit code: right after signing up, and when they come back later.

const _verify = '/api/auth/verify-email-code';
const _resend = '/api/auth/resend-verification';
const _email = 'aye@example.com';
const _password = 'secret123';

final en = AppLocalizations(const Locale('en'));
final my = AppLocalizations(const Locale('my'));

final List<(String path, Map<String, dynamic> body)> _sent = [];
List<Map<String, dynamic>> _bodies(String path) => [for (final (p, b) in _sent) if (p == path) b];

/// Answers of the code check, in turn; the right code after them.
final List<FutureOr<http.Response> Function()> _answers = [];
http.Response Function()? _resendAnswer;

http.Response _json(Object body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

http.Response _refused(String code, [int status = 400]) =>
    _json({'detail': {'code': code, 'message': 'the server says $code'}}, status);

Map<String, dynamic> _signedIn({required bool verified}) => {
      'access_token': verified ? 'good' : 'not-yet',
      'token_type': 'bearer',
      'user': {
        'id': 'u1',
        'name': 'Aye',
        'email': _email,
        'created_at': '2026-12-29T00:00:00Z',
        'subscription_type': 'free',
        'default_currency': 'mmk',
        'is_verified': verified,
      },
    };

FutureOr<http.Response> _answer(http.Request request) {
  final path = request.url.path;
  if (request.method == 'POST') _sent.add((path, jsonDecode(request.body) as Map<String, dynamic>));
  return switch (path) {
    '/api/auth/register' => _json(_signedIn(verified: false)),
    '/api/auth/login' => _json({'detail': 'Please verify your email address before logging in.'}, 403),
    _resend => _resendAnswer?.call() ?? _json({'message': 'ok'}),
    _verify => _answers.isEmpty ? _json(_signedIn(verified: true)) : _answers.removeAt(0)(),
    _ => _json({}),
  };
}

/// The app's root in short.
class _Root extends StatelessWidget {
  const _Root();

  @override
  Widget build(BuildContext context) => Consumer<AuthProvider>(
        builder: (context, auth, _) => auth.suspended != null
            ? const Scaffold(body: Text('suspended'))
            : auth.isAuthenticated
                ? const Scaffold(body: Text('the app'))
                : const LoginScreen(embedded: true),
      );
}

/// Not pumpAndSettle: the cursor in the boxes never stops blinking.
Future<void> _settle(WidgetTester tester) async {
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 60));
  }
}

Future<void> _open(WidgetTester tester,
    {String lang = 'en', Size size = const Size(390, 900), double text = 1, ThemeData? theme}) async {
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(ChangeNotifierProvider(
    create: (_) => AuthProvider(),
    child: MaterialApp(
      theme: theme,
      locale: Locale(lang),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(text)),
        child: child!,
      ),
      home: const _Root(),
    ),
  ));
  await _settle(tester);
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pump();
  await tester.tap(finder);
  await _settle(tester);
}

/// Up to the code screen by making an account.
Future<void> _signUp(WidgetTester tester, [AppLocalizations? l]) async {
  l ??= en;
  Navigator.of(tester.element(find.byType(LoginScreen))).push(MaterialPageRoute(builder: (_) => RegisterScreen()));
  await _settle(tester);
  final fields = find.descendant(of: find.byType(RegisterScreen), matching: find.byType(TextFormField));
  for (final (i, text) in ['Aye', _email, _password, _password].indexed) {
    await tester.enterText(fields.at(i), text);
  }
  await _tap(tester, find.widgetWithText(FilledButton, l.createAccountButton));
}

/// Up to the code screen by signing in.
Future<void> _signIn(WidgetTester tester, [AppLocalizations? l]) async {
  await tester.enterText(find.byType(TextFormField).at(0), _email);
  await tester.enterText(find.byType(TextFormField).at(1), _password);
  await _tap(tester, find.widgetWithText(FilledButton, (l ?? en).signIn));
}

final _screen = find.byType(VerifyEmailScreen);
final _boxes = find.descendant(of: find.byType(CodeBoxes), matching: find.byType(EditableText));
String _typed(WidgetTester tester) => tester.widget<EditableText>(_boxes).controller.text;

Future<void> _type(WidgetTester tester, String code) async {
  await tester.enterText(_boxes, code);
  await _settle(tester);
}

void main() {
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    _sent.clear();
    _answers.clear();
    _resendAnswer = null;
    ApiService.httpClientOverride = MockClient((request) async => _answer(request));
  });
  tearDown(() => ApiService.httpClientOverride = null);

  testWidgets('a new person types the code and is in the app', (tester) async {
    await _open(tester);
    await _signUp(tester);
    expect(_screen, findsOneWidget);
    expect(find.textContaining(_email), findsWidgets);
    expect(find.textContaining(en.emailNotVerifiedYet), findsNothing, reason: 'they know: they just signed up');
    expect(_bodies(_resend), isEmpty, reason: 'signing up sent one');

    await _type(tester, '123456');
    expect(_bodies(_verify), [
      {'email': _email, 'password': _password, 'code': '123456'},
    ]);
    expect(find.text('the app'), findsOneWidget);
    expect(_screen, findsNothing);
    expect(await ApiService.getToken(), 'good');
  });

  testWidgets('who comes back later is asked for the code when they sign in', (tester) async {
    await _open(tester);
    await _signIn(tester);
    expect(_screen, findsOneWidget);
    expect(find.textContaining(en.emailNotVerifiedYet), findsOneWidget);
    expect(find.textContaining(en.expiresInThirtyMinutes), findsNothing, reason: 'the code may be an earlier one');
    expect(find.byKey(VerifyEmailScreen.differentAddressKey), findsNothing);
    expect(_bodies(_resend), [
      {'email': _email, 'only_if_needed': true},
    ]);
    await _type(tester, '123456');
    expect(find.text('the app'), findsOneWidget);
  });

  testWidgets('back from it is the sign-in page, without an error; signing in asks again', (tester) async {
    await _open(tester);
    await _signIn(tester);
    await _tap(tester, find.byTooltip(en.goBack));
    expect(_screen, findsNothing);
    expect(find.byIcon(Icons.error_outline_rounded), findsNothing);
    await _tap(tester, find.widgetWithText(FilledButton, en.signIn));
    expect(_screen, findsOneWidget);
  });

  testWidgets('a wrong code: said, the boxes are emptied, and the next one works', (tester) async {
    _answers.add(() => _refused('wrong_code'));
    await _open(tester);
    await _signUp(tester);
    await _type(tester, '111111');
    expect(find.text(en.wrongCodeError), findsOneWidget);
    expect(find.textContaining('the server says'), findsNothing);
    expect(_typed(tester), '');
    await _type(tester, '2');
    expect(find.text(en.wrongCodeError), findsNothing);
    await _type(tester, '222222');
    expect(find.text('the app'), findsOneWidget);
  });

  testWidgets('an expired code: a new one can be sent at once', (tester) async {
    _answers.add(() => _refused('code_expired'));
    await _open(tester);
    await _signUp(tester);
    expect(find.text(en.sendNewCodeButton), findsNothing, reason: 'one was just sent');
    await _type(tester, '111111');
    expect(find.text(en.codeExpiredError), findsOneWidget);
    await _tap(tester, find.text(en.sendNewCodeButton));
    expect(_bodies(_resend), [
      {'email': _email, 'only_if_needed': false},
    ]);
    expect(find.text(en.newCodeSentMessage), findsOneWidget);
    expect(find.text(en.codeExpiredError), findsNothing);
    expect(find.text(en.sendNewCodeButton), findsNothing);
    await tester.pump(const Duration(seconds: 61));
    await tester.pump();
    for (var i = 0; i < 60; i++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(find.text(en.sendNewCodeButton), findsOneWidget);
  });

  testWidgets('too many wrong codes: said, and no new code for 30 minutes', (tester) async {
    _answers.add(() => _refused('code_locked', 429));
    await _open(tester);
    await _signUp(tester);
    await _type(tester, '111111');
    expect(find.text(en.tooManyWrongCodesError), findsOneWidget);
    expect(find.text(en.sendNewCodeButton), findsNothing);
    expect(find.textContaining(RegExp('${en.resendInPrefix} (30:00|29:)')), findsOneWidget);
  });

  testWidgets('no connection: the code stays and the button tries again', (tester) async {
    _answers.add(() => throw http.ClientException('offline'));
    await _open(tester);
    await _signUp(tester);
    await _type(tester, '123456');
    expect(find.byType(AuthErrorBanner), findsOneWidget);
    expect(_typed(tester), '123456');
    await _tap(tester, find.widgetWithText(FilledButton, en.verifyCodeButton));
    expect(_bodies(_verify), hasLength(2));
    expect(find.text('the app'), findsOneWidget);
  });

  testWidgets('the sixth digit and the button send it once', (tester) async {
    final wait = Completer<http.Response>();
    _answers.add(() => wait.future);
    await _open(tester);
    await _signUp(tester);
    await _type(tester, '123456');
    expect(find.widgetWithText(FilledButton, en.verifyCodeButton), findsNothing, reason: 'it spins');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await _settle(tester);
    wait.complete(_json(_signedIn(verified: true)));
    await _settle(tester);
    expect(_bodies(_verify), hasLength(1));
    expect(find.text('the app'), findsOneWidget);
  });

  testWidgets('back while the code is being checked: still in the app when it was right', (tester) async {
    final wait = Completer<http.Response>();
    _answers.add(() => wait.future);
    await _open(tester);
    await _signUp(tester);
    await _type(tester, '123456');
    await _tap(tester, find.byTooltip(en.goBack));
    expect(find.byType(RegisterScreen), findsOneWidget);
    wait.complete(_json(_signedIn(verified: true)));
    await _settle(tester);
    expect(find.text('the app'), findsOneWidget);
    expect(find.byType(RegisterScreen), findsNothing);
  });

  testWidgets('fewer than six digits are not sent', (tester) async {
    await _open(tester);
    await _signUp(tester);
    await _type(tester, '123');
    await _tap(tester, find.widgetWithText(FilledButton, en.verifyCodeButton));
    expect(find.text(en.enterAllSixDigitsError), findsOneWidget);
    expect(_bodies(_verify), isEmpty);
  });

  testWidgets('a suspended account ends on its own screen', (tester) async {
    _answers.add(() => _refused(ApiService.accountSuspendedCode, 423));
    await _open(tester);
    await _signUp(tester);
    await _type(tester, '123456');
    expect(find.text('suspended'), findsOneWidget);
    expect(_screen, findsNothing);
    expect(await ApiService.getToken(), isNull);
  });

  testWidgets('a code could not be sent on opening: said, and it can be tried at once', (tester) async {
    _resendAnswer = () => _json({'detail': 'it is down'}, 503);
    await _open(tester);
    await _signIn(tester);
    expect(find.byType(AuthErrorBanner), findsOneWidget);
    _resendAnswer = null;
    await _tap(tester, find.text(en.sendNewCodeButton));
    expect(find.text(en.newCodeSentMessage), findsOneWidget);
    expect(find.byType(AuthErrorBanner), findsNothing);
  });

  testWidgets('back to the form: the same account is not made twice, another address is', (tester) async {
    await _open(tester);
    await _signUp(tester);
    await _tap(tester, find.byKey(VerifyEmailScreen.differentAddressKey));
    expect(_screen, findsNothing);
    final create = find.widgetWithText(FilledButton, en.createAccountButton);
    await _tap(tester, create);
    expect(_screen, findsOneWidget);
    expect(_bodies('/api/auth/register'), hasLength(1));

    await _tap(tester, find.byTooltip(en.goBack));
    final fields = find.descendant(of: find.byType(RegisterScreen), matching: find.byType(TextFormField));
    await tester.enterText(fields.at(1), 'other@example.com');
    await _tap(tester, create);
    expect(_bodies('/api/auth/register').last['email'], 'other@example.com');
    expect(find.textContaining('other@example.com'), findsWidgets);
    await _type(tester, '123456');
    expect(_bodies(_verify).single['email'], 'other@example.com');
  });

  for (final (lang, l) in [('en', en), ('my', my)]) {
    for (final (size, text) in [(const Size(320, 568), 1.0), (const Size(320, 568), 1.5), (const Size(800, 700), 1.0)]) {
      for (final isNew in [true, false]) {
        testWidgets('fits: $lang ${size.width.toInt()} wide, text x$text, ${isNew ? 'new' : 'back'}', (tester) async {
          _answers.add(() => _refused('code_locked', 429));
          await _open(tester, lang: lang, size: size, text: text);
          await (isNew ? _signUp(tester, l) : _signIn(tester, l));
          expect(tester.takeException(), isNull);
          await _type(tester, '111111');
          expect(find.text(l.tooManyWrongCodesError), findsOneWidget);
          expect(tester.takeException(), isNull);
        });
      }
    }
  }
}
