import 'package:flutter/material.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/text_limits.dart';
import 'package:frontend/widgets/entry_sheet.dart';

/// Asks for the note of an entry or a repeat, starting from [note]. Answers it
/// without the blanks round it, or null when the panel is closed without Save.
Future<String?> showNoteDialog(BuildContext context, String note) => showEntrySheet<String>(
      context,
      title: AppLocalizations.of(context).noteLabel,
      builder: (_) => _NotePanel(note),
    );

class _NotePanel extends StatefulWidget {
  const _NotePanel(this.note);

  final String note;

  @override
  State<_NotePanel> createState() => _NotePanelState();
}

class _NotePanelState extends State<_NotePanel> {
  late final _controller = TextEditingController(text: widget.note);

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        TextField(
          controller: _controller,
          minLines: 1,
          maxLines: 3,
          autofocus: true,
          maxLength: lengthLimit(noteMaxLength, widget.note),
          buildCounter: counterNearLimit,
          decoration: InputDecoration(hintText: l.addNoteHint),
        ),
        const SizedBox(height: 12),
        SizedBox(
          height: 52,
          child: FilledButton(
            onPressed: () => Navigator.pop(context, _controller.text.trim()),
            child: Text(l.save),
          ),
        ),
      ],
    );
  }
}
