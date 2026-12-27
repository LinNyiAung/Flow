import 'package:flutter/material.dart';
import 'package:frontend/models/family.dart';
import 'package:frontend/models/transaction.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/transaction_provider.dart';
import 'package:frontend/screens/family/family_ui.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/family_entries.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/move_route.dart';
import 'package:frontend/widgets/app_bar_title.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/save_guard.dart';
import 'package:provider/provider.dart';

/// One leg of a move (between two of the person's accounts, or with the family
/// wallet), read-only: a move can't be edited. It shows where the money came
/// from and went to ([siblings]: the list it was opened from, for the other
/// leg of a move between own accounts). Its maker (see [madeMove]) can undo it,
/// which removes both legs; the screen then closes with [undoneResult]. A
/// family bill's payment (`family_payment`) is undone by deleting the bill.
class MoveDetailView extends StatefulWidget {
  const MoveDetailView({super.key, required this.transaction, this.siblings = const [], this.book});

  static const Key undoKey = ValueKey('move-undo');
  static const Key undoConfirmKey = ValueKey('move-undo-confirm');
  static const Key fromKey = ValueKey('move-from');
  static const Key toKey = ValueKey('move-to');

  /// What the screen returns once the move was undone.
  static const String undoneResult = 'undone';

  final Transaction transaction;
  final List<Transaction> siblings;

  /// The leg's book when it may not be the app's current one; null: that one.
  final BookMode? book;

  @override
  State<MoveDetailView> createState() => _MoveDetailViewState();
}

class _MoveDetailViewState extends State<MoveDetailView> with SaveGuard {
  String? _error;

  bool _familyBook({bool listen = true}) =>
      widget.book == null ? showsFamilyBook(context, listen: listen) : widget.book == BookMode.family;

