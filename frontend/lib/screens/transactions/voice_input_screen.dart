import 'dart:typed_data';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/plan_limit_sheet.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';
import 'package:record/record.dart';
import 'package:path_provider/path_provider.dart';
import 'package:permission_handler/permission_handler.dart';
import '../../services/api_service.dart';
import '../../models/voice_image_models.dart';
import 'read_entries.dart';
import 'voice_extraction.dart';
import 'voice_move_card.dart';
import 'voice_retry_hint.dart';

/// A reading as the screen takes it in: a move can't be dated after today (as
/// in Move money), so one heard with a later date is today's. Entries keep theirs.
MultipleExtractedTransactions _withoutFutureMoves(MultipleExtractedTransactions data) {
  final now = DateTime.now();
  final tomorrow = DateTime(now.year, now.month, now.day + 1);
  return data.copyWith(transactions: [
    for (final t in data.transactions) t.isMove && !t.date.isBefore(tomorrow) ? t.copyWith(date: now) : t,
  ]);
}

/// A finished recording; the extension of [filename] tells the server its format.
typedef VoiceRecording = ({Uint8List bytes, String filename});

class VoiceInputScreen extends StatefulWidget {
  const VoiceInputScreen({super.key, this.book, this.initialExtraction, this.initialRecording});

  /// The book the entries go to when it isn't the app's current one (New
  /// entry's book chip was flipped); null: the current book. Sent as that
  /// one request's `X-Book`; the app's mode never changes.
  final BookMode? book;

  /// Tests: starts with these entries read, as if a recording had been.
  @visibleForTesting
  final MultipleExtractedTransactions? initialExtraction;

  /// Tests: reads this recording, as if it had just been made.
  @visibleForTesting
  final VoiceRecording? initialRecording;

  /// Item [index]'s card: tapping it opens the entry form to correct it.
  static Key itemKey(int index) => ReadEntryCard.cardKey(index);

  /// Item [index]'s tick: ticks / unticks it for saving.
  static Key tickKey(int index) => ReadEntryCard.tickKey(index);

  /// "Start over", and what closes the recorder under the results.
  static const Key startOverKey = ValueKey('voice-start-over');
  static const Key cancelRecordingKey = ValueKey('voice-recording-cancel');

  @override
  _VoiceInputScreenState createState() => _VoiceInputScreenState();
}

class _VoiceInputScreenState extends State<VoiceInputScreen> with SaveGuard, EntriesSave, ReadEntries {
  /// The recorder of the recording that is being made, from the tap on the
  /// microphone on. Each has its own: one that was cancelled while the
  /// microphone was starting or stopping finds that it is not wanted any more.
  AudioRecorder? _recorder;
  bool _isRecording = false;
  bool _isStopping = false;
  bool _isProcessing = false;

  /// What was said in the recording that is being read.
  String? _transcribedText;

  /// The recording that could not be turned into text; "Try again" sends the
  /// same one (the server counts only a transcript it gave).
  VoiceRecording? _unheard;

  /// The transcript and voice token of the recording whose extraction has not
  /// succeeded yet; set only while a retry is possible.
  VoiceExtraction? _extraction;

  /// The recordings that were read into [entries]; the transcript is null only
  /// in tests.
  final List<({String? transcript, MultipleExtractedTransactions data})> _readings = [];

  /// The recorder is open under the results, to add to them.
  bool _addsRecording = false;
  final GlobalKey _recorderKey = GlobalKey();

  /// The round button: the microphone, or stop while it records.
  final GlobalKey _buttonKey = GlobalKey();

  /// What went wrong with the recording, beside the recorder. What was read
  /// before it stays.
  String? _error;

  /// Name sent with the upload; the extension tells the backend the format.
  String _recordingFilename = 'recording.wav';

  /// Spoken language picked by the user: null = Auto (backend detects),
  /// 'en' or 'my'. Deliberately independent of the UI language.
  String? _spokenLanguage;

  @override
  BookMode? get givenBook => widget.book;

  /// The recorder is in use: what is on the page isn't all there is yet.
  bool get _isBusy => _recorder != null || _isProcessing;

