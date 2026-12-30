import 'package:flutter/material.dart';

/// Keeps [child] as it is in a list when it is scrolled off the screen. Ko Toe
/// Pwar's motions play once: he doesn't start again when he is scrolled back to.
class StaysAlive extends StatefulWidget {
  const StaysAlive({super.key, required this.child});

  final Widget child;

  @override
  State<StaysAlive> createState() => _StaysAliveState();
}

class _StaysAliveState extends State<StaysAlive> with AutomaticKeepAliveClientMixin {
  @override
  bool get wantKeepAlive => true;

  @override
  Widget build(BuildContext context) {
    super.build(context);
    return widget.child;
  }
}
