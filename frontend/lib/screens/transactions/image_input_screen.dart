import 'package:frontend/utils/money.dart';
import 'dart:convert';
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
import 'package:frontend/widgets/amount_entry_dialog.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:frontend/widgets/plan_limit_sheet.dart';
import 'package:frontend/widgets/plan_usage_line.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/widgets/status_pill.dart';
import 'package:provider/provider.dart';
import 'package:image_picker/image_picker.dart';
import 'package:permission_handler/permission_handler.dart';
import '../../services/api_service.dart';
import '../../providers/transaction_provider.dart';
import '../../models/transaction.dart';
import '../../models/voice_image_models.dart';
import 'add_transaction_screen.dart';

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

  @override
  _ImageInputScreenState createState() => _ImageInputScreenState();
}

class _ImageInputScreenState extends State<ImageInputScreen> with SaveGuard {
  final ImagePicker _imagePicker = ImagePicker();
  XFile? _selectedImage;
  Uint8List? _imageBytes;
  bool _isProcessing = false;
  ExtractedTransactionData? _extractedData;
  String? _error;

  @override
  void initState() {
    super.initState();
    _extractedData = widget.initialExtraction;
    if (_extractedData != null) return;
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
    await Permission.camera.request();
    await Permission.photos.request();
  }

  Future<void> _readPhoto(XFile image) async {
    if (!mounted) return;
    // From here on the photo before this one can't be read again.
    _extractionId++;
    setState(() {
      _isProcessing = true;
      _error = null;
    });
    final Uint8List bytes;
    try {
      bytes = await image.readAsBytes();
    } catch (_) {
      if (mounted) setState(() => _isProcessing = false);
      rethrow;
    }
    if (!mounted) return;
    setState(() {
      _selectedImage = image;
      _imageBytes = bytes;
      _error = null;
      _extractedData = null;
    });
    await _processImage();
  }

