import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show FontLoader, rootBundle;
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/chat.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/ai/ai_chat_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:lottie/lottie.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// No history on the server: the chat opens on its welcome.
class _EmptyChat extends ChatProvider {
  @override
  Future<void> loadChatHistory() async {}
}

/// The history is still on its way.
class _OpeningChat extends _EmptyChat {
  @override
  bool get isLoading => true;
}

Finder _pose(MascotPose pose) =>
    find.byWidgetPredicate((w) => w is Mascot && w.pose == pose, description: 'Mascot(${pose.name})');

Finder _motion(MascotMotion motion) =>
    find.byWidgetPredicate((w) => w is Mascot && w.motion == motion, description: 'Mascot(${motion.name})');

Finder get _moving => find.byWidgetPredicate((w) => w is Mascot && w.motion != null, description: 'a moving Mascot');

final _thinking = find.byKey(const Key('chat-busy-dots'));

double _opacity(WidgetTester tester, Finder inside) =>
    tester.widget<Opacity>(find.descendant(of: inside, matching: find.byType(Opacity)).first).opacity;

Future<void> _open(
  WidgetTester tester,
  ChatProvider chat, {
  String lang = 'en',
  double width = 390,
  double height = 800,
  double text = 1,
  bool dark = false,
  bool off = false,
  String? font,
}) async {
  tester.view.physicalSize = Size(width * 3, height * 3);
  tester.view.devicePixelRatio = 3;
  tester.platformDispatcher.textScaleFactorTestValue = text;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MultiProvider(
      providers: [
        ChangeNotifierProvider<ChatProvider>.value(value: chat),
        ChangeNotifierProvider(create: (_) => PlanProvider(loader: () async => PlanStatus(plan: Plan.free))),
      ],
      child: MaterialApp(
        locale: Locale(lang),
        theme: ThemeData(brightness: dark ? Brightness.dark : Brightness.light, fontFamily: font),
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
        home: AiChatScreen(),
      ),
    ),
  );
  await tester.pump(const Duration(milliseconds: 100));
}

/// A chat with one question answered.
Future<ChatProvider> _answered(WidgetTester tester) async {
  final chat = ChatProvider(
    streamer: ({required message, chatHistory, responseStyle, mode = ChatMode.standard, onMeta, onLookingUp}) =>
        Stream<String>.fromIterable(['You spent **Ks412,000** on food.']),
  );
  await chat.sendMessage('How much did I spend on food?');
  await tester.pump(const Duration(milliseconds: 50));
  return chat;
}

const _question = 'How much did I spend on food?';

/// A chat that was just asked [_question]; [answer] brings the reply.
Future<ChatProvider> _asked(WidgetTester tester, StreamController<String> answer) async {
  final chat = ChatProvider(
    streamer: ({required message, chatHistory, responseStyle, mode = ChatMode.standard, onMeta, onLookingUp}) => answer.stream,
  );
  await chat.sendMessage(_question);
  await tester.pump(const Duration(milliseconds: 20));
  return chat;
}

