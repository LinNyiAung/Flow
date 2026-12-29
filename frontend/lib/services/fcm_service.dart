import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/material.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:frontend/models/notification.dart';
import 'package:frontend/platform/platform_info.dart';
import 'package:frontend/services/api_service.dart';
import 'package:frontend/utils/custom_insight_push.dart';
import 'package:frontend/utils/push_tap.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:frontend/services/notification_event_bus.dart';

// Background message handler (must be top-level function)
@pragma('vm:entry-point')
Future<void> _firebaseMessagingBackgroundHandler(RemoteMessage message) async {
  print('📨 Background message received: ${message.notification?.title}');
  // Nothing to do here: the system shows the notification itself, and a
  // background subscription_updated is not acted on. The app re-fetches the
  // user when it next starts (checkAuthStatus) or, on the web, when the tab
  // becomes visible again.
}

class FCMService {
  static final FCMService _instance = FCMService._internal();
  factory FCMService() => _instance;
  FCMService._internal();

  // Lazy: FirebaseMessaging.instance throws when no Firebase app exists (web).
  FirebaseMessaging get _fcm => _messagingForTest ?? FirebaseMessaging.instance;
  FirebaseMessaging? _messagingForTest;
  final FlutterLocalNotificationsPlugin _localNotifications =
      FlutterLocalNotificationsPlugin();

  bool _isInitialized = false;
  bool _listening = false;
  String? _fcmToken;

  /// The server didn't get this device's token when it was last sent.
  bool _sendFailed = false;

  String? get fcmToken => _fcmToken;

  Future<void> initialize() async {
    if (PlatformInfo.isWeb) return;
    if (_isInitialized) return;
    await _start(atAppStart: true);
  }

  /// The phone lets the app show notifications: registers this device for the
  /// pushes if that was not done at the app's start, because they were refused
  /// then or the token could not be had. Asks for nothing, and does nothing when
  /// it is all done already.
  Future<void> notificationsAllowed() {
    if (PlatformInfo.isWeb) return Future.value();
    // One at a time: a screen may say it twice (asked, and back in front).
    return _registering ??= _registerNow().whenComplete(() => _registering = null);
  }

  Future<void>? _registering;

  Future<void> _registerNow() async {
    final hadToken = _fcmToken != null;
    if (!_isInitialized || !hadToken) await _start(atAppStart: false);
    // A token it had was sent at sign-in.
    if (!hadToken || _sendFailed) await sendTokenToBackend();
  }

  /// [atAppStart]: asks for the permission, and opens the push that opened the
  /// app. Later both would come out of nowhere.
  Future<void> _start({required bool atAppStart}) async {
    try {
      await _initializeLocalNotifications();

      final settings = atAppStart
          ? await _fcm.requestPermission(
              alert: true,
              badge: true,
              sound: true,
              provisional: false,
            )
          : await _fcm.getNotificationSettings();

      if (settings.authorizationStatus == AuthorizationStatus.authorized) {
        print('✅ FCM permission granted');

        _fcmToken = await _fcm.getToken();
        print('📱 FCM Token: $_fcmToken');

        // Once, however often this is tried.
        if (!_listening) {
          _listening = true;
          _fcm.onTokenRefresh.listen(_onTokenRefresh);

          // Handle foreground messages
          FirebaseMessaging.onMessage.listen(_handleForegroundMessage);

          // Handle background message clicks
          FirebaseMessaging.onMessageOpenedApp.listen(_handleMessageOpenedApp);
        }

        // Check if app was opened from a terminated state
        if (atAppStart) {
          RemoteMessage? initialMessage = await _fcm.getInitialMessage();
          if (initialMessage != null) {
            _handleMessageOpenedApp(initialMessage);
          }
        }

        // Set background message handler
        FirebaseMessaging.onBackgroundMessage(
          _firebaseMessagingBackgroundHandler,
        );

        _isInitialized = true;
        print('✅ FCM Service initialized successfully');
      } else {
        print('⚠️ FCM permission denied');
      }
    } catch (e) {
      print('❌ FCM initialization error: $e');
    }
  }

  Future<void> _initializeLocalNotifications() async {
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

    await _localNotifications.initialize(
      initSettings,
      onDidReceiveNotificationResponse: onLocalNotificationTapped,
    );
  }

  /// Test seam: the part of [initialize] that needs no Firebase.
  @visibleForTesting
  Future<void> initializeLocalNotificationsForTest() => _initializeLocalNotifications();

  /// Call this after the user logs in so their FCM token is registered.
  Future<void> sendTokenToBackend() async {
    if (PlatformInfo.isWeb) return;
    if (_fcmToken != null) {
      await _sendTokenToBackend(_fcmToken!);
    }
  }

  Future<void> _onTokenRefresh(String newToken) {
    _fcmToken = newToken;
    print('🔄 FCM Token refreshed');
    return _sendTokenToBackend(newToken);
  }

