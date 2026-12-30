import 'package:flutter/material.dart';
import 'package:frontend/models/account.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/screens/accounts/account_edit_sheet.dart';
import 'package:frontend/screens/accounts/account_history_screen.dart';
import 'package:frontend/screens/accounts/move_money_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/money.dart';
import 'package:frontend/utils/typed_amount.dart';
import 'package:frontend/widgets/amount_entry_dialog.dart' show AmountDigitsFormatter;
import 'package:frontend/widgets/app_drawer.dart';
import 'package:frontend/widgets/figure_row.dart';
import 'package:frontend/widgets/hero_card.dart';
import 'package:frontend/widgets/progress_meter.dart';
import 'package:frontend/widgets/stat_tile.dart';
import 'package:provider/provider.dart';

/// The person's accounts with their balances: a total per currency, the
/// accounts in their own order ("Change order" shows the drag handles), the
/// family's wallet, and the archived accounts in a collapsed section. Tapping
/// an account opens its history. The family wallet's row offers "Set real
/// balance" to members who can write.
class AccountsScreen extends StatefulWidget {
  const AccountsScreen({super.key});

  static Key walletMenuKey(String walletId) => ValueKey('wallet-menu-$walletId');

  @override
  State<AccountsScreen> createState() => _AccountsScreenState();
}

enum _Action { edit, setBalance, archive, restore, delete }

