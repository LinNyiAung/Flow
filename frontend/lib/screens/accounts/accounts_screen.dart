import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/screens/accounts/account_history_screen.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/typed_amount.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart' show AmountDigitsFormatter;
import 'package:frontend/widgets/money_axis.dart';
import 'package:frontend/widgets/progress_meter.dart';
import 'package:provider/provider.dart';

/// The person's accounts with their balances: a total per currency, the
/// accounts in their own order (drag to reorder), the archived ones in a
/// collapsed section. Tapping an account opens its history. The family
/// wallet's line offers "Set real balance" to members who can write.
class AccountsScreen extends StatefulWidget {
  const AccountsScreen({super.key});

  static Key walletMenuKey(String walletId) => ValueKey('wallet-menu-$walletId');

  @override
  State<AccountsScreen> createState() => _AccountsScreenState();
}

enum _Action { edit, setBalance, archive, restore, delete }

class _AccountsScreenState extends State<AccountsScreen> {
  bool _showArchived = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<AccountProvider>().load();
    });
  }

  void _say(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  /// Runs [call]; a refusal is shown with the server's own message.
  Future<bool> _try(Future<void> Function() call) async {
    try {
      await call();
      return true;
    } catch (e) {
      if (mounted) _say(e.toString().replaceAll('Exception: ', ''));
      return false;
    }
  }

  Future<void> _onAction(_Action action, Account account) async {
    final l = AppLocalizations.of(context);
    final provider = context.read<AccountProvider>();
    switch (action) {
      case _Action.edit:
        await AccountEditSheet.show(context, account: account);
      case _Action.setBalance:
        await _setBalance(account);
      case _Action.archive:
        await _try(() => provider.archive(account.id));
      case _Action.restore:
        await _try(() => provider.restore(account.id));
      case _Action.delete:
        final ok = await showDialog<bool>(
          context: context,
          builder: (ctx) => AlertDialog(
            title: Text(account.name),
            content: Text(l.accountDeleteConfirm),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(l.dialogCancel)),
              TextButton(onPressed: () => Navigator.pop(ctx, true), child: Text(l.delete)),
            ],
          ),
        );
        if (ok == true && await _try(() => provider.delete(account.id)) && mounted) _say(l.accountDeleted);
    }
  }

  Future<void> _setBalance(Account account) async {
    final l = AppLocalizations.of(context);
    final provider = context.read<AccountProvider>();
    final value = await showDialog<double>(
      context: context,
      builder: (_) => _SetBalanceDialog(account.currencyEnum),
    );
    if (value == null || !mounted) return;
    if (await _try(() => provider.setBalance(account.id, value)) && mounted) _say(l.accountBalanceUpdated);
  }

  /// "Set real balance" for the family wallet in one currency: the server
  /// takes the wallet's own id (the correction goes in the family book).
  Future<void> _setWalletBalance(FamilyWalletBalance wallet) async {
    final l = AppLocalizations.of(context);
    final provider = context.read<AccountProvider>();
    final value = await showDialog<double>(
      context: context,
      builder: (_) => _SetBalanceDialog(wallet.currencyEnum),
    );
    if (value == null || !mounted) return;
    if (await _try(() => provider.setBalance(wallet.id, value)) && mounted) _say(l.accountBalanceUpdated);
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final provider = context.watch<AccountProvider>();
    final active = provider.activeAccounts;
    final archived = provider.archivedAccounts;
    final totals = provider.totals();
    final wallets = provider.familyWallet ?? const <FamilyWalletBalance>[];
    final shares = balanceShares(provider.accounts);
    final barWidth = _barWidth([...active, if (_showArchived) ...archived], shares);
    return Scaffold(
      appBar: AppBar(
        title: Text(l.accountsTitle),
        actions: [
          IconButton(
            key: const ValueKey('accounts-move-money'),
            icon: const Icon(Icons.swap_horiz_rounded),
            tooltip: l.transferMoveButton,
            onPressed: () async {
              final moved = await Navigator.push<bool>(
                context,
                MaterialPageRoute(builder: (_) => const MoveMoneyScreen()),
              );
              if (moved == true && mounted) _say(l.transferDone);
            },
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton(
        tooltip: l.accountAdd,
        onPressed: () => AccountEditSheet.show(context),
        child: const Icon(Icons.add_rounded),
      ),
      body: provider.accounts.isEmpty
          ? Center(child: _emptyState(l, provider))
          : ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 96),
              children: [
                if (provider.error != null && !provider.isLoading) _reloadBanner(l, provider),
                _totalsCard(l, totals, wallets),
                const SizedBox(height: 8),
                ReorderableListView(
                  shrinkWrap: true,
                  physics: const NeverScrollableScrollPhysics(),
                  buildDefaultDragHandles: false,
                  onReorder: (from, to) {
                    final ids = [for (final a in active) a.id];
                    if (to > from) to--;
                    ids.insert(to, ids.removeAt(from));
                    _try(() => provider.reorder(ids));
                  },
                  children: [
                    for (var i = 0; i < active.length; i++)
                      _row(l, active[i], shares[active[i].id], barWidth, key: ValueKey(active[i].id), dragIndex: i),
                  ],
                ),
                if (archived.isNotEmpty) ...[
                  ListTile(
                    key: const ValueKey('archivedHeader'),
                    contentPadding: EdgeInsets.zero,
                    title: Text(l.accountArchivedSection(archived.length),
                        style: const TextStyle(fontWeight: FontWeight.w600)),
                    trailing: Icon(_showArchived ? Icons.expand_less_rounded : Icons.expand_more_rounded),
                    onTap: () => setState(() => _showArchived = !_showArchived),
                  ),
                  if (_showArchived) for (final a in archived) _row(l, a, shares[a.id], barWidth, key: ValueKey(a.id)),
                ],
              ],
            ),
    );
  }

  /// A reload that failed while the old list is still shown.
  Widget _reloadBanner(AppLocalizations l, AccountProvider provider) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      key: const ValueKey('accounts-reload-error'),
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        children: [
          Icon(Icons.error_outline_rounded, size: 18, color: scheme.error),
          const SizedBox(width: 8),
          Expanded(
            child: Text(l.accountsReloadFailed,
                maxLines: 3, overflow: TextOverflow.ellipsis, style: TextStyle(color: scheme.error)),
          ),
          TextButton(onPressed: provider.load, child: Text(l.tryAgain)),
        ],
      ),
    );
  }

  Widget _emptyState(AppLocalizations l, AccountProvider provider) {
    final scheme = Theme.of(context).colorScheme;
    if (provider.isLoading) return const CircularProgressIndicator();
    if (provider.error != null) {
      return Column(mainAxisSize: MainAxisSize.min, children: [
        Text(provider.error!, style: TextStyle(color: scheme.onSurfaceVariant), textAlign: TextAlign.center),
        TextButton(onPressed: provider.load, child: Text(l.tryAgain)),
      ]);
    }
    return Padding(
      padding: const EdgeInsets.all(24),
      child: Text(l.accountsEmpty, style: TextStyle(color: scheme.onSurfaceVariant), textAlign: TextAlign.center),
    );
  }

  /// Spelled out in full, so a figure looks the same wherever it is put and is
  /// measured as it is drawn.
  TextStyle _figureStyle({double size = 14, FontWeight weight = FontWeight.w600}) =>
      Theme.of(context).textTheme.bodyMedium!.copyWith(fontSize: size, fontWeight: weight);

  Text _amount(double value, Currency currency, {double size = 14, FontWeight weight = FontWeight.w600}) => Text(
        formatMoney(value, currency),
        style: _figureStyle(size: size, weight: weight).copyWith(
          color: value < 0 && !roundsToZero(value, currency)
              ? Theme.of(context).colorScheme.error
              : Theme.of(context).colorScheme.onSurface,
        ),
      );

  Widget _totalsCard(AppLocalizations l, Map<String, double> totals, List<FamilyWalletBalance> wallets) {
    final scheme = Theme.of(context).colorScheme;
    final label = TextStyle(color: scheme.onSurfaceVariant);
    // A family whose owner's plan lapsed is read-only: nobody corrects it.
    final canWrite = !(Provider.of<FamilyProvider?>(context)?.readOnly ?? false);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(l.accountTotal, style: label),
            for (final e in totals.entries)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: _labelled(
                  Text(e.key.toUpperCase(), style: label),
                  _amount(e.value, Currency.fromString(e.key), size: 18, weight: FontWeight.w700),
                ),
              ),
            for (final w in wallets)
              Padding(
                padding: const EdgeInsets.only(top: 10),
                child: Row(
                  children: [
                    Expanded(
                      child: _labelled(
                        Text('${l.accountFamilyWallet} (${w.currency.toUpperCase()})', style: label),
                        _amount(w.balance, w.currencyEnum, size: 14),
                      ),
                    ),
                    if (canWrite)
                      PopupMenuButton<_Action>(
                        key: AccountsScreen.walletMenuKey(w.id),
                        onSelected: (_) => _setWalletBalance(w),
                        itemBuilder: (_) => [
                          PopupMenuItem(value: _Action.setBalance, child: Text(l.accountSetBalance)),
                        ],
                      ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }

  /// A label and its figure on one line; the figure drops to the next when
  /// both don't fit (a narrow phone, large text).
  Widget _labelled(Widget label, Widget figure) => SizedBox(
        width: double.infinity,
        child: Wrap(
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: 12,
          children: [label, FittedBox(fit: BoxFit.scaleDown, child: figure)],
        ),
      );

  Widget _row(AppLocalizations l, Account a, double? share, double barWidth, {required Key key, int? dragIndex}) {
    final scheme = Theme.of(context).colorScheme;
    final below = !_fitsBeside(a, share);
    final balance = _amount(a.balance, a.currencyEnum);
    return ListTile(
      key: key,
      contentPadding: EdgeInsets.zero,
      leading: Icon(accountKindIcon(a.kind), color: scheme.primary),
      title: Text(a.name, maxLines: 1, overflow: TextOverflow.ellipsis),
      subtitle: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (below) FittedBox(fit: BoxFit.scaleDown, child: balance),
          Text('${l.accountKindName(a.kind)} · ${a.currency.toUpperCase()}'),
          if (share != null) _shareLine(l, a, share, barWidth),
        ],
      ),
      onTap: () => Navigator.push(context, MaterialPageRoute<void>(builder: (_) => AccountHistoryScreen(account: a))),
      trailing: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (!below) balance,
          PopupMenuButton<_Action>(
            onSelected: (action) => _onAction(action, a),
            itemBuilder: (_) => [
              PopupMenuItem(value: _Action.edit, child: Text(l.accountEdit)),
              PopupMenuItem(value: _Action.setBalance, child: Text(l.accountSetBalance)),
              if (a.archived)
                PopupMenuItem(value: _Action.restore, child: Text(l.accountRestore))
              else
                PopupMenuItem(value: _Action.archive, child: Text(l.accountArchive)),
              PopupMenuItem(value: _Action.delete, child: Text(l.delete)),
            ],
          ),
          if (dragIndex != null)
            ReorderableDragStartListener(
              index: dragIndex,
              child: Tooltip(message: l.accountDragToReorder, child: const Icon(Icons.drag_handle_rounded)),
            ),
        ],
      ),
    );
  }

  /// Whether the balance fits at the right of the row. The name must keep what
  /// it would have with the balance under it (half of that, for a name too long
  /// even then), and the share line a bar beside its percentage.
  bool _fitsBeside(Account a, double? share) {
    final under = _roomUnder(a);
    final name = chartTextSize(context, a.name, Theme.of(context).textTheme.bodyLarge!).width;
    var needed = name <= under ? name : under / 2;
    if (share != null) needed = math.max(needed, 32 + 8 + _percentWidth(share));
    return needed <= under - _balanceWidth(a);
  }

  /// The width of a row's texts with the balance under the name: the screen's
  /// less a notch, the list's and the tile's gaps, the icon, the menu and the
  /// handle.
  double _roomUnder(Account a) {
    final screen = MediaQuery.sizeOf(context).width - MediaQuery.paddingOf(context).horizontal;
    return screen - 32 - 24 - 16 - 16 - 48 - (a.archived ? 0 : 24);
  }

  double _balanceWidth(Account a) =>
      chartTextSize(context, formatMoney(a.balance, a.currencyEnum), _figureStyle()).width;

  double _percentWidth(double share) =>
      chartTextSize(context, shareLabel(share), Theme.of(context).textTheme.bodyMedium!).width;

  /// One length for every share bar, so they can be compared: what the row with
  /// the least room has.
  double _barWidth(List<Account> shown, Map<String, double> shares) {
    var width = double.infinity;
    for (final a in shown) {
      final share = shares[a.id];
      if (share == null) continue;
      final texts = _roomUnder(a) - (_fitsBeside(a, share) ? _balanceWidth(a) : 0);
      width = math.min(width, texts - 8 - _percentWidth(share));
    }
    return width;
  }

  /// The account's part of the money in its currency.
  Widget _shareLine(AppLocalizations l, Account a, double share, double barWidth) {
    final percent = shareLabel(share);
    return Padding(
      padding: const EdgeInsets.only(top: 4),
      child: Row(
        children: [
          Flexible(
            child: SizedBox(width: barWidth, child: ExcludeSemantics(child: ProgressMeter(value: share))),
          ),
          const SizedBox(width: 8),
          Text(percent, semanticsLabel: l.accountShareSpoken(percent, a.currency.toUpperCase())),
        ],
      ),
    );
  }
}

