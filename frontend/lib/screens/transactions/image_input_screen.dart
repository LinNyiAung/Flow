import 'package:frontend/utils/money.dart';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/plan_limit_sheet.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';
import 'package:image_picker/image_picker.dart';
import 'package:permission_handler/permission_handler.dart';
import '../../services/api_service.dart';
import '../../models/transaction.dart';
import '../../models/voice_image_models.dart';
import 'read_entries.dart';

/// A photo that is being read, could not be, or has no payment in it: for the entries it [replaces],
/// or for more of them (none).
class _Reading {
  _Reading(this.image, this.bytes, {this.replaces = const []});

  final XFile image;
  final Uint8List bytes;
  final List<HeldEntry> replaces;

  /// Why it could not be read; null while it is being read, and after a plan
  /// limit (a sheet explained that).
  String? error;

  /// It was read, and there is no payment in it.
  bool isNothing = false;
}

/// The most payments the server reads from one photo (its MAX_PHOTO_ITEMS).
const int maxFromOnePhoto = 30;

class ImageInputScreen extends StatefulWidget {
  const ImageInputScreen({super.key, this.book, this.initialExtraction, this.initialPhoto});

  /// The book the entry goes to when it isn't the app's current one (New
  /// entry's book chip was flipped); null: the current book. Sent as that
  /// one request's `X-Book`; the app's mode never changes.
  final BookMode? book;

  /// Tests: starts with this receipt read, as if an image had been.
  @visibleForTesting
  final ExtractedTransactionData? initialExtraction;

  /// Tests: reads this photo, as if it had been taken.
  @visibleForTesting
  final XFile? initialPhoto;

  /// "Edit details": opens the entry form to correct what was read.
  static const Key editKey = ValueKey('receipt-edit');

  /// In a list: another photo for entry [index], or for all that were read from
  /// the same photo, the first of which it is; and what drops a photo that is
  /// being read or could not be.
  static Key otherPhotoKey(int index) => ValueKey('receipt-other-photo-$index');
  static const Key dropPhotoKey = ValueKey('receipt-drop-photo');

  /// Another photo in place of one that has no payment in it.
  static const Key insteadPhotoKey = ValueKey('receipt-instead-photo');

  @override
  _ImageInputScreenState createState() => _ImageInputScreenState();
}

class _ImageInputScreenState extends State<ImageInputScreen> with SaveGuard, EntriesSave, ReadEntries {
  final ImagePicker _imagePicker = ImagePicker();
  bool _isProcessing = false;
  bool _isOpening = false; // The file of a photo is being read, a moment

  /// The photo that each of [entries] was read from; a typed one has none. The
  /// payments of one history share theirs, and stand together in [entries].
  final Map<HeldEntry, Uint8List> _photos = {};

  /// What was read before it stays while another photo is read, and when that
  /// fails.
  _Reading? _reading;

  /// What shows that a photo is being read.
  final GlobalKey _readingKey = GlobalKey();

  /// The camera or the gallery gave no photo.
  String? _error;

  @override
  BookMode? get givenBook => widget.book;

  @override
  void initState() {
    super.initState();
    final initial = widget.initialExtraction;
    if (initial != null) {
      holdBook();
      entries.add(HeldEntry(initial));
      justRead = [...entries];
      return;
    }
    final photo = widget.initialPhoto;
    if (photo != null) {
      _readPhoto(photo);
      return;
    }
    _requestPermissions();
  }

  Future<void> _requestPermissions() async {
    // The browser handles camera/file access itself.
    if (PlatformInfo.isWeb) return;
    // Only the camera: a photo from the gallery comes through the phone's own
    // photo picker, which needs no permission.
    await Permission.camera.request();
  }

