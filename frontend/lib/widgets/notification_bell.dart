import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:frontend/providers/notification_provider.dart';
import 'package:frontend/services/localization_service.dart';
import 'package:provider/provider.dart';

/// The bell at the end of an app bar with the count of unread notifications;
/// it opens them.
class NotificationBell extends StatelessWidget {
  const NotificationBell({super.key});

  @override
  Widget build(BuildContext context) {
    return Consumer<NotificationProvider>(
      builder: (context, notificationProvider, child) {
        final unread = notificationProvider.unreadCount;
        // The count grows to the right with the text size: that much more
        // room (two characters) keeps it on the screen.
        final growth = unread > 0 ? 2 * (MediaQuery.textScalerOf(context).scale(11) - 11) : 0.0;
        return Padding(
          padding: EdgeInsets.only(right: 8 + math.max(0, growth)),
          child: IconButton(
            tooltip: AppLocalizations.of(context).notificationsUnread(unread),
            icon: Badge(
              backgroundColor: Theme.of(context).colorScheme.primary,
              textColor: Colors.white,
              isLabelVisible: unread > 0,
              // The tooltip says the whole count.
              label: ExcludeSemantics(child: Text(unread > 9 ? '9+' : '$unread')),
              child: const Icon(Icons.notifications_rounded),
            ),
            onPressed: () {
              Navigator.pushNamed(context, '/notifications').then((_) {
                notificationProvider.fetchUnreadCount();
              });
            },
          ),
        );
      },
    );
  }
}
