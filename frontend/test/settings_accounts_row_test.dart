import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/providers/account_provider.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/providers/theme_provider.dart';
import 'package:frontend/screens/settings/settings_screen.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/app_list_row.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeNotifications extends NotificationProvider {
  @override
  Future<void> fetchUnreadCount() async {}
}

/// Accounts is in the side menu, so Settings has no row for it.
void main() {
  tearDown(() => ApiService.httpClientOverride = null);

  for (final locale in const [Locale('en'), Locale('my')]) {
    testWidgets('$locale: Settings has no Accounts row and asks for no accounts; its menu has Accounts', (tester) async {
      SharedPreferences.setMockInitialValues({'access_token': 'tok'});
      final asked = <String>[];
      ApiService.httpClientOverride = MockClient((request) async {
        asked.add(request.url.path);
        return http.Response('{}', 404);
      });
      tester.view.physicalSize = const Size(360 * 3, 2600 * 3);
      tester.view.devicePixelRatio = 3;
      addTearDown(tester.view.reset);
      final l = AppLocalizations(locale);
      await tester.pumpWidget(MultiProvider(
        providers: [
          ChangeNotifierProvider<AuthProvider>(create: (_) => AuthProvider()),
          ChangeNotifierProvider<ThemeProvider>(create: (_) => ThemeProvider()),
          ChangeNotifierProvider<NotificationProvider>(create: (_) => _FakeNotifications()),
          ChangeNotifierProvider<AccountProvider>(create: (_) => AccountProvider()),
        ],
        child: MaterialApp(
          locale: locale,
          localizationsDelegates: const [
            AppLocalizations.delegate,
            GlobalMaterialLocalizations.delegate,
            GlobalWidgetsLocalizations.delegate,
            GlobalCupertinoLocalizations.delegate,
          ],
          supportedLocales: const [Locale('en'), Locale('my')],
          home: SettingsScreen(),
        ),
      ));
      await tester.pumpAndSettle();

      expect(find.widgetWithText(AppListRow, l.accountsTitle), findsNothing);
      expect(asked.where((path) => path.contains('accounts')), isEmpty);
      // Language and Currency now follow each other, one divider between them.
      final language = tester.getRect(find.widgetWithText(AppListRow, l.language));
      final currency = tester.getRect(find.widgetWithText(AppListRow, l.currency));
      expect(currency.top - language.bottom, inInclusiveRange(0, 17));

      await tester.tap(find.byIcon(Icons.menu_rounded));
      await tester.pumpAndSettle();
      expect(find.descendant(of: find.byType(Drawer), matching: find.text(l.accountsTitle)), findsOneWidget);
    });
  }
}
