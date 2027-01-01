import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/screens/transactions/add_transaction_screen.dart';
import 'package:frontend/screens/transactions/image_input_screen.dart';
import 'package:frontend/screens/transactions/read_entries.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/screens/transactions/voice_input_screen.dart';
import 'package:frontend/screens/transactions/voice_move_card.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:frontend/widgets/entry_form.dart';
import 'package:frontend/widgets/for_whom_picker.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';

import 'support/entry_rows_support.dart';

/// Voice and photo: entries added to what was read, by another recording or
/// photo or by typing. Nothing that is on the page goes when one of those
/// fails, and nothing is stored twice.

final _photo = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==');

Map<String, dynamic> _item(double amount, {String sub = 'Lunch', double confidence = 0.9, String kind = 'entry'}) => {
      'type': 'outflow',
      'main_category': 'Food',
      'sub_category': sub,
      'category_id': sub == 'Lunch' ? 'c-lunch' : 'c-groc',
      'date': '2026-11-10T12:00:00',
      'amount': amount,
      'currency': 'mmk',
      'confidence': confidence,
      'kind': kind,
      if (kind == 'move') ...{'account_id': 'a1', 'to_account_id': 'a2'},
    };

Map<String, dynamic> _heard(List<Map<String, dynamic>> items) =>
    {'transactions': items, 'total_count': items.length, 'overall_confidence': 0.9};

const _transcribe = 'transcribe-audio';
const _fromText = 'extract-multiple-from-text';
const _fromPhoto = 'extract-multiple-from-image';

/// The answers of the reading, by the end of its path, first to last.
final Map<String, List<FutureOr<http.Response> Function()>> _readings = {};

/// The next recording holds [items].
void _willHear(String said, List<Map<String, dynamic>> items) {
  (_readings[_transcribe] ??= []).add(() => jsonAnswer({'transcription': said, 'voice_token': 't'}));
  (_readings[_fromText] ??= []).add(() => jsonAnswer(_heard(items)));
}

/// What the server answers for a photo with no payment in it: the one entry is
/// for older apps.
final _noPayment = {..._heard([_item(0, confidence: 0)]), 'nothing_found': true};

void _willRead(FutureOr<http.Response> Function() answer) => (_readings[_fromPhoto] ??= []).add(answer);

http.Response _limit() => jsonAnswer({
      'detail': {'code': 'plan_limit_reached', 'feature': 'entry', 'message': 'Used up'}
    }, 429);

Widget _voice(List<Map<String, dynamic>> items) => TickerMode(
      enabled: false, // the mascot never stops moving while it records
      child: VoiceInputScreen(initialExtraction: MultipleExtractedTransactions.fromJson(_heard(items))),
    );

Widget _scan([Map<String, dynamic>? item]) => TickerMode(
      enabled: false,
      child: ImageInputScreen(initialExtraction: ExtractedTransactionData.fromJson(item ?? _item(100))),
    );

/// What was asked of the recorder, and the answers that are kept waiting.
final List<String> _recorder = [];
final Map<String, Completer<void>> _recorderWaits = {};

/// Lets the system read a file, outside the test's own clock: at least 20
/// turns, and on a busy computer more, until every waiting answer was asked for.
Future<void> _load(WidgetTester tester) async {
  bool asked() => _readings.values.every((answers) => answers.isEmpty);
  for (var i = 0, after = 0; i < 20 || (after < 5 && i < 500); i++) {
    if (asked()) after++;
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 20)));
    await tester.pump(i < 20 ? const Duration(milliseconds: 100) : Duration.zero);
  }
  await tester.pumpAndSettle();
}

final _addButton = find.byKey(AddAnotherButton.buttonKey);

Future<void> _openRecorder(WidgetTester tester) async {
  await tapOn(tester, _addButton);
  await tapOn(tester, find.text(en.voiceInput).last);
}

Future<void> _record(WidgetTester tester) async {
  await tapOn(tester, find.byIcon(Icons.mic_rounded));
  await tapOn(tester, find.byIcon(Icons.stop_rounded));
  await _load(tester);
}

/// Another recording, from the results.
Future<void> _recordAnother(WidgetTester tester) async {
  await _openRecorder(tester);
  await _record(tester);
}

Future<void> _pickPhoto(WidgetTester tester) async {
  await tapOn(tester, find.text(en.galleryListTileTitle));
  await _load(tester);
}

/// Another photo, from the result.
Future<void> _addPhoto(WidgetTester tester) async {
  await tapOn(tester, _addButton);
  await _pickPhoto(tester);
}

/// Another entry, typed in the entry form.
Future<void> _type(WidgetTester tester, String amount, {String sub = 'Lunch'}) async {
  await tapOn(tester, _addButton);
  await tapOn(tester, find.text(en.manualEntry));
  await typeEntry(tester, amount, sub: sub);
  await tapSave(tester);
}

Finder _card(int index) => find.byKey(ReadEntryCard.cardKey(index));
Finder _tick(int index) => find.byKey(ReadEntryCard.tickKey(index));
Finder _edit(int index) => find.byKey(ReadEntryCard.editKey(index));
Finder _on(int index, Finder what) => find.descendant(of: _card(index), matching: what);
bool _isOn(WidgetTester tester, int index) => tester.widget<IconButton>(_tick(index)).isSelected!;

final _saveButton = find.byKey(saveTickedKey);
Future<void> _save(WidgetTester tester) => tapOn(tester, _saveButton);
bool _canSave(WidgetTester tester) => tester.widget<FilledButton>(_saveButton).onPressed != null;

List<http.Request> get _singles => [
      for (final r in requests)
        if (r.method == 'POST' && r.url.path == '/api/transactions') r
    ];

List<Object?> _amounts([int save = 0]) =>
    [for (final e in bodyOf(saves[save])['transactions'] as List) (e as Map)['amount']];

final _dialog = find.byType(AlertDialog);
Future<void> _readIt(WidgetTester tester, String text) async {
  expect(find.descendant(of: _dialog, matching: find.text(text)), findsOneWidget);
  await tapOn(tester, find.descendant(of: _dialog, matching: find.byType(TextButton)));
}