  Future<void> _pickImageFromCamera() async {
    final localizations = AppLocalizations.of(context);
    try {
      final XFile? image = await _imagePicker.pickImage(
        source: ImageSource.camera,
        imageQuality: 85,
      );
      if (image != null) await _readPhoto(image);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = '${localizations.errorCaptureImage} ${e.toString()}';
      });
    }
  }

  Future<void> _pickImageFromGallery() async {
    final localizations = AppLocalizations.of(context);
    try {
      final XFile? image = await _imagePicker.pickImage(
        source: ImageSource.gallery,
        imageQuality: 85,
      );
      if (image != null) await _readPhoto(image);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = '${localizations.errorPickImage} ${e.toString()}';
      });
    }
  }

  /// Bumped per extraction; a result for an older image (or arriving after
  /// the screen was closed) is ignored.
  int _extractionId = 0;

  Future<void> _processImage() async {
    final image = _selectedImage;
    final bytes = _imageBytes;
    if (image == null || bytes == null) return;
    final requestId = ++_extractionId;

    setState(() {
      _isProcessing = true;
      _error = null;
    });

    try {
      // Can take up to 90 s.
      final extractedData = await ApiService.extractTransactionFromImage(
        bytes,
        filename: image.name,
      );
      if (!mounted || requestId != _extractionId) return;
      renewSaveKey();
      setState(() {
        _extractedData = extractedData;
        _isProcessing = false;
      });
    } catch (e) {
      if (!mounted || requestId != _extractionId) return;
      setState(() {
        // A plan limit is explained by the sheet below, not by the error box.
        _error = e is PlanLimitException
            ? null
            : e.toString().replaceAll('Exception: ', '');
        _isProcessing = false;
      });
      await handlePlanLimitError(context, e);
    }
  }

  /// "Try again" after a failed reading: the same photo.
  void _retryImage() {
    if (!_isProcessing) _processImage();
  }

  /// Enter or correct the extracted amount (required when the AI couldn't
  /// read one — the backend rejects amount <= 0).
  Future<void> _enterAmount() async {
    final data = _extractedData;
    if (data == null) return;
    final amount = await showAmountEntryDialog(
      context,
      currency: data.currency,
      initialAmount: data.amount,
    );
    if (amount == null || !mounted || !identical(_extractedData, data)) return;
    setState(() => _extractedData = data.copyWith(amount: amount));
  }

  /// Correct the receipt in the full entry form (type, category, date,
  /// currency, note, amount, for whom). Its Save brings the corrected entry
  /// back; closing it changes nothing. Only this screen's Save creates it.
  Future<void> _editDetails() async {
    final data = _extractedData;
    if (data == null || isSaving) return;
    final edited = await Navigator.push<ExtractedTransactionData>(
      context,
      MaterialPageRoute(builder: (_) => AddTransactionScreen(draft: data, draftBook: widget.book)),
    );
    if (edited == null || !mounted || !identical(_extractedData, data)) return;
    setState(() {
      _extractedData = edited;
      _error = null;
    });
  }

  /// The receipt goes to the family's book (a wallet to pay from).
  bool get _toFamilyBook =>
      (widget.book ?? ApiService.bookMode) == BookMode.family &&
      Provider.of<FamilyProvider?>(context, listen: false) != null;

  Future<void> _saveTransaction() async {
    if (_extractedData == null) return;
    if (_extractedData!.needsAmount) {
      setState(() => _error = AppLocalizations.of(context).amountNeededBeforeSaving);
      return;
    }

    setState(() => _error = null);

    final transactionProvider = Provider.of<TransactionProvider>(context, listen: false);
    final accounts = Provider.of<AccountProvider?>(context, listen: false);
    var data = _extractedData!;

    final typed = jsonEncode(data.copyWith(accountId: null).toJson());
    final picked = data.accountId;
    var request = tries.sentFor<({String? accountId})>(typed, picked);
    if (request == null) {
      // The account read from the receipt or picked, else the default (a
      // currency with no account asks for one first).
      final account = await AccountPickerField.idForSave(
        context,
        currency: data.currency,
        isFamilyBook: _toFamilyBook,
        selectedId: data.accountId,
        isIncome: data.type == TransactionType.inflow,
      );
      if (!mounted || !account.proceed) return;
      request = (accountId: account.id);
      // Stays the choice, and stays what the page shows.
      data = data.copyWith(accountId: account.id ?? data.accountId);
      setState(() => _extractedData = data);
    }

    final success = await transactionProvider.createTransaction(
      type: data.type,
      mainCategory: data.mainCategory,
      subCategory: data.subCategory,
      categoryId: data.categoryId,
      date: data.date,
      description: data.description,
      amount: data.amount,
      currency: data.currency, // Use detected currency from AI
      // Chosen in the entry form (family book); null is not sent.
      forWhom: data.forWhom,
      context: context,
      // New entry's flipped book; the provider sends it only when it differs
      // from the current book, and then leaves the current list alone.
      bookOverride: widget.book,
      accountId: request.accountId,
      saveKey: saveKey,
    );

    if (!mounted) return;
    if (success) {
      accounts?.load(); // the balances moved
      closeForm(true);
    } else if (transactionProvider.writeErrorCode == ApiService.alreadySavedCode) {
      accounts?.load();
      closeAlreadySaved(true);
    } else {
      if (transactionProvider.writeOutcomeUnknown) {
        tries.unanswered(typed, {picked, data.accountId}, request);
        noteMaybeStored();
      } else {
        tries.refused();
      }
      final localizations = AppLocalizations.of(context);
      setState(() => _error = transactionProvider.writeError ?? localizations.failedToSaveTransactionFallback);
    }
  }

  void _showImageSourceDialog() {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    // Not while saving, nor while an extraction is running.
    if (isSaving || _isProcessing) return;

    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) {
        // Scrolls: with large text it is higher than a small phone.
        return SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(localizations.addAReceiptTitle, style: Theme.of(context).textTheme.titleLarge),
              SizedBox(height: 16),
              Container(
                decoration: BoxDecoration(
                  color: Theme.of(context).cardTheme.color,
                  borderRadius: BorderRadius.circular(16),
                  boxShadow: [BoxShadow(color: const Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
                ),
                clipBehavior: Clip.antiAlias,
                child: Column(
                  children: [
                    AppListRow(
                      icon: Icons.photo_camera_rounded,
                      iconBg: scheme.secondaryContainer,
                      title: localizations.cameraListTileTitle,
                      subtitle: localizations.cameraListTileSubtitle,
                      onTap: () {
                        Navigator.pop(sheetContext);
                        _pickImageFromCamera();
                      },
                    ),
                    Divider(height: 1, indent: 70),
                    AppListRow(
                      icon: Icons.photo_library_rounded,
                      iconBg: scheme.secondaryContainer,
                      title: localizations.galleryListTileTitle,
                      subtitle: localizations.galleryListTileSubtitle,
                      subtitleLines: 2,
                      onTap: () {
                        Navigator.pop(sheetContext);
                        _pickImageFromGallery();
                      },
                    ),
                  ],
                ),
              ),
            ],
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    // Receipt entry is open to every plan (with an allowance) unless the
    // owner left it out of this plan.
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
        title: Text(localizations.imageInputTitle, style: TextStyle(fontSize: 18)),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
          child: Column(
            children: [
              if (entryLocked) _buildLockedUpsell(localizations),

              if (!entryLocked) ...[
                const PlanUsageLine(feature: PlanFeature.entry),
                if (_imageBytes == null) _buildEmptyCapture(localizations),
                if (_imageBytes != null) _buildImagePreview(localizations),

                if (_isProcessing) _buildScanningPlaceholder(localizations),

                if (_extractedData != null) _buildExtractedResult(localizations),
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
                      // The photo above was not read: send the same one again
                      // (the server counts only a reading that worked).
                      if (_imageBytes != null && _extractedData == null && !_isProcessing) ...[
                        SizedBox(height: 8),
                        FilledButton.icon(
                          key: const ValueKey('receipt-retry'),
                          onPressed: _retryImage,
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
                  Icon(Icons.add_a_photo_rounded, size: 48, color: scheme.primary),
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

  Widget _buildImagePreview(AppLocalizations localizations) {
    return Column(
      children: [
        SizedBox(height: 16),
        ClipRRect(
          borderRadius: BorderRadius.circular(20),
          child: Image.memory(_imageBytes!, width: double.infinity, height: 220, fit: BoxFit.cover),
        ),
        SizedBox(height: 14),
        OutlinedButton.icon(
          onPressed: (isSaving || _isProcessing) ? null : _showImageSourceDialog,
          icon: Icon(Icons.refresh_rounded),
          label: Text(localizations.chooseDifferentImageButton),
        ),
      ],
    );
  }

  Widget _buildScanningPlaceholder(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(top: 20),
      padding: const EdgeInsets.symmetric(vertical: 40),
      decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(20)),
      child: Column(
        children: [
          Icon(Icons.document_scanner_rounded, size: 40, color: scheme.primary),
          SizedBox(height: 14),
          Text(localizations.analyzingReceipt, style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
          SizedBox(height: 14),
          SizedBox(
            width: 160,
            child: ClipRRect(
              borderRadius: BorderRadius.circular(2),
              child: LinearProgressIndicator(color: scheme.primary, backgroundColor: scheme.primaryContainer),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildExtractedResult(AppLocalizations localizations) {
    final scheme = Theme.of(context).colorScheme;
    final data = _extractedData!;
    final isInflow = data.type == TransactionType.inflow;
    final amountColor = isInflow ? scheme.primary : scheme.error;

    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(top: 20),
      padding: const EdgeInsets.all(18),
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
              Expanded(child: Text(localizations.extractedTransactionTitle, style: Theme.of(context).textTheme.titleMedium)),
              StatusPill(
                label: '${(data.confidence * 100).toStringAsFixed(0)}%',
                background: _confidenceBg(context, data.confidence),
                foreground: _confidenceInk(context, data.confidence),
              ),
            ],
          ),
          SizedBox(height: 12),
          // Tap to enter / correct the amount. When the AI couldn't read
          // it (amount 0), it must be entered before saving.
          InkWell(
            onTap: isSaving ? null : _enterAmount,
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
            isFamilyBook: _toFamilyBook,
            selectedId: data.accountId,
            isIncome: isInflow,
            onChanged: (id) => setState(() => _extractedData = data.copyWith(accountId: id)),
            label: isInflow ? localizations.accountReceivedInto : localizations.accountPaidFrom,
          ),
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: TextButton.icon(
              key: ImageInputScreen.editKey,
              onPressed: (isSaving || _isProcessing) ? null : _editDetails,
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
          SizedBox(height: 20),
          if (data.needsAmount) ...[
            Text(
              localizations.amountNeededBeforeSaving,
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.error),
            ),
            SizedBox(height: 8),
          ],
          SizedBox(
            width: double.infinity,
            child: FilledButton(
              onPressed: (isSaving || data.needsAmount) ? null : () => guardSave(_saveTransaction),
              child: showsSpinner
                  ? SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                  : Text(localizations.saveTransactionButton),
            ),
          ),
          SizedBox(height: 8),
          TextButton(
            onPressed: (isSaving || _isProcessing) ? null : _showImageSourceDialog,
            child: Text(localizations.useDifferentPhotoButton),
          ),
        ],
      ),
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
