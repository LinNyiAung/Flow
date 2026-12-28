import 'dart:convert';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';

/// What a form answers that was left after a try to save it got no answer, or
/// after the server said that an earlier one was stored: nothing was saved as
/// far as the person knows, but whoever opened it must read its figures again.
const String maybeStoredResult = 'maybe_stored';

/// A save key, and what was sent with it without getting an answer. The server
/// stores what the first try to arrive holds, and nothing else with this key.
class SaveTries {
  /// [before]: the tries that these follow, with another key.
  SaveTries([this._before]);

  final SaveTries? _before;

  /// Random, sent with every try, so that the server stores it once however
  /// often it is sent. Never written to a log or stored on the device.
  final String key = newSaveKey();

  final Set<String> _unanswered = {};
  bool _hadRows = false;

  /// Remembers a try without an answer by what the person [typed] for it. An
  /// account is not part of that: the app may have chosen it. [rows]: it was
  /// several entries, or the parts of one.
  void unanswered(String typed, {bool rows = false}) {
    _unanswered.add(typed);
    if (!rows) return;
    for (SaveTries? tries = this; tries != null; tries = tries._before) {
      tries._hadRows = true;
    }
  }

  /// Whether several entries, or the parts of one, were sent without an
  /// answer, with this key or one that followed it.
  bool get hadRows => _hadRows;

  /// Whether every try with this key was answered (with a refusal).
  bool get isEmpty => _unanswered.isEmpty;

  /// Whether nothing but [typed] was ever sent with this key, so that a stored
  /// try is this one, whichever account it names.
  bool wereAll(String typed) => _unanswered.length == 1 && _unanswered.contains(typed);
}

/// One save at a time for a form (a screen or the body of a sheet). The form
/// sends through [guardSave], wraps itself in a [FormGuard] with [isSaving],
/// and closes with [closeForm].
mixin SaveGuard<T extends StatefulWidget> on State<T> {
  bool _saving = false;
  bool _closed = false;
  bool _maybeStored = false;
  SaveTries _tries = SaveTries();

  /// The tries to save what is in this form, with its own [saveKey].
  SaveTries get tries => _tries;
  String get saveKey => _tries.key;

  /// What the form holds from here on is another thing to save: call it when
  /// new content comes in (another photo), or after a save that worked when the
  /// form stays open.
  void renewSaveKey() => _tries = SaveTries(_tries);

  /// Goes on with the key of the form that this one was opened from, with what
  /// was in it: a try from there that may have been stored is not stored again.
  void useTries(SaveTries tries) => _tries = tries;

  /// A try may have been stored (or was), and the form goes on: from here on it
  /// answers [maybeStoredResult] when it is left. Give [leaveResult] to its
  /// [FormGuard].
  void noteMaybeStored() => setState(() => _maybeStored = true);

  Object? get leaveResult => _maybeStored ? maybeStoredResult : null;

  /// For a form that stays open with what is in it although the server says
  /// that an earlier try was stored: the next try is a save of its own (a new
  /// key), and [text] says plainly how things are.
  Future<void> stayUnsaved(String text) {
    renewSaveKey();
    noteMaybeStored();
    return showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(AppLocalizations.of(context).notSavedYet, style: const TextStyle(fontWeight: FontWeight.bold)),
        content: SingleChildScrollView(child: Text(text)),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: Text(MaterialLocalizations.of(dialogContext).okButtonLabel),
          ),
        ],
      ),
    );
  }

  /// A save is running (or it ended and the form is closing).
  bool get isSaving => _saving;

  /// Whether the Save button shows its spinner: not while the save waits for
  /// the person's own answer, in a sheet or dialog on top of the form.
  bool get showsSpinner => _saving && (_closed || (ModalRoute.of(context)?.isCurrent ?? true));

  /// Runs [save], the whole of it: its checks, a question it asks, the request.
  /// Locked from the call itself, so a second tap in the same frame does
  /// nothing; unlocked however [save] ends, unless it closed the form. Does
  /// nothing while something is open on top of the form. Takes away what is still
  /// said at the bottom of the screen: it is about an earlier try.
  Future<void> guardSave(Future<void> Function() save) async {
    if (_saving || !(ModalRoute.of(context)?.isCurrent ?? true)) return;
    ScaffoldMessenger.maybeOf(context)?.clearSnackBars();
    setState(() => _saving = true);
    try {
      await save();
    } finally {
      if (mounted && !_closed) setState(() => _saving = false);
    }
  }

  /// Closes this form's own route with [result], and the sheets and dialogs
  /// left open on top of it; a page opened on top stays. Does nothing when the
  /// form is already closed.
  void closeForm([Object? result]) {
    if (mounted && closeRoute(ModalRoute.of(context), result)) _closed = true;
  }

  /// Closes the form when the server says that an earlier try from it was
  /// stored: with [result] as after a save, so that whoever opened it reads its
  /// lists again, and with [message] (the common text when null) in place of
  /// what that one says about a save.
  void closeAlreadySaved([Object? result, String? message]) {
    if (mounted) closeSaying(result, message ?? AppLocalizations.of(context).saveAlreadyStored);
  }

  /// Closes the form with [result], and says [text] in place of what whoever
  /// opened it says about that result.
  void closeSaying(Object? result, String text) {
    if (!mounted) return;
    final messenger = ScaffoldMessenger.of(context);
    closeForm(result);
    // The opener goes on, and speaks, before the next frame is drawn.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!messenger.mounted) return;
      messenger
        ..clearSnackBars()
        ..showSnackBar(SnackBar(content: Text(text)));
    });
  }
}

