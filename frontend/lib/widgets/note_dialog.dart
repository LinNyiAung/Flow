import 'package:flutter/material.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/text_limits.dart';

/// Asks for the note of an entry or a repeat, starting from [note]. Answers it
/// without the blanks round it, or null when the person cancels.
Future<String?> showNoteDialog(BuildContext context, String note) =>
    showDialog<String>(context: context, builder: (_) => _NoteDialog(note));

class _NoteDialog extends StatefulWidget {
  const _NoteDialog(this.note);

  final String note;

  @override
  State<_NoteDialog> createState() => _NoteDialogState();
}

class _NoteDialogState extends State<_NoteDialog> {
  late final _controller = TextEditingController(text: widget.note);

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    return AlertDialog(
      title: Text(l.descriptionLabel),
      content: TextField(
        controller: _controller,
        maxLines: 3,
        autofocus: true,
        maxLength: lengthLimit(noteMaxLength, widget.note),
        buildCounter: counterNearLimit,
        decoration: InputDecoration(hintText: l.descriptionHint),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(l.dialogCancel)),
        FilledButton(onPressed: () => Navigator.pop(context, _controller.text.trim()), child: Text(l.save)),
      ],
    );
  }
}
