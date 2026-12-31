import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/chat.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/chat_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/ai/ai_chat_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/safe_markdown.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

const _reply = '## Fake answer\nYou spent **a lot** on groceries.\n\n- Rice\n- Cooking oil';

/// Every text shown on screen, rich text included.
List<String> _visibleTexts(WidgetTester tester) => [
      for (final t in tester.widgetList<Text>(find.byType(Text))) t.data ?? t.textSpan?.toPlainText() ?? '',
      for (final t in tester.widgetList<RichText>(find.byType(RichText))) t.text.toPlainText(),
    ];

/// Chat screen whose first question ([firstQuestion]) was answered with
/// [firstReply]; later questions are answered by [later] (if given). The
/// answered first message keeps the screen from loading history from the network.
Future<void> _openChat(
  WidgetTester tester, {
  String firstQuestion = 'how much on food?',
  String firstReply = _reply,
  Stream<String> Function()? later,
}) async {
  var calls = 0;
  final chat = ChatProvider(
    streamer: ({required message, chatHistory, responseStyle, mode = ChatMode.standard, onMeta, onLookingUp}) {
      calls++;
      if (calls == 1 || later == null) return Stream<String>.fromIterable([firstReply]);
      return later();
    },
  );
  await chat.sendMessage(firstQuestion);
  await tester.pump(const Duration(milliseconds: 50));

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
}