  /// The push token this device last registered with the server, kept
  /// across app starts: when Firebase hands out a new one (even while the
  /// app was closed), it is sent as `previous_token` so the server moves
  /// this device's row instead of adding a second one.
  static const String _lastRegisteredTokenKey = 'fcm_last_registered_token';

  Future<void> _sendTokenToBackend(String token) async {
    // Only registered for a signed-in user (token refreshes can fire while
    // logged out).
    if (await ApiService.getToken() == null) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      final last = prefs.getString(_lastRegisteredTokenKey);
      await ApiService.updateFCMToken(
        token,
        previousToken: last != null && last != token ? last : null,
      );
      await prefs.setString(_lastRegisteredTokenKey, token);
      _sendFailed = false;
      print('✅ FCM token sent to backend');
    } catch (e) {
      _sendFailed = true;
      print('❌ Failed to send FCM token to backend: $e');
    }
  }

  /// This device's push token: Firebase's current one, else the one it last
  /// registered with the server (Firebase may have none this run, e.g. its
  /// getToken failed offline, while the server still has this device).
  Future<String?> deviceToken() async {
    final current = _fcmToken;
    if (current != null) return current;
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_lastRegisteredTokenKey);
  }

  /// The server no longer has [token] for this device (a logout removed
  /// it): the next sign-in registers fresh, naming no previous token.
  static Future<void> forgetRegisteredToken(String token) async {
    final prefs = await SharedPreferences.getInstance();
    if (prefs.getString(_lastRegisteredTokenKey) == token) {
      await prefs.remove(_lastRegisteredTokenKey);
    }
  }

  /// Test seam: this device's push token, as if Firebase had issued it.
  @visibleForTesting
  void setTokenForTest(String? token) => _fcmToken = token;

  /// Test seam: used in place of Firebase (null: Firebase again), with this
  /// service as it is before [initialize].
  @visibleForTesting
  void useMessagingForTest(FirebaseMessaging? messaging) {
    _messagingForTest = messaging;
    _isInitialized = _listening = _sendFailed = false;
    _registering = null;
    _fcmToken = null;
  }

  /// Test seam: Firebase replaced this device's push token.
  @visibleForTesting
  Future<void> handleTokenRefreshForTest(String newToken) => _onTokenRefresh(newToken);

  void _handleForegroundMessage(RemoteMessage message) {
    print('📨 Foreground message: type=${message.data['type']}');

    // ── NEW: Silent data-only message from admin subscription update ──
    if (message.data['type'] == 'subscription_updated') {
      print('🔄 Subscription update received — refreshing user profile and plan');
      NotificationEventBus().notifySubscriptionUpdated();
      return; // Do NOT show a local notification for this silent message
    }
    // ─────────────────────────────────────────────────────────────────

    // "Your plan has ended": reload the profile too (the separate silent
    // subscription_updated push may be dropped or arrive later).
    if (message.data['type'] == 'subscription_expired') {
      NotificationEventBus().notifySubscriptionUpdated();
    }

    // "Your plan is now active" / "your request was closed": reload the
    // profile and the plan, so the new plan or the cleared request shows now.
    if (notificationRefreshesPlan(message.data['type'] as String?)) {
      NotificationEventBus().notifySubscriptionUpdated();
    }

    // A custom insight finished (or could not be made): reload the list and the
    // open report. The local notification below is still shown.
    if (isCustomInsightPushType(message.data['type'])) {
      NotificationEventBus().notifyCustomInsightUpdated();
    }

    _showLocalNotification(message);
    NotificationEventBus().notifyReceived();
  }

  void _handleMessageOpenedApp(RemoteMessage message) {
    print('📨 Message opened app: ${message.notification?.title}');
    _handleNotificationNavigation(message.data);
  }

  /// Also called by NotificationService, whose own start takes the handler over.
  void onLocalNotificationTapped(NotificationResponse response) {
    // The local notification of a push received in the foreground carries
    // its type, id and book (see pushTapPayload).
    final tap = parsePushTapPayload(response.payload);
    if (tap != null) {
      _handleNotificationNavigation({
        'type': tap.type,
        'subject_id': tap.subjectId,
        if (tap.family) 'book': 'family',
      });
    }
    print('📨 Local notification tapped: ${response.payload}');
  }

  @visibleForTesting
  void handleNotificationNavigationForTest(Map<String, dynamic> data) => _handleNotificationNavigation(data);

  void _handleNotificationNavigation(Map<String, dynamic> data) {
    final notificationType = data['type'];
    final subjectId = data['subject_id'];

    print('Navigate to: type=$notificationType, subjectId=$subjectId');

    // The app was opened from a plan notice's push: the plan may have changed.
    if (notificationRefreshesPlan(notificationType as String?)) {
      NotificationEventBus().notifySubscriptionUpdated();
    }

    // A push was tapped (app in the background, closed, or the local
    // notification): open what it is about (a budget, goal, entries,
    // insights, a custom insight, a family invitation), in its own book
    // (`book: family`: the family's). Kept until the app can open it (it may
    // still be starting, or the family not be known yet).
    if (notificationOpensSomething(notificationType)) {
      _pendingOpen = (
        type: notificationType!,
        subjectId: subjectId is String && subjectId.isNotEmpty ? subjectId : null,
        family: data['book'] == 'family',
      );
      retryPendingOpen();
    }
  }

  /// Opens the screen for a tapped push: set by the app root, returns false
  /// when it cannot yet (no navigator, nobody signed in, the app shut for
  /// maintenance or an update, the family unknown).
  bool Function(PushTap tap)? _openFromPush;
  PushTap? _pendingOpen;

  /// Who was signed in last on this device: what is pushed to it is theirs.
  static const String _lastPersonKey = 'push_last_person';

  /// [userId] signed in: a tap still waiting is forgotten when the last one who
  /// was signed in here was somebody else, or isn't known.
  Future<void> personSignedIn(String userId) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      if (prefs.getString(_lastPersonKey) == userId) return;
      _pendingOpen = null;
      await prefs.setString(_lastPersonKey, userId);
    } catch (e) {
      _pendingOpen = null;
      debugPrint('Could not read who was signed in last: $e');
    }
  }

  void setOpenFromPushHandler(bool Function(PushTap tap)? handler) {
    _openFromPush = handler;
    retryPendingOpen();
  }

  /// Tries the tapped push that could not be opened yet (after sign-in, once
  /// the app has built its navigator, or once the family is known).
  void retryPendingOpen() {
    final pending = _pendingOpen;
    final open = _openFromPush;
    if (pending == null || open == null) return;
    // Cleared first: opening may notify a listener that retries again.
    _pendingOpen = null;
    if (!open(pending)) _pendingOpen ??= pending;
  }

  Future<void> _showLocalNotification(RemoteMessage message) async {
    RemoteNotification? notification = message.notification;
    
    if (notification == null) return;

    final notificationType = message.data['type'] ?? 'goal_progress';
    final color = _getNotificationColor(notificationType);

    final androidDetails = AndroidNotificationDetails(
      'toe_pwar_notifications',
      'Toe Pwar',
      channelDescription: 'Financial notifications from Toe Pwar',
      importance: Importance.high,
      priority: Priority.high,
      icon: '@mipmap/launcher_icon',
      color: color,
      playSound: true,
      enableVibration: true,
      styleInformation: BigTextStyleInformation(
        notification.body ?? '',
        contentTitle: notification.title,
      ),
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

    await _localNotifications.show(
      notification.hashCode,
      notification.title,
      notification.body,
      notificationDetails,
      payload: pushTapPayload(notificationType, message.data['subject_id'], message.data['book']) ??
          message.data['notification_id'],
    );
  }

  Color _getNotificationColor(String type) {
    switch (type) {
      case 'goal_achieved':
        return Color(0xFFFFD700);
      case 'goal_progress':
      case 'budget_started':
      case 'budget_now_active':
        return Color(0xFF4CAF50);
      case 'goal_milestone':
      case 'budget_threshold':
      case 'large_transaction':
        return Color(0xFFFF9800);
      case 'budget_exceeded':
      case 'unusual_spending':
        return Color(0xFFFF5722);
      case 'goal_approaching_date':
      case 'payment_reminder':
      case 'daily_reminder':
        return Color(0xFF2196F3);
      case 'monthly_insights_generated':
        return Color(0xFF764ba2);
      case 'system_broadcast':
        return Color(0xFF667eea);
      case 'admin_announcement':
      case 'subscription_expired':
      case 'trial_ending_soon':
      case 'trial_ends_today':
      case 'plan_ending_soon':
      case 'plan_ends_today':
      case 'plan_activated':
      case 'upgrade_request_declined':
      case 'custom_insight_ready':
      case 'custom_insight_failed':
      case 'family_owner':
        return Color(0xFFFF9800);
      case 'family_invite':
      case 'family_invite_accepted':
      case 'family_admin':
        return Color(0xFF4CAF50);
      case 'family_removed':
      case 'family_member_left':
        return Color(0xFF9E9E9E);
      default:
        return Color(0xFF667eea);
    }
  }

  Future<void> subscribeToTopic(String topic) async {
    if (PlatformInfo.isWeb) return;
    await _fcm.subscribeToTopic(topic);
    print('✅ Subscribed to topic: $topic');
  }

  Future<void> unsubscribeFromTopic(String topic) async {
    if (PlatformInfo.isWeb) return;
    await _fcm.unsubscribeFromTopic(topic);
    print('✅ Unsubscribed from topic: $topic');
  }
}