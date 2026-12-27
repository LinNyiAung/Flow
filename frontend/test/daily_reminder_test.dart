import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter/services.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/app_navigator.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/notification.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/notifications/notifications_screen.dart';
import 'package:frontend/screens/settings/notification_settings_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/fcm_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/services/notification_opener.dart';
import 'package:frontend/services/notification_service.dart';
import 'package:frontend/utils/push_tap.dart';
import 'package:frontend/widgets/save_guard.dart' show maybeStoredResult;
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'support/fake_push.dart';

/// The daily reminder: its setting, and what its notice opens.

final _en = AppLocalizations(const Locale('en'));
final _my = AppLocalizations(const Locale('my'));

const _at = '2026-12-20T12:00:00Z';

/// The body of every `PUT /api/notifications/preferences`.
final List<Map<String, dynamic>> _sent = [];

/// What the server has: a server that knows no reminder leaves the field out.
String? _stored;
bool _knowsReminder = true;

/// The next PUT's answer, in place of storing it.
FutureOr<http.Response> Function()? _nextPut;

/// The answer to every read, in place of what is stored.
FutureOr<http.Response> Function()? _read;

http.Response _json(Object? body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

Map<String, dynamic> _preferences() => {
      'user_id': 'u1',
      'preferences': <String, dynamic>{},
      'updated_at': _at,
      if (_knowsReminder) 'daily_reminder_time': _stored,
    };

/// Every path that was asked for.
final List<String> _paths = [];

Future<http.Response> _serve(http.Request request) async {
  final path = request.url.path;
  _paths.add(path);
  if (path == '/api/notifications/preferences' && request.method == 'PUT') {
    final body = jsonDecode(request.body) as Map<String, dynamic>;
    _sent.add(body);
    final next = _nextPut;
    _nextPut = null;
    if (next != null) return next();
    if (body.containsKey('daily_reminder_time')) _stored = body['daily_reminder_time'] as String?;
    return _json(_preferences());
  }
  if (path == '/api/notifications/preferences') return _read?.call() ?? _json(_preferences());
  if (path == '/api/notifications/preferences/reset') {
    _stored = null;
    return _json({'message': 'ok'});
  }
  return _json({});
}

class _Notices extends NotificationProvider {
  _Notices(this.list);
  final List<AppNotification> list;
  @override
  List<AppNotification> get notifications => list;
  @override
  bool get isLoading => false;
  @override
  int get unreadCount => 0;
  @override
  Future<void> fetchNotifications({bool unreadOnly = false}) async {}
  @override
  Future<void> fetchUnreadCount() async {}
  @override
  Future<bool> markAsRead(String notificationId) async => true;
}

class _Family extends FamilyProvider {
  bool known = false;
  String? failure;
  @override
  bool get loaded => known;
  @override
  bool get inFamily => false;
  @override
  Family? get family => null;
  @override
  String? get error => failure;
  @override
  Future<void> refresh() async {}
}

Future<void> _pump(
  WidgetTester tester,
  Widget screen, {
  String language = 'en',
  Size size = const Size(390, 844),
  double text = 1,
  NotificationProvider? notices,
}) async {
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(MultiProvider(
    key: UniqueKey(),
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => TransactionProvider()),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => BudgetProvider()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => GoalProvider()),
      ChangeNotifierProvider<NotificationProvider>.value(value: notices ?? _Notices(const [])),
    ],
    child: MaterialApp(
      navigatorKey: navigatorKey,
      locale: Locale(language),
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
}

final _switch = find.descendant(
  of: find.byKey(NotificationSettingsScreen.reminderKey),
  matching: find.byType(Switch),
);
final _time = find.byKey(NotificationSettingsScreen.reminderTimeKey);

bool _isOn(WidgetTester tester) => tester.widget<Switch>(_switch).value;

/// Notifications on the phone: 1 allowed, 0 not. What the app asks of it is
/// kept in [_asked]; asking for them gives [_answer].
int _allowed = 1;
int _answer = 0;
final List<String> _asked = [];

/// How often this device was registered for the notices.
int get _registered => _paths.where((path) => path == '/api/auth/update-fcm-token').length;

void _onPhone(WidgetTester tester, {required int allowed, int answer = 0}) {
  PlatformInfo.isWeb = false;
  _allowed = allowed;
  _answer = answer;
  _asked.clear();
  const channel = MethodChannel('flutter.baseflow.com/permissions/methods');
  final messenger = tester.binding.defaultBinaryMessenger;
  messenger.setMockMethodCallHandler(channel, (call) async {
    switch (call.method) {
      case 'checkPermissionStatus':
        return _allowed;
      case 'requestPermissions':
        _asked.add('ask');
        _allowed = _answer;
        return {(call.arguments as List).single: _answer};
      case 'openAppSettings':
        _asked.add('settings');
        return true;
    }
    return null;
  });
  addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
}

NotificationOpener _opener({FamilyProvider? family}) => NotificationOpener(
      navigatorKey: navigatorKey,
      budgets: BudgetProvider(),
      goals: GoalProvider(),
      books: BookModeProvider(),
      family: family,
      entryPage: () => Scaffold(
        appBar: AppBar(title: const Text('entry form')),
        body: Builder(
          builder: (context) => TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('saved')),
        ),
      ),
    );

