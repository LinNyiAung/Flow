import 'dart:async';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/app_navigator.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/book_session.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/screens/welcome/welcome_guide_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/fcm_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/services/notification_opener.dart';
import 'package:frontend/services/notification_service.dart';
import 'package:frontend/utils/push_tap.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// A tapped notice of the other book closes what is open above Home: never a
/// form with something in it without asking, nor one that is being saved.

final _en = AppLocalizations(const Locale('en'));

/// A form as the app's own are: what is typed is asked about before it is lost.
class _Form extends StatefulWidget {
  const _Form(this.save);
  final Future<bool> Function() save;
  @override
  State<_Form> createState() => _FormState();
}

class _FormState extends State<_Form> with SaveGuard {
  final _text = TextEditingController();
  @override
  Widget build(BuildContext context) => FormGuard(
        saving: isSaving,
        hasChanges: _text.text.isNotEmpty,
        child: Scaffold(
          body: Column(children: [
            TextField(controller: _text, onChanged: (_) => setState(() {})),
            TextButton(
              onPressed: () => guardSave(() async {
                if (await widget.save()) closeForm(true);
              }),
              child: const Text('save it'),
            ),
          ]),
        ),
      );
}

class _Budgets extends BudgetProvider {
  @override
  Future<Budget?> getBudget(String budgetId) async => Budget(
        id: budgetId,
        bookId: 'u1',
        name: 'Food',
        period: BudgetPeriod.monthly,
        startDate: DateTime(2026, 11),
        endDate: DateTime(2026, 11, 30),
        categoryBudgets: const [],
        totalBudget: 100,
        totalSpent: 0,
        remainingBudget: 100,
        percentageUsed: 0,
        status: BudgetStatus.active,
        isActive: true,
        currency: Currency.mmk,
        createdAt: DateTime(2026, 11),
        updatedAt: DateTime(2026, 11),
      );
}

class _Goals extends GoalProvider {
  @override
  Future<Goal?> getGoal(String goalId) async => Goal.fromJson({
        'id': goalId,
        'book_id': 'u1',
        'name': 'Trip',
        'target_amount': 100,
        'current_amount': 0,
        'goal_type': GoalType.values.first.name,
        'progress_percentage': 0,
        'status': 'active',
        'currency': 'mmk',
        'created_at': '2026-11-01T00:00:00Z',
        'updated_at': '2026-11-01T00:00:00Z',
      });
}

class _Family extends FamilyProvider {
  bool frozen = false;
  bool known = true;
  void tell() => notifyListeners();
  @override
  bool get loaded => known;
  @override
  bool get inFamily => true;
  @override
  bool get readOnly => frozen;
  @override
  Future<void> refresh() async {}
}

late BookModeProvider _books;
late _Family _family;

/// The app with [mode] open, and a tap that goes the way of a real one.
Future<void> _pump(WidgetTester tester, {BookMode mode = BookMode.family}) async {
  tester.view.physicalSize = const Size(390, 844) * 3;
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  _books = BookModeProvider();
  _family = _Family();
  await _books.setMode(mode);
  final session = BookSession(
    books: _books,
    family: _family,
    navigatorKey: navigatorKey,
    resetBookData: () {},
    showMessage: (_) {},
    noLongerMemberText: () => '',
  )..attach();
  addTearDown(session.detach);
  final opener = NotificationOpener(
    navigatorKey: navigatorKey,
    books: _books,
    family: _family,
    budgets: _Budgets(),
    goals: _Goals(),
    budgetPage: (_) => const Scaffold(body: Text('the notice')),
    goalPage: (_) => const Scaffold(body: Text('the notice')),
    entryPage: () => const Scaffold(body: Text('entry form')),
  );
  FCMService().setOpenFromPushHandler(
      (tap) => opener.openPush(tap.type, subjectId: tap.subjectId, family: tap.family, signedIn: true));
  addTearDown(() => FCMService().setOpenFromPushHandler(null));
  await tester.pumpWidget(MultiProvider(
    key: UniqueKey(),
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
    ],
    child: MaterialApp(
      navigatorKey: navigatorKey,
      localizationsDelegates: const [AppLocalizations.delegate, ...GlobalMaterialLocalizations.delegates],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: const Scaffold(body: Text('home')),
      routes: {
        for (final name in ['/transactions', '/insights']) name: (_) => const Scaffold(body: Text('the notice')),
      },
    ),
  ));
  await tester.pumpAndSettle();
}

