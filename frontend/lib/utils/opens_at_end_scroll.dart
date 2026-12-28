import 'package:flutter/widgets.dart';

/// Scrolls a list that opens at its end: a chat, whose newest message is the
/// last one.
///
/// The end is found while the list is laid out, before anything is drawn, so
/// nobody sees the list run through its older rows. A single jump to
/// `maxScrollExtent` would not do: for rows not laid out yet that is a guess
/// from the height of the others. A list that fits stays at its top.
///
/// The list keeps to its end (the history grows, a line above it takes room,
/// the keyboard opens) until something scrolls it; from then on it is like any
/// other list.
class OpensAtEndScrollController extends ScrollController {
  OpensAtEndScrollController() : super(keepScrollOffset: false);

  /// From now on only scrolling moves the list.
  void letGo() {
    for (final position in positions) {
      if (position is _OpensAtEndPosition) position._atEnd = false;
    }
  }

  @override
  ScrollPosition createScrollPosition(ScrollPhysics physics, ScrollContext context, ScrollPosition? oldPosition) =>
      _OpensAtEndPosition(
        physics: physics,
        context: context,
        oldPosition: oldPosition,
        debugLabel: debugLabel,
      );
}

class _OpensAtEndPosition extends ScrollPositionWithSingleContext {
  _OpensAtEndPosition({required super.physics, required super.context, super.oldPosition, super.debugLabel})
      : _atEnd = oldPosition is! _OpensAtEndPosition || oldPosition._atEnd,
        super(initialPixels: 0, keepScrollOffset: false);

  /// Further down than any list: laying the rows out up to here reaches the
  /// last one, and from then on the end is known, not guessed.
  static const double _beyond = 1e9;

  bool _atEnd;

  /// The rows were laid out up to the last one for the layout going on now.
  bool _measured = false;

  @override
  bool applyContentDimensions(double minScrollExtent, double maxScrollExtent) {
    if (_atEnd) {
      if ((pixels - maxScrollExtent).abs() > 0.01) {
        correctPixels(_measured ? maxScrollExtent : _beyond);
        _measured = true;
        return false; // lay out again from there
      }
      _measured = false;
    }
    return super.applyContentDimensions(minScrollExtent, maxScrollExtent);
  }

  // A drag, a fling and an animation move the list through setPixels; a mouse
  // wheel and a jump through forcePixels.
  @override
  double setPixels(double newPixels) {
    if (newPixels != pixels) _atEnd = false;
    return super.setPixels(newPixels);
  }

  @override
  void forcePixels(double value) {
    if (value != pixels) _atEnd = false;
    super.forcePixels(value);
  }
}
