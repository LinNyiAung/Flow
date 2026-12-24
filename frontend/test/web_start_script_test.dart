import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// The web app opens straight away: its start script doesn't set up Flutter's
/// helper (a service worker), which held a first visit back for up to 4 seconds.
void main() {
  // Without the comments, which name what the script leaves out.
  final script = File('web/flutter_bootstrap.js')
      .readAsLinesSync()
      .where((line) => !line.trimLeft().startsWith('//'))
      .join('\n');

  test('the start script opens the app without setting up the helper', () {
    expect(script, contains('{{flutter_js}}'));
    expect(script, contains('{{flutter_build_config}}'));
    expect(script, contains('_flutter.loader.load();'));
    expect(script, isNot(contains('serviceWorkerSettings')));
    expect(script, isNot(contains('.register(')));
  });

  test('the start script removes the helper and the files it saved', () {
    expect(script, contains('.unregister()'));
    for (final name in ['flutter-app-cache', 'flutter-temp-cache', 'flutter-app-manifest']) {
      expect(script, contains("'$name'"));
    }
  });

  test('the page fetches the app along with the start script', () {
    final page = File('web/index.html').readAsStringSync();
    expect(page, contains('<link rel="preload" href="main.dart.js" as="script">'));
    expect(page, contains('<script src="flutter_bootstrap.js" async></script>'));
  });
}