  /// Reads [image] for the entries it [replaces], or for more of them.
  Future<void> _readPhoto(XFile image, {List<HeldEntry> replaces = const []}) async {
    if (!mounted) return;
    setState(() {
      _isProcessing = true;
      _isOpening = true;
      _error = null;
      justRead = null;
    });
    final Uint8List bytes;
    try {
      bytes = await image.readAsBytes();
    } catch (_) {
      if (mounted) setState(() => _isProcessing = _isOpening = false);
      rethrow;
    }
    if (!mounted) return;
    setState(() {
      _isOpening = false;
      // Alone on the page it makes room at once; one of several stays until
      // there is something to put in its place.
      if (replaces.length == 1 && entries.length == 1) _remove(replaces.single);
      _reading = _Reading(image, bytes, replaces: replaces);
    });
    await _processImage();
  }

  void _remove(HeldEntry entry) {
    entries.remove(entry);
    _photos.remove(entry);
    if (entries.isEmpty) isChanged = false;
  }

  Future<void> _pickImage(ImageSource source, {List<HeldEntry> replaces = const []}) async {
    final localizations = AppLocalizations.of(context);
    try {
      final XFile? image = await _imagePicker.pickImage(source: source, imageQuality: 85);
      if (image != null) await _readPhoto(image, replaces: replaces);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        final problem =
            source == ImageSource.camera ? localizations.errorCaptureImage : localizations.errorPickImage;
        _error = '$problem ${e.toString()}';
      });
    }
  }

  /// Reads the photo of [_reading], also again after it failed.
  Future<void> _processImage() async {
    final reading = _reading;
    if (reading == null) return;
    setState(() {
      _isProcessing = true;
      _error = null;
      reading.error = null;
    });
    showOnScreen(_readingKey);

    try {
      // Can take up to 90 s.
      final read = await ApiService.extractTransactionsFromImage(
        reading.bytes,
        filename: reading.image.name,
      );
      if (!mounted || !identical(_reading, reading)) return;
      if (read.isEmpty) {
        // What it was to replace stays.
        setState(() {
          reading.isNothing = true;
          _isProcessing = false;
        });
        return;
      }
      setState(() {
        final added = [
          // One of several that the AI is unsure of starts unticked, as a spoken one does.
          for (final data in read)
            HeldEntry(data, isOn: read.length == 1 || data.confidence >= minPreselectedConfidence),
        ];
        holdBook();
        final index = entries.indexWhere(reading.replaces.contains);
        for (final entry in reading.replaces) {
          entries.remove(entry);
          _photos.remove(entry);
        }
        noteNewReading();
        // Several that were read are not to be lost by a slip either.
        if (entries.isNotEmpty || added.length > 1) isChanged = true;
        entries.insertAll(index >= 0 ? index : entries.length, added);
        for (final entry in added) {
          _photos[entry] = reading.bytes;
        }
        justRead = added;
        _reading = null;
        _isProcessing = false;
      });
    } catch (e) {
      if (!mounted || !identical(_reading, reading)) return;
      final limited = e is PlanLimitException;
      setState(() {
        // A plan limit is explained by the sheet below, not by an error box.
        reading.error = limited ? null : e.toString().replaceAll('Exception: ', '');
        if (limited && entries.isNotEmpty) _reading = null;
        _isProcessing = false;
      });
      await handlePlanLimitError(context, e);
    }
  }

  /// Whether another photo is taking the place of [entry]; while its file is
  /// being read, that may be any.
  bool _isReplaced(HeldEntry entry) => _isOpening || (_reading?.replaces.contains(entry) ?? false);

  /// [entry] and what else was read from its photo.
  List<HeldEntry> _fromSamePhoto(HeldEntry entry) =>
      [for (final other in entries) if (identical(_photos[other], _photos[entry])) other];

  /// Drops the photo that is being read or could not be; an answer that comes
  /// later finds that it is not [_reading] any more. What was read before stays.
  void _dropPhoto() => setState(() {
        _reading = null;
        _isProcessing = false;
      });

  /// "Try again" after a failed reading: the same photo.
  void _retryImage() {
    if (!_isProcessing) _processImage();
  }

  /// The ways to add a photo, for the entries it [replaces] or for more of them.
  List<AddChoice> _photoChoices({List<HeldEntry> replaces = const []}) {
    final localizations = AppLocalizations.of(context);
    return [
      (
        icon: Icons.photo_camera_rounded,
        title: localizations.cameraListTileTitle,
        subtitle: localizations.cameraListTileSubtitle,
        onTap: () => _pickImage(ImageSource.camera, replaces: replaces),
      ),
      (
        icon: Icons.photo_library_rounded,
        title: localizations.galleryListTileTitle,
        subtitle: localizations.galleryListTileSubtitle,
        onTap: () => _pickImage(ImageSource.gallery, replaces: replaces),
      ),
    ];
  }

  void _showImageSourceDialog({List<HeldEntry> replaces = const []}) {
    // Not while saving, nor while an extraction is running.
    if (isSaving || _isProcessing) return;
    showAddChoices(
      context,
      title: AppLocalizations.of(context).addAReceiptTitle,
      choices: _photoChoices(replaces: replaces),
    );
  }

  @override
  Widget build(BuildContext context) {
    // Receipt entry is open to every plan (with an allowance) unless the
    // owner left it out of this plan.
    final entryLocked =
        context.watch<PlanProvider>().isLocked(PlanFeature.entry);
    final localizations = AppLocalizations.of(context);
    final only = entries.length == 1 ? entries.single : null;
    // What is above the only entry: its photo, or the one that is being read.
    final photo = entries.isEmpty ? _reading?.bytes : _photos[only];

    return FormGuard(
      saving: isSaving,
      hasChanges: isChanged || (entries.isNotEmpty && _reading != null),
      leaveResult: leaveResult,
      child: Scaffold(
      appBar: AppBar(
        leading: IconButton(
          tooltip: localizations.goBack,
          icon: Icon(Icons.arrow_back_rounded),
          onPressed: () => Navigator.maybePop(context),
        ),
        title: Text(localizations.imageInputTitle, style: TextStyle(fontSize: 18)),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
          child: Column(
            children: [
              if (entryLocked && entries.isEmpty) _buildLockedUpsell(localizations),

              if (!entryLocked || entries.isNotEmpty) ...[
                const PlanUsageLine(feature: PlanFeature.entry),
                if (entries.length < 2) ...[
                  if (photo == null) _buildEmptyCapture(localizations),
                  if (photo != null) _buildImagePreview(localizations, photo, only),
                  if (entries.isEmpty && _isProcessing) _buildScanningPlaceholder(localizations),
                  if (only != null) ...[
                    if (_buildReplacing(localizations, [only]) case final replacing?) replacing,
                    _buildExtractedResult(localizations, only),
                  ],
                ] else
                  _buildList(localizations),
              ],

              if (entries.isEmpty && !_isProcessing && _reading?.error != null)
                _buildReadingError(localizations, _reading!.error!),
              // "Choose different image" is above it, under the photo.
              if (entries.isEmpty && (_reading?.isNothing ?? false)) _NoPaymentNote(),
              if (_error != null) ReadErrorBox(_error!),
              if (saveError != null && entries.isNotEmpty) ReadErrorBox(saveError!),
            ],
          ),
        ),
      ),
      ),
    );
  }

  /// The photo was not read: send the same one again (the server counts only a
  /// reading that worked).
  Widget _buildReadingError(AppLocalizations localizations, String error) => ReadErrorBox(
        error,
        children: [
          SizedBox(height: 8),
          FilledButton.icon(
            key: const ValueKey('receipt-retry'),
            onPressed: _retryImage,
            icon: Icon(Icons.refresh_rounded),
            label: Text(localizations.tryAgain),
          ),
        ],
      );

  /// "Add another entry" under what was read; the photo for it, while that is
  /// being read or could not be.
  Widget _buildAddAnother(AppLocalizations localizations) {
    final reading = _reading;
    if (reading != null && reading.replaces.isEmpty) return _buildReading(localizations, reading);
    return AddAnotherButton(
      onPressed: isSaving || _isProcessing || reading != null ? null : () => addAnother(_photoChoices()),
    );
  }

  /// The photo that takes the place of [read], under the button that was tapped
  /// for it; null when there is none.
  Widget? _buildReplacing(AppLocalizations localizations, List<HeldEntry> read) {
    final reading = _reading;
    if (reading == null || !reading.replaces.contains(read.first)) return null;
    return Padding(padding: const EdgeInsets.only(top: 10), child: _buildReading(localizations, reading));
  }

  /// A photo that is being read, could not be, or has no payment in it, beside
  /// what was read before.
  Widget _buildReading(AppLocalizations localizations, _Reading reading) {
    final error = _isProcessing ? null : reading.error;
    return Container(
      key: _readingKey,
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(16)),
      child: Column(
        children: [
          _thumbnail(reading.bytes, width: double.infinity, height: 96),
          if (_isProcessing) _buildScanningPlaceholder(localizations, isSmall: true),
          if (error != null) _buildReadingError(localizations, error),
          if (reading.isNothing) ...[
            _NoPaymentNote(),
            SizedBox(height: 8),
            FilledButton(
              key: ImageInputScreen.insteadPhotoKey,
              onPressed:
                  isSaving || _isProcessing ? null : () => _showImageSourceDialog(replaces: reading.replaces),
              child: Text(localizations.useDifferentPhotoButton),
            ),
          ],
          TextButton(
            key: ImageInputScreen.dropPhotoKey,
            onPressed: isSaving || _isOpening ? null : _dropPhoto,
            child: Text(localizations.dialogCancel),
          ),
        ],
      ),
    );
  }

  Widget _thumbnail(Uint8List bytes, {required double width, required double height}) => ClipRRect(
        borderRadius: BorderRadius.circular(12),
        child: Image.memory(bytes, width: width, height: height, fit: BoxFit.cover),
      );

  /// Two entries or more: cards with a tick, saved together.
  Widget _buildList(AppLocalizations localizations) {
    final missingAmount = ticked.any((entry) => entry.data.needsAmount);
    // Several for the family only from its wallet: a batch makes no family
    // payments. One alone still can be paid from an own account.
    final walletOnly = ticked.length > 1;
    final notUsed =
        toFamilyBook && walletOnly ? ownAccountPicked(Provider.of<AccountProvider?>(context), ticked) : null;
    final done = buildReadDone();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // He takes no more room than his own height.
        if (done == null)
          SizedBox(height: 16)
        else
          Padding(padding: const EdgeInsets.symmetric(vertical: 8), child: done),
        Text(localizations.entriesCount(entries.length), style: Theme.of(context).textTheme.titleMedium),
        SizedBox(height: 6),
        Text(
          localizations.tapEntryToCorrectHint,
          style: TextStyle(fontSize: 12, color: Theme.of(context).colorScheme.onSurfaceVariant),
        ),
        SizedBox(height: 10),
        if (notUsed != null)
          Padding(padding: const EdgeInsets.only(bottom: 10), child: WalletOnlyNote(account: notUsed)),
        for (final (index, entry) in entries.indexed) ...[
          // The photo of a payment history, once, above what was read from it.
          if (_photos[entry] != null && _fromSamePhoto(entry).length > 1 && identical(_fromSamePhoto(entry).first, entry))
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _photoRow(localizations, index, _fromSamePhoto(entry)),
                  if (_fromSamePhoto(entry).length >= maxFromOnePhoto)
                    Padding(
                      padding: const EdgeInsets.only(top: 6),
                      child: Text(
                        localizations.onePhotoFull(maxFromOnePhoto),
                        style: TextStyle(fontSize: 12, color: Theme.of(context).colorScheme.onSurfaceVariant),
                      ),
                    ),
                ],
              ),
            ),
          ReadEntryCard(
            index: index,
            entry: entry,
            isMarked: isMarked(entry),
            // Nor while its photo is being replaced: a correction would go with it.
            busy: isSaving || _isReplaced(entry),
            isFamilyBook: toFamilyBook,
            walletOnly: walletOnly,
            onEdit: () => editEntry(entry),
            onAmount: () => enterAmount(entry),
            onTick: () => tickEntry(entry),
            onAccount: (id) => changeEntry(entry, (e) => e.copyWith(accountId: id)),
            footer: _photos[entry] == null || _fromSamePhoto(entry).length > 1
                ? null
                : Padding(
                    padding: const EdgeInsets.only(top: 10),
                    child: _photoRow(localizations, index, [entry]),
                  ),
          ),
        ],
        _buildAddAnother(localizations),
        SizedBox(height: 10),
        SelectedTotalBar(voiceSelectedTotal([for (final entry in ticked) entry.data])),
        SizedBox(height: 16),
        if (missingAmount) SaveBlockedText(localizations.amountNeededBeforeSaving),
        if (isOverfull) SaveBlockedText(localizations.severalFull(maxEntriesAtOnce)),
        _saveButton(localizations, off: ticked.isEmpty || missingAmount || isOverfull),
      ],
    );
  }

  /// The photo that [read] were read from, the first of which is entry [index],
  /// with "Use a different photo".
  Widget _photoRow(AppLocalizations localizations, int index, List<HeldEntry> read) => Column(
        children: [
          Row(
            children: [
              _thumbnail(_photos[read.first]!, width: 44, height: 44),
              SizedBox(width: 8),
              Flexible(
                child: TextButton(
                  key: ImageInputScreen.otherPhotoKey(index),
                  onPressed: (isSaving || _isProcessing) ? null : () => _showImageSourceDialog(replaces: read),
                  child: Text(localizations.useDifferentPhotoButton),
                ),
              ),
            ],
          ),
          if (_buildReplacing(localizations, read) case final replacing?) replacing,
        ],
      );

  Widget _saveButton(AppLocalizations localizations, {required bool off}) => SizedBox(
        width: double.infinity,
        child: FilledButton(
          key: saveTickedKey,
          // Not while a photo is being read: it belongs to what is saved.
          onPressed: (isSaving || _isProcessing || off) ? null : () => guardSave(saveTicked),
          child: showsSpinner
              ? SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
              : Text(localizations.saveTickedButton(ticked.length)),
        ),
      );

  Widget _buildLockedUpsell(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      margin: const EdgeInsets.only(top: 8, bottom: 8),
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
            localizations.planUpgradeDescImg,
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

  Widget _buildEmptyCapture(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    return Column(
      children: [
        SizedBox(height: 16),
        GestureDetector(
          onTap: (isSaving || _isProcessing) ? null : _showImageSourceDialog,
          child: CustomPaint(
            painter: _DashedRoundedRectPainter(color: scheme.outline, radius: 20),
            child: Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(vertical: 52, horizontal: 20),
              decoration: BoxDecoration(
                color: Theme.of(context).cardTheme.color,
                borderRadius: BorderRadius.circular(20),
              ),
              child: Column(
                children: [
                  Icon(Icons.add_a_photo_rounded, size: 48, color: AppTheme.accentFor(context)),
                  SizedBox(height: 14),
                  Text(
                    localizations.tapToAddImagePlaceholder,
                    style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
                    textAlign: TextAlign.center,
                  ),
                  SizedBox(height: 6),
                  Text(
                    localizations.cameraOrGalleryPlaceholder,
                    style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant),
                    textAlign: TextAlign.center,
                  ),
                ],
              ),
            ),
          ),
        ),
        SizedBox(height: 14),
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(16)),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(localizations.whatWeReadLabel, style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: scheme.onSurfaceVariant)),
              SizedBox(height: 6),
              Text(
                localizations.whatWeReadDescription,
                style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant, height: 1.5),
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildImagePreview(AppLocalizations localizations, Uint8List photo, HeldEntry? entry) {
    return Column(
      children: [
        SizedBox(height: 16),
        ClipRRect(
          borderRadius: BorderRadius.circular(20),
          child: Image.memory(photo, width: double.infinity, height: 220, fit: BoxFit.cover),
        ),
        SizedBox(height: 14),
        OutlinedButton.icon(
          onPressed: (isSaving || _isProcessing) ? null : () => _showImageSourceDialog(replaces: [?entry]),
          icon: Icon(Icons.refresh_rounded),
          label: Text(localizations.chooseDifferentImageButton),
        ),
      ],
    );
  }

  /// The photo is being read; [isSmall]: for more entries, under the others.
  Widget _buildScanningPlaceholder(AppLocalizations localizations, {bool isSmall = false}) => Container(
        key: isSmall ? null : _readingKey,
        width: double.infinity,
        margin: const EdgeInsets.only(top: 20),
        padding: EdgeInsets.symmetric(vertical: isSmall ? 12 : 32, horizontal: 16),
        decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(20)),
        child: MascotWait(
          pose: MascotPose.aibuddyHappy,
          motion: MascotMotion.scan,
          title: localizations.mascotReadingPhoto,
          subtitle: localizations.mascotCheckBeforeSaving,
          size: isSmall ? 120 : 220,
        ),
      );

  Widget _buildExtractedResult(AppLocalizations localizations, HeldEntry entry) {
    final scheme = Theme.of(context).colorScheme;
    final data = entry.data;
    final isInflow = data.type == TransactionType.inflow;
    final amountColor = isInflow ? AppTheme.accentFor(context) : scheme.error;
    final done = buildReadDone();

    final card = Container(
      width: double.infinity,
      // He takes no more room than his own height.
      margin: EdgeInsets.only(top: done == null ? 20 : 8),
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: Theme.of(context).cardTheme.color,
        borderRadius: BorderRadius.circular(16),
        boxShadow: [BoxShadow(color: const Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (isMarked(entry)) const SentBeforeNote(),
          Row(
            children: [
              Expanded(child: Text(localizations.extractedTransactionTitle, style: Theme.of(context).textTheme.titleMedium)),
              ConfidencePill(data.confidence),
            ],
          ),
          SizedBox(height: 12),
          // Tap to enter / correct the amount. When the AI couldn't read
          // it (amount 0), it must be entered before saving.
          InkWell(
            onTap: isSaving ? null : () => enterAmount(entry),
            borderRadius: BorderRadius.circular(10),
            child: data.needsAmount
                ? Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(color: scheme.errorContainer, borderRadius: BorderRadius.circular(10)),
                    child: Row(
                      children: [
                        Icon(Icons.edit_rounded, size: 18, color: scheme.error),
                        SizedBox(width: 8),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                localizations.amountNeededLabel,
                                style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: scheme.onErrorContainer),
                              ),
                              SizedBox(height: 2),
                              Text(
                                localizations.amountNeededHint,
                                style: TextStyle(fontSize: 12, color: scheme.onErrorContainer),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  )
                : Row(
                    children: [
                      Flexible(
                        child: Text(
                          formatMoney(data.amount, data.currency),
                          style: AppTheme.money(28, weight: FontWeight.w800, color: amountColor),
                        ),
                      ),
                      SizedBox(width: 8),
                      Icon(Icons.edit_rounded, size: 18, color: scheme.onSurfaceVariant),
                    ],
                  ),
          ),
          SizedBox(height: 14),
          _dataRow(localizations.dataLabelType, data.type.name.toUpperCase()),
          _dataRow(localizations.currency, data.currency.labelFor(Localizations.localeOf(context).languageCode)),
          _dataRow(localizations.dataLabelCategory, '${data.mainCategory} > ${data.subCategory}'),
          _dataRow(localizations.dataLabelDate, AppDates.full(context, data.date)),
          if (data.description != null) _dataRow(localizations.dataLabelDescription, data.description!),
          if (data.forWhom != null)
            _dataRow(
              localizations.forWhomLabel,
              forWhomSummary(localizations, data.forWhom!, Provider.of<FamilyProvider?>(context)),
            ),
          const SizedBox(height: 4),
          AccountPickerField(
            currency: data.currency,
            isFamilyBook: toFamilyBook,
            selectedId: data.accountId,
            isIncome: isInflow,
            onChanged: (id) => changeEntry(entry, (e) => e.copyWith(accountId: id)),
            label: isInflow ? localizations.accountReceivedInto : localizations.accountPaidFrom,
          ),
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: TextButton.icon(
              key: ImageInputScreen.editKey,
              onPressed: (isSaving || _isProcessing) ? null : () => editEntry(entry),
              icon: Icon(Icons.edit_note_rounded),
              label: Text(localizations.editDetailsButton),
            ),
          ),
          if (data.reasoning != null) ...[
            SizedBox(height: 8),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(10)),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(Icons.lightbulb_outline_rounded, size: 16, color: scheme.onSurfaceVariant),
                      SizedBox(width: 8),
                      Text(
                        localizations.aiReasoningLabel,
                        style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                      ),
                    ],
                  ),
                  SizedBox(height: 4),
                  Text(data.reasoning!, style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant)),
                ],
              ),
            ),
          ],
          SizedBox(height: 14),
          _buildAddAnother(localizations),
          SizedBox(height: 16),
          if (data.needsAmount) SaveBlockedText(localizations.amountNeededBeforeSaving),
          _saveButton(localizations, off: data.needsAmount || !entry.isOn),
          SizedBox(height: 8),
          TextButton(
            onPressed: (isSaving || _isProcessing) ? null : () => _showImageSourceDialog(replaces: [entry]),
            child: Text(localizations.useDifferentPhotoButton),
          ),
        ],
      ),
    );
    return Column(
      children: [
        if (done != null) Padding(padding: const EdgeInsets.only(top: 12), child: done),
        card,
      ],
    );
  }

  Widget _dataRow(String label, String value) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 100,
            child: Text(
              label,
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: Theme.of(context).colorScheme.onSurfaceVariant),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
          ),
          Expanded(
            child: Text(
              value,
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
          ),
        ],
      ),
    );
  }
}

