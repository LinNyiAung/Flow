import 'dart:async';

import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:frontend/app_navigator.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/repeat_provider.dart';
import 'package:frontend/screens/accounts/accounts_screen.dart';
import 'package:frontend/screens/repeats/repeats_screen.dart';
import 'package:frontend/providers/app_control_provider.dart';
import 'package:frontend/providers/app_version_provider.dart';
import 'package:frontend/screens/maintenance/maintenance_screen.dart';
import 'package:frontend/providers/book_mode_provider.dart';
import 'package:frontend/providers/book_session.dart';
import 'package:frontend/providers/budget_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/feedback_provider.dart';
import 'package:frontend/providers/goal_provider.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/providers/custom_insight_provider.dart';
import 'package:frontend/providers/insight_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/auth/suspended_screen.dart';
import 'package:frontend/screens/budgets/budgets_screen.dart';
import 'package:frontend/screens/charts/inflow_analytics_screen.dart';
import 'package:frontend/screens/charts/outflow_analytics_screen.dart';
import 'package:frontend/screens/goals/goals_screen.dart';
import 'package:frontend/screens/family/family_screen.dart';
import 'package:frontend/screens/family/family_spending_screen.dart';
import 'package:frontend/screens/insights/insights_screen.dart';
import 'package:frontend/navigation/restored_routes.dart';
import 'package:frontend/screens/notifications/notifications_screen.dart';
import 'package:frontend/screens/report/reports_screen.dart';
import 'package:frontend/screens/settings/currency_settings_screen.dart';
import 'package:frontend/screens/settings/feedback_screen.dart';
import 'package:frontend/screens/settings/language_settings_screen.dart';
import 'package:frontend/screens/settings/notification_settings_screen.dart';
import 'package:frontend/screens/settings/privacy_policy_screen.dart';
import 'package:frontend/screens/settings/settings_screen.dart';
import 'package:frontend/screens/settings/terms_and_conditions_screen.dart';
import 'package:frontend/screens/settings/theme_settings_screen.dart';
import 'package:frontend/screens/subscription/subscription_screen.dart';
import 'package:frontend/screens/transactions/transactions_list_screen.dart';
import 'package:frontend/screens/update/force_update_screen.dart';
import 'package:frontend/screens/welcome/welcome_guide_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/currency_directory.dart';
import 'package:frontend/services/fcm_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/services/notification_opener.dart';
import 'package:frontend/services/notification_service.dart';
import 'package:frontend/utils/push_tap.dart';
import 'package:frontend/theme/app_theme.dart';
import 'package:frontend/widgets/app_logo.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:frontend/widgets/web_phone_frame.dart';
import 'package:frontend/providers/theme_provider.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:provider/provider.dart';
import 'providers/auth_provider.dart';
import 'providers/transaction_provider.dart';
import 'providers/chat_provider.dart';
import 'screens/auth/login_screen.dart';
import 'screens/home/home_screen.dart';
import 'screens/ai/ai_chat_screen.dart';

/// Global messenger, for app-wide snackbars that have no BuildContext (e.g.
/// "you're no longer in this family").
final GlobalKey<ScaffoldMessengerState> scaffoldMessengerKey = GlobalKey<ScaffoldMessengerState>();

/// Route that resets the whole stack to a fresh AuthWrapper (login or home).
Route<void> authWrapperRoute() => MaterialPageRoute<void>(
      builder: (_) => const AuthWrapper(),
      settings: const RouteSettings(name: '/'),
    );

/// The server refused [token] as a suspended account: shows the suspended
/// screen in place of whatever is open (clears the stack, like a session
/// expiry). Does nothing when the suspension was ignored (an older token) or
/// already known.
Future<void> handleAccountSuspendedSignal(
  AuthProvider auth,
  GlobalKey<NavigatorState> navigator,
  String token,
) async {
  if (await auth.handleAccountSuspended(token)) {
    navigator.currentState?.pushAndRemoveUntil(
      authWrapperRoute(),
      (route) => false,
    );
  }
}

