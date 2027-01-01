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
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Each question gets a stream and a `looking_up` callback the test drives.
class _Streamer {
  final List<StreamController<String>> answers = [];
  final List<void Function(ChatLookingUp)> looks = [];

  Stream<String> call({
    required String message,
    List<ChatMessage>? chatHistory,
    ResponseStyle? responseStyle,
    ChatMode mode = ChatMode.standard,
    void Function(ChatStreamMeta meta)? onMeta,
    void Function(ChatLookingUp lookingUp)? onLookingUp,
  }) {
    final answer = StreamController<String>();
    answers.add(answer);
    looks.add(onLookingUp!);
    return answer.stream;
  }
}

class _Chat extends ChatProvider {
  _Chat({super.streamer});
  @override
  Future<void> loadChatHistory() async {}
}

ChatLookingUp _look(String? from, String? to) => ChatLookingUp.fromFrame({
      'chunk': '',
      'done': false,
      'looking_up': {'date_from': from, 'date_to': to},
    });

final _june = _look('2026-06-01', '2026-06-30');

final _waiting = find.byKey(const Key('chat-busy-dots'));

Finder _says(String words) => find.descendant(of: _waiting, matching: find.text(words));

Future<void> _open(
  WidgetTester tester,
  ChatProvider chat, {
  String lang = 'en',
  double width = 390,
  double text = 1,
  String? font,
}) async {
  tester.view.physicalSize = Size(width * 3, 800 * 3);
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
        theme: ThemeData(fontFamily: font),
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

/// Opens the chat and asks a question; the waiting bubble is in sight.
Future<(ChatProvider, _Streamer)> _asked(
  WidgetTester tester, {
  String lang = 'en',
  double width = 390,
  double text = 1,
  String? font,
}) async {
  final streamer = _Streamer();
  final chat = _Chat(streamer: streamer.call);
  await chat.sendMessage('How much on taxis?');
  await _open(tester, chat, lang: lang, width: width, text: text, font: font);
  await tester.pump(const Duration(milliseconds: 500));
  return (chat, streamer);
}

void main() {
  setUpAll(() async {
    await (FontLoader('NotoSansMyanmar')..addFont(rootBundle.load('assets/fonts/NotoSansMyanmar-Regular.ttf'))).load();
  });
  setUp(() => SharedPreferences.setMockInitialValues({'access_token': 'tok'}));
  final en = AppLocalizations(const Locale('en'));
  final my = AppLocalizations(const Locale('my'));

  group('the frame', () {
    test('its two dates are read', () {
      expect(_june.from, DateTime(2026, 6, 1));
      expect(_june.to, DateTime(2026, 6, 30));
    });

    test('a date that is not one, or missing, is null', () {
      for (final bad in [null, '', 'June', '2026-13-01', '2026-02-31', '2026-06-01T10:00:00']) {
        expect(_look(bad, '2026-06-30').from, isNull, reason: '$bad');
      }
      final wrong = ChatLookingUp.fromFrame({
        'looking_up': {'date_from': 5}
      });
      expect((wrong.from, wrong.to), (null, null));
    });

    /// What [ApiService.streamChatMessage] tells its caller for [frames].
    Future<(List<ChatLookingUp>, List<String>)> read(List<String> frames) async {
      final client = MockClient((_) async => http.Response(
          [for (final f in [...frames, '{"done": true}']) 'data: $f\n\n'].join(), 200));
      final looks = <ChatLookingUp>[];
      final chunks = await http.runWithClient(
          () => ApiService.streamChatMessage(message: 'hi', onLookingUp: looks.add).toList(), () => client);
      return (looks, chunks);
    }

    test('a looking_up frame reaches the caller and is no part of the answer', () async {
      final (looks, chunks) = await read([
        '{"chunk": "", "done": false, "looking_up": {"date_from": "2026-06-01", "date_to": null}}',
        '{"chunk": "Hi", "done": false}',
      ]);
      expect(chunks, ['Hi']);
      expect(looks.single.from, DateTime(2026, 6, 1));
      expect(looks.single.to, isNull);
    });

    test('a frame without looking_up changes nothing', () async {
      final (looks, chunks) = await read([
        '{"chunk": "", "done": false}',
        '{"chunk": "", "done": false, "looking_up": null}',
        '{"chunk": "Hi", "done": false}',
      ]);
      expect(looks, isEmpty);
      expect(chunks, ['Hi']);
    });
  });

  group('the waiting line', () {
    testWidgets('before any look-up it is as it was', (tester) async {
      final (chat, _) = await _asked(tester);
      expect(chat.lookingUp, isNull);
      expect(_says(en.mascotChecking), findsOneWidget);
    });

    testWidgets('a whole month is named', (tester) async {
      final (_, streamer) = await _asked(tester);
      final size = tester.getSize(find.byType(Mascot).last);
      streamer.looks.single(_june);
      await tester.pump();
      expect(_says('Looking at June 2026…'), findsOneWidget);
      expect(tester.getSize(find.byType(Mascot).last), size);
    });

    testWidgets('a whole month in Myanmar has the app\'s Myanmar month', (tester) async {
      final (_, streamer) = await _asked(tester, lang: 'my');
      streamer.looks.single(_june);
      await tester.pump();
      final month = my.formatMonthYear(DateTime(2026, 6));
      expect(month, isNot(contains('June')));
      expect(_says('$month ကို ကြည့်နေပါတယ်…'), findsOneWidget);
    });

    testWidgets('another period names both ends, and one day only once', (tester) async {
      final (_, streamer) = await _asked(tester);
      streamer.looks.single(_look('2026-06-01', '2026-07-15'));
      await tester.pump();
      expect(_says('Looking at 1 Jun – 15 Jul 2026…'), findsOneWidget);
      // Not quite a month.
      streamer.looks.single(_look('2026-06-01', '2026-06-29'));
      await tester.pump();
      expect(_says('Looking at 1 Jun – 29 Jun 2026…'), findsOneWidget);
      streamer.looks.single(_look('2026-06-05', '2026-06-05'));
      await tester.pump();
      expect(_says('Looking at 5 Jun 2026…'), findsOneWidget);
    });

    testWidgets('without both dates it is the general line, and a later frame changes it', (tester) async {
      final (_, streamer) = await _asked(tester);
      for (final look in [_look(null, null), _look('2026-06-01', null), _look(null, '2026-06-30')]) {
        streamer.looks.single(_june);
        await tester.pump();
        streamer.looks.single(look);
        await tester.pump();
        expect(_says(en.mascotLookingThrough), findsOneWidget);
      }
      expect(en.mascotLookingThrough, 'Looking through your entries…');
      expect(my.mascotLookingThrough, 'သင့်စာရင်းတွေထဲမှာ ရှာနေပါတယ်…');
    });

    testWidgets('it goes when the text starts, and a frame after that is not kept', (tester) async {
      final (chat, streamer) = await _asked(tester);
      streamer.looks.single(_june);
      streamer.answers.single.add('Ks9,000.');
      await tester.pump(const Duration(milliseconds: 20));
      await tester.pump();
      expect(chat.lookingUp, isNull);
      expect(find.textContaining('June 2026'), findsNothing);
      streamer.looks.single(_june);
      expect(chat.lookingUp, isNull);
    });

    testWidgets('it goes on an error, and when the answer ends without text', (tester) async {
      final (chat, streamer) = await _asked(tester);
      streamer.looks.single(_june);
      expect(chat.lookingUp, isNotNull);
      streamer.answers.single.addError(Exception('boom'));
      await tester.pump(const Duration(milliseconds: 20));
      expect(chat.lookingUp, isNull);

      await chat.sendMessage('Again?');
      streamer.looks.last(_june);
      expect(chat.lookingUp, isNotNull);
      await streamer.answers.last.close();
      await tester.pump(const Duration(milliseconds: 20));
      expect(chat.lookingUp, isNull);
    });

    testWidgets('it goes on stop, on a book switch and when the history is cleared', (tester) async {
      final (chat, streamer) = await _asked(tester);
      streamer.looks.single(_june);
      expect(chat.lookingUp, isNotNull);
      await chat.stopStreaming();
      expect(chat.lookingUp, isNull);

      await chat.sendMessage('Again?');
      expect(chat.lookingUp, isNull);
      streamer.looks.last(_june);
      expect(chat.lookingUp, isNotNull);
      chat.resetBook();
      expect(chat.lookingUp, isNull);

      await chat.sendMessage('And again?');
      streamer.looks.last(_june);
      expect(chat.lookingUp, isNotNull);
      await chat.clearChatHistory();
      expect(chat.lookingUp, isNull);
    });

    testWidgets('it goes when a new question is sent while it shows', (tester) async {
      final (chat, streamer) = await _asked(tester);
      streamer.looks.single(_june);
      expect(chat.lookingUp, isNotNull);
      await chat.sendMessage('And buses?');
      await tester.pump(const Duration(milliseconds: 500));
      expect(chat.lookingUp, isNull);
      expect(_says(en.mascotChecking), findsOneWidget);
    });

    testWidgets('it stays while the text has nothing to read yet', (tester) async {
      final (chat, streamer) = await _asked(tester);
      streamer.looks.single(_june);
      for (final sign in ['\n\n', '•']) {
        streamer.answers.single.add(sign);
        await tester.pump(const Duration(milliseconds: 20));
        await tester.pump();
        expect(_says('Looking at June 2026…'), findsOneWidget, reason: sign);
      }
      // A frame that comes now still counts: nothing has been read.
      streamer.looks.single(_look(null, null));
      await tester.pump();
      expect(_says(en.mascotLookingThrough), findsOneWidget);
      streamer.answers.single.add(' Taxis: Ks9,000.');
      await tester.pump(const Duration(milliseconds: 20));
      await tester.pump();
      expect(_waiting, findsNothing);
      expect(chat.lookingUp, isNull);
    });

    testWidgets('a late frame of an older question is ignored', (tester) async {
      final (chat, streamer) = await _asked(tester);
      await chat.sendMessage('And buses?');
      await tester.pump(const Duration(milliseconds: 500));
      streamer.looks.first(_june);
      await tester.pump();
      expect(chat.lookingUp, isNull);
      expect(_says(en.mascotChecking), findsOneWidget);
      streamer.looks.last(_look(null, null));
      streamer.looks.first(_june);
      await tester.pump();
      expect(_says(en.mascotLookingThrough), findsOneWidget);
    });

    for (final lang in ['en', 'my']) {
      testWidgets('$lang, 360 px wide with text size 2.0: the longest lines fit', (tester) async {
        final (_, streamer) = await _asked(tester, lang: lang, width: 360, text: 2, font: 'NotoSansMyanmar');
        for (final look in [_june, _look('2025-12-20', '2026-09-28'), _look(null, null)]) {
          streamer.looks.single(look);
          await tester.pump();
          expect(tester.takeException(), isNull);
          final bubble = tester.getRect(find.descendant(of: _waiting, matching: find.byType(Text)));
          expect(bubble.right, lessThanOrEqualTo(360));
        }
      });
    }
  });
}
