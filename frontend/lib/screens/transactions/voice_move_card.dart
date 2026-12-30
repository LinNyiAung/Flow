import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/voice_image_models.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/widgets/account_picker_field.dart';
import 'package:frontend/widgets/entries_save.dart';
import 'package:frontend/widgets/status_pill.dart';
import 'package:provider/provider.dart';

/// Why a ticked move can't be saved yet.
enum VoiceMoveProblem {
  /// A side is not chosen (the reading couldn't match it).
  chooseAccounts,

  /// The money's currency has fewer than two accounts to move between.
  needsTwoAccounts,

  /// The accounts aren't read yet: blocks saving, with nothing to say.
  accountsLoading,

  /// The accounts couldn't be read.
  accountsUnavailable,
}

/// The accounts a move in [item]'s currency can go between: the person's
/// non-archived accounts in it (never the family wallet).
List<Account> voiceMoveAccounts(AccountProvider? provider, ExtractedTransactionData item) => [
      for (final a in provider?.activeAccounts ?? const <Account>[])
        if (a.currency == item.currency.code) a,
    ];

/// The side ids of [item] that are still usable: an account that is on the
/// list, and a to-side that differs from the from-side. null: not chosen.
({String? from, String? to}) voiceMoveSides(AccountProvider? provider, ExtractedTransactionData item) {
  final ids = {for (final a in voiceMoveAccounts(provider, item)) a.id};
  final from = ids.contains(item.accountId) ? item.accountId : null;
  final to = ids.contains(item.toAccountId) && item.toAccountId != from ? item.toAccountId : null;
  return (from: from, to: to);
}

/// Null when the move can be saved.
VoiceMoveProblem? voiceMoveProblem(AccountProvider? provider, ExtractedTransactionData item) {
  if (voiceMoveAccounts(provider, item).length < 2) {
    // Too few is only known once the accounts are read (as in Move money).
    if (provider != null && !provider.loaded) {
      return provider.error == null ? VoiceMoveProblem.accountsLoading : VoiceMoveProblem.accountsUnavailable;
    }
    return VoiceMoveProblem.needsTwoAccounts;
  }
  final sides = voiceMoveSides(provider, item);
  return sides.from == null || sides.to == null ? VoiceMoveProblem.chooseAccounts : null;
}

/// The message under the list for the first blocked move, or null.
String? voiceMoveMessage(AppLocalizations l, VoiceMoveProblem? problem) => switch (problem) {
      null || VoiceMoveProblem.accountsLoading => null,
      VoiceMoveProblem.accountsUnavailable => l.voiceMoveAccountsLoadFailed,
      VoiceMoveProblem.chooseAccounts => l.voiceMoveChooseAccounts,
      VoiceMoveProblem.needsTwoAccounts => l.voiceMoveNeedsTwoAccounts,
    };

/// A move the reading found ("moved 50,000 from KBZPay to cash"): from -> to
/// and the amount, with a field for each side. Not an entry: it has no category
/// and is left out of the selected total.
class VoiceMoveCard extends StatelessWidget {
  const VoiceMoveCard({
    super.key,
    required this.index,
    required this.item,
    required this.isOn,
    required this.busy,
    required this.onTick,
    required this.onAmount,
    required this.onFrom,
    required this.onTo,
    required this.onDate,
    this.isMarked = false,
  });

  static Key cardKey(int index) => ValueKey('voice-move-$index');
  static Key fromKey(int index) => ValueKey('voice-move-from-$index');
  static Key toKey(int index) => ValueKey('voice-move-to-$index');
  static Key tickKey(int index) => ValueKey('voice-move-tick-$index');
  static Key dateKey(int index) => ValueKey('voice-move-date-$index');

  /// The item's place in the list (the keys carry it).
  final int index;
  final ExtractedTransactionData item;
  final bool isOn;
  final bool busy;
  final VoidCallback onTick;
  final VoidCallback onAmount;
  final ValueChanged<String> onFrom;
  final ValueChanged<String> onTo;
  final VoidCallback onDate;

  /// It may be saved already.
  final bool isMarked;

  Future<void> _pick(BuildContext context, List<Account> choices, String? current, ValueChanged<String> onPicked) async {
    final picked = await showModalBottomSheet<String>(
      context: context,
      showDragHandle: true,
      builder: (sheetContext) {
        return SafeArea(
          child: ListView(
            shrinkWrap: true,
            children: [
              for (final a in choices)
                ListTile(
                  key: AccountPickerField.choiceKey(a.id),
                  leading: Icon(accountKindIcon(a.kind)),
                  title: Text(a.name),
                  trailing: a.id == current ? Icon(Icons.check_rounded, color: AppTheme.accentFor(sheetContext)) : null,
                  onTap: () => Navigator.pop(sheetContext, a.id),
                ),
            ],
          ),
        );
      },
    );
    if (picked != null) onPicked(picked);
  }

