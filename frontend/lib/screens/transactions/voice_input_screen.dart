import 'package:frontend/utils/money.dart';
import 'dart:convert';
import 'dart:typed_data';
import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/date_picker_bounds.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart';
import 'package:frontend/widgets/plan_limit_sheet.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/widgets/status_pill.dart';
import 'package:provider/provider.dart';
import 'package:record/record.dart';
import 'package:path_provider/path_provider.dart';
import 'package:permission_handler/permission_handler.dart';
import '../../services/api_service.dart';
import '../../providers/transaction_provider.dart';
import '../../models/voice_image_models.dart';
import 'add_transaction_screen.dart';
import 'voice_extraction.dart';
import 'voice_move_card.dart';
import 'voice_retry_hint.dart';
import 'package:intl/intl.dart';

/// The "Selected total" line: inflows minus outflows of the entries in
/// [selected]. A move is not spending or income, so it never counts.
///
/// In one currency it's the app's money format ("-Ks5,700", "+$15.50").
/// Mixed currencies can't share a symbol, so it's the plain number
/// ("+15.50"), with no sign once it rounds to zero ("0.00", not "-0.00").
String voiceSelectedTotal(List<ExtractedTransactionData> selected) {
  selected = [for (final t in selected) if (!t.isMove) t];
  double total = 0;
  for (final t in selected) {
    total += t.type == TransactionType.inflow ? t.amount : -t.amount;
  }
  final currencies = selected.map((t) => t.currency).toSet();
  if (currencies.length == 1) return formatMoney(total, currencies.first, showPlus: true);

  final number = _mixedTotalFormat.format(total.abs());
  if (number == _mixedTotalFormat.format(0)) return number;
  return '${total < 0 ? '-' : '+'}$number';
}

final _mixedTotalFormat = NumberFormat('#,##0.00', 'en_US');

/// The AI's confidence an item needs to start ticked; below it the person ticks it after checking it.
const double minPreselectedConfidence = 0.5;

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
  static Key itemKey(int index) => ValueKey('voice-item-$index');

  /// Item [index]'s tick: ticks / unticks it for saving.
  static Key tickKey(int index) => ValueKey('voice-item-tick-$index');

  @override
  _VoiceInputScreenState createState() => _VoiceInputScreenState();
}

/// What one save of the page sends.
typedef _Batch = ({List<ExtractedTransactionData> entries, List<ExtractedTransactionData> moves});