class _AccountsScreenState extends State<AccountsScreen> {
  /// Handles in place of the rows' menus.
  bool _ordering = false;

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
    final wallets = provider.familyWallet ?? const <FamilyWalletBalance>[];
    final shares = balanceShares(provider.accounts);
    final fromMenu = AppDrawer.opened(context);
    return Scaffold(
      drawer: fromMenu ? AppDrawer() : null,
      drawerEdgeDragWidth: MediaQuery.of(context).size.width * 0.15,
      appBar: AppBar(
        leading: fromMenu ? const MenuButton() : null,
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
          : RefreshIndicator(
              onRefresh: provider.load,
              color: AppTheme.accentFor(context),
              child: ListView(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 96),
                children: [
                  if (provider.error != null && !provider.isLoading) _reloadBanner(l, provider),
                  _totalHero(l, provider.totals()),
                  if (active.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    _sectionHeader(l, canOrder: active.length > 1),
                    _accountsCard(l, provider, active, shares),
                  ],
                  if (wallets.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    _walletsCard(l, wallets),
                  ],
                  if (archived.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    _archivedCard(l, archived, shares),
                  ],
                ],
              ),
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

  Color? _balanceColor(double value, Currency currency) =>
      value < 0 && !roundsToZero(value, currency) ? Theme.of(context).colorScheme.error : null;

  /// The person's own currency as the big figure, or the first account's when
  /// they have none in it; the others in tiles under it, two to a line.
  Widget _totalHero(AppLocalizations l, Map<String, double> totals) {
    final own = Provider.of<AuthProvider?>(context)?.defaultCurrency.displayCode.toLowerCase();
    final main = totals.containsKey(own) ? own! : totals.keys.first;
    final currency = Currency.fromString(main);
    final others = [
      for (final e in totals.entries)
        if (e.key != main)
          StatTile(
            icon: Icons.account_balance_wallet_rounded,
            iconColor: AppTheme.accentFor(context),
            label: e.key.toUpperCase(),
            value: formatMoney(e.value, Currency.fromString(e.key)),
          ),
    ];
    return HeroCard(
      label: '${l.accountTotal} · ${main.toUpperCase()}',
      value: formatMoney(totals[main]!, currency),
      footer: others.isEmpty
          ? null
          : Column(
              children: [
                for (var i = 0; i < others.length; i += 2)
                  Padding(
                    padding: EdgeInsets.only(top: i == 0 ? 0 : 10),
                    child: Row(
                      children: [
                        Expanded(child: others[i]),
                        if (i + 1 < others.length) ...[
                          const SizedBox(width: 10),
                          Expanded(child: others[i + 1]),
                        ],
                      ],
                    ),
                  ),
              ],
            ),
    );
  }

  /// The button drops under the heading when both don't fit on one line.
  Widget _sectionHeader(AppLocalizations l, {required bool canOrder}) {
    return SizedBox(
      width: double.infinity,
      child: Wrap(
        alignment: WrapAlignment.spaceBetween,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(4, 10, 12, 10),
            child: Text(
              l.accountsYours,
              style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: AppTheme.accentFor(context)),
            ),
          ),
          if (canOrder)
            TextButton(
              key: const ValueKey('accounts-change-order'),
              onPressed: () => setState(() => _ordering = !_ordering),
              child: Text(_ordering ? l.doneLabel : l.accountsChangeOrder),
            ),
        ],
      ),
    );
  }

  Widget _accountsCard(
      AppLocalizations l, AccountProvider provider, List<Account> active, Map<String, double> shares) {
    final rows = [
      for (final (i, a) in active.indexed)
        Column(
          key: ValueKey(a.id),
          children: [
            if (i > 0) const Divider(),
            _row(l, a, shares[a.id], dragIndex: _ordering && active.length > 1 ? i : null),
          ],
        ),
    ];
    return Card(
      clipBehavior: Clip.antiAlias,
      child: _ordering && active.length > 1
          ? ReorderableListView(
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              buildDefaultDragHandles: false,
              proxyDecorator: (child, _, __) =>
                  Material(color: Theme.of(context).cardTheme.color, elevation: 3, child: child),
              onReorder: (from, to) {
                final ids = [for (final a in active) a.id];
                if (to > from) to--;
                ids.insert(to, ids.removeAt(from));
                _try(() => provider.reorder(ids));
              },
              children: rows,
            )
          : Column(children: rows),
    );
  }

  Widget _walletsCard(AppLocalizations l, List<FamilyWalletBalance> wallets) {
    // A family whose owner's plan lapsed is read-only: nobody corrects it.
    final canWrite = !(Provider.of<FamilyProvider?>(context)?.readOnly ?? false);
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          for (final (i, w) in wallets.indexed) ...[
            if (i > 0) const Divider(),
            FigureRow(
              icon: Icons.family_restroom_rounded,
              title: l.accountFamilyWallet,
              wholeTitle: true,
              subtitle: w.currency.toUpperCase(),
              figure: formatMoney(w.balance, w.currencyEnum),
              figureColor: _balanceColor(w.balance, w.currencyEnum),
              trailing: canWrite
                  ? PopupMenuButton<_Action>(
                      key: AccountsScreen.walletMenuKey(w.id),
                      onSelected: (_) => _setWalletBalance(w),
                      itemBuilder: (_) => [
                        PopupMenuItem(value: _Action.setBalance, child: Text(l.accountSetBalance)),
                      ],
                    )
                  : null,
            ),
          ],
        ],
      ),
    );
  }

  Widget _archivedCard(AppLocalizations l, List<Account> archived, Map<String, double> shares) {
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Theme(
        // No lines above and below the expanded tile.
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          key: const ValueKey('archivedHeader'),
          title: Text(l.accountArchivedSection(archived.length), style: FigureRow.titleStyle(context)),
          childrenPadding: EdgeInsets.zero,
          children: [
            for (final (i, a) in archived.indexed) ...[
              if (i > 0) const Divider(),
              KeyedSubtree(key: ValueKey(a.id), child: _row(l, a, shares[a.id])),
            ],
          ],
        ),
      ),
    );
  }

  /// One account. [dragIndex]: a handle in place of the menu, and no tap.
  Widget _row(AppLocalizations l, Account a, double? share, {int? dragIndex}) {
    final percent = share == null ? null : shareLabel(share);
    return FigureRow(
      icon: accountKindIcon(a.kind),
      title: a.name,
      // Two names may differ only at the end.
      wholeTitle: true,
      subtitle: '${l.accountKindName(a.kind)} · ${a.currency.toUpperCase()}',
      figure: formatMoney(a.balance, a.currencyEnum),
      figureColor: _balanceColor(a.balance, a.currencyEnum),
      note: percent,
      noteSemantics: percent == null ? null : l.accountShareSpoken(percent, a.currency.toUpperCase()),
      // The account's part of the money in its currency.
      footer: share == null ? null : ExcludeSemantics(child: ProgressMeter(value: share)),
      onTap: dragIndex != null
          ? null
          : () => Navigator.push(
              context, MaterialPageRoute<void>(builder: (_) => AccountHistoryScreen(account: a))),
      trailing: dragIndex != null
          ? ReorderableDragStartListener(
              index: dragIndex,
              // No Tooltip: one still open on the row as it lands is drawn before the row has its place, and fails.
              child: Semantics(
                label: l.accountDragToReorder,
                child: const MouseRegion(
                  cursor: SystemMouseCursors.grab,
                  child: SizedBox.square(
                      dimension: FigureRow.trailingWidth, child: Icon(Icons.drag_handle_rounded)),
                ),
              ),
            )
          : PopupMenuButton<_Action>(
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