/// "Set real balance": one number field; pops the typed figure.
class _SetBalanceDialog extends StatefulWidget {
  const _SetBalanceDialog(this.currency);

  final Currency currency;

  @override
  State<_SetBalanceDialog> createState() => _SetBalanceDialogState();
}

class _SetBalanceDialogState extends State<_SetBalanceDialog> {
  late final TextEditingController _controller = TextEditingController();
  String? _problem;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _submit() {
    final read = readTypedAmount(_controller.text, widget.currency, AppLocalizations.of(context),
        zero: true, minus: true);
    if (read.value == null) {
      setState(() => _problem = read.problem);
      return;
    }
    Navigator.pop(context, read.value);
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    return AlertDialog(
      title: Text(l.accountSetBalance),
      // Large text and the keyboard leave little room.
      scrollable: true,
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(l.accountSetBalanceHint),
          const SizedBox(height: 12),
          TextField(
            controller: _controller,
            autofocus: true,
            keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
            inputFormatters: const [AmountDigitsFormatter()],
            decoration: InputDecoration(
              labelText: l.accountRealBalance,
              errorText: _problem,
              errorMaxLines: 10,
            ),
            onChanged: (_) {
              if (_problem != null) setState(() => _problem = null);
            },
            onSubmitted: (_) => _submit(),
          ),
        ],
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(l.dialogCancel)),
        TextButton(onPressed: _submit, child: Text(l.save)),
      ],
    );
  }
}