void main() {
  setUpAll(loadMyanmarFont);

  setUp(() {
    startServer();
    startSaveOnceServer();
    _readings.clear();
    _recorder.clear();
    _recorderWaits.clear();
    final server = ApiService.httpClientOverride!;
    ApiService.httpClientOverride = MockClient((request) async {
      final answers = _readings[request.url.path.split('/').last];
      if (answers != null && answers.isNotEmpty) {
        requests.add(request);
        return answers.removeAt(0)();
      }
      return http.Response.fromStream(await server.send(http.Request(request.method, request.url)
        ..headers.addAll(request.headers)
        ..bodyBytes = request.bodyBytes));
    });

    final file = '${Directory.systemTemp.createTempSync('reading').path}/second.png';
    File(file).writeAsBytesSync(_photo);
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    final channels = <String, FutureOr<Object?> Function(String method)>{
      'plugins.flutter.io/image_picker': (_) => file,
      // The fonts wait for their folder for ever: they are not among the
      // assets here, and must not be fetched.
      'plugins.flutter.io/path_provider': (method) =>
          method == 'getApplicationSupportDirectory' ? Completer<Object?>().future : Directory.systemTemp.path,
      'flutter.baseflow.com/permissions/methods': (method) => method == 'requestPermissions' ? <int, int>{} : null,
      'com.llfbandit.record/messages': (method) async {
        _recorder.add(method);
        await _recorderWaits[method]?.future;
        return switch (method) { 'hasPermission' => true, 'stop' => file, _ => null };
      },
    };
    for (final MapEntry(key: name, value: answer) in channels.entries) {
      final channel = MethodChannel(name);
      messenger.setMockMethodCallHandler(channel, (call) async => answer(call.method));
      addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    }
  });

  group('voice', () {
    testWidgets('what another recording holds is added; ticks and corrections stay', (tester) async {
      await openScreen(tester, _voice([_item(100), _item(200, confidence: 0.3)]));
      expect(find.text(en.fromOneRecordingLabel), findsOneWidget);
      await tapOn(tester, _tick(0)); // not this one
      await tapOn(tester, _edit(1));
      await press(tester, '5');
      await tapSave(tester);
      _willHear('groceries three hundred', [_item(300, sub: 'Groceries'), _item(400, confidence: 0.2)]);
      await _recordAnother(tester);

      expect(find.text('"groceries three hundred"'), findsOneWidget);
      expect(find.text(en.fromOneRecordingLabel), findsNothing);
      expect(find.text('${en.foundLabel} 4 ${en.transactions}'), findsOneWidget);
      expect([for (var i = 0; i < 4; i++) _isOn(tester, i)], [false, true, true, false]);
      expect(_on(1, find.text('Ks2,005')), findsOneWidget);
      await _save(tester);
      expect(_amounts(), [2005.0, 300.0]);
      expect(find.text(en.savedTransactions(2)), findsOneWidget);
      expect(closedWith, isTrue);
    });

    for (final (name, prepare, message) in [
      (
        'can not be turned into text',
        () => (_readings[_transcribe] = [() => jsonAnswer({'detail': 'it is down'}, 503)]),
        'it is down'
      ),
      (
        'is silent',
        () => (_readings[_transcribe] = [() => jsonAnswer({'transcription': '', 'voice_token': null})]),
        en.voiceNothingHeard
      ),
      (
        'can not be read',
        () {
          _willHear('three hundred', []);
          _readings[_fromText]!.insert(0, () => jsonAnswer({'detail': 'it is down'}, 503));
        },
        'it is down'
      ),
    ]) {
      testWidgets('another recording that $name: nothing goes, and it can be tried again or left', (tester) async {
        await openScreen(tester, _voice([_item(100)]));
        await tapOn(tester, _edit(0));
        await press(tester, '5');
        await tapSave(tester);
        prepare();
        await _recordAnother(tester);
        expect(find.text(message), findsOneWidget);
        expect(_on(0, find.text('Ks1,005')), findsOneWidget);
        expect(_canSave(tester), isTrue, reason: 'what is there can be saved without it');

        // Again, and now it works.
        _readings.clear();
        _willHear('three hundred', [_item(300)]);
        final again = find.text(en.tryAgain);
        if (again.evaluate().isEmpty) {
          await _record(tester);
        } else {
          await tapOn(tester, again);
        }
        expect(find.text(message), findsNothing);
        expect(_on(1, find.text('Ks300')), findsOneWidget);
        expect(_addButton, findsOneWidget);
        await _save(tester);
        expect(_amounts(), [1005.0, 300.0]);
      });
    }

    testWidgets('a used up plan: a sheet says so, and nothing goes', (tester) async {
      await openScreen(tester, _voice([_item(100)]));
      _readings[_transcribe] = [_limit];
      await _recordAnother(tester);
      expect(find.byType(BottomSheet), findsOneWidget);
      Navigator.of(tester.element(find.byType(BottomSheet))).pop();
      await tester.pumpAndSettle();
      expect(_card(0), findsOneWidget);
      await tapOn(tester, find.byKey(VoiceInputScreen.cancelRecordingKey));
      expect(_addButton, findsOneWidget);
      await _save(tester);
      expect(_amounts(), [100.0]);
    });

    testWidgets('no Save while it is recorded; cancelled, it is not read', (tester) async {
      await openScreen(tester, _voice([_item(100)]));
      await _openRecorder(tester);
      await tapOn(tester, find.byIcon(Icons.mic_rounded));
      expect(_canSave(tester), isFalse);
      await tapOn(tester, find.byKey(VoiceInputScreen.cancelRecordingKey));
      expect(_canSave(tester), isTrue);
      expect(find.byIcon(Icons.stop_rounded), findsNothing);
      expect([for (final r in requests) if (r.url.path.endsWith(_transcribe)) r], isEmpty);
    });

    for (final (step, isMade) in [('hasPermission', false), ('start', true), ('stop', true)]) {
      testWidgets('cancelled while the recorder is busy with "$step": dropped, not read, and another can be made',
          (tester) async {
        await openScreen(tester, _voice([_item(100)]));
        await _openRecorder(tester);
        if (step == 'stop') await tapOn(tester, find.byIcon(Icons.mic_rounded));
        final wait = _recorderWaits[step] = Completer();
        await tapOn(tester, find.byIcon(step == 'stop' ? Icons.stop_rounded : Icons.mic_rounded));
        expect(_recorder.last, step);
        expect(_canSave(tester), isFalse);
        await tapOn(tester, find.byKey(VoiceInputScreen.cancelRecordingKey));
        expect(_canSave(tester), isTrue);
        wait.complete();
        await _load(tester);
        expect(_recorder.contains('start'), isMade);
        expect(_recorder.sublist(_recorder.indexOf(step) + 1), ['cancel', 'dispose']);
        expect(find.byIcon(Icons.stop_rounded), findsNothing);
        expect([for (final r in requests) if (r.url.path.endsWith(_transcribe)) r], isEmpty);

        _willHear('tea', [_item(300)]);
        await _recordAnother(tester);
        expect(_on(1, find.text('Ks300')), findsOneWidget);
      });
    }

    testWidgets('a second tap while the microphone starts does not start it twice', (tester) async {
      await openScreen(tester, _voice([_item(100)]));
      await _openRecorder(tester);
      final wait = _recorderWaits['hasPermission'] = Completer();
      await tapOn(tester, find.byIcon(Icons.mic_rounded));
      await tapOn(tester, find.byIcon(Icons.mic_rounded));
      wait.complete();
      await tester.pumpAndSettle();
      expect(_recorder.where((m) => m == 'start'), hasLength(1));
      expect(find.byIcon(Icons.stop_rounded), findsOneWidget);
    });

    testWidgets('a typed one is added, ticked; a move goes along with them', (tester) async {
      await openScreen(tester, _voice([_item(50, kind: 'move'), _item(100)]));
      await _type(tester, '700', sub: 'Groceries');
      expect(_isOn(tester, 2), isTrue);
      expect(_on(2, find.text('Groceries')), findsOneWidget);
      // The move changes nothing in the total.
      expect(find.text('-Ks800'), findsOneWidget);
      await _save(tester);
      expect(_amounts(), [100.0, 700.0]);
      expect(bodyOf(saves.single)['moves'], [
        allOf(containsPair('from_account_id', 'a1'), containsPair('to_account_id', 'a2')),
      ]);
      expect(find.text(en.savedTransactions(3)), findsOneWidget);
    });

    testWidgets('the entry form left without Save adds nothing', (tester) async {
      await openScreen(tester, _voice([_item(100)]));
      await tapOn(tester, _addButton);
      await tapOn(tester, find.text(en.manualEntry));
      expect(find.text(en.addTransactionTitle), findsOneWidget);
      await tapOn(tester, find.byTooltip(en.close));
      expect(_card(1), findsNothing);
    });

    testWidgets('more than 50 can not be saved, a move counts; unticked they can', (tester) async {
      await openScreen(tester, _voice([_item(5, kind: 'move'), for (var i = 0; i < 50; i++) _item(100)]));
      expect(find.text(en.severalFull(maxEntriesAtOnce)), findsOneWidget);
      expect(_canSave(tester), isFalse);
      await tapOn(tester, _tick(50));
      expect(find.text(en.severalFull(maxEntriesAtOnce)), findsNothing);
      // Full: no other one is offered.
      await tapOn(tester, _addButton);
      expect(find.byType(BottomSheet), findsNothing);
      expect(find.text(en.severalFull(maxEntriesAtOnce)), findsOneWidget);
      await waitForQuiet(tester);
      await _save(tester);
      expect(_amounts(), hasLength(49));
    });

    testWidgets('Start over asks first, then there is an empty page to record on', (tester) async {
      await openScreen(tester, _voice([_item(100)]));
      final startOver = find.byKey(VoiceInputScreen.startOverKey);
      await tapOn(tester, startOver);
      expect(find.text(en.discardChanges), findsOneWidget);
      await tapOn(tester, find.text(en.keepEditing));
      expect(_card(0), findsOneWidget);
      await tapOn(tester, startOver);
      await tapOn(tester, find.text(en.discard));
      expect(_card(0), findsNothing);
      _willHear('two hundred', [_item(200)]);
      await _record(tester);
      expect(_on(0, find.text('Ks200')), findsOneWidget);
      expect(_card(1), findsNothing);
      await _save(tester);
      expect(_amounts(), [200.0]);
    });
  });

  group('photo', () {
    testWidgets('one entry looks and is saved as one', (tester) async {
      await openScreen(tester, _scan());
      expect(find.byKey(ImageInputScreen.editKey), findsOneWidget);
      expect(_card(0), findsNothing);
      await _save(tester);
      expect(bodyOf(_singles.single), containsPair('amount', 100.0));
      expect(saves, isEmpty);
    });

    testWidgets('another photo and a typed one: a list, saved together', (tester) async {
      await openScreen(tester, _scan());
      _willRead(() => jsonAnswer(_heard([_item(300, sub: 'Groceries')])));
      await _addPhoto(tester);
      expect(find.byKey(ImageInputScreen.editKey), findsNothing);
      expect(_on(0, find.text('Ks100')), findsOneWidget);
      expect(_on(1, find.text('Groceries')), findsOneWidget);
      expect(_on(1, find.byType(Image)), findsOneWidget);
      await _type(tester, '700');
      expect(find.text('-Ks1,100'), findsOneWidget);
      await _save(tester);
      expect(_amounts(), [100.0, 300.0, 700.0]);
      expect(_singles, isEmpty);
      expect(find.text(en.savedTransactions(3)), findsOneWidget);
      expect(closedWith, isTrue);
    });

    testWidgets('with one ticked of several, that one is saved as one entry', (tester) async {
      await openScreen(tester, _scan());
      await _type(tester, '700');
      await tapOn(tester, _tick(1));
      await _save(tester);
      expect(bodyOf(_singles.single), containsPair('amount', 100.0));
      expect(saves, isEmpty);
    });

    testWidgets('another photo that can not be read: nothing goes; Try again sends the same one', (tester) async {
      await openScreen(tester, _scan());
      _willRead(() => jsonAnswer({'detail': 'it is down'}, 503));
      await _addPhoto(tester);
      expect(find.text('it is down'), findsOneWidget);
      expect(find.text('Ks100'), findsOneWidget);
      expect(_canSave(tester), isTrue);
      final second = Completer<http.Response>();
      _willRead(() => second.future);
      await tapOn(tester, find.byKey(const ValueKey('receipt-retry')));
      expect(_canSave(tester), isFalse, reason: 'it is being read');
      expect(find.text('it is down'), findsNothing);
      second.complete(jsonAnswer(_heard([_item(300)])));
      await tester.pumpAndSettle();
      expect(_on(1, find.text('Ks300')), findsOneWidget);
    });

    testWidgets('or it is dropped, and the first one is saved', (tester) async {
      await openScreen(tester, _scan());
      _willRead(() => jsonAnswer({'detail': 'it is down'}, 503));
      await _addPhoto(tester);
      await tapOn(tester, find.byKey(ImageInputScreen.dropPhotoKey));
      expect(find.text('it is down'), findsNothing);
      expect(_addButton, findsOneWidget);
      await _save(tester);
      expect(bodyOf(_singles.single), containsPair('amount', 100.0));
    });

    testWidgets('another photo with no payment in it: it says so, and nothing goes; a different one can be given',
        (tester) async {
      await openScreen(tester, _scan());
      _willRead(() => jsonAnswer(_noPayment));
      await _addPhoto(tester);
      expect(find.text(en.noPaymentInPhoto), findsOneWidget);
      expect(find.text('Ks100'), findsOneWidget);
      expect(_card(1), findsNothing, reason: 'no entry of 0');
      expect(find.byKey(const ValueKey('receipt-retry')), findsNothing, reason: 'the same photo holds nothing again');
      expect(_canSave(tester), isTrue);
      _willRead(() => jsonAnswer(_heard([_item(300)])));
      await tapOn(tester, find.byKey(ImageInputScreen.insteadPhotoKey));
      await _pickPhoto(tester);
      expect(find.text(en.noPaymentInPhoto), findsNothing);
      expect(_on(0, find.text('Ks100')), findsOneWidget);
      expect(_on(1, find.text('Ks300')), findsOneWidget);
      expect(_card(2), findsNothing);
    });

    testWidgets('a different photo with no payment in it replaces nothing, and can be left', (tester) async {
      await openScreen(tester, _scan());
      _willRead(() => jsonAnswer(_heard([_item(300)])));
      await _addPhoto(tester);
      _willRead(() => jsonAnswer(_noPayment));
      await tapOn(tester, find.byKey(ImageInputScreen.otherPhotoKey(1)));
      await _pickPhoto(tester);
      expect(find.text(en.noPaymentInPhoto), findsOneWidget);
      expect(_on(1, find.text('Ks300')), findsOneWidget);
      await tapOn(tester, find.byKey(ImageInputScreen.dropPhotoKey));
      expect(find.text(en.noPaymentInPhoto), findsNothing);
      expect(_on(1, find.text('Ks300')), findsOneWidget);
      expect(_addButton, findsOneWidget);
      // A different one, from the note, still takes the place of the same entry.
      _willRead(() => jsonAnswer(_noPayment));
      await tapOn(tester, find.byKey(ImageInputScreen.otherPhotoKey(1)));
      await _pickPhoto(tester);
      _willRead(() => jsonAnswer(_heard([_item(500)])));
      await tapOn(tester, find.byKey(ImageInputScreen.insteadPhotoKey));
      await _pickPhoto(tester);
      expect(_on(0, find.text('Ks100')), findsOneWidget);
      expect(_on(1, find.text('Ks500')), findsOneWidget);
      expect(_card(2), findsNothing);
    });

    for (final (language, size, text) in [
      ('en', const Size(320, 568), 2.0),
      ('my', const Size(320, 568), 2.0),
      ('my', const Size(360, 640), 1.0),
    ]) {
      testWidgets('the note of a photo with no payment fits: $language ${size.width}, text x$text', (tester) async {
        final l = language == 'my' ? my : en;
        await openScreen(tester, _scan(), locale: Locale(language), size: size, text: text);
        _willRead(() => jsonAnswer(_noPayment));
        await tapOn(tester, _addButton);
        await tapOn(tester, find.text(l.galleryListTileTitle));
        await _load(tester);
        expect(find.text(l.noPaymentInPhoto), findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('a used up plan: a sheet says so, and nothing goes', (tester) async {
      await openScreen(tester, _scan());
      _willRead(_limit);
      await _addPhoto(tester);
      Navigator.of(tester.element(find.byType(BottomSheet))).pop();
      await tester.pumpAndSettle();
      expect(find.text('Ks100'), findsOneWidget);
      expect(_addButton, findsOneWidget);
      expect(_canSave(tester), isTrue);
    });

    testWidgets('a different photo replaces its own entry alone, once it is read', (tester) async {
      await openScreen(tester, _scan());
      _willRead(() => jsonAnswer(_heard([_item(300)])));
      await _addPhoto(tester);
      await _type(tester, '700');
      expect(find.byKey(ImageInputScreen.otherPhotoKey(2)), findsNothing, reason: 'it was typed');

      Future<void> another(FutureOr<http.Response> Function() answer) async {
        _willRead(answer);
        await tapOn(tester, find.byKey(ImageInputScreen.otherPhotoKey(1)));
        await _pickPhoto(tester);
      }

      await another(() => jsonAnswer({'detail': 'it is down'}, 503));
      expect(_on(1, find.text('Ks300')), findsOneWidget, reason: 'nothing to put in its place');
      await another(() => jsonAnswer(_heard([_item(500)])));
      expect(_on(0, find.text('Ks100')), findsOneWidget);
      expect(_on(1, find.text('Ks500')), findsOneWidget);
      expect(_on(2, find.text('Ks700')), findsOneWidget);
      expect(_card(3), findsNothing);
    });

    testWidgets('one that is being read can be cancelled; its late answer is ignored', (tester) async {
      await openScreen(tester, _scan());
      for (final late in [() => jsonAnswer(_heard([_item(300)])), _limit]) {
        final answer = Completer<http.Response>();
        _willRead(() => answer.future);
        await _addPhoto(tester);
        expect(_canSave(tester), isFalse);
        await tapOn(tester, find.byKey(ImageInputScreen.dropPhotoKey));
        expect(_canSave(tester), isTrue);
        expect(_addButton, findsOneWidget);
        answer.complete(late());
        await tester.pumpAndSettle();
        expect(find.byType(BottomSheet), findsNothing);
        expect(find.text('Ks300'), findsNothing);
      }
      await _save(tester);
      expect(bodyOf(_singles.single), containsPair('amount', 100.0));
    });

    testWidgets('an entry whose photo is being replaced can not be corrected meanwhile, the others can',
        (tester) async {
      bool isBusy(int index) => tester
          .widget<ReadEntryCard>(find.ancestor(of: _card(index), matching: find.byType(ReadEntryCard)))
          .busy;
      await openScreen(tester, _scan());
      _willRead(() => jsonAnswer(_heard([_item(300)])));
      await _addPhoto(tester);
      final answer = Completer<http.Response>();
      _willRead(() => answer.future);
      await tapOn(tester, find.byKey(ImageInputScreen.otherPhotoKey(1)));
      await _pickPhoto(tester);
      expect(isBusy(1), isTrue);
      expect(isBusy(0), isFalse);
      expect(tester.widget<IconButton>(_tick(1)).onPressed, isNull);
      await tester.ensureVisible(_on(1, find.byType(AccountPickerField)));
      await tester.pumpAndSettle();
      await tester.tap(_on(1, find.byType(AccountPickerField)), warnIfMissed: false);
      await tester.tap(_on(1, find.text('Ks300')), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(find.byType(BottomSheet), findsNothing);
      expect(find.byType(AlertDialog), findsNothing);
      expect(find.byType(AddTransactionScreen), findsNothing);

      // Cancelled: it is as it was, and can be corrected again.
      await tapOn(tester, find.byKey(ImageInputScreen.dropPhotoKey));
      answer.complete(jsonAnswer(_heard([_item(500)])));
      await tester.pumpAndSettle();
      expect(_on(1, find.text('Ks300')), findsOneWidget);
      expect(isBusy(1), isFalse);
    });

    group('a payment history', () {
      final history = [_item(300), _item(500, confidence: 0.4), _item(0, confidence: 0), _item(300)];

      testWidgets('is one card for each payment, under their one photo; what is unsure or has no amount is not ticked',
          (tester) async {
        await openScreen(tester, _scan());
        _willRead(() => jsonAnswer(_heard(history)));
        await _addPhoto(tester);
        expect(find.text(en.entriesCount(5)), findsOneWidget);
        expect([for (var i = 0; i < 5; i++) _isOn(tester, i)], [true, true, false, false, true]);
        expect(_card(5), findsNothing);
        expect(find.byType(Image), findsOneWidget);
        expect(find.descendant(of: find.byType(ReadEntryCard), matching: find.byType(Image)), findsNothing);
        expect(find.byKey(ImageInputScreen.otherPhotoKey(1)), findsOneWidget);
        expect(tester.getTopLeft(find.byType(Image)).dy, lessThan(tester.getTopLeft(_card(1)).dy));
        expect(tester.getTopLeft(find.byType(Image)).dy, greaterThan(tester.getTopLeft(_card(0)).dy));
        // Two that look the same are two payments.
        expect(_canSave(tester), isTrue);
        await _save(tester);
        expect(_amounts(), [100.0, 300.0, 300.0]);
        expect(closedWith, isTrue);
      });

      testWidgets('alone on the page: it takes the place of the first photo, and is saved together', (tester) async {
        _willRead(() => jsonAnswer(_heard([_item(100)])));
        _willRead(() => jsonAnswer(_heard([_item(300), _item(500)])));
        await openScreen(tester, ImageInputScreen(initialPhoto: XFile.fromData(_photo, path: 'one.png')));
        await _load(tester);
        await tapOn(tester, find.text(en.chooseDifferentImageButton));
        await _pickPhoto(tester);
        expect(find.byKey(ImageInputScreen.editKey), findsNothing);
        expect(_on(0, find.text('Ks300')), findsOneWidget);
        expect(_on(1, find.text('Ks500')), findsOneWidget);
        expect(_card(2), findsNothing);
        await _save(tester);
        expect(_amounts(), [300.0, 500.0]);
        expect(_singles, isEmpty);
      });

      testWidgets('a different photo replaces all of them, and nothing else, once it is read', (tester) async {
        bool isBusy(int index) => tester
            .widget<ReadEntryCard>(find.ancestor(of: _card(index), matching: find.byType(ReadEntryCard)))
            .busy;
        await openScreen(tester, _scan());
        _willRead(() => jsonAnswer(_heard([_item(300), _item(500)])));
        await _addPhoto(tester);
        await _type(tester, '700');
        final answer = Completer<http.Response>();
        _willRead(() => jsonAnswer({'detail': 'it is down'}, 503));
        _willRead(() => answer.future);
        await tapOn(tester, find.byKey(ImageInputScreen.otherPhotoKey(1)));
        await _pickPhoto(tester);
        expect(find.text(en.entriesCount(4)), findsOneWidget, reason: 'nothing to put in their place');
        await tapOn(tester, find.byKey(const ValueKey('receipt-retry')));
        expect([for (var i = 0; i < 4; i++) isBusy(i)], [false, true, true, false]);
        answer.complete(jsonAnswer(_heard([_item(900)])));
        await tester.pumpAndSettle();
        expect(_on(0, find.text('Ks100')), findsOneWidget);
        expect(_on(1, find.text('Ks900')), findsOneWidget);
        expect(_on(1, find.byType(Image)), findsOneWidget, reason: 'one from its photo has it on its card');
        expect(_on(2, find.text('Ks700')), findsOneWidget);
        expect(_card(3), findsNothing);
      });

      testWidgets('a card says who it was, when, and why it is unsure, ticked or not', (tester) async {
        await openScreen(tester, _scan());
        final day = AppDates.full(tester.element(find.byType(ImageInputScreen)), DateTime(2026, 11, 10));
        _willRead(() => jsonAnswer(_heard([
              {..._item(300), 'description': 'Ma Hla'},
              {..._item(500, confidence: 0.4), 'description': 'Shwe Taxi', 'reasoning': 'The date is cut off.'},
            ])));
        await _addPhoto(tester);
        expect(_isOn(tester, 2), isFalse);
        expect(_on(1, find.text('Ma Hla')), findsOneWidget);
        for (final text in ['Shwe Taxi', 'The date is cut off.', day]) {
          expect(_on(2, find.text(text)), findsOneWidget, reason: text);
        }
        expect(_on(2, find.byType(AccountPickerField)), findsNothing);
      });

      testWidgets('leaving asks, also when nothing was corrected', (tester) async {
        _willRead(() => jsonAnswer(_heard([_item(300), _item(500)])));
        await openScreen(tester, ImageInputScreen(initialPhoto: XFile.fromData(_photo, path: 'one.png')));
        await _load(tester);
        await tester.tap(find.byTooltip(en.goBack));
        await tester.pumpAndSettle();
        expect(find.text(en.discardChanges), findsOneWidget);
      });

      testWidgets('as many as one photo can give: it says that there may be more', (tester) async {
        for (final (count, says) in [(maxFromOnePhoto - 1, findsNothing), (maxFromOnePhoto, findsOneWidget)]) {
          _willRead(() => jsonAnswer(_heard([for (var i = 0; i < count; i++) _item(300)])));
          await openScreen(tester, ImageInputScreen(key: UniqueKey(), initialPhoto: XFile.fromData(_photo, path: 'one.png')));
          await _load(tester);
          expect(find.text(en.onePhotoFull(maxFromOnePhoto)), says, reason: '$count');
        }
      });

      testWidgets('replacing all of them can be cancelled, and a used up plan leaves them', (tester) async {
        await openScreen(tester, _scan());
        _willRead(() => jsonAnswer(_heard([_item(300), _item(500)])));
        await _addPhoto(tester);
        final answer = Completer<http.Response>();
        _willRead(() => answer.future);
        await tapOn(tester, find.byKey(ImageInputScreen.otherPhotoKey(1)));
        await _pickPhoto(tester);
        await tapOn(tester, find.byKey(ImageInputScreen.dropPhotoKey));
        answer.complete(jsonAnswer(_heard([_item(900)])));
        await tester.pumpAndSettle();
        expect(find.text('Ks900'), findsNothing);
        _willRead(_limit);
        await tapOn(tester, find.byKey(ImageInputScreen.otherPhotoKey(1)));
        await _pickPhoto(tester);
        Navigator.of(tester.element(find.byType(BottomSheet))).pop();
        await tester.pumpAndSettle();
        await _save(tester);
        expect(_amounts(), [100.0, 300.0, 500.0]);
      });

      // An overflow fails the test by itself.
      for (final language in ['en', 'my']) {
        testWidgets('fits a small phone with large text ($language)', (tester) async {
          _willRead(() => jsonAnswer(_heard([
                for (var i = 0; i < maxFromOnePhoto; i++)
                  {
                    ..._item(123456789012, confidence: i.isEven ? 0.9 : 0.4),
                    'description': 'Daw Khin Myo Myint Aung (Shwe Pyi Thar)',
                    'reasoning': 'It looks like money moved between your own accounts.',
                  },
              ])));
          await openScreen(tester, ImageInputScreen(initialPhoto: XFile.fromData(_photo, path: 'one.png')),
              locale: Locale(language), size: const Size(320, 568), text: 2);
          await _load(tester);
          expect(_card(maxFromOnePhoto - 1), findsOneWidget);
          expect(tester.takeException(), isNull);
        });
      }

      testWidgets('a photo of one is ticked, however unsure', (tester) async {
        await openScreen(tester, _scan());
        _willRead(() => jsonAnswer(_heard([_item(300, confidence: 0.2)])));
        await _addPhoto(tester);
        expect(_isOn(tester, 1), isTrue);
      });
    });

    testWidgets('family: several only from the wallet, and it says that the own account is not used', (tester) async {
      await openScreen(tester, _scan(), family: FakeFamily(), mode: BookMode.family);
      await chooseAccount(tester, 'a1');
      expect(find.byKey(WalletOnlyNote.noteKey), findsNothing);
      await _type(tester, '700');
      expect(find.text(en.severalFromWallet('Cash')), findsOneWidget);
      expect(_on(0, find.text(en.accountFamilyWallet)), findsOneWidget);
      await _save(tester);
      for (final e in bodyOf(saves.single)['transactions'] as List) {
        expect(e, containsPair('account_id', familyWalletId));
      }
    });

    testWidgets('family: one alone still can be paid from an own account', (tester) async {
      await openScreen(tester, _scan(), family: FakeFamily(), mode: BookMode.family);
      await chooseAccount(tester, 'a1');
      await _type(tester, '700');
      await tapOn(tester, _tick(1));
      expect(find.byKey(WalletOnlyNote.noteKey), findsNothing);
      await _save(tester);
      expect(bodyOf(_singles.single), containsPair('account_id', 'a1'));
    });
  });

  // What is the same on both pages.
  for (final (name, page) in [('voice', () => _voice([_item(100)])), ('photo', () => _scan())]) {
    group('$name: after a try without an answer', () {
      testWidgets('an entry that was added since is not lost, and nothing is stored twice', (tester) async {
        await openScreen(tester, page());
        losesAnswers = 1;
        await _save(tester);
        expect(stored, [100]);
        await _type(tester, '700');
        await _save(tester);
        await _readIt(tester, en.severalStillUnsaved);
        expect(closedWith, notClosed);
        expect(_on(0, find.byType(SentBeforeNote)), findsOneWidget);
        expect(find.byType(SentBeforeNote), findsOneWidget);
        // Without the one that is marked.
        await tapOn(tester, _tick(0));
        await _save(tester);
        expect(stored, [100, 700]);
        expect(closedWith, isTrue);
      });

      testWidgets('nor one of another reading: it goes on with the same key', (tester) async {
        await openScreen(tester, page());
        losesAnswers = 1;
        await _save(tester);
        if (name == 'voice') {
          _willHear('three hundred', [_item(300)]);
          await _recordAnother(tester);
        } else {
          _willRead(() => jsonAnswer(_heard([_item(300)])));
          await _addPhoto(tester);
        }
        await _save(tester);
        await _readIt(tester, en.severalStillUnsaved);
        expect(stored, [100]);
        expect(_on(0, find.byType(SentBeforeNote)), findsOneWidget);
        await tapOn(tester, _tick(0));
        losesAnswers = 1;
        await _save(tester);
        await _save(tester);
        expect(stored, [100, 300]);
        expect(closedWith, isTrue);
      });

      testWidgets('the one that was sent unticked: the other is saved, also when the first try was stored',
          (tester) async {
        await openScreen(tester, page());
        losesAnswers = 1;
        await _save(tester);
        await _type(tester, '700');
        await tapOn(tester, _tick(0));
        await _save(tester);
        await _readIt(tester, en.severalStillUnsaved);
        await _save(tester);
        expect(stored, [100, 700]);
      });

      testWidgets('nothing changed: closed as saved', (tester) async {
        await openScreen(tester, page());
        losesAnswers = 1;
        await _save(tester);
        expect(find.text(en.saveMaybeStored), findsOneWidget);
        await _save(tester);
        expect(_dialog, findsNothing);
        expect(stored, [100]);
        expect(closedWith, isTrue);
      });

      testWidgets('corrected since: it stays, says so, and the card is marked', (tester) async {
        await openScreen(tester, page());
        losesAnswers = 1;
        await _save(tester);
        await tapOn(tester, name == 'voice' ? _edit(0) : find.byKey(ImageInputScreen.editKey));
        await press(tester, '0');
        await tapSave(tester);
        await _save(tester);
        await _readIt(tester, en.oneStillUnsaved);
        expect(closedWith, notClosed);
        expect(find.text('Ks1,000'), findsWidgets);
        expect(find.byType(SentBeforeNote), findsOneWidget);
        expect(stored, [100]);
      });
    });

    group('$name: which book', () {
      Widget opened(BookMode? book) => TickerMode(
            enabled: false,
            child: name == 'voice'
                ? VoiceInputScreen(
                    book: book, initialExtraction: MultipleExtractedTransactions.fromJson(_heard([_item(100)])))
                : ImageInputScreen(book: book, initialExtraction: ExtractedTransactionData.fromJson(_item(100))),
          );
      BookMode other(BookMode mode) => mode == BookMode.family ? BookMode.personal : BookMode.family;
      Future<void> appGoesTo(WidgetTester tester, BookMode mode) async {
        // What the app root does on a change (closing the pages) is not here.
        await Provider.of<BookModeProvider>(tester.element(_addButton), listen: false).setMode(mode);
        await tester.pumpAndSettle();
      }

      /// Types one, and checks that the form is in [book], then saves both.
      Future<void> typeAndSave(WidgetTester tester, BookMode book, {Future<void> Function()? meanwhile}) async {
        final toFamily = book == BookMode.family;
        await tapOn(tester, _addButton);
        await tapOn(tester, find.text(en.manualEntry));
        void isIn() {
          expect(
              find.descendant(
                  of: find.byKey(AddTransactionScreen.bookChipKey, skipOffstage: false),
                  matching: find.text(en.addingToBook(toFamily ? 'Aung family' : en.bookPersonal), skipOffstage: false),
                  skipOffstage: false),
              findsOneWidget);
          expect(find.byKey(ForWhomPicker.rowKey, skipOffstage: false), toFamily ? findsOneWidget : findsNothing);
        }

        isIn();
        // The book is the page's.
        await tester.ensureVisible(find.byKey(AddTransactionScreen.bookChipKey, skipOffstage: false));
        await tester.tap(find.byKey(AddTransactionScreen.bookChipKey), warnIfMissed: false);
        await tester.pumpAndSettle();
        isIn();
        await typeEntry(tester, '700');
        if (toFamily) {
          await tapOn(tester, find.byKey(ForWhomPicker.rowKey));
          await tapOn(tester, find.byKey(ForWhomPicker.memberKey('m2')));
          await tapOn(tester, find.byKey(ForWhomPicker.doneKey));
        }
        await meanwhile?.call();
        isIn();
        await tapSave(tester);
        await _save(tester);
        expect(saves.single.headers['X-Book'], toFamily ? 'family' : null);
        final sent = bodyOf(saves.single)['transactions'] as List;
        expect([for (final e in sent) (e as Map)['amount']], [100.0, 700.0]);
        for (final e in sent) {
          expect(e, containsPair('account_id', toFamily ? familyWalletId : 'a1'));
        }
        expect((sent.last as Map)['for_whom'], toFamily ? ['m2'] : null);
      }

      testWidgets('what is typed starts in the currency of its book, not of the app\'s', (tester) async {
        for (final (book, currency) in [(BookMode.family, Currency.usd), (BookMode.personal, Currency.mmk)]) {
          await openScreen(tester, opened(book), family: FakeFamily(currency: Currency.usd), mode: other(book));
          await tapOn(tester, _addButton);
          await tapOn(tester, find.text(en.manualEntry));
          expect(tester.widget<CurrencyButton>(find.byType(CurrencyButton)).currency, currency);
        }
      });

      for (final app in BookMode.values) {
        testWidgets('opened for the ${other(app).name} book while the app shows the ${app.name} one', (tester) async {
          await openScreen(tester, opened(other(app)), family: FakeFamily(), mode: app);
          await typeAndSave(tester, other(app));
        });

        testWidgets('opened in the ${app.name} book of the app, which changes while something is typed',
            (tester) async {
          await openScreen(tester, opened(null), family: FakeFamily(), mode: app);
          final books = Provider.of<BookModeProvider>(tester.element(_addButton), listen: false);
          await typeAndSave(tester, app, meanwhile: () async {
            await books.setMode(other(app));
            await tester.pumpAndSettle();
          });
        });

        testWidgets('opened for the ${app.name} book, and the app changes before something is typed', (tester) async {
          for (final given in [null, app]) {
            requests.clear();
            await openScreen(tester, opened(given), family: FakeFamily(), mode: app);
            await appGoesTo(tester, other(app));
            await typeAndSave(tester, app);
          }
        });
      }
    });

    testWidgets('$name: leaving asks once something was added', (tester) async {
      await openScreen(tester, page());
      await _type(tester, '700');
      await tester.tap(find.byTooltip(en.goBack));
      await tester.pumpAndSettle();
      expect(find.text(en.discardChanges), findsOneWidget);
      await tapOn(tester, find.text(en.keepEditing));
      expect(_card(1), findsOneWidget);
      await tester.tap(find.byTooltip(en.goBack));
      await tester.pumpAndSettle();
      await tapOn(tester, find.text(en.discard));
      expect(closedWith, isNull);
    });

    // An overflow fails the test by itself.
    for (final (language, size, text, dark) in [
      ('en', const Size(320, 568), 1.0, false),
      ('my', const Size(320, 568), 1.0, true),
      ('en', const Size(320, 568), 2.0, true),
      ('my', const Size(320, 568), 2.0, false),
      ('en', const Size(360, 640), 2.0, false),
      ('my', const Size(360, 640), 2.0, true),
    ]) {
      testWidgets('$name fits: $language ${size.width}x${size.height}, text x$text${dark ? ', dark' : ''}',
          (tester) async {
        final l = language == 'my' ? my : en;
        await openScreen(tester, page(),
            locale: Locale(language), size: size, text: text, theme: dark ? ThemeData.dark() : null);
        expect(tester.takeException(), isNull);
        await tapOn(tester, _addButton);
        expect(tester.takeException(), isNull);
        await tapOn(tester, find.text(l.manualEntry));
        await press(tester, '123456789012');
        await chooseCategory(tester, language == 'my' ? 'ဟင်းသီးဟင်းရွက်နှင့် အိမ်သုံးကုန်' : 'Groceries');
        await tapSave(tester);
        expect(_card(1), findsOneWidget);
        // Another reading that fails.
        await tapOn(tester, _addButton);
        if (name == 'voice') {
          _readings[_transcribe] = [() => jsonAnswer({'detail': 'it is down'}, 503)];
          await tapOn(tester, find.text(l.voiceInput).last);
          await _record(tester);
        } else {
          _willRead(() => jsonAnswer({'detail': 'it is down'}, 503));
          await tapOn(tester, find.text(l.galleryListTileTitle));
          await _load(tester);
        }
        expect(find.text('it is down'), findsOneWidget);
        expect(tester.takeException(), isNull);
        losesAnswers = 1;
        await tapOn(tester, find.byKey(saveTickedKey));
        await tapOn(tester, _tick(1));
        await tapOn(tester, find.byKey(saveTickedKey));
        await tapOn(tester, find.descendant(of: _dialog, matching: find.byType(TextButton)));
        expect(find.byType(SentBeforeNote), findsNWidgets(2));
        expect(tester.takeException(), isNull);
      });
    }
  }

  for (final (name, open) in [
    ('voice', (WidgetTester tester) => openScreen(tester, _voice([_item(100), _item(200, confidence: 0.3)]))),
    (
      'photo',
      (WidgetTester tester) async {
        await openScreen(tester, _scan());
        _willRead(() => jsonAnswer(_heard([_item(200)])));
        await _addPhoto(tester);
        await tapOn(tester, _tick(1));
      }
    ),
  ]) {
    testWidgets('$name: every card has a button to correct it, ticked or not', (tester) async {
      await open(tester);
      expect([_isOn(tester, 0), _isOn(tester, 1)], [true, false]);
      for (var i = 0; i < 2; i++) {
        expect(find.descendant(of: _edit(i), matching: find.text(en.editDetailsButton)), findsOneWidget);
      }
      await tapOn(tester, _edit(1));
      // It isn't stored there, so the form doesn't say Save.
      final form = find.byType(AddTransactionScreen);
      Finder inForm(String text) => find.descendant(of: form, matching: find.text(text));
      expect(inForm(en.editDetailsButton), findsOneWidget);
      expect(inForm(en.updateReadEntry), findsOneWidget);
      expect(inForm(en.save), findsNothing);
      await press(tester, '5');
      await tapSave(tester);
      expect(form, findsNothing);
      expect(saves, isEmpty);
      expect(_on(1, find.text('Ks2,005')), findsOneWidget);
      expect(_on(0, find.text('Ks100')), findsOneWidget);
      expect(_isOn(tester, 1), isTrue, reason: 'corrected: it is to be saved');

      // The card itself does the same.
      await tapOn(tester, _on(0, find.text('Lunch')));
      expect(inForm(en.updateReadEntry), findsOneWidget);
      await tapSave(tester);

      await tapOn(tester, _addButton);
      await tapOn(tester, find.text(en.manualEntry));
      expect(inForm(en.addToReadEntries), findsOneWidget);
      expect(inForm(en.save), findsNothing);
    });
  }

  for (final (language, l, three) in [('en', en, 'Save 3 entries'), ('my', my, 'စာရင်း 3 ခု သိမ်းဆည်းရန်')]) {
    for (final (name, page) in [('voice', () => _voice([_item(100), _item(200)])), ('photo', () => _scan(_item(100)))]) {
      testWidgets('$name: Save says how many are ticked ($language)', (tester) async {
        Finder saveSays(String text) => find.descendant(of: _saveButton, matching: find.text(text));
        await openScreen(tester, page(), locale: Locale(language));
        if (name == 'photo') {
          expect(saveSays(l.saveTransactionButton), findsOneWidget, reason: 'only one');
          _willRead(() => jsonAnswer(_heard([_item(200)])));
          await tapOn(tester, _addButton);
          await tapOn(tester, find.text(l.galleryListTileTitle));
          await _load(tester);
        }
        expect(saveSays(l.saveTickedButton(2)), findsOneWidget);
        await tapOn(tester, _tick(0));
        expect(saveSays(l.saveTransactionButton), findsOneWidget);
        await tapOn(tester, _tick(1));
        expect(saveSays(l.saveTransactionButton), findsOneWidget);
        expect(_canSave(tester), isFalse, reason: 'none');
        await tapOn(tester, _tick(0));
        await tapOn(tester, _tick(1));
        await tapOn(tester, _addButton);
        await tapOn(tester, find.text(l.manualEntry));
        await press(tester, '700');
        await chooseCategory(tester, language == 'my' ? 'ဟင်းသီးဟင်းရွက်နှင့် အိမ်သုံးကုန်' : 'Groceries');
        await tapSave(tester);
        expect(saveSays(three), findsOneWidget);
        await _save(tester);
        expect(_amounts(), [100.0, 200.0, 700.0]);
      });
    }
  }

  testWidgets('in dark mode the card that is not ticked sinks behind the ticked ones', (tester) async {
    final dark = ThemeData.dark().copyWith(cardTheme: const CardThemeData(color: AppTheme.darkCard));
    await openScreen(tester, _voice([_item(100), _item(200), _item(50, kind: 'move')]), theme: dark);
    Color? paper(Finder card) => (tester
            .widgetList<Ink>(find.descendant(of: card, matching: find.byType(Ink)))
            .first
            .decoration as BoxDecoration?)
        ?.color;
    final move = find.byKey(VoiceMoveCard.cardKey(2));
    expect([paper(_card(0)), paper(_card(1)), paper(move)], List.filled(3, AppTheme.darkCard));
    await tapOn(tester, _tick(0));
    await tapOn(tester, find.byKey(VoiceMoveCard.tickKey(2)));
    expect(paper(_card(1)), AppTheme.darkCard);
    for (final off in [_card(0), move]) {
      expect(paper(off)!.computeLuminance(), lessThan(AppTheme.darkCard.computeLuminance()));
    }
  });

  testWidgets('a move shows that its amount and date can be corrected', (tester) async {
    await openScreen(tester, _voice([_item(100, kind: 'move')]));
    final move = find.byKey(VoiceMoveCard.cardKey(0));
    expect(find.descendant(of: move, matching: find.byIcon(Icons.edit_rounded)), findsNWidgets(2));
  });

  testWidgets('voice: a marked move says so as well', (tester) async {
    await openScreen(tester, _voice([_item(50, kind: 'move')]));
    losesAnswers = 1;
    await _save(tester);
    await _type(tester, '700');
    await _save(tester);
    await _readIt(tester, en.severalStillUnsaved);
    expect(find.descendant(of: find.byKey(VoiceMoveCard.cardKey(0)), matching: find.byType(SentBeforeNote)),
        findsOneWidget);
    expect(find.byType(SentBeforeNote), findsOneWidget);
  });

  testWidgets('opened from the entries list: how many were saved is said once', (tester) async {
    await openScreen(tester, const TransactionsListScreen());
    await tester.tap(find.byType(FloatingActionButton));
    await tester.pumpAndSettle();
    await tapOn(tester, find.text(en.scanReceipt));
    _willRead(() => jsonAnswer(_heard([_item(300)])));
    await tapOn(tester, find.text(en.tapToAddImagePlaceholder));
    // The mascot moves until the photo is read.
    await tester.tap(find.text(en.galleryListTileTitle));
    await _load(tester);
    await _type(tester, '700');
    await _save(tester);
    expect(find.byType(ImageInputScreen), findsNothing);
    expect(find.text(en.savedTransactions(2)), findsOneWidget);
    await waitForQuiet(tester);
    expect(find.text(en.transactionAdded), findsNothing);
    expect(stored, [300, 700]);
  });

  testWidgets('a typed entry starts from an empty form, without anything but the entry', (tester) async {
    await openScreen(tester, _scan(_item(100)));
    await tapOn(tester, _addButton);
    await tapOn(tester, find.text(en.manualEntry));
    expect(amountShown(tester), '0');
    expect(find.byTooltip(en.speakItTooltip), findsNothing);
    expect(find.text(en.repeatLabel), findsNothing);
    expect(find.byKey(AccountPickerField.fieldKey), findsNothing, reason: 'its card has it');
    await press(tester, '5');
    await tapOn(tester, find.byTooltip(en.close));
    expect(find.text(en.discardChanges), findsOneWidget);
  });
}