void main() {
  test('the start of an answer in a small card has no Markdown signs and no empty lines', () {
    expect(markdownPreview('You spent **Ks 5,000** on *food*.\n\n- **Rice**: Ks 3,000\n* Oil\n\n---\n## Next'),
        'You spent Ks 5,000 on food.\nRice: Ks 3,000\nOil\nNext');
    expect(markdownPreview('- -Ks 500 left'), '-Ks 500 left', reason: 'a minus stays');
    expect(markdownPreview('သင် **Ks 5,000** သုံးထားပါတယ်'), 'သင် Ks 5,000 သုံးထားပါတယ်');
    expect(markdownPreview(''), '');
  });

  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));

  testWidgets('an assistant reply renders headings, bold and lists without the symbols', (tester) async {
    await _openChat(tester);

    expect(find.byType(MarkdownBody), findsOneWidget);
    final texts = _visibleTexts(tester);
    expect(texts, contains('Fake answer'));
    expect(texts.any((t) => t.contains('You spent a lot on groceries.')), isTrue, reason: '$texts');
    expect(texts, contains('Rice'));
    expect(texts, contains('Cooking oil'));
    for (final t in texts) {
      expect(t, isNot(contains('**')));
      expect(t, isNot(contains('##')));
      expect(t, isNot(startsWith('- ')));
    }
    // "a lot" is drawn bold.
    final bold = tester
        .widgetList<RichText>(find.byType(RichText))
        .expand((r) {
          final spans = <TextSpan>[];
          r.text.visitChildren((s) {
            if (s is TextSpan && s.text == 'a lot') spans.add(s);
            return true;
          });
          return spans;
        })
        .toList();
    expect(bold, isNotEmpty);
    expect(bold.first.style?.fontWeight, FontWeight.w800);
  });

  testWidgets('"•" lines are a list, each on its own row, and a line break stays one', (tester) async {
    await _openChat(
      tester,
      firstReply: 'Your spending:\n• **Food**: Ks120,000\n  • Rice\n• Transport\nTotal: Ks150,000\nThat is less than before.',
    );

    final texts = _visibleTexts(tester);
    for (final line in ['Food: Ks120,000', 'Rice', 'Transport', 'Your spending:']) {
      expect(texts, contains(line), reason: '$texts');
    }
    expect(texts, contains('Total: Ks150,000\nThat is less than before.'));
    double left(String text) => tester.getTopLeft(find.text(text, findRichText: true).first).dx;
    expect(left('Transport'), greaterThan(left('Your spending:')));
    expect(left('Rice'), greaterThan(left('Transport')));
    expect(tester.takeException(), isNull);
  });

  testWidgets('"•" lines under numbered ones leave the numbers right', (tester) async {
    await _openChat(tester, firstReply: '1. Food\n• Rice\n2. Bus\n  • Yangon\n3. Rent');
    final texts = _visibleTexts(tester);
    expect(texts, containsAll(['1.', '2.', '3.', 'Food', 'Rice', 'Bus', 'Yangon', 'Rent']));
  });

  const details = '1. **Food**\nYou spent Ks5\n2. **Bus**\nYou spent Ks3\n3. **Rent**\nKs9';
  const notes = '1. Food\n• Rice\n• Oil\nSmall note\n2. Bus\n• Yangon';
  const detailsMy = '1. **အစားအသောက်**\nKs5 သုံးခဲ့တယ်\n2. **ဘတ်စ်ကား**\nKs3 သုံးခဲ့တယ်\n3. **အိမ်လခ**\n၉ ကျပ်';
  const notesMy = '1. အစားအသောက်\n• ဆန်\n• ဆီ\nမှတ်ချက်\n2. ဘတ်စ်ကား\n• ရန်ကုန်';

  testWidgets('a detail line under a numbered one stays with it', (tester) async {
    await _openChat(tester, firstReply: details);
    expect(_visibleTexts(tester),
        containsAll(['1.', 'Food\nYou spent Ks5', '2.', 'Bus\nYou spent Ks3', '3.', 'Rent\nKs9']));
  });

  testWidgets('the same in Myanmar', (tester) async {
    await _openChat(tester, firstReply: detailsMy);
    expect(_visibleTexts(tester),
        containsAll(['1.', 'အစားအသောက်\nKs5 သုံးခဲ့တယ်', '2.', 'ဘတ်စ်ကား\nKs3 သုံးခဲ့တယ်', '3.', 'အိမ်လခ\n၉ ကျပ်']));
  });

  testWidgets('a note after the bullets of a number: the next number is an item again', (tester) async {
    await _openChat(tester, firstReply: notes);
    expect(_visibleTexts(tester), containsAll(['1.', 'Food', 'Rice', 'Oil', 'Small note', '2.', 'Bus', 'Yangon']));
    await tester.pumpWidget(const SizedBox());
    await _openChat(tester, firstReply: notesMy);
    expect(_visibleTexts(tester),
        containsAll(['1.', 'အစားအသောက်', 'ဆန်', 'ဆီ', 'မှတ်ချက်', '2.', 'ဘတ်စ်ကား', 'ရန်ကုန်']));
  });

  testWidgets('a year at the start of a line makes no list', (tester) async {
    await _openChat(tester, firstReply: 'It began in\n2026. A good year.');
    expect(_visibleTexts(tester), contains('It began in\n2026. A good year.'));
  });

  testWidgets('no text is lost or moved at any step of the streaming', (tester) async {
    String bare(String text) => text.replaceAll(RegExp(r'[\s*•–-]'), '');
    for (final answer in [
      details, notes, detailsMy, notesMy,
      'It began in\n2026. A good year.', '1. It began in\n2026. A good year.\n2. Bus',
      'Net:\n– Rice\n– 3 trips by bus\n– US\$5,000\nDone.',
    ]) {
      for (var i = 1; i <= answer.length; i++) {
        final sofar = answer.substring(0, i);
        await tester.pumpWidget(MaterialApp(
          home: SingleChildScrollView(
            child: MarkdownBody(data: readableMarkdown(sofar, streaming: true), softLineBreak: true),
          ),
        ));
        final shown = bare(tester.widgetList<RichText>(find.byType(RichText)).map((t) => t.text.toPlainText()).join());
        // All of it, but for a last line that waits (a sign, a dash with a currency).
        final lines = sofar.split('\n');
        final waits = RegExp(r'^(\d{1,3}\.?|\S)?\s*$|^–\s+(\d{1,3}|[A-Z]{1,3}\$?)?\s*$').hasMatch(lines.last);
        final all = bare(sofar), before = bare(lines.sublist(0, lines.length - 1).join());
        expect(shown, waits ? anyOf(all, before) : all, reason: sofar);
      }
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('a "•" list keeps its form at every step of the streaming', (tester) async {
    final controller = StreamController<String>();
    await _openChat(tester, firstReply: 'Hi.', later: () => controller.stream);
    await tester.enterText(find.byType(TextField), 'list my top spending');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pump(const Duration(milliseconds: 50));

    const answer = 'Here:\n• Rice\n• Oil\nDone.';
    for (var i = 0; i < answer.length; i++) {
      controller.add(answer[i]);
      await tester.pump(const Duration(milliseconds: 20));
      final texts = _visibleTexts(tester);
      // A sign that has no text yet is not shown, and never makes a heading of the line above it.
      expect(texts.where((t) => t.contains('\n')), isEmpty, reason: 'after "${answer.substring(0, i + 1)}": $texts');
      if (i > 5) expect(texts, contains('Here:'));
    }
    await controller.close();
    await tester.pump(const Duration(milliseconds: 100));
    expect(_visibleTexts(tester), containsAll(['Here:', 'Rice', 'Oil', 'Done.']));
  });

  testWidgets("a user's message with ** stays literal", (tester) async {
    await _openChat(tester, firstQuestion: 'is **this** bold?', firstReply: 'No.');

    expect(find.text('is **this** bold?'), findsOneWidget);
    expect(find.byType(MarkdownBody), findsOneWidget); // only the assistant's "No."
  });

  testWidgets('a reply with a table falls back to plain text', (tester) async {
    await _openChat(tester, firstReply: '| Item | Spent |\n|---|---|\n| Rice | 10 |');

    expect(find.byType(MarkdownBody), findsNothing);
    final texts = _visibleTexts(tester);
    expect(texts.any((t) => t.contains('Rice') && !t.contains('|')), isTrue, reason: '$texts');
  });

  testWidgets('streaming: busy dots first, then partial Markdown, then the whole reply', (tester) async {
    final controller = StreamController<String>();
    await _openChat(tester, firstReply: 'Hi.', later: () => controller.stream);

    await tester.enterText(find.byType(TextField), 'list my top spending');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.byKey(const Key('chat-busy-dots')), findsOneWidget);

    controller.add('- Groceries **12');
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.byKey(const Key('chat-busy-dots')), findsNothing);
    expect(_visibleTexts(tester).any((t) => t.contains('Groceries')), isTrue);

    controller.add('0 USD**\n- Transport');
    await controller.close();
    await tester.pump(const Duration(milliseconds: 100));
    final texts = _visibleTexts(tester);
    expect(texts.any((t) => t.contains('Groceries 120 USD')), isTrue, reason: '$texts');
    expect(texts, contains('Transport'));
    expect(texts.where((t) => t.contains('**')), isEmpty);
    expect(tester.takeException(), isNull);
  });
}