void main() async {
  WidgetsFlutterBinding.ensureInitialized();

  // The bundled Noto Sans Myanmar font (SIL OFL) on the licences page.
  LicenseRegistry.addLicense(() async* {
    final ofl = await rootBundle.loadString('assets/fonts/NotoSansMyanmar-OFL.txt');
    yield LicenseEntryWithLineBreaks(const ['NotoSansMyanmar'], ofl);
  });

  // Load the saved locale before the first frame so Myanmar users don't see
  // an English flash.
  final languageCode = await LocalizationService.getSelectedLanguage();
  ApiService.currentLanguage = languageCode;
  // Every request carries the phone's timezone (its "today" on the server).
  ApiService.enableDeviceTimezone();

  // No Firebase / push / local notifications on the web.
  if (!PlatformInfo.isWeb) {
    await Firebase.initializeApp();
    await FCMService().initialize();
    await NotificationService().initialize();
  }

  // The saved currency list first (so amounts show right at once), then a
  // fresh copy in the background.
  await CurrencyDirectory.loadSaved();
  unawaited(CurrencyDirectory.refresh());

  runApp(MyApp(initialLocale: Locale(languageCode)));
}

class MyApp extends StatefulWidget {
  final Locale initialLocale;

  const MyApp({super.key, this.initialLocale = const Locale('en')});

  @override
  State<MyApp> createState() => _MyAppState();
}

class _MyAppState extends State<MyApp> {
  late Locale _locale = widget.initialLocale;

  // Per-user providers are owned here so that logout / session expiry /
  // switching accounts can wipe all of them in one place.
  final AuthProvider _authProvider = AuthProvider();
  final AppVersionProvider _appVersionProvider = AppVersionProvider();

  /// What the owner switched in the admin panel (maintenance, paused
  /// features, announcement). Not per user: it is read before sign-in.
  final AppControlProvider _appControlProvider = AppControlProvider();
  final TransactionProvider _transactionProvider = TransactionProvider();
  final ChatProvider _chatProvider = ChatProvider();
  final GoalProvider _goalProvider = GoalProvider();

  /// The person's own accounts: theirs in either book, so a mode change keeps them.
  final AccountProvider _accountProvider = AccountProvider();
  final RepeatProvider _repeatProvider = RepeatProvider();
  final InsightProvider _insightProvider = InsightProvider();
  final CustomInsightProvider _customInsightProvider = CustomInsightProvider();
  final BudgetProvider _budgetProvider = BudgetProvider();
  final NotificationProvider _notificationProvider = NotificationProvider();
  final FeedbackProvider _feedbackProvider = FeedbackProvider();
  final PlanProvider _planProvider = PlanProvider();
  final ThemeProvider _themeProvider = ThemeProvider()..loadThemeMode();
  final FamilyProvider _familyProvider = FamilyProvider();

  /// The Personal / Family switch; read from the device when a user signs in.
  final BookModeProvider _bookModeProvider = BookModeProvider();

  /// Ties the mode to the family, the screens and the book data (see BookSession).
  late final BookSession _bookSession = BookSession(
    books: _bookModeProvider,
    family: _familyProvider,
    navigatorKey: navigatorKey,
    resetBookData: _resetBookState,
    showMessage: (text) => scaffoldMessengerKey.currentState?.showSnackBar(SnackBar(content: Text(text))),
    noLongerMemberText: () => AppLocalizations(_locale).familyNoLongerMember,
    // Joined or left a family: the accounts list carries the family wallet.
    onFamilyChanged: () {
      if (_accountProvider.loaded || _accountProvider.isLoading) unawaited(_accountProvider.load());
    },
  );

  /// Back in the foreground. Web: there is no push, so refresh when the
  /// browser tab becomes visible again (plan changed elsewhere, new
  /// notifications). Mobile: renew the sign-in when it is due.
  AppLifecycleListener? _lifecycleListener;

  /// User the plan was last loaded for (see [_onAuthChanged]).
  String? _planUserId;

  /// The person whose pushes may open: signed in, and those of the one before
  /// them on this device are forgotten (see FCMService.personSignedIn).
  String? _pushUserId;

  /// Whether maintenance was keeping this user out at the last change.
  bool _wasBlocked = false;