void _tapNotice(String type, {bool family = false, String? id = 'x1'}) =>
    FCMService().onLocalNotificationTapped(NotificationResponse(
      notificationResponseType: NotificationResponseType.selectedNotification,
      payload: pushTapPayload(type, id, family ? 'family' : null),
    ));

/// Opens the form, with something typed in it.
Future<void> _openForm(WidgetTester tester, {Future<bool> Function()? save, String typed = '1500'}) async {
  unawaited(navigatorKey.currentState!.push<Object?>(MaterialPageRoute(builder: (_) => _Form(save ?? () async => true))));
  await tester.pumpAndSettle();
  await tester.enterText(find.byType(TextField), typed);
  await tester.pumpAndSettle();
}

final _form = find.byType(_Form, skipOffstage: false);

void main() {
  setUp(() {
    PlatformInfo.isWeb = true;
    SharedPreferences.setMockInitialValues({'access_token': 't'});
    ApiService.httpClientOverride = MockClient((request) async => switch (request.url.path) {
          '/api/accounts' => http.Response('{"accounts": [], "last_used": {}, "family_wallet": null}', 200),
          _ => http.Response('{}', 404),
        });
  });
  tearDown(() {
    PlatformInfo.isWeb = kIsWeb;
    ApiService.httpClientOverride = null;
    ApiService.bookMode = BookMode.personal;
  });

  for (final open in BookMode.values) {
    for (final type in [
      'budget_exceeded',
      'goal_achieved',
      'large_transaction',
      'weekly_insights_generated',
      'custom_insight_failed',
      'recurring_transaction_ended',
    ]) {
      testWidgets('$type of the other book, a form with something in it open (${open.name})', (tester) async {
        await _pump(tester, mode: open);
        await _openForm(tester);
        final wanted = open == BookMode.family ? BookMode.personal : BookMode.family;

        _tapNotice(type, family: wanted == BookMode.family);
        await tester.pumpAndSettle();
        expect(find.text(_en.discardChanges), findsOneWidget);
        await tester.tap(find.text(_en.keepEditing));
        await tester.pumpAndSettle();
        expect(find.text('1500'), findsOneWidget);
        expect(_books.mode, open);
        expect(find.text('the notice'), findsNothing);

        _tapNotice(type, family: wanted == BookMode.family);
        await tester.pumpAndSettle();
        await tester.tap(find.text(_en.discard));
        await tester.pumpAndSettle();
        expect(_form, findsNothing);
        expect(_books.mode, wanted);
        expect(find.text('the notice'), findsOneWidget);
      });
    }
  }

  testWidgets('a form with nothing in it closes without a question', (tester) async {
    await _pump(tester);
    await _openForm(tester, typed: '');
    _tapNotice('budget_exceeded');
    await tester.pumpAndSettle();
    expect(find.text('the notice'), findsOneWidget);
    expect(_form, findsNothing);
  });

  testWidgets('a notice of the book that is open is shown on top of the form', (tester) async {
    await _pump(tester);
    await _openForm(tester);
    _tapNotice('budget_exceeded', family: true);
    await tester.pumpAndSettle();
    expect(find.text('the notice'), findsOneWidget);
    navigatorKey.currentState!.pop();
    await tester.pumpAndSettle();
    expect(find.text('1500'), findsOneWidget);
  });

  testWidgets('a form under other screens is asked about too', (tester) async {
    await _pump(tester);
    await _openForm(tester);
    unawaited(navigatorKey.currentState!.push<void>(MaterialPageRoute(builder: (_) => const Scaffold(body: Text('a page')))));
    await tester.pumpAndSettle();
    _tapNotice('goal_achieved');
    await tester.pumpAndSettle();
    expect(find.text('a page'), findsNothing);
    expect(find.text(_en.discardChanges), findsOneWidget);
    await tester.tap(find.text(_en.keepEditing));
    await tester.pumpAndSettle();
    expect(find.text('1500'), findsOneWidget);
  });

  testWidgets('a form that is being saved: the notice opens once it is saved', (tester) async {
    await _pump(tester);
    final saved = Completer<bool>();
    await _openForm(tester, save: () => saved.future);
    await tester.tap(find.text('save it'));
    await tester.pump();
    _tapNotice('budget_exceeded');
    _tapNotice('large_transaction');
    await tester.pumpAndSettle();
    expect(_form, findsOneWidget);
    expect(find.text(_en.discardChanges), findsNothing);
    expect(_books.mode, BookMode.family, reason: 'the save belongs to this book');
    saved.complete(true);
    await tester.pumpAndSettle();
    expect(find.text('the notice'), findsOneWidget);
    expect(_books.mode, BookMode.personal);
    // Only the last one that was tapped.
    navigatorKey.currentState!.pop();
    await tester.pumpAndSettle();
    expect(find.text('home'), findsOneWidget);
  });

  testWidgets('a save that failed keeps its form, and ends the wait: no notice long after its tap', (tester) async {
    await _pump(tester);
    final saved = Completer<bool>();
    await _openForm(tester, save: () => saved.future);
    await tester.tap(find.text('save it'));
    await tester.pump();
    _tapNotice('budget_exceeded');
    await tester.pumpAndSettle();
    saved.complete(false);
    await tester.pumpAndSettle();
    expect(find.text('1500'), findsOneWidget);
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    await tester.tap(find.text(_en.discard));
    await tester.pumpAndSettle();
    expect(find.text('home'), findsOneWidget);
    expect(find.text('the notice'), findsNothing);
    expect(_books.mode, BookMode.family);
    // The next tap is as good as any.
    _tapNotice('budget_exceeded');
    await tester.pumpAndSettle();
    expect(find.text('the notice'), findsOneWidget);
  });

  testWidgets('a notice waits for a save, and a newer one is opened: the older one is over', (tester) async {
    await _pump(tester);
    final saved = Completer<bool>();
    await _openForm(tester, save: () => saved.future);
    await tester.tap(find.text('save it'));
    await tester.pump();
    _tapNotice('budget_exceeded');
    await tester.pumpAndSettle();
    _tapNotice('daily_reminder', id: null);
    await tester.pumpAndSettle();
    expect(find.text('entry form'), findsOneWidget);
    saved.complete(true);
    await tester.pumpAndSettle();
    expect(find.text('entry form'), findsOneWidget);
    expect(_books.mode, BookMode.family);
    navigatorKey.currentState!.pop();
    await tester.pumpAndSettle();
    expect(find.text('home'), findsOneWidget);
  });

  testWidgets('the side menu of a page is open: the menu and the page close, and the notice opens', (tester) async {
    await _pump(tester);
    final page = GlobalKey<ScaffoldState>();
    unawaited(navigatorKey.currentState!.push<void>(MaterialPageRoute(
        builder: (_) => Scaffold(key: page, drawer: const Drawer(child: Text('menu')), body: const Text('a page')))));
    await tester.pumpAndSettle();
    page.currentState!.openDrawer();
    await tester.pumpAndSettle();
    expect(find.text('menu'), findsOneWidget);
    _tapNotice('goal_achieved');
    await tester.pumpAndSettle();
    expect(find.text('the notice'), findsOneWidget);
    expect(_books.mode, BookMode.personal);
    navigatorKey.currentState!.pop();
    await tester.pumpAndSettle();
    expect(find.text('home'), findsOneWidget);
  });

  testWidgets('another person signs in while a notice waits: it is not opened for them', (tester) async {
    await _pump(tester);
    await _books.load('u1');
    final saved = Completer<bool>();
    await _openForm(tester, save: () => saved.future);
    await tester.tap(find.text('save it'));
    await tester.pump();
    _tapNotice('budget_exceeded');
    await tester.pumpAndSettle();
    await _books.load('u2');
    saved.complete(true);
    await tester.pumpAndSettle();
    expect(find.text('home'), findsOneWidget);
    expect(find.text('the notice'), findsNothing);
  });

  testWidgets('the guide opened from Settings: typed amounts are asked about, and it stays on its page',
      (tester) async {
    await _pump(tester);
    unawaited(navigatorKey.currentState!
        .push<void>(MaterialPageRoute(builder: (_) => const WelcomeGuideScreen(reopened: true))));
    await tester.pumpAndSettle();
    for (var i = 0; i < 2; i++) {
      await tester.tap(find.byKey(WelcomeGuideScreen.nextKey));
      await tester.pumpAndSettle();
    }
    expect(find.text(_en.welcomeAccountsTitle), findsOneWidget);
    await tester.enterText(find.byKey(WelcomeGuideScreen.amountKey('cash')), '5000');
    await tester.pumpAndSettle();
    _tapNotice('budget_exceeded');
    await tester.pumpAndSettle();
    expect(find.text(_en.discardChanges), findsOneWidget);
    await tester.tap(find.text(_en.keepEditing));
    await tester.pumpAndSettle();
    expect(find.text('5000'), findsOneWidget);
    expect(_books.mode, BookMode.family);

    await tester.enterText(find.byKey(WelcomeGuideScreen.amountKey('cash')), '');
    await tester.pumpAndSettle();
    _tapNotice('budget_exceeded');
    await tester.pumpAndSettle();
    expect(find.byType(WelcomeGuideScreen, skipOffstage: false), findsNothing);
    expect(find.text('the notice'), findsOneWidget);
  });

  group('the guide opened from Settings is saving', () {
    late Completer<http.Response> stored;

    Future<void> saveAnAmount(WidgetTester tester) async {
      stored = Completer();
      ApiService.httpClientOverride = MockClient((request) async {
        if (request.url.path != '/api/accounts') return http.Response('{}', 404);
        if (request.method == 'POST') return stored.future;
        return http.Response('{"accounts": [], "last_used": {}, "family_wallet": null}', 200);
      });
      await _pump(tester);
      unawaited(navigatorKey.currentState!
          .push<void>(MaterialPageRoute(builder: (_) => const WelcomeGuideScreen(reopened: true))));
      await tester.pumpAndSettle();
      for (var i = 0; i < 2; i++) {
        await tester.tap(find.byKey(WelcomeGuideScreen.nextKey));
        await tester.pumpAndSettle();
      }
      await tester.enterText(find.byKey(WelcomeGuideScreen.amountKey('cash')), '5000');
      await tester.tap(find.byKey(WelcomeGuideScreen.nextKey));
      await tester.pump(const Duration(milliseconds: 100));
      _tapNotice('budget_exceeded');
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text(_en.discardChanges), findsNothing);
      expect(find.byType(WelcomeGuideScreen), findsOneWidget);
    }

    testWidgets('the notice opens once it is saved, without a question', (tester) async {
      await saveAnAmount(tester);
      stored.complete(http.Response(
          '{"id": "n", "name": "Cash", "kind": "cash", "currency": "mmk", "opening_balance": 5000, "balance": 5000, '
          '"position": 0, "archived": false}',
          200));
      await tester.pumpAndSettle();
      expect(find.text(_en.discardChanges), findsNothing);
      expect(find.byType(WelcomeGuideScreen, skipOffstage: false), findsNothing);
      expect(find.text('the notice'), findsOneWidget);
    });

    testWidgets('a save that failed is shown, and ends the wait', (tester) async {
      await saveAnAmount(tester);
      stored.complete(http.Response('{"detail": "Not now"}', 400));
      await tester.pumpAndSettle();
      expect(find.text(_en.discardChanges), findsNothing);
      expect(find.text('5000'), findsOneWidget);
      expect(_books.mode, BookMode.family);
    });

    testWidgets('a newer notice over it is not closed by the end of the save', (tester) async {
      await saveAnAmount(tester);
      _tapNotice('budget_exceeded', family: true);
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pump(const Duration(milliseconds: 500));
      expect(find.text('the notice'), findsOneWidget);
      stored.complete(http.Response('{"detail": "Not now"}', 400));
      await tester.pumpAndSettle();
      expect(find.text('the notice'), findsOneWidget);
      expect(_books.mode, BookMode.family);
    });
  });

  group("the remembered family book, when the family's answer comes late", () {
    /// The app started in the personal book, with the family still unknown.
    Future<FamilyProvider> start(WidgetTester tester) async {
      SharedPreferences.setMockInitialValues({'access_token': 't', BookModeProvider.prefsKeyFor('u1'): 'family'});
      await _pump(tester, mode: BookMode.personal);
      _family.known = false;
      await _books.load('u1');
      expect(_books.isFamily, isFalse);
      return _family;
    }

    Future<void> answers(WidgetTester tester) async {
      _family.known = true;
      _family.tell();
      await tester.pumpAndSettle();
    }

    testWidgets('nothing is open: it is applied at once', (tester) async {
      await start(tester);
      _family.known = true;
      _family.tell();
      expect(_books.isFamily, isTrue);
    });

    testWidgets('a form with something in it asks; kept, the person stays in this book until the next start',
        (tester) async {
      await start(tester);
      await _openForm(tester);
      await answers(tester);
      expect(find.text(_en.discardChanges), findsOneWidget);
      expect(_books.isFamily, isFalse);
      // Said again meanwhile: one question.
      _family.tell();
      await tester.pumpAndSettle();
      expect(find.text(_en.discardChanges), findsOneWidget);
      await tester.tap(find.text(_en.keepEditing));
      await tester.pumpAndSettle();
      expect(find.text('1500'), findsOneWidget);
      _family.tell();
      await tester.pumpAndSettle();
      expect(find.text(_en.discardChanges), findsNothing);
      expect(_books.isFamily, isFalse);
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString(BookModeProvider.prefsKeyFor('u1')), 'family', reason: 'still remembered');
    });

    testWidgets('discarded: the family book opens', (tester) async {
      await start(tester);
      await _openForm(tester);
      await answers(tester);
      await tester.tap(find.text(_en.discard));
      await tester.pumpAndSettle();
      expect(_form, findsNothing);
      expect(_books.isFamily, isTrue);
    });

    testWidgets('a form that is being saved is waited for: the save belongs to the personal book', (tester) async {
      await start(tester);
      final saved = Completer<bool>();
      await _openForm(tester, save: () => saved.future);
      await tester.tap(find.text('save it'));
      await tester.pump();
      await answers(tester);
      expect(_form, findsOneWidget);
      expect(_books.isFamily, isFalse);
      saved.complete(true);
      await tester.pumpAndSettle();
      expect(_books.isFamily, isTrue);
    });

    testWidgets('signed out meanwhile: nothing is applied', (tester) async {
      await start(tester);
      await _openForm(tester);
      await answers(tester);
      _books.reset();
      await tester.tap(find.text(_en.discard));
      await tester.pumpAndSettle();
      expect(_books.isFamily, isFalse);
    });
  });

  group('the daily reminder', () {
    testWidgets('in a family book that can only be read: a new entry of their own', (tester) async {
      await _pump(tester);
      _family.frozen = true;
      _tapNotice('daily_reminder', id: null);
      await tester.pumpAndSettle();
      expect(find.text('entry form'), findsOneWidget);
      expect(_books.mode, BookMode.personal);
      expect(ApiService.bookMode, BookMode.personal);
    });

    testWidgets('in a family book that can be written: in that one, over what is open', (tester) async {
      await _pump(tester);
      await _openForm(tester);
      _tapNotice('daily_reminder', id: null);
      await tester.pumpAndSettle();
      expect(find.text('entry form'), findsOneWidget);
      expect(_books.mode, BookMode.family);
      expect(_form, findsOneWidget);
    });
  });

  testWidgets('a push that came while the app was open: its tap reaches the form that is open', (tester) async {
    await _pump(tester);
    await _openForm(tester);
    PlatformInfo.isWeb = false;
    const channel = MethodChannel('dexterous.com/flutter/local_notifications');
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(channel, (call) async => true);
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    AndroidFlutterLocalNotificationsPlugin.registerWith();
    // In the order of main(): the second takes the taps over.
    await FCMService().initializeLocalNotificationsForTest();
    await NotificationService().initialize();
    await messenger.handlePlatformMessage(
      channel.name,
      channel.codec.encodeMethodCall(MethodCall('didReceiveNotificationResponse', {
        'notificationId': 1,
        'actionId': null,
        'input': null,
        'payload': pushTapPayload('budget_exceeded', 'b1', null),
        'notificationResponseType': 0,
      })),
      null,
    );
    await tester.pumpAndSettle();
    expect(find.text(_en.discardChanges), findsOneWidget);
    await tester.tap(find.text(_en.discard));
    await tester.pumpAndSettle();
    expect(find.text('the notice'), findsOneWidget);
  });
}
