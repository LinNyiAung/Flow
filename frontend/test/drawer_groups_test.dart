import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/providers/auth_provider.dart';
import 'package:frontend/providers/family_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/app_drawer.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Family extends FamilyProvider {
  _Family(this.inFamily);

  @override
  final bool inFamily;
}

Future<void> _open(
  WidgetTester tester, {
  Size size = const Size(390, 1400),
  String language = 'en',
  double text = 1,
  bool inFamily = true,
}) async {
  SharedPreferences.setMockInitialValues({});
  tester.view.physicalSize = size * 3;
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
  final page = GlobalKey<ScaffoldState>();
  await tester.pumpWidget(MultiProvider(
    providers: [
      ChangeNotifierProvider(create: (_) => AuthProvider()),
      ChangeNotifierProvider<FamilyProvider>(create: (_) => _Family(inFamily)),
    ],
    child: MaterialApp(
      locale: Locale(language),
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      supportedLocales: const [Locale('en'), Locale('my')],
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(text)),
        child: child!,
      ),
      home: Scaffold(key: page, drawer: AppDrawer(), body: const SizedBox()),
    ),
  ));
  await tester.pumpAndSettle();
  page.currentState!.openDrawer();
  await tester.pumpAndSettle();
}

/// The menu's texts from top to bottom, without the person's name and picture.
List<String> _texts(WidgetTester tester, AppLocalizations l) {
  final all = tester
      .widgetList<Text>(find.descendant(of: find.byType(Drawer), matching: find.byType(Text)))
      .map((t) => t.data ?? '')
      .toList();
  return all.sublist(all.indexOf(l.dashboard));
}

void main() {
  for (final language in ['en', 'my']) {
    final l = AppLocalizations(Locale(language));

    testWidgets('$language: the rows stand under their headings, plans and settings at the bottom', (tester) async {
      await _open(tester, language: language);
      expect(_texts(tester, l), [
        l.dashboard,
        l.menuMoney, l.transactions, l.accountsTitle, l.budgets, l.goals,
        l.menuAiHelper, l.aiAssistant, l.aiInsights,
        l.menuAnalysis, l.inflowAnalytics, l.outflowAnalytics, l.financialReports, l.familySpending,
        l.subscription, l.badgeFreeMonth, l.settings, l.drawerLogout,
      ]);
    });

    testWidgets('$language: on a small phone plans and settings are on the screen at once', (tester) async {
      await _open(tester, size: const Size(360, 640), language: language);
      expect(find.text(l.subscription).hitTestable(), findsOneWidget);
      expect(find.text(l.settings).hitTestable(), findsOneWidget);
      expect(find.text(l.goals).hitTestable(), findsOneWidget);
    });

    testWidgets('$language: a scroll bar stays while there is more to see', (tester) async {
      await _open(tester, size: const Size(360, 640), language: language);
      final bar = find.descendant(of: find.byType(Drawer), matching: find.byType(RawScrollbar));
      final widget = tester.widget<RawScrollbar>(bar.first);
      expect(widget.thumbVisibility, isTrue);
      expect(widget.controller!.position.maxScrollExtent, greaterThan(0));
    });

    for (final (name, size, text) in [
      ('a phone on its side', const Size(640, 360), 1.0),
      ('a small phone with very large text', const Size(360, 640), 2.0),
    ]) {
      testWidgets('$language: $name fits, and every row can be reached', (tester) async {
        await _open(tester, size: size, language: language, text: text);
        for (final label in [l.transactions, l.familySpending, l.subscription, l.drawerLogout]) {
          await tester.scrollUntilVisible(
            find.text(label),
            80,
            scrollable: find.descendant(of: find.byType(Drawer), matching: find.byType(Scrollable)).first,
          );
          expect(find.text(label), findsOneWidget);
        }
        expect(tester.takeException(), isNull);
      });
    }
  }

  testWidgets('without a family there is no family row', (tester) async {
    final l = AppLocalizations(const Locale('en'));
    await _open(tester, inFamily: false);
    expect(find.text(l.menuAnalysis), findsOneWidget);
    expect(find.text(l.familySpending), findsNothing);
  });

  testWidgets("Ko Toe Pwar's row has his face, in line with the others", (tester) async {
    final l = AppLocalizations(const Locale('en'));
    await _open(tester);
    Finder row(String label) => find.ancestor(of: find.text(label), matching: find.byType(InkWell)).first;
    final face = find.descendant(of: row(l.aiAssistant), matching: find.byType(Mascot));
    expect(tester.widget<Mascot>(face).pose, MascotPose.face);
    expect(find.descendant(of: row(l.aiAssistant), matching: find.byType(Icon)), findsNothing);
    expect(find.descendant(of: find.byType(Drawer), matching: find.byType(Mascot)), findsOneWidget);
    // Bigger than an icon, but it moves nothing.
    final icon = find.descendant(of: row(l.aiInsights), matching: find.byType(Icon));
    expect(tester.getSize(face).width, greaterThan(tester.getSize(icon).width));
    expect(tester.getCenter(face).dx, moreOrLessEquals(tester.getCenter(icon).dx, epsilon: 0.1));
    expect(tester.getRect(find.text(l.aiAssistant)).left, tester.getRect(find.text(l.aiInsights)).left);
    expect(tester.getSize(row(l.aiAssistant)).height, tester.getSize(row(l.aiInsights)).height);
  });

  testWidgets('a screen reader hears the headings as headings', (tester) async {
    final l = AppLocalizations(const Locale('en'));
    await _open(tester);
    for (final heading in [l.menuMoney, l.menuAiHelper, l.menuAnalysis]) {
      expect(tester.getSemantics(find.text(heading)), matchesSemantics(label: heading, isHeader: true));
    }
  });
}