void main() {
  setUpAll(() async {
    // The test font's letters are square: too wide to tell what is in sight.
    await (FontLoader('NotoSansMyanmar')..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Regular.ttf'))).load();
  });
  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));
  final en = AppLocalizations(const Locale('en'));
  final my = AppLocalizations(const Locale('my'));

  testWidgets('top bar: his face, "Ko Toe Pwar" and "Your AI money helper"', (tester) async {
    await _open(tester, _EmptyChat());
    final bar = find.byType(AppBar);
    expect(find.descendant(of: bar, matching: _pose(MascotPose.face)), findsOneWidget);
    expect(find.descendant(of: bar, matching: find.text('Ko Toe Pwar')), findsOneWidget);
    expect(find.descendant(of: bar, matching: find.text(en.aiMoneyHelper)), findsOneWidget);
    expect(find.descendant(of: bar, matching: find.byIcon(Icons.forum_rounded)), findsNothing);
  });

  testWidgets('welcome: he waves with the greeting before the first message', (tester) async {
    await _open(tester, _EmptyChat());
    expect(_pose(MascotPose.aibuddyHappy), findsOneWidget);
    expect(find.text(en.helloAi), findsOneWidget);
    expect(find.text(en.aiChatDes), findsOneWidget);
    final pose = tester.getSize(_pose(MascotPose.aibuddyHappy));
    expect(pose.height, 180);
    expect(_motion(MascotMotion.mingalaba), findsOneWidget);
    // His welcome is above the greeting.
    expect(tester.getBottomLeft(_pose(MascotPose.aibuddyHappy)).dy,
        lessThanOrEqualTo(tester.getTopLeft(find.text(en.helloAi)).dy));
  });

  testWidgets('his face is next to his replies only', (tester) async {
    final chat = await _answered(tester);
    await _open(tester, chat);
    final list = find.byType(ListView);
    final faces = find.descendant(of: list, matching: _pose(MascotPose.face));
    expect(faces, findsOneWidget); // one assistant reply, one user message
    final size = tester.getSize(faces);
    expect(size.width, inInclusiveRange(24, 28));
    // Beside the reply, to its left.
    final reply = find.textContaining('on food.');
    expect(tester.getTopRight(faces).dx, lessThanOrEqualTo(tester.getTopLeft(reply).dx));
    // Each message's bubble row (the outermost Row of its list item, the
    // one the face would go in): his reply's holds his face, the user's none.
    Finder bubbleRow(Finder text) =>
        find.ancestor(of: text, matching: find.descendant(of: list, matching: find.byType(Row))).last;
    final replyRow = bubbleRow(reply);
    final userRow = bubbleRow(find.text('How much did I spend on food?'));
    expect(tester.widget<Row>(replyRow).mainAxisAlignment, MainAxisAlignment.start);
    expect(tester.widget<Row>(userRow).mainAxisAlignment, MainAxisAlignment.end);
    expect(find.descendant(of: replyRow, matching: find.byType(Mascot)), findsOneWidget);
    expect(find.descendant(of: userRow, matching: find.byType(Mascot)), findsNothing);
  });

  testWidgets('faces across the list: one per reply, none per user message', (tester) async {
    final chat = await _answered(tester);
    await chat.sendMessage('And on transport?');
    await tester.pump(const Duration(milliseconds: 50));
    await _open(tester, chat);
    final list = find.byType(ListView);
    expect(chat.messages.where((m) => m.role == MessageRole.user).length, 2);
    expect(chat.messages.where((m) => m.role == MessageRole.assistant).length, 2);
    expect(find.descendant(of: list, matching: find.byType(Mascot)), findsNWidgets(2));
    expect(find.descendant(of: list, matching: _pose(MascotPose.face)), findsNWidgets(2));
  });

  testWidgets('welcome: he greets once and then stands still; the keyboard makes him smaller, not greet again',
      (tester) async {
    await _open(tester, _EmptyChat());
    await tester.pumpAndSettle();
    expect(tester.widget<Mascot>(_motion(MascotMotion.mingalaba)).loop, isFalse);
    tester.view.viewInsets = const FakeViewPadding(bottom: 300 * 3);
    await tester.pump();
    expect(tester.getSize(_motion(MascotMotion.mingalaba)).height, lessThan(180));
    await tester.pump();
    expect(tester.hasRunningAnimations, isFalse);
  });

  testWidgets('thinking: he is there after a moment, with his words, no face and no time', (tester) async {
    final answer = StreamController<String>();
    await _open(tester, await _asked(tester, answer));
    expect(_opacity(tester, _thinking), 0);
    await tester.pump(const Duration(milliseconds: 500));
    expect(_opacity(tester, _thinking), 1);
    expect(find.descendant(of: _thinking, matching: _motion(MascotMotion.thinking)), findsOneWidget);
    expect(find.descendant(of: _thinking, matching: find.text(en.mascotChecking)), findsOneWidget);
    expect(tester.getSize(_motion(MascotMotion.thinking)).height, 100);
    expect(_moving, findsOneWidget);
    final list = find.byType(ListView);
    expect(find.descendant(of: list, matching: _pose(MascotPose.face)), findsNothing);
    // Only the question has its time.
    expect(find.descendant(of: list, matching: find.textContaining(RegExp(r'^\d\d:\d\d$'))), findsOneWidget);
    // He goes on for as long as it takes.
    await tester.pump(const Duration(seconds: 40));
    expect(tester.hasRunningAnimations, isTrue);
    expect(tester.takeException(), isNull);
    await answer.close();
  });

  testWidgets('an answer that comes at once: he was never seen', (tester) async {
    final answer = StreamController<String>();
    await _open(tester, await _asked(tester, answer));
    await tester.pump(const Duration(milliseconds: 150));
    expect(_opacity(tester, _thinking), 0);
    answer.add('Ks412,000.');
    await tester.pump(const Duration(milliseconds: 20));
    await tester.pump();
    expect(_thinking, findsNothing);
    expect(find.textContaining('Ks412,000.'), findsOneWidget);
    await answer.close();
  });

  testWidgets('answering: his face nods; when he is done it is still and the bubble has not moved', (tester) async {
    final answer = StreamController<String>();
    await _open(tester, await _asked(tester, answer));
    await tester.pump(const Duration(milliseconds: 500));
    answer.add('Ks412,000 on food.');
    await tester.pump(const Duration(milliseconds: 20));
    await tester.pump(const Duration(milliseconds: 100));
    expect(_thinking, findsNothing);
    expect(_moving, findsOneWidget);
    expect(tester.getSize(_motion(MascotMotion.nod)), const Size(36, 36));
    final reply = find.textContaining('on food.');
    final before = tester.getTopLeft(reply);

    await answer.close();
    await tester.pump(const Duration(milliseconds: 100));
    expect(_moving, findsNothing);
    expect(tester.getTopLeft(reply), before);
    final face = find.descendant(of: find.byType(ListView), matching: _pose(MascotPose.face));
    expect(tester.getSize(face), const Size(26, 26));
    await tester.pumpAndSettle(); // nothing goes on
  });

  testWidgets('stopping the answer while he thinks, and leaving while he thinks', (tester) async {
    final chat = await _asked(tester, StreamController<String>());
    await _open(tester, chat);
    await tester.pump(const Duration(milliseconds: 500));
    await tester.tap(find.byIcon(Icons.stop_circle_rounded));
    await tester.pump(const Duration(milliseconds: 100));
    expect(_thinking, findsNothing);
    expect(_moving, findsNothing);

    unawaited(chat.sendMessage('And now?'));
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pumpWidget(const SizedBox());
    expect(tester.takeException(), isNull);
    expect(tester.hasRunningAnimations, isFalse);
  });

  testWidgets('opening: he looks for the conversation, no spinner', (tester) async {
    await _open(tester, _OpeningChat());
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.byType(CircularProgressIndicator), findsNothing);
    expect(_moving, findsOneWidget);
    expect(_motion(MascotMotion.search), findsOneWidget);
    expect(tester.getSize(_motion(MascotMotion.search)).height, 260);
    expect(find.text(en.mascotFindingChat), findsOneWidget);
    expect(tester.getCenter(_motion(MascotMotion.search)).dx, closeTo(195, 1));
  });

  for (final dark in [false, true]) {
    testWidgets('reply bubbles have the colour of his speech bubble (${dark ? 'dark' : 'light'})', (tester) async {
      await _open(tester, await _answered(tester), dark: dark);
      final bubble = tester.widget<Container>(
          find.ancestor(of: find.textContaining('on food.'), matching: find.byType(Container)).first);
      expect((bubble.decoration! as BoxDecoration).color, dark ? AppTheme.darkDivider : AppTheme.track);
    });
  }

  testWidgets('animations off: he stands still and every state reads the same', (tester) async {
    await _open(tester, _EmptyChat(), off: true);
    await tester.pumpAndSettle();
    expect(find.text(en.helloAi), findsOneWidget);
    expect(find.byType(Lottie), findsOneWidget);

    await _open(tester, _OpeningChat(), off: true);
    await tester.pumpAndSettle();
    expect(find.text(en.mascotFindingChat), findsOneWidget);

    final answer = StreamController<String>();
    await _open(tester, await _asked(tester, answer), off: true);
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text(en.mascotChecking), findsOneWidget);
    answer.add('Ks412,000 on food.');
    await tester.pump(const Duration(milliseconds: 20));
    await tester.pump();
    expect(find.textContaining('on food.'), findsOneWidget);
    await answer.close();
    expect(tester.takeException(), isNull);
  });

  for (final lang in ['en', 'my']) {
    for (final dark in [false, true]) {
      testWidgets('$lang, 360 x 640, text 1.3, ${dark ? 'dark' : 'light'}: everything fits', (tester) async {
        final l = lang == 'en' ? en : my;
        Future<void> open(ChatProvider chat) =>
            _open(tester, chat, lang: lang, width: 360, height: 640, text: 1.3, dark: dark);
        await open(_EmptyChat());
        expect(tester.takeException(), isNull);
        await tester.ensureVisible(find.text(l.suggestionMoneySavingTips));

        await open(_OpeningChat());
        await tester.pump(const Duration(milliseconds: 500));
        expect(tester.takeException(), isNull);
        final title = tester.getRect(find.text(l.mascotFindingChat));
        expect(title.bottom, lessThanOrEqualTo(640));

        final answer = StreamController<String>();
        await open(await _asked(tester, answer));
        await tester.pump(const Duration(milliseconds: 500));
        expect(tester.takeException(), isNull);
        answer.add('Ks412,000 on food.');
        await tester.pump(const Duration(milliseconds: 20));
        await tester.pump();
        expect(tester.takeException(), isNull);
        await answer.close();
      });
    }

    for (final text in [1.0, 1.3]) {
      testWidgets('$lang, 360 x 640, text $text, keyboard open while he thinks: the question and his words are in sight',
          (tester) async {
        final answer = StreamController<String>();
        final chat = await _asked(tester, answer);
        tester.view.viewInsets = const FakeViewPadding(bottom: 260 * 3);
        await _open(tester, chat, lang: lang, width: 360, height: 640, text: text, font: 'NotoSansMyanmar');
        await tester.pump(const Duration(milliseconds: 500));
        expect(tester.takeException(), isNull);
        final list = tester.getRect(find.byType(ListView));
        for (final words in [_question, (lang == 'en' ? en : my).mascotChecking]) {
          final at = tester.getRect(find.text(words));
          // With large text two lines of each are higher than what the keyboard
          // leaves: then the end of the question is there.
          final top = words == _question && text > 1 ? at.bottom : at.top;
          expect(top, greaterThanOrEqualTo(list.top - 1), reason: words);
          expect(at.bottom, lessThanOrEqualTo(list.bottom + 1), reason: words);
        }
        await answer.close();
      });
    }
  }

  for (final lang in ['en', 'my']) {
    testWidgets('$lang at 360 px: welcome and a reply fit without overflow', (tester) async {
      await _open(tester, _EmptyChat(), lang: lang, width: 360);
      expect(tester.takeException(), isNull);
      expect(find.text((lang == 'en' ? en : my).aiMoneyHelper), findsOneWidget);

      final chat = await _answered(tester);
      await _open(tester, chat, lang: lang, width: 360);
      expect(tester.takeException(), isNull);
    });
  }
}
