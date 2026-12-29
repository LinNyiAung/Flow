import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/widgets/app_logo.dart';

void main() {
  for (final size in const [28.0, 40.0, 88.0, 96.0]) {
    testWidgets('at $size it is drawn from the SVG and named for screen readers', (tester) async {
      final handle = tester.ensureSemantics();
      await tester.pumpWidget(MaterialApp(home: Center(child: AppLogo(size: size))));
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 300)));
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(tester.getSize(find.byType(AppLogo)), Size.square(size));
      final loader = tester.widget<SvgPicture>(find.byType(SvgPicture)).bytesLoader as SvgAssetLoader;
      expect(loader.assetName, AppLogo.assetPath);
      expect(find.byType(ColoredBox).evaluate().where((e) => (e.widget as ColoredBox).color == const Color(0xFF0B6B54)),
          isEmpty, reason: 'the drawing has replaced the placeholder');
      expect(find.bySemanticsLabel('Toe Pwar'), findsOneWidget);
      handle.dispose();
    });
  }
}
