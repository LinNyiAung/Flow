import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/main.dart' show AuthWrapper, handleAccountSuspendedSignal;
import 'package:frontend/models/app_config.dart';
import 'package:frontend/providers/app_control_provider.dart';
import 'package:frontend/providers/app_version_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/screens/auth/login_screen.dart';
import 'package:frontend/screens/auth/suspended_screen.dart';
import 'package:frontend/screens/maintenance/maintenance_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/contact_details.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// A provider whose suspension and answers are set by the test.
class _FakeAuth extends AuthProvider {
  _FakeAuth(this._suspension, {this.check = SuspendedCheck.stillSuspended});

  AccountSuspension? _suspension;
  SuspendedCheck check;
  int checks = 0;
  int logouts = 0;

  @override
  AccountSuspension? get suspended => _suspension;
  @override
  bool get isAuthenticated => false;
  @override
  bool get isAuthChecking => false;
  @override
  Future<void> checkAuthStatus() async {}

  @override
  Future<SuspendedCheck> checkSuspendedAgain() async {
    checks++;
    if (check == SuspendedCheck.cleared) {
      _suspension = null;
      notifyListeners();
    }
    return check;
  }

  /// Sign-in refused as suspended, like the real provider.
  bool loginRefusedAsSuspended = false;

  @override
  Future<bool> login({required String email, required String password}) async {
    if (!loginRefusedAsSuspended) return super.login(email: email, password: password);
    _suspension = AccountSuspension.atSignIn;
    notifyListeners();
    return false;
  }

  void suspend() {
    _suspension = AccountSuspension.withSession;
    notifyListeners();
  }

  @override
  void backToSignIn() {
    _suspension = null;
    notifyListeners();
  }

  @override
  Future<void> logout() async {
    logouts++;
    _suspension = null;
    notifyListeners();
  }
}

/// The real provider with no startup session check, so a stored token is not
/// sent anywhere.
class _QuietAuth extends AuthProvider {
  @override
  bool get isAuthChecking => false;
  @override
  Future<void> checkAuthStatus() async {}
}

AppControlProvider _control({bool blocked = false}) => AppControlProvider(
      fetcher: () async => AppConfig.fromJson({
        'maintenance': {'on': blocked, 'message': 'Back soon', 'back_by': null, 'can_enter': false},
        'paused': <String, String>{},
        'announcement': null,
      }),
    );

const _contact = OwnerContact(viber: '+959123456789');

Future<OwnerContact> _noContact() async => OwnerContact.none;
Future<OwnerContact> _someContact() async => _contact;
Future<OwnerContact> _failingContact() async => throw Exception('offline');

Finder _mascot() => find.byWidgetPredicate((w) => w is Mascot, description: 'Mascot');

