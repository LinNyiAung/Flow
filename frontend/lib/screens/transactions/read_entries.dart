import 'package:flutter/material.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:frontend/widgets/status_pill.dart';
import 'package:provider/provider.dart';

import 'add_transaction_screen.dart';

/// The AI's confidence an item needs to start ticked; below it the person ticks
/// it after checking it.
const double minPreselectedConfidence = 0.5;

/// The entries on a page that reads them (voice, photo): checked, corrected and
/// added to by the person, then the ticked ones are saved together.
mixin ReadEntries<T extends StatefulWidget> on State<T>, SaveGuard<T>, EntriesSave<T> {
  final List<HeldEntry> entries = [];

  /// Why they were not saved.
  String? saveError;

  /// Something was corrected or added: leaving asks first.
  bool isChanged = false;

  /// What the last reading gave, until something is done with it or another
  /// reading starts: as long, Ko Toe Pwar says that it is there to check.
  List<HeldEntry>? justRead;

  /// The [entries] that he did not read.
  final Set<HeldEntry> _typed = {};

  /// The book the entries go to when it isn't the app's current one; null: the
  /// current book.
  BookMode? get givenBook;

  BookMode? _heldBook;

  /// The book the entries go to. All to one: it stays while there are entries,
  /// also when the app's changes.
  BookMode get book => givenBook ?? (entries.isEmpty ? null : _heldBook) ?? ApiService.bookMode;

  /// Call it before entries come into the page.
  void holdBook() => _heldBook = book;

  @override
  Iterable<HeldEntry> get heldEntries => entries;

  List<HeldEntry> get ticked => [for (final entry in entries) if (entry.isOn) entry];

  /// More are ticked than can be saved at once.
  bool get isOverfull => ticked.length > maxEntriesAtOnce;

  /// The book is the family's (a wallet to pay from).
  bool get toFamilyBook =>
      book == BookMode.family &&
      Provider.of<FamilyProvider?>(context, listen: false) != null;

  /// Corrects [entry]; [ticks]: it is one to save now.
  void changeEntry(
    HeldEntry entry,
    ExtractedTransactionData Function(ExtractedTransactionData) change, {
    bool ticks = false,
  }) {
    if (!mounted || !entries.contains(entry)) return;
    setState(() {
      entry.data = change(entry.data);
      if (ticks) entry.isOn = true;
      isChanged = true;
      saveError = null;
      justRead = null;
    });
  }

  void tickEntry(HeldEntry entry) => setState(() => entry.isOn = !entry.isOn);

  /// Enter or correct an amount (required when the AI couldn't read it: the
  /// server refuses amount <= 0).
  Future<void> enterAmount(HeldEntry entry) async {
    final amount = await showAmountEntryDialog(
      context,
      currency: entry.data.currency,
      initialAmount: entry.data.amount,
    );
    if (amount != null) changeEntry(entry, (e) => e.copyWith(amount: amount), ticks: true);
  }

  /// Correct [entry] in the full entry form (type, category, date, currency,
  /// note, amount, for whom). Its "Update" brings the corrected one back, ticked;
  /// closing it changes nothing. Only this page's Save creates it.
  Future<void> editEntry(HeldEntry entry) async {
    if (isSaving) return;
    final edited = await _openForm(AddTransactionScreen(draft: entry.data, draftBook: book));
    if (edited != null) changeEntry(entry, (_) => edited, ticks: true);
  }

  /// Another entry, typed in the entry form.
  Future<void> typeEntry() async {
    final typed = await _openForm(AddTransactionScreen(forReview: true, draftBook: book));
    if (typed == null || !mounted) return;
    holdBook();
    final entry = HeldEntry(typed);
    setState(() {
      _typed.add(entry);
      entries.add(entry);
      isChanged = true;
      saveError = null;
      justRead = null;
    });
  }

  Future<ExtractedTransactionData?> _openForm(AddTransactionScreen form) =>
      Navigator.push<ExtractedTransactionData>(context, MaterialPageRoute(builder: (_) => form));

  /// Offers the ways to add another entry.
  void addAnother(List<AddChoice> choices) {
    if (isSaving) return;
    final l = AppLocalizations.of(context);
    if (ticked.length >= maxEntriesAtOnce) {
      ScaffoldMessenger.of(context)
        ..clearSnackBars()
        ..showSnackBar(SnackBar(content: Text(l.severalFull(maxEntriesAtOnce))));
      return;
    }
    showAddChoices(context, title: l.addAnotherEntry, choices: [
      ...choices,
      (icon: Icons.edit_note_rounded, title: l.manualEntry, subtitle: l.typeTransactionDetails, onTap: typeEntry),
    ]);
  }

  /// Saves the ticked entries (see [saveEntries]).
  Future<void> saveTicked({bool together = false}) async {
    final saving = ticked;
    if (saving.isEmpty || isOverfull) return;
    if (saving.any((entry) => entry.data.needsAmount)) {
      setState(() => saveError = AppLocalizations.of(context).amountNeededBeforeSaving);
      return;
    }
    setState(() => saveError = null);
    await saveEntries(
      saving,
      book: book,
      toFamily: toFamilyBook,
      together: together,
      onError: (message) => setState(() {
        saveError = message;
        justRead = null;
      }),
    );
  }

  /// Scrolls to what has [key], if it is not all on the screen; to its top
  /// when it is higher than that (with large text).
  void showOnScreen(
    GlobalKey key, [
    ScrollPositionAlignmentPolicy policy = ScrollPositionAlignmentPolicy.keepVisibleAtEnd,
  ]) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final target = key.currentContext;
      if (target == null) return;
      final isHigher = target.size!.height > Scrollable.of(target).position.viewportDimension;
      Scrollable.ensureVisible(
        target,
        alignmentPolicy: isHigher ? ScrollPositionAlignmentPolicy.explicit : policy,
        // At once behind another page: nothing moves there, and a scroll that
        // waits to go on takes no taps.
        duration: TickerMode.of(target) ? const Duration(milliseconds: 300) : Duration.zero,
        curve: Curves.easeOut,
      );
    });
  }

  /// Ko Toe Pwar with a thumbs up, above what was read. Null when that would
  /// say too much: nothing was read, an amount is missing, or some of it may be
  /// saved already.
  Widget? buildReadDone() {
    final read = justRead;
    if (read == null || read.isEmpty) return null;
    if (entries.any((entry) => entry.data.needsAmount || isMarked(entry))) return null;
    return MascotSays(
      key: ObjectKey(read), // once for each reading
      pose: MascotPose.aibuddyHappy,
      motion: MascotMotion.like,
      text: AppLocalizations.of(context).mascotRead(entries.where((entry) => !_typed.contains(entry)).length),
      size: entries.length == 1 ? 110 : 72,
    );
  }
}

