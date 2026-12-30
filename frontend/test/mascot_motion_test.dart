import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/widgets/mascot.dart';
import 'package:lottie/lottie.dart';

Widget _app(Widget child, {bool off = false, bool dark = false, double text = 1}) => MaterialApp(
      theme: ThemeData(brightness: dark ? Brightness.dark : Brightness.light),
      builder: (context, page) => MediaQuery(
        data: MediaQuery.of(context).copyWith(disableAnimations: off, textScaler: TextScaler.linear(text)),
        child: page!,
      ),
      home: Scaffold(body: Center(child: child)),
    );

double _progress(WidgetTester tester) => tester.widget<Lottie>(find.byType(Lottie)).controller!.value;

/// Lets the file load.
Future<void> _loaded(WidgetTester tester) async {
  await tester.pump();
  await tester.pump();
  expect(find.byType(Lottie), findsWidgets);
}

void main() {
  test('every motion has its file, on the canvas of the poses', () {
    final files = Directory('assets/mascot/motions').listSync().map((f) => f.uri.pathSegments.last).toSet();
    expect(files, {for (final m in MascotMotion.values) '${m.name}.json'});
    for (final motion in MascotMotion.values) {
      final file = jsonDecode(File(motion.asset).readAsStringSync()) as Map<String, dynamic>;
      expect([file['w'], file['h']], [400, 500], reason: motion.name);
    }
  });

  test('a repeating motion pauses where he shows what he is about, then goes on to its end', () {
    const length = Duration(milliseconds: 2100);
    const idea = MascotMotion.idea; // rests at 0.7
    expect(idea.progressAt(0, length), 0);
    expect(idea.progressAt(735 / 3000, length), closeTo(0.35, 0.001));
    expect(idea.progressAt(1470 / 3000, length), closeTo(0.7, 0.001));
    expect(idea.progressAt(2300 / 3000, length), 0.7);
    expect(idea.progressAt(2685 / 3000, length), closeTo(0.85, 0.001));
    expect(idea.progressAt(1, length), 1);
    for (final motion in MascotMotion.values) {
      var last = 0.0;
      for (var i = 0; i <= 200; i++) {
        final now = motion.progressAt(i / 200, length);
        expect(now, inInclusiveRange(last, 1), reason: '${motion.name} $i');
        last = now;
      }
    }
  });

  testWidgets('a motion plays once and stops with what he shows still there', (tester) async {
    await tester.pumpWidget(_app(const Mascot(MascotPose.ideaHappy, motion: MascotMotion.idea, size: 200)));
    expect(tester.getSize(find.byType(Mascot)), const Size(160, 200), reason: 'his place is kept while it loads');
    await _loaded(tester);
    await tester.pumpAndSettle();
    expect(_progress(tester), MascotMotion.idea.restAt);
    expect(tester.getSize(find.byType(Mascot)), const Size(160, 200));
  });

  testWidgets('a wait goes on moving', (tester) async {
    await tester.pumpWidget(_app(const Mascot(MascotPose.aibuddyHappy, motion: MascotMotion.scan, loop: true)));
    await _loaded(tester);
    await tester.pump(const Duration(seconds: 30));
    expect(tester.hasRunningAnimations, isTrue);
  });

  testWidgets('a motion shown before (in memory by now) moves too', (tester) async {
    for (final time in [1, 2]) {
      await tester.pumpWidget(_app(Mascot(MascotPose.trophyJoy, key: ValueKey(time), motion: MascotMotion.trophy)));
      await _loaded(tester);
      await tester.pump(const Duration(milliseconds: 300));
      expect(_progress(tester), inExclusiveRange(0, 1), reason: 'time $time');
      await tester.pumpAndSettle();
    }
  });
  testWidgets('with animations off he stands still, on the same frame', (tester) async {
    for (final loop in [true, false]) {
      await tester.pumpWidget(_app(
        Mascot(MascotPose.aibuddyHappy, key: ValueKey(loop), motion: MascotMotion.chart, loop: loop),
        off: true,
      ));
      await _loaded(tester);
      await tester.pumpAndSettle();
      expect(_progress(tester), MascotMotion.chart.restAt);
    }
  });

  testWidgets('his face is there while its motion loads', (tester) async {
    await tester.pumpWidget(_app(const Mascot.talkingFace()));
    if (find.byType(Lottie).evaluate().isEmpty) expect(find.byType(SvgPicture), findsOneWidget);
    await _loaded(tester);
    expect(find.byType(SvgPicture), findsNothing);
  });

  testWidgets('screen readers skip him unless he stands for something', (tester) async {
    final semantics = tester.ensureSemantics();
    await tester.pumpWidget(_app(const Mascot.talkingFace(semanticLabel: 'Ko Toe Pwar')));
    await _loaded(tester);
    expect(find.bySemanticsLabel('Ko Toe Pwar'), findsOneWidget);
    expect(tester.getSize(find.byType(Mascot)), const Size(36, 36));
    semantics.dispose();
  });

  testWidgets('a wait keeps its place, comes up after a moment and is read out', (tester) async {
    final semantics = tester.ensureSemantics();
    await tester.pumpWidget(_app(
      const MascotWait(pose: MascotPose.aibuddyHappy, motion: MascotMotion.scan, title: 'Reading', subtitle: 'Soon'),
      off: true,
    ));
    double opacity() => tester.widget<Opacity>(find.byType(Opacity).first).opacity;
    await tester.pump(const Duration(milliseconds: 250));
    expect(opacity(), 0);
    await tester.pump(const Duration(milliseconds: 250));
    expect(opacity(), 1);
    expect(tester.getSemantics(find.text('Reading')), matchesSemantics(label: 'Reading', isLiveRegion: true));
    semantics.dispose();
  });

  testWidgets('he gets smaller on a short screen and with large text', (tester) async {
    addTearDown(tester.view.reset);
    tester.view.devicePixelRatio = 1;
    late double size;
    Widget probe({double text = 1}) => _app(
          Builder(builder: (context) {
            size = mascotSizeFor(context, 200);
            return const SizedBox();
          }),
          text: text,
        );
    tester.view.physicalSize = const Size(360, 800);
    await tester.pumpWidget(probe());
    expect(size, 200);
    await tester.pumpWidget(probe(text: 1.6));
    expect(size, closeTo(125, 0.1));
    tester.view.physicalSize = const Size(360, 570);
    await tester.pumpWidget(probe());
    expect(size, closeTo(150, 0.1));
    tester.view.physicalSize = const Size(360, 800);
    tester.view.viewInsets = const FakeViewPadding(bottom: 300);
    await tester.pumpWidget(probe());
    expect(size, closeTo(200 * 500 / 760, 0.1));
  });

  testWidgets('his words fit beside him at 360 px, in both languages, light and dark', (tester) async {
    addTearDown(tester.view.reset);
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(360, 640);
    for (final language in ['en', 'my']) {
      final l = AppLocalizations(Locale(language));
      for (final dark in [false, true]) {
        await tester.pumpWidget(_app(
          MascotSays(pose: MascotPose.aibuddyHappy, motion: MascotMotion.like, text: l.mascotRead(30)),
          dark: dark,
          text: 1.6,
        ));
        await _loaded(tester);
        expect(tester.takeException(), isNull);
      }
    }
  });

  test('the counted lines', () {
    final l = AppLocalizations(const Locale('en'));
    expect(l.mascotRead(1), 'Done! Please check it before you save.');
    expect(l.mascotRead(12), 'Done! I found 12 entries. Please check them before you save.');
    expect(l.mascotBudgetLooking('kyat', 1), 'Looking at your kyat spending from the last month');
    expect(l.mascotBudgetLooking('kyat', 3), 'Looking at your kyat spending from the last 3 months');
    for (final text in [
      AppLocalizations(const Locale('my')).mascotRead(12),
      AppLocalizations(const Locale('my')).mascotBudgetLooking('ကျပ်', 3),
    ]) {
      expect(text, isNot(contains('{')));
    }
  });
}
