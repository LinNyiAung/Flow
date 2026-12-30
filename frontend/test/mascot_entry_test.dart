import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/read_entries.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lottie/lottie.dart';

import 'support/entry_rows_support.dart';

/// Ko Toe Pwar on the photo and voice pages: he reads, listens and writes down,
/// and then says that what was read is there to check.

final _photo = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==');

Map<String, dynamic> _item(double amount) => {
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': 'Lunch',
      'category_id': 'c-lunch',
      'date': '2026-11-10T12:00:00',
      'amount': amount,
      'currency': 'mmk',
      'confidence': 0.9,
    };

Map<String, dynamic> _items(List<double> amounts) => {
      'transactions': [for (final amount in amounts) _item(amount)],
      'total_count': amounts.length,
      'overall_confidence': 0.9,
    };

http.Response _read(List<double> amounts) => jsonAnswer(_items(amounts));
http.Response _heard(String text) => jsonAnswer({'transcription': text, 'voice_token': 't'});
http.Response _down() => jsonAnswer({'detail': 'it is down'}, 503);

const _fromPhoto = 'extract-multiple-from-image';
const _transcribe = 'transcribe-audio';
const _fromText = 'extract-multiple-from-text';

/// The answers of the reading, by the end of its path, first to last.
final Map<String, List<FutureOr<http.Response>>> _answers = {};

void _will(String path, FutureOr<http.Response> answer) => (_answers[path] ??= []).add(answer);