/// One way to add an entry, in [showAddChoices].
typedef AddChoice = ({IconData icon, String title, String subtitle, VoidCallback onTap});

/// A bottom sheet with the ways to add something; it closes before a choice
/// goes on.
Future<void> showAddChoices(BuildContext context, {required String title, required List<AddChoice> choices}) =>
    showAppBottomSheet<void>(
      context: context,
      // Scrolls: with large text it is higher than a small phone.
      builder: (sheetContext) => SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: Theme.of(sheetContext).textTheme.titleLarge),
            const SizedBox(height: 16),
            Container(
              decoration: BoxDecoration(
                color: Theme.of(sheetContext).cardTheme.color,
                borderRadius: BorderRadius.circular(16),
                boxShadow: const [BoxShadow(color: Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
              ),
              clipBehavior: Clip.antiAlias,
              child: Column(
                children: [
                  for (final (i, choice) in choices.indexed) ...[
                    if (i > 0) const Divider(height: 1, indent: 70),
                    AppListRow(
                      icon: choice.icon,
                      iconBg: Theme.of(sheetContext).colorScheme.secondaryContainer,
                      title: choice.title,
                      subtitle: choice.subtitle,
                      subtitleLines: 12, // whole, with large text too
                      onTap: () {
                        Navigator.pop(sheetContext);
                        choice.onTap();
                      },
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
    );

/// "Add another entry" under what was read.
class AddAnotherButton extends StatelessWidget {
  const AddAnotherButton({super.key = buttonKey, required this.onPressed});

  static const Key buttonKey = ValueKey('read-add-another');

  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) => SizedBox(
        width: double.infinity,
        child: OutlinedButton.icon(
          onPressed: onPressed,
          icon: const Icon(Icons.playlist_add_rounded),
          label: Text(AppLocalizations.of(context).addAnotherEntry, textAlign: TextAlign.center),
        ),
      );
}

/// The red box with what went wrong, and [children] to put it right.
class ReadErrorBox extends StatelessWidget {
  const ReadErrorBox(this.message, {super.key, this.children = const []});

  final String message;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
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
              const SizedBox(width: 12),
              Expanded(child: Text(message, style: TextStyle(color: scheme.onErrorContainer))),
            ],
          ),
          ...children,
        ],
      ),
    );
  }
}

