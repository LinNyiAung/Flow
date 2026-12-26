import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/chat.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/ai/ai_chat_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/enter_to_send.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final _computers = TargetPlatformVariant({TargetPlatform.windows, TargetPlatform.macOS, TargetPlatform.linux});
final _phones = TargetPlatformVariant({TargetPlatform.android, TargetPlatform.iOS});

/// The chat screen, open and focused; returns what was sent. The first message
/// is already answered, so no history is loaded; later ones wait for [answer].
Future<List<String>> _open(WidgetTester tester, {Completer<void>? answer}) async {
  final sent = <String>[];
  final chat = ChatProvider(
    streamer: ({required message, chatHistory, responseStyle, mode = ChatMode.standard, onMeta}) async* {
      sent.add(message);
      if (sent.length > 1) await answer?.future;
      yield 'Hello there';
    },
  );
  await chat.sendMessage('first');
  await tester.pump(const Duration(milliseconds: 50));
  sent.clear();
  sent.add('first');
  await tester.pumpWidget(
    MultiProvider(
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
    ),
  );
  await tester.pump(const Duration(milliseconds: 100));
  await tester.showKeyboard(find.byType(TextField));
  await tester.pump();
  return sent;
}

TextEditingController _input(WidgetTester tester) => tester.widget<TextField>(find.byType(TextField)).controller!;

Future<void> _settle(WidgetTester tester) => tester.pump(const Duration(milliseconds: 400));

/// Presses Enter; true when the app took it, so no line is added.
Future<bool> _enter(WidgetTester tester, [LogicalKeyboardKey key = LogicalKeyboardKey.enter]) async {
  final taken = await tester.sendKeyEvent(key);
  await _settle(tester);
  return taken;
}

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));

  testWidgets('on a computer Enter sends, and adds no line', (tester) async {
    final sent = await _open(tester);
    await tester.enterText(find.byType(TextField), 'how much did I spend?');
    expect(await _enter(tester), isTrue);
    expect(sent, ['first', 'how much did I spend?']);
    expect(_input(tester).text, isEmpty);
  }, variant: _computers);

  testWidgets('the Enter of the number keys sends too', (tester) async {
    final sent = await _open(tester);
    await tester.enterText(find.byType(TextField), 'hello');
    expect(await _enter(tester, LogicalKeyboardKey.numpadEnter), isTrue);
    expect(sent, ['first', 'hello']);
  }, variant: TargetPlatformVariant.only(TargetPlatform.macOS));

  testWidgets('Shift+Enter is left to the box, which adds a line', (tester) async {
    final sent = await _open(tester);
    await tester.enterText(find.byType(TextField), 'one');
    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
    expect(await _enter(tester), isFalse);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
    expect(sent, ['first']);
    expect(_input(tester).text, 'one');
    // The box takes more than one line.
    expect(tester.widget<TextField>(find.byType(TextField)).maxLines, isNull);
  }, variant: _computers);

  testWidgets('on a phone Enter stays a new line', (tester) async {
    final sent = await _open(tester);
    await tester.enterText(find.byType(TextField), 'one');
    expect(await _enter(tester), isFalse);
    expect(sent, ['first']);
    expect(_input(tester).text, 'one');
  }, variant: _phones);

  testWidgets('Enter that picks a word of an input method does not send', (tester) async {
    final sent = await _open(tester);
    tester.testTextInput.updateEditingValue(const TextEditingValue(
      text: 'にほん',
      selection: TextSelection.collapsed(offset: 3),
      composing: TextRange(start: 0, end: 3),
    ));
    await tester.pump();
    expect(await _enter(tester), isFalse); // the input method's own
    expect(sent, ['first']);

    // Safari ends the composition first and reports the same Enter after it.
    tester.testTextInput.updateEditingValue(const TextEditingValue(
      text: '日本',
      selection: TextSelection.collapsed(offset: 2),
    ));
    await tester.pump();
    expect(await tester.sendKeyEvent(LogicalKeyboardKey.enter), isTrue); // and adds no line
    await tester.pump();
    expect(sent, ['first']);
    expect(_input(tester).text, '日本');

    // The next one is the person's.
    await tester.runAsync(() => Future<void>.delayed(EnterToSend.compositionTail * 2));
    expect(await _enter(tester), isTrue);
    expect(sent, ['first', '日本']);
  }, variant: _computers);

  testWidgets('Enter in an empty box does nothing', (tester) async {
    final sent = await _open(tester);
    expect(await _enter(tester), isTrue);
    await tester.enterText(find.byType(TextField), '  ');
    expect(await _enter(tester), isTrue);
    expect(sent, ['first']);
    expect(_input(tester).text, '  ');
  }, variant: _computers);

  testWidgets('Enter held down, or while an answer is being written, sends once', (tester) async {
    final answer = Completer<void>();
    final sent = await _open(tester, answer: answer);
    await tester.enterText(find.byType(TextField), 'hello');
    await tester.sendKeyDownEvent(LogicalKeyboardKey.enter);
    _input(tester).text = 'more'; // typed while waiting (as a paste would)
    await tester.sendKeyRepeatEvent(LogicalKeyboardKey.enter);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.enter);
    await tester.pump();
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pump();
    expect(sent, ['first', 'hello']);
    expect(_input(tester).text, 'more');
    answer.complete();
    await _settle(tester);
  }, variant: _computers);

  test('which browsers count as a computer', () {
    bool sends(TargetPlatform p, {bool web = true, int touch = 0}) =>
        EnterToSend.isComputer(platform: p, isWeb: web, maxTouchPoints: touch);
    expect(sends(TargetPlatform.windows), isTrue);
    expect(sends(TargetPlatform.windows, touch: 10), isTrue); // a laptop with a touch screen
    expect(sends(TargetPlatform.macOS), isTrue);
    expect(sends(TargetPlatform.linux), isTrue);
    expect(sends(TargetPlatform.linux, web: false), isTrue);
    // A phone's browser, also when it asks for the desktop site.
    expect(sends(TargetPlatform.android, touch: 5), isFalse);
    expect(sends(TargetPlatform.iOS, touch: 5), isFalse);
    expect(sends(TargetPlatform.linux, touch: 5), isFalse); // Android
    expect(sends(TargetPlatform.macOS, touch: 5), isFalse); // iPad
  });
}
