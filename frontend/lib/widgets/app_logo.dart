import 'package:flutter/material.dart';
import 'package:flutter_svg/flutter_svg.dart';

/// The Toe Pwar app icon (a seedling on coins), with the same rounded corners
/// at every size. Used wherever the app shows its own brand: login, the
/// startup screen, the home app bar and the About dialog. Drawn from the SVG:
/// a big picture made small looked rough at the edges.
class AppLogo extends StatelessWidget {
  const AppLogo({super.key, this.size = 88});

  static const String assetPath = 'assets/icon/toepwar.svg';

  final double size;

  @override
  Widget build(BuildContext context) {
    return ClipRRect(
      borderRadius: BorderRadius.circular(size * 0.24),
      child: SvgPicture.asset(
        assetPath,
        width: size,
        height: size,
        fit: BoxFit.cover,
        semanticsLabel: 'Toe Pwar',
        // The icon's green while it loads.
        placeholderBuilder: (_) => const ColoredBox(color: Color(0xFF0B6B54)),
      ),
    );
  }
}
