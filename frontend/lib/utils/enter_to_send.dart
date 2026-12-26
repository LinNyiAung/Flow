import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/platform/user_agent.dart';

/// The keys of a message box that takes more than one line: on a computer Enter
/// sends and Shift+Enter adds a line; on a phone Enter adds a line, as its
/// keyboard shows.
///
/// Give [focusNode] to the box, and [dispose] this with it.
class EnterToSend {
  EnterToSend({required this.controller, required this.onSend}) {
    controller.addListener(_watchComposing);
  }

  final TextEditingController controller;

  /// Enter was pressed. Sends the message, or does nothing when it can't be
  /// sent now.
  final VoidCallback onSend;

  late final FocusNode focusNode = FocusNode(debugLabel: 'EnterToSend', onKeyEvent: _onKey);

  /// How long after an input method's composition an Enter still belongs to it:
  /// Safari ends the composition first and then reports the Enter that ended it.
  static const Duration compositionTail = Duration(milliseconds: 80);

  bool _composing = false;
  final Stopwatch _sinceComposed = Stopwatch();

  void _watchComposing() {
    final composing = controller.value.isComposingRangeValid && !controller.value.composing.isCollapsed;
    if (_composing && !composing) {
      _sinceComposed
        ..reset()
        ..start();
    }
    _composing = composing;
  }

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    final isEnter =
        event.logicalKey == LogicalKeyboardKey.enter || event.logicalKey == LogicalKeyboardKey.numpadEnter;
    if (!isEnter || event is KeyUpEvent) return KeyEventResult.ignored;
    if (!isComputer(
      platform: defaultTargetPlatform,
      isWeb: PlatformInfo.isWeb,
      maxTouchPoints: currentMaxTouchPoints(),
    )) {
      return KeyEventResult.ignored;
    }
    final keys = HardwareKeyboard.instance;
    if (keys.isShiftPressed || keys.isControlPressed || keys.isAltPressed || keys.isMetaPressed) {
      return KeyEventResult.ignored;
    }
    if (_composing) return KeyEventResult.ignored; // picks the word
    final endedComposition = _sinceComposed.isRunning && _sinceComposed.elapsed < compositionTail;
    if (event is KeyDownEvent && !endedComposition) onSend();
    return KeyEventResult.handled;
  }

  /// Whether the person types on a computer's keyboard. In a browser Flutter
  /// takes [platform] from the user agent; a phone or tablet that asks for the
  /// desktop site calls itself Linux or a Mac, but has a touch screen.
  @visibleForTesting
  static bool isComputer({required TargetPlatform platform, required bool isWeb, required int maxTouchPoints}) =>
      switch (platform) {
        TargetPlatform.windows => true,
        TargetPlatform.macOS || TargetPlatform.linux => !isWeb || maxTouchPoints <= 1,
        _ => false,
      };

  void dispose() {
    controller.removeListener(_watchComposing);
    focusNode.dispose();
  }
}
