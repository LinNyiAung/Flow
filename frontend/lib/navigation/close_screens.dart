import 'package:flutter/material.dart';

/// For a screen where back doesn't mean "close" (the welcome guide goes a page
/// back): how [closeScreensAboveHome] closes it instead. True when it closed.
final Expando<Future<bool> Function()> screenCloser = Expando();

/// Closes what is open above the first screen, one after the other, as the
/// phone's back does: a form with something in it asks before that is lost, and
/// one that is being saved is waited for. False when the person keeps editing.
Future<bool> closeScreensAboveHome(NavigatorState navigator) async {
  while (navigator.mounted) {
    final top = _topRoute(navigator);
    if (top.isFirst) return true;

    final close = screenCloser[top];
    if (close != null) {
      if (!await close()) return false;
      continue;
    }

    await navigator.maybePop();
    if (!navigator.mounted) return false;
    if (top.isActive) {
      final asked = _topRoute(navigator);
      if (identical(asked, top)) {
        // It is being saved, and closes by itself after that; or it stays, as
        // the save failed, until the person leaves it.
        await top.popped;
      } else {
        await asked.popped;
        // The form closes itself when it was told to.
        await WidgetsBinding.instance.endOfFrame;
        if (top.isActive) return false;
      }
    }
    // What is under it takes in what it was closed with.
    await WidgetsBinding.instance.endOfFrame;
  }
  return false;
}

Route<Object?> _topRoute(NavigatorState navigator) {
  late Route<Object?> top;
  navigator.popUntil((route) {
    top = route;
    return true;
  });
  return top;
}
