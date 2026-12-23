import 'package:flutter/material.dart';
import 'package:frontend/utils/date_format.dart';
import 'package:frontend/screens/settings/change_password_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/utils/book_currency.dart';
import 'package:frontend/widgets/app_bottom_sheet.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:frontend/widgets/app_logo.dart';
import 'package:frontend/widgets/plan_badge.dart';
import 'package:provider/provider.dart';
import '../../providers/account_provider.dart';
import '../../providers/auth_provider.dart';
import '../../providers/budget_provider.dart';
import '../../providers/family_provider.dart';
import '../../providers/theme_provider.dart';
import '../../providers/transaction_provider.dart';
import '../../widgets/app_drawer.dart';
import '../../providers/notification_provider.dart';
import 'edit_profile_screen.dart';

class SettingsScreen extends StatefulWidget {
  /// The Accounts row (above Currency).
  static const Key accountsRowKey = ValueKey('settings-accounts');

  /// The Family row (between Account and Appearance).
  static const Key familyRowKey = ValueKey('settings-family');

  @override
  _SettingsScreenState createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();

  @override
  void initState() {
    super.initState();
    // The Accounts row names the accounts. A failed load just leaves no names.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final accounts = Provider.of<AccountProvider?>(context, listen: false);
      if (accounts != null && !accounts.loaded && !accounts.isLoading) accounts.load();
    });
  }

  /// A move or a balance correction made on Accounts changes what Home shows,
  /// and Home (under this screen) can't tell: read it again, as the screens
  /// that open Accounts or a list do on return.
  Future<void> _openAccounts() async {
    await Navigator.pushNamed(context, '/accounts');
    if (!mounted) return;
    final transactions = Provider.of<TransactionProvider?>(context, listen: false);
    final budgets = Provider.of<BudgetProvider?>(context, listen: false);
    final currency = bookCurrency(context, listen: false);
    await Future.wait([
      if (transactions != null) ...[
        transactions.fetchTransactions(limit: 30),
        transactions.fetchWeekSpending(),
        transactions.fetchBalance(currency: currency),
      ],
      // A correction is an entry too, so budget figures can change.
      if (budgets != null) budgets.reload(),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final authProvider = Provider.of<AuthProvider>(context);
    final themeProvider = Provider.of<ThemeProvider>(context);
    final user = authProvider.user;
    final scheme = Theme.of(context).colorScheme;
    final textTheme = Theme.of(context).textTheme;
    final localizations = AppLocalizations.of(context);

    return Scaffold(
      key: _scaffoldKey,
      drawer: AppDrawer(),
      drawerEnableOpenDragGesture: true,
      drawerEdgeDragWidth: MediaQuery.of(context).size.width * 0.15,
      appBar: AppBar(
        title: Text(localizations.settings),
        leading: IconButton(
          icon: const Icon(Icons.menu_rounded),
          onPressed: () => _scaffoldKey.currentState?.openDrawer(),
        ),
        actions: [
          Consumer<NotificationProvider>(
            builder: (context, notificationProvider, child) {
              return Padding(
                padding: const EdgeInsets.only(right: 8),
                child: Stack(
                  clipBehavior: Clip.none,
                  children: [
                    IconButton(
                      icon: const Icon(Icons.notifications_rounded),
                      onPressed: () {
                        Navigator.pushNamed(context, '/notifications').then((_) {
                          notificationProvider.fetchUnreadCount();
                        });
                      },
                    ),
                    if (notificationProvider.unreadCount > 0)
                      Positioned(
                        right: 6,
                        top: 6,
                        child: Container(
                          padding: const EdgeInsets.all(3),
                          decoration: BoxDecoration(color: scheme.primary, shape: BoxShape.circle),
                          constraints: const BoxConstraints(minWidth: 16, minHeight: 16),
                          child: Text(
                            notificationProvider.unreadCount > 9 ? '9+' : '${notificationProvider.unreadCount}',
                            style: const TextStyle(color: Colors.white, fontSize: 9, fontWeight: FontWeight.bold),
                            textAlign: TextAlign.center,
                          ),
                        ),
                      ),
                  ],
                ),
              );
            },
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          // Profile Card
          Card(
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Row(
                children: [
                  Stack(
                    clipBehavior: Clip.none,
                    children: [
                      CircleAvatar(
                        radius: 28,
                        backgroundColor: scheme.primaryContainer,
                        child: Text(
                          user?.name != null && user!.name.isNotEmpty ? user.name[0].toUpperCase() : 'U',
                          style: TextStyle(
                            fontSize: 22,
                            fontWeight: FontWeight.w800,
                            color: scheme.onPrimaryContainer,
                          ),
                        ),
                      ),
                      if (authProvider.isPaid)
                        Positioned(
                          bottom: -2,
                          right: -2,
                          child: Container(
                            padding: const EdgeInsets.all(3),
                            decoration: BoxDecoration(
                              color: scheme.tertiary,
                              shape: BoxShape.circle,
                              border: Border.all(color: scheme.surface, width: 2),
                            ),
                            child: const Icon(Icons.star_rounded, color: Colors.white, size: 12),
                          ),
                        ),
                    ],
                  ),
                  const SizedBox(width: 16),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(user?.name ?? localizations.defaultUserName, style: textTheme.titleMedium, overflow: TextOverflow.ellipsis),
                        const SizedBox(height: 2),
                        Text(
                          user?.email ?? '',
                          style: textTheme.bodyMedium?.copyWith(color: scheme.onSurfaceVariant),
                          overflow: TextOverflow.ellipsis,
                        ),
                        const SizedBox(height: 8),
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                          decoration: BoxDecoration(
                            color: authProvider.isPaid ? scheme.tertiaryContainer : scheme.secondaryContainer,
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(
                                authProvider.isPaid ? Icons.star_rounded : Icons.lock_rounded,
                                size: 12,
                                color: authProvider.isPaid ? scheme.onTertiaryContainer : scheme.primary,
                              ),
                              const SizedBox(width: 5),
                              // Wraps in the pill when the phone is narrow or the text large.
                              Flexible(
                                child: Text(
                                  authProvider.isTrial
                                      ? localizations.planTrialActive(localizations.planName(authProvider.plan))
                                      : localizations.planNameLabel(localizations.planName(authProvider.plan)),
                                  style: TextStyle(
                                    fontSize: 11,
                                    fontWeight: FontWeight.w700,
                                    color: authProvider.isPaid ? scheme.onTertiaryContainer : scheme.primary,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                        if (authProvider.isPaid && authProvider.subscriptionExpiresAt != null) ...[
                          const SizedBox(height: 6),
                          Text(
                            '${localizations.expiresOn}: ${AppDates.full(context, authProvider.subscriptionExpiresAt!)}',
                            style: TextStyle(fontSize: 11, color: scheme.onSurfaceVariant),
                          ),
                        ],
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),

          const SizedBox(height: 24),

          _buildSectionHeader(context, localizations.account),
          const SizedBox(height: 10),
          Card(
            child: Column(
              children: [
                AppListRow(
                  icon: Icons.person_rounded,
                  title: localizations.editProfile,
                  subtitle: localizations.updateYourName,
                  onTap: () async {
                    final result = await Navigator.push(
                      context,
                      MaterialPageRoute(builder: (_) => EditProfileScreen()),
                    );
                    if (result == true) {
                      setState(() {});
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text(localizations.profileUpdatedSuccessfully)),
                      );
                    }
                  },
                  trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                ),
                const Divider(),
                AppListRow(
                  icon: Icons.lock_rounded,
                  title: localizations.changePassword,
                  subtitle: localizations.updateYourPassword,
                  onTap: () async {
                    final result = await Navigator.push(
                      context,
                      MaterialPageRoute(builder: (_) => ChangePasswordScreen()),
                    );
                    if (result == true) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text(localizations.passwordChangedSuccessfully)),
                      );
                    }
                  },
                  trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                ),
                const Divider(),
                AppListRow(
                  icon: Icons.language_rounded,
                  title: localizations.language,
                  subtitle: localizations.currentLanguageName,
                  onTap: () {
                    Navigator.pushNamed(context, '/language-settings');
                  },
                  trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                ),
                const Divider(),
                Builder(builder: (context) {
                  final accounts = Provider.of<AccountProvider?>(context);
                  final names = [for (final a in accounts?.activeAccounts ?? const []) a.name].join(', ');
                  return AppListRow(
                    key: SettingsScreen.accountsRowKey,
                    icon: Icons.account_balance_wallet_rounded,
                    title: localizations.accountsTitle,
                    subtitle: names.isEmpty ? null : names,
                    onTap: _openAccounts,
                    trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                  );
                }),
                const Divider(),
                AppListRow(
                  icon: Icons.payments_rounded,
                  title: localizations.currency,
                  subtitle: authProvider.defaultCurrency.labelFor(Localizations.localeOf(context).languageCode),
                  onTap: () {
                    Navigator.pushNamed(context, '/currency-settings');
                  },
                  trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                ),
              ],
            ),
          ),

          const SizedBox(height: 24),

          _buildSectionHeader(context, localizations.familyTitle),
          const SizedBox(height: 10),
          Card(
            child: Builder(builder: (context) {
              final familyName = Provider.of<FamilyProvider?>(context)?.family?.name.trim();
              return AppListRow(
                key: SettingsScreen.familyRowKey,
                icon: Icons.family_restroom_rounded,
                title: localizations.familyTitle,
                subtitle: familyName == null || familyName.isEmpty ? localizations.familyCreateOrJoin : familyName,
                onTap: () => Navigator.pushNamed(context, '/family'),
                trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
              );
            }),
          ),

          const SizedBox(height: 24),

          _buildSectionHeader(context, localizations.appearance),
          const SizedBox(height: 10),
          Card(
            child: AppListRow(
              icon: Icons.dark_mode_rounded,
              title: localizations.theme,
              subtitle: _themeModeLabel(localizations, themeProvider.themeMode),
              onTap: () {
                Navigator.pushNamed(context, '/theme-settings');
              },
              trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
            ),
          ),

          const SizedBox(height: 24),

          _buildSectionHeader(context, localizations.notifications),
          const SizedBox(height: 10),
          Card(
            child: AppListRow(
              icon: Icons.notifications_active_rounded,
              title: localizations.notificationSettings,
              subtitle: localizations.manageNotificationPreferences,
              onTap: () {
                Navigator.pushNamed(context, '/notification-settings');
              },
              trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
            ),
          ),

          const SizedBox(height: 24),

          _buildSectionHeader(context, localizations.subscription),
          const SizedBox(height: 10),
          Card(
            child: AppListRow(
              icon: authProvider.isPaid ? Icons.star_rounded : Icons.upgrade_rounded,
              iconBg: scheme.tertiaryContainer,
              iconColor: scheme.onTertiaryContainer,
              title: authProvider.isPaid ? localizations.manageSubscription : localizations.upgradePlan,
              subtitle: authProvider.isPaid
                  ? localizations.viewManageSubscription
                  : localizations.unlockMoreWithPlans,
              onTap: () {
                Navigator.pushNamed(context, '/subscription');
              },
              trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
            ),
          ),

          const SizedBox(height: 24),

          _buildSectionHeader(context, localizations.about),
          const SizedBox(height: 10),
          Card(
            child: Column(
              children: [
                AppListRow(
                  icon: Icons.info_rounded,
                  title: localizations.aboutToePwar,
                  subtitle: localizations.appVersion,
                  onTap: () => _showAboutDialog(context),
                ),
                const Divider(),
                AppListRow(
                  icon: Icons.privacy_tip_rounded,
                  title: localizations.privacyPolicyTitle,
                  subtitle: localizations.viewOurPrivacyPolicy,
                  onTap: () {
                    Navigator.pushNamed(context, '/privacy-policy');
                  },
                  trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                ),
                const Divider(),
                AppListRow(
                  icon: Icons.description_rounded,
                  title: localizations.termsAndConditionsTitle,
                  subtitle: localizations.viewTermsAndConditions,
                  onTap: () {
                    Navigator.pushNamed(context, '/terms-conditions');
                  },
                  trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                ),
                const Divider(),
                AppListRow(
                  icon: Icons.feedback_rounded,
                  title: localizations.sendFeedback,
                  subtitle: localizations.feedbackDesc,
                  onTap: () {
                    Navigator.pushNamed(context, '/feedback');
                  },
                  trailing: Icon(Icons.chevron_right_rounded, color: AppTheme.hintFor(context)),
                ),
              ],
            ),
          ),

          const SizedBox(height: 32),

          // Logout Button (higher when large text needs it)
          ConstrainedBox(
            constraints: const BoxConstraints(minWidth: double.infinity, minHeight: 52),
            child: OutlinedButton.icon(
              onPressed: () => _showLogoutDialog(context),
              icon: Icon(Icons.logout_rounded, color: scheme.error),
              label: Text(
                localizations.drawerLogout,
                style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: scheme.error),
              ),
              style: OutlinedButton.styleFrom(
                side: BorderSide(color: scheme.error),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
              ),
            ),
          ),

          const SizedBox(height: 32),
        ],
      ),
    );
  }

  String _themeModeLabel(AppLocalizations localizations, ThemeMode mode) {
    switch (mode) {
      case ThemeMode.light:
        return localizations.themeLight;
      case ThemeMode.dark:
        return localizations.themeDark;
      case ThemeMode.system:
        return localizations.themeSystem;
    }
  }

  Widget _buildSectionHeader(BuildContext context, String title) {
    return Padding(
      padding: const EdgeInsets.only(left: 4),
      child: Text(
        title,
        style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700, color: Theme.of(context).colorScheme.primary),
      ),
    );
  }

  void _showAboutDialog(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

    showDialog(
      context: context,
      builder: (context) => AlertDialog(
        // Large text on a small phone is higher than the screen.
        scrollable: true,
        title: Row(
          children: [
            const AppLogo(size: 40),
            const SizedBox(width: 12),
            Flexible(child: Text(localizations.toePwar)),
          ],
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(localizations.appVersion, style: TextStyle(fontSize: 14, color: scheme.onSurfaceVariant)),
            const SizedBox(height: 16),
            Text(
              localizations.appDescription,
              style: const TextStyle(fontSize: 14),
            ),
            const SizedBox(height: 16),
            Text(
              localizations.copyrightNotice,
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: Text(localizations.close),
          ),
        ],
      ),
    );
  }

  // Matches the app's other destructive-confirmation sheets (e.g. Delete
  // Budget) — icon circle, title, message, full-width filled action, then
  // a plain Cancel below it — instead of a plain AlertDialog.
  void _showLogoutDialog(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;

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
              style: FilledButton.styleFrom(backgroundColor: scheme.error),
              onPressed: () async {
                final navigator = Navigator.of(context);
                final authProvider = Provider.of<AuthProvider>(context, listen: false);
                Navigator.pop(sheetContext);
                await authProvider.logout();
                // Single fresh AuthWrapper (login) — no duplicate HomeScreens.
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
