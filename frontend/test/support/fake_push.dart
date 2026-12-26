import 'dart:async';

import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/services.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/services/fcm_service.dart';

/// Firebase's push service for tests: hands out [token], and counts what the
/// app does with it. Notifications are [allowed] or not on the phone.
class FakePush implements FirebaseMessaging {
  FakePush({this.allowed = false, this.token = 'push-1'});

  bool allowed;
  String? token;

  /// The next one to ask for the token gets this instead.
  Object? tokenError;

  /// How often the person was asked, the token was fetched, and the app began
  /// to listen for a new one.
  int asked = 0;
  int fetched = 0;
  int listened = 0;

  /// Puts it in place of Firebase, with the app's service as after an app start
  /// that has done nothing yet; taken away after the test.
  void install() {
    TestWidgetsFlutterBinding.ensureInitialized();
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    const channels = [
      MethodChannel('dexterous.com/flutter/local_notifications'),
      MethodChannel('plugins.flutter.io/firebase_messaging'),
    ];
    for (final channel in channels) {
      messenger.setMockMethodCallHandler(channel, (call) async => call.method == 'initialize' ? true : null);
    }
    AndroidFlutterLocalNotificationsPlugin.registerWith();
    FCMService().useMessagingForTest(this);
    addTearDown(() {
      FCMService().useMessagingForTest(null);
      for (final channel in channels) {
        messenger.setMockMethodCallHandler(channel, null);
      }
    });
  }

  NotificationSettings get _settings => NotificationSettings(
        alert: AppleNotificationSetting.notSupported,
        announcement: AppleNotificationSetting.notSupported,
        authorizationStatus: allowed ? AuthorizationStatus.authorized : AuthorizationStatus.denied,
        badge: AppleNotificationSetting.notSupported,
        carPlay: AppleNotificationSetting.notSupported,
        lockScreen: AppleNotificationSetting.notSupported,
        notificationCenter: AppleNotificationSetting.notSupported,
        showPreviews: AppleShowPreviewSetting.notSupported,
        timeSensitive: AppleNotificationSetting.notSupported,
        criticalAlert: AppleNotificationSetting.notSupported,
        sound: AppleNotificationSetting.notSupported,
        providesAppNotificationSettings: AppleNotificationSetting.notSupported,
      );

  @override
  Future<NotificationSettings> getNotificationSettings() async => _settings;

  @override
  Future<String?> getToken({String? vapidKey, String? serviceWorkerScriptPath}) async {
    fetched++;
    final error = tokenError;
    tokenError = null;
    if (error != null) throw error;
    return token;
  }

  @override
  Stream<String> get onTokenRefresh {
    listened++;
    return const Stream.empty();
  }

  @override
  Future<RemoteMessage?> getInitialMessage() async => null;

  @override
  dynamic noSuchMethod(Invocation invocation) {
    if (invocation.memberName == #requestPermission) {
      asked++;
      return Future<NotificationSettings>.value(_settings);
    }
    return super.noSuchMethod(invocation);
  }
}