  @override
  void initState() {
    super.initState();
    // The names of the two accounts, when no screen has read them yet (a page
    // that was reloaded). The family book shows none.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || _familyBook(listen: false)) return;
      final accounts = Provider.of<AccountProvider?>(context, listen: false);
      if (accounts != null && !accounts.loaded && !accounts.isLoading) accounts.load();
    });
  }

  Future<void> _confirmUndo() async {
    final l = AppLocalizations.of(context);
    final confirmed = await showAppBottomSheet<bool>(
      context: context,
      builder: (sheetContext) => FamilyConfirmSheet(
        icon: Icons.undo_rounded,
        title: l.undoTransfer,
        // A family-wallet leg's record lands in the family book, from either book.
        message: widget.transaction.moveKind == 'family_wallet'
            ? '${l.undoTransferConfirm} ${l.familyDeletedListedNote}'
            : l.undoTransferConfirm,
        actionLabel: l.undoTransfer,
        actionKey: MoveDetailView.undoConfirmKey,
        onConfirm: () => Navigator.pop(sheetContext, true),
      ),
    );
    if (confirmed != true || !mounted) return;
    await guardSave(_undo);
  }

  Future<void> _undo() async {
    final l = AppLocalizations.of(context);
    final transactions = Provider.of<TransactionProvider>(context, listen: false);
    setState(() => _error = null);
    try {
      await transactions.undoMove(widget.transaction.moveId!, context: context);
      if (mounted) Provider.of<AccountProvider?>(context, listen: false)?.load();
      closeForm(MoveDetailView.undoneResult);
    } catch (e) {
      if (!mounted) return;
      // A Family-mode `no_family`: the app goes back to Personal and says why.
      if (e is ApiException && e.reported) return;
      final message = moveErrorMessage(l, e);
      setState(() => _error = message);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final t = widget.transaction;
    final familyBook = _familyBook();
    final family = Provider.of<FamilyProvider?>(context);
    final mine = madeMove(t, familyBook: familyBook, family: family);
    final payment = t.moveKind == 'family_payment';
    // A read-only family refuses an undo of a move that touches its wallet.
    final readOnly = t.moveKind != 'own_accounts' && (family?.readOnly ?? false);
    final ends = moveEnds(
      l,
      t,
      familyBook: familyBook,
      accounts: Provider.of<AccountProvider?>(context)?.accounts ?? const [],
      siblings: widget.siblings,
      family: family,
    );
    final isInflow = t.type == TransactionType.inflow;
    final addedBy = t.addedBy;

    return FormGuard(
      saving: isSaving,
      child: Scaffold(
      appBar: AppBar(
        leading: IconButton(tooltip: l.goBack, icon: const Icon(Icons.arrow_back_rounded), onPressed: () => Navigator.pop(context)),
        titleSpacing: 0,
        title: AppBarTitle(l.transferTitle, style: const TextStyle(fontSize: 18)),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _card(
                context,
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 20, 16, 20),
                  child: Column(
                    children: [
                      Container(
                        width: 52,
                        height: 52,
                        decoration: BoxDecoration(color: scheme.secondaryContainer, shape: BoxShape.circle),
                        child: Icon(Icons.swap_horiz_rounded, color: scheme.onSecondaryContainer, size: 28),
                      ),
                      const SizedBox(height: 12),
                      Text(
                        moveRouteText(
                          l,
                          t,
                          familyBook: familyBook,
                          accounts: Provider.of<AccountProvider?>(context)?.accounts ?? const [],
                          siblings: widget.siblings,
                          family: family,
                        ),
                        textAlign: TextAlign.center,
                        style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
                      ),
                      const SizedBox(height: 8),
                      FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Text(
                          formatMoney(isInflow ? t.amount : -t.amount, t.currency, showPlus: true),
                          maxLines: 1,
                          style: AppTheme.money(34,
                              weight: FontWeight.w800, color: isInflow ? AppTheme.accentFor(context) : scheme.onSurface),
                        ),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        AppDates.full(context, t.date),
                        style: TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant),
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 14),
              _card(
                context,
                Column(
                  children: [
                    _line(context, Icons.north_east_rounded, '${l.moveFrom}: ${ends.from ?? l.moveBetweenMine}',
                        key: MoveDetailView.fromKey),
                    const Divider(height: 1, indent: 52),
                    _line(context, Icons.south_west_rounded, '${l.moveTo}: ${ends.to ?? l.moveBetweenMine}',
                        key: MoveDetailView.toKey),
                    const Divider(height: 1, indent: 52),
                    if (addedBy != null) ...[
                      _line(context, Icons.person_rounded, l.addedByName(memberRefName(l, addedBy, family))),
                      const Divider(height: 1, indent: 52),
                    ],
                    if ((t.description ?? '').trim().isNotEmpty) ...[
                      _line(context, Icons.notes_rounded, t.description!.trim()),
                      const Divider(height: 1, indent: 52),
                    ],
                    _line(context, Icons.info_outline_rounded, payment ? l.moveIsPaymentNote : l.transferNotIncome,
                        muted: true),
                  ],
                ),
              ),
              if (_error != null)
                Container(
                  margin: const EdgeInsets.only(top: 16),
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(color: scheme.errorContainer, borderRadius: BorderRadius.circular(12)),
                  child: Row(
                    children: [
                      Icon(Icons.error_outline_rounded, color: scheme.error),
                      const SizedBox(width: 8),
                      Expanded(child: Text(_error!, style: TextStyle(color: scheme.onErrorContainer))),
                    ],
                  ),
                ),
              const SizedBox(height: 20),
              if (payment)
                const SizedBox.shrink()
              else if (mine && !readOnly)
                OutlinedButton.icon(
                  key: MoveDetailView.undoKey,
                  style: OutlinedButton.styleFrom(
                    foregroundColor: scheme.error,
                    side: BorderSide(color: scheme.error),
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
                  ),
                  onPressed: isSaving ? null : _confirmUndo,
                  icon: isSaving
                      ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.undo_rounded),
                  label: Text(l.undoTransfer, textAlign: TextAlign.center),
                )
              else
                _note(context, mine ? l.familyReadOnlyBanner : l.transferOnlyMakerUndo),
            ],
          ),
        ),
      ),
      ),
    );
  }

  Widget _card(BuildContext context, Widget child) => Container(
        decoration: BoxDecoration(
          color: Theme.of(context).cardTheme.color,
          borderRadius: BorderRadius.circular(16),
          boxShadow: const [BoxShadow(color: Color(0x14101815), blurRadius: 3, offset: Offset(0, 1))],
        ),
        clipBehavior: Clip.antiAlias,
        child: child,
      );

  /// An icon and a text that wraps (never cut short).
  Widget _line(BuildContext context, IconData icon, String text, {bool muted = false, Key? key}) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      key: key,
      padding: const EdgeInsets.all(14),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: muted ? scheme.onSurfaceVariant : scheme.onSurface),
          const SizedBox(width: 14),
          Expanded(
            child: Text(
              text,
              style: TextStyle(
                fontSize: muted ? 13 : 15,
                fontWeight: muted ? FontWeight.w500 : FontWeight.w600,
                height: 1.4,
                color: muted ? scheme.onSurfaceVariant : scheme.onSurface,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _note(BuildContext context, String text) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: AppTheme.trackFor(context), borderRadius: BorderRadius.circular(12)),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.lock_outline_rounded, color: scheme.onSurfaceVariant, size: 20),
          const SizedBox(width: 10),
          Expanded(
            child: Text(text, style: TextStyle(fontSize: 13, color: scheme.onSurfaceVariant, height: 1.4)),
          ),
        ],
      ),
    );
  }
}