  @override
  void initState() {
    super.initState();
    _lifecycleListener = AppLifecycleListener(
      onResume: () {
        // The currency list can change under the app (an admin edit).
        unawaited(CurrencyDirectory.refresh());
        if (PlatformInfo.isWeb) {
          _refreshOnResume();
        } else {
          _renewOnResume();
        }
      },
    );
    _authProvider.onSessionReset = _resetUserState;
    _authProvider.onLanguagePreference =
        (code) => _changeLanguage(Locale(code));
    ApiService.onSessionExpired = _handleSessionExpired;
    ApiService.onAccountSuspended = (token) =>
        unawaited(handleAccountSuspendedSignal(_authProvider, navigatorKey, token));
    // The plan (allowances, locks, trial) loads when a user signs in, after
    // every AI action, and when an admin changes the plan; what the server
    // reports is what the rest of the app treats as the user's plan.
    ApiService.onPlanUsageChanged = _planProvider.refresh;
    // A call refused as paused / under maintenance: read the config again.
    ApiService.onAppControlSignal = _appControlProvider.refresh;
    _bookSession.attach();
    _authProvider.addListener(_onAuthChanged);
    _appControlProvider.addListener(_onAppControlChanged);
    _planProvider.addListener(_onPlanChanged);
    // A push about a book waits for the family to be known.
    _familyProvider.addListener(_retryPushOpen);
    // And for the version check.
    _appVersionProvider.addListener(_retryPushOpen);
    // A tapped push opens its screen once the navigator is built.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) FCMService().setOpenFromPushHandler(_openFromPush);
      unawaited(loadOfflineMascot());
    });
  }

  /// Opens tapped notices and pushes (in the notice's own book; see
  /// NotificationOpener).
  late final NotificationOpener _notificationOpener = NotificationOpener(
    navigatorKey: navigatorKey,
    books: _bookModeProvider,
    family: _familyProvider,
    budgets: _budgetProvider,
    goals: _goalProvider,
  );

  /// A push was tapped: opens what it is about, in its book ([PushTap.family]:
  /// it carried `book: family`). False while the app cannot show it yet (no
  /// navigator, nobody signed in, the family not known yet, or a screen that
  /// keeps the person out: maintenance, a forced update); the tap is then kept
  /// and tried again when that changes.
  bool _openFromPush(PushTap tap) => _notificationOpener.openPush(
        tap.type,
        subjectId: tap.subjectId,
        family: tap.family,
        signedIn: _isOpen,
      );

  /// Whether the person has got as far as Home (or the welcome guide): the
  /// checks of [AuthWrapper], in its order.
  bool get _isOpen =>
      _appControlProvider.initialized &&
      !_appControlProvider.blocked &&
      _authProvider.suspended == null &&
      _authProvider.isAuthenticated &&
      _pushUserId == _authProvider.user?.id &&
      _appVersionProvider.isDone &&
      !_appVersionProvider.requiresForceUpdate;

  void _retryPushOpen() => FCMService().retryPendingOpen();

  /// Pro users (with Advanced left in their plan) get the Standard / Advanced
  /// switch in chat; everyone else is always answered by Standard.
  void _syncAdvancedChat() {
    _chatProvider.setAdvancedAvailable(
      _authProvider.isAuthenticated &&
          _authProvider.isPro &&
          !_planProvider.isLocked(PlanFeature.chatAdvanced),
    );
  }

  void _onAuthChanged() {
    _syncAdvancedChat();
    if (_authProvider.isAuthenticated) FCMService().retryPendingOpen();
    final userId = _authProvider.user?.id;
    if (userId == _planUserId) return;
    _planUserId = userId;
    _pushUserId = null;
    if (userId != null) unawaited(_takeOverPushes(userId));
    // Signing in or out changes the answer (a tester may enter maintenance).
    _appControlProvider.refresh();
    if (userId != null) {
      _planProvider.refresh();
      _bookSession.signedIn(userId);
    }
  }

  Future<void> _takeOverPushes(String userId) async {
    await FCMService().personSignedIn(userId);
    if (!mounted || _authProvider.user?.id != userId) return;
    _pushUserId = userId;
    _retryPushOpen();
  }

  /// When Retry (or a refresh) ends maintenance, the per-user data that was
  /// skipped meanwhile (plan, unread count) is read now, not at the next resume.
  void _onAppControlChanged() {
    final blocked = _appControlProvider.blocked;
    final wasBlocked = _wasBlocked;
    _wasBlocked = blocked;
    if (wasBlocked && !blocked) _refreshOnResume();
    if (!blocked) _retryPushOpen();
  }

  void _onPlanChanged() {
    final status = _planProvider.status;
    if (status != null) _authProvider.applyPlanStatus(status);
    _syncAdvancedChat();
  }

  void _refreshOnResume() {
    // A suspended account has nothing to refresh; Check again asks the server.
    if (_authProvider.isAuthenticated && _authProvider.suspended == null) {
      _authProvider.refreshUserSilently();
      _planProvider.refresh();
      _notificationProvider.fetchUnreadCount();
      // The family couldn't be loaded yet (a failed request): try again.
      if (!_familyProvider.loaded && !_familyProvider.isLoading) _familyProvider.refresh();
    }
  }

  void _renewOnResume() {
    // Does nothing when signed out; never throws.
    unawaited(_authProvider.renewSessionIfDue());
    unawaited(_authProvider.sendWelcomeDoneIfPending());
  }

  /// Logout, session expiry or another account: every per-user provider.
  void _resetUserState() {
    _planProvider.reset();
    _accountProvider.reset();
    _resetBookState();
    _chatProvider.reset(); // also the Advanced availability and choice
    _bookSession.reset(); // the family and the mode
    _appVersionProvider.reset();
  }

  /// The providers that hold one book's data; also run when the Personal /
  /// Family mode changes, after the screens above Home are closed (Home is
  /// rebuilt for the new book, see AuthWrapper). The plan, the family, the
  /// mode, the theme, the version check and the chat's Advanced settings
  /// belong to the person, not the book, and are kept.
  void _resetBookState() {
    _transactionProvider.reset();
    _chatProvider.resetBook();
    _goalProvider.reset();
    _repeatProvider.reset();
    _insightProvider.reset();
    _customInsightProvider.reset();
    _budgetProvider.reset();
    _notificationProvider.reset();
    _feedbackProvider.reset();
  }

  /// [token] is the token the rejected request used; a 401 for an older
  /// token than the stored one is ignored by [AuthProvider.handleSessionExpired].
  Future<void> _handleSessionExpired(String token) async {
    final wasSignedIn = await _authProvider.handleSessionExpired(token);
    if (wasSignedIn) {
      navigatorKey.currentState?.pushAndRemoveUntil(
        authWrapperRoute(),
        (route) => false,
      );
    }
  }

  void _changeLanguage(Locale locale) {
    ApiService.currentLanguage = locale.languageCode;
    if (!mounted || locale == _locale) return;
    // The owner's messages come in the person's language.
    _appControlProvider.refresh();
    setState(() {
      _locale = locale;
    });
  }

  @override
  void dispose() {
    _lifecycleListener?.dispose();
    FCMService().setOpenFromPushHandler(null);
    ApiService.onSessionExpired = null;
    ApiService.onAccountSuspended = null;
    ApiService.onPlanUsageChanged = null;
    ApiService.onAppControlSignal = null;
    _appControlProvider.removeListener(_onAppControlChanged);
    _appControlProvider.dispose();
    _bookSession.detach();
    _familyProvider.removeListener(_retryPushOpen);
    _appVersionProvider.removeListener(_retryPushOpen);
    _authProvider.removeListener(_onAuthChanged);
    _planProvider.removeListener(_onPlanChanged);
    super.dispose();
  }

  late final Map<String, WidgetBuilder> _routes = {
    '/': (context) => const AuthWrapper(),
    '/ai-chat': (context) => AiChatScreen(),
    '/goals': (context) => GoalsScreen(),
    '/accounts': (context) => const AccountsScreen(),
    '/repeats': (context) => const RepeatsScreen(),
    '/outflow-analytics': (context) => OutflowAnalyticsScreen(),
    '/inflow-analytics': (context) => InflowAnalyticsScreen(),
    '/insights': (context) => InsightsScreen(),
    '/reports': (context) => ReportsScreen(),
    '/budgets': (context) => BudgetsScreen(),
    '/transactions': (context) => TransactionsListScreen(),
    '/notifications': (context) => NotificationsScreen(),
    '/subscription': (context) => SubscriptionScreen(),
    '/settings': (context) => SettingsScreen(),
    '/notification-settings': (context) => NotificationSettingsScreen(),
    '/currency-settings': (context) => CurrencySettingsScreen(),
    '/theme-settings': (context) => ThemeSettingsScreen(),
    '/privacy-policy': (context) => PrivacyPolicyScreen(),
    '/terms-conditions': (context) => TermsAndConditionsScreen(),
    '/login': (context) => const LoginScreen(),
    '/feedback': (context) => FeedbackScreen(),
    '/family': (context) => const FamilyScreen(),
    '/family-spending': (context) => const FamilySpendingScreen(),
  };

  Widget _languageSettings(BuildContext context) =>
      LanguageSettingsScreen(onLanguageChanged: _changeLanguage);

  @override
  Widget build(BuildContext context) {
    return MultiProvider(
      providers: [
        ChangeNotifierProvider.value(value: _authProvider),
        ChangeNotifierProvider.value(value: _appVersionProvider),
        ChangeNotifierProvider.value(value: _appControlProvider),
        ChangeNotifierProvider.value(value: _transactionProvider),
        ChangeNotifierProvider.value(value: _chatProvider),
        ChangeNotifierProvider.value(value: _goalProvider),
        ChangeNotifierProvider.value(value: _accountProvider),
        ChangeNotifierProvider.value(value: _repeatProvider),
        ChangeNotifierProvider.value(value: _insightProvider),
        ChangeNotifierProvider.value(value: _customInsightProvider),
        ChangeNotifierProvider.value(value: _budgetProvider),
        ChangeNotifierProvider.value(value: _notificationProvider),
        ChangeNotifierProvider.value(value: _feedbackProvider),
        ChangeNotifierProvider.value(value: _planProvider),
        ChangeNotifierProvider.value(value: _themeProvider),
        ChangeNotifierProvider.value(value: _familyProvider),
        ChangeNotifierProvider.value(value: _bookModeProvider),
      ],
      child: Consumer<ThemeProvider>(
        builder: (context, themeProvider, _) => MaterialApp(
          navigatorKey: navigatorKey,
          scaffoldMessengerKey: scaffoldMessengerKey,
          title: 'Toe Pwar',
          debugShowCheckedModeBanner: false,
          builder: (context, child) =>
              PlatformInfo.isWeb ? WebPhoneFrame(child: child!) : child!,
          locale: _locale,
          supportedLocales: const [Locale('en', ''), Locale('my', '')],
          localizationsDelegates: const [
            AppLocalizations.delegate,
            GlobalMaterialLocalizations.delegate,
            GlobalWidgetsLocalizations.delegate,
            GlobalCupertinoLocalizations.delegate,
          ],
          theme: AppTheme.light,
          darkTheme: AppTheme.dark,
          themeMode: themeProvider.themeMode,
          initialRoute: '/',
          routes: _routes,
          onGenerateRoute: (settings) {
            if (settings.name == '/language-settings') {
              return MaterialPageRoute(
                settings: settings,
                builder: _languageSettings,
              );
            }
            return null;
          },
          // A browser reload of a page (`#/notifications`) starts on Home with
          // that page on top, built once the saved session is restored.
          onGenerateInitialRoutes: (name) => restoredInitialRoutes(
            name,
            pageFor: (page) => page == '/language-settings' ? _languageSettings : _routes[page],
            public: const {'/login', '/privacy-policy', '/terms-conditions'},
          ),
        ),
      ),
    );
  }
}