/// How sure the reading is, in percent.
class ConfidencePill extends StatelessWidget {
  const ConfidencePill(this.confidence, {super.key, this.dense = false});

  final double confidence;
  final bool dense;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final (background, foreground) = switch (confidence) {
      >= 0.8 => (scheme.primaryContainer, AppTheme.accentFor(context)),
      >= 0.5 => (scheme.tertiaryContainer, scheme.tertiary),
      _ => (scheme.errorContainer, scheme.error),
    };
    return StatusPill(
      label: '${(confidence * 100).toStringAsFixed(0)}%',
      background: background,
      foreground: foreground,
      dense: dense,
    );
  }
}

/// The button that saves the ticked entries. It says how many they are.
const saveTickedKey = ValueKey('save-ticked');

/// "Selected total": [total] as [voiceSelectedTotal] writes it.
class SelectedTotalBar extends StatelessWidget {
  const SelectedTotalBar(this.total, {super.key});

  final String total;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
      margin: const EdgeInsets.only(top: 4),
      decoration: BoxDecoration(color: scheme.primaryContainer, borderRadius: BorderRadius.circular(16)),
      // Under each other where they don't fit beside each other.
      child: Wrap(
        alignment: WrapAlignment.spaceBetween,
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 8,
        children: [
          Text(
            AppLocalizations.of(context).selectedTotalLabel,
            style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.jadeLabel2For(context)),
          ),
          FittedBox(
            fit: BoxFit.scaleDown,
            child: Text(total, style: AppTheme.money(18, weight: FontWeight.w800, color: scheme.onPrimaryContainer)),
          ),
        ],
      ),
    );
  }
}

/// A line above Save that says why it is off.
class SaveBlockedText extends StatelessWidget {
  const SaveBlockedText(this.text, {super.key});

  final String text;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Text(
          text,
          style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: Theme.of(context).colorScheme.error),
        ),
      );
}

/// One of the entries that were read or added. "Edit details", or a tap on the
/// card, corrects it in the entry form; the amount and the tick keep their own
/// taps.
class ReadEntryCard extends StatelessWidget {
  const ReadEntryCard({
    super.key,
    required this.index,
    required this.entry,
    required this.busy,
    required this.isFamilyBook,
    required this.walletOnly,
    required this.onEdit,
    required this.onAmount,
    required this.onTick,
    required this.onAccount,
    this.isMarked = false,
    this.footer,
  });

  static Key cardKey(int index) => ValueKey('voice-item-$index');
  static Key tickKey(int index) => ValueKey('voice-item-tick-$index');
  static Key editKey(int index) => ValueKey('voice-item-edit-$index');

  /// Its place in the list (the keys carry it).
  final int index;
  final HeldEntry entry;
  final bool busy;
  final bool isFamilyBook;

  /// For the family only from its wallet: one of several.
  final bool walletOnly;
  final VoidCallback onEdit;
  final VoidCallback onAmount;
  final VoidCallback onTick;
  final ValueChanged<String> onAccount;

