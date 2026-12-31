import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/refresh_home.dart';
import 'package:frontend/widgets/android_download_link.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/plan_badge.dart';
import 'package:frontend/widgets/status_pill.dart';
import 'package:provider/provider.dart';
import '../providers/auth_provider.dart';
import '../providers/family_provider.dart';
import '../screens/transactions/transactions_list_screen.dart';
import 'package:frontend/services/responsive_helper.dart';

class _DrawerNavItem {
  const _DrawerNavItem({
    this.icon,
    required this.label,
    required this.onTap,
    this.isActive = false,
    this.badgeText,
  });

  /// Null: Ko Toe Pwar's face, for his own row.
  final IconData? icon;
  final String label;
  final VoidCallback onTap;
  final bool isActive;

  /// Per-item badge copy (mockup: "3 NEW" / "TRY FREE" / "FREE MONTH" — not
  /// a generic plan pill). Null means no badge.
  final String? badgeText;
}

class AppDrawer extends StatelessWidget {
  /// The route argument of every page opened from this menu.
  static const _fromMenu = 'from-menu';

  /// Whether the page at [context] was opened from this menu. A page that can
  /// also be opened from elsewhere shows the menu then, and a back arrow otherwise.
  static bool opened(BuildContext context) => ModalRoute.of(context)?.settings.arguments == _fromMenu;