Future<void> _pump(
  WidgetTester tester,
  Widget home, {
  required AuthProvider auth,
  String lang = 'en',
  double width = 390,
  double height = 900,
  AppControlProvider? control,
  GlobalKey<NavigatorState>? navigatorKey,
}) async {
  tester.view.physicalSize = Size(width * 3, height * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>.value(value: auth),
      ChangeNotifierProvider<AppVersionProvider>(create: (_) => AppVersionProvider()),
      if (control != null) ChangeNotifierProvider<AppControlProvider>.value(value: control),
    ],
    child: MaterialApp(
      navigatorKey: navigatorKey,
      locale: Locale(lang),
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

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final en = AppLocalizations(const Locale('en'));
  setUp(() => SharedPreferences.setMockInitialValues({}));

  // The gate shows the screen; the contacts call is the real (failing) one in
  // the gate tests, which the screen hides.
  group('gate', () {
    testWidgets('withSession: title, body, Check again and Sign out, no retry screen', (tester) async {
      await _pump(tester, const AuthWrapper(), auth: _FakeAuth(AccountSuspension.withSession));
      expect(find.byType(SuspendedScreen), findsOneWidget);
      expect(find.text(en.accountSuspendedTitle), findsOneWidget);
      expect(find.text(en.accountSuspendedBody), findsOneWidget);
      expect(find.text(en.accountSuspendedCheckAgain), findsOneWidget);
      expect(find.text(en.drawerLogout), findsOneWidget);
      expect(find.text(en.accountSuspendedBackToSignIn), findsNothing);
      expect(find.text(en.sessionRestoreFailedTitle), findsNothing);
    });

    testWidgets('atSignIn: Back to sign in returns to the login screen', (tester) async {
      await _pump(tester, const AuthWrapper(), auth: _FakeAuth(AccountSuspension.atSignIn));
      expect(find.text(en.accountSuspendedBackToSignIn), findsOneWidget);
      expect(find.text(en.accountSuspendedCheckAgain), findsNothing);
      await tester.tap(find.text(en.accountSuspendedBackToSignIn));
      await tester.pumpAndSettle();
      expect(find.byType(SuspendedScreen), findsNothing);
      expect(find.byType(LoginScreen), findsOneWidget);
    });

    testWidgets('maintenance comes first', (tester) async {
      await _pump(tester, const AuthWrapper(),
          auth: _FakeAuth(AccountSuspension.withSession), control: _control(blocked: true));
      expect(find.byType(MaintenanceScreen), findsOneWidget);
      expect(find.byType(SuspendedScreen), findsNothing);
    });

    testWidgets('Sign out calls logout and shows login', (tester) async {
      final auth = _FakeAuth(AccountSuspension.withSession);
      await _pump(tester, const AuthWrapper(), auth: auth);
      await tester.tap(find.text(en.drawerLogout));
      await tester.pumpAndSettle();
      expect(auth.logouts, 1);
      expect(find.byType(LoginScreen), findsOneWidget);
    });

    testWidgets('a snackbar left by the failing screen is cleared when the suspended screen appears',
        (tester) async {
      final auth = _FakeAuth(null);
      await _pump(tester, const AuthWrapper(), auth: auth);
      ScaffoldMessenger.of(tester.element(find.byType(LoginScreen)))
          .showSnackBar(const SnackBar(content: Text('raw server line')));
      await tester.pump();
      expect(find.text('raw server line'), findsOneWidget);

      auth.suspend();
      await tester.pumpAndSettle();

      expect(find.byType(SuspendedScreen), findsOneWidget);
      expect(find.text('raw server line'), findsNothing);
    });

    testWidgets('a pushed login refused as suspended resets to the root', (tester) async {
      final navigatorKey = GlobalKey<NavigatorState>();
      final auth = _FakeAuth(null)..loginRefusedAsSuspended = true;
      await _pump(tester, const Scaffold(body: Text('root-route')), auth: auth, navigatorKey: navigatorKey);
      navigatorKey.currentState!.push(MaterialPageRoute<void>(builder: (_) => const LoginScreen()));
      await tester.pumpAndSettle();
      expect(find.byType(LoginScreen), findsOneWidget);

      await tester.enterText(find.byType(TextFormField).at(0), 'a@b.com');
      await tester.enterText(find.byType(TextFormField).at(1), 'pw');
      await tester.tap(find.text(en.signIn));
      await tester.pumpAndSettle();

      expect(find.byType(LoginScreen), findsNothing);
      expect(find.text('root-route'), findsOneWidget);
    });

    testWidgets('Check again cleared moves past the suspended screen', (tester) async {
      final auth = _FakeAuth(AccountSuspension.withSession, check: SuspendedCheck.cleared);
      await _pump(tester, const AuthWrapper(), auth: auth);
      await tester.tap(find.text(en.accountSuspendedCheckAgain));
      await tester.pumpAndSettle();
      expect(auth.checks, 1);
      expect(find.byType(SuspendedScreen), findsNothing);
      expect(find.byType(LoginScreen), findsOneWidget); // the fake holds no user
    });
  });

  group('screen', () {
    Future<void> pumpScreen(
      WidgetTester tester,
      _FakeAuth auth, {
      Future<OwnerContact> Function() load = _noContact,
      String lang = 'en',
      double width = 390,
    }) =>
        _pump(tester, SuspendedScreen(loadContact: load), auth: auth, lang: lang, width: width);

    testWidgets('stillSuspended shows the still-suspended line', (tester) async {
      await pumpScreen(tester, _FakeAuth(AccountSuspension.withSession));
      await tester.tap(find.text(en.accountSuspendedCheckAgain));
      await tester.pumpAndSettle();
      expect(find.text(en.accountSuspendedStill), findsOneWidget);
      expect(find.text(en.accountSuspendedCheckAgain), findsOneWidget);
    });

    testWidgets('unreachable shows the network message and keeps the screen', (tester) async {
      await pumpScreen(tester, _FakeAuth(AccountSuspension.withSession, check: SuspendedCheck.unreachable));
      await tester.tap(find.text(en.accountSuspendedCheckAgain));
      await tester.pumpAndSettle();
      expect(find.text(ApiService.networkErrorMessage), findsOneWidget);
      expect(find.text(en.accountSuspendedStill), findsNothing);
    });

    testWidgets('contacts are shown when loadContact returns some', (tester) async {
      await pumpScreen(tester, _FakeAuth(AccountSuspension.withSession), load: _someContact);
      expect(find.byKey(const Key('owner-contact-viber')), findsOneWidget);
    });

    for (final entry in {'throws': _failingContact, 'returns none': _noContact}.entries) {
      testWidgets('contacts hidden when loadContact ${entry.key}; buttons still there', (tester) async {
        await pumpScreen(tester, _FakeAuth(AccountSuspension.withSession), load: entry.value);
        expect(find.byKey(const Key('owner-contact')), findsNothing);
        expect(find.text(en.accountSuspendedCheckAgain), findsOneWidget);
        expect(find.text(en.drawerLogout), findsOneWidget);
      });
    }

    for (final lang in ['en', 'my']) {
      for (final s in AccountSuspension.values) {
        testWidgets('$lang ${s.name} at 360x640: no overflow, no mascot', (tester) async {
          tester.view.physicalSize = const Size(360 * 3, 640 * 3);
          await pumpScreen(tester, _FakeAuth(s), load: _someContact, lang: lang, width: 360);
          expect(tester.takeException(), isNull);
          expect(_mascot(), findsNothing);
        });
      }
    }
  });

  group('root handler', () {
    testWidgets('a suspension while a pushed route is open replaces it', (tester) async {
      SharedPreferences.setMockInitialValues({'access_token': 'tok-a'});
      final navigatorKey = GlobalKey<NavigatorState>();
      final auth = _QuietAuth();
      await _pump(tester, const AuthWrapper(), auth: auth, navigatorKey: navigatorKey);
      navigatorKey.currentState!.push(MaterialPageRoute<void>(builder: (_) => const Scaffold(body: Text('dummy-route'))));
      await tester.pumpAndSettle();
      expect(find.text('dummy-route'), findsOneWidget);

      await tester.runAsync(() => handleAccountSuspendedSignal(auth, navigatorKey, 'tok-a'));
      await tester.pumpAndSettle();

      expect(find.text('dummy-route'), findsNothing);
      expect(find.byType(SuspendedScreen), findsOneWidget);
    });

    testWidgets('a signal for an older token changes nothing', (tester) async {
      SharedPreferences.setMockInitialValues({'access_token': 'tok-b'});
      final navigatorKey = GlobalKey<NavigatorState>();
      final auth = _QuietAuth();
      await _pump(tester, const AuthWrapper(), auth: auth, navigatorKey: navigatorKey);
      navigatorKey.currentState!.push(MaterialPageRoute<void>(builder: (_) => const Scaffold(body: Text('dummy-route'))));
      await tester.pumpAndSettle();

      await tester.runAsync(() => handleAccountSuspendedSignal(auth, navigatorKey, 'tok-a'));
      await tester.pumpAndSettle();

      expect(find.text('dummy-route'), findsOneWidget);
      expect(find.byType(SuspendedScreen), findsNothing);
    });
  });
}