class AuthWrapper extends StatefulWidget {
  const AuthWrapper({super.key});

  @override
  State<AuthWrapper> createState() => _AuthWrapperState();
}

class _AuthWrapperState extends State<AuthWrapper> {
  /// User id the force-update check was run for (null = not started).
  String? _versionCheckedForUser;
  bool _versionCheckDone = false;

  /// A signed-out person tapped "Sign in" on the maintenance screen (a tester
  /// can get in while it is on).
  bool _showTesterSignIn = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final authProvider = Provider.of<AuthProvider>(context, listen: false);
      // Restore a saved session on app start. Skipped when we got here
      // right after a successful login (already authenticated).
      if (!authProvider.isAuthenticated) {
        authProvider.checkAuthStatus();
      }
    });
  }

  Future<void> _checkVersion() async {
    final versions = Provider.of<AppVersionProvider>(context, listen: false);
    // The web version is always current: no force-update check.
    if (PlatformInfo.isWeb) {
      setState(() => _versionCheckDone = true);
      versions.markDone();
      return;
    }
    try {
      final info = await PackageInfo.fromPlatform();
      final platform =
          defaultTargetPlatform == TargetPlatform.iOS ? 'ios' : 'android';
      if (!mounted) return;
      await versions.checkVersion(
        currentVersion: info.version, // e.g. "1.2.0"
        platform: platform,
      );
    } catch (e) {
      // If PackageInfo or version check fails, don't block the user
      debugPrint('Version check skipped: $e');
    } finally {
      if (mounted) {
        setState(() => _versionCheckDone = true);
        versions.markDone();
      }
    }
  }

  Widget _spinner(BuildContext context) => Scaffold(
        body: Center(
          child: CircularProgressIndicator(
            valueColor: AlwaysStoppedAnimation<Color>(
              AppTheme.accentFor(context),
            ),
          ),
        ),
      );

  /// The login screen for a tester, with a way back to the maintenance screen.
  Widget _testerSignIn() => Stack(
        children: [
          const LoginScreen(embedded: true),
          Positioned(
            top: 0,
            left: 0,
            child: SafeArea(
              child: Material(
                type: MaterialType.transparency,
                child: IconButton(
                  tooltip: AppLocalizations.of(context).goBack,
                  icon: const Icon(Icons.arrow_back_rounded),
                  onPressed: () => setState(() => _showTesterSignIn = false),
                ),
              ),
            ),
          ),
        ],
      );

  @override
  Widget build(BuildContext context) {
    return Consumer2<AuthProvider, AppVersionProvider>(
      builder: (context, authProvider, versionProvider, child) {
        // ── Step 0: maintenance. Before login and home: the owner's message,
        // with a small "Sign in" for a tester who is signed out. A tester's
        // config says they may enter, so this passes for them. ──
        final appControl = AppControlProvider.maybeOf(context);
        // The first read of the config comes first (at most 10 s), so a
        // signed-out person never sees login before the maintenance screen
        // or the closed sign-ups.
        if (appControl != null && !appControl.initialized) {
          return const _StartupSpinner();
        }
        if (appControl != null && appControl.blocked) {
          if (!authProvider.isAuthenticated && _showTesterSignIn) {
            return _testerSignIn();
          }
          return MaintenanceScreen(
            onSignIn: authProvider.isAuthenticated || authProvider.isAuthChecking
                ? null
                : () => setState(() => _showTesterSignIn = true),
          );
        }
        _showTesterSignIn = false;

        // Step 0b: the account is suspended (a stored session the server refused,
        // or a sign-in attempt). Before the restore retry, login and home.
        if (authProvider.suspended != null) return const SuspendedScreen();

        // ── Step 1: restore failed for a transient reason (timeout /
        // offline / 5xx): the token is kept, offer retry instead of login.
        // Stays up while a retry runs (it shows its own progress). ──
        if (!authProvider.isAuthenticated &&
            authProvider.sessionRestoreFailed) {
          return const _SessionRestoreRetryScreen();
        }

        // ── Step 1b: restoring a saved session (can take up to a minute on
        // a server cold start) ──
        final authChecking =
            authProvider.isAuthChecking && !authProvider.isAuthenticated;
        if (authChecking) return const _StartupSpinner();

        // ── Step 2: Not logged in → Login screen ──
        if (!authProvider.isAuthenticated) {
          _versionCheckedForUser = null;
          _versionCheckDone = false;
          return const LoginScreen(embedded: true);
        }

        // ── Step 3: force-update check, once per signed-in user (also right
        // after a fresh login — the endpoint requires auth). HomeScreen is
        // only built after it finishes, so it is never built twice. ──
        final userId = authProvider.user!.id;
        if (_versionCheckedForUser != userId) {
          _versionCheckedForUser = userId;
          _versionCheckDone = false;
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (mounted) _checkVersion();
          });
        }
        if (!_versionCheckDone || versionProvider.isLoading) {
          return _spinner(context);
        }

        if (versionProvider.requiresForceUpdate) {
          return const ForceUpdateScreen();
        }

        // ── Step 3b: a new person's welcome guide, in place of Home (after
        // everything that can keep them out; a tapped push or a reloaded page
        // still opens on top of it). ──
        if (!authProvider.user!.welcomeDone) {
          return WelcomeGuideScreen(key: ValueKey('welcome-$userId'));
        }

        // ── Step 4: All clear → home (fresh state per user and per book:
        // switching Personal / Family builds a new Home) ──
        return Consumer<BookModeProvider>(
          builder: (context, books, _) => HomeScreen(key: ValueKey('home-$userId-${books.mode.name}')),
        );
      },
    );
  }
}

