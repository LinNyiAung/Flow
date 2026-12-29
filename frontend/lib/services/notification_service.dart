import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:flutter/material.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/services/fcm_service.dart';
import '../models/notification.dart';

class NotificationService {
  static final NotificationService _instance = NotificationService._internal();
  factory NotificationService() => _instance;
  NotificationService._internal();

  final FlutterLocalNotificationsPlugin _notifications =
      FlutterLocalNotificationsPlugin();

  bool _isInitialized = false;

  Future<void> initialize() async {
    if (PlatformInfo.isWeb) return;
    if (_isInitialized) return;

    const androidSettings = AndroidInitializationSettings('@mipmap/launcher_icon');
    const iosSettings = DarwinInitializationSettings(
      requestAlertPermission: true,
      requestBadgePermission: true,
      requestSoundPermission: true,
    );

    const initSettings = InitializationSettings(
      android: androidSettings,
      iOS: iosSettings,
    );

    await _notifications.initialize(
      initSettings,
      onDidReceiveNotificationResponse: _onNotificationTapped,
    );

    _isInitialized = true;
    print('✅ Notification service initialized');
  }

  Future<bool> requestPermissions() async {
    if (PlatformInfo.isWeb) return false;
    if (await Permission.notification.isGranted) {
      return true;
    }

    final status = await Permission.notification.request();
    return status.isGranted;
  }

  void _onNotificationTapped(NotificationResponse response) {
    // The plugin has one handler for the whole app, and starting this service
    // replaced FCMService's: a push shown while the app is open is its own.
    FCMService().onLocalNotificationTapped(response);
  }

  Future<void> showNotification({
    required int id,
    required String title,
    required String body,
    required NotificationType type,
    String? payload,
  }) async {
    if (PlatformInfo.isWeb) return;
    if (!_isInitialized) {
      await initialize();
    }

    // Check permissions
    if (!await requestPermissions()) {
      print('⚠️ Notification permissions not granted');
      return;
    }

    final Color color = _getNotificationColor(type);

    final androidDetails = AndroidNotificationDetails(
      'goals_channel',
      'Goal Notifications',
      channelDescription: 'Notifications about your financial goals',
      importance: Importance.high,
      priority: Priority.high,
      icon: '@mipmap/launcher_icon',
      color: Color.fromARGB(255, color.red, color.green, color.blue),
      playSound: true,
      enableVibration: true,
      styleInformation: BigTextStyleInformation(body),
    );

    const iosDetails = DarwinNotificationDetails(
      presentAlert: true,
      presentBadge: true,
      presentSound: true,
    );

    final notificationDetails = NotificationDetails(
      android: androidDetails,
      iOS: iosDetails,
    );

    await _notifications.show(
      id,
      title,
      body,
      notificationDetails,
      payload: payload,
    );

    print('✅ System notification shown: $title');
  }

  Future<void> showGoalNotification(AppNotification notification) async {
    await showNotification(
      id: notification.id.hashCode,
      title: notification.title,
      body: notification.message,
      type: notification.type,
      payload: notification.subjectId,
    );
  }

  Future<void> cancelNotification(int id) async {
    if (PlatformInfo.isWeb) return;
    await _notifications.cancel(id);
  }

  Future<void> cancelAllNotifications() async {
    if (PlatformInfo.isWeb) return;
    await _notifications.cancelAll();
  }

Color _getNotificationColor(NotificationType type) {
  switch (type) {
    case NotificationType.goal_achieved:
      return Color(0xFFFFD700);
    case NotificationType.goal_progress:
      return Color(0xFF4CAF50);
    case NotificationType.goal_milestone:
      return Color(0xFFFF9800);
    case NotificationType.goal_approaching_date:
      return Color(0xFF2196F3);
    case NotificationType.budget_started:
      return Color(0xFF4CAF50);
    case NotificationType.budget_ending_soon:
      return Color(0xFFFF9800);
    case NotificationType.budget_threshold:
      return Color(0xFFFF9800);
    case NotificationType.budget_exceeded:
      return Color(0xFFFF5722);
    case NotificationType.budget_auto_created:
      return Color(0xFF667eea);
    case NotificationType.budget_now_active:
      return Color(0xFF4CAF50);
    case NotificationType.large_transaction:
      return Color(0xFFFF9800);
    case NotificationType.unusual_spending:
      return Color(0xFFFF5722);
    case NotificationType.payment_reminder:
    case NotificationType.daily_reminder:
      return Color(0xFF2196F3);
    case NotificationType.recurring_transaction_created:   // ADD
      return Color(0xFF4CAF50);  // Green
    case NotificationType.recurring_transaction_ended:     // ADD
      return Color(0xFF9E9E9E);  // Grey
    case NotificationType.recurring_transaction_disabled:  // ADD
      return Color(0xFFFF9800);  // Orange
    case NotificationType.weekly_insights_generated:
      return Color(0xFF667eea);
    case NotificationType.monthly_insights_generated:  // NEW
      return Color(0xFF764ba2);
    case NotificationType.system_broadcast:  // NEW
      return Color(0xFF667eea);
    case NotificationType.admin_announcement:  // NEW
      return Color(0xFFFF9800);
    case NotificationType.subscription_expired:
    case NotificationType.trial_ending_soon:
    case NotificationType.trial_ends_today:
    case NotificationType.plan_ending_soon:
    case NotificationType.plan_ends_today:
    case NotificationType.plan_activated:
    case NotificationType.upgrade_request_declined:
    case NotificationType.custom_insight_ready:
    case NotificationType.custom_insight_failed:
      return Color(0xFFFF9800);
    case NotificationType.family_invite:
    case NotificationType.family_invite_accepted:
    case NotificationType.family_admin:
      return Color(0xFF4CAF50);
    case NotificationType.family_removed:
    case NotificationType.family_member_left:
      return Color(0xFF9E9E9E);
    case NotificationType.family_owner:
      return Color(0xFFFF9800);
  }
}
}