/// Pumps while he may be moving.
Future<void> _wait(WidgetTester tester, [int ms = 600]) async {
  for (var i = 0; i < ms ~/ 100; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

/// The same, and lets the system read a file.
Future<void> _load(WidgetTester tester) async {
  for (var i = 0; i < 20; i++) {
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 20)));
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _tap(WidgetTester tester, Finder what) async {
  await tester.ensureVisible(what);
  await _wait(tester, 400);
  await tester.tap(what);
  await _wait(tester);
}

/// Another photo from the gallery.
Future<void> _addPhoto(WidgetTester tester, [AppLocalizations? l]) async {
  await _tap(tester, find.byKey(AddAnotherButton.buttonKey));
  await _tap(tester, find.text((l ?? en).galleryListTileTitle));
  await _load(tester);
}

Future<void> _openRecorder(WidgetTester tester, [AppLocalizations? l]) async {
  await _tap(tester, find.byKey(AddAnotherButton.buttonKey));
  await _tap(tester, find.text((l ?? en).voiceInput).last);
}

Widget _photoPage() => ImageInputScreen(initialPhoto: XFile.fromData(_photo, path: 'one.png'));

Widget _recordingPage() => VoiceInputScreen(initialRecording: (bytes: _photo, filename: 'a.wav'));

Widget _readPhoto() => ImageInputScreen(initialExtraction: ExtractedTransactionData.fromJson(_item(100)));

Widget _readVoice(List<double> amounts) =>
    VoiceInputScreen(initialExtraction: MultipleExtractedTransactions.fromJson(_items(amounts)));

Finder _moving(MascotMotion motion) => find.byWidgetPredicate((w) => w is Mascot && w.motion == motion);
Mascot _mascot(WidgetTester tester, MascotMotion motion) => tester.widget<Mascot>(_moving(motion));
double _progress(WidgetTester tester) => tester.widget<Lottie>(find.byType(Lottie)).controller!.value;

final _anyMascot = find.byType(Mascot);
final _says = find.byType(MascotSays);
final _save = find.byKey(saveTickedKey);
final _mic = find.byIcon(Icons.mic_rounded);
final _stop = find.byIcon(Icons.stop_rounded);

Finder _button(Finder icon) => find.ancestor(of: icon, matching: find.byType(Container)).first;

/// All of [what] can be seen, without scrolling.
void _expectOnScreen(WidgetTester tester, Finder what) {
  final screen = tester.getRect(find.byType(SingleChildScrollView).last);
  final at = tester.getRect(what);
  expect(at.top, greaterThanOrEqualTo(screen.top));
  expect(at.bottom, lessThanOrEqualTo(screen.bottom));
}

/// Enters another amount for the only entry, which shows [amount].
Future<void> _correctAmount(WidgetTester tester, String amount, String to) async {
  await tapOn(tester, find.text(amount));
  final dialog = find.byType(AlertDialog);
  await tester.enterText(find.descendant(of: dialog, matching: find.byType(TextField)), to);
  await tester.testTextInput.receiveAction(TextInputAction.done);
  await tester.pumpAndSettle();
  if (dialog.evaluate().isNotEmpty) {
    await tapOn(tester, find.descendant(of: dialog, matching: find.bySubtype<ButtonStyleButton>()).last);
  }
  expect(dialog, findsNothing);
}

void main() {
  setUpAll(loadMyanmarFont);

  setUp(() {
    startServer();
    startSaveOnceServer();
    _answers.clear();
    final server = ApiService.httpClientOverride!;
    ApiService.httpClientOverride = MockClient((request) async {
      final answers = _answers[request.url.path.split('/').last];
      if (answers != null && answers.isNotEmpty) return await answers.removeAt(0);
      return http.Response.fromStream(await server.send(http.Request(request.method, request.url)
        ..headers.addAll(request.headers)
        ..bodyBytes = request.bodyBytes));
    });

    final folder = Directory.systemTemp.createTempSync('mascot_entry');
    addTearDown(() => folder.deleteSync(recursive: true));
    final file = '${folder.path}/second.png';
    File(file).writeAsBytesSync(_photo);
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    final channels = <String, FutureOr<Object?> Function(String method)>{
      'plugins.flutter.io/image_picker': (_) => file,
      // The fonts wait for their folder for ever: they must not be fetched.
      'plugins.flutter.io/path_provider': (method) =>
          method == 'getApplicationSupportDirectory' ? Completer<Object?>().future : folder.path,
      'flutter.baseflow.com/permissions/methods': (method) => method == 'requestPermissions' ? <int, int>{} : null,
      'com.llfbandit.record/messages': (method) =>
          switch (method) { 'hasPermission' => true, 'stop' => file, _ => null },
    };
    for (final MapEntry(key: name, value: answer) in channels.entries) {
      final channel = MethodChannel(name);
      messenger.setMockMethodCallHandler(channel, (call) async => answer(call.method));
      addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    }
  });

  group('photo', () {
    testWidgets('being read: he scans it, in place of the bar; read: he says so above the card', (tester) async {
      await openScreen(tester, const ImageInputScreen());
      final answer = Completer<http.Response>();
      _will(_fromPhoto, answer.future);
      await _tap(tester, find.text(en.tapToAddImagePlaceholder));
      await _tap(tester, find.text(en.galleryListTileTitle));
      await _load(tester);
      expect(find.text(en.mascotReadingPhoto), findsOneWidget);
      expect(find.text(en.mascotCheckBeforeSaving), findsOneWidget);
      expect(_moving(MascotMotion.scan), findsOneWidget);
      expect(tester.widget<MascotWait>(find.byType(MascotWait)).size, 220);
      expect(find.byType(LinearProgressIndicator), findsNothing);
      expect(_says, findsNothing);
      expect(tester.hasRunningAnimations, isTrue);

      answer.complete(_read([100]));
      await tester.pumpAndSettle();
      expect(find.byType(MascotWait), findsNothing);
      expect(find.text(en.mascotRead(1)), findsOneWidget);
      expect(_mascot(tester, MascotMotion.like).size, 110);
      expect(tester.getBottomLeft(_says).dy, lessThan(tester.getTopLeft(find.text(en.extractedTransactionTitle)).dy));
    });

    testWidgets('a list: small, above it, with how many they are', (tester) async {
      _will(_fromPhoto, _read(List.filled(maxFromOnePhoto, 100)));
      await openScreen(tester, _photoPage());
      expect(find.text(en.mascotRead(maxFromOnePhoto)), findsOneWidget);
      expect(_mascot(tester, MascotMotion.like).size, 72);
      expect(tester.getBottomLeft(_says).dy,
          lessThan(tester.getTopLeft(find.text(en.entriesCount(maxFromOnePhoto))).dy));
    });

    for (final (name, amounts) in [
      ('one', [0.0]),
      ('one of thirty', [for (var i = 0; i < maxFromOnePhoto; i++) i == 17 ? 0.0 : 100.0]),
    ]) {
      testWidgets('$name without an amount: no thumbs up and no "Done!"', (tester) async {
        _will(_fromPhoto, _read(amounts));
        await openScreen(tester, _photoPage());
        expect(_save, findsOneWidget);
        expect(_anyMascot, findsNothing);
        expect(find.textContaining('Done!'), findsNothing);
      });
    }

    testWidgets('nor once the person has entered it', (tester) async {
      _will(_fromPhoto, _read([0]));
      await openScreen(tester, _photoPage());
      await _correctAmount(tester, en.amountNeededLabel, '500');
      expect(find.text('Ks500'), findsOneWidget);
      expect(_anyMascot, findsNothing);
    });

    testWidgets('nothing read, or it failed: he says nothing', (tester) async {
      for (final answer in [_read([]), _down()]) {
        _will(_fromPhoto, answer);
        await openScreen(tester, _photoPage());
        expect(_anyMascot, findsNothing);
        expect(_save, findsNothing);
      }
    });

    testWidgets('corrected: he goes. He took no more room than his height', (tester) async {
      await openScreen(tester, _readPhoto());
      double titleAt() {
        final page = tester.state<ScrollableState>(find.byType(Scrollable).first).position;
        return tester.getTopLeft(find.text(en.extractedTransactionTitle)).dy + page.pixels;
      }

      final height = tester.getSize(_says).height;
      expect(height, _mascot(tester, MascotMotion.like).size);
      final before = titleAt();
      await _correctAmount(tester, 'Ks100', '200');
      expect(find.text('Ks200'), findsOneWidget);
      expect(_anyMascot, findsNothing);
      expect(before - titleAt(), closeTo(height, 0.1));
    });

    testWidgets('a try to save that got no answer: he goes', (tester) async {
      await openScreen(tester, _readPhoto());
      losesAnswers = 1;
      await tapOn(tester, _save);
      expect(find.text(en.saveMaybeStored), findsOneWidget);
      expect(_anyMascot, findsNothing);
    });

    testWidgets('a rebuild does not play it again', (tester) async {
      await openScreen(tester, _readPhoto());
      expect(_progress(tester), 1);
      final before = tester.state(find.byType(Lottie));
      tester.view.physicalSize = const Size(400, 900) * 3;
      await _wait(tester, 200);
      expect(tester.state(find.byType(Lottie)), same(before));
      expect(_progress(tester), 1);
      // The ways to add another, opened and closed.
      await tapOn(tester, find.byKey(AddAnotherButton.buttonKey));
      Navigator.of(tester.element(find.byType(BottomSheet))).pop();
      await _wait(tester, 200);
      expect(tester.state(find.byType(Lottie)), same(before));
      expect(_progress(tester), 1);
      await tester.pumpAndSettle();
    });

    testWidgets('another photo: he reads it, smaller, and then plays once more', (tester) async {
      await openScreen(tester, _readPhoto());
      final answer = Completer<http.Response>();
      _will(_fromPhoto, answer.future);
      await _addPhoto(tester);
      expect(_anyMascot, findsOneWidget);
      expect(_moving(MascotMotion.scan), findsOneWidget);
      expect(tester.widget<MascotWait>(find.byType(MascotWait)).size, 120);
      answer.complete(_read([300]));
      await _wait(tester, 400);
      expect(find.text(en.mascotRead(2)), findsOneWidget);
      expect(_progress(tester), inExclusiveRange(0, 1));
      await tester.pumpAndSettle();
      expect(_progress(tester), 1);
    });

    testWidgets('another photo in place of four: he reads it where the button is, on the screen', (tester) async {
      _will(_fromPhoto, _read([100, 200, 300, 400]));
      await openScreen(tester, _photoPage());
      await _load(tester);
      final answer = Completer<http.Response>();
      _will(_fromPhoto, answer.future);
      final button = find.byKey(ImageInputScreen.otherPhotoKey(0));
      await _tap(tester, button);
      await _tap(tester, find.text(en.galleryListTileTitle));
      await _load(tester);
      _expectOnScreen(tester, _moving(MascotMotion.scan));
      expect(tester.getTopLeft(_moving(MascotMotion.scan)).dy, greaterThan(tester.getTopLeft(button).dy));
      expect(tester.getTopLeft(_moving(MascotMotion.scan)).dy, lessThan(tester.getTopLeft(find.text('Ks100')).dy));
      expect(tester.widget<TextButton>(find.byKey(ImageInputScreen.dropPhotoKey)).onPressed, isNotNull);
      answer.complete(_read([500, 600]));
      await _load(tester);
      expect(_moving(MascotMotion.scan), findsNothing);
      expect(find.text(en.mascotRead(2)), findsOneWidget);
    });

    testWidgets('another photo that can not be read, then dropped: he does not come back', (tester) async {
      await openScreen(tester, _readPhoto());
      _will(_fromPhoto, _down());
      await _addPhoto(tester);
      expect(find.text('it is down'), findsOneWidget);
      expect(_anyMascot, findsNothing);
      await tapOn(tester, find.byKey(ImageInputScreen.dropPhotoKey));
      expect(_anyMascot, findsNothing);
    });

    testWidgets('a typed one: he goes, and later does not count it as one he found', (tester) async {
      await openScreen(tester, _readPhoto());
      await tapOn(tester, find.byKey(AddAnotherButton.buttonKey));
      await tapOn(tester, find.text(en.manualEntry));
      await typeEntry(tester, '700');
      await tapSave(tester);
      expect(find.text(en.entriesCount(2)), findsOneWidget);
      expect(_anyMascot, findsNothing);
      _will(_fromPhoto, _read([300]));
      await _addPhoto(tester);
      expect(find.text(en.entriesCount(3)), findsOneWidget);
      expect(find.text(en.mascotRead(2)), findsOneWidget);
    });

    testWidgets('left while he reads: no error, nothing left running', (tester) async {
      await openScreen(tester, _readPhoto());
      final answer = Completer<http.Response>();
      _will(_fromPhoto, answer.future);
      await _addPhoto(tester);
      expect(tester.hasRunningAnimations, isTrue);
      await tester.pumpWidget(const SizedBox());
      answer.complete(_read([300]));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(tester.hasRunningAnimations, isFalse);
    });
  });

  group('voice', () {
    testWidgets('the microphone alone; then he listens, writes it down, and is done', (tester) async {
      await openScreen(tester, const VoiceInputScreen());
      expect(_anyMascot, findsNothing);
      expect(tester.hasRunningAnimations, isFalse);
      expect(find.text(en.tapToRecordStatus), findsOneWidget);
      expect(tester.getSize(_button(_mic)), const Size(132, 132));

      await _tap(tester, _mic);
      expect(_mascot(tester, MascotMotion.earflap).loop, isTrue);
      expect(_mascot(tester, MascotMotion.earflap).size, 260);
      expect(find.text(en.mascotListening), findsOneWidget);
      expect(find.text('You can describe multiple transactions'), findsOneWidget);
      expect(find.text(en.recordingStatus), findsOneWidget);
      expect(find.byType(ChoiceChip), findsNWidgets(3));
      expect(tester.getSize(_button(_stop)), const Size(88, 88));

      final text = Completer<http.Response>();
      final read = Completer<http.Response>();
      _will(_transcribe, text.future);
      _will(_fromText, read.future);
      await _tap(tester, _stop);
      await _load(tester);
      void isWriting() {
        expect(_anyMascot, findsOneWidget);
        expect(_mascot(tester, MascotMotion.checklist).size, 260);
        expect(find.text(en.mascotWritingDown), findsOneWidget);
        expect(find.text(en.mascotCheckBeforeSaving), findsOneWidget);
        expect(find.byType(CircularProgressIndicator), findsNothing);
        expect(find.byType(ChoiceChip), findsNothing);
        expect(_mic, findsNothing);
        expect(_stop, findsNothing);
      }

      isWriting();
      expect(find.text(en.transcriptionTitle), findsNothing);
      final moving = tester.state(find.byType(Lottie));
      text.complete(_heard('lunch and tea'));
      await _wait(tester);
      isWriting();
      expect(find.text('"lunch and tea"'), findsOneWidget);
      expect(tester.state(find.byType(Lottie)), same(moving), reason: 'he goes on, he does not start again');

      read.complete(_read([100, 200]));
      await tester.pumpAndSettle();
      expect(find.byType(MascotWait), findsNothing);
      expect(find.text(en.mascotRead(2)), findsOneWidget);
      expect(_mascot(tester, MascotMotion.like).size, 72);
    });

    testWidgets('one entry; and two, one of them without an amount', (tester) async {
      await openScreen(tester, _readVoice([100]));
      expect(find.text(en.mascotRead(1)), findsOneWidget);
      expect(_mascot(tester, MascotMotion.like).size, 110);
      await openScreen(tester, _readVoice([100, 0]));
      expect(_save, findsOneWidget);
      expect(_anyMascot, findsNothing);
    });

    testWidgets('nothing heard, it failed, or no entry in it: he says nothing', (tester) async {
      for (final prepare in [
        () => _will(_transcribe, _heard('')),
        () => _will(_transcribe, _down()),
        () {
          _will(_transcribe, _heard('hello'));
          _will(_fromText, _read([]));
        },
      ]) {
        prepare();
        await openScreen(tester, _recordingPage());
        expect(_anyMascot, findsNothing);
      }
    });

    testWidgets('he takes no more room than his height', (tester) async {
      _will(_transcribe, _heard('lunch'));
      _will(_fromText, _read([100]));
      await openScreen(tester, _recordingPage());
      final height = tester.getSize(_says).height;
      double gap() => tester.getTopLeft(_save).dy - tester.getTopLeft(find.text('"lunch"')).dy;
      final before = gap();
      await _correctAmount(tester, 'Ks100', '200');
      expect(_anyMascot, findsNothing);
      expect(before - gap(), closeTo(height, 0.1));
    });

    testWidgets('another recording: smaller, one of him at a time, and done once more', (tester) async {
      await openScreen(tester, _readVoice([100]));
      await _openRecorder(tester);
      expect(_anyMascot, findsNothing);
      await _tap(tester, _mic);
      expect(_anyMascot, findsOneWidget);
      expect(_mascot(tester, MascotMotion.earflap).size, 140);
      final text = Completer<http.Response>();
      _will(_transcribe, text.future);
      _will(_fromText, _read([300]));
      await _tap(tester, _stop);
      await _load(tester);
      expect(_anyMascot, findsOneWidget);
      expect(_mascot(tester, MascotMotion.checklist).size, 140);
      text.complete(_heard('tea'));
      await tester.pumpAndSettle();
      expect(find.text(en.mascotRead(2)), findsOneWidget);
    });

    testWidgets('another recording with no entry in it: no thumbs up for the first ones', (tester) async {
      await openScreen(tester, _readVoice([100]));
      await _openRecorder(tester);
      await _tap(tester, _mic);
      _will(_transcribe, _heard('hello'));
      _will(_fromText, _read([]));
      await _tap(tester, _stop);
      await _load(tester);
      expect(find.byKey(AddAnotherButton.buttonKey), findsOneWidget);
      expect(_anyMascot, findsNothing);
    });

    testWidgets('left while he listens: no error, nothing left running', (tester) async {
      await openScreen(tester, const VoiceInputScreen());
      await _tap(tester, _mic);
      expect(tester.hasRunningAnimations, isTrue);
      await tester.pumpWidget(const SizedBox());
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(tester.hasRunningAnimations, isFalse);
    });
  });

  testWidgets('animations off: he stands still, with the same words', (tester) async {
    tester.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(disableAnimations: true);
    addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
    final answer = Completer<http.Response>();
    _will(_fromPhoto, answer.future);
    await openScreen(tester, _photoPage());
    expect(find.text(en.mascotReadingPhoto), findsOneWidget);
    expect(_progress(tester), MascotMotion.scan.restAt);
    expect(tester.hasRunningAnimations, isFalse);
    answer.complete(_read([100]));
    await tester.pumpAndSettle();
    expect(find.text(en.mascotRead(1)), findsOneWidget);
    expect(_progress(tester), MascotMotion.like.restAt);

    await openScreen(tester, const VoiceInputScreen());
    await tapOn(tester, _mic);
    expect(find.text(en.mascotListening), findsOneWidget);
    expect(_progress(tester), MascotMotion.earflap.restAt);
    expect(tester.hasRunningAnimations, isFalse);
  });

  // An overflow fails the test by itself.
  for (final (language, text, dark) in [
    ('en', 1.0, false),
    ('my', 1.0, true),
    ('en', 1.3, true),
    ('my', 1.3, false),
  ]) {
    group('360 x 640, $language, text x$text${dark ? ', dark' : ''}:', () {
      final l = language == 'my' ? my : en;
      Future<void> open(WidgetTester tester, Widget page) async {
        tester.view.padding = const FakeViewPadding(top: 72); // the status bar
        await openScreen(tester, page,
            locale: Locale(language),
            size: const Size(360, 640),
            text: text,
            theme: dark ? ThemeData.dark() : ThemeData.light());
      }

      testWidgets('the stop button is on the screen, also under what was read', (tester) async {
        await open(tester, const VoiceInputScreen());
        await tester.tap(_mic);
        await _wait(tester, 1000);
        expect(find.text(l.mascotListening), findsOneWidget);
        expect(tester.getCenter(_button(_stop)).dx, 180, reason: 'in the middle');
        expect(tester.state<ScrollableState>(find.byType(Scrollable).first).position.pixels, 0);
        _expectOnScreen(tester, _button(_stop));

        await open(tester, _readVoice([100, 200]));
        await _openRecorder(tester, l);
        await tester.tap(_mic);
        await _wait(tester, 1000);
        expect(find.text(l.mascotListening), findsOneWidget);
        _expectOnScreen(tester, _button(_stop));
        final answer = Completer<http.Response>();
        _will(_transcribe, answer.future);
        await tester.tap(_stop);
        await _load(tester);
        _expectOnScreen(tester, find.byType(MascotWait));
        answer.complete(_down());
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
      });

      testWidgets('reading, read one and read many fit', (tester) async {
        await open(tester, const ImageInputScreen());
        final answer = Completer<http.Response>();
        _will(_fromPhoto, answer.future);
        await _tap(tester, find.text(l.tapToAddImagePlaceholder));
        await _tap(tester, find.text(l.galleryListTileTitle));
        await _load(tester);
        _expectOnScreen(tester, find.text(l.mascotReadingPhoto));
        answer.complete(_read([100]));
        await tester.pumpAndSettle();
        expect(find.text(l.mascotRead(1)), findsOneWidget);
        final second = Completer<http.Response>();
        _will(_fromPhoto, second.future);
        await _addPhoto(tester, l);
        _expectOnScreen(tester, find.byType(MascotWait));
        second.complete(_read(List.filled(29, 300)));
        await tester.pumpAndSettle();
        expect(find.text(l.mascotRead(30)), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    });
  }
}