class _VoiceInputScreenState extends State<VoiceInputScreen>
    with TickerProviderStateMixin, SaveGuard {
  final AudioRecorder _audioRecorder = AudioRecorder();
  bool _isRecording = false;
  bool _isProcessing = false;
  String? _transcribedText;

  /// The recording that could not be turned into text; "Try again" sends the
  /// same one (the server counts only a transcript it gave).
  VoiceRecording? _unheard;

  /// The transcript and voice token of the recording whose extraction has not
  /// succeeded yet; set only while a retry is possible.
  VoiceExtraction? _extraction;
  MultipleExtractedTransactions? _extractedData;
  List<bool> _selected = [];
  String? _error;

  /// Name sent with the upload; the extension tells the backend the format.
  String _recordingFilename = 'recording.wav';

  /// Spoken language picked by the user: null = Auto (backend detects),
  /// 'en' or 'my'. Deliberately independent of the UI language.
  String? _spokenLanguage;

  late AnimationController _pulseController;
  late Animation<double> _pulseAnimation;

  @override
  void initState() {
    super.initState();
    _pulseController = AnimationController(
      duration: Duration(milliseconds: 1000),
      vsync: this,
    )..repeat(reverse: true);
    _pulseAnimation = Tween<double>(begin: 1.0, end: 1.15).animate(
      CurvedAnimation(parent: _pulseController, curve: Curves.easeInOut),
    );
    final initial = widget.initialExtraction;
    if (initial != null) {
      _extractedData = _withoutFutureMoves(initial);
      _selected = [for (final t in initial.transactions) t.confidence >= minPreselectedConfidence];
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

  /// [VoiceInputScreen.book] when it differs from the app's current book.
  BookMode? get _bookOverride {
    final book = widget.book;
    return book != null && book != ApiService.bookMode ? book : null;
  }

  Future<void> _startRecording() async {
    final localizations = AppLocalizations.of(context);
    try {
      if (await _audioRecorder.hasPermission()) {
        final AudioEncoder encoder;
        final String path;
        if (PlatformInfo.isWeb) {
          // Records in the browser; stop() returns a blob URL.
          encoder = await _audioRecorder.isEncoderSupported(AudioEncoder.wav)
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

        await _audioRecorder.start(
          RecordConfig(
            encoder: encoder,
            sampleRate: 16000,
            numChannels: 1,
          ),
          path: path,
        );
        if (!mounted) return;

        setState(() {
          _isRecording = true;
          _error = null;
          _transcribedText = null;
          _extraction = null;
          _unheard = null;
          _extractedData = null;
          _selected = [];
        });
      } else if (PlatformInfo.isWeb) {
        // The browser said no (blocked or dismissed): say so instead of
        // leaving the button looking dead.
        if (!mounted) return;
        setState(() {
          _error = localizations.microphoneAccessDenied;
          _unheard = null;
        });
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = '${localizations.errorStartRecording} ${e.toString()}';
        _unheard = null;
      });
    }
  }

  Future<void> _stopRecording() async {
    final localizations = AppLocalizations.of(context);
    try {
      final path = await _audioRecorder.stop();
      if (!mounted) return;

      setState(() {
        _isRecording = false;
        _isProcessing = path != null;
      });

      if (path != null) {
        // XFile reads both an Android file path and a web blob URL.
        final bytes = await XFile(path).readAsBytes();
        if (!mounted) return;
        await _transcribe((bytes: bytes, filename: _recordingFilename));
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = '${localizations.errorStopRecording} ${e.toString()}';
        _isRecording = false;
        _isProcessing = false;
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

      renewSaveKey();
      setState(() {
        _extractedData = _withoutFutureMoves(extractedData);
        // An item the AI is unsure of starts unticked: the person ticks it after checking it.
        _selected = [for (final t in extractedData.transactions) t.confidence >= minPreselectedConfidence];
        _isProcessing = false;
        _extraction = null;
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

  List<ExtractedTransactionData> get _selectedTransactions {
    if (_extractedData == null) return [];
    final list = <ExtractedTransactionData>[];
    for (var i = 0; i < _extractedData!.transactions.length; i++) {
      if (i < _selected.length && _selected[i]) list.add(_extractedData!.transactions[i]);
    }
    return list;
  }

  /// The first ticked move that can't be saved yet (see [voiceMoveProblem]).
  VoiceMoveProblem? _moveProblem({bool listen = true}) {
    final accounts = Provider.of<AccountProvider?>(context, listen: listen);
    for (final t in _selectedTransactions) {
      if (!t.isMove) continue;
      final problem = voiceMoveProblem(accounts, t);
      if (problem != null) return problem;
    }
    return null;
  }

  /// The book the items go to is the family's (a wallet to pay from).
  bool get _toFamilyBook =>
      (widget.book ?? ApiService.bookMode) == BookMode.family &&
      Provider.of<FamilyProvider?>(context, listen: false) != null;

  void _updateItem(int index, ExtractedTransactionData Function(ExtractedTransactionData) change) {
    final data = _extractedData;
    if (data == null || index >= data.transactions.length) return;
    final updated = List<ExtractedTransactionData>.of(data.transactions);
    updated[index] = change(updated[index]);
    setState(() => _extractedData = data.copyWith(transactions: updated));
  }

  /// Enter or correct the amount of item [index] (required when the AI
  /// couldn't read it — the backend rejects amount <= 0).
  Future<void> _enterAmount(int index) async {
    final data = _extractedData;
    if (data == null || index >= data.transactions.length) return;
    final item = data.transactions[index];
    final amount = await showAmountEntryDialog(
      context,
      currency: item.currency,
      initialAmount: item.amount,
    );
    if (amount == null || !mounted || !identical(_extractedData, data)) return;
    final updated = List<ExtractedTransactionData>.of(data.transactions);
    updated[index] = item.copyWith(amount: amount);
    setState(() {
      _extractedData = data.copyWith(transactions: updated);
      if (index < _selected.length) _selected[index] = true;
    });
  }

  /// Correct a move's date (Move money's picker and range).
  Future<void> _pickMoveDate(int index) async {
    final data = _extractedData;
    if (data == null || index >= data.transactions.length) return;
    final bounds = DatePickerBounds.clamped(
      initialDate: data.transactions[index].date,
      firstDate: DateTime(2000),
      lastDate: DateTime.now(),
    );
    final picked = await showDatePicker(
      context: context,
      initialDate: bounds.initialDate,
      firstDate: bounds.firstDate,
      lastDate: bounds.lastDate,
    );
    if (picked == null || !mounted || !identical(_extractedData, data)) return;
    _updateItem(index, (m) => m.copyWith(date: picked));
  }

  /// Correct item [index] in the full entry form (type, category, date,
  /// currency, note, amount, for whom). Its Save brings the corrected item
  /// back, ticked; closing it changes nothing.
  Future<void> _editItem(int index) async {
    final data = _extractedData;
    if (data == null || index >= data.transactions.length || isSaving) return;
    final edited = await Navigator.push<ExtractedTransactionData>(
      context,
      MaterialPageRoute(
        builder: (_) => AddTransactionScreen(draft: data.transactions[index], draftBook: widget.book),
      ),
    );
    if (edited == null || !mounted || !identical(_extractedData, data)) return;
    final updated = List<ExtractedTransactionData>.of(data.transactions);
    updated[index] = edited;
    setState(() {
      _extractedData = data.copyWith(transactions: updated);
      if (index < _selected.length) _selected[index] = true;
    });
  }

  /// The accounts that [items] name, in order: what the app may fill in by itself.
  String _accountsOf(List<ExtractedTransactionData> items) =>
      jsonEncode([for (final t in items) [t.accountId, t.toAccountId]]);

  /// The ticked items as they are sent; null when the person did not add an
  /// account that they need.
  Future<_Batch?> _batch(List<ExtractedTransactionData> selected) async {
    // Each entry's account: the one read or picked, else the default (a
    // currency with no account asks for one first). In the family book only
    // the wallet: batch-create makes no family payments (Ruling F-I1).
    final entries = <ExtractedTransactionData>[];
    final toFamily = _toFamilyBook;
    final data = _extractedData!;
    final named = List<ExtractedTransactionData>.of(data.transactions);
    for (var i = 0; i < named.length; i++) {
      final t = named[i];
      if (t.isMove || i >= _selected.length || !_selected[i]) continue;
      final account = await AccountPickerField.idForSave(
        context,
        currency: t.currency,
        isFamilyBook: toFamily,
        selectedId: t.accountId,
        isIncome: t.type == TransactionType.inflow,
        walletOnly: true,
      );
      if (!mounted || !account.proceed) return null;
      entries.add(named[i] = t.copyWith(accountId: account.id));
    }
    // They stay the choice, and stay what the page shows.
    if (identical(_extractedData, data)) {
      setState(() => _extractedData = data.copyWith(transactions: named));
    }
    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    final moves = [
      for (final t in selected.where((t) => t.isMove))
        t.copyWith(
          accountId: voiceMoveSides(accounts, t).from,
          toAccountId: voiceMoveSides(accounts, t).to,
        ),
    ];
    return (entries: entries, moves: moves);
  }

  Future<void> _saveAllTransactions() async {
    if (_extractedData == null) return;
    final selected = _selectedTransactions;
    if (selected.isEmpty) return;
    if (selected.any((t) => t.needsAmount)) {
      setState(() => _error = AppLocalizations.of(context).amountNeededBeforeSaving);
      return;
    }
    final problem = _moveProblem(listen: false);
    if (problem != null) {
      setState(() => _error = voiceMoveMessage(AppLocalizations.of(context), problem));
      return;
    }

    setState(() => _error = null);

    final typed = jsonEncode([
      for (final t in selected)
        [t.kind, t.copyWith(accountId: null).toJson()],
    ]);
    final picked = _accountsOf(selected);
    final request = tries.sentFor<_Batch>(typed, picked) ?? await _batch(selected);
    if (request == null || !mounted) return;
    final accounts = Provider.of<AccountProvider?>(context, listen: false);

    try {
      // One call for the entries and the moves; all or nothing.
      await ApiService.batchCreateTransactions(
          transactions: request.entries, moves: request.moves, bookOverride: _bookOverride, saveKey: saveKey);
      if (!mounted) return;
      accounts?.load(); // the balances moved

      // Refresh transaction list and balance (of the current book, whichever
      // book the entries went to)
      final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);
      final localizations = AppLocalizations.of(context);
      final messenger = ScaffoldMessenger.of(context);
      await transactionProvider.fetchTransactions();
      await transactionProvider.fetchBalance();

      // Show success message
      messenger.showSnackBar(
        SnackBar(content: Text('${localizations.successfullySavedPrefix} ${selected.length} ${localizations.transactionsSuffix}')),
      );

      closeForm(true);
    } catch (e) {
      if (!mounted) return;
      if (e is ApiException && e.isAlreadySaved) {
        // An earlier try was stored: read what it changed.
        accounts?.load();
        final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);
        await Future.wait([transactionProvider.fetchTransactions(), transactionProvider.fetchBalance()]);
        closeAlreadySaved(true);
        return;
      }
      if (e is ApiException && e.outcomeUnknown) {
        tries.unanswered(typed, {picked, _accountsOf(_selectedTransactions)}, request);
        noteMaybeStored();
      } else {
        tries.refused();
      }
      setState(() => _error = e.toString().replaceAll('Exception: ', ''));
    }
  }

  void _resetVoice() {
    setState(() {
      _transcribedText = null;
      _extraction = null;
      _extractedData = null;
      _selected = [];
      _error = null;
    });
  }

  @override
  void dispose() {
    _pulseController.dispose();
    _audioRecorder.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // Voice entry is open to every plan (with an allowance) unless the owner
    // left it out of this plan.
    final entryLocked =
        context.watch<PlanProvider>().isLocked(PlanFeature.entry);
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

    return FormGuard(
      saving: isSaving,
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
              if (entryLocked) _buildLockedUpsell(localizations),

              if (!entryLocked) ...[
                const PlanUsageLine(feature: PlanFeature.entry),
                SizedBox(height: 16),
                if (_extractedData == null) _buildRecordingArea(localizations),
                if (_extractedData != null) _buildExtractedResults(localizations),
              ],

              if (_error != null)
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(16),
                  margin: const EdgeInsets.only(top: 20),
                  decoration: BoxDecoration(color: scheme.errorContainer, borderRadius: BorderRadius.circular(12)),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Icon(Icons.error_outline_rounded, color: scheme.error),
                          SizedBox(width: 12),
                          Expanded(child: Text(_error!, style: TextStyle(color: scheme.onErrorContainer))),
                        ],
                      ),
                      if (_unheard != null && !_isProcessing) ...[
                        SizedBox(height: 8),
                        FilledButton.icon(
                          key: const ValueKey('voice-recording-retry'),
                          onPressed: _retryTranscription,
                          icon: Icon(Icons.refresh_rounded),
                          label: Text(localizations.tryAgain),
                        ),
                      ],
                      // The recording was transcribed but reading it failed:
                      // retry with the same transcript, no new recording. The
                      // "no extra entry" promise is made only while the voice
                      // token is valid.
                      if (_extraction != null && !_isProcessing && _extractedData == null) ...[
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
                  ),
                ),
            ],
          ),
        ),
      ),
      ),
    );
  }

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
    final enabled = !_isRecording && !_isProcessing && !isSaving;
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

  Widget _buildRecordingArea(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    return Column(
      children: [
        GestureDetector(
          onTap: isSaving ? null : (_isRecording ? _stopRecording : (_isProcessing ? null : _startRecording)),
          child: AnimatedBuilder(
            animation: _pulseAnimation,
            builder: (context, child) {
              return Transform.scale(
                scale: _isRecording ? _pulseAnimation.value : 1.0,
                child: Container(
                  width: 132,
                  height: 132,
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
                    _isProcessing ? Icons.graphic_eq_rounded : (_isRecording ? Icons.stop_rounded : Icons.mic_rounded),
                    size: 52,
                    color: Colors.white,
                    semanticLabel: _isProcessing
                        ? null
                        : (_isRecording ? localizations.recordingStatus : localizations.tapToRecordStatus.split('\n').first),
                  ),
                ),
              );
            },
          ),
        ),
        SizedBox(height: 20),
        Text(
          _isProcessing
              ? localizations.analyzingTransactions
              : (_isRecording ? localizations.recordingStatus : localizations.tapToRecordStatus),
          style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
          textAlign: TextAlign.center,
        ),
        SizedBox(height: 20),
        _buildSpokenLanguagePicker(localizations),
        SizedBox(height: 24),

        if (_isProcessing) Padding(padding: const EdgeInsets.only(top: 8), child: CircularProgressIndicator(color: scheme.primary)),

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
                    Icon(Icons.graphic_eq_rounded, color: scheme.primary, size: 18),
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

  Widget _buildExtractedResults(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    final data = _extractedData!;
    final selectedCount = _selected.where((s) => s).length;
    final missingAmount = _selectedTransactions.any((t) => t.needsAmount);
    final moveProblem = _moveProblem();
    final moveMessage = voiceMoveMessage(localizations, moveProblem);
    final family = Provider.of<FamilyProvider?>(context);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (_transcribedText != null)
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(14),
            margin: const EdgeInsets.only(bottom: 14),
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
                    Icon(Icons.graphic_eq_rounded, color: scheme.primary, size: 16),
                    SizedBox(width: 8),
                    Text(localizations.whatYouSaidLabel, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant)),
                  ],
                ),
                SizedBox(height: 6),
                Text('"$_transcribedText"', style: TextStyle(fontSize: 13, height: 1.5)),
              ],
            ),
          ),

        Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Flexible(
              child: Text(
                '${localizations.foundLabel} ${data.transactions.length} ${data.transactions.length > 1 ? localizations.transactions : localizations.transactionSingularLabel}',
                style: Theme.of(context).textTheme.titleMedium,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            SizedBox(width: 8),
            Text(localizations.fromOneRecordingLabel, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant)),
          ],
        ),
        SizedBox(height: 6),
        Text(
          '${localizations.confidenceLabel} ${(data.overallConfidence * 100).toStringAsFixed(0)}%',
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
        if (data.analysis != null) ...[
          SizedBox(height: 6),
          Text(data.analysis!, style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant)),
        ],
        SizedBox(height: 10),

        if (data.transactions.length > 1)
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

        Column(
          children: List.generate(data.transactions.length, (index) {
            final t = data.transactions[index];
            final isOn = index < _selected.length ? _selected[index] : true;
            if (t.isMove) {
              return VoiceMoveCard(
                key: VoiceMoveCard.cardKey(index),
                index: index,
                item: t,
                isOn: isOn,
                busy: isSaving,
                onTick: () => setState(() => _selected[index] = !isOn),
                onAmount: () => _enterAmount(index),
                onFrom: (id) => _updateItem(index, (m) => m.copyWith(
                      accountId: id,
                      toAccountId: m.toAccountId == id ? null : m.toAccountId,
                    )),
                onTo: (id) => _updateItem(index, (m) => m.copyWith(toAccountId: id)),
                onDate: () => _pickMoveDate(index),
              );
            }
            final isInflow = t.type == TransactionType.inflow;
            final amountColor = isInflow ? scheme.primary : scheme.error;
            return Padding(
              padding: const EdgeInsets.only(bottom: 10),
              // Tapping the card opens the entry form to correct the item; the
              // amount and the tick keep their own taps.
              child: InkWell(
                key: VoiceInputScreen.itemKey(index),
                onTap: isSaving ? null : () => _editItem(index),
                borderRadius: BorderRadius.circular(16),
                child: Ink(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: isOn ? Theme.of(context).cardTheme.color : AppTheme.trackFor(context),
                    borderRadius: BorderRadius.circular(16),
                    border: Border.all(color: isOn ? amountColor.withValues(alpha: 0.3) : scheme.outline),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Container(
                            width: 40,
                            height: 40,
                            decoration: BoxDecoration(
                              color: isInflow ? scheme.primaryContainer : scheme.errorContainer,
                              shape: BoxShape.circle,
                            ),
                            child: Icon(isInflow ? Icons.arrow_upward_rounded : Icons.arrow_downward_rounded, color: amountColor, size: 20),
                          ),
                          SizedBox(width: 12),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  t.subCategory,
                                  style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                ),
                                SizedBox(height: 2),
                                Text(
                                  t.mainCategory,
                                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ],
                            ),
                          ),
                          SizedBox(width: 8),
                          Column(
                            crossAxisAlignment: CrossAxisAlignment.end,
                            children: [
                              // Tap to enter / correct the amount.
                              GestureDetector(
                                onTap: isSaving ? null : () => _enterAmount(index),
                                child: t.needsAmount
                                    ? StatusPill(
                                        label: localizations.amountNeededLabel,
                                        background: scheme.errorContainer,
                                        foreground: scheme.error,
                                        dense: true,
                                      )
                                    : Text(
                                        formatMoney(t.amount, t.currency),
                                        style: AppTheme.money(15, weight: FontWeight.w800, color: amountColor),
                                      ),
                              ),
                              SizedBox(height: 4),
                              StatusPill(
                                label: '${(t.confidence * 100).toStringAsFixed(0)}%',
                                background: _confidenceBg(context, t.confidence),
                                foreground: _confidenceInk(context, t.confidence),
                                dense: true,
                              ),
                            ],
                          ),
                          SizedBox(width: 2),
                          // Ticks / unticks it for saving (the card opens the form).
                          IconButton(
                            tooltip: localizations.saveThisOne,
                            key: VoiceInputScreen.tickKey(index),
                            onPressed: isSaving ? null : () => setState(() => _selected[index] = !isOn),
                            isSelected: isOn,
                            padding: EdgeInsets.zero,
                            constraints: const BoxConstraints(minWidth: 40, minHeight: 40),
                            icon: Icon(
                              isOn ? Icons.check_circle_rounded : Icons.radio_button_unchecked_rounded,
                              color: isOn ? amountColor : AppTheme.hintFor(context),
                            ),
                          ),
                        ],
                      ),
                      if (isOn) ...[
                        Padding(
                          padding: const EdgeInsets.only(top: 10),
                          child: Container(height: 1, color: scheme.outlineVariant),
                        ),
                        if (t.needsAmount)
                          Padding(
                            padding: const EdgeInsets.only(top: 10),
                            child: InkWell(
                              onTap: isSaving ? null : () => _enterAmount(index),
                              child: Text(
                                localizations.amountNeededHint,
                                style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.error),
                              ),
                            ),
                          ),
                        // The date always (the AI may have resolved "yesterday" to the wrong day), its note under it.
                        Padding(
                          padding: const EdgeInsets.only(top: 10),
                          child: Text(
                            AppDates.full(context, t.date),
                            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                          ),
                        ),
                        // The account it is paid from / received into.
                        Padding(
                          padding: const EdgeInsets.only(top: 10),
                          child: AccountPickerField(
                            currency: t.currency,
                            isFamilyBook: _toFamilyBook,
                            selectedId: t.accountId,
                            isIncome: isInflow,
                            // batch-create makes no family payments: only the wallet (Ruling F-I1)
                            walletOnly: true,
                            onChanged: (id) => _updateItem(index, (e) => e.copyWith(accountId: id)),
                            label: isInflow ? localizations.accountReceivedInto : localizations.accountPaidFrom,
                          ),
                        ),
                        // Chosen in the form (family book): who it was for.
                        if (t.forWhom != null)
                          Padding(
                            padding: const EdgeInsets.only(top: 4),
                            child: Text(
                              '${localizations.forWhomLabel}: ${forWhomSummary(localizations, t.forWhom!, family)}',
                              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                            ),
                          ),
                        if ((t.reasoning ?? '').trim().isNotEmpty)
                          Padding(
                            padding: const EdgeInsets.only(top: 4),
                            child: Text(
                              t.reasoning!,
                              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant, height: 1.4),
                            ),
                          ),
                      ],
                    ],
                  ),
                ),
              ),
            );
          }),
        ),

        Container(
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
          margin: const EdgeInsets.only(top: 4),
          decoration: BoxDecoration(color: scheme.primaryContainer, borderRadius: BorderRadius.circular(16)),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Flexible(
                child: Text(
                  localizations.selectedTotalLabel,
                  style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.jadeLabel2For(context)),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              SizedBox(width: 8),
              Text(
                voiceSelectedTotal(_selectedTransactions),
                style: AppTheme.money(18, weight: FontWeight.w800, color: scheme.onPrimaryContainer),
              ),
            ],
          ),
        ),

        SizedBox(height: 16),
        if (missingAmount) ...[
          Text(
            localizations.amountNeededBeforeSaving,
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.error),
          ),
          SizedBox(height: 8),
        ],
        if (moveMessage != null) ...[
          Text(
            moveMessage,
            style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.error),
          ),
          if (moveProblem == VoiceMoveProblem.accountsUnavailable)
            TextButton.icon(
              key: const ValueKey('voice-accounts-retry'),
              onPressed: () => Provider.of<AccountProvider?>(context, listen: false)?.load(),
              icon: const Icon(Icons.refresh_rounded),
              label: Text(localizations.tryAgain),
            ),
          SizedBox(height: 8),
        ],
        SizedBox(
          width: double.infinity,
          child: FilledButton(
            onPressed: (isSaving || selectedCount == 0 || missingAmount || moveProblem != null)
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
                      Flexible(child: Text(localizations.saveTransactionButton)),
                    ],
                  ),
          ),
        ),
        SizedBox(height: 8),
        TextButton(
          onPressed: isSaving ? null : _resetVoice,
          child: Text(localizations.recordAgainButton),
        ),
      ],
    );
  }

  Color _confidenceBg(BuildContext context, double confidence) {
    final scheme = Theme.of(context).colorScheme;
    if (confidence >= 0.8) return scheme.primaryContainer;
    if (confidence >= 0.5) return scheme.tertiaryContainer;
    return scheme.errorContainer;
  }

  Color _confidenceInk(BuildContext context, double confidence) {
    final scheme = Theme.of(context).colorScheme;
    if (confidence >= 0.8) return scheme.primary;
    if (confidence >= 0.5) return scheme.tertiary;
    return scheme.error;
  }
}