void main() {
  setUp(() {
    // The browser has no permission to ask for.
    PlatformInfo.isWeb = true;
    SharedPreferences.setMockInitialValues({'access_token': 't'});
    _sent.clear();
    _paths.clear();
    _stored = null;
    _knowsReminder = true;
    _nextPut = null;
    _read = null;
    ApiService.httpClientOverride = MockClient(_serve);
  });
  tearDown(() {
    PlatformInfo.isWeb = kIsWeb;
    ApiService.httpClientOverride = null;
  });

  group('the setting', () {
    testWidgets('on the web it says where the reminder shows, once it is on; on a phone it does not', (tester) async {
      await _pump(tester, NotificationSettingsScreen());
      expect(find.text(_en.dailyReminderOnWeb), findsNothing);
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(find.text(_en.dailyReminderOnWeb), findsOneWidget);

      _onPhone(tester, allowed: 1);
      await _pump(tester, NotificationSettingsScreen());
      expect(_isOn(tester), isTrue);
      expect(find.text(_en.dailyReminderOnWeb), findsNothing);
    });

    testWidgets('is off at first; turning it on sends 20:00 and nothing else', (tester) async {
      await _pump(tester, NotificationSettingsScreen());
      expect(find.text(_en.dailyReminder), findsOneWidget);
      expect(_isOn(tester), isFalse);
      expect(_time, findsNothing);

      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_sent, [
        {'preferences': {}, 'daily_reminder_time': '20:00'}
      ]);
      expect(_isOn(tester), isTrue);
      expect(find.descendant(of: _time, matching: find.text('8:00 PM')), findsOneWidget);
    });

    testWidgets('turning it off sends null', (tester) async {
      _stored = '07:30';
      await _pump(tester, NotificationSettingsScreen());
      expect(_isOn(tester), isTrue);
      expect(find.text('7:30 AM'), findsOneWidget);

      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_sent, [
        {'preferences': {}, 'daily_reminder_time': null}
      ]);
      expect(_isOn(tester), isFalse);
      expect(_time, findsNothing);
    });

    testWidgets('the time row opens a clock on that time and sends the one chosen', (tester) async {
      _stored = '09:05';
      await _pump(tester, NotificationSettingsScreen());
      await tester.tap(_time);
      await tester.pumpAndSettle();
      final clock = tester.widget<TimePickerDialog>(find.byType(TimePickerDialog));
      expect(clock.initialTime, const TimeOfDay(hour: 9, minute: 5));

      // Closed without choosing: nothing is sent.
      Navigator.pop(tester.element(find.byType(TimePickerDialog)));
      await tester.pumpAndSettle();
      expect(_sent, isEmpty);

      await tester.tap(_time);
      await tester.pumpAndSettle();
      Navigator.pop(tester.element(find.byType(TimePickerDialog)), const TimeOfDay(hour: 21, minute: 0));
      await tester.pumpAndSettle();
      expect(_sent, [
        {'preferences': {}, 'daily_reminder_time': '21:00'}
      ]);
      expect(find.text('9:00 PM'), findsOneWidget);

      // The same time again changes nothing.
      await tester.tap(_time);
      await tester.pumpAndSettle();
      Navigator.pop(tester.element(find.byType(TimePickerDialog)), const TimeOfDay(hour: 21, minute: 0));
      await tester.pumpAndSettle();
      expect(_sent, hasLength(1));
    });

    testWidgets('a server that knows no reminder: the setting is not there, the rest is', (tester) async {
      _knowsReminder = false;
      await _pump(tester, NotificationSettingsScreen());
      expect(find.text(_en.dailyReminder), findsNothing);
      expect(find.text(_en.progressUpdates), findsOneWidget);
    });

    testWidgets('a server put back to an older version: said, and not shown as saved', (tester) async {
      await _pump(tester, NotificationSettingsScreen());
      // It leaves out what it doesn't know, and answers 200.
      _nextPut = () => _json({'user_id': 'u1', 'preferences': {}, 'updated_at': _at});
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      // It would refuse a request without this.
      expect(_sent.single['preferences'], isEmpty);
      expect(_isOn(tester), isFalse);
      expect(_time, findsNothing);
      expect(find.text(_en.dailyReminderUnavailable), findsOneWidget);
    });

    testWidgets('an answer with another time in it is not a save', (tester) async {
      await _pump(tester, NotificationSettingsScreen());
      _nextPut = () => _json(_preferences());
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_isOn(tester), isFalse);
      expect(find.text(_en.failedToUpdatePreference), findsOneWidget);
    });

    testWidgets('no answer: the old time stays, and it can be tried again', (tester) async {
      _stored = '20:00';
      await _pump(tester, NotificationSettingsScreen());
      _nextPut = () => _json({'detail': 'down'}, 500);
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_isOn(tester), isTrue);
      expect(find.text('8:00 PM'), findsOneWidget);
      expect(find.text(_en.failedToUpdatePreference), findsOneWidget);
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_isOn(tester), isFalse);
    });

    testWidgets('stored, but the answer was lost: shown as the server has it', (tester) async {
      await _pump(tester, NotificationSettingsScreen());
      _nextPut = () {
        _stored = '20:00';
        throw http.ClientException('gone');
      };
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_isOn(tester), isTrue);
      expect(find.text(_en.failedToUpdatePreference), findsNothing);
    });

    testWidgets('no answer to the change nor to the question after it: the old time stays', (tester) async {
      _stored = '20:00';
      await _pump(tester, NotificationSettingsScreen());
      _nextPut = () => throw http.ClientException('gone');
      _read = () => throw http.ClientException('gone');
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_isOn(tester), isTrue);
      expect(find.text(_en.failedToUpdatePreference), findsOneWidget);
    });

    testWidgets('no change while it is read again after Reset, whose answer would undo it', (tester) async {
      _stored = '20:00';
      await _pump(tester, NotificationSettingsScreen());
      await tester.tap(find.byTooltip(_en.resetToDefaultsWQ));
      await tester.pumpAndSettle();
      final answer = Completer<http.Response>();
      _read = () => answer.future;
      await tester.tap(find.widgetWithText(FilledButton, _en.reset));
      await tester.pumpAndSettle();
      expect(_isOn(tester), isFalse, reason: 'the server has turned it off');
      final read = _json(_preferences());
      await tester.tap(_switch, warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(_sent, isEmpty);
      answer.complete(read);
      _read = null;
      await tester.pumpAndSettle();
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_stored, '20:00');
      expect(_isOn(tester), isTrue);
    });

    testWidgets('no Reset while a change of it is being saved', (tester) async {
      await _pump(tester, NotificationSettingsScreen());
      final answer = Completer<http.Response>();
      _nextPut = () => answer.future;
      await tester.tap(_switch);
      await tester.pump();
      await tester.tap(find.byTooltip(_en.resetToDefaultsWQ), warnIfMissed: false);
      await tester.pump(const Duration(milliseconds: 500));
      expect(find.byType(AlertDialog), findsNothing);
      _stored = '20:00';
      answer.complete(_json(_preferences()));
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip(_en.resetToDefaultsWQ));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsOneWidget);
    });

    testWidgets('one change at a time', (tester) async {
      await _pump(tester, NotificationSettingsScreen());
      final answer = Completer<http.Response>();
      _nextPut = () => answer.future;
      await tester.tap(_switch);
      await tester.pump();
      await tester.tap(_switch, warnIfMissed: false);
      await tester.pump();
      expect(_sent, hasLength(1));
      _stored = '20:00';
      answer.complete(_json(_preferences()));
      await tester.pumpAndSettle();
      expect(_isOn(tester), isTrue);
    });

    testWidgets('Reset turns it off, and says so first when it is on', (tester) async {
      _stored = '20:00';
      await _pump(tester, NotificationSettingsScreen());
      await tester.tap(find.byTooltip(_en.resetToDefaultsWQ));
      await tester.pumpAndSettle();
      expect(find.textContaining(_en.dailyReminderResetNote), findsOneWidget);
      await tester.tap(find.widgetWithText(FilledButton, _en.reset));
      await tester.pumpAndSettle();
      expect(_isOn(tester), isFalse);

      await tester.tap(find.byTooltip(_en.resetToDefaultsWQ));
      await tester.pumpAndSettle();
      expect(find.textContaining(_en.dailyReminderResetNote), findsNothing);
    });

    for (final language in ['en', 'my']) {
      testWidgets('fits 320 wide with text x2, and has names for a screen reader ($language)', (tester) async {
        final l = language == 'en' ? _en : _my;
        final handle = tester.ensureSemantics();
        _stored = '20:00';
        await _pump(tester, NotificationSettingsScreen(), language: language, size: const Size(320, 568), text: 2);
        await tester.scrollUntilVisible(_time, 100, scrollable: find.byType(Scrollable).first);
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.bySemanticsLabel(RegExp(RegExp.escape(l.dailyReminder))), findsWidgets);
        final time = tester.getSemantics(_time).getSemanticsData();
        expect(time.label, contains(l.dailyReminderTime));
        expect(time.hasFlag(SemanticsFlag.isButton), isTrue);
        handle.dispose();
      });
    }
  });

  group('notifications are not allowed on the phone', () {
    testWidgets('a reminder that is on is said not to come, and can be turned off', (tester) async {
      _stored = '20:00';
      _onPhone(tester, allowed: 0);
      await _pump(tester, NotificationSettingsScreen());
      expect(_isOn(tester), isTrue);
      expect(find.text(_en.dailyReminderBlocked), findsOneWidget);
      // The kinds of notices are still left out.
      expect(find.text(_en.progressUpdates), findsNothing);
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_stored, isNull);
      expect(_sent, hasLength(1));
      expect(_isOn(tester), isFalse);
      expect(_asked, isEmpty);
    });

    testWidgets('turning it on asks for them first; refused, nothing is sent', (tester) async {
      _onPhone(tester, allowed: 0);
      final push = FakePush()..install();
      await _pump(tester, NotificationSettingsScreen());
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_asked, ['ask']);
      expect(find.text(_en.changeNotificationSettingsDes), findsOneWidget);
      await tester.tap(find.widgetWithText(FilledButton, _en.openSettings));
      await tester.pumpAndSettle();
      expect(_asked, ['ask', 'settings']);
      expect(_sent, isEmpty);
      expect(_isOn(tester), isFalse);
      expect(_registered, 0);

      // Allowed now: it goes on, and this device is registered for it.
      _answer = 1;
      push.allowed = true;
      await tester.tap(_switch);
      await tester.pumpAndSettle();
      expect(_stored, '20:00');
      expect(find.text(_en.dailyReminderBlocked), findsNothing);
      expect(find.text(_en.progressUpdates), findsOneWidget);
      expect(_registered, 1);
    });

    testWidgets('allowed in the settings of the phone: seen when the app is back', (tester) async {
      _stored = '20:00';
      _onPhone(tester, allowed: 0);
      final push = FakePush()..install();
      await _pump(tester, NotificationSettingsScreen());
      expect(find.text(_en.dailyReminderBlocked), findsOneWidget);
      _allowed = 1;
      push.allowed = true;
      for (var i = 0; i < 2; i++) {
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
        await tester.pumpAndSettle();
      }
      expect(find.text(_en.dailyReminderBlocked), findsNothing);
      expect(_registered, 1);
      expect(push.asked, 0);
    });
  });

  group('the notice', () {
    test('is not about one book, and opens something', () {
      expect(notificationOpensSomething('daily_reminder'), isTrue);
      expect(notificationBelongsToBook('daily_reminder'), isFalse);
      final notice = AppNotification.fromJson({
        'id': 'n1',
        'user_id': 'u1',
        'type': 'daily_reminder',
        'title': 'Did you spend anything today?',
        'message': 'Write it down',
        'created_at': _at,
        'is_read': false,
      });
      expect(notice.type.name, 'daily_reminder');
    });

    testWidgets('tapped in the list, opens the new entry form', (tester) async {
      await _pump(
        tester,
        NotificationsScreen(),
        notices: _Notices([
          AppNotification(
            id: 'n1',
            userId: 'u1',
            type: NotificationType.daily_reminder,
            title: 'Did you spend anything today?',
            message: 'Write it down',
            createdAt: DateTime(2026, 12, 20),
            isRead: true,
          ),
        ]),
      );
      expect(find.byIcon(Icons.campaign_rounded), findsNothing, reason: 'its own icon');
      await tester.tap(find.text('Did you spend anything today?'));
      await tester.pumpAndSettle();
      expect(find.text(_en.addTransactionTitle), findsOneWidget);
    });

    testWidgets('tapped as a push: waits for sign-in and for the family, then opens', (tester) async {
      await _pump(tester, const Scaffold(body: Text('home')));
      final family = _Family();
      final opener = _opener(family: family);
      expect(opener.openPush('daily_reminder', family: false, signedIn: false), isFalse);
      // A remembered Family mode may still be applied, which closes what is open.
      expect(opener.openPush('daily_reminder', family: false, signedIn: true), isFalse);
      family.known = true;
      expect(opener.openPush('daily_reminder', family: false, signedIn: true), isTrue);
      await tester.pumpAndSettle();
      expect(find.text('entry form'), findsOneWidget);
      navigatorKey.currentState!.pop();
      await tester.pumpAndSettle();

      family
        ..known = false
        ..failure = 'offline';
      expect(opener.openPush('daily_reminder', family: false, signedIn: true), isTrue);
      await tester.pumpAndSettle();
      expect(find.text('entry form'), findsOneWidget);
    });

    testWidgets('a saved entry is said, one that was given up is not', (tester) async {
      await _pump(tester, const Scaffold(body: Text('home')));
      final opener = _opener();
      unawaited(opener.open('daily_reminder'));
      await tester.pumpAndSettle();
      navigatorKey.currentState!.pop();
      await tester.pumpAndSettle();
      expect(find.text(_en.transactionAdded), findsNothing);

      unawaited(opener.open('daily_reminder'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('saved'));
      await tester.pumpAndSettle();
      expect(find.text('home'), findsOneWidget);
      expect(find.text(_en.transactionAdded), findsOneWidget);
    });

    testWidgets('an entry that may have been stored: the figures are read again, and nothing is said', (tester) async {
      await _pump(tester, const Scaffold(body: Text('home')));
      unawaited(_opener().open('daily_reminder'));
      await tester.pumpAndSettle();
      _paths.clear();
      navigatorKey.currentState!.pop(maybeStoredResult);
      await tester.pumpAndSettle();
      expect(_paths, contains('/api/transactions'));
      expect(find.text(_en.transactionAdded), findsNothing);
    });

    test('a push while the app is open: tapping it opens the form, whichever service was started last', () async {
      TestWidgetsFlutterBinding.ensureInitialized();
      PlatformInfo.isWeb = false;
      const channel = MethodChannel('dexterous.com/flutter/local_notifications');
      final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(channel, (call) async => true);
      addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
      AndroidFlutterLocalNotificationsPlugin.registerWith();

      final taps = <PushTap>[];
      FCMService().setOpenFromPushHandler((tap) {
        taps.add(tap);
        return true;
      });
      addTearDown(() => FCMService().setOpenFromPushHandler(null));
      // main() starts FCMService first, then this one, which takes over the taps.
      await NotificationService().initialize();

      await messenger.handlePlatformMessage(
        channel.name,
        channel.codec.encodeMethodCall(MethodCall('didReceiveNotificationResponse', {
          'notificationId': 1,
          'actionId': null,
          'input': null,
          'payload': pushTapPayload('daily_reminder', null, null),
          'notificationResponseType': 0,
        })),
        null,
      );
      expect(taps, hasLength(1));
      expect(taps.single.type, 'daily_reminder');
    });
  });
}
