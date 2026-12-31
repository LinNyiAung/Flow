import 'dart:async';
import 'dart:convert';

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/chat.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/ai/ai_chat_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Where the chat stands when it opens, and what moves it afterwards.

/// [count] messages; every third answer is far higher than the others.
List<Map<String, dynamic>> _history(int count) => [
      for (var i = 0; i < count; i++)
        {
          'role': i.isEven ? 'user' : 'assistant',
          'content': i % 6 == 5
              ? 'Answer $i\n${[for (var n = 0; n < 40; n++) '- line $n of a long answer'].join('\n')}'
              : i.isEven
                  ? 'Question $i'
                  : 'Answer $i',
          'timestamp': '2026-12-20T10:00:00Z',
        },
    ];

ScrollPosition _position(WidgetTester tester) => tester
    .state<ScrollableState>(find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)).first)
    .position;

void _atEnd(WidgetTester tester) =>
    expect(_position(tester).pixels, moreOrLessEquals(_position(tester).maxScrollExtent, epsilon: 1));

/// [text] is drawn between the top and the bottom of the list, or its end is
/// when it is higher than the list.
void _inSight(WidgetTester tester, String text) {
  final list = tester.getRect(find.byType(ListView));
  final at = tester.getRect(find.text(text, findRichText: true).first);
  if (at.height < list.height) expect(at.top, greaterThanOrEqualTo(list.top - 1), reason: text);
  expect(at.bottom, lessThanOrEqualTo(list.bottom + 1), reason: text);
}

