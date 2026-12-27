import 'package:flutter/material.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:frontend/theme/app_theme.dart';

/// The time suggested when the reminder is turned on.
const String suggestedReminderTime = '20:00';

/// "20:05" as the server writes a time; null for anything else.
TimeOfDay? parseReminderTime(String? text) {
  final match = RegExp(r'^([01]\d|2[0-3]):([0-5]\d)$').firstMatch(text ?? '');
  return match == null ? null : TimeOfDay(hour: int.parse(match[1]!), minute: int.parse(match[2]!));
}

String reminderTimeText(TimeOfDay time) =>
    '${'${time.hour}'.padLeft(2, '0')}:${'${time.minute}'.padLeft(2, '0')}';

/// The daily reminder: a switch, and its time once it is on. It keeps nothing
/// itself: [onChanged] gets the new time (null to turn it off), and the card
/// shows whatever [time] it is given next.
class DailyReminderCard extends StatelessWidget {
  const DailyReminderCard({
    super.key,
    required this.time,
    required this.onChanged,
    this.saving = false,
    this.timeKey,
    this.onAllow,
  });

  /// "HH:MM" on the person's own clock; null when it is off.
  final String? time;
  final ValueChanged<String?> onChanged;

  /// A change is being sent: nothing here can be tapped.
  final bool saving;
  final Key? timeKey;

  /// Given when the phone doesn't let the app show notifications: the card says
  /// that the reminder won't come, and this is what its button does about it.
  final VoidCallback? onAllow;

  Future<void> _pickTime(BuildContext context) async {
    final now = parseReminderTime(time) ?? parseReminderTime(suggestedReminderTime)!;
    final picked = await showTimePicker(context: context, initialTime: now);
    if (picked == null) return;
    final text = reminderTimeText(picked);
    if (text != time) onChanged(text);
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final scheme = Theme.of(context).colorScheme;
    final at = parseReminderTime(time);
    final color = AppTheme.infoFor(context);
    return Card(
      child: AbsorbPointer(
        absorbing: saving,
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
              child: Row(
                children: [
                  Container(
                    width: 40,
                    height: 40,
                    decoration: BoxDecoration(color: color.withValues(alpha: 0.12), shape: BoxShape.circle),
                    child: Icon(Icons.edit_note_rounded, color: color, size: 22),
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(l.dailyReminder, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
                        const SizedBox(height: 2),
                        Text(
                          l.dailyReminderDesc,
                          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant, height: 1.3),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Semantics(
                    label: l.dailyReminder,
                    child: Switch(
                      value: at != null,
                      onChanged: (on) => onChanged(on ? suggestedReminderTime : null),
                      materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                    ),
                  ),
                ],
              ),
            ),
            if (at != null) ...[
              const Divider(),
              MergeSemantics(
                child: Semantics(
                  button: true,
                  child: InkWell(
                    key: timeKey,
                    onTap: () => _pickTime(context),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                      child: Row(
                        children: [
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  l.dailyReminderTime,
                                  style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                                ),
                                const SizedBox(height: 2),
                                Text(
                                  at.format(context),
                                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: AppTheme.accentFor(context)),
                                ),
                              ],
                            ),
                          ),
                          const SizedBox(width: 8),
                          Icon(Icons.schedule_rounded, color: AppTheme.accentFor(context)),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ],
            // The web app gets no pop-ups: the reminder is only in its list.
            if (at != null && PlatformInfo.isWeb)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                child: Text(
                  l.dailyReminderOnWeb,
                  style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant, height: 1.4),
                ),
              ),
            if (onAllow != null) ...[
              const Divider(),
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 12, 8, 4),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(l.dailyReminderBlocked, style: TextStyle(fontSize: 13, color: scheme.error, height: 1.4)),
                    Align(
                      alignment: AlignmentDirectional.centerEnd,
                      child: TextButton(onPressed: onAllow, child: Text(l.openSettings)),
                    ),
                  ],
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
