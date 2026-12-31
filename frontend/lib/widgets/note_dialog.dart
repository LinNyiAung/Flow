import 'package:flutter/material.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/utils/text_limits.dart';
import 'package:frontend/widgets/entry_sheet.dart';

/// Asks for the note of an entry or a repeat, starting from [note]. Answers it
/// without the blanks round it, however the panel is closed: nothing typed is
/// lost. Null: it was not changed.
Future<String?> showNoteDialog(BuildContext context, String note) async {
  var typed = note;
  await showEntrySheet<void>(
    context,
    title: AppLocalizations.of(context).noteLabel,
    builder: (_) => _NotePanel(note, onChanged: (text) => typed = text),
  );
  return typed == note ? null : typed.trim();
}

class _NotePanel extends StatefulWidget {
  const _NotePanel(this.note, {required this.onChanged});

  final String note;
  final ValueChanged<String> onChanged;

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
          onChanged: widget.onChanged,
          minLines: 1,
          maxLines: 3,
          autofocus: true,
          maxLength: lengthLimit(noteMaxLength, widget.note),
          buildCounter: counterNearLimit,
          decoration: InputDecoration(hintText: l.addNoteHint),
        ),
        const SizedBox(height: 12),
        const SheetDoneButton(),
      ],
    );
  }
}