void main() {
  late List<Map<String, dynamic>> saved;
  late Completer<void> gate;

  setUp(() {
    SharedPreferences.setMockInitialValues({'access_token': 'tok'});
    saved = _history(50);
    gate = Completer<void>()..complete();
    ApiService.httpClientOverride = MockClient((request) async {
      await gate.future;
      final body = request.url.path.contains('history') ? saved : <String, dynamic>{};
      return http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json; charset=utf-8'});
    });
  });
  tearDown(() => ApiService.httpClientOverride = null);

  Future<void> open(WidgetTester tester, ChatProvider chat, {Size phone = const Size(360, 640), double scale = 1}) async {
    tester.view.physicalSize = phone * 3;
    tester.view.devicePixelRatio = 3;
    addTearDown(tester.view.reset);
    tester.platformDispatcher.textScaleFactorTestValue = scale;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await tester.pumpWidget(MultiProvider(
      providers: [
        ChangeNotifierProvider<ChatProvider>.value(value: chat),
        ChangeNotifierProvider(create: (_) => PlanProvider(loader: () async => PlanStatus(plan: Plan.free))),
      ],
      child: MaterialApp(
        localizationsDelegates: const [
          AppLocalizations.delegate,
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        supportedLocales: const [Locale('en'), Locale('my')],
        home: AiChatScreen(),
      ),
    ));
  }

  /// Pumps frame by frame until the list is there: its first frame.
  Future<void> firstFrame(WidgetTester tester) async {
    for (var i = 0; i < 50 && find.byType(ListView).evaluate().isEmpty; i++) {
      await tester.pump(const Duration(milliseconds: 1));
    }
  }

  ChatProvider provider([Stream<String> Function()? answer]) => ChatProvider(
        streamer: ({required message, chatHistory, responseStyle, mode = ChatMode.standard, onMeta, onLookingUp}) =>
            answer?.call() ?? const Stream<String>.empty(),
      );

  Future<ChatProvider> loaded(WidgetTester tester, [Stream<String> Function()? answer]) async {
    final chat = provider(answer);
    await tester.runAsync(chat.loadChatHistory);
    expect(chat.messages, hasLength(saved.length));
    return chat;
  }

  for (final scale in [1.0, 2.0]) {
    for (final last in [49, 47]) {
      testWidgets('a loaded chat shows its newest message in the first frame (x$scale, message $last)', (tester) async {
        saved = _history(last + 1);
        final chat = await loaded(tester);
        await open(tester, chat, phone: const Size(320, 568), scale: scale);
        await firstFrame(tester);
        _atEnd(tester);
        // A long last answer shows its end.
        _inSight(tester, last == 47 ? 'line 39 of a long answer' : 'Answer 49');
        await tester.pump(const Duration(milliseconds: 100));
        _atEnd(tester);
        expect(tester.takeException(), isNull);
      });
    }
  }

  testWidgets('a history that arrives a moment later: the same, from its first frame', (tester) async {
    gate = Completer<void>();
    await open(tester, provider());
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byType(ListView), findsNothing);
    gate.complete();
    await firstFrame(tester);
    _atEnd(tester);
    _inSight(tester, 'Answer 49');
    await tester.pump(const Duration(milliseconds: 500));
    _atEnd(tester);
  });

  testWidgets('a short chat starts at the top', (tester) async {
    saved = _history(2);
    await open(tester, await loaded(tester));
    await firstFrame(tester);
    expect(_position(tester).pixels, 0);
    final list = tester.getRect(find.byType(ListView));
    expect(tester.getRect(find.text('Question 0')).top - list.top, lessThan(40));
  });

  testWidgets('the oldest message can still be reached', (tester) async {
    await open(tester, await loaded(tester));
    await firstFrame(tester);
    await tester.dragUntilVisible(find.text('Question 0'), find.byType(ListView), const Offset(0, 400), maxIteration: 100);
    await tester.pump(const Duration(milliseconds: 500));
    _inSight(tester, 'Question 0');
  });

  testWidgets('the keyboard opening leaves the newest message in sight', (tester) async {
    await open(tester, await loaded(tester));
    await firstFrame(tester);
    tester.view.viewInsets = const FakeViewPadding(bottom: 250 * 3);
    await tester.pump(const Duration(milliseconds: 300));
    _atEnd(tester);
    _inSight(tester, 'Answer 49');
    tester.view.viewInsets = FakeViewPadding.zero;
    await tester.pump(const Duration(milliseconds: 300));
    _atEnd(tester);
  });

  testWidgets('the keyboard opening does not move someone who reads further up', (tester) async {
    await open(tester, await loaded(tester));
    await firstFrame(tester);
    await tester.drag(find.byType(ListView), const Offset(0, 600));
    await tester.pump(const Duration(milliseconds: 500));
    final before = _position(tester).pixels;
    expect(before, lessThan(_position(tester).maxScrollExtent - 300));
    tester.view.viewInsets = const FakeViewPadding(bottom: 250 * 3);
    await tester.pump(const Duration(milliseconds: 300));
    expect(_position(tester).pixels, before);
  });

  testWidgets('sending goes to the end and the answer is followed there', (tester) async {
    final answer = StreamController<String>();
    await open(tester, await loaded(tester, () => answer.stream));
    await firstFrame(tester);
    await tester.enterText(find.byType(TextField), 'And now?');
    await tester.tap(find.byIcon(Icons.send_rounded));
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    _inSight(tester, 'And now?');
    _atEnd(tester);
    for (var i = 0; i < 30; i++) {
      answer.add('- piece $i\n');
      await tester.pump(const Duration(milliseconds: 20));
      await tester.pump(const Duration(milliseconds: 20)); // the glide starts
      await tester.pump(const Duration(milliseconds: 150));
    }
    _atEnd(tester);
    _inSight(tester, 'piece 29');
    await answer.close();
    await tester.pump(const Duration(milliseconds: 100));
  });

  testWidgets('an answer never pulls down someone who scrolled up', (tester) async {
    final answer = StreamController<String>();
    final chat = await loaded(tester, () => answer.stream);
    // The screen is opened while the answer is being written.
    unawaited(chat.sendMessage('And now?'));
    await tester.pump(const Duration(milliseconds: 20));
    answer.add('First words.\n');
    await open(tester, chat);
    await firstFrame(tester);
    await tester.pump(const Duration(milliseconds: 50));
    _atEnd(tester);
    // Even at the end it is followed only until they scroll.
    answer.add('More words.\n');
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump(const Duration(milliseconds: 200));
    _atEnd(tester);

    await tester.drag(find.byType(ListView), const Offset(0, 400));
    await tester.pump(const Duration(milliseconds: 500));
    final before = _position(tester).pixels;
    for (var i = 0; i < 20; i++) {
      answer.add('- piece $i\n');
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(_position(tester).pixels, before);
    await answer.close();
    await tester.pump(const Duration(milliseconds: 100));
    expect(_position(tester).pixels, before);
  });

  /// Ten lines at once, a new one in every frame: a very fast answer.
  String piece(int i) => [for (var n = 0; n < 10; n++) '- piece $i line $n\n'].join();

  testWidgets('big pieces in quick succession keep the end in sight', (tester) async {
    final answer = StreamController<String>();
    await open(tester, await loaded(tester, () => answer.stream));
    await firstFrame(tester);
    await tester.enterText(find.byType(TextField), 'And now?');
    await tester.tap(find.byIcon(Icons.send_rounded));
    // The answer already runs while the list glides to the question.
    for (var i = 0; i < 40; i++) {
      answer.add(piece(i));
      await tester.pump(const Duration(milliseconds: 16));
      if (i >= 25) {
        _atEnd(tester);
        _inSight(tester, 'piece $i line 9');
      }
    }
    await answer.close();
    await tester.pump(const Duration(milliseconds: 16));
    _atEnd(tester);
  });

  testWidgets('scrolling up stops the following at once, back at the end it goes on', (tester) async {
    final answer = StreamController<String>();
    await open(tester, await loaded(tester, () => answer.stream));
    await firstFrame(tester);
    await tester.enterText(find.byType(TextField), 'And now?');
    await tester.tap(find.byIcon(Icons.send_rounded));
    var i = 0;
    Future<void> more(int count) async {
      for (var n = 0; n < count; n++) {
        answer.add(piece(i++));
        await tester.pump(const Duration(milliseconds: 16));
      }
    }

    await more(30);
    _atEnd(tester);

    // A finger that moves the list up only a little, while the pieces come.
    final finger = await tester.startGesture(tester.getCenter(find.byType(ListView)));
    await finger.moveBy(const Offset(0, 30));
    await finger.moveBy(const Offset(0, 20));
    await tester.pump(const Duration(milliseconds: 16));
    final stopped = _position(tester).pixels;
    await more(10);
    expect(_position(tester).pixels, stopped);
    await finger.up();
    await more(10);
    expect(_position(tester).pixels, stopped);

    // A small move down that doesn't reach the end changes nothing.
    await tester.drag(find.byType(ListView), const Offset(0, -60));
    final further = _position(tester).pixels;
    expect(further, greaterThan(stopped));
    await more(5);
    expect(_position(tester).pixels, further);

    // Down to the end: it is followed again.
    for (var n = 0; n < 40 && _position(tester).extentAfter > 1; n++) {
      await tester.drag(find.byType(ListView), const Offset(0, -500));
      await tester.pump(const Duration(milliseconds: 16));
    }
    for (var n = 0; n < 10; n++) {
      await more(1);
      _atEnd(tester);
    }
    await answer.close();
    await tester.pump(const Duration(milliseconds: 100));
  });

  testWidgets('a very slow finger scrolls up too while an answer comes', (tester) async {
    final answer = StreamController<String>();
    await open(tester, await loaded(tester, () => answer.stream));
    await firstFrame(tester);
    await tester.enterText(find.byType(TextField), 'And now?');
    await tester.tap(find.byIcon(Icons.send_rounded));
    for (var i = 0; i < 30; i++) {
      answer.add(piece(i));
      await tester.pump(const Duration(milliseconds: 16));
    }
    _atEnd(tester);
    // Down first, so that it is a drag already; then up by less than a pixel a frame.
    final finger = await tester.startGesture(tester.getCenter(find.byType(ListView)));
    await finger.moveBy(const Offset(0, -30));
    await tester.pump(const Duration(milliseconds: 16));
    final from = _position(tester).pixels;
    for (var i = 30; i < 50; i++) {
      await finger.moveBy(const Offset(0, 0.5));
      answer.add(piece(i));
      await tester.pump(const Duration(milliseconds: 16));
    }
    expect(_position(tester).pixels, lessThan(from));
    await finger.up();
    await answer.close();
    await tester.pump(const Duration(milliseconds: 100));
  });

  testWidgets('scrolling up during the glide to a question just sent stops it too', (tester) async {
    final answer = StreamController<String>();
    await open(tester, await loaded(tester, () => answer.stream));
    await firstFrame(tester);
    await tester.enterText(find.byType(TextField), 'And now?');
    await tester.tap(find.byIcon(Icons.send_rounded));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 16));
    }
    await tester.drag(find.byType(ListView), const Offset(0, 300));
    await tester.pump(const Duration(milliseconds: 16));
    final stopped = _position(tester).pixels;
    for (var i = 0; i < 40; i++) {
      answer.add(piece(i));
      await tester.pump(const Duration(milliseconds: 16));
    }
    expect(_position(tester).pixels, stopped);
    await answer.close();
    await tester.pump(const Duration(milliseconds: 100));
  });

  testWidgets('a question sent from further up is glided to and its answer followed', (tester) async {
    final answer = StreamController<String>();
    await open(tester, await loaded(tester, () => answer.stream));
    await firstFrame(tester);
    await tester.drag(find.byType(ListView), const Offset(0, 900));
    await tester.pump(const Duration(milliseconds: 500));
    final from = _position(tester).pixels;
    await tester.enterText(find.byType(TextField), 'And now?');
    await tester.tap(find.byIcon(Icons.send_rounded));
    await tester.pump(const Duration(milliseconds: 16));
    await tester.pump(const Duration(milliseconds: 16));
    expect(_position(tester).pixels, from, reason: 'a glide, not a jump');
    // Its goal is a guess, and a slow frame moves it far: it never runs past the
    // last message, into nothing.
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 50));
      expect(_position(tester).pixels, greaterThan(from));
      expect(_position(tester).pixels, lessThanOrEqualTo(_position(tester).maxScrollExtent));
    }
    _atEnd(tester);
    _inSight(tester, 'And now?');
    for (var i = 0; i < 40; i++) {
      answer.add(piece(i));
      await tester.pump(const Duration(milliseconds: 16));
    }
    _atEnd(tester);
    await answer.close();
    await tester.pump(const Duration(milliseconds: 100));
  });

  testWidgets('the messages in sight stay the same widgets while an answer is followed', (tester) async {
    final answer = StreamController<String>();
    await open(tester, await loaded(tester, () => answer.stream));
    await firstFrame(tester);
    await tester.enterText(find.byType(TextField), 'And now?');
    await tester.tap(find.byIcon(Icons.send_rounded));
    answer.add('One\n');
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    _atEnd(tester);
    // A screen reader stands on one of them; a new widget would throw it off.
    final question = tester.element(find.text('And now?'));
    for (var i = 0; i < 6; i++) {
      answer.add('line $i\n');
      await tester.pump(const Duration(milliseconds: 16));
      _atEnd(tester);
      expect(tester.element(find.text('And now?')), same(question), reason: 'token $i');
    }
    await answer.close();
    await tester.pump(const Duration(milliseconds: 100));
  });

  testWidgets('the keyboard closing brings the end back: the answer is followed again', (tester) async {
    final answer = StreamController<String>();
    final chat = await loaded(tester, () => answer.stream);
    await open(tester, chat);
    await firstFrame(tester);
    tester.view.viewInsets = const FakeViewPadding(bottom: 250 * 3);
    await tester.pump(const Duration(milliseconds: 300));
    await tester.drag(find.byType(ListView), const Offset(0, 120));
    await tester.pump(const Duration(milliseconds: 300));
    expect(_position(tester).extentAfter, inExclusiveRange(20, 250));
    tester.view.viewInsets = FakeViewPadding.zero;
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));
    _atEnd(tester);
    unawaited(chat.sendMessage('And now?'));
    for (var i = 0; i < 10; i++) {
      answer.add(piece(i));
      await tester.pump(const Duration(milliseconds: 16));
    }
    _atEnd(tester);
    await answer.close();
    await tester.pump(const Duration(milliseconds: 100));
  });

  testWidgets('one big step of the mouse wheel does not skip a long last answer', (tester) async {
    saved = _history(50);
    saved.last['content'] = [for (var n = 0; n < 400; n++) '- line $n of the last answer'].join('\n');
    await open(tester, await loaded(tester));
    await firstFrame(tester);
    _atEnd(tester);
    _position(tester).jumpTo(0);
    await tester.pump(const Duration(milliseconds: 16));
    _inSight(tester, 'Question 0');
    final mouse = TestPointer(1, PointerDeviceKind.mouse)..hover(tester.getCenter(find.byType(ListView)));
    await tester.sendEventToBinding(mouse.scroll(const Offset(0, 1000000)));
    await tester.pump(const Duration(milliseconds: 16));
    expect(_position(tester).pixels, greaterThan(1000));
    expect(_position(tester).extentAfter, greaterThan(1000));
    // On to the real end, step by step.
    for (var n = 0; n < 20 && _position(tester).extentAfter > 1; n++) {
      await tester.sendEventToBinding(mouse.scroll(const Offset(0, 1000000)));
      await tester.pump(const Duration(milliseconds: 16));
    }
    _atEnd(tester);
    _inSight(tester, 'line 399 of the last answer');
  });

  testWidgets('clearing the chat: the empty page, and the next question starts at the top', (tester) async {
    final chat = await loaded(tester, () => Stream<String>.fromIterable(['Sure.']));
    await open(tester, chat);
    await firstFrame(tester);
    await tester.runAsync(chat.clearChatHistory);
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byType(ListView), findsNothing);
    unawaited(chat.sendMessage('Hello'));
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pump(const Duration(milliseconds: 100));
    expect(_position(tester).pixels, 0);
    _inSight(tester, 'Hello');
    _inSight(tester, 'Sure.');
  });
}
