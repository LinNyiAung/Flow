import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/budget.dart';
import 'package:frontend/models/chat.dart';
import 'package:frontend/models/goal.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/home/home_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/date_parsing.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:lottie/lottie.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _NoTransactions extends TransactionProvider {
  @override
  List<Transaction> get transactions => const [];
  @override
  List<Transaction> get weekOutflows => const [];
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchTransactions({int? limit, int? skip, TransactionType? type, DateTime? startDate, DateTime? endDate, Currency? currency}) async {}
  @override
  Future<void> fetchWeekSpending({DateTime? today}) async {}
  @override
  Future<void> fetchBalance({Currency? currency}) async {}
}

class _NoBudgets extends BudgetProvider {
  @override
  List<Budget> get budgets => const [];
  @override
  List<Budget> get activeBudgets => const [];
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchBudgets({bool activeOnly = false, BudgetPeriod? period, Currency? currency}) async {}
  @override
  Future<void> fetchMultiCurrencySummary() async {}
}

class _NoGoals extends GoalProvider {
  @override
  List<Goal> get goals => const [];
  @override
  List<Goal> get activeGoals => const [];
  @override
  bool get isLoading => false;
  @override
  Future<void> fetchGoals({GoalStatus? statusFilter, Currency? currency}) async {}
  @override
  Future<void> fetchSummary({Currency? currency}) async {}
  @override
  Future<void> fetchMultiCurrencySummary() async {}
}

class _NoChat extends ChatProvider {
  @override
  Future<void> loadChatHistory() async {}
}

/// Nothing was asked yet, and the server said so.
class _NewChat extends _NoChat {
  List<ChatMessage> asked = const [];
  bool known = true;

  @override
  List<ChatMessage> get messages => asked;
  @override
  bool get isKnownEmpty => known && asked.isEmpty;

  void change({List<ChatMessage>? asked, bool? known}) {
    this.asked = asked ?? this.asked;
    this.known = known ?? this.known;
    notifyListeners();
  }
}

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

Finder _pose(MascotPose pose) =>
    find.byWidgetPredicate((w) => w is Mascot && w.pose == pose, description: 'Mascot(${pose.name})');

Widget _app(Widget home, {String lang = 'en', bool dark = false, bool off = false}) => MaterialApp(
      locale: Locale(lang),
      theme: ThemeData(brightness: dark ? Brightness.dark : Brightness.light),
      builder: (context, page) => MediaQuery(
        data: MediaQuery.of(context).copyWith(disableAnimations: off),
        child: page!,
      ),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      home: home,
    );

Future<void> _pumpHome(
  WidgetTester tester, {
  String lang = 'en',
  double width = 390,
  double height = 2600,
  double text = 1,
  bool dark = false,
  bool off = false,
  ChatProvider? chat,
}) async {
  tester.view.physicalSize = Size(width * 3, height * 3);
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
      ChangeNotifierProvider<TransactionProvider>(create: (_) => _NoTransactions()),
      ChangeNotifierProvider<BudgetProvider>(create: (_) => _NoBudgets()),
      ChangeNotifierProvider<GoalProvider>(create: (_) => _NoGoals()),
      ChangeNotifierProvider<ChatProvider>(create: (_) => chat ?? _NoChat()),
      ChangeNotifierProvider<InsightProvider>(create: (_) => InsightProvider()),
      ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
      ChangeNotifierProvider<PlanProvider>(create: (_) => PlanProvider()),
    ],
    child: _app(const HomeScreen(), lang: lang, dark: dark, off: off),
  ));
  await tester.pumpAndSettle();
}

/// The chat card.
final _card = find.ancestor(
  of: find.byWidgetPredicate((w) => w is Text && (w.data == _en.askAi || w.data == _my.askAi)),
  matching: find.byType(GestureDetector),
).first;

Finder _inCard(Finder finder) => find.descendant(of: _card, matching: finder);

final _waving = find.byWidgetPredicate((w) => w is Mascot && w.motion == MascotMotion.wave, description: 'he waves');

final _en = AppLocalizations(const Locale('en'));
final _my = AppLocalizations(const Locale('my'));

Future<String?> _wavedOn() async => (await SharedPreferences.getInstance()).getString('mascot_waved_on');