/// Spinner shown while the saved session is restored. After a few seconds
/// it explains that the server may be waking up (Render cold start).
class _StartupSpinner extends StatefulWidget {
  const _StartupSpinner();

  @override
  State<_StartupSpinner> createState() => _StartupSpinnerState();
}

class _StartupSpinnerState extends State<_StartupSpinner> {
  Timer? _hintTimer;
  bool _showSlowHint = false;

  @override
  void initState() {
    super.initState();
    _hintTimer = Timer(const Duration(seconds: 4), () {
      if (mounted) setState(() => _showSlowHint = true);
    });
  }

  @override
  void dispose() {
    _hintTimer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      body: Center(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 32),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const AppLogo(size: 96),
              const SizedBox(height: 32),
              CircularProgressIndicator(
                valueColor: AlwaysStoppedAnimation<Color>(AppTheme.accentFor(context)),
              ),
              if (_showSlowHint) ...[
                const SizedBox(height: 20),
                Text(
                  AppLocalizations.of(context).connectingToServer,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: scheme.onSurfaceVariant),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

/// Shown when restoring the saved session failed for a transient reason.
/// The user stays signed in (token kept); retries automatically and offers
/// a manual retry or signing out.
class _SessionRestoreRetryScreen extends StatefulWidget {
  const _SessionRestoreRetryScreen();

  @override
  State<_SessionRestoreRetryScreen> createState() =>
      _SessionRestoreRetryScreenState();
}

class _SessionRestoreRetryScreenState extends State<_SessionRestoreRetryScreen>
    with WidgetsBindingObserver {
  static const Duration _autoRetryDelay = Duration(seconds: 10);
  Timer? _retryTimer;

  /// App in the background: no auto-retries (they would only burn battery
  /// and data); one retry runs as soon as the app is resumed.
  bool _backgrounded = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    // The screen stays mounted while retries run; re-armed after each failure.
    _scheduleRetry();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _retryTimer?.cancel();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    switch (state) {
      case AppLifecycleState.paused:
      case AppLifecycleState.hidden:
      case AppLifecycleState.detached:
        _backgrounded = true;
        _retryTimer?.cancel();
        _retryTimer = null;
      case AppLifecycleState.resumed:
        if (_backgrounded) {
          _backgrounded = false;
          _retry();
        }
      case AppLifecycleState.inactive:
        break;
    }
  }

  void _scheduleRetry() {
    _retryTimer?.cancel();
    if (_backgrounded) return;
    _retryTimer = Timer(_autoRetryDelay, _retry);
  }

  Future<void> _retry() async {
    if (!mounted || _backgrounded) return;
    _retryTimer?.cancel();
    final auth = Provider.of<AuthProvider>(context, listen: false);
    await auth.checkAuthStatus();
    // Still unreachable → try again later (this screen is still shown).
    if (mounted && auth.sessionRestoreFailed && !auth.isAuthenticated) {
      _scheduleRetry();
    }
  }

  void _logout() {
    _retryTimer?.cancel();
    // Clears isAuthChecking immediately and makes an in-flight retry's late
    // result be ignored, so the startup spinner never shows.
    Provider.of<AuthProvider>(context, listen: false).logout();
  }

  @override
  Widget build(BuildContext context) {
    final localizations = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final auth = Provider.of<AuthProvider>(context);
    final details = auth.sessionRestoreError;
    final retrying = auth.isAuthChecking;
    final pose = MascotPose.forError(details);
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(32),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                // A timeout / no connection gets offline_sad; a server error
                // (5xx) that also lands here gets oops_sad.
                Mascot(
                  pose,
                  motion: pose == MascotPose.offlineSad ? MascotMotion.shrug : MascotMotion.oops,
                  size: mascotSizeFor(context, 160),
                ),
                const SizedBox(height: 16),
                Text(
                  localizations.sessionRestoreFailedTitle,
                  textAlign: TextAlign.center,
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                const SizedBox(height: 8),
                Text(
                  localizations.sessionRestoreFailedBody,
                  textAlign: TextAlign.center,
                  style: TextStyle(color: scheme.onSurfaceVariant),
                ),
                if (details != null && details.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Text(
                    details,
                    textAlign: TextAlign.center,
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 12,
                      color: scheme.onSurfaceVariant,
                    ),
                  ),
                ],
                const SizedBox(height: 24),
                FilledButton.icon(
                  onPressed: retrying ? null : _retry,
                  icon: retrying
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.refresh_rounded),
                  label: Text(localizations.tryAgain),
                ),
                const SizedBox(height: 8),
                TextButton(
                  onPressed: _logout,
                  child: Text(localizations.drawerLogout),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