/// Says that there is no payment in a photo that was read. Not an error: trying
/// the same photo again would find nothing again.
class _NoPaymentNote extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      margin: const EdgeInsets.only(top: 20),
      decoration: BoxDecoration(color: scheme.tertiaryContainer, borderRadius: BorderRadius.circular(12)),
      child: Row(
        children: [
          Icon(Icons.image_search_rounded, color: scheme.onTertiaryContainer),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              AppLocalizations.of(context).noPaymentInPhoto,
              style: TextStyle(color: scheme.onTertiaryContainer),
            ),
          ),
        ],
      ),
    );
  }
}

/// Draws a dashed rounded-rect outline — matches the mockup's dashed
/// "add a photo" drop zone, which plain [Border.all] cannot express.
class _DashedRoundedRectPainter extends CustomPainter {
  const _DashedRoundedRectPainter({required this.color, this.radius = 20});

  final Color color;
  final double radius;

  static const _strokeWidth = 2.0;
  static const _dashWidth = 6.0;
  static const _gapWidth = 5.0;

  @override
  void paint(Canvas canvas, Size size) {
    final rrect = RRect.fromRectAndRadius(
      (Offset.zero & size).deflate(_strokeWidth / 2),
      Radius.circular(radius),
    );
    final path = Path()..addRRect(rrect);
    final paint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = _strokeWidth;

    for (final metric in path.computeMetrics()) {
      var distance = 0.0;
      while (distance < metric.length) {
        final next = (distance + _dashWidth).clamp(0.0, metric.length);
        canvas.drawPath(metric.extractPath(distance, next), paint);
        distance = next + _gapWidth;
      }
    }
  }

  @override
  bool shouldRepaint(covariant _DashedRoundedRectPainter oldDelegate) =>
      color != oldDelegate.color || radius != oldDelegate.radius;
}
