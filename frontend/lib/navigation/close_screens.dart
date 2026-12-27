import 'dart:async';

import 'package:flutter/material.dart';
import 'package:frontend/widgets/save_guard.dart' show FormGuard;

/// For a screen where back doesn't mean "close" (the welcome guide goes a page
/// back): how [closeScreensAboveHome] closes it instead, if that is still
/// wanted once the screen can be closed. True when it closed.
final Expando<Future<bool> Function(bool Function() wanted)> screenCloser = Expando();

/// Closes what is open above the first screen, one after the other, as the
/// phone's back does: a form with something in it asks before that is lost, and
/// one that is being saved is waited for. False when the person keeps editing,
/// when such a save failed (the form stays, and this isn't to happen some time
/// later), or when it is not [wanted] any more after a wait.
Future<bool> closeScreensAboveHome(NavigatorState navigator, {required bool Function() wanted}) async {
  while (navigator.mounted && wanted()) {
    final top = _topRoute(navigator);
    if (top.isFirst) return true;

    final close = screenCloser[top];
    if (close != null) {
      if (!await close(wanted)) return false;
      continue;
    }

    final hasMenuOpen = top.willHandlePopInternally;
    await navigator.maybePop();
    if (!navigator.mounted) return false;
    // That closed the page's side menu only: now the page.
    if (hasMenuOpen && !top.willHandlePopInternally) continue;
    if (top.isActive) {
      final asked = _topRoute(navigator);
      if (identical(asked, top)) {
        // It is being saved, and closes by itself after that.
        if (!await _closesItself(top)) return false;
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

/// Waits for [route] to close; false when its form is not being saved any more
/// and still there.
Future<bool> _closesItself(Route<Object?> route) {
  final closes = Completer<bool>();
  void end(bool closed) {
    if (!closes.isCompleted) closes.complete(closed);
  }

  unawaited(route.popped.then((_) => end(true)));
  final form = _formIn(route);
  // Looked at after each frame there is: the end of a save is drawn.
  void look(Duration _) {
    if (closes.isCompleted || !route.isActive) return;
    if (!form!.mounted || !(form.widget as FormGuard).saving) return end(false);
    WidgetsBinding.instance.addPostFrameCallback(look);
  }

  if (form != null) look(Duration.zero);
  return closes.future;
}

Element? _formIn(Route<Object?> route) {
  Element? form;
  void visit(Element element) {
    if (form != null) return;
    element.widget is FormGuard ? form = element : element.visitChildren(visit);
  }

  if (route is ModalRoute<Object?>) (route.subtreeContext as Element?)?.visitChildren(visit);
  return form;
}

Route<Object?> _topRoute(NavigatorState navigator) {
  late Route<Object?> top;
  navigator.popUntil((route) {
    top = route;
    return true;
  });
  return top;
}
