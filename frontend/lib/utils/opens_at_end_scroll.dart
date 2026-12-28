import 'package:flutter/widgets.dart';

/// Scrolls a list that opens at its end and follows it: a chat, whose newest
/// message is the last one.
///
/// While the person is at the end the list keeps to it, however fast the last
/// row grows and whatever takes room around it (the keyboard). Only their own
/// scrolling up stops that, at once; back at the end, by their own scrolling or
/// because the keyboard closed, it goes on. How far away the end is at some
/// moment says nothing: a big piece of an answer moves it further than a person
/// would scroll.
///
/// The end is found while the list is laid out, before anything is drawn, so
/// nobody sees the list run through its older rows when it opens. A single jump
/// to `maxScrollExtent` would not do: for rows not laid out yet that is a guess
/// from the height of the others. A list that fits stays at its top.
///
/// For one list at a time.
class OpensAtEndScrollController extends ScrollController {
  OpensAtEndScrollController() : super(keepScrollOffset: false);

  /// The person is at the end, or was brought there.
  bool _following = true;

  /// The number of the [glideToEnd] going on, which moves the list itself.
  int? _glide;
  int _glides = 0;

  /// Moves the list down to its end, where it stays from then on. Call it when
  /// a row is about to be added: the list glides once that is laid out.
  void glideToEnd() {
    if (!hasClients) return; // a list that opens now does so at its end
    final glide = _glide = ++_glides;
    _following = true;
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (glide != _glide) return;
      if (hasClients) {
        await animateTo(
          position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
      if (glide != _glide) return;
      _glide = null;
      // The end moved on meanwhile. A finger on the list is left alone: the next
      // layout brings the list to its end, unless the finger scrolls it up.
      if (hasClients && _following && !position.isScrollingNotifier.value) jumpTo(position.maxScrollExtent);
    });
  }

  @override
  ScrollPosition createScrollPosition(ScrollPhysics physics, ScrollContext context, ScrollPosition? oldPosition) {
    if (oldPosition == null) {
      _following = true;
      _glide = null;
    }
    return _OpensAtEndPosition(
      controller: this,
      physics: physics,
      context: context,
      oldPosition: oldPosition,
      debugLabel: debugLabel,
    );
  }
}

class _OpensAtEndPosition extends ScrollPositionWithSingleContext {
  _OpensAtEndPosition({
    required this.controller,
    required super.physics,
    required super.context,
    super.oldPosition,
    super.debugLabel,
  }) : super(initialPixels: 0, keepScrollOffset: false);

  final OpensAtEndScrollController controller;

  /// Further down than any list: laying the rows out up to here reaches the
  /// last one, and from then on the end is known, not guessed.
  static const double _beyond = 1e9;

  /// The rows were laid out up to the last one for the layout going on now.
  bool _measured = false;

  /// Whether the last row is laid out now, so that the end is known.
  bool get _lastRowLaidOut {
    SliverMultiBoxAdaptorElement? rows;
    void visit(Element element) {
      if (rows != null) return;
      if (element is SliverMultiBoxAdaptorElement) {
        rows = element;
      } else {
        element.visitChildren(visit);
      }
    }

    (context.storageContext as Element).visitChildren(visit);
    final last = rows?.renderObject.lastChild;
    return last != null && rows!.renderObject.indexOf(last) == rows!.childCount - 1;
  }

  @override
  bool applyContentDimensions(double minScrollExtent, double maxScrollExtent) {
    // The layout itself brought the end back: the list got higher (the keyboard
    // closed) or its rows less.
    if (!controller._following && pixels >= maxScrollExtent - 0.01 && _lastRowLaidOut) controller._following = true;
    if (controller._following && controller._glide == null) {
      if ((pixels - maxScrollExtent).abs() > 0.01) {
        // Straight to the end when it is known: from `_beyond` every row in sight
        // but the last would be built anew, and a screen reader lose its place.
        correctPixels(_measured || _lastRowLaidOut ? maxScrollExtent : _beyond);
        _measured = true;
        return false; // lay out again from there
      }
      _measured = false;
    } else if (controller._glide != null && pixels > maxScrollExtent) {
      // The glide's goal was a guess, too: it doesn't run past the last row.
      correctPixels(maxScrollExtent);
      return false;
    }
    return super.applyContentDimensions(minScrollExtent, maxScrollExtent);
  }

  /// The list is about to be scrolled to [to]. The layout above moves it in
  /// another way, and a glide only goes down, so up is always the person.
  void _scrolledTo(double to) {
    if (!hasContentDimensions) return;
    // Up, however little. Springing back from beyond the end is not.
    if (to < pixels && to < maxScrollExtent - 0.1) {
      controller._following = false;
    } else if (to >= maxScrollExtent - 1 && _lastRowLaidOut) {
      // Before the last row is laid out the end is a guess: one big step would
      // take the person past the start of a long last answer.
      controller._following = true;
    }
  }

  // A drag, a fling and an animation move the list through setPixels; a mouse
  // wheel and a jump through forcePixels.
  @override
  double setPixels(double newPixels) {
    _scrolledTo(newPixels);
    return super.setPixels(newPixels);
  }

  @override
  void forcePixels(double value) {
    _scrolledTo(value);
    super.forcePixels(value);
  }
}