/// Shows no page before the next one: its providers and state are new.
Future<void> _leave(WidgetTester tester) => tester.pumpWidget(const SizedBox());

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));
  final en = AppLocalizations(const Locale('en'));

  testWidgets('chat card: his face and "Ask Ko Toe Pwar", not the old icon', (tester) async {
    await _pumpHome(tester);
    final card = find.ancestor(of: find.text(en.askAboutYourFinances), matching: find.byType(GestureDetector)).first;
    expect(find.descendant(of: card, matching: _pose(MascotPose.face)), findsOneWidget);
    expect(find.descendant(of: card, matching: find.text('Ask Ko Toe Pwar')), findsOneWidget);
    expect(find.descendant(of: card, matching: find.byIcon(Icons.forum_rounded)), findsNothing);
  });

  testWidgets('the history is known to be empty: he greets in person and waves, once a day', (tester) async {
    await _pumpHome(tester, chat: _NewChat());
    expect(_inCard(_pose(MascotPose.aibuddyHappy)), findsOneWidget);
    expect(_inCard(_pose(MascotPose.face)), findsNothing);
    expect(tester.getSize(_inCard(_pose(MascotPose.aibuddyHappy))).height, 120);
    expect(_waving, findsOneWidget);
    expect(tester.widget<Mascot>(_waving).loop, isFalse);
    for (final text in [en.askAi, en.helloAi, en.askAboutYourFinances]) {
      expect(_inCard(find.text(text)), findsOneWidget);
      expect(tester.getTopRight(find.text(text)).dx, lessThan(tester.getTopLeft(_waving).dx), reason: 'he is at the right');
    }
    expect(await _wavedOn(), toCalendarDateString(DateTime.now()));

    // Home opened again the same day.
    await _leave(tester);
    await _pumpHome(tester, chat: _NewChat());
    expect(_waving, findsNothing);
    expect(_inCard(_pose(MascotPose.aibuddyHappy)), findsOneWidget);

    // The next day (his last wave was the day before).
    await _leave(tester);
    SharedPreferences.setMockInitialValues({'mascot_waved_on': '2020-01-01'});
    await _pumpHome(tester, chat: _NewChat());
    expect(_waving, findsOneWidget);
  });

  testWidgets('a rebuild, or coming back from another page, does not make him wave again', (tester) async {
    final chat = _NewChat();
    await _pumpHome(tester, chat: chat);
    double at() => tester.widget<Lottie>(find.descendant(of: _waving, matching: find.byType(Lottie))).controller!.value;
    expect(at(), MascotMotion.wave.restAt);

    chat.change();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(at(), MascotMotion.wave.restAt);
    expect(tester.hasRunningAnimations, isFalse);

    final navigator = tester.state<NavigatorState>(find.byType(Navigator).first);
    navigator.push(MaterialPageRoute<void>(builder: (_) => const Scaffold()));
    await tester.pumpAndSettle();
    navigator.pop();
    await tester.pump();
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 100));
      expect(at(), MascotMotion.wave.restAt);
    }
  });

  testWidgets('on a phone he waits with his wave until the card is scrolled to', (tester) async {
    await _pumpHome(tester, width: 360, height: 640, chat: _NewChat());
    expect(_waving, findsNothing);
    expect(await _wavedOn(), isNull);
    final page = tester.state<ScrollableState>(find.byType(Scrollable).first).position;
    page.jumpTo(page.maxScrollExtent);
    await tester.pumpAndSettle();
    expect(_waving, findsOneWidget);
    expect(await _wavedOn(), isNotNull);
  });

  testWidgets('behind another page he does not wave; he does once Home is shown', (tester) async {
    final chat = _NewChat()..known = false;
    await _pumpHome(tester, chat: chat);
    final navigator = tester.state<NavigatorState>(find.byType(Navigator).first);
    navigator.push(MaterialPageRoute<void>(builder: (_) => const Scaffold()));
    await tester.pumpAndSettle();
    chat.change(known: true);
    await tester.pumpAndSettle();
    expect(await _wavedOn(), isNull);
    navigator.pop();
    await tester.pumpAndSettle();
    expect(_waving, findsOneWidget);
  });

  testWidgets('animations off: he stands there, and his wave of the day is kept', (tester) async {
    await _pumpHome(tester, chat: _NewChat(), off: true);
    expect(_inCard(_pose(MascotPose.aibuddyHappy)), findsOneWidget);
    expect(_waving, findsNothing);
    expect(await _wavedOn(), isNull);
  });

  testWidgets('"Continue chatting" keeps his small face; once the chat is cleared he greets', (tester) async {
    final chat = _NewChat()
      ..asked = [ChatMessage(role: MessageRole.user, content: 'food?', timestamp: DateTime(2026, 12, 30))];
    await _pumpHome(tester, chat: chat);
    expect(_inCard(find.text(en.continueChatting)), findsOneWidget);
    expect(_inCard(_pose(MascotPose.face)), findsOneWidget);
    expect(_inCard(_pose(MascotPose.aibuddyHappy)), findsNothing);
    expect(await _wavedOn(), isNull);
    chat.change(asked: const []);
    await tester.pumpAndSettle();
    expect(_inCard(_pose(MascotPose.aibuddyHappy)), findsOneWidget);
  });

  for (final lang in ['en', 'my']) {
    for (final dark in [false, true]) {
      testWidgets('$lang, 360 x 640, text 1.3, ${dark ? 'dark' : 'light'}: the greeting fits, uncut', (tester) async {
        await _pumpHome(tester, lang: lang, width: 360, height: 640, text: 1.3, dark: dark, chat: _NewChat());
        final page = tester.state<ScrollableState>(find.byType(Scrollable).first).position;
        page.jumpTo(page.maxScrollExtent);
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(tester.widget<Text>(_inCard(find.text((lang == 'en' ? _en : _my).askAboutYourFinances))).maxLines, isNull);
        expect(tester.getRect(_card).right, lessThanOrEqualTo(360));
      });
    }
  }

  testWidgets('empty Recent: quickadd_joy above the existing texts', (tester) async {
    await _pumpHome(tester);
    expect(_pose(MascotPose.quickaddJoy), findsOneWidget);
    expect(tester.getSize(_pose(MascotPose.quickaddJoy)).height, inInclusiveRange(110, 140));
    expect(find.text(en.noTransactions), findsOneWidget);
    expect(find.text(en.tapToAddFirst), findsOneWidget);
    expect(tester.getBottomLeft(_pose(MascotPose.quickaddJoy)).dy,
        lessThanOrEqualTo(tester.getTopLeft(find.text(en.noTransactions)).dy));
    expect(find.byIcon(Icons.receipt_long_rounded), findsNothing);
  });

  for (final lang in ['en', 'my']) {
    testWidgets('$lang 360: empty dashboard has no overflow', (tester) async {
      await _pumpHome(tester, lang: lang, width: 360);
      expect(tester.takeException(), isNull);
      expect(_pose(MascotPose.quickaddJoy), findsOneWidget);
    });
  }
}