  @override
  void initState() {
    super.initState();
    final initial = widget.initialExtraction;
    if (initial != null) {
      _takeIn(null, initial);
      _loadAccounts();
      return;
    }
    final recording = widget.initialRecording;
    if (recording != null) {
      _transcribe(recording);
      return;
    }
    _requestPermissions();
  }

  /// Adds what was read to the entries that are there.
  void _takeIn(String? transcript, MultipleExtractedTransactions reading) {
    final data = _withoutFutureMoves(reading);
    if (_readings.isNotEmpty) isChanged = true;
    _readings.add((transcript: transcript, data: data));
    holdBook();
    final added = [
      // An item the AI is unsure of starts unticked: the person ticks it after checking it.
      for (final t in data.transactions) HeldEntry(t, isOn: t.confidence >= minPreselectedConfidence),
    ];
    entries.addAll(added);
    justRead = added;
  }

  /// A move card names its accounts, so they are read once a reading is here.
  void _loadAccounts() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final accounts = Provider.of<AccountProvider?>(context, listen: false);
      if (accounts != null && !accounts.loaded && !accounts.isLoading) accounts.load();
    });
  }

  Future<void> _requestPermissions() async {
    // The browser prompts for the microphone itself when recording starts.
    if (PlatformInfo.isWeb) return;
    await Permission.microphone.request();
  }

  bool _isWanted(AudioRecorder recorder) => mounted && identical(_recorder, recorder);

  /// Lets go of the recorder, and drops what it has recorded or is starting to.
  void _dropRecorder() {
    final recorder = _recorder;
    _recorder = null;
    _isRecording = false;
    _isStopping = false;
    if (recorder == null) return;
    // They wait for the start or stop that is under way.
    recorder
        .cancel()
        .catchError((Object e) => debugPrint('Error cancelling the recording: $e'))
        .whenComplete(recorder.dispose)
        .catchError((Object e) => debugPrint('Error closing the recorder: $e'));
  }

  Future<void> _startRecording() async {
    if (_recorder != null) return; // the microphone is starting
    final localizations = AppLocalizations.of(context);
    final recorder = AudioRecorder();
    setState(() => _recorder = recorder);
    try {
      final allowed = await recorder.hasPermission();
      if (!_isWanted(recorder)) return;
      if (allowed) {
        final AudioEncoder encoder;
        final String path;
        if (PlatformInfo.isWeb) {
          // Records in the browser; stop() returns a blob URL.
          encoder = await recorder.isEncoderSupported(AudioEncoder.wav)
              ? AudioEncoder.wav
              : AudioEncoder.opus;
          path = '';
          _recordingFilename =
              encoder == AudioEncoder.wav ? 'recording.wav' : 'recording.webm';
        } else {
          final directory = await getTemporaryDirectory();
          encoder = AudioEncoder.wav;
          path = '${directory.path}/recording_${DateTime.now().millisecondsSinceEpoch}.wav';
          _recordingFilename = 'recording.wav';
        }

        if (!_isWanted(recorder)) return;
        await recorder.start(
          RecordConfig(
            encoder: encoder,
            sampleRate: 16000,
            numChannels: 1,
          ),
          path: path,
        );
        if (!_isWanted(recorder)) return;

        setState(() {
          _isRecording = true;
          _error = null;
          _transcribedText = null;
          _extraction = null;
          _unheard = null;
        });
        // He came above the button and moved it down.
        showOnScreen(_addsRecording ? _recorderKey : _buttonKey);
      } else {
        setState(() {
          _dropRecorder();
          // The browser said no (blocked or dismissed): say so instead of
          // leaving the button looking dead.
          if (PlatformInfo.isWeb) {
            _error = localizations.microphoneAccessDenied;
            _unheard = null;
          }
        });
      }
    } catch (e) {
      if (!_isWanted(recorder)) return;
      setState(() {
        _dropRecorder();
        _error = '${localizations.errorStartRecording} ${e.toString()}';
        _unheard = null;
      });
    }
  }

  Future<void> _stopRecording() async {
    final recorder = _recorder;
    if (recorder == null || _isStopping) return;
    _isStopping = true;
    final localizations = AppLocalizations.of(context);
    try {
      final path = await recorder.stop();
      if (!_isWanted(recorder)) return;
      // XFile reads both an Android file path and a web blob URL.
      final bytes = path == null ? null : await XFile(path).readAsBytes();
      if (!_isWanted(recorder)) return;
      setState(_dropRecorder);
      if (bytes != null) await _transcribe((bytes: bytes, filename: _recordingFilename));
    } catch (e) {
      if (!_isWanted(recorder)) return;
      setState(() {
        _dropRecorder();
        _error = '${localizations.errorStopRecording} ${e.toString()}';
      });
    }
  }

  /// Step 1 of a voice entry: turns [recording] into text, then reads it.
  Future<void> _transcribe(VoiceRecording recording) async {
    // Only hint the speech-to-text model when the user explicitly chose the
    // spoken language; "Auto" (null) lets the backend detect it.
    final language = _spokenLanguage;
    setState(() {
      _isProcessing = true;
      _error = null;
      _unheard = null;
    });
    if (_addsRecording) showOnScreen(_recorderKey, ScrollPositionAlignmentPolicy.keepVisibleAtStart);

    try {
      final transcription = await ApiService.transcribeAudio(
        recording.bytes,
        filename: recording.filename,
        language: language,
      );
      if (!mounted) return;

      // A silent recording is not an entry (nothing was used up): say so
      // instead of asking the AI to read an empty text.
      if (transcription.isSilent) {
        setState(() {
          _error = AppLocalizations.of(context).voiceNothingHeard;
          _isProcessing = false;
        });
        return;
      }

      // Kept (with the voice token) so a failed extraction can be retried
      // without recording again.
      final extraction = VoiceExtraction(transcription);
      setState(() {
        _transcribedText = extraction.transcript;
        _extraction = extraction;
      });

      // Step 2: Extract multiple transaction data. The voice token goes back
      // with the exact transcript, so the whole voice entry is one use.
      await _runExtraction(extraction);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        // A plan limit is explained by the sheet below, not by the error box.
        _error = e is PlanLimitException
            ? null
            : e.toString().replaceAll('Exception: ', '');
        _unheard = VoiceExtraction.canRetryAfter(e) ? recording : null;
        _isProcessing = false;
      });
      await handlePlanLimitError(context, e);
    }
  }

  /// "Try again" after a failed step 1: the same recording.
  void _retryTranscription() {
    final recording = _unheard;
    if (recording != null && !_isProcessing) _transcribe(recording);
  }

  /// Step 2 of a voice entry: reads the transcript into transactions. A failure
  /// that is not a plan refusal keeps [_extraction] so "Try again" can repeat
  /// it with the same transcript and voice token (no new recording, no second
  /// entry used).
  Future<void> _runExtraction(VoiceExtraction extraction) async {
    try {
      final extractedData = await extraction.extract();
      if (!mounted || !identical(_extraction, extraction)) return;

      noteNewReading();
      setState(() {
        _takeIn(extraction.transcript, extractedData);
        _transcribedText = null;
        _isProcessing = false;
        _extraction = null;
        _addsRecording = false;
      });
      _loadAccounts();
    } catch (e) {
      if (!mounted || !identical(_extraction, extraction)) return;
      final retryable = VoiceExtraction.canRetryAfter(e);
      setState(() {
        // A plan limit is explained by the sheet below, not by the error box.
        _error = retryable ? e.toString().replaceAll('Exception: ', '') : null;
        _isProcessing = false;
        if (!retryable) _extraction = null;
      });
      await handlePlanLimitError(context, e);
    }
  }

  /// "Try again" after a failed extraction: the same transcript and voice token.
  Future<void> _retryExtraction() async {
    final extraction = _extraction;
    if (extraction == null || _isProcessing) return;
    setState(() {
      _isProcessing = true;
      _error = null;
    });
    await _runExtraction(extraction);
  }

  /// Opens the recorder under the results: what is heard is added to them.
  void _openRecorder() {
    setState(() {
      _addsRecording = true;
      _transcribedText = null;
      _error = null;
      justRead = null;
    });
    showOnScreen(_recorderKey);
  }

  /// Closes it again; what is being recorded, or could not be read, is dropped.
  void _closeRecorder() {
    setState(() {
      _dropRecorder();
      _addsRecording = false;
      _transcribedText = null;
      _extraction = null;
      _unheard = null;
      _error = null;
    });
  }

  /// The first ticked move that can't be saved yet (see [voiceMoveProblem]).
  VoiceMoveProblem? _moveProblem({bool listen = true}) {
    final accounts = Provider.of<AccountProvider?>(context, listen: listen);
    for (final HeldEntry(:data) in ticked) {
      if (!data.isMove) continue;
      final problem = voiceMoveProblem(accounts, data);
      if (problem != null) return problem;
    }
    return null;
  }

  /// Correct a move's date (Move money's picker and range).
  Future<void> _pickMoveDate(HeldEntry entry) async {
    final bounds = DatePickerBounds.clamped(
      initialDate: entry.data.date,
      firstDate: DateTime(2000),
      lastDate: DateTime.now(),
    );
    final picked = await showDatePicker(
      context: context,
      initialDate: bounds.initialDate,
      firstDate: bounds.firstDate,
      lastDate: bounds.lastDate,
    );
    if (picked != null) changeEntry(entry, (m) => m.copyWith(date: pickedDay(picked, m.date)));
  }

  Future<void> _saveAllTransactions() async {
    final problem = _moveProblem(listen: false);
    if (problem != null) {
      setState(() => saveError = voiceMoveMessage(AppLocalizations.of(context), problem));
      return;
    }
    // A move is sent with the sides that its card shows.
    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    for (final entry in ticked.where((entry) => entry.data.isMove)) {
      final sides = voiceMoveSides(accounts, entry.data);
      entry.data = entry.data.copyWith(accountId: sides.from, toAccountId: sides.to);
    }
    // One call for the entries and the moves, also for one alone.
    await saveTicked(together: true);
  }

  /// Back to an empty page; asks first when there is something on it.
  Future<void> _startOver() async {
    if (entries.isNotEmpty && !await confirmDiscardChanges(context)) return;
    if (!mounted) return;
    setState(() {
      entries.clear();
      _readings.clear();
      isChanged = false;
      saveError = null;
    });
    _closeRecorder();
  }

  @override
  void dispose() {
    _dropRecorder();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // Voice entry is open to every plan (with an allowance) unless the owner
    // left it out of this plan.
    final entryLocked =
        context.watch<PlanProvider>().isLocked(PlanFeature.entry);
    final localizations = AppLocalizations.of(context);
    final hasResults = _readings.isNotEmpty;

    return FormGuard(
      saving: isSaving,
      hasChanges: isChanged || (entries.isNotEmpty && _isBusy),
      leaveResult: leaveResult,
      child: Scaffold(
      appBar: AppBar(
        leading: IconButton(
          tooltip: localizations.goBack,
          icon: Icon(Icons.arrow_back_rounded),
          onPressed: () => Navigator.maybePop(context),
        ),
        title: Text(localizations.voiceInputTitle, style: TextStyle(fontSize: 18)),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
          child: Column(
            children: [
              if (entryLocked && !hasResults) _buildLockedUpsell(localizations),

              if (!entryLocked || hasResults) ...[
                PlanUsageLine(feature: PlanFeature.entry, tappable: !_isBusy),
                SizedBox(height: 16),
                hasResults ? _buildExtractedResults(localizations) : _buildRecordingArea(localizations),
              ],

              if (hasResults && saveError != null) ReadErrorBox(saveError!),
              if (!hasResults && _error != null) _buildRecordingError(localizations),
            ],
          ),
        ),
      ),
      ),
    );
  }

  /// What went wrong with the recording, and "Try again" where that can help.
  Widget _buildRecordingError(AppLocalizations localizations) => ReadErrorBox(
        _error!,
        children: [
          if (_unheard != null && !_isProcessing) ...[
            SizedBox(height: 8),
            FilledButton.icon(
              key: const ValueKey('voice-recording-retry'),
              onPressed: _retryTranscription,
              icon: Icon(Icons.refresh_rounded),
              label: Text(localizations.tryAgain),
            ),
          ],
          // The recording was transcribed but reading it failed: retry with
          // the same transcript, no new recording. The "no extra entry"
          // promise is made only while the voice token is valid.
          if (_extraction != null && !_isProcessing) ...[
            VoiceRetryHint(extraction: _extraction!),
            SizedBox(height: 8),
            FilledButton.icon(
              key: const ValueKey('voice-extraction-retry'),
              onPressed: _retryExtraction,
              icon: Icon(Icons.refresh_rounded),
              label: Text(localizations.tryAgain),
            ),
          ],
        ],
      );

  Widget _buildLockedUpsell(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      margin: const EdgeInsets.only(top: 8),
      decoration: BoxDecoration(color: scheme.tertiaryContainer, borderRadius: BorderRadius.circular(16)),
      child: Column(
        children: [
          Icon(Icons.star_rounded, color: scheme.tertiary, size: 32),
          SizedBox(height: 12),
          Text(
            localizations.planFeatureLockedTitle,
            style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold, color: scheme.onTertiaryContainer),
          ),
          SizedBox(height: 8),
          Text(
            localizations.planUpgradeDescVoice,
            style: TextStyle(fontSize: 14, color: scheme.onTertiaryContainer),
            textAlign: TextAlign.center,
          ),
          SizedBox(height: 16),
          FilledButton.icon(
            onPressed: () => Navigator.pushNamed(context, '/subscription'),
            style: FilledButton.styleFrom(backgroundColor: scheme.tertiary),
            icon: Icon(Icons.upgrade_rounded),
            label: Text(localizations.upgradeNowButton),
          ),
        ],
      ),
    );
  }

  /// Optional spoken-language toggle (Auto / English / မြန်မာ), default Auto.
  Widget _buildSpokenLanguagePicker(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    final enabled = !_isRecording && !isSaving;
    final options = <(String?, String)>[
      (null, localizations.voiceLanguageAuto),
      ('en', localizations.voiceLanguageEnglish),
      ('my', localizations.voiceLanguageMyanmar),
    ];
    return Column(
      children: [
        Text(
          localizations.voiceSpokenLanguageLabel,
          style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
        ),
        SizedBox(height: 8),
        Wrap(
          alignment: WrapAlignment.center,
          spacing: 8,
          runSpacing: 8,
          children: options.map((option) {
            final (code, label) = option;
            return ChoiceChip(
              // On the web the Myanmar glyphs come from a fallback font whose
              // line box is taller than the chip, so the label was cut off and
              // faded at the bottom. An explicit line height fixes the box.
              // Left alone on Android, which renders it fine.
              label: Text(
                label,
                style: PlatformInfo.isWeb ? const TextStyle(height: 1.2) : null,
              ),
              selected: _spokenLanguage == code,
              onSelected: enabled ? (_) => setState(() => _spokenLanguage = code) : null,
            );
          }).toList(),
        ),
      ],
    );
  }

  /// The microphone; Ko Toe Pwar listening above the stop button while it
  /// records; and in its place, him writing down what was said.
  Widget _buildRecordingArea(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    final mascotSize = _addsRecording ? 140.0 : 260.0;
    return Column(
      children: [
        // As wide as the page, so that all of it is in the middle.
        const SizedBox(width: double.infinity),
        if (_isProcessing)
          MascotWait(
            pose: MascotPose.aibuddyHappy,
            motion: MascotMotion.checklist,
            title: localizations.mascotWritingDown,
            subtitle: localizations.mascotCheckBeforeSaving,
            size: mascotSize,
          )
        else ...[
          if (_isRecording) ..._buildListening(localizations, mascotSize),
          GestureDetector(
            key: _buttonKey,
            onTap: isSaving ? null : (_isRecording ? _stopRecording : _startRecording),
            child: Container(
              width: _isRecording ? 88 : 132,
              height: _isRecording ? 88 : 132,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: _isRecording ? scheme.error : scheme.primary,
                boxShadow: [
                  BoxShadow(
                    color: (_isRecording ? scheme.error : scheme.primary).withValues(alpha: 0.35),
                    blurRadius: 20,
                    spreadRadius: 4,
                  ),
                ],
              ),
              child: Icon(
                _isRecording ? Icons.stop_rounded : Icons.mic_rounded,
                size: _isRecording ? 36 : 52,
                color: Colors.white,
                semanticLabel:
                    _isRecording ? localizations.recordingStatus : localizations.tapToRecordStatus.split('\n').first,
              ),
            ),
          ),
          SizedBox(height: 20),
          Text(
            _isRecording ? localizations.recordingStatus : localizations.tapToRecordStatus,
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
            textAlign: TextAlign.center,
          ),
          SizedBox(height: 20),
          _buildSpokenLanguagePicker(localizations),
          SizedBox(height: 24),
        ],

        if (_transcribedText != null) ...[
          SizedBox(height: 20),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: Theme.of(context).cardTheme.color,
              borderRadius: BorderRadius.circular(16),
              boxShadow: [BoxShadow(color: const Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(Icons.graphic_eq_rounded, color: AppTheme.accentFor(context), size: 18),
                    SizedBox(width: 8),
                    Text(
                      localizations.transcriptionTitle,
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant),
                    ),
                  ],
                ),
                SizedBox(height: 8),
                Text('"$_transcribedText"', style: TextStyle(fontSize: 14, height: 1.5)),
              ],
            ),
          ),
        ],
      ],
    );
  }

  /// Not read out: the microphone would hear it.
  List<Widget> _buildListening(AppLocalizations localizations, double size) {
    // "You can describe multiple transactions", under "Tap to start recording".
    final hint = localizations.tapToRecordStatus.split('\n').skip(1).join('\n');
    return [
      Mascot(
        MascotPose.aibuddyHappy,
        motion: MascotMotion.earflap,
        loop: true,
        size: mascotSizeFor(context, size),
      ),
      SizedBox(height: 16),
      Text(
        localizations.mascotListening,
        textAlign: TextAlign.center,
        style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, height: 1.4),
      ),
      if (hint.isNotEmpty) ...[
        SizedBox(height: 6),
        Text(
          hint,
          textAlign: TextAlign.center,
          style: TextStyle(fontSize: 13, height: 1.5, color: Theme.of(context).colorScheme.onSurfaceVariant),
        ),
      ],
      SizedBox(height: 24),
    ];
  }

  Widget _buildExtractedResults(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    final missingAmount = ticked.any((entry) => entry.data.needsAmount);
    final moveProblem = _moveProblem();
    final moveMessage = voiceMoveMessage(localizations, moveProblem);
    // Nothing was added to what the one recording held.
    final only = _readings.length == 1 && entries.length == _readings.single.data.transactions.length
        ? _readings.single.data
        : null;
    final done = buildReadDone();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final (index, (:transcript, data: _)) in _readings.indexed)
          if (transcript != null)
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(14),
              // He, under the last one, takes no more room than his own height.
              margin: EdgeInsets.only(bottom: done != null && index == _readings.length - 1 ? 6 : 14),
              decoration: BoxDecoration(
                color: Theme.of(context).cardTheme.color,
                borderRadius: BorderRadius.circular(14),
                boxShadow: [BoxShadow(color: const Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(Icons.graphic_eq_rounded, color: AppTheme.accentFor(context), size: 16),
                      SizedBox(width: 8),
                      Text(localizations.whatYouSaidLabel, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant)),
                    ],
                  ),
                  SizedBox(height: 6),
                  Text('"$transcript"', style: TextStyle(fontSize: 13, height: 1.5)),
                ],
              ),
            ),

        if (done == null)
          const SizedBox.shrink()
        else
          Padding(padding: const EdgeInsets.only(bottom: 8), child: done),
        SizedBox(
          width: double.infinity,
          child: Wrap(
            crossAxisAlignment: WrapCrossAlignment.end,
            alignment: WrapAlignment.spaceBetween,
            spacing: 8,
            children: [
              Text(
                '${localizations.foundLabel} ${entries.length} ${entries.length > 1 ? localizations.transactions : localizations.transactionSingularLabel}',
                style: Theme.of(context).textTheme.titleMedium,
              ),
              if (only != null)
                Text(localizations.fromOneRecordingLabel, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant)),
            ],
          ),
        ),
        if (only != null) ...[
          SizedBox(height: 6),
          Text(
            '${localizations.confidenceLabel} ${(only.overallConfidence * 100).toStringAsFixed(0)}%',
            style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
          ),
        ],
        for (final (transcript: _, :data) in _readings)
          if (data.analysis != null) ...[
            SizedBox(height: 6),
            Text(data.analysis!, style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant)),
          ],
        SizedBox(height: 10),

        if (_readings.any((reading) => reading.data.transactions.length > 1))
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(12),
            margin: const EdgeInsets.only(bottom: 12),
            decoration: BoxDecoration(color: scheme.tertiaryContainer, borderRadius: BorderRadius.circular(14)),
            child: Text(
              localizations.multipleSpendsWarning,
              style: TextStyle(fontSize: 12, color: scheme.onTertiaryContainer, height: 1.5),
            ),
          ),

        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Text(
            localizations.tapEntryToCorrectHint,
            style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
          ),
        ),

        for (final (index, entry) in entries.indexed)
          if (entry.data.isMove)
            VoiceMoveCard(
              key: VoiceMoveCard.cardKey(index),
              index: index,
              item: entry.data,
              isOn: entry.isOn,
              isMarked: isMarked(entry),
              busy: isSaving,
              onTick: () => tickEntry(entry),
              onAmount: () => enterAmount(entry),
              onFrom: (id) => changeEntry(
                entry,
                (m) => m.copyWith(accountId: id, toAccountId: m.toAccountId == id ? null : m.toAccountId),
              ),
              onTo: (id) => changeEntry(entry, (m) => m.copyWith(toAccountId: id)),
              onDate: () => _pickMoveDate(entry),
            )
          else
            ReadEntryCard(
              index: index,
              entry: entry,
              isMarked: isMarked(entry),
              busy: isSaving,
              isFamilyBook: toFamilyBook,
              // Saved as a batch, which makes no family payments (Ruling F-I1).
              walletOnly: true,
              onEdit: () => editEntry(entry),
              onAmount: () => enterAmount(entry),
              onTick: () => tickEntry(entry),
              onAccount: (id) => changeEntry(entry, (e) => e.copyWith(accountId: id)),
            ),

        if (_addsRecording) ...[
          Container(
            key: _recorderKey,
            width: double.infinity,
            padding: const EdgeInsets.fromLTRB(12, 24, 12, 8),
            margin: const EdgeInsets.only(bottom: 10),
            decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(16)),
            child: Column(
              children: [
                _buildRecordingArea(localizations),
                if (_error != null) _buildRecordingError(localizations),
                TextButton(
                  key: VoiceInputScreen.cancelRecordingKey,
                  // Once sent it counts, whatever becomes of it.
                  onPressed: isSaving || _isProcessing ? null : _closeRecorder,
                  child: Text(localizations.dialogCancel),
                ),
              ],
            ),
          ),
        ] else ...[
          AddAnotherButton(
            onPressed: isSaving
                ? null
                : () => addAnother([
                      (
                        icon: Icons.mic_rounded,
                        title: localizations.voiceInput,
                        subtitle: localizations.speakYourTransaction,
                        onTap: _openRecorder,
                      ),
                    ]),
          ),
          SizedBox(height: 10),
        ],

        SelectedTotalBar(voiceSelectedTotal([for (final entry in ticked) entry.data])),

        SizedBox(height: 16),
        if (missingAmount) SaveBlockedText(localizations.amountNeededBeforeSaving),
        if (isOverfull) SaveBlockedText(localizations.severalFull(maxEntriesAtOnce)),
        if (moveMessage != null) ...[
          SaveBlockedText(moveMessage),
          if (moveProblem == VoiceMoveProblem.accountsUnavailable)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: TextButton.icon(
                key: const ValueKey('voice-accounts-retry'),
                onPressed: () => Provider.of<AccountProvider?>(context, listen: false)?.load(),
                icon: const Icon(Icons.refresh_rounded),
                label: Text(localizations.tryAgain),
              ),
            ),
        ],
        SizedBox(
          width: double.infinity,
          child: FilledButton(
            key: saveTickedKey,
            onPressed: (isSaving || _isBusy || ticked.isEmpty || missingAmount || isOverfull || moveProblem != null)
                ? null
                : () => guardSave(_saveAllTransactions),
            child: showsSpinner
                ? SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                : Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (moveProblem == VoiceMoveProblem.accountsLoading) ...[
                        SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2, color: scheme.onSurfaceVariant),
                        ),
                        const SizedBox(width: 8),
                      ],
                      Flexible(child: Text(localizations.saveTickedButton(ticked.length))),
                    ],
                  ),
          ),
        ),
        SizedBox(height: 8),
        TextButton(
          key: VoiceInputScreen.startOverKey,
          onPressed: isSaving || _isBusy ? null : _startOver,
          child: Text(localizations.startOver),
        ),
      ],
    );
  }
}