  /// It may be saved already.
  final bool isMarked;
  final Widget? footer;

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final t = entry.data;
    final isOn = entry.isOn;
    final isInflow = t.type == TransactionType.inflow;
    final amountColor = isInflow ? AppTheme.accentFor(context) : scheme.error;
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: InkWell(
        key: cardKey(index),
        onTap: busy ? null : onEdit,
        borderRadius: BorderRadius.circular(16),
        child: Ink(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: isOn ? Theme.of(context).cardTheme.color : AppTheme.offCardFor(context),
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: isOn ? amountColor.withValues(alpha: 0.3) : scheme.outline),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (isMarked) const SentBeforeNote(),
              Row(
                children: [
                  Container(
                    width: 40,
                    height: 40,
                    decoration: BoxDecoration(
                      color: isInflow ? scheme.primaryContainer : scheme.errorContainer,
                      shape: BoxShape.circle,
                    ),
                    child: Icon(
                      isInflow ? Icons.arrow_upward_rounded : Icons.arrow_downward_rounded,
                      color: amountColor,
                      size: 20,
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    // A long amount goes under the category, on a small phone
                    // and with large text.
                    child: Wrap(
                      alignment: WrapAlignment.spaceBetween,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      spacing: 8,
                      runSpacing: 6,
                      children: [
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              t.subCategory,
                              style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                            const SizedBox(height: 2),
                            Text(
                              t.mainCategory,
                              style:
                                  TextStyle(fontSize: 12, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ],
                        ),
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.end,
                          children: [
                            // Tap to enter / correct the amount.
                            GestureDetector(
                              onTap: busy ? null : onAmount,
                              child: FittedBox(
                                fit: BoxFit.scaleDown,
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
                            ),
                            const SizedBox(height: 4),
                            ConfidencePill(t.confidence, dense: true),
                          ],
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 2),
                  // Ticks / unticks it for saving (the card opens the form).
                  IconButton(
                    tooltip: localizations.saveThisOne,
                    key: tickKey(index),
                    onPressed: busy ? null : onTick,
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
              Padding(
                padding: const EdgeInsets.only(top: 10),
                child: Container(height: 1, color: scheme.outlineVariant),
              ),
              if (isOn && t.needsAmount)
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: InkWell(
                    onTap: busy ? null : onAmount,
                    child: Text(
                      localizations.amountNeededHint,
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.error),
                    ),
                  ),
                ),
              // Ticked or not, what tells it from the others and why it is unsure: the shop or the person, the date
              // (the AI may have resolved "yesterday" to the wrong day), and the AI's note under them.
              if ((t.description ?? '').trim().isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: Text(
                    t.description!.trim(),
                    style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              Padding(
                padding: const EdgeInsets.only(top: 10),
                child: Text(
                  AppDates.full(context, t.date),
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                ),
              ),
              if (isOn) ...[
                // The account it is paid from / received into.
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: IgnorePointer(
                    ignoring: busy,
                    child: AccountPickerField(
                      currency: t.currency,
                      isFamilyBook: isFamilyBook,
                      selectedId: t.accountId,
                      isIncome: isInflow,
                      walletOnly: walletOnly,
                      onChanged: onAccount,
                      label: isInflow ? localizations.accountReceivedInto : localizations.accountPaidFrom,
                    ),
                  ),
                ),
                // Chosen in the form (family book): who it was for.
                if (t.forWhom != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Text(
                      '${localizations.forWhomLabel}: '
                      '${forWhomSummary(localizations, t.forWhom!, Provider.of<FamilyProvider?>(context))}',
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                    ),
                  ),
              ],
              if ((t.reasoning ?? '').trim().isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(
                    t.reasoning!,
                    style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant, height: 1.4),
                  ),
                ),
              // Says that it can be corrected: the card alone doesn't show it.
              TextButton.icon(
                key: editKey(index),
                onPressed: busy ? null : onEdit,
                style: TextButton.styleFrom(padding: const EdgeInsets.symmetric(horizontal: 8)),
                icon: const Icon(Icons.edit_note_rounded),
                label: Text(localizations.editDetailsButton),
              ),
              if (footer != null) footer!,
            ],
          ),
        ),
      ),
    );
  }
}