  @override
  Widget build(BuildContext context) {
    final authProvider = Provider.of<AuthProvider>(context);
    final user = authProvider.user;
    final localizations = AppLocalizations.of(context);
    final responsive = ResponsiveHelper(context);
    final scheme = Theme.of(context).colorScheme;
    final currentRoute = ModalRoute.of(context)?.settings.name;
    final isHome = currentRoute == '/';
    final isPaid = authProvider.isPaid;
    final inFamily = Provider.of<FamilyProvider?>(context)?.inFamily ?? false;

    void go(String routeName) {
      Navigator.pop(context);
      Navigator.pushNamed(context, routeName, arguments: _fromMenu);
    }

    /// A move or a balance correction made on Accounts changes what Home shows,
    /// and Home can't tell: it is read again however the person leaves Accounts,
    /// unless they signed out there.
    Future<void> openAccounts() async {
      // The menu is gone by then.
      final navigator = Navigator.of(context);
      final userId = user?.id;
      navigator.pop();
      await navigator.pushNamed('/accounts', arguments: _fromMenu);
      if (navigator.mounted && authProvider.user?.id == userId) await refreshHomeFigures(navigator.context);
    }

    // The rows by what they are for. Plans stands with Settings under the list,
    // where it is always on the screen.
    final groups = <(String?, List<_DrawerNavItem>)>[
      (
        null,
        [
          _DrawerNavItem(
            icon: Icons.space_dashboard_rounded,
            label: localizations.dashboard,
            isActive: isHome,
            onTap: () {
              Navigator.pop(context);
              if (!isHome) {
                // Home lives in the root AuthWrapper route — go back to it
                // instead of building a second HomeScreen.
                Navigator.popUntil(context, (route) => route.isFirst);
              }
            },
          ),
        ],
      ),
      (
        localizations.menuMoney,
        [
          _DrawerNavItem(
            icon: Icons.receipt_long_rounded,
            label: localizations.transactions,
            onTap: () {
              Navigator.pop(context);
              Navigator.push(
                context,
                MaterialPageRoute(builder: (_) => TransactionsListScreen()),
              );
            },
          ),
          _DrawerNavItem(
            icon: Icons.account_balance_wallet_rounded,
            label: localizations.accountsTitle,
            isActive: currentRoute == '/accounts',
            onTap: openAccounts,
          ),
          _DrawerNavItem(
            icon: Icons.savings_rounded,
            label: localizations.budgets,
            isActive: currentRoute == '/budgets',
            onTap: () => go('/budgets'),
          ),
          _DrawerNavItem(
            icon: Icons.flag_rounded,
            label: localizations.goals,
            isActive: currentRoute == '/goals',
            onTap: () => go('/goals'),
          ),
        ],
      ),
      (
        localizations.menuAiHelper,
        [
          _DrawerNavItem(
            label: localizations.aiAssistant,
            isActive: currentRoute == '/ai-chat',
            onTap: () => go('/ai-chat'),
          ),
          _DrawerNavItem(
            icon: Icons.lightbulb_rounded,
            label: localizations.aiInsights,
            isActive: currentRoute == '/insights',
            onTap: () => go('/insights'),
          ),
        ],
      ),
      (
        localizations.menuAnalysis,
        [
          _DrawerNavItem(
            icon: Icons.trending_up_rounded,
            label: localizations.inflowAnalytics,
            isActive: currentRoute == '/inflow-analytics',
            onTap: () => go('/inflow-analytics'),
          ),
          _DrawerNavItem(
            icon: Icons.pie_chart_rounded,
            label: localizations.outflowAnalytics,
            isActive: currentRoute == '/outflow-analytics',
            onTap: () => go('/outflow-analytics'),
          ),
          _DrawerNavItem(
            icon: Icons.assessment_rounded,
            label: localizations.financialReports,
            isActive: currentRoute == '/reports',
            onTap: () => go('/reports'),
          ),
          // Only for people in a family; always the family book, whichever book is switched on.
          if (inFamily)
            _DrawerNavItem(
              icon: Icons.family_restroom_rounded,
              label: localizations.familySpending,
              isActive: currentRoute == '/family-spending',
              onTap: () => go('/family-spending'),
            ),
        ],
      ),
    ];
    final plans = _DrawerNavItem(
      icon: Icons.workspace_premium_rounded,
      label: localizations.subscription,
      isActive: currentRoute == '/subscription',
      // The one-time free month is only on offer until it has been claimed.
      badgeText: !isPaid && !authProvider.hasClaimedFreeTrial
          ? localizations.badgeFreeMonth
          : null,
      onTap: () => go('/subscription'),
    );

    final header = Padding(
      padding: responsive.padding(left: 20, right: 20, top: 18, bottom: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: responsive.iconSize(mobile: 52),
                height: responsive.iconSize(mobile: 52),
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: scheme.primaryContainer,
                  shape: BoxShape.circle,
                ),
                child: Text(
                  user?.name != null && user!.name.isNotEmpty
                      ? user.name[0].toUpperCase()
                      : 'U',
                  style: TextStyle(
                    fontSize: responsive.fs20,
                    fontWeight: FontWeight.w800,
                    color: scheme.onPrimaryContainer,
                  ),
                ),
              ),
              if (isPaid) ...[
                SizedBox(width: responsive.sp8),
                PlanBadge(
                  plan: authProvider.plan,
                  isTrial: authProvider.isTrial,
                ),
              ],
            ],
          ),
          SizedBox(height: responsive.sp12),
          Text(
            user?.name ?? '',
            style: Theme.of(context).textTheme.titleMedium?.copyWith(
              fontSize: responsive.fontSize(mobile: 17),
            ),
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
          ),
          SizedBox(height: 2),
          Text(
            user?.email ?? '',
            style: TextStyle(
              fontSize: responsive.fs12,
              fontWeight: FontWeight.w500,
              color: scheme.onSurfaceVariant,
            ),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
          if (isPaid && authProvider.subscriptionExpiresAt != null)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                '${localizations.expiresOn}: ${AppDates.full(context, authProvider.subscriptionExpiresAt!)}',
                style: TextStyle(
                  fontSize: responsive.fs11,
                  color: scheme.onSurfaceVariant,
                ),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
        ],
      ),
    );

    final rows = <Widget>[
      for (final (title, items) in groups) ...[
        if (title != null) _DrawerHeading(title: title, responsive: responsive),
        for (final item in items)
          Padding(
            padding: const EdgeInsets.only(bottom: 2),
            child: _DrawerRow(item: item, responsive: responsive),
          ),
      ],
    ];

    final bottom = <Widget>[
      Padding(
        padding: responsive.padding(horizontal: 20),
        child: Divider(height: 1),
      ),

      // Plans, settings and logout
      Padding(
        padding: responsive.padding(horizontal: 12, vertical: 8),
        child: Column(
          children: [
            // Web only: link to the latest Android APK.
            const AndroidDownloadLink(inDrawer: true),
            _DrawerRow(item: plans, responsive: responsive),
            _DrawerRow(
              item: _DrawerNavItem(
                icon: Icons.settings_rounded,
                label: localizations.settings,
                isActive: currentRoute == '/settings',
                onTap: () {
                  Navigator.pop(context);
                  Navigator.pushNamed(context, '/settings');
                },
              ),
              responsive: responsive,
            ),
            InkWell(
              borderRadius: BorderRadius.circular(28),
              onTap: () {
                Navigator.pop(context);
                _showLogoutDialog(context);
              },
              child: Padding(
                padding: responsive.padding(horizontal: 16, vertical: 13),
                child: Row(
                  children: [
                    Icon(
                      Icons.logout_rounded,
                      size: responsive.iconSize(mobile: 22),
                      color: scheme.error,
                    ),
                    SizedBox(width: responsive.spacing(mobile: 14)),
                    Flexible(
                      child: Text(
                        localizations.drawerLogout,
                        style: TextStyle(
                          fontSize: responsive.fs14,
                          fontWeight: FontWeight.w600,
                          color: scheme.error,
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    ];

    return Drawer(
      child: SafeArea(
        child: LayoutBuilder(
          builder: (context, constraints) {
            // A phone on its side, or very large text: the parts that stay in
            // place would leave the list no room, so everything scrolls.
            final short = constraints.maxHeight < MediaQuery.textScalerOf(context).scale(520);
            if (short) {
              return _DrawerList(
                children: [
                  header,
                  Padding(
                    padding: responsive.padding(horizontal: 12),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: rows),
                  ),
                  const SizedBox(height: 8),
                  ...bottom,
                ],
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                header,
                Expanded(
                  child: _DrawerList(
                    padding: responsive.padding(horizontal: 12, bottom: 8),
                    children: rows,
                  ),
                ),
                ...bottom,
              ],
            );
          },
        ),
      ),
    );
  }

  // Matches the app's other destructive-confirmation sheets (e.g. Delete
  // Budget) — icon circle, title, message, full-width filled action, then
  // a plain Cancel below it — instead of a plain AlertDialog. Also fixes
  // an existing dark-mode gap this dialog never had: filled buttons need
  // errorContainer/onErrorContainer, not the bare `error` role, which is a
  // light TEXT tone in dark mode rather than a fill-safe solid colour.
  void _showLogoutDialog(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    // Resolved up front: the drawer closes itself right before this sheet
    // opens, so by the time the user taps "Log out" the drawer's own
    // context is already unmounted. Grabbing the navigator and provider now
    // (still valid, since the drawer is only mid-close-animation) lets the
    // button act on them later without redoing a lookup on a dead context.
    final navigator = Navigator.of(context);
    final authProvider = Provider.of<AuthProvider>(context, listen: false);

    showAppBottomSheet<void>(
      context: context,
      builder: (sheetContext) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 52,
            height: 52,
            alignment: Alignment.center,
            decoration: BoxDecoration(color: scheme.errorContainer, shape: BoxShape.circle),
            child: Icon(Icons.logout_rounded, color: scheme.error, size: 26),
          ),
          const SizedBox(height: 14),
          Text(localizations.drawerLogout, style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 8),
          Text(
            localizations.dialogLogoutConfirm,
            style: TextStyle(
              fontSize: 13,
              fontWeight: FontWeight.w500,
              color: scheme.onSurfaceVariant,
              height: 1.5,
            ),
          ),
          const SizedBox(height: 20),
          SizedBox(
            width: double.infinity,
            child: FilledButton(
              style: AppTheme.errorButton(scheme),
              onPressed: () async {
                Navigator.pop(sheetContext);
                await authProvider.logout();
                // Reset the whole stack to a single fresh AuthWrapper (login),
                // so no stale HomeScreen survives into the next session.
                navigator.pushNamedAndRemoveUntil('/', (route) => false);
              },
              child: Text(localizations.drawerLogout),
            ),
          ),
          const SizedBox(height: 8),
          SizedBox(
            width: double.infinity,
            child: TextButton(
              onPressed: () => Navigator.pop(sheetContext),
              child: Text(localizations.dialogCancel),
            ),
          ),
        ],
      ),
    );
  }
}

/// Opens the [AppDrawer] of the page it is on.
class MenuButton extends StatelessWidget {
  const MenuButton({super.key});

  @override
  Widget build(BuildContext context) => IconButton(
        tooltip: AppLocalizations.of(context).openMenu,
        icon: const Icon(Icons.menu_rounded),
        onPressed: () => Scaffold.of(context).openDrawer(),
      );
}

/// A list with a scroll bar that stays while there is more to see: the list can
/// end between two rows, and then nothing else tells that a group is hidden.
class _DrawerList extends StatefulWidget {
  const _DrawerList({required this.children, this.padding = EdgeInsets.zero});

  final List<Widget> children;
  final EdgeInsets padding;

  @override
  State<_DrawerList> createState() => _DrawerListState();
}

class _DrawerListState extends State<_DrawerList> {
  final _controller = ScrollController();

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => RawScrollbar(
        controller: _controller,
        thumbVisibility: true,
        thickness: 4,
        radius: const Radius.circular(2),
        thumbColor: Theme.of(context).colorScheme.onSurfaceVariant.withValues(alpha: 0.35),
        child: ListView(controller: _controller, padding: widget.padding, children: widget.children),
      );
}

/// The name of a group of rows, in line with their icons.
class _DrawerHeading extends StatelessWidget {
  const _DrawerHeading({required this.title, required this.responsive});

  final String title;
  final ResponsiveHelper responsive;

  @override
  Widget build(BuildContext context) => Padding(
        padding: responsive.padding(left: 16, right: 16, top: 14, bottom: 4),
        child: Semantics(
          header: true,
          child: Text(
            title,
            style: TextStyle(
              fontSize: responsive.fs12,
              fontWeight: FontWeight.w700,
              color: AppTheme.accentFor(context),
            ),
          ),
        ),
      );
}

// Pill-shaped nav row — primaryContainer fill when [_DrawerNavItem.isActive],
// a tonal badge (item-specific copy, not a padlock) for gated items.
class _DrawerRow extends StatelessWidget {
  const _DrawerRow({required this.item, required this.responsive});

  final _DrawerNavItem item;
  final ResponsiveHelper responsive;

  /// A face as small as the icons is hard to make out.
  static const _faceScale = 1.35;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final fg = item.isActive ? scheme.onPrimaryContainer : scheme.onSurfaceVariant;
    final iconSize = responsive.iconSize(mobile: 22);

    return Material(
      color: item.isActive ? scheme.primaryContainer : Colors.transparent,
      borderRadius: BorderRadius.circular(28),
      child: InkWell(
        borderRadius: BorderRadius.circular(28),
        onTap: item.onTap,
        child: Padding(
          padding: responsive.padding(horizontal: 16, vertical: 13),
          child: Row(
            children: [
              if (item.icon != null)
                Icon(item.icon, size: iconSize, color: fg)
              else
                // In an icon's place, so the row is as high as the others and
                // the names stay in line.
                SizedBox.square(
                  dimension: iconSize,
                  child: OverflowBox(
                    maxWidth: iconSize * _faceScale,
                    maxHeight: iconSize * _faceScale,
                    child: Mascot.face(size: iconSize * _faceScale),
                  ),
                ),
              SizedBox(width: responsive.spacing(mobile: 14)),
              Expanded(
                child: Text(
                  item.label,
                  // Mockup applies one `ink` colour to the whole row (icon
                  // + label together), not a brighter tone just for the
                  // text — reuse `fg` here instead of `scheme.onSurface`.
                  style: TextStyle(
                    fontSize: responsive.fs14,
                    fontWeight: FontWeight.w600,
                    color: fg,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              if (item.badgeText != null)
                StatusPill(
                  label: item.badgeText!,
                  background: scheme.tertiaryContainer,
                  foreground: scheme.tertiary,
                  dense: true,
                ),
            ],
          ),
        ),
      ),
    );
  }
}
