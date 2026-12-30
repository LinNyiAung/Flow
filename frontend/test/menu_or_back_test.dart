import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/family_spending.dart';
import 'package:frontend/models/plan_status.dart';
import 'package:frontend/models/user.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/providers/plan_provider.dart';
import 'package:frontend/screens/accounts/accounts_screen.dart';
import 'package:frontend/screens/family/family_spending_screen.dart';
import 'package:frontend/screens/subscription/subscription_screen.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/app_drawer.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

final _en = AppLocalizations(const Locale('en'));

class _InFamily extends FamilyProvider {
  @override
  bool get inFamily => true;
}

class _Accounts extends AccountProvider {
  @override
  Future<void> load() async {}
}

/// A page with the side menu and a button that opens [route] like Settings does.
Future<void> _pump(WidgetTester tester, String route) async {
  SharedPreferences.setMockInitialValues({});
  tester.view.physicalSize = const Size(390 * 3, 1400 * 3);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider(create: (_) => AuthProvider()),
      ChangeNotifierProvider<AccountProvider>(create: (_) => _Accounts()),
      ChangeNotifierProvider(create: (_) => PlanProvider(loader: () async => PlanStatus(plan: Plan.free))),
      ChangeNotifierProvider<FamilyProvider>(create: (_) => _InFamily()),
    ],
    child: MaterialApp(
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      routes: {
        '/subscription': (_) => SubscriptionScreen(),
        '/accounts': (_) => const AccountsScreen(),
        '/family-spending': (_) => FamilySpendingScreen(
              now: () => DateTime(2025, 4, 18),
              loader: (month, {currency}) async => FamilySpendingOverview(
                currency: Currency.mmk,
                month: month,
                total: 0,
                previousTotal: 0,
                rows: const [],
                currencies: const [],
                firstMonth: null,
              ),
            ),
      },
      home: Scaffold(
        appBar: AppBar(leading: const MenuButton()),
        drawer: AppDrawer(),
        body: Builder(
          builder: (context) => TextButton(
            onPressed: () => Navigator.pushNamed(context, route),
            child: const Text('open it'),
          ),
        ),
      ),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  final pages = <String, (Type, String)>{
    '/subscription': (SubscriptionScreen, _en.subscription),
    '/accounts': (AccountsScreen, _en.accountsTitle),
    '/family-spending': (FamilySpendingScreen, _en.familySpending),
  };

  pages.forEach((route, page) {
    final (type, label) = page;
    // The first page is off stage once the new one covers it.
    final back = find.byWidgetPredicate((w) => w is BackButton || (w is Icon && w.icon == Icons.arrow_back_rounded));

    testWidgets('$route from the side menu has the menu icon, which opens the menu', (tester) async {
      await _pump(tester, route);
      await tester.tap(find.byTooltip(_en.openMenu));
      await tester.pumpAndSettle();
      await tester.tap(find.descendant(of: find.byType(Drawer), matching: find.text(label)));
      await tester.pumpAndSettle();

      expect(find.byType(type), findsOneWidget);
      expect(back, findsNothing);
      expect(find.byType(Drawer), findsNothing);
      await tester.tap(find.byTooltip(_en.openMenu));
      await tester.pumpAndSettle();
      expect(find.byType(Drawer), findsOneWidget);
    });

    testWidgets('$route from another page has the back arrow, which goes back', (tester) async {
      await _pump(tester, route);
      await tester.tap(find.text('open it'));
      await tester.pumpAndSettle();

      expect(find.byType(type), findsOneWidget);
      expect(find.byTooltip(_en.openMenu), findsNothing);
      expect(tester.state<ScaffoldState>(find.byType(Scaffold)).hasDrawer, isFalse);
      await tester.tap(back.first);
      await tester.pumpAndSettle();
      expect(find.byType(type), findsNothing);
      expect(find.text('open it'), findsOneWidget);
    });
  });
}