/// A fresh key for one thing to save: 24 characters of A-Z a-z 0-9 - _ from
/// the system's secure random source.
String newSaveKey() {
  final random = Random.secure();
  return base64UrlEncode([for (var i = 0; i < 18; i++) random.nextInt(256)]);
}

/// [SaveGuard.closeForm] for a form that is not a State of its own: closes
/// [route], whatever is on top of it; false when it was already closed.
bool closeRoute(ModalRoute<Object?>? route, [Object? result]) {
  final navigator = route?.navigator;
  if (route == null || navigator == null || !route.isActive) return false;
  navigator.popUntil((r) => identical(r, route) || r is! PopupRoute);
  if (route.isCurrent) {
    navigator.pop(result);
  } else {
    navigator.removeRoute(route, result);
  }
  return true;
}

/// The frame of a form. While [saving] nothing in it can be tapped, typed in or
/// reached with the keyboard, and back does nothing. With [hasChanges], back
/// (the arrow through `Navigator.maybePop`, the phone's or the browser's) asks
/// whether to discard them.
///
/// A form in a bottom sheet also stays where it is while [saving]: the sheet
/// can't be dragged away, by its handle either, so a refusal is always seen.
class FormGuard extends StatelessWidget {
  const FormGuard({super.key, required this.saving, this.hasChanges = false, this.leaveResult, required this.child});

  final bool saving;
  final bool hasChanges;

  /// What the form answers when it is left unsaved (see [SaveGuard.leaveResult]).
  final Object? leaveResult;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final body = AbsorbPointer(
      absorbing: saving,
      child: ExcludeFocus(excluding: saving, child: child),
    );
    return PopScope<Object?>(
      canPop: !saving && !hasChanges && leaveResult == null,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop || saving) return;
        final navigator = Navigator.of(context);
        // Nothing to discard: it only held on to give its answer.
        final asks = hasChanges || leaveResult == null;
        if (asks && !await confirmDiscardChanges(context)) return;
        if (context.mounted) navigator.pop(leaveResult);
      },
      child: ModalRoute.of(context) is PopupRoute ? _TouchShield(on: saving, child: body) : body,
    );
  }
}

/// While [on], takes every touch on [child]'s route, also outside [child]: a
/// bottom sheet closes on a drag without asking its [PopScope], and its handle
/// and padding are not part of the form. Routes opened on top work as usual.
class _TouchShield extends StatefulWidget {
  const _TouchShield({required this.on, required this.child});

  final bool on;
  final Widget child;

  @override
  State<_TouchShield> createState() => _TouchShieldState();
}

class _TouchShieldState extends State<_TouchShield> {
  final _shield = OverlayPortalController()..show();

  @override
  Widget build(BuildContext context) => OverlayPortal(
        controller: _shield,
        overlayChildBuilder: (_) =>
            widget.on ? const AbsorbPointer(child: SizedBox.expand()) : const SizedBox.shrink(),
        child: widget.child,
      );
}

/// "Discard changes?" (Keep editing / Discard): true to discard. [message] in
/// place of the common text.
Future<bool> confirmDiscardChanges(BuildContext context, {String? message}) async {
  final l = AppLocalizations.of(context);
  final discard = await showDialog<bool>(
    context: context,
    builder: (dialogContext) => AlertDialog(
      title: Text(l.discardChanges, style: const TextStyle(fontWeight: FontWeight.bold)),
      content: Text(message ?? l.discardChangesAlert),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(dialogContext, false),
          child: Text(l.keepEditing),
        ),
        FilledButton(
          onPressed: () => Navigator.pop(dialogContext, true),
          style: AppTheme.errorButton(Theme.of(dialogContext).colorScheme),
          child: Text(l.discard),
        ),
      ],
    ),
  );
  return discard ?? false;
}