  /// [loading]: the accounts aren't read yet, so a missing [account] is no
  /// mistake and there is nothing to choose from.
  Widget _side(BuildContext context, Key key, String label, Account? account, VoidCallback onTap,
      {required bool loading}) {
    final scheme = Theme.of(context).colorScheme;
    final l = AppLocalizations.of(context);
    final missing = account == null && !loading;
    return InkWell(
      key: key,
      onTap: busy || loading ? null : onTap,
      borderRadius: BorderRadius.circular(12),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: missing ? scheme.error : scheme.outline),
        ),
        child: Row(
          children: [
            Icon(account == null ? Icons.add_circle_outline_rounded : accountKindIcon(account.kind), color: scheme.onSurface),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(label, style: TextStyle(fontSize: 11, fontWeight: FontWeight.w500, color: scheme.onSurfaceVariant)),
                  Text(
                    account?.name ?? (loading ? '' : l.moveChooseAccount),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w600,
                      color: missing ? scheme.error : null,
                    ),
                  ),
                ],
              ),
            ),
            Icon(Icons.expand_more_rounded, color: scheme.onSurfaceVariant),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final provider = Provider.of<AccountProvider?>(context);
    final accounts = voiceMoveAccounts(provider, item);
    final sides = voiceMoveSides(provider, item);
    Account? named(String? id) => accounts.where((a) => a.id == id).firstOrNull;
    final from = named(sides.from);
    final to = named(sides.to);
    final loading = provider != null && !provider.loaded;
    final color = AppTheme.accentFor(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Ink(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: isOn ? Theme.of(context).cardTheme.color : AppTheme.offCardFor(context),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: isOn ? color.withValues(alpha: 0.3) : scheme.outline),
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
                  decoration: BoxDecoration(color: scheme.primaryContainer, shape: BoxShape.circle),
                  child: Icon(Icons.swap_horiz_rounded, color: color, size: 22),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    l.moveBetweenMine,
                    style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                const SizedBox(width: 8),
                GestureDetector(
                  onTap: busy ? null : onAmount,
                  child: item.needsAmount
                      ? StatusPill(
                          label: l.amountNeededLabel,
                          background: scheme.errorContainer,
                          foreground: scheme.error,
                          dense: true,
                        )
                      : Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(formatMoney(item.amount, item.currency), style: AppTheme.money(15, weight: FontWeight.w800, color: color)),
                            const SizedBox(width: 4),
                            Icon(Icons.edit_rounded, size: 14, color: scheme.onSurfaceVariant),
                          ],
                        ),
                ),
                const SizedBox(width: 2),
                IconButton(
                  tooltip: l.saveThisOne,
                  key: VoiceMoveCard.tickKey(index),
                  onPressed: busy ? null : onTick,
                  isSelected: isOn,
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(minWidth: 40, minHeight: 40),
                  icon: Icon(
                    isOn ? Icons.check_circle_rounded : Icons.radio_button_unchecked_rounded,
                    color: isOn ? color : AppTheme.hintFor(context),
                  ),
                ),
              ],
            ),
            if (isOn) ...[
              const SizedBox(height: 10),
              _side(context, VoiceMoveCard.fromKey(index), l.moveFrom, from,
                  () => _pick(context, accounts, from?.id, onFrom),
                  loading: loading),
              const SizedBox(height: 8),
              _side(context, VoiceMoveCard.toKey(index), l.moveTo, to,
                  () => _pick(context, [for (final a in accounts) if (a.id != from?.id) a], to?.id, onTo),
                  loading: loading),
              // Tap to correct a misheard date: a saved move can't be edited.
              InkWell(
                key: VoiceMoveCard.dateKey(index),
                onTap: busy ? null : onDate,
                borderRadius: BorderRadius.circular(8),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 48),
                  child: Row(
                    children: [
                      Icon(Icons.event_rounded, size: 16, color: scheme.onSurfaceVariant),
                      const SizedBox(width: 8),
                      Flexible(
                        child: Text(
                          AppDates.full(context, item.date),
                          style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: scheme.onSurfaceVariant),
                        ),
                      ),
                      const SizedBox(width: 6),
                      Icon(Icons.edit_rounded, size: 14, color: scheme.onSurfaceVariant),
                    ],
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
